# Tasks

Reconciled 2026-12-08 against accepted ADR-019/020. Paths are workspace-relative unless stated.
DAQ moved from `core/daq/` to `daq/`; shared codec/control contracts are in `contracts/`,
transport in `backbone/`, and outer HTTP in `gateway/`. Earlier scientific schemas remain in
`core/contracts/`; see [contract inventory](contracts.md) and [proposal evidence](proposal.md#reconciliation-evidence-2026-12-08).
Statuses: `todo | draft | provisional | blocked: owner | blocked: external | done`.
DAQ-n IDs refer to decision requests in `proposal.md`. Dated results below are historical,
not fresh verification of the v3 checkout. Task IDs and prior approvals are preserved.

| # | Repo | Task | Spec IDs | Verification | Status |
|---|---|---|---|---|---|
| 1 | platform, contracts, daq | Wire-protocol ownership (DAQ-1): original reference ownership recorded; ADR-019 now places the shared codec in `contracts/wire/fx3/` with hardware references in `daq/ref/fx3/gen1/` | — | DAQ-1 historical decision; accepted ADR-019 and repository model | done (original decision; later supersession documented, not a new approval) |
| 2 | platform; legacy references read-only | Archaeology of `usb_app2` and `legacy/muon400_process/src/fx3` → `as-is.md`, `golden-data.md` | daq:FR-001…daq:FR-006 | historical owner citation review | done (2026-11-12: citations verified; DAQ-7 … DAQ-12 approved; D13 and firmware variants recorded) |
| 3 | daq, testdata | Curate F1–F4 as `fx3-gen1-raw@v1`; current pins in `daq/tests/golden.yml`, T0 cuts in `daq/tests/fixtures/` | daq:FR-004, daq:FR-005, daq:FR-009 | current `daq_fx3_golden_replay`; historical `daq.fx3_stream_demux_t0` and `daq.fx3_golden_replay` results | blocked: owner (148,093-frame check recorded 2026-12-04; deprecated `150only@v1` excluded; DAQ-6 selection remains provisional and curated import requires explicit `ask` approval) |
| 4 | daq; retained schema in core | Board-independent 9-state device FSM; table retained in `core/contracts/science/fsm/daq_device.yaml`, test copy in `daq/tests/contracts/daq_device.yaml`; target profile in `daq/ref/fx3/gen1/profile.yaml` | daq:FR-001 | current `daq_state_machine_smoke`; baseline-change evidence still needed separately | done (2026-12-03 implementation/decision milestone; DAQ-13 … DAQ-16 approved; does not establish a v3 behaviour baseline) |
| 5 | daq, contracts; retained schemas in core | Raw capture, provenance, run metadata, diagnostics and time fields; inventory in `contracts.md` | daq:FR-004, daq:FR-005, daq:FR-011 | current `daq_raw_segment_roundtrip`, `contracts.schemas`; schema/provenance review | provisional (DAQ-2 approved 2026-12-04; DAQ-4 review and DAQ-5 firmware semantics remain open; historical MCAP implementation evidence preserved below) |
| 6 | contracts, backbone, daq, gateway | Domain-service conventions and typed DAQ RPC; outer HTTP/WS/SSE/OpenMetrics in gateway; earlier OpenAPI/AsyncAPI retained in core | daq:FR-007 | `muon verify contracts backbone daq gateway`; API/baseline review and old-to-v3 conformance evidence outstanding | provisional (earlier API work recorded 2026-12-04; v3 implementation commits in proposal do not substitute for approval) |
| 7 | platform | Historical task: pin contracts revision in `west.yml` | — | original task became obsolete when contracts shared core's revision; independent repositories now follow platform manifests | done (historical task superseded; no new pin update authorized by reconciliation) |
| 8 | daq, contracts, backbone, gateway | Acquisition service implementation under ADR-019/020: shared WireFx3, Backbone RPC/SlabStore, MCAP and async libusb; gateway hosts HTTP | daq:FR-001…daq:FR-012 | current `muon verify contracts backbone daq gateway`; December 4 bench result applies to the earlier implementation only | provisional (Wave 1 bench passed 2026-12-04; later v3 extraction/RPC changes exist; current revision validation, baseline and review evidence remain to be linked) |
| 9 | external; daq references | Hardware/firmware answers to `as-is.md` D1, D2, D4, D9–D12, D14 | daq:FR-001…daq:FR-006 | authoritative answers recorded in `daq/ref/fx3/gen1/` | blocked: external (bench observations do not replace firmware confirmation) |
| 10 | daq, testdata | Legacy command/status reference session (`golden-data.md` §5) → `fx3-gen1-session@v1`, with USB trace, GUI log and thresholds | daq:FR-001, daq:FR-002 | verify required artifacts and provenance; curated import is `ask` | blocked: owner (hardware scheduling and import approval; no catalogued session found during reconciliation; December 4 rewrite bench is a separate result) |
| 11 | core, daq | Original OpenSpec setup in core, now also present in extracted daq | — | `core/openspec/config.yaml` and `daq/openspec/config.yaml` exist; no baseline changes/specs found in either directory | done (original core setup commit `5488135`; configuration existence does not advance capability baseline approval) |

## Recorded validation (historical)

- 2026-12-04, task 3: full-frame CRC-32/MPEG-2 verification across all **148,093** F1–F4
  frames, T0 cuts, `Fx3StreamDemuxer` and `ScanFx3RawStream` recorded complete up to the
  curated-import gate. See [golden-data](golden-data.md) for exact expectations and provenance.
- 2026-12-04, tasks 5/6: MCAP `mcap.v1`, `PosixSyncFileWriter`, 1 Hz chunk flush, chunk CRC,
  parse diagnostics and bare `.dat` fallback recorded implemented; DAQ-2 approved. Earlier
  API schemas used OpenAPI 3.1.0, AsyncAPI 3.0.0, RFC 9457, CloudEvents 1.0 and OpenMetrics 1.0.
- 2026-12-04, task 8: earlier core-hosted implementation recorded **12/12 CTests** and Phase 1
  live FX3 bench on `shentie-device-3` (`04b4:00f1`, `deploy` / `field_relative`, 3 online
  ADMs `0x07`, 6 chips/ADM). Baseline: **4,647 frames, 3,568,896 hits**. Cosmic:
  **206,397 frames at ~11.5 kHz, 1,251,756 hits**. Stop → volatile re-arm start → abort
  recovery → disconnect: **5,211 frames**. Reported **0 CRC/continuity/sync/chip/hit-channel
  errors**, sealed SHA-256 Zstd MCAP, `/daq/parse_diag`, `run_manifest.json`, ZeroMQ and
  then-embedded HTTP/SSE/WS/OpenMetrics, with `slab_active_slots=0`.
  `daq/ref/fx3/gen1/profile.yaml` retains the Stop no-ACK and 1000 ms reset-settle observations.
  The original tracker did not bind this result to an exact tested commit or artifact report;
  retain that traceability gap rather than treating it as v3 acceptance.

## Next

- Task 3 / DAQ-6: obtain fixture-selection decision and explicit approval to import into `testdata`;
  retain placeholder pins, exact expectations, and exclusion of `150only@v1` until then.
- Task 5 / DAQ-4: review provenance and clock-correlation fields against retained schemas and
  current v3 contracts. DAQ-2 is already approved; do not request that approval again.
- Task 9 / DAQ-5: obtain firmware answers for D1, D2, D4, D9–D12 and D14, especially timestamp
  width and reset semantics. D3 is resolved unsupported; D13's firmware distinction is recorded.
- Tasks 4–8: link capability-specific baseline changes, approval/landing records, validation and
  independent readiness evidence before advancing playbook steps. Existing code alone is insufficient.
- Task 10: arrange the legacy reference session and record command/status traces and provenance;
  recheck hardware availability instead of assuming December 4 availability still holds.
- Task 8: attach revision-bound v3 test results, then hardware integration and soak evidence.
  Follow [ARM64 workflow](../../governance/ok3568_cross_compile.md) for board roles and checks;
  distinguish native software replay on `ok3568-device-1` from hardware integration on
  `ok3568-device-2`. Workflow instructions and December 4 x86_64 results do not establish ARM64 acceptance.
