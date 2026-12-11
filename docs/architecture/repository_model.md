# Repository model

Status: current (binding; updated per [ADR-019](../adr/ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md)).

Repository boundaries, dependency directions and contract ownership. Rationales live in
[ADR-015](../adr/ADR-015_repository_and_instrument_layering.md) and [ADR-019](../adr/ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md).

## Repositories

| Repository | Responsibility |
|---|---|
| `muon_platform` (`platform/`) | System specs, ADRs, engineering workflow, `muon` CLI, shared `cmake/` (`MuonCMake` + OK3568-C toolchain/fragment) and pinned `third_party/` vendor cache. Zero Muon product C++. |
| `muon_contracts` (`contracts/`) | Independent contract components: `WireFx3` (`contracts/wire/fx3/`, `CommsChampion` device wire codec; zero Protobuf/ZMQ/libusb) and `ContractsProto` (`contracts/proto/`, `.proto` IDLs + `contracts.pb.bin`), plus config JSON schemas. |
| `muon_backbone` (`backbone/`) | `Muon::Backbone`: typed async RPC, `XPUB/XSUB` LVC `StateBus`, `inproc`/`ipc`/`tcp` transport (`Protobuf + ZeroMQ + Standalone Asio`), and zero-copy `SlabStore` channels. Zero HTTP. |
| `muon_gateway` (`gateway/`) | `Muon::Gateway` + `muon_gatewayd`: outer perimeter HTTP/REST/WebSocket/SSE/OpenMetrics + Auth/TLS + standalone `gateway.toml` (`CLI/envvar > gateway.toml > default`) + dynamic `TypeResolver` Protobuf↔JSON transcoding for Web UI, SSH TUI, CLI, and remote GUI. |
| `muon_core` (`core/`) | Pure hardware-free, backbone-free scientific SDK (`MuonCore`) & `muon-pipe` batch CLI: `Edm` (`BatchFrame`, `FrameDepot`, `FrameLease`), configurable `oneTBB` `Pipeline` + arbitrary-node `NodeMetrics`/`NodeTap`, `Preprocess`, `Calibration`, `Recon`, `Monitoring`, `Qc` (`Muon::Qc`), `Conditions`, and multi-backend `Io`. |
| `muon_daq` (`daq/`) | Hardware detector acquisition (`libusb` FX3, `HFSM2` FSM, `SlabStore`, `McapSegmentWriter`, `muon_daqd`, `muon_replay`). Extracted from `core/` so hardware dependencies stay isolated. |
| `muon_instrument` (`instrument/`) | Station orchestration (`muon_stationd` `inproc://` host), `hal/` (`muon_mbusd`), slow-control domain services, `regime/`, `HFSM2` coordinator + `ConditionsBridge`, `muon_online_pipe` (`core`↔`backbone`+`XPUB` `NodeTap` bridge), `muon_telem_tap`, `muon_plant_replayd`, and `muonctl`. |
| Domain repositories (planned split when hardware lifecycles diverge) | Individual firmware + slow-control domain repos split out of `instrument/` per [ADR-015](../adr/ADR-015_repository_and_instrument_layering.md). |
| `muon_testdata` (`testdata/`) | Dataset catalog and immutable golden data ([ADR-011](../adr/ADR-011_test_data.md)). |
| `study/` | Support; changed only on explicit request (ignored by workspace-wide `muon verify`). |
| `legacy/*`, `archive/*` | Read-only references, never dependencies ([legacy inventory](../legacy_inventory.md)). |

## Dependencies (Strictly One-Way)

| Consumer | May depend on |
|---|---|
| `platform/` | Nothing at build time (`cmake/` rules consumed across repos). |
| `contracts/` | `CommsChampion` (`WireFx3`); `Protobuf` (`ContractsProto`). Nothing else. |
| `backbone/` | `contracts/proto`, `ZeroMQ`/`cppzmq`, `Standalone Asio`. Never HTTP/`libhv`, `core`, `daq`, or `instrument`. |
| `gateway/` | `contracts/proto`, `backbone/`, `libhv` (or `Boost.Beast`). Pure outer client; never linked by internal domains. |
| `core/` (`MuonCore` SDK) | `contracts/wire` (`Muon::WireFx3`), `oneTBB`, `Boost.Histogram` (header-only, `ADR-021`), `SQLite3`/`SQLiteCpp`, `zstd`, `mcap`, `CLI11`, optional `ROOT`/`Arrow`. **Zero** `backbone`, `gateway`, `daq`, `Protobuf`, `ZeroMQ`, or hardware libs. |
| `daq/` | `contracts/` (`WireFx3` + `ContractsProto`), `backbone/`, `libusb`, `mcap`, `HFSM2` (retains JSON schema compatibility with `core/contracts/science/persistence/` only; zero CMake/C++ link dependency on `core/`). Never `gateway` or `instrument`. |
| `instrument/` | `contracts/`, `backbone/`, `core/` (`MuonCore`), `daq/` service API, `libmodbus`, `SQLite3`, `HFSM2`. |
| Offline R&D applications | `core/` (`MuonCore`) + optional `contracts/wire`. |
| External / Lab UIs | `gateway/` (HTTP/REST/WS/JSON) or `backbone/` (`Protobuf+ZMQ` native). |

## Contract ownership

| Contract | Owner |
|---|---|
| Device ↔ host binary wire framing (`CommsChampion`) | `contracts/wire/` (`muon_contracts`) |
| Control, RPC, telemetry, domain-service, time & tap `.proto` / JSON schemas | `contracts/proto/` & `contracts/system/` (`muon_contracts`) |
| EDM in-memory records & pipeline stage port types | `core/` (`Muon::Edm`) |
| Conditions payload schemas and interpretation | `core/` (`Muon::Conditions`) |
