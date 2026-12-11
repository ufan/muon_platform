# Multi-session lanes, hardware leases, and `/swarm` workflow

Lanes (`<trunk>/.worktrees/<lane>/`, managed by `muon wt`) are **opt-in**, self-contained workspace
views for running concurrent sessions (Web UI/UX, science algorithm R&D, 24 h bench soak, new
board/detector bring-up, or `/swarm` workers) without colliding on Git working trees, CMake
`build/dev` directories, local IPC/HTTP ports, or physical hardware.

Conventional single-session work directly in `<trunk>/` (`muon_wkspc/`) remains unchanged and first-class.

---

## 1. Which directory to start `agy` (or any AI tool) in

| Scenario | Start session in | Notes |
|---|---|---|
| **Solo / conventional session** (or trunk integration, `contracts/` updates, merging to `main`) | `<trunk>/` (`muon_wkspc/`) | Works normally even if idle lanes exist in `.worktrees/`. `muon status` shows an informational footer of existing lanes & hardware leases. |
| **Dedicated parallel track** (single agent, or `/swarm` where specialists share that lane's branch) | `<trunk>/.worktrees/<lane>/` | Self-contained workspace: `[rw]` repos are branched `git worktree`s; `[ro]` product repos are detached-HEAD `git worktree`s; `testdata/`, `study/`, and `legacy/*` are symlinks. |
| **Multi-worktree `/swarm`** (concurrent workers editing the *same* repo on separate branches) | `<trunk>/` (`muon_wkspc/`) | Coordinator creates `.worktrees/<worker>/` via `muon wt create` and passes `workspace:"inherit"`. Because `.worktrees/` sits *inside* `<trunk>/`, workers never hit non-workspace file-access blocks. |

---

## 2. Lane lifecycle (`muon wt`)

Lanes are generic—never hardcoded by task type. Parameterize any new parallel track by its
writable repositories, branch name, and optional bench hardware lease:

```bash
# UI/UX lane (writable ui/ and/or gateway/, isolated port 18080+ & /tmp/muon-ui-polish)
muon wt create ui-polish ui gateway --branch feat/ui-polish

# Science algorithm lane (writable core/)
muon wt create sci-tuning core --branch feat/sci-tuning

# Multi-repo feature lane (e.g. TPC/WASA readout across daq/ + core/)
muon wt create tpc-wasa daq core --branch feat/tpc-wasa

# Read-only 24 h hardware soak lane holding an exclusive bench lease
muon wt create soak-24h --hw shentie-device-3
```

### Expanding, refreshing, inspecting, and retiring lanes

```bash
# Promote a [ro] repo in an existing lane to [rw] (branches from the lane's coherent pinned_sha;
# pass --trunk to branch from current trunk HEAD instead)
muon wt add-repo ui-polish contracts

# Advance all [ro] detached-HEAD pins in a lane to trunk's current uniform HEAD
muon wt sync-ro ui-polish

# Inspect active lanes, dirty/ahead/merged state, ports, and hardware leases
muon wt list

# Load a lane's isolated IPC/HTTP/scratch variables into the current shell
eval "$(muon wt env ui-polish)"

# Manage exclusive bench leases (validated against .muon/bench/bench.yml; sub-locks supported)
muon wt lease build-bsp jw-ok3568-dev:bsp --note "Buildroot image build"
muon wt release soak-24h

# Merge a finished lane from trunk, verify, and remove its worktree (git branches are preserved)
git -C gateway merge --no-ff feat/ui-polish
muon verify gateway
muon wt rm ui-polish
```

---

## 3. Isolation mechanics & guardrails

1. **Base revision ("Guarded Trunk HEAD")**: Without `--base <ref>`, `muon wt create` requires all
   cloned product repos in trunk to sit on one uniform named branch (e.g. `main`, or an active
   multi-repo integration branch), warns if trunk has uncommitted changes, and records `base_ref` +
   `base_sha` in `<lane>/.muon/lane.yml`. Lanes cannot check out `main` or trunk's active branch,
   so trunk is never locked out.
2. **Read-only (`[ro]`) integrity**: Non-writable product repos are detached-HEAD `git worktree`s
   guarded by a per-worktree refusing `pre-commit` hook (`core.hooksPath`), Claude/OpenCode edit-deny
   rules, and fail-fast checks in `muon verify` and `muon doctor`. Trunk edits never leak into an
   active lane, and accidental agent edits inside a lane never touch trunk.
3. **Scoped verification**: Inside a lane, bare `muon verify` checks `[ro]` integrity and runs
   verification only on `[rw]` repositories (`muon verify --all` or `muon verify <repo>` runs any repo).
4. **Runtime isolation (`.muon/lane.env` & `.muon/gateway.toml`)**:
   - Trunk keeps the default `:8080` and `/tmp/muon_daq_*.ipc` endpoints.
   - Each lane auto-allocates a free port (`18080+`), `MUON_IPC_DIR=/tmp/muon-<lane>`,
     `MUON_SCRATCH_DIR=<trunk>/testdata/scratch/lanes/<lane>`, all `MUON_*_RPC` / `MUON_*_STATE` /
     `MUON_DAQ_SLAB` URIs in `.muon/lane.env`, and a ready-to-run `.muon/gateway.toml`
     (`muon_gatewayd --config .muon/gateway.toml`).

---

## 4. `/swarm` in a multi-repo workspace

- **Never** pass `workspace:"share"` or `workspace:"branch"` to `swarm(action="add")` at the
  multi-repo root (`muon_wkspc/` has no top-level `.git`, and single-repo clones break sibling
  `../platform/cmake` and `../contracts` CMake paths).
- **Always** use `workspace:"inherit"`:
  - Workers editing **disjoint repos** (or read-only verifiers/auditors) can share one lane directory.
  - Workers editing the **same repo concurrently** get dedicated lanes created by the coordinator
    (`muon wt create swarm-<worker> <repo> --branch ...`), with each worker's brief pinned to
    `.worktrees/swarm-<worker>/` and its `.muon/lane.env`. Merge verified branches first, then run
    `muon wt rm swarm-<worker>`.

---

## 5. Cross-session contract changes & soak bug packets

- **Contract freeze for feature lanes**: Treat `contracts/` and `backbone/` as `[ro]` during normal
  UI/science/DAQ feature lanes. Land shared `.proto` or wire changes onto trunk first, then run
  `muon wt sync-ro <lane>` and rebase `[rw]` branches.
- **Cross-lane bug packets (`gh issue` on `ufan/muon_platform`)**: Avoid shared tracked Markdown
  queues (which conflict across branches). File reproducible issues tagged with `lane:ui`,
  `lane:science`, `lane:bench`, `lane:contracts`, `lane:deploy`, `lane:daq`, or `lane:instrument`:
  1. Exact workspace snapshot from `muon freeze`
  2. Reproducer path under `testdata/scratch/lanes/<lane>/` (`.mcap` slice, QC JSON, daemon log)
  3. Observed vs expected behavior and owning `lane:*` label

---

## 6. Merging lanes back to trunk (human-gated semantic conflict check)

Parallel lanes naturally diverge while in flight. Resolving conflicts when landing a lane back onto
`main` is the developer/integrator's responsibility—and **automatic agent approval is unsafe here**
because two lanes can touch *different* files (e.g., Lane A updates a shared `.proto`, validator, or
`templates/systemd/*.toml`; Lane B adds a new consumer assuming the old shape) and produce **zero
Git merge conflicts** while silently breaking trunk semantics.

Before merging any lane branch into `main`:

1. **Rebase onto current `main` and inspect intervening trunk commits** (`git log <base_sha>..main`)
   for contract, config-schema, template, or validator changes.
2. **Verify post-rebase** (`muon verify` across the lane's `[rw]` repos **and** affected downstream
   consumers).
3. **Human / independent semantic review**: require explicit owner sign-off (or a separate read-only
   reviewer session—never the authoring session) checking specifically for silent semantic drift and
   duplicated schemas before fast-forwarding/merging `main`.

