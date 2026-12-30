from __future__ import annotations

import pathlib
import re
import subprocess


PLATFORM_ROOT = pathlib.Path(__file__).resolve().parents[3]
INSTALLER = PLATFORM_ROOT / "tools" / "install_systemd_units.sh"

EXPECTED_UNITS = [
    "muon.target",
    "muon-mbusd@.service",
    "muon-daqd.service",
    "muon-piped.service",
    "muon-stationd.service",
    "muon-telemd.service",
    "muon-gatewayd.service",
]


def test_install_systemd_units_system_mode(tmp_path: pathlib.Path) -> None:
    unit_dir = tmp_path / "etc" / "systemd" / "system"
    tmpfiles_dir = tmp_path / "etc" / "tmpfiles.d"
    config_dir = tmp_path / "etc" / "muon"
    data_dir = tmp_path / "var" / "lib" / "muon"
    runtime_dir = tmp_path / "run" / "muon"
    prefix = tmp_path / "opt" / "muon"

    res = subprocess.run(
        [
            str(INSTALLER),
            "--system",
            "--user-name",
            "muon",
            "--prefix",
            str(prefix),
            "--config-dir",
            str(config_dir),
            "--data-dir",
            str(data_dir),
            "--runtime-dir",
            str(runtime_dir),
            "--unit-dir",
            str(unit_dir),
            "--tmpfiles-dir",
            str(tmpfiles_dir),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    assert "system mode" in res.stdout

    for u in EXPECTED_UNITS:
        p = unit_dir / u
        assert p.is_file(), f"missing rendered unit {u}"
        txt = p.read_text(encoding="utf-8")
        assert not re.findall(r"@[A-Z0-9_]+@", txt), f"unresolved token in {u}"

    env_txt = (config_dir / "muon.env").read_text(encoding="utf-8")
    assert "MUON_STATION_MODE=gen1" in env_txt
    assert "MUON_STATION_ID=station-unconfigured" in env_txt
    assert "shentie-device-4" not in env_txt
    assert "MUON_DAQ_MAX_RETAINED_SEGMENTS=" in env_txt
    assert "MUON_TRACKS_MAX_RETAINED_SEGMENTS=" in env_txt
    assert "MUON_TELEM_MAX_ROWS=" in env_txt

    telem_txt = (unit_dir / "muon-telemd.service").read_text(encoding="utf-8")
    assert "shentie-device-4" not in telem_txt
    assert f"ExecStart={prefix}/bin/muon-telemd" in telem_txt
    assert f"--state-endpoint ipc://{runtime_dir}/muon-station.state.ipc" in telem_txt
    assert f"--state-endpoint ipc://{runtime_dir}/muon-pipe.state.ipc" in telem_txt
    assert f"--state-endpoint ipc://{runtime_dir}/muon-daq.state.ipc" in telem_txt
    assert f"--control-endpoint ipc://{runtime_dir}/muon-telem.control.ipc" in telem_txt
    assert f"--sqlite-spool {data_dir}/telem/telemetry_spool.sqlite" in telem_txt
    assert "--max-sqlite-rows ${MUON_TELEM_MAX_ROWS}" in telem_txt
    assert f"--spool-path {data_dir}/telem/telemetry_spool.jsonl" in telem_txt
    assert "--max-spool-bytes ${MUON_TELEM_MAX_SPOOL_BYTES}" in telem_txt
    assert "SyslogIdentifier=muon-telemd" in telem_txt
    # TD-QUAL-28: muon-telemd stays at default priority; DAQ/slow-control/pipeline units get Nice=-5 + IO priority
    assert "Nice=-5" not in telem_txt

    for prio_unit in ("muon-daqd.service", "muon-stationd.service", "muon-mbusd@.service", "muon-piped.service"):
        ptxt = (unit_dir / prio_unit).read_text(encoding="utf-8")
        assert "Nice=-5" in ptxt, f"missing Nice=-5 in {prio_unit}"
        assert "IOSchedulingClass=best-effort" in ptxt, f"missing IOSchedulingClass in {prio_unit}"
        assert "IOSchedulingPriority=2" in ptxt, f"missing IOSchedulingPriority in {prio_unit}"

    station_txt = (unit_dir / "muon-stationd.service").read_text(encoding="utf-8")
    assert "Environment=MUON_STATION_MODE=gen1" in station_txt
    assert "User=muon" in station_txt
    assert "SupplementaryGroups=plugdev dialout" in station_txt
    assert f"ExecStart={prefix}/bin/muon-stationd" in station_txt
    assert f"--control-endpoint ipc://{runtime_dir}/muon-station.control.ipc" in station_txt
    assert f"--daq-control ipc://{runtime_dir}/muon-daq.control.ipc" in station_txt
    assert f"--pipe-control ipc://{runtime_dir}/muon-pipe.control.ipc" in station_txt
    assert f"--contracts-dir {prefix}/share/muon_core/contracts" in station_txt
    assert "--channel-map ${MUON_CHANNEL_MAP}" in station_txt
    assert f"--db-dir {data_dir}" in station_txt
    assert f"--conditions-db {data_dir}/conditions" in station_txt
    assert f"--config {config_dir}/campaign.toml" in station_txt
    assert f"--calib-bin {prefix}/bin/muon-pipe" in station_txt

    mbusd_txt = (unit_dir / "muon-mbusd@.service").read_text(encoding="utf-8")
    assert f"ExecStart={prefix}/bin/muon-mbusd" in mbusd_txt
    assert "Type=simple" in mbusd_txt
    assert "--log-file" not in mbusd_txt
    assert "--log-level" not in mbusd_txt

    gw_txt = (unit_dir / "muon-gatewayd.service").read_text(encoding="utf-8")
    assert "After=muon-stationd.service muon-piped.service" in gw_txt
    assert f"ExecStart={prefix}/bin/muon-gatewayd" in gw_txt
    assert f"--config {config_dir}/gateway.toml" in gw_txt
    assert "--host ${MUON_GATEWAY_HOST}" in gw_txt
    assert "--port ${MUON_GATEWAY_PORT}" in gw_txt

    gw_toml = (config_dir / "gateway.toml").read_text(encoding="utf-8")
    assert f'web_root = "{prefix}/share/muon_gateway/web"' in gw_toml
    assert 'cors_allowed_origin = "*"' in gw_toml
    assert "bench_direct_domain_rpc = true" not in gw_toml
    assert "control_timeout_ms = 5000" in gw_toml
    assert "[backbone.control_endpoints]" in gw_toml
    assert f'descriptor_file = "{prefix}/share/muon_contracts/contracts.pb.bin"' in gw_toml
    assert f'instrument = "ipc://{runtime_dir}/muon-station.control.ipc"' in gw_toml
    assert f'config = "ipc://{runtime_dir}/muon-station.control.ipc"' in gw_toml
    assert f'pipeline = "ipc://{runtime_dir}/muon-pipe.control.ipc"' in gw_toml
    assert f'telemetry_history = "ipc://{runtime_dir}/muon-telem.control.ipc"' in gw_toml
    for forbidden in (
        "daq =",
        "lv =",
        "hv =",
        "gas =",
        '"env/internal" =',
        '"env/external" =',
        '"vibration/internal" =',
        '"vibration/external" =',
        "pose =",
        "regime =",
    ):
        assert forbidden not in gw_toml
    assert 'default_app = "operator"' in gw_toml
    assert 'enabled_apps = ["monitor", "operator", "workbench", "lab"]' in gw_toml
    assert f'"ipc://{runtime_dir}/muon-station.state.ipc"' in gw_toml
    assert f'"ipc://{runtime_dir}/muon-pipe.state.ipc"' in gw_toml
    assert f'"ipc://{runtime_dir}/muon-daq.state.ipc"' in gw_toml

    pipe_txt = (unit_dir / "muon-piped.service").read_text(encoding="utf-8")
    assert f"ExecStart={prefix}/bin/muon-piped" in pipe_txt
    assert f"--data-endpoint ipc://{runtime_dir}/muon-daq.data.ipc" in pipe_txt
    assert f"--state-endpoint ipc://{runtime_dir}/muon-pipe.state.ipc" in pipe_txt
    assert f"--control-endpoint ipc://{runtime_dir}/muon-pipe.control.ipc" in pipe_txt
    assert "SyslogIdentifier=muon-piped" in pipe_txt
    assert "--site-config ${MUON_PIPE_SITE_CONFIG}" in pipe_txt
    assert f"Environment=MUON_PIPE_SITE_CONFIG={config_dir}/site_config" in pipe_txt

    tmpf = (tmpfiles_dir / "muon.conf").read_text(encoding="utf-8")
    assert f"d {data_dir}/tracks 0755 muon muon -" in tmpf


def test_install_systemd_units_user_mode(tmp_path: pathlib.Path) -> None:
    unit_dir = tmp_path / "user_units"
    config_dir = tmp_path / "user_cfg"
    data_dir = tmp_path / "user_data"
    prefix = tmp_path / "user_prefix"

    subprocess.run(
        [
            str(INSTALLER),
            "--user",
            "--prefix",
            str(prefix),
            "--config-dir",
            str(config_dir),
            "--data-dir",
            str(data_dir),
            "--runtime-dir",
            "%t/muon",
            "--unit-dir",
            str(unit_dir),
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    for u in EXPECTED_UNITS:
        txt = (unit_dir / u).read_text(encoding="utf-8")
        assert not re.findall(r"@[A-Z0-9_]+@", txt), f"unresolved token in {u}"
        assert "User=" not in txt
        assert "Group=" not in txt
        assert "SupplementaryGroups=" not in txt
        assert "RuntimeDirectory=" not in txt
        assert "Nice=-" not in txt

    target_txt = (unit_dir / "muon.target").read_text(encoding="utf-8")
    assert "WantedBy=default.target" in target_txt
    daq_txt = (unit_dir / "muon-daqd.service").read_text(encoding="utf-8")
    assert "ipc://%t/muon/muon-daq.control.ipc" in daq_txt
    assert "ipc://%t/muon/muon-daq.state.ipc" in daq_txt
    assert "ipc://%t/muon/muon-daq.data.ipc" in daq_txt
    assert "ExecStartPre=/bin/mkdir -p %t/muon" in daq_txt
