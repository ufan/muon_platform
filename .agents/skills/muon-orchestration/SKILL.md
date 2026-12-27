---
name: muon-orchestration
description: >-
  Unified execution, verification-tier, circuit-breaker, subagent-briefing, and
  human-review handoff protocol shared across /boost (Solve-Verify Loop / SVL,
  Delegation Routine, DeepCoder, DeepInvestigator), /teamwork (Orchestrator,
  Worker, Verifier, Reviewer, Challenger), /swarm, /goal, and any multi-step
  subagent workflow in the muon workspace.
---

# Unified Multi-Agent & High-Rigor Execution (`muon-orchestration`)

This single shared protocol governs **`/boost`**, **`/teamwork`**, **`/swarm`**, **`/goal`**, and
subagent delegation (`invoke_subagent`, `run_workflow`) across the Muon workspace. Load and enforce
it at turn 1 of any orchestrated or high-rigor run.

## 1. Role-to-Tier Verification & Remote Offload Matrix

Never run full sanitizers or clean `/tmp` builds inside iterative coding or intermediate audit loops:

| Tier | Applies To (`/boost` / `/teamwork` / `/swarm`) | Mandatory Verification | Strictly Forbidden |
|---|---|---|---|
| **T1 — Inner Loop** | `/boost` `DeepCoder` implementation & SVL fixes; `/teamwork` Worker; `/swarm` author | Reuse persistent `build/dev` (`ccache` + `mold`) and run targeted `ctest --preset dev -R <regex>` | Wiping `build/`, building in `/tmp`, running `asan`/`tsan`, or running full cross-builds |
| **T2 — Round / Wave Audit** | `/boost` `DeepInvestigator` intermediate SVL checks; `/teamwork` Wave Verifier & Shard Reviewer | `muon verify <changed-repos>` (+ downstream repos only if contracts/public headers changed) + code/spec/diff audit *(Exception: if fixing a specific race/leak, run targeted `muon verify --remote --preset tsan\|asan --filter <regex> <repo>`)* | Full-suite local `build/asan` or `build/tsan` on intermediate SVL or review rounds |
| **T3 — Final Convergence Gate** | **Once** at final milestone sign-off (`/boost` final SVL gate; `/teamwork` final gate) | On-demand offload of `asan` & `tsan` to `jw-x86-verify` (`muon verify --remote --preset asan\|tsan <changed-and-downstream-repos>`) **when changes touch native C/C++ concurrency (threads, locks, atomics, reactors, async callbacks), zero-copy/pointer/memory lifetimes, SQLite/WAL or daemon lifecycle, or CMake build/sanitizer flags**; **skip** sanitizers (rely on `T2` `muon verify`) for pure `ui/web` TypeScript/CSS, docs/specs/ADRs, configs/templates, Python tooling, or concurrency-free glue changes. Run cross-target `muon target build` (`jw-ok3568-dev`) when native C++ product code, CMake/toolchains, or packaged web assets changed | Unbounded local laptop `asan`/`tsan` runs; running sanitizers blindly on non-C++/non-concurrency changes; re-running unchanged repos already clean at baseline |

## 2. Mandatory Subagent Dispatch Brief

Subagents (`DeepCoder`, `DeepInvestigator`, `Worker`, `Verifier`, `Reviewer`) only obey tier bounds
reliably when their prompt states the active tier explicitly. Every `invoke_subagent` prompt or
`send_message` continuation MUST include these 4 constraints:

1. **Active tier**: State `Tier: T1` / `T2` (iteration) or `Tier: T3` (final gate). Forbid `asan`/`tsan` in `T1`/`T2`; at `T3`, require `muon verify --remote --preset asan|tsan` on `jw-x86-verify` on-demand for native C/C++ concurrency, memory/pointer lifetimes, SQLite/WAL, daemon lifecycle, or CMake build/sanitizer flag changes (skip for pure `ui/web`, docs/specs, configs, Python tooling, or concurrency-free glue).
2. **Build reuse**: Reuse persistent `build/dev`; never wipe build directories or compile in `/tmp`.
3. **Isolation & leases**: Never edit `[ro]` worktrees, `legacy/`, or `.muon/bench/bench.yml`; acquire hardware/VM locks via `muon wt lease` (`.muon/bench/leases.yml`).
4. **Timeouts & reporting**: Set `NotificationTimeoutSeconds` (`1200–1800s`) on heavy commands and return plain-language module findings plus a bottom machine-evidence block.

## 3. Loop, Severity & Timeout Circuit Breakers

- **3–5 Round Cap (`/boost` SVL & `/teamwork` Adversarial Audits)**:
  - Cap automated `DeepCoder <-> DeepInvestigator` (SVL) and `Auditor <-> Fixer` loops at **3–5 rounds**.
  - **Severity filter**: Only **`P0`** (crash, memory error, data race, hardware/safety hazard, build/test break) and **`P1`** (spec/ADR/contract violation or wrong runtime/scientific output) may trigger a new remediation round. **`P2` / `LOW` / cosmetic / micro-refactor items** MUST be folded into an already-required `P0`/`P1` pass or listed as optional follow-ups — **never** spin a new SVL/audit round + rebuild cycle solely for `P2`/`LOW` findings.
  - If `P0`/`P1` items still fail to converge or oscillate after 3–5 rounds, **halt automatic looping** and escalate a concise decision table to the Owner.
- **20–30 Minute Stall Breaker**:
  - Every heavy build, sanitizer, cross-target, or bench command MUST set `NotificationTimeoutSeconds` (`20–30 min`).
  - On timeout or stall, immediately inspect workstation/server `uptime`, `free -h`, remote `run-job.sh status`, and `.muon/bench/leases.yml` to diagnose and recover — **never** wait blindly across hours or overnight.

## 4. Mandatory 5-Part Human-Readable Review Report (五段式《人类评阅报告》)

Every final delivery or sign-off pause addressed to the Owner (from `/boost`, `/teamwork`, `/swarm`,
or `/goal`, in the user's language) MUST use this 5-part executive format.

**Forbidden in main prose (Sections 1–4)**: internal orchestration chatter (`Executing Delegation Routine`,
`DeepCoder`, `DeepInvestigator`, `Sentinel`, `Cron`, `Shard`, subagent UUIDs), unexplained internal
task/finding codes (`S-3`, `M-R2.1`, `M1`, `[LOW-2]`, `R19-P2-5`), and raw hex/register dumps
without plain-language domain meaning.

1. **结论与待拍板事项 (Verdict & Decisions Needed)** — One-line readiness status (pass / conditional / blocked) plus 1–3 explicit decisions for the Owner.
2. **本次实质变更 / 审计结论 (Plain-Language Changes or Findings by Module)** — Grouped by functional or architectural module, explaining *what* changed (or was found) and *why* in human architect terms.
3. **验证看板 (Verification Scorecard)** — Compact table of functional, remote ASan/TSan (`jw-x86-verify`), cross-target (`ok3568`), and hardware bench checks, highlighting **real defects caught and fixed**.
4. **已知限制与剩余风险 (Known Limits & Residual Risks)** — Plain-language runtime impact of untested hardware, deferred `P2` items, or tracked third-party sanitizer suppressions.
5. **机器溯源附录 (Machine Provenance Appendix)** — Per-repo commit SHAs, low-level register/protocol telemetry, remote job unit names, and clickable `file://` log/artifact links collected strictly at the bottom.
