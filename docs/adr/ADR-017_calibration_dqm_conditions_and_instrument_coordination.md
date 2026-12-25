# ADR-017 Calibration, Online DQM, Conditions Store and Instrument Coordination

Status: Accepted (confirmed by owner 2026-12-05); partially superseded by [ADR-018](ADR-018_multi_domain_instrument_context_pose_and_threshold_model.md) (§1d desktop lab entry point via `instrument/`, §2a 3-DB split & `frozen`-by-default FPGA thresholds + `HitCalibrator`, §3c purifying `muon_dqm` by moving external context/ring fusion to `muon_regimed`), [ADR-023](ADR-023_instrument_control_model_and_recipes.md) (§1 4th bullet: desktop lab flows always route through `Muon::InstrumentCore` with a minimal `daq_only` profile rather than coordinator-less direct daemon driving, and `muon_instrumentd` merges into `muon_stationd --role=coordinator`), and [ADR-026](ADR-026_unified_conditions_architecture_iov_and_precedence.md) / [ADR-028](ADR-028_canonical_condition_representation_formats_genesis_and_legacy_converter.md) / [ADR-029](ADR-029_calibration_lifecycle_management_certificates_and_cascade_governance.md) (§2a & §4 Layer 1C/2: retires `CampaignConfig` and `rapidcsv` from `core/conditions/`, replaces 2-file `meta.json+csv` & external `blobs/` split with single-file SQLite v3 inline `json.zst`/`arrow.zst` + `.cond.toml`/`.cond.ecsv` `[meta]+[calibration]+[params]`, and adds two-phase post-canary `online` commit)
Related: [ADR-001](ADR-001_reconstruction_runtime.md), [ADR-003](ADR-003_hardware_domains_services_and_controllers.md), [ADR-015](ADR-015_repository_and_instrument_layering.md), [ADR-016](ADR-016_edge_buildroot_and_multi_backend_analytics.md), [repository model](../architecture/repository_model.md)

## Decision

1. **Strict `ADR-015` separation between `core/` scientific services and `instrument/` coordination:**
   - `muon_daqd` (`core/daq`) remains a strictly primitive single-run hardware service with optional `control_lease` arbitration (`acquire`/`renew`/`release`), short public trigger names `fired_strips` (FX3 `0x05`, alias `threshold_count`) and `trigger_layers` (FX3 `0x81`), and MCAP `muon.trigger_threshold_config` attachments.
   - `core/conditions`, `core/calibration` (`muon_calib`), and `core/monitoring` (`muon::mon` + standalone read-only `muon_dqm` observer) live in `core/` as pure scientific libraries/runners and never command hardware or other domains.
   - 7×24 headless interleaved sequencing (`0x0B ↔ 0x0F`), `CampaignConfig` product profiles, `autonomous ↔ manual` lease arbitration (with profile-configurable remote disconnect auto-revert), canary/rollback orchestration, and future HV/gas/IMU/TBM PLC interlocks live in **`instrument/` (`muon_instrument` / `muon_instrumentd`)**, created alongside extracting `core/contracts/system/` → `contracts/`.
   - Interactive desktop lab workflows drive `muon_daqd`, `muon_dqm`, and `muon_calib` directly using the exact same APIs and shared libraries without requiring `muon_instrumentd`.

2. **Decoupled versioned conditions & right-sized tabular file formats:**
   - Separate immutable versioned `PedestalCalibration` (updated on every `0x0F` baseline for DQM and offline `recon`), `TriggerThresholdConfig` (actual programmed `Th_data`, masks, `fired_strips`, `trigger_layers`, updated only on hardware reconfiguration), `ChannelMap`, and `CampaignConfig` snapshots.
   - Every DAQ start/stop produces its own immutable `run_id` (`run_type`: `cosmic` | `baseline_calib` | `canary`) linked under one parent `campaign_id` in `run_manifest.json`, with the exact programmed `TriggerThresholdConfig` embedded inside MCAP segments.
   - Avoid bloated row-per-object JSON for `2,304–9,216` channel tables: use **TOML** (`tomlplusplus`) for small human-authored `CampaignConfig`, small Draft 2020-12 validated JSON metadata envelopes (`< 1 KB`) paired with canonical **RFC 4180 CSV** (`rapidcsv v9.09`, `.csv.zst` in blob store & MCAP attachments) for tabular `ChannelMap`, `PedestalCalibration`, and `TriggerThresholdConfig` payloads.

3. **Robust HV-ON pedestal fitting, channel-map masking & TBM microphonics (`微音效应`) policy:**
   - Periodic `0x0F` baseline runs keep HV ON (recorded in metadata) and extract per-channel pedestals via signed-24b `nth_element` Median/MAD → adaptive `16–64` bin local histogram (`±4·σ_MAD`) → Guo 2011 seed + 5-iter damped 3×3 Levenberg-Marquardt polish (with MAD-seed bimodal-valley fallback and `N < 200` `3σ`-clipped fallback) + Pearson `χ²/ndf`.
   - Unconnected channels are masked in hardware from the authoritative `ChannelMap` (`0x004000` `field_relative` / `0x000000` `lab_absolute`), and calibration enforces per-plane (`layer × {X, Y}`) and per-view (`X`, `Y`) masked budgets plus map-vs-sigma assembly diagnostics (`POSSIBLE_OPEN_BOND`, `UNEXPECTED_NOISE_ON_UNCONNECTED`).
   - Online DQM (`muon_dqm`) classifies localized cosmic muons, sustained single hot strips, and coherent whole-plane TBM microphonics (`QUIET` ↔ `EXCAVATING` regime). Coherent microphonics never triggers individual-strip auto-masking or `FAULT`; scheduled `0x0F` baselines and `15–30 s` post-apply threshold canaries defer preferentially to `QUIET` (forced excavation baselines are tagged `regime=EXCAVATING`), and `CampaignConfig` selects `record_and_tag` (default), `dual_profile`, or disk-quota `standby_vibration_backoff`.

4. **Priority-ranked Stage-2 verified technical stack (`P1 > P2 > P3`):**
   - **Layer 1A (Human `CampaignConfig`):** `P1` `tomlplusplus` (MIT, TOML→JSON) > `P2` `rapidyaml v0.16.0` (MIT, YAML 1.2) > `P3` `nlohmann/json`.
   - **Layer 1B (Draft 2020-12 Schema Validation):** `P1` `jsoncons::jsonschema` (BSL-1.0, isolated in 1 `.cc` TU behind pImpl) > `P2` `pboettch/json-schema-validator` (MIT, only if 2020-12 keywords banned) > `P3` Python `jsonschema` CLI.
   - **Layer 1C (Tabular Conditions CSV I/O):** `P1` `d99kris/rapidcsv v9.09` (BSD-3-Clause, `"C"` locale + LF-only + Zstd) > `P2` `vincentlaucsb/csv-parser` / compact columnar CBOR-JSON > `P3` `Muon::IoBinary`.
   - **Layer 2 (Conditions IOV & 7×24 DQM DB):** `P1` System `SQLite 3` (WAL + `synchronous=FULL` + `foreign_keys=ON`) + `SQLiteCpp` (MIT, `BR2_PACKAGE_SQLITE` + `BR2_PACKAGE_SQLITECPP`) + atomic content-addressed blobs (`write tmp → fdatasync → rename → dir fsync` before DB commit) > `P2` raw `sqlite3` RAII wrapper > `P3` `LMDB` + NDJSON.
   - **Layer 3A (Core Event Loop & Strands):** `P1` Standalone `Asio v1.39.0` (`ASIO_STANDALONE`, `BSL-1.0`, `ASIO_SEPARATE_COMPILATION`, `steady_timer`/`timerfd(CLOCK_MONOTONIC)`, `strand`, `signal_set`, `serial_port`) > `P2` `libuv v1.53.0` (MIT) > `P3` `Boost.Asio`.
   - **Layer 3B (Unified Statechart & Transport Abstraction):** `P1` Unified `HFSM2 v2.12.1` (MIT, single-header, `ContextT<Context&>`, `static_assert` `ChangeTo<S>()`, `TRANSITION_HISTORY` ON / `STRUCTURE_REPORT` OFF) across both `core/daq` (`DeviceStateMachine`) and `instrument/` (`muon_instrumentd`), strictly decoupled from outer transport adapters (`IControlServer`, `IDqmServer`, `IInstrumentServer`, `IDaqServiceClient`, `IDqmServiceClient` — `libhv` edge HTTP/SSE `P1`, `Boost.Beast` `P2`, `Protobuf/gRPC` `ADR-003` rich server adapter) > `P2` Table-Driven FSM > `P3` `Boost.SML`.
   - **Layer 4 (Pedestal Fitting Math):** `P1` Zero-dep C++17 `PedestalFitter` (Median/MAD + Guo 2011 + 5-iter 3×3 LM polish) > `P2` `3σ`-clipped mean/std × `1.0136` > `P3` Guo 2011 pure.
   - **Layer 5 (Online DQM Telemetry):** `P1` Zero-dep C++17 `muon::mon` (`core:ADR-003`) + `OpenMetricsSink` / CloudEvents SSE / `SqliteDqmSink` > `P2` `prometheus-cpp::core` (`PULL=OFF`) > `P3` off-box OpenTelemetry Collector.

## Why

- Preserves one-way `ADR-015` dependencies so `core/` never becomes a hardware-coordination hub, while keeping desktop interactive and 7×24 headless modes 100% consistent.
- Keeps `libhv` strictly a replaceable outer HTTP/SSE edge adapter (`ADR-016`) rather than an event-loop or domain dependency, enabling drop-in `Protobuf/gRPC` (`ADR-003`) on rich Linux servers.
- Every `P1` choice was verified on `g++-9` (OK3568-C Buildroot parity) and `g++-11` with zero warnings, power-cut `SIGKILL` crash tests, and real `shentie-device-3` FX3 baselines.

## Consequences

- `core/` gains `conditions`, `calibration`, and `monitoring` (`Muon::Conditions`, `Muon::Calibration`, `Muon::Monitoring`, `muon_calib`, `muon_dqm`) and unifies `DeviceStateMachine` on `HFSM2 v2.12.1`.
- Starting `instrument/` triggers extracting `core/contracts/system/` → `contracts/` (`muon_contracts`) per `repository_model.md`.
- Two external FPGA RTL confirmations (`field_relative` comparator sign and exact mask sentinel) remain isolated behind `ComputeWireThreshold()` in `core/calibration/`.
