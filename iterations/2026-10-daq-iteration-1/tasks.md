# Tasks

Repositories after 2026-10-23 (ADR-015, repository model): DAQ is `core/daq/`; its contracts are in `core/contracts/`.
Statuses: `todo | draft | provisional | blocked: owner | blocked: external | done`. DAQ-n ids are decision requests in `proposal.md` `## Decision requests`.

| # | Repo | Task | Spec IDs | Verification | Status |
|---|---|---|---|---|---|
| 1 | platform, core | Decide wire-protocol ownership (DAQ-1): `daq/ref` owns it; `contracts/wire` removed | — | decision recorded in proposal | done |
| 2 | (legacy) | Archaeology of `usb_app2` and `legacy/muon400_process/src/fx3` → `as-is.md`, `golden-data.md` (skill `muon-legacy-archaeology`) | daq:FR-001…daq:FR-006 | reviewer check (owner, citations); owner settles DAQ-7 … DAQ-12 | done (2026-11-12: citations verified; DAQ-7 … DAQ-12 approved; D13 and `daemon-dev` vs `deploy-*` recorded) |
| 3 | core, testdata | Golden-data plan: pick raw datasets from `testdata` (placeholders today, ADR-011), add the first recorded captures from `jw-muon-150test` as new `testdata` ids, pin them in `core/daq/tests/golden.yml` → `golden-data.md` | daq:FR-004, daq:FR-005, daq:FR-009 | fixtures replay (`daq.fx3_stream_demux_t0`, `daq.fx3_golden_replay`) | blocked: owner (core T0 cuts, `Fx3StreamDemuxer`, `golden.yml` & 148,093-frame CRC check done 2026-12-04, excluding deprecated `150only@v1`; `muon testdata import fx3-gen1-raw` awaits owner `ask` approval on DAQ-6) |
| 4 | core | `contracts/science/fsm/daq_device.yaml` from the state machine spec | daq:FR-001 | table review; transition tests generated or checked | done (2026-12-03: 9-state board-independent v2 contract, `fx3/gen1/profile.yaml`, C++17 coordinator + `IBoardAdapter` interfaces & exhaustive tests; DAQ-13 … DAQ-16 approved) |
| 5 | core | Raw-capture format + run metadata (`DAQ-2` multi-channel Foxglove MCAP `mcap.v1`; builds on provisional `DAQ-4` and `DAQ-5`), including provenance, realtime parse diagnostics and time-sync fields; `contracts/system/time/` | daq:FR-004, daq:FR-005, daq:FR-011 | schema review + `daq.raw_segment_roundtrip`, `daq.contracts_schema_check` | provisional (2026-12-04: upgraded from `muon.rawseg.v1` to multi-channel Foxglove MCAP `mcap.v1` + `parse_diagnostics.schema.json` + `PosixSyncFileWriter` + `1 Hz` chunk flush + `onChunk` CRC-32 + bare `.dat` fallback per `daq:ADR-010`; `DAQ-2` approved, awaits `DAQ-4` review) |
| 6 | core | `contracts/system/domain_service/` pattern (RFC 9457 + CloudEvents 1.0) + `contracts/science/api/` DAQ service API (OpenAPI 3.1.0 + AsyncAPI 3.0.0 + OpenMetrics 1.0) on top of it | daq:FR-007 | schema review + `daq.contracts_schema_check` | provisional (2026-12-04: upgraded to OpenAPI 3.1.0 + AsyncAPI 3.0.0 + RFC 9457 + CloudEvents 1.0 + OpenMetrics 1.0 per `daq:ADR-010`) |
| 7 | — | ~~Pin the new `contracts` revision in `west.yml`~~: obsolete, because contracts change together with core (engineering process §4) | — | — | obsolete |
| 8 | core | Implementation following `core/daq/doc/implementation-priorities.md` and `daq:ADR-010` `P1` baseline (`SlabStore`, `Foxglove MCAP`, `ZeroMQ` `IRawStreamTap`, `libhv` `IControlServer`, `CommsChampion` wire codec, `libusb-1.0` async FX3 adapter) | daq:FR-001…daq:FR-012 | `muon verify core` + Phase 1 hardware bench tests (`shentie-device-3`) | draft (in progress — `P1` baseline rollout) |
| 9 | (external) | Hardware/firmware answers to `as-is.md` D1, D2, D4, D9–D12, D14; record them in `core/daq/ref/fx3/gen1/` | daq:FR-001…daq:FR-006 | answers recorded | blocked: external |
| 10 | core, testdata | Hardware reference session on `shentie-device-3` / `jw-muon-150test` (`golden-data.md` §5) → `fx3-gen1-session@v1` | daq:FR-001, daq:FR-002 | session recorded | ready for Phase 1 bench (`shentie-device-3` freed 2026-12-04; `muon testdata import` remains `ask`) |
| 11 | core | Set up `core/openspec/` from `platform/templates/project/openspec/` (`openspec init`; `openspec/config.yaml` with core's placeholders), needed before any baseline change (step 3) | — | `openspec validate --all --strict`; `muon verify core` | done (core 5488135) |

## Next

- Settled 2026-10-27: DAQ-3 and DAQ-7 … DAQ-12 approved. DAQ-7 … DAQ-12 land in the device FSM and
  raw capture baseline changes (step 3). Still to settle: DAQ-6 after the full-frame CRC check (task 3),
  DAQ-4 and DAQ-2 with task 5, DAQ-5 after the firmware answer (task 9).
- Settled 2026-11-12: Task 2 complete (`as-is.md` citations verified; `daemon-dev` vs `deploy-*` firmware/threshold distinction and D13 recorded).
- Settled 2026-12-03: Task 4 complete (`daq_device.yaml` v2 9-state contract, `fx3/gen1/profile.yaml`, C++17 coordinator & `IBoardAdapter` interfaces; DAQ-13 … DAQ-16 approved; platform ADR-016 and core architecture recorded).
- Completed up to `ask` gate 2026-12-04: Task 3 in `core` (T0 cuts `f1_baseline_t0.dat` & `f2_cosmic_t0.dat` from `shentie@v1` excluding deprecated `150only@v1`, C++17 `Fx3StreamDemuxer` + `ScanFx3RawStream`, `core/daq/tests/golden.yml`, and full-frame CRC-32/MPEG-2 verification across all 148,093 frames of F1–F4). Ready for owner `ask` approval on `DAQ-6` to run `muon testdata import fx3-gen1-raw`.
- Updated 2026-12-04 (`daq:ADR-010`, `ADR-016` refined): Owner approved Stage-2 priority-ranked technical stack (`P1 > P2 > P3`) and `DAQ-2` (multi-channel **Foxglove MCAP v2.2.0**). Upgrading Tasks 5 & 6 to OpenAPI 3.1.0 + AsyncAPI 3.0.0 + RFC 9457 + CloudEvents 1.0 + OpenMetrics 1.0 and Foxglove MCAP `mcap.v1`, plus implementing `P1` `SlabStore`, `ZmqStreamTap`, and `LibhvControlServer`, ahead of Phase 1 hardware bench verification on `shentie-device-3`.
- External (task 9): questions D1, D2, D4, D9, D10, D11, D12, D14 for the hardware/firmware side (D3 resolved unsupported 2026-12-02; ChipFrame 1-based `0x01..0x80` channel IDs clarified in `formal_protocol_spec.md` & `protocol.asn` on 2026-12-04).
- Owner with hardware (task 10): Phase 1 bench host `shentie-device-3` (`deploy` / `field_relative`, Cypress FX3 `04b4:00f1`) is available for live verification (`jw-muon-150test` currently in use).
- Hardware tests: none run (archaeology only).
