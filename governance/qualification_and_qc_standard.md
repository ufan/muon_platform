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

### 4.2 Dedicated Energy-Loss (`dE/dx`) Spectroscopy Analysis Checklist
Raw 1D view cluster charge (`Q_cluster`) mixes off-track threshold noise, sub-threshold neighbor-strip clipping ("ballistic deficit"), X/Y charge-sharing asymmetry, $\cos\theta$ path-length variation, and $n \times Q_{\text{rail}}$ saturation spikes. Dedicated `dE/dx` studies on long cosmic captures (`>= 6 h`) MUST:
1. **Select 3D On-Track Clusters & Stratify by `!kCalibFlagAdcSaturated`**: Report the saturated cluster fraction separately and fit Landau $\otimes$ Gaussian (`Langau`) MPV/width on unsaturated clusters (`(calib_flags & kCalibFlagAdcSaturated) == 0`).
2. **Reconstruct Path-Length-Normalized Chamber Charge**: Combine matched X and Y view clusters per chamber and normalize to vertical incidence:
   $$Q_{\perp, l} = \left(Q_{X, l} + Q_{Y, l}\right) \cdot \cos\theta$$
3. **Separate `1-Strip` vs `>= 2-Strip` Regimes**: Quantify sub-threshold neighbor loss induced by the hardware `0x04` threshold vs `ZeroSuppressor` `neighbor_sn`.
4. **Evaluate Front-End Dynamic Range (`REG0 F[7:0]` vs Mesh HV & SNR)**: When single-strip `0x0000` saturation exceeds `~10%` and accurate `dE/dx` calorimetry is required alongside tracking, run `commission_detector.py c1-gain-snr` across `adc_gain_code` (`REG0 F[7:0]`, e.g. `15, 22, 30, 42`), selecting the optimal $F^*$ jointly preserving MIP Signal-to-Noise Ratio ($\text{SNR} = Q_{\text{MPV}} / \text{ENC}$) and multi-strip charge sharing while suppressing bottom-rail saturation (`<= 3%`).

---

## 5. `L1.5` Six-Stage Detector Commissioning & Factory Electrical Fingerprinting SOP (`C0`–`C5`)

Long-duration physics runs (`>= 6 h`) are scientifically valid **only after** coupled front-end dynamic range, per-chamber HV efficiency/gain plateau, and hardware threshold parameters have been systematically optimized in causal dependency order (`commission_detector.py`):

1. **`C0` — Zero-Perturbation Slow-Control Adoption & Environmental Snapshot**:
   - Start `muon-mbusd` + `muon-stationd --role full --mode gen1 --adopt-running` (verifying `--read-only` parity first when migrating from legacy slow-control). Archive baseline `HV` voltages/currents, continuous gas flow & integral closure $\eta_{\text{flow}} = Q_{\text{out}}/Q_{\text{in}}$, box temperature/RH & dew-point margin ($\Delta T_{\text{dew}} > 10\,^\circ\text{C}$), and gravity tilt `(angle_x, angle_y)`.
2. **`C1` — ADAS1128 Gain Range $\times$ SNR $\times$ Rail-Saturation Optimization (`adc_gain_code`)**:
   - Because changing `REG0 F[7:0]` alters ADC LSB charge scale ($k_{\text{fC/ADC}} = F \times 3.17276\times 10^{-4}\text{ fC/ADC}$) and pedestal $\sigma_{\text{ADC}}$, `C1` MUST run **before** final pedestal/S-Curve locking and **before** HV Townsend gain-curve fitting (so high-HV $Q_{\text{MPV}}(V)$ is not artificially clipped at `78 fC`).
   - Select $F^*$ balancing Equivalent Noise Charge $\text{ENC}(F)$, MIP $\text{SNR}(F) = Q_{\text{MPV}}(F)/\text{ENC}(F)$ ($\ge 85\%$ of $F=15$ baseline SNR so low-charge neighbor strips are not lost), rail saturation $f_{\text{sat}}(F) \le 3\%$, and spatial residual RMS.
3. **`C2` — Performance-Independent Factory HV Electrical & `0x0F` Baseline Cleanliness Fingerprint + Non-Destructive $\hat{V}_{\text{spark},l}$ Extrapolation**:
   - Ramp `mesh_top/mid/bot` across `[850 .. 900] V` (`drift = max(mesh) + 100 V`; raise `drift` first when stepping up, lower `mesh` first when stepping down; `40–45 s` post-ramp capacitive settle).
   - **Hard 1 Hz Breakdown Shutoff**: Distinguish transient 1 s micro-discharge spikes that drop immediately from **sustained/rising breakdown current** ($\ge 3$ consecutive post-settle seconds with $I_{\text{mesh}} > 80\text{ nA}$ and $\Delta I \ge 0$, `10 s` median $> 50\text{ nA}$, single sample $> 500\text{ nA}$, or `hw_tripped`) — triggering immediate `muonctl hv ramp-all-off` emergency de-energization.
   - **Non-Destructive Sparking Ceiling Inference ($\hat{V}_{\text{spark},l}$)**: Archive per-layer `1 Hz` leakage/spike curves alongside `0x0F` un-zero-suppressed baseline core noise $\sigma_{\text{MAD},l}(V)$ and non-Gaussian "dirty baseline" tail fraction $f_{>5\sigma,l}(V)$. Extrapolate the pre-breakdown exponential precursor knee to $S_{\text{crit}}$ to infer $\hat{V}_{\text{spark},l}$ without ever driving the mesh into destructive arcing, enforcing $V_{\text{work},l} \le \hat{V}_{\text{spark},l} - (15\text{..}20\text{ V})$.
4. **`C3` — Unbiased `0x81 = 2` Per-Layer HV Efficiency Plateau & Townsend Gain Curve**:
   - Using a fixed low-bias provisional threshold $k_{\text{init}} = \max(3.0,\, k_{\text{noise}} + 0.25)$ set just above the `0x0F` electronic noise wall measured in `C2`, set `trigger_layers = 2` (`0x81 = 2` 2-of-3 hardware coincidence) so all 3 chambers are read out whenever any 2 tag chambers fire. Measure fiducial (`|x|,|y| < 180 mm`) collinear Tag-and-Probe intrinsic efficiency $\hat\varepsilon_l(V)$, unsaturated 2D MIP Landau MPV $Q_{\text{MPV},l}(V) = \text{MPV}(\frac{1}{2}(Q_X+Q_Y)\cos\theta)$, and mean strip multiplicity `lxy_avg(V)` across safe HV steps (`<= V_safe_max,l`; testing up to `910 V` hard ceiling **only** if `<= 900 V` is 100% precursor-clean and plateau knee is not yet reached). Lock per-layer $V_l^*$ and $V_{\text{drift}}^* = \max(V_l^*) + 100\text{ V}$.
5. **`C4` — Locked Working-Point Fine Pedestal & Threshold S-Curve (`k_sigma`) Optimization (`commission_detector.py c4-locked-pedestal-thresholds`)**:
   - Only after `(F*, V_l*)` are locked in `C1` and `C3`, capture `>= 3,000` `0x0F` frames/ADM (`Guo LM` pedestal + channel mask, optionally overlaying `--hot-mask-csv` from `muon-pipe qc --emit-hot-mask`), restore `trigger_layers = 3` (`0x81 = 3`), and sweep `k_sigma` (`2.4 .. 4.0`) to lock $k_\sigma^*$ on the clean cosmic 3D track-rate plateau (`purity >= 75–80%`, `0` CRC errors).
6. **`C5` — Pre-Run 3-Stage `Seed-Calibrate → Tune → Polish-Calibrate` Closure & `SCIENCE_READY` Promotion (`commission_detector.py c5-closure`)**:
   - Acquire a `15–20 min` validation sample at $(F^*, V_l^*, k_\sigma^*)$, execute the 3-stage spatial & response closure (`muon-pipe align` seed → `muon-pipe tune` 5-stage response + seeded alignment polish committing `Align(*)` first and `Response(*)` second with acyclic `ADR-029` certificate verification via `verify_acyclic_closure_certificates`; see [`../docs/audits/2026-12-30-calibration-closure-and-overnight-run2-audit.md`](../docs/audits/2026-12-30-calibration-closure-and-overnight-run2-audit.md) for the generalized 4-domain closure specification), promote updated conditions into `conditions.db`, emit the **6-Figure Commissioning & Factory Fingerprint Atlas**, verify `Muon::Qc` `SCIENCE_READY`, and launch the `L3` `>= 6 h` physics run.
