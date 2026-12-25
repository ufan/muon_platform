# Offline Golden & Fleet-Backup Verification Plan (`conditions-iteration-1`)

Status: active (2026-12-22; physical bench tests on `jw-muon-150test` and `ok3568-device-1` explicitly deferred per `COND-12`; `shentie-device-4` strictly off-limits).

All data roots below are **strictly read-only**. Every test, converter, and replay job writes outputs exclusively to `testdata/scratch/lanes/conditions-arch/` or CMake `${CMAKE_CURRENT_BINARY_DIR}/`.

---

## 1. Offline Data Corpus Inventory (Verified Present)

### 1.1 Local Workstation Golden Datasets (`testdata/golden/`, `muon testdata status`)

> **Exclusion rule (`DAQ-6`):** `150only@v1` is deprecated and excluded from automated testing per [`../2026-10-daq-iteration-1/golden-data.md`](../2026-10-daq-iteration-1/golden-data.md). The `3x150` (`0.4 mm × 384`, 6-chip ADM, `lab_absolute` mask `0x000000`) topology is verified using `fx3-gen1-raw@v1` (`F3`) and `150fullsys@v1` under both the 3-chamber `150only` package (`disabled_chambers = [3]`) and the 4-chamber `150fullsys` (`dut_chambers = [3]`) package.

| Dataset / Source | Topology & Electronics | Convention | Verification Role |
|---|---|---|---|
| `fx3-gen1-raw@v1` (`F1`–`F4`, `91.4 MB`) | `F1/F2` Shentie 3-ADM (8 chips/ADM, `0.8×512`); `F3` 150fullsys 4-ADM (6 chips/ADM, `0.4×384` + `1.6×256` DUT); `F4` Nankeda 4-ADM (`1.0×384`, 18 wraps) | Both `field_relative` & `lab_absolute` | Fast mandatory golden regression (`BaselineExtractor`, `ThresholdBuilder`, 18-wrap `obs_ns=0` unwrapping, pre/post-cutover hit/cluster/track/QC parity). |
| `150fullsys@v1` (`32.5 GB`, sampled HV/gain scan slices) | `3x150` reference telescope + `1.6×256` DUT (`detector1/gain0x17/...`) | `lab_absolute` (`0x000000` mask) | Multi-HV Townsend `GasGainNormalizer` & `ChamberResponseTuner` offline verification; `T9_dut_calibration_bench.toml` unbiased DUT residuals & `AlignmentCalibrator` 4-DoF convergence. |
| `nankeda@v1` (`972 MB`) | 4-ADM planar telescope (`run-1.dat` ..) | `field_relative` (`0xFFFFFF` mask) | Multi-file single-pipeline `muon-pipe run` streaming (`COND-013`) & standalone `.mcap` repackaging (`pack-standalone`). |
| `shentie@v1` (`57.2 GB`, assembly & `device_3` cuts) | 3-ADM (`0.8×512`, 150 mm spacing) | `field_relative` (`0xFFFFFF` mask) | Baseline (`nohv`) → threshold → cosmic chain, `T1`/`T11`/`T12` MVA working-point parity, and `.edm`/`Parquet`/`ROOT` provenance round-trips. |
| `legacy/config/{150test,shentie,nankeda}` (`LOCKED`) | Ground-truth legacy CSV/JSON configs | Both | Input corpus for `muon-legacy-convert` bit/numerical parity against `core/configs/conditions/{shentie,nankeda,150only,150fullsys}/`. |

### 1.2 Read-Only Fleet Backup Archive & Historical Databases (`jw-srv-dev`)

Accessed strictly read-only (`study/ref/archive.md`, `study/ref/database.md`; credentials loaded via `source platform/templates/bench/load_bench_env.sh` without ever printing or copying secrets; tests skip gracefully with a clear message if `jw-srv-dev` SSH/DB is unreachable):

| Backup Source (`jw-srv-dev`) | Coverage | Verification Role |
|---|---|---|
| `/data/muon/shentie/device_2/` & `device_3/` (`testbench -> assembly -> arrival -> deploy -> run/1..4`) | Co-located `online/config/`, `baseline/`, `thresh/`, and Beijing-time (`UTC+8`) `YYYYMMDD_HHMM/run-*.dat` across real lifecycle transitions | Multi-epoch `conditions.db` construction via `muon-legacy-convert`, `epoch_dependencies` cascade checks, `--tz-offset-hours +8` ingress anchoring, and minute-rounded `--pre-iov-grace-s 60` (`CLAMPED_FORWARD` provenance stamp). |
| `/data/muon/shentie/device_4/vibration/` & `run/1..4` | Controlled X/Y/Z shaker & long lab environmental runs | `station.context` microphonics/motion discrete regime transitions (`< 1 s` trailing recovery in `ContinuousStreamGate`). |
| MySQL sensor history (`UTC+8`: `hv_*`, `box_tempture`, `box_humidity`, inclinometer, `vibrate_*`) | Multi-day 1 Hz real field telemetry | Real-world `ContinuousStreamGate` compression benchmark (`<= 500 KiB/day` WAL writes, `0` duplicate heartbeat blobs), `step_hold` vs. `bracketed_interp` evaluation, and historical `station.attitude` + delayed `TbmRingInterval` backfill (`COND-010`). |
| MongoDB `shentie.tracks` (`UTC`: `tracks`, `tracks_earth`, `tracks_tbm`) | Field reconstructed track vectors in intrinsic, gravity-leveled, and TBM frames | Cross-check of `StationFrameChainDerivation` (`detector_local -> local_level -> site_metric`) against historical field coordinate transforms. |

---

## 2. Machine-Checkable Quantitative Tolerances (`V0` .. `V6`)

Every stage gate and `S4` audit pass enforces these exact quantitative acceptance criteria:

| Gate | Test / Target | Quantity | Required Tolerance / Threshold |
|---|---|---|---|
| `V0` | `contracts.schemas` + `conditions.schema_validation_test` (`COND-019`) | Valid fixtures & all extracted Markdown doc snippets; invalid mutation corpus | `100%` pass on valid/doc snippets; `100%` deterministic rejection on invalid mutations (`0` silent unknown keys). |
| `V1` | `conditions.lamport_oracle_test` (`COND-004`, `COND-009`, `COND-010`) | 5,000-window randomized history (`> 10^6` 1-ns boundary queries + multi-replica permutations + `Backfill ∘ Revert` + 4 interp barriers) | **`0` mismatches** vs. reference oracle; bit-identical across replica ingestion permutations. |
| `V1` | `conditions.canonical_codec_bijection_test` (`COND-015`) | `.cond.toml` $\leftrightarrow$ `json.zst` & `.cond.ecsv` $\leftrightarrow$ `arrow.zst` round-trip + `[params]`-only RFC 8785 JCS SHA-256 | Exact bit-identical `canonical_sha256`; `[meta]`/`[calibration]` edits produce `0` hash change and `100%` distinct `calibration_json` survival. |
| `V1` | `conditions.frame_chain_derivation_test` (`COND-006`, `COND-015`) | 5-frame $SE(3)$ composition & quaternion unit norm | Rotation/translation error `< 1e-12` (`mm` / `rad`); $| \lVert q \rVert - 1 | < 10^{-12}$. |
| `V2` | `conditions.sqlite_concurrency_fault_test` + `build/asan` + `build/tsan` (`COND-003`, `COND-006..008`, `COND-012`, `COND-016`) | `O_RDONLY` FD check; `wal_checkpoint(TRUNCATE)` busy pages; `chmod 0555` 32-thread `:memory:`/`BackupTo`; `fork+SIGKILL` `integrity_check`; failed-canary `online` pollution; ASan/UBSan/TSan diagnostics | **`0`** writable FDs on read open; **`0`** busy WAL pages; **`0`** `0555` errors; `integrity_check == "ok"`; **`0`** failed-canary `online` rows; **`0`** ASan/UBSan/TSan errors. |
| `V3` | `core.legacy_convert_parity_test` (`COND-015`) | Converted `shentie`, `nankeda`, `150only`, `150fullsys` vs. legacy loaders | **`0`** `(adm,chip,ch,mux_idx)` mapping diffs (incl. 6/8-chip ADMs & dead-link-0); `< 1e-12` geometry/alignment/pedestal/threshold numeric delta. |
| `V3` | Pre- vs. Post-`S2` Cutover Golden Differential Parity (`fx3-gen1-raw@v1`, `150fullsys@v1` slice, `nankeda@v1`, `shentie@v1` slice) | Decoded hit count, cluster centroids, 3D track count & `(x0, y0, kx, ky, chi2)`, `Muon::Qc` summary metrics under `(LIVE_ONLINE, step_hold)` | **`0`** hit/track count diff; `< 1e-9` floating-point delta across all reconstructed quantities. |
| `V3` | `core.fleet_backup_replay_test` (`jw-srv-dev` MySQL + MongoDB `shentie.tracks`) | Multi-day MySQL `ContinuousStreamGate` WAL bytes/day; `StationFrameChainDerivation` vs. MongoDB `_earth`/`_tbm` track directions | WAL write volume **`<= 500 KiB/day`** (`0` duplicate heartbeat blobs); angular frame-transform delta **`< 1e-5 rad`** (matching legacy float32 precision). |
| `V3` | `core.imaging_exposure_parity_test` (`COND-017`) | Open-sky-normalized angular transmission ratio $R(k_x, k_y)$ across injected mid-run 16-strip mask & `-15 V` mesh HV step | $|R(k_x, k_y) - 1.000| \le 1.0 \times 10^{-3}$ (zero dead-strip streak artifact). |
| `V4` | `core.package_consumer` (`COND-002`, `COND-013`, `WS-004`) | `mv prefix_a prefix_b` relocated install + external `libmock_tpc_plugin.so` (`v1 -> v2`) + `:memory:` `.cond.db.zst` hydration | `0` hardcoded-path failures; `0` forbidden `daq`/`backbone`/`protobuf`/`zmq`/`libusb`/`libhv` dynamic links (`ldd` / `readelf -d`). |
| `V5` | Local 4-Daemon Simulated Replay & UI Gates (`daq`, `gateway`, `instrument`, `ui`) | `TriggerThresholdConfig` `IBoardAdapter` encoding (`lab_absolute` & `field_relative`); `gateway` `16 MiB` streaming bundle buffer (`SECURITY=OFF/ON`); `Sync-2` `SafetyPreempt` latency; `/monitor/` RPC count | `0` wire-threshold diffs vs. `ComputeThresholdWireValue`; gateway peak stream buffer `< 256 KiB`; `SafetyPreempt` response `< 25 ms` during `16 MiB` `Sync-2` import; **`0`** RPC imports in `/monitor/` bundle; `0` `tsc`/Vitest/Playwright console or HTTP errors. |
| `V6` | `conditions.resource_sla_benchmark` (`COND-018`) | 100,000-window (5-year) `conditions.db` at `200 Hz` batches + `<= 4 Hz` WAL watch | **`< 0.1%`** single-core CPU (`< 10 ns/batch` hot hit); **`<= 4.0 MiB`** online `VmRSS` delta (`<= 16.0 MiB` offline). |
