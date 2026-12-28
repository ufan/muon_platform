"""Vendor-neutral embedded cross-target build and native board verification (`muon target`).

Reads target profiles from `platform/targets/*.yml`, static hardware wiring from
`<trunk>/.muon/bench/bench.yml` (read-only), and dynamic cross-lane/maintenance leases
from `<trunk>/.muon/bench/leases.yml` (via `worktrees.py`).
"""

import contextlib
import hashlib
import json
import os
import re
import shlex
import subprocess
import tempfile
import yaml

from . import worktrees
from .workspace import WorkspaceError

TARGETS_SUBDIR = "targets"
REQUIRED_PROFILE_KEYS = ("name", "arch", "toolchain_file", "build_host", "repos")

# Installed runtime binaries per repo for fast QEMU `--help` ELF smoke checks.
RUNTIME_SMOKE_BINS = {
    "core": ["muon-pipe", "muon-legacy-convert"],
    "daq": ["muon-daqd", "muon-daq-replayd"],
    "gateway": ["muon-gatewayd"],
    "instrument": [
        "muon-mbusd",
        "muon-domaind",
        "muon-regimed",
        "muon-stationd",
        "muon-piped",
        "muon-telemd",
        "muon-hil-simd",
        "muon-workbench-replayd",
        "muonctl",
    ],
}

# Fixture source subdirectories needed on target board when running native C++ tests.
REPO_TEST_FIXTURE_DIRS = {
    "contracts": ["contracts/system"],
    "backbone": [],
    "core": [
        "legacy/config",
        "testdata/scratch/shentie_v2_replay",
        "contracts/system",
        "core/contracts",
        "core/tests/fixtures",
        "core/configs/conditions",
        "core/configs/topologies",
        "core/configs/qc",
    ],
    "daq": ["daq/tests"],
    "gateway": ["gateway/web"],
    "instrument": [
        "legacy/config",
        "testdata/scratch/shentie_v2_replay",
        "core/contracts",
        "core/configs/conditions",
        "core/configs/topologies",
        "core/configs/qc",
        "contracts/system",
        "daq/tests/fixtures",
        "instrument/config",
        "instrument/hal/tests",
        "instrument/tests",
        "instrument/domains/tests",
        "instrument/regime/tests",
        "instrument/telem_historian/tests",
        "instrument/online_pipe/tests",
    ],
}

REPO_TEST_EMPTY_SRC_DIRS = {
    "contracts": ["contracts/tests"],
    "core": [
        "core/preprocess",
        "core/monitoring",
        "core/conditions",
        "core/calibration",
        "core/qc",
        "core/cli",
    ],
    "instrument": ["instrument"],
}


def _targets_dir(ws):
    return os.path.join(ws.platform_dir, TARGETS_SUBDIR)


def load_targets(ws):
    """Load all `platform/targets/*.yml` profiles as `{name: dict}`."""
    tdir = _targets_dir(ws)
    if not os.path.isdir(tdir):
        return {}
    profiles = {}
    for fname in sorted(os.listdir(tdir)):
        if not (fname.endswith(".yml") or fname.endswith(".yaml")):
            continue
        path = os.path.join(tdir, fname)
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8") as fh:
            doc = yaml.safe_load(fh) or {}
        if not isinstance(doc, dict):
            raise WorkspaceError(f"invalid target profile (expected mapping): {path}")
        missing = [k for k in REQUIRED_PROFILE_KEYS if k not in doc]
        if missing:
            raise WorkspaceError(f"target profile {path} missing required keys: {', '.join(missing)}")
        repos_cfg = doc.get("repos") or {}
        if not isinstance(repos_cfg, dict) or not repos_cfg.get("order") or "deps" not in repos_cfg:
            raise WorkspaceError(f"target profile {path} must define repos.order and repos.deps")
        name = str(doc["name"])
        doc = dict(doc)
        doc["_path"] = path
        profiles[name] = doc
    return profiles


def resolve_target(ws, name=None):
    """Resolve explicit target name, `$MUON_TARGET`, or the single `default: true` profile."""
    profiles = load_targets(ws)
    if not profiles:
        raise WorkspaceError(f"no target profiles found under {_targets_dir(ws)}")
    selected = name or os.environ.get("MUON_TARGET") or None
    if selected:
        if selected not in profiles:
            known = ", ".join(sorted(profiles.keys()))
            raise WorkspaceError(f"unknown target '{selected}' (available: {known})")
        return profiles[selected]
    defaults = [p for p in profiles.values() if p.get("default")]
    if len(defaults) == 1:
        return defaults[0]
    if len(defaults) > 1:
        names = ", ".join(sorted(p["name"] for p in defaults))
        raise WorkspaceError(f"multiple default targets configured ({names}); pass --target")
    known = ", ".join(sorted(profiles.keys()))
    raise WorkspaceError(f"no default target configured (available: {known}); pass --target")


def load_bench_inventory(trunk_topdir):
    """Read static host metadata from `.muon/bench/bench.yml` keyed by both key and `ssh_alias`."""
    bf = os.path.join(trunk_topdir, worktrees.BENCH_FILE)
    if not os.path.isfile(bf):
        return {}
    with open(bf, encoding="utf-8") as fh:
        doc = yaml.safe_load(fh) or {}
    hosts = doc.get("hosts")
    if not isinstance(hosts, dict):
        return {}
    out = {}
    for key, info in hosts.items():
        if not isinstance(info, dict):
            continue
        entry = dict(info)
        canonical = str(entry.get("ssh_alias") or key)
        entry["ssh_alias"] = canonical
        entry["_key"] = str(key)
        out[str(key)] = entry
        out[canonical] = entry
    return out


def current_lease_holder(ws):
    """Return active lane name when inside `.worktrees/<lane>/`, otherwise `'trunk'`."""
    if getattr(ws, "is_lane", False) and isinstance(getattr(ws, "lane", None), dict):
        return str(ws.lane.get("name") or "trunk")
    return "trunk"


def _find_lease_conflict(leases, holder, norm_res):
    for held_res, info in leases.items():
        held_by = (info or {}).get("lane", "?")
        if held_by != holder and worktrees._resources_conflict(norm_res, held_res):
            return held_res, info or {}
    return None, None


def check_lease_available(trunk_topdir, holder, resource):
    """Validate that `resource` has no conflicting lease in `.muon/bench/leases.yml`."""
    norm_res = worktrees.normalize_resource(trunk_topdir, resource)
    leases = worktrees.load_leases(trunk_topdir)
    held_res, info = _find_lease_conflict(leases, holder, norm_res)
    if held_res is not None:
        held_by = info.get("lane", "?")
        since = info.get("since", "?")
        note = info.get("note", "")
        note_txt = f" ({note})" if note else ""
        raise WorkspaceError(
            f"hardware resource '{norm_res}' conflicts with active lease '{held_res}' "
            f"held by '{held_by}' since {since}{note_txt}; release with `muon wt release {held_by}`"
        )
    return norm_res


@contextlib.contextmanager
def transient_lease(trunk_topdir, holder, resource, note="", dry_run=False):
    """Acquire a short-lived lease unless `holder` already holds `resource` (or `dry_run=True`)."""
    norm_res = check_lease_available(trunk_topdir, holder, resource)
    if dry_run:
        yield norm_res
        return
    leases = worktrees.load_leases(trunk_topdir)
    pre_held = norm_res in leases and (leases[norm_res] or {}).get("lane") == holder
    if not pre_held:
        worktrees.acquire_leases(trunk_topdir, holder, [norm_res], note=note)
    try:
        yield norm_res
    finally:
        if not pre_held:
            worktrees.release_leases(trunk_topdir, holder, [norm_res])


def select_verify_board(trunk_topdir, holder, profile, explicit_board=None):
    """Choose verification board: explicit `--board`, caller's existing lease, or primary -> fallback."""
    boards_cfg = profile.get("boards") or {}
    candidates = [str(b) for b in (boards_cfg.get("verify") or [])]
    if explicit_board:
        return check_lease_available(trunk_topdir, holder, explicit_board)
    if not candidates:
        raise WorkspaceError(f"target '{profile['name']}' defines no boards.verify entries")

    leases = worktrees.load_leases(trunk_topdir)
    norm_candidates = [worktrees.normalize_resource(trunk_topdir, b) for b in candidates]

    # Prefer a candidate board already leased by the caller.
    for cand in norm_candidates:
        if cand in leases and (leases[cand] or {}).get("lane") == holder:
            return cand

    # Otherwise select the first candidate without a conflicting lease (primary -> fallback).
    conflicts = []
    for cand in norm_candidates:
        held_res, info = _find_lease_conflict(leases, holder, cand)
        if held_res is None:
            return cand
        held_by = info.get("lane", "?")
        note = info.get("note", "")
        note_txt = f" [{note}]" if note else ""
        conflicts.append(f"{cand} (held by '{held_by}'{note_txt})")

    raise WorkspaceError(
        f"all verification boards for target '{profile['name']}' are currently leased: "
        + "; ".join(conflicts)
    )


def resolve_build_repos(profile, requested_repos=(), include_deps=False, tests_mode=False):
    """Return requested repos (or full stack) sorted in topological order."""
    order = [str(r) for r in profile["repos"]["order"]]
    deps = {str(k): [str(d) for d in (v or [])] for k, v in (profile["repos"].get("deps") or {}).items()}
    known = set(order)

    if not requested_repos:
        selected = [r for r in order if not (tests_mode and r == "ui")]
        return selected

    bad = [r for r in requested_repos if r not in known]
    if bad:
        raise ValueError(f"unknown repo(s) for target '{profile['name']}': {', '.join(bad)} (valid: {', '.join(order)})")

    if tests_mode and "ui" in requested_repos:
        raise ValueError(
            "ui has no cross-test C++ ELF preset; run ui web tests natively via `muon verify ui`"
        )

    chosen = set(requested_repos)
    if include_deps:
        stack = list(chosen)
        while stack:
            cur = stack.pop()
            for dep in deps.get(cur, []):
                if dep not in chosen:
                    chosen.add(dep)
                    stack.append(dep)
    return [r for r in order if r in chosen]


def format_target_list(ws):
    profiles = load_targets(ws)
    if not profiles:
        return "no target profiles found (platform/targets/*.yml)"
    lines = ["targets (platform/targets/):"]
    for name in sorted(profiles.keys()):
        p = profiles[name]
        mark = " (default)" if p.get("default") else ""
        bh = (p.get("build_host") or {}).get("bench_host", "-")
        lines.append(f"  {name:14} arch={p.get('arch', '?'):8} build_host={bh:16}{mark}")
    return "\n".join(lines)


def format_target_info(ws, target_name=None):
    p = resolve_target(ws, target_name)
    tws = worktrees.trunk_workspace(ws)
    inv = load_bench_inventory(tws.topdir)
    leases = worktrees.load_leases(tws.topdir)
    bh = p.get("build_host") or {}
    boards = p.get("boards") or {}

    lines = [
        f"target:      {p['name']}" + (" (default)" if p.get("default") else ""),
        f"description: {p.get('description', '-')}",
        f"arch:        {p.get('arch', '-')}",
        f"toolchain:   {p.get('toolchain_file', '-')}",
        f"build_host:  {bh.get('bench_host', '-')} (lock={bh.get('job_lock', '-')}, root={bh.get('remote_root', '-')})",
        f"repos:       {' -> '.join(p['repos']['order'])}",
        "verify_boards:",
    ]
    for idx, b in enumerate(boards.get("verify") or []):
        role_tag = "primary" if idx == 0 else "fallback"
        meta = inv.get(b) or {}
        mac = meta.get("eth0_mac", "?")
        ip = meta.get("reserved_ip", "?")
        lease_info = leases.get(b)
        lease_txt = f"LEASED by {lease_info.get('lane', '?')}" if lease_info else "free"
        lines.append(f"  - {b:18} ({role_tag:8}) ip={ip:15} mac={mac:17} [{lease_txt}]")
    return "\n".join(lines)


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _run_cmd(cmd, *, runner=subprocess.run, capture=False, check=True, env=None, input_text=None):
    kwargs = {"text": True}
    if capture:
        kwargs["capture_output"] = True
    if env is not None:
        kwargs["env"] = env
    if input_text is not None:
        kwargs["input"] = input_text
    res = runner(cmd, **kwargs)
    if check and res.returncode != 0:
        detail = ""
        if capture:
            detail = (res.stderr or res.stdout or "").strip()
        msg = f"command failed (exit {res.returncode}): {' '.join(shlex.quote(str(x)) for x in cmd)}"
        if detail:
            msg += f"\n{detail}"
        raise RuntimeError(msg)
    return res


def _build_remote_script(profile, build_repos, *, tests=False, clean=False):
    bh = profile["build_host"]
    sdk_bin = bh["sdk_bin_dir"]
    sdk_sysroot = bh["sdk_sysroot"]
    host_py = bh.get("host_python3") or "/usr/bin/python3"
    remote_root = bh["remote_root"]
    bind_root = bh.get("bind_root") or remote_root
    extra_sub = bh.get("extra_sysroot_subdir") or "sysroot"
    pregen_sub = bh.get("pregen_subdir") or "host-pregen"
    bld_sub = bh["test_build_subdir"] if tests else bh["runtime_build_subdir"]
    preset = "cross-test" if tests else "cross"
    qemu_bin = bh.get("qemu_binary") or ""

    lines = [
        "#!/usr/bin/env bash",
        "set -euo pipefail",
        f"export PATH={shlex.quote(sdk_bin)}:$PATH",
        f"export MUON_TARGET={shlex.quote(profile['name'])}",
        f"export MUON_HOST_PYTHON3={shlex.quote(host_py)}",
        f"if [[ -d {shlex.quote(bind_root)} ]]; then ROOT={shlex.quote(bind_root)}; else ROOT={shlex.quote(remote_root)}; fi",
        'SRC="$ROOT/src"',
        f'BLD="$ROOT/{bld_sub}"',
        f'EXTRA="$ROOT/{extra_sub}"',
        f'PREGEN="$ROOT/{pregen_sub}"',
        f'SYSROOT={shlex.quote(sdk_sysroot)}',
        'export MUON_TARGET_EXTRA_SYSROOT="$EXTRA"',
        'export MUON_CODEGEN_PREGENERATED_DIR="$PREGEN"',
        'NPROC="$(nproc)"',
        'mkdir -p "$BLD" "$EXTRA"',
        "",
        "build_repo() {",
        '  local repo="$1"; shift',
        '  local repo_src="$SRC/$repo"',
        '  local repo_bld="$BLD/$repo"',
        '  echo ">>> [$repo] preset=' + preset + ' dir=$repo_bld"',
    ]
    if clean:
        lines.append('  rm -rf "$repo_bld"')
    else:
        # Auto-heal stale CMakeCache if source path moved (e.g. remote_root vs bind_root).
        lines.extend([
            '  if [[ -f "$repo_bld/CMakeCache.txt" ]] && ! grep -q "^CMAKE_HOME_DIRECTORY:INTERNAL=${repo_src}$" "$repo_bld/CMakeCache.txt"; then',
            '    echo "    (source path changed; resetting stale CMakeCache in $repo_bld)"',
            '    rm -rf "$repo_bld"',
            '  fi',
        ])
    lines.extend([
        '  case "$repo" in',
        '    contracts) rm -f "$EXTRA"/usr/lib*/libmuon_contracts_* ;;',
        '    backbone)  rm -f "$EXTRA"/usr/lib*/libmuon_backbone* "$EXTRA"/usr/include/muon/backbone/rpc.hh "$EXTRA"/usr/include/muon/backbone/slab_store.hh ;;',
        '    core)      rm -f "$EXTRA"/usr/lib*/libmuon_core_* ;;',
        '    daq)       rm -f "$EXTRA"/usr/lib*/libmuon_daq* "$EXTRA"/usr/bin/muon_daqd "$EXTRA"/usr/bin/muon_replay "$EXTRA"/usr/bin/muon_daqctl ;;',
        '    gateway)   rm -f "$EXTRA"/usr/lib*/libmuon_gateway* "$EXTRA"/usr/bin/muon_gatewayd "$EXTRA"/usr/bin/muon_gwctl ;;',
        '    instrument)',
        '      rm -f "$EXTRA"/usr/lib*/libmuon_instrument* "$EXTRA"/usr/lib*/libmuon_hal* \\',
        '            "$EXTRA"/usr/lib*/libmuon_domains* "$EXTRA"/usr/lib*/libmuon_online_pipe* \\',
        '            "$EXTRA"/usr/lib*/libmuon_config_service* "$EXTRA"/usr/lib*/libmuon_telem_* \\',
        '            "$EXTRA"/usr/lib*/libmuon_workbench_replay* "$EXTRA"/usr/bin/muon_*',
        '      rm -rf "$EXTRA"/usr/include/muon/telem_tap "$EXTRA"/usr/lib*/python',
        '      ;;',
        '  esac',
        f'  cmake -S "$repo_src" -B "$repo_bld" --preset {shlex.quote(preset)} \\',
        '    -DMUON_VENDOR_DIR="$SRC/platform/third_party" \\',
        '    "$@"',
        '  cmake --build "$repo_bld" --parallel "$NPROC"',
        '  DESTDIR="$EXTRA" cmake --install "$repo_bld"',
        "}",
        "",
    ])

    for repo in build_repos:
        if repo == "ui":
            lines.extend([
                'if [[ -f "$SRC/ui/web/package-lock.json" ]]; then',
                '  _ui_lock_sha="$(sha256sum "$SRC/ui/web/package-lock.json" | awk \'{print $1}\')"',
                '  _ui_prev_sha="$(cat "$SRC/ui/web/node_modules/.muon_lock_sha256" 2>/dev/null || true)"',
                '  if [[ "${_ui_lock_sha}" != "${_ui_prev_sha}" ]]; then',
                '    echo ">>> [ui] refreshing web/node_modules (package-lock.json changed)"',
                '    (cd "$SRC/ui/web" && npm ci --prefer-offline --no-audit --no-fund)',
                '    printf "%s\\n" "${_ui_lock_sha}" > "$SRC/ui/web/node_modules/.muon_lock_sha256"',
                '  fi',
                'fi',
            ])
        extra_args = []
        if repo == "gateway":
            if tests:
                extra_args = [
                    '-DMUON_CONTRACTS_DESCRIPTOR_DIR="$EXTRA/usr/share/muon_contracts/contracts.d"',
                    '-DMUON_CONTRACTS_DESCRIPTOR_FILE="$EXTRA/usr/share/muon_contracts/contracts.pb.bin"',
                ]
            else:
                extra_args = [
                    "-DMUON_CONTRACTS_DESCRIPTOR_DIR=/usr/share/muon_contracts/contracts.d",
                    "-DMUON_CONTRACTS_DESCRIPTOR_FILE=/usr/share/muon_contracts/contracts.pb.bin",
                ]
        arg_str = (" " + " ".join(extra_args)) if extra_args else ""
        lines.append(f"build_repo {shlex.quote(repo)}{arg_str}")

    if "contracts" in build_repos:
        lines.extend([
            "",
            'if grep -qE "commsdsl2comms|bin/protoc" "$BLD/contracts/build.ninja"; then',
            '  echo "ERROR: contracts/build.ninja invokes host codegen on build VM!" >&2',
            "  exit 1",
            "fi",
            'echo "OK: pregen verified (zero commsdsl2comms/protoc invocations in contracts/build.ninja)"',
        ])

    if not tests and qemu_bin:
        smoke_bins = []
        for repo in build_repos:
            smoke_bins.extend(RUNTIME_SMOKE_BINS.get(repo, []))
        if smoke_bins:
            lines.extend([
                "",
                'QEMU_LD="$EXTRA/usr/lib:$SYSROOT/usr/lib:$SYSROOT/lib"',
                f'if command -v {shlex.quote(qemu_bin)} >/dev/null 2>&1; then',
            ])
            for b in smoke_bins:
                lines.append(
                    f'  {shlex.quote(qemu_bin)} -L "$SYSROOT" -E LD_LIBRARY_PATH="$QEMU_LD" '
                    f'"$EXTRA/usr/bin/{b}" --help >/dev/null'
                )
            lines.append('  echo "OK: qemu --help smoke passed for: ' + " ".join(smoke_bins) + '"')
            lines.append("fi")

    if not tests and "ui" in build_repos:
        lines.extend([
            "",
            'for app in monitor operator workbench lab assets; do',
            '  if [[ ! -d "$EXTRA/usr/share/muon_gateway/web/$app" ]]; then',
            '    echo "ERROR: missing staged ui web dir: $EXTRA/usr/share/muon_gateway/web/$app" >&2',
            "    exit 1",
            "  fi",
            "done",
            'echo "OK: ui web dirs verified (monitor operator workbench lab assets)"',
        ])

    lines.append('echo "MUON_TARGET_BUILD_OK"')
    return "\n".join(lines) + "\n"


def _run_remote_job(build_host, job_runner, job_lock, job_name, script_text, *, runner=subprocess.run, log=print):
    """Upload and execute a bash script on `build_host` via `run-job.sh` with `--lock <job_lock> --wait-lock`."""
    remote_script = f"/tmp/{job_name}-{os.getpid()}.sh"
    _run_cmd(
        ["ssh", build_host, f"cat > {shlex.quote(remote_script)} && chmod 700 {shlex.quote(remote_script)}"],
        runner=runner,
        input_text=script_text,
    )
    try:
        start_cmd = (
            f"{shlex.quote(job_runner)} start "
            f"--name {shlex.quote(job_name)} "
            f"--lock {shlex.quote(job_lock)} --wait-lock "
            f"-- bash {shlex.quote(remote_script)}"
        )
        res = _run_cmd(["ssh", build_host, start_cmd], runner=runner, capture=True)
        unit = (res.stdout or "").strip().splitlines()[-1].strip()
        log(f"  remote job started on {build_host}: {unit} (lock={job_lock})")
        wait_res = _run_cmd(
            ["ssh", build_host, f"{shlex.quote(job_runner)} wait {shlex.quote(unit)}"],
            runner=runner,
            capture=True,
            check=False,
        )
        logs_res = _run_cmd(
            ["ssh", build_host, f"{shlex.quote(job_runner)} logs {shlex.quote(unit)} -n 200 --raw"],
            runner=runner,
            capture=True,
            check=False,
        )
        if logs_res.stdout:
            for line in logs_res.stdout.rstrip().splitlines():
                log(f"    | {line}")
        if wait_res.returncode != 0:
            raise RuntimeError(
                f"remote build job {unit} on {build_host} failed (exit {wait_res.returncode})"
            )
        return unit, logs_res.stdout or ""
    finally:
        _run_cmd(["ssh", build_host, f"rm -f {shlex.quote(remote_script)}"], runner=runner, check=False)


def target_build(
    ws,
    target_name=None,
    repos=(),
    *,
    tests=False,
    include_deps=False,
    clean=False,
    dry_run=False,
    log=print,
    runner=subprocess.run,
):
    """Cross-compile selected repos (or full stack) on the target's dedicated build host."""
    profile = resolve_target(ws, target_name)
    tws = worktrees.trunk_workspace(ws)
    holder = current_lease_holder(ws)
    bh = profile["build_host"]
    build_host = bh["bench_host"]
    job_lock = bh.get("job_lock") or "muon-cross"
    lock_resource = f"{build_host}:{job_lock}"

    build_repos = resolve_build_repos(profile, repos, include_deps=include_deps, tests_mode=tests)
    sync_repos = list(dict.fromkeys(["platform", "contracts", *build_repos]))
    preset = "cross-test" if tests else "cross"

    log(
        f"muon target build: target={profile['name']} preset={preset} "
        f"host={build_host} holder={holder} repos={','.join(build_repos)}"
    )

    with transient_lease(
        tws.topdir,
        holder,
        lock_resource,
        note=f"muon target build ({profile['name']}/{preset})",
        dry_run=dry_run,
    ):
        if dry_run:
            log(f"  [dry-run] lease check ok ({lock_resource}); sync={','.join(sync_repos)}; build={','.join(build_repos)}")
            return {"target": profile["name"], "preset": preset, "repos": build_repos, "dry_run": True}

        # 1. Local host codegen pregen
        pregen_script = os.path.join(ws.topdir, profile["codegen"]["pregen_script"])
        pregen_dir = os.path.join(ws.topdir, "build", f"host-pregen-{profile['name']}")
        os.makedirs(pregen_dir, exist_ok=True)
        log(f"  pre-generating host codegen -> {pregen_dir}")
        _run_cmd(["bash", pregen_script, pregen_dir], runner=runner)

        # 2. Per-repo rsync (NEVER rsync --delete on <remote_root>/src/ as a whole!)
        remote_root = bh["remote_root"]
        pregen_sub = bh.get("pregen_subdir") or "host-pregen"
        mkdir_dirs = " ".join(
            shlex.quote(f"{remote_root}/src/{r}") for r in sync_repos
        ) + " " + shlex.quote(f"{remote_root}/{pregen_sub}")
        _run_cmd(["ssh", build_host, f"mkdir -p {mkdir_dirs}"], runner=runner)

        for r in sync_repos:
            local_dir = os.path.join(ws.topdir, r)
            if not os.path.isdir(local_dir):
                raise WorkspaceError(f"repository directory missing in workspace: {local_dir}")
            log(f"  syncing {r} -> {build_host}:{remote_root}/src/{r}/")
            _run_cmd(
                [
                    "rsync", "-az", "--delete",
                    "--exclude=/.git",
                    "--exclude=/build",
                    "--exclude=/build/*",
                    "--exclude=/build-*",
                    "--filter=P /web/node_modules/",
                    "--filter=P /web/dist/",
                    "--exclude=/web/node_modules/",
                    "--exclude=/web/dist/",
                    f"{local_dir}/",
                    f"{build_host}:{remote_root}/src/{r}/",
                ],
                runner=runner,
            )

        log(f"  syncing host-pregen -> {build_host}:{remote_root}/{pregen_sub}/")
        _run_cmd(
            ["rsync", "-az", "--delete", f"{pregen_dir}/", f"{build_host}:{remote_root}/{pregen_sub}/"],
            runner=runner,
        )

        # 3. Execute incremental Ninja build on build_host via run-job.sh
        script_text = _build_remote_script(profile, build_repos, tests=tests, clean=clean)
        job_name = f"muon-{profile['name']}-{preset}"
        unit, logs = _run_remote_job(
            build_host, bh["job_runner"], job_lock, job_name, script_text, runner=runner, log=log
        )
        return {"target": profile["name"], "preset": preset, "repos": build_repos, "unit": unit, "logs": logs}


def verify_board_identity(board_alias, expected_mac, *, runner=subprocess.run):
    """Verify live target board `/sys/class/net/eth0/address` strictly matches `bench.yml`."""
    if not expected_mac:
        raise WorkspaceError(
            f"board '{board_alias}' has no eth0_mac in .muon/bench/bench.yml; refusing to deploy"
        )
    res = _run_cmd(["ssh", board_alias, "cat /sys/class/net/eth0/address"], runner=runner, capture=True)
    actual_mac = (res.stdout or "").strip().lower()
    exp = expected_mac.strip().lower()
    if actual_mac != exp:
        raise RuntimeError(
            f"board identity mismatch on '{board_alias}': expected eth0 MAC {exp}, got '{actual_mac}'"
        )
    return actual_mac


def verify_three_way_sha256(vm_sha, host_sha, board_sha, *, label="bundle"):
    """Fail closed if VM, workstation, and target board SHA-256 digests do not match verbatim."""
    v = (vm_sha or "").strip().lower()
    h = (host_sha or "").strip().lower()
    b = (board_sha or "").strip().lower()
    if not (v and v == h == b):
        raise RuntimeError(
            f"3-way SHA-256 mismatch for {label}: vm={v or '?'} workstation={h or '?'} board={b or '?'}"
        )
    return v


def _stage_and_discover_tests_script(profile, test_repos, bundle_path, test_filter=None):
    bh = profile["build_host"]
    sdk_bin = bh["sdk_bin_dir"]
    remote_root = bh["remote_root"]
    bind_root = bh.get("bind_root") or remote_root
    extra_sub = bh.get("extra_sysroot_subdir") or "sysroot"
    bld_sub = bh["test_build_subdir"]

    fixture_dirs = []
    empty_dirs = []
    for r in test_repos:
        for d in REPO_TEST_FIXTURE_DIRS.get(r, []):
            if d not in fixture_dirs:
                fixture_dirs.append(d)
        for d in REPO_TEST_EMPTY_SRC_DIRS.get(r, []):
            if d not in empty_dirs:
                empty_dirs.append(d)

    py_payload = {
        "sdk_bin": sdk_bin,
        "root": bind_root if bind_root else remote_root,
        "fallback_root": remote_root,
        "extra_sub": extra_sub,
        "bld_sub": bld_sub,
        "test_repos": test_repos,
        "fixture_dirs": fixture_dirs,
        "empty_dirs": empty_dirs,
        "bundle_path": bundle_path,
        "test_filter": test_filter or "",
    }
    encoded = json.dumps(py_payload)

    return f"""#!/usr/bin/env python3
import hashlib, json, os, re, shutil, subprocess, sys, tarfile, tempfile

cfg = json.loads({encoded!r})
root = cfg["root"] if os.path.isdir(cfg["root"]) else cfg["fallback_root"]
src = os.path.join(root, "src")
bld = os.path.join(root, cfg["bld_sub"])
extra = os.path.join(root, cfg["extra_sub"])
sdk_bin = cfg["sdk_bin"]
ctest_bin = os.path.join(sdk_bin, "ctest")
strip_bin = None
for cand in ("aarch64-buildroot-linux-gnu-strip", "aarch64-none-linux-gnu-strip", "strip"):
    p = os.path.join(sdk_bin, cand)
    if os.path.isfile(p) and os.access(p, os.X_OK):
        strip_bin = p
        break

def is_target_elf(path):
    if not os.path.isfile(path) or os.path.islink(path):
        return False
    out = subprocess.check_output(["/usr/bin/file", "-b", path], text=True)
    return "ELF 64-bit" in out and ("ARM aarch64" in out or "aarch64" in out)

flt = re.compile(cfg["test_filter"]) if cfg["test_filter"] else None
discovered = []
for repo in cfg["test_repos"]:
    repo_bld = os.path.join(bld, repo)
    if not os.path.isdir(repo_bld):
        raise RuntimeError(f"missing test build dir: {{repo_bld}}")
    raw = subprocess.check_output([ctest_bin, "--test-dir", repo_bld, "--show-only=json-v1"], text=True)
    doc = json.loads(raw)
    for t in doc.get("tests") or []:
        tname = t.get("name", "")
        cmd = t.get("command") or []
        if not cmd:
            continue
        exe = cmd[0]
        if not exe.startswith(repo_bld) or not is_target_elf(exe):
            continue
        if flt and not flt.search(tname):
            continue
        props = {{p["name"]: p["value"] for p in (t.get("properties") or []) if "name" in p}}
        discovered.append({{
            "repo": repo,
            "name": tname,
            "command": cmd,
            "working_directory": props.get("WORKING_DIRECTORY", repo_bld),
            "environment": props.get("ENVIRONMENT") or [],
        }})

stage = tempfile.mkdtemp(prefix="muon-target-stage-")
try:
    for sub in ("sysroot/usr/bin", "sysroot/usr/lib", "sysroot/usr/share"):
        os.makedirs(os.path.join(stage, sub), exist_ok=True)

    # 1. Runtime sysroot libs, bins, and share dirs
    extra_lib = os.path.join(extra, "usr", "lib")
    if os.path.isdir(extra_lib):
        for fn in os.listdir(extra_lib):
            if ".so" in fn:
                sp = os.path.join(extra_lib, fn)
                dp = os.path.join(stage, "sysroot", "usr", "lib", fn)
                if os.path.islink(sp):
                    os.symlink(os.readlink(sp), dp)
                elif os.path.isfile(sp):
                    shutil.copy2(sp, dp)
    extra_bin = os.path.join(extra, "usr", "bin")
    if os.path.isdir(extra_bin):
        for fn in os.listdir(extra_bin):
            sp = os.path.join(extra_bin, fn)
            dp = os.path.join(stage, "sysroot", "usr", "bin", fn)
            if os.path.islink(sp):
                os.symlink(os.readlink(sp), dp)
            elif os.path.isfile(sp):
                shutil.copy2(sp, dp)
    for sdir in ("muon_contracts", "muon_core", "muon_gateway"):
        sp = os.path.join(extra, "usr", "share", sdir)
        if os.path.isdir(sp):
            shutil.copytree(sp, os.path.join(stage, "sysroot", "usr", "share", sdir), symlinks=True)

    # 2. Target ELF executables & shared libs under test-build/<repo>
    for repo in cfg["test_repos"]:
        repo_bld = os.path.join(bld, repo)
        for cur, dirs, files in os.walk(repo_bld):
            dirs[:] = [d for d in dirs if d not in ("CMakeFiles", "_deps")]
            for fn in files:
                sp = os.path.join(cur, fn)
                rel = os.path.relpath(sp, bld)
                keep = (".so" in fn) or (os.access(sp, os.X_OK) and is_target_elf(sp))
                if not keep:
                    continue
                dp = os.path.join(stage, cfg["bld_sub"], rel)
                os.makedirs(os.path.dirname(dp), exist_ok=True)
                if os.path.islink(sp):
                    os.symlink(os.readlink(sp), dp)
                else:
                    shutil.copy2(sp, dp)
    for extra_rel in ("contracts/contracts.pb.bin", "contracts/contracts.d"):
        sp = os.path.join(bld, extra_rel)
        dp = os.path.join(stage, cfg["bld_sub"], extra_rel)
        if os.path.isdir(sp):
            shutil.copytree(sp, dp, symlinks=True)
        elif os.path.isfile(sp):
            os.makedirs(os.path.dirname(dp), exist_ok=True)
            shutil.copy2(sp, dp)

    # 3. Fixture directories under src/
    for rel in cfg["fixture_dirs"]:
        sp = os.path.join(src, rel)
        if os.path.isdir(sp):
            shutil.copytree(
                sp,
                os.path.join(stage, "src", rel),
                symlinks=True,
                dirs_exist_ok=True,
                ignore=shutil.ignore_patterns("*.ipc", "*.sock"),
            )
        elif os.path.isfile(sp):
            dp = os.path.join(stage, "src", rel)
            os.makedirs(os.path.dirname(dp), exist_ok=True)
            shutil.copy2(sp, dp)
    for rel in cfg["empty_dirs"]:
        os.makedirs(os.path.join(stage, "src", rel), exist_ok=True)

    # 4. Strip staged copies only
    if strip_bin:
        for cur, _, files in os.walk(stage):
            for fn in files:
                fp = os.path.join(cur, fn)
                if is_target_elf(fp):
                    subprocess.run([strip_bin, "--strip-unneeded", fp], check=False)

    # 5. Pack bundle and emit manifest + SHA-256
    bundle = cfg["bundle_path"]
    with tarfile.open(bundle, "w:gz") as tf:
        for entry in sorted(os.listdir(stage)):
            tf.add(os.path.join(stage, entry), arcname=entry)

    h = hashlib.sha256()
    with open(bundle, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    print(json.dumps({{"bundle_sha256": h.hexdigest(), "tests": discovered}}))
finally:
    shutil.rmtree(stage, ignore_errors=True)
"""


def target_test(
    ws,
    target_name=None,
    repos=(),
    *,
    board=None,
    include_deps=False,
    clean=False,
    keep_remote=False,
    test_filter=None,
    dry_run=False,
    log=print,
    runner=subprocess.run,
):
    """Cross-build test binaries and execute them natively on a verified target board."""
    profile = resolve_target(ws, target_name)
    tws = worktrees.trunk_workspace(ws)
    holder = current_lease_holder(ws)
    bh = profile["build_host"]
    build_host = bh["bench_host"]
    job_lock = bh.get("job_lock") or "muon-cross"
    lock_resource = f"{build_host}:{job_lock}"
    stage_dir = (profile.get("boards") or {}).get("remote_stage_dir") or bh.get("bind_root") or "/tmp/muon-arm64"

    test_repos = resolve_build_repos(profile, repos, include_deps=include_deps, tests_mode=True)
    selected_board = select_verify_board(tws.topdir, holder, profile, explicit_board=board)
    inv = load_bench_inventory(tws.topdir)
    board_meta = inv.get(selected_board) or {}
    expected_mac = board_meta.get("eth0_mac")

    log(
        f"muon target test: target={profile['name']} board={selected_board} "
        f"holder={holder} repos={','.join(test_repos)}"
    )

    with transient_lease(
        tws.topdir, holder, lock_resource, note=f"muon target test build ({profile['name']})", dry_run=dry_run
    ), transient_lease(
        tws.topdir, holder, selected_board, note=f"muon target test ({profile['name']})", dry_run=dry_run
    ):
        if dry_run:
            log(
                f"  [dry-run] selected board={selected_board} (expected mac={expected_mac or '?'}); "
                f"repos={','.join(test_repos)}"
            )
            return {
                "target": profile["name"],
                "board": selected_board,
                "expected_mac": expected_mac,
                "repos": test_repos,
                "dry_run": True,
            }

        # 1. Verify board identity BEFORE spending time building/transferring
        actual_mac = verify_board_identity(selected_board, expected_mac, runner=runner)
        log(f"  board identity verified: {selected_board} eth0={actual_mac}")

        # 2. Build cross-test binaries on build_host
        target_build(
            ws,
            target_name=profile["name"],
            repos=test_repos,
            tests=True,
            include_deps=False,
            clean=clean,
            dry_run=False,
            log=log,
            runner=runner,
        )

        # 3. Discover CTest ELFs and stage stripped bundle on build_host
        vm_bundle = f"/tmp/muon-target-test-{holder}-{os.getpid()}.tar.gz"
        local_bundle = os.path.join(tempfile.gettempdir(), f"muon-target-test-{holder}-{os.getpid()}.tar.gz")
        board_bundle = "/tmp/muon-target-test.tar.gz"
        stage_script = _stage_and_discover_tests_script(profile, test_repos, vm_bundle, test_filter=test_filter)

        try:
            res = _run_cmd(
                ["ssh", build_host, "python3 -"],
                runner=runner,
                capture=True,
                input_text=stage_script,
            )
            manifest = json.loads((res.stdout or "").strip().splitlines()[-1])
            vm_sha = manifest["bundle_sha256"]
            tests = manifest["tests"]
            if not tests:
                raise RuntimeError(f"no runnable target ELF tests discovered for repos: {', '.join(test_repos)}")
            log(f"  staged {len(tests)} native target test(s) on {build_host} (sha256={vm_sha[:16]}...)")

            # 4. Transfer VM -> workstation -> board with 3-way SHA-256 verification
            _run_cmd(["scp", "-q", f"{build_host}:{vm_bundle}", local_bundle], runner=runner)
            host_sha = _sha256_file(local_bundle)
            _run_cmd(["scp", "-q", local_bundle, f"{selected_board}:{board_bundle}"], runner=runner)
            board_sha_res = _run_cmd(
                ["ssh", selected_board, f"sha256sum {shlex.quote(board_bundle)} | awk '{{print $1}}'"],
                runner=runner,
                capture=True,
            )
            board_sha = (board_sha_res.stdout or "").strip()
            verify_three_way_sha256(vm_sha, host_sha, board_sha, label=board_bundle)
            log(f"  3-way SHA-256 verified (vm == workstation == {selected_board}: {vm_sha[:16]}...)")

            # 5. Extract and run each discovered test natively on the target board
            _run_cmd(
                [
                    "ssh",
                    selected_board,
                    f"rm -rf {shlex.quote(stage_dir)} && mkdir -p {shlex.quote(stage_dir)} "
                    f"&& tar -xzf {shlex.quote(board_bundle)} -C {shlex.quote(stage_dir)} "
                    f"&& rm -f {shlex.quote(board_bundle)}",
                ],
                runner=runner,
            )

            passed = 0
            failed = []
            for t in tests:
                tname = f"{t['repo']}:{t['name']}"
                workdir = t.get("working_directory") or stage_dir
                env_parts = [
                    f"PATH={shlex.quote(stage_dir + '/sysroot/usr/bin')}:\"$PATH\"",
                    f"LD_LIBRARY_PATH={shlex.quote(stage_dir + '/sysroot/usr/lib')}",
                ]
                for kv in t.get("environment") or []:
                    if "=" in kv:
                        k, v = kv.split("=", 1)
                        env_parts.append(f"{k}={shlex.quote(v)}")
                cmd_str = " ".join(shlex.quote(a) for a in t["command"])
                remote_cmd = f"mkdir -p {shlex.quote(workdir)} && cd {shlex.quote(workdir)} && {' '.join(env_parts)} {cmd_str}"
                tres = _run_cmd(["ssh", selected_board, remote_cmd], runner=runner, capture=True, check=False)
                if tres.returncode == 0:
                    passed += 1
                    log(f"  [PASS] {tname}")
                else:
                    failed.append((tname, tres.returncode, (tres.stderr or tres.stdout or "").strip()))
                    log(f"  [FAIL] {tname} (exit {tres.returncode})")
                    if tres.stdout:
                        log(f"         stdout: {tres.stdout.strip()[-400:]}")
                    if tres.stderr:
                        log(f"         stderr: {tres.stderr.strip()[-400:]}")

            if failed:
                names = ", ".join(f"{n}(rc={rc})" for n, rc, _ in failed)
                raise RuntimeError(
                    f"native target tests failed on {selected_board}: {passed}/{len(tests)} passed; failed: {names}"
                )
            log(f"  native target tests passed on {selected_board}: {passed}/{len(tests)}")
            return {
                "target": profile["name"],
                "board": selected_board,
                "mac": actual_mac,
                "sha256": vm_sha,
                "passed": passed,
                "total": len(tests),
            }
        finally:
            if os.path.exists(local_bundle):
                try:
                    os.unlink(local_bundle)
                except OSError:
                    pass
            _run_cmd(["ssh", build_host, f"rm -f {shlex.quote(vm_bundle)}"], runner=runner, check=False)
            if not keep_remote:
                _run_cmd(
                    ["ssh", selected_board, f"rm -rf {shlex.quote(stage_dir)} {shlex.quote(board_bundle)}"],
                    runner=runner,
                    check=False,
                )
