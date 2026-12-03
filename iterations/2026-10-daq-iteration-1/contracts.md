# Contract changes

| Contract | Path in `core/contracts/` (repository model) | Change | Compatibility |
|---|---|---|---|
| Device state machine | `science/fsm/daq_device.yaml` | new (`schema_version: 2`), board-independent 9-state lifecycle + orthogonal status dimensions (`daq/doc/specs/state_machine.md`, `daq:ADR-008`); target wire/step details in `core/daq/ref/fx3/gen1/profile.yaml` | additive (0.x; v1 → v2 pre-baseline on branch) |
| Domain-service pattern | `system/domain_service/domain_service.schema.json` | new: lifecycle, health, alarms, command/watch envelopes that the DAQ API builds on (future domains copy it) | additive (0.x; provisional, task 6) |
| Service API | `science/api/{daq_service_api.yaml,daq_status.schema.json}` | new, from `daq/doc/specs/service-api.md` & `daq_device.yaml` v2, on top of `system/domain_service` | additive (0.x; provisional, task 6) |
| Raw capture + run metadata | `science/persistence/{raw_segment_format.yaml,run_manifest.schema.json}` | new (`muon.rawseg.v1`); reserves provenance, clock-correlation and `backup_committed` fields (DAQ-2, DAQ-4) | additive (0.x; provisional, task 5) |
| Time base | `system/time/{timestamp.schema.json,clock_correlation.schema.json}` | new: `Timestamp`, `ClockCorrelation` (system architecture §6, DAQ-4, DAQ-5) | additive (0.x; provisional, task 5) |
| Raw stream to consumers | `science/pipeline/raw_stream_chunk.schema.json` | new: hybrid SHM/RAM tap & segment replay chunk descriptor (`daq:ADR-009`, `daq:FR-011`) | additive (0.x; provisional, task 5) |
| Wire protocol | `wire/` | **removed**: owned by `core/daq/ref/fx3/gen1/` (decision 1, 2026-10-22) | n/a |

While core is the only consumer, a contract and its consumer change in one commit in core (engineering process §4).
