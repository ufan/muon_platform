"""Remote x86_64 build/sanitizer verification (`muon verify --remote`) and local resource throttling.

Reuses static host inventory from `.muon/bench/bench.yml` (default key `jw_x86_verify` /
alias `jw-x86-verify`), dynamic leases from `.muon/bench/leases.yml` (via `target.transient_lease`),
and persistent `systemd-run --user` + `flock` jobs (`run-job.sh`) inside the dedicated KVM VM.
"""

import os
import shlex
import subprocess

from . import target, worktrees
from .workspace import WorkspaceError

DEFAULT_REMOTE_HOST = "jw-x86-verify"
VALID_PRESETS = ("dev", "release", "asan", "tsan")
LOCAL_PRESETS = (*VALID_PRESETS, "workstation-full")

# Topological order and dependency edges for native C++ / web product repositories.
NATIVE_REPO_ORDER = ("contracts", "backbone", "core", "daq", "gateway", "instrument", "ui")
NATIVE_REPO_DEPS = {
    "contracts": (),
    "backbone": ("contracts",),
    "core": ("contracts",),
    "daq": ("contracts", "backbone"),
    "gateway": ("contracts", "backbone"),
    "instrument": ("contracts", "backbone", "core", "daq"),
    "ui": ("contracts", "backbone", "core", "instrument"),
}

# Lightweight workspace fixtures synced when verifying repos that consume them.
REPO_FIXTURES = {
    "contracts": (),
    "backbone": (),
    "core": ("legacy/config", "testdata/scratch/shentie_v2_replay"),
    "daq": ("testdata/golden/fx3-gen1-raw",),
    "gateway": (),
    "instrument": ("legacy/config", "testdata/scratch/shentie_v2_replay", "core/configs", "daq/tests/fixtures"),
    "ui": (),
}

# Non-blocking default timeouts / parallelism tuned for 10 vCPU / 24 GiB guest VM.
REMOTE_DEFAULT_BUILD_JOBS = {"dev": 10, "release": 10, "asan": 8, "tsan": 8}
REMOTE_DEFAULT_TEST_JOBS = {"dev": 8, "release": 8, "asan": 4, "tsan": 2}


def read_mem_available_gib(meminfo_path="/proc/meminfo"):
    """Read Linux MemAvailable in GiB, or return None if unavailable."""
    try:
        with open(meminfo_path, encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("MemAvailable:"):
                    parts = line.split()
                    if len(parts) >= 2:
                        return int(parts[1]) / (1024.0 * 1024.0)
    except (OSError, ValueError):
        return None
    return None


def compute_safe_local_jobs(preset="dev", avail_gib=None, cpu_count=None):
    """Return `(build_jobs, ctest_jobs)` bounded to prevent desktop swap thrashing."""
    if avail_gib is None:
        avail_gib = read_mem_available_gib()
    cpus = cpu_count if cpu_count is not None else (os.cpu_count() or 4)
    if avail_gib is None:
        if preset in ("asan", "tsan"):
            return max(1, min(4, cpus)), max(1, min(2, cpus))
        return max(1, min(8, cpus)), max(1, min(4, cpus))
    if preset in ("asan", "tsan"):
        build_j = max(1, min(6, cpus, int(avail_gib // 4)))
        test_j = max(1, min(4, cpus, int(avail_gib // 6)))
        return build_j, test_j
    build_j = max(2, min(12, cpus, int(avail_gib // 2)))
    test_j = max(1, min(8, cpus, int(avail_gib // 3)))
    return build_j, test_j


def resolve_remote_host(trunk_topdir, host_alias=None):
    """Resolve static host entry from `.muon/bench/bench.yml`."""
    inv = target.load_bench_inventory(trunk_topdir)
    key = host_alias or DEFAULT_REMOTE_HOST
    entry = inv.get(key)
    if entry is None:
        raise WorkspaceError(
            f"remote verification host '{key}' not found in .muon/bench/bench.yml "
            f"(configure jw_x86_verify / ssh_alias: {DEFAULT_REMOTE_HOST})"
        )
    if not entry.get("remote_root") or not entry.get("job_runner"):
        raise WorkspaceError(
            f"host '{key}' in .muon/bench/bench.yml must define remote_root and job_runner"
        )
    return entry


def resolve_remote_repos(requested_repos=(), include_deps=False):
    """Return `(build_repos, sync_repos)` in topological order.

    Always includes `platform` and upstream sibling repos in `sync_repos` so CMake's
    native sibling-staging logic (`../contracts`, `../backbone`, `../core`, `../daq`) works.
    """
    known = set(NATIVE_REPO_ORDER)
    if not requested_repos:
        build_repos = list(NATIVE_REPO_ORDER)
    else:
        bad = [r for r in requested_repos if r not in known]
        if bad:
            raise ValueError(
                f"repo(s) not supported by remote x86_64 C++/web verify: {', '.join(bad)} "
                f"(valid: {', '.join(NATIVE_REPO_ORDER)}; run platform/testdata locally)"
            )
        chosen = set(requested_repos)
        if include_deps:
            stack = list(chosen)
            while stack:
                cur = stack.pop()
                for dep in NATIVE_REPO_DEPS.get(cur, ()):
                    if dep not in chosen:
                        chosen.add(dep)
                        stack.append(dep)
        build_repos = [r for r in NATIVE_REPO_ORDER if r in chosen]

    sync_set = {"platform"}
    stack = list(build_repos)
    while stack:
        cur = stack.pop()
        if cur not in sync_set:
            sync_set.add(cur)
            for dep in NATIVE_REPO_DEPS.get(cur, ()):
                stack.append(dep)
    sync_repos = ["platform", *[r for r in NATIVE_REPO_ORDER if r in sync_set]]
    return build_repos, sync_repos


def build_sanitizer_env(preset, remote_src_dir, *, suppressions=True):
    """Build sanitizer runtime env dict referencing tracked third-party suppression files."""
    if preset not in ("asan", "tsan"):
        return {}
    supp_dir = f"{remote_src_dir}/platform/cmake/sanitizers"
    if preset == "asan":
        asan_opts = ["halt_on_error=1", "check_initialization_order=1"]
        ubsan_opts = ["print_stacktrace=1"]
        lsan_opts = ["print_suppressions=0"]
        if suppressions:
            ubsan_opts.append(f"suppressions={supp_dir}/ubsan.supp")
            lsan_opts.append(f"suppressions={supp_dir}/lsan.supp")
        return {
            "ASAN_OPTIONS": ":".join(asan_opts),
            "UBSAN_OPTIONS": ":".join(ubsan_opts),
            "LSAN_OPTIONS": ":".join(lsan_opts),
        }
    tsan_opts = ["halt_on_error=0", "second_deadlock_stack=1", "die_after_fork=0"]
    if suppressions:
        tsan_opts.append(f"suppressions={supp_dir}/tsan.supp")
    return {
        "TSAN_OPTIONS": ":".join(tsan_opts),
    }


def ensure_vm_running(host_entry, *, runner=subprocess.run, log=print):
    """Auto-start the remote KVM VM via `jump_host` `virsh` if it is currently shut off."""
    jump_host = host_entry.get("jump_host")
    vm_domain = host_entry.get("vm_domain")
    if not jump_host or not vm_domain:
        return
    res = runner(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", jump_host,
         f"virsh -c qemu:///system domstate {shlex.quote(vm_domain)}"],
        capture_output=True, text=True,
    )
    if res.returncode != 0:
        raise RuntimeError(
            f"failed to query VM '{vm_domain}' on '{jump_host}': {(res.stderr or res.stdout).strip()}"
        )
    state = (res.stdout or "").strip().lower()
    if state != "running":
        log(f"  starting remote VM '{vm_domain}' on '{jump_host}' (was: {state})")
        start_res = runner(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", jump_host,
             f"virsh -c qemu:///system start {shlex.quote(vm_domain)}"],
            capture_output=True, text=True,
        )
        if start_res.returncode != 0:
            raise RuntimeError(
                f"failed to start VM '{vm_domain}': {(start_res.stderr or start_res.stdout).strip()}"
            )
    alias = host_entry["ssh_alias"]
    wait_cmd = (
        f"for i in $(seq 1 30); do "
        f"ssh -o BatchMode=yes -o ConnectTimeout=3 {shlex.quote(alias)} true 2>/dev/null && exit 0; "
        f"sleep 2; done; exit 1"
    )
    ready = runner(["bash", "-c", wait_cmd], capture_output=True, text=True)
    if ready.returncode != 0:
        raise RuntimeError(f"remote VM '{alias}' did not become SSH-ready within 60s")


def _build_remote_script(
    host_entry,
    build_repos,
    *,
    preset="asan",
    jobs=None,
    test_jobs=None,
    test_filter=None,
    clean=False,
    suppressions=True,
    has_data_root=False,
    sync_repos=(),
):
    remote_root = host_entry["remote_root"]
    src_dir = f"{remote_root}/src"
    stage_dir = f"{remote_root}/stage/{preset}"
    bj = jobs if jobs is not None else REMOTE_DEFAULT_BUILD_JOBS[preset]
    tj = test_jobs if test_jobs is not None else REMOTE_DEFAULT_TEST_JOBS[preset]
    san_env = build_sanitizer_env(preset, src_dir, suppressions=suppressions)

    lines = [
        "#!/usr/bin/env bash",
        "set -uo pipefail",
        f"SRC={shlex.quote(src_dir)}",
        f"STAGE_DIR={shlex.quote(stage_dir)}",
        f"PRESET={shlex.quote(preset)}",
        f"BUILD_JOBS={bj}",
        f"TEST_JOBS={tj}",
        'export CCACHE_CONFIGPATH="$HOME/.config/ccache/ccache.conf"',
        'export PATH="/usr/local/bin:$PATH"',
        'export CMAKE_PREFIX_PATH="$STAGE_DIR${CMAKE_PREFIX_PATH:+:$CMAKE_PREFIX_PATH}"',
    ]
    if clean and set(build_repos) == set(NATIVE_REPO_ORDER):
        lines.append('rm -rf "$STAGE_DIR"')
    lines.append('mkdir -p "$STAGE_DIR"')
    if has_data_root:
        lines.append('export MUON_DATA_ROOT="$SRC/testdata/golden"')
    for k, v in sorted(san_env.items()):
        lines.append(f"export {k}={shlex.quote(v)}")

    lines.extend([
        'echo "=== Remote host: $(hostname) | kernel=$(uname -r) | g++=$(g++ -dumpfullversion) | preset=$PRESET ==="',
        'echo "=== ccache (before): $(ccache -s 2>/dev/null | grep -E \"Hits|Misses|Cache size\" | tr \"\\n\" \" \") ==="',
        "FAILURES=()",
        "PASSED=()",
        "",
        "configure_repo() {",
        '  local repo="$1"',
        '  local rdir="$SRC/$repo"',
        '  local bdir="$rdir/build/$PRESET"',
        '  case "$repo" in',
        '    contracts) rm -f "$STAGE_DIR"/lib*/libmuon_contracts_* ;;',
        '    backbone)  rm -f "$STAGE_DIR"/lib*/libmuon_backbone* "$STAGE_DIR"/include/muon/backbone/rpc.hh "$STAGE_DIR"/include/muon/backbone/slab_store.hh ;;',
        '    core)      rm -f "$STAGE_DIR"/lib*/libmuon_core_* ;;',
        '    daq)       rm -f "$STAGE_DIR"/lib*/libmuon_daq* "$STAGE_DIR"/bin/muon_daqd "$STAGE_DIR"/bin/muon_replay "$STAGE_DIR"/bin/muon_daqctl ;;',
        '    gateway)   rm -f "$STAGE_DIR"/lib*/libmuon_gateway* "$STAGE_DIR"/bin/muon_gatewayd "$STAGE_DIR"/bin/muon_gwctl ;;',
        '    instrument)',
        '      rm -f "$STAGE_DIR"/lib*/libmuon_instrument* "$STAGE_DIR"/lib*/libmuon_hal* \\',
        '            "$STAGE_DIR"/lib*/libmuon_domains* "$STAGE_DIR"/lib*/libmuon_online_pipe* \\',
        '            "$STAGE_DIR"/lib*/libmuon_config_service* "$STAGE_DIR"/lib*/libmuon_telem_* \\',
        '            "$STAGE_DIR"/lib*/libmuon_workbench_replay* "$STAGE_DIR"/bin/muon_*',
        '      rm -rf "$STAGE_DIR"/include/muon/telem_tap',
        '      ;;',
        '  esac',
        '  rm -rf "$bdir/_deps"',
        '  if [[ -f "$bdir/CMakeCache.txt" ]] && ! grep -q "^CMAKE_HOME_DIRECTORY:INTERNAL=${rdir}$" "$bdir/CMakeCache.txt"; then',
        '    echo "    (source path changed; resetting $bdir)"',
        '    rm -rf "$bdir"',
        '  fi',
        '  if python3 -c "import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if any(p.get(\'name\')==sys.argv[2] for p in d.get(\'configurePresets\',[])) else 1)" "$rdir/CMakePresets.json" "$PRESET" 2>/dev/null; then',
        '    cmake -S "$rdir" -B "$bdir" --preset "$PRESET" -DMUON_ENABLE_CCACHE=ON -DMUON_ENABLE_FAST_LINKER=ON || return $?',
        '  elif [[ "$PRESET" == "asan" ]]; then',
        '    echo "    (preset $PRESET absent in $repo/CMakePresets.json; configuring with Ninja + ASan/UBSan flags)"',
        '    cmake -S "$rdir" -B "$bdir" -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo -DBUILD_TESTING=ON \\',
        '      -DCMAKE_C_FLAGS="-fsanitize=address,undefined -fno-omit-frame-pointer -g1" \\',
        '      -DCMAKE_CXX_FLAGS="-fsanitize=address,undefined -fno-omit-frame-pointer -g1" \\',
        '      -DCMAKE_EXE_LINKER_FLAGS="-fsanitize=address,undefined" \\',
        '      -DCMAKE_SHARED_LINKER_FLAGS="-fsanitize=address,undefined" \\',
        '      -DMUON_ENABLE_CCACHE=ON -DMUON_ENABLE_FAST_LINKER=ON || return $?',
        '  elif [[ "$PRESET" == "tsan" ]]; then',
        '    echo "    (preset $PRESET absent in $repo/CMakePresets.json; configuring with Ninja + TSan flags)"',
        '    cmake -S "$rdir" -B "$bdir" -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo -DBUILD_TESTING=ON \\',
        '      -DCMAKE_C_FLAGS="-fsanitize=thread -fno-omit-frame-pointer -g1" \\',
        '      -DCMAKE_CXX_FLAGS="-fsanitize=thread -fno-omit-frame-pointer -g1" \\',
        '      -DCMAKE_EXE_LINKER_FLAGS="-fsanitize=thread" \\',
        '      -DCMAKE_SHARED_LINKER_FLAGS="-fsanitize=thread" \\',
        '      -DMUON_ENABLE_CCACHE=ON -DMUON_ENABLE_FAST_LINKER=ON || return $?',
        '  else',
        '    echo "    (preset $PRESET absent in $repo/CMakePresets.json; configuring with Ninja Release)"',
        '    cmake -S "$rdir" -B "$bdir" -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=ON \\',
        '      -DMUON_ENABLE_CCACHE=ON -DMUON_ENABLE_FAST_LINKER=ON || return $?',
        '  fi',
        "}",
        "",
        "stage_dep_repo() {",
        '  local repo="$1"',
        '  local bdir="$SRC/$repo/build/$PRESET"',
        '  echo ">>> [stage $repo] preset=$PRESET -> $STAGE_DIR"',
        '  configure_repo "$repo" || return $?',
        '  cmake --build "$bdir" -j "$BUILD_JOBS" || return $?',
        '  cmake --install "$bdir" --prefix "$STAGE_DIR" >/dev/null || return $?',
        "}",
        "",
        "run_repo() {",
        '  local repo="$1"',
        '  local bdir="$SRC/$repo/build/$PRESET"',
        '  local t_start t_end rc',
        '  t_start="$(date +%s)"',
        '  echo ""',
        '  echo ">>> [$repo] preset=$PRESET build_jobs=$BUILD_JOBS test_jobs=$TEST_JOBS"',
    ])
    if clean:
        lines.append('  rm -rf "$bdir"')
    lines.extend([
        '  configure_repo "$repo" || return $?',
        '  cmake --build "$bdir" -j "$BUILD_JOBS" || return $?',
        '  if [[ "$repo" != "ui" ]]; then',
        '    cmake --install "$bdir" --prefix "$STAGE_DIR" >/dev/null || return $?',
        '  fi',
        '  local ctest_args=(--test-dir "$bdir" --output-on-failure -j "$TEST_JOBS")',
    ])
    if test_filter:
        lines.append(f"  ctest_args+=(-R {shlex.quote(test_filter)})")
    lines.extend([
        '  ctest "${ctest_args[@]}"',
        '  rc=$?',
        '  t_end="$(date +%s)"',
        '  echo "<<< [$repo] exit=$rc elapsed=$((t_end - t_start))s"',
        '  return $rc',
        "}",
        "",
    ])

    stage_only = [r for r in sync_repos if r != "platform" and r != "ui" and r not in build_repos]
    for dep in stage_only:
        lines.extend([
            f"if ! stage_dep_repo {shlex.quote(dep)}; then",
            f"  FAILURES+=(stage:{shlex.quote(dep)})",
            "  echo \"=== Remote summary (preset=$PRESET) ===\"",
            '  for r in "${FAILURES[@]}"; do echo "  FAIL       $r"; done',
            "  exit 1",
            "fi",
        ])

    for repo in build_repos:
        if repo == "contracts" and not test_filter:
            lines.extend([
                'if [[ -f "$SRC/contracts/scripts/check_schemas.py" ]]; then',
                '  (cd "$SRC/contracts" && python3 scripts/check_schemas.py) || FAILURES+=("contracts:schemas")',
                'fi',
            ])
        if repo == "ui":
            lines.extend([
                'if [[ -f "$SRC/ui/web/package-lock.json" ]]; then',
                '  _sha="$(sha256sum "$SRC/ui/web/package-lock.json" | awk \'{print $1}\')"',
                '  _prev="$(cat "$SRC/ui/web/node_modules/.muon_lock_sha256" 2>/dev/null || true)"',
                '  if [[ "$_sha" != "$_prev" ]]; then',
                '    (cd "$SRC/ui/web" && npm ci --prefer-offline --no-audit --no-fund)',
                '    printf "%s\\n" "$_sha" > "$SRC/ui/web/node_modules/.muon_lock_sha256"',
                '  fi',
                'fi',
            ])
        lines.extend([
            f"if run_repo {shlex.quote(repo)}; then",
            f"  PASSED+=({shlex.quote(repo)})",
            "else",
            f"  FAILURES+=({shlex.quote(repo)})",
            "fi",
        ])

    lines.extend([
        "",
        'echo ""',
        'echo "=== ccache (after): $(ccache -s 2>/dev/null | grep -E \"Hits|Misses|Cache size\" | tr \"\\n\" \" \") ==="',
        'echo "=== Remote summary (preset=$PRESET) ==="',
        'for r in "${PASSED[@]}"; do echo "  PASS       $r"; done',
        'for r in "${FAILURES[@]}"; do echo "  FAIL       $r"; done',
        'if (( ${#FAILURES[@]} > 0 )); then exit 1; fi',
        'echo "MUON_REMOTE_VERIFY_OK"',
    ])
    return "\n".join(lines) + "\n"


def _sync_fixtures(ws, host_alias, remote_root, build_repos, *, runner=subprocess.run, log=print):
    fixture_rels = []
    for r in build_repos:
        for rel in REPO_FIXTURES.get(r, ()):
            if rel not in fixture_rels:
                fixture_rels.append(rel)
    has_data_root = False
    for rel in fixture_rels:
        local_path = os.path.join(ws.topdir, rel)
        if not os.path.exists(local_path):
            log(f"  [skip fixture] missing locally: {rel}")
            continue
        if rel.startswith("testdata/golden"):
            has_data_root = True
        remote_parent = os.path.dirname(f"{remote_root}/src/{rel}")
        target._run_cmd(["ssh", host_alias, f"mkdir -p {shlex.quote(remote_parent)}"], runner=runner)
        log(f"  syncing fixture {rel} -> {host_alias}:{remote_root}/src/{rel}/")
        target._run_cmd(
            ["rsync", "-az", "--delete", f"{local_path}/", f"{host_alias}:{remote_root}/src/{rel}/"],
            runner=runner,
        )
    return has_data_root


def remote_verify(
    ws,
    repo_keys=(),
    *,
    host_alias=None,
    preset="dev",
    include_deps=False,
    test_filter=None,
    clean=False,
    jobs=None,
    suppressions=True,
    dry_run=False,
    log=print,
    runner=subprocess.run,
):
    """Execute persistent incremental build/test (incl. ASan/TSan) on the dedicated x86_64 VM."""
    if preset not in VALID_PRESETS:
        raise ValueError(f"unsupported preset '{preset}' (valid: {', '.join(VALID_PRESETS)})")

    tws = worktrees.trunk_workspace(ws)
    host_entry = resolve_remote_host(tws.topdir, host_alias)
    alias = host_entry["ssh_alias"]
    remote_root = host_entry["remote_root"]
    job_runner = host_entry["job_runner"]
    job_lock = host_entry.get("job_lock") or "muon-verify"
    lock_resource = f"{alias}:{job_lock}"
    holder = target.current_lease_holder(ws)

    if not repo_keys and getattr(ws, "is_lane", False):
        req = [r.path for r in ws.writable_repos() if r.path in NATIVE_REPO_ORDER]
        if not req:
            log(f"=== lane '{ws.lane.get('name', '?')}': 0 native [rw] repositories for remote verify")
            return True
    else:
        req = list(repo_keys)

    build_repos, sync_repos = resolve_remote_repos(req, include_deps=include_deps)
    bj = jobs if jobs is not None else REMOTE_DEFAULT_BUILD_JOBS[preset]
    tj = REMOTE_DEFAULT_TEST_JOBS[preset]

    log(
        f"muon verify --remote: host={alias} preset={preset} holder={holder} "
        f"repos={','.join(build_repos)} sync={','.join(sync_repos)} "
        f"jobs={bj} test_jobs={tj} suppressions={'on' if suppressions else 'off'}"
    )

    with target.transient_lease(
        tws.topdir,
        holder,
        lock_resource,
        note=f"muon verify --remote ({preset}: {','.join(build_repos)})",
        dry_run=dry_run,
    ):
        if dry_run:
            log(
                f"  [dry-run] lease ok ({lock_resource}); "
                f"sync={','.join(sync_repos)}; build={','.join(build_repos)}; "
                f"remote_root={remote_root}"
            )
            return True

        ensure_vm_running(host_entry, runner=runner, log=log)

        mkdir_dirs = " ".join(shlex.quote(f"{remote_root}/src/{r}") for r in sync_repos)
        target._run_cmd(["ssh", alias, f"mkdir -p {mkdir_dirs}"], runner=runner)

        for r in sync_repos:
            local_dir = os.path.join(ws.topdir, r)
            if not os.path.isdir(local_dir):
                raise WorkspaceError(f"repository directory missing in workspace: {local_dir}")
            log(f"  syncing {r} -> {alias}:{remote_root}/src/{r}/")
            target._run_cmd(
                [
                    "rsync", "-az", "--delete",
                    "--exclude=/.git",
                    "--filter=P /build/",
                    "--exclude=/build/",
                    "--exclude=/build/*",
                    "--exclude=/build-*",
                    "--filter=P /web/node_modules/",
                    "--filter=P /web/dist/",
                    "--exclude=/web/node_modules/",
                    "--exclude=/web/dist/",
                    f"{local_dir}/",
                    f"{alias}:{remote_root}/src/{r}/",
                ],
                runner=runner,
            )

        has_data_root = _sync_fixtures(ws, alias, remote_root, build_repos, runner=runner, log=log)

        script_text = _build_remote_script(
            host_entry,
            build_repos,
            preset=preset,
            jobs=bj,
            test_jobs=tj,
            test_filter=test_filter,
            clean=clean,
            suppressions=suppressions,
            has_data_root=has_data_root,
            sync_repos=sync_repos,
        )
        job_name = f"muon-verify-{preset}"
        unit, logs = target._run_remote_job(
            alias, job_runner, job_lock, job_name, script_text, runner=runner, log=log
        )
        return "MUON_REMOTE_VERIFY_OK" in logs and bool(unit)
