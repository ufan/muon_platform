# Omni-channel UI/UX, `muonctl`, `Muon::InstrumentSdk` and replay architecture

Status: proposed, partly promoted (2026-12-12 via `muon-promote`). Normative decisions and boundaries live in [ADR-022](../adr/ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md), [system requirements](../requirements/system_requirements.md), [system architecture](../architecture/system_architecture.md), [repository model](../architecture/repository_model.md), `ui/SPEC.md` and `instrument/SPEC.md`.

| Section | Current normative home | Status |
|---|---|---|
| §1 User personas & 5-surface separation | [system_requirements.md §3–§4](../requirements/system_requirements.md), [system_architecture.md §3](../architecture/system_architecture.md), [ADR-022 §2](../adr/ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md), `ui/SPEC.md` | Promoted |
| §2 Scientific instrument visual grammar & ISA-101 discipline | [ADR-022 §5](../adr/ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md), `ui/SPEC.md` (`@muon/design-system`, `ui/tokens/design_tokens.json`, `muon/ui/design_tokens.hh`) | Promoted |
| §3 Multi-window-native `muon-operator` (`/operator/`) | [ADR-022 §2](../adr/ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md), `ui/openspec/specs/operator/spec.md` | Promoted |
| §4 `Instrument HIL Simulator` (`muon-sim`) vs. `Workbench Replay` | [system_requirements.md §4](../requirements/system_requirements.md), [system_architecture.md §7](../architecture/system_architecture.md), [ADR-022 §3](../adr/ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md) | Promoted |
| §5 Pluggable `muon-workbench` (`/workbench/`) | [ADR-022 §2](../adr/ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md), `ui/openspec/specs/workbench-and-replay/spec.md` | Promoted |
| §6 Dual-topology `muon-desktop` & `Muon::InstrumentSdk` | [system_requirements.md §3–§4](../requirements/system_requirements.md), [system_architecture.md §3, §8](../architecture/system_architecture.md), [repository_model.md](../architecture/repository_model.md), [ADR-022 §2](../adr/ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md) | Promoted |
| §7 Role-partitioned configuration governance (`ConfigService`) | [system_requirements.md §5](../requirements/system_requirements.md), [system_architecture.md §3](../architecture/system_architecture.md), [ADR-022 §4](../adr/ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md) | Promoted |
| §8 Dual-plane, 2-mode `muonctl` CLI & TUI | [system_requirements.md §5](../requirements/system_requirements.md), [system_architecture.md §3](../architecture/system_architecture.md), [ADR-022 §2](../adr/ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md), `instrument/SPEC.md` | Promoted |
| §9 Three-tier third-party & digital-twin SDKs | [system_requirements.md §4](../requirements/system_requirements.md), [repository_model.md](../architecture/repository_model.md), [ADR-022 §6](../adr/ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md), `ui/openspec/specs/sdk-and-elements/spec.md` | Promoted |
| §10 Multi-role RBAC, signed profile provenance & external plugin sandboxing | Deferred post-MVP ([ADR-022 §7](../adr/ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md)) | Proposed |
| §11 Future native Qt6 + `Qt-Advanced-Docking-System` (`QtADS`) architectural seams | [ADR-022 §8](../adr/ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md), [repository_model.md](../architecture/repository_model.md), `contracts/system/ui/workspace_layout.schema.json`, `instrument/SPEC.md`, `ui/SPEC.md` (seams landed; native Qt6 widgets deferred) | Promoted |

## 1. User personas and 5-surface separation rationale

A single monolithic web page cannot safely serve passive external customers, field commissioning engineers, underground serial/SSH technicians, core algorithm developers, and tabletop university labs at once. Mixing public delivery views with HV/DAQ actuators creates operational hazards; embedding offline archive replay inside field station consoles creates mode ambiguity between live acquisition and virtual-clock playback.

The UI/CLI layer is therefore partitioned into five persona-aligned surfaces sharing one underlying `Muon::Backbone` / `Muon::Gateway` contract family:

| Surface | Target personas | Scope & hard boundary |
|---|---|---|
| **`muon-monitor`** (`/monitor/`) | External customers, civil/mining stakeholders, site wallboards, SCADA portals | **Strict zero-control read-only delivery view.** Universal muography transmission $R = \Phi_{\text{obs}} / \Phi_{\text{ref}}$, summary station health, `<muon-twin-slot>` W3C Custom Element extension slot, and `?embed=1` chromeless SCADA mode. Zero mutating RPCs and zero configuration writes. |
| **`muon-operator`** (`/operator/`) | Instrument operators, field deployment/maintenance engineers, internal backend support | **Unified, multi-window-native station operations console.** Hosts 5 views (`Overview & Telemetry Cockpit`, `DAQ & Storage`, `Slow Control & Subsystems`, `Online Health & QC`, `Station Settings & Commissioning`) addressable on separate display terminals. **Does NOT host Replay.** |
| **`muon-workbench`** (`/workbench/`) | Core algorithm developers, data analysts, detector & physics experts | **Pluggable multi-pane R&D and analysis IDE.** Hosts **Archive/DB/Portal/File Replay**, `XYFlow + ELKjs` DAG Pipeline Studio, Live & Replayed `NodeTap`, Conditions/Geometry/Calibration IOV Studio, Cross-Station & A/B (`MuonCore` v3 vs. legacy MongoDB) Differential Parity, and ES-module/Custom-Element analysis pane plugins. |
| **`muonctl`** (CLI + 2-Mode TUI) | Field/tunnel engineers over SSH or UART serial, automated test & ops scripts, power users alongside GUIs | **Dual-plane Swiss-Army knife native toolset.** Runs independently or **in parallel** alongside any active GUI: (a) Service Plane over ZMQ Backbone and (b) Hardware Introspection & Fine-Tuning Plane (`muonctl hw`). `muonctl tui` renders in Rich Terminal Mode (UTF-8/Braille/TrueColor) or Serial-ASCII Fallback Mode (`--ascii`). |
| **`muon-desktop`** (`/lab/` + native shell) | Academic researchers, detector R&D testbenches, strategic OEM integration partners | **Turnkey lab instrument supporting dual hardware topologies.** Case 1 connects to an integrated `OK3568-C` SBC serving `/lab/`; Case 2 runs daemon-free on a direct-host PC (detector + FX3 USB3 + optional USB-RS485) by linking **`Muon::InstrumentSdk`** (`inproc://`). |

## 2. Scientific instrument visual grammar and ISA-101 discipline

- **Tiled `0px`-gap instrument chrome:** Literal `0px` viewport margin, `0px` inter-pane gap, and `0px` panel border-radius (`0–2px` max on micro-controls). Panes tile edge-to-edge across `1px solid` hairline borders via CSS `color-scheme: light dark` and `light-dark()`:
  - *Oscilloscope Dark* (default on `/monitor/`, `/operator/`, `/workbench/`): canvas `#090d14`, panel `#0e141f`, hairline `#222f42`.
  - *Daylight Lab Light* (default on `/lab/` and `muon-desktop`): canvas `#eef2f7`, panel `#ffffff`, hairline `#cbd5e1`.
  - At least `80%` of viewport area is dedicated to scientific canvases with `font-variant-numeric: tabular-nums` monospace OSD corner readouts.
- **ISA-101 zero-green nominal discipline:** Green pills, badges, and LEDs are prohibited for nominal operation. `NOMINAL`, `ON`, `SCIENCE_READY`, and `PARITY NOMINAL` render in calm monochrome slate typography paired with neutral horizontal ISA-101 operating-envelope bullet bars. **Amber (`#f59e0b`)** is reserved strictly for warnings, drift, pipeline bottlenecks, and replay/simulated clock banners; **Crimson (`#ef4444`)** strictly for trips, faults, and `ABORT`; **Cyan (`#38bdf8` / `#0284c7`)** and **Viridis / Okabe-Ito** strictly for active physics traces and tomography maps.
- **Readback-synced inline drawers & `Cancel`-autofocused `SafetyDialog`:** Multi-field write-only forms are prohibited. Every hardware-mutating or config-applying action opens a native `<dialog>` `SafetyDialog` showing explicit `Current -> Target (Δ)` diffs and a collapsible RPC/JSON payload preview with **`Cancel` strictly autofocused**. Controllable surfaces pin `SAFE STANDBY` and `ABORT` in the 32px global topbar.

## 3. Multi-window-native `muon-operator` (`/operator/`)

Earlier prototypes split operations across four disconnected pages (`/daq`, `/slowctrl`, `/replay`, `/qc`), forcing operators to lose context or open uncoordinated tabs while mixing offline scenario replay into field station UIs.

`muon-operator` consolidates station operation into a single unified, multi-window-native application (`/operator/`) with five views:

1. **`Overview & Telemetry Cockpit` (`?view=overview`)**: Station readiness (`SafetySupervisor` × `CampaignLifecycle` × `OperationalContext`), active alarms/interlocks, live DAQ throughput, key slow-control bullet bars, and quick-look online transmission/rate strips.
2. **`DAQ & Storage` (`?view=daq`)**: Run control (`CONFIGURE`, `START`, `STOP`), `threshold_epoch_id` readout, `SlabStore` pressure, segmented `.mcap` ring retention, and disk endurance telemetry.
3. **`Slow Control & Subsystems` (`?view=slowctrl`)**: Equipped domain panels (`HV` ramp/nanoamp readback, `Gas` flow/`auto_cycle`/pressure, `LV` rails with host-comms protection, `Environment` internal/external, `Vibration` internal/external, `Pose` inclinometer/GNSS, and `Regime` TBM operational context), hiding or dimming unequipped domains per `capabilities`.
4. **`Online Health & QC` (`?view=qc`)**: Live `Muon::Qc` 9-component `UsabilityStatus` scorecard, board/chip occupancy & CRC health, and operator IOV sign-off / staged alignment approval.
5. **`Station Settings & Commissioning` (`?view=settings`)**: Role-partitioned `ConfigService` portal (§7) for site extrinsics, domain presence, Modbus/serial bus commissioning, storage/gateway parameters, and selecting approved operational profiles.

Each view can be detached via `[↗]` or opened directly on dedicated multi-head control-room monitors via `/operator/?view=<view>&standalone=1`. All windows in the same browser share one `SharedWorker` SSE/WebSocket transport and synchronize station target, theme, alarm acknowledgements, and lease state over `BroadcastChannel`.

## 4. Hard separation: `Instrument HIL Simulator` (`muon-sim`) vs. true `Workbench Replay`

Conflating target-board daemon simulation with scientific data replay created architectural friction: analysts do not want an `OK3568-C` board or simulated Modbus slaves in the loop when studying historical runs, while field operators must never accidentally switch an active station into virtual-clock replay.

The architecture enforces a hard separation between the two concerns:

| Capability | Purpose & users | Runtime & data sources | Where it runs |
|---|---|---|---|
| **`Instrument HIL Simulator` (`muon-sim`)** | Engineering test suite & CI verification of target-board daemons (`muon_stationd`, `muon_daqd`, `muon_online_pipe`, `HFSM2` interlocks) | `muon_plant_replayd` + raw frame feeder (`instrument/tools/replay_feeder/`) emulating live FX3 slabs and Gen-1 Modbus-TCP slaves | Engineering HIL bench (`jw-srv-dev` feeding hardware-less `ok3568-device-1`) and automated integration tests |
| **True `Workbench Replay` (`WorkbenchReplayService` / `muon_workbench_replayd`)** | Released analyst & algorithm-developer capability driving `muon-workbench` (`/workbench/`) | Native `MuonCore` DAG execution (zero `OK3568-C` board, zero Modbus emulation), reading read-only from: (1) **Fleet Backup Raw Archive** (`/data/muon/shentie/device_N/run/K`), (2) **Historical Databases** (MySQL telemetry synthesized into `online_causal` / `offline_bracketed` Conditions IOVs + MongoDB legacy tracks), (3) **Data Portal / Run Catalog**, and (4) **Local files** (`.mcap`, `.dat`, `.root`, `.parquet`) | Analyst workstations and compute servers (**never** on field stations) |

## 5. Pluggable `muon-workbench` (`/workbench/`)

`muon-workbench` is an extensible multi-window R&D IDE built on `WorkbenchPluginRegistry` + `dockview-core` (`gap: 0`) + `popout.html`:

- **Unified Data-Source Binding:** Any workspace or detached pane group binds cleanly to a `Live Station` (via `MultiStationRegistry`), an `Archive / DB / Portal Replay` session (`WorkbenchReplayService`), or a `Local .mcap/.dat/.root/.parquet File`.
- **Interactive DAG Pipeline Studio (`@xyflow/react` + lazy `elkjs`):** Author, dry-run validate (`PipelineService.ValidateTopology`), replay-backtest across `T1..T9`/`T10` topologies, idle-guarded hot-reload (`ReloadTopology`), and publish approved pipeline profiles.
- **Live & Replayed `NodeTap` Inspector:** Inspect ADAS1128 128-strip pedestal-subtracted ADC profiles, cluster centroids, and orthogonal 6-plane `X-Z / Y-Z` single-event track projections identically on live stations or replayed archive runs.
- **Conditions, Geometry & Calibration IOV Studio:** Inspect and author detector geometry, channel/link mapping, pedestal/threshold calibrations, and 4-DOF/6-DOF `detector_alignment` IOVs in `conditions.db`.
- **Cross-Station & A/B Differential Parity:** Compare Station-A vs. Station-B (`x86_64` vs. `OK3568-C`) or run side-by-side A/B replay overlaying `MuonCore` v3 reconstructed tracks against legacy MongoDB tracks with $(A - B)/\sigma$ pull residual sub-pads.
- **Dynamic Pane Plugins:** Third-party and study-specific ES-module / W3C Custom-Element analysis panes register dynamically into `WorkbenchPluginRegistry` without modifying core workbench code.

## 6. Dual-topology `muon-desktop` and `Muon::InstrumentSdk`

Academic labs and detector R&D benches deploy tabletop Micromegas telescopes in two distinct hardware topologies, while strategic OEM partners integrate Muon detectors directly into their own host software:

1. **Case 1 — Integrated-SBC Desktop Appliance (e.g., `OK3568-C` inside the instrument enclosure):**
   - The internal `OK3568-C` SBC runs the standard station daemon stack (`muon_daqd`, `muon_stationd`, `muon_online_pipe`, `muon_gatewayd`) over Ethernet/Wi-Fi.
   - Any browser can open `/lab/` directly from the appliance, or the researcher can launch `muon-desktop --connect <url>` on a lab PC as a dedicated native window (`WebKit2GTK` or `--browser` fallback).
2. **Case 2 — Direct-Host Loose Testbench (Zero SBC):**
   - Detector planes, FX3 USB 3.0 readout board, and optional USB-RS485 slow-control adapters plug directly into the user's Linux workstation or laptop.
   - Instead of spawning fragile background daemon trees, `muon-desktop` links **`Muon::InstrumentSdk`** (`libmuon_instrument_sdk`, C++17 class API + stable C ABI header in `instrument/`), running DAQ acquisition, optional slow-control domains, `ConditionsBridge`, `OnlinePipeApp`, and an embedded local gateway completely in-process over ZeroMQ `inproc://` channels.
   - Includes a window-close safety guard that intercepts desktop close events whenever a run is active or HV is energized, prompting controlled ramp-down/stop before exit.
   - **`Muon::InstrumentSdk` as a Dual-Purpose Product Asset:** Beyond powering Case 2 `muon-desktop` and internal developer bench utilities, `libmuon_instrument_sdk` (C++17 + C ABI, including the transport-agnostic `muon::sdk::IClientSession` binary Protobuf push & GUI event-loop wakeup seam in §11) is released as an official Host Instrument Runtime SDK for **strategic OEM hardware-integration partners** and future native C++/Qt6 GUIs embedding Muon detectors without adopting the web UI.

Both topologies share the `/lab/` workspace: *Daylight Lab Light* default theme, a 1-page **Lab Hardware & Chamber Z-Spacing Setup** drawer, interactive run/calibration workflows, and 6-format publication-ready data/figure exports (`.mcap`, `.root`, `.parquet`, `.csv`, `.svg`, `.png`).

## 7. Role-partitioned configuration and settings governance (`ConfigService`)

Direct manual editing of `/etc/muon/*.toml` over SSH is error-prone during field commissioning, yet exposing raw DAG or geometry editors to field operators risks breaking scientific provenance. Configuration mutation is governed by a validated, atomic, revisioned **`ConfigService`** enforcing:

- **Preflight cross-file validation** identical to `muon station validate` (`station_topology.toml`, `device_map.toml`, `gateway.toml`, pipeline TOML, and conditions references) before any byte is written;
- **Atomic write, revisioned backup, and one-click rollback** on disk;
- **Safety interlocks** rejecting structural topology, bus-map, or pipeline changes while acquisition is running or HV is outside safe standby.

Mutation authority is strictly partitioned by surface:

| Surface | Allowed `ConfigService` authority |
|---|---|
| `muon-monitor` | **Zero** server-side settings mutation (local browser `localStorage` display preferences only). |
| `muon-operator` | Site metadata & `StationExtrinsics`, Domain Presence (`disabled \| optional \| required`) & Modbus/Serial Bus Commissioning (`station_topology.toml` & `device_map.toml`), Storage retention & `gateway.toml` network settings, and selecting **Approved** Operating / Pipeline / MVA Working-Point / QC profiles. |
| `muon-workbench` | Authoring, replay-backtesting, and publishing Approved Pipeline DAGs (`T1..T9`/`T10`), `Muon::Qc` rules, Detector Geometry & Channel/Link Mapping, and `conditions.db` Calibration/Alignment IOVs (`[Publish Approved Profile]`). |
| `muon-desktop` | 1-page Lab Hardware & Chamber Z-Spacing Setup drawer (FX3 USB selection, optional USB-RS485 device map, plane count/variant, Z-heights, and active lab pipeline preset). |

## 8. Dual-plane, 2-mode `muonctl` (Swiss-Army knife CLI + TUI)

`muonctl` (in `instrument/`) operates completely independently of `Muon::Gateway` or **in parallel** alongside any active Web/Desktop GUI (sharing Backbone `XPUB/XSUB` LVC state and lease-aware RPCs without conflict). It spans two operational planes:

1. **Service Plane (ZMQ Backbone Client):**
   - Subcommands: `status`, `watch`, `daq`, `hv`, `lv`, `gas`, `env`, `pose`, `pipeline`, `tap`, `qc`, `config`, `rpc`.
   - Auto-discovers endpoints from `--topology <station_topology.toml>` (`MUON_STATION_TOPOLOGY` -> `./station_topology.toml` -> `/etc/muon/station_topology.toml`) with `ipc://%t` runtime expansion, outputting concise human tables or stable `--json` / NDJSON records.
2. **Hardware Introspection & Fine-Tuning Plane (`muonctl hw`):**
   - `muonctl hw usb`: Ground-truth Linux `sysfs` USB3/FX3 inspection (bus/port topology, negotiated `5000M` SuperSpeed vs. `480M` High-Speed fallback, U1/U2 power-management state, kernel driver binding, URB/endpoint status).
   - `muonctl hw modbus`: Bus-safe Modbus slave diagnostics and register fine-tuning routed through `muon_mbusd` when active (preventing half-duplex RS-485 collisions) or direct maintenance-RTU probing when domain daemons are stopped.
   - `muonctl hw ipc`: Backbone `ipc://` socket existence, permissions, peer PIDs, and LVC heartbeat freshness.
   - `muonctl hw sqlite`: `conditions.db`, `dqm.db`, `regime.db`, and `telemetry_spool.sqlite` WAL size, checkpoint health, and read-only integrity check.
   - `muonctl hw clock`: System monotonic/UTC discipline, `chrony` stratum/offset, and `gpsd` 1PPS lock status (`synced_gnss`).

`muonctl tui` (`FTXUI`) supports **two rendering modes**:
- **Rich Terminal Mode (default over SSH, Ethernet, and modern UTF-8 PTYs):** UTF-8 single/double box-drawing borders, high-density Unicode Braille (`2×4` sub-cell) sparklines and strip histograms, and 256-color / TrueColor ISA-101 zero-green palette.
- **Serial-ASCII Fallback Mode (`--ascii`):** Auto-enabled strictly when stdout attaches to a hardware UART console (`ttyS*`, `ttyAMA*`, `ttyFIQ*`), when `TERM` is `vt100`, `vt102`, `vt220`, or `dumb`, or under `LANG=C` / non-UTF-8 locales. Emits pure 7-bit ASCII (`0` bytes `>= 0x80`: `+ - |` borders, `# = .` bars) with standard 16-color ANSI escapes suitable for `115200 8N1` serial debug ports.

## 9. Three-tier third-party and digital-twin integration

External integrators consume the platform at the level matching their stack (complemented on C/C++ hardware hosts by `Muon::InstrumentSdk`, §6):

- **Tier 1 — Self-Describing HTTP/SSE/WS Contracts (`gateway/`):** Dynamic `DescriptorPool`-reflected `GET /api/v1/openapi.json` (`OpenAPI 3.1.0`) and `GET /api/v1/asyncapi.json` (`AsyncAPI 3.0.0`), plus `/api/v1/{capabilities,history,reference-sky-map,state,stream,rpc/*}`.
- **Tier 2 — Framework-Free TypeScript SDK (`@muon/client`):** Zero Preact/React runtime dependencies; exports `GatewayClient`, `MultiStationRegistry`, `SharedWorker`/`BroadcastChannel` stream multiplexer, `CapabilityResolver`, `ConfigService` & `WorkbenchReplayService` clients, and the empirical/analytical $R(\theta_x, \theta_y)$ transmission engine.
- **Tier 3 — W3C Custom Elements (`@muon/elements`) & SCADA Embeds:** Drop-in `<muon-transmission-map>`, `<muon-sky-map>`, `<muon-physics-histograms>`, `<muon-timeseries>`, `<muon-qc-scorecard>`, and `<muon-twin-slot>` (mounting `ADR-007` external ES-module digital-twin plugins declared in `capabilities.twin_plugins`), alongside `?embed=1&panel=...` chromeless single-panel iframe embeds.

## 10. Open / proposed post-MVP extensions

- **Multi-role authenticated RBAC (`observe` / `operate` / `commission` / `author`):** Cryptographic enforcement of the §7 role partition at `Muon::Gateway` (bearer tokens / OIDC + short-lived WebSocket tickets) when stations traverse untrusted enterprise networks.
- **Signed approved-profile bundles:** Cryptographic signature check when `muon-workbench` publishes an Approved Pipeline / MVA / QC profile consumed by fleet stations.
- **Sandboxed third-party workbench plugin isolation:** Optional iframe / Worker capability boundary for untrusted external `WorkbenchPluginRegistry` modules.

## 11. Future native Qt6 + `Qt-Advanced-Docking-System` (`QtADS`) architectural seams

While `P1` Web (`Preact + Signals + Dockview`) + `WebKit2GTK` (`muon-desktop`) ships the active MVP without a `>150 MiB` mandatory Chromium runtime, workstations and academic labs may later adopt a native C++ **Qt6 + `Qt-Advanced-Docking-System` (`QtADS`)** desktop shell (pure Qt6 scientific widgets or hybrid `QWebEngineView` panes). Three zero-Qt-dependency seams are established across `instrument/`, `contracts/`, and `ui/` so native Qt6 clients plug in cleanly without refactoring backend contracts:

1. **Transport-Agnostic Native C++ Client Session & Event-Loop Wakeup Seam (`Muon::InstrumentSdk` `IClientSession`):**
   - Native C++ GUIs (such as Qt6 `ads::CDockWidget` presenters) must **never** spin-poll JSON strings on a `QTimer`.
   - `Muon::InstrumentSdk` (`muon/sdk/client_session.hh` + C ABI `muon_sdk_set_wakeup_hook`, `muon_sdk_subscribe_push`, `muon_sdk_drain_callbacks` in `muon/sdk/instrument_sdk.h`) exposes `muon::sdk::IClientSession`, unifying Case 2 in-process `InstrumentRuntime::CreateClientSession()` (`inproc://`) and Case 1 / Multi-Station / `WorkbenchReplayService` `CreateBackboneClientSession()` (`ipc://` / `tcp://` ZMQ Backbone, plus a future HTTP/WS `Gateway` adapter).
   - Delivers **zero-JSON binary Protobuf push subscriptions** (`(topic, proto_type, proto_bytes)`) and an edge-triggered **GUI-thread wakeup/drain hook** (`SetWakeupNotifier` + `DrainPendingCallbacks()`) mapping 1:1 onto Qt's `QMetaObject::invokeMethod(..., Qt::QueuedConnection)` or `QSocketNotifier` on the main `QApplication` thread.
   - Enforces compile-time Qt `moc` macro cleanliness (`#define signals public`, `#define slots`, `#define emit` verified in CTest `sdk_qt_compat_test`) across all public C++/C SDK headers with zero Qt library linked into `instrument/`.
2. **Toolkit-Neutral Workspace, Pane & Perspective Contract (`contracts/system/ui/workspace_layout.schema.json`):**
   - Decouples logical multi-window workspaces (`surface`, `perspective_id`, `theme_polarity`, canonical `pane_type` IDs, per-pane `data_source_binding` across `live_station | workbench_replay | local_file`, `area_hint` split areas, and `floating_geometry` OS display placement) from toolkit-specific docking trees (`native_backend_state.dockview` for Web `dockview-core` `toJSON()` ↔ `native_backend_state.qt_ads_xml_b64` for `QtADS` `ads::CDockManager::saveState()`).
3. **Shared C++17 `constexpr` Design Tokens & Docking Host Seam in `ui/`:**
   - `ui/tokens/design_tokens.json` and `moc`-clean header-only `ui/include/muon/ui/{design_tokens.hh,workspace_descriptor.hh,dock_host_seam.hh}` (verified in CTest `ui_qt_seam_compat_test`) export the *Oscilloscope Dark* & *Daylight Lab Light* ISA-101 palettes (`0px`-gap, `1px`-hairline metrics, zero-green nominal discipline, Viridis/Cividis LUTs) for generating `QPalette` + `ads::CDockManager` QSS stylesheets, alongside `muon::ui::IDockWorkspaceHost` mapping 1:1 onto `ads::CDockManager`, `ads::CDockWidget`, `ads::CFloatingDockContainer`, and named perspectives.
   - `ui/CMakeLists.txt` reserves `option(MUON_UI_BUILD_QT ... OFF)` (`ui/qt/`) and `MUON_UI_DESKTOP_BACKEND` (`webview` | `qt`), keeping `OK3568-C` builds Qt-free while supporting future pure-Qt6 scientific widgets (`QCustomPlot` / `Qwt` / `QRhiWidget`) or incremental pane-by-pane hybrid migration (`QWebEngineView` + native `ads::CDockWidget`s).
