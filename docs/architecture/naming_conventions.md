# Platform Naming Constitution & Taxonomy

Status: current (normative naming specification per [ADR-032](../adr/ADR-032_modular_bench_slices_multimodal_hmi_and_x86_python_boundary.md) and [ADR-033](../adr/ADR-033_three_bus_architecture_tap_taxonomy_and_naming_constitution.md); mechanized by `muon doctor` `INV-ARCH-09`).

## 1. Intra-Instrument Three-Bus Planes vs. Mechanisms (`Muon::Backbone`)

| Architectural Plane | Header | Primary C++ Types (`muon::backbone`) | Underlying Mechanism | CLI Flag / Env / UDS Suffix |
|---|---|---|---|---|
| **ControlBus** | `control_bus.hh` | `ControlServer`, `ControlClient`, `ControlNodeHost`, `ControlContext`, `ControlStatus`, `ControlCallOptions` | ZeroMQ `ROUTER`/`DEALER` + `muon.v1.RpcEnvelope` | `--control-endpoint` / `MUON_<SVC>_CONTROL` / `muon-<svc>.control.ipc` |
| **StateBus** | `state_bus.hh` | `StatePublisher`, `StateSubscriber`, `StatePublisherOptions`, `StateSubscriberOptions` | ZeroMQ `XPUB`/`XSUB` + bounded LVC cache | `--state-endpoint` / `MUON_<SVC>_STATE` / `muon-<svc>.state.ipc` |
| **DataBus** | `data_bus.hh`, `slab_pool.hh` | `DataPublisher`, `DataSubscriber`, `DataChunkView`, `DataHeader`, `DataTransportPattern` | `SlabPool` + `SlabHandle` lock-free arena + `inproc`/`ipc` ZeroMQ | `--data-endpoint` / `MUON_<SVC>_DATA` / `muon-<svc>.data.ipc` |

## 2. Observability & Data-Flow Vocabulary

- **`DataBus` Stream**: Primary high-rate raw (`WireFx3`) or event-batch payload stream over `DataBus`. Never call `DataBus` transport `"tap"`.
- **`State` (`state/<domain>/<resource>`)**: LVC-enabled (`enable_lvc = true`) steady-state snapshots on `StateBus`:
  - `state/instrument/{status,capabilities,overview}`
  - `state/daq/status` (multi-instance: `state/daq/<instance_id>/status`)
  - `state/daq_replay/status`
  - `state/pipeline/{metrics,recordings,tracks}` (+ `/tracks/tight`, `/tracks/mva`)
  - `state/regime/status`
  - `state/domain/<type>/status` (singleton: `lv`, `hv`, `gas`, `pose`) and `state/domain/<type>/<instance>/status` (multi-instance: `env/internal`, `env/external`, `vibration/internal`, `vibration/external`)
  - `state/hil_sim/status`
  - `state/workbench_replay/session`
- **`Event` (`event/<domain>/<resource>`)**: Non-LVC discrete transition/audit records on `StateBus`:
  - `event/instrument/journal`, `event/instrument/lifecycle`, `event/regime/transitions`
- **`Tap` (`tap/<domain>/<point>`)**: Strictly demand-gated (`0` cost when unsubscribed), rate-limited (`max_hz`/`max_bps`), non-blocking diagnostic probes (`tap/daq/raw_diag`, `tap/pipeline/<stage_id>`).
- **`TelemHistorian` (`muon-telemd`)**: Persistent SQLite downsampled time-series archiver implementing `muon.v1.TelemetryHistoryService` (`backend = "telem_historian_sqlite"`).

## 3. Executable Families (`kebab-case`)

1. **Workspace Dev CLI (workstation-only)**: `muon`
2. **Unified Runtime Control / REPL / TUI CLI**: `muonctl` (`station`, `daq`, `pipe`, `hv`..`pose`, `regime`, `conditions`, `gateway`, `tap`, `actions`, `shell`, `tui`)
3. **Foreground Batch & Desktop Tools (no `d`)**: `muon-pipe`, `muon-legacy-convert`, `muon-desktop`
4. **Background Daemons (mandatory `d` suffix, 1:1 with `muon-<role>d.service`)**:
   - Production: `muon-daqd`, `muon-piped`, `muon-stationd`, `muon-domaind`, `muon-mbusd`, `muon-regimed`, `muon-telemd`, `muon-gatewayd`
   - HIL Simulation & Replay: `muon-daq-replayd`, `muon-hil-simd`, `muon-workbench-replayd`

## 4. C++ Namespaces, CMake Targets & SDK Platform Boundaries

- **C++ Namespaces**: Full-word `snake_case` under `muon::` (`muon::contracts`, `muon::wire::fx3`, `muon::backbone`, `muon::gateway`, `muon::edm`, `muon::component`, `muon::conditions::v3`, `muon::preprocess`, `muon::recon`, `muon::observables`, `muon::pipeline`, `muon::calibration`, `muon::monitoring`, `muon::qc`, `muon::io`, `muon::daq`, `muon::daq::hmi`, `muon::hal`, `muon::domains`, `muon::regime`, `muon::telem_historian`, `muon::config_service`, `muon::instrument_core`, `muon::instrument`, `muon::instrument::cli`, `muon::online_pipe`, `muon::workbench_replay`, `muon::sdk`, `muon::ui`, `muon::desktop`). Retired abbreviations (`muon::bb`, `muon::gw`, `muon::calib`, `muon::mon`, `muon::ctl`, `muon::telem_tap`, `muon::online`) are forbidden without alias shims.
- **CMake Export Targets**: `UpperCamelCase` under `Muon::` (`Muon::Backbone`, `Muon::DaqCore`, `Muon::DaqHmi`, `Muon::TelemHistorian`, `Muon::InstrumentCore`, `Muon::InstrumentSdk`, `Muon::Observables`).
- **SDK Platform Boundaries**:
  - **Embedded ARM64 SBC (`OK3568-C` & future SoMs)**: C/C++17 native daemons, `muonctl`, and C11/C++17 SDK only; **zero Python runtime or Python SDK**.
  - **`x86_64` Workstation / Server / Laptop**: Full C11/C++17 SDK, 3 top-level Web NPM packages (`@muon/contracts`, `@muon/client`, `@muon/elements`), and dual-mode Python `muon_sdk` (`py3-none-any` `GatewayClient` + `x86_64` `abi3` `_muon_sdk`).
