# As-is specification: legacy DAQ (task 2)

Status: done (2026-11-12; citations verified; DAQ-7 … DAQ-12 approved; D13 resolved 2026-11-12 and D3 resolved 2026-12-02; D1, D2, D4, D9–D12, D14 settled 2026-12-11 in `daq/ref/fx3/gen1/formal_protocol_spec.md` §10 and `profile.yaml`). Iteration step 1 (engineering process §1). Legacy code is reference only.

Navigation reconciled 2026-12-08: the hardware reference moved from `core/daq/ref/fx3/gen1/`
to `daq/ref/fx3/gen1/` under ADR-019. Legacy source revisions, observations, discrepancy IDs
and prior decisions below are preserved. Bench observations and the shared-codec extraction
are tracked in [proposal](proposal.md#reconciliation-evidence-2026-12-08); they do not settle
unanswered hardware/firmware questions by themselves.

**Sources examined (read-only, locked):**

| Reference | Revision | What it is |
|---|---|---|
| `legacy/usb_app2`, branch `daemon-dev` | `3a00ac2` (2025-12-19) | PyQt5 operator GUI that controls the FX3/DCM and writes raw captures. Lab-hardware version (matches lab firmware: extracts and configures absolute thresholds). |
| `legacy/usb_app2`, branch `deploy` | `f9ba4e0` (2026-03-03) | Field version (matches field firmware: extracts and configures pedestal-subtracted relative thresholds; integrates quasi-online `data_process.sh` pipeline and muon track publishing after every file). `deploy-device-2` is identical; `deploy-device-3` (`5659534`) changes only the device id. |
| `legacy/usb_app2`, branch `v3-dev` | `c3ecfc1` | "online recon added for windows". Not examined in detail. |
| `legacy/muon400_process/src/fx3`, branch `hotfix` | `153382e` | **Offline converter**, not a USB reader: parses a raw capture and repacks it into the "USTC format" used by the legacy chain. |
| Authoritative | `daq/ref/fx3/gen1/formal_protocol_spec.md` | Device ↔ host protocol (source document dated 2025-11-07/11). |
| Evidence | `testdata` raw captures (see `golden-data.md`) | Byte-level checks with an independent scanner written to the spec. |

**Branch relationship (`daemon-dev` vs `deploy-*`, owner clarification 2026-11-12):**
`daemon-dev` and `deploy-*` target different on-board firmware versions and differ in two ways:
1. **Threshold extraction & board configuration:** `daemon-dev` extracts and configures an **absolute** threshold (`floor(0x4000 − kσ)`), whereas `deploy-*` extracts and configures a **relative** threshold subtracting the pedestal center (`floor(mean + kσ) − 0x4000`).
2. **Quasi-online pipeline & track publishing:** `deploy-*` runs the offline processing chain and publishes muon tracks after each rotated file (`online/bin/data_process.sh -p ...`), whereas `daemon-dev` is acquisition/control only.

Despite these firmware and workflow differences, they affect only configuration and threshold extraction; **the recorded raw capture format (`ffab53xx` frames) is identical across both versions.**

Citations use `repo:path:lines@commit`. "Evidence" means checked against recorded raw captures.

## 1. Transport (usb_app2)

- **Device:**
  - USB VID `0x04b4` (Cypress), PID `0x00f1`; interface (0,0); bulk OUT EP `0x01`, bulk IN EP `0x81` (`usb_app2:main.py:42-45@3a00ac2`);
  - pyusb + libusb1;
  - the backend is hard-coded to load `libusb-1.0.dll`, so the GUI was written for Windows (`main.py:40`);
  - Linux access needs the udev rule `88-cyusb.rules` (VID `04b4`, mode 666).
- **One IN endpoint carries both** the 4-byte status frames and the acquisition data stream. While acquiring, the reader thread consumes everything, so late status frames end up in the raw file. Evidence: `shentie@v1 assembly/cabin_assembly/baseline/nohv/run-0.dat` starts with `fa 06 02 fe  fa 06 04 fe  fa 07 07 fe`, and `150only@v1 run-30.dat` contains one status frame mid-stream.
- **Reads:**
  - every read requests 16384 bytes;
  - command acknowledgements wait 1000 ms (300 ms for threshold data) (`main.py:834-851`, `:623`);
  - the acquisition reader waits up to 60 s per read and ignores `errno 110` timeouts (`threads.py:39-75`).
- **Writes:** one `ep_out.write` per command frame (`main.py:853-867`).

## 2. Commands (usb_app2)

Every frame is `FA <adm_select> <op_type> <op_value> [payload]` (`main.py:745-832`).

| Prototype name | Bytes / payload | Sent to | Spec meaning |
|---|---|---|---|
| `Check` | `FA FF 01 00` | all | Check link. The status `value` byte is the online-ADM bitmap, stored as `self.boards` (`main.py:716-718`) |
| `02-Reg02` | `FA <b> 02 00` + N×(`chip_id`, 24-bit value) | **one board at a time** | op 0x02 = write **REG1**. Default value `0x00ac0837` for every chip |
| `02-Reg03` | `FA <b> 03 00` + N×(`chip_id`, value) | one board at a time | op 0x03 = write **REG0**. Default `0x0080010f` |
| `03-Th_data` | `FA <b> 04 <chip> ` + 128×(`channel`, 24-bit threshold) | per board, per chip | op 0x04, but `op_value` carries the **chip index** (spec: `ram_id`) (`main.py:814-832`) |
| `05-Th_value` | `FA <b> 05 <v>` | per board; per-layer values from the GUI (`main.py:1246-1343`) | op 0x05 = **threshold count**. Default `0x07` (daemon-dev) / `0x02` (deploy) |
| `06-Th_enable (baseline/Cosmic)` | `FA <b> 06 00/01` | per board | op 0x06 acquisition mode (matches the spec) |
| `Select_Trigger_Layers` | `FA 00 81 <n>` | back-end | op 0x81 trigger layers. Default 3 (daemon-dev) / 2 (deploy) |
| `08-Filter` | `FA <b> 08 00` | per board | **not in the spec** |
| `Start` | `FA <online-bitmap> 07 01` | online boards | op 0x07 start |
| `Stop` | `FA FF 07 00` | **always broadcast** (commit `ac475a7`) | op 0x07 stop |

- **N, the number of register entries,** is `chips_per_board`, selectable as 6/16/24. The default is **24** on `daemon-dev` and **6** on `deploy` (`main.py:145-163`; deploy diff). The evidence shows **6 chips per ADM** in every capture.
- **Status handling:**
  - only the length is checked (`readed != 4`); header `FA`, tail `FE`, `return_op_type` and the acknowledgement bitmap are never validated;
  - after each command the prototype sleeps 0.1 s;
  - on a bad or missing status it logs, shows a dialog and **aborts the sequence**: no Stop, no retry, no reconfiguration;
  - `Stop` in the command path does not wait for its status; it starts the stop/drain sequence (`main.py:704-707`).

## 3. Control flow and state (usb_app2)

The operator drives everything by hand. There is no explicit state machine; flags `is_running` / `is_stopping` and Qt timers stand in for one.

1. **Connect:** `set_configuration`, find the endpoints (`main.py:434-465`).
2. **`Check`** gives the online-ADM bitmap and the layer indicators.
3. **Registers:** `02-Reg02`, `02-Reg03` per board. Check prints a reminder to send these manually (`main.py:722`).
4. **Thresholds:** load the Excel threshold file (`main.py:1105-1224`), then `03-Th_data` per board and chip.
5. **`05-Th_value`** per board.
6. **Mode:** `06-Th_enable` (baseline or cosmic) per board. This sets `collection_mode` on the host too.
7. **`Select_Trigger_Layers`.**
8. **`Start`:**
   - reads its status;
   - creates the directory `<data_dir>/<YYYYmmdd_HHMM>/`;
   - starts `UsbReaderThread` and a `FileWriterThread` writing `<run_prefix>-<n>.dat`;
   - starts a 1 s timer (`main.py:890-940`).
9. **Rotation:** every `file_interval_minutes` (10 on daemon-dev, 2 on deploy) the writer is replaced and a new file opened. No command is sent to the device, so acquisition continues (`main.py:1356-1390`).
10. **`Stop`:** broadcast Stop, sleep 0.5 s, stop the reader, then drain the IN endpoint: 16 KB reads with a 1 s timeout until 20 consecutive empty reads, about 20 s (`main.py:989-1041`, `threads.py:139-178`).

**Recovery (`复位 USB`, `main.py:1589-1685`):**
- broadcast Stop, `clear_halt` both endpoints, dispose resources;
- poll up to 15 s for the device to re-enumerate, `set_configuration`, drain;
- then it claims to "auto Start" but sends `FA FF 06 00`, i.e. **set baseline mode**, not Start (bug);
- `old_dev.reset()` is called after `old_dev = None`, so the USB reset never happens (bug).

**Persistence (`threads.py:82-137`):**
- raw USB payloads are concatenated with no header, run metadata, checksum or index;
- writes are batched to 2 MB, or flushed every 2 s;
- no fsync.

**Data loss:**
- the reader queue holds 20,000 packets; when full, packets are **dropped** with only a log line (`threads.py:54-58`);
- on stop, the writer's final batch is reopened in append mode, so ordering is preserved, but nothing reports loss.

**Deploy-only:**
- after each file the writer runs the legacy chain twice: `online/bin/data_process.sh -p -i 120 -I 2 -r 1 -b <start_ms> -c online/config -d <file> -L 0x7 -m 40 -k 3 -M -K tracks`, then the same with `-k 2 -UDFPHM -K tracks_2` (`threads.py` deploy diff);
- here `-p` pushes tracks to a database, `-I` is the device id, `-b` the acquisition start in epoch ms, and `-c` the config directory (now `legacy/config`).

So in the field, DAQ, preprocess and recon are coupled per file through a shell script.

## 4. Data format: what the evidence shows

The spec is right about the frame layout. Checks on four datasets (section 6) settle what it leaves open:

| Item | Evidence | Spec says |
|---|---|---|
| Byte order | big-endian throughout | same |
| CRC word (`N+3`) | **CRC-32/MPEG-2** (poly `0x04C11DB7`, init `0xFFFFFFFF`, no reflection, no final XOR) over the USB frame from DW1 (`ffab53xx`) through the `ffcc0000` trailer inclusive. 300/300 frames matched in each file checked | "CRC check word", no algorithm |
| `frame_index` | **one DCM-wide counter** across all ADMs; continuous (0 gaps in 123,864 frames); **resets to 0 at Start** (baseline files start at 0); continues across file rotation | continuous, starts from 0 |
| Device timestamp | **32-bit**, shared by all ADMs (identical deltas), 8 ns units, **wraps every 2³²×8 ns ≈ 34.36 s** (17–18 wraps in a 10-min file) | "8 ns units" |
| `dcm_sync_id` vs `adm_sync_id` | always equal | `adm_sync_id` is the sampling cycle |
| Chip `word_count` (`ee`) | always **hits + 4** (temperature word + 3 trailer words) | `word_count`, undefined |
| Chip word 1 | `00 0A <temp16>`: the 16-bit field before the temperature is always `0x000A` | `yy = 0x0A` |
| Chips per ADM frame | 6 in every capture | chips 0..5 in the register config |
| Hits per chip | cosmic: zero-suppressed; baseline (`ffab530f`): all 128 channels (`ee = 0x84`) | non-hit channels compressed out |
| Event layout | each trigger: one frame per online ADM, **adjacent** in the stream, never interleaved; all online ADMs report every trigger; the last event at a stop or rotation boundary may be incomplete | aggregate by `trigger_id`; frames not ordered by `adm_index` |
| Zero padding after `fffeaaaa` | none seen (the Python parser tolerates it) | none |
| Status frames in the data stream | present (section 1) | not addressed |

Physics and hardware constants used by the legacy code:
- **Temperature:** `T[°C] = (raw − 0x5DAC)/80 + 25` (`fx3:inc/unpack.h:50-55@153382e`).
- **Voltage test:** `V = (end0 & 0xFFFF) × 28.924e-6 + 0.602` (`unpack.h:56`).
- **ADC:** 24-bit; baseline offset **`0x4000` (16384)**.
- **Thresholds:** `deploy-*` extracts a **relative** threshold subtracting the pedestal center (`floor(mean + kσ) − 0x4000`, clipped to ≥0, with values above `0x3000` replaced by `0x4000` to mask EMI channels). `daemon-dev` extracts an **absolute** threshold (`floor(0x4000 − kσ)`, negative k allowed). Each matches its corresponding on-board firmware version; `k` defaults to 3 per layer (`analysis.py:331-340` on both branches).
- **Channel key:** `fec(3) | chip(5) | channel(8)` (`threads.py:190-198`).

## 5. Discrepancies with the authoritative references

All items below are now resolved and codified in `daq/ref/fx3/gen1/{formal_protocol_spec.md,profile.yaml}` and `daq/openspec/specs/` (2026-12-11).

| # | Topic | Legacy | Spec / evidence | Resolution |
|---|---|---|---|---|
| D1 | op 0x05 | "Th_value", 0x07 / 0x02 | "threshold count" | Resolved (2026-12-11): per-ADM minimum over-threshold strip multiplicity (`threshold_count` / `fired_strips`, `uint8` `1..255`), verified live on `shentie-device-3` (`2`) and `jw-muon-150test` |
| D2 | op 0x04 `op_value` | chip index | `ram_id` | Resolved (2026-12-11): in host command `0x04`, `op_value` selects per-chip threshold RAM (`0..chips_per_adm-1`); in uploaded Chip Frame DW0, `ram_id` reports the circular FPGA view-window slot |
| D3 | op 0x08 "Filter" | sent per board, value 0 | not defined; owner 2026-12-02: unsupported and will not be supported | Resolved: drop; do not implement |
| D4 | Register naming | `02-Reg02`→op 0x02, `02-Reg03`→op 0x03 | 0x02=REG1, 0x03=REG0 (`adas1128.pdf`) | Resolved (2026-12-11): `0x02` = 24-bit ADAS1128 `REG1` (default `0x00ac0837`, echoed in `0x83 cr1`), `0x03` = 24-bit ADAS1128 `REG0` (default `0x0080010f`, echoed in `0x82 cr0`, carries ADC gain code) |
| D5 | Status timeout | 1000 ms (300 ms for thresholds) | 0..2 s | Resolved (`DAQ-7`): use 2000 ms |
| D6 | Failure handling | abort sequence | Stop → recover → reconfigure | Resolved (`DAQ-8`): spec wins (`FR-002`) |
| D7 | Status validation | length only | header/tail/op/ack bitmap | Resolved (`DAQ-9`): spec wins |
| D8 | Status/data demultiplexing | none (status lands in raw files) | not specified | Resolved (`DAQ-10`): demultiplex 4-byte `FA..FE` frames while acquiring; never persist them as data |
| D9 | CRC | ignored | evidence: CRC-32/MPEG-2 | Resolved (2026-12-11): CRC-32/MPEG-2 over `DW1..DW(N+2)` (`0` errors across `148,093` golden frames and `>3M` bench/fleet frames; `formal_protocol_spec.md` §10) |
| D10 | `frame_index` | never checked | evidence: DCM-wide, reset at Start | Resolved (2026-12-11): 16-bit DCM-wide modulo-65536 counter, reset to `0` after `Stop`/reset, continuous across file/MCAP rotation (`formal_protocol_spec.md` §10) |
| D11 | Timestamp width | 32-bit read | evidence: 32-bit, wraps ~34.36 s | Resolved (`DAQ-5`, 2026-12-11): 32-bit 8 ns DCM tick counter (`2^32` modulus, `34.36 s` wrap, reset on `Stop`), unwrapped per ADM and anchored via `/daq/clock_corr` |
| D12 | Chips per ADM | default 24 / 6 / fixed 6 | evidence: 6 (`384/256` ch) and 8 (`0.8×512`) | Resolved (2026-12-11): variable by ADM/detector variant (`6` on `0.4×384`/`1.0×384`/`1.6×256`, `8` on `0.8×512` fleet detectors; `chips_per_adm` configurable) |
| D13 | Threshold algorithm | `daemon-dev` absolute vs `deploy-*` relative (pedestal-subtracted) | owner 2026-11-12: each matches a different on-board firmware version | Resolved: affects baseline extraction and board configuration only; recorded raw data format is identical |
| D14 | Stop scope | broadcast `FF` | `adm_select` selects boards | Resolved (2026-12-11): always broadcast `FA FF 07 00`; `Stop` emits no 4-byte status ACK (`stop_emits_status_ack: false`) and requires bulk-IN quiet drain + `post_stop_settle_ms = 1000` (`profile.yaml`) |
| D15 | Data loss | silent drop when queue is full | DAQ integrity (FR-004/006) | Rewrite never drops raw data (already in requirements) |
| D16 | Frame alignment of files | files start on frame boundaries in the evidence | — | Capture format must not rely on it |
| D17 | Recovery bugs | "auto Start" sends `06 00`; USB reset not executed | — | Lesson only |
| D18 | Threshold file | Excel command rows `04-Th_value`, `05-Th_enable`, `03-Th_config` are silently not sent; header written for 3 layers only | — | Replace the Excel format (preprocess/conditions) |
| D19 | Trigger-layer GUI | options 7 and 8 map to `0x01` | — | Lesson only |
| D20 | fx3 converter | start tag effectively unchecked (`uint16(tag>>8)` compared with `0xffab`), 6 chips hard-coded, CRC and continuity ignored | — | Preprocess iteration |

## 6. What the rewrite should take from this

These are candidates for the spec deltas in DAQ iteration step 3. They are not decided.
- Treat the IN endpoint as a mixed stream: a framing layer separates status frames from `ffab53xx` USB frames. That way command handling works during acquisition, and raw captures hold only data. Optionally keep status frames in a separate log.
- Validate per frame: sentinels, the length relation, CRC-32/MPEG-2, global `frame_index` continuity, and `dcm_sync == adm_sync`. Count violations (FR-009) without stopping capture.
- Unwrap the 32-bit timestamp, and record clock-correlation samples (system architecture §6).
- Keep the operator sequence of section 3 as the configuration recipe, but make it state-machine driven, with spec-conformant status handling and recovery.
- Rotate files at frame boundaries, and add run/segment metadata and checksums (FR-004).
