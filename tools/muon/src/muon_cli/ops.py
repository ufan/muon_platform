"""Workspace operations: sync, status, verify, branch, freeze, doctor (engineering process).

vcs2l does the cloning; everything else is plain git so that a checkout is never rewritten
behind the developer's back: existing repositories are only fast-forwarded when clean.
"""

import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import date

import yaml

from . import __version__, agents, governance, legacy, remote_verify, worktrees
from .workspace import CONFIG_FILE, REPOS_FILES

VERIFY_ENV_ALLOWLIST = frozenset({"MUON_DATA_ROOT", "MUON_CODEGEN_PREGENERATED_DIR"})

RULES_LIMITS = {"root": 3500, "repo": 2500}     # bytes; engineering process §7
DECISIONS_LIMIT = 30                            # active entries in governance/decision_log.md; engineering process §7
PENDING_HOME_DAYS = 30                          # age of a product log entry whose home is pending; engineering process §4
FORBIDDEN_BENCH_HOST_KEYS = frozenset({"status", "state", "lease", "leased_by", "owner", "occupied"})


def git(path, *args, check=False):
    r = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} in {path}: {r.stderr.strip()}")
    return r.stdout.strip() if r.returncode == 0 else ""


# ---------------------------------------------------------------- sync
def _repos_yaml(repos):
    return yaml.safe_dump({"repositories": {
        r.path: {"type": "git", "url": r.url, "version": r.version} for r in repos}}, sort_keys=False)


def clone_missing(ws, repos, log=print):
    """Clone repositories that are not present yet (vcs import --skip-existing)."""
    missing = [r for r in repos if not r.cloned and r.url]
    if not missing:
        return True
    with tempfile.NamedTemporaryFile("w", suffix=".repos", delete=False) as f:
        f.write(_repos_yaml(missing))
        tmp = f.name
    try:
        log(f"cloning {len(missing)} repositor{'y' if len(missing) == 1 else 'ies'} with vcs2l")
        rc = subprocess.run(["vcs", "import", "--skip-existing", "--recursive", "--input", tmp, ws.topdir]).returncode
    finally:
        os.unlink(tmp)
    return rc == 0


def fast_forward(r, log=print):
    """Fast-forward a clean checkout whose current branch is the pinned branch."""
    if git(r.abspath, "status", "--porcelain"):
        return "dirty, skipped"
    branch = git(r.abspath, "branch", "--show-current")
    if not branch:
        return "detached, skipped"
    if branch != r.version:
        return f"on {branch} (pinned {r.version}), skipped"
    if subprocess.run(["git", "-C", r.abspath, "pull", "--ff-only", "--quiet"]).returncode != 0:
        return "pull --ff-only failed"
    return "fast-forwarded"


def sync(ws, update=False, with_legacy=None, log=print):
    ok = clone_missing(ws, [r for r in ws.repos if not r.is_legacy], log)
    if update:
        for r in ws.repos:
            if not r.is_legacy and r.cloned:
                log(f"  {r.path}: {fast_forward(r)}")
    targets = ws.legacy_repos() if with_legacy else [r for r in ws.legacy_repos() if r.cloned]
    for r in targets:
        try:
            log(f"  {r.path}: {legacy.sync(r, update=update)}")
        except RuntimeError as e:
            log(f"  {r.path}: ERROR {e}")
            ok = False
    return ok


# ---------------------------------------------------------------- status
def repo_status(r, ws=None):
    if not r.cloned:
        return {"path": r.path, "state": "missing"}
    cur_branch = git(r.abspath, "branch", "--show-current")
    head_full = git(r.abspath, "rev-parse", "HEAD")
    branch = cur_branch or "(detached " + git(r.abspath, "rev-parse", "--short", "HEAD") + ")"
    dirty = len(git(r.abspath, "status", "--porcelain").splitlines())
    ahead = behind = ""
    counts = git(r.abspath, "rev-list", "--left-right", "--count", "@{upstream}...HEAD")
    if counts:
        b, a = counts.split()
        ahead, behind = int(a), int(b)
    drift = ""
    if r.version and not r.is_legacy and cur_branch != r.version:
        drift = f"pinned {r.version}"
    if r.is_legacy:
        st = legacy.status(r.abspath)
        drift = "LOCKED" if st["locked"] else "UNLOCKED"
    elif ws is not None and getattr(ws, "is_lane", False):
        mode = ws.repo_lane_mode(r)
        if mode == "rw":
            drift = f"[rw], {drift}" if drift else "[rw]"
        elif mode == "ro":
            rec = ((ws.lane.get("repos") or {}).get(r.path)) or {}
            pinned = rec.get("pinned_sha", "")
            drifted = bool(pinned and head_full and head_full != pinned)
            drift = "[RO-DIRTY!]" if (dirty or drifted) else "[ro]"
        elif mode == "symlink":
            drift = f"[ro-link], {drift}" if drift else "[ro-link]"
    return {"path": r.path, "state": "ok", "branch": branch, "dirty": dirty, "ahead": ahead, "behind": behind,
            "note": drift}


def format_status(rows):
    """One line per repo; counts are spelled out so that people and agents cannot misread empty columns."""
    out = []
    for s in rows:
        if s["state"] == "missing":
            out.append(f"{s['path']:26} not cloned")
            continue
        facts = [f"{n} {k}" for k, n in (("dirty", s["dirty"]), ("ahead", s["ahead"]), ("behind", s["behind"])) if n]
        facts += [s["note"]] if s["note"] else []
        out.append(f"{s['path']:26} {s['branch']:24} {', '.join(facts) or 'clean'}")
    return "\n".join(out)


def format_workspace_status(ws, repo_keys=()):
    repos = ws.select(repo_keys, include_legacy=True)
    body = format_status([repo_status(r, ws=ws) for r in repos])
    if getattr(ws, "is_lane", False):
        ld = ws.lane or {}
        hw = ",".join(ld.get("hw_leases") or []) or "none"
        hdr = (
            f"lane: {ld.get('name', '?')}  branch={ld.get('branch', '?')}  "
            f"ipc={ld.get('ipc_dir', '-')}  port={ld.get('http_port', '-')}  hw={hw}"
        )
        return f"{hdr}\n{body}"
    if not repo_keys:
        lanes = worktrees.summarize_lanes(ws)
        if lanes:
            return f"{body}\n\n{worktrees.format_lanes_table(lanes)}"
    return body


# ---------------------------------------------------------------- verify
def _build_verify_env(ws=None):
    """Scrub ambient launcher/lane runtime `MUON_*` variables so daemon envvars from `.muon/lane.env`
    never leak into CTest, while exporting configured/present `MUON_DATA_ROOT`."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("MUON_") or k in VERIFY_ENV_ALLOWLIST}
    if ws is not None:
        root, source = ws.data_root
        if root and (source in ("MUON_DATA_ROOT", CONFIG_FILE) or os.path.isdir(root)):
            env["MUON_DATA_ROOT"] = root
    return env


def _upstream_deps_closure(repo_name):
    """Return upstream repos in topological order excluding `repo_name` itself."""
    needed = set()
    stack = list(remote_verify.NATIVE_REPO_DEPS.get(repo_name, ()))
    while stack:
        cur = stack.pop()
        if cur not in needed:
            needed.add(cur)
            stack.extend(remote_verify.NATIVE_REPO_DEPS.get(cur, ()))
    return [r for r in remote_verify.NATIVE_REPO_ORDER if r in needed]


def _resolve_repo_cmake_preset(repo_dir, preset):
    """Return `preset` if defined in `repo_dir/CMakePresets.json`, else fall back to `'dev'`."""
    if preset == "dev":
        return "dev"
    pfile = os.path.join(repo_dir, "CMakePresets.json")
    if not os.path.isfile(pfile):
        return preset
    try:
        with open(pfile, encoding="utf-8") as fh:
            doc = json.load(fh)
        names = {x.get("name") for x in (doc.get("configurePresets") or []) if isinstance(x, dict)}
        return preset if preset in names else "dev"
    except (OSError, ValueError):
        return preset


def _stage_repo_to_prefix(repo, eff_preset, stage_dir, verify_env, bj, nice_prefix, log=print):
    """Incrementally configure, build, and install a standalone repo into the shared stage prefix."""
    repo_preset = _resolve_repo_cmake_preset(repo.abspath, eff_preset)
    bdir = os.path.join(repo.abspath, "build", repo_preset)
    cmd = (
        f"cmake -S . -B {json.dumps(bdir)} --preset {repo_preset} && "
        f"cmake --build {json.dumps(bdir)} -j {bj} && "
        f"cmake --install {json.dumps(bdir)} --prefix {json.dumps(stage_dir)} >/dev/null"
    )
    log(f"=== stage upstream {repo.path} ({repo_preset}) -> {stage_dir}")
    sys.stdout.flush()
    run_cmd = [*nice_prefix, "sh", "-c", cmd] if nice_prefix else cmd
    return subprocess.run(run_cmd, shell=not nice_prefix, cwd=repo.abspath, env=verify_env).returncode == 0


def _purge_repo_from_stage_prefix(repo, eff_preset, stage_dir):
    """Remove previously staged shared libraries of `repo` from `stage_dir/lib*` before configuring
    `repo`, preventing `CMAKE_BUILD_RPATH` from shadowing freshly built in-tree `.so` targets."""
    prefix_map = {
        "contracts": ("libmuon_contracts_",),
        "backbone": ("libmuon_backbone",),
        "core": ("libmuon_core_",),
        "daq": ("libmuon_daq",),
        "gateway": ("libmuon_gateway",),
        "instrument": ("libmuon_instrument", "libmuon_hal", "libmuon_domains", "libmuon_online_pipe",
                       "libmuon_config_service", "libmuon_telem_historian", "libmuon_workbench_replay"),
    }
    pfxs = prefix_map.get(repo.path, ())
    if not pfxs:
        return
    for lib_sub in ("lib", "lib64"):
        ldir = os.path.join(stage_dir, lib_sub)
        if not os.path.isdir(ldir):
            continue
        try:
            names = os.listdir(ldir)
        except OSError:
            continue
        for fn in names:
            if fn.startswith(pfxs):
                try:
                    os.unlink(os.path.join(ldir, fn))
                except OSError:
                    pass


def _install_repo_to_prefix(repo, eff_preset, stage_dir, verify_env, nice_prefix, log=print):
    repo_preset = _resolve_repo_cmake_preset(repo.abspath, eff_preset)
    bdir = os.path.join(repo.abspath, "build", repo_preset)
    if not os.path.isfile(os.path.join(bdir, "cmake_install.cmake")):
        return True
    cmd = f"cmake --install {json.dumps(bdir)} --prefix {json.dumps(stage_dir)} >/dev/null"
    log(f"=== install {repo.path} ({repo_preset}) -> {stage_dir}")
    sys.stdout.flush()
    run_cmd = [*nice_prefix, "sh", "-c", cmd] if nice_prefix else cmd
    return subprocess.run(run_cmd, shell=not nice_prefix, cwd=repo.abspath, env=verify_env).returncode == 0


def build_superbuild(ws, targets=(), *, preset="dev", test=False, clean=False, jobs=None, log=print):
    """Build (and optionally test) the unified pure-CMake workspace Superbuild (ADR-031)."""
    if preset not in remote_verify.LOCAL_PRESETS:
        raise ValueError(f"unsupported preset '{preset}' (valid: {', '.join(remote_verify.LOCAL_PRESETS)})")
    sb_src = os.path.join(ws.platform_dir, "cmake", "superbuild")
    if not os.path.isfile(os.path.join(sb_src, "CMakeLists.txt")):
        raise RuntimeError(f"Superbuild CMakeLists.txt not found at {sb_src}")
    sb_bld = os.path.join(ws.topdir, "build", "superbuild", preset)
    bj, tj = remote_verify.compute_safe_local_jobs(preset)
    if jobs is not None:
        bj = max(1, int(jobs))

    build_env = _build_verify_env(ws)
    build_env.setdefault("CMAKE_BUILD_PARALLEL_LEVEL", str(bj))
    build_env.setdefault("CTEST_PARALLEL_LEVEL", str(tj))
    if preset in ("asan", "tsan"):
        for ek, ev in remote_verify.build_sanitizer_env(preset, ws.topdir).items():
            build_env.setdefault(ek, ev)
        log(
            f"=== [advisory] local superbuild {preset} throttled to -j {bj} / ctest -j {tj}; "
            f"prefer `muon verify --remote --preset {preset}` to offload to jw-x86-verify"
        )

    nice_prefix = []
    if shutil.which("nice"):
        nice_prefix = ["nice", "-n", "10"]
        if shutil.which("ionice"):
            nice_prefix.extend(["ionice", "-c", "3"])

    if clean and os.path.isdir(sb_bld):
        log(f"=== cleaning {sb_bld}")
        shutil.rmtree(sb_bld)

    cfg_cmd = [
        *nice_prefix, "cmake", "-S", sb_src, "-B", sb_bld,
        "--preset", preset, f"-DMUON_WS_ROOT={ws.topdir}",
    ]
    log(f"=== superbuild configure ({preset}): {sb_bld}")
    sys.stdout.flush()
    if subprocess.run(cfg_cmd, env=build_env).returncode != 0:
        return False

    bld_cmd = [*nice_prefix, "cmake", "--build", sb_bld, "-j", str(bj)]
    if targets:
        bld_cmd.extend(["--target", *targets])
    log(f"=== superbuild build ({preset}, -j {bj})")
    sys.stdout.flush()
    if subprocess.run(bld_cmd, env=build_env).returncode != 0:
        return False

    if test:
        tst_cmd = [*nice_prefix, "ctest", "--test-dir", sb_bld, "--output-on-failure", "-j", str(tj)]
        log(f"=== superbuild test ({preset}, -j {tj})")
        sys.stdout.flush()
        if subprocess.run(tst_cmd, env=build_env).returncode != 0:
            return False
    return True


def verify(repos, log=print, ws=None, *, preset=None, throttle_local=True):
    results = []
    verify_env = _build_verify_env(ws)
    eff_preset = preset or "dev"
    bj = tj = 1
    if throttle_local:
        bj, tj = remote_verify.compute_safe_local_jobs(eff_preset)
        verify_env.setdefault("CMAKE_BUILD_PARALLEL_LEVEL", str(bj))
        verify_env.setdefault("CTEST_PARALLEL_LEVEL", str(tj))
        if eff_preset in ("asan", "tsan"):
            if ws is not None:
                for ek, ev in remote_verify.build_sanitizer_env(eff_preset, ws.topdir).items():
                    verify_env.setdefault(ek, ev)
            log(
                f"=== [advisory] local {eff_preset} build throttled to -j {bj} / ctest -j {tj}; "
                f"prefer `muon verify --remote --preset {eff_preset}` to offload to jw-x86-verify"
            )
    else:
        bj, tj = remote_verify.compute_safe_local_jobs(eff_preset)
    nice_prefix = []
    if throttle_local and shutil.which("nice"):
        nice_prefix = ["nice", "-n", "10"]
        if shutil.which("ionice"):
            nice_prefix.extend(["ionice", "-c", "3"])

    stage_dir = os.path.join(ws.topdir, "build", "stage", eff_preset) if ws is not None else None
    staged_in_run = set()
    for r in repos:
        if not r.cloned:
            results.append((r.path, "MISSING"))
            log(f"=== {r.path}: checkout missing at {r.abspath}")
            continue
        cmd = r.meta.get("verify")
        if not cmd:
            results.append((r.path, "NO-VERIFY"))
            log(f"=== {r.path}: no repository-owned verify command configured")
            continue
        is_native_cmake = (
            stage_dir is not None
            and r.path in remote_verify.NATIVE_REPO_ORDER
            and os.path.isfile(os.path.join(r.abspath, "CMakeLists.txt"))
        )
        repo_env = dict(verify_env)
        if is_native_cmake:
            os.makedirs(stage_dir, exist_ok=True)
            prev_pfx = repo_env.get("CMAKE_PREFIX_PATH", "")
            repo_env["CMAKE_PREFIX_PATH"] = f"{stage_dir}:{prev_pfx}" if prev_pfx else stage_dir
            deps_ok = True
            for dep_name in _upstream_deps_closure(r.path):
                if dep_name in staged_in_run or dep_name == "ui":
                    continue
                dep_repo = ws.get(dep_name)
                if dep_repo is None or not dep_repo.cloned:
                    continue
                if not os.path.isfile(os.path.join(dep_repo.abspath, "CMakeLists.txt")):
                    continue
                if not _stage_repo_to_prefix(dep_repo, eff_preset, stage_dir, repo_env, bj, nice_prefix, log=log):
                    results.append((r.path, f"FAIL(stage:{dep_name})"))
                    deps_ok = False
                    break
                staged_in_run.add(dep_name)
            if not deps_ok:
                continue
            _purge_repo_from_stage_prefix(r, eff_preset, stage_dir)
        repo_preset = _resolve_repo_cmake_preset(r.abspath, eff_preset)
        if repo_preset != "dev":
            cmd = re.sub(r"(--preset(?:\s+|=))dev\b", rf"\g<1>{repo_preset}", cmd)
        if throttle_local:
            # Replace unbounded `-j` (without number) in repo verify commands with safe cap.
            cmd = re.sub(r"(--build\b[^;&|]*?)\s-j(?=\s|$|&&|;|\|)", rf"\1 -j {bj}", cmd)
        branch = git(r.abspath, "branch", "--show-current") or "detached"
        head = git(r.abspath, "rev-parse", "--short", "HEAD") or "unknown"
        dirty = ", dirty" if git(r.abspath, "status", "--porcelain") else ""
        log(f"=== checkout {r.abspath} ({branch} @ {head}{dirty})")
        log(f"=== verify {r.path}: {cmd}")
        sys.stdout.flush()
        run_cmd = [*nice_prefix, "sh", "-c", cmd] if nice_prefix else cmd
        rc = subprocess.run(run_cmd, shell=not nice_prefix, cwd=r.abspath, env=repo_env).returncode
        if rc == 0 and is_native_cmake and r.path != "ui":
            if not _install_repo_to_prefix(r, eff_preset, stage_dir, repo_env, nice_prefix, log=log):
                rc = 1
            else:
                staged_in_run.add(r.path)
        results.append((r.path, "PASS" if rc == 0 else f"FAIL({rc})"))
    log("=== summary")
    for path, status in results:
        log(f"  {status:10} {path}")
    return bool(results) and all(s == "PASS" for _, s in results)


def verify_workspace(ws, repo_keys=(), verify_all=False, log=print, *, preset=None):
    is_lane = getattr(ws, "is_lane", False)
    if is_lane:
        ro_issues = worktrees.check_ro_integrity(ws.topdir, ws.lane)
        if ro_issues:
            log("=== [!!] lane [ro] worktree integrity violation (verification aborted):")
            for issue in ro_issues:
                log(f"  {issue}")
            return False
        if not repo_keys and not verify_all:
            targets = [r for r in ws.writable_repos() if not r.meta.get("verify_ignore")]
            if not targets:
                log(
                    f"=== lane '{ws.lane.get('name', '?')}': 0 [rw] repositories "
                    "([ro] integrity OK; pass `--all` or `<repo>` to run verification)"
                )
                return True
            ok = verify(targets, log=log, ws=ws, preset=preset)
            post_issues = worktrees.check_ro_integrity(ws.topdir, ws.lane)
            if post_issues:
                log("=== [!!] lane [ro] worktree modified during verification:")
                for issue in post_issues:
                    log(f"  {issue}")
                return False
            return ok
    repos = ws.select(repo_keys)
    if not repo_keys:
        repos = [r for r in repos if not r.meta.get("verify_ignore")]
    ok = verify(repos, log=log, ws=ws, preset=preset)
    if is_lane:
        post_issues = worktrees.check_ro_integrity(ws.topdir, ws.lane)
        if post_issues:
            log("=== [!!] lane [ro] worktree modified during verification:")
            for issue in post_issues:
                log(f"  {issue}")
            return False
    return ok


# ---------------------------------------------------------------- branch
def branch(repos, name, log=print, ws=None):
    lock_dir = getattr(ws, "trunk_topdir", None) or getattr(ws, "topdir", None)
    ctx = worktrees._wt_lock(lock_dir) if lock_dir else contextlib.nullcontext()
    with ctx:
        worktrees.validate_branch_available(repos, name)
        for r in repos:
            if r.is_legacy:
                log(f"{r.path}: legacy, skipped")
                continue
            if not r.cloned:
                log(f"{r.path}: not cloned, skipped")
                continue
            exists = bool(git(r.abspath, "rev-parse", "--verify", "--quiet", f"refs/heads/{name}"))
            cmd = ["switch", name] if exists else ["switch", "-c", name]
            if subprocess.run(["git", "-C", r.abspath, *cmd]).returncode != 0:
                raise RuntimeError(f"{r.path}: 'git {' '.join(cmd)}' failed")
            log(f"{r.path}: on {name}")


# ---------------------------------------------------------------- freeze
def freeze(ws, repos):
    """Exact SHAs of the given repositories in vcs2l format (a platform snapshot / BOM)."""
    out = {}
    for r in repos:
        if not r.cloned:
            continue
        url = git(r.abspath, "remote", "get-url", "origin") or r.url
        out[r.path] = {"type": "git", "url": url, "version": git(r.abspath, "rev-parse", "HEAD")}
        if git(r.abspath, "status", "--porcelain"):
            out[r.path]["muon"] = {"dirty": True}
    return yaml.safe_dump({"repositories": out}, sort_keys=False)


# ---------------------------------------------------------------- which / launcher
def _version_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])


def launcher_info():
    """(version, path) of the launcher that started us, or (None, None) when run directly."""
    raw = os.environ.get("MUON_LAUNCHER", "")
    return tuple(raw.split(" ", 1)) if " " in raw else (None, None)


def min_launcher(ws):
    try:
        text = open(os.path.join(ws.platform_dir, "tools", "muon", "pyproject.toml"), encoding="utf-8").read()
    except OSError:
        return None
    m = re.search(r'^min-launcher\s*=\s*"([^"]+)"', text, re.M)
    return m.group(1) if m else None


def which(ws, impl_dir):
    lv, lp = launcher_info()
    plat = ws.platform_dir
    rev = git(plat, "rev-parse", "--short", "HEAD") or "?"
    dirty = "dirty" if git(plat, "status", "--porcelain") else "clean"
    root, source = ws.data_root
    lines = []
    if not lv:
        lines.append("launcher        none (implementation run directly)")
    lines += [
        f"workspace       {ws.topdir}",
        f"implementation  muon {__version__:8} {impl_dir}  (platform {rev}, {dirty})",
        f"data root       {root or '-'}  ({source}{'' if root and os.path.isdir(root) else ', missing'})",
    ]
    return "\n".join(lines)


AGY_SETTINGS = os.path.expanduser("~/.gemini/antigravity-cli/settings.json")


# ---------------------------------------------------------------- doctor
def doctor(ws, log=print):
    problems = 0

    def check(ok, msg, hint=""):
        nonlocal problems
        log(f"  [{'ok' if ok else '!!'}] {msg}" + (f"  -> {hint}" if not ok and hint else ""))
        problems += 0 if ok else 1

    def advise(ok, msg, hint):
        log(f"  [{'ok' if ok else '--'}] {msg}" + ("" if ok else f"  -> {hint}"))

    log(f"workspace: {ws.topdir}")
    impl = os.path.dirname(os.path.abspath(__file__))
    own = os.path.join(ws.platform_dir, "tools", "muon")
    real_impl, real_own = os.path.realpath(impl), os.path.realpath(own)
    check(os.path.commonpath([real_impl, real_own]) == real_own, f"implementation is this workspace's ({impl})",
          "run muon through the launcher (muon-workspace), not an installed copy")
    lv, _ = launcher_info()
    need = min_launcher(ws)
    if lv:
        check(not need or _version_tuple(lv) >= _version_tuple(need), f"launcher {lv} (workspace needs >= {need or '-'})",
              "uv tool upgrade muon-workspace")
    else:
        advise(False, "started without the launcher", "install muon-workspace (developer guide §1)")
    for tool in ("git", "vcs", "cmake"):
        check(shutil.which(tool) is not None, f"{tool} on PATH", "see developer guide §1")
    check(sys.version_info >= (3, 9), f"python {sys.version.split()[0]}")
    for rel in REPOS_FILES[:2]:
        check(os.path.isfile(os.path.join(ws.topdir, rel)), rel)
    for r in ws.repos:
        if r.is_legacy:
            if r.cloned:
                check(legacy.status(r.abspath)["locked"], f"{r.path} locked", "muon ws sync")
            continue
        check(r.cloned, f"{r.path} cloned", "muon ws sync")
    stale = agents.run(agents.build_plan(ws), check=True, log=lambda *_: None)
    check(not stale, "agent configuration files complete and synchronized", "muon agents sync --check")
    for issue in stale:
        log(f"       {issue}")
    root, source = ws.data_root
    check(bool(root) and os.path.isdir(root), f"golden test data root: {root or '-'} ({source})",
          "copy golden bytes, or set data_root in .muon/workspace.yml (developer guide §1)")
    if os.path.isfile(AGY_SETTINGS):
        try:
            allow = json.load(open(AGY_SETTINGS, encoding="utf-8")).get("permissions", {}).get("allow", [])
        except ValueError:
            allow = []
        agy_root = getattr(ws, "trunk_topdir", ws.topdir)
        cand_roots = list(dict.fromkeys([os.path.abspath(agy_root), os.path.realpath(agy_root)]))
        rule = f"read_file({cand_roots[0]})"
        advise(any(f"read_file({r})" in allow for r in cand_roots), "Antigravity (agy) may read this workspace",
               f'add "{rule}" to permissions.allow in {AGY_SETTINGS}')
    if getattr(ws, "is_lane", False):
        ro_issues = worktrees.check_ro_integrity(ws.topdir, ws.lane)
        check(not ro_issues, f"lane '{ws.lane.get('name', '?')}' [ro] worktrees clean and at pinned SHAs",
              "; ".join(ro_issues))
    else:
        lanes = worktrees.summarize_lanes(ws)
        if lanes:
            bad = [l for l in lanes if l.get("broken") or l.get("ro_issues")]
            advise(
                not bad,
                f"lanes: {len(lanes)} active ({', '.join(l['name'] for l in lanes)})",
                "; ".join(f"{l['name']}: {', '.join(l.get('ro_issues') or [l['state']])}" for l in bad),
            )
    for path, limit in rules_files(ws):
        size = os.path.getsize(path)
        check(size <= limit, f"{os.path.relpath(path, ws.topdir)} {size} B (limit {limit})", "keep AGENTS.md lean (engineering process §7)")
    bench_violations = check_bench_inventory_purity(ws)
    if bench_violations is not None:
        check(
            not bench_violations,
            ".muon/bench/bench.yml is pure static inventory (no mutable status/lease keys)",
            f"move mutable keys ({', '.join(bench_violations)}) to .muon/bench/leases.yml via `muon wt lease`",
        )
    active = active_decisions(ws)
    if active is not None:
        advise(active <= DECISIONS_LIMIT, f"governance/decision_log.md {active} active entries (limit {DECISIONS_LIMIT})",
               "fold entries into their home documents and governance/decision_log/<year>.md (governance/decision_log.md)")
    pending = pending_homes(ws)
    if pending is not None:
        stale = [d for d in pending if (date.today() - d).days > PENDING_HOME_DAYS]
        advise(not stale, f"decision log: {len(pending)} entries with a pending home, "
               f"{len(stale)} older than {PENDING_HOME_DAYS} days",
               "land them in their home documents (skill muon-promote; engineering process §4)")
    governance.run_doctor_checks(ws, check, advise)
    return problems == 0


def active_decisions(ws):
    """Number of dated entries in the active decision log, or None without a platform checkout."""
    if not ws.hub:
        return None
    try:
        text = open(os.path.join(ws.hub.abspath, "governance", "decision_log.md"), encoding="utf-8").read()
    except OSError:
        return None
    return len(re.findall(r"^- \d{4}-\d{2}-\d{2}\b", text, re.M))


def pending_homes(ws):
    """Dates of active decision log entries whose home is pending, or None without a platform checkout."""
    if not ws.hub:
        return None
    try:
        text = open(os.path.join(ws.hub.abspath, "governance", "decision_log.md"), encoding="utf-8").read()
    except OSError:
        return None
    return [date.fromisoformat(m) for m in
            re.findall(r"^- (\d{4}-\d{2}-\d{2})\b.*Home:[^\n]*\(pending\)", text, re.M)]


def unlanded_requests(ws):
    """`<iteration>/<id>` of approved, not landed decision requests in completed iterations.

    Reads `## Decision requests` tables (columns `Id`, `Lands in`, `Status`) of the proposals listed
    in work/index.yml; process requests (`Lands in` = `—`) are skipped. None without a work index.
    """
    if not ws.hub:
        return None
    try:
        with open(os.path.join(ws.hub.abspath, "work", "index.yml"), encoding="utf-8") as fh:
            index = yaml.safe_load(fh) or {}
    except OSError:
        return None
    out = []
    for it in index.get("iterations") or []:
        if it.get("status") != "completed" or not it.get("proposal"):
            continue
        try:
            text = open(os.path.join(ws.topdir, it["proposal"]), encoding="utf-8").read()
        except OSError:
            continue
        cols = None
        for line in text.splitlines():
            if not line.startswith("|"):
                cols = None
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if cols is None:
                cols = cells if {"Id", "Lands in", "Status"} <= set(cells) else []
            elif cols and len(cells) == len(cols) and not set(cells[0]) <= set("-: "):
                row = dict(zip(cols, cells))
                if row["Status"].startswith("approved") and row["Lands in"] not in ("", "—", "-"):
                    out.append(f"{it.get('id', '?')}/{row['Id']}")
    return out


def check_bench_inventory_purity(ws):
    """Return list of `<host>.<key>` mutable-state violations in `.muon/bench/bench.yml`, or None if absent."""
    trunk = getattr(ws, "trunk_topdir", ws.topdir)
    bf = os.path.join(trunk, ".muon", "bench", "bench.yml")
    if not os.path.isfile(bf):
        return None
    try:
        with open(bf, encoding="utf-8") as fh:
            doc = yaml.safe_load(fh) or {}
    except (OSError, yaml.YAMLError):
        return ["bench.yml (unreadable YAML)"]
    hosts = doc.get("hosts")
    if not isinstance(hosts, dict):
        return []
    violations = []
    for host_key, info in hosts.items():
        if not isinstance(info, dict):
            continue
        for k in sorted(info.keys()):
            if str(k) in FORBIDDEN_BENCH_HOST_KEYS:
                violations.append(f"{host_key}.{k}")
    return violations


def rules_files(ws):
    hub = ws.hub
    out = []
    if hub and os.path.isfile(os.path.join(hub.abspath, "AGENTS.md")):
        out.append((os.path.join(hub.abspath, "AGENTS.md"), RULES_LIMITS["root"]))
    for r in ws.repos:
        if not (r.is_dev and r.cloned) or r is hub:
            continue
        # The repo's own rules and one level of module rules (e.g. core/daq/AGENTS.md).
        candidates = [os.path.join(r.abspath, "AGENTS.md")] + sorted(
            os.path.join(r.abspath, d, "AGENTS.md") for d in os.listdir(r.abspath)
            if not d.startswith(".") and os.path.isdir(os.path.join(r.abspath, d)))
        out += [(p, RULES_LIMITS["repo"]) for p in candidates if os.path.isfile(p)]
    return out
