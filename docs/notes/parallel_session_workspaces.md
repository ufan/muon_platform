# Isolated workspaces for parallel human and agent sessions

Status: proposed (design input, not an approved design or implementation assignment).

Date: 2026-10-27. Summarizes the owner discussion following the agent-support review and
commit `4e86f03`. Candidate-tool evidence is a documentation and selected-source review;
no candidate was installed, benchmarked or validated against Muon. Recheck versions and behavior
before adoption. Promote approved content into its owning process/specification documents through
`muon-promote`; do not treat this note as a new approval, delegation or execution policy.

## 1. Problem and intended outcome

Several conversations can use the same filesystem checkout, whether operated by one human,
different humans or different agents. Creating a branch in that checkout changes the branch for
every session using it. A clean working tree does not show that the checkout is unoccupied.

The immediate incident was an execution failure: the existing [work protocol](../../work/README.md)
and [session skill](../../.agents/skills/muon-session/SKILL.md) already required separate worktrees
for concurrent writers. While addressing agent support, a session instead switched the shared
checkout to a new branch. The tooling improvements in `4e86f03` do not establish session ownership
or prevent arbitrary tools from modifying a shared primary checkout.

Validation while preparing this note found another existing limitation at `4e86f03`: running
`muon verify platform` from a linked platform worktree fails the workspace-initialization fixtures
(27 failures, 2 passes in the implementation suite; the launcher suite is not reached). Initialization
constructs `Workspace(topdir=<new target>)` while its default start directory remains the caller's
linked worktree; the worktree-membership guard then rejects that unrelated new target. Treat this
as a known implementation gap, not evidence against worktree isolation or a reason to return to
shared writing. Verify target-workspace initialization separately from binding commands to the
current attempt in the future implementation. No tooling code is changed by this note.

The proposed outcome is an agent-native default: establish isolation before writing, make the
actual execution location explicit, preserve work across pauses, and hand off commits for deliberate
integration. Agent-native means agents can follow the workflow with ordinary tools and inspectable
results; it does not mean autonomous scheduling, review, approval or merging.

This note concerns local development isolation. It does not introduce a queue, distributed lock,
lease service, session database or custom orchestrator. The broader
[coordination-tool research](agent_coordination_options.md) remains relevant if those needs arise.

## 2. Unit of isolation and ownership

The unit is a **writing attempt**: one designated writer, an authorized task scope, and a set of
dedicated worktrees/checkouts. An attempt may span conversations; a conversation may discuss several
tasks. A conversation ending does not release or delete its worktrees.

| Work | Proposed arrangement |
|---|---|
| Discussion and inspection without writes | Existing checkout can be used read-only; no worktree or session-file creation required |
| Small, bounded and coordinated edits, such as an additive design note | Existing checkout can be used on its unchanged branch when files do not overlap and staging/committing is coordinated |
| Single-repository implementation | Fresh Git worktree and unique attempt branch, or an explicitly assigned dedicated checkout |
| Cross-repository implementation | One session directory containing dedicated worktrees/checkouts for every writable repository |
| Review that generates build/test outputs | Dedicated review checkout, normally pinned to the submitted commit |
| Changes to shared Git administration | Separate clone when worktree-level isolation is insufficient |

Owner clarification for the design: a dedicated worktree is not mandatory for every write. Scope
reduces file-conflict risk but does not establish ownership or remove the shared branch/index risk.
Independent concurrent implementation, uncertain ownership or overlapping writes should use isolation;
a small coordinated edit must not switch another session's checkout to a new branch.

Independent concurrent writing sessions do not share a worktree. Use the same branch name across
repositories within an attempt, but distinct attempt branches between concurrent writers. Existing
worktree discovery is not permission to reuse it. A later session resumes an existing attempt only
after an explicit handoff establishes that its previous writer has stopped. Otherwise create a new
attempt from the chosen committed state.

An assignment/handoff identifies the task and role, host and absolute checkout paths, repository
identities, branches, baseline commits, allowed writes and result destination. These facts can live
in the existing assignment/handoff; they do not require a competing task-status store. If a runtime
is adopted, let it own runtime/session state while scientific plans, decisions and approvals keep
their existing homes.

## 3. Read-to-write transition

Session startup establishes the boundary; it need not allocate a worktree immediately.

1. Infer the authorized scope from the request. Discussion/review alone does not authorize fixes.
2. Before the first edit, in-place branch change, build or other command producing mutable task
   outputs, establish the assigned workspace: an isolated worktree for independent implementation,
   or the explicitly coordinated existing-checkout arrangement in section 2. Do not switch the source
   checkout to create the task branch. Worktree registration in shared Git metadata is an intentional
   preparation step.
3. Report the selected paths, branches and committed baselines. Do not stash, move or silently copy
   another session's uncommitted changes. If the task depends on them, coordinate with their owner.
4. Bind subsequent file tools, shell commands, builds, verification and commits to those paths.
   Merely changing directory in one shell does not relocate an agent client's workspace context,
   writable roots, other tools or background processes.

For a request that becomes implementation during discussion, continue in the same conversation
only if the client can reliably bind subsequent operations to the new workspace. Otherwise hand
the task/context to a writing session launched there. A read-only session that never crosses this
boundary incurs no checkout setup or repository handoff requirement.

Before guarded mutations/commits, compare the checkout and branch with the assignment; report
unexpected revision changes and update the expected revision after the attempt's own commits.
These are drift checks, not ownership proofs: another writer can edit files without changing HEAD.
CLI checks also cannot prevent direct shell/editor access. Use client filesystem restrictions where
available, and state when protection is procedural rather than enforced.

## 4. Lifecycle, resumption and cleanup

The states below describe responsibilities, not a proposed runtime state-machine implementation.

| State | Meaning | Retention |
|---|---|---|
| Prepared | Workspace created and assigned | Reserved for this attempt |
| Active | Designated writer is working | Other writers use separate workspaces |
| Paused | Work stopped; dependencies or unfinished work remain | Preserve worktree and resume information |
| Submitted | Commits and evidence handed off | Preserve pending review/integration |
| Released | Writer stopped; owner/integrator accepts the handoff | Eligible for deliberate cleanup |
| Removed | Required work/artifacts preserved and removal authorized | Directory removed; branch retention decided separately |

Do not infer release from an exited chat/process, passing tests, a clean tree or elapsed time.
A crash leaves potentially recoverable work, not an automatically available checkout. Do not
automatically steal ownership or remove stale-looking worktrees.

Before cleanup, account for commits and unfinished changes; preserve needed untracked **and ignored**
reports, logs or captures; establish that no process still uses the directory; and obtain the
authorization required by existing destructive-operation rules. Keep worktree removal separate
from branch deletion. Periodically present cleanup candidates for inspection rather than retaining
everything indefinitely or deleting automatically on session exit.

Git's [worktree documentation](https://git-scm.com/docs/git-worktree) describes separate working
files, indexes and HEADs with shared repository objects and some administration. Its worktree lock
protects against pruning/moving/removal; it is not an exclusive-writer lock. The ordinary same-branch
checkout safeguard does not prevent two processes entering the same worktree.

## 5. Shared resources and verification

Worktree isolation is necessary but not sufficient. Each attempt needs its own mutable build and
generated-output directories. Language servers, browsers, services, fixed ports, databases and
hardware devices can still collide. Shared Git configuration, hooks and branch references also
need appropriate authority. Hardware access requires explicit coordination beyond filesystem isolation.

Keep raw/golden data and legacy references shared read-only. Do not duplicate large datasets or
symlink writable outputs into another attempt. Share dependency/compiler caches only where their
supported access model permits concurrent use; do not assume a shared mutable environment is safe.

Verification remains the responsibility of each repository. Its command and coverage evolve with
domain and maturity. The workspace layer selects and reports the actual checkout/revision/command
and reports incomplete execution honestly; it does not prescribe a universal test suite, interpret
a successful command as full acceptance, or require a permanent verification implementation at startup.
Handoffs state what ran, current coverage and limitations, including hardware checks not performed.

For a 16-core home desktop, worktrees share Git history and need no resident Git service per
worktree; checked-out files, environments and build products still consume storage. The practical
limits are agent/client RAM, compiler jobs, indexing, disk throughput, model/API capacity and hardware
access. Allow many retained/lightly active workspaces while limiting expensive concurrent jobs.
Two builds with four jobs each is an illustrative starting budget, not a measured capacity claim.
Measure memory, swapping, disk pressure and responsiveness before increasing concurrency.
[CMake concurrency controls](https://cmake.org/cmake/help/latest/envvar/CMAKE_BUILD_PARALLEL_LEVEL.html)
are one repository-level mechanism; they are not a workspace-wide resource scheduler.

## 6. Open-source candidates

All assessments below are proposed fit judgments, not adoption decisions. Community visibility
does not establish correctness; candidate lifecycle and permission behavior needs a disposable pilot.
The research intentionally focuses on workspace management before broader orchestration.

| Candidate | Documented model and license | Muon fit and caveats |
|---|---|---|
| [Git worktree](https://git-scm.com/docs/git-worktree) | Native creation/list/removal, independent checkout/index/HEAD; shared Git storage | Lowest-dependency baseline. Assignment, launch location, handoff and cleanup discipline remain ours. No session ownership or resource isolation. |
| [Worktrunk](https://github.com/max-sixty/worktrunk) | MIT OR Apache-2.0. Branch-addressed worktrees, agent integration, hooks, activity markers and cleanup | Strong interactive candidate. Entering an existing branch can reuse its worktree, so use unique attempt branches. Removal can delete integrated branches by default: retain branches unless authorized. Activity markers can become stale and are not ownership locks. [Switch](https://worktrunk.dev/switch/), [remove](https://worktrunk.dev/remove/), [integration](https://worktrunk.dev/claude-code/). |
| [CodeRabbit Git Worktree Runner (gtr)](https://github.com/coderabbitai/git-worktree-runner) | Apache-2.0. Repository-scoped CLI with machine-readable creation/path output, command execution and agent launch support | Closest minimal CLI fit. Its agent guidance requires explicit cleanup authorization. Creation may fetch, copy configured files and run trusted hooks; disable unwanted side effects in the pilot. It does not itself assemble a coordinated multi-repository workspace. [Agent lifecycle](https://github.com/coderabbitai/git-worktree-runner/blob/main/docs/agent-usage.md), [repository scope](https://github.com/coderabbitai/git-worktree-runner/blob/main/docs/advanced-usage.md#repository-scoping). |
| [Claude Squad](https://github.com/smtg-ai/claude-squad) | AGPL-3.0. Multiple agent CLIs, tmux sessions and per-task worktrees, with pause/resume controls | Candidate for managing interactive sessions. Cleanup source contains forced worktree removal and deletion of newly created branches; inspect calling controls against Muon approvals before adoption. [README](https://github.com/smtg-ai/claude-squad#usage), [cleanup source](https://github.com/smtg-ai/claude-squad/blob/main/session/git/worktree_ops.go). |
| [Agent Deck](https://github.com/asheshgoplani/agent-deck) | MIT. Session manager with worktrees, conversation forking, archive/restore and optional sandboxing | Useful when persistent session management is needed. Archive preserves the worktree; finish combines merge/removal/session deletion and needs Muon-specific authority controls. Forking can copy uncommitted parent state, so configure deliberately. [Worktrees](https://github.com/asheshgoplani/agent-deck#git-worktrees), [archive](https://github.com/asheshgoplani/agent-deck#archive-sessions). |
| [Agent Orchestrator / Orchestrator.inc](https://github.com/OrchestratorInc/agent-orchestrator) | Apache-2.0. Managed worker sessions/worktrees, durable runtime state and broader planning/review/CI workflows | Candidate for sustained autonomous teams. Documents multi-repository workspaces, separate runtime termination and cleanup, and dirty-worktree retention. Muon manifest integration and approval boundaries remain unvalidated. [Workspaces](https://docs.orchestrator.inc/plugins/workspaces/worktree/), [parallel sessions](https://docs.orchestrator.inc/guides/parallel-issues/). |

Integration capabilities vary by client. At the research date, Worktrunk documents automatic
worktree-lifecycle hook integration for Claude Code and OpenCode, while other supported clients
use explicit worktree commands. Do not assume a plugin relocates an already-running session or
that an external session manager can control every client used in this workspace.

## 7. Proposed integration path

1. **Demonstrate the operating rule.** Use ordinary Git in disposable repositories to exercise
   read-only discussion, isolated implementation, handoff and explicit cleanup. Strengthen the
   existing session skill's read-to-write boundary after approval; other documents link to it.
2. **Pilot existing mechanics.** Compare gtr and Worktrunk first. Keep a plain-Git fallback.
   Start with setup hooks, automatic copying and network side effects disabled where supported;
   never let an agent grant trust to repository hooks on the owner's behalf. Record exact versions,
   licenses, dependencies and supported host/client combinations, including Linux ARM64 if needed.
3. **Keep Muon integration thin.** The selected tool owns workspace creation/discovery/removal;
   existing assignments and handoffs identify scope and results. Muon resolves verification and
   scoped operations to the assigned checkout, preserves immutable references, and exposes precise
   failures. Do not create a second worktree database or duplicate tool-owned session state.
4. **Exercise cross-repository work.** Preserve the expected workspace layout with explicitly
   assigned writable repositories and read-only references. Never silently fall back to an original
   sibling checkout for mutation. Check repository identity, baseline and tool implementation paths.
   Git operations across repositories are not atomic; partial setup needs a visible recoverable
   result, not forced rollback that might destroy work.
5. **Adopt narrowly, then reassess.** Adopt only after the pilot demonstrates the needed behavior.
   Consider Agent Deck/Claude Squad if session persistence/navigation is the gap, and Agent
   Orchestrator if coordination becomes necessary. Evaluate broader candidates in the existing
   research before implementing a scheduler or ownership service in Muon.

Workspace-root adapter regeneration, source-workspace updates and integration happen in a
designated maintenance/integration context. Workers report these needs rather than modifying
another session's environment. The current owner gates for push, merge, destructive cleanup and
scientific changes remain in force. Review stays human-directed under the current decision log;
this proposal introduces neither reviewer delegation nor autonomous integration.

## 8. Pilot acceptance evidence

Use harmless tasks; record commands, selected paths/revisions, observations and failures.

### Host clients and owner authorization

On 2026-10-27 the owner reported that **Codex, Claude Code, agy CLI and OpenCode** are available
on this host and explicitly authorized their use for pilot testing the parallel-session
implementation. A future pilot session may select and use these existing clients without requesting
that authorization again. Record the actual executable versions and capabilities when the pilot runs;
host availability is owner-reported here, not a successful integration test.

This authorization is distinct from approval of the eventual design. Existing scope, immutable-data
protections and owner approval gates continue to apply. No client pilot was launched while adding
this record.

### Acceptance checks

- A discussion-only session creates no workspace and changes no source branch/files.
- A small coordinated documentation edit can use an existing checkout without switching its branch
  or mixing staged changes with another writer; a fresh worktree is not required merely because it writes.
- Two writers edit/build/verify/commit independently; original checkout branch, HEAD, index and
  files stay unchanged apart from deliberate Git worktree registration metadata.
- Verification uses each assigned checkout and its current repository-owned command. Missing
  execution is reported; a passing command does not imply coverage beyond what it implements.
- A mid-conversation implementation request either reliably rebinds all relevant tools or hands
  off to a writing session launched in isolation; a shell-only directory change is insufficient.
- Repeated task names cannot silently put concurrent writers into the same worktree. Unexpected
  branch/checkout drift stops guarded mutations rather than automatically repairing shared state.
- Pausing, client restart and simulated crash preserve work. Resume requires explicit ownership
  handoff; no timeout automatically steals a workspace or triggers deletion.
- Cleanup preserves needed commits and tracked/untracked/ignored artifacts, checks running
  processes, separates branch deletion, and requires the authorized destructive scope.
- A platform-plus-core attempt keeps every writable repository isolated. Partial setup is
  recoverable; original sibling checkouts and workspace-root adapters are not mutated by workers.
- Immutable data/legacy references remain protected. Setup hooks, generated instructions and
  shared caches are inspected; branch/push/merge defaults do not bypass Muon authority.
- Several retained sessions and concurrent bounded builds remain usable on the target desktop;
  measure RAM, disk, compiler concurrency and cleanup cost rather than promising a session count.

## 9. Questions for the official design

- Which actual agent clients support reliable workspace binding and write restrictions, and which
  need an external launch/handoff boundary?
- Which pilot tool best fits normal human-directed work without unnecessary runtime infrastructure?
- What minimal multi-repository layout and read-only reference arrangement should Muon support?
- Where should maintenance authority and restart handoffs be expressed in existing assignments?
- How should cleanup candidates, artifact retention and resource budgets be presented to the owner?
- What evidence would justify stronger ownership enforcement or a full coordination runtime later?

Approved answers should land in the session skill, work protocol, developer guide and relevant tool
specification/implementation, with a scoped verification plan. This note remains design input until
that promotion happens.

## 10. Preparation checks

Prepared in a separate platform worktree on `docs/session-isolation-note`, based on `4e86f03`.
The original checkout remained clean on `muon/agent-support-reliability` at `4e86f03`; its branch
and files were not switched or edited. Only this note and the documentation index changed.

Local Markdown link paths and whitespace checks passed. The configured `muon verify platform`
command passed all 38 tests from a separate ordinary clone of the same code revision, using
existing environments without dependency synchronization (`UV_NO_SYNC=1`). Running
that command directly in the linked worktree exposed the existing initialization-context failure
described in section 1. Candidate tools, hardware access and client permission enforcement were
not exercised. This is evidence about preparation, not acceptance of the proposed design.
