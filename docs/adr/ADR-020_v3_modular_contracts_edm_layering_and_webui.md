# ADR-020 Modular Per-Domain Contracts, 3-Tier `MuonCore` EDM Layering, Synchronized Multi-Domain Replay, and Desktop Real-Time Web UI

Status: Accepted (2026-12-07; supersedes static monolithic `libmuon_contracts_proto.a` and tight `gateway`/`backbone`/`core` coupling noted in [ADR-019](ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md); §4 monolithic `gateway/web/` layout superseded by [ADR-022](ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md); §2 envelope-free JSON condition payloads, `site_origin_mm`/`site_rotation_deg` inside `DetectorGeometry`, and C++ `MakeDefaultShentie()`/`MakeDefaultNankeda()` fallbacks partially superseded by [ADR-028](ADR-028_canonical_condition_representation_formats_genesis_and_legacy_converter.md))
Related: [ADR-002](ADR-002_muon_edm_serialization.md), [ADR-015](ADR-015_repository_and_instrument_layering.md), [ADR-017](ADR-017_calibration_dqm_conditions_and_instrument_coordination.md), [ADR-018](ADR-018_multi_domain_instrument_context_pose_and_threshold_model.md), [ADR-019](ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md), [ADR-022](ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md)

## Decision

1. **Bounded-Context Shared `contracts/` & Thin `Backbone`/`Gateway` Dependency Surface:**
   - Split `contracts/proto/muon/v1/` into independent domain files (`envelope.proto`, `common.proto`, `daq.proto`, `lv.proto`, `hv.proto`, `gas.proto`, `env.proto`, `vibration.proto`, `pose.proto`, `regime.proto`, `telemetry.proto`, `instrument.proto`), each defining explicit `service` RPCs with typed requests/responses (`optional` scalars for partial updates).
   - Export per-domain **`SHARED`** libraries (`Muon::ContractsEnvelope`, `Muon::ContractsCommon`, `Muon::Contracts<Domain>`, plus umbrella `INTERFACE` `Muon::ContractsProto`) and per-domain `contracts.d/<domain>.pb.bin` `FileDescriptorSet` artifacts to eliminate cross-DSO static protobuf registration ODR hazards and cross-domain recompile cascades.
   - `Muon::Backbone` links **`PUBLIC Muon::ContractsEnvelope` only**. `Muon::Gateway` links **`PUBLIC Muon::Backbone` only**, discovering all domain RPC routes and telemetry metrics dynamically via `contracts.d/*.pb.bin` reflection with zero compile-time domain `.pb.h` coupling.

2. **3-Tier Readout / Detector-Topology / Universal `Recon` Architecture & Concurrent Multi-Column EDM:**
   - **Tier 1 (Readout Variant):** Isolate hardware-specific wire codecs and framers (`FX3/ADAS1128` via `Muon::WireFx3` + `IRawStreamFramer` / `IBoardAdapter`, extensible to `WaveformDigi` TPC/FADC front-ends) keyed by generalized `ElecID32`.
   - **Tier 2 (Detector Topology):** Separate `planar_strip` (`StripHit`, `Cluster1D`, `PlanarSpacePointBuilder`) from `tpc_3d` (`TpcHit3D`) behind extended `DetID32`, enabling hybrid `Planar + TPC` telescopes in one pipeline.
   - **Tier 3 (Universal `Recon` Boundary):** Converge all sub-detectors onto hardware- and topology-neutral `SpacePoint3D` (full $3\times 3$ covariance $\Sigma_{xyz}$ + timing) and `Track3D` in detector $\to$ station $\to$ world frames using versioned `station_extrinsics` IOVs.
   - Multiple columns of the same C++ EDM type (`clusters.a`, `clusters.b`, `tracks.ols`, `tracks.ransac`) are supported cleanly per `BatchSchema` tag; `BatchFrame::CommitSlotWritten` runs strictly post-`Process()` to eliminate parallel-branch/tap/sink races, and all intermediate stages support lossless local (`[[outputs]]`) and dynamic remote (`PipelineService.RecordStage` + `PipelineTapSample.column_payloads`) persistence.
   - Organize `IStage` implementations one-stage-per-file across `core/{preprocess,recon,calibration,monitoring}` and fix sparse-COSMIC `CommonModeFilter`, `LayerSpacePointBuilder` pairing/sorting, `ClusterCentroidFitter`, `ZeroSuppressor`, `LinearTrackFitter`, and `BackboneTelemetrySink` trigger row accounting.

3. **Universal `CLI11` & Synchronized Multi-Domain Replay:**
   - Adopt `CLI11` across all 18 workspace binaries (`->envname("MUON_...")`, `set_config`, `fallthrough()`), preserving machine-JSON error contracts (`muon_calib`).
   - Drive fast DAQ (`.dat` w/ unwrapped `8 ns` ticks + `.mcap` w/ `ClockCorrelation`), slow-control `TraceReplayCursor`, and `TbmReplaySource` (`CSV` / `detector_api` `shield_raw` / `shield_ring`) from a unified `ScenarioReplayService` virtual clock into causal `RegimeEngine` $\to$ `ExtrinsicsSynthesizer` $\to$ `conditions.db`.

4. **Desktop Real-Time Control & Telemetry Web UI (`gateway/web/` → superseded by `ui/` in [ADR-022](ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md)):**
   - Select **`P1 = uPlot v1.6.32` (MIT, self-hosted)** over `P2 = Apache ECharts v6.1.0` and `P3 = Plotly.js` for 60 FPS WebSocket rolling time-series paired with high-DPI Canvas 2D statistical histograms and 2D heatmaps served purely by `muon_gatewayd`.
   - *Note (2026-12-11):* [ADR-022](ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md) supersedes the monolithic `gateway/web/` single-page bundle with the dedicated `muon_ui` (`ui/`) repository (`Preact + @preact/signals + preact/compat`, multi-surface `monitor`/`ops`/`workbench` apps installed to `share/muon_gateway/web/<app>`, `@muon/client` & `@muon/elements` SDKs, and `muon-desktop`, while retaining `uPlot v1.6.32` for high-rate time-series alongside modular `Apache ECharts` and on-demand `JSROOT`).

## Why

- Domain teams working on HV, Gas, TBM Regime, or Gateway HTTP views can iterate independently on their `.proto` contracts without recompiling `Backbone`, `DAQ`, or unrelated domain daemons.
- Keeping hardware specifics (`FX3`) and detector specifics (`planar` vs `TPC`) strictly below `SpacePoint3D`/`Track3D` makes downstream world-frame fusion, multi-station correlation, and digital-twin pipelines hardware- and geometry-independent.
- Self-hosting `uPlot` + Canvas 2D inside `gateway/web/` preserves zero-CDN offline operation on remote tunnel sites (`OK3568-C` & desktop stations) while rendering high-rate cosmic histograms and multi-domain time-series cleanly.
