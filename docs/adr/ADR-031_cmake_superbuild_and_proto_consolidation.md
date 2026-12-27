# ADR-031 Top-Level CMake Superbuild and 2-Library `MuonContracts` Consolidation

Status: Accepted (confirmed 2026-12-27; partially supersedes §1 per-domain `SHARED` CMake library granularity in [ADR-020](ADR-020_v3_modular_contracts_edm_layering_and_webui.md); preserves all `ADR-019`/`ADR-020` runtime dependency boundaries)
Related: [ADR-015](ADR-015_repository_and_instrument_layering.md), [ADR-019](ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md), [ADR-020](ADR-020_v3_modular_contracts_edm_layering_and_webui.md), [engineering_process.md](../../governance/engineering_process.md)

## Decision

1. **Consolidate `contracts` Protobuf CMake Targets from 13 to 2 `SHARED` Libraries (`Option 2A`):**
   - Keep all 15 `.proto` schema files (`envelope`, `common`, `component`, `lv`, `hv`, `gas`, `env`, `vibration`, `pose`, `daq`, `regime`, `telemetry`, `domains`, `instrument_control`, `instrument`), all per-domain `contracts.d/*.pb.bin` and combined `contracts.pb.bin` `FileDescriptorSet` artifacts, `Muon::WireFx3` (`STATIC`, zero Protobuf), and `Muon::ContractsPlugin` (`INTERFACE`, zero Protobuf) unchanged.
   - Replace the 11 intermediate per-domain `SHARED` libraries (`ContractsCommon`, 9 `Contracts<Domain>`, `ContractsInstrument`) and the `INTERFACE` umbrella with **2 compiled `SHARED` libraries**:
     - `Muon::ContractsEnvelope` (`libmuon_contracts_envelope.so`): compiles `envelope.proto` only; remains strictly payload-blind for `Muon::Backbone`.
     - `Muon::ContractsProto` (`libmuon_contracts_proto.so`): compiles all 14 non-envelope `.proto` schemas and links `PUBLIC Muon::ContractsEnvelope`.
   - Preserve every `ADR-019`/`ADR-020` link wall mechanically via `muon_assert_targets_forbid_links`:
     - `MuonCore` (`core/`) links zero Protobuf targets (`Muon::ContractsEnvelope`, `Muon::ContractsProto`, `protobuf::libprotobuf` all forbidden).
     - `Muon::Backbone` (`backbone/`) links `PUBLIC Muon::ContractsEnvelope` only (`Muon::ContractsProto` forbidden).
     - `Muon::Gateway` (`gateway/`) links `PUBLIC Muon::Backbone` only and discovers domain RPCs dynamically via `contracts.d/*.pb.bin` (`Muon::ContractsProto` forbidden).
   - Retire legacy per-domain CMake component names (`ContractsCommon`, `ContractsLv`, …, `ContractsInstrument`); `find_package(MuonContracts COMPONENTS ContractsHv)` fails cleanly so stale link lists cannot drift silently.

2. **Top-Level Pure-CMake Superbuild & Removal of Configure-Time Nested Builds:**
   - Add a pure-CMake single-graph Superbuild at [`platform/cmake/superbuild/CMakeLists.txt`](../../cmake/superbuild/CMakeLists.txt) and `CMakePresets.json` (`dev`, `release`, `asan`, `tsan`, `cross`, `cross-test`; zero product C++ inside `platform/`), exposed via `muon build` (`contracts -> backbone -> core -> daq -> gateway -> instrument -> ui`).
   - Delete all 6 configure-time `execute_process(... cmake --build ...)` sibling `_deps/` auto-staging blocks from `backbone`, `core`, `daq`, `gateway`, `instrument`, and `ui`.
   - Preserve standalone single-repository CMake builds and `WS-004` `package_consumer` relocation tests via `if(NOT TARGET Muon::...) find_package(...) endif()` backed by a shared workspace preset stage prefix:
     - Local `muon verify`: `<workspace>/build/stage/<preset>`
     - Remote `jw-x86-verify`: `$REMOTE_ROOT/stage/$PRESET`
     - Cross-compile `jw-ok3568-dev`: `$MUON_TARGET_EXTRA_SYSROOT` (`DESTDIR=$EXTRA`)
   - Propagate `CMAKE_PREFIX_PATH` lib dirs into `CMAKE_BUILD_RPATH` and automatically clear stale `/_deps/` CMake cache entries inside `muon_setup_package_discovery()`.

3. **Mechanized Anti-Regression Guard (`INV-ARCH-05`):**
   - Enforce `INV-ARCH-05` in `platform/tools/muon/src/muon_cli/governance.py` (`muon doctor`) forbidding both configure-time `execute_process(... --build ...)` inside product/platform CMake files (excluding `tests/`) and hardcoded developer `/home/<user>/` paths (allowing dedicated VM users `forlinx` and `muon`).

## Why

- **Eliminates configure-time nested builds & stale `.so` drift:** The 6 copied `execute_process(--build)` `_deps/` blocks rebuilt upstream repos redundantly during CMake configure (causing multi-minute stalls on `ui`, inconsistent sanitizer flags across `_deps/`, and stale binary linkage). A single Ninja graph makes zero-change rebuilds complete in `< 1 s` and propagates compiler/sanitizer flags uniformly.
- **Matches actual schema coupling:** Because `domains.proto` / `instrument.proto` and `oneof` envelopes couple domain headers at runtime and in `instrument`/`ui` builds, maintaining 11 separate domain `.so` targets created CMake boilerplate and link-order complexity without eliminating real rebuilds. Keeping `ContractsEnvelope` separate preserves the exact `Backbone`/`Gateway` payload-blindness boundary while consolidating everything else into `ContractsProto`.
- **Preserves multi-repo boundaries (`Option 2A` vs. monorepo `Option 2B`):** All 8 Git repositories stay independent and standalone-buildable (`engineering_process.md` §6), avoiding disruptive repository merges while fixing build-graph ergonomics.

## What Remains in Force from ADR-020

- All 15 `.proto` schema files and per-domain `contracts.d/*.pb.bin` + `contracts.pb.bin` runtime descriptor sets.
- `Muon::Backbone -> Muon::ContractsEnvelope` only, `Muon::Gateway -> Muon::Backbone` only, and `MuonCore` zero-Protobuf purity.
- `ADR-020` §2 (3-tier EDM layering, as refined by `ADR-028`) and §3 (`CLI11` & synchronized replay).
