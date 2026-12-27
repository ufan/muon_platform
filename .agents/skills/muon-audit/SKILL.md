---
name: muon-audit
description: Goal-driven, open-ended system and multi-repo audit mechanism for the Muon platform. Routes each audit intent (periodic zero-debt health check, zero-base creative architecture critique, deep forensic bug probe, pre-release FMEA red-team, or custom hybrid Mode X) to the best Antigravity orchestration tool while persisting reports, ledger items, and mechanized anti-regression ratchets in platform/docs/audits/.
---

# Open System Audit & Institutionalization Ratchet (`muon-audit`)

Read-only audits and exploratory architecture critiques MUST never be forced into a rigid
compliance-only checklist. This skill fixes only the **durable memory & anti-drift spine**
(`platform/docs/audits/` + `tech_debt_ledger.yml` + 5-part human report) while keeping the
**cognitive posture and orchestration engine** open and goal-driven.

## Step 0 — Intent Routing (Open Spectrum, Never Restrictive)

Classify the Owner's question before launching agents; mix modes or define `Mode X` whenever a
question spans intents:

| Mode | Goal & Posture | Recommended AGY Engine |
|---|---|---|
| **`Mode A` — Panoramic Zero-Debt Check** | Periodic or post-merge health & cross-repo seam reconciliation across systems, subsystems, UX, DX, and 7×24 ops | `run_workflow` with [`platform/tools/audit/panoramic_audit_workflow.py`](../../../tools/audit/panoramic_audit_workflow.py) (~10–20 min, parallel read-only lenses) |
| **`Mode B` — First-Principles Architecture Critique** | Exploratory/creative redesign; explicitly **unbound from existing ADRs and code framing** to challenge over-engineering, granularity, or module boundaries | `/swarm` interactive dialectic debate (Challenger vs. Pragmatist vs. UX) or `/grill-me`, plus `tech-stack-evaluation` when surveying standards |
| **`Mode C` — Deep Forensic Bug Probe** | Root-causing subtle cross-process races, leaks, clock drift, physics discrepancies, or hardware anomalies with falsifiable hypotheses | `/boost` SVL (`muon-orchestration`: 3–5 round cap + `jw-x86-verify` remote `asan`/`tsan` + scratch probes in `testdata/scratch/`) |
| **`Mode D` — Pre-Release / Cutover Red-Team FMEA** | Fault-injection analysis before hardware deployment (disconnects, full disk, restart, privilege escalation, power cut) | `run_workflow` FMEA matrix + `muon-cross-target` / leased bench checks |
| **`Mode X` — Open / Hybrid Custom Mode** | Any future audit need not covered above (e.g., algorithm physics benchmark, licensing/SBOM, supplier readiness) | Compose `subagent`, `run_workflow`, `/swarm`, or `/boost` freely to fit the goal |

## Shared Rules

1. **Live code & empirical truth first:** Inspect live trunk (`main`) or the assigned target
   branch — never repeat claims from old docs or prior audit reports without verifying exact
   line numbers or running an isolated reproducer.
2. **Never mutate product code during an audit** (except scratch reproducers under
   `testdata/scratch/` for `Mode C` / `Mode D`).
3. **Reuse `muon-orchestration`:** Enforce `T1/T2/T3` offload, `NotificationTimeoutSeconds`, and
   circuit breakers when running subagents or workflows.

## Step 5 — Persistence, 5-Part Report & Institutionalization Ratchet

Every substantial audit concludes by:

1. **Archiving durable memory in Git** (never leave findings trapped in chat/brain folders):
   - Write `platform/docs/audits/YYYY-MM-DD-<slug>.md` (with repo-relative links, no local UUIDs).
   - Register actionable `P0`/`P1`/`ARCH` findings in `platform/docs/audits/tech_debt_ledger.yml`
     with their `failure_class` and target remediation phase.
2. **Delivering the mandatory 5-part Chinese Human-Readable Review Report** (`muon-orchestration` §4).
3. **Feeding the Institutionalization Ratchet:** Whenever a finding represents a repeatable *class*
   of failure (not just a typo), propose (and upon fix, land) a programmatic invariant in
   `platform/tools/muon/src/muon_cli/governance.py`, a CMake link/target check, a schema negative
   test, or an OpenSpec gate, recording `mechanized_as` when closing the item in
   `tech_debt_ledger.yml` (`INV-GOV-04`).
