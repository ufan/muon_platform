# 2026-12-29: Three-Bench + Offline `muon-pipe` Full-Stack System Qualification Report

- **Mode**: `Mode D + Mode C + Mode X` (Three-Bench Hardware FMEA + Science Pipeline Stage-by-Stage Physics & Parity Qualification + Multi-Slice HMI Audit)
- **Baseline Trunk SHAs Tested**: `platform:d5003c1`, `contracts:c830386`, `backbone:96dc4ba`, `core:28c5288`, `daq:fca1493`, `gateway:fc3da19`, `instrument:f780ce7`, `ui:852d70c`
- **Hardware Benches Qualified**:
  1. **`jw-muon-150test` (`192.168.101.245`, `x86_64`)**: 3-layer 150 mm Micromegas (`150only`, no 4th DUT layer), `lab_absolute` ADM firmware (`0x000000` mask), physical RS-485 `HV1` (`0.0 V` off) & TCP Modbus `LV1` (10 rails, `93.3 W`).
  2. **`shentie-device-4` (`192.168.101.248`, `x86_64`)**: 3-chamber 409.6 mm planar Micromegas (`shentie`), `field_relative` ADM firmware (`0x4000` mask), horizontally flat open-sky cosmic acquisition, coexisting live with `node-red` slow-control (`:1880`, `/dev/ttyS0,1,3`, `192.168.0.7:1330,1331`).
  3. **`ok3568-device-1` (`192.168.101.2`, `aarch64` RK3568 Cortex-A55 Buildroot SBC)**: Zero-Python embedded bundle, cross-architecture `ARM64` vs `x86_64` science parity, `11x`-rate endurance soak, and mid-run `SIGKILL` recovery.

---

## 1. Executive Scorecard (`T01`–`T32`)

All **32 test groups** across 3 physical benches and all **16 `muon-pipe` offline subcommands** completed on real hardware without any synthetic/mock physics data:

| Domain / Bench | Test IDs | Scope Qualified | Verdict |
|---|---|---|---|
| **Preflight & Station Validation** | `T01`–`T02` | `muon station validate --strict` across all 4 station bundles (`default`, `jw_muon_150test`, `shentie_device_3`, `shentie_device_4`) + malformed negative bundles; UART wake & MAC identity verification on `ok3568-device-1` (`3a:af:62:02:4d:c0`) | **PASS** *(exposed `TD-QUAL-04`)* |
| **Bench A: `jw-muon-150test` Multi-Slice & Destructive FMEA** | `T03`–`T13` | `--profile daq` legal/illegal `DaqCore` FSM transitions (`409 INVALID_STATE_TRANSITION`), 2,304-ch `0x0F` Guo LM pedestal & `lab_absolute` S-Curve (`2.2σ..4.0σ`), standalone `muon-domaind` (`hv`, `lv`, `--read-only` `409`), distributed `muon-stationd --role coordinator`, `SafetyPreempt` (`0.570 ms` p50), `Conditions v3` `2,475.8 Hz` noise-storm auto-rollback (`PROBATION -> REVERTED`), required `hv` dropout -> `SAFETY_STATE_INTERLOCKED` (`10.12 s`), `SIGKILL` `muon-piped`/`muon-daqd` + corrupt reload rejection, `node-red` restored | **PASS** *(exposed `TD-QUAL-01..03, 07, 08, 11`)* |
| **Bench B: `shentie-device-4` Live Migration & Coexistence** | `T14`–`T18` | Non-disruptive stop of legacy `/data/run/1/daq_run1` (`node-red` `PID 1603/1620` 100% untouched), `2,304/2,304` (`100.0%`) mask parity vs Sep 17 legacy `4sigma.xlsx` & `<0.08σ` pedestal agreement vs Dec 24 baseline, progressive `daq -> daq-pipe -> full` cutover, retained live cosmic run (`~4.63 Hz` 3D tracks, `85.3%` track/trigger efficiency on `:18080`) | **PASS (RETAINED LIVE)** |
| **Offline `muon-pipe` 16-Subcommand & 13-Stage Suite** | `T19`–`T25` | `list-stages` (20 built-in + 7 plugin stages), `convert` (`1.98x` Zstd MCAP), `inspect`, `mcap pack-standalone`, `calibrate`, `build-thresholds`, `publish-pose`, `inspect-calib`, 8-verb `conditions` v3 lifecycle & 5-gate `promote`, 13-stage `--tap` & Split-DAG `--until`/`--from` (`0.000e+00` bit parity + provenance guard), `align` (`3.62x` RMS residual reduction), `tune` (`T1..T5` -> `SCIENCE_READY` `13/13`), 16-pt 2D `sweep`, `qc`, `recalibrate`, `export` (`arrow/csv/json/svg`), Online vs Offline `1,416/1,416` parity | **PASS** *(exposed `TD-QUAL-05, 06, 09, 12`)* |
| **Bench C: `ok3568-device-1` ARM64 Parity & Endurance** | `T26`–`T30` | 14/14 `aarch64` binary SHA-256 parity (`0` Python files per `ADR-032`), `1,416/1,416` `ARM64` vs `x86_64` track parity (`max |Δkx| = 3.89e-15`, `193.68x` real-time CPU headroom), `180 s` `11x`-rate (`183.4 Hz`, `33,021` frames) 4-daemon soak + mid-run `SIGKILL` `muon-piped` recovery (`256/256` free slabs, `0` `/dev/shm` leaks, `3.98 MiB` WAL, `38.9–41.9 °C`), remote LAN `GatewayClient` + `/monitor/` `403` zero-RPC enforcement, native PTY `muonctl shell` & `tui` | **PASS** *(exposed `TD-QUAL-03, 10`)* |
| **Visual Atlas & Institutional Remediation** | `T31`–`T32` | 8 multi-panel Stage 0..5 & system-telemetry diagnostic figures; immediate code fixes & regression tests for `TD-QUAL-01..08`; follow-up backlog `TD-QUAL-09..12` | **PASS** |

---

## 2. Quantitative Science, Calibration & System Benchmarks

### 2.1 Multi-Stage Detector & Reconstruction Physics (`Stage 0 -> Stage 5`)
1. **Stage 0 — Raw Optical Links, Pedestals & Firmware Threshold Conventions**:
   - `jw-muon-150test` (`150only`, `lab_absolute`, `HV=0 V`): Links `0, 1, 2` online (`2,304` ch: `2,299` good, `5` noisy = `0.52%`, median $\sigma = 246.65\text{ ADC}$); unpopulated 4th DUT link `3` absent cleanly; auxiliary link `7` (`768` ch) auto-classified `unconnected` and masked at `0x000000`. Electronic noise S-Curve transitions sharply from `4,558 Hz` (`2.2σ`) -> `368.7 Hz` (`2.6σ`) -> `21.1 Hz` (`2.75σ`) -> `0.0 Hz` (`>= 3.0σ`, `0` CRC errors across all points).
   - `shentie-device-4` (`shentie`, `field_relative`, `HV=nominal`): `10,350` baseline frames (`3,450` frames/ADM) yielded `1,504` active strips (median $\sigma = 611.19\text{ ADC}$) and `800` masked channels (`768` unconnected + `32` edge/noisy at `0x4000 = 16384`), achieving **`2,304 / 2,304` (`100.0%`) exact mask parity** against the Sep 17 legacy `4sigma.xlsx` table and $\Delta\mu = +1.85\text{ ADC}$ (`< 0.08σ`) agreement with the Dec 24 baseline.
   - **Legacy vs v3 Trigger Rate Reconciliation**: Legacy `daq_run1` triggered at `20.25 Hz` because its config used `fired_strips = 1` (single-strip noise coincidence), whereas v3 uses `fired_strips = 2` (3-fold chamber coincidence requiring $\ge 2$ strips), suppressing uncorrelated single-strip noise triggers by `3.7x` (`5.43 Hz` raw triggers -> **`4.63 Hz` clean 3D tracks = `85.3%` track-per-trigger purity**).
2. **Stages 1–3 — Preprocess, CommonMode, Clustering & Flip-Aware SpacePoints**:
   - `CommonModeFilter` tracked coherent 128-ch chip shifts (`cm_shift_rms = 5,271 ADC`) while gating `351` high-multiplicity shower/spark bursts (`burst_vetoed_events = 21`).
   - `StripClusterFinder` + `ClusterCentroidFitter` (`34,237` clusters across `5,685` FX3 frames) exhibited clean Landau/Vavilov MIP `dE/dx` tails (`median ~1,950 ADC`, multi-strip mean `2.3–2.8` strips/cluster) and continuous SNR-dependent $\sigma_{\text{pos}} \in [0.28, 0.92]\text{ mm}$.
   - `PlanarSpacePointBuilder` (`66,604` candidate 2D intersections) confirmed `shentie` Chamber 0 & Chamber 2 X-axis flip (`flip = -1` vs Chamber 1 `flip = +1`) produces uniform aligned $(x, y) \in [-204.8, +204.8]\text{ mm}$ illuminations with zero mirror inversion.
3. **Stages 4–5 — Internal Alignment, 5-Stage Chamber Tuning, `Muon::Qc` & 4-Way Parity**:
   - **`muon-pipe align`**: Converged in `11` Gauss-Newton iterations (`Shadow-Canary QUALIFIED_PASS` without `--force`), solving a real physical displacement on Chamber 1 of **`dx = +0.8576 ± 0.0260 mm`**, `dy = -0.0124 ± 0.0262 mm`, `dphi = +1.693 ± 0.381 mrad`, reducing internal RMS track residual **`3.62x` from `1.1399 mm -> 0.3146 mm`** (unbiased Chamber-1 residual mean `-0.8188 mm -> -0.0244 mm`).
   - **`muon-pipe tune`**: 5-stage `ChamberResponseTuner` (`T1..T5`) achieved `QUALIFIED_PASS` (`Tag-and-Probe` plane efficiencies `96.16% / 92.97% / 96.49%`, `log_w0 = 3.57..3.75`, `pos_sigma_scale = 0.736..0.770`), upgrading `Muon::Qc` (`open_sky_bench`) from `DEGRADED_USABLE` (`12/13`, `pull_mad_sigma = 0.755 WARN`) to **`SCIENCE_READY` (`13/13 PASS`, `pull_mad_sigma = 1.223`, `angular_tvd_vs_cos2 = 0.0711`)**.
   - **4-Way Cross-Execution & Cross-Architecture Parity**: Across `1,416` cosmic tracks (`cosmic_shentie4.mcap`), Online `muon-piped` (`x86_64`), Offline `muon-pipe` (`x86_64`), Split-DAG `.edm` (`--until` / `--from`), and Embedded `ARM64` (`ok3568-device-1`) matched **`1,416 / 1,416` (`100.000%`)** with `0.000e+00` (`x86_64`) and `max |Δkx| = 3.89e-15` (`ARM64` vs `x86_64`, IEEE-754 FMA epsilon).

### 2.2 Control-Plane, Safety Interlock & ARM64 Endurance Benchmarks
- **Lease-Exempt `SafetyPreempt` Latency**: `p50 = 0.570 ms`, `p99 = 0.710 ms`, `max = 1.662 ms` (`20/20` accepted while `AUTHORITY_KIND_OPERATOR` held by a competing principal).
- **`Conditions v3` Live Noise-Storm Watchdog**: Injecting `k_sigma = 2.2` triggered `2,475.8 Hz` noise storm (`> 800 Hz` ceiling); `StationCoreHost` automatically aborted probation, restored LKG `3.5σ` (`0.0 Hz`), and published `PROBATION_DECISION_AUTO_REVERT_LKG`.
- **Required Slow-Control Heartbeat Interlock**: Terminating required `muon-domaind --domain hv` tripped `SAFETY_STATE_INTERLOCKED` in `10.12 s` (configured `10 s` staleness budget) and rejected `safety-ack` (`409 INTERLOCK_STILL_ACTIVE`) until `hv` rejoined and cleared.
- **RK3568 ARM64 Performance & Endurance**: Full 13-stage pipeline executed `340.09 s` of cosmic data in **`4.50 s` wall (`1.756 s` summed stage CPU = `193.68x` real-time headroom)**. During a `180 s` `11x`-rate (`183.4 Hz`, `33,021` frames) 4-daemon soak with a mid-run 5 s `SIGKILL` of `muon-piped`, `SlabPool` returned to `256/256` free (`0` `/dev/shm` leaks), daemon RSS stayed flat within `±0.6 MiB`, SQLite WAL stayed bounded at `3.98 MiB`, and SoC temperature stayed at `38.9–41.9 °C`.

---

## 3. Remediated Findings Landed Immediately (`TD-QUAL-01` .. `TD-QUAL-08`)

Every `P1` deployment, packaging, validator, pipeline concurrency, and CLI input-validation defect exposed during qualification was root-caused, fixed on `fix/bench-qualification-remediation`, and mechanized with automated unit/integration regression tests:

1. **`TD-QUAL-01` (`P1`, `platform` — `--profile full` `MUON_TELEM_CONTROL` UDS socket collision)**:
   - *Root Cause*: `benchctl` `runtime_env()` exports `MUON_TELEM_CONTROL=ipc://<run_dir>/muon-telem.control.ipc` for CLI discovery; external `muon-telemd` bound that socket first, and `muon-stationd` inherited `MUON_TELEM_CONTROL` via CLI11 `envname`, attempting a duplicate bind and aborting (`rc=1`).
   - *Fix & Mechanization*: Pass `"--telem-control", "none"` explicitly to `stationd` in `build_slice_daemon_specs("full")` ([`bench.py`](../../tools/muon/src/muon_cli/bench.py)); locked by `test_slice_repo_minimization_and_gateway_quarantine` in [`test_bench_and_dist.py`](../../tools/muon/tests/test_bench_and_dist.py).
2. **`TD-QUAL-02` (`P1`, `platform` — Clean Ubuntu 24.04 bench/OEM hosts missing `libzmq.so.5` & `libmodbus.so.5`)**:
   - *Root Cause*: `stage_native_sdk_prefix` staged Muon `.so` targets (`$ORIGIN/../lib` RPATH) without bundling non-base third-party shared libraries (`libzmq5`, `libmodbus5`, `libpgm`, `libnorm`, `libsodium`), causing `rc=127` on clean Ubuntu 24.04 installations (`jw-muon-150test`, `shentie-device-4`).
   - *Fix & Mechanization*: Added `bundle_nonbase_runtime_libs()` in [`dist.py`](../../tools/muon/src/muon_cli/dist.py) (invoked automatically by `stage_native_sdk_prefix`) while keeping glibc/base OS libraries unbundled; locked by `test_bench_config_options_and_bundle_nonbase_runtime_libs`.
3. **`TD-QUAL-03` (`P1`, `platform` — `bench deploy` data-wipe hazard on slice upgrade, Buildroot `rsync` absence, `custom:<host>` lease check, `/dev/ttyS*` UART probing & machine config pass-through)**:
   - *Root Cause*: Remote `rsync -a --delete` lacked `--exclude=data --exclude=logs --exclude=run` (wiping captured `.mcap` data during `daq -> daq-pipe -> full` upgrades) and failed on Buildroot (`ok3568-device-1`) where `rsync` is absent; `probe_usb_and_serial()` missed active onboard `/dev/ttyS0..3` UARTs (`HV1`); `bench deploy` skipped `custom:<host>` lease checks and lacked `--config-bundle` / `--detector` / `--threshold-convention` / `--insecure-dev`.
   - *Fix & Mechanization*: Added `sync_bench_bundle_to_remote()` (`rsync --exclude={data,logs,run}` + streaming `tar|ssh` fallback), `/sys/class/tty/ttyS*/device/driver` hardware UART detection, `custom:<host>` lease enforcement, and `--config-bundle` / `--detector` / `--threshold-convention` / `--insecure-dev` flags in [`bench.py`](../../tools/muon/src/muon_cli/bench.py) and [`cli.py`](../../tools/muon/src/muon_cli/cli.py).
4. **`TD-QUAL-04` (`P1`, `platform` + `instrument` — `station_validate.py` canonical `ADR-033` UDS socket naming check & `shentie_device_4/gateway.toml` port `1880` Node-RED collision)**:
   - *Root Cause*: `muon station validate --strict` did not check `ipc://` socket basenames against `ADR-033` (`muon-<service>.{control,state,data}.ipc`), and `instrument/config/shentie_device_4/gateway.toml` used `bind_port = 1880`, colliding with live `node-red` (`:1880`).
   - *Fix & Mechanization*: Added `IPC_NONCANONICAL_UDS_NAME` validation across `gateway.toml` and `station_topology.toml` in [`station_validate.py`](../../tools/muon/src/muon_cli/station_validate.py) (+ regression test in [`test_station_validate.py`](../../tools/muon/tests/test_station_validate.py)) and updated `bind_port = 18080` in `instrument/config/shentie_device_4/gateway.toml`.
5. **`TD-QUAL-05` (`P1`, `core` — `muon-pipe build-thresholds` silent fallback on invalid `--policy` and `--k-sigma <= 0`)**:
   - *Root Cause*: `RunCalibBuildThresholds` checked `opt.policy_preset == "lab_3sigma"` with an unchecked `else` fallback to `field_tbm_4sigma` and ignored `opt.k_sigma_override <= 0.0`, exiting `rc=0` with `k_sigma=4.0` on `--k-sigma -4.0` or `--policy invalid_policy_xyz`.
   - *Fix & Mechanization*: Added strict `--policy` membership (`field_tbm_4sigma | lab_3sigma`) and explicit finite positive `--k-sigma > 0` validation returning `kCalibExitUsage` (`rc=2`) in `core/cli/src/calib_commands.cc` and `core/cli/src/muon_pipe_main.cc`; locked by `BENCH-QUAL-05` CTest in `core/tests/mcap_standalone_and_provenance_test.cc`.
6. **`TD-QUAL-06` (`P1`, `core` — Single-worker `muon-pipe run -j 1` with 13 active `--tap`s dropping `window_triggers_ = 256` events at EOF)**:
   - *Root Cause*: External `TapDispatcher` consumer threads hold `ReadoutDepot` `FrameLease`s across multiple tapped stages; when `max_inflight` leases were held concurrently under `tbb::task_arena(1)` (`-j 1`), `sr->limiter` paused `sr->input`, leaving 0 active tasks inside `tbb::flow::graph`. `graph.wait_for_all()` in Phase 1 returned prematurely before `McapFileSource` hit `eof` (`active_non_loop_sources == 1`), running Phase-2 `TriggerEventBuilder::FlushWindowed()` early and stranding the final `256` events (`16` `EventDepot` batches) pumped afterward when tap threads recycled leases.
   - *Fix & Mechanization*: Routed `sr->depot->SetOnRecycle` through `arena.execute(...)`, added an explicit `active_non_loop_sources == 0 || failed` completion barrier around Phase-1 `graph.wait_for_all()`, and cleared `SetOnRecycle(nullptr)` before `limiter_node` teardown in `core/pipeline/src/pipeline_compiler.cc`; locked by `BENCH-QUAL-06` CTest in `core/tests/phase3_science_audit_and_plugins_test.cc`.
7. **`TD-QUAL-07` (`P2`, `daq` — Empty `DaqService.SetThresholds({})` wiping chip thresholds and transitioning `idle -> configured`)**:
   - *Root Cause*: When `thresholds_file`, `mode`, `k_sigma`, and `threshold_config` were all unset, `SetThresholds` fell into `params["clear_chip_thresholds"] = true` instead of rejecting the empty payload.
   - *Fix & Mechanization*: Reject empty `DaqSetThresholdsRequest` (`400 INVALID_PARAMETERS` / `ERROR_CODE_INVALID_ARGUMENT`) in `daq/src/core/daq_daemon.cc`; locked by `BENCH-QUAL-07` in `daq/tests/daq_daemon_e2e_test.cc`.
8. **`TD-QUAL-08` (`P2`, `instrument` — `muonctl --url <gw> pipe {status,topology}` ignoring `--url`)**:
   - *Root Cause*: `sc_pipe_ng` unconditionally dialed local `ipc:///tmp/muon-pipe.control.ipc` even when `--url http://<host>:<port>` was passed without `--endpoint` / `--pipe-control`.
   - *Fix & Mechanization*: Route `muonctl --url <gw> pipe {status,topology}` through `RunGatewayCliArgs` (`rpc pipeline GetStatus|GetTopology`) when `--url` is explicitly provided without a local pipe IPC override (`instrument/apps/muonctl_main.cc`).

---

## 4. Researched Follow-Up Engineering Tasks (`TD-QUAL-09` .. `TD-QUAL-12`)

The following non-blocking UX/edge-case shortcomings were isolated during qualification, analyzed to root cause, and registered in [`tech_debt_ledger.yml`](tech_debt_ledger.yml) with concrete implementation designs for the next domain/platform iteration:

### `TD-QUAL-09` (`P1`, `core`) — Offline `--overlay <cand.db>` & MCAP `query_utc_ns` / `ConditionSet` Resolution Ergonomics
- **Observed Symptom**: Running `muon-pipe align --out-candidate align_cand.db` followed by `muon-pipe run -i cosmic_shentie4.mcap --db station.db --overlay align_cand.db` (or `--conditions-package <dir> --overlay align_cand.db`) silently resolved the unaligned genesis payload unless `--override planar.alignment=...` or `--valid-from-utc-ns 0 --condition-set LATEST_RECONCILED` was supplied. In addition, `align` and `tune` stamped `[meta] detector_model = "<package_dir_basename>"` when `--detector` was omitted.
- **Three Compounding Causes**:
  1. `UniformCondCliFlags::BuildBinding` ignores `overlays` when `conditions_package` is set instead of warning or materializing an ephemeral base store.
  2. `McapFileSource` files without an embedded date in the filename (`cosmic_shentie4.mcap`) start `CompileSingleFilePipeline` with `probe_timestamps = {0}` (`1970-01-01`), whereas `align/tune/calibrate --out-candidate` default `valid_from_ns` to `NowUtcNs()` (`2026`).
  3. `align --out-candidate` inserts candidate windows onto timeline `reconciled` (`LATEST_RECONCILED`), whereas `T1_standard_muon.toml` defaults to `LIVE_ONLINE` (`online` timeline).
- **Researched Solution Design**:
  1. Extract initial `query_utc_ns` from the first MCAP message `log_time` (or `/daq/clock_corr` `utc_epoch_ns`) whenever `log_time >= 946684800000000000` (`2000-01-01Z`) and no explicit `--time-manifest` overrides it.
  2. Reject `--conditions-package` + `--overlay` with an explicit CLI usage error (directing users to `--db` or `--override <type>=<file>`), and emit a loud receipt warning whenever an explicit `--overlay` DB contributes `0` matched windows to the resolved `ConditionsSlice`.
  3. In `InferDetectorModelFromConditions` (`core/calibration/src/calib_v3_helpers.hh`), read `detector_model` from `condition_package.toml` / compiled `PlanarGeometry` before falling back to directory basename.

### `TD-QUAL-10` (`P2`, `instrument` + `daq`) — Online `muon-piped` Non-EOS Partial-Batch Flush & `muon-daq-replayd --loop` Timestamp Rebase
- **Observed Symptom**: On `ok3568-device-1` (`T28`), stopping a `--loop` replay mid-cycle (`StopRun` without `DATA_STREAM_EOS` marker) left `1` partial readout batch (`< batch_frames = 32`) held in `DataBusBatchSource` until the next run or teardown; across `--loop` iterations, raw MCAP timestamps wrap backward unless `--clock live` is passed, triggering `TriggerEventBuilder` `max_open_dwell_ms` early flushes across loop boundaries.
- **Researched Solution Design**:
  1. In `OnlinePipeApp` (`instrument/online_pipe`), observe `DAQ_STATE_RUNNING -> DAQ_STATE_CONFIGURED/STANDBY` transitions on `daq_state` and pulse `DataBusBatchSource::FlushPartialBatchAndEndRun()` after a bounded `200 ms` drain grace window even if no `EOS` frame arrived.
  2. Default `muon-daq-replayd --loop` to live monotonic/UTC timestamp rebasing (`--clock live`, keeping `--clock recorded` as an explicit opt-in for single-pass fidelity tests).

### `TD-QUAL-11` (`P2`, `instrument`) — `muonctl` Distributed Coordinator Domain Listing, `--json` Stderr Purity & Top-Level `--break-glass` Ordering
- **Observed Symptom**: (a) `muonctl domains --json` returned `{"domains": []}` when `muon-stationd` ran in `--role coordinator` over external `muon-domaind` daemons (`muonctl overview` showed them accurately); (b) missing `station_topology.toml` printed `[StationTopology] WARN` to `stderr` even under `--json`; (c) `muonctl --break-glass --break-glass-reason ... daq stop-run` did not forward top-level `--break-glass` into `RunDaqCliArgs` (requiring `muonctl daq --break-glass ...`).
- **Researched Solution Design**:
  1. Populate `ListDomains` / `StationOverview.domains` in `StationCoreHost` (`--role coordinator`) from the subscribed external domain `StateBus` cache (`state/domain/<type>/<id>`).
  2. Pass `quiet = as_json` into `ResolveMuonctlEndpoints` so `--json` keeps `stderr` silent on advisory fallback paths.
  3. Forward top-level `break_glass` and `eff_bg_reason` into `hmi_args` before dispatching `muon::daq::hmi::RunDaqCliArgs(hmi_args)`.

### `TD-QUAL-12` (`P2`, `core`) — `muon-pipe` CLI & Diagnostic Polish (`list-stages` aliases, `-i` short flag, truncated MCAP flag, `tune` `sigma_eff`)
- **Observed Symptom**: (a) `list-stages` prints 3 stage names twice due to alias entries; (b) `run`, `convert`, and `qc` lack `-i` short flag for `--input`/`--run-dir`, and `--tap` rejects `rate_hz=0`; (c) `inspect` and `mcap pack-standalone` recover 0 frames on 512-byte truncated MCAPs (`rc=0`) without an `unindexed_recovery: true` JSON indicator; (d) `tune` emits `sigma_eff = 0` in `planar.chamber_response.cond.toml`.
- **Researched Solution Design**: Annotate aliases in `StageRegistry::ListDescriptors()`, add `-i` short option to `run`/`convert`/`qc` and interpret `rate_hz == 0` as uncapped in `ParseTapCli`, surface `footer_valid` / `unindexed_recovery` in `McapInspectSummary`, and compute binomial `sigma_eff = sqrt(eff * (1 - eff) / N_probes)` in `ChamberResponseTuner`.
