---
name: muon-science-algorithm-tuning
description: >-
  Use whenever designing, modifying, tuning, auditing, or benchmarking scientific
  data pipeline algorithms in MuonCore (pedestal/threshold calibration, common-mode
  filtering, gas-gain normalization, mixed detector variants, clustering, centroid/covariance
  models, 3-zone spacepoint building, 2D/3D track reconstruction, Two-Tier baseline/MVA
  combinatorial selection, detector alignment, 5-stage T1..T5 parameter tuning, Tag-and-Probe
  efficiency, or Muon::Qc data quality control).
---

# Science Pipeline Algorithm Tuning & Verification Playbook

Reference spec: `core/docs/science_pipeline_algorithms.md` (`ADR-021`). Keep this specification synchronized whenever equations, cuts, covariance models, detector variants, or stage behaviors change.

## 1. Literature Reuse & Modular Plugin Flexibility (`Try–Compare–Decide–Reuse`)

1. **Never reinvent established detector/HEP physics**: Ground every stage in peer-reviewed Micromegas, gaseous-detector, and muography methods (Guo 2011 + LM Gaussian pedestal fit, CMS APV25 dense-only median/clipped common-mode subtraction, per-layer Townsend gas-density/HV scaling, Awes 1992 logarithmic centroids, pitch-scaled Gatti–Mathieson 1988 EM deconvolution, Belau 1983 $\eta$-correction, Blobel Millepede physical $Z$-extremum gauge pinning, Friedman 2001 GBDT, EcoMug / PDG cosmic flux).
2. **Preserve configurable alternatives via plugins & Two-Tier scoring**:
   - Keep alternative reconstruction/clustering mechanisms in dynamic plugin libraries (`libmuon_track_fit_2d_plugin.so`, `libmuon_clustering_plugins.so`, `libmuon_mva_recon_plugin.so`).
   - Maintain **Two-Tier Combinatorial Track Selection & 3 User-Selectable Working-Point Policies** (`ITrackQualityScorer` + `TrackWorkingPointEvaluator` + `TrackQualityFlags` bitmasks): **Policy 1** (`dual_working_points` in `T11_dual_working_point_muon.toml`, parallel Tier-1 + Tier-2 in one pass with dual online StateBus topics `pipeline/tracks/{tight,mva}`); **Policy 2** (`analytic_baseline` default in `T1_standard_muon.toml`); **Policy 3** (`gbdt_phys_guarded` in `T12_guarded_mva_muon.toml` with coherent-burst occupancy & open-loop `0.75/0.78` sliding `six_plane_fraction` fallback to `analytic_baseline`); plus standalone Tier-2 (`gbdt_phys`, `mlp_phys`, `svd_qda` in `T8_advanced_mva_muon.toml`, pure C++17 `constexpr` weights with zero external ML runtimes per `ADR-019`).
3. **Keep unverified hardware paths minimal**: Keep prototype subdetectors lacking bench data (e.g., TPC) minimal and interface-focused, while preventing hybrid planar/TPC bitmask collisions (`LayerBitFor`: `0..15` planar, `16..63` TPC).

## 2. Enforce the Four Architectural Regimes

1. **Fast, Robust Real-Time `Preprocess` (Local, Stateless, $O(N_{\text{ch}})$)**:
   - Keep channel zero-suppression thresholds low with per-layer seed/neighbor hysteresis (`3.0σ / 2.0σ`, `signal_adc > 0` on neighbors) so charge-sharing flanks and lower-Landau hits are preserved; exclude coherent EMI bursts from dynamic hot-strip quarantine.
   - Guard per-chip common-mode subtraction with `mode = "dense_only"` (`min_chip_occupancy = 96`) and calibrated-only burst gating so sparse zero-suppressed frames never subtract muon signals; guard `ZeroSuppressor` per chip (sparse vs dense) so hardware-zero-suppressed sparse chips are never destructively double-thresholded.
   - Treat `trigger_id` as synchronization ground truth (`dcm_sync_id != adm_sync_id` warning-only) and preserve upstream UTC epoch `BatchFrame::timestamp_ns()` across `TriggerEventBuilder` so downstream causal IOV lookups succeed.
   - Use per-layer `ref_mesh_hv_v` in `GasGainNormalizer` and `ChannelMap::IsPhysicalChannel` in `BaselineExtractor` / `ThresholdBuilder` for mixed 6-chip (`768 ch`) / 8-chip (`1,024 ch`) ADMs.
2. **Accurate Combinatorial `Recon` (Mixed-Variant & 3-Zone Safe)**:
   - Normalize all combinatorial features by per-layer avalanche MPV ($Q / Q_{\text{mpv},l}$) and expected normal-incidence strip multiplicity $N_{\text{exp}}(p_l, d_{\text{gap},l})\sec\theta_{\text{proj}}$ across `0.4×384`, `0.8×512`, `1.0×384`, and `1.6×256` variants.
   - Enforce the **3-Zone Spatial Aperture Model** (`Box2dMm`):
     - `readout_box_mm`: active unmasked strip envelope (`PlanarSpacePointBuilder::WithinReadoutBox`).
     - `fiducial_box_mm`: 50% efficiency boundary (`CheckMissingPlaneFiducial` on missing-plane extrapolation).
     - `calib_core_box_mm`: undistorted drift-field plateau inset by $\max(15\text{ mm}, 3 d_{\text{gap}})$ (`CosmicTrackAligner`, `TagAndProbeEfficiencyQc`, `TrackingStatisticalQc`, and `AlignmentResidualQc`).
3. **Dedicated 5-Stage Offline/Testbench Parameter Tuning (`muon_calib tune` / `muon-pipe tune`, `T1..T5`)**:
   - Keep parameter tuning a separate commissioning procedure producing immutable `layer_tuning_profile` IOVs: `T1` unconstrained 3-zone & Tag-and-Probe profiling -> `T2` core Landau MPV $Q_{\text{mpv},l}$ -> `T3` idempotent 1-per-layer studentized pull `pos_sigma_scale` -> `T4` HV-off negative-control audit WITH the tuned profile -> `T5` qualification gate & IOV publish.
4. **Epoch-Scoped `Calibration` & Modular `Muon::Qc`**:
   - Ignore unverified legacy `alignmentbase.{csv,txt}` / `rotatebase.{csv,txt}` in `DetectorGeometry::LoadFromLegacySiteDir`; pin physical $Z$-extremum layers ($\arg\min_l z_l$, $\arg\max_l z_l$) in `CosmicTrackAligner` (supporting non-monotonic-$Z$ stacks like `150test/fullsys` and Reference-Telescope + 4-DOF DUT calibration via `LayerRole::kTracker`/`kDut` in `T9_dut_calibration_bench.toml`, plus 4-layer `T10_4layer_muon.toml` with auto `min_layers = TrackerLayerCount()`) using `alignment_mode = "base_survey_only"` + 6-gate `EvaluateAlignmentShadowCanary`, governed online by `CampaignConfig.alignment_policy` (default `"stage_for_approval"`).
   - Resolve physical mounting pose via `station_extrinsics` Pose IOV (`muon_calib publish-pose`) > CLI `--mount-rotation` / TOML `mount_rotation_deg` > `system.json` fallback, feeding `90×72` tilt-aware quadrature `AngularExposureQc` (15 exact $6^\circ$ zenith bins with $90^\circ$ folding).
   - Use modular `Muon::Qc` (`IQcComponent` registry, 9 built-in components including `DutCalibrationQc` and sliding-window `PullRingBuffer`, 6 declarative `core/configs/qc/*.toml` profiles) and canonical `UsabilityStatus` verdicts: `SCIENCE_READY`, `RECALIBRATION_NEEDED`, `DEGRADED_USABLE`, `REJECT_UNUSABLE`, `INCONCLUSIVE_LOW_STATS`.

## 3. Mandatory Verification & Statistical Checklist

1. **First-Principles Rate & Reference-Tool Audit**: Cross-check observed track rates against exact 2D $(\theta,\phi)$ `DetectorGeometry` aperture integration + EcoMug/PDG flux (`~9.85 Hz` horizontal `409.6² mm²` @ `H=300 mm`), and audit legacy utilities before trusting them (`legacy/muon_tools/rate_estimate` defaulted `--angle 55°` -> `3.63 Hz`).
2. **HV-Off Negative Controls & Backup Datasets**: Verify `< 0.5%` fake tracks/event (`>99%` suppression) on single-layer HV-off 2L-triggered runs (`seg_0002`), `0.00 Hz` on all-HV-off baselines, and mine additional golden datasets (`testdata/golden/`) whenever clues are ambiguous.
3. **Unbiased $N$-Layer Sideband-Subtracted Tag-and-Probe Efficiency**: Report both 2D layer efficiency (`4P` tag) and single-axis strip efficiency (`5P` tag) inside `calib_core_box_mm` with annular/1D sideband subtraction (`0.000` on HV-off layers).
4. **Exact 1-per-Layer Inlier Studentized Pulls (`RMSE` $\ne$ Pull)**:
   - Select **strictly the single closest 2D inlier SpacePoint per layer** in detector frame (never looping over all combinatorial split-cluster ghost SpacePoints in the event!) and include the full projected variance $\sigma_{\text{eff},x}^2 = \text{cov}_{xx} + \sigma_{\text{MCS},l}^2 + k_x^2(\text{cov}_{zz} + c_{\text{drift},l}^2) - 2 k_x \text{cov}_{xz}$ before subtracting $(H C_\tau H^T)_{ll,x}$.
   - Verify $p_{l,x}, p_{l,y} \sim \mathcal{N}(0,1)$ ($\sigma_{\text{MAD}} \in [0.80, 1.25]$), full-plane $\text{median}(\chi^2_{\nu=2}) \approx 1.386$, and $p$-value uniformity.
5. **Sync & Verify**: Update `core/docs/science_pipeline_algorithms.md`, run `muon agents sync`, and run `muon verify core`.
