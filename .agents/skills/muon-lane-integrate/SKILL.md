---
name: muon-lane-integrate
description: >-
  Use whenever merging, rebasing, resolving conflicts, or integrating one or
  more `.worktrees/<lane>` or multi-repo task branches onto trunk. Enforces
  mechanical, cross-repo semantic, and architectural supersession consistency.
---

# Multi-Lane & Multi-Repo Trunk Integration

Act as **System Architect & Trunk Integrator** — never as a blind mechanical Git merger.
Across multi-repo lanes, a zero-conflict `git merge` can still silently break domain invariants,
cross-repo contracts, `[ro]` consumers, or newer architectural boundaries.

## 1. Pre-Flight Snapshot & Staging Isolation

1. **Live lane freeze**: Run `muon status` and `muon wt list`, confirm no builds or daemons are
   active inside candidate `.worktrees/<lane>/` directories, and verify `0` uncommitted edits in
   `[rw]` repositories. Record exact per-repo tip SHAs right before starting; never rely on an
   earlier snapshot.
2. **Branch DAG & conflict probe**: Compute `git merge-base` per repository across trunk and all
   candidate branches to distinguish **stacked lanes** (branched from another lane's intermediate
   commit) from **independent sibling lanes**, and run read-only `git merge-tree --write-tree`
   probes across all pairs.
3. **Isolated staging lane**: Never mutate trunk's active branch or source lanes directly during
   integration. Create a dedicated staging lane from `<trunk>/` (`muon wt create <staging-lane>
   <repos...> --branch <integration-branch>`) and integrate waves in topological dependency order
   (`platform/docs/architecture/repository_model.md`).
4. **Context-window discipline**: When integrating large multi-repo diffs, keep the coordinator
   focused on the dependency DAG and cross-cutting seam checklist; delegate deep seam synthesis and
   post-integration review to bounded subagents so raw diffs never dilute a single context window.

## 2. Three-Tier Conflict & Consistency Resolution

Diagnose every overlap — **including auto-merged files and untouched downstream consumer
repositories with zero textual Git conflicts** — across all three tiers:

### Tier 1 — Mechanical (Textual Git) Conflicts
- Choose `merge --no-ff` vs. `rebase` from the branch DAG: use topological `git merge --no-ff`
  waves when child lanes, multi-repo tags, or audit/spec records reference existing commit SHAs;
  rebase only independent leaf branches when linear history is appropriate.
- **Forbidden shortcuts**: NEVER resolve conflicts with whole-file `--ours`/`--theirs` or
  `git checkout <ref> -- <file>`; on stacked or overlapping branches, whole-file replacement
  silently reverts commits landed after the branch point. Merge at the symbol/function level.

### Tier 2 — Semantic Conflicts (Zero-Git-Conflict Silent Breakage)
Inspect overlapping auto-merged diffs (`git diff <merge-base>..<branch>`) and downstream consumer
repositories across six seam classes:
1. **Domain, physics & wire invariants**: Units, coordinate frames, bitmasks/sentinels, polarity,
   state-machine transitions, and numerical/timing bounds changed in producer repos vs. hardcoded
   assumptions in downstream logic, codecs, or tests.
2. **IDL, ABI & codegen parity**: Cross-repo schemas, wire field tags, optional-presence semantics,
   shared plugin C/C++ ABIs, ODR/include-order guards, and pregenerated codegen inventories.
3. **`[ro]` worktree boundary gaps**: Contracts or interfaces extended in a lane where a producer
   or consumer repository was `[ro]` — complete the missing producer/consumer wiring during
   integration so new contract fields or endpoints are live end-to-end rather than dead.
4. **Multi-layer config & validator parity**: Keep formal schemas, runtime config parsers, CLI
   validators, and deployment templates aligned on supported schema versions and security rules.
5. **Build graph, DAG quarantine & packaging**: Update target link-prohibition checks for split or
   renamed build targets, register new runtime fixtures/binaries in cross-target staging configs,
   and keep workspace rule files within `muon doctor` size limits.
6. **Local repository invariants**: Enforce every touched repository's local `AGENTS.md` and
   `SPEC.md` rules across the combined result.

### Tier 3 — Architectural Conflict & Supersession Consistency
- **Diagnose and build upon the latest architecture**: Establish the authoritative design from
  current/superseding ADRs, specs, and structural refactors across the participating lanes.
- **Supersede rather than accumulate**: When one lane built a capability against an internal
  structure that another lane refactored, keep the refactored architecture as the foundation,
  re-express the sibling capability cleanly on top of it, and delete predated helpers or duplicate
  code paths. Never weaken a newer abstraction merely to make an older diff compile.
- **Escalate unresolved design contradictions**: If two lanes introduce genuinely incompatible
  architectural contracts with no clear supersession in ADRs or specs, stop and present a concise
  decision request to the user instead of guessing.

## 3. Verification Gates & Human Sign-Off

Before advancing trunk to `<integration-branch>`:
1. **T1 Native & Governance Gate**: Run `muon verify` across all modified **and** downstream
   consumer repositories, strict spec validation where configured, `muon doctor`, and
   `muon agents sync --check`.
2. **T3 Milestone Sanitizer Gate**: Offload `asan` and `tsan` verification for merged native
   concurrency, IPC, memory-ownership, and plugin-boundary repositories to `jw-x86-verify` via
   `muon verify --remote --preset asan|tsan <repos...>` (`muon-verify`,
   `platform/governance/x86_64_remote_verify.md`).
3. **Cross-Target Gate**: When native product repositories change, run cross-target build and
   target verification via `muon-cross-target` (honoring `.muon/bench/leases.yml`).
4. **Independent Non-Author Review (`platform/governance/lanes.md` §6)**: Run a separate read-only
   reviewer agent over `git diff <trunk>..<integration-branch>` across every touched repository,
   checking specifically for Tier 2 semantic drift and Tier 3 leftover predated code. Cap
   adversarial audit-fix loops at 3–5 rounds before escalating unresolved items.
5. **Owner Gate**: Present the **5-part Human-Readable Review Report** (`muon-orchestration`,
   `platform/governance/engineering_process.md` §7) summarizing conclusion/decisions, plain-language
   module changes, verification scorecard & defects fixed, known limits/risks, and a bottom
   machine provenance appendix; fast-forward trunk and retire lanes (`muon wt rm`) only after
   explicit user confirmation.
