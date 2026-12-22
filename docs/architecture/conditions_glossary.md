# Conditions Model Glossary

Status: current (confirmed 2026-12-22; companion ubiquitous-language glossary for [ADR-026](../adr/ADR-026_unified_conditions_architecture_iov_and_precedence.md), [ADR-027](../adr/ADR-027_conditions_history_viewer_semantic_diff_and_offline_editor.md), [ADR-028](../adr/ADR-028_canonical_condition_representation_formats_genesis_and_legacy_converter.md), [ADR-029](../adr/ADR-029_calibration_lifecycle_management_certificates_and_cascade_governance.md), [core/docs/conditions.md](../../../core/docs/conditions.md), and [conditions_use_cases_and_guide.md](conditions_use_cases_and_guide.md); pairs with [control_glossary.md](control_glossary.md)).

Canonical naming for scientific conditions, detector baselines, coordinate frames, calibration histories, candidate overlays, audited promotion, deployed-instrument upgrades, pipeline snapshot delivery, and imaging exposure summaries across all products (**P1** 7×24 field instrument, **P2** lab desktop, **P3** QC bench / OEM detector system, and the standalone offline **`MuonCore`** toolkit).

---

## 1. Plain-Language Mental Model (Architect & User Guide Primer)

Strip away database jargon and the conditions framework answers three practical questions:
1. **Physics & Reproducibility:** *For any muon event recorded at time $t$, what was the exact physical state of the detector—and how do we reproduce that answer bit-identically years later?*
2. **Governance & Lean Operations:** *How do analysts test competing calibrations offline without polluting `conditions.db`, and how do upgrades reach a running or sold instrument safely with automatic rollback if health degrades?*
3. **Downstream Imaging Integrity:** *How do downstream transmission $R(\theta,\phi) = \Phi_{\text{obs}}/\Phi_{\text{ref}}$ and 3D tomography account for dead/hot strips, layer efficiency, gas gain, and live-time across epochs so detector changes never create fake density anomalies?*

Every piece maps to seven lean, non-overlapping concepts:

1. **Condition Type & `ConditionDocument` (`R0 ↔ R1 ↔ R2`):** Names *what* physical fact is stored (`planar.pedestal`, `planar.geometry`, `station.extrinsics`, plugin `tpc.drift_velocity`), its **Lifecycle Class** (*StaticBaseline*, *CalibratedEpoch*, *ContinuousStream*), and its **Upgrade Class** (*Class U1 `hot_overlay`* vs. *Class U2 `idle_interlocked`*). Humans author clean **`.cond.toml`** (hierarchical) and single-file **`ECSV 1.0` `.cond.ecsv`** (tabular) files; in memory they parse into `ConditionDocument` (`jsoncons` tree or `nanoarrow` table) and compile once per epoch into fast runtime C++ structs.
2. **Timelines (`online`, `reconciled`, `staged`):** Append-only histories per Condition Type with strict single-writer sovereignty: **`online`** (what the station knew live, written *solely* by the station), **`reconciled`** (offline fixes and bounded backfills inheriting from `online`), and **`staged`** (station candidates awaiting canary/QC sign-off).
3. **Validity Windows (`IOVs`) & Content-Addressed Payloads:** Map half-open physics-time intervals `[valid_from_ns, valid_to_ns)` to immutable Payloads stored **100% inline** inside single-file SQLite (`cond_payloads`, hashed via **RFC 8785 JCS** over physics data only so steady-state heartbeats deduplicate cleanly).
4. **Two Orthogonal Read Axes (`Condition Set` × `ConditionsEvalMode`):**
   - **Condition Set** selects the Timeline per Condition Type—floating (`LIVE_ONLINE`, `LATEST_RECONCILED`) or **locked** at a frozen relational vector cut (`cond_set_cuts`, e.g., `SHENTIE_2026_V2`) like a zero-copy Git tag. *(Live station `muon_online_pipe` is invariant-locked to `(LIVE_ONLINE, step_hold)`.)*
   - **`ConditionsEvalMode`** selects time sampling at $t$: **`step_hold`** ($t_0 \le t$) or **`bracketed_interp`** (bounded $[t_0, t_1)$ interpolation across compatible point-sample knots).
5. **Three Plain Precedence & Mutation Tiers (`P3 > P2 > P1`):** Authoritative `conditions.db` is **`READONLY` by default** on all compute/solver commands:
   - **`Tier P3` — Ephemeral Override** (`CLI --override` > `TOML [conditions.overrides]`): in-memory 1-payload check (`EPHEMERAL_OVERRIDE`).
   - **`Tier P2` — Candidate Overlay** (`--out-candidate` / `--conditions-overlay trial.cond.db`): single-file SQLite v3 overlay DB (`CANDIDATE_OVERLAY`); delete losers with `rm -f` (`0 B` bloat on `conditions.db`).
   - **`Tier P1` — Base Conditions Store** (`--db` | `.mcap`/run-dir `.cond.db.zst` bundle | `--conditions-package`), mutated offline **solely** via 5-gate `muon-pipe conditions promote` (`AUTHORITATIVE_STORE`).
6. **Single-File SQLite Bundles (`.cond.db.zst`) & Modular Sync Tiers (`Sync-0..Sync-3`):** Because all payloads live inline, a **Portable / Upgrade Bundle (`.cond.db.zst`) is simply a Zstd-compressed single-file SQLite v3 database** (merged via `ATTACH DATABASE`, hydrated in `< 100 µs` via `sqlite3_deserialize()`, zero custom container format!). Deployed station upgrades pass through `Sync-2` precondition, controlled-quiesce (`U2`), and post-activation probation/auto-revert-to-LKG guards.
7. **Conditions Slice & `ExposureEpochSummary`:** `ConditionsProvider` attaches an immutable, `CondSlotId`-indexed ($O(1)$, `~2.9 ns`) **Conditions Slice** to every `BatchFrame`, and exports **`ExposureEpochSummary`** (live-time, deadtime, `EffectiveStripMask` bitset, Tag-and-Probe $\varepsilon_p$, gain scale, 5-frame `SE(3)` pose) for bias-free muography imaging.

```mermaid
flowchart TB
  subgraph CTRL["Operational Control Plane (StationConfigService / CLI)"]
    CFG["Hardware Topology, Deployment Profile, Recipe and Pipeline DAG"]
    SEL["Offline/Replay selects Condition Set + EvalMode (Live station locked to LIVE_ONLINE + step_hold)"]
    CFG --> SEL
  end

  subgraph STORE["Scientific Conditions Plane (Single-File SQLite v3: conditions.db & .cond.db.zst)"]
    SET["Condition Set + cond_set_cuts (LIVE_ONLINE | LATEST_RECONCILED | locked V1, V2)"]
    TYPE["Condition Type + Versioned Schema + 5-Frame SE(3) Contract"]
    TL["Disjoint-Writer Timelines (online [Station] | reconciled -> online [Offline] | staged)"]
    IOV["Validity Window ([valid_from_ns, valid_to_ns) + Lamport logical_seq + (origin_uuid, origin_seq))"]
    PAY["Inline Payload (RFC 8785 JCS json.zst or arrow.zst; authored as .cond.toml / .cond.ecsv)"]
    PROM["cond_promotions Immutable Audit & Probation/Rollback Ledger"]

    SET --> TYPE --> TL --> IOV --> PAY
    PROM --> IOV
  end

  subgraph PIPE["Runtime Pipeline & Imaging Handoff (oneTBB DAG)"]
    OVR["Tier P3 Ephemeral Override or Tier P2 Candidate Overlay (.cond.db)"]
    PROV["ConditionsProvider (P3 > P2 > P1 + CompileEffectiveTimeline / Discontinuity Barriers)"]
    SLICE["Conditions Slice (CondSlotId O(1)) -> BatchFrame -> Stages & ExposureEpochSummary"]

    OVR --> PROV --> SLICE
  end

  SEL --> SET
  SEL --> PROV
  PAY --> PROV
  IOV --> PROV
```

---

## 2. Canonical Ubiquitous Language

| Term | Canonical Meaning (Architect & User Guide) | Replaces / Disambiguates | Owner |
|---|---|---|---|
| **`StationConfigService` vs. `Muon::Conditions`** | `RCDB` vs. `CCDB` Litmus Test: `StationConfigService` & `PipelineConfig` own hardware topology, HV setpoints/safety limits, recipes, solver hyperparameters (`k_sigma`, `estimator`), and algorithm knobs (`dut_chambers`, `seed_sn_sigma`, `scorer_mode`); `Muon::Conditions` owns physical detector/environment state and as-applied hardware readout state over time. | `CampaignConfig` inside `core/conditions/`; `role="dut"` / `mcs_sigma_mm` / `ref_mesh_hv_v` inside `planar.geometry`. | `instrument/` vs. `core/` |
| **Condition Type & `chamber -> views[]`** (`condition_type`) | Open-set namespaced ID (`cond_types` + `cond_type_schemas`: `station.*`, `gas.operating_state`, `planar.*`, plugins `tpc.*`, `scint.*`). Planar detectors separate physical **`chamber`** (1 gas volume / rigid module) from **`views[]`** ($1..K$ readout electrode planes: `X, Y, U, V, PAD`). | Ambiguous `"layer"` conflating gas chambers with etched strip views; v2 underscore names (`layer_tuning_profile`, `gas_gain_env`). | `core/conditions/` + plugins |
| **Lifecycle Class** (`lifecycle_class`) | `StaticBaseline` (geometry, wiring, IMU mount, trigger coincidence logic), `CalibratedEpoch` (pedestal, trigger threshold, alignment, chamber response; governed by [ADR-029](../adr/ADR-029_calibration_lifecycle_management_certificates_and_cascade_governance.md)), `ContinuousStream` (`gas.operating_state`, `station.{attitude, extrinsics, context}` via `ContinuousStreamGate`). | Opaque `C0/C1/C2` and `ConditionCategory`. | `core/conditions/` |
| **Upgrade Class** (`upgrade_class`) | Live station blast-radius class (`Sync-2` gate): **Class U1 `hot_overlay`** (`alignment`, `chamber_response`, `pedestal`, `imu_mount` — hot-applied onto `online` with post-activation probation) vs. **Class U2 `idle_interlocked`** (`geometry`, `channel_map`, `trigger_logic`, `trigger_threshold` — requires `Idle` or `CONTROLLED_QUIESCE_NOW`, run seal, `epoch_dependencies` `0x0F` cascade, and `PROBATION`). | Blind `rsync` overwrites or infinite `PendingIdleActivation` deadlocks on 7×24 stations. | `core/` traits + `instrument/` |
| **`ConditionDocument` (`[meta] + [calibration] + [params]`)** | 3-layer contract ([ADR-028](../adr/ADR-028_canonical_condition_representation_formats_genesis_and_legacy_converter.md)): `R0` human files (**`.cond.toml`** for trees; **`ECSV 1.0` `.cond.ecsv`** for tables; **`condition_package.toml`**) ↔ `R1` `ConditionDocument` (`[meta]` authorship + optional `[calibration]` certificate persisted in `cond_validity_windows.calibration_json` + `[params]` pure functional constants) ↔ `R2` compiled runtime structs. | Vague `[data]` section name, `*_epoch_id` inside hashed payloads, `.cond.json` duplication, 2-file `meta.json + .csv` splits, and `> 2^53-1` JS truncation. | `core/conditions/` & `core/tools/legacy_convert/` |
| **Payload** (`cond_payloads`, `sha256`) | Immutable, **100% inline** SQLite `BLOB` (`<= 16 MiB`) keyed by `sha256` over uncompressed **RFC 8785 (JCS)** / Canonical ECSV **`[params]`** (`{format, condition_type, schema_id, [datatype,] params}`, excluding `[meta]` and `[calibration]` so heartbeats, `A -> B -> A` rollbacks, and fleet baselines deduplicate). | External `blobs/<ab>/` directory splits, Zstd-version-dependent hashes, and `jsoncons` `"530.0"` float drift. | `core/conditions/` |
| **Validity Window (`IOV`) & Lamport Precedence** | Half-open `[valid_from_ns, valid_to_ns)` row identified globally by `(origin_db_uuid, origin_seq)` and ordered across replicas by Lamport **`(logical_seq, origin_db_uuid, origin_seq)`** (with `is_revert_to_parent` tombstones). Local `commit_seq` is strictly the local replica sync cursor. | Single-node `AUTOINCREMENT` PK collisions, redundant `window_uid` hashes, and `ORDER BY valid_from_ns DESC` nested-interval bugs. | `core/conditions/` |
| **Timeline** (`cond_timelines`) | Disjoint-writer append-only histories: **`online`** (`since_stream`, written **solely** by live station), **`reconciled`** (`overlay_bounded`, parent `online`, written **solely** by offline `promote`), and **`staged`** (station canary/QC quarantine). | HEP `"Tag"` (`"default"` vs. `"internal"` split-brain), overloaded `"online_causal"`, and multi-writer sync conflicts. | `core/conditions/` |
| **Condition Set** (`cond_sets`, `cond_set_cuts`) | Whole-instrument map (`condition_type -> timeline`) + optional relational vector cut `cond_set_cuts(origin_db_uuid -> max_origin_seq)` when `locked = 1` (e.g. `SHENTIE_2026_V2`). Floating built-ins: `LIVE_ONLINE` and `LATEST_RECONCILED`. | HEP `"GlobalTag"` and non-portable scalar `as_of_commit_seq` locks. | `core/conditions/` |
| **`ConditionsEvalMode`** | Orthogonal time-sampling rule: **`step_hold`** ($t_0 \le t$) vs. **`bracketed_interp`** (bounded $[t_0, t_1)$ interpolation across discontinuity-checked point-sample knots). | Coupled 3-enum `online_causal | reconciled_step | offline_bracketed`. | `core/conditions/` |
| **Three Precedence Tiers (`P3 > P2 > P1`)** | `Tier P3` Ephemeral Override (`CLI --override` > `TOML`) > `Tier P2` Candidate Overlay (`trial.cond.db`) > `Tier P1` Base Store (`conditions.db` | `.cond.db.zst` | `condition_package.toml`), else Fail-Fast. | Confusing 7 fractional levels (`4, 3, 2.5, 2, 1.5, 1, 0`) colliding with `L0..L3` acronyms. | `core/conditions/` |
| **Single-File Portable / Upgrade Bundle (`.cond.db.zst`) & Sync Tiers (`Sync-0..Sync-3`)** | Zstd-compressed single-file SQLite v3 DB (`cond_bundle_meta` preconditions), usable identically as run-dir sidecar, `.mcap` `seg_000` attachment, `Sync-2` live upgrade package (with post-activation probation & LKG auto-revert), and `Sync-3` fleet delta sync (`ATTACH DATABASE`). | Bespoke `.cond.zst` archive wire codecs and 78 GiB/yr 1-minute `.mcap` duplicate attachments. | `core/` (`Sync-0–Sync-1`), `instrument/` (`Sync-2`), fleet (`Sync-3`) |
| **Physical `SE(3)` Coordinate Chain** | Explicit right-handed chain `planar.chamber_c -> detector_local (mm) -> local_level (Zenith +Z = -g, via station.imu_mount + station.attitude) -> site_metric (m, via station.extrinsics) -> wgs84_enu (m)` with unit quaternion `q_xyzw` and intrinsic-only `planar.geometry`. | Mixed `mm`/`m` units, Euler order ambiguity, missing inclinometer mount transform, and `site_rotation_deg` inside `DetectorGeometry`. | `contracts/` & `core/` |
| **4-Layer `muon.provenance.v1` & `ExposureEpochSummary`** | Layered lineage (`L0_acquisition` → `L1_preprocess` → `L2_recon` → `L3_imaging` recording both `ConditionsReceipt` and hashed algorithm configs) + epoch-segmented `exposure_epochs` table (`valid_live_seconds`, `daq_deadtime_seconds`, pose, technology-pluggable `IAcceptanceModel`). | Fake 10%–33% muography density anomalies, dead-strip streaks, and lost algorithm settings on downstream files. | `core/` (`edm`, `qc`, `io`, `cli`) & `study/` |
| **`ConditionsInspector` & `ConditionsEditor`** | Shared C++17 viewer/diff/editor ([ADR-027](../adr/ADR-027_conditions_history_viewer_semantic_diff_and_offline_editor.md)) backed by `CompileEffectiveTimeline` and `patch.toml` (`checkout -> plan -> apply-overlay -> promote`) across 8 `muon-pipe conditions` verbs, `muonctl`, and `/operator/`, `/workbench/`, `/lab/`. | Raw `sqlite3` SQL edits, hex SHA-256 dumps, and static `ConditionsProfileStudioPane.tsx` mocks. | `core/`, `instrument/`, `ui/` |
