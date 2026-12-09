---
name: muon-science-algorithm-tuning
description: >-
  Use whenever designing, modifying, tuning, auditing, or benchmarking scientific
  data pipeline algorithms in MuonCore (pedestal/threshold calibration, common-mode
  filtering, gas-gain normalization, clustering, centroid/covariance models, spacepoint
  building, 2D/3D track reconstruction, detector alignment, efficiency estimation, or
  data quality control). Enforces literature reuse, Preprocess-vs-Recon boundaries,
  HV-off negative controls, backup-data forensics, Tag-and-Probe efficiency, empirical
  hit-range verification, and studentized pull/chi-square statistical verification.
---

# Science Pipeline Algorithm Tuning & Verification Playbook

Reference spec: `core/docs/science_pipeline_algorithms.md`. Keep this specification synchronized whenever equations, cuts, covariance models, or stage behaviors change.

## 1. Literature Reuse & Modular Plugin Flexibility (`Try–Compare–Decide–Reuse`)

1. **Never reinvent established detector/HEP physics**: Ground every stage in peer-reviewed Micromegas, gaseous-detector, and muography methods (e.g., Guo 2011 + LM Gaussian pedestal fit, CMS APV25 median/clipped common-mode subtraction, Townsend gas-density/HV scaling, Awes 1992 logarithmic centroids, Gatti–Mathieson 1988 EM deconvolution, Belau 1983 $\eta$-correction, Blobel Millepede weak-mode gauge pinning, EcoMug / PDG cosmic flux).
2. **Do not hard-code one irreversible choice when valid alternatives exist**: Keep alternative reconstruction/clustering mechanisms as independent `IStage` dynamic plugin libraries (`.so`, loaded via `--plugin`) with sensible defaults in TOML (e.g., coupled 3D WLS with 6-DOF alignment by default alongside decoupled 2D WLS with offset-only alignment).
3. **Keep unverified hardware paths minimal**: When a prototype subdetector (e.g., TPC) lacks real hardware bench data, keep its algorithm implementation minimal and focus on clean EDM/interface extensibility.

## 2. Enforce Architectural Stage Boundaries

1. **Fast, Robust Real-Time `Preprocess` (Local, Stateless, $O(N_{\text{ch}})$)**:
   - Keep channel zero-suppression thresholds low with seed/neighbor hysteresis (`3.0σ / 2.0σ`) so charge-sharing cluster flanks and lower-Landau ionization hits are never truncated.
   - Guard per-chip common-mode subtraction with a dense-occupancy check (`mode = "dense_only"`) so hardware-zero-suppressed sparse frames never subtract muon hits as baseline.
   - Treat hardware `trigger_id` as event-synchronization ground truth; treat `dcm_sync_id` / `adm_sync_id` mismatches as advisory DQM warnings, never fatal frame drops.
   - Explicitly document every calibration normalization reference (electronic `fC/ADC` charge-range reference, dimensionless channel gain `1.0`, and environmental Townsend reference $(T_{\text{ref}}, P_{\text{ref}}, V_{\text{mesh,ref}})$).
2. **Accurate Combinatorial `Recon` (Joint HEP Pattern Recognition)**:
   - Place multi-plane ambiguity resolution and noise-rejection purity gates in `Recon` over the joint `(Track, SpacePoint, Cluster1D)` tuple—never by raising global `Preprocess` thresholds.
   - Trade **topological redundancy** against **correlated gas-avalanche ionization & kinematic evidence**:
     - Full 6-of-6 coincidence tracks ($\nu = 2$) retain full single-plane Landau acceptance (rejecting only double-pedestal-noise 2D pairs).
     - Single-missing-plane 5-of-6 rescue tracks ($\nu = 1$) lack orthogonal confirmation on their 1D layer and MUST exploit correlated multivariate observables (2D anchor gas-avalanche charge & XY charge-sharing PCA/asymmetry, 1D rescue cluster charge/S/N/multiplicity conditioned on track inclination $\sec\theta$ and plane hit multiplicity, local active hitrange containment on the unmeasured extrapolated axis, and calibrated $\chi^2(\nu)$ probability).
3. **Epoch-Scoped `Calibration` & Actionable `QC`**:
   - Never run track-based detector alignment as a per-batch mutating stage. Run alignment as an event-driven (pose shift, shock/vibration) or low-cadence IOV calibration gated by `EvaluateAlignmentShadowCanary` (`tracks_used`, convergence, Hessian $\kappa$, non-regressing RMS, shift/rotation bounds).
   - Use domain-meaningful operational QC status names (e.g., `QUALIFIED`, `DEGRADED`, `NON_VIABLE`), never vague letter grades (`'A'`, `'B'`).

## 3. Fast C++ In-Memory Forensic Harnesses

- Avoid dumping multi-hundred-MB unfiltered JSONL files when evaluating multi-run or 24h soak campaigns. Build a small standalone C++17 `IDataSink` analyzer in `testdata/scratch/<study>/` linking `Muon::Core` directly in memory (~2 s per 87k-event segment). Never write inside `testdata/golden/`, `legacy/`, or `study/`.

## 4. First-Principles Physical Bounds & Reference-Tool Audits

1. **Absolute Cosmic-Ray Rate Cross-Check**: Validate observed track rates against exact 2D $(\theta,\phi)$ telescope aperture integration and EcoMug / PDG sea-level muon flux, weighted by measured per-plane efficiencies ($\prod_{p=1}^6 \epsilon_p$ for 6-of-6 and the exact binomial ceiling $R_{6\text{P}}\sum_{p=1}^6 (1-\epsilon_{5\text{P},p})/\epsilon_{5\text{P},p}$ for genuine 5-of-6 rescue).
2. **Audit Reference Utilities Before Trusting Them**: Always inspect the source code and CLI defaults of legacy/reference tools (e.g., `legacy/muon_tools/rate_estimate` defaulted `--angle` to `55°` -> `3.63 Hz` instead of `0°` -> `9.85 Hz`, lacked `t >= 0` ray checks, and leaked heap matrices).

## 5. Mandatory Multi-Dataset & Negative-Control Matrix

Test every algorithm or cut modification across all four regimes—and **mine additional backup datasets (`testdata/golden/`) whenever clues are inconclusive**:

1. **Zero-Amplification & Partial-HV Negative Controls**:
   - All-HV-off baselines and HV-on electronics-only / no-gas captures (`0.00 Hz` tracks required).
   - **Single-layer HV-off (`0 V`) captures under 2-layer hardware triggers** (e.g., `seg_0002`): verify that 2-layer muons + random $3\sigma$ 1-strip pedestal noise on the dead layer do NOT produce fake 5-of-6 tracks. Can also pair masked 6-of-6 real tracks (pure signal) against single-layer HV-off 5-of-6 tracks (pure hardware noise background) for unbiased data-driven ROC optimization.
2. **Hardware Trigger-Mode Cross-Checks**: Compare `2-layer`-triggered runs (high 2-layer muon + 3rd-layer noise combinatorics) against `3-layer` (`3layer_2hit`) hardware-triggered runs.
3. **Multi-Epoch Field & Soak Campaigns**: Cross-check historical campaigns (e.g., October) against multi-hour/24h steady-state soak captures (e.g., December) on the same detector/pose.
4. **Stage-by-Stage Ablation**: Isolate each modified stage one at a time on identical inputs so regressions or gains are attributed to exact mechanisms.

## 6. Efficiency, Statistical Pulls & Empirical Fiducial Boundaries

1. **Unbiased Sideband-Subtracted Tag-and-Probe Efficiency**:
   - Never estimate plane efficiency circularly from `6P / (6P + 5P)`.
   - Use clean 2D avalanche tags on the two non-probe layers ($\theta \le 22^\circ$, central undistorted fiducial core) and subtract local sideband accidental probability:
     $$\hat{\epsilon} = \frac{f_{\text{sig}} - p_{\text{acc}}}{1 - p_{\text{acc}}}$$
   - Report both **4-plane tag total efficiency** (captures correlated 2D gas-gap pillar/spacer losses) and **5-plane tag single-axis strip efficiency** (governs genuine 5-of-6 binomial rate). Verify $\hat{\epsilon} \approx 0.0\%$ on HV-off layers.
2. **Statistical Pull, $\chi^2(\nu)$, and $p$-Value Verification (`RMSE` $\ne$ Pull)**:
   - Raw 6-plane track `RMSE` ($\nu = 2$) follows a Rayleigh distribution plus Molière multiple-scattering tails—never judge covariance health from `RMSE` alone.
   - Verify **Studentized / Leave-One-Out residual pulls** $p_1 = r_{\text{LOO},1} / \sigma_{\text{LOO},1}$ against $\mathcal{N}(0, 1)$ ($|\mu| \le 0.05$, $\sigma_{\text{MAD}} \in [0.90, 1.10]$), check $\text{median}(\chi^2_{\nu=2}) \approx 2\ln 2 = 1.386$, and check upper-tail $p$-value uniformity across $[0.1, 1.0]$.
   - Calibrate single-plane variance $\sigma_{\text{eff}}^2(N_s, \text{S/N}, k)$ empirically across strip multiplicity $N_s$ (accounting for coarse 2-strip threshold discretization on wide strip pitch), inclined drift-gap longitudinal ionization clustering ($\propto k^2$), and multiple Coulomb scattering rather than assuming normal-incidence test-beam formulas.
3. **Empirical Fiducial & Hit-Range Boundary Assessment**:
   - Do not trust arbitrary geometry/hitrange config numbers without profiling unconstrained (`enforce_hitrange = false`) real data across all strips: check unmasked live strip envelope, Tag-and-Probe edge efficiency roll-off, and drift-frame electric-field inward residual bias $\langle u_{\text{meas}} - u_{\text{pred}}\rangle$. Distinguish **active readout acceptance** (outermost live strips), **missing-plane extrapolation aperture** (50% efficiency boundary), and **undistorted calibration core** (flat plateau free of edge E-field pull, used for alignment & plateau efficiency).

## 7. Evidence-Rich Reporting & Reproducible Specification

- Back every tuning conclusion with multi-panel distribution charts (rates vs theory, charge/residual forensics, Tag-and-Probe efficiencies, studentized pulls & $p$-values) and per-stage ablation tables on real data—never vague simplified tables.
- Update `core/docs/science_pipeline_algorithms.md` with rationale, exact equations, covariance propagation, literature citations, and `file:line` references, then run `muon verify core`.
