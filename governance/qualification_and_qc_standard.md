# Hardware, HMI & Science Qualification and Post-Deployment Device QC Standard

Status: current (`governance` & institutional quality standard).

Bench qualification, interactive HMI verification, and post-deployment device Quality Control (`整机出厂与现场部署 QC 签证`) are first-class engineering deliverables co-equal with production source code. Checking merely whether processes start or sockets connect ("通不通") is insufficient; every release candidate and newly assembled/deployed instrument MUST pass progressive functional, state-machine, edge-case, physical-accuracy, and HMI usability verification.

This document establishes a **Progressive Qualification, Factory Fingerprinting & Device QC Standard (`L0`–`L3`, including `L1.5` Multi-Parameter Detector Commissioning)** backed by headless executable tools under [`platform/tools/qual/`](../tools/qual/) so the same automated harness serves:
1. **R&D Headless Regression & Pre-Merge Gate** (developers & AI agents);
2. **Factory Electrical State Fingerprinting & Multi-Parameter Working-Point Optimization (`L1.5`)**; and
3. **Factory Acceptance & Field Commissioning Device QC Certification** (`COMMISSIONING_DOSSIER.json`, `QC_DOSSIER.json`, 6-Figure Commissioning Atlas + 8-Figure Multi-Stage QC Atlas).

---

## 1. Progressive Qualification, Commissioning & Device QC Matrix (`L0`–`L3`)

| Level | Target Environment | Goal | Mandatory Tools & Artifacts |
|---|---|---|---|
| **`L0` — Headless Config & Golden-Data Gate** | CI / Workstation / `jw-x86-verify` (no hardware required) | Verify station bundle cross-file contracts, all 16 `muon-pipe` offline subcommands, 13-stage intermediate histograms, and 4-way (`Online` vs `Offline` vs `Split-EDM` vs `ARM64`) parity. | `muon doctor`, `muon station validate --strict`, `muon verify`, `muon-pipe {run,align,tune,sweep,qc,export}` |
| **`L1` — Hardware Slice Bring-Up & Threshold S-Curve** | `--profile daq` & `--profile slowctrl` on bench/station | Verify physical USB3 SuperSpeed (`5000 Mbps`), **RJ45 4-pair LVDS copper ADM links (`0x01`)**, 2,304-ch `0x0F` Guo LM pedestals, S-Curve threshold working-point scan, ADC rail-saturation telemetry, and isolated slow-control domain read/write probes. | `benchctl diagnose`, [`platform/tools/qual/scurve_threshold_scan.py`](../tools/qual/scurve_threshold_scan.py) -> `scurve_scan.{json,png}` |
| **`L1.5` — Factory Electrical Fingerprint & Multi-Parameter Commissioning (`C0`–`C5`)** | Assembled station (`--profile full --station-mode gen1`) before any long physics run or factory sign-off | Execute coupled 6-stage hardware/detector optimization: (`C0`) zero-perturbation slow-control adoption & gas/pose audit; (`C1`) **ADAS1128 `adc_gain_code` $\times$ SNR $\times$ saturation multi-objective scan**; (`C2`) **performance-independent HV leakage spike + `0x0F` baseline cleanliness factory fingerprint & non-destructive $\hat{V}_{\text{spark},l}$ ceiling inference**; (`C3`) **`0x81=2` unbiased per-layer HV efficiency plateau & Townsend gain curve**; (`C4`) locked-working-point fine pedestal & S-Curve optimization; (`C5`) `align + tune` `SCIENCE_READY` closure. | [`platform/tools/qual/commission_detector.py`](../tools/qual/commission_detector.py) -> `COMMISSIONING_DOSSIER.json` + `c_fig01`..`c_fig06.png` |
| **`L2` — System FSM, Interlocks, FMEA & Multi-Modal HMI** | `--profile daq-pipe` & `--profile full` (x86_64 & ARM64 SBC) | Verify legal & illegal (`409`) HFSM2 transitions, authority leases, `< 2 ms` lease-exempt `SafetyPreempt`, `Conditions v3` noise-storm probation auto-rollback (`AUTO_REVERT_LKG`), required slow-control dropout -> `SAFETY_STATE_INTERLOCKED`, mid-run `SIGKILL` zero-`/dev/shm`-leak recovery, and CLI / REPL (`muonctl shell`) / TUI / Python `GatewayClient` / Web `/monitor/` (`403` zero-RPC) ergonomics. | `muonctl`, `muonctl shell --script`, `muon_sdk.GatewayClient` |
| **`L3` — Long-Duration Soak & Device QC Dossier (`SCIENCE_READY`)** | Optimized station (`>= 30 min` factory quick-QC; `>= 6 h` commissioning soak) | Verify long-duration rate/thermal/pressure stability, `TelemHistorian` & WAL boundedness, `dE/dx` unsaturated Landau-Gaussian calorimetry, and generate the **8-Figure Multi-Stage & System Telemetry QC Atlas**. | [`platform/tools/qual/generate_qc_atlas.py`](../tools/qual/generate_qc_atlas.py) -> `fig01`..`fig08.png` + `QC_DOSSIER.json` |

---

## 2. Mandatory `L1` Rule: Never Use Blind Fixed `k_sigma` Without an S-Curve Scan

Different Micromegas strip lengths (`150 mm` vs `409.6 mm`), capacitance noise floors (`σ ≈ 247 ADC` vs `611 ADC`), firmware conventions (`lab_absolute` `0x000000` vs `field_relative` `0x4000`), and coincidence strip multiplicities (`fired_strips = 1` vs `2`) shift the electronic noise wall and cosmic efficiency plateau significantly:

1. **Always run `scurve_threshold_scan.py`** after extracting a fresh `0x0F` baseline (`muon-pipe calibrate`) whenever commissioning a new detector, changing HV/gas or `REG0`/`REG1`, or migrating legacy hardware onto v3:
   ```bash
   python3 platform/tools/qual/scurve_threshold_scan.py \
     --bench-dir ~/muon-bench \
     --pedestal data/pedestal.cond.ecsv \
     --detector shentie --convention field_relative \
     --fired-strips 2 --dwell-s 20 \
     -o data/scurve_scan
   ```
2. **Working-Point Selection Criteria**:
   - **HV-OFF Electronic Noise Scan**: Locate the zero-noise wall (`trigger_rate_hz <= 0.2 Hz`, `0` CRC errors) and record `k_noise_wall + 0.25σ` as the absolute electronic lower bound.
   - **HV-ON Cosmic Plateau Scan** (with `muon-piped` active in `--profile daq-pipe`): Select the `k_sigma` on the cosmic 3D track-rate plateau maximizing reconstructed track yield (`track_rate_hz`) subject to **`track_purity = track_rate / trigger_rate >= 70%`** and **`0` WireFx3 CRC errors** (avoiding excessively high `k_sigma` that clips neighbor-strip charge tails and degrades multi-strip centroid interpolation).

---

## 3. Baseline 8-Figure Multi-Stage & System Telemetry QC Atlas (`L3`)

Every full-system qualification or device QC sign-off MUST emit intermediate histograms across **all 6 pipeline stages (`Stage 0 -> Stage 5`) plus stage-latency and slow-control/endurance telemetry** — never final track plots alone:

1. **`Fig. 01` — Stage 0 (RJ45 LVDS ADM Readout & Triggering)**: Threshold S-Curve, inter-trigger $\Delta t$ vs Poisson exponential fit, WireFx3 frame byte-length & CRC audit, and `TelemHistorian` 10 s rate rollups.
2. **`Fig. 02` — Stage 1 (Preprocess)**: 18-ASIC pedestal $\sigma$ profile (highlighting unconnected ASICs), `ZeroSuppressor` hit S/N & `CommonModeFilter` burst-gate audit, pre-CM vs post-CM $\Delta\text{ADC}$ spectra, and 6-view 256-strip occupancy uniformity.
3. **`Fig. 03` — Stage 2 (1D Strip Clustering & Centroids)**: Cluster multiplicity per trigger, cluster strip width (`1..16` strips), raw 1D cluster charge spectrum (explicitly marking hardware ZS cutoff and any ADAS1128 `0x0000` bottom-rail saturation harmonics $n \times Q_{\text{rail}}$), and sub-strip fractional centroid (`x mod pitch`) distribution.
4. **`Fig. 04` — Stage 3 (2D SpacePoints & Geometry)**: Per-chamber $(X, Y)$ on-track illumination maps, $Q_X$ vs $Q_Y$ correlation, and inter-chamber coordinate/flip consistency ($\Delta x, \Delta y$ symmetry around `0 mm`).
5. **`Fig. 05` — Stage 4 (3D Tracking, Alignment & Chamber Tuning)**: Pre-align vs post-align unbiased residuals (`muon-pipe align`), track RMSE, Tag-and-Probe per-chamber detection efficiency (`muon-pipe tune`), and normalized track pull distribution (`Muon::Qc` progression to `SCIENCE_READY`).
6. **`Fig. 06` — Stage 5 (`Muon::Observables` & Parameter Sweep)**: Open-sky $(k_x, k_y)$ tangent map, zenith $\theta$ vs telescope-folded $\cos^2\theta \cdot \sin\theta \cdot A_{\text{geom}}(\theta)$ acceptance curve, azimuth $\phi$ uniformity, and 2D parameter sweep plateau (`muon-pipe sweep`).
7. **`Fig. 07` — Pipeline Stage Telemetry & Cross-Mode/Cross-Arch Parity**: Per-stage `p50/p95/p99` execution latency (`x86_64` vs embedded `ARM64`), `ReadoutDepot`/`EventDepot` zero-leak accounting, and Online vs Offline vs Split-EDM vs `ARM64` track-by-track residual parity.
8. **`Fig. 08` — Slow-Control, FSM Safety Interlocks & Endurance Soak**: HV/LV/Gas/Env telemetry stability, lease-exempt `SafetyPreempt` RTT histogram, `Conditions v3` probation watchdog auto-rollback timeline, and high-rate endurance RSS / `SlabPool` / SQLite WAL / SoC thermal curves.

---

## 4. Non-Blocking ADC Rail Saturation & `dE/dx` Energy-Loss Spectroscopy Protocol

### 4.1 Architectural Invariant: Saturation Tags Never Block Tracking or Flux Counting
In ADAS1128 16-bit word mode (`REG0 = 0x80010F`, `RANGE = 15`), the zero-current pedestal sits near `0x4000` (`16,384` LSB, 25% of 65,535), providing `16,384` LSB (`~78.0 fC` at `0.004759 fC/LSB`) of negative-going dynamic range before hitting `raw_adc == 0x0000`.
- `PedestalSubtractor` tags rail-clipped samples (`adc_signed <= 1` on negative polarity) with **`kCalibFlagAdcSaturated`** (`CalibDigi.flags -> StripHit.calib_flags -> Cluster1D.calib_flags`) and increments stage gauge `adc_saturated_digis`.
- **Hard Algorithm Rule**: `kCalibFlagAdcSaturated` is **100% observational**. Saturated hits remain valid real muon ionizations; zero-suppression, clustering, spacepoint building, 3D track fitting, flux/angular observables, and `Muon::Qc` usability gates MUST NEVER discard, block, or fail runs due to ADC saturation.

### 4.2 Dedicated Energy-Loss (`dE/dx`) Observable & Software Contract
Detector physics rationale, `ADAS1128` negative-headroom scaling, and single-view 1D charge distortions are governed by Class-A SSOT `study:EXP-PIPE-01` (zero dual-write duplication). Software consumers (`Muon::Observables`, `Muon::Qc`, `commission_detector.py`, `generate_qc_atlas.py`) enforce three pipeline contracts:
1. **Unsaturated On-Track Stratification**: Select 3D on-track matched `(X, Y)` chamber clusters, report saturated cluster fraction separately, and fit `Landau ⊗ Gauss` (`Langau`) MPV/width strictly on `(calib_flags & kCalibFlagAdcSaturated) == 0`.
2. **2D Zenith-Normalized Chamber Charge**: Compute $Q_{\text{2D},\perp,l} = \frac{1}{2}(Q_{X,l} + Q_{Y,l})\cos\theta$ (or view-sum equivalent documented in JSON schema) and separate `1-strip` vs `>= 2-strip` multiplicity regimes.
3. **Frontend Range Pre-Condition**: Optimize `adc_gain_code` (`commission_detector.py c1-gain-snr`) before Townsend gain-curve or `dE/dx` calorimetry runs (`study:EXP-PIPE-01`, `study:WF-FAT-04`).

---

## 5. `L1.5` Six-Stage Commissioning Automation Contract (`commission_detector.py`, `C0`–`C5`)

Causal commissioning physics, precursor-extrapolated HV derating (`study:WF-FAT-02`), and hardware-scoped parameter tables live exclusively in Class-A SSOT `study:WF-FAT-04` and `study:EXP-PIPE-01`. `platform/tools/qual/commission_detector.py` implements the executable Class-B CLI, safety-shutoff, and JSON dossier contract:

| Stage | CLI Subcommand (`commission_detector.py`) | Automated Software / Safety Contract & Exit Gate | Emitted Artifact / Dossier Key |
|---|---|---|---|
| **`C0`** | `c0-snapshot` | Adopt `muon-mbusd` + `muon-stationd --adopt-running` zero-perturbation (`--read-only` parity check first); snapshot HV, flow closure, dew-point margin, and tilt. | `c0_snapshot.json` |
| **`C1`** | `c1-gain-snr` | Sweep `REG0 F[7:0]` (`--gain-codes`) **before** `C3/C4`; rank candidates by unsaturated 2D `Langau` MIP SNR, `adc_saturated_digis` rate, and residual RMS (`study:EXP-PIPE-01`). | `c1_gain_snr.json` (`recommended_adc_gain_code`) |
| **`C2`** | `c2-hv-fingerprint` | Step `Drift` first on ramp-up / `Mesh` first on ramp-down; enforce hard `1 Hz` breakdown shutoff (`muonctl hv ramp-all-off`, exit non-zero on trip/sustained current); pair `1 Hz` spikes with `0x0F` `>5σ` tail fraction to emit non-destructive `sparking_ceiling_inference` (`study:WF-FAT-04`). | `c2_hv_fingerprint.json` (`v_work_max_safe_v`) |
| **`C3`** | `c3-hv-plateau` | Switch hardware coincidence to `0x81 = 2` (2-of-3); sweep safe HV steps (`<= v_work_max_safe_v`) and emit fiducial Tag-and-Probe efficiency + 2D `Langau` MPV curves (`study:WF-FAT-02`). | `c3_hv_plateau.json` (`recommended_mesh_v`, `recommended_drift_v`) |
| **`C4`** | `c4-locked-pedestal-thresholds` | Build locked `(F*, V_l*)` Guo LM pedestal + optional `muon-pipe qc --emit-hot-mask` overlay; restore `0x81 = 3` and lock `k_sigma*` (`0` CRC errors) via `scurve_threshold_scan.py`. | `c4_scurve.json`, `live_cond_pkg/` |
| **`C5`** | `c5-closure` & `plot-atlas` | Execute 3-stage `Seed-Calibrate -> Tune -> Polish-Calibrate` (`muon-pipe align` -> `tune` -> seeded `align`), verify acyclic `platform:ADR-029` provenance via `verify_acyclic_closure_certificates` ([`2026-12-30-calibration-closure-and-overnight-run2-audit.md`](../docs/audits/2026-12-30-calibration-closure-and-overnight-run2-audit.md)), render `c_fig01..c_fig06.png`, and gate exit `0` on `Muon::Qc == SCIENCE_READY` (`COMMISSIONING_DOSSIER.json`, `QC_DOSSIER.json`). | `c5_closure/qc_science_ready.json`, `COMMISSIONING_DOSSIER.json` |
