# Shentie Fleet Reprocessing, `/srv/muon-data` Architecture & Compatible `:27018` MongoDB Plan

Status: proposed.

This design note records the architecture, account/RBAC model, host memory budget, repeatable blue-green reprocessing contract, continuous nearline watcher design, production dogfooding protocol, and one-time `sudo` provisioning runbook for reprocessing the Shentie fleet raw backup archive (`jw-srv-dev:/data/muon/shentie`) using the `MuonCore` (`muon-pipe`) stack.

> **Lifecycle (`muon-promote`)**: Design input only (`Status: proposed`). Once Phase R0–R4 validate the service in production, durable architectural decisions should be promoted into formal ADRs/specs (per `platform/.agents/skills/muon-promote/SKILL.md`), and this note retired to `Status: historical` with a section-to-destination mapping table.

---

## 1. Overview & Design Goals

1. **Backward-Compatible Superset MongoDB Service ("No Less, Can Be More")**:
   - Reprocess historical and ongoing Shentie raw FX3 `.dat` backups (`jw-srv-dev:/data/muon/shentie`, read-only) with `MuonCore` (`muon-pipe`) into a **dedicated `/srv`-hosted MongoDB v8 instance (`mongod-muon-data.service`, port `27018`)** rather than adding collections into legacy `:27017` (`/data/mongodb`).
   - Preserve exact database names (`shentie`, `analysis_tmp`), collection names, UTC BSON `Date` timestamps, legacy fields/semantics, and named indexes (`device_id_1_timestamp_1`), while appending rich `muoncore` subdocuments — so downstream consumers switch **only** the MongoDB connection URI (`:27017` -> `:27018`) with **zero code changes**.
2. **Account Hygiene & Strict `/data`-vs-`/srv` Separation**:
   - Keep `yong` strictly in `muon-user` (`gid=1004`); designate existing non-root account **`muon` (`uid=1001`, SSH alias `jw-srv-muon`)** as the Data & Reprocessing Manager; keep `mongodb` (`uid=117`) as the exclusive WiredTiger storage owner.
   - Keep `/data` (`/dev/sdc1`) strictly for immutable raw files (`/data/muon/shentie`, `/data/muon/testdata/golden`) and leave legacy `/data/mongodb` (`271 GiB`, `:27017`) **untouched/unmigrated** at this stage.
   - Place all processed databases, `MuonCore` runtime releases, conditions stores, ledger, intermediate blobs, and logs under `/srv/muon-data/` (`/dev/sdb2`, separate physical disk).
3. **Four Operational Requirements**:
   - **Req #1 — Repeatable Multi-Version Reprocessing**: Cleanly re-run full or partial fleet reprocessing whenever `MuonCore` upgrades, using immutable `release_id` trees and zero-downtime atomic same-DB `renameCollection` blue-green cutovers.
   - **Req #2 — Production Dogfooding Record**: Treat this first large-scale production run of the Muon platform as an active engineering audit, logging every bug, bottleneck, schema mismatch, CLI friction point, and design weakpoint continuously.
   - **Req #3 — Continuous Nearline Monitoring**: After historical backfill completes, watch active devices' latest `run/<N>/` directories for newly uploaded raw `.dat` files and reprocess them automatically (targeted `inotify` daemon + periodic reconciliation timer), structured to consolidate into a reusable Muon Platform feature.
   - **Req #4 — 3-Attempt Architecture-Honoring Fix Protocol**: When a serious pipeline bug or error occurs, record it and attempt to fix it at the proper architectural layer honoring `AGENTS.md`; cap at **3 distinct fix-and-verify attempts**, then stop and ask the Owner for confirmation.

---

## 2. Server Ground Truth, Disk Topology & Host Memory Budget (`62 GiB` RAM)

### 2.1 Measured Partition Layout on `jw-srv-dev` (`2026-12-30`)

| Mount | Device | Total | Used | Free | Role & Notes |
|---|---|---:|---:|---:|---|
| `/` | `/dev/sda3` | `407 GiB` | `182 GiB` | `204 GiB` | OS & logs (**hazard**: unrotated `25.3 GB` `/var/log/mongodb/mongod.log` observed on `2026-12-30`) |
| `/home` | `/dev/sdb1` | `3.9 TiB` | `20 GiB` | `3.7 TiB` | Interactive user homes (`/home/muon` is `0750 muon:muon`, contains `anaconda3/`, `.zshrc`, `.ssh/`) |
| **`/srv`** | **`/dev/sdb2`** | **`7.0 TiB`** | **`138 GiB`** | **`6.5 TiB` (`97%`)** | **Dedicated physical disk for processed data & services (`/srv/muon-data/`)**; zero I/O contention with `/data` |
| **`/data`** | **`/dev/sdc1`** | **`15.0 TiB`** | **`9.8 TiB`** | **`4.1 TiB` (`29%`)** | **Raw files only** (`/data/muon/shentie` `~9.6 TiB` + `/data/muon/testdata/golden`) + frozen legacy `/data/mongodb` (`271 GiB`) |

> **2026-12-30 Cleanup Baseline**: Legacy `muon_preprocess` `output/`, `dec_out/`, `json*`, `*_ustcformat.dat`, `*_mt-[0-9].dat`, and `*.root` intermediates were purged from `/data/muon/shentie/` on `2026-12-30` and excluded via `jw-srv-dev:/etc/rsyncd.exclude` + field `rsync_bk/rsync.exclude`. Post-cleanup `/data/muon/shentie/` measures `~9.6 TiB` (`archive` `2.4T`, `device_1` `2.5T`, `device_2` `3.1T`, `device_3` `568G`, `device_4` `305G`, `device_5` `755G`, `test` `41G`), matching `df -h` (`9.8 TiB` total used on `/dev/sdc1` including `271 GiB` `/data/mongodb`). All scanners and watchers still enforce defensive exclusions (`output/`, `dec_out/`, `json*`, `*.part`, `.*.tmp`).

### 2.2 Live Memory Audit (`qemu:///system`) & Finalized `62 GiB` Peak Budget

Host `jw-srv-dev` has `16` CPU cores, `62 GiB` RAM, and `31 GiB` swap. On `2026-12-30`, inspecting `qemu:///system` revealed active swap thrashing (`29 / 31 GiB` swap full, `94%`) because both KVM VMs are allocated `40 GiB` total while legacy `/etc/mongod.conf` (`v8.0.28`) omits `cacheSizeGB` (defaulting WiredTiger to `~30.5 GiB` with `vm.swappiness=60`):

- `muon-verify-noble` (`24 GiB` allocated): `20.8 GiB` RSS + `3.2 GiB` swap
- `ok3568-dev-jammy` (`16 GiB` allocated): `6.7 GiB` RSS + `9.3 GiB` swap
- Legacy `mongod` (`:27017`, uncapped `~30.5 GiB` default): `8.3 GiB` RSS + `15.9 GiB` swap (peak `19.2 GiB`)
- Host OS / Docker (`grafana`, `influxdb`, `muon-dam-eval`): `~3 GiB` RSS + `~1 GiB` swap

To eliminate swap thrashing and prevent OOM kills when reprocessing runs concurrently with both VMs, enforce this peak `62 GiB` memory budget:

| Component | Configuration / Cap | Rationale |
|---|---|---|
| `muon-verify-noble` + `ok3568-dev-jammy` | `24 GiB` + `16 GiB` (`40 GiB`) | Existing KVM build/verify VMs |
| Legacy `mongod` (`:27017`, `/data/mongodb`) | **`cacheSizeGB: 6`**, systemd `MemoryHigh=10G`, `MemoryMax=12G` | Minimal low-risk cap only (~10 s quiet-window restart); **do not** run `compact`, `repairDatabase`, index rebuilds, or migration on legacy `/data/mongodb` |
| New `mongod-muon-data` (`:27018`, `/srv/muon-data/mongodb`) | **`cacheSizeGB: 8`**, `directoryPerDB: true`, `blockCompressor: zstd`, `MemoryHigh=10G`, `MemoryMax=12G`, `RuntimeDirectory=mongodb-muon-data`, `GLIBC_TUNABLES=glibc.pthread.rseq=0` | Right-sized for concurrent VM + legacy DB coexistence |
| `muon-reproc` worker (`User=muon`, `Group=muon-user`) | **`MemoryMax=6G`**, `CPUQuota=800%`, `Nice=10`, `IOSchedulingClass=best-effort` | Bounds batch footprint (`8` of `16` cores) so `:27017` and VMs stay responsive |
| Host kernel (`sysctl`) | **`vm.swappiness=10`** (`/etc/sysctl.d/99-muon-memory.conf`) | Prevents sequential `~9.6 TiB` raw `.dat` reads from evicting VM/DB memory into swap |
| Host OS & containers | `~2 GiB` headroom | Worst-case sum: `24 + 16 + 6 + 8 + 6 + 2 = 62 GiB` (substantial headroom when either VM is idle) |

---

## 3. Account, Unix Group, Deployment Location & MongoDB RBAC Architecture

### 3.1 Three-Tier OS Role Model

| Role | Linux Identity | Privileges & Boundaries |
|---|---|---|
| **Data & Reprocessing Manager** | `muon` (`uid=1001`, primary `muon`, added to `muon-user`, **zero `sudo`/docker**) | Owns `/data/muon/{shentie, testdata/golden}` and `/srv/muon-data/{app, etc, conditions, ledger, blobs, logs}`. Runs `muon-reproc` systemd units (`UMask=0027`). Passwordless SSH via `jw-srv-muon`. Blast-radius contained from OS, `/data/mongodb`, and KVM VMs. |
| **Read-Only Consumers** | `muon-user` (`gid=1004`: `yong`, `wyb`) | **`yong` stays strictly in `muon-user`** (no `muon` group membership needed). Zero-copy read access to `/data/muon/*` (`2755` / `D555,F444`) and `/srv/muon-data/{etc, conditions, ledger, blobs, logs}` (`2750`; `/srv/muon-data` root itself is `2751` traverse-only so `User=mongodb` can enter `mongodb/` without listing sibling dirs); read-execute access to pinned `muon-pipe` under `/srv/muon-data/app/`. Optional per-user scratch `/srv/muon-data/workspaces/<user>/` (`0750 <user>:muon-user`). |
| **Database Engine** | `mongodb` (`uid=117`) | Exclusive owner of `/srv/muon-data/mongodb/` (`0750 mongodb:mongodb`) and `/var/log/mongodb-muon-data/`. Neither `muon` nor `yong` touches WiredTiger files directly. |

*(Rejected alternatives: using `yong` conflates `sudo`/`docker` sysadmin powers with batch pipelines; creating a new `muon-reproc` UID splits ownership with `/data/muon` (`muon`) and requires fragile cross-UID POSIX ACLs.)*

### 3.2 Why `/srv/muon-data/app/` Beats `/home/muon` for Deploying `MuonCore`

| Criterion | `/srv/muon-data/app/` *(Chosen)* | `/home/muon/opt/muoncore` |
|---|---|---|
| Zero-`sudo` upgrades/rollbacks by `muon` | Yes (`releases/<release_id>/` + atomic `current` symlink) | Yes |
| Shared pinned `muon-pipe` for `yong`/`wyb` (`muon-user`) | **Yes** (`2750 muon:muon-user` — ad-hoc checks run the exact same binary) | No (`/home/muon` is `0750 muon:muon`, unreadable to `muon-user`) |
| Environment isolation | **High** — isolated from `/home/muon/anaconda3/`, `~/.local`, `~/.zshrc`; enables systemd `ProtectHome=read-only` | Moderate — risk of conda/dotfile PATH bleed |
| Disk & FHS cleanliness | Single self-contained service root on dedicated `7.0 TiB` `/srv` (`/dev/sdb2`) | Split across `/home` (`/dev/sdb1`) and `/srv` (`/dev/sdb2`) |

`/home/muon` is reserved strictly for private account state: `.ssh/`, `0600` `.config/muon-reproc/credentials.env`, and optional interactive build/test checkouts in `~/src/`.

### 3.3 Alignment With `testdata` Tiering (`ADR-011`)

Curated raw golden datasets stay on `/data/muon/testdata/golden/` (raw files belong on `/data`, owned `muon:muon-user`, `2755` / `D555,F444`). Setting **`MUON_DATA_REMOTE` default to `jw-srv-muon:/data/muon/testdata/golden`** lets `muon` publish immutable `T1 + T2` datasets without `sudo` and keeps `yong` strictly in `muon-user` with zero-copy read access.

### 3.4 MongoDB `:27018` RBAC & Credential Custody Policy

Strictly follows `AGENTS.md`: **agents never read, copy, echo, commit, or push `.muon/bench/credentials.env` or any real secret**.

| MongoDB User (`admin` authSource) | Role / Privileges | Server Credential File (mode / owner) | Consumer |
|---|---|---|---|
| `muon_admin` | Built-in `root` on `admin` | `/root/.muon-data-admin.env` (`0600 root:root`) | One-time DB/RBAC admin only |
| `muon_ingestor` | Custom role `muonReprocWriter` (`readWrite` + `dbAdmin` + `renameCollectionSameDB` on `shentie`, `analysis_tmp`, `shentie_staging`) | `/home/muon/.config/muon-reproc/credentials.env` (`0600 muon:muon`) | `muon-reproc` service & batch jobs only (invisible to `muon-user`) |
| `muon_reader` | Built-in `read` on `shentie`, `analysis_tmp` | `/srv/muon-data/etc/reader.env` (`0640 muon:muon-user`) | Downstream read-only users (`yong`, `wyb`, `study/` scripts) |

- **Password generation & hygiene**: Generated on-server with URL-safe **`openssl rand -hex 24`** (never `base64`, which embeds `/`, `+`, `=` that break MongoDB URIs). Passwords are **never** passed on process command-line arguments (`mongosh` reads `process.env.*`).
- **Workstation binding**: The Owner manually copies `MUON_BENCH_MONGO_V3_URI` from `/srv/muon-data/etc/reader.env` into local `.muon/bench/credentials.env` (`0600`, git-excluded). Non-secret connection metadata (host, port `27018`, DB/collection/role names, env-var names) lives in this note and, once `:27018` is live, in `.muon/bench/bench.yml` and `study/ref/database.md`.

---

## 4. Storage Layout, 3-Tier Blob Lifecycle & Repeatable Multi-Version Reprocessing (Req #1)

```text
/data/                                  # /dev/sdc1 (15 TiB, 4.1 TiB free) — RAW FILES ONLY
├── muon/
│   ├── shentie/                        # ~9.6 TiB raw fleet backup (READ-ONLY; legacy intermediates purged 2026-12-30)
│   └── testdata/golden/                # ~4.0 GiB curated immutable golden datasets (ADR-011; jw-srv-muon)
└── mongodb/                            # 271 GiB legacy mongod (:27017) — FROZEN IN PLACE, cacheSizeGB: 6

/srv/muon-data/                         # /dev/sdb2 (7.0 TiB, 6.5 TiB free) — PROCESSED DATA & SERVICES
├── mongodb/                            # [Tier-I2 Serving ~200-350 GiB] mongod-muon-data (:27018, directoryPerDB, zstd)
├── app/                                # Versioned relocatable MuonCore + muon-reproc runtime (muon:muon-user, 2750)
│   ├── releases/<release_id>/          #   Immutable bundle (muon-pipe, $ORIGIN/../lib, Python venv, SHA-256 manifest)
│   └── current -> releases/<release_id>
├── etc/                                # Schema contract JSON, device/run manifests, reader.env (0640 muon:muon-user)
├── conditions/<release_id>/            # [Durable ~1-5 GiB] Per-device Conditions v3 SQLite stores (IOV history)
├── ledger/                             # [Durable ~1-2 GiB] reprocess_ledger.sqlite + shared flock reproc.lock
├── blobs/
│   ├── ephemeral/                      # [Tier-I0 Ephemeral < 100 GiB hard cap] Per-batch muon-pipe staging;
│   │                                   #   auto-deleted immediately after Tier-I1 Parquet + MongoDB upsert verify
│   └── durable/                        # [Tier-I1 Durable ~50-150 GiB, Zstd compressed]
│       ├── tracks_parquet/<release_id>/#   Partitioned Zstd Parquet track/DAQ shards (fast MongoDB rebuild!)
│       ├── qc_summaries/<release_id>/  #   Per-session Muon::Qc JSON & 13-stage histogram summaries
│       └── telemetry_1min/             #   Aligned 1-min MySQL slow-control + barometer live-time tables
├── logs/                               # Logrotated batch & nearline watcher logs
└── workspaces/<user>/                  # Optional per-user scratch (0750 <user>:muon-user)
```

### Repeatable Upgrade & Zero-Downtime Blue-Green Cutover Playbook

Every reprocessing build carries an immutable **`release_id`** (e.g., `r1_core-12c0eeb`, `r2_core-<newsha>`), recorded identically in `app/releases/<release_id>/`, `conditions/<release_id>/`, `blobs/durable/tracks_parquet/<release_id>/`, `reprocess_ledger.sqlite`, `shentie.reprocess_runs`, and every MongoDB document's `muoncore.provenance.release_id`.

When `MuonCore` is upgraded to `r(N+1)`:
1. Install `app/releases/r(N+1)/` and rebuild/copy `conditions/r(N+1)/` (never mutate live `r(N)` directories).
2. Reprocess directly from `/data/muon/shentie/` into **same-DB staging collections** on `:27018` (`shentie.tracks__staging_<release_id>`, `shentie.tracks_2__staging_<release_id>`, `shentie.daq__staging_<release_id>`, `analysis_tmp.*__staging_<release_id>`), building identical indexes before cutover. *(If only MongoDB schema mapping changed, rebuild from `tracks_parquet/<release_id>/` in minutes without re-decoding `~9.6 TiB` of raw `.dat` files.)*
3. Run automated canary & regression diff comparing `r(N+1)` staging against live `r(N)` (track yield, residuals, efficiency closure, zero-code-change `study/` extractors).
4. Execute **atomic metadata-only `renameCollection(..., { dropTarget: true })` swap** within each DB (`tracks -> tracks__prev_<old>`, `tracks__staging_<new> -> tracks`). Cutover completes in milliseconds with **zero URL change**, **zero downtime**, and instant 1-command rollback to `__prev_<old>`. Keep `__prev_<old>` until the Owner approves reclamation.

---

## 5. Backward-Compatible Superset MongoDB Contract ("No Less, Can Be More")

1. **Database, Collection & Named-Index Parity on `:27018`**:
   - Collections: `shentie.{daq, daq_statistics, tracks, tracks_2}`, `analysis_tmp.{shield_ring, tracks_heat_stat, tracks_rate_stat}`, plus additive metadata collection `shentie.reprocess_runs`.
   - **Mandatory Named Index**: Existing `study/` scripts explicitly call `.hint("device_id_1_timestamp_1")`. Every time-series collection MUST build `{ device_id: 1, timestamp: 1 }` with the exact name **`"device_id_1_timestamp_1"`**, plus `{ device_id: 1, run_id: 1, timestamp: 1 }`, and a unique idempotency index `{ device_id: 1, "muoncore.source_file_id": 1, "muoncore.event_seq": 1 }` (guaranteeing crash-retries never duplicate tracks).
2. **Exact Legacy Field & Semantic Preservation** (frozen from live `:27017` BSON inspection in Phase R0):
   - `timestamp`: **UTC BSON `Date`** (never shifted `+8h`, never int/string).
   - `device_id` (`int32`, `1..5` derived from true physical device folder — immune to the MySQL `device_4` `device_id=2` column bug) and `run_id` (`int32`, `-1 / 0 / 1..N`).
   - `shentie.daq`: preserves `data.{interval, total, fec, error_fifofull, error_continuity, error_missed, error_tail, unparsed}`.
   - `shentie.tracks` (strict 3-layer) and `shentie.tracks_2` (**inclusive `>= 2-layer`**, preserving legacy Tag-and-Probe semantics where missing-layer `hits[k]` is linearly interpolated/extrapolated and `x_cells[k]`/`y_cells[k]` is `[]`): preserves exact `tracks` (`direction`, `intercept`, `angle` across intrinsic, `_earth`, and `_tbm` frames), `hits[0..2]`, `x_cells[0..2]`, `y_cells[0..2]`.
3. **Additive `muoncore` Superset Subdocument**:
   - Appends non-breaking `muoncore: { chi2_ndf, rmse_mm, quality_score, n_planes_hit, q_x_fc, q_y_fc, q_2d_perp_fc, adc_saturated_mask, qc_flags: { hv_state, tbm_boring, box_high_vib, ac_active, usability_status }, eff_weight: { eff_l0..2, eff_tot }, provenance: { release_id, core_rev, source_relpath, source_file_id, event_seq, cond_iov_hash } }`.
   - Legacy projections ignore `muoncore`; updated analyses immediately access full v3 physics and QC flags.

---

## 6. Continuous Nearline Monitoring & Platform Feature Consolidation (Req #3)

### 6.1 Post-Backfill Watcher Architecture (`User=muon`, `Group=muon-user`)

- **`muon-reproc-watch.service`**: Targeted Linux `inotify` (`IN_CLOSE_WRITE` / `IN_MOVED_TO`) watching **only active devices' latest `run/<N>/` directories** (`< 100` watches — never watching `10,000+` frozen historical directories).
- **Upload-Completion Quiescence Gate**: Debounces and requires `>= 15 s` unchanged file size & mtime before enqueueing; ignores `*.part`, `.*.tmp`, `output/`, `dec_out/`, and `json*`.
- **`muon-reproc-reconcile.timer`** (every `5 min`): Lightweight directory-delta sweep catching missed `inotify` events, newly created `run/<N+1>/` directories, or files arriving during service restarts.
- **Shared Mutual Exclusion**: Both batch backfill and nearline watcher acquire `flock` on `/srv/muon-data/ledger/reproc.lock` so the two modes never process the same file concurrently.
- **Runtime Sandboxing**: `User=muon`, `Group=muon-user`, `UMask=0027`, `ProtectHome=read-only` (with explicit `ReadOnlyPaths=/home/muon/.config/muon-reproc`), `ReadOnlyPaths=/data/muon/shentie`, `MemoryMax=6G`, `CPUQuota=800%`, `Nice=10`, `IOSchedulingClass=best-effort`.

### 6.2 Platform Feature Consolidation Path

This workflow generalizes cleanly across legacy `.dat` and future v3 `.mcap` fleets as a reusable **`Central Archive Batch + Nearline Reprocessing Engine`**:

```text
Archive Watcher / Reconciliation Ledger
        -> MuonCore (`muon-pipe`, pure C++ / zero DB deps)
        -> Pluggable Output Sinks (Zstd Parquet, MongoDB Compat, InfluxDB/Grafana)
```

- **Keep `core/` Pure**: Land generic scientific CLI improvements directly in `core/` (e.g., `Q-PIPE-01` pre-`Run()` `file_base_utc_ns` injection, `Q-PIPE-02` `muon-pipe copy-iov`, `Q-PIPE-03` `--file-list` / `--min-file-bytes`). Never introduce MongoDB/network/watcher dependencies into `core/`.
- **Incubate First, Promote via `ADR-015`**: Incubate the watcher, ledger, and MongoDB/Parquet sink as a modular Python package during the Shentie production campaign. Once proven in production, evaluate promoting it into a formal ADR + standalone platform component via the `ADR-015` split test.

---

## 7. Production Dogfooding Log & 3-Attempt Fix Protocol (Req #2 & Req #4)

1. **Continuous Dogfooding Record**:
   - When Phase R0/R3 begins, create **`platform/docs/audits/2026-12-shentie-reprocessing-dogfood-log.md`** (indexed in `platform/docs/audits/README.md`) recording every bug, crash, throughput bottleneck, schema discrepancy, CLI UX friction, or architectural weakpoint encountered.
   - Required fields per entry: `ID`, `Date`, `Severity (P0/P1/P2/ARCH)`, `Repo/Component`, `Minimal Reproducer`, `Root Cause`, `Fix Attempts (1..3) & Commit SHA`, and `Debt/Ratchet Promotion` (`tech_debt_ledger.yml` / `mechanized_as` target).
2. **Hard 3-Attempt Circuit Breaker & Architecture-Honoring Fix Rule**:
   - On any serious pipeline bug or failure:
     1. **Record immediately** in the dogfooding log with a minimal reproducer before modifying code.
     2. **Fix at the proper architectural layer** honoring `AGENTS.md`: zero synthetic/fabricated fallback data, zero `core/` dependency leaks, no ad-hoc hacks masking root causes; add a regression test and run `muon verify <repo>`.
     3. **Stop at 3 attempts**: Cap autonomous fixing at **3 distinct fix-and-verify attempts**. If still unresolved after attempt 3 — or if resolving it requires an architectural/spec trade-off — **STOP immediately**, keep the reproducer and failure logs intact, and ask the Owner for confirmation.

---

## 8. Phased Execution Roadmap (`R0`–`R5`) & Smooth Legacy Decommission

| Phase | Scope & Deliverables | Gate / Exit Criterion |
|---|---|---|
| **R0** | Read-only live `:27017` BSON sample + `index_information()` introspection across `device_1..5` -> freeze `mongo_compat_contract.json`; audit `Q-PIPE-01` readiness (`file_base_utc_ns` before `pipe->Run()`) | Exact schema/index contract frozen; zero live `:27017` writes |
| **R1** | **[Live `2026-12-30`]** Owner ran one-time `sudo` provisioning (§9): `muon` -> `muon-user`, `/data/muon/testdata/golden`, `/srv/muon-data/` tree (`2751`), `mongod-muon-data.service` (`:27018`, `cacheSizeGB: 8`, `zstd`, `directoryPerDB`), RBAC + credential files, `vm.swappiness=10`, plus Part 2 legacy `:27017` `cacheSizeGB: 6` + `MemoryMax=12G` + logrotate | `:27018` & `:27017` both `active` with auth verified; `muon` RW / `yong` RO confirmed; recorded in `.muon/bench/bench.yml` & `study/ref/{database,archive}.md` (keep `:27018` setup intact for future MongoDB `数据清理` / multi-version reprocessing) |
| **R2** | Fleet raw scan (excluding `output/`, `dec_out/`, `json*`, byte duplicates; applying `study/timeline/` timestamp-typo overrides) -> `reprocess_ledger.sqlite`; build per-device `conditions/<r1>/` SQLite stores (`Guo LM` pedestals, hot-strip masks, lab open-sky alignments, tuned responses, `station_extrinsics` IOVs) | 100% of raw files catalogued; `conditions/<r1>/` pass `muon-pipe` validation |
| **R3** | Deploy version-pinned relocatable `MuonCore` bundle into `/srv/muon-data/app/releases/r1_core-<sha>/`; implement resumable batch runner + Parquet/MongoDB sinks (`User=muon`); initialize dogfooding audit log | Dry-run batch passes idempotency & crash-resume test; `Tier-I0` auto-cleanup verified |
| **R4** | **Canary Gate** (`device_3/run/2`, `device_1/run/1`, `device_4`) + unmodified `study/` extractors pointed **only** at `:27018` -> **Full `device_1..5` backfill** -> enable `muon-reproc-watch.service` + `muon-reproc-reconcile.timer` | Zero-code-change URL switch passes; active runs ingest automatically within `~1 min` |
| **R5** | **Smooth Legacy `/data/mongodb` (`:27017`) Retirement** (once field units finish legacy uploads and all consumers switch to `:27018`): stop `mongod.service`, write cold snapshot `mongodump --archive=/data/archive/legacy_mongodb_final.archive.zst` (`~35 GiB`), optionally forward `:27017` -> `:27018`, then remove `/data/mongodb` (`+271 GiB` reclaimed on `/data`) | Zero big-bang migration; permanent cold audit backup preserved |

---

## 9. One-Time Server `sudo` Initialization Runbook (`jw-srv-dev`)

> **Safety**: Part 1 is **zero-downtime** and does not touch running legacy `mongod` (`:27017`) or KVM VMs. Part 2 restarts legacy `mongod` for `~5–10 s` — run it only during a quiet moment for live TBM uploaders. Both parts are idempotent and generate passwords via `openssl rand -hex 24` without printing secrets or placing passwords on `argv`.

### Part 1 — Zero-Downtime Provisioning (Run Anytime)

```bash
sudo bash -euo pipefail <<'EOS'
# 1. Roles & directories (keeps `yong` strictly in `muon-user`, zero sudo added to `muon`)
usermod -aG muon-user muon
install -d -o muon -g muon-user -m 2755 /data/muon/testdata /data/muon/testdata/golden

# `/srv/muon-data` root uses `2751` (traverse-only for `User=mongodb`; others cannot list contents)
install -d -o muon -g muon-user -m 2751 /srv/muon-data
install -d -o muon -g muon-user -m 2750 \
  /srv/muon-data/app /srv/muon-data/app/releases \
  /srv/muon-data/etc /srv/muon-data/conditions /srv/muon-data/ledger \
  /srv/muon-data/blobs /srv/muon-data/blobs/ephemeral \
  /srv/muon-data/blobs/durable /srv/muon-data/blobs/durable/tracks_parquet \
  /srv/muon-data/blobs/durable/qc_summaries /srv/muon-data/blobs/durable/telemetry_1min \
  /srv/muon-data/logs /srv/muon-data/workspaces
install -d -o yong -g muon-user -m 0750 /srv/muon-data/workspaces/yong
install -d -o mongodb -g mongodb -m 0750 /srv/muon-data/mongodb /var/log/mongodb-muon-data
chmod g-s /srv/muon-data/mongodb /var/log/mongodb-muon-data
chmod 0750 /srv/muon-data/mongodb /var/log/mongodb-muon-data
install -d -o muon -g muon -m 0700 /home/muon/.config/muon-reproc

# 2. Prevent sequential raw reads from evicting VM/DB memory into swap
cat >/etc/sysctl.d/99-muon-memory.conf <<'EOF'
vm.swappiness = 10
EOF
sysctl -p /etc/sysctl.d/99-muon-memory.conf

# 3. Dedicated MongoDB v8 config (:27018, /srv/muon-data/mongodb, zstd, directoryPerDB, 8 GiB cap)
cat >/etc/mongod-muon-data.conf <<'EOF'
storage:
  dbPath: /srv/muon-data/mongodb
  directoryPerDB: true
  wiredTiger:
    engineConfig:
      cacheSizeGB: 8
    collectionConfig:
      blockCompressor: zstd

systemLog:
  destination: file
  logAppend: true
  logRotate: reopen
  path: /var/log/mongodb-muon-data/mongod.log

net:
  port: 27018
  bindIp: 0.0.0.0

processManagement:
  timeZoneInfo: /usr/share/zoneinfo

security:
  authorization: enabled
EOF

# 4. Systemd unit matching Ubuntu mongodb-org 8.0.28 defaults + hard memory guard
cat >/etc/systemd/system/mongod-muon-data.service <<'EOF'
[Unit]
Description=MongoDB Database Server (MuonCore /srv/muon-data :27018)
Documentation=https://docs.mongodb.org/manual
After=network-online.target local-fs.target
Wants=network-online.target

[Service]
User=mongodb
Group=mongodb
Environment="MONGODB_CONFIG_OVERRIDE_NOFORK=1"
Environment="GLIBC_TUNABLES=glibc.pthread.rseq=0"
ExecStart=/usr/bin/mongod --config /etc/mongod-muon-data.conf
RuntimeDirectory=mongodb-muon-data
LimitFSIZE=infinity
LimitCPU=infinity
LimitAS=infinity
LimitNOFILE=64000
LimitNPROC=64000
LimitMEMLOCK=infinity
TasksMax=infinity
TasksAccounting=false
MemoryHigh=10G
MemoryMax=12G
Restart=on-failure
RestartSec=5s

[Install]
WantedBy=multi-user.target
EOF

# 5. Logrotate for :27018
cat >/etc/logrotate.d/mongod-muon-data <<'EOF'
/var/log/mongodb-muon-data/mongod.log {
    weekly
    rotate 8
    size 500M
    missingok
    notifempty
    compress
    delaycompress
    copytruncate
    create 0640 mongodb mongodb
}
EOF

systemctl daemon-reload
systemctl enable --now mongod-muon-data.service

# Wait for :27018 readiness (fail fast before touching RBAC or credential files)
ok=0
for i in $(seq 1 30); do
  if mongosh --quiet --host 127.0.0.1 --port 27018 --eval 'db.adminCommand({ping:1}).ok' 2>/dev/null | grep -q 1; then
    ok=1
    break
  fi
  sleep 1
done
if [[ "$ok" -ne 1 ]]; then
  echo "ERROR: mongod-muon-data failed to become ready on :27018" >&2
  tail -n 30 /var/log/mongodb-muon-data/mongod.log >&2 || true
  exit 1
fi

# 6. Idempotent RBAC & credential file generation (write env files only AFTER mongosh succeeds)
if [[ ! -f /root/.muon-data-admin.env ]]; then
  ADMIN_PW="$(openssl rand -hex 24)"
  INGEST_PW="$(openssl rand -hex 24)"
  READER_PW="$(openssl rand -hex 24)"

  export ADMIN_PW INGEST_PW READER_PW
  mongosh --quiet --host 127.0.0.1 --port 27018 admin <<'JS'
db.createUser({
  user: "muon_admin",
  pwd: process.env.ADMIN_PW,
  roles: [{ role: "root", db: "admin" }]
});
db.auth("muon_admin", process.env.ADMIN_PW);
db.createRole({
  role: "muonReprocWriter",
  privileges: [
    { resource: { db: "shentie", collection: "" }, actions: ["renameCollectionSameDB"] },
    { resource: { db: "analysis_tmp", collection: "" }, actions: ["renameCollectionSameDB"] },
    { resource: { db: "shentie_staging", collection: "" }, actions: ["renameCollectionSameDB"] }
  ],
  roles: [
    { role: "readWrite", db: "shentie" },
    { role: "dbAdmin", db: "shentie" },
    { role: "readWrite", db: "analysis_tmp" },
    { role: "dbAdmin", db: "analysis_tmp" },
    { role: "readWrite", db: "shentie_staging" },
    { role: "dbAdmin", db: "shentie_staging" }
  ]
});
db.createUser({
  user: "muon_ingestor",
  pwd: process.env.INGEST_PW,
  roles: [{ role: "muonReprocWriter", db: "admin" }]
});
db.createUser({
  user: "muon_reader",
  pwd: process.env.READER_PW,
  roles: [
    { role: "read", db: "shentie" },
    { role: "read", db: "analysis_tmp" }
  ]
});
JS
  mongosh --quiet --host 127.0.0.1 --port 27018 admin --eval 'assert(db.auth("muon_ingestor", process.env.INGEST_PW).ok === 1); print("INGEST_AUTH_OK");'
  mongosh --quiet --host 127.0.0.1 --port 27018 admin --eval 'assert(db.auth("muon_reader", process.env.READER_PW).ok === 1); print("READER_AUTH_OK");'

  umask 077
  cat >/root/.muon-data-admin.env <<EOF
MUON_MONGO_V3_ADMIN_USER=muon_admin
MUON_MONGO_V3_ADMIN_PASSWORD=${ADMIN_PW}
MUON_MONGO_V3_ADMIN_URI=mongodb://muon_admin:${ADMIN_PW}@127.0.0.1:27018/admin?authSource=admin
EOF
  chown root:root /root/.muon-data-admin.env
  chmod 0600 /root/.muon-data-admin.env

  cat >/home/muon/.config/muon-reproc/credentials.env <<EOF
MUON_MONGO_V3_INGEST_USER=muon_ingestor
MUON_MONGO_V3_INGEST_PASSWORD=${INGEST_PW}
MUON_MONGO_V3_INGEST_URI=mongodb://muon_ingestor:${INGEST_PW}@127.0.0.1:27018/shentie?authSource=admin
EOF
  chown muon:muon /home/muon/.config/muon-reproc/credentials.env
  chmod 0600 /home/muon/.config/muon-reproc/credentials.env

  cat >/srv/muon-data/etc/reader.env <<EOF
# Read-only MongoDB :27018 credentials for muon-user group (replace 127.0.0.1 with server LAN/DNS host for remote clients)
MUON_MONGO_V3_READER_USER=muon_reader
MUON_MONGO_V3_READER_PASSWORD=${READER_PW}
MUON_BENCH_MONGO_V3_URI=mongodb://muon_reader:${READER_PW}@127.0.0.1:27018/shentie?authSource=admin
EOF
  chown muon:muon-user /srv/muon-data/etc/reader.env
  chmod 0640 /srv/muon-data/etc/reader.env

  unset ADMIN_PW INGEST_PW READER_PW
  echo "RBAC bootstrapped, auth verified, and credential files created (0600/0640)."
else
  echo "Skipping RBAC bootstrap: /root/.muon-data-admin.env already exists."
fi

echo "Part 1 COMPLETE."
EOS
```

### Part 2 — Optional Quiet-Window Legacy `mongod` (`:27017`) Memory Cap & Logrotate (~10 s Restart)

```bash
sudo bash -euo pipefail <<'EOS'
# 1. Backup and cap legacy WiredTiger cacheSizeGB to 6 GiB (no storage/index/migration churn)
cp -a /etc/mongod.conf "/etc/mongod.conf.bak.$(date +%Y%m%d_%H%M%S)"
if ! grep -q 'cacheSizeGB:' /etc/mongod.conf; then
  sed -i '/^  dbPath: \/data\/mongodb$/a\  wiredTiger:\n    engineConfig:\n      cacheSizeGB: 6' /etc/mongod.conf
fi

# 2. Systemd memory safety rail for legacy :27017
mkdir -p /etc/systemd/system/mongod.service.d
cat >/etc/systemd/system/mongod.service.d/memory-limit.conf <<'EOF'
[Service]
MemoryHigh=10G
MemoryMax=12G
EOF

# 3. Add missing logrotate for /var/log/mongodb/mongod.log (already 25.3 GB on `/`)
cat >/etc/logrotate.d/mongod <<'EOF'
/var/log/mongodb/mongod.log {
    weekly
    rotate 4
    size 500M
    missingok
    notifempty
    compress
    delaycompress
    copytruncate
    create 0600 mongodb mongodb
}
EOF

systemctl daemon-reload
systemctl restart mongod.service
systemctl is-active mongod.service mongod-muon-data.service
echo "Part 2 COMPLETE (run 'sudo logrotate -f /etc/logrotate.d/mongod' later if you want to shrink the 25.3 GB log immediately)."
EOS
```

### Post-Provisioning Smoke Checks

```bash
# Confirm group separation (`yong` stays in `muon-user`, NOT `muon`)
ssh jw-srv-dev 'id yong; id muon; systemctl is-active mongod mongod-muon-data; sysctl vm.swappiness'
# Confirm zero-sudo write for `muon` and read-only for `yong`
ssh jw-srv-muon 'test -w /data/muon/testdata/golden && test -w /srv/muon-data/blobs/ephemeral && echo MUON_RW_OK'
ssh jw-srv-dev  'test ! -w /srv/muon-data/blobs/ephemeral && test -r /srv/muon-data/etc/reader.env && echo YONG_RO_OK'
```

*(Workstation credential handoff: Owner manually appends `MUON_BENCH_MONGO_V3_URI` from `/srv/muon-data/etc/reader.env` — replacing `127.0.0.1` with the server LAN/DNS host used in `MUON_BENCH_MONGO_URI` — into local `.muon/bench/credentials.env` [`chmod 600`].)*
