# Conditions Framework Use Cases & Practical User Guide

Status: current (confirmed 2026-12-22; companion architectural scenario reference and user/developer cookbook for [ADR-026](../adr/ADR-026_unified_conditions_architecture_iov_and_precedence.md), [ADR-027](../adr/ADR-027_conditions_history_viewer_semantic_diff_and_offline_editor.md), [ADR-028](../adr/ADR-028_canonical_condition_representation_formats_genesis_and_legacy_converter.md), [ADR-029](../adr/ADR-029_calibration_lifecycle_management_certificates_and_cascade_governance.md), [conditions_glossary.md](conditions_glossary.md), and [core/docs/conditions.md](../../../core/docs/conditions.md)).

This document serves both **System Architects** (end-to-end flows, cross-module boundaries, and Sync Tiers `Sync-0..Sync-3`) and **Analysts / Operators / External `MuonCore` Toolkit Developers** (copy-pasteable CLI, `.cond.toml` / `.cond.ecsv` / `patch.toml`, and C++17 plugin recipes).

---

## 0. Quick Decision Map & Uniform 8-Verb CLI Reference

```mermaid
flowchart TD
  Q1{"What are you trying to do?"}
  Q1 -- "Day-0 init conditions.db, author .cond.toml/.cond.ecsv, or convert legacy/config/" --> UC0["UC-00: Day-0 Genesis, Canonical Formats & Legacy Converter (ADR-028)"]
  Q1 -- "Quick 1-run 'what-if' check (Tier P3 Ephemeral Override)" --> UC1["UC-01: Ephemeral Override (--override / TOML)"]
  Q1 -- "Compare Calibration Method A vs B across many runs -> Promote" --> UC2["UC-02: Tier P2 Candidate Overlay (.cond.db) -> Tier P1 Promote"]
  Q1 -- "Operate 7x24 station (1970-RTC cold boot, TBM backfill, revert)" --> UC3["UC-03: 7x24 Field Timeline, Cold-Boot & Backfill Lifecycle"]
  Q1 -- "Deploy alignment (U1) or channel_map (U2) to a running/sold station" --> UC4["UC-04: Station Upgrade (Controlled Quiesce & Probation Auto-Revert)"]
  Q1 -- "Run standalone lab desktop (P2) or OEM SDK (P3) without server" --> UC5["UC-05: Local Sync-0+Sync-1 Desktop & OEM Workflow"]
  Q1 -- "Reprocess 10,000 files on HPC NFS/Lustre or legacy UTC+8 .dat" --> UC6["UC-06: HPC 0555 Read-Only Batch & Ingress Time-Manifest"]
  Q1 -- "Standalone MuonCore SDK, .edm stage-resume, or custom .so plugin" --> UC7["UC-07: Standalone MuonCore Toolkit & Custom Detector Plugin"]
  Q1 -- "Inspect history swimlanes, semantic diffs, edit IOVs, compose Condition Sets" --> UC8["UC-08: History Viewer, Semantic Diff & patch.toml Editor (ADR-027)"]
  Q1 -- "Normalize Target vs Open-Sky runs for 2D/3D Muography Imaging" --> UC9["UC-09: ExposureEpochSummary & Masked Acceptance Normalization"]
```

### Uniform `muon-pipe conditions` Verbs (8 Orthogonal Subcommands)

| Verb | Purpose | Standard Flags |
|---|---|---|
| **`init`** | Day-0 create single-file `conditions.db` from a canonical detector package | `--package <dir>`, `--station-id`, `--serial`, `--out <db_dir>` |
| **`inspect`** | Effective timeline swimlanes, audit log, point-in-time slice, or `--explain` binding receipt | `--db <path>`, `[--overlay <file>]`, `[--bind <k=v>]`, `--condition-set`, `--timeline`, `--log`, `--explain` |
| **`diff`** | Codec-driven semantic diff between two Condition Sets or two Payload hashes | `--db <path>`, `[--overlay <file>]`, `--lhs-set`, `--rhs-set`, `--from-utc`, `--to-utc`, `--layer` |
| **`checkout`** | Export human-editable `.cond.toml` + `.cond.ecsv` + starter `patch.toml` | `--db <path>`, `--types <csv>`, `--from-utc`, `--to-utc`, `--out <work_dir>` |
| **`plan`** | Zero-write dry-run diff & `epoch_dependencies` check for a `patch.toml` | `--db <path>`, `--spec <patch.toml>` |
| **`apply-overlay`** | Compile `patch.toml` (edits + `[condition_set]`) into a single-file `trial.cond.db` | `--db <path>`, `--spec <patch.toml>`, `--out <trial.cond.db>` |
| **`promote`** | 5-gate atomic commit of `trial.cond.db` (or `--revert <promotion_id>`) into `--db` | `--overlay <trial.cond.db>`, `--db <path>`, `--qc-report <qc.json>`, `--author`, `--reason`, `[--lock-set <NAME>]` |
| **`pack`** | Export/import single-file `.cond.db.zst` (`backup`, `upgrade`, `seed`, `import-mcap`) | `--mode <backup\|upgrade\|seed\|import-mcap>`, `--db <path>`, `--out <path>` |

---

## UC-00: Day-0 `conditions.db` Genesis, Canonical Formats & Legacy Conversion (`ADR-028`)

### Example 1: Human-Editable Hierarchical Payload (`planar.geometry.cond.toml` — Pure Mechanical `chamber -> views[]`)

```toml
# Factory optical survey — 3-chamber (6-view X/Y) 400x400 mm planar Micromegas tracker
format = "muon.condition.v1"
condition_type = "planar.geometry"
schema_id = "planar.geometry.v1"

[meta]
detector_model = "mm-planar-3c6v-400"
author = "J. Zhang"
created_utc = "2026-12-22T08:00:00Z"   # RFC 3339 Z string (safe across C++, Python & JS <= 2^53-1)
pedigree = "COMMISSIONED"
label = "factory-optical-revA"
description = "Laser tracker bench survey (±0.15 mm); HV/gain refs live in planar.chamber_response"

[params]
frame_id = "detector_local"

[[params.chambers]]
chamber = 0
z_mm = 0.0                # Chamber-0 center defines detector_local origin
drift_gap_mm = 5.0
views = [
  { view = "X", kind = "strip_1d", z_offset_mm = 0.00, angle_deg = 0.0,  n_channels = 384, pitch_mm = 1.067, offset_mm = -204.864 },
  { view = "Y", kind = "strip_1d", z_offset_mm = 0.08, angle_deg = 90.0, n_channels = 384, pitch_mm = 1.067, offset_mm = -204.864 },
]
```

### Example 2: Single-File Tabular Payload (`planar.channel_map.cond.ecsv` — Symmetric `[meta]` + `[params]`)

```csv
# %ECSV 1.0
# ---
# {
#   "datatype": [
#     {"name": "adm", "datatype": "uint8"},
#     {"name": "chip", "datatype": "uint8"},
#     {"name": "ch", "datatype": "uint8"},
#     {"name": "mux_idx", "datatype": "uint8"},
#     {"name": "connected", "datatype": "bool"},
#     {"name": "chamber", "datatype": "int8"},
#     {"name": "view", "datatype": "string"},
#     {"name": "channel_idx", "datatype": "int16"}
#   ],
#   "meta": {
#     "format": "muon.condition.v1",
#     "condition_type": "planar.channel_map",
#     "schema_id": "planar.channel_map.v1",
#     "meta": {
#       "author": "J. Zhang",
#       "created_utc": "2026-12-22T08:00:00Z",
#       "detector_model": "mm-planar-3c6v-400",
#       "pedigree": "COMMISSIONED",
#       "label": "mm3c6v-adm6x3-revA"
#     },
#     "params": {
#       "adm_count": 3,
#       "chips_per_adm_list": [6, 6, 6],
#       "channels_per_chip": 128,
#       "adc_fc_per_lsb": [0.004759, 0.004759, 0.004759]
#     }
#   }
# }
adm,chip,ch,mux_idx,connected,chamber,view,channel_idx
0,0,0,0,true,0,X,0
0,0,1,0,true,0,X,1
```

### Example 3: Parametric Package (`condition_package.toml`) & Standalone Legacy Conversion

```toml
[package]
package_id = "custom_4chamber_bench"
detector_model = "mm-mixed-4chamber"
author = "Lab Commissioning"

# BaselineGenerator expands & cross-validates geometry + channel_map + t=0 nominal station/gas baselines
[generator.planar]
z_chambers_mm = [0.0, 140.0, 280.0, 420.0]
variants      = ["1.0x384", "0.4x384", "1.0x384", "1.0x384"]
euler_intrinsic_zyx_deg = [0.0, 0.0, 0.0]   # Compiles to canonical unit quaternion q_xyzw
wiring = [
  { adm = 0, chips = [0, 2], chamber = 0, view = "X", polarity = "direct" },
  { adm = 0, chips = [3, 5], chamber = 0, view = "Y", polarity = "inverted" },
]
```

```bash
# 1. Initialize a brand-new station conditions.db from a shipped canonical detector package
muon-pipe conditions init \
  --package /usr/share/muon_core/detectors/mm_shentie_6p_400 \
  --station-id shentie-dev6 \
  --serial MM-2026-06 \
  --out /var/lib/muon/conditions

# 2. One-time conversion of historical legacy/config/<site> via standalone utility (core runtime is canonical-only)
muon-legacy-convert \
  --from legacy/config/shentie \
  --out ./configs/shentie_canonical_pkg

# Use directly in :memory: (zero DB setup) OR initialize an archive conditions.db:
muon-pipe run -i ./old_run.dat --conditions-package ./configs/shentie_canonical_pkg --tz-offset-hours 8 -o tracks.edm
muon-pipe conditions init --package ./configs/shentie_canonical_pkg --station-id shentie-dev2 --out /data/muon/shentie/device_2/conditions
```

---

## UC-01: Quick Forensic "What-If" Check & Explicit Per-Type Mixing (`[conditions.bindings]` / `--bind`)

`--db` is opened `SQLITE_OPEN_READONLY`. Precedence (`P3 > P2 > P1`) resolves **independently per `condition_type`**, and analysts can mix specific Condition Types across Condition Sets, Timelines, sparse Overlays, or local files explicitly without building a monolithic set first—while previewing the exact **Effective Conditions Resolution Receipt** via `inspect --explain` before processing events:

```toml
# analysis_job.toml — Clean 3-section split: [conditions.{sources, defaults, bindings}]
[conditions.sources]
# Sole inventory of physical paths/URIs (edit ONLY here when moving jobs across laptop / server / HPC):
base       = { db   = "/data/muon/shentie/device_2/conditions.db" }     # Tier P1 authoritative store
calib_B    = { db   = "/tmp/scratch/trial_methodB.cond.db" }            # Tier P2 candidate overlay DB
survey_try = { db   = "/tmp/scratch/survey_branch.cond.db" }            # Tier P2 candidate overlay DB
tight_cuts = { file = "./tight_cuts.cond.toml" }                        # Tier P3 static single-payload file

[conditions.defaults]
# Inherited defaults using the exact same keys as [conditions.bindings] (omit source/set for strict explicit mode):
source    = "base"
set       = "SHENTIE_DEV2_2026_V1"
eval_mode = "bracketed_interp"   # default for interpolable types; discrete types stay step_hold

[conditions.bindings]
# Pure logical per-type routing & eval_mode overrides:
"planar.pedestal"     = { source = "calib_B",    timeline = "reconciled", max_interp_gap_s = 43200 }
"planar.alignment"    = { source = "base",       set = "SHENTIE_DEV2_2026_V2" }
"station.extrinsics"  = { source = "survey_try", timeline = "laser_survey_2026", eval_mode = "step_hold" }  # discrete moves: force step_hold
"planar.chamber_response" = { source = "tight_cuts" }
```

```bash
# Preview the exact per-type winning Tier, Source Alias, Set/Timeline, Window Count & SHA-256s in < 5 ms:
muon-pipe conditions inspect --explain --config ./analysis_job.toml \
  --from-utc "2026-05-10T00:00:00Z" --to-utc "2026-05-11T00:00:00Z"

# Or ad-hoc CLI mixing (`--source <alias>=<db>` + `--bind <type>=<alias>:<set|timeline>/<name>`):
muon-pipe run \
  -i /data/muon/shentie/device_2/run/142/seg_000.mcap \
  --db /data/muon/shentie/device_2/conditions.db \
  --condition-set LATEST_RECONCILED \
  --bind planar.alignment=base:set/SHENTIE_DEV2_2026_V1 \
  --override-pose 0.0,-15.0,0.6 \
  -o /tmp/scratch/run142_yaw_test.edm
```

---

## UC-02: Iterative Multi-Method Calibration R&D → Audited Promotion (`Tier P2` → `Tier P1`)

Candidate Overlays (`trial_methodB.cond.db`) are **single-file SQLite v3 databases** merged on read over the `READONLY` base `--db`. Discarding failed trials (`rm -f trial_methodA.cond.db`) leaves **zero bytes** in `conditions.db`:

```bash
# 1. Solve multi-epoch calibrations into a single-file Candidate Overlay (.cond.db)
for base_mcap in /data/muon/shentie/device_2/baseline/*.mcap; do
  muon-pipe extract -i "$base_mcap" \
    --db /data/muon/shentie/device_2/conditions \
    --estimator guo_lm_3x3 \
    --out-candidate /tmp/scratch/trial_methodB.cond.db
done

muon-pipe align -i /data/muon/shentie/device_2/cosmic_cal_run \
  --db /data/muon/shentie/device_2/conditions \
  --overlay /tmp/scratch/trial_methodB.cond.db \
  --valid-from-utc "2026-05-01T00:00:00Z" \
  --out-candidate /tmp/scratch/trial_methodB.cond.db

# 2. Score Method B with Muon::Qc (authoritative DB untouched)
muon-pipe qc -r /data/muon/shentie/device_2/run/100_to_150 \
  --db /data/muon/shentie/device_2/conditions \
  --overlay /tmp/scratch/trial_methodB.cond.db \
  --profile tunnel_quiet --fail-on-warn \
  -o /tmp/scratch/methodB_qc.json

# 3. Promote winner into `reconciled` and freeze relational vector cut SHENTIE_DEV2_2026_V2
muon-pipe conditions promote \
  --overlay /tmp/scratch/trial_methodB.cond.db \
  --db /data/muon/shentie/device_2/conditions \
  --qc-report /tmp/scratch/methodB_qc.json \
  --author "J. Zhang" \
  --reason "Promote May burst-guarded pedestals + epoch-3 alignment" \
  --lock-set SHENTIE_DEV2_2026_V2
```

---

## UC-03: 7×24 Field Timeline, Cold-Boot Offset & Reverting an Erroneous Promotion

- **Live parity:** `muon_online_pipe` runs invariant `(LIVE_ONLINE, step_hold, kLiveWalWatch)`. `pedestal_calib` stages candidates in `work_dir` and commits `(planar.pedestal, planar.trigger_threshold)` to `online` **only after `canary_verify` passes**.
- **1970-RTC Cold Boot:** `OpenSession()` sets a constant `session_base_utc_ns` so 1 hour of `ContinuousStream` writes preserves exact 1:1 `30 s .. 3600 s` monotonic spacing for both writer and live reader until `chrony` records `cond_clock_anchors`.
- **Atomic Promotion Revert (including open-ended epoch promotions):**

```bash
# Atomically revert an entire promotion batch back to parent `online` (appends open/closed tombstones, no SQL DELETE)
muon-pipe conditions promote \
  --db /data/muon/shentie/device_2/conditions \
  --revert prom-20260514-ring1674 \
  --author "J. Zhang" \
  --reason "Revert mistyped Ring 1674 TBM log import"
```

---

## UC-04: Upgrading a Running or Sold Deployed Instrument (`Class U1` / `U2`, Controlled Quiesce & Probation Auto-Revert)

```mermaid
sequenceDiagram
  participant ENG as Engineer (CLI / Operator UI / Sync-3 Outbox)
  participant SYNC2 as Station Sync-2 Worker Endpoint (streaming HTTP .cond.db.zst)
  participant CORE as InstrumentCore + DAQ + OnlinePipe

  ENG->>SYNC2: Upload upgrade.cond.db.zst (Preconditions + Authority check)
  SYNC2->>SYNC2: Verify station_id, bundle_seq, expected hashes & local Codec::Compile()
  alt Class U1 (planar.alignment / planar.chamber_response)
    SYNC2->>CORE: Commit [t_now, +inf) to `online` + start PROBATION (max 300s / 200 tracks)
  else Class U2 (planar.channel_map / geometry / trigger_threshold)
    SYNC2->>CORE: CONTROLLED_QUIESCE_NOW: Pause -> seal DAQ run -> HV check -> commit U2 -> 0x0F canary -> resume + PROBATION
  end
  alt Health OK over Probation Window
    CORE->>SYNC2: MarkGood (advance LKG pointers)
  else 0 Hz blind / >10x rate storm / crash-loop
    CORE->>SYNC2: Auto-append [t_revert, +inf) -> prev_lkg_sha256 + restore LKG 0x04 DACs!
  end
```

```bash
# 1. Pack a single-file .cond.db.zst Upgrade Bundle with station/epoch preconditions
muon-pipe conditions pack \
  --mode upgrade \
  --overlay /tmp/scratch/trial_methodB.cond.db \
  --db /data/muon/shentie/device_2/conditions \
  --out /tmp/scratch/dev2_upgrade_b14.cond.db.zst

# 2. Apply to a sold or connected station (streams binary application/zstd; never blocks SafetyPreempt)
muonctl --topology /etc/muon/station_topology.toml conditions apply \
  --bundle /tmp/scratch/dev2_upgrade_b14.cond.db.zst \
  --activation-policy auto   # U1: hot + probation; U2: controlled_quiesce_now (if AUTONOMOUS) or wait_for_idle

# 3. Manual operator / local SO_PEERCRED break-glass rollback to Last Known Good
muonctl --topology /etc/muon/station_topology.toml conditions rollback --reason "Field check revert"
```

---

## UC-05 & UC-06: Lab Desktop / OEM (`Sync-0 + Sync-1`) & 1,000-Worker `0555` HPC Batch Reprocessing

```bash
# Export a finalized journal_mode=DELETE single-file snapshot (safe across 1,000 workers on chmod 0555 NFS/Lustre!)
muon-pipe conditions pack --mode backup --db /var/lib/muon/conditions --out /nfs/archive/dev2/conditions.db

# Reprocess legacy UTC+8 .dat directory on HPC (ingress time-manifest + deterministic obs_ns=0 tick unwrapping)
muon-pipe export \
  -i /nfs/archive/dev2/run/088 \
  --db /nfs/archive/dev2/conditions.db \
  --condition-set SHENTIE_DEV2_2026_V2 \
  --eval-mode bracketed_interp \
  --tz-offset-hours 8 \
  --time-manifest /nfs/archive/dev2/run_088_manifest.csv \
  --working-point mva_guarded \
  -o /scratch/jobs/run_088_tracks.arrow
```

---

## UC-07: Standalone `MuonCore` SDK, Zero-Toolset Open-Standard Inspection & Custom C++17 Plugins

```bash
# A. Standalone 1-hour .mcap reconstruction in an empty directory (hydrates embedded .cond.db.zst + /conditions/stream_deltas!)
muon-pipe run -i ./run_042/seg_000.mcap -o ./tracks.edm

# B. Inspect embedded muon.provenance.v1 lineage on any .mcap, .edm, .parquet, .arrow, or .root output:
muon-pipe inspect ./tracks.edm

# C. Zero-Muon-Toolset Inspection (pure standard sqlite3 + Python pyarrow/zstandard):
sqlite3 ./conditions.db "SELECT condition_type, epoch_id, valid_from_utc, schema_id, payload_format FROM v_online_windows;"

# Pack a single sub-hour clip (when 1-minute rotation is enabled) for standalone sharing in < 10 ms:
muon-pipe mcap pack-standalone ./run_042/seg_042.mcap -o ./shared_clip_042.mcap
```

Compiling external C++17 plugin registering a custom Condition Type against `find_package(MuonCore REQUIRED)`:

```cpp
#include "muon/component/component_registry.hh"
#include "muon/conditions/condition_codec.hh"
#include "muon/conditions/conditions_slice.hh"
#include "muon/pipeline/stage_interface.hh"

struct TpcDriftVelocity {
  double v_drift_mm_per_ns{0.052};
  double lorentz_angle_rad{0.0};
};

class TpcDriftVelocityCodec final : public muon::conditions::IConditionCodec {
 public:
  muon::conditions::ConditionTypeTraits Traits() const override {
    muon::conditions::ConditionTypeTraits t{};
    t.condition_type = "tpc.drift_velocity";
    t.lifecycle_class = muon::conditions::ConditionLifecycleClass::kCalibratedEpoch;
    t.upgrade_class = muon::conditions::ConditionUpgradeClass::kHotOverlay;
    t.encoding = muon::conditions::PayloadEncoding::kJsonTree;
    t.schema_id = "tpc.drift_velocity.v1";
    t.payload_schema = muon::component::ParamSchemaSpec::FromJsonSchema(
        R"({"type":"object","additionalProperties":false,"required":["v_drift_mm_per_ns"],"properties":{"v_drift_mm_per_ns":{"type":"number","exclusiveMinimum":0},"lorentz_angle_rad":{"type":"number"}}})");
    t.interp_semantics = muon::conditions::InterpSemantics::kPiecewiseLinear;
    t.recommended_max_age_s = 86400;
    return t;
  }

  // Bidirectional R1 ConditionDocument <-> R2 TpcDriftVelocity runtime struct (runs once per bracket)
  std::shared_ptr<const void> Compile(const muon::conditions::ConditionDocument& doc,
                                      std::string& err) const override;
  bool Decompile(const void* compiled, const muon::conditions::ConditionMeta& meta,
                 muon::conditions::ConditionDocument& out, std::string& err) const override;
};
```

---

## UC-08: History Viewer, Paginated Semantic Diff & Unified `patch.toml` Editor (`ADR-027`)

```bash
# 1. Inspect bucketed effective timeline swimlane & audit log
muon-pipe conditions inspect --db /data/muon/shentie/device_2/conditions \
  --timeline --condition-set LATEST_RECONCILED \
  --from-utc "2026-05-01T00:00:00Z" --to-utc "2026-06-01T00:00:00Z"

# 2. Paginated semantic diff between V1 and V2 (22.3 us ArrowArrayView summary + per-plane deltas)
muon-pipe conditions diff --db /data/muon/shentie/device_2/conditions \
  --lhs-set SHENTIE_DEV2_2026_V1 --rhs-set SHENTIE_DEV2_2026_V2 \
  --from-utc "2026-05-01T00:00:00Z" --to-utc "2026-06-01T00:00:00Z"

# 3. Checkout -> edit unified patch.toml (.cond.toml + .cond.ecsv) -> dry-run plan -> apply-overlay -> promote
muon-pipe conditions checkout --db /data/muon/shentie/device_2/conditions \
  --types planar.channel_map,station.extrinsics \
  --from-utc "2026-05-01T00:00:00Z" --to-utc "2026-05-15T00:00:00Z" \
  --out ./study_curate_v2/
```

Unified `./study_curate_v2/patch.toml` (edits + `[condition_set]` in one Git-tracked file):

```toml
[patch]
station_id = "shentie-dev2"
author = "J. Zhang"
reason = "Fix Week-1 ADM-2 ribbon swap, shift Ring 1674 window by -15m, and compose V2 set"

[[timelines]]
name = "laser_survey_2026"
condition_type = "station.extrinsics"
copy_from = "reconciled" # 1-hop CoW: copies < 10 KiB of reconciled overlay rows onto parent_timeline = "online"

[[edits]]
op = "put_window"
condition_type = "planar.channel_map"
timeline = "reconciled"
valid_from = "2026-05-01T00:00:00Z"
valid_to   = "2026-05-08T06:00:00Z"
payload_path = "./payloads/channel_map_adm2_fixed.cond.ecsv"
epoch_id = 2

[[edits]]
op = "revert_range"
condition_type = "station.extrinsics"
timeline = "laser_survey_2026"
valid_from = "2026-05-14T02:00:00Z"
valid_to   = "2026-05-14T04:15:00Z"

[[edits]]
op = "put_window"
condition_type = "station.extrinsics"
timeline = "laser_survey_2026"
valid_from = "2026-05-14T01:45:00Z"
valid_to   = "2026-05-14T04:00:00Z"
payload_path = "./payloads/ring_1674_extrinsics.cond.toml"

[condition_set]
name = "SHENTIE_DEV2_2026_V2"
base_set = "SHENTIE_DEV2_2026_V1"
lock_on_promote = true   # Stays unlocked inside trial_v2.cond.db; freezes cond_set_cuts on promote
description = "Week-1 ADM-2 cable fix + laser survey extrinsics"

[condition_set.members]
"station.extrinsics" = "laser_survey_2026"
"planar.channel_map" = "reconciled"
```

```bash
muon-pipe conditions plan --db /data/muon/shentie/device_2/conditions --spec ./study_curate_v2/patch.toml
muon-pipe conditions apply-overlay --db /data/muon/shentie/device_2/conditions --spec ./study_curate_v2/patch.toml --out /tmp/scratch/curate_v2.cond.db
muon-pipe conditions promote --overlay /tmp/scratch/curate_v2.cond.db --db /data/muon/shentie/device_2/conditions --qc-report /tmp/scratch/qc.json --author "J. Zhang" --reason "Promote curated V2"
```

---

## UC-09: Downstream Muography Imaging Exposure & Masked Acceptance Normalization (`COND-017`)

When computing relative transmission $R(k_x, k_y) = \Phi_{\text{target}}(k_x, k_y) / \Phi_{\text{sky}}(k_x, k_y)$ across runs separated by weeks, unlogged `Paused{MOTION, MICROPHONICS}` deadtime, `+10 V` mesh HV shifts, or newly masked dead/hot strips produce **10%–33% fake bulk rock density shifts and directional streaks**.

`muon-pipe export` automatically embeds the `exposure_epochs` summary table (and per-track `exposure_epoch_idx`), allowing 1-command strip-mask × Tag-and-Probe-efficiency × live-time acceptance normalization:

```bash
# Export tracks + epoch-segmented exposure_epochs (live-time, deadtime, EffectiveStripMask bitset, plane eff, pose)
muon-pipe export -i /data/muon/shentie/device_3/target_rings --db /data/muon/shentie/device_3/conditions \
  --condition-set SHENTIE_DEV3_2026_V2 -o ./target_tracks.arrow
muon-pipe export -i /data/muon/shentie/device_3/open_sky_ref --db /data/muon/shentie/device_3/conditions \
  --condition-set SHENTIE_DEV3_2026_V2 -o ./sky_ref_tracks.arrow
```
