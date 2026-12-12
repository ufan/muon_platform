# Repository model

Status: current (binding; updated per [ADR-019](../adr/ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md) and [ADR-022](../adr/ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md)).

Repository boundaries, dependency directions and contract ownership. Rationales live in
[ADR-015](../adr/ADR-015_repository_and_instrument_layering.md), [ADR-019](../adr/ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md), and [ADR-022](../adr/ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md).

## Repositories

| Repository | Responsibility |
|---|---|
| `muon_platform` (`platform/`) | System specs, ADRs, engineering workflow, `muon` CLI, shared `cmake/` (`MuonCMake` + OK3568-C toolchain/fragment) and pinned `third_party/` vendor cache. Zero Muon product C++. |
| `muon_contracts` (`contracts/`) | Independent contract components: `WireFx3` (`contracts/wire/fx3/`, `CommsChampion` device wire codec; zero Protobuf/ZMQ/libusb) and `ContractsProto` (`contracts/proto/`, `.proto` IDLs + `contracts.pb.bin`), plus config and toolkit-neutral UI workspace/perspective JSON schemas (`contracts/system/`, including `contracts/system/ui/workspace_layout.schema.json`). |
| `muon_backbone` (`backbone/`) | `Muon::Backbone`: typed async RPC, `XPUB/XSUB` LVC `StateBus`, `inproc`/`ipc`/`tcp` transport (`Protobuf + ZeroMQ + Standalone Asio`), and zero-copy `SlabStore` channels. Zero HTTP. |
| `muon_gateway` (`gateway/`) | `Muon::Gateway` + `muon_gatewayd`: outer perimeter HTTP/REST/WebSocket/SSE/OpenMetrics + Auth/TLS + standalone `gateway.toml` (`CLI/envvar > gateway.toml > default`) + dynamic `TypeResolver` Protobuf↔JSON transcoding for Web UI, SSH TUI, CLI, and remote GUI. |
| `muon_core` (`core/`) | Pure hardware-free, backbone-free scientific SDK (`MuonCore`) & `muon-pipe` batch CLI: `Edm` (`BatchFrame`, `FrameDepot`, `FrameLease`), configurable `oneTBB` `Pipeline` + arbitrary-node `NodeMetrics`/`NodeTap`, `Preprocess`, `Calibration`, `Recon`, `Monitoring`, `Qc` (`Muon::Qc`), `Conditions`, and multi-backend `Io`. |
| `muon_daq` (`daq/`) | Hardware detector acquisition (`libusb` FX3, `HFSM2` FSM, `SlabStore`, `McapSegmentWriter`, `muon_daqd`, `muon_replay`). Extracted from `core/` so hardware dependencies stay isolated. |
| `muon_instrument` (`instrument/`) | Station orchestration (`muon_stationd`), validated/atomic `ConfigService`, `Muon::InstrumentSdk` (`libmuon_instrument_sdk`, `moc`-clean C++17 + C ABI `inproc://` host runtime & transport-agnostic `IClientSession` binary Protobuf push + GUI event-loop wakeup/drain SDK for Case 2 `muon-desktop`, future Qt6/`QtADS` clients, bench tools & OEM partners; zero Qt dependency), `hal/` (`muon_mbusd`), slow-control domain services, `regime/`, `HFSM2` coordinator + `ConditionsBridge`, `muon_online_pipe` (`core`↔`backbone`+`XPUB` `NodeTap` bridge), `muon_telem_tap`, `Instrument HIL Simulator` (`muon-sim`: `muon_plant_replayd` + `tools/replay_feeder/`), workstation `Workbench Replay Backend` (`muon_workbench_replayd` / `WorkbenchReplayService`), and dual-plane/2-mode `muonctl` (`Service Plane` + `hw` introspection CLI + Rich/Serial-ASCII `FTXUI` TUI). |
| `muon_ui` (`ui/`) | Omni-channel UI suite ([ADR-022](../adr/ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md)): persona-separated web apps (`muon-monitor` `/monitor/`, multi-window `muon-operator` `/operator/` [no replay], pluggable `muon-workbench` `/workbench/` + `WorkbenchPluginRegistry` + workstation Replay client, and `/lab/`, installed to `share/muon_gateway/web/<app>`), framework-free `@muon/client` TS SDK, `@muon/elements` W3C Custom Elements, shared ISA-101 design tokens & `moc`-clean C++17 `constexpr` token/docking-host seams (`ui/tokens/design_tokens.json`, `ui/include/muon/ui/{design_tokens.hh,workspace_descriptor.hh,dock_host_seam.hh}`), dual-topology `muon-desktop` C++17 academic lab GUI (`WebKit2GTK` + `--browser` fallback; Case 1 `--connect <url>` to integrated SBC, Case 2 direct-host loose bench linking `Muon::InstrumentSdk`), and future native Qt6 + `Qt-Advanced-Docking-System` (`QtADS`) CMake seam (`ui/qt/`, `-DMUON_UI_BUILD_QT=OFF` default; both `-DMUON_UI_BUILD_DESKTOP=OFF` and `-DMUON_UI_BUILD_QT=OFF` on `OK3568-C`). |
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
| `instrument/` | `contracts/`, `backbone/`, `core/` (`MuonCore`), `daq/` service API, `libmodbus`, `SQLite3`, `HFSM2`, vendored `FTXUI` (`muonctl`). Never `gateway/`, `ui/`, or Qt. |
| `ui/` | Outer HTTP/SSE/WS/JSON APIs exposed by `gateway/` (`/api/v1/{openapi.json,asyncapi.json,capabilities,history,reference-sky-map,state,stream,rpc/*}`); `contracts/system/ui/workspace_layout.schema.json`; Node/Vite/Preact toolchain (`ui/web/`); optional `CLI11` + `WebKit2GTK` + `Muon::InstrumentSdk` (`instrument/`) + `gateway/` (`ui/desktop/` Case 1 `--connect` & Case 2 direct-host `inproc://` runtime); optional future `Qt6` + `Qt-Advanced-Docking-System` (`QtADS`, `ui/qt/` gated behind `-DMUON_UI_BUILD_QT=OFF`, consuming `Muon::InstrumentSdk` `IClientSession` over `inproc://` or `ipc://`/`tcp://` Backbone; disabled alongside `-DMUON_UI_BUILD_DESKTOP=OFF` on `OK3568-C`). **Zero** C++/CMake link dependency from `core/`, `daq/`, `backbone/`, `gateway/`, or `instrument/` onto `ui/` (or Qt). |
| Offline R&D applications | `core/` (`MuonCore`) + optional `contracts/wire`. |
| OEM / partner hardware-integration hosts & native C++ GUIs | `instrument/` (`Muon::InstrumentSdk` C++17 / C ABI `inproc://` runtime & `IClientSession` `inproc://`/`ipc://`/`tcp://` binary Protobuf push + GUI wakeup/drain seam), or outer `gateway/` / `backbone/` APIs. |
| Third-party SCADA / Digital-Twin UIs | `gateway/` (`OpenAPI 3.1` + `AsyncAPI 3.0` HTTP/SSE/WS), `@muon/client` (`ui/web/packages/protocol`), `@muon/elements` W3C Custom Elements (`ui/web/packages/elements`), or `backbone/` (`Protobuf+ZMQ` native). |

## Contract ownership

| Contract | Owner |
|---|---|
| Device ↔ host binary wire framing (`CommsChampion`) | `contracts/wire/` (`muon_contracts`) |
| Control, RPC, telemetry, domain-service, time & tap `.proto` / JSON schemas | `contracts/proto/` & `contracts/system/` (`muon_contracts`) |
| Toolkit-neutral UI workspace, canonical pane & docking perspective schema (`Dockview` ↔ `QtADS`) | `contracts/system/ui/workspace_layout.schema.json` (`muon_contracts`) |
| EDM in-memory records & pipeline stage port types | `core/` (`Muon::Edm`) |
| Conditions payload schemas and interpretation | `core/` (`Muon::Conditions`) |
| Synthesized external HTTP/SSE/WS `OpenAPI 3.1` & `AsyncAPI 3.0` schemas | `gateway/` (`Muon::Gateway`, reflected from `contracts.d/*.pb.bin`) |
| Host Instrument Runtime, transport-agnostic `IClientSession` (`moc`-clean C++17 & C ABI) & `ConfigService` | `instrument/` (`muon_instrument`) |
| Shared ISA-101 design tokens & C++17 docking-host seam (`muon/ui/*.hh`), TypeScript SDK (`@muon/client`) & W3C Custom Elements (`@muon/elements`) | `ui/` (`muon_ui`) |
