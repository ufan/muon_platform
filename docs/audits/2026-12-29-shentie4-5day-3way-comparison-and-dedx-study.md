# 5-Day Historical Dual-Path Analysis vs. 7.04-Hour Golden Run 1 Three-Way Comparison, `dE/dx` Spectroscopy & Offline Verification Audit (`shentie-device-4`)

- **Date:** 2026-12-29
- **Audit Mode:** `Mode X + Mode C` (Three-Way Empirical Physics Benchmark + Legacy `muon400_process` / MongoDB Forensic Proof + `dE/dx` Spectroscopy Study + 7.04-Hour Offline Verification Bug Probe)
- **Target Station:** `shentie-device-4` (`192.168.101.248`, 3-chamber `400×400 mm²` Micromegas TBM station, horizontal laboratory flat-sky pose `pitch = +0.80°, roll = -1.06°`, RJ45 4-pair LVDS copper ADM links)
- **Governing Standard:** [`../../governance/qualification_and_qc_standard.md`](../../governance/qualification_and_qc_standard.md)

---

## 1. Executive Summary & Sealed Golden Baseline Inventory

Following completion of the `L1.5` 6-stage multi-parameter commissioning workflow ([`2026-12-29-shentie4-l15-commissioning-and-cli-audit.md`](2026-12-29-shentie4-l15-commissioning-and-cli-audit.md)), `shentie-device-4` acquired **`7.041 hours` (`422.5 min`, `2026-12-29 14:52:45` to `21:55:12 +08:00`)** of optimized cosmic-ray data (`longrun-20261229-opt-F30-k3p25` at `HV* = 875/880/865/975 V`, `ADAS1128 F* = 30`, `field_relative`, `trigger_layers = 3, fired_strips = 2, k_sigma* = 3.25`). The run was gracefully stopped and **permanently sealed read-only (`0444/0555`)** with SHA-256 manifest `GOLDEN_MANIFEST.json` (`62` files, `369.71 MiB`) on `shentie-device-4:/home/muon/muon-bench/data/longrun_20261229_opt/` and promoted into the `ADR-011` testdata catalog as **`shentie4-golden-soak@v2`** (`run1_7h_20261229_day/`, alongside `shentie4-l15-commissioning@v1`, resolved via `muon testdata path shentie4-golden-soak@v2`).

We then executed a **Three-Way Controlled Comparison** on the exact same physical detector, gas flow (`15.0 sccm`), and horizontal flat-sky attitude:
1. **Group 1 — 5-Day Historical MongoDB & MySQL Direct Analysis (`2026-12-24 19:49` to `2026-12-29 07:24 +08:00`, `104.67 h` live DAQ across `3,140` 2-min slices)**: Direct server-side analysis of `shentie.daq` (`3,140` slices, `7.13 GB`), `shentie.tracks` (`578,247` 3-layer tracks), `shentie.tracks_2` (`~3.49M` `>= 2`-layer pairs, `556.23 / min`), and MySQL `device_4_26_04_24` (`410,959` 1 Hz sensor rows).
2. **Group 2 — 5-Day Historical Raw `.dat` Re-Analyzed by Latest `MuonCore v3` Offline Pipeline (`210` uniform stratified 2-min slices = `7.00 h` exact exposure across all 5 days)**: Calibrated directly from the Dec 24 `0x0F` baseline (`/data/run/1/baseline/20261224_1942/run-0.dat` via `Guo LM 3×3`, `0%` pedestal fallback) and processed through `muon-pipe align -> tune -> qc`.
3. **Group 3 — `7.04-Hour` `L1.5`-Optimized Golden Run 1 (`29` 900-second MCAP segments)**: Analyzed both online (`muon-piped`) and offline (`muon-pipe qc` + per-event `T1_standard_muon` taps + 1-minute `TelemHistorian` SQLite rollups).

---

## 2. Three-Way Quantitative Benchmark Table

| Observable / Quality Metric | (1) 5-Day Historical MongoDB Direct (`shentie.tracks` / `tracks_2`) | (2) 5-Day Historical Raw `.dat` + `MuonCore v3` Offline (`7.00 h` Stratified) | (3) `7.04-Hour` `L1.5`-Optimized Golden Run 1 (`Online` & `Offline v3`) | Causal Attribution (`(1)->(2)` Algo vs `(2)->(3)` `L1.5` HW) |
|---|---|---|---|---|
| **Hardware Working Point** | `870/870/865/965 V`, `F=15` (`78 fC` rail), loose threshold | Same raw bytes (`870/870/865/965 V`, `F=15`) | **`875/880/865/975 V`, `F*=30` (`156 fC` rail), `fs=2, k*=3.25`** | Decoupled per-chamber HV + `2×` ADC dynamic headroom |
| **Exposure / Trigger Count** | `104.67 h` (`3,140` slices; `493,195` triggers in matched `7.00 h`) | `7.00 h` (`210` slices, `507,089` decoded triggers, `20.12 Hz`) | **`7.041 h` (`29` segments, `148,537` triggers, `5.86 Hz`)** | `-70.9%` random noise triggers via `C4` S-Curve locking |
| **3-Layer Tight Track Rate** | **`92.08 tracks/min`** (`578,247` in `104.67 h`; `91.19/min` in matched `7h`) | **`316.55 tracks/min`** (`132,949` tight tracks: `127,176` 6p + `5,773` 5p) | **`273.9 tracks/min`** (`115,717` online / `115,708` offline: `111,330` 6p) | **`+244%` (`3.44×`) pure v3 software recovery** on identical raw bytes |
| **Hardware Trigger Purity** | **`7.77%`** (`92.2%` triggers lost or noise!) | **`26.22%`** (limited by Dec 24–29 noisy hardware trigger) | **`78.32%`** (`3.0×` cleaner than Dec 24–29 raw stream!) | `L1.5` `C4` threshold tuning eliminates `74%` noise bandwidth |
| **0-DoF 2-Layer Contamination** | `shentie.tracks_2`: **`556.23 / min`** (`~83.5%` unverified 2-layer pairs) | `0` (strict `>= 5`-plane 3-chamber 3D WLS/RANSAC requirement) | `0` (`96.22%` full 6-plane tracks, `3.78%` 5-plane tracks) | Eliminates `> 62.8°` fake-angle 2-layer combinatorics |
| **2D Intrinsic Efficiency (`Ch0 / Ch1 / Ch2`)** | Unmeasurable (`hits` overwritten by fitted line) | `94.05%` / **`82.74%`** / `92.58%` (`Ch1` under-volted at `870 V`) | **`96.77%` / `95.88%` / `96.91%`** (1D: `98.84%–99.25%`) | **`+13.14 pp` `Ch1` efficiency jump** from `C3` `880 V` decoupling |
| **Internal Alignment & Residual Bias** | `alignmentbase.csv = 0`; MongoDB `hits` overwritten (`std = 7.2e-15 mm` fake `0`!) | Solved **`dx1 = +0.905 mm, dy1 = -0.036 mm`** (`RMS 1.143 -> 0.364 mm`) | **`|<res>| <= 4.5 μm`** across all 6 views | Exposes & corrects `0.91 mm` physical middle-chamber offset |
| **3D Track `RMSE` (`p50` / `p90`)** | Destroyed before DB write | `0.394 mm` / `0.779 mm` (`chi2_med = 1.317`, `pull_sig = 1.111`) | **`0.307 mm` (`-22.1%`) / `0.550 mm` (`-29.4%`)** (`chi2_med = 1.152`, `pull_sig = 0.917`) | Joint `F*=30` unclipped centroids + `HV*` + 2-pass `align+tune` |
| **Earth-Frame Zenith `theta_earth`** | **Corrupted** (peaks `50°–60°`, **`38,368` fake upward tracks `> 90°`**!) | Flat-sky `cos²θ` match (**`TVD = 0.0425`**, `theta_p50 = 25.14°`) | Flat-sky `cos²θ` match (**`TVD = 0.0627`**, `theta_p50 = 25.82°`) | Proper `station.imu_mount` tare vs legacy hardcoded TBM rotation |
| **Single-Strip / 2D-Pair `0x0000` Clip** | All charge/ADC discarded before MongoDB | `~18.6%` 1D / **`27.62%` 2D chamber** (`77.97 fC` rail harmonics!) | **`3.91%` 1D / `13.25%` 2D chamber** (`155.95 fC` rail, unimodal!) | **`-79%` 1D rail clipping** via `C1` `F* = 30` dynamic range doubling |
| **`Muon::Qc` Automated Verdict** | N/A (`device_id=2` MySQL copy-paste bug found!) | **`SCIENCE_READY` (`13 / 13 PASS`)** | **`SCIENCE_READY` (`13 / 13 PASS` across `28/28` full segments)** | Full offline & online reproducibility |

---

## 3. Forensic Proof of Legacy `muon400_process` & MongoDB Pipeline Weakpoints

Cross-correlating the C++ source audit of `legacy/muon400_process` against the live 5-day MongoDB (`shentie.tracks`, `shentie.tracks_2`), MySQL (`device_4_26_04_24`), and `MuonCore v3` re-analysis of identical raw `.dat` bytes established **8 concrete, empirically proven defects**:

1. **Catastrophic 1-Strip Cluster Deletion (`hit_dec.cc:113-116`)**: `if (continuous_num[cnt] == 1) continue;` deletes every isolated 1-strip muon hit whenever `>= 2` strips fire anywhere on that 256-strip plane. Because `58.4%–61.8%` of genuine vertical MIP clusters in `1.6 mm`-pitch Micromegas are 1-strip clusters (while `0x05` `fired_strips = 2` in `ADAS_Analyse_HIT.v` was satisfied alongside an accompanying noise or CM fluctuation), this single bug destroyed **`> 70%` of genuine 3-layer cosmic tracks** (`316.55 / min -> 91.19–92.08 / min`).
2. **Destructive Overwriting of Measured Hit Coordinates in MongoDB (`std = 7.22 × 10⁻¹⁵ mm`)**: Server-side aggregation across **all `578,247` documents** in `shentie.tracks` proved `hits[1][0] - intercept[0] == 0.000000` and mid-layer triplet interpolation residual `std_dx = 7.22e-15 mm` (IEEE-754 machine epsilon). Legacy `track_seek` overwrote measured detector cluster positions with evaluated points on the fitted straight line (`intercept + z * slope`) — even fabricating 3rd-layer `hits` on 2-layer `tracks_2` events (`nhits == 3` on 100% of `tracks_2`!) — rendering post-hoc alignment or residual QA from MongoDB impossible and hiding a real **`+0.905 mm` Layer-1 mechanical offset**.
3. **Corrupted `angle_earth` / `direction_earth` Coordinate Transform & `device_id = 2` Copy-Paste Bug**: Although `shentie-device-4` lay flat horizontal (`pitch = +0.80°, roll = -1.06°`), MongoDB `shentie.tracks` applied a hardcoded TBM tilt rotation without `imu_mount` tare, shifting `angle_earth` to `50°–60°` with `38,368` unphysical upward tracks (`90°..110°`). Simultaneously, both `online/config/system.json` and all `410,959` MySQL rows in `device_4_26_04_24` carried copy-pasted **`device_id = 2`**.
4. **`1..64, 128..65` ADAS1128 Upper-Half Channel Reversal Forcing `-B` (`ADC - 16384`)**: `unpack_process.cc:217-250, 399` indexed pedestals by arrival position rather than `channel_id`, reversing channels `65..128` and forcing `data_process.sh:349` to hardcode pedestal `16384` (`-B`), injecting static per-channel pedestal offsets directly into linear COG centroids.
5. **0-DoF `tracks_2` (`MIN_LAYER = 2`) Combinatorial Pollution**: `shentie.tracks_2` accumulated `556.23 events/min` (`6.04×` the 3-layer rate), with `6.71%` of tracks leaking into `60°..75°` beyond the `62.8°` 3-layer geometric aperture cutoff.
6. **Zero Common-Mode Filtering, Unflagged `0x0000` Rail Clipping & Unsigned 24-Bit Underflow (`unpack_process.cc:167`)**.
7. **Broken Framing/CRC Skip (`fx3/src/unpack.cpp:98`, `usb_data_separate.cc:350`) & Multi-ADM `min_length` Event Truncation (`hit_reconstruct.cc:479`)**.
8. **Mathematically Incorrect `Landau(x) * Gaus(x)` Pointwise Product Fit (`fit_pro.cc:1319, 1371`)**: Multiplicative Gaussian envelope biases MPV downward by `-28%..-35%` (`20.34 fC` vs true `28.1–32.2 fC`) and exponentially suppresses the physical $1/Q^2$ Rutherford knock-on $\delta$-ray tail above `140 fC`.

---

## 4. Dedicated `dE/dx` Energy-Loss Spectroscopy Special Study

1. **Four-Level Observable Hierarchy (Resolving Why Raw 1D Charge `fig03a` Was Not `dE/dx`)**:
   - **Level 0 — Stage-2 Raw All-Cluster 1D Charge**: Dominated below `20 fC` by off-track random threshold crossings and coherent noise bursts, plus `n × Q_rail` (`78, 156, 234 fC` at `F=15`) saturation pileup spikes.
   - **Level 1 — On-Track 1D View Charge $Q_{1\text{D}}\cos\theta$**: Broad (`FWHM / MPV = 2.64`, `MPV = 16.5 fC`) due to stochastic X/Y inductive avalanche partition variance across orthogonal strip layers.
   - **Level 2 — On-Track 2D Chamber Avalanche Sum $\frac{1}{2}(Q_X + Q_Y)\cos\theta$**: Cancels X/Y charge-sharing partition fluctuations, narrowing relative width by `-42.7%` to **`FWHM / MPV = 1.51`** (`Langau` peak `32.25 fC` all-hit / `29.50 fC` `!AdcSaturated`, matching exact numerical `Landau ⊗ Gaussian` convolution across `3` decades of the $1/Q^2$ $\delta$-ray tail).
   - **Level 3 — 3-Chamber Lowest-2-of-3 Truncated Mean $\langle \mathrm{d}E/\mathrm{d}x\rangle_{\text{trunc}(2/3)}$**: Drops the highest-ionization chamber per track to suppress hard $\delta$-ray fluctuations, achieving **`FWHM / MPV = 0.886`** (`MPV = 28.0 fC`, `FWHM = 24.8 fC`).
2. **Non-Blocking `kCalibFlagAdcSaturated` (`0x20`) Verification**:
   - Upgrading `F = 15 -> F* = 30` reduced 1D on-track cluster clipping from `18.64% -> 3.91%` (and 2D pair clipping from `27.62% -> 13.25%`) while retaining **100.0% of tracks** in reconstruction and flux counting. Note that above `~135 fC` (approaching the `155.95 fC` single-strip rail), filtering strictly on `!kCalibFlagAdcSaturated` introduces a predictable survival roll-off on the extreme $\delta$-ray tail; full-spectrum `Langau` tail fits should fit `[10, 120] fC` on `!AdcSaturated` or include all 2D hits.
3. **Inclined-Track Hardware `0x04` Zero-Suppression Ballistic Deficit**:
   - Across $\theta \in [2.5^\circ, 47.5^\circ]$ ($\sec\theta = 1.001 \to 1.480$), uncorrected $\langle Q_{2\text{D}}\rangle(\theta)$ rises by `+14.0%` rather than `+48.0%` because inclined tracks across the `5 mm` conversion gap project onto `3–5` strips (`5 mm · tan 47.5° ≈ 5.5 mm`), causing peripheral head/tail strips (`< 10.1 fC` hardware `0x04` comparator threshold at `3.25σ`) to be suppressed in `ADAS_Data_Thsel.v` before upload.

---

## 5. New Operational & Offline-Verification Defects Uncovered on the 7h Golden Dataset (`TD-QUAL-23` .. `TD-QUAL-25`)

Running full-loop offline verification (`muon-pipe qc` + `TelemHistorian` forensic audit) on the 7.04-hour Golden Run 1 uncovered **3 real defects** that short smoke tests missed (all registered in [`tech_debt_ledger.yml`](tech_debt_ledger.yml)):

1. **`TD-QUAL-23` (`P1`, `core` + `instrument`) — Synthetic Genesis `gas.operating_state` Seeded with `hv_state = "off"`**:
   - `ConditionsEditor::InitStore` seeds `gas.operating_state` at `valid_from_ns = 0` (`WIN 12`) with `hv_state = "off"` and `chamber_mesh_hv_v = [0, 0, 0]`, whereas `muon-stationd` commits live `hv_state = "on"` (`[879.9, 886.5, 870.6]`) at wall-clock UTC (`2026-12-29T06:52:43Z`). Any offline query falling prior to that wall-clock IOV resolves `hv_state = "off"`, forcing `PlanarGasGainTable::relative_gain_scale = 0.0` and causing `PlanarAcceptanceModel` (`core/conditions/src/v3/exposure.cc:151`) to compute zero expected geometric acceptance (`angular_tvd_vs_cos2 = 1.0 -> REJECT_UNUSABLE`) whenever `>= 1` strip is masked!
2. **`TD-QUAL-24` (`P1`, `core`) — Offline MCAP & Raw `.dat` Frame Timestamp / IOV Anchoring Mismatch (`query_utc_ns = 0`)**:
   - During offline `muon-pipe` replay of raw `.mcap` segments, `BatchFrame` condition slice lookups use the 32-bit FX3 device-relative `8 ns` tick (`0 .. ~25,300 s`, i.e., `1970-01-01`) instead of anchoring frame UTC timestamps via MCAP `/daq/clock_corr` / `Message::logTime` (`1798527165...`), missing all `2026` `LIVE_ONLINE` slow-control IOV windows (`gas.operating_state`, `station.attitude`, `station.extrinsics`). Similarly, on raw `.dat` inputs (`InitialTimestampUtcNs() == 0`), `muon-pipe calibrate --out-candidate` defaulted `valid_from_ns` to wall-clock `NowUtcNs()`, placing candidate pedestals ahead of `query_utc_ns = 0` unless `--override planar.pedestal=...` is passed.
   - Once `gas.operating_state` is anchored (`hv_state = "on"`), offline `muon-pipe` on all 29 segments achieves **`13/13 SCIENCE_READY` (`angular_tvd_vs_cos2 = 0.0627`)** and **`115,708` tracks vs `115,717` live online `piped` tracks (`99.992%` parity — within `9` tracks over 7 hours!)**.
3. **`TD-QUAL-25` (`P2`, `daq` + `instrument`) — Transient Single-Episode Online `DataPublisher` Ring Shedding (`1,606` frames / `0.36%`) at `t = +5.73 h`**:
   - `TelemHistorian` 1-minute rollups proved `0` online frames were shed during `421` of `422` minutes, with a single ~20-second backpressure episode at `t = +5.73 h` (`seg_0022`, `20:36 BJT`) shedding `131` chunks (`1,606` frames = `0.36%`) on the non-blocking live ZMQ/Slab bus while **raw MCAP disk recording preserved `100.00%` of USB bulk-IN frames with zero loss**. Enlarging `SlabStore` / `DataPublisher` ring watermarks or decoupling `piped` output-MCAP segment rotation fsync from the input consumer thread will eliminate even transient live-bus shedding.
