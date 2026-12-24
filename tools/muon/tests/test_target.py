"""Tests for vendor-neutral `muon target`, board fallback, and bench.yml/leases.yml boundary."""

import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from muon_cli import cli, ops, target, worktrees
from muon_cli.workspace import WorkspaceError


def _make_fake_ws(tmp_path: Path, *, is_lane: bool = False, lane_name: str = ""):
    top = tmp_path / "ws"
    plat = top / "platform"
    (plat / "targets").mkdir(parents=True, exist_ok=True)
    bench_dir = top / ".muon" / "bench"
    bench_dir.mkdir(parents=True, exist_ok=True)
    (bench_dir / "bench.yml").write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "hosts": {
                    "shentie_device_3": {"ssh_alias": "shentie-device-3", "role": "Live bench 3"},
                    "jw_ok3568_dev": {"ssh_alias": "jw-ok3568-dev", "role": "OK3568 build VM"},
                    "ok3568_device_1": {
                        "ssh_alias": "ok3568-device-1",
                        "reserved_ip": "192.168.101.251",
                        "eth0_mac": "3a:af:62:02:4d:c0",
                    },
                    "ok3568_device_2": {
                        "ssh_alias": "ok3568-device-2",
                        "reserved_ip": "192.168.101.253",
                        "eth0_mac": "86:8f:a0:e6:7d:19",
                    },
                    "mock_builder": {"ssh_alias": "mock-builder", "role": "Second-vendor builder"},
                    "mock_board_1": {"ssh_alias": "mock-board-1", "eth0_mac": "aa:bb:cc:dd:ee:01"},
                    "additional_ssh_aliases": ["extra-host-1"],
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    (plat / "targets" / "ok3568.yml").write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "name": "ok3568",
                "default": True,
                "arch": "aarch64",
                "toolchain_file": "platform/cmake/toolchains/ok3568-aarch64.cmake",
                "build_host": {
                    "bench_host": "jw-ok3568-dev",
                    "sdk_root": "/sdk",
                    "sdk_bin_dir": "/sdk/bin",
                    "sdk_sysroot": "/sdk/sysroot",
                    "host_python3": "/usr/bin/python3",
                    "remote_root": "/home/forlinx/work/muon-arm64",
                    "bind_root": "/tmp/muon-arm64",
                    "extra_sysroot_subdir": "sysroot",
                    "pregen_subdir": "host-pregen",
                    "runtime_build_subdir": "muon-build",
                    "test_build_subdir": "test-build",
                    "job_runner": "/home/forlinx/dev-env/run-job.sh",
                    "job_lock": "muon-cross",
                    "qemu_binary": "qemu-aarch64-static",
                },
                "codegen": {"pregen_script": "contracts/scripts/pregen_host_codegen.sh"},
                "repos": {
                    "order": ["contracts", "backbone", "core", "daq", "gateway", "instrument", "ui"],
                    "deps": {
                        "contracts": [],
                        "backbone": ["contracts"],
                        "core": ["contracts"],
                        "daq": ["contracts", "backbone"],
                        "gateway": ["contracts", "backbone"],
                        "instrument": ["contracts", "backbone", "core", "daq"],
                        "ui": ["contracts"],
                    },
                },
                "boards": {
                    "verify": ["ok3568-device-1", "ok3568-device-2"],
                    "bench": ["ok3568-device-2"],
                    "remote_stage_dir": "/tmp/muon-arm64",
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    ws = SimpleNamespace(
        topdir=str(top),
        trunk_topdir=str(top),
        platform_dir=str(plat),
        is_lane=is_lane,
        lane={"name": lane_name} if is_lane else None,
    )
    return top, ws


def test_target_discovery_and_second_vendor_portability(tmp_path):
    top, ws = _make_fake_ws(tmp_path)
    # Drop a second non-OK3568 vendor profile with zero code changes.
    (top / "platform" / "targets" / "mock-sbc.yml").write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "name": "mock-sbc",
                "default": False,
                "arch": "riscv64",
                "toolchain_file": "platform/cmake/toolchains/mock-sbc.cmake",
                "build_host": {
                    "bench_host": "mock-builder",
                    "sdk_bin_dir": "/opt/mock/bin",
                    "sdk_sysroot": "/opt/mock/sysroot",
                    "remote_root": "/work/mock",
                    "runtime_build_subdir": "build",
                    "test_build_subdir": "test-build",
                    "job_runner": "/opt/mock/run-job.sh",
                    "job_lock": "mock-cross",
                },
                "codegen": {"pregen_script": "contracts/scripts/pregen_host_codegen.sh"},
                "repos": {"order": ["contracts", "backbone"], "deps": {"contracts": [], "backbone": ["contracts"]}},
                "boards": {"verify": ["mock-board-1"]},
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    profiles = target.load_targets(ws)
    assert set(profiles.keys()) == {"ok3568", "mock-sbc"}
    assert target.resolve_target(ws)["name"] == "ok3568"
    mock_prof = target.resolve_target(ws, "mock-sbc")
    assert mock_prof["arch"] == "riscv64"
    assert target.select_verify_board(str(top), "trunk", mock_prof) == "mock-board-1"


def test_resolve_build_repos_topological_and_tests_mode(tmp_path):
    _, ws = _make_fake_ws(tmp_path)
    prof = target.resolve_target(ws)
    assert target.resolve_build_repos(prof) == ["contracts", "backbone", "core", "daq", "gateway", "instrument", "ui"]
    assert target.resolve_build_repos(prof, tests_mode=True) == [
        "contracts", "backbone", "core", "daq", "gateway", "instrument"
    ]
    assert target.resolve_build_repos(prof, ["gateway", "contracts"]) == ["contracts", "gateway"]
    assert target.resolve_build_repos(prof, ["instrument"], include_deps=True) == [
        "contracts", "backbone", "core", "daq", "instrument"
    ]
    with pytest.raises(ValueError, match="no cross-test"):
        target.resolve_build_repos(prof, ["ui"], tests_mode=True)


def test_board_primary_to_fallback_and_lease_contention(tmp_path):
    top, ws = _make_fake_ws(tmp_path)
    prof = target.resolve_target(ws)

    # Unleased -> primary board ok3568-device-1
    assert target.select_verify_board(str(top), "trunk", prof) == "ok3568-device-1"

    # Another lane leases ok3568-device-1 -> automatic fallback to ok3568-device-2
    worktrees.acquire_leases(str(top), "conditions-arch", ["ok3568-device-1"], note="live check")
    assert target.select_verify_board(str(top), "trunk", prof) == "ok3568-device-2"
    # The holding lane itself still gets its own leased board
    assert target.select_verify_board(str(top), "conditions-arch", prof) == "ok3568-device-1"

    # Both leased -> fails fast naming both holders
    worktrees.acquire_leases(str(top), "domain-arch", ["ok3568-device-2"], note="bench soak")
    with pytest.raises(WorkspaceError, match="conditions-arch.*domain-arch"):
        target.select_verify_board(str(top), "trunk", prof)

    worktrees.release_leases(str(top), "conditions-arch")
    worktrees.release_leases(str(top), "domain-arch")


def test_transient_lease_preserves_preheld_and_releases_transient(tmp_path):
    top, _ = _make_fake_ws(tmp_path)

    # Transient lease is acquired and released cleanly
    with target.transient_lease(str(top), "trunk", "jw-ok3568-dev:muon-cross", note="build"):
        leases = worktrees.load_leases(str(top))
        assert leases["jw-ok3568-dev:muon-cross"]["lane"] == "trunk"
    assert "jw-ok3568-dev:muon-cross" not in worktrees.load_leases(str(top))

    # Pre-existing lane lease is preserved on exit
    worktrees.acquire_leases(str(top), "lane-a", ["jw-ok3568-dev:muon-cross"], note="held")
    with target.transient_lease(str(top), "lane-a", "jw-ok3568-dev:muon-cross"):
        pass
    assert worktrees.load_leases(str(top))["jw-ok3568-dev:muon-cross"]["lane"] == "lane-a"

    # Conflicting holder is rejected immediately (even in dry_run)
    with pytest.raises(WorkspaceError, match="lane-a"):
        with target.transient_lease(str(top), "trunk", "jw-ok3568-dev:muon-cross", dry_run=True):
            pass


def test_bench_yml_purity_check_and_maintenance_holds(tmp_path):
    top, ws = _make_fake_ws(tmp_path)
    assert ops.check_bench_inventory_purity(ws) == []

    # Injecting mutable `status:` into bench.yml must be flagged by doctor purity check
    bf = top / ".muon" / "bench" / "bench.yml"
    doc = yaml.safe_load(bf.read_text(encoding="utf-8"))
    doc["hosts"]["shentie_device_3"]["status"] = "disassembled_for_repair"
    bf.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    assert ops.check_bench_inventory_purity(ws) == ["shentie_device_3.status"]

    # Maintenance hold in leases.yml blocks other lanes and renders in format_lanes_table
    worktrees.acquire_leases(str(top), "maintenance", ["shentie-device-3"], note="Disassembled for repair")
    with pytest.raises(WorkspaceError, match="maintenance"):
        worktrees.acquire_leases(str(top), "lane-b", ["shentie-device-3"])
    rendered = worktrees.format_lanes_table([], leases=worktrees.load_leases(str(top)))
    assert "shentie-device-3" in rendered and "maintenance" in rendered and "Disassembled for repair" in rendered


def test_reserved_lease_holders_blocked_from_wt_create(tmp_path):
    top, ws = _make_fake_ws(tmp_path)
    for reserved in ("trunk", "maintenance"):
        with pytest.raises(WorkspaceError, match="reserved for non-worktree bench leases"):
            worktrees.create(ws, reserved)


def test_board_mac_and_three_way_sha256_guards():
    def fake_runner_ok(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 0, stdout="86:8f:a0:e6:7d:19\n", stderr="")

    def fake_runner_bad(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 0, stdout="00:11:22:33:44:55\n", stderr="")

    assert target.verify_board_identity("ok3568-device-2", "86:8F:A0:E6:7D:19", runner=fake_runner_ok) == "86:8f:a0:e6:7d:19"
    with pytest.raises(RuntimeError, match="identity mismatch"):
        target.verify_board_identity("ok3568-device-2", "86:8f:a0:e6:7d:19", runner=fake_runner_bad)

    assert target.verify_three_way_sha256("abc123", "ABC123", "abc123") == "abc123"
    with pytest.raises(RuntimeError, match="3-way SHA-256 mismatch"):
        target.verify_three_way_sha256("abc123", "abc123", "deadbeef")


def test_remote_script_contains_sdk_path_and_gateway_descriptor_modes(tmp_path):
    _, ws = _make_fake_ws(tmp_path)
    prof = target.resolve_target(ws)
    rt_script = target._build_remote_script(prof, ["contracts", "gateway", "ui"], tests=False)
    assert "export PATH=/sdk/bin:$PATH" in rt_script
    assert "--preset cross" in rt_script
    assert "-DMUON_CONTRACTS_DESCRIPTOR_FILE=/usr/share/muon_contracts/contracts.pb.bin" in rt_script
    assert "ui web dirs verified" in rt_script

    test_script = target._build_remote_script(prof, ["contracts", "gateway"], tests=True)
    assert "--preset cross-test" in test_script
    assert '-DMUON_CONTRACTS_DESCRIPTOR_FILE="$EXTRA/usr/share/muon_contracts/contracts.pb.bin"' in test_script
