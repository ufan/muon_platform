# System architecture

Status: current (binding; updated 2026-12-12 per [ADR-022](../adr/ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md) and [ui_ux_architecture.md](../notes/ui_ux_architecture.md)).

The components, boundaries and data flow of the muography instrument. This document is binding;
change it together with the decision behind the change (ADR or decision log). Targets described here
are not claims of implementation; component specifications state what exists.

## 1. Principles

- Hardware stays behind domain services. Applications and orchestration never address devices
  ([ADR-003](../adr/ADR-003_hardware_domains_services_and_controllers.md), [ADR-014](../adr/ADR-014_hardware_domains_transports.md)).
- Domain controllers own deterministic control, safety and interlocks; central software orchestrates.
- The instrument commands every domain, core included; core never commands another domain
  ([ADR-015](../adr/ADR-015_repository_and_instrument_layering.md)).
- Control, scientific data and telemetry are separate planes (§4). Sensor data reaches algorithms
  only as immutable conditions.
- Raw data is immutable, and every scientific product is traceable to its inputs (§6).
- Live and replayed acquisition feed one raw-stream contract; online and offline processing share
  code ([ADR-008](../adr/ADR-008_data_sources_and_verification.md)).
- Algorithms exchange Muon EDM objects inside a DAG runtime, not through services
  ([ADR-001](../adr/ADR-001_reconstruction_runtime.md), [ADR-002](../adr/ADR-002_muon_edm_serialization.md)).
- Linux ARM64 stays supported.

## 2. Composition

```text
Micromegas detector -> front-end/FPGA -> DAQ -> scientific pipeline -> data products
                                          |                              |
                               immutable raw archive          applications / digital twin

HV / gas / LV / pose / environment / vibration -> domain services -> instrument coordination (sole system entry in field & lab)
                          |                                                  |
                telemetry / pure-consumer TSDB tap <--------------- status, safety & operation
                          |
       ConditionsBridge (deadband IOVs) -> conditions.db -> scientific pipeline
```

| Domain | Responsibility |
|---|---|
| DAQ | Detector readout and device control, high-rate transport, raw capture and acquisition metadata. |
| HV | Bias generation (meshes and drift), ramping, voltage and nanoamp current measurement, protection (`safe_standby` controlled ramp-down vs. `abort` cut). |
| Gas | Flow regulation, `auto_cycle` gas-saving duty cycle, 3 s valve lead/lag sequencing, outlet leak check and autonomous over-pressure relief. |
| LV | Switched power rails for instrument electronics with immutable protected host/comms rails. |
| Pose | Detector orientation (3-axis inclinometer) and optional outdoor GNSS position + lever-arm fusion. Active motion control is not required. |
| Environment | Internal (`env/internal`) and external (`env/external`) temperature, humidity and optional barometric pressure. |
| Vibration | Internal (`vibration/internal` detector-box shock/microphonics) and external (`vibration/external` ambient/TBM rock) mechanical dynamics (`a`, `v`, `d`, dominant `Hz`). |
| Instrument | Sole top-level coordinator and runtime boundary in field (`Autonomous`), lab (`ManualHold`) and OEM embedded hosts: 3-region supervision (`SafetySupervisor` × `CampaignLifecycle` × `OperationalContext`), validated/atomic `ConfigService`, daemon-free `inproc://` `Muon::InstrumentSdk` (C++17 + C ABI), optional operational context/ring fusion (`muon_regimed`), deadband `ConditionsBridge` + `ExtrinsicsSynthesizer`, pure-consumer TSDB projection (`muon_telem_tap` + `Fluent Bit`), and dual-plane `muonctl`. |
| Core | Preprocess (`DecodedBoardFrame` + shared `HitCalibrator`), pure muon-intrinsic DQM/QC (`muon_dqm`, `Muon::Qc`), event building, reconstruction, conditions interpretation and multi-backend I/O (`MuonCore`, hardware-free and backbone-free). |
| UI & Applications | Five persona-separated operator/analyst surfaces (`muon-monitor`, multi-window `muon-operator`, pluggable `muon-workbench` + workstation `Workbench Replay`, dual-plane/2-mode `muonctl`, dual-topology `muon-desktop`), 3-tier external SDKs (`OpenAPI/AsyncAPI`, `@muon/client`, `@muon/elements`), application products (density inversion, anomaly maps, reports) and digital twin ([ADR-007](../adr/ADR-007_digital_twin.md), [ADR-022](../adr/ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md)). |

Cooling and dehumidification are out of scope. Repository boundaries: [repository model](repository_model.md).

## 3. Control and services

```text
Application -> instrument -> domain service API
            -> domain controller (host software adapter, or on-board controller via a host proxy)
            -> transport (configured per device) -> hardware
```

- Domain services expose typed capabilities plus lifecycle, status, health, alarms, `control_lease` and lease-exempt downward safety preemption (`safe_standby`, `abort`), with a three-layer structure (capability API → C++17 MCU-simulating domain controller → pluggable hardware or historical-trace adapter, [ADR-003](../adr/ADR-003_hardware_domains_services_and_controllers.md), [ADR-018](../adr/ADR-018_multi_domain_instrument_context_pose_and_threshold_model.md)). Every slow-control/sensor domain is declared `disabled | optional | required` per machine in `station_topology.toml`.
- Service interfaces use the compiled internal **`Muon::Backbone`** (`Protobuf + ZeroMQ`: `inproc://` consolidated, `ipc://` local multi-process, `tcp://` remote; `gRPC C++` `P2` fallback), paired with a decoupled **`Muon::Gateway`** HTTP/REST + WebSocket/SSE outer perimeter (`libhv` `P1` / `Boost.Beast` `P2`, dynamic `Protobuf TypeResolver` transcoding, [ADR-019](../adr/ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md)). Domain services and DAQ never embed HTTP servers. High-rate DAQ raw slabs (`10 KB/s – 50+ MB/s`) flow zero-copy over bounded `SlabStore` + `ZMQ` channels paired with optional segmented MCAP recording.
- DAQ uses a dedicated high-rate link (USB today) and is never on a slow-control bus.
- Slow control ([ADR-014](../adr/ADR-014_hardware_domains_transports.md), [ADR-018](../adr/ADR-018_multi_domain_instrument_context_pose_and_threshold_model.md)): a versioned `device_map.toml` maps logical components to transport URIs (`rtu://` or `rtu-tcp://` direct in-process on exclusive ports; IEC 61158 `Modbus-TCP` `MBAP` via an optional write-priority per-port multiplexer `muon_mbusd` on shared half-duplex RS-485 buses; `sim://` or `replay://` for testing and target-board HIL emulation).
- **Host Instrument Runtime SDK (`Muon::InstrumentSdk`):** `instrument/` exports `libmuon_instrument_sdk` (C++17 API + stable C ABI header), consolidating DAQ acquisition, configured slow-control domains, `ConditionsBridge`, `OnlinePipeApp`, `ConfigService` and local gateway adapters into a daemon-free single-process `inproc://` runtime used by direct-host `muon-desktop` (Case 2 loose testbenches without an SBC), internal developer bench tools, and strategic OEM hardware-integration partners.
- **Role-Partitioned Configuration Governance (`ConfigService`):** Configuration mutations flow through a validated, atomic, revisioned `ConfigService` enforcing preflight cross-file checks matching `muon station validate`, automatic backup + rollback, and idle-run / HV-safe interlocks. Authority is partitioned by persona surface: zero server mutation in `muon-monitor`; site/extrinsics, domain presence & Modbus/serial bus commissioning (`station_topology.toml`, `device_map.toml`), storage/gateway settings, and selection of **Approved** operating/pipeline/MVA/QC profiles in `muon-operator`; Pipeline DAG (`T1..T9`/`T10`), QC rule, geometry/mapping and `conditions.db` calibration/alignment IOV authoring, replay backtesting and profile publication in `muon-workbench`; and a 1-page Lab Hardware & Chamber Z-Spacing Setup drawer in `muon-desktop`.
- **Five-Surface Persona-Separated UI & CLI Plane ([ADR-022](../adr/ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md)):**
  1. **`muon-monitor` (`/monitor/`):** Strict zero-control read-only customer/stakeholder delivery surface (2D relative transmission $R = \Phi_{\text{obs}}/\Phi_{\text{ref}}$, summary health, `<muon-twin-slot>` W3C Custom Element extension slot, `?embed=1` SCADA mode).
  2. **`muon-operator` (`/operator/`):** Unified, multi-window-native daily driver for operators, field commissioning/maintenance and backend support across 5 views (`Overview & Telemetry Cockpit`, `DAQ & Storage`, `Slow Control & Subsystems`, `Online Health & QC`, `Station Settings & Commissioning`) addressable on separate displays (`/operator/?view=<view>&standalone=1` + `[↗]` popout synced via `SharedWorker` + `BroadcastChannel`). **Excludes Replay.**
  3. **`muon-workbench` (`/workbench/`):** Pluggable `WorkbenchPluginRegistry` + `Dockview` + `popout.html` R&D workhorse for core algorithm developers, analysts and physics experts — hosts **Archive/DB/Portal/File Replay**, `XYFlow + ELKjs` DAG Studio, Live/Replayed `NodeTap`, Conditions/Geometry/Calibration IOV Studio, Cross-Station & A/B (`MuonCore` v3 vs. legacy MongoDB) Differential Parity, and dynamic ES-module/Custom-Element pane plugins.
  4. **`muonctl` (`instrument/` CLI + 2-Mode TUI):** Dual-plane native toolset running independently or **in parallel** alongside any active GUI: (a) Service Plane (`status`, `watch`, `daq`, `hv`, `lv`, `gas`, `env`, `pose`, `pipeline`, `tap`, `qc`, `config`, `rpc` over ZMQ Backbone) and (b) Hardware Introspection & Fine-Tuning Plane (`muonctl hw usb|modbus|ipc|sqlite|clock` reporting Linux `sysfs` USB3/FX3 link facts, `muon_mbusd`-routed or maintenance-RTU Modbus probes, IPC socket liveness, SQLite WAL health and clock sync). `muonctl tui` renders in **Rich Terminal Mode** (default on SSH/Ethernet/UTF-8 PTYs: UTF-8 box-drawing, Braille `2×4` plots, 256/TrueColor ISA-101 palette) or **Serial-ASCII Fallback Mode** (`--ascii`, auto-enabled strictly on UART `ttyS*`/`ttyAMA*`/`ttyFIQ*`, `TERM=vt100|vt220|dumb`, or `LANG=C`: pure 7-bit ASCII + 16-color ANSI).
  5. **`muon-desktop` (`/lab/` + `ui/desktop/`):** Dual-topology academic/lab instrument supporting **Case 1** (integrated `OK3568-C` SBC running station daemons + `gatewayd`, serving `/lab/` to any browser or `muon-desktop --connect <url>`) and **Case 2** (direct-host loose testbench with zero SBC, linking `Muon::InstrumentSdk` `inproc://` with active-run/HV close guards).

## 4. Information planes

| Plane | Content |
|---|---|
| Control | Commands, operating modes, configuration, lifecycle, safety and health. |
| Scientific data | Raw capture → validated records → EDM objects → products. |
| Telemetry | Continuous low-rate operating measurements and pose, stored locally first and then forwarded; resolved into conditions. |

DAQ takes part in control and scientific data; telemetry and raw detector traffic do not share a transport.

## 5. Scientific data path

The chain of scientific modules and the contracts between them. Updated at step 0 of every domain
iteration ([engineering process §1](../../governance/engineering_process.md#1-development-approach)).

### 5.1 Chain

```text
 detector ──USB/FX3──▶ daq ──raw stream──▶ preprocess ──board frames──▶ recon ──events/hits/tracks──▶ imaging
                        │                  (decode, CRC,               (event building,               (rates, flux,
                        │                   validation)                 hits, tracking)                opacity)
                        └──▶ raw persistence (immutable)                       └──▶ analysis
 replay ──same raw-stream contract──▶ preprocess …
```

daq, preprocess and recon are modules of `core`; the arrows are contracts in
`core/contracts/science/`. The device ↔ host wire protocol belongs to the DAQ hardware reference
(`core/daq/ref/<target>/`). Density inversion and other application products are a separate layer
downstream of imaging (§5.2).

| Module | Responsibility |
|---|---|
| daq | Command acquisition hardware (`frozen`-by-default FPGA `0x04` `DaqHardwareThresholdConfig`, `threshold_epoch_id`); produce raw bytes and run metadata. |
| preprocess | Decode raw frames into lossless validated `DecodedBoardFrame` records (framing, CRC, malformed or lost frames, feeding unfiltered `muon_dqm`), followed by shared `HitCalibrator` (pedestal subtraction, `env/internal` + `gas` + `hv` `GasGainEnv(t)` normalization, and dual seed/neighbor $S/N$ `SignalThresholdConfig` selection). Raw bytes never reach event building. |
| recon | Build events and reconstruct hits, clusters and tracks from validated/calibrated records and conditions (`online_causal` parity or `offline_bracketed` interpolation). The published event frame is the canonical handoff; diagnostics and metrics are side outputs. The event-builder spec is staged in [core](../../../core/daq/doc/specs/event-builder.md) until the recon module exists. |
| imaging | Compute physics products from tracks: rates, angular flux, opacity. |
| analysis | Validate, calibrate and study outputs. |
| conditions | Resolve geometry, mapping, alignment, calibration and telemetry intervals into immutable snapshots (§6). |

Reconstruction is a declarative TOML-configured DAG over **`oneTBB v2021.11.0`** (`flow::graph` + `task_arena`, `Taskflow v3.11.0` `P2`, [ADR-001](../adr/ADR-001_reconstruction_runtime.md), [ADR-019](../adr/ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md)) with startup-fixed `ColumnSlot` `BatchFrame`s, bounded zero-malloc `FrameDepot`s, and arbitrary intermediate-node `NodeMetrics`/`NodeTap` observability. Algorithms consume EDM objects (`AIDASoft/podio` semantics) and immutable conditions via hardware-free `MuonCore` (`core/`) and link only `Muon::WireFx3` (`contracts/wire/`) — never `daq/` or `backbone/`. Offline and cloud exports support compact binary, dictionary-free CERN ROOT (`TTree`/`RNTuple`) and Arrow/Parquet ([ADR-002](../adr/ADR-002_muon_edm_serialization.md), [ADR-016](../adr/ADR-016_edge_buildroot_and_multi_backend_analytics.md)).

### 5.2 Processing stages

The chain falls into three stages by purpose. Stages group modules; they are not modules.

| Stage | Content | Modules | Role |
|---|---|---|---|
| Event reconstruction | raw data → decoded records → events, hits, clusters, tracks | daq, preprocess, recon | mandatory; common to every application |
| Physics products | muography quantities: rates, angular flux, opacity | imaging | mandatory; the minimum value, common to every application |
| Application products | use-case products: density models, anomaly maps, risk indicators, reports | application layer, outside the scientific chain | value-added; may fuse other data (geology, BIM, surveys, telemetry) |

Event reconstruction and physics products run online and offline on shared code.

### 5.3 Downstream needs

Checked before an upstream contract is frozen.

| Contract | Consumers | Known needs | Open |
|---|---|---|---|
| Raw stream (daq → preprocess) | preprocess, persistence, replay | byte-exact capture, run metadata, loss markers | chunking for several, possibly disconnected consumers |
| Board frames (preprocess → recon) | event builder | event key, source/chip/channel identity, timestamps, validation flags ([draft](../../../core/contracts/science/pipeline/README.md)) | late, duplicate and timeout policy |
| Event frames (recon → downstream) | hit building, monitoring, persistence | status and reason, source coverage, host timestamps | schema, per-consumer payload |
| Tracks (recon → imaging, analysis) | imaging, analysis | direction, reference-plane position, fit quality, time | uncertainty model, selection flags |

### 5.4 Boundary test for a new module

Is it about bytes, records, events, tracks, studies or images? Does it produce or consume a
canonical contract? Can it run online, or only offline? If it spans more than one layer, the
boundary is too wide.

## 6. Conditions, time and provenance

- Local SQLite persistence is partitioned by lifecycle ([ADR-018](../adr/ADR-018_multi_domain_instrument_context_pose_and_threshold_model.md)): append-only archive-ready **`conditions.db`** (immutable content-addressed blobs and revisioned IOVs, written solely by `muon_instrumentd`'s deadband `ConditionsBridge` and `muon_calib`, opened read-only by `preprocess` and `recon`), **`dqm.db`** (`14–30` day rolling `muon_dqm` metrics and alerts), and **`regime.db`** (`muon_regimed` operational context and TBM ring backfill state).
- Online, `ConditionsBridge` commits deadband-compressed slow-control IOVs (`GasGainEnv` from `env/internal` + `gas` + `hv`, `DetectorAttitude`, dual WGS-84 + metric `SiteFrame` `StationExtrinsics`, and `rev 1` `online_causal` `ContextInterval`s); delayed external backfills (daily TBM ring logs or backup DBs) append higher-revision (`rev N`) immutable IOVs without mutating `rev 1`. Algorithms never query live telemetry endpoints.
- The edge appliance clock is the common time reference (monotonic time with `boot_id`, UTC, sync state; disciplined via Linux `gpsd` + `chrony` `1PPS` → `synced_gnss` when GNSS is present). Device clocks map to it through correlation records with an uncertainty; the budget is about 1 s, so no PTP is needed.
- Producers stay 100% blind to WAN TSDBs; optional `muon_telem_tap` + `Fluent Bit` (`P1`) forwards projected streams and OpenMetrics with bounded filesystem spooling while preserving `event_time_utc_ns`.
- Every product records instrument and firmware identity, software (core) revision, algorithm version and parameters, conditions snapshot ID and hash (`conditions_mode`: `online_causal` | `offline_bracketed`), `threshold_epoch_id`, `geometry_epoch_id`, and time. A conditions override keeps both identities.

## 7. Offline data, HIL simulation, workbench replay and digital twin

- Offline datasets (`testdata`) are where single features and components iterate and are
  verified, run directly without the online pipeline ([ADR-008](../adr/ADR-008_data_sources_and_verification.md)).
- Live and replayed streams share one raw-stream contract: decoding, validation, event building,
  schemas and publishing are identical in every mode, with only source pacing, clock, backpressure
  and sink policies differing in metadata.
- **Hard separation between `Instrument HIL Simulator` (`muon-sim`) and `Workbench Replay` ([ADR-022](../adr/ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md)):**
  - **`Instrument HIL Simulator` (`muon-sim`):** `muon_plant_replayd` + raw frame feeder (`instrument/tools/replay_feeder/`) emulates FX3 slabs and Gen-1 Modbus-TCP slaves strictly for **Hardware-in-the-Loop (HIL) target board (`ok3568-device-1`) and daemon FSM verification** inside the engineering test suite.
  - **True `Workbench Replay` (`muon_workbench_replayd` / `WorkbenchReplayService`):** Released analyst capability running `MuonCore` natively on an `x86_64` workstation or compute server (zero `OK3568-C` board and zero Modbus emulation in the loop), connecting read-only to the **Fleet Backup Raw Archive** (`/data/muon/shentie/device_N/run/K`), **Historical Databases** (MySQL telemetry synthesized into `online_causal`/`offline_bracketed` Conditions IOVs + MongoDB legacy tracks for A/B differential parity), **Data Portal / Run Catalog**, and local `.mcap`/`.dat`/`.root`/`.parquet` files. Field stations do not run Replay.
- Golden datasets are versioned and immutable ([ADR-011](../adr/ADR-011_test_data.md)).
- Physics simulation is not part of this project; a separate simulation project could feed the
  pipeline only through the raw-stream contract. Hardware domain simulators and fakes remain (§3).
- The digital twin links object geometry, detector deployment, products, density fields and
  interpretation, with consistent model identities across reconstruction and display and external
  web extension via `<muon-twin-slot>` ([ADR-007](../adr/ADR-007_digital_twin.md), [ADR-022](../adr/ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md)).

## 8. Deployment and technology

- Develop on Linux x86_64; deploy on Linux desktops and ARM64 edge appliances, with systemd and
  Debian packages. Atomic OTA and fleet management are later ([ADR-004](../adr/ADR-004_deployment_and_updates.md)).
- Firmware: MCU-based domain controllers (RTOS not fixed); FPGA for detector front-end processing.
- Software: C++17 and unified `MuonCMake`, `Intel oneTBB`, `Protobuf` + `ZeroMQ` (`Muon::Backbone`), quarantined `libhv` (`Muon::Gateway`), `Muon::EDM` / MCAP / `ROOT` / `Arrow`, `Muon::InstrumentSdk` (C++17 + C ABI `inproc://` runtime), `RKNPU2` on RK3568; Web (`Preact + Signals`, `Dockview`, `XYFlow + ELKjs`, modular `ECharts + uPlot + JSROOT`), dual-plane/2-mode `FTXUI` `muonctl`, `WebKit2GTK` `muon-desktop`, and `@muon/client` + `@muon/elements` SDKs ([ADR-022](../adr/ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md)).
- Add a dependency only when it solves a real problem, supports ARM64 and does not weaken a boundary.

## 9. Verification

Requirements trace to unit and contract tests, offline-dataset/golden comparisons, online-pipeline
replay, domain-simulator integration and hardware-in-the-loop tests. Tests name the requirement IDs
they cover. A passing build or replay is not evidence of verified detector behaviour; report checks
not performed.

## 10. Open points

| Topic | State |
|---|---|
| Slow-control service interfaces | Deferred. When started: transport-independent, Modbus host adapters first, and each domain states which protection lives in the device and which in its controller. |
| Physics-products module (imaging) | Home not decided: core or its own repository. |
| C++ standard | Component builds decide (C++17 toolchain today); no workspace-wide standard yet. |
