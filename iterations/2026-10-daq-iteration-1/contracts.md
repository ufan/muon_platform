# Contract changes

Reconciled and closed 2026-12-11. Paths below are workspace-relative. Current ownership follows
accepted [ADR-019](../../docs/adr/ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md),
[ADR-020](../../docs/adr/ADR-020_v3_modular_contracts_edm_layering_and_webui.md), the
[repository model](../../docs/architecture/repository_model.md), and the baselined OpenSpec
capabilities in `daq/openspec/specs/`.

| Contract | Current artifact / ownership | Earlier artifact retained in checkout | Conformance & baseline status |
|---|---|---|---|
| Device state machine | `daq` (`daq/openspec/specs/device-fsm/spec.md`); target profile `daq/ref/fx3/gen1/profile.yaml`; test table `daq/tests/contracts/daq_device.yaml` | `core/contracts/science/fsm/daq_device.yaml` (byte-identical to `daq/tests/contracts/daq_device.yaml`) | Baselined (`DAQ-7..9`, `DAQ-13..16` landed); verified by `daq_state_machine_smoke` and `daq_fx3_board_adapter_test`. |
| Domain-service conventions | `contracts/system/domain_service/domain_service.schema.json`; transport envelope `contracts/proto/muon/v1/envelope.proto` | `core/contracts/system/domain_service/` | Baselined under `ADR-019`/`ADR-020`; verified by `contracts.schemas` and `contracts.proto_test`. |
| DAQ control/status API | `contracts/proto/muon/v1/daq.proto` with shared `common.proto`; Backbone RPC/StateBus in `daq` (`daq/openspec/specs/service-api/spec.md`, `daq/doc/specs/service-api.md`), external HTTP/WS/SSE/OpenMetrics quarantined in `gateway` | `core/contracts/science/api/{openapi.yaml,asyncapi.yaml,daq_status.schema.json}` (historical pre-v3 descriptions) | Baselined; verified by `daq_daemon_e2e_test`, `daq_daqctl_cli_test`, and `gateway` verification. |
| Raw capture, diagnostics and manifest | `daq` persistence (`daq/openspec/specs/raw-capture/spec.md`); schemas in `core/contracts/science/persistence/{mcap_segment_profile.yaml,parse_diagnostics.schema.json,run_manifest.schema.json}` | Same scientific schema directory in `core` | Baselined (`DAQ-2`, `DAQ-4`, `DAQ-6`, `DAQ-10..12` landed); verified by `daq_raw_segment_roundtrip`, `daq_fx3_golden_replay` (`148,093` frames), and Draft 2020-12 JSON Schema validation. |
| Time base | `contracts/system/time/{timestamp.schema.json,clock_correlation.schema.json}`, `contracts/proto/muon/v1/common.proto`, `daq/openspec/specs/time-base/spec.md` | `core/contracts/system/time/` copies (byte-identical) | Baselined (`DAQ-4`, `DAQ-5` landed; `formal_protocol_spec.md` §10); verified by `daq_raw_segment_roundtrip` and multi-hour live runs. |
| Raw stream to consumers | `Muon::Backbone::SlabPublisher`, `daq/openspec/specs/raw-stream/spec.md`, `contracts/proto/muon/v1/{common,daq}.proto` | `core/contracts/science/pipeline/raw_stream_chunk.schema.json` | Baselined (`ADR-019`); verified by `daq_slab_tap_test`, `daq_raw_stream_replay_test`, and `instrument` `online_pipe` tests. |
| Device wire protocol and codec | Hardware reference in `daq/ref/fx3/gen1/{formal_protocol_spec.md,profile.yaml}`; shared `Muon::WireFx3` codec & `fx3_wire.xml` in `contracts/wire/fx3/` | `daq/ref/fx3/gen1/schema/protocol.{asn,fbs,proto}` | Baselined (`ADR-019`, `DAQ-1` superseded); verified by `contracts.wire_fx3_test` and `daq_fx3_golden_replay`. |

## Verification entry points

`muon verify contracts backbone daq gateway` and `cd daq && openspec validate --all --strict --archived --no-interactive`.
