# ADR-018 Multi-Domain Instrument v2, Three-Way Thresholds, Operational Context Fusion, Multi-Station Pose and Pure-Consumer TSDB Shipping

Status: Accepted (confirmed by owner 2026-12-05)
Extends: [ADR-014](ADR-014_hardware_domains_transports.md) (assembly-configurable `Modbus-TCP`/`RTU` multiplexing and trace replay), [ADR-015](ADR-015_repository_and_instrument_layering.md), [ADR-016](ADR-016_edge_buildroot_and_multi_backend_analytics.md)
Partially supersedes: [ADR-017](ADR-017_calibration_dqm_conditions_and_instrument_coordination.md) (§1d desktop lab entry point, §2a unified SQLite file & hardware re-threshold default, §3c external telemetry inside `muon_dqm`)
Related: [ADR-003](ADR-003_hardware_domains_services_and_controllers.md), [ADR-007](ADR-007_digital_twin.md), [system architecture](../architecture/system_architecture.md), [repository model](../architecture/repository_model.md)

## Decision

1. **`instrument/` as sole system coordinator & 3-region supervision (partially supersedes `ADR-017` §1d):**
   - `instrument/` (`muon_instrumentd`) is the sole top-level coordinator and system interface in **both** 7×24 headless field deployments (`Autonomous`) and interactive desktop lab operation (`ManualHold`), while low-level single-domain CLIs remain strictly bench primitives.
   - `muon_instrumentd`'s `HFSM2 v2.12.1` statechart splits into **three orthogonal regions**: Always-On 24/7 **`SafetySupervisor`** (`Normal | Degraded | Interlocked | SafeShutdown`, active even during `Idle` and `ManualHold`) × **`CampaignLifecycle`** × **`OperationalContext`**.
   - Every station domain service instance (`lv`, `hv`, `gas`, `env/internal`, `env/external`, `vibration/internal`, `vibration/external`, `pose`, `regimed`, plus `daq`/`dqm`) is declared in per-machine `station_topology.toml` (`disabled | optional | required`, with all slow-control/sensor domains optional).
   - Domains own intra-domain control and self-protection (`ADR-003`) and expose lease-exempt downward safety-preemption verbs (`safe_standby` for graceful ramp-down/relief, `abort` for emergency cut) plus explicit TTL `maintenance_bypass` in `contracts/system/domain_service/domain_service.schema.json`.

2. **Three-layer MCU-simulating Software Domain Services & configurable transport (extends `ADR-003`, `ADR-014`):**
   - Each hardware/sensor domain (`lv`, `hv`, `gas`, `env`, `vibration`, `pose`) separates: (1) a hardware-agnostic capability API (`contracts/system/domains/`), (2) a pure C++17 Software Domain Controller simulating future Gen-2 MCU firmware logic (e.g., `lv` protected IPC/comms rails; `hv` 4-ch ramp/trip & `closeVol` vs `killVol`; `gas` unified `MFC+USR-IO` loop with `auto_cycle`, 3 s valve lead/lag, leak differential, and `0.5/1.0/2.0 kPa` pressure relief; `env` internal/external T/RH; `vibration` internal/external `a/v/d/hz` + shock/transmissibility; `pose` 3-axis attitude + guarded tare + optional `gpsd` GNSS), and (3) a pluggable plant/transport adapter configured via `device_map.toml`.
   - Below domain controllers, a shared C++17 slow-control transport library (`hal` / `muon_hal`, never depended on by `core/` or `instrument/`) binds URIs per machine: direct in-process `rtu://` / `rtu-tcp://` on exclusive ports, standard IEC 61158 `Modbus-TCP` (`MBAP`) via an optional write-priority per-port multiplexer (`muon_mbusd`) on shared RS-485 buses, or `sim://` / `replay://` (`TraceReplayAdapter` replaying historical field physics up through Layer 2 & Layer 1).

3. **Three-DB persistence split, three-way threshold model & pure `muon_dqm` (partially supersedes `ADR-017` §2a, §3c):**
   - Split local SQLite databases by lifecycle: **`conditions.db`** (permanent, append-only, archive-ready scientific blobs & IOVs; written solely by `muon_instrumentd`'s deadband-compressed `ConditionsBridge` + `muon_calib`; read-only for `preprocess` and `recon`), **`dqm.db`** (`10 s` resolution retained `14–30 days`, owned by `muon_dqm`), and **`regime.db`** (backfill-capable operational/ring context DB owned by `muon_regimed`).
   - Separate three threshold/calibration artifacts:
     1. **`DaqHardwareThresholdConfig` (FPGA `0x04`):** low ($3\sigma\text{–}4\sigma$) and **`frozen` by default** across a campaign for constant muography acceptance (`threshold_epoch_id` increments + new `Run` starts on any opt-in reconfiguration).
     2. **Continuous `PedestalCalibration(t)` & `GasGainEnv(t)` IOVs:** updated on scheduled `0x0F` baselines and `env/internal` (`box_temp_c`) + `gas` (`box_pressure_kpa`) + `hv` deadband crossings without altering FPGA thresholds.
     3. **Shared C++17 `HitCalibrator` (`SignalThresholdConfig`):** runs downstream of lossless `DecodedBoardFrame` (so `muon_dqm` always observes unfiltered strips) in both real-time `preprocess` (`online_causal`) and offline `recon` (`online_causal` parity or `offline_bracketed` interpolation), applying pedestal subtraction, gas-gain normalization, and dual seed/neighbor $S/N$ cuts.
   - Remove external sensor/PLC ingestion from `muon_dqm` (`core/monitoring` stays 100% muon-intrinsic). `muon_instrumentd` consumes `IContextServiceClient` (`muon_regimed` when enabled; `DqmIntrinsicFallback` when disabled) and runs a **two-horizon feedback controller** (Fast `1–30 s` ring buffer + Slow `EWMA + CUSUM + Hysteresis`) with mandatory **Epoch Blanking** across non-`quiet` noise, `HV` ramps, and `threshold_epoch_id` transitions.

4. **Layer A Operational Context Fusion (`muon_regimed`), Multi-Station `StationExtrinsics` & Pure-Consumer TSDB Tap:**
   - Optional C++17 **`muon_regimed`** (hosted in `instrument/`) fuses `muon_dqm`, `vibration/external` & `vibration/internal`, and external site feeds (daily TBM logs / live TBM PLC / SCADA) into a **two-layer `ContextState`** (schema-typed `noise_level` & `motion_state` for `muon_instrumentd` + open `regime_label` string for physics) and **`TbmRingInterval`** (`ring_no`, `chainage_m`), publishing delayed backfills to `conditions.db` as new immutable `revision + 1` IOVs alongside `online_causal` (`rev 1`) IOVs. Layer B scientific/application fusion remains outside `core/` and `instrument/` (`ADR-007`).
   - Host time uses Linux `gpsd` + `chrony` (`1PPS` → `synced_gnss` in `timestamp.schema.json`). Hardware-only `pose` emits `DetectorAttitude(t)` always and 6-DoF `StationExtrinsics` outdoors; underground, `muon_instrumentd`'s `ExtrinsicsSynthesizer` joins `TunnelAlignment(TbmRingInterval)` (or `static_survey`) + recorded `DetectorAttitude(t)` + lever arm into dual WGS-84 + metric `SiteFrame` `StationExtrinsics` IOVs (`split_run_on_move` vs. `track_continuous_iov`).
   - Producers stay 100% WAN-blind; optional C++17 **`muon_telem_tap`** (`instrument/`) projects/downsamples local `preprocess` `ZMQ_SUB` + SSE `CloudEvents` preserving `event_time_utc_ns` into **`Fluent Bit` (`P1`)** (bounded filesystem spool + `/metrics` scrape + multi-TSDB/webhook exporters).

5. **Additional Stage-2 verified technical stack choices (`P1 > P2 > P3`):**
   - **Layer 6 (Slow-Control Bus & Multiplexer):** `P1` Standalone `Asio v1.39.0` (`asio::serial_port` + `asio::ip::tcp` + write-priority `strand` `muon_mbusd` speaking IEC 61158 `MBAP`/`RTU`, cross-verified against `libmodbus 3.1.10`) > `P2` `libmodbus 3.1.x` (`BR2_PACKAGE_LIBMODBUS`, LGPL-2.1) + `3cky/mbusd` (BSD-3-Clause) > `P3` `eModbus`.
   - **Layer 7 (Edge-to-Cloud TSDB Forwarder):** `P1` `muon_telem_tap` + `Fluent Bit` (`-DFLB_JEMALLOC=On`, `storage.type filesystem`, `storage.max_chunks_up=16`) > `P2` `Vector` (Rust disk buffer, native OTLP/Prometheus/Influx) > `P3` `OpenTelemetry Collector`.

What remains in force from `ADR-014` and `ADR-017`:
- One-way `ADR-015` dependencies, immutable content-addressed blobs + Draft 2020-12 JSON envelopes + RFC 4180 CSV tables, HV-ON Median/MAD + Guo + LM pedestal fitting, Standalone `Asio` (`steady_timer` only) + `HFSM2 v2.12.1` guardrails, and replaceable outer HTTP/SSE (`libhv`) / gRPC transport adapters.

## Why

- Hardware inspection of `shentie-device-3` vs. `device-4` proved that serial ports (`/dev/ttyS5` vs. `/dev/ttyS0`), slave IDs (`hv` `uid=8` vs. `uid=2`), and multi-domain bus sharing differ per machine, requiring declarative `device_map.toml` and `station_topology.toml`.
- Freezing FPGA `0x04` thresholds by default preserves uniform cosmic acceptance while software `HitCalibrator` absorbs thermal pedestal (`±50–170 ADC`) and internal-box gas-density (`+6–10 °C` over tunnel ambient) drift.
- Separating `conditions.db` from rolling `dqm.db` and backfill `regime.db` keeps scientific provenance compact, immutable, and contention-free on `OK3568-C` eMMC.
