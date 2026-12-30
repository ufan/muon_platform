from __future__ import annotations

import json
import pathlib
import subprocess

import pytest

from muon_cli import cli, station_validate


PLATFORM_ROOT = pathlib.Path(__file__).resolve().parents[3]
WORKSPACE_ROOT = PLATFORM_ROOT.parent
INSTALLER = PLATFORM_ROOT / "tools" / "install_systemd_units.sh"


def _write_minimal_site_config(site_dir: pathlib.Path, layer_nr: int = 3) -> None:
    site_dir.mkdir(parents=True, exist_ok=True)
    (site_dir / "channel_mapping").mkdir(exist_ok=True)
    (site_dir / "channel_mapping" / "0.csv").write_text("chip,ch,strip\n0,0,0\n", encoding="utf-8")
    (site_dir / "system.json").write_text(
        json.dumps({"geometry": {"layer_nr": layer_nr}}), encoding="utf-8"
    )
    rows = ["link,idx,layer,is_x,is_pos,lsb,width,offset"]
    for i in range(layer_nr):
        rows.append(f"{i},0,{i},1,1,15,1.6,-204")
        rows.append(f"{i},1,{i},0,1,15,1.6,-204")
    (site_dir / "link_mapping.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")


def _write_valid_bundle(cfg_dir: pathlib.Path) -> None:
    cfg_dir.mkdir(parents=True, exist_ok=True)
    (cfg_dir / "muon.env").write_text(
        "\n".join(
            [
                "MUON_STATION_MODE=gen1",
                "MUON_RUNTIME_DIR=/run/muon",
                "MUON_DAQ_THRESHOLD_CONVENTION=field_relative",
                "MUON_DAQ_CHIPS_PER_ADM=6",
                "MUON_DAQ_TRIGGER_LAYERS=3",
                "MUON_DAQ_FIRED_STRIPS=2",
                "MUON_DAQ_SEGMENT_MAX_BYTES=67108864",
                "MUON_DAQ_MAX_RETAINED_SEGMENTS=64",
                "MUON_DAQ_MAX_RETAINED_BYTES=4294967296",
                "MUON_TELEM_MAX_ROWS=500000",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (cfg_dir / "station_topology.toml").write_text(
        """
schema_version = 1
machine_id = "test-station"
[domains.daq]
presence = "required"
control_endpoint = "ipc:///run/muon/muon-daq.control.ipc"
state_endpoint = "ipc:///run/muon/muon-daq.state.ipc"
[domains.dqm]
presence = "optional"
control_endpoint = "ipc:///run/muon/muon-pipe.control.ipc"
state_endpoint = "ipc:///run/muon/muon-pipe.state.ipc"
[domains.hv]
presence = "required"
control_endpoint = "ipc:///run/muon/muon-station.control.ipc"
state_endpoint = "ipc:///run/muon/muon-station.state.ipc"
""",
        encoding="utf-8",
    )
    (cfg_dir / "device_map.toml").write_text(
        """
schema_version = 1
machine_id = "test-station"
[buses.bus_hv]
uri = "rtu:///dev/ttyS0?baud=19200&parity=N&data=8&stop=1"
shared = false
[[devices]]
component_id = "hv_4ch"
domain_instance = "hv"
bus_id = "bus_hv"
unit_id = 8
driver_model = "gen1_hv_4ch"
""",
        encoding="utf-8",
    )
    (cfg_dir / "campaign.toml").write_text(
        """
schema_version = 1
firmware_convention = "field_relative"
[trigger]
fired_strips = 2
trigger_layers = 3
""",
        encoding="utf-8",
    )
    (cfg_dir / "gateway.toml").write_text(
        """
schema_version = 1
[http]
bind_host = "0.0.0.0"
bind_port = 8080
[backbone]
control_timeout_ms = 5000
state_endpoints = [
  "ipc:///run/muon/muon-station.state.ipc",
  "ipc:///run/muon/muon-pipe.state.ipc",
  "ipc:///run/muon/muon-daq.state.ipc",
]
[backbone.control_endpoints]
instrument = "ipc:///run/muon/muon-station.control.ipc"
pipeline = "ipc:///run/muon/muon-pipe.control.ipc"
daq = "ipc:///run/muon/muon-daq.control.ipc"
""",
        encoding="utf-8",
    )
    (cfg_dir / "pipeline.toml").write_text(
        """
name = "test_pipe"
[conditions]
dut_layers = []
""",
        encoding="utf-8",
    )
    (cfg_dir / "qc.toml").write_text('profile_id = "tunnel_quiet"\n', encoding="utf-8")
    (cfg_dir / "station.extrinsics.cond.toml").write_text(
        """
format = "muon.condition.v1"
condition_type = "station.extrinsics"
schema_id = "station.extrinsics.v1"

[meta]
author = "test"
created_utc = "2026-12-22T00:00:00Z"
detector_model = "shentie"
pedigree = "SURVEY"

[params]
parent_frame_id = "site_local"
child_frame_id = "detector_frame"
site_origin_id = "test_site"
t_m = [0.0, 0.0, 0.0]
q_xyzw = [0.0, 0.0, 0.0, 1.0]
""",
        encoding="utf-8",
    )
    _write_minimal_site_config(cfg_dir / "site_config", layer_nr=3)


def test_validate_real_workspace_station_bundles() -> None:
    if not (WORKSPACE_ROOT / "instrument" / "telem_historian").is_dir():
        pytest.skip("instrument/ station bundles awaiting CP2-B ADR-033 migration")
    for name in ("shentie_device_3", "shentie_device_4", "muon_150test", "ok3568_replay_bench"):
        bundle_dir = WORKSPACE_ROOT / "instrument" / "config" / name
        if bundle_dir.is_dir():
            rep = station_validate.validate_station_bundle(bundle_dir)
            assert rep.ok(strict=True), station_validate.format_report_text(rep)


def test_validate_rendered_systemd_bundle(tmp_path: pathlib.Path) -> None:
    cfg_dir = tmp_path / "etc" / "muon"
    unit_dir = tmp_path / "units"
    data_dir = tmp_path / "var"
    subprocess.run(
        [
            str(INSTALLER),
            "--user",
            "--prefix",
            str(tmp_path / "prefix"),
            "--config-dir",
            str(cfg_dir),
            "--data-dir",
            str(data_dir),
            "--runtime-dir",
            "/tmp/muon-rt",
            "--unit-dir",
            str(unit_dir),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    rep = station_validate.validate_station_bundle(cfg_dir)
    assert rep.ok(strict=True), station_validate.format_report_text(rep)
    assert "muon.env" in rep.files_checked
    assert "gateway.toml" in rep.files_checked


def test_validate_safety_two_stage_staleness_thresholds(tmp_path: pathlib.Path) -> None:
    """TD-QUAL-28: station validate enforces positive stale_warn_s/stale_interlock_s and interlock >= warn."""
    b_bad_order = tmp_path / "b_bad_order"
    _write_valid_bundle(b_bad_order)
    topo_path = b_bad_order / "station_topology.toml"
    topo_path.write_text(
        topo_path.read_text(encoding="utf-8")
        + "\n[safety]\nstale_warn_s = 25.0\nstale_interlock_s = 10.0\n",
        encoding="utf-8",
    )
    r_order = station_validate.validate_station_bundle(b_bad_order)
    assert not r_order.ok()
    assert any(f.code == "TOPO_STALE_THRESHOLD_ORDER" for f in r_order.findings)

    b_bad_val = tmp_path / "b_bad_val"
    _write_valid_bundle(b_bad_val)
    topo_path2 = b_bad_val / "station_topology.toml"
    topo_path2.write_text(
        topo_path2.read_text(encoding="utf-8")
        + "\n[safety]\nstale_warn_s = 0.0\nstale_interlock_s = -5.0\n",
        encoding="utf-8",
    )
    r_val = station_validate.validate_station_bundle(b_bad_val)
    assert not r_val.ok()
    codes = {f.code for f in r_val.findings}
    assert "TOPO_BAD_STALE_WARN" in codes
    assert "TOPO_BAD_STALE_INTERLOCK" in codes


def test_validate_valid_full_bundle_and_cli_json(tmp_path: pathlib.Path, capsys) -> None:
    cfg_dir = tmp_path / "bundle"
    _write_valid_bundle(cfg_dir)
    rc = cli.main(["station", "validate", str(cfg_dir), "--json", "--strict"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["errors"] == 0
    assert payload["warnings"] == 0


def test_validate_detects_cross_file_mismatches(tmp_path: pathlib.Path) -> None:
    # 1. IPC socket mismatch between station_topology.toml and gateway.toml
    b1 = tmp_path / "b_ipc"
    _write_valid_bundle(b1)
    (b1 / "gateway.toml").write_text(
        (b1 / "gateway.toml").read_text(encoding="utf-8").replace(
            "muon-daq.control.ipc", "wrong-daq.control.ipc"
        ),
        encoding="utf-8",
    )
    r1 = station_validate.validate_station_bundle(b1)
    assert not r1.ok()
    assert any(f.code == "IPC_CONTROL_MISMATCH" for f in r1.findings)

    # 2. Threshold convention mismatch between muon.env and campaign.toml
    b2 = tmp_path / "b_conv"
    _write_valid_bundle(b2)
    (b2 / "campaign.toml").write_text(
        (b2 / "campaign.toml").read_text(encoding="utf-8").replace("field_relative", "lab_absolute"),
        encoding="utf-8",
    )
    r2 = station_validate.validate_station_bundle(b2)
    assert not r2.ok()
    assert any(f.code == "CONVENTION_MISMATCH" for f in r2.findings)

    # 3. ADM/layer count mismatch + DUT layer out of range
    b3 = tmp_path / "b_layers"
    _write_valid_bundle(b3)
    (b3 / "site_config" / "system.json").write_text(
        json.dumps({"geometry": {"layer_nr": 2}}), encoding="utf-8"
    )
    (b3 / "pipeline.toml").write_text("name = 'p'\n[conditions]\ndut_layers = [3]\n", encoding="utf-8")
    r3 = station_validate.validate_station_bundle(b3)
    assert not r3.ok()
    codes3 = {f.code for f in r3.findings}
    assert "SITE_LAYER_LINK_MISMATCH" in codes3
    assert "TRIGGER_LAYERS_EXCEEDS_GEOMETRY" in codes3
    assert "DUT_LAYER_OUT_OF_RANGE" in codes3

    # 4. Missing required slow-control device in device_map.toml + duplicate (bus_id, unit_id)
    b4 = tmp_path / "b_slowctrl"
    _write_valid_bundle(b4)
    (b4 / "device_map.toml").write_text(
        """
schema_version = 1
machine_id = "test-station"
[buses.bus_lv]
uri = "tcp://192.168.0.7:1330"
shared = false
[[devices]]
component_id = "lv_1"
domain_instance = "lv"
bus_id = "bus_lv"
unit_id = 1
[[devices]]
component_id = "lv_dup"
domain_instance = "lv"
bus_id = "bus_lv"
unit_id = 1
""",
        encoding="utf-8",
    )
    r4 = station_validate.validate_station_bundle(b4)
    assert not r4.ok()
    codes4 = {f.code for f in r4.findings}
    assert "MISSING_REQUIRED_DEVICE" in codes4
    assert "DEVMAP_DUPLICATE_BUS_UNIT" in codes4

    # 5. Malformed gateway.toml + bad port + retired rpc_endpoints / bad control URI
    b5 = tmp_path / "b_gw"
    _write_valid_bundle(b5)
    (b5 / "gateway.toml").write_text("[http]\nbind_port = 99999\n", encoding="utf-8")
    r5 = station_validate.validate_station_bundle(b5)
    assert not r5.ok()
    codes5 = {f.code for f in r5.findings}
    assert "GATEWAY_BAD_PORT" in codes5
    assert "GATEWAY_EMPTY_CONTROL" in codes5

    b5_legacy = tmp_path / "b_gw_legacy"
    _write_valid_bundle(b5_legacy)
    (b5_legacy / "gateway.toml").write_text(
        '[http]\nbind_port = 8080\n[backbone]\nstate_endpoints = ["ipc:///run/muon/muon-daq.state.ipc"]\n'
        '[backbone.rpc_endpoints]\ndaq = "ipc:///run/muon/muon-daq.control.ipc"\n',
        encoding="utf-8",
    )
    r5_legacy = station_validate.validate_station_bundle(b5_legacy)
    assert not r5_legacy.ok()
    codes5_leg = {f.code for f in r5_legacy.findings}
    assert "GATEWAY_EMPTY_CONTROL" in codes5_leg
    assert "GATEWAY_UNKNOWN_BACKBONE_KEY" in codes5_leg

    b5_bad_uri = tmp_path / "b_gw_bad_uri"
    _write_valid_bundle(b5_bad_uri)
    (b5_bad_uri / "gateway.toml").write_text(
        '[http]\nbind_port = 8080\n[backbone]\nstate_endpoints = ["ipc:///run/muon/muon-daq.state.ipc"]\n'
        '[backbone.control_endpoints]\ninstrument = "   "\n',
        encoding="utf-8",
    )
    r5_bad_uri = station_validate.validate_station_bundle(b5_bad_uri)
    assert not r5_bad_uri.ok()
    assert any(f.code == "GATEWAY_BAD_CONTROL_URI" for f in r5_bad_uri.findings)

    # 6. eMMC budget warning fails --strict but passes non-strict
    b6 = tmp_path / "b_warn"
    _write_valid_bundle(b6)
    (b6 / "muon.env").write_text(
        (b6 / "muon.env").read_text(encoding="utf-8").replace(
            "MUON_DAQ_MAX_RETAINED_BYTES=4294967296",
            "MUON_DAQ_MAX_RETAINED_BYTES=68719476736",
        ),
        encoding="utf-8",
    )
    r6 = station_validate.validate_station_bundle(b6)
    assert r6.ok(strict=False)
    assert not r6.ok(strict=True)
    assert any(f.code == "EMMC_BUDGET_HIGH" for f in r6.findings)

    # 7. Legacy [site] / site_origin_id in station_topology.toml is forbidden (OD-05)
    b7 = tmp_path / "b_legacy_site"
    _write_valid_bundle(b7)
    (b7 / "station_topology.toml").write_text(
        (b7 / "station_topology.toml").read_text(encoding="utf-8")
        + '\n[site]\nsite_origin_id = "legacy"\norigin_lat_deg = 22.5\n',
        encoding="utf-8",
    )
    r7 = station_validate.validate_station_bundle(b7)
    assert not r7.ok()
    assert any(f.code == "TOPO_LEGACY_SITE_FORBIDDEN" for f in r7.findings)

    # 8. Non-table [site], non-string site_origin_id, non-table domains, and missing extrinsics cond
    for bad_line in ('site = "bad"\n', "site_origin_id = 123\n"):
        b8 = tmp_path / f"b_bad_site_{abs(hash(bad_line))}"
        _write_valid_bundle(b8)
        (b8 / "station_topology.toml").write_text(
            bad_line + (b8 / "station_topology.toml").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        r8 = station_validate.validate_station_bundle(b8)
        assert not r8.ok()
        assert any(f.code == "TOPO_LEGACY_SITE_FORBIDDEN" for f in r8.findings)

    b9 = tmp_path / "b_bad_domains"
    _write_valid_bundle(b9)
    (b9 / "station_topology.toml").write_text(
        'schema_version = 1\nmachine_id = "test-station"\ndomains = "bad"\n',
        encoding="utf-8",
    )
    r9 = station_validate.validate_station_bundle(b9)
    assert not r9.ok()
    assert any(f.code == "TOPO_BAD_DOMAINS" for f in r9.findings)

    b10 = tmp_path / "b_missing_ext"
    _write_valid_bundle(b10)
    (b10 / "station.extrinsics.cond.toml").unlink()
    r10 = station_validate.validate_station_bundle(b10)
    assert r10.ok(strict=False)
    assert not r10.ok(strict=True)
    assert any(f.code == "TOPO_MISSING_EXTRINSICS_COND" for f in r10.findings)

    # 9. [F-04] Non-table domain inside [domains] must fail, while nested [domains.<kind>.<inst>] passes
    b11 = tmp_path / "b_bad_domain_entry"
    _write_valid_bundle(b11)
    (b11 / "station_topology.toml").write_text(
        'schema_version = 1\nmachine_id = "test-station"\n[domains]\ndaq = "bad"\n',
        encoding="utf-8",
    )
    r11 = station_validate.validate_station_bundle(b11)
    assert not r11.ok()
    assert any(f.code == "TOPO_BAD_DOMAINS" for f in r11.findings)

    b12 = tmp_path / "b_nested_domain_table"
    _write_valid_bundle(b12)
    (b12 / "station_topology.toml").write_text(
        (b12 / "station_topology.toml").read_text(encoding="utf-8")
        + '\n[domains.env.internal]\npresence = "optional"\ncontrol_endpoint = "ipc:///run/muon/muon-station.control.ipc"\nstate_endpoint = "ipc:///run/muon/muon-station.state.ipc"\n',
        encoding="utf-8",
    )
    r12 = station_validate.validate_station_bundle(b12)
    assert r12.ok(strict=True), station_validate.format_report_text(r12)

    # 10. [P2-3] Nested [domains.env.internal] with presence = "required" must enforce SLOW_CONTROL_DOMAINS
    b13 = tmp_path / "b_nested_required_missing_dev"
    _write_valid_bundle(b13)
    (b13 / "station_topology.toml").write_text(
        (b13 / "station_topology.toml").read_text(encoding="utf-8")
        + '\n[domains.env.internal]\npresence = "required"\ncontrol_endpoint = "ipc:///run/muon/muon-station.control.ipc"\nstate_endpoint = "ipc:///run/muon/muon-station.state.ipc"\n',
        encoding="utf-8",
    )
    r13 = station_validate.validate_station_bundle(b13)
    assert not r13.ok()
    assert any(
        f.code == "MISSING_REQUIRED_DEVICE" and "env/internal" in f.message for f in r13.findings
    )

    # 11. [P2-2] Underscore alias [domains.env_internal] with presence = "required" must check SLOW_CONTROL_DOMAINS
    b14 = tmp_path / "b_underscore_required_missing_dev"
    _write_valid_bundle(b14)
    (b14 / "station_topology.toml").write_text(
        (b14 / "station_topology.toml").read_text(encoding="utf-8")
        + '\n[domains.env_internal]\npresence = "required"\ncontrol_endpoint = "ipc:///run/muon/muon-station.control.ipc"\nstate_endpoint = "ipc:///run/muon/muon-station.state.ipc"\n',
        encoding="utf-8",
    )
    r14a = station_validate.validate_station_bundle(b14)
    assert not r14a.ok()
    assert any(
        f.code == "MISSING_REQUIRED_DEVICE" and "env/internal" in f.message for f in r14a.findings
    )
    (b14 / "device_map.toml").unlink()
    r14b = station_validate.validate_station_bundle(b14)
    assert not r14b.ok()
    assert any(f.code == "MISSING_DEVICE_MAP" for f in r14b.findings)


def test_validate_device_map_v2_valid_canfd_scpi_boards_and_bindings(tmp_path: pathlib.Path) -> None:
    bundle = tmp_path / "v2_valid"
    _write_valid_bundle(bundle)
    (bundle / "device_map.toml").write_text(
        """
schema_version = 2
machine_id = "test-v2-station"

[buses.bus_can]
transport = "canfd"
uri = "canfd://can0?bitrate=1000000&dbitrate=5000000"

[buses.bus_scpi]
transport = "scpi"
uri = "scpi://192.168.0.50:5025"

[buses.bus_rtu]
transport = "modbus_rtu"
uri = "rtu:///dev/ttyS0?baud=19200"

[boards.psb_hv_a]
bus_id = "bus_can"
model = "psb_vc_v2"
[boards.psb_hv_a.address]
node_id = 0x10

[boards.psb_hv_b]
bus_id = "bus_rtu"
model = "psb_vc_v1"
[boards.psb_hv_b.address]
slave_id = 8

[boards.psu_bench]
bus_id = "bus_scpi"
model = "keysight_e36312a"
[boards.psu_bench.address]
endpoint = "192.168.0.50:5025"

[[bindings]]
domain_instance = "hv"
backend = "psb_shared_vc"
[bindings.params]
board = "psb_hv_a"
channels = [
  { channel = 0, board = "psb_hv_a", sub_ch = 0 },
  { channel = 1, board = "psb_hv_b", sub_ch = 1 },
]

[[bindings]]
domain_instance = "lv"
backend = "scpi_psu"
[bindings.params]
board = "psu_bench"
""",
        encoding="utf-8",
    )
    rep = station_validate.validate_station_bundle(bundle)
    assert rep.ok(strict=True), station_validate.format_report_text(rep)


def test_validate_device_map_v2_errors(tmp_path: pathlib.Path) -> None:
    # 1. Boolean and unsupported schema_version
    for sv_line in ("schema_version = true\n", "schema_version = false\n", "schema_version = 99\n"):
        b = tmp_path / f"sv_{abs(hash(sv_line))}"
        _write_valid_bundle(b)
        (b / "device_map.toml").write_text(
            sv_line
            + 'machine_id = "m"\n[buses.b0]\nuri = "canfd://can0"\n[[bindings]]\ndomain_instance = "hv"\nbackend = "psb"\n',
            encoding="utf-8",
        )
        r = station_validate.validate_station_bundle(b)
        assert not r.ok()
        assert any(f.code == "DEVMAP_BAD_SCHEMA_VERSION" for f in r.findings)

    # 2. Invalid bus URI scheme and invalid transport
    b_uri = tmp_path / "bad_uri"
    _write_valid_bundle(b_uri)
    (b_uri / "device_map.toml").write_text(
        """
schema_version = 2
machine_id = "m"
[buses.bad]
transport = "i2c_raw"
uri = "http://not-a-bus"
[[bindings]]
domain_instance = "hv"
backend = "psb"
""",
        encoding="utf-8",
    )
    r_uri = station_validate.validate_station_bundle(b_uri)
    assert not r_uri.ok()
    codes_uri = {f.code for f in r_uri.findings}
    assert "DEVMAP_BAD_BUS_URI" in codes_uri
    assert "DEVMAP_BAD_BUS_TRANSPORT" in codes_uri

    # 3. Missing [[bindings]] in v2
    b_nobind = tmp_path / "no_bindings"
    _write_valid_bundle(b_nobind)
    (b_nobind / "device_map.toml").write_text(
        """
schema_version = 2
machine_id = "m"
[buses.bus_can]
uri = "canfd://can0"
""",
        encoding="utf-8",
    )
    r_nobind = station_validate.validate_station_bundle(b_nobind)
    assert not r_nobind.ok()
    assert any(f.code == "DEVMAP_MISSING_BINDINGS" for f in r_nobind.findings)

    # 4. Duplicate (bus_id, node_id), duplicate (bus_id, slave_id|unit_id), out-of-range node_id, undefined bus_id
    b_boards = tmp_path / "bad_boards"
    _write_valid_bundle(b_boards)
    (b_boards / "device_map.toml").write_text(
        """
schema_version = 2
machine_id = "m"
[buses.bus_can]
uri = "canfd://can0"
[buses.bus_rtu]
uri = "rtu:///dev/ttyS0"

[boards.can_a]
bus_id = "bus_can"
model = "psb"
[boards.can_a.address]
node_id = 42

[boards.can_b]
bus_id = "bus_can"
model = "psb"
[boards.can_b.address]
node_id = 42

[boards.can_oor]
bus_id = "bus_can"
model = "psb"
[boards.can_oor.address]
node_id = 536870912

[boards.rtu_a]
bus_id = "bus_rtu"
model = "psb"
[boards.rtu_a.address]
slave_id = 8

[boards.rtu_b]
bus_id = "bus_rtu"
model = "psb"
[boards.rtu_b.address]
unit_id = 8

[boards.missing_bus]
bus_id = "no_such_bus"
model = "psb"
[boards.missing_bus.address]
slave_id = 9

[[bindings]]
domain_instance = "hv"
backend = "psb"
""",
        encoding="utf-8",
    )
    r_boards = station_validate.validate_station_bundle(b_boards)
    assert not r_boards.ok()
    codes_boards = {f.code for f in r_boards.findings}
    assert "DEVMAP_DUPLICATE_BUS_NODE" in codes_boards
    assert "DEVMAP_BAD_NODE_ID" in codes_boards
    assert "DEVMAP_DUPLICATE_BUS_SLAVE" in codes_boards
    assert "DEVMAP_UNKNOWN_BUS" in codes_boards

    # 5. Duplicate domain_instance and unknown board refs in params.board / params.channels[].board
    b_refs = tmp_path / "bad_refs"
    _write_valid_bundle(b_refs)
    (b_refs / "device_map.toml").write_text(
        """
schema_version = 2
machine_id = "m"
[buses.bus_can]
uri = "canfd://can0"

[boards.b1]
bus_id = "bus_can"
model = "psb"
[boards.b1.address]
node_id = 1

[[bindings]]
domain_instance = "hv"
backend = "psb"
[bindings.params]
board = "ghost_board"
channels = [{ channel = 0, board = "ghost_chan_board" }]

[[bindings]]
domain_instance = "hv"
backend = "psb_dup"
""",
        encoding="utf-8",
    )
    r_refs = station_validate.validate_station_bundle(b_refs)
    assert not r_refs.ok()
    codes_refs = {f.code for f in r_refs.findings}
    assert "DEVMAP_DUPLICATE_DOMAIN_BINDING" in codes_refs
    assert sum(1 for f in r_refs.findings if f.code == "DEVMAP_UNKNOWN_BOARD") == 2


def test_validate_device_map_rejects_mixed_v1_v2_keys(tmp_path: pathlib.Path) -> None:
    # schema_version = 2 must not silently accept v1 [[devices]] (contracts/system/bus/device_map.schema.json oneOf)
    b_v2_mix = tmp_path / "v2_mix_devices"
    _write_valid_bundle(b_v2_mix)
    (b_v2_mix / "device_map.toml").write_text(
        """
schema_version = 2
machine_id = "m"
[buses.bus_can]
uri = "canfd://can0"
[[bindings]]
domain_instance = "hv"
backend = "psb"
[[devices]]
component_id = "legacy_hv"
domain_instance = "hv"
bus_id = "bus_can"
unit_id = 8
driver_model = "gen1_hv_4ch"
""",
        encoding="utf-8",
    )
    r_v2_mix = station_validate.validate_station_bundle(b_v2_mix)
    assert not r_v2_mix.ok()

    # schema_version = 1 must not silently accept v2 [boards.*] or [[bindings]]
    b_v1_mix = tmp_path / "v1_mix_bindings"
    _write_valid_bundle(b_v1_mix)
    (b_v1_mix / "device_map.toml").write_text(
        """
schema_version = 1
machine_id = "m"
[buses.bus_rtu]
uri = "rtu:///dev/ttyS0"
[[devices]]
component_id = "hv_4ch"
domain_instance = "hv"
bus_id = "bus_rtu"
unit_id = 8
driver_model = "gen1_hv_4ch"
[boards.b1]
bus_id = "bus_rtu"
model = "psb"
[boards.b1.address]
slave_id = 8
[[bindings]]
domain_instance = "hv"
backend = "psb"
""",
        encoding="utf-8",
    )
    r_v1_mix = station_validate.validate_station_bundle(b_v1_mix)
    assert not r_v1_mix.ok()
    assert any(f.code == "DEVMAP_UNKNOWN_ROOT_KEY" for f in r_v1_mix.findings)


def test_validate_device_map_rejects_missing_v1_devices_and_unknown_keys(tmp_path: pathlib.Path) -> None:
    # schema_version = 1 missing required [[devices]]
    b_no_dev = tmp_path / "v1_no_devices"
    _write_valid_bundle(b_no_dev)
    (b_no_dev / "device_map.toml").write_text(
        """
schema_version = 1
machine_id = "m"
[buses.bus_rtu]
uri = "rtu:///dev/ttyS0"
""",
        encoding="utf-8",
    )
    r_no_dev = station_validate.validate_station_bundle(b_no_dev)
    assert not r_no_dev.ok()
    assert any(f.code == "DEVMAP_MISSING_DEVICES" for f in r_no_dev.findings)

    # unknown root key and missing machine_id in v2
    b_extra = tmp_path / "v2_extra_keys"
    _write_valid_bundle(b_extra)
    (b_extra / "device_map.toml").write_text(
        """
schema_version = 2
extra_root = true
[buses.bus_can]
uri = "canfd://can0"
bogus_bus_key = 1
[boards.b1]
bus_id = "bus_can"
model = "psb"
bogus_board_key = 2
[boards.b1.address]
node_id = 1
[[bindings]]
domain_instance = "hv"
backend = "psb"
bogus_binding_key = 3
""",
        encoding="utf-8",
    )
    r_extra = station_validate.validate_station_bundle(b_extra)
    assert not r_extra.ok()
    codes = {f.code for f in r_extra.findings}
    assert "DEVMAP_BAD_MACHINE_ID" in codes
    assert "DEVMAP_UNKNOWN_ROOT_KEY" in codes
    assert "DEVMAP_UNKNOWN_BUS_KEY" in codes
    assert "DEVMAP_UNKNOWN_BOARD_KEY" in codes
    assert "DEVMAP_UNKNOWN_BINDING_KEY" in codes


def test_validate_noncanonical_uds_ipc_socket_names_flagged_in_strict_mode(tmp_path: pathlib.Path) -> None:
    # BENCH-QUAL-04: legacy underscore UDS names (`muon_daq_rpc.ipc`) or wrong bus suffixes
    # must emit IPC_NONCANONICAL_UDS_NAME (failing --strict) across gateway.toml and station_topology.toml.
    b_uds = tmp_path / "noncanonical_uds"
    _write_valid_bundle(b_uds)
    (b_uds / "gateway.toml").write_text(
        (b_uds / "gateway.toml").read_text(encoding="utf-8").replace(
            "muon-daq.control.ipc", "muon_daq_rpc.ipc"
        ),
        encoding="utf-8",
    )
    (b_uds / "station_topology.toml").write_text(
        (b_uds / "station_topology.toml").read_text(encoding="utf-8").replace(
            "muon-daq.control.ipc", "muon_daq_rpc.ipc"
        ),
        encoding="utf-8",
    )
    rep = station_validate.validate_station_bundle(b_uds)
    assert rep.ok(strict=False)
    assert not rep.ok(strict=True)
    assert any(f.code == "IPC_NONCANONICAL_UDS_NAME" for f in rep.findings)
