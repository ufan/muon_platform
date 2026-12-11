# Tasks

Closed 2026-12-11 against accepted `ADR-019`/`ADR-020` and archived OpenSpec baseline
`daq/openspec/changes/archive/2026-12-11-daq-v3-iteration-1-baseline/`. Paths are workspace-relative.
Statuses: `todo | draft | provisional | blocked: owner | blocked: external | done`.

| # | Repo | Task | Spec IDs | Verification | Status |
|---|---|---|---|---|---|
| 1 | platform, contracts, daq | Wire-protocol ownership (DAQ-1): original reference ownership recorded; ADR-019 places shared `Muon::WireFx3` (`fx3_wire.xml`) in `contracts/wire/fx3/` with hardware references in `daq/ref/fx3/gen1/` | — | `contracts.wire_fx3_test`, accepted ADR-019 and repository model | done |
| 2 | platform; legacy references read-only | Archaeology of `usb_app2` and `legacy/muon400_process/src/fx3` → `as-is.md`, `golden-data.md` | daq:FR-001…daq:FR-006 | owner citation review; DAQ-7 … DAQ-12 approved; D1–D14 settled | done (2026-11-12; D1–D14 closed 2026-12-11) |
| 3 | daq, testdata | Curate F1–F4 as `fx3-gen1-raw@v1`; consolidated pin in `daq/tests/golden.yml`, T0 cuts in `daq/tests/fixtures/` | daq:FR-004, daq:FR-005, daq:FR-009 | `daq_fx3_golden_replay` (`t0=2, full=4/4, full_frames=148093`), `muon testdata verify fx3-gen1-raw@v1`, `muon testdata check-pins daq/tests/golden.yml` | done (2026-12-11: DAQ-6 approved & landed) |
| 4 | daq; retained schema in core | Board-independent 9-state device FSM (`daq/openspec/specs/device-fsm/spec.md`, `daq/tests/contracts/daq_device.yaml`) and target profile (`daq/ref/fx3/gen1/profile.yaml`) | daq:FR-001, daq:FR-002, daq:FR-003, daq:FR-009 | `daq_state_machine_smoke`, `daq_fx3_board_adapter_test`, `openspec validate --specs --strict` | done (2026-12-11: DAQ-13 … DAQ-16 landed in `device-fsm`) |
| 5 | daq, contracts; retained schemas in core | Raw capture, provenance, run metadata, diagnostics and time fields (`daq/openspec/specs/{raw-capture,time-base}/spec.md`); inventory in `contracts.md` | daq:FR-004, daq:FR-005, daq:FR-011 | `daq_raw_segment_roundtrip`, `contracts.schemas`, Draft 2020-12 JSON Schema conformance check | done (2026-12-11: DAQ-2, DAQ-4, DAQ-5 approved & landed) |
| 6 | contracts, backbone, daq, gateway | Domain-service conventions and typed DAQ/Replay RPC (`contracts/proto/muon/v1/daq.proto`, `daq/openspec/specs/service-api/spec.md`, `daq/doc/specs/service-api.md`); outer HTTP/WS/SSE/OpenMetrics quarantined in `gateway` | daq:FR-007, daq:FR-008, daq:FR-010 | `muon verify contracts backbone daq gateway`, `daq_daemon_e2e_test`, `daq_daqctl_cli_test` | done (2026-12-11: baselined under ADR-019/020) |
| 7 | platform | Historical task: pin contracts revision in `west.yml` | — | superseded by independent repositories in `platform/repos/workspace.repos` | done (superseded) |
| 8 | daq, contracts, backbone, gateway | Acquisition service implementation under ADR-019/020: shared WireFx3, Backbone RPC/SlabStore (`daq/openspec/specs/raw-stream/spec.md`), MCAP, async libusb, native ARM64 replay & live hardware benches; `daq` promoted to `maturity: active` | daq:FR-001…daq:FR-012 | `muon verify contracts backbone daq gateway`; native ARM64 `ok3568-device-1` 38/38 CTest + `systemd` replay; live `shentie-device-3` & 3h `jw-muon-150test` cosmic runs | done (2026-12-11) |
| 9 | daq references | Hardware/firmware answers to `as-is.md` D1, D2, D4, D9–D12, D14 and `DAQ-5` | daq:FR-001…daq:FR-006 | settled by `adas1128.pdf`, `formal_protocol_spec.md` §10, `profile.yaml`, 43-segment fleet verification (6- and 8-chip ADMs), and live `shentie-device-3` / `jw-muon-150test` benches | done (2026-12-11) |
| 10 | daq | Legacy Windows `usb_app2` command/status `usbmon` session (`golden-data.md` §5) | daq:FR-001, daq:FR-002 | superseded: Windows-only `libusb-1.0.dll` GUI is locked; command/status/no-ACK `Stop`/`1000 ms` settle/volatile re-arm/fault recovery verified directly on live `shentie-device-3` and `jw-muon-150test` and codified in `daq/ref/fx3/gen1/profile.yaml` | done (2026-12-11: superseded) |
| 11 | core, daq | OpenSpec setup and archived capability baseline (`daq/openspec/specs/*`, `2026-12-11-daq-v3-iteration-1-baseline`) | daq:FR-001…daq:FR-012 | `cd daq && openspec validate --all --strict --archived --no-interactive` (5/5 specs, 1/1 archived change PASS) | done (2026-12-11) |

## Recorded validation (historical, pre-v3 extraction)

- 2026-12-04, task 3: full-frame CRC-32/MPEG-2 verification across all **148,093** F1–F4 frames, T0 cuts, `Fx3StreamDemuxer` and `ScanFx3RawStream`.
- 2026-12-04, tasks 5/6: MCAP `mcap.v1`, `PosixSyncFileWriter`, 1 Hz chunk flush, chunk CRC, parse diagnostics and bare `.dat` fallback implemented; DAQ-2 approved.
- 2026-12-04, task 8: earlier core-hosted implementation recorded 12/12 CTests and Phase 1 live FX3 bench on `shentie-device-3` (`04b4:00f1`, `field_relative`, 3 ADMs `0x07`, 6 chips/ADM: baseline 4,647 frames, cosmic 206,397 frames @ ~11.5 kHz, volatile re-arm + abort recovery 5,211 frames, 0 CRC/continuity/sync errors).

## Closure verification evidence (2026-12-11, `main`)

- **Workstation `x86_64` (`muon verify`, `openspec`, `testdata`, `muon station validate`):**
  - `contracts` 4/4, `backbone` 5/5, `core` 20/20, `daq` 10/10 (`fx3_golden_replay ok (t0=2, full=4/4, full_frames=148093)`, `raw_segment_roundtrip ok`), `gateway` 5/5, `instrument` 12/12, `platform` 46/46 PASS.
  - `muon testdata verify fx3-gen1-raw@v1` OK (`5 files, 87.2M`); `muon testdata check-pins daq/tests/golden.yml` OK.
  - Draft 2020-12 JSON Schema conformance verified across `clock_correlation.schema.json`, `timestamp.schema.json`, `run_manifest.schema.json`, and `parse_diagnostics.schema.json`.
  - `cd daq && openspec validate --all --strict --archived --no-interactive`: 5/5 capability specs (`device-fsm`, `raw-capture`, `raw-stream`, `service-api`, `time-base`) and 1/1 archived baseline change PASS.
  - `muon station validate --strict` PASS (`0` errors, `0` warnings) on `shentie_device_3`, `muon_150test`, `ok3568_replay_bench`; `muon doctor` PASS; `legacy/*` 6/6 `LOCKED`.
- **Native ARM64 (`ok3568-device-1`, `192.168.101.251`, MAC `3a:af:62:02:4d:c0`, Linux `6.1.118` / Buildroot `2024.02`, GCC `12.4.0`):**
  - Unified cross-compile on `jw-ok3568-dev` (host pre-generated `commsdsl2comms 6.3.2` + `protoc 3.21.12`); all native ARM64 CTests PASS (`38/38`) + full `systemd` (`Type=notify`, `WatchdogSec=15s`, `kill -9` recovery, 60× accelerated live replay `155,904` frames / `0` drops, `0.275 s` shutdown) and prior 8-campaign endurance replay (`2,785,728` frames, live MCAP ring eviction `54→4`). Physical hardware bench integration on `ok3568-device-2` is tracked outside DAQ Iteration 1 once the bench is assembled.
- **Live hardware benches (`x86_64`):**
  - **`shentie-device-3`** (`04b4:00f1`, `field_relative`, 3 ADMs `0x07`, `fired_strips=2`, `trigger_layers=2`, `3.0σ`, `181.09 s`): `952` tracks (`94.1%` 6-plane), `R_raw = 5.257 Hz` / `R_corr = 6.80 Hz`, `t0_span/T_wall = 0.9906`, `0.0000%` timestamp non-monotonicity, `0` wire/CRC errors.
  - **`jw-muon-150test`** (`0.4×384` 3-layer Micromegas, `lab_absolute` `3.0σ`, continuous `10,798.34 s` / `3.0 h` under `systemd --user`): `5/5` services active (`183/183` samples), `slabs_dropped_overflow=0`, `19,140` frames, `4,782` events, `2,843` tracks (`96.55%` 6-plane), `12` DAQ + `11` track rotated MCAPs, `9 ms` stop, safe HV ramp-down to `0.00 V`.
