# Muon Platform `systemd` Service Packaging (`platform/templates/systemd/`)

Production `systemd` unit templates and installer (`platform/tools/install_systemd_units.sh`) for 7x24 unattended operation on `OK3568-C` (ARM64) and `x86_64` hosts.

## Service DAG (`muon.target`)

The 6 primary daemons use `Type=notify`, `WatchdogSec=15s`, `Restart=on-failure`, `RestartSec=3s`, and `TimeoutStopSec=15s`; `muon-mbusd@.service` uses `Type=simple` with `Restart=on-failure`, `RestartSec=3s`, and `TimeoutStopSec=15s`:

- `muon-mbusd@.service`: Optional per-bus Modbus TCP/RTU multiplexer (`Type=simple`; `muon-mbusd --config @CONFIG_DIR@/device_map.toml --bus %i`).
- `muon-daqd.service`: FX3 USB readout + bounded raw MCAP ring (`--max-retained-segments`, `--max-retained-bytes`).
- `muon-piped.service`: oneTBB reconstruction + `Muon::Qc` + bounded segmented track output (`--tracks-max-segment-bytes`, `--tracks-max-segment-seconds`, `--tracks-max-retained-segments`).
- `muon-stationd.service`: Consolidated station & slow-control coordinator (`--mode ${MUON_STATION_MODE}`, default `gen1`; `--role full` default, or `--role coordinator` for split-process deployments).
- `muon-telemd.service`: Bounded SQLite WAL + JSONL `TelemHistorian` time-series spool (`--sqlite-spool <path> --max-sqlite-rows ... --spool-path <path> --max-spool-bytes ...`).
- `muon-gatewayd.service`: Quarantined HTTP/REST/WS/SSE/OpenMetrics edge gateway (`ADR-019`, `ADR-032`) configured via `@CONFIG_DIR@/gateway.toml` (`CLI flag > gateway.toml > default`).
- `muon.target`: Top-level umbrella target (`WantedBy=multi-user.target` in `--system` mode, `WantedBy=default.target` in `--user` mode).

## Standalone `gateway.toml` & Preflight Validation (`muon station validate`)

`install_systemd_units.sh` renders `@CONFIG_DIR@/gateway.toml` (`[http]`, `[backbone]`, `[logging]`) alongside `muon.env`. Before starting `muon.target`, run the unified cross-file preflight validator on the station config bundle:

```bash
muon station validate /etc/muon --strict
# Or pass --validate directly to install_systemd_units.sh:
sudo platform/tools/install_systemd_units.sh --system --validate
```

`muon station validate` checks IPC socket parity (`muon.env` ↔ `station_topology.toml` ↔ `gateway.toml`), DAQ/campaign/geometry consistency (`firmware_convention`, `trigger_layers`, `fired_strips`, `site_config/`), required slow-control bindings and duplicate `(bus_id, unit_id)` in `device_map.toml`, `pipeline.toml` `dut_layers`, and eMMC retention budgets.

## Directory Layout

| Role | `--system` (root) | `--user` (unprivileged) |
|---|---|---|
| Binaries / share (`@PREFIX@`) | `/usr/local` | `$HOME/.local` |
| Config (`@CONFIG_DIR@`) | `/etc/muon` | `$HOME/.config/muon` |
| Persistent data (`@DATA_DIR@`) | `/var/lib/muon` | `$HOME/.local/share/muon` |
| Runtime sockets (`@RUNTIME_DIR@`) | `/run/muon` | `%t/muon` |

## Installation

### System-wide install (OK3568-C / production host)
```bash
sudo platform/tools/install_systemd_units.sh \
  --system \
  --user-name muon \
  --prefix /usr/local \
  --config-dir /etc/muon \
  --data-dir /var/lib/muon \
  --runtime-dir /run/muon
sudo systemctl daemon-reload
sudo systemctl enable --now muon.target
```

### Unprivileged user install (bench / development host)
```bash
platform/tools/install_systemd_units.sh \
  --user \
  --prefix "$HOME/.local" \
  --config-dir "$HOME/.config/muon" \
  --data-dir "$HOME/.local/share/muon" \
  --runtime-dir "%t/muon"
systemctl --user daemon-reload
systemctl --user enable --now muon.target
```

## Bounded eMMC/SSD Retention Defaults (`muon.env`)

- `MUON_DAQ_MAX_RETAINED_SEGMENTS=64` (0 = unlimited)
- `MUON_DAQ_MAX_RETAINED_BYTES=4294967296` (4 GiB; 0 = unlimited)
- `MUON_TRACKS_MAX_SEGMENT_BYTES=33554432` (32 MiB)
- `MUON_TRACKS_MAX_SEGMENT_SECONDS=3600` (1 hour)
- `MUON_TRACKS_MAX_RETAINED_SEGMENTS=48` (0 = unlimited)
- `MUON_TELEM_MAX_ROWS=500000` (periodic `PRAGMA wal_checkpoint(TRUNCATE)` after eviction)
- `MUON_TELEM_MAX_SPOOL_BYTES=67108864` (64 MiB)

## Industrial IPC Host Jitter Guard (`TD-QUAL-28`)

To prevent background OS maintenance (such as `apt-daily-upgrade.timer` / `unattended-upgrades`) from causing multi-second CPU/I/O stalls on live DAQ/slow-control IPC hosts:

- `muon-daqd.service`, `muon-stationd.service`, `muon-mbusd@.service`, and `muon-piped.service` set `Nice=-5`, `IOSchedulingClass=best-effort`, and `IOSchedulingPriority=2` in `--system` mode (`Nice=-5` is automatically stripped in unprivileged `--user` mode). `muon-telemd.service` remains at default priority so telemetry compaction cannot preempt readout or slow-control.
- On live FX3 DAQ hosts, `benchctl diagnose` warns if `apt-daily.timer`, `apt-daily-upgrade.timer`, or `unattended-upgrades.service` is active/enabled and recommends masking them during unattended campaigns:

```bash
sudo systemctl mask --now apt-daily.timer apt-daily-upgrade.timer unattended-upgrades.service
```
