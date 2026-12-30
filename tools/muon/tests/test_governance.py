"""Unit tests for category-level governance invariants & ratchet ledger (`governance.py`)."""

import os
import subprocess

import yaml

from muon_cli import governance
from muon_cli.workspace import Workspace


def _git_init(path, branch="main"):
    os.makedirs(path, exist_ok=True)
    subprocess.run(["git", "init", "-q", "-b", branch, path], check=True)
    subprocess.run(["git", "-C", path, "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", path, "config", "user.name", "t"], check=True)
    p = os.path.join(path, ".keep")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write("ok\n")
    subprocess.run(["git", "-C", path, "add", "."], check=True)
    subprocess.run(["git", "-C", path, "commit", "-q", "-m", "init"], check=True)


def _write(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)


def _make_ws(tmp_path, ledger_items=None):
    top = tmp_path / "ws"
    plat = top / "platform"
    core = top / "core"
    ui = top / "ui"
    _git_init(str(plat), "main")
    _git_init(str(core), "main")
    _git_init(str(ui), "main")

    _write(
        str(plat / "repos" / "workspace.repos"),
        yaml.safe_dump({
            "repositories": {
                "platform": {"type": "git", "url": "x", "version": "main"},
                "core": {"type": "git", "url": "x", "version": "main"},
                "ui": {"type": "git", "url": "x", "version": "main"},
            }
        }),
    )
    _write(str(plat / ".muon" / "repo.yml"), "maturity: active\nrole: platform\n")
    _write(str(core / ".muon" / "repo.yml"), "maturity: active\nrole: core\n")
    _write(str(ui / ".muon" / "repo.yml"), "maturity: incubating\nrole: ui\n")
    _write(str(core / "openspec" / "specs" / "edm" / "spec.md"), "# EDM\n")
    _write(str(plat / "templates" / "systemd" / "muon-daqd.service"), "ExecStart=@PREFIX@/bin/muon-daqd\n")
    _write(
        str(core / "CMakeLists.txt"),
        "add_executable(muon-daqd daqd.cc)\n"
        "add_executable(muon-pipe main.cc)\n"
        "install(TARGETS muon-pipe RUNTIME DESTINATION bin)\n",
    )
    _write(
        str(plat / "work" / "index.yml"),
        yaml.safe_dump({"version": 1, "iterations": []}),
    )
    if ledger_items is not None:
        _write(
            str(plat / "docs" / "audits" / "tech_debt_ledger.yml"),
            yaml.safe_dump({"schema_version": 1, "items": ledger_items}),
        )
    return Workspace(topdir=str(top))


def _run_checks(ws):
    oks, warns = [], []

    def check(ok, msg, hint=""):
        oks.append((ok, msg, hint))

    def advise(ok, msg, hint=""):
        warns.append((ok, msg, hint))

    governance.run_doctor_checks(ws, check, advise)
    return oks, warns


def test_clean_workspace_passes_all_invariants(tmp_path):
    ws = _make_ws(tmp_path, ledger_items=[])
    oks, warns = _run_checks(ws)
    assert oks and all(ok for ok, _, _ in oks), oks
    assert all(ok for ok, _, _ in warns), warns


def test_unquarantined_violations_fail_each_invariant(tmp_path):
    ws = _make_ws(tmp_path, ledger_items=[])
    top = tmp_path / "ws"

    # INV-GOV-01: unarchived change on main + dangling Depends on: (prose path ignored)
    _write(
        str(top / "core" / "openspec" / "changes" / "2026-12-foo" / "proposal.md"),
        "`Depends on: ui/2026-12-missing` (see `core/conditions/v3` and `../ui/docs/x.md`)\n\n## Approval\nStatus: approved\n",
    )
    # INV-GOV-02: active repo with empty openspec/specs/
    os.unlink(str(top / "core" / "openspec" / "specs" / "edm" / "spec.md"))
    # INV-GOV-03: active iteration with unlanded approved decision
    _write(
        str(top / "platform" / "work" / "index.yml"),
        yaml.safe_dump({
            "version": 1,
            "iterations": [{
                "id": "it-1",
                "status": "active",
                "proposal": "platform/iterations/it-1/proposal.md",
            }],
        }),
    )
    _write(
        str(top / "platform" / "iterations" / "it-1" / "proposal.md"),
        "## Decision requests\n\n"
        "| Id | Lands in | Status |\n"
        "|---|---|---|\n"
        "| D-1 | docs/adr/ADR-099.md | approved — owner, 2026-12-27 |\n",
    )
    # INV-ARCH-01: systemd references missing binary + retired prototype station ID
    _write(
        str(top / "platform" / "templates" / "systemd" / "app.service"),
        "ExecStart=@PREFIX@/bin/ghost_bin\nEnvironment=MUON_STATION_ID=shentie-device-4\n",
    )
    # INV-ARCH-04: incomplete CMakePresets.json matrix
    _write(
        str(top / "core" / "CMakePresets.json"),
        '{"version":3,"configurePresets":[{"name":"dev"}],"buildPresets":[{"name":"dev"}],"testPresets":[{"name":"dev"}]}\n',
    )
    # INV-ARCH-02: inline sanitizer hook in production code
    _write(str(top / "core" / "src" / "hook.cc"), 'extern "C" const char* __tsan_default_options() { return ""; }\n')
    # INV-ARCH-03: fake RNG in ui/desktop/src
    _write(str(top / "ui" / "desktop" / "src" / "fake.cc"), "std::mt19937_64 rng(123ULL);\n")
    # INV-ARCH-05: nested build & hardcoded developer path (tests/ and /home/forlinx/ allowed)
    _write(
        str(top / "core" / "CMakeLists.txt"),
        "add_executable(muon-pipe main.cc)\n"
        "execute_process(COMMAND cmake --build foo)\n"
        'set(CACHE_DIR "/home/alice/.cache/foo")\n',
    )
    _write(
        str(top / "core" / "tests" / "package_consumer.cmake"),
        "execute_process(COMMAND cmake --build bar)\n",
    )
    _write(
        str(top / "platform" / "cmake" / "vm_ok.cmake"),
        'set(SDK_DIR "/home/forlinx/app-sdk")\n'
        "# execute_process(COMMAND cmake --build ignored_comment)\n",
    )
    # INV-ARCH-06: retired duplicate types.ts in ui/web/packages/protocol/src/
    _write(str(top / "ui" / "web" / "packages" / "protocol" / "src" / "types.ts"), "export type Old = 1;\n")
    # INV-ARCH-03 implicit mock in production UI & INV-ARCH-07 retired DIY exporter
    _write(str(top / "ui" / "web" / "apps" / "lab-desktop" / "src" / "sneaky.ts"), "export class SneakyFakeClient {}\n")
    _write(str(top / "ui" / "desktop" / "src" / "export_writers.cc"), 'const char* kMagic = "StreamerInfo";\n')

    oks, _ = _run_checks(ws)
    failed = [m for ok, m, _ in oks if not ok]
    assert any("INV-GOV-01: unarchived OpenSpec change on `main`: core/2026-12-foo" in m for m in failed)
    assert any("INV-GOV-01: dangling OpenSpec dependency: core/2026-12-foo -> ui/2026-12-missing" in m for m in failed)
    assert not any("core/conditions" in m or "ui/docs" in m for m in failed)
    assert any("INV-GOV-02: maturity `active` repo `core`" in m for m in failed)
    assert any("INV-GOV-03: approved unlanded decision request: it-1/D-1" in m for m in failed)
    assert any("INV-ARCH-01: deployment template references missing CMake executable `ghost_bin`" in m for m in failed)
    assert any("INV-ARCH-01: systemd template hardcodes retired prototype station ID `shentie-device-4`" in m for m in failed)
    assert any("INV-ARCH-04: core/CMakePresets.json missing preset(s):" in m for m in failed)
    assert any("INV-ARCH-02: production code injects sanitizer hook `__tsan_default_options`" in m for m in failed)
    assert any("INV-ARCH-03: non-simulator runtime contains synthetic data/RNG symbol `std::mt19937_64`" in m for m in failed)
    assert any("INV-ARCH-05: configure-time nested `execute_process(... --build ...)` in core/CMakeLists.txt" in m for m in failed)
    assert any("INV-ARCH-05: hardcoded developer path `/home/alice/` in core/CMakeLists.txt" in m for m in failed)
    assert any("INV-ARCH-06: retired duplicate control-plane/contract file still exists: ui/web/packages/protocol/src/types.ts" in m for m in failed)
    assert any("INV-ARCH-03: production runtime defines unapproved mock/fabrication symbol `class SneakyFakeClient`" in m for m in failed)
    assert any("INV-ARCH-07: retired DIY desktop exporter still exists: ui/desktop/src/export_writers.cc" in m for m in failed)
    assert any("INV-ARCH-07: DIY Parquet/ROOT binary container encoder `\"StreamerInfo\"` outside Muon::Io" in m for m in failed)
    assert not any("package_consumer.cmake" in m or "vm_ok.cmake" in m for m in failed)


def test_ratchet_quarantine_and_resolution_lifecycle(tmp_path):
    top = tmp_path / "ws"
    item_base = {
        "id": "TD-TEST-1",
        "severity": "P0",
        "failure_class": "fake_data_shortcut",
        "phase": "phase-1",
        "status": "open",
        "repos": ["ui"],
        "title": "fake rng",
        "quarantined_checks": ["INV-ARCH-03:ui/desktop/src/fake.cc"],
    }
    ws = _make_ws(tmp_path, ledger_items=[item_base])
    _write(str(top / "ui" / "desktop" / "src" / "fake.cc"), "std::mt19937_64 rng(1);\n")

    # 1. Quarantined baseline item surfaces as [--] advisory, NOT hard failure.
    oks, warns = _run_checks(ws)
    assert all(ok for ok, _, _ in oks), oks
    assert any((not ok) and "INV-ARCH-03" in m and "quarantined" in m for ok, m, _ in warns), warns

    # 2. A second unquarantined violation in another file fails immediately.
    _write(str(top / "ui" / "desktop" / "src" / "fake2.cc"), "EnsureNonEmptyTracks();\n")
    oks, _ = _run_checks(ws)
    assert any((not ok) and "fake2.cc" in m for ok, m, _ in oks), oks
    os.unlink(str(top / "ui" / "desktop" / "src" / "fake2.cc"))

    # 3. Resolving WITHOUT mechanized_as fails INV-GOV-04.
    bad_resolved = dict(item_base, status="resolved", quarantined_checks=[], resolved_commit="abc123")
    _write(
        str(top / "platform" / "docs" / "audits" / "tech_debt_ledger.yml"),
        yaml.safe_dump({"schema_version": 1, "items": [bad_resolved]}),
    )
    oks, _ = _run_checks(ws)
    assert any((not ok) and "INV-GOV-04" in m and "mechanized_as" in m for ok, m, _ in oks), oks

    # 4. Resolving WITH mechanized_as while leaving code broken lifts quarantine and fails INV-ARCH-03.
    good_resolved = dict(
        bad_resolved,
        mechanized_as={
            "kind": "doctor_invariant",
            "target": "governance.py:INV-ARCH-03",
            "verification": "pytest test_governance.py",
            "lesson": "Forbid synthetic RNG in non-simulator desktop runtime.",
        },
    )
    _write(
        str(top / "platform" / "docs" / "audits" / "tech_debt_ledger.yml"),
        yaml.safe_dump({"schema_version": 1, "items": [good_resolved]}),
    )
    oks, _ = _run_checks(ws)
    assert any((not ok) and "INV-ARCH-03" in m and "fake.cc" in m for ok, m, _ in oks), oks

    # 5. Removing the buggy code closes cleanly with all [ok].
    os.unlink(str(top / "ui" / "desktop" / "src" / "fake.cc"))
    oks, warns = _run_checks(ws)
    assert oks and all(ok for ok, _, _ in oks), oks
    assert all(ok for ok, _, _ in warns), warns


def test_inv_arch_06_proto_contracts_sync_unbuilt_and_built(tmp_path):
    top = tmp_path / "ws"
    ws = _make_ws(tmp_path, ledger_items=[])
    contracts = top / "contracts"
    _git_init(str(contracts), "main")
    _write(
        str(top / "platform" / "repos" / "workspace.repos"),
        yaml.safe_dump({
            "repositories": {
                "platform": {"type": "git", "url": "x", "version": "main"},
                "contracts": {"type": "git", "url": "x", "version": "main"},
                "core": {"type": "git", "url": "x", "version": "main"},
                "ui": {"type": "git", "url": "x", "version": "main"},
            }
        }),
    )
    _write(str(contracts / ".muon" / "repo.yml"), "maturity: active\nrole: contracts\n")
    _write(str(contracts / "proto" / "muon" / "v1" / "common.proto"), 'syntax = "proto3";\n')
    _write(
        str(top / "ui" / "web" / "packages" / "contracts" / "src" / "index.ts"),
        "export * from './gen/muon/v1/common_pb.js';\n"
        "export type * as WireJson from './gen/wire_json_pb.js';\n",
    )
    ws = Workspace(topdir=str(top))

    # 1. Fresh unbuilt clone (no git-ignored src/gen/ yet) passes when index.ts exports all protos.
    oks, _ = _run_checks(ws)
    assert all(ok for ok, _, _ in oks), oks

    # 2. Adding a new .proto not exported in index.ts fails immediately even before build.
    _write(str(contracts / "proto" / "muon" / "v1" / "hv.proto"), 'syntax = "proto3";\n')
    oks, _ = _run_checks(ws)
    assert any((not ok) and "INV-ARCH-06" in m and "hv.proto" in m for ok, m, _ in oks), oks

    # 3. Once src/gen/ exists, stale wire_json_pb.ts or missing *_pb.ts fails until regenerated.
    _write(
        str(top / "ui" / "web" / "packages" / "contracts" / "src" / "index.ts"),
        "export * from './gen/muon/v1/common_pb.js';\n"
        "export * from './gen/muon/v1/hv_pb.js';\n"
        "export type * as WireJson from './gen/wire_json_pb.js';\n",
    )
    _write(str(top / "ui" / "web" / "packages" / "contracts" / "src" / "gen" / "muon" / "v1" / "common_pb.ts"), "// ok\n")
    _write(str(top / "ui" / "web" / "packages" / "contracts" / "src" / "gen" / "muon" / "v1" / "hv_pb.ts"), "// ok\n")
    _write(
        str(top / "ui" / "web" / "packages" / "contracts" / "src" / "gen" / "wire_json_pb.ts"),
        "// --- muon/v1/common.proto ---\n",
    )
    oks, _ = _run_checks(ws)
    assert any((not ok) and "INV-ARCH-06" in m and "missing section for muon/v1/hv.proto" in m for ok, m, _ in oks), oks

    _write(
        str(top / "ui" / "web" / "packages" / "contracts" / "src" / "gen" / "wire_json_pb.ts"),
        "// --- muon/v1/common.proto ---\n// --- muon/v1/hv.proto ---\n",
    )
    oks, _ = _run_checks(ws)
    assert all(ok for ok, _, _ in oks), oks


def test_inv_arch_08_sbom_and_lgpl_dynamic_boundary(tmp_path):
    top = tmp_path / "ws"
    ws = _make_ws(tmp_path, ledger_items=[])
    os.makedirs(top / "platform" / "third_party" / "hfsm2", exist_ok=True)
    _write(
        str(top / "platform" / "third_party" / "LICENSES.yml"),
        yaml.safe_dump({
            "schema_version": 1,
            "vendored": {
                "hfsm2": {
                    "upstream": "andrew-gresyk/HFSM2",
                    "version": "2.12.1",
                    "spdx": "MIT",
                    "linking": "header_only",
                    "consumers": ["instrument"],
                }
            },
            "system_runtime": {
                "libmodbus": {"spdx": "LGPL-2.1-or-later", "linking": "dynamic_only"},
                "libusb-1.0": {"spdx": "LGPL-2.1-or-later", "linking": "dynamic_only"},
            },
        }),
    )
    ws = Workspace(topdir=str(top))
    oks, _ = _run_checks(ws)
    assert all(ok for ok, _, _ in oks), oks

    # Unlisted vendored directory must fail INV-ARCH-08.
    os.makedirs(top / "platform" / "third_party" / "mystery_lib", exist_ok=True)
    oks, _ = _run_checks(ws)
    assert any((not ok) and "INV-ARCH-08" in m and "mystery_lib" in m for ok, m, _ in oks), oks
    os.rmdir(top / "platform" / "third_party" / "mystery_lib")

    # Static LGPL archive in CMakeLists.txt must fail INV-ARCH-08.
    _write(
        str(top / "core" / "CMakeLists.txt"),
        "add_executable(muon-daqd daqd.cc)\n"
        "target_link_libraries(muon-daqd PRIVATE libmodbus.a)\n",
    )
    oks, _ = _run_checks(ws)
    assert any((not ok) and "INV-ARCH-08" in m and "libmodbus.a" in m for ok, m, _ in oks), oks


def test_inv_arch_09_naming_constitution_three_bus_and_x86_64_python_boundary(tmp_path):
    top = tmp_path / "ws"
    plat = top / "platform"
    backbone = top / "backbone"
    core = top / "core"
    daq = top / "daq"
    gateway = top / "gateway"
    instrument = top / "instrument"
    ui = top / "ui"
    for rdir in (plat, backbone, core, daq, gateway, instrument, ui):
        _git_init(str(rdir), "main")

    _write(
        str(plat / "repos" / "workspace.repos"),
        yaml.safe_dump({
            "repositories": {
                name: {"type": "git", "url": "x", "version": "main"}
                for name in ("platform", "backbone", "core", "daq", "gateway", "instrument", "ui")
            }
        }),
    )
    for name, rdir, mat in (
        ("platform", plat, "active"),
        ("backbone", backbone, "active"),
        ("core", core, "active"),
        ("daq", daq, "active"),
        ("gateway", gateway, "active"),
        ("instrument", instrument, "active"),
        ("ui", ui, "incubating"),
    ):
        _write(str(rdir / ".muon" / "repo.yml"), f"maturity: {mat}\nrole: {name}\n")
        if name != "platform" and mat == "active":
            _write(str(rdir / "openspec" / "specs" / "base" / "spec.md"), "# Spec\n")

    _write(str(plat / "work" / "index.yml"), yaml.safe_dump({"version": 1, "iterations": []}))
    _write(
        str(plat / "docs" / "audits" / "tech_debt_ledger.yml"),
        yaml.safe_dump({"schema_version": 1, "items": []}),
    )

    # Clean ADR-032 & ADR-033 baseline across all 4 INV-ARCH-09 dimensions:
    _write(
        str(plat / "cmake" / "MuonDependencies.cmake"),
        "macro(muon_provide_nanobind _out_available_var)\n"
        "  set(${_out_available_var} FALSE)\n"
        '  if(NOT CMAKE_CROSSCOMPILING AND CMAKE_SYSTEM_PROCESSOR MATCHES "^(x86_64|AMD64)$")\n'
        "    set(${_out_available_var} TRUE)\n"
        "  endif()\n"
        "endmacro()\n",
    )
    _write(
        str(plat / "templates" / "systemd" / "muon-daqd.service"),
        "ExecStart=@PREFIX@/bin/muon-daqd --control-endpoint ipc://@RUNTIME_DIR@/muon-daq.control.ipc\n",
    )
    _write(
        str(plat / "templates" / "systemd" / "muon-mbusd@.service"),
        "ExecStart=@PREFIX@/bin/muon-mbusd --bus %i\n",
    )
    _write(
        str(plat / "templates" / "systemd" / "muon-stationd.service"),
        "ExecStart=@PREFIX@/bin/muon-stationd \\\n  --calib-bin @PREFIX@/bin/muon-pipe\n",
    )
    _write(
        str(plat / "templates" / "systemd" / "gateway.toml"),
        '[http]\nbind_port = 8080\nbench_direct_domain_rpc = false\n[backbone.control_endpoints]\ninstrument = "ipc:///run/muon/muon-station.control.ipc"\n',
    )
    # Shared library with ARCHIVE/LIBRARY/RUNTIME DESTINATION must NOT be misclassified as an executable!
    _write(
        str(core / "CMakeLists.txt"),
        "add_library(muon_core_calibration SHARED src/calib.cc)\n"
        "install(TARGETS muon_core_calibration ARCHIVE DESTINATION lib LIBRARY DESTINATION lib RUNTIME DESTINATION bin)\n"
        "add_executable(muon-pipe cli/main.cc)\n"
        "install(TARGETS muon-pipe RUNTIME DESTINATION bin)\n",
    )
    _write(
        str(daq / "CMakeLists.txt"),
        "add_executable(muon-daqd apps/daqd.cc)\n"
        "add_executable(muon-daq-replayd apps/replay.cc)\n"
        "install(TARGETS muon-daqd muon-daq-replayd RUNTIME DESTINATION bin)\n",
    )
    _write(
        str(instrument / "CMakeLists.txt"),
        "add_executable(muon-mbusd apps/mbusd.cc)\n"
        "add_executable(muon-stationd apps/stationd.cc)\n"
        "add_executable(muon-piped apps/piped.cc)\n"
        "add_executable(muon-telemd apps/telemd.cc)\n"
        "add_executable(muonctl apps/muonctl.cc)\n"
        "install(TARGETS muon-mbusd muon-stationd muon-piped muon-telemd muonctl RUNTIME DESTINATION bin)\n",
    )
    _write(
        str(ui / "CMakeLists.txt"),
        "add_executable(muon-desktop desktop/main.cc)\n"
        "install(TARGETS muon-desktop RUNTIME DESTINATION bin)\n",
    )
    _write(
        str(instrument / "CMakePresets.json"),
        '{\n'
        '  "version": 3,\n'
        '  "configurePresets": [\n'
        '    {"name": "dev"}, {"name": "release"}, {"name": "asan"}, {"name": "tsan"},\n'
        '    {"name": "cross", "cacheVariables": {"MUON_INSTRUMENT_BUILD_PYTHON": "OFF"}},\n'
        '    {"name": "cross-test", "inherits": "cross", "cacheVariables": {"MUON_INSTRUMENT_BUILD_PYTHON": "OFF"}}\n'
        '  ],\n'
        '  "buildPresets": [{"name": "dev"}, {"name": "release"}, {"name": "asan"}, {"name": "tsan"}, {"name": "cross"}],\n'
        '  "testPresets": [{"name": "dev"}, {"name": "release"}, {"name": "asan"}, {"name": "tsan"}]\n'
        '}\n',
    )
    # Clean C++ sources (plus historical comment and test file, neither of which may false-positive)
    _write(
        str(backbone / "include" / "muon" / "backbone" / "control_bus.hh"),
        "// ADR-033 retired muon::bb and muon/backbone/rpc.hh\n"
        "namespace muon::backbone { class ControlServer {}; }\n",
    )
    _write(
        str(backbone / "tests" / "legacy_note_test.cc"),
        "// tests/ are excluded from production namespace scan\nint main() { return 0; }\n",
    )

    ws = Workspace(topdir=str(top))
    oks, warns = _run_checks(ws)
    assert oks and all(ok for ok, _, _ in oks), oks
    assert all(ok for ok, _, _ in warns), warns

    # Now inject violations across (a), (b), (c), and (d) and verify INV-ARCH-09 catches every single one:
    # (a.1) Underscore daemon binary + separate *ctl binary
    _write(
        str(daq / "CMakeLists.txt"),
        "add_executable(muon-daqd apps/daqd.cc)\n"
        "add_executable(muon_legacy_daqd apps/old.cc)\n"
        "add_executable(muon-daqctl apps/daqctl.cc)\n"
        "install(TARGETS muon-daqd muon_legacy_daqd muon-daqctl RUNTIME DESTINATION bin)\n",
    )
    # (a.2) Systemd unit running non-`d` batch tool + mismatched unit stem
    _write(
        str(plat / "templates" / "systemd" / "muon-pipe.service"),
        "ExecStart=@PREFIX@/bin/muon-pipe\n",
    )
    _write(
        str(plat / "templates" / "systemd" / "muon-wrong.service"),
        "ExecStart=@PREFIX@/bin/muon-stationd\n",
    )
    # (b) Production gateway.toml enabling bench_direct_domain_rpc = true
    _write(
        str(plat / "templates" / "systemd" / "gateway.toml"),
        '[http]\nbind_port = 8080\nbench_direct_domain_rpc = true\n',
    )
    # (c) Reintroduced retired namespace + retired Backbone header
    _write(
        str(gateway / "src" / "bad_ns.cc"),
        '#include "muon/backbone/rpc.hh"\nnamespace muon::gw { int x = 0; }\n',
    )
    _write(
        str(instrument / "telem_historian" / "src" / "bad_telem.cc"),
        "namespace muon::telem_tap { void bad() {} }\n",
    )
    # (d) Embedded Python enabled on cross-test + unguarded muon_provide_nanobind
    _write(
        str(instrument / "CMakePresets.json"),
        '{\n'
        '  "version": 3,\n'
        '  "configurePresets": [\n'
        '    {"name": "dev"}, {"name": "release"}, {"name": "asan"}, {"name": "tsan"},\n'
        '    {"name": "cross", "cacheVariables": {"MUON_INSTRUMENT_BUILD_PYTHON": "OFF"}},\n'
        '    {"name": "cross-test", "inherits": "cross", "cacheVariables": {"MUON_INSTRUMENT_BUILD_PYTHON": "ON"}}\n'
        '  ],\n'
        '  "buildPresets": [{"name": "dev"}, {"name": "release"}, {"name": "asan"}, {"name": "tsan"}, {"name": "cross"}],\n'
        '  "testPresets": [{"name": "dev"}, {"name": "release"}, {"name": "asan"}, {"name": "tsan"}]\n'
        '}\n',
    )
    _write(
        str(plat / "cmake" / "MuonDependencies.cmake"),
        "macro(muon_provide_nanobind _out)\n  find_package(Python 3.10 QUIET)\nendmacro()\n",
    )

    oks_bad, _ = _run_checks(ws)
    failed = [m for ok, m, _ in oks_bad if not ok and m.startswith("INV-ARCH-09:")]
    assert any("installed executable `muon_legacy_daqd`" in m for m in failed), failed
    assert any("installed executable `muon-daqctl`" in m for m in failed), failed
    assert any("muon-pipe.service" in m and "`muon-pipe`" in m for m in failed), failed
    assert any("muon-wrong.service" in m and "`muon-stationd`" in m for m in failed), failed
    assert any("bench_direct_domain_rpc = true" in m for m in failed), failed
    assert any("retired C++ namespace `namespace muon::gw`" in m for m in failed), failed
    assert any("retired Backbone header `muon/backbone/rpc.hh`" in m for m in failed), failed
    assert any("retired C++ namespace `namespace muon::telem_tap`" in m for m in failed), failed
    assert any("preset `cross-test` does not enforce `\"MUON_INSTRUMENT_BUILD_PYTHON\": \"OFF\"`" in m for m in failed), failed
    assert any("muon_provide_nanobind" in m for m in failed), failed


def test_inv_gov_05_cross_repo_dual_ssot_and_testdata_integrity(tmp_path):
    ws = _make_ws(tmp_path, ledger_items=[{
        "id": "TD-QUAL-28",
        "severity": "P1",
        "failure_class": "async_poll",
        "phase": "wave-3",
        "status": "open",
        "repos": ["instrument"],
        "title": "hv stale tolerance",
        "quarantined_checks": [],
    }])
    top = tmp_path / "ws"
    plat = top / "platform"

    _write(str(plat / "docs" / "adr" / "ADR-029_conditions_v3.md"), "# ADR-029\n")
    _write(
        str(plat / "governance" / "qualification_and_qc_standard.md"),
        "Class-A refs: `study:EXP-PIPE-01`, `study:WF-FAT-04`, `study:METHOD-TRACK-01`, `study:Q-PIPE-05`.\n"
        "Class-B refs: `platform:ADR-029`, `platform:TD-QUAL-28`, `platform:INV-GOV-05`.\n"
        "Dataset ref: `testdata:shentie4-v3-quick@v1`.\n",
    )

    # 1. When study/ and testdata/ are absent (partial checkout), INV-GOV-05 skips study:/testdata: gracefully
    #    while still enforcing platform:* integrity!
    oks, _ = _run_checks(ws)
    assert all(ok for ok, _, _ in oks), oks

    # 2. Populate valid study/ and testdata/ repositories -> full 3-way cross-repo resolution passes
    study = top / "study"
    testdata = top / "testdata"
    _write(str(study / "AGENTS.md"), "# study Tier-0\n")
    _write(str(study / "experience" / "cases" / "EXP-PIPE-01_adas1128" / "card.md"), "See `platform:ADR-029`.\n")
    _write(str(study / "experience" / "methods" / "METHOD-TRACK-01_tag_probe.md"), "# Method\n")
    _write(str(study / "experience" / "workflows" / "factory-qc" / "WF-FAT-04_commissioning.md"), "# WF-FAT-04\n")
    _write(str(study / "governance" / "specs" / "SPEC-02-input.md"), "# SPEC-02\n")
    _write(str(study / "governance" / "decisions" / "ADR-0008-bridge.md"), "# ADR-0008\n")
    _write(str(study / "research" / "QUESTIONS.md"), "| `Q-PIPE-05` | `P1` | open |\n")

    fp_active = "sha256:" + "a" * 64
    fp_retired = "sha256:" + "b" * 64
    _write(
        str(testdata / "catalog.yml"),
        yaml.safe_dump({
            "datasets": {
                "shentie4-v3-quick": {
                    "versions": {
                        "v1": {"status": "active", "tier": "T1", "fingerprint": fp_active},
                    }
                },
                "shentie4-golden-soak": {
                    "versions": {
                        "v1": {"status": "retired", "tier": "T2", "fingerprint": fp_retired},
                    }
                },
            }
        }),
    )
    _write(
        str(study / "sources" / "shentie-device-4-v3" / "datapackage.json"),
        '{\n'
        '  "name": "shentie-device-4-v3",\n'
        '  "upstream": {\n'
        '    "external_origins": [\n'
        '      {\n'
        '        "origin_label": "muon_testdata",\n'
        '        "origin_uri_or_path": "testdata:shentie4-v3-quick@v1",\n'
        f'        "revision_or_digest": "{fp_active}",\n'
        '        "pulled_at": "2026-12-30",\n'
        '        "artifacts": []\n'
        '      }\n'
        '    ]\n'
        '  }\n'
        '}\n',
    )
    oks, _ = _run_checks(ws)
    assert all(ok for ok, _, _ in oks), oks

    # 3. Inject dangling study:*, platform:*, testdata:*, and retired/mismatched datapackage origin -> all caught!
    _write(
        str(plat / "governance" / "broken_refs.md"),
        "Bad refs: `study:EXP-PIPE-99`, `platform:ADR-999`, `testdata:ghost-ds@v1`.\n",
    )
    _write(
        str(study / "sources" / "shentie-device-4-v3" / "datapackage.json"),
        '{\n'
        '  "name": "shentie-device-4-v3",\n'
        '  "upstream": {\n'
        '    "external_origins": [\n'
        '      {\n'
        '        "origin_label": "muon_testdata",\n'
        '        "origin_uri_or_path": "testdata:shentie4-golden-soak@v1",\n'
        '        "revision_or_digest": "sha256:' + ("c" * 64) + '",\n'
        '        "pulled_at": "2026-12-30",\n'
        '        "artifacts": []\n'
        '      }\n'
        '    ]\n'
        '  }\n'
        '}\n',
    )
    oks_bad, _ = _run_checks(ws)
    failed = [m for ok, m, _ in oks_bad if not ok and m.startswith("INV-GOV-05:")]
    assert any("`study:EXP-PIPE-99`" in m for m in failed), failed
    assert any("`platform:ADR-999`" in m for m in failed), failed
    assert any("`testdata:ghost-ds@v1`" in m for m in failed), failed
    assert any("retired dataset `shentie4-golden-soak@v1`" in m for m in failed), failed
    assert any("does not match testdata/catalog.yml" in m for m in failed), failed

