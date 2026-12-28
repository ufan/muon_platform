---
name: muon-session
description: Orient and hand off muon workspace sessions, including discussion, directed changes and assigned batch work, across AI tools and hosts.
---

# Session start and handoff

## Start

1. Read the workspace rules in `platform/AGENTS.md` and the scope protocol in
   `platform/work/README.md`. Follow the explicit user/coordinator assignment first. Otherwise use
   `platform/work/index.yml` for orientation; it is not a work queue or authorization to implement.
2. For assigned iteration work, read the linked proposal and relevant tasks, including `## Next`.
   For discussion or unrelated maintenance, read only relevant context; do not adopt an iteration.
   An unattended batch session without a bounded assignment reports that it is unassigned and stops.
3. Before mutations, run `muon status` and `muon doctor` (note active lanes, bench leases, and any
   `[--]` quarantined debt in `platform/docs/audits/tech_debt_ledger.yml` vs `[!!]` regressions).
   Inspect branch state as needed for read-only work. Do not fetch, switch, modify or remove other
   sessions' branches or `.worktrees/<lane>/` directories merely because they exist; retrieve a
   remote branch only when required by the assignment.
4. Skim the active entries in `platform/governance/decision_log.md`. For substantial work, briefly
   explain the scope and next action. Discussion can proceed directly to answering the user.

## During the session

- Respect the request's intent: discussion and backup do not authorize iteration implementation.
- Act within your assigned role. Never review or approve work you authored.
- Announce each additional repository changed. Use the same task branch name across changed repos.
- Concurrent writers use isolated worktrees/checkouts (`muon wt`, `platform/governance/lanes.md`); the index
  provides no claims or locks. Conventional single-session work in trunk remains first-class.
- Inside a lane (`.worktrees/<lane>/`): edit only `[rw]` repositories; never modify `[ro]` worktrees
  directly (promote first via `muon wt add-repo <lane> <repo>`), source `.muon/lane.env` /
  `.muon/gateway.toml` for local daemons, and acquire bench locks via `muon wt lease` before touching
  shared hardware (`shentie-device-3`, `ok3568-device-*`, `jw-ok3568-dev:bsp`, `jw-ok3568-dev:muon-cross`).
- Treat `.muon/bench/bench.yml` as **read-only static hardware inventory** (never write mutable
  `status:`/`lease:` keys into it — enforced by `muon doctor`). Manage all dynamic lane occupancy,
  `trunk` holds, and physical `maintenance` holds exclusively via `muon wt lease` / `release` / `list`
  (`.muon/bench/leases.yml`).
- **Modular bench deployments (`platform/governance/bench_workflow.md`)**: When deploying for bench
  bring-up or manual maneuvering, always deploy the **smallest slice matching the goal** via
  `muon bench deploy --profile <daq|daq-pipe|slowctrl|full>` into `~/muon-bench/` (never copy ad-hoc
  binaries into `/tmp` or deploy `full` for DAQ-only/single-domain tuning), and always end the reply
  with the 5-item **Bench Handoff Card** (Host & Path, Active Slice, Manual Control Commands,
  `benchctl diagnose`/`logs`, and `benchctl stop`).
- In `/swarm` sessions on this multi-repo workspace: always pass `workspace:"inherit"` (never
  `share`/`branch` at the workspace root); for concurrent writers on the same repository, create
  per-worker lanes with `muon wt create` under `.worktrees/` (`platform/governance/lanes.md` §4).
- Record agreed durable decisions in an ADR, or in `platform/governance/decision_log.md` if they pass its log
  test. A document edit with a clear commit message is the record for decisions that document captures.

## End

1. For changed repositories, run `muon verify <repo>` (skill `muon-verify`), inspect the scoped diff
   and commit only this session's changes, in the commit format of
   `governance/engineering_process.md` §4. No mandatory writes or commits for discussion alone.
2. Hand off to the destination specified by the assignment, according to your role (engineering
   process §7). Workers report task ID, commits, verification, blockers, proposed `show` decision requests
   and pending approvals; only the integrator updates shared summaries and the decision requests.
   For human-directed iteration work, keep its `tasks.md` `## Next` focused on pending actions,
   questions and hardware validation limits. Unrelated maintenance needs no iteration update.
3. Report what was verified and what was not. Push only with the user's confirmation.
4. Tool-specific memory is a cache, not the only durable record of decisions or implementation work.
5. **Orchestrated & high-rigor runs (`/teamwork`, `/boost` SVL, `/swarm`, `/goal`):** Load and enforce skill `muon-orchestration` (`engineering_process.md` §7) — inject T1/T2/T3 + remote-offload briefs into every subagent (`DeepCoder`, `DeepInvestigator`, `Worker`, `Verifier`), cap SVL/adversarial loops at **3–5 `P0`/`P1`-only rounds**, enforce **20–30 min** command timeouts, and deliver final Owner summaries in the **5-part Human-Readable Review Report** format.
