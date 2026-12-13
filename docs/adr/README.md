# Architecture decision index

Status: current (index).

## Product and system

Re-baselined on 2026-10-25: each ADR below states the decision in force in short form, with its
alternatives where they mattered; the earlier long text and option studies are in git (tag
`docs-pre-cleanup`). All were confirmed by the owner on 2026-10-26 (005 merged into 003). ADR-011 keeps its
original form; ADR-015 restates the repository layering of the retired ADR-012.

Grouped by topic; numbers are permanent identifiers and are never reused or renumbered.

### Scientific processing and data

| ADR | Decision | Status |
|---|---|---|
| [001](ADR-001_reconstruction_runtime.md) | Reconstruction is an in-process DAG (`oneTBB` per [019](ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md); originally `Taskflow`), not services | Accepted; updated by [016](ADR-016_edge_buildroot_and_multi_backend_analytics.md) and [019](ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md) |
| [002](ADR-002_muon_edm_serialization.md) | Muon EDM is the scientific contract; serialization outside algorithms | Accepted; partially superseded by [016](ADR-016_edge_buildroot_and_multi_backend_analytics.md) |
| [008](ADR-008_data_sources_and_verification.md) | Offline data for components, live and replay for the online pipeline; no physics simulation | Accepted |
| [011](ADR-011_test_data.md) | Versioned, immutable test datasets; bytes host-local, catalog in git | Accepted; amended 2026-10-23 |

### Hardware domains

| ADR | Decision | Status |
|---|---|---|
| [003](ADR-003_hardware_domains_services_and_controllers.md) | Hardware domains: services and controllers; DAQ on a dedicated link | Accepted; updated by [016](ADR-016_edge_buildroot_and_multi_backend_analytics.md) and [019](ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md) |
| [014](ADR-014_hardware_domains_transports.md) | Hardware domains: slow-control transports. Device map, bus owner per port, Modbus RTU now | Accepted; extended by [018](ADR-018_multi_domain_instrument_context_pose_and_threshold_model.md) |

### Product and deployment

| ADR | Decision | Status |
|---|---|---|
| [007](ADR-007_digital_twin.md) | Layered product architecture with a digital twin | Accepted |
| [004](ADR-004_deployment_and_updates.md) | ARM64 edge, systemd, Debian packages; versioned config; version model open | Accepted; partially superseded by [016](ADR-016_edge_buildroot_and_multi_backend_analytics.md) |
| [016](ADR-016_edge_buildroot_and_multi_backend_analytics.md) | OK3568-C edge target, hybrid DAQ tap, HTTP/WS edge API and multi-backend EDM I/O (Binary, ROOT, Parquet) | Accepted; BSP/transport parts superseded by [019](ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md) |
| [017](ADR-017_calibration_dqm_conditions_and_instrument_coordination.md) | Calibration, online DQM (`muon_dqm`), SQLite+CSV conditions store, Standalone Asio + unified `HFSM2` instrument coordination | Accepted; partially superseded by [018](ADR-018_multi_domain_instrument_context_pose_and_threshold_model.md), [019](ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md), and [023](ADR-023_instrument_control_model_and_recipes.md) |
| [018](ADR-018_multi_domain_instrument_context_pose_and_threshold_model.md) | Multi-domain instrument v2 (`SafetySupervisor` × `Lifecycle` × `Context`), 3-way thresholds + `HitCalibrator`, 3-DB split, `muon_regimed` context/ring fusion, `StationExtrinsics` and pure-consumer TSDB tap | Accepted; partially superseded by [023](ADR-023_instrument_control_model_and_recipes.md) |
| [019](ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md) | Unified v3 architecture: `Protobuf + ZeroMQ` `Muon::Backbone`, outer `Muon::Gateway`, `contracts/wire` `CommsChampion`, standalone `MuonCore` (`oneTBB` configurable DAG + `NodeTap`), extracted `daq/`, `MuonCMake`, and verified OK3568-C BSP6 baseline | Accepted; amended (§3 `Muon::InstrumentSdk::Fx3`) by [023](ADR-023_instrument_control_model_and_recipes.md) |
| [020](ADR-020_v3_modular_contracts_edm_layering_and_webui.md) | Modular shared `contracts/`, 3-tier `MuonCore` EDM layering (Planar + TPC + Recon), multi-column concurrency & persistence, synchronized multi-domain replay, universal `CLI11`, physics optimization, and `uPlot` Web UI | Accepted; Web UI §4 superseded by [022](ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md) |
| [021](ADR-021_unified_boost_histogram_alignment_lifecycle_and_modular_qc.md) | Unified standalone `Boost.Histogram`, QC-monitored `detector_alignment` IOV lifecycle, dual 3D/2D track fitters, proven Micromegas clustering + plugin backups, and modular `Muon::Qc` | Accepted |
| [022](ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md) | Omni-channel UI suite (`ui/`: `Preact + Signals`, `Dockview`, `XYFlow + ELK`, modular `ECharts + uPlot + JSROOT`), 5 persona-separated surfaces (`monitor`, multi-window `operator`, pluggable `workbench` + workstation `Workbench Replay` vs. `muon-sim` HIL, dual-plane/2-mode `muonctl`, dual-topology `muon-desktop` + `Muon::InstrumentSdk`), role-partitioned `ConfigService`, ISA-101 zero-green grammar, and 3-tier SDK/Web Components | Accepted; partially superseded / extended by [023](ADR-023_instrument_control_model_and_recipes.md), [024](ADR-024_client_state_architecture_mvi.md), [025](ADR-025_control_authority_and_access_governance.md) |
| [023](ADR-023_instrument_control_model_and_recipes.md) | Unified 8-axis Instrument Control Model, 4-region `HFSM2` in `Muon::InstrumentCore`, data-driven recipes & policy plug-ins, shared `Muon::Component` definition layer with the science pipeline, 4-tier configurability (`T0..T3`), `InstrumentControlService` + Action Catalog, proxy-only domain command path, 5-tier `muonctl`, and optional `Muon::InstrumentSdk::Fx3` | Accepted (confirmed 2026-12-14); partially supersedes [017](ADR-017_calibration_dqm_conditions_and_instrument_coordination.md), [018](ADR-018_multi_domain_instrument_context_pose_and_threshold_model.md), [022](ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md) and amends [019](ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md) |
| [024](ADR-024_client_state_architecture_mvi.md) | Backend-authoritative MVVM/MVI client state architecture on `@preact/signals`, `@muon/contracts`, `@muon/station-store`, `@muon/intents`, `@muon/domains`, `@muon/elements`, `@muon/extensions` (`SurfaceProfile`), and `@muon/devtools` isolation | Accepted (confirmed 2026-12-14); extends [022](ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md) |
| [025](ADR-025_control_authority_and_access_governance.md) | Offline-capable local accounts & scoped API tokens, Action Catalog role allow-lists, `RpcEnvelope` principal propagation, `SO_PEERCRED` local break-glass, and product-specific secure defaults | Accepted (confirmed 2026-12-14); fulfills [022](ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md) §7 & [023](ADR-023_instrument_control_model_and_recipes.md) |

### Repositories

| ADR | Decision | Status |
|---|---|---|
| [015](ADR-015_repository_and_instrument_layering.md) | One repository per domain; an instrument layer coordinates; dependencies point one way | Accepted; extended by [019](ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md) and [022](ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md) |

## Retired

| ADR | Topic | Status |
|---|---|---|
| 005 | Domain controllers | Merged into 003 (2026-10-26) |
| 006 | AI-assisted engineering | Retired 2026-10-26 |
| 009 | Workspace and repository model | Retired 2026-10-26 |
| 010 | Spec-driven domain iteration | Retired 2026-10-26 |
| 012 | Repository baseline and workflow | Retired 2026-10-26; repository layering restated as ADR-015 |
| 013 | Work discovery and session scope | Retired 2026-10-26 |

Project-management rules from 006, 009, 010, 012 and 013 now live in the
[engineering process](../../governance/engineering_process.md); their text is in git. Numbers are not reused.

## Maintaining the record

- Use ADRs for consequential choices with alternatives and lasting implications. Small
  decisions live in the document they change (a [decision log](../../governance/decision_log.md)
  entry may point to it) and implementation details in component docs.
- Edit proposed ADRs during review. Correct wording, links and factual errors in place; record
  meaningful clarifications in a revision note.
- For a material change to an accepted decision, add a new ADR. Identify the exact decisions or
  sections it supersedes, and add reciprocal links to the affected ADRs. Preserve their rationale.
- Platform ADR numbers are unqualified (`ADR-006`). A repository's own decision records keep their
  numbering and are qualified outside that repository, like requirement IDs ([engineering process §3](../../governance/engineering_process.md#3-requirement-ids)):
  `daq:ADR-006` is the DAQ decision on online event building, not platform ADR-006.
- Distinguish related or extending decisions from replacement. For partial supersession, state
  what remains in force; a later number alone does not override earlier text.
- Update this index and the relevant current architecture or workflow guidance in the same change.
  Keep the flat folder as it grows; expand the topic index rather than renumbering or moving history.
