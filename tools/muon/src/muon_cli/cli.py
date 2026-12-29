"""muon: workspace tool of the muon platform (governance/developer_guide.md).

This is the implementation pinned by each workspace (platform/tools/muon). Run it through the global
`muon` launcher (package muon-workspace), which picks the implementation of the workspace you are in.
The workspace is defined by vcs2l `.repos` files in platform/repos/. This tool clones them, keeps
legacy references locked read-only, runs verification, and generates agent files. Nothing here is
needed to build or test a single repository.
"""

import argparse
import datetime
import json
import os
import subprocess
import sys

import yaml

from . import __version__, agents, bench, deploy, dist, legacy, ops, remote_verify, station_validate, target, worktrees
from .workspace import CONFIG_FILE, Workspace, WorkspaceError

IMPL_DIR = os.path.dirname(os.path.abspath(__file__))

DEFAULT_PLATFORM_URL = "git@github.com:ufan/muon_platform.git"


def build_parser():
    ap = argparse.ArgumentParser(prog="muon", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"implementation  muon {__version__:8} {IMPL_DIR}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    w = sub.add_parser("ws", help="create or update the workspace")
    ws = w.add_subparsers(dest="ws_cmd", required=True)
    i = ws.add_parser("init", help="create a workspace: clone platform, then everything in platform/repos")
    i.add_argument("dir")
    i.add_argument("--platform-url", default=DEFAULT_PLATFORM_URL)
    i.add_argument("--platform-version", default="main")
    i.add_argument("--legacy", action="store_true", help="also clone the legacy references")
    i.add_argument("--data-root", help="golden test data of this workspace (e.g. a copy shared on this host)")
    s = ws.add_parser("sync", help="clone missing repos, re-apply legacy locks")
    s.add_argument("--update", action="store_true", help="fast-forward clean repos that are on their pinned branch")
    s.add_argument("--legacy", action="store_true", help="also clone legacy references that are missing")

    st = sub.add_parser("status", help="branch, dirty, ahead/behind and pin drift of every repo")
    st.add_argument("repos", nargs="*")

    v = sub.add_parser("verify", help="run each repo's verify command (.muon/repo.yml) or offload to remote x86_64 VM")
    v.add_argument("--all", action="store_true", dest="verify_all",
                   help="inside a lane, verify all non-ignored repos instead of only [rw] repos")
    v.add_argument("--remote", nargs="?", const=remote_verify.DEFAULT_REMOTE_HOST, default=None, metavar="HOST",
                   help=f"offload build/test (incl. asan/tsan) to remote KVM VM (default: {remote_verify.DEFAULT_REMOTE_HOST})")
    v.add_argument("--preset", choices=remote_verify.LOCAL_PRESETS, default=None,
                   help="CMake preset for --remote (dev/release/asan/tsan) or local verify (incl. workstation-full)")
    v.add_argument("--with-deps", action="store_true", dest="with_deps",
                   help="with --remote, also verify upstream dependency repos in topological order")
    v.add_argument("--filter", dest="test_filter", help="with --remote, regex filter on CTest name")
    v.add_argument("--clean", action="store_true", help="with --remote, wipe remote build/<preset> before configuring")
    v.add_argument("-j", "--jobs", type=int, default=None, help="with --remote, override parallel build jobs")
    v.add_argument("--no-suppressions", action="store_true", dest="no_suppressions",
                   help="with --remote, disable tracked third-party sanitizer suppressions (raw audit)")
    v.add_argument("--dry-run", action="store_true", dest="dry_run",
                   help="with --remote, validate host/leases/repos without SSH or rsync")
    v.add_argument("repos", nargs="*")

    b = sub.add_parser("branch", help="create or switch to the same branch in several repos")
    b.add_argument("name")
    b.add_argument("repos", nargs="+")

    bld = sub.add_parser("build", help="build (and optionally test) the workspace CMake Superbuild (ADR-031)")
    bld.add_argument("--preset", choices=remote_verify.LOCAL_PRESETS, default="dev",
                     help="Superbuild CMake preset (default: dev; use workstation-full for local ROOT+Arrow)")
    bld.add_argument("--test", action="store_true", help="run CTest on the Superbuild after building")
    bld.add_argument("--clean", action="store_true", help="wipe build/superbuild/<preset> before configuring")
    bld.add_argument("-j", "--jobs", type=int, default=None, help="override parallel build jobs")
    bld.add_argument("targets", nargs="*", help="optional CMake target(s) to build")

    f = sub.add_parser("freeze", help="print exact SHAs of all repos (vcs2l format)")
    f.add_argument("-o", "--output")
    f.add_argument("--legacy", action="store_true", help="include legacy references")

    sub.add_parser("doctor", help="check tools, workspace, locks, agent files and test data")
    sub.add_parser("which", help="show the launcher, workspace, implementation and data root in use")
    sub.add_parser("list", help="list repositories with maturity, role and informs")
    hp = sub.add_parser("help", help="show help for muon or a subcommand (including testdata)")
    hp.add_argument("topic", nargs="*", help="optional command/subcommand path, e.g. `wt create` or `testdata`")

    a = sub.add_parser("agents", help="generated agent files for all AI tools")
    asub = a.add_subparsers(dest="agents_cmd", required=True)
    sy = asub.add_parser("sync", help="generate shims, skill links and tool adapters")
    sy.add_argument("--check", action="store_true", help="exit non-zero if anything is stale")
    sy.add_argument("--force", action="store_true", help="replace a hand-written root AGENTS.md (kept as .orig)")
    sy.add_argument("--lanes", action="store_true", help="also sync or check active .worktrees/<lane>/ workspaces")
    asub.add_parser("adapters", help="list per-tool adapter status")

    lg = sub.add_parser("legacy", help="legacy references: list, status, build-dir")
    ls = lg.add_subparsers(dest="legacy_cmd", required=True)
    ls.add_parser("list")
    ls.add_parser("status")
    bd = ls.add_parser("build-dir", help="out-of-tree build directory for a legacy repo")
    bd.add_argument("name")

    td = sub.add_parser("testdata", help="pass-through to testdata/tools/testdata.py", add_help=False)
    td.add_argument("args", nargs=argparse.REMAINDER)

    dp = sub.add_parser("deploy", help="render deployment artifacts from platform/templates")
    ds = dp.add_subparsers(dest="deploy_cmd", required=True)
    sd = ds.add_parser("systemd", help="render systemd units, tmpfiles, and env defaults")
    sd.add_argument("--dest", required=True, help="output directory for rendered systemd files")
    sd.add_argument("--prefix", default="/opt/muon", help="installed Muon binaries/share prefix")
    sd.add_argument("--data-dir", default="/data/muon", help="runtime data/log/DB directory")
    sd.add_argument("--config-dir", default="/etc/muon", help="station configuration directory")
    sd.add_argument("--user", default="muon", help="system user/group running Muon daemons")

    stn = sub.add_parser("station", help="station configuration bundle tools")
    stns = stn.add_subparsers(dest="station_cmd", required=True)
    sv = stns.add_parser("validate", help="cross-file preflight validator for a station config bundle")
    sv.add_argument("config_dir", help="station configuration directory (e.g. /etc/muon)")
    sv.add_argument("--json", action="store_true", dest="as_json", help="emit machine-readable JSON report")
    sv.add_argument("--strict", action="store_true", help="treat warnings as failures")

    wt = sub.add_parser("wt", help="multi-session & /swarm lane worktrees (.worktrees/<lane>/) and bench leases")
    wts = wt.add_subparsers(dest="wt_cmd", required=True)
    wtc = wts.add_parser("create", help="create an isolated lane worktree under <trunk>/.worktrees/<lane>/")
    wtc.add_argument("name", help="lane identifier (lowercase letters, digits, '.', '_', '-')")
    wtc.add_argument("repos", nargs="*", help="writable [rw] repositories (0 repos creates a read-only lane)")
    wtc.add_argument("--branch", help="task branch for [rw] repos (default: lane/<name>)")
    wtc.add_argument("--base", help="explicit default base branch/tag/SHA across repos (forbids symbolic HEAD/@)")
    wtc.add_argument("--repo-base", action="append", default=[], metavar="REPO=REF",
                     help="per-repo base branch/tag/SHA override (repeatable, e.g. --repo-base core=feat/x)")
    wtc.add_argument("--hw", action="append", default=[], metavar="RESOURCE",
                     help="acquire exclusive bench hardware lease (repeatable; validated against bench.yml)")
    wtc.add_argument("--reuse-branch", action="store_true",
                     help="attach an existing branch instead of creating a new branch")

    wta = wts.add_parser("add-repo", help="promote a [ro] or support repository in a lane to [rw]")
    wta.add_argument("name", help="lane name")
    wta.add_argument("repo", help="repository to promote to [rw]")
    wta.add_argument("--trunk", action="store_true",
                     help="branch from current trunk HEAD instead of the lane's recorded pinned_sha")
    wta.add_argument("--reuse-branch", action="store_true",
                     help="attach an existing branch instead of creating a new branch")

    wtsync = wts.add_parser("sync-ro", help="advance all [ro] worktrees in a lane to current trunk HEAD")
    wtsync.add_argument("name", help="lane name")
    wtsync.add_argument("--base", help="explicit default target branch/tag/SHA across [ro] repos (forbids HEAD/@)")
    wtsync.add_argument("--repo-base", action="append", default=[], metavar="REPO=REF",
                        help="per-repo target branch/tag/SHA override for [ro] repos (repeatable)")

    wts.add_parser("list", help="list active lanes, [rw] repos, merge/dirty status, ports, and hardware leases")

    wte = wts.add_parser("env", help="print shell exports for a lane's isolated IPC/HTTP/scratch runtime")
    wte.add_argument("name", nargs="?", help="lane name (defaults to current lane if run inside one)")

    wtl = wts.add_parser("lease", help="acquire exclusive bench hardware lease(s) for a lane")
    wtl.add_argument("name", help="lane name")
    wtl.add_argument("resources", nargs="+", help="bench host/sub-lock name(s) (e.g. shentie-device-3, jw-ok3568-dev:bsp)")
    wtl.add_argument("--note", default="", help="optional lease purpose note")

    wtrel = wts.add_parser("release", help="release bench hardware lease(s) held by a lane")
    wtrel.add_argument("name", help="lane name")
    wtrel.add_argument("resources", nargs="*", help="specific resource(s) to release (default: all held by lane)")

    wtrm = wts.add_parser("rm", help="remove a lane worktree and release its leases (preserves git branches)")
    wtrm.add_argument("name", help="lane name")
    wtrm.add_argument("--force", action="store_true",
                      help="remove even if uncommitted changes or unmerged commits exist (branches are still kept)")

    tg = sub.add_parser("target", help="vendor-neutral embedded cross-target builds and native board verification")
    tgs = tg.add_subparsers(dest="target_cmd", required=True)
    tgs.add_parser("list", help="list registered target profiles (platform/targets/*.yml)")
    tgi = tgs.add_parser("info", help="show resolved target profile, build host, boards, and active leases")
    tgi.add_argument("--target", dest="target_name", help="target profile name (default: $MUON_TARGET or default profile)")
    tgb = tgs.add_parser("build", help="cross-compile repos on the target's build host via run-job.sh")
    tgb.add_argument("repos", nargs="*", help="repos to build in topological order (default: full target stack)")
    tgb.add_argument("--target", dest="target_name", help="target profile name (default: $MUON_TARGET or default profile)")
    tgb.add_argument("--tests", action="store_true", help="build cross-test preset (BUILD_TESTING=ON, -O2 -g)")
    tgb.add_argument("--with-deps", action="store_true", dest="with_deps", help="include upstream repo dependencies")
    tgb.add_argument("--clean", action="store_true", help="wipe remote build directories before configuring")
    tgb.add_argument("--dry-run", action="store_true", dest="dry_run", help="validate profile/leases and print plan without SSH")
    tgt = tgs.add_parser("test", help="cross-build C++ test suite and run natively on a verified target board")
    tgt.add_argument("repos", nargs="*", help="repos to test (default: all C++ target repos)")
    tgt.add_argument("--target", dest="target_name", help="target profile name (default: $MUON_TARGET or default profile)")
    tgt.add_argument("--board", help="explicit board alias (default: primary verify board, falling back if leased)")
    tgt.add_argument("--filter", dest="test_filter", help="regex filter on CTest test name")
    tgt.add_argument("--with-deps", action="store_true", dest="with_deps", help="include upstream repo dependencies")
    tgt.add_argument("--clean", action="store_true", help="wipe remote test-build directories before configuring")
    tgt.add_argument("--keep-remote", action="store_true", dest="keep_remote", help="keep /tmp staging on board after tests")
    tgt.add_argument("--dry-run", action="store_true", dest="dry_run", help="validate profile/leases/board selection without SSH")

    dst = sub.add_parser("dist", help="package local 0.3.0-experimental OEM & bench bundle (SDK + Python wheel + 3 npm .tgz)")
    dst.add_argument("-o", "--output", help="output directory (default: <workspace>/build/dist)")
    dst.add_argument("--preset", choices=remote_verify.LOCAL_PRESETS, default="dev",
                     help="native CMake preset when --target is not set (default: dev)")
    dst.add_argument("--target", dest="target_name",
                     help="optional cross-target profile (e.g. ok3568) to package aarch64 SDK/wheel")
    dst.add_argument("--skip-web", action="store_true", help="skip packing Web OEM .tgz tarballs")
    dst.add_argument("--skip-python", action="store_true", help="skip building Python muon_sdk wheel(s)")
    dst.add_argument("--bundle-system-deps", action="store_true", dest="bundle_system_deps",
                     help="optionally stage fallback OS runtime libs into sdk/lib/fallback/ (isolated outside RUNPATH)")
    dst.add_argument("--no-tarball", action="store_true", help="skip creating .tar.gz archive")
    dst.add_argument("--verify-canary", action="store_true",
                     help="run isolated /tmp zero-workspace-source canary across C11/C++17, Python, and Web")

    bch = sub.add_parser("bench", help="modular bench slice deployment (daq|daq-pipe|slowctrl|full) and 3-layer diagnostics")
    bchs = bch.add_subparsers(dest="bench_cmd", required=True)
    bch_dep = bchs.add_parser("deploy", help="deploy minimal slice bundle to ~/muon-bench/ and print handoff card")
    bch_dep.add_argument("host", nargs="?", default="localhost",
                         help="target host alias or 'localhost' (default: localhost)")
    bch_dep.add_argument("--profile", choices=bench.VALID_BENCH_PROFILES, default="daq",
                         help="minimal slice profile to deploy (default: daq)")
    bch_dep.add_argument("--dest", default=bench.DEFAULT_BENCH_DEST,
                         help=f"target directory (default: {bench.DEFAULT_BENCH_DEST})")
    bch_dep.add_argument("--preset", choices=remote_verify.LOCAL_PRESETS, default="dev",
                         help="CMake build preset (default: dev)")
    bch_dep.add_argument("--with-gateway", action="store_true",
                         help="also start muon-gatewayd (--bench-direct-domain-rpc) on daq/slowctrl slices")
    bch_dep.add_argument("--port", type=int, default=8080, help="HTTP gateway port (default: 8080)")
    bch_dep.add_argument("--domain", default="hv",
                         help="slow-control domain instance for --profile slowctrl (default: hv)")
    bch_dep.add_argument("--board-mode", choices=("fx3", "mock"), default="fx3",
                         help="muon-daqd --mode value (default: fx3; use mock for offline rehearsal)")
    bch_dep.add_argument("--board-variant", default="", help="optional muon-daqd --board-variant override")
    bch_dep.add_argument("--replay", default="", help="optional .mcap input file for daq-pipe replay mode")
    bch_dep.add_argument("--config-bundle", default="", dest="config_bundle",
                         help="optional station config directory (e.g. instrument/config/shentie_device_4) to seed <dest>/config/")
    bch_dep.add_argument("--detector", default="",
                         help="optional detector model preset exported into env.sh/benchctl (e.g. shentie, 150only)")
    bch_dep.add_argument("--threshold-convention", choices=("field_relative", "lab_absolute"), default="",
                         dest="threshold_convention",
                         help="optional MUON_DAQ_THRESHOLD_CONVENTION exported into env.sh/benchctl")
    bch_dep.add_argument("--station-mode", choices=bench.VALID_STATION_MODES, default="auto",
                         dest="station_mode",
                         help="slow-control plant mode for stationd/domaind: auto (gen1 when device_map.toml present & fx3) | gen1 | sim")
    bch_dep.add_argument("--station-read-only", action="store_true", dest="station_read_only",
                         help="launch stationd/domaind in --read-only commissioning observe mode (zero Modbus writes)")
    bch_dep.add_argument("--insecure-dev", action="store_true", dest="insecure_dev",
                         help="set [security] allow_insecure_dev = true in slice gateway.toml for trusted lab benches")
    bch_dep.add_argument("--bundle-system-deps", action="store_true", dest="bundle_system_deps",
                         help="stage isolated fallback OS libs into lib/fallback/ (activated ONLY for SONAMEs missing on target host)")
    bch_dep.add_argument("--no-start", action="store_true", help="stage files without starting daemons")
    bch_dep.add_argument("--dry-run", action="store_true", help="print manifest and handoff card without deploying")

    for sub_name, sub_help in (
        ("status", "inspect live daemon PIDs, sockets, and active slice on bench host"),
        ("diagnose", "run 3-layer hardware/process/log first-aid diagnosis"),
        ("stop", "gracefully stop all active slice daemons on bench host"),
        ("restart", "restart active slice daemons on bench host"),
    ):
        sp = bchs.add_parser(sub_name, help=sub_help)
        sp.add_argument("host", nargs="?", default="localhost")
        sp.add_argument("--dest", default=bench.DEFAULT_BENCH_DEST)
        if sub_name in ("status", "diagnose"):
            sp.add_argument("--json", action="store_true", dest="as_json")

    bch_logs = bchs.add_parser("logs", help="show recent daemon log lines from <dest>/logs/")
    bch_logs.add_argument("host", nargs="?", default="localhost")
    bch_logs.add_argument("--dest", default=bench.DEFAULT_BENCH_DEST)
    bch_logs.add_argument("--daemon", default="", help="specific daemon name (e.g. daqd, piped)")
    bch_logs.add_argument("-n", "--lines", type=int, default=40)
    return ap


def cmd_init(args):
    top = os.path.abspath(args.dir)
    os.makedirs(top, exist_ok=True)
    plat = os.path.join(top, "platform")
    if not os.path.isdir(os.path.join(plat, ".git")):
        if subprocess.run(["git", "clone", "-b", args.platform_version, args.platform_url, plat]).returncode:
            raise RuntimeError("cloning platform failed")
    cf = os.path.join(top, CONFIG_FILE)
    if not os.path.isfile(cf):
        os.makedirs(os.path.dirname(cf), exist_ok=True)
        cfg = {"name": os.path.basename(top), "created": datetime.date.today().isoformat()}
        if args.data_root:
            cfg["data_root"] = os.path.abspath(os.path.expanduser(args.data_root))
        with open(cf, "w", encoding="utf-8") as fh:
            fh.write("# This workspace's settings (developer guide §1); not committed anywhere.\n")
            yaml.safe_dump(cfg, fh, sort_keys=False)
    ws = Workspace(start=top, topdir=top)
    ok = ops.sync(ws, with_legacy=args.legacy)
    ws = Workspace(start=top, topdir=top)
    agents.run(agents.build_plan(ws))
    print(f"workspace ready: {top}\nnext: cd {top} && muon doctor")
    return 0 if ok else 1


def cmd_legacy(ws, args):
    if args.legacy_cmd == "build-dir":
        r = ws.get(args.name)
        if r is None or not r.is_legacy:
            raise ValueError(f"{args.name}: not a legacy repository")
        print(ws.legacy_build_dir(r))
        return 0
    rc = 0
    for r in ws.legacy_repos():
        if not r.cloned:
            print(f"  {r.path:26} missing    informs: {', '.join(r.informs) or '-'}")
            continue
        s = legacy.status(r.abspath)
        state = "LOCKED" if s["locked"] else "UNLOCKED"
        rc |= 0 if s["locked"] else 1
        extra = (f" push_disabled={s['push_disabled']} hooks={s['hooks']} read_only={s['first_writable'] is None}"
                 if args.legacy_cmd == "status" else "")
        print(f"  {r.path:26} {state:9} informs: {', '.join(r.informs) or '-'}{extra}")
    print("  (host-local archive/ trees are not managed: see platform/docs/legacy_inventory.md)")
    return rc


def _run_testdata(ws, td_args):
    td = ws.get("testdata")
    if td is None or not td.cloned:
        raise ValueError("testdata is not cloned (muon ws sync)")
    tool = os.path.join(td.abspath, "tools", "testdata.py")
    env = dict(os.environ)
    root, _ = ws.data_root
    if root:
        env["MUON_DATA_ROOT"] = root
    return subprocess.run([sys.executable, tool, *td_args], env=env).returncode


def _resolve_help_parser(parser, topic):
    current = parser
    path = []
    for token in topic:
        sub_actions = [a for a in current._actions if isinstance(a, argparse._SubParsersAction)]
        choices = sub_actions[0].choices if sub_actions else {}
        if token not in choices:
            prefix = " ".join(["muon", *path])
            raise ValueError(f"unknown help topic '{token}' under `{prefix}`")
        current = choices[token]
        path.append(token)
    return current


def main(argv=None):
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    try:
        if raw_argv[:1] == ["testdata"]:
            return _run_testdata(Workspace(), raw_argv[1:])
        parser = build_parser()
        args = parser.parse_args(raw_argv)
        if args.cmd == "help":
            if args.topic[:1] == ["testdata"]:
                return _run_testdata(Workspace(), [*args.topic[1:], "--help"])
            _resolve_help_parser(parser, args.topic).print_help()
            return 0
        if args.cmd == "ws" and args.ws_cmd == "init":
            return cmd_init(args)
        if args.cmd == "station" and args.station_cmd == "validate":
            rep = station_validate.validate_station_bundle(args.config_dir)
            if args.as_json:
                print(json.dumps(rep.to_dict(strict=args.strict), indent=2))
            else:
                print(station_validate.format_report_text(rep, strict=args.strict), end="")
            return 0 if rep.ok(strict=args.strict) else 1
        ws = Workspace()
        if args.cmd == "ws":
            ws.require_isolated()
            return 0 if ops.sync(ws, update=args.update, with_legacy=args.legacy) else 1
        if args.cmd == "status":
            print(ops.format_workspace_status(ws, args.repos))
            return 0
        if args.cmd == "verify":
            if args.remote is not None:
                ok = remote_verify.remote_verify(
                    ws,
                    args.repos,
                    host_alias=args.remote,
                    preset=args.preset or "dev",
                    include_deps=args.with_deps,
                    test_filter=args.test_filter,
                    clean=args.clean,
                    jobs=args.jobs,
                    suppressions=not args.no_suppressions,
                    dry_run=args.dry_run,
                )
                return 0 if ok else 1
            return 0 if ops.verify_workspace(ws, args.repos, verify_all=args.verify_all, preset=args.preset) else 1
        if args.cmd == "branch":
            repos = ws.select(args.repos)
            ws.require_isolated(repos)
            if ws.is_lane:
                worktrees.switch_lane_branch(ws, repos, args.name)
            else:
                ops.branch(repos, args.name, ws=ws)
            return 0
        if args.cmd == "build":
            return 0 if ops.build_superbuild(
                ws,
                args.targets,
                preset=args.preset,
                test=args.test,
                clean=args.clean,
                jobs=args.jobs,
            ) else 1
        if args.cmd == "freeze":
            text = ops.freeze(ws, ws.select(include_legacy=args.legacy))
            if args.output:
                with open(args.output, "w", encoding="utf-8") as fh:
                    fh.write(text)
            else:
                print(text, end="")
            return 0
        if args.cmd == "which":
            print(ops.which(ws, IMPL_DIR))
            return 0
        if args.cmd == "doctor":
            return 0 if ops.doctor(ws) else 1
        if args.cmd == "list":
            for r in sorted(ws.repos, key=lambda r: (r.is_legacy, r.path)):
                inf = f"  informs: {', '.join(r.informs)}" if r.informs else ""
                print(f"  {r.path:26} {r.maturity:11} {r.meta.get('role', '')}{inf}")
            return 0
        if args.cmd == "agents":
            if args.agents_cmd == "adapters":
                for k, v in agents.ADAPTERS.items():
                    print(f"  {k:12} {v}")
                return 0
            if not args.check and not ws.is_lane:
                ws.require_isolated()
            stale = agents.run(agents.build_plan(ws), check=args.check, force=args.force)
            if args.lanes and not ws.is_lane:
                for lane_info in worktrees.summarize_lanes(ws):
                    if lane_info.get("broken"):
                        continue
                    lpath = worktrees.lane_dir(ws.topdir, lane_info["name"])
                    if os.path.isfile(os.path.join(lpath, "platform", "repos", "workspace.repos")):
                        lws = Workspace(start=lpath, topdir=lpath)
                        lstale = agents.run(agents.build_plan(lws), check=args.check, force=args.force)
                        stale.extend(f"[lane:{lane_info['name']}] {s}" for s in lstale)
            if args.check and stale:
                print("agent configuration needs attention:\n  " + "\n  ".join(stale)
                      + "\n(run `muon agents sync`; missing rules and custom configurations need manual changes)")
                return 1
            if not stale or args.check:
                print("agent files are up to date")
            return 0
        if args.cmd == "legacy":
            return cmd_legacy(ws, args)
        if args.cmd == "deploy":
            if args.deploy_cmd == "systemd":
                written = deploy.deploy_systemd(
                    ws,
                    dest=args.dest,
                    prefix=args.prefix,
                    data_dir=args.data_dir,
                    config_dir=args.config_dir,
                    user=args.user,
                )
                print(f"rendered {len(written)} systemd files -> {os.path.abspath(args.dest)}")
                return 0
        if args.cmd == "wt":
            if args.wt_cmd == "create":
                worktrees.create(
                    ws, args.name, repo_keys=args.repos, branch=args.branch,
                    base=args.base, repo_bases=args.repo_base, hw_resources=args.hw,
                    reuse_branch=args.reuse_branch,
                )
                return 0
            if args.wt_cmd == "add-repo":
                worktrees.add_repo(
                    ws, args.name, args.repo, use_trunk=args.trunk, reuse_branch=args.reuse_branch,
                )
                return 0
            if args.wt_cmd == "sync-ro":
                worktrees.sync_ro(ws, args.name, base=args.base, repo_bases=args.repo_base)
                return 0
            if args.wt_cmd == "list":
                tws = worktrees.trunk_workspace(ws)
                print(worktrees.format_lanes_table(worktrees.summarize_lanes(ws), leases=worktrees.load_leases(tws.topdir)))
                return 0
            if args.wt_cmd == "env":
                lname = args.name or (ws.lane.get("name") if ws.is_lane else None)
                if not lname:
                    raise ValueError("specify a lane name (`muon wt env <lane>`) or run inside a lane")
                tws = worktrees.trunk_workspace(ws)
                lp = worktrees.lane_dir(tws.topdir, lname)
                print(worktrees.format_env_exports(lp, worktrees.load_lane(lp)), end="")
                return 0
            if args.wt_cmd == "lease":
                tws = worktrees.trunk_workspace(ws)
                if args.name not in worktrees.RESERVED_LEASE_HOLDERS:
                    lp = worktrees.lane_dir(tws.topdir, args.name)
                    if not os.path.isdir(lp):
                        raise WorkspaceError(f"lane '{args.name}' does not exist")
                    worktrees.load_lane(lp)
                leased = worktrees.acquire_leases(tws.topdir, args.name, args.resources, note=args.note)
                label = f"holder '{args.name}'" if args.name in worktrees.RESERVED_LEASE_HOLDERS else f"lane '{args.name}'"
                print(f"leased {', '.join(leased)} -> {label}")
                return 0
            if args.wt_cmd == "release":
                tws = worktrees.trunk_workspace(ws)
                rel = worktrees.release_leases(tws.topdir, args.name, args.resources or None)
                label = f"holder '{args.name}'" if args.name in worktrees.RESERVED_LEASE_HOLDERS else f"lane '{args.name}'"
                print(f"released {', '.join(rel) if rel else '(none)'} from {label}")
                return 0
            if args.wt_cmd == "rm":
                worktrees.remove(ws, args.name, force=args.force)
                return 0
        if args.cmd == "target":
            if args.target_cmd == "list":
                print(target.format_target_list(ws))
                return 0
            if args.target_cmd == "info":
                print(target.format_target_info(ws, args.target_name))
                return 0
            if args.target_cmd == "build":
                target.target_build(
                    ws,
                    target_name=args.target_name,
                    repos=args.repos,
                    tests=args.tests,
                    include_deps=args.with_deps,
                    clean=args.clean,
                    dry_run=args.dry_run,
                )
                return 0
            if args.target_cmd == "test":
                target.target_test(
                    ws,
                    target_name=args.target_name,
                    repos=args.repos,
                    board=args.board,
                    include_deps=args.with_deps,
                    clean=args.clean,
                    keep_remote=args.keep_remote,
                    test_filter=args.test_filter,
                    dry_run=args.dry_run,
                )
                return 0
        if args.cmd == "dist":
            res = dist.build_dist(
                ws,
                output_dir=args.output,
                preset=args.preset,
                target_name=args.target_name,
                skip_web=args.skip_web,
                skip_python=args.skip_python,
                bundle_system_deps=args.bundle_system_deps,
                create_tarball=not args.no_tarball,
                verify_canary=args.verify_canary,
            )
            print(f"dist ready: {res['bundle_dir']}")
            return 0
        if args.cmd == "bench":
            if args.bench_cmd == "deploy":
                bench.bench_deploy(
                    ws,
                    host=args.host,
                    profile=args.profile,
                    dest=args.dest,
                    preset=args.preset,
                    with_gateway=args.with_gateway,
                    gateway_port=args.port,
                    domain=args.domain,
                    board_mode=args.board_mode,
                    board_variant=args.board_variant,
                    replay_file=args.replay,
                    config_bundle=args.config_bundle,
                    detector=args.detector,
                    threshold_convention=args.threshold_convention,
                    station_mode=args.station_mode,
                    station_read_only=args.station_read_only,
                    insecure_dev=args.insecure_dev,
                    bundle_system_deps=args.bundle_system_deps,
                    no_start=args.no_start,
                    dry_run=args.dry_run,
                )
                return 0
            if args.bench_cmd in ("status", "diagnose"):
                extra = ("--json",) if args.as_json else ()
                return bench.run_benchctl(ws, args.bench_cmd, host=args.host, dest=args.dest, extra_args=extra)
            if args.bench_cmd in ("stop", "restart"):
                return bench.run_benchctl(ws, args.bench_cmd, host=args.host, dest=args.dest)
            if args.bench_cmd == "logs":
                extra = ["-n", str(args.lines)]
                if args.daemon:
                    extra.insert(0, args.daemon)
                return bench.run_benchctl(ws, "logs", host=args.host, dest=args.dest, extra_args=extra)
        if args.cmd == "testdata":
            return _run_testdata(ws, args.args)
    except (WorkspaceError, ValueError, RuntimeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
