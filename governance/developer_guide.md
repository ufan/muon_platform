# Developer Guide

Status: current.

How to work in the muon platform workspace, for the human developer and for AI agents.
The rules behind it are in the [engineering process](engineering_process.md).
Procedures exist once, as skills in [`.agents/skills/`](../.agents/skills/). This guide links to them.

## 1. New host setup

Toolchain: git, Python ≥ 3.9, [uv](https://docs.astral.sh/uv/), CMake ≥ 3.20, a C++17 compiler.

`muon` has two parts:
- **launcher** (`muon-workspace`, installed once per host): finds the workspace you are in and runs
  *that workspace's* implementation;
- **implementation** (`platform/tools/muon`, pinned by each workspace's platform checkout): the real tool,
  run in its own uv environment. Never install it globally.

```sh
uv tool install vcs2l                       # provides `vcs`
uv tool install muon-workspace              # the launcher, from PyPI
muon ws init ~/src/muon_wkspc               # clones platform, then everything in platform/repos
cd ~/src/muon_wkspc && muon which           # launcher, workspace, implementation, data root
muon ws sync --legacy                       # optional: legacy references, cloned and locked
muon doctor
```

**Several workspaces on one host** are independent: each runs its own implementation, and has its own
settings in `<workspace>/.muon/workspace.yml` (not committed). To share the golden data instead of copying
it, run `muon ws init <dir> --data-root <existing>/testdata/golden`. `muon which` always tells you which
launcher, implementation and data root are in use. Outside any workspace, use `muon -C <dir> …`.

**Installing the launcher.** It is published on PyPI as `muon-workspace` and has no dependencies.
Upgrade it with `uv tool upgrade muon-workspace` when `muon doctor` says the workspace needs a newer one.
Releasing a new launcher version, and keeping it compatible with the implementation, is described in
[release_guide.md](release_guide.md).

**AI tool setup per host.** `muon agents sync` generates the Claude and OpenCode adapters. Antigravity
(`agy`) needs a one-time entry in `~/.gemini/antigravity-cli/settings.json` under `permissions.allow`:
`read_file(<workspace path>)` (and the same path via any symlink you use), plus `command(muon status)`.
Codex needs nothing extra. Start it at the workspace root when a task spans several repositories.

**OpenSpec** (behaviour specs and changes in component repositories, engineering process §4) needs
Node.js. Install the workspace version and turn telemetry off:

```sh
npm install -g @fission-ai/openspec@1.15.0
openspec config set telemetry.enabled false --allow-unknown
```

In each component repository with an `openspec/` folder, run `openspec init --tools <your tools>`
once per host; it generates the per-tool skills and `/opsx:*` commands (git-ignored). Upgrade on
purpose, not in passing: read the release notes, run `openspec update --dry-run`, then update this
version line.

**Golden test data** is local to each host and is not in git (ADR-011). Copy or move
`testdata/golden/` from another host (rsync), or set `data_root` in `.muon/workspace.yml`
(`MUON_DATA_ROOT` overrides it). `muon doctor` and `muon which` report where it looks.

**Bench facility & database credentials** are per-workspace and never committed. Store non-secret
bench topology in `<workspace>/.muon/bench/bench.yml` and live secrets in
`<workspace>/.muon/bench/credentials.env` (`chmod 700 .muon/bench`, `chmod 600 .muon/bench/*`),
and load them via `source platform/templates/bench/load_bench_env.sh` (which refuses broader
permissions). Templates and security rules live in [`platform/templates/bench/README.md`](../templates/bench/README.md).

**OK3568-C ARM64 cross-compilation & board verification** uses the daily Buildroot 2024.02 VM,
`platform/cmake/toolchains/ok3568-aarch64.cmake`, and the two-board split (development verification
vs. full system bench) recorded in `.muon/bench/bench.yml`. See [`ok3568_cross_compile.md`](ok3568_cross_compile.md).

## 2. Workspace layout

```text
muon_wkspc/            plain directory, no tool state
  .muon/               per-workspace local config (workspace.yml, bench/, wt.lock; never committed)
  .worktrees/<lane>/   opt-in multi-session & /swarm lane worktrees (muon wt; governance/lanes.md)
  AGENTS.md CLAUDE.md GEMINI.md   generated (muon agents sync)
  platform/  contracts/  backbone/  gateway/  core/  daq/  instrument/  ui/  testdata/  study/
  legacy/<dir>/        read-only legacy references (locked)
  archive/<dir>/       host-local old trees (not managed)
  local.repos          optional per-host overrides (never committed)
```

The repository list is `platform/repos/workspace.repos` and `platform/repos/legacy.repos`. See them with `muon list`.

## 3. Daily loop

Follow the [session skill](../.agents/skills/muon-session/SKILL.md) and
[work discovery/scope protocol](../work/README.md). Start from an explicit assignment or the
user's current request; the [work index](../work/index.yml) is orientation, not a global queue.
Discussion needs no writes. For changes, inspect workspace status, work within the assigned scope,
verify affected repositories and commit scoped changes. Hand off to the relevant task or integrator;
only iteration work updates that iteration's pending actions. Pushing needs the owner's confirmation.

Commands: `muon status`, `muon build [--preset dev|release|asan|tsan|workstation-full] [--test] [targets…]`,
`muon verify [--all] [repo…]`, `muon wt <create|add-repo|sync-ro|list|env|lease|release|rm> …`,
`muon station validate <config-dir> [--strict] [--json]`, `muon branch <name> <repo…>`, `muon ws sync [--update]`,
`muon freeze`, `muon doctor`, `muon testdata …`.

**Single-graph workspace Superbuild (`ADR-031`).** `muon build` drives the pure-CMake Superbuild in
`platform/cmake/superbuild/` (`build/superbuild/<preset>`) so all 7 native/web repos share one Ninja
graph (`< 1 s` zero-change rebuild) with uniform sanitizer/compiler flags. Standalone single-repo
builds remain first-class: `muon verify` stages upstream dependencies into the shared workspace
prefix `build/stage/<preset>` (no configure-time `_deps/` nested sub-builds) while preserving
`find_package(Muon... CONFIG REQUIRED)` and `WS-004` `package_consumer` relocation checks.

**Verification belongs to each repository.** Its `.muon/repo.yml` supplies a plain shell command;
the repository chooses the checks appropriate to its domain and current stage, and improves them as
implementation and evidence develop. `muon` runs that command unchanged from the selected checkout.
It prints the checkout path, branch, commit and dirty state, command and outcome. Exit zero means
the configured commands ran and succeeded, not that every requirement or hardware path was validated.
Missing repositories (`MISSING`) and absent commands (`NO-VERIFY`) make the result incomplete and
return nonzero (entries marked `verify_ignore: true`, such as `study/`, are skipped when running
workspace-wide `muon verify` with no arguments). Report the gap; do not add a placeholder passing command to hide it. Repositories and
task handoffs describe the current coverage and unperformed checks. A lightweight check can be valid
at an early stage; no fixed workspace-wide test suite or permanent verification implementation is required.

**Multi-session lanes (`muon wt`) and component worktrees.** For concurrent development tracks,
24 h bench soaks, or parallel `/swarm` workers touching the same repository, create an opt-in
workspace lane under `<trunk>/.worktrees/<lane>/` with `muon wt create` (launcher `>= 0.2.1`
auto-discovers lanes, `[rw]`/`[ro]` worktrees, and symlinked subdirectories; see
[`lanes.md`](lanes.md)). For a standalone single-repository linked Git worktree
outside `.worktrees/`, `muon` selects that checkout for its repository while refusing workspace-wide
mutations (`ws sync`, `agents sync`) and branch switches in other repositories.

`muon ws sync --update` only fast-forwards repositories that are clean and on their pinned branch.
It never rewrites your work.

## 4. Cross-repository changes

While prototyping (engineering process §5):
- Use the same branch name in each repository: `muon branch <topic> core platform`.
- Agents may edit any repository, but must **announce** every repository they touched outside their starting one.
- Contracts used only by core stay in core and change in the same commit as their consumer.
- System contracts (`WireFx3`, `.proto` IDLs, `system/*.schema.json`) live in `contracts/` (`ADR-019`, `ADR-020`); retained core-only scientific schemas live in `core/contracts/science/`. Record contract rationale in the contract's README (a `governance/decision_log.md` entry may point to it).
- Run `muon status` before pushing, so that no repository is left dirty or on an unexpected branch.

Behaviour that spans repositories is one OpenSpec change per repository, linked from the iteration
task; a change that depends on another says `Depends on: <repo>/<change>` and is archived after it.

## 5. Exploration → baseline → controlled

Each capability passes through three stages (engineering process §4):
1. **Exploration:** prototype freely to find out what is really needed; no gate.
2. **Baseline:** `/opsx:propose` the capability's first change. Its spec states what the prototype
   taught, its requirements cite the requirement IDs, its tasks end with verification. It may be
   applied (`/opsx:apply`, `muon verify`) on its task branch while approval is pending; the owner
   approves before it merges to `main` and before `/opsx:archive` (engineering process §4).
3. **Controlled:** every later behaviour change to that capability is an OpenSpec change. Refactors,
   tooling, docs and fixes that restore the spec are ordinary commits.

At the system level, decisions go to ADRs or `governance/decision_log.md`, plans to iterations, and
requirement or architecture changes are commits the owner approves. Notes (`docs/notes/`,
brainstorms) become baseline by restating their content in the owning document and turning the note
into a mapping record: skill `muon-promote`.

Domain iterations follow skill `muon-domain-iteration`. Legacy analysis follows skill `muon-legacy-archaeology`.

## 6. Snapshots and releases

Tool releases (the `muon-workspace` launcher): [release_guide.md](release_guide.md).

`muon freeze -o <file>` records exact SHAs of every repository (vcs2l format). Data products
record the core SHA and the conditions snapshot (system architecture §6). Instrument release BOMs start with
the first instrument release (engineering process §5).

## 7. Adding repositories

Skill `muon-new-project`. Apply the split test ([ADR-015](../docs/adr/ADR-015_repository_and_instrument_layering.md)): a new repository is justified only when
the toolchain, lifecycle or audience differs. Otherwise add a directory to an existing repository. Add the
repository to `platform/repos/workspace.repos`, and give it `.muon/repo.yml` and `AGENTS.md` (template:
`templates/project/`).

## 8. Legacy references

- `muon ws sync --legacy` clones the missing legacy references and locks all of them: the tree is read-only,
  pushes are disabled, and refusing hooks are installed. `muon legacy status` shows the lock state.
- **Never** edit, `chmod`, commit, push or build inside `legacy/` or `archive/`. To run legacy code,
  build out of tree in `$(muon legacy build-dir <name>)`.
- Adding a legacy reference: an entry in `platform/repos/legacy.repos` with
  `muon: {maturity: legacy, informs: [...]}`, and a row in [legacy_inventory.md](../docs/legacy_inventory.md).
  Trees without a remote go to `archive/` (host-local, not managed).

## 9. Working with AI agents

- **Rules:** each repository's `AGENTS.md` (short, always loaded) plus `platform/AGENTS.md`, and
  skills loaded on demand. `CLAUDE.md`/`GEMINI.md` are shims. `muon agents sync` regenerates the
  shims, skill links and tool adapters; `muon agents adapters` lists the per-tool status. Each
  repository's `AGENTS.md` starts with a read-first block because Codex and Antigravity (agy) do not
  load `platform/AGENTS.md` from outside the git root; agy also needs `read_file(<workspace>)` and
  `command(muon status)` in its host settings (`muon doctor` checks the first).
- **Adapter checks:** generated Claude and OpenCode settings cover both workspace-root and development
  repository sessions, including configured golden-data paths before they exist. Synchronization
  preserves user-written Claude rules and custom OpenCode files. `muon agents sync --check` reports
  missing repository instructions/shims and custom OpenCode configurations missing required entries;
  merge those entries manually. `muon doctor` includes the details. These checks inspect configuration
  files; client behavior and host permissions still need the fresh-session check below.
- **Keep the rules lean.** `muon doctor` checks the size limits. Put details in skills or docs.
- **One fact, one home.** Decisions go in an ADR or the document they change, or in `governance/decision_log.md` if they pass its log test (product entries land in their home, engineering process §4) (folded entries move to `governance/decision_log/<year>.md`); behaviour specs and changes in each component repository's `openspec/`, iteration plans in their task records, pending iteration actions in `tasks.md` `## Next`, and worker results in their assigned handoff (see the work scope protocol).
  Tool memories are caches only.
- **Parallel agents:** isolate concurrent writers in separate worktrees/checkouts; assign bounded
  task scopes, a role each and an integrator (agent roles: engineering process §7; work scope protocol).
- **Review diffs, not prose.** Agents propose; you merge. Agents never push, create remotes or
  delete branches without your confirmation.
- **Fresh-session check:** occasionally start a new session (in each AI tool you use) with a small task in
  `core/`. It should follow the session protocol and verify before finishing.

## 10. Hardening

When a hardening trigger in [engineering process §5](engineering_process.md#5-staged-rigor) fires (second domain, first release, second developer, …), add the
listed mechanism and record it in `governance/decision_log.md`.
