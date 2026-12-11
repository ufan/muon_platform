# Golden-data plan: DAQ (task 2 → task 3)

Status: approved & curated (2026-12-11; DAQ-6 approved, `fx3-gen1-raw@v1` imported into `testdata` and pinned in `daq/tests/golden.yml`). Iteration step 2 (engineering process §1), ADR-011.

## 1. What exists

The `testdata` placeholder datasets (uncurated copies of the legacy working tree) contain raw FX3
captures written by `usb_app2`. A raw capture starts with `ffab53xx`. Next to them are the legacy
chain's outputs: `*_ustcformat.dat` from the fx3 converter, per-link files starting `ac0f…`, ROOT and JSON.

| Dataset | Raw captures | Notes |
|---|---|---|
| `nankeda@v1` | 11 | 4 ADMs, cosmic, 10-min files |
| `150only@v1` | 51 | **deprecated — excluded from testing** |
| `150fullsys@v1` | 971 | 3–4 ADMs, HV and gain scans (`detector1/gain0x17/…`) |
| `shentie@v1` | 855 | 3 ADMs; baseline and cosmic; assembly tests (`assembly/…`); some files start with status frames |

**Not available in the original placeholder datasets** (this is not a claim about later rewrite bench captures):
- recordings of the **command/status exchange**, since `usb_app2` keeps only a GUI log;
- run metadata (configuration sent, thresholds, operator actions);
- any capture of fault behaviour (missing status, recovery, Stop during load).

## 2. Can legacy produce reference outputs?

- **usb_app2:** only with the hardware (PyQt GUI, Windows-oriented). It can't be run headless, so it can't produce DAQ-level outputs for comparison in CI. It is useful once on `jw-muon-150test` to record a reference session (below).
- **fx3 converter:** runs offline; it builds with C++20 + Boost, but I haven't run it. Its outputs (`*_ustcformat.dat`) already sit next to many raw files. They're a reference for **decoding** (preprocess iteration), not for DAQ.
- **Structural expectations** come from an independent scanner written to the spec (scratch script used for `as-is.md` §4). Each number is hand-checkable against the spec. Task 3 recorded its C++ test-helper implementation on 2026-12-04; the extracted fixtures and pins now live in `daq/tests/`.

## 3. Curated DAQ fixtures (`fx3-gen1-raw@v1`)

Imported on 2026-12-11 via `muon testdata import fx3-gen1-raw` (`5 files, 87.2M`, fingerprint `sha256:6b8e79e8772ad4e02a26380db09d20174d1e22375083311540774ad150865155`, locked read-only) and consolidated as the sole pin in `daq/tests/golden.yml`:

| Fixture | Curated file (`fx3-gen1-raw@v1`) | Source placeholder path | Size | Covers |
|---|---|---|---|---|
| F1 baseline, start of run | `f1_baseline_shentie.dat` | `shentie@v1 assembly/cabin_assembly/baseline/nohv/run-0.dat` | 64 MB | `ffab530f`; `frame_index` from 0; 3 leading status frames; full 128-channel chips |
| F2 cosmic, small | `f2_cosmic_shentie_3adm.dat` | `shentie@v1 device_3/20260311_1835/run-0.dat` | 0.74 MB | 3 ADMs (`shentie-device-3`); 3 leading status frames (`fa0504fe`, `fa8104fe`, `fa0707fe`); 3 timestamp wraps |
| F3 cosmic, 4 ADMs | `f3_cosmic_150fullsys_4adm.dat` | `150fullsys@v1 detector1/gain0x17/845v860v_3sigma_neg10sigma/run-110.dat` | 2.8 MB | 4 ADMs |
| F4 cosmic, full 10-min file | `f4_cosmic_nankeda_4adm.dat` | `nankeda@v1 run-1.dat` | 24 MB | 123,864 frames; 18 timestamp wraps |

Small cuts of F1 and F2 (including the status frames: bytes `[0:640740]` of F1 with 198 baseline frames and 3 leading status frames `fa0602fe`, `fa0604fe`, `fa0707fe`, and bytes `[0:129880]` of F2 with 330 cosmic frames, 3 leading status frames `fa0504fe`, `fa8104fe`, `fa0707fe`, and 1 timestamp wrap) are committed in `daq/tests/fixtures/` as tier T0 (ADR-011), originally in core and now in the extracted daq repository. They record their source `id@version` and SHA-256 digests in `daq/tests/fixtures/README.md`, so unit tests (`daq.fx3_stream_demux_t0`, `daq.raw_segment_roundtrip`) run without the data root.

## 4. Expected values and tolerances

All values are exact (tolerance 0).

| Fixture | Frames | ADMs | Chips/frame | Triggers per ADM | Status frames | `frame_index` | Timestamp wraps | CRC-32/MPEG-2 |
|---|---|---|---|---|---|---|---|---|
| F1 | 19,764 | 0,1,2 | 6 | 6,588 each | 3 (leading) | 0…, no gaps | 1 | all valid |
| F2 | 1,905 | 0,1,2 | 6 | 635 each | 3 (leading) | 0…, no gaps | 3 | all valid |
| F3 | 2,560 | 0–3 | 6 | 640 each | 0 | 23292…, no gaps | 18 | all valid |
| F4 | 123,864 | 0–3 | 6 | 30,966 each | 0 | 57640…, no gaps | 18 | all valid |

Full-frame verification (`daq.fx3_golden_replay`, C++17 `Fx3StreamDemuxer` + `ScanFx3RawStream`): all **148,093** USB frames across F1–F4 passed `CRC-32/MPEG-2`, modulo-65536 `frame_index` continuity (`F4` wraps twice to end at `50431`), `dcm_sync == adm_sync`, `word_count = hits + 4`, and strict 1-based hit channel IDs (`0x01..0x80`) with zero errors. Fault-injection tests (`daq.fx3_stream_demux_t0`) verify single-error detection for flipped bits, dropped frames, truncated tails, and sync mismatches across `1 B`, `13 B`, `512 B`, and `4096 B` chunk splits.

- **Capture/replay (FR-004/005):** the rewrite's persisted data stream must be **byte-identical** to the input data frames. Status frames go to a separate status log and are excluded from the data stream (as-is D8).
- **Validation counters (FR-009):** zero CRC, continuity and sync errors on these fixtures. Corrupted copies (a flipped bit, a dropped frame, a truncated tail) must raise exactly one error of the right kind.

## 5. Hardware reference session (pending owner scheduling)

This is the planned **legacy** reference session, not the December 4 rewrite bench result.
The catalog contains neither `fx3-gen1-session@v1` nor `fx3-gen1-raw@v1` at reconciliation.
No complete session artifact set is linked here, so task 10 remains open. Reconfirm hardware
availability and the matching firmware variant before scheduling `jw-muon-150test` or another
owner-selected host. Import into the support dataset repository requires explicit approval.

Record one complete `usb_app2` session (`daemon-dev`) with Linux `usbmon` (pcap, e.g. `tshark -i usbmon<bus>`):
1. Check → Reg02 → Reg03 → thresholds → Th_value → mode baseline → trigger layers → Start → about 2 min → Stop;
2. then the same in cosmic mode;
3. plus one deliberate fault (unplug or reset during acquisition).

This gives the command/status golden sequence, real status timings, and one fault trace. Store it as `fx3-gen1-session@v1`, together with the GUI log and the Excel thresholds used.

## 6. Evidence limits and current navigation (2026-12-11)

The numeric expectations, tolerances, source datasets, and byte cuts above are unchanged. On
2026-12-11, `fx3-gen1-raw@v1` was curated and imported into `testdata/catalog.yml`, pinned in
`daq/tests/golden.yml` (`muon testdata check-pins daq/tests/golden.yml` OK; `muon testdata verify
fx3-gen1-raw@v1` OK), and verified end-to-end by `daq_fx3_golden_replay` (`t0=2, full=4/4,
full_frames=148093`, tolerance 0). Provenance hashes for Tier-T0 cuts live in
`daq/tests/fixtures/README.md`.

Task 10's legacy `usb_app2` reference session (`fx3-gen1-session@v1`, §5) remains open pending
hardware scheduling.
