# DAQ iteration 1: fx3/gen1 acquisition service

Status: completed (closed 2026-12-11)
Owner: project owner
Affected repositories: `daq` (`maturity: active`), `contracts`, `backbone`, `gateway`, `testdata`; retained scientific schemas in `core/contracts/`; references: `legacy/usb_app2`, `legacy/muon400_process` (`src/fx3`)
Requirements: `daq:FR-001` … `daq:FR-012`

## Capabilities

All five DAQ capabilities completed playbook steps 0–7 on 2026-12-11: legacy archaeology (`as-is.md`), curated golden dataset import (`fx3-gen1-raw@v1`, `148,093` frames, tolerance 0), OpenSpec baseline approval and archiving (`daq/openspec/changes/archive/2026-12-11-daq-v3-iteration-1-baseline/` → `daq/openspec/specs/*`), `x86_64` + native ARM64 (`ok3568-device-1`) verification, live hardware validation across both `field_relative` (`shentie-device-3`) and `lab_absolute` (`jw-muon-150test` 3-hour cosmic run) firmware targets, and promotion of `daq` to `maturity: active`.

| Capability | Current repositories / controlled specs | Playbook step | Stage (§4) |
|---|---|---|---|
| Device state machine (`device-fsm`) | `daq/openspec/specs/device-fsm/spec.md`, `daq/ref/fx3/gen1/profile.yaml`, `daq/tests/contracts/daq_device.yaml` | 7 (active) | controlled |
| Raw capture and run metadata (`raw-capture`) | `daq/openspec/specs/raw-capture/spec.md`, `core/contracts/science/persistence/` | 7 (active) | controlled |
| Domain-service pattern and DAQ service API (`service-api`) | `daq/openspec/specs/service-api/spec.md`, `daq/doc/specs/service-api.md`, `contracts/proto/muon/v1/daq.proto`, `backbone`, `gateway` | 7 (active) | controlled |
| Time base and clock correlation (`time-base`) | `daq/openspec/specs/time-base/spec.md`, `contracts/system/time/`, `daq/ref/fx3/gen1/formal_protocol_spec.md` §10 | 7 (active) | controlled |
| Raw stream to consumers (`raw-stream`) | `daq/openspec/specs/raw-stream/spec.md`, `backbone` (`SlabPublisher`) | 7 (active) | controlled |

## Why

DAQ is the first domain of the bottom-up rebuild (engineering process §1). Its outputs (the raw-capture stream and the typed control/status API) feed every downstream domain (`core`, `instrument`, `gateway`).

## Approach

**Rewrite from spec** (decided 2026-10). Legacy code (`legacy/usb_app2` `daemon-dev` / `deploy-*`, `legacy/muon400_process/src/fx3`) served strictly as read-only behaviour reference. Hardware source of truth lives in `daq/ref/fx3/gen1/{formal_protocol_spec.md,profile.yaml}` and shared wire framing in `contracts/wire/fx3/` (`Muon::WireFx3`).

## Scope

Delivered:
- complete as-is specification (`as-is.md`), resolving all protocol/firmware discrepancies `D1`–`D20`;
- curated golden dataset `fx3-gen1-raw@v1` (`testdata/catalog.yml`, `daq/tests/golden.yml`) + committed Tier-T0 cuts (`daq/tests/fixtures/`);
- reconciled v3 contracts (`contracts/wire/fx3/`, `contracts/proto/muon/v1/{common,daq}.proto`, `contracts/system/time/`, `core/contracts/science/persistence/`);
- machine-validated OpenSpec capability specs (`daq/openspec/specs/{device-fsm,raw-capture,service-api,time-base,raw-stream}/spec.md`);
- production `daq` implementation (`muon_daqd`, `muon_replay`, `muon_daqctl`) verified on `x86_64`, native ARM64 (`ok3568-device-1`), and live hardware (`shentie-device-3`, `jw-muon-150test`), with `daq` promoted to `maturity: active`.

## Decision requests

All decision requests for DAQ Iteration 1 are approved and landed in their authoritative homes.

| Id | Class | Capability | Decision | Recommendation | Evidence | If wrong | Confirms when | Lands in | Status |
|---|---|---|---|---|---|---|---|---|---|
| DAQ-0 | ask | all | Start DAQ iteration 1; rewrite from spec, legacy as reference only | — | `governance/decision_log.md` 2026-10-21 | — | — | — | approved — owner, human, 2026-10-21, authority: owner |
| DAQ-1 | ask | all | Wire-protocol ownership | superseded by `ADR-019`: shared `Muon::WireFx3` (`fx3_wire.xml`) in `contracts/wire/fx3/`, hardware reference docs in `daq/ref/fx3/gen1/` | `ADR-019`, `contracts.wire_fx3_test` | two sources of truth | confirmed | `contracts/wire/fx3/`; repository model | landed — stated in `ADR-019`, `contracts/README.md`, and repository model (owner, human, 2026-10-27 / ADR-019) |
| DAQ-2 | show | raw capture | Raw-capture container format | Multi-channel **Foxglove MCAP** (`mcap.v1`, Zstd) carrying `/daq/raw_frames`, `/daq/parse_diag`, `/daq/status_frames`, `/daq/clock_corr`, `muon.run_provenance`, `run_manifest.json` sidecar, `PosixSyncFileWriter` (`::fdatasync`), `1 Hz` chunk flush, `onChunk` CRC-32 check, and transparent bare `.dat` fallback (`daq:ADR-010`) | `daq_raw_segment_roundtrip`, live 3h `jw-muon-150test` & ARM64 endurance runs | format version bump | confirmed | `core/contracts/science/persistence/`; `daq/openspec/specs/raw-capture/spec.md` | landed — approved by owner, human, 2026-12-04; codified in `mcap_segment_profile.yaml` and `daq/openspec/specs/raw-capture/spec.md` |
| DAQ-3 | show | all | Clone `usb_app2` into the workspace or reference it on GitHub only | keep it cloned and locked (`legacy/usb_app2`, `repos/legacy.repos`) | `muon status`: LOCKED | none; reversible | confirmed | — | approved — owner, human, 2026-10-27, authority: owner |
| DAQ-4 | show | raw capture, time base | Raw-capture provenance and time fields (system architecture §6) | `run_manifest.schema.json` + MCAP `muon.run_provenance` metadata + periodic `/daq/clock_corr` records (`source_id`, `source_ticks`, `tick_period_ns`, `wrap_modulus_ticks`, nested `host_timestamp` matching `clock_correlation.schema.json` & `timestamp.schema.json`) | `daq_raw_segment_roundtrip` & Draft 2020-12 JSON Schema conformance validation (2026-12-11) | data products not traceable | confirmed | `core/contracts/science/persistence/`; `contracts/system/time/`; `daq/openspec/specs/{raw-capture,time-base}/spec.md` | landed — approved by owner, human, 2026-12-11; codified in `run_manifest.schema.json`, `clock_correlation.schema.json`, and `daq/openspec/specs/` |
| DAQ-5 | show | time base | Device timestamp semantics | treat the 8 ns `timestamp` as 32-bit unsigned (`wrap_modulus_ticks = 2^32`, wrapping every `34.36 s`, reset on `Stop`), unwrapped per ADM and anchored via `/daq/clock_corr` | `as-is.md` D11, `formal_protocol_spec.md` §10, live `shentie-device-3` (`t0_span/T_wall = 0.9906`, `0.0000%` non-monotonicity) & 3h `jw-muon-150test` | wrong unwrapping | confirmed | `daq/ref/fx3/gen1/formal_protocol_spec.md`; `daq/openspec/specs/time-base/spec.md` | landed — approved by owner, human, 2026-12-11; codified in `formal_protocol_spec.md` §10 and `daq/openspec/specs/time-base/spec.md` |
| DAQ-6 | show | raw capture | Fixture set F1–F4 as `fx3-gen1-raw@v1`, exact expected values (tolerance 0), T0 cuts of F1 and F2 | curated `fx3-gen1-raw@v1` imported into `testdata` (`5 files, 87.2M`, `150only@v1` excluded) and consolidated in `daq/tests/golden.yml` | `daq_fx3_golden_replay` (`t0=2, full=4/4, full_frames=148093`), `muon testdata verify fx3-gen1-raw@v1` OK | tests anchored to wrong oracle | confirmed | `daq/tests/golden.yml`; `testdata/catalog.yml` | landed — approved by owner, human, 2026-12-11; imported in `testdata/catalog.yml` and pinned in `daq/tests/golden.yml` |
| DAQ-7 | show | device FSM | D5 status timeout | use the spec's `2000 ms` | `as-is.md` §5 D5, `daq_fx3_board_adapter_test` | spurious or late faults | confirmed | `daq/ref/fx3/gen1/profile.yaml`; `daq/openspec/specs/device-fsm/spec.md` | landed — approved by owner, human, 2026-10-27; codified in `profile.yaml` and `device-fsm/spec.md` |
| DAQ-8 | show | device FSM | D6 failure handling | spec wins: Stop → recover → reconfigure (`FR-002`) | `as-is.md` §5 D6, `daq_state_machine_smoke` | unrecoverable runs | confirmed | `daq/openspec/specs/device-fsm/spec.md` | landed — approved by owner, human, 2026-10-27; codified in `device-fsm/spec.md` |
| DAQ-9 | show | device FSM | D7 status validation | spec wins: check header `0xFA`, tail `0xFE`, op and ack bitmap (with `Stop` no-ACK quiet drain per D14) | `as-is.md` §5 D7, `profile.yaml` | accepting corrupt status | confirmed | `daq/ref/fx3/gen1/profile.yaml`; `daq/openspec/specs/device-fsm/spec.md` | landed — approved by owner, human, 2026-10-27; codified in `profile.yaml` and `device-fsm/spec.md` |
| DAQ-10 | show | raw capture | D8 status/data demultiplexing | demultiplex 4-byte `FA..FE` frames while acquiring; never persist them in `/daq/raw_frames` | `as-is.md` §5 D8, `daq_fx3_golden_replay`, `daq_raw_segment_roundtrip` | raw stream polluted | confirmed | `daq/openspec/specs/raw-capture/spec.md` | landed — approved by owner, human, 2026-10-27; codified in `raw-capture/spec.md` |
| DAQ-11 | show | raw capture | D15 data loss | never drop raw data (`FR-004`, `FR-006`) | `as-is.md` §5 D15, `daq_slab_tap_test` | silent data loss | confirmed | `daq/openspec/specs/{raw-capture,raw-stream}/spec.md` | landed — approved by owner, human, 2026-10-27; codified in `raw-capture/spec.md` and `raw-stream/spec.md` |
| DAQ-12 | show | raw capture | D16 frame alignment of files | capture format supports arbitrary non-frame-aligned chunk boundaries | `as-is.md` §5 D16, `daq_raw_segment_roundtrip` (777-byte slices) | replay breaks on split frames | confirmed | `daq/openspec/specs/raw-capture/spec.md` | landed — approved by owner, human, 2026-10-27; codified in `raw-capture/spec.md` |
| DAQ-13 | show | device FSM | Multi-dimensional `DaqStatus` & composite health | orthogonal `LinkState`, `StorageState`, `Continuity` and `consumer_degraded`, `Health = max(lifecycle, storage, consumer_degraded)` | `daq_state_machine_smoke` | flat state clobbers active degradation | confirmed | `daq/tests/contracts/daq_device.yaml`; `daq/openspec/specs/device-fsm/spec.md` | landed — approved by owner, human, 2026-12-03; codified in `daq_device.yaml` and `device-fsm/spec.md` |
| DAQ-14 | show | device FSM | Command acceptance, `abort_req`, `reset_req` & post-stop restart | `stopping → ready` on clean stop (volatile re-arm on `ready → starting`), supervisory `abort_req` and `reset_req` | `daq_state_machine_smoke`, live `shentie-device-3` re-arm | wedged run or redundant `Th_data` uploads | confirmed | `daq/tests/contracts/daq_device.yaml`; `daq/openspec/specs/device-fsm/spec.md` | landed — approved by owner, human, 2026-12-03; codified in `daq_device.yaml` and `device-fsm/spec.md` |
| DAQ-15 | show | device FSM | Composite `fault` (`recovering` vs `latched`), `storage_full` & `transport_lost` | bounded `fault::recovering` → `fault::latched`; `initializing` failure → `disconnected`; `transport_lost` → `disconnected` | `daq_state_machine_smoke` | deadlock on `stopping` timeout | confirmed | `daq/tests/contracts/daq_device.yaml`; `daq/openspec/specs/device-fsm/spec.md` | landed — approved by owner, human, 2026-12-03; codified in `daq_device.yaml` and `device-fsm/spec.md` |
| DAQ-16 | show | device FSM | Board-independent 9-state lifecycle & target profile split | 9 universal outer states in `daq_device.yaml`; `fx3/gen1` wire/workflow rules in `daq/ref/fx3/gen1/profile.yaml` | `daq_state_machine_smoke` | new DAQ board mutates core contracts | confirmed | `daq/tests/contracts/daq_device.yaml`; `daq/ref/fx3/gen1/profile.yaml`; `daq/openspec/specs/device-fsm/spec.md` | landed — approved by owner, human, 2026-12-03; codified in `daq_device.yaml`, `profile.yaml`, and `device-fsm/spec.md` |

## Delegation

None: the owner settled every `show` and `ask` request directly.

## Revisions

| Date | What changed | Affected artifacts | Approvals reopened |
|---|---|---|---|
| 2026-12-08 | Reconciled planning with accepted ADR-019/020 and repository extraction; original decisions and results retained | proposal, tasks, contracts, golden-data, archaeology navigation, work index | None |
| 2026-12-11 | Attached revision-bound v3 verification evidence (x86_64, live `shentie-device-3`, 3h `jw-muon-150test`, and unified ARM64 `ok3568-device-1`) | proposal, tasks, `ok3568_cross_compile.md` | None |
| 2026-12-11 | Approved and landed `DAQ-4` and `DAQ-6` (`fx3-gen1-raw@v1` imported into `testdata`; `daq_fx3_golden_replay` verified all 148,093 frames) | proposal, tasks, contracts, golden-data, `testdata/catalog.yml`, `daq/`, `core/contracts/` | None |
| 2026-12-11 | Settled `D1`–`D14` and `DAQ-5` in `formal_protocol_spec.md` §10 / `profile.yaml`, closed superseded legacy Windows `usb_app2` capture (Task 10), archived 5 OpenSpec capability baselines (`daq/openspec/specs/*`), promoted `daq` to `maturity: active`, and closed DAQ Iteration 1 | `daq/`, `platform/iterations/2026-10-daq-iteration-1/*`, `platform/repos/workspace.repos`, `platform/work/index.yml` | None |
