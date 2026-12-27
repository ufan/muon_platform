---
name: muon-verify
description: Use before claiming any task in the muon workspace is done. Runs muon verify for the affected repositories and checks the definition of done.
---

# Verify

1. Run `muon verify <repo…>` for every repository you changed and read the full output. In a plain clone
   without the tool, run the `verify` command from the repository's `.muon/repo.yml`.
2. A missing checkout or `verify` command is incomplete verification (nonzero exit), not a pass.
   Report the gap. Each repository owns and evolves its command for its domain and stage; assess
   what it currently covers and report checks not run (developer guide §3). Do not create a dummy
   passing command or assume one command provides permanent or complete verification.
3. Check the definition of done:
   - tests that cover the change name the requirement IDs (CTest labels, test names);
   - `SPEC.md` or the docs describe the behaviour;
   - contract changes are in `core/contracts/` (or `contracts/` after extraction), not copied;
   - `muon agents sync --check` passes if rules, skills or repos files changed;
   - `muon doctor` passes with zero `[!!]` errors (and any closed `docs/audits/tech_debt_ledger.yml` item records `resolved_commit` + `mechanized_as` so systemic lessons graduate into reusable checks rather than bare hotfixes);
   - `muon legacy status` shows every legacy reference as LOCKED;
   - `muon status` shows no unexpected dirty repository or branch.
4. Report faithfully: what passed, what was skipped, and which hardware validation was not performed.

## Tiered Build & Sanitizer Discipline (`/boost`, `/teamwork`, `/swarm`, Lanes)

Shared across all multi-agent and high-rigor workflows (see `muon-orchestration` for subagent dispatch briefs, 3–5 round `P0`/`P1` SVL/audit circuit breakers, and the 5-part human review report):

- **T1 — Worker inner loop:** Reuse persistent `build/dev` with `ccache` (enabled by `MuonCompileOptions.cmake`) and run targeted tests (`ctest --preset dev -R <id>`). Do not wipe build directories unnecessarily.
- **T2 — Worker handoff / lane merge:** Run `muon verify <changed-repos>` (incremental `dev` preset + parallel `ctest`). Include downstream repos only when contracts or public APIs changed. Do **not** create `build/asan` or `build/tsan` inside temporary worker worktrees.
- **T3 — Milestone / final audit gates (on-demand for native C++ concurrency/memory/build changes):** Offload `asan` and `tsan` to the dedicated `jw-x86-verify` KVM VM via `muon verify --remote --preset asan <changed-and-downstream-repos>` and `muon verify --remote --preset tsan <changed-and-downstream-repos>` (`platform/governance/x86_64_remote_verify.md`), reusing remote persistent `build/{asan,tsan}` and shared `ccache`. Run `asan`/`tsan` **on-demand when changes touch native C/C++ concurrency (threads, locks, atomics, reactors, async callbacks), zero-copy/pointer/memory lifetimes, SQLite/WAL or daemon lifecycle, or CMake build/sanitizer flags**; **skip** `asan`/`tsan` (relying on `T2` `muon verify`) for pure `ui/web` TypeScript/CSS, docs/specs/ADRs, configs/templates, Python tooling, or concurrency-free glue changes. Scope strictly to changed repos and affected downstream consumers. Pass `--no-suppressions` for raw third-party audits. If forced to run locally, keep parallelism bounded (local `muon verify` auto-throttles via `MemAvailable` + `nice/ionice`). Always set explicit progress timeouts (`20–30 min` `NotificationTimeoutSeconds`) on heavy build/test jobs and inspect `free -h`/`uptime` immediately on stall—never wait blindly overnight.
