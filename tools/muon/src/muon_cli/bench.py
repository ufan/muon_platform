"""Developer Inner-Loop Modular Bench Slice Deployment & 3-Layer First-Aid Diagnostics (`muon bench`).

Scope & Architectural Boundary:
  - `muon bench` is strictly a **developer / lab-bench inner-loop SSH convenience tool** for rapid
    hardware bring-up and subsystem tuning (`~/muon-bench/`), streaming tarballs over standard
    POSIX `tar | ssh` with zero `rsync` requirement on target hosts.
  - Formal release packaging (`muon dist`) and production system service templates
    (`muon deploy systemd`) are strictly decoupled from `muon bench` and make zero SSH/rsync
    transport assumptions.
"""

import datetime
import json
import os
import shlex
import shutil
import subprocess
import tomllib

from . import dist, ops, target, worktrees
from .workspace import WorkspaceError

VALID_BENCH_PROFILES = ("daq", "daq-pipe", "slowctrl", "full")
VALID_SLOWCTRL_DOMAINS = ("hv", "lv", "gas", "env", "vibration", "pose")
VALID_STATION_MODES = ("auto", "gen1", "sim")
DEFAULT_BENCH_DEST = "~/muon-bench"


def discover_shared_modbus_buses(device_map_path):
    """Return sorted list of shared bus IDs requiring `muon-mbusd` from `device_map.toml`."""
    if not device_map_path or not os.path.isfile(device_map_path):
        return []
    try:
        with open(device_map_path, "rb") as fh:
            doc = tomllib.load(fh)
    except Exception:
        return []
    buses = doc.get("buses")
    if not isinstance(buses, dict):
        return []
    shared_ids = []
    for bus_id, bcfg in sorted(buses.items()):
        if isinstance(bcfg, dict) and bcfg.get("shared") is True and str(bcfg.get("mux_listen_uri") or "").strip():
            shared_ids.append(bus_id)
    return shared_ids


def rewrite_topology_ipc_dir(topology_path, bench_dir_expr):
    """Rewrite canonical `/tmp/muon-*.ipc` endpoints in a copied `station_topology.toml` to `<bench_dir>/run/`."""
    if not topology_path or not os.path.isfile(topology_path):
        return
    txt = open(topology_path, encoding="utf-8").read()
    run_prefix = f"ipc://{bench_dir_expr}/run/muon-"
    updated = txt.replace("ipc:///tmp/muon-", run_prefix)
    # Also handle re-homing from local staging path when preparing remote bundle.
    import re
    updated = re.sub(r"ipc://[^\"'\s]+/run/muon-", run_prefix, updated)
    if updated != txt:
        with open(topology_path, "w", encoding="utf-8") as fh:
            fh.write(updated)


def resolve_slice_repos(profile, *, with_gateway=False):
    """Return the minimal set of repositories required for `profile`."""
    if profile not in VALID_BENCH_PROFILES:
        raise ValueError(
            f"invalid bench profile '{profile}' (valid: {', '.join(VALID_BENCH_PROFILES)})"
        )
    if profile == "daq":
        # Include `core` and `instrument` so unified `muonctl daq` (replacing retired `muon_daqctl`)
        # is staged into `~/muon-bench/bin/`, while `build_slice_daemon_specs("daq")` runs ONLY
        # `muon-daqd` (+ `muon-gatewayd` when `--with-gateway` is passed).
        base = ["contracts", "backbone", "core", "daq", "instrument"]
        if with_gateway:
            base.extend(["gateway", "ui"])
        return base
    if profile == "daq-pipe":
        return ["contracts", "backbone", "core", "daq", "gateway", "instrument", "ui"]
    if profile == "slowctrl":
        base = ["contracts", "backbone", "core", "daq", "instrument"]
        if with_gateway:
            base.extend(["gateway", "ui"])
        return base
    return ["contracts", "backbone", "core", "daq", "gateway", "instrument", "ui"]


def is_local_host(host):
    return (not host) or host in ("localhost", "127.0.0.1", "local")


def build_slice_daemon_specs(
    profile,
    *,
    with_gateway=False,
    domain="hv",
    board_mode="fx3",
    board_variant="",
    replay_file="",
    gateway_port=8080,
    gateway_bind="0.0.0.0",
    station_mode="sim",
    station_read_only=False,
    shared_modbus_buses=(),
    has_topology_toml=False,
    has_campaign_toml=False,
):
    """Build ordered daemon launch specs relative to `<dest>` (`$BENCH_DIR`)."""
    if profile not in VALID_BENCH_PROFILES:
        raise ValueError(f"unsupported profile '{profile}'")
    use_gw = with_gateway or profile in ("daq-pipe", "full")
    specs = []

    if profile in ("slowctrl", "full") and station_mode == "gen1":
        for bus_id in shared_modbus_buses:
            bus_slug = bus_id.replace("/", "-")
            specs.append({
                "name": f"mbusd-{bus_slug}",
                "binary": "bin/muon-mbusd",
                "args": [
                    "--config", "{config_dir}/device_map.toml",
                    "--bus", bus_id,
                ],
                "control_socket": "",
                "state_socket": "",
                "log_file": f"{{logs_dir}}/mbusd-{bus_slug}.log",
            })

    if profile in ("daq", "daq-pipe", "full"):
        if profile == "daq-pipe" and replay_file:
            specs.append({
                "name": "daq-replayd",
                "binary": "bin/muon-daq-replayd",
                "args": [
                    "--input", replay_file,
                    "--control-endpoint", "ipc://{run_dir}/muon-daq.control.ipc",
                    "--state-endpoint", "ipc://{run_dir}/muon-daq.state.ipc",
                    "--data-endpoint", "ipc://{run_dir}/muon-daq.data.ipc",
                    "--loop",
                ],
                "control_socket": "{run_dir}/muon-daq.control.ipc",
                "state_socket": "{run_dir}/muon-daq.state.ipc",
                "log_file": "{logs_dir}/daq-replayd.log",
            })
        else:
            daq_args = [
                "--mode", board_mode,
                "--output-dir", "{data_dir}/raw",
                "--control-endpoint", "ipc://{run_dir}/muon-daq.control.ipc",
                "--state-endpoint", "ipc://{run_dir}/muon-daq.state.ipc",
                "--data-endpoint", "ipc://{run_dir}/muon-daq.data.ipc",
            ]
            if board_variant:
                daq_args.extend(["--board-variant", board_variant])
            if board_mode == "mock":
                daq_args.extend([
                    "--mock-fixture", "{bench_dir}/share/muon_daq/fixtures/f2_cosmic_t0.dat",
                    "--mock-loop",
                    "--mock-rate-hz", "100",
                ])
            if profile != "full":
                daq_args.append("--no-require-lease")
            specs.append({
                "name": "daqd",
                "binary": "bin/muon-daqd",
                "args": daq_args,
                "control_socket": "{run_dir}/muon-daq.control.ipc",
                "state_socket": "{run_dir}/muon-daq.state.ipc",
                "log_file": "{logs_dir}/daqd.log",
            })

    if profile in ("daq-pipe", "full"):
        specs.append({
            "name": "piped",
            "binary": "bin/muon-piped",
            "args": [
                "--config", "{config_dir}/pipeline.toml",
                "--data-endpoint", "ipc://{run_dir}/muon-daq.data.ipc",
                "--daq-state", "ipc://{run_dir}/muon-daq.state.ipc",
                "--control-endpoint", "ipc://{run_dir}/muon-pipe.control.ipc",
                "--state-endpoint", "ipc://{run_dir}/muon-pipe.state.ipc",
                "--tracks-out", "{data_dir}/tracks/tracks.mcap",
                "--tracks-max-retained-segments", "24",
            ],
            "control_socket": "{run_dir}/muon-pipe.control.ipc",
            "state_socket": "{run_dir}/muon-pipe.state.ipc",
            "log_file": "{logs_dir}/piped.log",
        })

    if profile == "slowctrl":
        if domain not in VALID_SLOWCTRL_DOMAINS and "/" not in domain:
            raise ValueError(
                f"invalid slowctrl domain '{domain}' (expected one of {', '.join(VALID_SLOWCTRL_DOMAINS)} or <type>/<inst>)"
            )
        dom_slug = domain.replace("/", "-")
        dom_args = [
            "--domain", domain,
            "--device-map", "{config_dir}/device_map.toml",
            "--control-endpoint", f"ipc://{{run_dir}}/muon-{dom_slug}.control.ipc",
            "--state-endpoint", f"ipc://{{run_dir}}/muon-{dom_slug}.state.ipc",
            "--no-require-lease",
        ]
        if station_mode == "gen1":
            dom_args.extend(["--mode", "gen1"])
        elif station_mode == "sim":
            dom_args.extend(["--mode", "sim"])
        if station_read_only:
            dom_args.append("--read-only")
        specs.append({
            "name": f"domaind-{dom_slug}",
            "binary": "bin/muon-domaind",
            "args": dom_args,
            "control_socket": f"{{run_dir}}/muon-{dom_slug}.control.ipc",
            "state_socket": f"{{run_dir}}/muon-{dom_slug}.state.ipc",
            "log_file": f"{{logs_dir}}/domaind-{dom_slug}.log",
        })

    if profile == "full":
        specs.append({
            "name": "telemd",
            "binary": "bin/muon-telemd",
            "args": [
                "--state-endpoint", "ipc://{run_dir}/muon-daq.state.ipc",
                "--state-endpoint", "ipc://{run_dir}/muon-pipe.state.ipc",
                "--state-endpoint", "ipc://{run_dir}/muon-station.state.ipc",
                "--control-endpoint", "ipc://{run_dir}/muon-telem.control.ipc",
                "--sqlite-spool", "{data_dir}/telem_rollups.sqlite",
                "--max-sqlite-rows", "200000",
            ],
            "control_socket": "{run_dir}/muon-telem.control.ipc",
            "state_socket": "",
            "log_file": "{logs_dir}/telemd.log",
        })
        st_args = [
            "--config-dir", "{config_dir}",
            "--db-dir", "{data_dir}/db",
            "--conditions-db", "{data_dir}/db/conditions",
            "--work-dir", "{data_dir}/station_work",
            "--daq-output-dir", "{data_dir}/raw",
            "--calib-bin", "{bench_dir}/bin/muon-pipe",
            "--ipc-dir", "{run_dir}",
            "--control-endpoint", "ipc://{run_dir}/muon-station.control.ipc",
            "--state-endpoint", "ipc://{run_dir}/muon-station.state.ipc",
            "--daq-control", "ipc://{run_dir}/muon-daq.control.ipc",
            "--daq-state", "ipc://{run_dir}/muon-daq.state.ipc",
            "--pipe-control", "ipc://{run_dir}/muon-pipe.control.ipc",
            "--pipe-state", "ipc://{run_dir}/muon-pipe.state.ipc",
            "--telem-control", "none",
        ]
        if station_mode == "gen1":
            st_args.extend([
                "--role", "full",
                "--mode", "gen1",
                "--device-map", "{config_dir}/device_map.toml",
                "--adopt-running",
            ])
        else:
            st_args.extend(["--mode", "sim"])
        if has_topology_toml:
            st_args.extend(["--topology", "{config_dir}/station_topology.toml"])
        if has_campaign_toml:
            st_args.extend(["--config", "{config_dir}/campaign.toml"])
        if station_read_only:
            st_args.append("--read-only")
        specs.append({
            "name": "stationd",
            "binary": "bin/muon-stationd",
            "args": st_args,
            "control_socket": "{run_dir}/muon-station.control.ipc",
            "state_socket": "{run_dir}/muon-station.state.ipc",
            "log_file": "{logs_dir}/stationd.log",
        })

    if use_gw:
        specs.append({
            "name": "gatewayd",
            "binary": "bin/muon-gatewayd",
            "args": [
                "--config", "{config_dir}/gateway.toml",
                "--host", gateway_bind,
                "--port", str(int(gateway_port)),
            ],
            "control_socket": "",
            "state_socket": "",
            "http_port": int(gateway_port),
            "log_file": "{logs_dir}/gatewayd.log",
        })

    return specs


def render_gateway_toml(
    profile,
    *,
    bench_dir_expr,
    gateway_bind="0.0.0.0",
    gateway_port=8080,
    domain="hv",
    descriptor_rel="share/muon_contracts/contracts.pb.bin",
    web_rel="share/muon_gateway/web",
    allow_insecure_dev=False,
):
    """Render a slice-scoped `gateway.toml` (`bench_direct_domain_rpc = true` only when `profile != 'full'`)."""
    bench_direct = "true" if profile != "full" else "false"
    run_dir = f"{bench_dir_expr}/run"
    state_eps = []
    topics = []
    ctrl_lines = []

    if profile in ("daq", "daq-pipe", "full"):
        state_eps.append(f"ipc://{run_dir}/muon-daq.state.ipc")
        topics.append("state/daq/")
        if profile != "full":
            ctrl_lines.append(f'daq = "ipc://{run_dir}/muon-daq.control.ipc"')
    if profile in ("daq-pipe", "full"):
        state_eps.append(f"ipc://{run_dir}/muon-pipe.state.ipc")
        topics.append("state/pipeline/")
        ctrl_lines.append(f'pipeline = "ipc://{run_dir}/muon-pipe.control.ipc"')
    if profile == "slowctrl":
        dom_slug = domain.replace("/", "-")
        state_eps.append(f"ipc://{run_dir}/muon-{dom_slug}.state.ipc")
        topics.append("state/domain/")
        ctrl_lines.append(f'"{domain}" = "ipc://{run_dir}/muon-{dom_slug}.control.ipc"')
    if profile == "full":
        state_eps.append(f"ipc://{run_dir}/muon-station.state.ipc")
        topics.extend(["state/instrument/", "state/domain/", "state/regime/", "event/"])
        ctrl_lines.append(f'instrument = "ipc://{run_dir}/muon-station.control.ipc"')
        ctrl_lines.append(f'config = "ipc://{run_dir}/muon-station.control.ipc"')
        ctrl_lines.append(f'telemetry_history = "ipc://{run_dir}/muon-telem.control.ipc"')

    default_app = "workbench" if profile != "full" else "operator"
    state_arr = ", ".join(json.dumps(x) for x in state_eps)
    topic_arr = ", ".join(json.dumps(x) for x in topics)
    ctrl_block = "\n".join(ctrl_lines)
    sec_block = "[security]\nallow_insecure_dev = true\n\n" if allow_insecure_dev else ""

    return (
        "schema_version = 1\n"
        f'station_id = "bench-{profile}"\n\n'
        "[http]\n"
        f'bind_host = "{gateway_bind}"\n'
        f"bind_port = {int(gateway_port)}\n"
        "worker_threads = 2\n"
        f'web_root = "{bench_dir_expr}/{web_rel}"\n'
        f'bundle_stage_dir = "{bench_dir_expr}/run"\n'
        f"bench_direct_domain_rpc = {bench_direct}\n"
        f'slice_profile = "{profile}"\n\n'
        f"{sec_block}"
        "[backbone]\n"
        f'descriptor_file = "{bench_dir_expr}/{descriptor_rel}"\n'
        "control_timeout_ms = 5000\n"
        f"state_endpoints = [{state_arr}]\n"
        f"steady_state_topics = [{topic_arr}]\n\n"
        "[backbone.control_endpoints]\n"
        f"{ctrl_block}\n\n"
        "[ui]\n"
        f'station_label = "Muon Bench ({profile})"\n'
        f'default_app = "{default_app}"\n'
    )


def render_env_sh(*, detector="", threshold_convention=""):
    extra_lines = ""
    if detector:
        extra_lines += f'export MUON_PIPE_DETECTOR={shlex.quote(detector)}\n'
    if threshold_convention:
        extra_lines += f'export MUON_DAQ_THRESHOLD_CONVENTION={shlex.quote(threshold_convention)}\n'
    return """#!/usr/bin/env sh
# Source this file for zero-flag manual bench control:
#   source ~/muon-bench/env.sh
BENCH_DIR="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE:-$0}")" && pwd)"
export MUON_BENCH_DIR="$BENCH_DIR"
export PATH="$BENCH_DIR/bin:$PATH"
if [ -x "$BENCH_DIR/benchctl" ]; then
  "$BENCH_DIR/benchctl" prepare-syslibs >/dev/null 2>&1 || true
fi
_MUON_LD="$BENCH_DIR/lib:$BENCH_DIR/lib64"
if [ -d "$BENCH_DIR/run/missing_syslibs" ]; then
  _MUON_LD="$_MUON_LD:$BENCH_DIR/run/missing_syslibs"
fi
export LD_LIBRARY_PATH="${_MUON_LD}${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
unset _MUON_LD
export PYTHONPATH="$BENCH_DIR/lib/python:$BENCH_DIR/python_site${PYTHONPATH:+:$PYTHONPATH}"
export MUON_IPC_DIR="$BENCH_DIR/run"
""" + extra_lines + """if [ -f "$BENCH_DIR/run/muon-daq.control.ipc" ] || [ -f "$BENCH_DIR/DEPLOYMENT.json" ]; then
  export MUON_DAQ_CONTROL="ipc://$BENCH_DIR/run/muon-daq.control.ipc"
  export MUON_DAQ_STATE="ipc://$BENCH_DIR/run/muon-daq.state.ipc"
  export MUON_DAQ_DATA="ipc://$BENCH_DIR/run/muon-daq.data.ipc"
  export MUON_PIPE_CONTROL="ipc://$BENCH_DIR/run/muon-pipe.control.ipc"
  export MUON_PIPE_STATE="ipc://$BENCH_DIR/run/muon-pipe.state.ipc"
  export MUON_STATION_CONTROL="ipc://$BENCH_DIR/run/muon-station.control.ipc"
  export MUON_STATION_STATE="ipc://$BENCH_DIR/run/muon-station.state.ipc"
  export MUON_TELEM_CONTROL="ipc://$BENCH_DIR/run/muon-telem.control.ipc"
fi
if [ -f "$BENCH_DIR/config/gateway_url.txt" ]; then
  export MUON_GATEWAY_URL="$(cat "$BENCH_DIR/config/gateway_url.txt")"
fi
"""


def render_benchctl_script():
    """Return standalone pure-Python 3 `benchctl` installed onto the target bench host."""
    return """#!/usr/bin/env python3
\"\"\"Standalone on-target lifecycle & 3-layer first-aid diagnostic controller (`benchctl`).\"\"\"

import argparse
import glob
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.request

BENCH_DIR = os.path.dirname(os.path.abspath(__file__))
MANIFEST_PATH = os.path.join(BENCH_DIR, "DEPLOYMENT.json")


def load_manifest():
    if not os.path.isfile(MANIFEST_PATH):
        raise SystemExit(f"error: missing {MANIFEST_PATH}")
    with open(MANIFEST_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def probe_and_prepare_missing_syslibs():
    \"\"\"Check host OS libraries FIRST (ignoring BENCH_DIR); symlink ONLY missing SONAMEs from `lib/fallback/`.

    Guarantees preinstalled system libraries in `/usr/lib` are NEVER shadowed or hijacked, even when
    optional `lib/fallback/` was staged via `--bundle-system-deps` for air-gapped hosts.
    \"\"\"
    required = [
        ("libzmq.so.5", "libzmq5"),
        ("libmodbus.so.5", "libmodbus5"),
        ("libprotobuf.so.32", "libprotobuf32t64"),
        ("libtbb.so.12", "libtbb12"),
        ("libsqlite3.so.0", "libsqlite3-0"),
        ("libzstd.so.1", "libzstd1"),
    ]
    clean_env = {k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"}
    probe_code = (
        "import ctypes, json, sys\\n"
        "res = {}\\n"
        "for s in sys.argv[1:]:\\n"
        "    try:\\n"
        "        ctypes.CDLL(s)\\n"
        "        res[s] = True\\n"
        "    except OSError:\\n"
        "        res[s] = False\\n"
        "print(json.dumps(res))\\n"
    )
    host_present = {}
    try:
        out = subprocess.check_output(
            [sys.executable, "-c", probe_code, *[s for s, _ in required]],
            env=clean_env,
            text=True,
        )
        host_present = json.loads(out)
    except Exception:
        host_present = {s: True for s, _ in required}

    fb_dir = os.path.join(BENCH_DIR, "lib", "fallback")
    miss_dir = os.path.join(BENCH_DIR, "run", "missing_syslibs")
    if os.path.isdir(miss_dir):
        shutil.rmtree(miss_dir)

    unresolved = []
    fallback_activated = []
    if os.path.isdir(fb_dir):
        # Discover any extra transitive fallback libs (e.g. libpgm/libnorm/libsodium) needed ONLY if missing on host
        fb_candidates = sorted(
            fn for fn in os.listdir(fb_dir)
            if ".so" in fn and os.path.exists(os.path.join(fb_dir, fn))
        )
    else:
        fb_candidates = []

    extra_probe = [fn for fn in fb_candidates if fn not in host_present]
    if extra_probe:
        try:
            out2 = subprocess.check_output(
                [sys.executable, "-c", probe_code, *extra_probe],
                env=clean_env,
                text=True,
            )
            host_present.update(json.loads(out2))
        except Exception:
            pass

    for soname, apt_pkg in required:
        if host_present.get(soname, False):
            continue
        fb_src = os.path.join(fb_dir, soname)
        if os.path.exists(fb_src):
            os.makedirs(miss_dir, exist_ok=True)
            dst = os.path.join(miss_dir, soname)
            if not os.path.exists(dst):
                os.symlink(os.path.realpath(fb_src), dst)
            fallback_activated.append(soname)
        else:
            unresolved.append({"soname": soname, "apt_package": apt_pkg})

    if fallback_activated:
        for fn in fb_candidates:
            if host_present.get(fn, False):
                continue
            dst = os.path.join(miss_dir, fn)
            if not os.path.exists(dst):
                os.symlink(os.path.realpath(os.path.join(fb_dir, fn)), dst)

    return {
        "host_present": host_present,
        "fallback_activated": sorted(fallback_activated),
        "unresolved": unresolved,
        "missing_syslibs_dir": miss_dir if os.path.isdir(miss_dir) else "",
    }


def runtime_env(manifest):
    syslib_info = probe_and_prepare_missing_syslibs()
    env = dict(os.environ)
    run_dir = os.path.join(BENCH_DIR, "run")
    env["MUON_BENCH_DIR"] = BENCH_DIR
    env["PATH"] = f"{os.path.join(BENCH_DIR, 'bin')}:{env.get('PATH', '/usr/bin:/bin')}"
    env["LD_LIBRARY_PATH"] = ":".join(
        p for p in (
            os.path.join(BENCH_DIR, "lib"),
            os.path.join(BENCH_DIR, "lib64"),
            syslib_info["missing_syslibs_dir"],
            env.get("LD_LIBRARY_PATH", ""),
        ) if p
    )
    env["PYTHONPATH"] = ":".join(
        p for p in (
            os.path.join(BENCH_DIR, "lib", "python"),
            os.path.join(BENCH_DIR, "python_site"),
            env.get("PYTHONPATH", ""),
        ) if p
    )
    env["MUON_IPC_DIR"] = run_dir
    env["MUON_DAQ_CONTROL"] = f"ipc://{run_dir}/muon-daq.control.ipc"
    env["MUON_DAQ_STATE"] = f"ipc://{run_dir}/muon-daq.state.ipc"
    env["MUON_DAQ_DATA"] = f"ipc://{run_dir}/muon-daq.data.ipc"
    env["MUON_PIPE_CONTROL"] = f"ipc://{run_dir}/muon-pipe.control.ipc"
    env["MUON_PIPE_STATE"] = f"ipc://{run_dir}/muon-pipe.state.ipc"
    env["MUON_STATION_CONTROL"] = f"ipc://{run_dir}/muon-station.control.ipc"
    env["MUON_STATION_STATE"] = f"ipc://{run_dir}/muon-station.state.ipc"
    env["MUON_TELEM_CONTROL"] = f"ipc://{run_dir}/muon-telem.control.ipc"
    if manifest.get("gateway_url"):
        env["MUON_GATEWAY_URL"] = manifest["gateway_url"]
    if manifest.get("detector"):
        env["MUON_PIPE_DETECTOR"] = manifest["detector"]
    if manifest.get("threshold_convention"):
        env["MUON_DAQ_THRESHOLD_CONVENTION"] = manifest["threshold_convention"]
    return env


def expand_placeholders(val):
    return val.format(
        bench_dir=BENCH_DIR,
        run_dir=os.path.join(BENCH_DIR, "run"),
        logs_dir=os.path.join(BENCH_DIR, "logs"),
        data_dir=os.path.join(BENCH_DIR, "data"),
        config_dir=os.path.join(BENCH_DIR, "config"),
    )


def pid_file(name):
    return os.path.join(BENCH_DIR, "run", f"{name}.pid")


def read_alive_pid(name):
    pf = pid_file(name)
    if not os.path.isfile(pf):
        return None
    try:
        pid = int(open(pf, encoding="utf-8").read().strip())
        os.kill(pid, 0)
        return pid
    except (ValueError, OSError):
        return None


def cmd_start(manifest):
    for d in ("run", "logs", "data", "data/raw", "data/tracks"):
        os.makedirs(os.path.join(BENCH_DIR, d), exist_ok=True)
    env = runtime_env(manifest)
    ok_all = True
    for spec in manifest.get("daemons", []):
        name = spec["name"]
        alive = read_alive_pid(name)
        if alive:
            print(f"  [running] {name:14} pid={alive}")
            continue
        exe = os.path.join(BENCH_DIR, spec["binary"])
        args = [expand_placeholders(a) for a in spec.get("args", [])]
        lpath = expand_placeholders(spec["log_file"])
        for sock_key in ("control_socket", "rpc_socket", "state_socket"):
            sp = expand_placeholders(spec.get(sock_key) or "")
            if sp and os.path.exists(sp):
                try:
                    os.unlink(sp)
                except OSError:
                    pass
        with open(lpath, "a", encoding="utf-8") as lfh:
            lfh.write(f"\\n=== benchctl start {name} ({time.strftime('%Y-%m-%dT%H:%M:%S%z')}) ===\\n")
            lfh.flush()
            proc = subprocess.Popen(
                [exe, *args],
                cwd=BENCH_DIR,
                env=env,
                stdout=lfh,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        with open(pid_file(name), "w", encoding="utf-8") as pfh:
            pfh.write(f"{proc.pid}\\n")
        time.sleep(0.35)
        if proc.poll() is not None:
            ok_all = False
            print(f"  [FAILED]  {name:14} exited early (rc={proc.returncode}); see {lpath}")
        else:
            print(f"  [started] {name:14} pid={proc.pid} log={os.path.relpath(lpath, BENCH_DIR)}")
    return 0 if ok_all else 1


def cmd_stop(manifest):
    for spec in reversed(manifest.get("daemons", [])):
        name = spec["name"]
        pid = read_alive_pid(name)
        if pid is None:
            print(f"  [stopped] {name:14}")
        else:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
            deadline = time.time() + 5.0
            while time.time() < deadline:
                try:
                    os.kill(pid, 0)
                    time.sleep(0.1)
                except OSError:
                    break
            else:
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
            print(f"  [stopped] {name:14} (was pid={pid})")
        pf = pid_file(name)
        if os.path.exists(pf):
            try:
                os.unlink(pf)
            except OSError:
                pass
    return 0


def collect_status(manifest):
    daemons = []
    for spec in manifest.get("daemons", []):
        name = spec["name"]
        pid = read_alive_pid(name)
        ctrl_sock = expand_placeholders(spec.get("control_socket") or spec.get("rpc_socket") or "")
        present = bool(ctrl_sock and os.path.exists(ctrl_sock))
        daemons.append({
            "name": name,
            "alive": pid is not None,
            "pid": pid,
            "control_socket": ctrl_sock,
            "control_socket_present": present,
            "log_file": expand_placeholders(spec.get("log_file") or ""),
        })
    return {
        "bench_dir": BENCH_DIR,
        "profile": manifest.get("profile"),
        "host": manifest.get("host"),
        "deployed_utc": manifest.get("deployed_utc"),
        "gateway_url": manifest.get("gateway_url"),
        "repositories": manifest.get("repositories", {}),
        "daemons": daemons,
    }


def cmd_status(manifest, as_json=False):
    st = collect_status(manifest)
    if as_json:
        print(json.dumps(st, indent=2))
        return 0 if all(d["alive"] for d in st["daemons"]) else 1
    print(f"bench_dir:    {st['bench_dir']}")
    print(f"profile:      {st['profile']} (deployed {st['deployed_utc']})")
    if st.get("gateway_url"):
        print(f"gateway_url:  {st['gateway_url']}")
    print("daemons:")
    for d in st["daemons"]:
        tag = f"RUNNING pid={d['pid']}" if d["alive"] else "STOPPED"
        sock = f" socket={'ok' if d['control_socket_present'] else 'missing'}" if d["control_socket"] else ""
        print(f"  - {d['name']:14} {tag:18}{sock} log={os.path.relpath(d['log_file'], BENCH_DIR)}")
    return 0 if all(d["alive"] for d in st["daemons"]) else 1


def probe_usb_and_serial():
    usb_findings = []
    usb_glob = os.environ.get("MUON_BENCH_SYSFS_USB_GLOB", "/sys/bus/usb/devices/*/idVendor")
    for vpath in sorted(glob.glob(usb_glob)):
        try:
            vid = open(vpath, encoding="utf-8").read().strip().lower()
        except OSError:
            continue
        if vid != "04b4":
            continue
        ddir = os.path.dirname(vpath)
        pid = open(os.path.join(ddir, "idProduct"), encoding="utf-8").read().strip().lower() if os.path.isfile(os.path.join(ddir, "idProduct")) else "?"
        speed = open(os.path.join(ddir, "speed"), encoding="utf-8").read().strip() if os.path.isfile(os.path.join(ddir, "speed")) else "?"
        busnum = open(os.path.join(ddir, "busnum"), encoding="utf-8").read().strip() if os.path.isfile(os.path.join(ddir, "busnum")) else ""
        devnum = open(os.path.join(ddir, "devnum"), encoding="utf-8").read().strip() if os.path.isfile(os.path.join(ddir, "devnum")) else ""
        devnode = f"/dev/bus/usb/{int(busnum):03d}/{int(devnum):03d}" if busnum.isdigit() and devnum.isdigit() else ""
        rw_ok = os.access(devnode, os.R_OK | os.W_OK) if devnode and os.path.exists(devnode) else None
        usb_findings.append({
            "vid_pid": f"{vid}:{pid}",
            "sysfs": os.path.basename(ddir),
            "speed_mbps": speed,
            "superspeed_ok": speed in ("5000", "10000"),
            "devnode": devnode,
            "rw_permission_ok": rw_ok,
        })
    serial_ports = []
    for sp in sorted(glob.glob("/dev/ttyUSB*") + glob.glob("/dev/ttyACM*")):
        serial_ports.append({"device": sp, "rw_permission_ok": os.access(sp, os.R_OK | os.W_OK)})
    for sp in sorted(glob.glob("/dev/ttyS[0-9]*")):
        tty_name = os.path.basename(sp)
        drv_path = f"/sys/class/tty/{tty_name}/device/driver"
        type_path = f"/sys/class/tty/{tty_name}/type"
        if not os.path.exists(drv_path):
            continue
        try:
            if os.path.isfile(type_path) and open(type_path, encoding="utf-8").read().strip() == "0":
                continue
        except OSError:
            continue
        serial_ports.append({"device": sp, "rw_permission_ok": os.access(sp, os.R_OK | os.W_OK)})
    return usb_findings, serial_ports


def probe_host_jitter_timers():
    units = ("apt-daily-upgrade.timer", "apt-daily.timer", "unattended-upgrades.service")
    systemctl_bin = os.environ.get("MUON_BENCH_SYSTEMCTL_BIN") or shutil.which("systemctl")
    if not systemctl_bin:
        return {"checked": False, "skipped_reason": "systemctl_not_found", "active_units": [], "units": {}}
    unit_states = {}
    active_units = []
    for u in units:
        en_state = "unknown"
        act_state = "unknown"
        try:
            r_en = subprocess.run([systemctl_bin, "is-enabled", u], capture_output=True, text=True, timeout=2.0)
            en_state = (r_en.stdout or r_en.stderr).strip().splitlines()[0] if (r_en.stdout or r_en.stderr).strip() else "unknown"
        except Exception:
            en_state = "unknown"
        try:
            r_act = subprocess.run([systemctl_bin, "is-active", u], capture_output=True, text=True, timeout=2.0)
            act_state = (r_act.stdout or r_act.stderr).strip().splitlines()[0] if (r_act.stdout or r_act.stderr).strip() else "unknown"
        except Exception:
            act_state = "unknown"
        unit_states[u] = {"enabled": en_state, "active": act_state}
        if en_state in ("enabled", "enabled-runtime") or act_state in ("active", "activating", "waiting"):
            active_units.append(u)
    return {"checked": True, "active_units": active_units, "units": unit_states}


def cmd_diagnose(manifest, as_json=False):
    st = collect_status(manifest)
    syslibs = probe_and_prepare_missing_syslibs()
    usb_list, serial_list = probe_usb_and_serial()
    data_dir = os.path.join(BENCH_DIR, "data")
    os.makedirs(data_dir, exist_ok=True)
    du = shutil.disk_usage(data_dir)
    free_gib = round(du.free / (1024 ** 3), 2)

    issues = []
    warnings = []
    hints = []

    is_live_fx3_host = (
        st["profile"] in ("daq", "daq-pipe", "full")
        and manifest.get("board_mode", "fx3") == "fx3"
        and not manifest.get("replay_file")
        and bool(usb_list)
    )
    if is_live_fx3_host:
        jitter_guard = probe_host_jitter_timers()
        if jitter_guard["active_units"]:
            units_csv = ", ".join(jitter_guard["active_units"])
            warnings.append(
                f"Background OS update unit(s) active on live FX3 DAQ host: {units_csv} "
                "(can cause multi-second CPU/I/O stalls and USB/Modbus jitter)"
            )
            hints.append(
                "Mask background apt timers on live DAQ IPC hosts: "
                "`sudo systemctl mask --now apt-daily.timer apt-daily-upgrade.timer unattended-upgrades.service`."
            )
    else:
        jitter_guard = {"checked": False, "skipped_reason": "not_live_fx3_host", "active_units": [], "units": {}}

    if syslibs["unresolved"]:
        miss_names = ", ".join(x["soname"] for x in syslibs["unresolved"])
        apt_pkgs = " ".join(sorted({x["apt_package"] for x in syslibs["unresolved"]}))
        issues.append(f"Missing host system runtime libraries: {miss_names}")
        hints.append(
            f"Install system packages (`sudo apt install -y {apt_pkgs}`) or redeploy bench slice with `--bundle-system-deps`."
        )

    # Layer 1 checks
    if st["profile"] in ("daq", "daq-pipe", "full"):
        for u in usb_list:
            if not u["superspeed_ok"]:
                issues.append(f"FX3 USB {u['sysfs']} ({u['vid_pid']}) negotiated {u['speed_mbps']} Mbps (USB 2.0 fallback)")
                hints.append("Reconnect FX3 to a blue USB 3.0 SuperSpeed port/cable (expected 5000 Mbps).")
            if u["rw_permission_ok"] is False:
                issues.append(f"No R/W permission on {u['devnode']}")
                hints.append("Install 99-muon-fx3.rules udev rule and add user to group `plugdev`.")
    if st["profile"] in ("slowctrl", "full"):
        for sp in serial_list:
            if not sp["rw_permission_ok"]:
                issues.append(f"No R/W permission on serial port {sp['device']}")
                hints.append("Add current user to group `dialout` (`sudo usermod -aG dialout $USER`).")
    if free_gib < 1.0:
        issues.append(f"Low free disk space in {data_dir}: {free_gib} GiB")
        hints.append("Clean old captures under ~/muon-bench/data/ before starting high-rate runs.")

    # Layer 2 checks
    for d in st["daemons"]:
        if not d["alive"]:
            issues.append(f"Daemon '{d['name']}' is NOT running")
            hints.append(f"Inspect `{os.path.relpath(d['log_file'], BENCH_DIR)}` via `./benchctl logs {d['name']}` and run `./benchctl restart`.")
        elif d["control_socket"] and not d["control_socket_present"]:
            issues.append(f"Daemon '{d['name']}' is running (pid={d['pid']}) but socket {d['control_socket']} is missing")

    gw_health = None
    if st.get("gateway_url"):
        local_gw = f"http://127.0.0.1:{manifest.get('gateway_port', 8080)}"
        try:
            with urllib.request.urlopen(f"{local_gw}/api/v1/capabilities", timeout=1.5) as resp:
                gw_health = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            issues.append(f"Gateway HTTP probe failed ({local_gw}/api/v1/capabilities): {exc}")

    # Layer 3 checks: live subsystem query + log error scan
    env = runtime_env(manifest)
    daq_status = None
    muonctl = os.path.join(BENCH_DIR, "bin", "muonctl")
    if any(d["name"] in ("daqd", "daq-replayd", "replay") and d["alive"] for d in st["daemons"]) and os.path.isfile(muonctl):
        res = subprocess.run([muonctl, "daq", "status", "--json"], env=env, capture_output=True, text=True)
        if res.returncode == 0:
            try:
                daq_status = json.loads(res.stdout)
            except ValueError:
                pass
        else:
            issues.append(f"muonctl daq status ControlBus call failed: {(res.stderr or res.stdout).strip()[:160]}")

    recent_errors = []
    for d in st["daemons"]:
        lf = d["log_file"]
        if not os.path.isfile(lf):
            continue
        lines = open(lf, encoding="utf-8", errors="replace").readlines()[-150:]
        for ln in lines:
            upper = ln.upper()
            if any(tok in upper for tok in ("ERROR", "FATAL", "FAULT", "EXCEPTION", "PERMISSION DENIED")):
                recent_errors.append({"daemon": d["name"], "line": ln.strip()})
    recent_errors = recent_errors[-10:]

    report = {
        "ok": len(issues) == 0,
        "profile": st["profile"],
        "bench_dir": BENCH_DIR,
        "layer1_hardware": {
            "fx3_usb_devices": usb_list,
            "serial_ports": serial_list,
            "data_free_gib": free_gib,
            "system_runtime_libs": syslibs,
            "host_jitter_guard": jitter_guard,
        },
        "layer2_processes_and_ipc": {
            "daemons": st["daemons"],
            "gateway_capabilities": gw_health,
        },
        "layer3_subsystem_and_logs": {
            "daq_status": daq_status,
            "recent_log_errors": recent_errors,
        },
        "issues": issues,
        "warnings": warnings,
        "hints": hints,
    }

    if as_json:
        print(json.dumps(report, indent=2))
        return 0 if report["ok"] else 1

    verdict = "HEALTHY" if report["ok"] else f"ATTENTION NEEDED ({len(issues)} issue(s))"
    print(f"=== Muon Bench 3-Layer Diagnosis [{verdict}] ===")
    print(f"Profile: {st['profile']} | Path: {BENCH_DIR} | Disk Free: {free_gib} GiB")
    print("\\n[Layer 1] Hardware, Permissions & Storage:")
    if usb_list:
        for u in usb_list:
            sp_tag = "OK SuperSpeed" if u["superspeed_ok"] else "WARN USB2 Fallback"
            perm_tag = "RW-OK" if u["rw_permission_ok"] else ("NO-PERM" if u["rw_permission_ok"] is False else "n/a")
            print(f"  - FX3 USB {u['sysfs']} ({u['vid_pid']}): {u['speed_mbps']} Mbps [{sp_tag}], perm={perm_tag}")
    else:
        print("  - FX3 USB: none detected on sysfs (use --mode mock or --replay if running offline)")
    if serial_list:
        for sp in serial_list:
            print(f"  - Serial {sp['device']}: {'RW-OK' if sp['rw_permission_ok'] else 'PERMISSION DENIED'}")

    print("\\n[Layer 2] Slice Daemons, UDS Sockets & HTTP:")
    for d in st["daemons"]:
        st_txt = f"UP (pid={d['pid']})" if d["alive"] else "DOWN"
        sock_txt = f", socket={'OK' if d['control_socket_present'] else 'MISSING'}" if d["control_socket"] else ""
        print(f"  - {d['name']:14}: {st_txt}{sock_txt}")
    if gw_health is not None:
        print(f"  - Gateway HTTP  : OK (slice_profile={gw_health.get('slice_profile')}, bench_direct_rpc={gw_health.get('bench_direct_domain_rpc')})")

    print("\\n[Layer 3] Subsystem State & Recent Log Errors:")
    if daq_status:
        print(
            f"  - DAQ FSM       : state={daq_status.get('state')} frames={daq_status.get('valid_frames')} "
            f"drops={daq_status.get('dropped_frames')} crc_err={daq_status.get('crc_errors')} "
            f"adm_online={daq_status.get('online_adm_mask')}"
        )
    if recent_errors:
        print("  - Recent log alerts:")
        for item in recent_errors:
            print(f"      [{item['daemon']}] {item['line']}")
    else:
        print("  - Logs          : 0 ERROR/FAULT lines in recent tail")

    if warnings:
        print("\\nHost Jitter / Advisory Warnings:")
        for msg in warnings:
            print(f"  [WARN] {msg}")
    if issues:
        print("\\nActionable Next Steps:")
        for idx, msg in enumerate(issues, 1):
            print(f"  {idx}. {msg}")
    if issues or warnings:
        for h in dict.fromkeys(hints):
            print(f"     -> Hint: {h}")
    return 0 if report["ok"] else 1


def cmd_logs(manifest, daemon_name=None, tail_lines=40):
    shown = 0
    for spec in manifest.get("daemons", []):
        if daemon_name and spec["name"] != daemon_name:
            continue
        lf = expand_placeholders(spec["log_file"])
        print(f"=== {spec['name']} ({lf}) ===")
        if not os.path.isfile(lf):
            print("  (log file not created yet)")
        else:
            lines = open(lf, encoding="utf-8", errors="replace").readlines()[-tail_lines:]
            for ln in lines:
                sys.stdout.write(ln)
        shown += 1
    if daemon_name and shown == 0:
        raise SystemExit(f"unknown daemon '{daemon_name}'")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Muon on-target modular bench controller")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("start")
    sub.add_parser("stop")
    sub.add_parser("restart")
    p_st = sub.add_parser("status")
    p_st.add_argument("--json", action="store_true")
    p_dg = sub.add_parser("diagnose")
    p_dg.add_argument("--json", action="store_true")
    p_lg = sub.add_parser("logs")
    p_lg.add_argument("daemon", nargs="?")
    p_lg.add_argument("-n", "--lines", type=int, default=40)
    sub.add_parser("env")
    sub.add_parser("prepare-syslibs")

    args = ap.parse_args()
    if args.cmd == "prepare-syslibs":
        print(json.dumps(probe_and_prepare_missing_syslibs(), indent=2))
        return 0
    if args.cmd == "env":
        print(open(os.path.join(BENCH_DIR, "env.sh"), encoding="utf-8").read(), end="")
        return 0
    manifest = load_manifest()
    if args.cmd == "start":
        return cmd_start(manifest)
    if args.cmd == "stop":
        return cmd_stop(manifest)
    if args.cmd == "restart":
        cmd_stop(manifest)
        return cmd_start(manifest)
    if args.cmd == "status":
        return cmd_status(manifest, as_json=args.json)
    if args.cmd == "diagnose":
        return cmd_diagnose(manifest, as_json=args.json)
    if args.cmd == "logs":
        return cmd_logs(manifest, daemon_name=args.daemon, tail_lines=args.lines)
    return 0


if __name__ == "__main__":
    sys.exit(main())
"""


def format_handoff_card(manifest):
    """Render the mandatory 5-item human-readable Bench Handoff Card."""
    host = manifest.get("host") or "localhost"
    dest = manifest.get("dest") or DEFAULT_BENCH_DEST
    prof = manifest["profile"]
    gw = manifest.get("gateway_url") or "(disabled; pass --with-gateway to enable HTTP/WS)"
    shas = ", ".join(f"{k}:{v['git_sha'][:7]}" for k, v in sorted((manifest.get("repositories") or {}).items()))

    if prof == "daq":
        manual = (
            f"`source {dest}/env.sh && muonctl shell` | "
            "`muonctl daq tui` | "
            "`muonctl daq board-params` | "
            f"`muonctl daq watch {dest}/config/daq_tune.toml` | "
            "`muonctl daq tap-raw --count 5`"
        )
    elif prof == "daq-pipe":
        manual = (
            f"`source {dest}/env.sh && muonctl shell --focus pipe` | "
            "`muonctl pipe status` | "
            f"`muonctl pipe watch {dest}/config/pipeline.toml` | "
            "`muonctl pipe set <stage.param=val>` | "
            f"Web `/workbench/` ({gw}/workbench/)"
        )
    elif prof == "slowctrl":
        dom = manifest.get("domain") or "hv"
        manual = (
            f"`source {dest}/env.sh && muonctl shell --focus {dom}` | "
            f"`muonctl {dom} status` | "
            "`muonctl tui` | "
            "`muonctl hw modbus`"
        )
    else:
        manual = (
            f"`source {dest}/env.sh && muonctl shell` | "
            "`muonctl status` | "
            "`muonctl actions` | "
            f"Web `/operator/` & `/workbench/` ({gw})"
        )

    prefix_cmd = f"ssh {host} " if not is_local_host(host) else ""
    return (
        "\n=== Bench Deployment Handoff Card ===\n"
        f"1. 部署位置 (Host & Path)   : {host}:{dest} (manifest: {dest}/DEPLOYMENT.json)\n"
        f"2. 激活切片 (Active Slice)  : --profile {prof} | Gateway: {gw} | SHAs: {shas}\n"
        f"3. 手动操控 (Manual Control): {manual}\n"
        f"4. 一键排障 (Diagnose/Logs) : `{prefix_cmd}{dest}/benchctl diagnose` | `{prefix_cmd}{dest}/benchctl logs`\n"
        f"5. 停机清理 (Stop)          : `{prefix_cmd}{dest}/benchctl stop` (or `muon bench stop {host}`)\n"
    )


def _find_installed_rel(sdk_dir, candidates, fallback):
    for rel in candidates:
        if os.path.exists(os.path.join(sdk_dir, rel)):
            return rel
    for root_d, _, files_d in os.walk(os.path.join(sdk_dir, "share")):
        for fn in files_d:
            if fn == "contracts.pb.bin":
                return os.path.relpath(os.path.join(root_d, fn), sdk_dir)
    return fallback


def sync_bench_bundle_to_remote(stage_tmp, ssh_target, remote_abs, *, log=print):
    """Stream developer bench slice to `ssh_target:remote_abs` over POSIX `tar | ssh` (zero `rsync` dependency).

    Preserves remote `data/`, `logs/`, and `run/` directories across slice upgrades (`daq -> daq-pipe -> full`).
    Note: This helper belongs exclusively to the developer inner-loop `muon bench` tool; formal OEM/release
    distributions (`muon dist`) never assume SSH or rsync transport.
    """
    log(f"=== [bench] streaming slice bundle to {ssh_target}:{remote_abs} via tar|ssh (preserving data/ & logs/)")
    clean_cmd = (
        f"mkdir -p {shlex.quote(remote_abs)} {shlex.quote(remote_abs)}/data {shlex.quote(remote_abs)}/logs {shlex.quote(remote_abs)}/run && "
        f"rm -rf {shlex.quote(remote_abs)}/bin {shlex.quote(remote_abs)}/lib {shlex.quote(remote_abs)}/lib64 "
        f"{shlex.quote(remote_abs)}/share {shlex.quote(remote_abs)}/python_site {shlex.quote(remote_abs)}/config && "
        f"tar -C {shlex.quote(remote_abs)} -xzf -"
    )
    tar_proc = subprocess.Popen(
        ["tar", "-C", stage_tmp, "--exclude=./data", "--exclude=./logs", "--exclude=./run", "-czf", "-", "."],
        stdout=subprocess.PIPE,
    )
    try:
        subprocess.run(["ssh", ssh_target, clean_cmd], stdin=tar_proc.stdout, check=True)
    finally:
        if tar_proc.stdout:
            tar_proc.stdout.close()
        tar_rc = tar_proc.wait()
    if tar_rc != 0:
        raise RuntimeError(f"local tar stream exited with rc={tar_rc}")
    return "tar_ssh"


def bench_deploy(
    ws,
    *,
    host="localhost",
    profile="daq",
    dest=DEFAULT_BENCH_DEST,
    preset="dev",
    with_gateway=False,
    gateway_port=8080,
    domain="hv",
    board_mode="fx3",
    board_variant="",
    replay_file="",
    config_bundle="",
    detector="",
    threshold_convention="",
    station_mode="auto",
    station_read_only=False,
    insecure_dev=False,
    bundle_system_deps=False,
    no_start=False,
    dry_run=False,
    log=print,
):
    """Build/stage the minimal slice bundle, deploy to `host:dest`, start slice, and print handoff card."""
    if threshold_convention and threshold_convention not in ("field_relative", "lab_absolute"):
        raise ValueError(
            f"invalid threshold_convention '{threshold_convention}' (expected field_relative or lab_absolute)"
        )
    if station_mode not in VALID_STATION_MODES:
        raise ValueError(
            f"invalid station_mode '{station_mode}' (expected one of {', '.join(VALID_STATION_MODES)})"
        )
    bundle_abs = os.path.abspath(os.path.expanduser(config_bundle)) if config_bundle else ""
    if bundle_abs and not os.path.isdir(bundle_abs):
        raise ValueError(f"config_bundle directory not found: {config_bundle}")

    bundle_dmap = os.path.join(bundle_abs, "device_map.toml") if bundle_abs else ""
    has_dmap = bool(bundle_dmap and os.path.isfile(bundle_dmap))
    has_topo = bool(bundle_abs and os.path.isfile(os.path.join(bundle_abs, "station_topology.toml")))
    has_camp = bool(bundle_abs and os.path.isfile(os.path.join(bundle_abs, "campaign.toml")))
    if station_mode == "auto":
        resolved_station_mode = "gen1" if (has_dmap and board_mode == "fx3" and not replay_file) else "sim"
    else:
        resolved_station_mode = station_mode
    shared_buses = discover_shared_modbus_buses(bundle_dmap) if resolved_station_mode == "gen1" else []

    repos = resolve_slice_repos(profile, with_gateway=with_gateway)
    tws = worktrees.trunk_workspace(ws)
    holder = target.current_lease_holder(ws)
    inv = target.load_bench_inventory(tws.topdir)

    host_meta = None
    if not is_local_host(host):
        host_meta = inv.get(host)
        if host_meta is not None:
            target.check_lease_available(tws.topdir, holder, host_meta["ssh_alias"])
            if host_meta.get("eth0_mac") and not dry_run:
                target.verify_board_identity(host_meta["ssh_alias"], host_meta["eth0_mac"])
        else:
            custom_key = host if host.startswith("custom:") else f"custom:{host}"
            target.check_lease_available(tws.topdir, holder, custom_key)

    use_gw = with_gateway or profile in ("daq-pipe", "full")
    raw_host = host[len("custom:") :] if host.startswith("custom:") else host
    gw_host_ip = "127.0.0.1" if is_local_host(host) else ((host_meta or {}).get("reserved_ip") or raw_host)
    gw_bind = "127.0.0.1" if is_local_host(host) else "0.0.0.0"
    gw_url = f"http://{gw_host_ip}:{int(gateway_port)}" if use_gw else ""

    daemons = build_slice_daemon_specs(
        profile,
        with_gateway=with_gateway,
        domain=domain,
        board_mode=board_mode,
        board_variant=board_variant,
        replay_file=replay_file,
        gateway_port=gateway_port,
        gateway_bind=gw_bind,
        station_mode=resolved_station_mode,
        station_read_only=station_read_only,
        shared_modbus_buses=shared_buses,
        has_topology_toml=has_topo,
        has_campaign_toml=has_camp,
    )

    repo_shas = {}
    for rname in repos:
        r = ws.get(rname)
        if r and r.cloned:
            repo_shas[rname] = {
                "git_sha": ops.git(r.abspath, "rev-parse", "HEAD") or "unknown",
                "branch": ops.git(r.abspath, "branch", "--show-current") or "detached",
            }

    manifest = {
        "schema": "muon.bench.deployment.v1",
        "profile": profile,
        "host": host,
        "dest": dest,
        "deployed_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "with_gateway": use_gw,
        "gateway_port": int(gateway_port) if use_gw else None,
        "gateway_url": gw_url,
        "domain": domain if profile == "slowctrl" else None,
        "board_mode": board_mode,
        "board_variant": board_variant,
        "replay_file": replay_file,
        "config_bundle": bundle_abs,
        "detector": detector,
        "threshold_convention": threshold_convention,
        "station_mode": resolved_station_mode,
        "station_read_only": bool(station_read_only),
        "shared_modbus_buses": shared_buses,
        "insecure_dev": bool(insecure_dev),
        "bundle_system_deps": bool(bundle_system_deps),
        "repositories": repo_shas,
        "daemons": daemons,
    }

    if dry_run:
        log(json.dumps(manifest, indent=2))
        log(format_handoff_card(manifest))
        return manifest

    is_arm_board = bool(host_meta and str(host_meta.get("arch", "")).lower() in ("aarch64", "arm64"))
    if not is_arm_board and not is_local_host(host):
        # Also check target profiles (`ok3568.yml` boards list)
        for tprof in target.load_targets(ws).values():
            bcfg = tprof.get("boards") or {}
            all_b = [*(bcfg.get("verify") or []), *(bcfg.get("bench") or [])]
            if host in all_b or (host_meta and host_meta.get("ssh_alias") in all_b):
                if tprof.get("arch") == "aarch64":
                    is_arm_board = True
                break

    if is_arm_board:
        raise WorkspaceError(
            f"remote ARM64 board '{host}' detected: run `muon target build {' '.join(repos)}` first; "
            "live physical board deploy requires explicit board confirmation"
        )

    if is_local_host(host):
        abs_dest = os.path.abspath(os.path.expanduser(dest))
        manifest["dest"] = abs_dest
        if os.path.isfile(os.path.join(abs_dest, "benchctl")) and os.path.isfile(os.path.join(abs_dest, "DEPLOYMENT.json")):
            subprocess.run([os.path.join(abs_dest, "benchctl"), "stop"], check=False)

        os.makedirs(abs_dest, exist_ok=True)
        cpp_repos = [r for r in repos if r != "ui"]
        dist.stage_native_sdk_prefix(
            ws,
            abs_dest,
            repos=cpp_repos,
            preset=preset,
            bundle_system_deps=bundle_system_deps,
            log=log,
        )
        if "ui" in repos:
            ui_repo = ws.get("ui")
            if ui_repo and ui_repo.cloned:
                web_src = os.path.join(ui_repo.abspath, "build", preset, "web_dist")
                if not os.path.isdir(web_src):
                    alt_web = os.path.join(ui_repo.abspath, "web", "dist")
                    if not os.path.isdir(alt_web):
                        subprocess.run(
                            ["npm", "--prefix", os.path.join(ui_repo.abspath, "web"), "run", "build"],
                            check=True,
                        )
                    web_src = alt_web
                if os.path.isdir(web_src):
                    dst_web = os.path.join(abs_dest, "share", "muon_gateway", "web")
                    os.makedirs(os.path.dirname(dst_web), exist_ok=True)
                    if os.path.isdir(dst_web):
                        shutil.rmtree(dst_web)
                    shutil.copytree(web_src, dst_web)

        # Install pure-Python `muon_sdk` directly into `<dest>/python_site` for instant scripting!
        inst_repo = ws.get("instrument")
        if inst_repo and inst_repo.cloned:
            py_pkg = os.path.join(inst_repo.abspath, "sdk", "python", "muon_sdk")
            if os.path.isdir(py_pkg):
                dst_py = os.path.join(abs_dest, "python_site", "muon_sdk")
                if os.path.isdir(dst_py):
                    shutil.rmtree(dst_py)
                shutil.copytree(py_pkg, dst_py)

        for sub in ("config", "run", "logs", "data", "data/raw", "data/tracks"):
            os.makedirs(os.path.join(abs_dest, sub), exist_ok=True)

        cfg_dir = os.path.join(abs_dest, "config")
        if bundle_abs:
            for item in sorted(os.listdir(bundle_abs)):
                if item == "gateway.toml":
                    continue
                src_item = os.path.join(bundle_abs, item)
                dst_item = os.path.join(cfg_dir, item)
                if os.path.isdir(src_item):
                    if os.path.isdir(dst_item):
                        shutil.rmtree(dst_item)
                    shutil.copytree(src_item, dst_item)
                elif os.path.isfile(src_item):
                    shutil.copy2(src_item, dst_item)
            rewrite_topology_ipc_dir(os.path.join(cfg_dir, "station_topology.toml"), abs_dest)

        # Write slice-minimal configs
        if profile in ("daq", "daq-pipe", "full"):
            daq_tune_path = os.path.join(cfg_dir, "daq_tune.toml")
            if not os.path.isfile(daq_tune_path):
                with open(daq_tune_path, "w", encoding="utf-8") as fh:
                    fh.write(
                        "# Hot-reloadable DAQ bench tuning parameters (`muonctl daq watch config/daq_tune.toml`)\n"
                        "trigger_layers = 3\n"
                        "fired_strips = 2\n"
                        "window_ticks = 28\n"
                        "deadtime_ticks = 0\n"
                        "adc_gain_code = 15\n"
                        "per_adm_k_sigma = [4.0, 4.0, 4.0]\n"
                    )
        if profile in ("daq-pipe", "full"):
            dst_pipe_toml = os.path.join(cfg_dir, "pipeline.toml")
            src_topo = os.path.join(abs_dest, "share", "muon_core", "topologies", "T1_standard_muon.toml")
            if not os.path.isfile(dst_pipe_toml) and os.path.isfile(src_topo):
                shutil.copy2(src_topo, dst_pipe_toml)
        if profile in ("slowctrl", "full"):
            dmap_path = os.path.join(cfg_dir, "device_map.toml")
            if not os.path.isfile(dmap_path):
                with open(dmap_path, "w", encoding="utf-8") as fh:
                    fh.write('schema_version = 2\n\n[boards]\n\n# Add board & domain bindings here\n')
        if use_gw:
            desc_rel = _find_installed_rel(
                abs_dest,
                ("share/muon_contracts/contracts.pb.bin", "share/muon_contracts/descriptors/contracts.pb.bin"),
                "share/muon_contracts/contracts.pb.bin",
            )
            web_rel = _find_installed_rel(
                abs_dest,
                ("share/muon_gateway/web", "share/muon_ui/web"),
                "share/muon_gateway/web",
            )
            with open(os.path.join(cfg_dir, "gateway.toml"), "w", encoding="utf-8") as fh:
                fh.write(
                    render_gateway_toml(
                        profile,
                        bench_dir_expr=abs_dest,
                        gateway_bind=gw_bind,
                        gateway_port=gateway_port,
                        domain=domain,
                        descriptor_rel=desc_rel,
                        web_rel=web_rel,
                        allow_insecure_dev=insecure_dev,
                    )
                )
            with open(os.path.join(cfg_dir, "gateway_url.txt"), "w", encoding="utf-8") as fh:
                fh.write(gw_url + "\n")

        with open(os.path.join(abs_dest, "DEPLOYMENT.json"), "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, indent=2)
            fh.write("\n")

        env_path = os.path.join(abs_dest, "env.sh")
        with open(env_path, "w", encoding="utf-8") as fh:
            fh.write(render_env_sh(detector=detector, threshold_convention=threshold_convention))
        os.chmod(env_path, 0o755)

        bctl_path = os.path.join(abs_dest, "benchctl")
        with open(bctl_path, "w", encoding="utf-8") as fh:
            fh.write(render_benchctl_script())
        os.chmod(bctl_path, 0o755)

        if not no_start:
            rc = subprocess.run([bctl_path, "start"]).returncode
            if rc != 0:
                raise RuntimeError(f"slice '{profile}' failed startup check; run `{bctl_path} diagnose`")
        log(format_handoff_card(manifest))
        return manifest

    # Remote x86_64 SSH bench host deployment
    stage_tmp = os.path.join(ws.topdir, "build", "bench_stage", profile)
    if os.path.isdir(stage_tmp):
        shutil.rmtree(stage_tmp)
    bench_deploy(
        ws,
        host="localhost",
        profile=profile,
        dest=stage_tmp,
        preset=preset,
        with_gateway=with_gateway,
        gateway_port=gateway_port,
        domain=domain,
        board_mode=board_mode,
        board_variant=board_variant,
        replay_file=replay_file,
        config_bundle=config_bundle,
        detector=detector,
        threshold_convention=threshold_convention,
        station_mode=resolved_station_mode,
        station_read_only=station_read_only,
        insecure_dev=insecure_dev,
        bundle_system_deps=bundle_system_deps,
        no_start=True,
        log=log,
    )
    ssh_target = host_meta["ssh_alias"] if host_meta else (host[len("custom:") :] if host.startswith("custom:") else host)
    remote_dest_expr = dest
    subprocess.run(
        ["ssh", ssh_target, f"if [ -x {remote_dest_expr}/benchctl ]; then {remote_dest_expr}/benchctl stop || true; fi && mkdir -p {remote_dest_expr}"],
        check=True,
    )
    remote_abs = subprocess.check_output(
        ["ssh", ssh_target, f"cd {remote_dest_expr} && pwd"], text=True
    ).strip()
    manifest["host"] = ssh_target
    manifest["dest"] = remote_abs
    rewrite_topology_ipc_dir(os.path.join(stage_tmp, "config", "station_topology.toml"), remote_abs)
    if use_gw:
        desc_rel = _find_installed_rel(
            stage_tmp,
            ("share/muon_contracts/contracts.pb.bin",),
            "share/muon_contracts/contracts.pb.bin",
        )
        web_rel = _find_installed_rel(
            stage_tmp,
            ("share/muon_gateway/web",),
            "share/muon_gateway/web",
        )
        with open(os.path.join(stage_tmp, "config", "gateway.toml"), "w", encoding="utf-8") as fh:
            fh.write(
                render_gateway_toml(
                    profile,
                    bench_dir_expr=remote_abs,
                    gateway_bind="0.0.0.0",
                    gateway_port=gateway_port,
                    domain=domain,
                    descriptor_rel=desc_rel,
                    web_rel=web_rel,
                    allow_insecure_dev=insecure_dev,
                )
            )
        with open(os.path.join(stage_tmp, "config", "gateway_url.txt"), "w", encoding="utf-8") as fh:
            fh.write(gw_url + "\n")
    with open(os.path.join(stage_tmp, "DEPLOYMENT.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)
        fh.write("\n")

    sync_bench_bundle_to_remote(stage_tmp, ssh_target, remote_abs, log=log)
    if not no_start:
        rc = subprocess.run(["ssh", ssh_target, f"{shlex.quote(remote_abs)}/benchctl start"]).returncode
        if rc != 0:
            raise RuntimeError(f"remote slice '{profile}' failed startup; run `muon bench diagnose {ssh_target}`")
    log(format_handoff_card(manifest))
    return manifest


def run_benchctl(ws, subcmd, *, host="localhost", dest=DEFAULT_BENCH_DEST, extra_args=()):
    """Invoke `benchctl <subcmd>` locally or over SSH."""
    if is_local_host(host):
        abs_dest = os.path.abspath(os.path.expanduser(dest))
        bctl = os.path.join(abs_dest, "benchctl")
        if not os.path.isfile(bctl):
            raise WorkspaceError(f"no bench deployment found at {abs_dest} (missing benchctl)")
        return subprocess.run([bctl, subcmd, *extra_args]).returncode

    tws = worktrees.trunk_workspace(ws)
    inv = target.load_bench_inventory(tws.topdir)
    host_meta = inv.get(host)
    ssh_target = host_meta["ssh_alias"] if host_meta else (host[len("custom:") :] if host.startswith("custom:") else host)
    if subcmd in ("stop", "restart", "start"):
        lease_key = host_meta["ssh_alias"] if host_meta is not None else (host if host.startswith("custom:") else f"custom:{host}")
        target.check_lease_available(tws.topdir, target.current_lease_holder(ws), lease_key)
    quoted_extra = " ".join(shlex.quote(str(a)) for a in extra_args)
    return subprocess.run(
        ["ssh", ssh_target, f"{dest}/benchctl {shlex.quote(subcmd)} {quoted_extra}"],
    ).returncode
