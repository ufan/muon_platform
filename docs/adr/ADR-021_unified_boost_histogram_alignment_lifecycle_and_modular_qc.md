# ADR-021 Unified `Boost.Histogram`, Infrequent QC-Gated Detector Alignment, Dual 3D/2D Track Fitters & Modular `Muon::Qc`

Status: Accepted (2026-12-09; partially superseded by [ADR-026](ADR-026_unified_conditions_architecture_iov_and_precedence.md), [ADR-028](ADR-028_canonical_condition_representation_formats_genesis_and_legacy_converter.md), and [ADR-029](ADR-029_calibration_lifecycle_management_certificates_and_cascade_governance.md): replaces stage-divergent `--mount-rotation` precedence with unified 3-tier `P3 > P2 > P1` + `[conditions.{sources,defaults,bindings}]`, replaces in-place `--publish-conditions` writes with `[calibration]` certificates + Candidate Overlays + 5-gate `promote`, renames `detector_alignment` / `layer_tuning_profile` into orthogonal `planar.alignment` / `planar.chamber_response` (`chamber -> views[]`), and upgrades solid-rectangle `AngularExposureQc` to `ExposureEpochSummary` + `IAcceptanceModel`)
Extends: [ADR-017](ADR-017_calibration_dqm_conditions_and_instrument_coordination.md), [ADR-018](ADR-018_multi_domain_instrument_context_pose_and_threshold_model.md), [ADR-019](ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md), [ADR-020](ADR-020_v3_modular_contracts_edm_layering_and_webui.md)

## Decision

1. **Single Unified `Boost.Histogram` Engine (`P1`) Across Latency, Science, Calibration, DQM & QC:**
   - Adopt the minimal standalone header-only **`Boost.Histogram`** closure (`platform/third_party/boost_histogram/`, 7 header-only `boostorg/*` modules: `histogram`, `config`, `core`, `mp11`, `variant2`, `throw_exception`, `assert` — `313` headers, `1.43 MiB`, `BSL-1.0`) as the **single unified histogram & profile library** across `MuonCore`, retiring both `HdrHistogram_c` (`P2` fallback) and `Apache DataSketches tdigest` (`P3`).
   - Encapsulate `<boost/histogram.hpp>` strictly inside `.cc` translation units behind pImpl / thin domain wrappers (`NodeMetrics`, `Muon::Qc`, `Muon::Monitoring`) and accumulate thread-locally (`tbb::enumerable_thread_specific`) with `operator+=` reduction (`1.84–1.86 ns/event` on 4 threads).
   - Stage execution latencies in `NodeMetrics` use a 2560-bin `Log2Transform` `Boost.Histogram` (`64` sub-bins per $\log_2$ octave over `[1.0, 2^40]` ns, `20.5 KB` vs `254 KB` for `HdrHistogram_c` — `12.4x` smaller per-worker RAM on `OK3568-C`, `0.54%` log-interpolated quantile resolution, bit-exact projection onto `latency_log2_ns_bins[0..39]`, and zero C static library export glue).
   - Online 1D/2D physics distributions (`theta`, `phi` circular, 2D `sky`, 2D `impact`, `rmse`, `cluster_charge`, `cluster_width`, per-plane Welford residual profiles) are accumulated server-side in C++ and published via `Histogram1DSnapshot` / `Histogram2DSnapshot` in `telemetry.proto`.

2. **Internal Detector Alignment as an Infrequent, QC-Monitored Calibration Artifact (`detector_alignment` IOV):**
   - Internal planar layer alignment `(dx_l, dy_l, dz_l, dphi_l)` is **never** fitted inline per batch; it is stored as an immutable `detector_alignment` IOV in `conditions.db` (`geometry_epoch_id`) and composed onto base survey `DetectorGeometry` via `CachedIovResolver`.
   - Recognizing that station pose tilts (gravity sag changes) and frequent environmental shock/vibration (TBM excavation, transport) are normal field occurrences that routinely perturb factory plane alignment, Alignment QC monitors unbiased per-layer Welford residual profiles continuously during `QUIET` windows — opening a post-settling verification window after pose changes or shock subsidence and triggering generalized $N$-layer Millipede re-calibration + 6-criteria **Shadow-Canary Qualification** only when sustained statistically significant drift is confirmed.

3. **Dual Configurable 3D Coupled (Default) & 2D Decoupled (Plugin) Track Fitters:**
   - Default topologies (`T1_standard_muon.toml`) use **3D coupled track fitting** (`RansacWeightedTrackFitter` / `LinearTrackFitter` solving coupled $4\times 4$ 3D WLS with full $3\times 3$ layer rotation + offset alignment, directional 1D strip projections, and full diagonal + off-diagonal track covariances).
   - Separate **2D decoupled offset-only track fitters** (`Decoupled2dLinearTrackFitter`, `Decoupled2dRansacTrackFitter`) are provided as an independent shared plugin library (`libmuon_track_fit_2d_plugin.so`, declaratively loadable in TOML via `[pipeline] plugins = [...]`) so users retain full freedom to select 2D offset-only reconstruction.

4. **Hardware-Grounded FX3 Sync, Per-Layer Gain Reference, Two-Pass CM & Proven Micromegas Clustering:**
   - **FX3-ADAS1128 Event Sync**: `trigger_id` is the authoritative event-synchronization ground truth; `dcm_sync_id != adm_sync_id` (`kParseErrSyncMismatch`) is recorded strictly as a diagnostic warning counter, never dropping frames.
   - **Per-Layer Gas-Gain Reference**: `GasGainNormalizer` normalizes collected charge by dividing by per-layer Townsend factor $f_l(T, P, V_l) = G_l(T, P, V_l) / G_{l,\text{ref}}(T_{\text{ref}}, P_{\text{ref}}, V_{l,\text{ref}})$ anchored to each layer's nominal reference operating point $(T_{\text{ref}}, P_{\text{ref}}, V_{l,\text{ref}})$ and ADAS1128 `fc_per_adc()` calibration.
   - **Two-Pass Common-Mode Filter**: Pass 1 unclipped chip median $m_0$ followed by Pass 2 $k\sigma$-clipped mean around $m_0$ in zero-allocation TLS scratch buffers.
   - **Micromegas Strip Clustering & Backup Plugins**: Default `StripClusterFinder` + `ClusterCentroidFitter` adopt COMPASS/ATLAS-style **dead/masked-strip-only gap bridging + proportional valley-strip charge sharing + Awes (1992) logarithmic charge weighting (`w0 = 4.5`)** (empirically verified on `shentie-device-3` cosmic data to improve unbiased Layer-1 LOO spatial MAD by `-29.9%` from `0.745 mm` to `0.522 mm`), while alternative established methods (`MathiesonPeakClusterFinder`, `BelauEtaCentroidFitter`, `GaussianParabolaCentroidFitter`) ship in `libmuon_clustering_plugins.so`.
   - Keep TPC prototype stages minimal and interface-focused until physical TPC hardware is available.

5. **Extensible `Muon::Qc` Architecture & Self-Describing Data Usability Statuses:**
   - Extract QC into a plugin-extensible `Muon::Qc` library (`IQcComponent` registry + 9 built-in components including `DutCalibrationQc` + 6 declarative TOML profiles in `core/configs/qc/`) using self-describing run usability statuses: **`SCIENCE_READY`**, **`RECALIBRATION_NEEDED`**, **`DEGRADED_USABLE`**, **`REJECT_UNUSABLE`**, and **`INCONCLUSIVE_LOW_STATS`**.

6. **Mixed Detector Variants, 3-Zone Spatial Apertures & Dedicated 5-Stage Parameter Tuner (`LayerTuningProfile` IOV):**
   - Support mixed detector variants (`0.4×384`, `0.8×512` 8-chip ADM with `ChannelMap::IsPhysicalChannel`, `1.0×384`, `1.6×256`, minimal `TPC`, and non-monotonic-$Z$ stacks via physical $Z$-extremum alignment gauge pinning) with 3 nested per-layer spatial zones (`readout_box_mm`, `fiducial_box_mm`, `calib_core_box_mm`).
   - Separate commissioning parameter tuning into an explicit 5-stage offline/testbench workflow (`muon_calib tune` / `muon-pipe tune`, `T1..T5`) publishing immutable `layer_tuning_profile` IOVs.

7. **Two-Tier Combinatorial Track Quality Selection & `"stage_for_approval"` Online Alignment Policy:**
   - Provide **Tier 1** (`analytic_baseline`, default in `T1_standard_muon.toml`) for predictable, explainable MPV- and pitch-normalized analytical physics selection alongside **Tier 2** (`libmuon_mva_recon_plugin.so` + `T8_advanced_mva_muon.toml`, zero external ML dependencies) offering learned variant-normalized `gbdt_phys` (recommended MVA default), `mlp_phys`, and `svd_qda` scorers behind `ITrackQualityScorer`.
   - Default `CampaignConfig.alignment_policy` to `"stage_for_approval"` (staging post-pose-shift / post-shock alignment alerts for operator approval via `RunCalibration(kind="alignment")`, with `"auto_shadow_canary"` and `"monitor_only"` configurable).

## Why

- Unifying on `Boost.Histogram` eliminates 5 fragmented DIY histogrammers plus 2 extra third-party packages (`HdrHistogram_c`, `tdigest`), cuts per-worker stage-metric RAM by `12.4x` on `OK3568-C`, and avoids `tdigest`'s `11.5%` bimodal `p95` cliff error at negligible (`+1.6 ns/batch`) runtime delta.
- Preserving both 3D full-alignment and 2D offset-only track fitters plus alternative Micromegas clustering plugins via declarative TOML `[pipeline] plugins` gives physicists and field operators complete algorithmic configurability without core bloat.

## Revision Notes

- **2026-12-11:** Expanded `Muon::Qc` to 9 built-in `IQcComponent`s by adding `DutCalibrationQc` and `LayerRole` (`tracker`/`dut`) for unbiased Reference-Telescope + 4-DOF DUT calibration (`T9_dut_calibration_bench.toml`, `dut_calibration_bench.toml`); added 4-layer `T10_4layer_muon.toml` with automatic `min_layers = TrackerLayerCount()`; replaced frozen 10k pull vectors with bounded per-`(layer, axis)` sliding-window `PullRingBuffer`; upgraded `AngularExposureQc` to `90×72` tilt-aware quadrature with exact `15×6°` zenith bins and `90°` folding; and enforced authoritative v3 `detector_alignment` and `station_extrinsics` Pose IOV precedence (`muon_calib publish-pose`) while ignoring unverified legacy `alignmentbase.{csv,txt}` and `rotatebase.{csv,txt}`.
