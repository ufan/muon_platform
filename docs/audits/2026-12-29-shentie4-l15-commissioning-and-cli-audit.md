# L1.5 Multi-Parameter Detector Commissioning, Factory Electrical Fingerprinting & CLI Friction Audit (`shentie-device-4`)

- **Date:** 2026-12-29
- **Audit Mode:** `Mode X + Mode D` (Live Hardware Multi-Parameter Detector Commissioning Qualification + Official CLI/Script-Driven Calibration Friction Audit)
- **Target Bench:** `shentie-device-4` (`192.168.101.248`, 3-chamber `400×400 mm²` `2×(384+384)` Micromegas TBM station, `field_relative` ADAS1128 readout, consolidated Gen-1 Modbus RTU/TCP slow control)
- **Governing Standard:** [`../../governance/qualification_and_qc_standard.md`](../../governance/qualification_and_qc_standard.md) §1 & §5 (`L1.5`), [`../../tools/qual/commission_detector.py`](../../tools/qual/commission_detector.py)

---

## 1. Executive Summary

Prior to launching the `>= 6 h` flat-sky v3 cosmic-ray campaign on `shentie-device-4` (for head-to-head comparison against the Dec 24–28 4-day legacy Node-RED + `usb_app2` dataset), we designed, institutionalized, and executed a standardized 6-stage **Multi-Parameter Detector Commissioning & Factory Electrical Fingerprinting Workflow (`L1.5`: `C0`–`C5`)**, driving every hardware mutation and offline analysis step exclusively through official Muon CLIs (`muon bench`, `muonctl`, `muon-pipe`).

### Headline Outcomes

1. **Zero-Perturbation Hardware Takeover (`C0`, Method 1):** Gracefully stopped legacy `node-red.service` and transferred all 8 slow-control domains (`hv`, `gas`, `lv`, `env/internal`, `env/external`, `pose`, `vibration`, `daq`) to `muon-mbusd` + `muon-stationd --role full --mode gen1 --adopt-running` without voltage or gas transients (`HV`: `874.9 / 876.4 / 870.6 / 972.7 V` physical readback; `Gas`: `15.0 sccm`; `box_T = 29.38 °C`, `dewpoint = -1.25 °C`; `Pose`: `pitch = +0.80°`, `roll = -1.06°`).
2. **ADAS1128 Gain × SNR × Rail-Saturation Multi-Objective Optimization (`C1`):** Swept `REG0[7:0]` `adc_gain_code` $F \in \{15, 22, 30, 42\}$ (`0.00476` to `0.01333 fC/ADC`). Because detector strip capacitance dominates front-end noise, doubling full-scale charge range from `78.0 fC` ($F=15$) to `155.95 fC` ($F=30$) increased ENC by only `+7.4%` (`2.895 -> 3.110 fC`), preserved `103.4%` of baseline MIP SNR (`9.82` vs `9.50`), peaked multi-strip cluster sharing (`38.02%`) and tracking residual precision (`0.3105 mm` RMS), and collapsed single-strip `0x0000` rail saturation on reconstructed tracks (`18.64% -> 3.8–3.97%` in `C5`). Locked **`F* = 30`**.
3. **Factory HV Electrical & `0x0F` Baseline Cleanliness Fingerprint + Non-Destructive Sparking Ceiling Inference (`C2`):** Swept `mesh_top/mid/bot` across `[850..900] V` (`drift = max(mesh) + 100 V`) under a 1 Hz breakdown safety watchdog (`evaluate_hv_breakdown_hazard`). Simultaneously captured `0x0F` raw baseline runs decoded via `muon-pipe run --until decoder --tap` to measure `>5σ_MAD` non-Gaussian "dirty baseline" tail precursors:
   - `mesh_bot` (`Chamber 2`) exhibited discrete micro-discharge current spikes at `880 V` setpoint (`885.7 V` physical, `4` spikes `>50 nA`, peak `114.9 nA`) -> clamped at `<= 865 V` (`-15 V` `EXP-HV-04` derating).
   - `mesh_top` (`Chamber 0`) and `mesh_mid` (`Chamber 1`) remained sub-nanoamp quiet through `880 V`, showed clear pre-breakdown precursors at `890 V` (`895.0 / 896.5 V` physical: `I_med = 13.0 / 20.8 nA`, `mesh_mid` `0x0F` `>5σ` dirty fraction jumped `118×` to `2.24%`), and reached the `50 nA` 10-second rolling-median protective shutoff threshold at `900 V` (`70.4 nA` on `mesh_top`), triggering clean ramp-down with **zero hardware HV trips**. Inferred non-destructive ceilings $\hat{V}_{\text{spark}} \approx (895, 895, 880)\text{ V}$ -> locked safe working ceilings **`(880, 880, 865) V`**.
4. **Unbiased (`0x81 = 2`) HV Efficiency Plateau & Townsend Gas-Gain Curve (`C3`):** Swept `[850..880] V` under 2-of-3 hardware coincidence (`trigger_layers = 2`), measuring fiducial Tag-and-Probe intrinsic efficiencies and Townsend gain slopes (`4.2%–4.8% / V`, doubling $\Delta V_{2\times} \approx 14.5\text{–}16.5\text{ V}$). Decoupling per-chamber HV (`mesh_top = 875 V, mesh_mid = 880 V, mesh_bot = 865 V, drift = 975 V`) eliminated the historical `43.6%` middle-chamber efficiency bottleneck without stressing `mesh_bot`.
5. **Locked Working-Point S-Curve (`C4`) & `13/13 SCIENCE_READY` Pre-Campaign Closure (`C5`):** At `(HV* = 875/880/865/975 V, F* = 30)`, ran a 45 s `0x0F` fine pedestal + 7-point hardware threshold S-Curve (`k_sigma ∈ [2.4..4.0]`), locking **`k_sigma* = 3.25`**. A 600 s validation run (`3,432` events, `2,676` 3D tracks) closed via 2-pass `align -> tune -> align` achieved **`Muon::Qc SCIENCE_READY` (`13/13 PASS`)**:
   - `align_residual_mean = 4.1 μm`, `rmse_p50 = 0.306 mm`, `pull_mean = (+0.041, -0.005)`, `pull_mad_sigma = (0.958, 0.915)`
   - Per-chamber 2D intrinsic efficiencies: **`Ch0 = 96.24 ± 0.92%`, `Ch1 = 93.24 ± 2.16%`, `Ch2 = 93.04 ± 1.24%`**
   - Clean 3D track yield: **`~268–284 tracks/min` (`4.47–4.73 Hz`, `78.9%` purity)** — **`3.14×–3.32×` higher** than the Dec 24–28 legacy run (`85.4 tracks/min`) at `0` CRC errors.
6. **`>= 6 h` Long Cosmic Campaign Launched (`L3`):** Active under `run_id = longrun-20261229-opt-F30-k3p25` starting `2026-12-29T06:52:45Z` (`14:52:45+08:00`), continuous `15.0 sccm` gas flow verified, `900 s` MCAP segment rotation + live online `muon-piped` tracking + `muon-telemd` 10s/1m/10m SQLite rollups active.

---

## 2. Quantitative Stage Results (`C0`–`C5`)

### 2.1 `C1` — ADAS1128 `adc_gain_code` ($F$) × SNR × Saturation Matrix (`HV = 875/875/870/975 V`, `k_sigma = 3.5`)

| `F` (`REG0[7:0]`) | `fC / ADC` | Rail Headroom (`fC/strip`) | Median `σ_ped` (`ADC`) | ENC (`fC`) | `Q_2D,MPV` (`fC`) | Effective `SNR_MIP` | On-Track Clip Fraction | Multi-Strip Fraction | Residual RMS (`mm`) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `15` (legacy default) | `0.004759` | `77.97` | `608.3` | `2.895` | `27.50` (clipped) | `9.50` | `18.64%` (`C0` baseline) | `37.14%` | `0.3204` |
| `22` | `0.006980` | `114.36` | `444.5` | `3.103` | `29.90` | `9.64` | `~7.2%` | `36.32%` | `0.3177` |
| **`30` (Locked `F*`)** | **`0.009518`** | **`155.95`** | **`326.7`** | **`3.110`** | **`30.55`** | **`9.82`** | **`3.80%–3.97%` (`C5`)** | **`38.02%`** | **`0.3105`** |
| `42` | `0.013326` | `218.33` | `240.3` | `3.202` | `31.83` | `9.94` | `< 1.8%` | `34.77%` | `0.3490` |

### 2.2 `C2` — Factory HV Electrical & `0x0F` Baseline Cleanliness Fingerprint (`F* = 30`)

| Nominal Mesh Setpoint (`V`) | Applied Setpoints `top / mid / bot / drift` (`V`) | Physical Readback `top / mid / bot` (`V`) | Steady Current Median `top / mid / bot` (`nA`) | Current `p99` `top / mid / bot` (`nA`) | Spikes `>50 nA` (`count / 30 s`) | `0x0F` Dirty Baseline (`>5σ_MAD` tail fraction) `ADM0 / ADM1 / ADM2` |
|---:|---|---|---|---|---|---|
| `850` | `850 / 850 / 850 / 950` | `854.9 / 856.2 / 855.5` | `0.30 / 0.20 / 0.15` | `1.3 / 0.8 / 0.9` | `0 / 0 / 0` | `1.1e-4 / 1.9e-4 / 1.4e-4` |
| `865` | `865 / 865 / 865 / 965` | `869.8 / 871.4 / 870.6` | `0.35 / 0.30 / 0.25` | `1.8 / 1.2 / 1.6` | `0 / 0 / 0` | `1.3e-4 / 1.9e-4 / 1.8e-4` |
| `880` | `880 / 880 / 880 / 980` | `884.9 / 886.5 / 885.7` | `0.50 / 0.40 / 0.55` | `2.4 / 1.9 / 88.4` | `0 / 0 / 4` (`mesh_bot` knee!) | `1.5e-4 / 2.2e-4 / 8.9e-4` |
| `890` | `890 / 890 / 865 / 990` | `895.0 / 896.5 / 870.6` | `13.0 / 20.8 / 0.30` | `41.2 / 46.5 / 1.4` | `0 / 1 / 0` (`top/mid` precursor!) | `9.4e-4 / 2.24e-2 (118×!) / 1.7e-4` |
| `900` | `900 / 900 / 865 / 1000` | `905.1 / 906.6 / 870.6` | `70.4` (`10 s` rolling median > `50 nA` guard -> auto ramp-off!) | `189.9 / 180.5 / 11.3` | Protective shutoff (`0` hw trips) | Guard halted prior to `0x0F` dwell |

### 2.3 `C4` & `C5` — Locked Working-Point S-Curve & `13/13 SCIENCE_READY` Closure

- **Locked Working Point:** `mesh_top = 875.0 V`, `mesh_mid = 880.0 V`, `mesh_bot = 865.0 V`, `drift = 975.0 V`, `adc_gain_code F* = 30`, `k_sigma* = 3.25` (`field_relative`).
- **`C4` S-Curve Sweep (`k_sigma = 2.4..4.0`):**
  - `k = 2.4`: `7.85 Hz` trigger, `4.92 Hz` tracks (`62.7%` purity — noise tail onset)
  - `k = 2.8`: `6.48 Hz` trigger, `4.86 Hz` tracks (`75.0%` purity)
  - `k = 3.0`: `6.12 Hz` trigger, `4.81 Hz` tracks (`78.6%` purity)
  - **`k = 3.25` (`k*`)**: **`5.96 Hz` trigger, `4.73 Hz` (`283.8 / min`) tracks (`79.4%` purity, `0` CRC errors)**
  - `k = 3.5`: `5.58 Hz` trigger, `4.41 Hz` tracks (`79.0%` purity)
  - `k = 4.0`: `4.62 Hz` trigger, `3.64 Hz` tracks (`78.8%` purity — `-23%` acceptance loss)
- **`C5` 600 s Closure (`Muon::Qc` Verdict: `SCIENCE_READY`, `13 / 13 PASS`):**
  - `link_integrity`: `PASS` (`0` CRC errors, `0` sync errors)
  - `pedestal_noise`: `PASS` (`dead_fraction = 0.00043`)
  - `alignment_convergence`: `PASS` (`residual_mean = 0.0041 mm`)
  - `track_fit_rmse`: `PASS` (`rmse_p50 = 0.3059 mm`)
  - `studentized_pull_mean`: `PASS` (`+0.0405 / -0.0051`, within `±0.12`)
  - `studentized_pull_width`: `PASS` (`0.958 / 0.915`, within `[0.85, 1.20]`)
  - `chamber_2d_efficiency`: `PASS` (`Ch0 = 96.24%`, `Ch1 = 93.24%`, `Ch2 = 93.04%`, all `>= 85%`)
  - `on_track_landau_mpv`: `PASS` (`27.55–32.5 fC` 2D unimodal Landau, `clip_fraction = 3.80%–3.97%`)

---

## 3. CLI & Script-Driven Calibration Friction Audit (`TD-QUAL-14` .. `TD-QUAL-22`)

Driving `C0`–`C5` and launching `L3` strictly through `muon bench`, `muonctl`, and `muon-pipe` (zero ad-hoc Modbus/USB bypass scripts) exposed **9 concrete architectural, CLI, and safety-coupling defects**, all registered in [`tech_debt_ledger.yml`](tech_debt_ledger.yml):

| Ledger ID | Severity | Repo(s) | Status | Summary of Defect & Architectural Remedy |
|---|---|---|---|---|
| **`TD-QUAL-14`** | **`P1`** | `core` | `open` | **Silent `adc_fc_per_lsb` desynchronization when `adc_gain_code` ($F$) changes:** `GasGainNormalizer` and `Muon::Qc` read static `adc_fc_per_lsb = 0.00475914` ($F=15$) from `planar.channel_map.cond.ecsv` instead of auto-scaling or cross-checking against the self-describing WireFx3 chip trailer `0x82 REG0[7:0]` (`cr0_raw & 0xFF`). Changing `--adc-gain-code 30` via `muonctl daq configure` halves reported fC charge unless `planar.channel_map` is manually edited. **Remedy:** Decode `REG0[7:0]` in `Fx3FrameDecoder` / `GasGainNormalizer` (word/byte mode aware) and either auto-derive `fc_per_adc` or emit a hard `ConditionMismatch` alarm when `channel_map.adc_fc_per_lsb` disagrees with hardware `REG0`. |
| **`TD-QUAL-15`** | **`P1`** | `platform` | **`resolved` (`69115b8`)** | **`muon bench deploy --profile full` hardware slow-control gaps:** `bench.py` hardcoded `muon-stationd --mode sim`, omitted `muon-mbusd` daemon spawning for `shared = true` Modbus-TCP gateways in `device_map.toml`, left `/tmp/muon-*` IPC endpoints un-rewritten in `station_topology.toml`, and leaked `custom:` inventory host prefixes into `gateway_url`. **Remedy (Landed & Mechanized):** Added `--station-mode <auto|gen1|sim>` + `--station-read-only`, automatic `mbusd-<bus>` management, `station_topology.toml` IPC re-homing, and `custom:` stripping in [`../../tools/muon/src/muon_cli/bench.py`](../../tools/muon/src/muon_cli/bench.py) + regression tests in [`../../tools/muon/tests/test_bench_and_dist.py`](../../tools/muon/tests/test_bench_and_dist.py). |
| **`TD-QUAL-16`** | **`P2`** | `core` | `open` | **Inconsistent input/convention CLI flags across `muon-pipe` subcommands:** `calibrate`, `align`, and `tune` accept `-i/--input`; `run` accepts only `--input` (rejecting `-i`); `qc` requires `-r/--run-dir` (rejecting `-i/--input`); and `build-thresholds` lacks an explicit `--convention <field_relative|lab_absolute>` flag (encoding convention implicitly inside `--policy field_tbm_4sigma|lab_3sigma` while splitting `.cond.ecsv` `-o` vs wire CSV `--daq-th-csv`). **Remedy:** Standardize `-i/--input` across all `muon-pipe` subcommands (keeping `-r/--run-dir` as an alias on `qc`) and add explicit `--convention` + `--k-sigma` orthogonality on `build-thresholds`. |
| **`TD-QUAL-17`** | **`P2`** | `daq`, `instrument` | `open` | **Divergent flag names between `muonctl daq configure` and `muonctl daq start-run`:** Five identical concepts use different flags across adjacent subcommands (`--work-mode` vs `--mode`, `--data-dir` vs `--mcap-dir`, `--recording BOOL` vs `--record-mcap/--no-record-mcap`, `--fired-strips` vs `--threshold-count`, `--threshold-file` vs `--threshold-csv`), and unattached FX3 link/FSM state reports `"offline"` instead of `"disconnected"`. **Remedy:** Unify canonical flag names across `daq configure` and `daq start-run` (retaining hidden deprecated aliases for 1 release). |
| **`TD-QUAL-18`** | **`P2`** | `instrument` | `open` | **Missing `muonctl fault-reset` CLI verb & inconsistent `--json` envelope nesting:** Direct `--break-glass` domain calibration commands latch `FAULT_CAUSE_BREAK_GLASS` (`FaultReset required to reclaim leases`) on `muon-stationd`, yet `muonctl` exposes `safety-ack` without a sibling `fault-reset` verb (requiring raw HTTP/RPC `FaultReset` calls). In addition, `hv/gas/lv status --json` wrap output under `{"hv": ...}` whereas `daq/pipe/status --json` return flat top-level objects. **Remedy:** Add `muonctl fault-reset [--reason ...]` and document/normalize JSON envelope conventions. |
| **`TD-QUAL-19`** | **`P1`** | `core` | `open` | **`muon-pipe calibrate` rejects multi-segment run directories despite `--help` contract:** `muon-pipe calibrate --help` advertises `"-i,--input Baseline run dir, .mcap, or .dat"`, yet passing a run directory fails with `Failed to open MCAP '<dir>': read failed` and repeatable `-i` is rejected (`At Most 1 required`), whereas `align` and `tune` accept directories seamlessly. **Remedy:** Route `muon-pipe calibrate` through the same directory-globbing multi-segment reader used by `align`/`tune`/`run`. |
| **`TD-QUAL-20`** | **`P2`** | `core` | `open` | **Single-pass `align -> tune` leaves `studentized_pull_mean` shifted (`WARN`):** Because `muon-pipe tune` updates `ClusterCentroidFitter` charge-sharing weight `log_w0` and `pos_sigma_scale`, cluster centroids shift slightly (`~35–45 μm`), causing `pull_mean` evaluated on pre-`tune` alignment parameters to drift to `0.1325` (`> 0.12 WARN`). Running a second `align` pass (`align -> tune -> align`) immediately restores `pull_mean = 0.0405` (`13/13 SCIENCE_READY`). **Remedy:** Have `muon-pipe tune` (or a first-class `muon-pipe commission-close` pipeline) automatically re-solve final alignment polish after updating `chamber_response` parameters. |
| **`TD-QUAL-21`** | **`P1`** | `core`, `instrument` | `open` | **File-vs-directory `--conditions-db` / `--db` path contract mismatch:** Offline `muon-pipe conditions init --db <P>` treats `<P>` as a SQLite **file**, whereas online `muon-piped --conditions-db <P>` and `muon-stationd --conditions-db <P>` treat `<P>` as a **directory** and append `/conditions.db` (`ConditionsProvider::Open failed: conditions db does not exist: <P>/conditions.db`). **Remedy:** Accept both a `.db`/`.sqlite` file path and a directory containing `conditions.db` uniformly in `ConditionsProvider::Open` and `muon-pipe conditions`. |
| **`TD-QUAL-22`** | **`P1`** | `instrument` | `open` | **Station `SafetyPreempt(SAFE_STANDBY)` blasts `Gas` (`GAS_MODE_CLOSED`) during HV-only faults/standby:** In `StationCoreHost::SafetyPreempt` (`instrument/src/station_core_host.cc:505`), `SAFETY_PREEMPTION_SAFE_STANDBY` unconditionally calls `gas_->SafeStandby()`, shutting off continuous `15.0 sccm` Ar/iC4H10 gas flushing (`mode = closed`) even when triggered by an HV-only overcurrent or commissioning standby (observed forensically in `telem_rollups.sqlite` at `13:58:00` after the `900 V` `C2` test). For Micromegas chambers, continuous clean gas flow should **remain ON** during HV micro-discharge recovery and only close on gas-domain hazards (`overpressure`, `leak`) or station-wide `ABORT` / explicit `gas stop-flow`. **Remedy:** Scope `SafetyPreempt(SAFE_STANDBY)` by hazard domain (keep `Gas` flushing during HV/DAQ standby) and enforce `ensure_gas_continuous_flow()` in `commission_detector.py` (landed in `platform`). |

---

## 4. Verification & Reproducibility Artifacts

- **Standardized SOP & Governance:** [`../../governance/qualification_and_qc_standard.md`](../../governance/qualification_and_qc_standard.md) §1 (`L1.5` tier) & §5 (`C0`–`C5` protocol, safety rules, 2-pass `align -> tune -> align` closure).
- **Executable CLI Orchestrator & Unit Tests:** [`../../tools/qual/commission_detector.py`](../../tools/qual/commission_detector.py), [`../../tools/qual/scurve_threshold_scan.py`](../../tools/qual/scurve_threshold_scan.py), [`../../tools/muon/tests/test_commission_detector.py`](../../tools/muon/tests/test_commission_detector.py), [`../../tools/muon/tests/test_bench_and_dist.py`](../../tools/muon/tests/test_bench_and_dist.py).
- **Live Bench Data & Conditions Provenance (`shentie-device-4`):**
  - `L1.5` checkpoints & 5-figure atlas: `/home/muon/muon-bench/data/commissioning_l15_20261229/`
  - Validated `13/13 SCIENCE_READY` online conditions DB: `/home/muon/muon-bench/data/db/conditions/conditions.db`
  - Active `>= 6 h` long run (`longrun-20261229-opt-F30-k3p25`): `/home/muon/muon-bench/data/longrun_20261229_opt/{raw,tracks}/` + `/home/muon/muon-bench/data/telem_rollups.sqlite`
