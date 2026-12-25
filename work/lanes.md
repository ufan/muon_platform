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
# UI/UX lane (writable ui/ and/or gateway/, isolated port 18080+ & /tmp/muon-<uid>-<hash>-ui-polish)
muon wt create ui-polish ui gateway --branch feat/ui-polish

# Science algorithm lane (writable core/)
muon wt create sci-tuning core --branch feat/sci-tuning

# Multi-repo feature lane with an explicit default base and a per-repo topic/SHA override
muon wt create tpc-wasa daq core --branch feat/tpc-wasa --base main --repo-base daq=feat/fx3-wip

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
   cloned product repos in trunk (not overridden via `--repo-base <repo>=<ref>`) to sit on one
   uniform named branch (e.g. `main`, or an active multi-repo integration branch), warns if trunk
   has uncommitted changes, and records `base_ref` + `base_sha` in `<lane>/.muon/lane.yml`. Explicit
   `--base <ref>` is resolved strictly across product repos (no silent fallback on typos; combine
   with repeatable `--repo-base <repo>=<ref>` for single-repo branches or SHAs, and symbolic
   `HEAD`/`@` refs are rejected). Lanes cannot check out `main` or trunk's active branch, so trunk
   is never locked out.
2. **Read-only (`[ro]`) integrity (Option A)**: Non-writable product repos keep `0644` tracked files
   in detached-HEAD `git worktree`s guarded by generated `## Active lane scope` instructions in
   `<lane>/AGENTS.md`, Claude/OpenCode edit-deny rules, a per-worktree refusing `pre-commit` hook
   (`core.hooksPath`), and pre/post `check_ro_integrity()` checks in `muon verify` and `muon doctor`.
   Trunk edits never leak into an active lane, and accidental agent edits inside a lane never touch trunk.
3. **Scoped, scrubbed verification**: Inside a lane, bare `muon verify` checks `[ro]` integrity
   before and after running verification only on `[rw]` repositories (`muon verify --all` or
   `muon verify <repo>` runs any repo), scrubs ambient `MUON_*` daemon/launcher variables so sourced
   `lane.env` never perturbs CTest, and exports `MUON_DATA_ROOT` when configured or present.
4. **Runtime & bench isolation (`.muon/lane.env`, `.muon/gateway.toml`, `.muon/bench`)**:
   - Trunk keeps the default `:8080` and `/tmp/muon_daq_*.ipc` endpoints.
   - Each lane auto-allocates a free port (`18080+`), user/workspace-scoped
     `MUON_IPC_DIR=/tmp/muon-<uid>-<ws_hash>-<lane>` (`0700`, cleaned on `muon wt rm` after probing
     for active listening sockets), `MUON_SCRATCH_DIR=<trunk>/testdata/scratch/lanes/<lane>` (with
     isolated `MUON_DB_DIR`, `MUON_WORK_DIR`, `MUON_DAQ_OUTPUT_DIR`), `MUON_GATEWAY_URL`,
     `MUON_REPLAY_SLAB`, `MUON_TELEM_TAP_HISTORY_RPC`, `MUON_WORKBENCH_REPLAY_{RPC,STATE}`, and a
     ready-to-run `.muon/gateway.toml` (auto-discovering `contracts` descriptors unless built
     lane-locally, and serving `ui/build/dev/web_dist`).
   - When `<trunk>/.muon/bench` exists, `<lane>/.muon/bench` symlinks to it so
     `source platform/templates/bench/load_bench_env.sh` works inside lanes without copying secrets.
   - All mutating `muon wt` operations serialize via `<trunk>/.muon/wt.lock` (`flock`) and atomic
     temp-file `os.replace` updates, making parallel `/swarm` lane creation race-free.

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

## 6. Merging lanes back to trunk (skill `muon-lane-integrate`)

Parallel lanes naturally diverge while in flight. Integrating one or more lanes back onto trunk
follows the **`muon-lane-integrate`** skill (`platform/.agents/skills/muon-lane-integrate/SKILL.md`),
treating the integrator as **System Architect** across three mandatory tiers:

1. **Tier 1 — Mechanical (Textual Git) Conflicts**: Stage integrations inside an isolated staging
   lane (`muon wt create`) in topological dependency order (`repository_model.md`). Choose
   `git merge --no-ff` vs. `rebase` from the branch DAG (preserving commit SHAs when stacked lanes
   or audit records reference them), and never resolve conflicts with whole-file `--ours`/`--theirs`
   or `git checkout <ref> -- <file>`.
2. **Tier 2 — Semantic Conflicts (Zero-Git-Conflict Silent Breakage)**: Audit overlapping
   auto-merged diffs and untouched downstream consumer repos for silent drift across domain/wire
   invariants, IDL/plugin-ABI/codegen parity, `[ro]` worktree boundary gaps, multi-layer
   schema/validator alignment, build/DAG-quarantine/target-staging rules, and local repo `AGENTS.md`
   constraints.
3. **Tier 3 — Architectural Conflict & Supersession Consistency**: Diagnose and build upon the
   latest architecture from current/superseding ADRs and structural refactors. When one lane built
   against an older internal structure that another lane refactored, port the capability cleanly
   onto the newer architecture and remove predated helpers or parallel paths—never downgrade a newer
   abstraction to make an older diff compile.
4. **Verification & Human-Gated Sign-Off**: Run `T1` (`muon verify` across modified and downstream
   repos, spec validation, `muon doctor`, `muon agents sync --check`), `T3` (`asan`/`tsan` on merged
   native concurrency/IPC/ABI repos), `muon-cross-target` when native product repos change, and an
   **independent non-author read-only semantic review** before fast-forwarding trunk with explicit
   owner approval.

