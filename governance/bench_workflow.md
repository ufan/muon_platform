# Modular Bench Slice Deployment, Per-Slice HMI Toolsets & First-Aid Diagnostics (`muon bench`)

Status: current (`how-to` & agent governance contract).

Bench bring-up and subsystem tuning pursue fundamentally different goals from 7×24 unattended station operation (`platform/templates/systemd/muon.target`) and formal OEM/release artifact packaging (`muon dist`, which produces pure offline archives with zero SSH/rsync assumptions). Deploying all 6 daemons to tune a single DAQ board or reconstruction parameter introduces slow-control/interlock noise and obscures root causes.

`muon bench` is strictly a **developer / lab-bench inner-loop SSH helper** (streaming slice tarballs via standard POSIX `tar | ssh` with zero `rsync` requirement on target hosts, and keeping `<dest>/lib/` pure `libmuon_*.so*` so preinstalled host OS libraries in `/usr/lib` are never shadowed). For formal multi-level hardware qualification, mandatory S-Curve threshold calibration, and post-deployment 8-figure Device QC certification, follow [`qualification_and_qc_standard.md`](qualification_and_qc_standard.md).

**Mandatory Rule (Humans & AI Agents):**
1. **Minimal-Slice First**: Always deploy the **smallest slice profile** matching the task via `muon bench deploy --profile <daq|daq-pipe|slowctrl|full>` — never deploy `full` for DAQ-only bring-up, pipeline tuning, or single-board Modbus/PSB testing, and never copy ad-hoc binaries into random `/tmp` directories.
2. **Fixed Target Directory Contract**: Every bench deployment lands in one predictable layout (`~/muon-bench/` by default, or `--dest <dir>`) with a machine-readable `DEPLOYMENT.json`, `env.sh`, and self-contained `./benchctl` (`status | diagnose | start | stop | restart | logs | env`).
3. **Mandatory Bench Handoff Card**: Every AI session that deploys to a bench host or board MUST end its report with the 5-item **Bench Handoff Card** (Host & Directory, Active Slice & Git SHAs, Manual Control Commands, First-Aid Diagnose & Log Commands, Stop Command).

---

## 1. Fixed On-Target Layout (`~/muon-bench/`)

```text
~/muon-bench/
  DEPLOYMENT.json   # Active slice profile, deployed UTC, per-repo Git SHAs, ports, sockets, PIDs
  env.sh            # `source ~/muon-bench/env.sh` exports PATH, LD_LIBRARY_PATH, PYTHONPATH, MUON_IPC_DIR, MUON_GATEWAY_URL
  benchctl          # Standalone on-target lifecycle & 3-layer diagnostic CLI (works directly over SSH)
  bin/ lib/ share/  # Relocatable binaries, shared libraries ($ORIGIN/../lib), and default topologies/schemas/web
  config/           # Only the config files active in the chosen slice
  run/              # Isolated PID files and UDS IPC sockets (`muon-*.{control,state,data}.ipc`)
  logs/             # Predictably named daemon logs (`daqd.log`, `piped.log`, `domaind-*.log`, `gatewayd.log`)
  data/             # Sealed `.mcap` captures, baseline outputs, and stage recordings
```

---

## 2. The 4 Slice Profiles & Complete Per-Slice HMI Toolsets

Each slice reuses our ZeroMQ `ControlBus` / `StateBus` / `DataBus` (`SlabPool`) Backbone (`ADR-033`) and optional `muon-gatewayd` (`--bench-direct-domain-rpc` enabled only on non-`full` bench slices; `full` keeps `ADR-025` `403` domain quarantine).

| Slice (`--profile`) | Daemons Started | When to Use | Complete HMI Toolset (CMD / REPL / Hot-Reload / TUI / Script / Web) |
|---|---|---|---|
| **`daq`** *(optional `--with-gateway`)* | `muon-daqd` (`--no-require-lease`) `[+ muon-gatewayd]` | FX3 USB3 / new board plugin bring-up, ADM RJ45 copper link checks, register/trailer inspection, S-Curve threshold & trigger noise tuning (zero slow-control, zero QC). | **CMD & REPL**: `muonctl daq status`, `muonctl daq board-params`, `prepare`, `configure`, `set-thresholds`, `baseline`, `start-run`, `stop-run`, `reset-counters`, `muonctl shell --focus daq`<br>**Hot-Reload**: `muonctl daq watch config/daq_tune.toml` (or `thresholds.csv` — applies on save)<br>**TUI & Raw Stream**: `muonctl daq tui` (live link/register/DataBus dashboard), `muonctl daq tap-raw --count 5` (live `DataSubscriber` frame/occupancy/ADC probe)<br>**S-Curve & Script/Web**: `platform/tools/qual/scurve_threshold_scan.py`, `x86_64` Python `muon_sdk.GatewayClient().daq` + `/workbench/` (`StageTapPane` `daq_raw_diag` & `DeveloperConsolePane`) |
| **`daq-pipe`** *(live or `--replay <file.mcap>`)* | `muon-daqd` (or `muon-daq-replayd`) + `muon-piped` + `muon-gatewayd` | Online/replay preprocess, clustering, tracking, alignment & observables tuning without HV/Gas/Modbus dependencies. | **WebUI (Reused)**: `/workbench/` (`PipelineDagPane` visual DAG & live reload, `StageTapPane`, `ReplayAbDiffPane`) and `/lab/`<br>**Power CMD, REPL & Hot-Reload**: `muonctl pipe status`, `topology --raw`, `validate`, `reload`, **`muonctl pipe watch config/pipeline.toml`**, **`muonctl pipe set <stage.key=val>`**, `tap <stage>`, `record <stage>`, `muonctl shell --focus pipe` + offline/grid **`muon-pipe sweep --input <dat\|mcap> --set <stage.k=v1,v2>`**<br>**Script**: `x86_64` Python `muon_sdk.GatewayClient().pipeline` (`set_params()`, `tap_samples()`) |
| **`slowctrl`** (`--domain <hv\|lv\|gas\|...>`) | `muon-domaind` `[+ muon-mbusd] [+ muon-gatewayd]` | Single-board RS-485 / Modbus / `Psb::Sdk` / custom `IDomainBackend` `.so` bring-up without DAQ or MuonCore. | **CMD & REPL**: `muonctl <domain> status\|set`, `muonctl hw modbus`, `DomainCustomActionSpec` calls, `muonctl shell --focus <domain>`<br>**TUI**: `muonctl tui`<br>**Script/Web**: `x86_64` Python `muon_sdk.GatewayClient().domain("<id>")` + `/workbench/` (`DeveloperBackendCapsTab`) |
| **`full`** | `muon-daqd` + `muon-piped` + `muon-telemd` + `muon-stationd` + `muon-gatewayd` | Full-system safety interlock, authority lease, conditions probation & 7×24 soak acceptance. | `/operator/`, `/monitor/`, `/workbench/`, `/lab/` + `muonctl` (`shell` / `tui`) + `x86_64` `muon_sdk.GatewayClient().station` under strict `ADR-025` perimeter. |

---

## 3. Standard Commands & 3-Layer First-Aid Diagnosis

### From the Developer Workstation (`muon bench`)
```bash
# Deploy minimal DAQ tuning slice locally or to a bench host/board (honors .muon/bench/leases.yml)
muon bench deploy --profile daq --with-gateway [localhost | jw-muon-150test | ok3568-device-1]

# Deploy DAQ + Online Pipeline tuning slice (live FX3 or deterministic .mcap replay)
muon bench deploy --profile daq-pipe [--replay testdata/golden/.../capture.mcap] [host]

# Deploy single slow-control domain slice
muon bench deploy --profile slowctrl --domain hv --with-gateway [host]

# Seed machine-specific station configs, detector model & threshold convention (e.g. hybrid coexistence alongside Node-RED :1880)
muon bench deploy --profile full --port 18080 \
  --config-bundle instrument/config/shentie_device_4 \
  --detector shentie --threshold-convention field_relative [host]

# Check live status, run 3-layer first-aid diagnostics, tail logs, or stop cleanly
muon bench status [host]
muon bench diagnose [host]
muon bench logs [host] [--daemon daqd]
muon bench stop [host]
```

### Directly on the Target Host over SSH (`~/muon-bench/benchctl`)
```bash
cd ~/muon-bench && source ./env.sh
./benchctl status          # Process PIDs, active slice, endpoints, and Git SHAs
./benchctl diagnose        # 3-layer check: (1) USB3 speed/permissions/serial/disk, (2) PIDs/sockets/HTTP, (3) FSM/counters/recent log errors
./benchctl logs [daqd]     # Recent daemon logs
./benchctl restart         # Clean restart of the active slice
./benchctl stop            # Graceful SIGTERM teardown
```

---

## 4. Mandatory Bench Handoff Card Template (Required After Any Agent Deployment)

Whenever an agent deploys a bench slice, it MUST include this exact 5-row handoff block in its user reply:

1. **部署位置 (Host & Path)**: `<host>:<dest>` (e.g. `ok3568-device-1:~/muon-bench`, `DEPLOYMENT.json`)
2. **激活切片 (Active Slice)**: `--profile <daq|daq-pipe|slowctrl|full>` (Gateway: `http://<ip>:<port>` if enabled)
3. **手动操控 (Manual Control)**: `source ~/muon-bench/env.sh` + 2–3 slice-specific commands (`muonctl daq tui` / `muonctl pipe set ...`)
4. **一键排障 (Diagnose & Logs)**: `~/muon-bench/benchctl diagnose` · `~/muon-bench/benchctl logs`
5. **停机清理 (Stop)**: `~/muon-bench/benchctl stop` (or `muon bench stop <host>`)
