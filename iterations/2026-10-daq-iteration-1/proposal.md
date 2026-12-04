# DAQ iteration 1: fx3/gen1 acquisition service

Status: active
Owner: project owner
Affected repositories: `core` (`daq/`, `contracts/`; active); references: `legacy/usb_app2`, `legacy/muon400_process` (`src/fx3`)
Requirements: `daq:FR-001` … `daq:FR-012`

## Capabilities

Step 0 is done in `docs/architecture/system_architecture.md` §5. Archaeology and the golden-data plan
(steps 1–2) cover the whole domain; both are provisional (tasks 2 and 3). No capability has a baseline yet (`core` has no `openspec/`), so
the prototype in task 8 is exploration.

| Capability | Repository | Playbook step | Stage (§4) |
|---|---|---|---|
| Device state machine (`daq_device`) | core | 2 | exploration |
| Raw capture and run metadata | core | 2 | exploration |
| Domain-service pattern and DAQ service API | core | 2 | exploration |
| Time base and clock correlation | core | 2 | exploration |
| Raw stream to consumers | core | 2 | exploration |

## Why

DAQ is the first domain of the bottom-up rebuild (engineering process §1). Its outputs (the raw-capture
stream and the control/status API) are the inputs of every later domain.

## Approach

**Rewrite from spec** (decided 2026-10). Legacy code is a behaviour reference only:

- `jw-1404/usb_app2` (`daemon-dev` = lab hardware/firmware, `deploy-*` = field hardware/firmware; they differ in threshold extraction — absolute vs pedestal-subtracted relative — and in `deploy-*`'s per-file quasi-online pipeline and track publishing, while the recorded raw data format is identical). This is the primary prototype reference.
- `legacy/muon400_process/src/fx3` (gitee `chinamyworld/fx3`, branch `hotfix`). This is the older FX3 readout.

Hardware source of truth: `core/daq/ref/fx3/gen1/`. DAQ's own phase plan and order are in
`core/daq/doc/roadmap.md` and `core/daq/doc/implementation-priorities.md`. This proposal does not repeat them.
It only covers the platform-level outputs of the iteration.

## Scope

In scope:
- as-is spec of the prototype's command sequencing, configuration, acquisition lifecycle and recovery;
- golden data: recorded raw captures from `jw-muon-150test` with known run conditions;
- the provisional cross-project contracts that DAQ produces:
  - raw-capture format and run/segment metadata (`core/contracts/science/persistence/`, `core/contracts/science/pipeline/`);
  - service API (`core/contracts/science/api/`);
  - device state machine as a table (`core/contracts/science/fsm/daq_device.yaml`);
- DAQ implementation following `daq/doc/implementation-priorities.md`.

Out of scope: preprocess rewrite (iteration 2), online event building beyond what `daq:FR-012` needs as a consumer interface.

## Decision requests

Classes and fields: skill `muon-domain-iteration`. Only the integrator edits this section.
Converted 2026-10-27 from the former "Decisions needed" list. Approved requests are decisions; its full wording is in git history.

| Id | Class | Capability | Decision | Recommendation | Evidence | If wrong | Confirms when | Lands in | Status |
|---|---|---|---|---|---|---|---|---|---|
| DAQ-0 | ask | all | Start DAQ iteration 1; rewrite from spec, legacy as reference only | — | `governance/decision_log.md` 2026-10-21 | — | — | — | approved — owner, human, 2026-10-21, authority: owner |
| DAQ-1 | ask | all | Wire-protocol ownership | `daq/ref/<target>/` owns the device ↔ host protocol (`schema/protocol.asn` is the sole formal FX3 wire schema); `contracts/wire/` removed. Earlier draft `protocol.{fbs,proto}` event schemas were removed on 2026-12-02; host event schemas will be designed directly in `contracts/science/pipeline/` | stale April snapshot, identical apart from one broken link | two sources of truth for the protocol | — | `core/contracts/README.md`; repository model | landed — stated in `core/contracts/README.md` and the repository model (before 2026-10-27; schema cleanup 2026-12-02) |
| DAQ-2 | show | raw capture | Raw-capture container format | Multi-channel **Foxglove MCAP** (`mcap.v1`, `foxglove/mcap v2.2.0`, MIT, Zstd compression) carrying immutable `/daq/raw_frames`, realtime `/daq/parse_diag` (CRC/sync/`TEMP`/`VT`/`SR`/`CR0`/`CR1`/hit-count diagnostics), `/daq/status_frames`, `/daq/clock_corr` + `muon.run_provenance` metadata and `run_manifest.schema.json` sidecar, with `PosixSyncFileWriter` (`::fdatasync`), `1 Hz` `closeLastChunk()`, `onChunk` CRC-32 check, and transparent bare `.dat` fallback (`daq:ADR-010`; `muon.rawseg.v1` retained as `P2` fallback) | Stage-2 source & prototype evaluation 2026-12-04 (`daq:ADR-010`): `1.7×` Zstd compression, multi-channel raw + realtime diagnostics in one portable file (`mcap` CLI / Foxglove Studio / Python / C++), survives mid-chunk & pre-footer power loss via `1 Hz` chunk flush + forward record scan; verified in `daq.raw_segment_roundtrip` | replay and provenance redone; format version bump (`P2` `muon.rawseg.v1` fallback) | approved — owner, human, 2026-12-04, authority: owner (`daq:ADR-010`) | `core/contracts/science/persistence/` | approved — owner, human, 2026-12-04, authority: owner |
| DAQ-3 | show | all | Clone `usb_app2` into the workspace or reference it on GitHub only | keep it cloned and locked (already `legacy/usb_app2`, `repos/legacy.repos`) | `muon status`: LOCKED | none; reversible | now | — | approved — owner, human, 2026-10-27, authority: owner |
| DAQ-4 | show | raw capture, time base | Raw-capture provenance and time fields (system architecture §6) | `run_manifest.schema.json` + MCAP `muon.run_provenance` metadata record with `boot_id`, clock `sync_state` & `uncertainty_ns`, `core_git_sha`, `conditions_snapshot_id` + `conditions_content_sha256` (resolved snapshot embedded); periodic `/daq/clock_corr` `ClockCorrelation` records (`device_timestamp` ↔ edge `mono_ns` ↔ `utc_ns`) | runs last days; the device clock drifts and wraps (DAQ-5); verified in `daq.raw_segment_roundtrip` | data products not traceable; time reconstruction impossible for old runs | now (task 5 schemas upgraded to MCAP `mcap.v1` 2026-12-04) | `core/contracts/science/persistence/`, `core/contracts/system/time/` | provisional |
| DAQ-5 | show | time base | Device timestamp semantics | treat the 8 ns `timestamp` as 32-bit, wrapping about every 34.4 s; unwrap with the clock-correlation records of DAQ-4 | `as-is.md` D11: 32-bit in all four fixtures, 18 wraps in F4 | wrong unwrapping; time drift in products | firmware answer on width and on whether `Stop`/reset clears it (task 9) | `core/daq/ref/fx3/gen1/`, `core/contracts/system/time/` | provisional |
| DAQ-6 | show | raw capture | Fixture set F1–F4 as `fx3-gen1-raw@v1`, exact expected values (tolerance 0), T0 cuts of F1 and F2 | as `golden-data.md` §3–4 (pinned via placeholder ids in `core/daq/tests/golden.yml` until curated import; deprecated `150only@v1` excluded, F2 sourced from `shentie@v1 device_3/20260311_1835/run-0.dat`) | full-frame C++17 CRC-32/MPEG-2 & 1-based `0x01..0x80` chip-frame check of all 148,093 frames passed 2026-12-04 (`daq.fx3_golden_replay`, `daq.fx3_stream_demux_t0`) | tests anchored to a wrong oracle | now (full-frame CRC check complete 2026-12-04). Approval is also the explicit request to change `testdata` (a support repository); the `muon testdata import fx3-gen1-raw` step itself is `ask` | `core/daq/tests/golden.yml`; `testdata/catalog.yml` | provisional |
| DAQ-7 | show | device FSM | D5 status timeout | use the spec's 2 s | `as-is.md` §5 D5 | spurious or late faults | now | device FSM baseline change (core) | approved — owner, human, 2026-10-27, authority: owner |
| DAQ-8 | show | device FSM | D6 failure handling | spec wins: Stop → recover → reconfigure (FR-002) | `as-is.md` §5 D6 | unrecoverable runs | now | device FSM baseline change (core) | approved — owner, human, 2026-10-27, authority: owner |
| DAQ-9 | show | device FSM | D7 status validation | spec wins: check header, tail, op and ack bitmap | `as-is.md` §5 D7 | accepting corrupt status | now | device FSM baseline change (core) | approved — owner, human, 2026-10-27, authority: owner |
| DAQ-10 | show | raw capture | D8 status/data demultiplexing | demultiplex 4-byte `FA..FE` frames while acquiring; never persist them as data | `as-is.md` §5 D8; F1, F2 contain status frames | raw stream polluted; replay not byte-identical | now | raw capture baseline change (core) | approved — owner, human, 2026-10-27, authority: owner |
| DAQ-11 | show | raw capture | D15 data loss | never drop raw data (already in requirements) | `as-is.md` §5 D15 | silent data loss | now | raw capture baseline change (core) | approved — owner, human, 2026-10-27, authority: owner |
| DAQ-12 | show | raw capture | D16 frame alignment of files | the capture format must not rely on files starting on frame boundaries | `as-is.md` §5 D16 | replay breaks on split frames | now | raw capture baseline change (core) | approved — owner, human, 2026-10-27, authority: owner |
| DAQ-13 | show | device FSM | Multi-dimensional `DaqStatus` & composite health (`state_machine.md`) | expose orthogonal `LinkState`, `StorageState`, `Continuity` and `consumer_degraded` alongside `DaqState`, computing `Health = max(lifecycle, storage, consumer_degraded)` so lifecycle transitions never clobber active degradation | architecture audit & owner review 2026-12-03 | flat state loses underlying lifecycle or silently clears degraded health | now | `core/contracts/science/fsm/daq_device.yaml`; `core/daq/` | approved — owner, human, 2026-12-03, authority: owner |
| DAQ-14 | show | device FSM | Command acceptance, `abort_req`, `reset_req` & post-stop restart (`state_machine.md`) | disambiguate every cell to `accept`/`reject`; transition `stopping → ready` on clean stop (direct `ready → starting` re-arms only volatile regs; every `config_req` applies full config); add supervisory `abort_req` (`configuring`/`starting`/`running → fault::recovering`) and `reset_req` (`ready → standby`, `fault::latched → fault::recovering`) | owner review 2026-12-03 | stuck wedged run or unnecessary `Th_data` re-uploads on simple restart | now | `core/contracts/science/fsm/daq_device.yaml`; `core/daq/` | approved — owner, human, 2026-12-03, authority: owner |
| DAQ-15 | show | device FSM | Composite `fault` (`recovering` vs `latched`), `storage_full` & `transport_lost` | model `fault` with `fault::recovering` (bounded retry budget, unconditionally arming recovery on `stopping` failure to eliminate deadlock) and `fault::latched` (when retries exhaust or `storage_full` triggers safe stop); `initializing` failure returns directly to `disconnected` without broadcast `Stop`; `transport_lost` from any connected state → `disconnected` | architecture audit & owner review 2026-12-03 | deadlock on `stopping` timeout, wasted 6s `Stop` retries on probe failure, or overwriting science data on full disk | now | `core/contracts/science/fsm/daq_device.yaml`; `core/daq/` | approved — owner, human, 2026-12-03, authority: owner |
| DAQ-16 | show | device FSM | Board-independent 9-state lifecycle & target profile split (`Approach B`) | expose 9 universal outer states (`disconnected`, `initializing`, `standby`, `configuring`, `ready`, `starting`, `running`, `stopping`, `fault`) driven by normalized `IBoardWorkflow` events (`workflow_step`, `workflow_ok`, `workflow_fail`, `workflow_timeout`); relocate all `fx3/gen1` wire framing, opcodes, 512B rule and step chains to `core/daq/ref/fx3/gen1/profile.yaml` | owner review 2026-12-03; `core/contracts/README.md` boundary rule | every new DAQ board mutates core contracts | now | `core/contracts/science/fsm/daq_device.yaml`; `core/daq/ref/fx3/gen1/profile.yaml` | approved — owner, human, 2026-12-03, authority: owner |

The hardware and firmware questions D1, D2, D4, D9–D12 and D14 are `blocked: external` (task 9; D13 was resolved by the owner on 2026-11-12, and D3 was resolved as unsupported on 2026-12-02).

## Delegation

None: the owner settles every `show` request.

## Revisions

| Date | What changed | Affected artifacts | Approvals reopened |
|---|---|---|---|

## Risks and verification impact

- The legacy chain cannot run end to end, so golden data relies on hardware captures and hand-checked expectations.
- Hardware validation runs on Phase 1 `x86_64` FX3 bench hosts (`shentie-device-3` [active, `deploy` / `field_relative`] and `jw-muon-150test` [lab]) before Phase 2 ARM64 `OK3568-C` verification (`ADR-016`, `daq:ADR-010`). Every result must state which hardware tests and bench host were run.
