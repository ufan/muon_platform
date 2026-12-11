# Contract changes

Reconciled 2026-12-08. Paths below are workspace-relative. Current ownership follows accepted
[ADR-019](../../docs/adr/ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md),
[ADR-020](../../docs/adr/ADR-020_v3_modular_contracts_edm_layering_and_webui.md) and the
[repository model](../../docs/architecture/repository_model.md).
An existing file establishes an artifact location, not approval or v3 conformance.

| Contract | Current artifact / ownership | Earlier artifact retained in checkout | Planning / compatibility status |
|---|---|---|---|
| Device state machine | `daq` implementation; target profile `daq/ref/fx3/gen1/profile.yaml`; test table `daq/tests/contracts/daq_device.yaml` | `core/contracts/science/fsm/daq_device.yaml` (v2, 9-state lifecycle) | Task 4 milestone and DAQ-13…16 approvals retained; baseline and table conformance evidence still required. Do not infer the two tables remain synchronized. |
| Domain-service conventions | `contracts/system/domain_service/domain_service.schema.json`; transport envelope `contracts/proto/muon/v1/envelope.proto` | `core/contracts/system/domain_service/` | Earlier RFC 9457/CloudEvents descriptions remain; ADR-019/020 establish internal Protobuf/Backbone service transport. |
| DAQ control/status API | `contracts/proto/muon/v1/daq.proto` with shared `common.proto`; Backbone RPC, external HTTP/WS/SSE/OpenMetrics in `gateway` | `core/contracts/science/api/{openapi.yaml,asyncapi.yaml,daq_status.schema.json}`; `daq/doc/specs/service-api.md` is still an initial proposal | Task 6 provisional. Embedded DAQ HTTP is superseded; earlier endpoint shapes must not be assumed to describe gateway routes. |
| Raw capture, diagnostics and manifest | `daq` persistence; retained profile and schemas in `core/contracts/science/persistence/{mcap_segment_profile.yaml,parse_diagnostics.schema.json,run_manifest.schema.json}` | Same scientific schema directory remains in core | MCAP `mcap.v1` / DAQ-2 approved 2026-12-04; DAQ-4 approved & schema-verified 2026-12-11 (`run_manifest.schema.json` reconciled with `board_variant`/`comment`/`detector_id`/`site_id`; `mcap_segment_profile.yaml` documents optional keys & `muon.trigger_threshold_config` attachment; `started_sync_state` uses canonical string enum). |
| Time base | `contracts/system/time/{timestamp.schema.json,clock_correlation.schema.json}` plus current DAQ/shared Protobuf messages | `core/contracts/system/time/` copies (byte-identical) | DAQ-4 approved & schema-verified 2026-12-11 (`/daq/clock_corr` emits canonical `clock_correlation.schema.json` with `source_id`, `wrap_modulus_ticks`, and nested `host_timestamp`, with backward-compatible reader for pre-2026-12-11 flat records); DAQ-5 firmware confirmation remains provisional. |
| Raw stream to consumers | Backbone SlabStore/transport, DAQ publication and shared `contracts/proto/muon/v1/{common,daq}.proto` messages | `core/contracts/science/pipeline/raw_stream_chunk.schema.json` | Earlier JSON chunk descriptor retained; no wire compatibility with current Protobuf hot plane is inferred. Task 8 validation remains provisional. |
| Device wire protocol and codec | Hardware evidence in `daq/ref/fx3/gen1/`; shared `Muon::WireFx3` codec in `contracts/wire/fx3/` | DAQ-1 formerly removed `contracts/wire/`; reference directory also contains `schema/protocol.{asn,fbs,proto}` | ADR-019 supersedes the old removal/ownership decision. The presence of draft schema files does not establish authority; hardware reference evidence governs, with codec conformity needing tests. |

## Historical compatibility and verification

The earlier inventory described additions as provisional 0.x contracts committed with their sole
consumer in core. That is historical, not the current multi-repository versioning model. No
contract files, format versions or compatibility guarantees are changed by this reconciliation.
Earlier `muon.rawseg.v1` fallback and `mcap.v1` decisions remain in DAQ-2's historical wording.

Current verification entry points are `muon verify contracts backbone daq gateway`; relevant
registered checks include `contracts.schemas`, `contracts.wire_fx3_test`, `contracts.proto_test`,
`daq_state_machine_smoke`, `daq_raw_segment_roundtrip` and `daq_raw_stream_replay_test`.
Earlier dotted `daq.*` test names in dated evidence refer to the old core-hosted build. These
commands are navigation for later verification, not a claim they were run during reconciliation.
