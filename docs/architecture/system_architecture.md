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
| Instrument | Sole top-level coordinator and runtime boundary in field (`Autonomous`), lab (`ManualHold`) and OEM embedded hosts: 4-region `InstrumentCore` supervision (`SafetySupervisor` × `CampaignLifecycle` × `Authority` × `OperationalContext`), validated/atomic `ConfigService`, daemon-free `inproc://` `Muon::InstrumentSdk` (C++17 + C ABI), optional operational context/ring fusion (`muon_regimed`), deadband `ConditionsBridge` + `ExtrinsicsSynthesizer`, pure-consumer TSDB projection (`muon_telem_tap` + `Fluent Bit`), and dual-plane `muonctl`. |
| Core | Standalone hardware-free and backbone-free scientific SDK (`MuonCore`) & `muon-pipe` / `muon-legacy-convert` CLIs: `Preprocess` (`DecodedBoardFrame` + `ConditionsSlice` stages), `Conditions` v3 (`SqliteConditionsStore` + `ConditionDocument`), `Calibration`, `Recon`, open-set pre-inversion `Muon::Observables`, `Muon::Qc` data quality control, and multi-backend `Muon::Io`. |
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
- **Role-Partitioned Configuration Governance (`ConfigService`):** Configuration mutations flow through a validated, atomic, revisioned `ConfigService` enforcing preflight cross-file checks matching `muon station validate`, automatic backup + rollback, and idle-run / HV-safe interlocks. Surveying pose lives solely in `conditions.db` (`station.extrinsics`, [ADR-028](../adr/ADR-028_canonical_condition_representation_formats_genesis_and_legacy_converter.md)), never in `station_topology.toml`. Authority is partitioned by persona surface: zero server mutation in `muon-monitor`; domain presence & Modbus/serial bus commissioning (`station_topology.toml`, `device_map.toml`), storage/gateway settings, approved operating/pipeline/MVA/QC profile selection, and guarded staged-condition sign-off / `.cond.db.zst` upgrades in `muon-operator`; Pipeline DAG (`T1..T12`), QC rules, and `Conditions Studio` (`ConditionsInspector` / `ConditionsEditor` history swimlanes, semantic diffs, `patch.toml` overlays, and `Condition Set` promotion, [ADR-027](../adr/ADR-027_conditions_history_viewer_semantic_diff_and_offline_editor.md)) in `muon-workbench`; and a 1-page Lab Hardware & Conditions Epoch drawer in `muon-desktop`.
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
 detector ──USB/FX3──▶ daq ──raw stream──▶ preprocess ──board frames──▶ recon ──EDM objects──▶ observables
                        │                  (decode, CRC,               (event building,         (pre-inversion
                        │                   validation)                 hits, tracking, …)       physical quantities)
                        └──▶ raw persistence (immutable)                       └──▶ analysis
 replay ──same raw-stream contract──▶ preprocess …
```

`daq` lives in `daq/`; `preprocess`, `recon`, `observables`, `conditions`, `calibration`, and `qc` live in the hardware-free `core/` SDK (`MuonCore`), and shared binary codecs (`WireFx3`), `.proto` IDLs, and JSON Schemas live in `contracts/`. The device ↔ host wire protocol belongs to `contracts/wire/fx3` and the DAQ hardware reference (`daq/doc/`). Tomographic density inversion, 2D/3D imaging, and other prior-dependent application products are a separate layer downstream of `observables` (§5.2) and are outside `MuonCore`.

| Module | Responsibility |
|---|---|
| daq | Command acquisition hardware via typed `TriggerThresholdConfig` objects (`IBoardAdapter` encodes board-specific registers and echoes `active_threshold_sha256`); produce raw bytes, `/daq/clock_corr`, and 1-hour `.mcap` segments (100% conditions-blind). |
| preprocess | Decode raw frames into lossless validated `DecodedBoardFrame` records (framing, CRC, malformed or lost frames, feeding `Muon::Qc` / `muon-pipe`), followed by `CondSlotId`-resolved `ConditionsSlice` stages (pedestal subtraction, `CommonModeFilter`, Townsend `GasGainNormalizer`, `ZeroSuppressor`, and `planar.channel_map` view mapping). Raw bytes never reach event building. |
| recon | Build events and reconstruct detector/kinematic EDM representations (hits, clusters, planar/3D tracks, scattering/timing/charge features) from validated/calibrated records and `ConditionsSlice` (`Condition Set` × `ConditionsEvalMode`: `step_hold` parity or `bracketed_interp` interpolation). The published event frame is the canonical handoff; diagnostics and metrics are side outputs. |
| observables | Derive open-set, unambiguous pre-application physical and detector observables directly from upstream EDM columns and resolved `Conditions` / `ExposureEpochSummary` (`IAcceptanceModel` active-channel/efficiency × live-time acceptance) — e.g. exposure, rates, angular flux, relative transmission/opacity, and kinematic/detector distributions — without external-prior tomographic inversion. |
| analysis | Validate, calibrate and study outputs. |
| conditions | Resolve open-set geometry, mapping, calibration and continuous operating-state validity windows (`IOVs`) into immutable `CondSlotId`-indexed `ConditionsSlice` snapshots (§6, [ADR-026](../adr/ADR-026_unified_conditions_architecture_iov_and_precedence.md)..[ADR-029](../adr/ADR-029_calibration_lifecycle_management_certificates_and_cascade_governance.md)). |

Reconstruction is a declarative TOML-configured DAG over **`oneTBB v2021.11.0`** (`flow::graph` + `task_arena`, `Taskflow v3.11.0` `P2`, [ADR-001](../adr/ADR-001_reconstruction_runtime.md), [ADR-019](../adr/ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md)) with startup-fixed `ColumnSlot` `BatchFrame`s, bounded zero-malloc `FrameDepot`s, and arbitrary intermediate-node `NodeMetrics`/`NodeTap` observability. Algorithms consume EDM objects (`AIDASoft/podio` semantics) and immutable conditions via hardware-free `MuonCore` (`core/`) and link only `Muon::WireFx3` (`contracts/wire/`) — never `daq/` or `backbone/`. Offline and cloud exports support compact binary, dictionary-free CERN ROOT (`TTree`/`RNTuple`) and Arrow/Parquet ([ADR-002](../adr/ADR-002_muon_edm_serialization.md), [ADR-016](../adr/ADR-016_edge_buildroot_and_multi_backend_analytics.md)).

### 5.2 Processing stages

The chain falls into three stages by purpose. Stages group modules; they are not modules.

| Stage | Content | Modules | Role |
|---|---|---|---|
| Event reconstruction | raw data → decoded records → events, hits, clusters, tracks, and future reconstructed EDM features | daq, preprocess, recon | mandatory; common to every application |
| Physics observables | unambiguous directly-derived pre-application quantities (exposure, rates, angular flux, relative transmission/opacity, kinematic & detector distributions) | observables | mandatory; open-set (`Muon::Component`) and free of external-prior inversion |
| Application products | prior-dependent inversion & use-case products: tomographic imaging/density models, anomaly maps, risk indicators, reports | application layer, outside the scientific chain | value-added; fuses external priors (DEM, geology, BIM, surveys) |

Event reconstruction and physics products run online and offline on shared code.

### 5.3 Downstream needs

Checked before an upstream contract is frozen.

| Contract | Consumers | Known needs | Open |
|---|---|---|---|
| Raw stream (daq → preprocess) | preprocess, persistence, replay | byte-exact capture, run metadata, loss markers | chunking for several, possibly disconnected consumers |
| Board frames (preprocess → recon) | event builder | event key, source/chip/channel identity, timestamps, validation flags ([draft](../../../core/contracts/science/pipeline/README.md)) | late, duplicate and timeout policy |
| Event frames (recon → downstream) | hit building, monitoring, persistence | status and reason, source coverage, host timestamps | schema, per-consumer payload |
| Reconstructed EDM (`recon → observables, analysis`) | observables, analysis | open-set `BatchFrame` columns (tracks, clusters, hits, future 3D/scattering/timing features), fit quality, time | uncertainty model, selection flags |

### 5.4 Boundary test for a new module

Is it about bytes, records, events, tracks, studies or images? Does it produce or consume a
canonical contract? Can it run online, or only offline? If it spans more than one layer, the
boundary is too wide.

## 6. Conditions, time and provenance

- **Configuration vs. Scientific Conditions & Single-File SQLite v3 Store ([ADR-018](../adr/ADR-018_multi_domain_instrument_context_pose_and_threshold_model.md), [ADR-026](../adr/ADR-026_unified_conditions_architecture_iov_and_precedence.md)..[ADR-029](../adr/ADR-029_calibration_lifecycle_management_certificates_and_cascade_governance.md), [conditions glossary](conditions_glossary.md)):** Operational/algorithm configs (`station_topology.toml`, HV setpoints/limits, `DeploymentProfile`/`Recipe`, solver hyperparameters, and reconstruction algorithm knobs) stay in `StationConfigService` / `PipelineConfig`. Local SQLite persistence is partitioned by lifecycle: append-only single-file **`conditions.db`** (100% inline `json.zst` / `arrow.zst` payloads hashed strictly over RFC 8785 `[params]`, per-window `[calibration]` certificates in `cond_validity_windows.calibration_json`, Lamport-ordered disjoint-writer timelines `online` [station], `reconciled` -> `online` [offline 5-gate `promote`], and `staged`; identical single-file format shared by Candidate Overlays `trial.cond.db` and `.cond.db.zst` bundles), **`dqm.db`** (`14–30` day rolling metrics), and **`regime.db`** (`muon_regimed` operational context and TBM ring backfill state). All compute and solver commands open `conditions.db` strictly `SQLITE_OPEN_READONLY`.
- **Orthogonal `Condition Set` × `ConditionsEvalMode`, Three-Tier Precedence & Unified `ContinuousStreamGate`:** Online, `muon_stationd` is the sole writer (`PRAGMA synchronous=NORMAL` for `30 s` `ContinuousStreamGate` commits of `gas.operating_state`, `station.attitude`, `station.extrinsics`, and `station.context`; two-phase post-canary `FULL`/`wal_checkpoint` commits for `planar.pedestal`/`planar.trigger_threshold` and `Sync-2` upgrades with `CONTROLLED_QUIESCE_NOW` + `PROBATION` LKG auto-revert), while `muon_online_pipe` is locked to `(LIVE_ONLINE, step_hold)` (`< 0.1%` CPU, `<= 4 MiB` RSS on `OK3568-C`). Offline and replay jobs resolve per `condition_type` across `Tier P3 Ephemeral Override > Tier P2 Sparse Candidate Overlay > Tier P1 Base Store` (`[conditions.{sources, defaults, bindings}]` + Effective Resolution Receipt), choosing floating or `cond_set_cuts`-locked `Condition Sets` and per-type `step_hold` or `bracketed_interp`. Algorithms never query live telemetry or files.
- **Physical Coordinate Chain & Self-Contained `.mcap` Packaging ([ADR-026](../adr/ADR-026_unified_conditions_architecture_iov_and_precedence.md), [ADR-028](../adr/ADR-028_canonical_condition_representation_formats_genesis_and_legacy_converter.md)):** Built-in schemas (`station.*`, `gas.operating_state`, `planar.*` `chamber -> views[]`) and `.so` detector plugins (`tpc.*`, `scint.*`) compose once per `ConditionsSlice` along `detector_local -> local_level (+Z = -g) -> site_metric -> wgs84_enu`, with human disk checkout/authoring in `.cond.toml` and `ECSV 1.0` `.cond.ecsv` (and historical `legacy/config/` converted offline once via `muon-legacy-convert`). `muon_daqd` stays 100% conditions-blind (`segment_max_seconds = 3600` default, receiving typed `TriggerThresholdConfig` objects encoded by `IBoardAdapter`), while `muon_stationd` writes `<run_dir>/conditions.cond.db.zst` on segment seal/recovery and `muon-pipe mcap pack-standalone` embeds `.cond.db.zst` into sealed `.mcap` files; `IConditionsStore` + `:memory:` `sqlite3_deserialize()` plugs cleanly into a `Sync-3` Private-Cloud Fleet Service.
- **Time & Telemetry Forwarding:** The edge appliance clock is the common time reference (monotonic time with `cond_boot_sessions` cold-boot base offset and `cond_clock_anchors` retroactive UTC lock; disciplined via Linux `gpsd` + `chrony` `1PPS` → `synced_gnss` when GNSS is present). Device clocks map to it through `/daq/clock_corr` correlation records (~1 s budget, no PTP needed). Producers stay 100% blind to WAN TSDBs; optional `muon_telem_tap` + `Fluent Bit` (`P1`) forwards projected streams and OpenMetrics with bounded filesystem spooling while preserving `event_time_utc_ns`.
- **Four-Layer Provenance (`muon.provenance.v1`) & Imaging Exposure (`ExposureEpochSummary`):** Every derived scientific output (`.edm`, Arrow/Parquet, ROOT, JSONL, and dual-input 2D/3D imaging maps) embeds 4-layer `muon.provenance.v1` (`L0_acquisition` .. `L3_imaging`, recording instrument/firmware/software revisions, per-type `ConditionsReceipt` hashes/overrides, and RFC 8785-hashed algorithm configs, inspectable via `muon-pipe inspect`) plus epoch-segmented `exposure_epochs` (`IAcceptanceModel` active-channel masks, calibrated efficiencies, Townsend gain scale, pose, live-time, and deadtime).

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
| Physics-observables module (`Muon::Observables`) | Settled in `core/observables/`: open-set pre-inversion observables (`Muon::Component` registry consuming arbitrary upstream EDM columns + `Conditions`/`ExposureEpochSummary`); tomographic inversion/imaging stays strictly in downstream applications. |
| C++ standard | Component builds decide (C++17 toolchain today); no workspace-wide standard yet. |
