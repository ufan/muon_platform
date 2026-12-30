# Generalized 3-Stage Calibration–Tuning Closure Architecture, Overnight Golden Run 2 Archival & Slow-Control Staleness Forensics

Date: 2026-12-30  
Mode: `Mode B + Mode C + Mode D` (architectural generalization + empirical scratch verification + overnight 7-hour hardware soak FMEA)  
Scope: `core/calibration/`, `core/recon/`, `core/conditions/`, `instrument/` (`muon-stationd`, `SafetySupervisorService`, `BackboneDomainServer`), `platform/tools/qual/commission_detector.py`, and `shentie-device-4` Golden Run 1 & Overnight Golden Run 2 archives.

---

## 1. Generalized 3-Stage Calibration–Tuning Closure (`Seed-Calibrate → Parameter-Tune → Polish-Calibrate`)

### 1.1 Coupled Block-Coordinate Formulation
Across detector hardware commissioning, electronic preprocessing, spatial track reconstruction, and autonomous drift maintenance, parameters partition into two coupled subspaces:
1. **Metrological Calibration State $\theta_{\text{cal}}$ (`CalibratedEpoch`)**: Unit- and epoch-specific zero-points, bad-channel masks, comparator DAC tables, rigid-body chamber `SE(2)/SE(3)` alignment, and station attitude extrinsics estimated under a fixed measurement operator.
2. **Structural / Operating / Response Hyperparameters $\theta_{\text{tune}}$ (`Tuning / Policy`)**: Front-end dynamic range $F$, per-layer mesh HV $V_{\text{mesh},l}$, threshold multiplier $k_\sigma$, dynamic cosmic hot-strip quarantine mask, logarithmic charge-sharing cutoff `log_w0`, studentized uncertainty scales `pos_sigma_scale` / `drift_broadening`, and track working-point cuts — all of which alter the **measurement operator $y(\theta_{\text{tune}})$** or **Fisher covariance weights $W(\theta_{\text{tune}}) = \Sigma^{-1}(\theta_{\text{tune}})$**.

Because unbiased estimation of $\theta_{\text{tune}}$ requires removing zero-order coarse bias first ($\theta_{\text{cal}}^{(0)}$), while updating $\theta_{\text{tune}} \to \theta_{\text{tune}}^*$ shifts the optimal $\hat\theta_{\text{cal}}(\theta_{\text{tune}}^*)$, open-loop two-step `Calibrate → Tune` systematically leaves residual first-order bias or dangling provenance hashes. A **3-Stage Sandwich Closure (`Stage I: Seed-Calibrate` → `Stage II: Parameter-Tune` → `Stage III: Polish-Calibrate & Acyclic Certificate Closure`, bounded at $K_{\max} = 2$ cycles)** reaches the statistical fixed point because the local operator Jacobian contraction factor after zero-order alignment/pedestal removal is $\rho \ll 0.05$.

### 1.2 Real-Data Empirical Verification & Two Latent Defects Exposed (`TD-QUAL-26`, `TD-QUAL-27`)

Multi-step trajectories (`Step 0 .. Step 5`) were evaluated on two real `shentie-device-4` datasets:
- **Dataset A (Large Initial Misalignment)**: 35 stratified raw `.dat` slices (`82,242` events, `21,635` tight 3D tracks, $F = 15$, initial mechanical offset `dx1 ≈ +0.91 mm`).
- **Dataset B (`L1.5` Optimized Working Point)**: 4 raw `.mcap` segments from Golden Run 1 (`20,562` events, $F^* = 30$, `HV* = 875 / 880 / 865 V`).

| Step | Dataset A `dx1` (`mm`) / `dphi1` (`mrad`) | Dataset A `pos_sigma_scale` (`L0,L1,L2`) | Dataset A `rmse_p90` (`mm`) / `chi2_med` | Dataset B `dx1` (`mm`) / `pull_mad_sigma` Range | `ADR-029` `response → active align` SHA Match |
|---|---|---|---|---|---|
| **`Step 0` Uncalibrated (Pedestal Only)** | `0.0000` / `0.000` | `1.000, 1.000, 1.000` | `0.8306` / `1.082` | `0.0000` / `[0.758, 0.767]` (`WARN < 0.80`) | N/A |
| **`Step 1` Seed `Align(0)`** | `+0.9094` / `+0.787` | `1.000, 1.000, 1.000` | `0.7898` / `1.313` | `+0.8865` / `[0.758, 0.767]` (`WARN < 0.80`) | N/A |
| **`Step 2` Open-Loop `Tune` (`--no-align-polish`)** | `+0.9094` (stale kernel center) | `0.989, 0.986, 0.987` | `0.7876` / `1.358` | `+0.8865` / `[0.875, 1.130]` (`PASS`) | `TRUE` (unpolished geometry) |
| **`Step 3` Current `TD-QUAL-20` (`Tune` + Post-Polish `Align`)** | **`+0.9423` (`+32.9 µm`)** / **`+0.946` (`+0.159 mrad`)** | `0.989, 0.986, 0.987` | **`0.7871`** / `1.346` | **`+0.9200` (`+33.5 µm`)** / `[0.877, 1.119]` (`chi2_med = 1.378` vs `1.386`) | **`FALSE` (`TD-QUAL-27` DAG inversion)** |
| **`Step 4` Variance & Certificate Refresh on `Align(*)`** | `+0.9423` / `+0.946` | **`0.995, 0.990, 0.992`** (`|\Delta| \le 0.006`) | `0.7885` / `1.337` | `+0.9200` / `[0.880, 1.123]` (`|\Delta| \le 0.005`) | **`TRUE` (Acyclic DAG)** |
| **`Step 5` Standalone `muon-pipe align` on Aligned Overlay** | **`-0.0549` (wiped `+0.997 mm`!)** | `0.995, 0.990, 0.992` | **`0.8309` (regressed!)** / `1.086` | **`-0.0531` (wiped `+0.973 mm`!)** | **`TD-QUAL-26` Overwrite Defect** |

Hardware macro-loop coupling was likewise verified on `c1_gain_snr.json`: tuning ADAS1128 `adc_gain_code` from $F = 15$ to $F^* = 30$ shifts median `0x0F` pedestal noise $\sigma_{\text{ped,med}}$ from `608.2 LSB` to `323.1 LSB` (`-46.9%`), proving that re-calibrating `0x0F` pedestals and `0x04` thresholds after locking $(F^*, V_{\text{mesh},l}^*)$ is mandatory (otherwise thresholds remain `1.88×` too high, equivalent to `~6.1σ`).

#### Exposed Defects Registered in Ledger
1. **`TD-QUAL-26` (`P1`, `core/recon` + `core/calibration`)**: In [`core/recon/src/planar/planar_space_point_builder.cc`](../../../core/recon/src/planar/planar_space_point_builder.cc), `alignment_mode = "base_survey_only"` evaluates `apply_align = (alignment_mode_ != "off")` (`true`), while `PlanarEffectiveGeometry` already folds the active `planar.alignment` into chamber coordinates. Running standalone `muon-pipe align` on a store/overlay with an existing non-zero `planar.alignment` therefore solves a relative residual increment (`-0.055 mm`) and writes it back as an absolute `planar.alignment`, wiping out the `+0.942 mm` alignment.
   - *Fix*: Make `"base_survey_only"` strip `planar.alignment` offsets/rotations (true nominal mechanical survey base), and make `AlignmentCalibrator` default to seeded $\text{SE}(2)\times\mathbb{R}_z$ composition (`ComposeTwoPassAlignment`) whenever an active `planar.alignment` is present (with `--from-base-survey` for cold start), guaranteeing idempotency across repeated `muon-pipe align` runs.
2. **`TD-QUAL-27` (`P1`, `core/calibration`)**: In [`core/calibration/src/chamber_response_tuner.cc`](../../../core/calibration/src/chamber_response_tuner.cc), `T5` writes `planar.chamber_response` (recording `upstream_conditions["planar.alignment"] = sha256(Align_0)`) *before* executing the post-tune alignment polish that overwrites `planar.alignment` with `sha256(Align_*)` in the same candidate overlay, leaving a dangling/superseded `upstream_conditions` SHA-256.
   - *Fix*: Solve and stage `Align(*)` **first** using in-memory `Response(1)`, refresh LOO studentized pull `pos_sigma_scale` when $\max(|\Delta x|, |\Delta y|) > 25\,\mu\text{m}$ or $|\Delta d\phi| > 0.10\text{ mrad}$, and commit `Response(*)` **second** referencing `sha256(Align(*))` (`planar.geometry → planar.alignment* → planar.chamber_response*`), extending [`ADR-029`](../adr/ADR-029_calibration_lifecycle_management_certificates_and_cascade_governance.md).

### 1.3 Four-Domain System Closure Taxonomy

| Domain | Scope & Entrypoints | `Stage I`: Seed-Calibrate ($\theta_{\text{cal}}^{(0)}$) | `Stage II`: Parameter-Tune ($\theta_{\text{tune}}^*$) | `Stage III`: Polish-Calibrate & Closure ($\theta_{\text{cal}}^*$) |
|---|---|---|---|---|
| **D1: Spatial Geometry ↔ Chamber Response** | `core/calibration` (`muon-pipe tune`, `AutoRecalibrator`) | Coarse-to-fine `Align(0)` on nominal response | `T1..T4` 3-Zone aperture, Tag-and-Probe eff, `Q_mpv → log_w0`, initial `pos_sigma_scale` | Seeded `Align(*)` committed first → conditional LOO variance refresh → `Response(*)` committed with `sha256(Align(*))` |
| **D2: `0x0F` Pedestal ↔ Cosmic Hot-Strip Mask & `0x04` Threshold** | `core/calibration` + `daq` (`calibrate`, `qc --emit-hot-mask`, `build-thresholds --hot-mask`) | Short `0x0F` dark baseline $(\mu_i,\sigma_i)$ & static dead/open-bond mask | S-Curve `(k_sigma*, fired_strips*)` + HV-on cosmic `StripHealthQc` intermittent hot-strip discovery | High-stats `>=3,000`-frame `0x0F` pedestal + `build-thresholds --hot-mask` compiling `0x004000` mask words into `0x04` RAM & active strip acceptance mask |
| **D3: `L1.5` Multi-Parameter Hardware Commissioning Macro-Loop** | [`platform/tools/qual/commission_detector.py`](../../tools/qual/commission_detector.py) (`C0..C5`) | `C0` snapshot + coarse `0x0F` noise-wall threshold seed $k_{\text{init}}$ | `C1` gain $F^*$ → `C2` HV safety ceiling $V_{\text{safe,max},l}$ → `C3` `0x81=2` HV plateau $V_{\text{mesh},l}^*$ → `C4` S-Curve $k_\sigma^*$ | Locked-state `(F*, V_mesh,l*, k_sigma*)` Domain-D2 fine pedestal/threshold calibration + `C5` Domain-D1 closure |
| **D4: Autonomous Online / Archive Drift Maintenance** | `AutoRecalibrator` + `muon-stationd` (`ADR-029` `PROBATION`) | Attitude `station_extrinsics` / `0x0F` refresh / seeded `Align(0)` | Gas-density ($T/P$) `Q_mpv → log_w0` & `pos_sigma_scale` adaptation on `>=300` core tracks | Acyclic Domain-D1 polish into isolated overlay, gated by Pareto `is_better_qc` & post-activation `PROBATION` watchdog |

---

## 2. Overnight Golden Run 2 Archival Summary (`shentie-device-4`)

Deployed latest `main` stack (`contracts:b66a0a7`, `backbone:96dc4ba`, `core:8d5b143`, `daq:0da1e54`, `gateway:fc3da19`, `instrument:edbbe74`, `ui:9b42201`) to `shentie-device-4:/home/muon/muon-bench` and executed Overnight Golden Run 2 at the identical `L1.5`-locked working point (`F* = 30`, `HV* = 875 / 880 / 865 / 975 V`, `k_sigma* = 3.25`, `fired_strips = 2`, `trigger_layers = 3`, `15.0 sccm` continuous gas):

- **`dataset_id` / `run_id`**: `shentie-device-4-20261229-run2-7h-overnight-F30-k3p25` (`longrun-20261229-run2-overnight-F30-k3p25`)
- **Acquisition Window**: `2026-12-29T23:32:43+08:00` → `2026-12-30T06:32:49+08:00` (**`7.002 h`**)
- **Sealed Locations (`0444` files / `0555` dirs, `64/64` SHA-256 verified, `58/58` `.mcap` headers & footers verified, `375.82 MiB`)**:
  - Bench host: `shentie-device-4:/home/muon/muon-bench/data/longrun_20261229_run2_overnight/`
  - Workstation mirror: `testdata/scratch/golden_shentie4_20261229_run2_7h/longrun_20261229_run2_overnight/` (preserved alongside Daytime `7.041 h` Golden Run 1 `testdata/scratch/golden_shentie4_20261229_run1_7h/longrun_20261229_opt/`)
- **Online Physics & Readout Totals**: `438,689` valid frames (`0` CRC errors, `0` framing errors, `0` dropped frames across the first `6h 59m`), `145,970` events, **`113,503` tight 3D tracks**, `Muon::Qc = SCIENCE_READY (12/12 PASS)`.

---

## 3. Forensic Root Cause & 4-Part Fix for the `06:32:47` Slow-Control Staleness Interlock (`TD-QUAL-28`)

### 3.1 Root Cause Timeline (`instrument_journal.db` + `telem_rollup_1m` + `journalctl`)
At `2026-12-30 06:32:22–06:33:02+08:00`, Ubuntu systemd executed `apt-daily-upgrade.service` (`unattended-upgrade` + `packagekit.service`, `18.59 s` CPU/disk burst). All physical hardware sensors remained 100% nominal (`HV = 880.1 / 886.5 / 870.7 / 982.9 V`, dark currents `0.3–8.7 nA`, `0` trips; `Gas = 15.00 sccm`; `Box T = 26.50 °C`, `RH = 14.45%`, dewpoint `-2.73 °C`). However:
1. **Single-Thread Serial Domain + SQLite Tick Loop**: [`instrument/src/station_host.cc`](../../../instrument/src/station_host.cc) (`TickAll`) ticks all 8 slow-control domains (including optional TCP domains on `192.168.0.7:1330/1331`) and `telem_historian->PollOnce()` (SQLite disk I/O) sequentially on one thread, while `HvDomainServer::TickOnce` ([`instrument/domains/src/backbone_domain_server.cc`](../../../instrument/domains/src/backbone_domain_server.cc)) also performs a synchronous `PollRemoteLocalEnv()` RPC before stepping `HvController` on dedicated `/dev/ttyS0`.
2. **Wall-Clock Age vs. Tick Starvation Misclassification**: In [`instrument/src/station_core_host.cc`](../../../instrument/src/station_core_host.cc) (`TypedPollSlot::ExportInto`), `HvService.GetStatus` returned the cached snapshot (`dto.ok = true`, `v.age_s ≈ 0`), and `|now_utc_ns - last_observed_utc_ns|` briefly exceeded `default_max_age_s + max_clock_skew_s = 5.0 + 2.0 = 7.0 s` ([`instrument/config/shentie_device_4/station_topology.toml`](../../../instrument/config/shentie_device_4/station_topology.toml)) at `06:32:47.781+08:00` (`journal_seq = 52`) before recovering `2.481 s` later at `06:32:50.262+08:00` (`journal_seq = 54`).
3. **Zero Two-Stage Grace on Transient Staleness**: [`instrument/src/safety_supervisor_service.cc`](../../../instrument/src/safety_supervisor_service.cc) immediately escalated the `2.48 s` `required_hv_stale` transient into `SAFETY_STATE_INTERLOCKED` (`journal_seq = 53`), cleanly sealing DAQ at `06:32:49.870+08:00` and ramping HV to `0 V` while **`TD-QUAL-22` preserved `15.0 sccm` continuous gas flow uninterrupted**.

### 3.2 Mandatory 4-Part Architectural Remediation (`TD-QUAL-28`)
1. **Per-Physical-Bus Worker Threads & Async Historian**: Isolate `StationHost` slow-control loops onto one worker per physical bus (`bus_hv_rtu`, `bus_mfc_rtu`, `bus_usrio_rtu`, `bus_box_tcp`, `bus_ext_tcp`), decouple `telem_historian` SQLite writes onto an async background thread, and feed `HvController` local box temperature/RH via an atomic LVC cache rather than a blocking RPC inside `TickOnce`.
2. **Monotonic Hardware-Sample Age Tracking**: Track last physical Modbus read `mono_ns` in `TypedPollSlot` (immune to NTP wall-clock jumps) and report distinct `rpc_unreachable`, `hardware_sample_stale_<N>s`, and `clock_skew_exceeded` reasons.
3. **Two-Stage Staleness Supervision (`stale_warn_s` → `stale_interlock_s`)**: Keep physical hazards (`hv_channel_tripped`, `overtemp`, `condensation`, `overpressure`) at **0 ms immediate `SAFETY_STATE_INTERLOCKED`**, while splitting `required_*_stale` into a non-disruptive `HEALTH_DEGRADED` warning (`stale_warn_s = 10.0 s`, auto-clearing on recovery) and a sustained loss-of-visibility cutoff (`stale_interlock_s = 30.0 s`).
4. **Industrial IPC Host Jitter Guard**: Warn in `benchctl diagnose` when `apt-daily-upgrade.timer` / `unattended-upgrades` is active on live `fx3` DAQ hosts, and set `Nice=-5` / `IOSchedulingClass=best-effort` (`IOSchedulingPriority=2`) in [`platform/templates/systemd/`](../../templates/systemd/).
