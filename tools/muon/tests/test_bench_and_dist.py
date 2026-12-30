"""Unit tests for `muon bench` slice profiles/benchctl and `muon dist` wheel/SBOM builders."""

import json
import os
import subprocess
import sys
import zipfile

from muon_cli import bench, cli, dist


def test_cli_parses_bench_and_dist_commands():
    parser = cli.build_parser()
    a_dep = parser.parse_args(
        ["bench", "deploy", "jw-muon-150test", "--profile", "daq", "--with-gateway", "--port", "18080", "--dry-run"]
    )
    assert a_dep.cmd == "bench"
    assert a_dep.bench_cmd == "deploy"
    assert a_dep.host == "jw-muon-150test"
    assert a_dep.profile == "daq"
    assert a_dep.with_gateway is True
    assert a_dep.port == 18080
    assert a_dep.dry_run is True

    a_diag = parser.parse_args(["bench", "diagnose", "localhost", "--json"])
    assert a_diag.bench_cmd == "diagnose"
    assert a_diag.as_json is True

    a_dist = parser.parse_args(["dist", "--preset", "release", "--verify-canary", "--no-tarball"])
    assert a_dist.cmd == "dist"
    assert a_dist.preset == "release"
    assert a_dist.verify_canary is True
    assert a_dist.no_tarball is True


def test_slice_repo_minimization_and_gateway_quarantine():
    # DAQ slice includes `core` and `instrument` for unified `muonctl daq` (replacing retired `muon_daqctl`),
    # skips `gateway`/`ui` when `--with-gateway` is omitted, and launches ONLY `muon-daqd` (+ optional `muon-gatewayd`).
    assert bench.resolve_slice_repos("daq", with_gateway=False) == [
        "contracts", "backbone", "core", "daq", "instrument"
    ]
    assert bench.resolve_slice_repos("daq", with_gateway=True) == [
        "contracts", "backbone", "core", "daq", "instrument", "gateway", "ui"
    ]
    assert [d["binary"] for d in bench.build_slice_daemon_specs("daq", with_gateway=False)] == [
        "bin/muon-daqd"
    ]
    assert [d["binary"] for d in bench.build_slice_daemon_specs("daq", with_gateway=True)] == [
        "bin/muon-daqd", "bin/muon-gatewayd"
    ]
    assert "ui" not in bench.resolve_slice_repos("slowctrl", with_gateway=False)

    full_specs = {d["name"]: d for d in bench.build_slice_daemon_specs("full")}
    assert set(full_specs.keys()) == {"daqd", "piped", "telemd", "stationd", "gatewayd"}
    assert full_specs["telemd"]["binary"] == "bin/muon-telemd"
    assert "--state-endpoint" in full_specs["telemd"]["args"]
    assert "--control-endpoint" in full_specs["telemd"]["args"]
    assert "--state-sub" not in full_specs["telemd"]["args"]
    # BENCH-QUAL-01: stationd in --profile full must disable internal telem-control bind so
    # inherited MUON_TELEM_CONTROL in env.sh/benchctl never collides with external muon-telemd.
    st_args = full_specs["stationd"]["args"]
    assert "--telem-control" in st_args
    assert st_args[st_args.index("--telem-control") + 1] == "none"

    # Non-full slices opt into bench_direct_domain_rpc = true; full keeps ADR-025 false!
    gw_daq = bench.render_gateway_toml("daq", bench_dir_expr="/opt/bench")
    assert "bench_direct_domain_rpc = true" in gw_daq
    assert 'slice_profile = "daq"' in gw_daq
    assert "[backbone.control_endpoints]" in gw_daq
    assert '"state/daq/"' in gw_daq
    assert 'daq = "ipc:///opt/bench/run/muon-daq.control.ipc"' in gw_daq

    gw_full = bench.render_gateway_toml("full", bench_dir_expr="/opt/bench")
    assert "bench_direct_domain_rpc = false" in gw_full
    assert 'slice_profile = "full"' in gw_full
    assert "[backbone.control_endpoints]" in gw_full
    assert 'telemetry_history = "ipc:///opt/bench/run/muon-telem.control.ipc"' in gw_full
    assert '"state/instrument/"' in gw_full
    assert '"event/"' in gw_full


def test_benchctl_status_and_three_layer_diagnose(tmp_path):
    bdir = tmp_path / "muon-bench"
    for sub in ("bin", "config", "run", "logs", "data"):
        (bdir / sub).mkdir(parents=True)

    # Dummy long-lived daemon script to test benchctl start -> status -> diagnose -> stop lifecycle.
    dummy_bin = bdir / "bin" / "dummy_daqd"
    dummy_bin.write_text(
        "#!/usr/bin/env python3\n"
        "import os, signal, sys, time\n"
        "sock = sys.argv[1]\n"
        "open(sock, 'w').write('ok')\n"
        "signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))\n"
        "while True:\n"
        "    time.sleep(0.2)\n",
        encoding="utf-8",
    )
    dummy_bin.chmod(0o755)

    manifest = {
        "schema": "muon.bench.deployment.v1",
        "profile": "daq",
        "host": "localhost",
        "dest": str(bdir),
        "deployed_utc": "2026-12-28T00:00:00Z",
        "gateway_url": "",
        "repositories": {"daq": {"git_sha": "abcdef123456", "branch": "main"}},
        "daemons": [
            {
                "name": "daqd",
                "binary": "bin/dummy_daqd",
                "args": ["{run_dir}/muon-daq.control.ipc"],
                "control_socket": "{run_dir}/muon-daq.control.ipc",
                "state_socket": "",
                "log_file": "{logs_dir}/daqd.log",
            }
        ],
    }
    (bdir / "DEPLOYMENT.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (bdir / "env.sh").write_text(bench.render_env_sh(), encoding="utf-8")
    bctl = bdir / "benchctl"
    bctl.write_text(bench.render_benchctl_script(), encoding="utf-8")
    bctl.chmod(0o755)

    try:
        subprocess.run([sys.executable, str(bctl), "start"], check=True)
        st_out = subprocess.check_output([sys.executable, str(bctl), "status", "--json"], text=True)
        st_doc = json.loads(st_out)
        assert st_doc["profile"] == "daq"
        assert st_doc["daemons"][0]["alive"] is True
        assert st_doc["daemons"][0]["control_socket_present"] is True

        diag_out = subprocess.check_output([sys.executable, str(bctl), "diagnose", "--json"], text=True)
        diag_doc = json.loads(diag_out)
        assert diag_doc["ok"] is True, diag_doc
        assert diag_doc["layer1_hardware"]["data_free_gib"] >= 0.0
    finally:
        subprocess.run([sys.executable, str(bctl), "stop"], check=False)

    st_after = subprocess.run([sys.executable, str(bctl), "status"], capture_output=True)
    assert st_after.returncode != 0

    card = bench.format_handoff_card(manifest)
    assert "Bench Deployment Handoff Card" in card
    assert "--profile daq" in card
    assert "muonctl daq tui" in card
    assert "muonctl daq tap-raw --count 5" in card
    assert "benchctl diagnose" in card


def test_build_python_wheels_pure_and_abi3(tmp_path):
    py_src = tmp_path / "py_src"
    pkg = py_src / "muon_sdk"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("VERSION = '0.3.0a1'\n", encoding="utf-8")
    (pkg / "py.typed").write_text("", encoding="utf-8")
    native_dir = tmp_path / "native"
    native_dir.mkdir()
    (native_dir / "_muon_sdk.abi3.so").write_bytes(b"\x7fELFdummy")

    out_dir = tmp_path / "wheels"
    wheels = dist.build_python_wheels(str(py_src), str(out_dir), native_so_dir=str(native_dir), arch_tag="x86_64")
    assert len(wheels) == 2
    pure_whl = [w for w in wheels if w.endswith("py3-none-any.whl")][0]
    abi_whl = [w for w in wheels if "cp312-abi3-linux_x86_64.whl" in w][0]

    with zipfile.ZipFile(pure_whl) as zf:
        names = set(zf.namelist())
        assert "muon_sdk/__init__.py" in names
        assert not any(n.endswith(".so") for n in names)

    with zipfile.ZipFile(abi_whl) as zf:
        names = set(zf.namelist())
        assert "muon_sdk/_muon_sdk.abi3.so" in names

    # ADR-032 §4: embedded ARM64 targets must never emit Python SDK wheels.
    import pytest
    with pytest.raises(ValueError, match="x86_64 hosts only"):
        dist.build_python_wheels(str(py_src), str(tmp_path / "arm_wheels"), arch_tag="aarch64")


def test_bench_config_options_and_isolated_fallback_system_runtime_libs(tmp_path, monkeypatch):
    # 1. CLI & env/gateway rendering for --config-bundle, --detector, --threshold-convention, --insecure-dev, --bundle-system-deps
    parser = cli.build_parser()
    a_dep = parser.parse_args(
        [
            "bench",
            "deploy",
            "jw-muon-150test",
            "--profile",
            "full",
            "--detector",
            "150only",
            "--threshold-convention",
            "lab_absolute",
            "--insecure-dev",
            "--bundle-system-deps",
            "--dry-run",
        ]
    )
    assert a_dep.detector == "150only"
    assert a_dep.threshold_convention == "lab_absolute"
    assert a_dep.insecure_dev is True
    assert a_dep.bundle_system_deps is True

    env_txt = bench.render_env_sh(detector="150only", threshold_convention="lab_absolute")
    assert "MUON_PIPE_DETECTOR=150only" in env_txt
    assert "MUON_DAQ_THRESHOLD_CONVENTION=lab_absolute" in env_txt
    assert "prepare-syslibs" in env_txt

    gw_dev = bench.render_gateway_toml("full", bench_dir_expr="/opt/bench", allow_insecure_dev=True)
    assert "allow_insecure_dev = true" in gw_dev

    # 2. stage_fallback_system_runtime_libs NEVER pollutes <sdk>/lib/ (keeping DT_RUNPATH pure Muon .so
    #    so preinstalled host system libs are never hijacked), staging ONLY into <sdk>/lib/fallback/.
    sdk_dir = tmp_path / "sdk"
    (sdk_dir / "bin").mkdir(parents=True)
    (sdk_dir / "lib").mkdir(parents=True)
    fake_exe = sdk_dir / "bin" / "muon-stationd"
    fake_exe.write_bytes(b"\x7fELFdummy")
    fake_sys_lib = tmp_path / "usr_lib"
    fake_sys_lib.mkdir()
    real_zmq = fake_sys_lib / "libzmq.so.5.2.5"
    real_zmq.write_bytes(b"zmq_so")
    soname_zmq = fake_sys_lib / "libzmq.so.5"
    soname_zmq.symlink_to(real_zmq.name)
    real_modbus = fake_sys_lib / "libmodbus.so.5.1.0"
    real_modbus.write_bytes(b"modbus_so")
    soname_modbus = fake_sys_lib / "libmodbus.so.5"
    soname_modbus.symlink_to(real_modbus.name)
    fake_libc = fake_sys_lib / "libc.so.6"
    fake_libc.write_bytes(b"libc_so")

    def fake_run(cmd, *args, **kwargs):
        if cmd and cmd[0] == "ldd":
            out = (
                f"\tlibzmq.so.5 => {soname_zmq} (0x00007f01)\n"
                f"\tlibmodbus.so.5 => {soname_modbus} (0x00007f02)\n"
                f"\tlibc.so.6 => {fake_libc} (0x00007f03)\n"
            )
            return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")
        raise AssertionError(f"unexpected subprocess.run: {cmd}")

    monkeypatch.setattr(dist.subprocess, "run", fake_run)
    bundled = dist.stage_fallback_system_runtime_libs(str(sdk_dir), log=lambda *_: None)
    assert bundled == ["libmodbus.so.5", "libzmq.so.5"]
    # Pure <sdk>/lib/ MUST NOT contain libzmq or libmodbus!
    assert not (sdk_dir / "lib" / "libzmq.so.5").exists()
    assert not (sdk_dir / "lib" / "libmodbus.so.5").exists()
    # Isolated <sdk>/lib/fallback/ holds the opt-in fallback SONAMEs.
    assert (sdk_dir / "lib" / "fallback" / "libzmq.so.5.2.5").is_file()
    assert (sdk_dir / "lib" / "fallback" / "libzmq.so.5").is_symlink()
    assert (sdk_dir / "lib" / "fallback" / "libmodbus.so.5.1.0").is_file()
    assert (sdk_dir / "lib" / "fallback" / "libmodbus.so.5").is_symlink()
    assert not (sdk_dir / "lib" / "fallback" / "libc.so.6").exists()


def test_hardware_slowctrl_mbusd_autodiscovery_and_topology_ipc_rehoming(tmp_path):
    cfg_dir = tmp_path / "shentie4_cfg"
    cfg_dir.mkdir()
    dmap = cfg_dir / "device_map.toml"
    dmap.write_text(
        'schema_version = 1\n'
        'machine_id = "shentie-device-4"\n'
        '[buses.bus_hv_rtu]\n'
        'uri = "rtu:///dev/ttyS0?baud=19200&parity=N&data=8&stop=1"\n'
        'shared = false\n'
        '[buses.bus_box_tcp]\n'
        'uri = "tcp://192.168.0.7:1330"\n'
        'shared = true\n'
        'mux_listen_uri = "tcp://127.0.0.1:15330"\n'
        '[buses.bus_ext_tcp]\n'
        'uri = "tcp://192.168.0.7:1331"\n'
        'shared = true\n'
        'mux_listen_uri = "tcp://127.0.0.1:15331"\n',
        encoding="utf-8",
    )
    topo = cfg_dir / "station_topology.toml"
    topo.write_text(
        'schema_version = 1\n'
        '[domains.hv]\n'
        'presence = "required"\n'
        'control_endpoint = "ipc:///tmp/muon-station.control.ipc"\n'
        'state_endpoint = "ipc:///tmp/muon-station.state.ipc"\n',
        encoding="utf-8",
    )

    shared = bench.discover_shared_modbus_buses(str(dmap))
    assert shared == ["bus_box_tcp", "bus_ext_tcp"]

    specs = bench.build_slice_daemon_specs(
        "full",
        station_mode="gen1",
        station_read_only=True,
        shared_modbus_buses=shared,
        has_topology_toml=True,
        has_campaign_toml=True,
    )
    names = [s["name"] for s in specs]
    # Shared mbusd proxies MUST start before stationd!
    assert names[:2] == ["mbusd-bus_box_tcp", "mbusd-bus_ext_tcp"]
    st = next(s for s in specs if s["name"] == "stationd")
    assert "--mode" in st["args"] and st["args"][st["args"].index("--mode") + 1] == "gen1"
    assert "--role" in st["args"] and st["args"][st["args"].index("--role") + 1] == "full"
    assert "--adopt-running" in st["args"]
    assert "--read-only" in st["args"]

    bench.rewrite_topology_ipc_dir(str(topo), "/home/muon/muon-bench")
    rewritten = topo.read_text(encoding="utf-8")
    assert "ipc:///home/muon/muon-bench/run/muon-station.control.ipc" in rewritten
    assert "ipc:///tmp/" not in rewritten


def test_benchctl_diagnose_warns_on_active_apt_timers_for_live_fx3_host(tmp_path):
    """TD-QUAL-28: benchctl diagnose warns (without failing ok) when apt timers are active on live FX3 DAQ hosts."""
    bdir = tmp_path / "muon-bench"
    for sub in ("bin", "config", "run", "logs", "data"):
        (bdir / sub).mkdir(parents=True)

    dummy_bin = bdir / "bin" / "dummy_daqd"
    dummy_bin.write_text(
        "#!/usr/bin/env python3\n"
        "import signal, sys, time\n"
        "open(sys.argv[1], 'w').write('ok')\n"
        "signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))\n"
        "while True:\n"
        "    time.sleep(0.2)\n",
        encoding="utf-8",
    )
    dummy_bin.chmod(0o755)

    # Synthetic sysfs USB FX3 device (04b4:00f1 at 5000 Mbps)
    fx3_dir = tmp_path / "sysfs_usb" / "2-1"
    fx3_dir.mkdir(parents=True)
    (fx3_dir / "idVendor").write_text("04b4\n", encoding="utf-8")
    (fx3_dir / "idProduct").write_text("00f1\n", encoding="utf-8")
    (fx3_dir / "speed").write_text("5000\n", encoding="utf-8")

    # Fake systemctl reporting apt-daily-upgrade.timer as enabled/active
    fake_systemctl = tmp_path / "fake_systemctl"
    fake_systemctl.write_text(
        "#!/usr/bin/env python3\n"
        "import sys\n"
        "action, unit = sys.argv[1], sys.argv[2]\n"
        "if unit == 'apt-daily-upgrade.timer':\n"
        "    print('enabled' if action == 'is-enabled' else 'active')\n"
        "    sys.exit(0)\n"
        "print('masked' if action == 'is-enabled' else 'inactive')\n"
        "sys.exit(3)\n",
        encoding="utf-8",
    )
    fake_systemctl.chmod(0o755)

    manifest = {
        "schema": "muon.bench.deployment.v1",
        "profile": "daq",
        "board_mode": "fx3",
        "host": "localhost",
        "dest": str(bdir),
        "deployed_utc": "2026-12-30T00:00:00Z",
        "gateway_url": "",
        "repositories": {"daq": {"git_sha": "abcdef123456", "branch": "main"}},
        "daemons": [
            {
                "name": "daqd",
                "binary": "bin/dummy_daqd",
                "args": ["{run_dir}/muon-daq.control.ipc"],
                "control_socket": "{run_dir}/muon-daq.control.ipc",
                "state_socket": "",
                "log_file": "{logs_dir}/daqd.log",
            }
        ],
    }
    (bdir / "DEPLOYMENT.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (bdir / "env.sh").write_text(bench.render_env_sh(), encoding="utf-8")
    bctl = bdir / "benchctl"
    bctl.write_text(bench.render_benchctl_script(), encoding="utf-8")
    bctl.chmod(0o755)

    env = dict(os.environ)
    env["MUON_BENCH_SYSFS_USB_GLOB"] = str(tmp_path / "sysfs_usb" / "*" / "idVendor")
    env["MUON_BENCH_SYSTEMCTL_BIN"] = str(fake_systemctl)

    try:
        subprocess.run([sys.executable, str(bctl), "start"], check=True, env=env)
        diag_out = subprocess.check_output(
            [sys.executable, str(bctl), "diagnose", "--json"], text=True, env=env
        )
        diag_doc = json.loads(diag_out)
        assert diag_doc["ok"] is True, diag_doc
        jg = diag_doc["layer1_hardware"]["host_jitter_guard"]
        assert jg["checked"] is True
        assert "apt-daily-upgrade.timer" in jg["active_units"]
        assert any("apt-daily-upgrade.timer" in w for w in diag_doc["warnings"])
        assert any("systemctl mask --now" in h for h in diag_doc["hints"])
    finally:
        subprocess.run([sys.executable, str(bctl), "stop"], check=False, env=env)

