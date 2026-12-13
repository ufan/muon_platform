# ADR-023 Unified Instrument Control Model, Four-Region `HFSM2` Core, Data-Driven Recipes, Configurability Tiers & Proxy Domain Control

Status: Proposed (2026-12-13; pending owner confirmation at M1 gate for `instrument-control-iteration-1`)
Partially supersedes: [ADR-017](ADR-017_calibration_dqm_conditions_and_instrument_coordination.md) (§1 4th bullet: coordinator-less desktop lab entry point), [ADR-018](ADR-018_multi_domain_instrument_context_pose_and_threshold_model.md) (§1 1st & 2nd bullets: 3-region FSM, lifecycle state `ManualHold`, TBM-specific pause states, standalone `muon_instrumentd`), [ADR-022](ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md) (§2 & §6: direct mutating domain calls from web/desktop clients)
Amends: [ADR-019](ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md) (§3: optional `Muon::InstrumentSdk::Fx3` component carrying `libusb`)
Related: [ADR-024](ADR-024_client_state_architecture_mvi.md), [ADR-025](ADR-025_control_authority_and_access_governance.md), [control glossary](../architecture/control_glossary.md), [platform/iterations/2026-12-instrument-control-iteration-1/proposal.md](../../iterations/2026-12-instrument-control-iteration-1/proposal.md)

## Decision

1. **Eight Orthogonal Axes & Four-Region `HFSM2` Core (`Muon::InstrumentCore`):**
   - Separate instrument orchestration strictly across eight orthogonal axes: **Build Variant (T0)**, **Product Profile (T1)**, **Deployment Profile (T2)**, **Control Authority (Region 1)**, **Activity Lifecycle (Region 2)**, **Safety Supervisor (Region 3)**, **Operational Context (Region 4)**, and **Domain Capability** (`Station → Domain instance → Driver`).
   - Extract `instrument/instrument_core/` into a pure C++17 library **`Muon::InstrumentCore`** (zero HTTP, zero `libusb`, Backbone accessed only through injected ports) compiled identically into both **`muon_stationd --role=coordinator`** (retiring standalone `muon_instrumentd` at M3.12) and **`muon::sdk::InstrumentRuntime`** (retiring the fake coordinator FSM in `sdk/`). Every deployment hosts `InstrumentCore` (a minimal **`daq_only`** profile covers simple single-board benches).
   - `HFSM2 v2.12.1` executes four orthogonal regions inside `InstrumentCore` (enforcing `ContextT<...>`, `static_assert` `ChangeTo<S>()`, `TRANSITION_HISTORY` ON / `STRUCTURE_REPORT` OFF, and `CLOCK_MONOTONIC` only):
     - **Authority:** `Autonomous` · `Operator(principal)` · `Maintenance(principal, scope, ttl)` · `External(principal)` · `BreakGlass` (observed only; managed via `RequestAuthority` / `ReleaseAuthority`, TTL expiry, heartbeat loss, auto-revert). **`ManualHold` is retired as a lifecycle state.**
     - **Lifecycle:** `Idle` · `Preparing` · `Calibrating` · `Verifying` · `RollingBack` · `Acquiring` · `Paused{reasons}` · `Fault(cause)` (product-neutral across P1 field, P2 lab, P3 QC/OEM). Fault causes latch; `SafetyAck` clears safety latches only and `FaultReset` clears a lifecycle fault once its cause clears; `Start`/`Stop` in `Fault` return explicit guard errors.
     - **Safety:** `Normal` · `Degraded` · `Bypassed(scope, ttl)` · `Interlocked` · `SafeShutdown` (24/7 hazard evaluators, lease-exempt downward preemption, `SafetyAck`, `SetBypass`).
     - **Context:** `NoiseLevel` (`quiet` / `elevated_coherent` / `extreme`) × `MotionState` (`stationary` / `moving`) + extensible facts with **strictly one authoritative writer per fact** (`muon_regimed` or `DqmIntrinsicFallback`).
   - Fix `InstrumentCoordinator::Shutdown()` ownership: stop DAQ on coordinator shutdown **only** if `InstrumentCore` actively owns the active run/authority (preventing `SIGTERM` restarts from disrupting an autonomous or external run).

2. **Generic `Paused{reasons}`, Policy Plug-ins & Data-Driven Recipes:**
   - Replace hardcoded TBM/moving/EMI FSM states (`PausedExcavating`, `PausedMoving`, `EmiBackoff`) with generic **`Paused{reasons}`** driven by compiled T0 **policy plug-ins** (`microphonics_backoff`, `motion_pause`, `emi_runaway`, `baseline_cadence`, `drift_recal`, `hot_strip_overlay`, `alignment_staging`) selected and parameterized by T2 **Deployment Profiles** (`field_tbm`, `field_open_sky`, `lab`, `qc_bench`, `daq_only`). Policy plug-ins emit generic events (`PauseRequested`, `ResumePermitted`, `CalibrationDue`) without mutating FSM topology.
   - Express operational workflows (`continuous_campaign`, `cosmic_run`, `pedestal`, `hv_scan`, `hv_plateau_scan`) as T2 **approved data recipes** composed from compiled T0 **step types** (`hv_ramp`, `capture_baseline`, `extract_pedestal`, `upload_thresholds`, `canary_check`, `rollback_lkg`, `acquire`, `scan`, `wait_until`, `qc_gate`).
   - **Priority-Ranked Recipe Engine (`Layer A`: `P1 > P2 > P3`, Stage-2 Verified):**
     - **`P1` (Active Baseline): `HFSM2 v2.12.1 + C++17 compiled IStep Sequencer`** (`53.2 ns/tick`, `0 B` heap, `p50=88 ns` pause, `p50=106 ns` LCA exit, `47 KB` stripped).
     - **`P2` (First Vetted Fallback): `BehaviorTree.CPP v4.11.1`** (`BTCPP_GROOT_INTERFACE=OFF`, `BTCPP_SQLITE_LOGGING=OFF`, `1.33 MB` stripped, `51.1 us/tick`, requires monotonic clock & cursor-reset wrappers).
     - **`P3` / Disqualified: `SCXML`** (`scxmlcc` AOT / `uscxml` bloat).
   - Async operations (DAQ start/stop, alignment, calibration) dispatch non-blockingly and post completion events back to the core strand (never blocking the coordinator strand). Porting `Bootstrap -> Calibrating -> CanaryVerify -> RunningPhysics` into `continuous_campaign` must match the pre-M3 HIL golden trace `instrument/tests/fixtures/coordinator_v1_golden_trace.json` via `RunCoordinatorV1GoldenTraceParityTest`.

3. **Four-Tier Configurability & Instrument Journal (`Layer C`):**
   - **T0 (Compile-time):** Registries & versioned plugins (`MuonPluginInfo{abi, core_version}`) for board adapters (`IBoardAdapter`), slow-control HAL drivers (`IHvDriver`..`IPoseDriver`), step types, policy plug-ins, pipeline stages, and optional **`Muon::InstrumentSdk::Fx3`** (separate `.so` with `libusb` + `daq` core; base `Muon::InstrumentSdk` remains `libusb`-free, amending `ADR-019` §3).
   - **T1 (Deploy-time):** N-instance `station_topology.toml`, `device_map.toml`, hard safety limits, and `product = field | lab | qc_bench | oem | daq_only` validated at boot against T0 registries (unknown domain/driver fails startup).
   - **T2 (Commissioning-time):** `ConfigService` versioned artifacts `deployment_profile` and `recipe` layered `base -> product -> site`, hot-swappable strictly in `Idle` and recorded in the journal.
   - **T3 (Runtime):** Guarded RPC commands bounded by Authority, Safety, and approved parameter envelopes.
   - **Instrument Journal & Alarms (`Layer C`: `P1 > P2 > P3`, Stage-2 Verified):** **`P1` = `SQLite3 WAL` (`SQLiteCpp v4.0.0`)** (`PRAGMA synchronous=FULL` for safety/command/transition commits, `12,531 rec/s` batch=50, `12.36 ms` `SIGKILL` recovery, partial unacked index for ISA-18.2 `active | acked | shelved | cleared` alarms, `wal_checkpoint(TRUNCATE)` on shutdown) > **`P2` = append-only `CRC32 NDJSON + .idx`** > `P3` (`LMDB`, disqualified on missing Buildroot C/C++ package and fixed mapsize).

4. **Single `InstrumentControlService`, Action Catalog, Proxy Domain Path & Bindings (`Layers D–E`):**
   - Rename primary RPC service to **`muon.v1.InstrumentControlService`** (`StationService` retained as deprecated 1-release alias in M2). Typed enums and **`InstrumentStatus{safety, lifecycle, authority, context, pause_reasons[], fault, allowed_actions[], active_recipe, profile, journal_seq}`** replace free strings; `CapabilityDescriptor` replaces Gateway-synthesized JSON; N-instance `StationOverview` replaces fixed domain slots; full 9-state `DaqFsmState` is preserved.
   - Declare all verbs once in Protobuf **Action Catalog** options (`verb`, `required_role`, `required_authority`, `guard_ids`, `confirmation_level`, `audit`, `safety_exempt`), driving backend guards (`allowed_actions[]`), Gateway RBAC allow-lists, UI button state/dialogs, `muonctl` verbs, and typed C++/Python SDK facades.
   - **Proxy-Only Mutating Domain Control (Q1 amended):** Web, desktop, and SDK clients mutate domains strictly through `InstrumentControlService` (including guarded `DomainCommand` under `Maintenance` or authorized recipe control). `InstrumentCore` holds **all** domain leases continuously and **never** publishes `lease.token` on broadcast status/replies. Safety preemption verbs (`safe-standby`, `abort`) remain direct, lease-exempt, and journaled. Local `muonctl --break-glass` operates under `SO_PEERCRED` rules in `ADR-025`.
   - **Contracts Governance (`Layer D`):** **`P1` = `buf` (offline `lint`/`breaking`) + `@bufbuild/protobuf` v2 (`protobuf-es`)** > **`P2` = `buf` + `ts-proto`** > `P3` (`protobufjs`, disqualified).
   - **Python SDK Bindings (`Layer E`):** **`P1` = `nanobind 3.1.0` (`STABLE_ABI` `abi3`, `scikit-build-core`)** (`137 KB` x86_64 / `121 KB` aarch64 `.abi3.so`, `0.665 s` rebuild, `.pyi` stubgen, GIL-release wrappers around all locking `IClientSession` calls + destructor to prevent worker wakeup AB-BA deadlocks) > **`P2` = `pybind11 3.1.0`** > `P3` (`cffi` API > `ctypes`).

## Why

- Separating Authority, Lifecycle, Safety, and Context eliminates overloaded states (`ManualHold` hiding safety/authority transitions and TBM-specific states polluting P2 lab / P3 QC instruments).
- Hosting identical `Muon::InstrumentCore` statecharts, Action Catalog guards, and recipes inside both `muon_stationd` and SDK `InstrumentRuntime` unifies field, lab, and OEM behaviour and retires direct client-to-domain control bypasses.

## Consequences

- `contracts/` breaks cleanly into `v2` in M2 (`instrument_control.proto`, Action Catalog options, `CapabilityDescriptor`, `buf lint`/`breaking`).
- `instrument/` extracts `Muon::InstrumentCore` in M3 and upgrades `InstrumentRuntime`, `Muon::InstrumentSdk::Fx3`, `nanobind` Python wheels, and plugin HAL registries in M6.
