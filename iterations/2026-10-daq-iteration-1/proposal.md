# DAQ iteration 1: fx3/gen1 acquisition service

Status: active
Owner: project owner
Affected repositories: `daq`, `contracts`, `backbone`, `gateway`; retained scientific schemas in `core/contracts/`; references: `legacy/usb_app2`, `legacy/muon400_process` (`src/fx3`)
Requirements: `daq:FR-001` … `daq:FR-012`

## Capabilities

Step 0 is recorded in [system architecture](../../docs/architecture/system_architecture.md) §5.
Archaeology is complete (task 2); curated golden dataset `fx3-gen1-raw@v1` is approved and imported (task 3, DAQ-6), and raw-capture provenance/clock-correlation schemas are approved and verified (task 5, DAQ-4).
Both `core/openspec/config.yaml` and `daq/openspec/config.yaml` now exist. Neither directory
contains a capability baseline change or archived behaviour spec in this checkout. Implementation
and historical tests therefore do not establish completion of the baseline checkpoint.

The table retains step 2 as the last recorded per-capability checkpoint; it is not a measure of
code completeness. Step 3 exit evidence (baseline change, validation, requirements coverage) and
later review/differential evidence must be linked before advancing a capability. The task 4
implementation and decision approvals remain recorded independently.

| Capability | Current repositories / artifacts | Last recorded playbook step | Stage (§4) |
|---|---|---|---|
| Device state machine (`daq_device`) | `daq`; retained table in `core/contracts/science/fsm/daq_device.yaml`, test copy in `daq/tests/contracts/daq_device.yaml` | 2; baseline evidence outstanding | exploration |
| Raw capture and run metadata | `daq`; retained schemas in `core/contracts/science/persistence/` | 2; DAQ-2/DAQ-4 approved & schema-verified | exploration |
| Domain-service pattern and DAQ service API | `contracts`, `backbone`, `daq`, `gateway` | 2; v3 implementation does not establish baseline approval | exploration |
| Time base and clock correlation | `contracts/system/time/`, `daq`; earlier copies in `core/contracts/system/time/` | 2; DAQ-4 approved, DAQ-5 provisional (firmware) | exploration |
| Raw stream to consumers | `backbone`, `daq`; retained descriptor in `core/contracts/science/pipeline/` | 2; baseline evidence outstanding | exploration |

## Why

DAQ is the first domain of the bottom-up rebuild (engineering process §1). Its outputs (the raw-capture
stream and the control/status API) are the inputs of every later domain.

## Approach

**Rewrite from spec** (decided 2026-10). Legacy code is a behaviour reference only:

- `jw-1404/usb_app2` (`daemon-dev` = lab hardware/firmware, `deploy-*` = field hardware/firmware; they differ in threshold extraction — absolute vs pedestal-subtracted relative — and in `deploy-*`'s per-file quasi-online pipeline and track publishing, while the recorded raw data format is identical). This is the primary prototype reference.
- `legacy/muon400_process/src/fx3` (gitee `chinamyworld/fx3`, branch `hotfix`). This is the older FX3 readout.

Hardware source of truth: `daq/ref/fx3/gen1/`. DAQ's own phase plan and order are in
`daq/doc/roadmap.md` and `daq/doc/implementation-priorities.md`. This proposal does not repeat them.
It only covers the platform-level outputs of the iteration.

## Scope

In scope:
- as-is spec of the prototype's command sequencing, configuration, acquisition lifecycle and recovery;
- golden data: recorded raw captures from `jw-muon-150test` with known run conditions;
- the provisional cross-project contracts that DAQ produces:
  - raw-capture format and run/segment metadata (`core/contracts/science/persistence/`, `core/contracts/science/pipeline/`);
  - service API (v3 typed RPC in `contracts/proto/muon/v1/daq.proto`, outer HTTP in `gateway`; earlier descriptions retained in `core/contracts/science/api/`);
  - device state machine as a table (`core/contracts/science/fsm/daq_device.yaml`);
- DAQ implementation following `daq/doc/implementation-priorities.md`.

Out of scope for this iteration: preprocess/reconstruction work in `core`, and online event building beyond what `daq:FR-012` needs as a consumer interface. Later science and integration commits exist, but no preprocess iteration is registered in the work index.

## Decision requests

Historical wording and approval dates below are preserved. Current ownership and supersession are
explained in [Contract changes](contracts.md) and the reconciliation entry below; a path update is
not a new approval.

Classes and fields: skill `muon-domain-iteration`. Only the integrator edits this section.
Converted 2026-10-27 from the former "Decisions needed" list. Approved requests are decisions; its full wording is in git history.

| Id | Class | Capability | Decision | Recommendation | Evidence | If wrong | Confirms when | Lands in | Status |
|---|---|---|---|---|---|---|---|---|---|
| DAQ-0 | ask | all | Start DAQ iteration 1; rewrite from spec, legacy as reference only | — | `governance/decision_log.md` 2026-10-21 | — | — | — | approved — owner, human, 2026-10-21, authority: owner |
| DAQ-1 | ask | all | Wire-protocol ownership | `daq/ref/<target>/` owns the device ↔ host protocol (`schema/protocol.asn` is the sole formal FX3 wire schema); `contracts/wire/` removed. Earlier draft `protocol.{fbs,proto}` event schemas were removed on 2026-12-02; host event schemas will be designed directly in `contracts/science/pipeline/` | stale April snapshot, identical apart from one broken link | two sources of truth for the protocol | — | `core/contracts/README.md`; repository model | landed — stated in `core/contracts/README.md` and the repository model (before 2026-10-27; schema cleanup 2026-12-02) |
| DAQ-2 | show | raw capture | Raw-capture container format | Multi-channel **Foxglove MCAP** (`mcap.v1`, `foxglove/mcap v2.2.0`, MIT, Zstd compression) carrying immutable `/daq/raw_frames`, realtime `/daq/parse_diag` (CRC/sync/`TEMP`/`VT`/`SR`/`CR0`/`CR1`/hit-count diagnostics), `/daq/status_frames`, `/daq/clock_corr` + `muon.run_provenance` metadata and `run_manifest.schema.json` sidecar, with `PosixSyncFileWriter` (`::fdatasync`), `1 Hz` `closeLastChunk()`, `onChunk` CRC-32 check, and transparent bare `.dat` fallback (`daq:ADR-010`; `muon.rawseg.v1` retained as `P2` fallback) | Stage-2 source & prototype evaluation 2026-12-04 (`daq:ADR-010`): `1.7×` Zstd compression, multi-channel raw + realtime diagnostics in one portable file (`mcap` CLI / Foxglove Studio / Python / C++), survives mid-chunk & pre-footer power loss via `1 Hz` chunk flush + forward record scan; verified in `daq.raw_segment_roundtrip` | replay and provenance redone; format version bump (`P2` `muon.rawseg.v1` fallback) | approved — owner, human, 2026-12-04, authority: owner (`daq:ADR-010`) | `core/contracts/science/persistence/` | approved — owner, human, 2026-12-04, authority: owner |
| DAQ-3 | show | all | Clone `usb_app2` into the workspace or reference it on GitHub only | keep it cloned and locked (already `legacy/usb_app2`, `repos/legacy.repos`) | `muon status`: LOCKED | none; reversible | now | — | approved — owner, human, 2026-10-27, authority: owner |
| DAQ-4 | show | raw capture, time base | Raw-capture provenance and time fields (system architecture §6) | `run_manifest.schema.json` + MCAP `muon.run_provenance` metadata record with `boot_id`, clock `sync_state` & `uncertainty_ns`, `core_git_sha`, `conditions_snapshot_id` + `conditions_content_sha256` (resolved snapshot embedded); periodic `/daq/clock_corr` `ClockCorrelation` records (`source_id`, `source_ticks`, `tick_period_ns`, `wrap_modulus_ticks`, nested `host_timestamp` matching `clock_correlation.schema.json` & `timestamp.schema.json`) | runs last days; the device clock drifts and wraps (DAQ-5); reconciled & verified 2026-12-11 in `daq_raw_segment_roundtrip` and Draft 2020-12 JSON Schema validation across `clock_correlation.schema.json`, `run_manifest.schema.json`, and `parse_diagnostics.schema.json` | data products not traceable; time reconstruction impossible for old runs | approved — owner, human, 2026-12-11, authority: owner | `core/contracts/science/persistence/`, `contracts/system/time/`, `daq/` | approved — owner, human, 2026-12-11, authority: owner |
| DAQ-5 | show | time base | Device timestamp semantics | treat the 8 ns `timestamp` as 32-bit, wrapping about every 34.4 s; unwrap with the clock-correlation records of DAQ-4 | `as-is.md` D11: 32-bit in all four fixtures, 18 wraps in F4 | wrong unwrapping; time drift in products | firmware answer on width and on whether `Stop`/reset clears it (task 9) | `daq/ref/fx3/gen1/`, `core/contracts/system/time/` | provisional |
| DAQ-6 | show | raw capture | Fixture set F1–F4 as `fx3-gen1-raw@v1`, exact expected values (tolerance 0), T0 cuts of F1 and F2 | curated `fx3-gen1-raw@v1` imported into `testdata` (`5 files, 87.2M`, `sha256:6b8e79e8...`, deprecated `150only@v1` excluded) and consolidated as sole pin in `daq/tests/golden.yml` | full-frame C++17 CRC-32/MPEG-2 & 1-based `0x01..0x80` chip-frame check of all 148,093 frames passed 2026-12-11 (`daq_fx3_golden_replay`: `t0=2, full=4/4, full_frames=148093`; `muon testdata verify fx3-gen1-raw@v1` OK; `muon testdata check-pins daq/tests/golden.yml` OK) | tests anchored to a wrong oracle | approved — owner, human, 2026-12-11, authority: owner | `daq/tests/golden.yml`; `testdata/catalog.yml` | approved — owner, human, 2026-12-11, authority: owner |
| DAQ-7 | show | device FSM | D5 status timeout | use the spec's 2 s | `as-is.md` §5 D5 | spurious or late faults | now | device FSM baseline change (originally core; now daq) | approved — owner, human, 2026-10-27, authority: owner |
| DAQ-8 | show | device FSM | D6 failure handling | spec wins: Stop → recover → reconfigure (FR-002) | `as-is.md` §5 D6 | unrecoverable runs | now | device FSM baseline change (originally core; now daq) | approved — owner, human, 2026-10-27, authority: owner |
| DAQ-9 | show | device FSM | D7 status validation | spec wins: check header, tail, op and ack bitmap | `as-is.md` §5 D7 | accepting corrupt status | now | device FSM baseline change (originally core; now daq) | approved — owner, human, 2026-10-27, authority: owner |
| DAQ-10 | show | raw capture | D8 status/data demultiplexing | demultiplex 4-byte `FA..FE` frames while acquiring; never persist them as data | `as-is.md` §5 D8; F1, F2 contain status frames | raw stream polluted; replay not byte-identical | now | raw capture baseline change (originally core; now daq) | approved — owner, human, 2026-10-27, authority: owner |
| DAQ-11 | show | raw capture | D15 data loss | never drop raw data (already in requirements) | `as-is.md` §5 D15 | silent data loss | now | raw capture baseline change (originally core; now daq) | approved — owner, human, 2026-10-27, authority: owner |
| DAQ-12 | show | raw capture | D16 frame alignment of files | the capture format must not rely on files starting on frame boundaries | `as-is.md` §5 D16 | replay breaks on split frames | now | raw capture baseline change (originally core; now daq) | approved — owner, human, 2026-10-27, authority: owner |
| DAQ-13 | show | device FSM | Multi-dimensional `DaqStatus` & composite health (`state_machine.md`) | expose orthogonal `LinkState`, `StorageState`, `Continuity` and `consumer_degraded` alongside `DaqState`, computing `Health = max(lifecycle, storage, consumer_degraded)` so lifecycle transitions never clobber active degradation | architecture audit & owner review 2026-12-03 | flat state loses underlying lifecycle or silently clears degraded health | now | `core/contracts/science/fsm/daq_device.yaml`; `daq/` | approved — owner, human, 2026-12-03, authority: owner |
| DAQ-14 | show | device FSM | Command acceptance, `abort_req`, `reset_req` & post-stop restart (`state_machine.md`) | disambiguate every cell to `accept`/`reject`; transition `stopping → ready` on clean stop (direct `ready → starting` re-arms only volatile regs; every `config_req` applies full config); add supervisory `abort_req` (`configuring`/`starting`/`running → fault::recovering`) and `reset_req` (`ready → standby`, `fault::latched → fault::recovering`) | owner review 2026-12-03 | stuck wedged run or unnecessary `Th_data` re-uploads on simple restart | now | `core/contracts/science/fsm/daq_device.yaml`; `daq/` | approved — owner, human, 2026-12-03, authority: owner |
| DAQ-15 | show | device FSM | Composite `fault` (`recovering` vs `latched`), `storage_full` & `transport_lost` | model `fault` with `fault::recovering` (bounded retry budget, unconditionally arming recovery on `stopping` failure to eliminate deadlock) and `fault::latched` (when retries exhaust or `storage_full` triggers safe stop); `initializing` failure returns directly to `disconnected` without broadcast `Stop`; `transport_lost` from any connected state → `disconnected` | architecture audit & owner review 2026-12-03 | deadlock on `stopping` timeout, wasted 6s `Stop` retries on probe failure, or overwriting science data on full disk | now | `core/contracts/science/fsm/daq_device.yaml`; `daq/` | approved — owner, human, 2026-12-03, authority: owner |
| DAQ-16 | show | device FSM | Board-independent 9-state lifecycle & target profile split (`Approach B`) | expose 9 universal outer states (`disconnected`, `initializing`, `standby`, `configuring`, `ready`, `starting`, `running`, `stopping`, `fault`) driven by normalized `IBoardWorkflow` events (`workflow_step`, `workflow_ok`, `workflow_fail`, `workflow_timeout`); relocate all `fx3/gen1` wire framing, opcodes, 512B rule and step chains to `daq/ref/fx3/gen1/profile.yaml` | owner review 2026-12-03; `core/contracts/README.md` boundary rule | every new DAQ board mutates core contracts | now | `core/contracts/science/fsm/daq_device.yaml`; `daq/ref/fx3/gen1/profile.yaml` | approved — owner, human, 2026-12-03, authority: owner |

The hardware and firmware questions D1, D2, D4, D9–D12 and D14 are `blocked: external` (task 9; D13 was resolved by the owner on 2026-11-12, and D3 was resolved as unsupported on 2026-12-02).

## Delegation

None: the owner settles every `show` request.

## Revisions

| Date | What changed | Affected artifacts | Approvals reopened |
|---|---|---|---|
| 2026-12-08 | Reconciled planning with accepted ADR-019/020 and repository extraction; original decisions and results retained | proposal, tasks, contracts, golden-data, archaeology navigation, work index | None by this documentation change; unresolved requests remain provisional |
| 2026-12-11 | Attached revision-bound v3 verification evidence (x86_64, live `shentie-device-3`, 3h `jw-muon-150test`, and unified ARM64 `ok3568-device-1` 50/50 CTest + `systemd`/`gateway.toml` replay smoke) | proposal, tasks, `ok3568_cross_compile.md` | None; `DAQ-4`/`DAQ-5`/`DAQ-6` remain provisional and `ok3568-device-2` hardware integration remains deferred |
| 2026-12-11 | Owner approved and landed `DAQ-4` (reconciled `/daq/clock_corr`, `muon.run_provenance`, and `run_manifest.schema.json` against Draft 2020-12 JSON Schemas with backward-compatible decoding) and `DAQ-6` (imported curated `fx3-gen1-raw@v1` into `testdata`, consolidated `daq/tests/golden.yml`, and verified all 148,093 frames in `daq_fx3_golden_replay`) | proposal, tasks, contracts, golden-data, `testdata/catalog.yml`, `daq/`, `core/contracts/` | None; `DAQ-5` (firmware confirmation) remains provisional |

## Reconciliation evidence (2026-12-08)

- Accepted [ADR-019](../../docs/adr/ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md)
  and [ADR-020](../../docs/adr/ADR-020_v3_modular_contracts_edm_layering_and_webui.md), plus the
  [repository model](../../docs/architecture/repository_model.md), govern current boundaries.
  DAQ-1's removal of `contracts/wire/` is historical: ADR-019 establishes the shared
  `Muon::WireFx3` codec there; hardware reference documents remain in `daq/ref/fx3/gen1/`.
  The old embedded HTTP design is superseded by gateway-only HTTP and internal Backbone RPC.
- Implementation anchors: `contracts` `3aea578` (WireFx3/Protobuf) and `4cfc4b5` (modular
  contracts); `daq` `574edd0` (extraction), `fce8422` (typed RPC/replay timestamps), and
  `a918f1d` (NTP/supervision); `gateway` `bdd536c` (dynamic routing/UI). These commits
  document implementation, not owner acceptance or a new hardware verification result.
- Broader work outside this iteration: `core` `9fced18` / `3eed1d1` (science pipeline),
  `instrument` `8c35997` / `457b3ff` (replay/conditions/orchestration), and `platform`
  `9b42918` (deployment support). No new iteration or execution authorization is implied.
- `platform` `cd290d0` records the [ARM64 workflow](../../governance/ok3568_cross_compile.md),
  including 34 test binaries / 46 invocations. This is a workflow description, not a dated
  result report. A revision-bound native test report and integration-board/soak evidence
  are still needed here before claiming those acceptance criteria passed.
- DAQ-2 remains approved; DAQ-4/5/6 remain provisional. The retained earlier schemas and
  proposed API docs are not proof of v3 conformance. See [contracts](contracts.md).

## Verification evidence (2026-12-11)

- Revision-bound v3 verification results are recorded in [tasks](tasks.md#verification-evidence-2026-12-11)
  for `contracts@947f44f`, `backbone@06d8605`, `core@d311ce3`, `daq@972aeb0`, `gateway@9f54f5a`,
  `instrument@b6a07b8`, and `platform@6a1b42d`: workstation `x86_64` `muon verify` &
  `muon station validate --strict` PASS, unified ARM64 `ok3568-device-1` (`3a:af:62:02:4d:c0`)
  `50/50` native C++ test invocations + 7-unit `systemd`/`gateway.toml` live replay smoke PASS
  (`slabs_dropped_overflow=0`, `WAL=0 B`), and live `x86_64` hardware bench runs on
  `shentie-device-3` and `jw-muon-150test` (3-hour HV-ON cosmic run under `systemd --user`).
  `ok3568-device-2` physical hardware bench integration remains deferred until the bench is ready,
  and open `DAQ-4`/`DAQ-5`/`DAQ-6` decisions remain provisional.

## Risks and verification impact

- The legacy chain cannot run end to end, so golden data relies on hardware captures and hand-checked expectations.
- The December 4 x86_64 FX3 results in [tasks](tasks.md) predate the v3 extraction. They do not
  certify the current v3 branch, ARM64 deployment, a sustained soak, or task 10's legacy reference session.
- Current ARM64 baseline and board roles follow ADR-019 and the linked ARM64 guide:
  `ok3568-device-1` for software verification; `ok3568-device-2` for bench/integration when ready.
  Every result must identify tested revisions, host, hardware/firmware and actual checks.
