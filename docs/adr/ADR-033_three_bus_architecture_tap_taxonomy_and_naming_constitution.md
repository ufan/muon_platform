# ADR-033 Three-Bus Backbone Architecture (`ControlBus` / `StateBus` / `DataBus`), Observability `Tap` Taxonomy & Full-Stack Naming Constitution

Status: Accepted (2026-12-28; confirmed by owner for `architecture-naming-and-repl`)
Amends / Refines: [ADR-018](ADR-018_multi_domain_instrument_context_pose_and_threshold_model.md) (renames `muon_telem_tap` TSDB consumer to `TelemHistorian` / `muon-telemd`), [ADR-019](ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md) (§2–§3: formalizes the symmetric Three-Bus `Muon::Backbone` plane names, separates `DataBus` from `SlabPool`, and standardizes `kebab-case` daemon names), [ADR-022](ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md) & [ADR-023](ADR-023_instrument_control_model_and_recipes.md) (consolidates `muon_daqctl` and `muon_gwctl` into unified `muonctl`)
Related: [ADR-032](ADR-032_modular_bench_slices_multimodal_hmi_and_x86_python_boundary.md), [naming conventions](../architecture/naming_conventions.md)

## Decision

1. **Symmetric Three-Bus `Muon::Backbone` Plane vs. Mechanism Separation (`namespace muon::backbone`):**
   - Separate communication **architectural planes** from their **underlying transport and buffer-pool mechanisms**, retiring `namespace muon::bb` and asymmetric `rpc.hh` / `slab_store.hh` naming with zero legacy type aliases:
     1. **`ControlBus` (`control_bus.hh`):** `ControlServer`, `ControlClient`, `ControlNodeHost`, `ControlContext`, `ControlStatus`, `ControlCallOptions`, `ControlServerOptions`, `ControlClientOptions`, `RawControlResponse`, `TypedControlResult<T>` — backed by ZeroMQ `ROUTER/DEALER` + `muon.v1.RpcEnvelope` / `RpcReply` wire messages.
     2. **`StateBus` (`state_bus.hh`):** `StatePublisher`, `StateSubscriber`, `StatePublisherOptions`, `StateSubscriberOptions` — backed by ZeroMQ `XPUB/XSUB` (`XPUB_VERBOSE=1`) + bounded Last-Value Cache (`LVC`) and `0x01`/`0x00` subscription hooks.
     3. **`DataBus` (`data_bus.hh` + `slab_pool.hh`):** `DataPublisher`, `DataSubscriber`, `DataPublisherOptions`, `DataSubscriberOptions`, `DataTransportPattern` (`PubSub` | `PushPull`), `DataHeader`, `DataChunkView` — backed by **`SlabPool`** + intrusively refcounted **`SlabHandle`** (preallocated lock-free fixed-slot memory arena supporting zero-copy `inproc://` retention and `zmq_msg_init_data` cross-process `ipc://` streaming).
   - **Unified Endpoint Flags, Env Vars, Config Keys & UDS Filenames:**
     - Local UDS sockets inside `$MUON_IPC_DIR` / `@RUNTIME_DIR@` MUST follow **`muon-<service>.{control,state,data}.ipc`** (`muon-daq.{control,state,data}.ipc`, `muon-pipe.{control,state}.ipc`, `muon-station.{control,state}.ipc`, `muon-telem.control.ipc`, `muon-regime.{control,state}.ipc`, `muon-<domain>.{control,state}.ipc`), retiring `*.sock` and `muon_daq_raw.ipc`.
     - Daemon bind flags use `--control-endpoint`, `--state-endpoint`, `--data-endpoint` (peer flags `--<peer>-control`, `--<peer>-state`, `--<peer>-data`; env vars `MUON_<SERVICE>_{CONTROL,STATE,DATA}`); `gateway.toml` `[backbone]` uses `control_endpoints` and `state_endpoints`.

2. **Four-Tier Observability Taxonomy & `TelemHistorian` (`muon-telemd`) Rename:**
   - Eliminate overloaded uses of `"tap"` by partitioning runtime data flows strictly into four disjoint concepts:
     - **`DataBus` Stream:** High-throughput primary raw/batch payload transport (`DataPublisher` -> `DataSubscriber`; shedding counters named `data_shed_chunks`).
     - **`State` (`state/<domain>/<resource>`):** LVC-cached steady-state status, health, capabilities, overview, and metrics snapshots on `StateBus` (`state/instrument/{status,capabilities,overview}`, `state/daq/status`, `state/daq_replay/status`, `state/pipeline/{metrics,recordings,tracks}`, `state/regime/status`, `state/domain/<type>[/<inst>]/status`, `state/hil_sim/status`, `state/workbench_replay/session`), with zero duplicate double-publishing.
     - **`Event` (`event/<domain>/<resource>`):** Non-LVC discrete transition and audit streams on `StateBus` (`event/instrument/journal`, `event/instrument/lifecycle`, `event/regime/transitions`).
     - **`Tap` (`tap/<domain>/<point>`):** Reserved **exclusively** for demand-gated (`0` idle cost when unsubscribed), rate/bandwidth-limited (`max_hz` / `max_bps`), non-blocking diagnostic sample probes (`tap/daq/raw_diag`, `tap/pipeline/<stage_id>`, bridged via `WS /ws/v1/tap/...` and `GET /api/v1/taps`).
     - **`TelemHistorian` (`muon-telemd`):** Persistent 7×24 SQLite downsampled time-series archiver serving `muon.v1.TelemetryHistoryService` (`instrument/telem_historian/`, CMake `Muon::TelemHistorian`, class `muon::telem_historian::TelemHistorian`, backend tag `"telem_historian_sqlite"`), retiring `muon_telem_tap` / `Muon::TelemTap`.

3. **Four-Family `kebab-case` Executable Hierarchy & Unified `muonctl`:**
   - All executables conform to four orthogonal families (zero underscore binary names, zero legacy symlinks):
     1. **Workspace Development Tool (host-only, never installed to target):** `muon`
     2. **Single Runtime Control & HMI CLI:** `muonctl` (`station`, `daq`, `pipe`, `hv`..`pose`, `regime`, `conditions`, `gateway`, `tap`, `actions`, `shell`, `tui`) — absorbing and retiring standalone `muon_daqctl` (via `libusb`-free `Muon::DaqHmi` exported by `daq/`) and `muon_gwctl` (via header-only `Asio` HTTP/SSE/WS client with zero `libhv`/`gateway` dependency, preserving `ADR-015`/`ADR-019` DAG purity).
     3. **Foreground Batch & Desktop Applications (no `d` suffix):** `muon-pipe`, `muon-legacy-convert`, `muon-desktop`
     4. **Long-Running Background Daemons (mandatory `d` suffix, 1:1 with `muon-<role>d.service`):**
        - Production: `muon-daqd`, `muon-piped`, `muon-stationd`, `muon-domaind`, `muon-mbusd`, `muon-regimed`, `muon-telemd`, `muon-gatewayd`
        - Simulation & Replay: `muon-daq-replayd`, `muon-hil-simd`, `muon-workbench-replayd`

4. **Full-Word C++ Namespace Constitution & Mechanized `muon doctor` Ratchet (`INV-ARCH-09`):**
   - C++ namespaces use full lower-case `snake_case` module names (`muon::backbone`, `muon::gateway`, `muon::calibration`, `muon::monitoring`, `muon::daq`, `muon::daq::hmi`, `muon::instrument`, `muon::instrument::cli`, `muon::instrument_core`, `muon::online_pipe`, `muon::telem_historian`, `muon::config_service`, `muon::workbench_replay`, `muon::sdk`, `muon::ui`, `muon::desktop`), deleting abbreviated/split namespaces (`muon::bb`, `muon::gw`, `muon::calib`, `muon::mon`, `muon::ctl`, `muon::telem_tap`, `muon::online`) without legacy aliases.
   - `muon doctor` enforces `INV-ARCH-09` on every verification run to block non-conforming binary names, `systemd` mismatches, `bench_direct_domain_rpc = true` in production templates, retired namespaces/bus symbols, and embedded Python SDK leakage.

## Why

- Aligns code, wire configuration, CLI ergonomics, and `systemd` operations under one self-consistent mental model before any downstream `1.0` ABI freeze, eliminating duplicate topic broadcasts, three competing `*ctl` binaries, and prose-only naming rules.
