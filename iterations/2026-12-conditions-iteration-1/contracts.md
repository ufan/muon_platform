# Frozen Contracts, C++17 Interfaces & File Ownership Map (`conditions-iteration-1`)

Paths are workspace-relative. Everything in §1–§3 is frozen in **Stage `S0` (`Skeleton Gate`)** on `lane/conditions-arch` before parallel `/swarm` workers fan out in `S1`–`S3`, eliminating cross-worker signature and schema drift.

---

## 1. JSON Schemas & SQLite DDL (`contracts/system/conditions/`)

Single source of truth (`COND-7` / `Q2A`), validated by `contracts/scripts/check_schemas.py` (`CTest: contracts.schemas`, including Markdown fenced-block extraction from `ADR-026..029`, `core/docs/conditions.md`, and `conditions_use_cases_and_guide.md` + positive/negative mutation fixtures) and embedded into `libmuon_core_conditions.so` via CMake-generated header `generated/embedded_conditions_schemas.hh` (`COND-013`, `COND-019`):

1. **SQLite v3 DDL (Already Committed `0dae443`):**
   - `contracts/system/conditions/conditions_db_v3_schema.sql` (`application_id = 0x4D434E33`, `PRAGMA synchronous=NORMAL`, `payload_format IN ('json','json.zst','arrow.zst')`, 1-hop `parent_timeline = 'online'`, `cond_validity_windows.calibration_json`, relational `cond_set_cuts`, `v_online_windows`, `v_windows_catalog`).
2. **6 System / Envelope / Governance Draft 2020-12 Schemas (`additionalProperties: false`):**
   - `contracts/system/conditions/condition_envelope.schema.json` — 3-block `[meta]` (`condition_type`, `schema_version`, `created_at_utc`, `author`, `description`), optional `[calibration]` (`$ref: calibration_certificate.schema.json`), and `[params]`. Forbids `*_epoch_id` / `*_id` metadata keys inside `[params]`, enforces trailing-`Z` RFC 3339 UTC strings and integers `<= 9007199254740991` ($2^{53}-1$).
   - `contracts/system/conditions/calibration_certificate.schema.json` — `calib_stage`, `method`, `method_version`, `source_runs[]`, `source_window_utc`, `input_condition_shas{}`, `recipe_params{}`, `quality_metrics{}`, `quality_grade` (`PASS|DEGRADED|FAIL`), `residual_warnings[]`.
   - `contracts/system/conditions/conditions_binding.schema.json` — `[conditions.sources.<name>]` (`kind = "sqlite"|"bundle"|"package"`), `[conditions.defaults]` (`source`, `condition_set`, `eval_mode` [`step_hold|bracketed_interp`], `missing_policy`), `[conditions.bindings]` (`"<type>" = "<source>" | { from|file, condition_set?, eval_mode?, max_interp_gap_s? }`).
   - `contracts/system/conditions/conditions_patch.schema.json` — Wave-1 declarative offline `patch.toml` operations: `branch_timeline` (1-hop `parent = "online"`, optional `copy_from`), `put_window` (`condition_type`, `valid_from_utc`, optional `valid_to_utc`, `payload_file`, `reason`), `revert_range` (`condition_type`, `valid_from_utc`, `valid_to_utc`, `reason`).
   - `contracts/system/conditions/condition_package.schema.json` — `package_id`, `detector_model`, optional `[generator.planar]` parametric `chambers[] -> views[]` wiring block, and explicit `[[payloads]]` (`condition_type`, `file`, `epoch_id`).
   - `contracts/system/conditions/conditions_provenance.schema.json` — 4-layer `muon.provenance.v1` (`L0_acquisition`, `L1_preprocess`, `L2_recon`, `L3_imaging`, per-type `ConditionsReceipt`, `pre_iov_clamp_status` [`NONE|CLAMPED_FORWARD`], `reproducible_grade`, and `exposure_epochs` summary schema).
3. **12 Orthogonal `v1` Payload Schemas (`contracts/system/conditions/v1/`, `additionalProperties: false`):**
   - `station.imu_mount.v1.schema.json` (`.cond.toml`: `parent_frame_id="inclinometer_body"`, `child_frame_id="detector_local"`, `q_xyzw` or `euler_intrinsic_zyx_deg`, `t_mm`)
   - `station.attitude.v1.schema.json` (`.cond.toml`: `q_xyzw`, `cov_rp_rad2`, `sensor_temp_c`, `tilt_shifted`)
   - `station.extrinsics.v1.schema.json` (`.cond.toml`: `site_origin_id`, `position_source`, `t_m`, `q_xyzw`, `cov_6x6`, optional `ring_no`, `chainage_m`, `site_origin_wgs84`)
   - `station.context.v1.schema.json` (`.cond.toml`: `noise_level`, `motion_state`, `regime_label`, `origin_tier`)
   - `gas.operating_state.v1.schema.json` (`.cond.toml`: `box_temp_c`, `box_humidity_rh`, `ambient_baro_kpa`, `box_gauge_kpa`, `gas_mode`, `effective_flow_in_sccm`, `effective_flow_out_sccm`, `gas_protection_state`, `chamber_mesh_hv_v[]`, `chamber_mesh_current_na[]`, `drift_hv_v`, `hv_state`)
   - `planar.geometry.v1.schema.json` (`.cond.toml`: `chambers[]` `{chamber_id, z_center_mm, drift_gap_mm, x_over_x0?, apertures{readout,fiducial,calib_core}, views[]{view_id, kind, z_offset_mm, angle_deg, n_channels, pitch_mm, offset_mm}}`)
   - `planar.channel_map.v1.schema.json` (`.cond.ecsv` header `[params]` + columns: `adm_count`, `chips_per_adm_list[]`, `channels_per_chip`, `adc_fc_per_lsb[]`; table PK `(adm, chip, ch, mux_idx) -> (connected, chamber, view, channel_idx)`)
   - `planar.trigger_logic.v1.schema.json` (`.cond.toml`: `trigger_chambers_min`, `fired_strips_min`, `window_ticks`, `deadtime_ticks`)
   - `planar.pedestal.v1.schema.json` (`.cond.ecsv`: PK `(adm, chip, ch) -> (mean_adc, sigma_adc, status)`)
   - `planar.trigger_threshold.v1.schema.json` (`.cond.ecsv`, board-independent per `COND-8`: PK `(adm, chip, ch) -> (pedestal_mean_adc, threshold_delta_adc, masked, mask_reason)`)
   - `planar.alignment.v1.schema.json` (`.cond.toml`: `chambers[]` `{chamber_id, dx_mm, dy_mm, dz_mm, dtheta_x_rad, dtheta_y_rad, dphi_z_rad, sigmas...}`)
   - `planar.chamber_response.v1.schema.json` (`.cond.toml`: `gas_gain_model{ref_temp_c, ref_abs_pressure_kpa, gas_mixture, townsend_a, townsend_b}` + `chambers[]{chamber_id, enabled, ref_mesh_hv_v, log_w0, pos_sigma_scale, drift_broadening_mm_per_slope, views[]{view_id, eff, sigma_eff}}`)
4. **Coordinate Frame Normative Spec:** `contracts/system/conditions/frames.md` (`chamber_c -> detector_local -> local_level [+Z = -g] -> site_metric -> wgs84_enu`).

---

## 2. Additive Protobuf Contract Deltas (`contracts/proto/muon/v1/`)

All `.proto` changes are **additive** (passing `buf lint` and Python stub checks; keeping `OD-04`'s 5-service `EdgeGateway` perimeter unchanged):

1. **`contracts/proto/muon/v1/daq.proto` (`COND-8` — Conditions-Blind Typed Threshold Object):**
   - Add `ChannelThresholdSpec { uint32 board_idx = 1; uint32 chip_idx = 2; uint32 channel_idx = 3; double pedestal_mean = 4; double threshold_delta = 5; bool masked = 6; }` and `TriggerThresholdConfig { string config_sha256 = 1; uint64 epoch_id = 2; repeated ChannelThresholdSpec channels = 3; }`.
   - Add `optional TriggerThresholdConfig threshold_config = 26;` to `DaqConfigureRequest` and `optional TriggerThresholdConfig threshold_config = 6;` to `DaqSetThresholdsRequest` (retaining `thresholds_file` strictly for standalone `muon_daqctl` bench CLI).
   - Add `string active_threshold_sha256 = 26;` to `DaqStatus`.
   - Zero `.cond.db.zst` or `/conditions/stream_deltas` fields/RPCs in `daq.proto`.
2. **`contracts/proto/muon/v1/instrument_control.proto` & `instrument.proto` (`OD-04`):**
   - Add compact read-only `ConditionsStatusSummary` (`bootstrap_required`, `active_condition_set`, `probation_state`, `probation_remaining_s`, `stale_types[]`, `type_heads[] { condition_type, epoch_id, payload_sha256_short, valid_from_utc, quality_grade }`) onto `InstrumentStatus` (`MONITOR_TOPICS` SSE/WS broadcast — `/monitor/` makes **zero** RPCs).
   - Add `ApplyConditionsBundle` (`upgrade_mode`: `HOT_U1 | IDLE_ONLY | CONTROLLED_QUIESCE_NOW`) and `RollbackConditionsEpoch` (`ROLE_KIND_ENGINEER`, `CONFIRMATION_LEVEL_CONFIRM`, `audit: true`) on `InstrumentControlService`.
   - Add read-only inspection/commissioning RPCs (`InitConditionsGenesis`, `QueryConditionsSwimlanes` [`<= 1000` buckets], `GetConditionPayload`, `DiffConditionPayloads` [`<= 500` changed rows]) on `ConfigService`.
3. **`contracts/proto/muon/v1/telemetry.proto` (`Q5A`, `ADR-027`):**
   - Retain `PipelineService/ReloadConditions`, wired in `muon_online_pipe` to `ConditionsProvider::ProbeNow()`.
   - Extend `WorkbenchReplayService` `StartReplaySessionRequest` with optional `conditions_overlay_patch_toml` / `condition_set` / `eval_mode` so analysts preview A/B candidate conditions in `/workbench/` without mutating live `conditions.db`.

---

## 3. Frozen Public C++17 Headers in `core/conditions/include/muon/conditions/` (`Stage S0`)

Built alongside existing v1/v2 headers during `S0`–`S1` so all `22/22` existing `core` CTests stay green until `S2` cutover:

| Header | Public Types & Responsibilities |
|---|---|
| `v3/types.hh` | `CondSlotId` (`uint16_t`), `ConditionsEvalMode` (`kStepHold`, `kBracketedInterp`), `ConditionLifecycleClass` (`kStaticBaseline`, `kCalibratedEpoch`, `kContinuousStream`), `ConditionUpgradeClass` (`kHotOverlay`, `kIdleInterlocked`), `ConditionReprKind` (`kJsonTree`, `kArrowTable`), `EffectiveWindow` (`payload_sha256`, `origin_db_uuid`, `origin_seq`, `epoch_id`, `from_ns`, `to_ns`, `raw_valid_from_ns`, `raw_valid_to_ns`, `calibration_json`), `ConditionResolutionEntry`, `ConditionsReceipt`. |
| `v3/document.hh` | `ConditionDocument` (`meta_json`, `calibration_json`, ` representation`: `jsoncons::ojson` tree or `nanoarrow` `UniqueSchema`+`UniqueArray`), `ComputeParamsCanonicalSha256()` (RFC 8785 `<charconv>` JCS over `[params]` only), `ParseCondToml` / `FormatCondToml`, `ParseCondEcsv` / `FormatCondEcsv` (`std::from_chars`, zero `rapidcsv`), `EncodeDbPayload` / `DecodeDbPayload` (`json.zst` / `arrow.zst`), `ExportArrowCData(ArrowSchema*, ArrowArray*)` (refcounted capsule lifetime). |
| `v3/registry.hh` | `StreamGateSpec` (deadband, `ema_alpha`, `min_emit_interval_s`, `large_step_bypass`, `heartbeat_s`, `discrete_bypass_fields`), `ConditionTypeTraits` (`condition_type`, `schema_version`, `lifecycle_class`, `upgrade_class`, `repr_kind`, `supports_interp`, `default_max_interp_gap_ns`, `recommended_max_age_s`, `epoch_dependencies`, `stream_gate_spec`), `IConditionCodec` (`Validate`, `Compile`, `Interpolate`, `Diff`), `IConditionDerivation` (`input_types`, `Derive`), `ConditionTypeRegistry` (bridged to `Muon::Component` `.so` plugin loader). |
| `v3/builtin_types.hh` | Strongly-typed immutable `R2` compiled structs for all 12 built-in condition types + 3 derived structs (`PlanarEffectiveGeometry`, `PlanarGasGainTable`, `StationFrameChain` [`Eigen::Isometry3d` `T_level_from_det`, `T_site_from_det`, `T_enu_from_site`]) + `RegisterBuiltinConditionTypes()`. |
| `v3/store.hh` | `IConditionsStore` (read seam for local SQLite, embedded `.mcap`, and future `Sync-3` cloud snapshot hydration), `SqliteConditionsStoreV3` (`OpenReadOnly` [`O_RDONLY` + `ScopedStmtReset`], `OpenWriter` [`synchronous=NORMAL` stream / `FULL`+checkpoint promote], `OpenInMemoryFromZstd` [`sqlite3_deserialize`], `BackupToFile` [`journal_mode=DELETE`] / `ExportZstdBundle`, `OpenBootSession`, `RecordClockAnchor`, `AppendStreamWindow`, `Resolve`, `ResolveBracketed`, `SynthesizeExtrinsicsWithHistoricalAttitude`). |
| `v3/provider.hh` | `ConditionsBindingConfig` (`ParseConditionsBindingToml`), `ConditionsRuntimeMode` (`kImmutableSnapshot`, `kLiveWalWatch`), `ConditionsSlice` (`[slice_from_ns, slice_to_ns)`, $O(1)$ `Get<T>(CondSlotId)` & `GetDerived<D>()`, `slice_digest_sha256`), `ConditionsProvider` (`Open`, `AcquireSlice(utc_ns)`, `ProbeNow()`, `ExplainReceipt()`, 4-epoch `R2` LRU, post-`Compile()` `R1` release). |
| `v3/stream_gate.hh` | `ContinuousStreamGate` (unified stateful EMA/deadband/step-bypass/heartbeat/`1.0 s` trailing discrete-recovery queue + `auto_cycle` gas flow duty-cycle averager across all `ContinuousStream` types). |
| `v3/inspector_editor.hh` | `ConditionsInspector` (`QuerySwimlanes` `<= 1000` buckets, `DiffPayloads` `<= 500` `ArrowArrayView`/tree rows, `ExplainAt`), `BaselineGenerator` (`ExpandPlanarPackage`), `ConditionsEditor` (`InitStore` `t=0` seeding, `Checkout`, 1-hop CoW `BranchTimeline`, `PutWindow`, `RevertRange`, `PlanPatch`, `ApplyOverlay`, 5-gate `Promote` + `--revert`). |
| `v3/exposure.hh` | `ExposureEpochSummary`, `IAcceptanceModel` (`Muon::Component` open-set acceptance seam), `PlanarAcceptanceModel` (per-chamber/view active strip mask × calibrated view efficiency × Townsend gain factor). |

---

## 4. Non-Overlapping `/swarm` File Ownership Boundaries & Retirement List

- **`S1-W1` (Store & Lamport Engine):** `core/conditions/src/v3/{store,lamport_resolver,sqlite_helpers}.cc`, `core/conditions/tests/v3_{lamport_oracle,sqlite_fault,resource_sla}_test.cc`.
- **`S1-W2` (Document, 12 Codecs, 3 Derivations, Provider & StreamGate):** `core/conditions/src/v3/{document,jcs,ecsv_arrow,registry,builtin_codecs,derivations,provider,stream_gate,exposure}.cc`, `core/conditions/tests/v3_{codec_bijection,frame_chain,provider_tbb,stream_gate}_test.cc`.
- **`S1-W3` (Genesis, Inspector/Editor, `muon-legacy-convert`, Reference Packages & Backup Harness):** `core/conditions/src/v3/{baseline_generator,inspector,editor}.cc`, `core/tools/legacy_convert/*`, `core/configs/conditions/{shentie,nankeda,150only,150fullsys}/*`, `core/conditions/tests/v3_{legacy_convert_parity,editor_roundtrip,fleet_backup_replay}_test.cc`.
- **Retired in `S2` (Only After Pre/Post-Cutover Golden Parity Passes):**
  - `core/conditions/{include/muon/conditions,src}/{campaign_config,cached_iov_resolver,layer_tuning_profile,tabular_csv,conditions_store,channel_map,detector_geometry,detector_alignment}.{hh,cc}` (replaced by `v3/*` re-exported cleanly under `muon/conditions/*.hh`);
  - `core/preprocess/{include/muon/preprocess,src}/hit_calibrator.{hh,cc}`;
  - `CompiledPipeline::ReloadConditions()` & `IStage::OnConditionsReloaded()`;
  - `Muon::Rapidcsv` link from `muon_core_conditions`;
  - Standalone `muon_preprocess` and `muon_dqm` CLI executables in `core/` (`Q6A`);
  - `core/contracts/science/conditions/*.schema.json` and `contracts/system/conditions/conditions_db_schema.sql` (`Q2A`).
