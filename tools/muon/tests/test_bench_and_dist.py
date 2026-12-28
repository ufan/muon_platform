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
