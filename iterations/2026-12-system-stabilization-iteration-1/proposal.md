# System Stabilization iteration 1: post-4-lane P0 remediation, Superbuild, subtractive unification & ratchet

Status: completed
Owner: project owner (human)
Affected repositories: `platform`, `contracts`, `backbone`, `gateway`, `core`, `daq`, `instrument`, `ui`
Requirements: `platform/docs/requirements/system_requirements.md`, `ADR-008`, `ADR-019`, `ADR-020`, `ADR-022..030`, `platform/docs/audits/2026-12-27-post-4lane-system-audit.md`

## Capabilities

| Capability | Repository | Playbook step | Stage (§4) |
|---|---|---|---|
| `Phase 0` Institutional Anti-Drift Ratchet, `muon-audit` & Workspace Cleanup | `platform` | 7 (merged to `main` @ `f3bba1f`) | controlled |
| `Phase 1` P0 Remediation, 7×24 Storage Stop-Bleed, OpenSpec Archive & Reliable Verification | all 8 repos | 7 (merged to `main`, Owner approved 2026-12-27) | controlled |
| `Phase 2` CMake Superbuild & 2-Lib Proto Consolidation (`Option 2A`, `ADR-031`) | all 8 repos | 7 (merged to `main`, Owner approved 2026-12-27) | controlled |
| `Phase 3A` Control-Plane Subtractive Unification (`InstrumentCore` + `InstrumentSdk` + `ADR-030` UI) | `platform`, `instrument`, `backbone`, `daq`, `ui` | 7 (merged to `main`, Owner approved 2026-12-27) | controlled |
| `Phase 3B` Science/Desktop Subtractive Unification (open-set `Muon::Observables`/`Muon::Io`, strip `DesktopEngine` shadow) | `platform`, `core`, `instrument`, `ui` | 7 (merged to `main`: `core:1f208c3`, `instrument:4d45909`, `ui:57fcff3`, Owner approved 2026-12-28) | controlled |

## Why

The 2026-12-27 post-4-lane full-system audit ([`2026-12-27-post-4lane-system-audit.md`](../../docs/audits/2026-12-27-post-4lane-system-audit.md)) verified **8 `P0` defects**, **16 `P1` items**, and **5 systemic process failures** caused by parallel lanes bypassing `engineering_process.md` rules (`openspec_bypass`, `strangler_incomplete`, `fake_data_shortcut`, `sanitizer_blindness`, `deploy_build_drift`). This serial 5-phase iteration fixes every verified defect in dependency order while converting every systemic lesson into machine-enforced invariants in [`tech_debt_ledger.yml`](../../docs/audits/tech_debt_ledger.yml) and `muon doctor` (`governance.py`).

## Scope

In scope:
- **Strictly serial progression:** `Phase 0 → Phase 1 → Phase 2 (2A) → Phase 3A → Phase 3B`; each phase uses its own shared task branch (`muon branch`), completes `T3` verification (`jw-x86-verify` remote `asan`/`tsan` where native C++ changes), generalizes lessons into `mechanized_as` entries in `tech_debt_ledger.yml`, and merges to `main` only after Owner approval.
- Reclaiming the 4 merged `.worktrees/*` (`32.7 GiB`) and `testdata/scratch/lanes/` (`10.0 GiB`) in Phase 0 while preserving Git branch references and `testdata/scratch/shentie_v2_replay`.

Out of scope:
- Simultaneous mixing of build-graph refactoring (Phase 2) with P0 behavioral fixes (Phase 1) or subtractive architecture removals (Phase 3A/3B).
- Any edits inside `legacy/*`, `archive/*`, `study/`, `testdata/golden/`, `testdata/muon500_calib/`, or `.muon/bench/credentials.env`.
- Monorepo consolidation (`Option 2B`, deferred unless single-team friction warrants revisiting after `Option 2A`).

## Decision requests

Classes and fields: skill `muon-domain-iteration`. Only the integrator edits this section.

| Id | Class | Capability | Decision | Recommendation | Evidence | If wrong | Confirms when | Lands in | Status |
|---|---|---|---|---|---|---|---|---|---|
| SS-1 | ask | Phase 1 | Execute Wave 1 (`8 P0` fixes, `7x24` eMMC stop-bleed, OpenSpec archive, `ok3568` fragment cleanup, `muon doctor` ratchet) before build refactoring or new features | Accept Wave 1 first | `2026-12-27-post-4lane-system-audit.md` | Unreliable TSan/deploy masks regressions during refactoring | Owner confirmation 2026-12-27 | `platform/docs/audits/tech_debt_ledger.yml` (Phase 1 closure) | landed — `fix/post-4lane-p0-stabilization` (`contracts:5cdef6d`, `backbone:821227f`, `core:bd14a5f`, `core:4527749`, `daq:3d00e38`, `daq:e9d0492`, `gateway:0ba9427`, `instrument:0ba3131`, `ui:1d8c1ba`, `platform:572ca26`, `platform:0b69ab7`) |
| SS-2 | ask | Phase 2 | Adopt `Option 2A`: keep separate Git repos, add `platform/cmake/superbuild/` (removing 6 configure-time `execute_process(--build)` blocks), and collapse 13 Proto `.so` targets into `ContractsEnvelope` + `ContractsProto` | Accept `Option 2A` via `ADR-031` (partial supersession of `ADR-020` §1) | `2026-12-27-post-4lane-system-audit.md` | Stale `.so` links & broken sanitizer propagation persist | Owner confirmation 2026-12-27; `ADR-031` drafted in Phase 2 | `platform/docs/adr/ADR-031_cmake_superbuild_and_proto_consolidation.md` | landed — `refactor/cmake-superbuild-contracts` (`ADR-031`; `contracts:38209aa`, `backbone:ab6fb76`, `core:f493a52`, `daq:f158890`, `gateway:3194e53`, `instrument:b8568a0`, `ui:838a0dd`) |
| SS-3 | ask | Phase 3A/3B | Retire `InstrumentCoordinator`, `StationPoller`, `InstrumentSdk` 2,014-LOC stub, `DesktopEngine` shadow physics/MC generator, and 1,372-LOC DIY Parquet/ROOT writers; unify on `InstrumentCore`, `DaqCore`, and `MuonCore` | Accept subtractive unification across Phase 3A & 3B | `2026-12-27-post-4lane-system-audit.md` | Dual state machines and fake-data shortcuts persist | Owner confirmation 2026-12-27 | `instrument/openspec/specs/`, `core/openspec/specs/`, `ui/openspec/specs/` | landed — Phase 3A (`backbone:b6ee1a2`, `daq:b7b75bb`, `instrument:42f60b7`, `ui:e32f2b9`, `platform:3af5e19`) & Phase 3B `refactor/desktop-muoncore-unification` (`core:ef1ca03`, `instrument:273d739`, `ui:ab2ea37`) |
| SS-4 | ask | Phase 0 | Formalize open, goal-driven `muon-audit` mechanism (`Mode A/B/C/D/X`), `platform/docs/audits/` archive, and machine-enforced `tech_debt_ledger.yml` experience-harvesting ratchet in `muon doctor` | Accept `muon-audit` + `engineering_process.md` §8 | Owner prompt 2026-12-27 | Audits remain trapped in ephemeral chat sessions and prose rules drift | Phase 0 branch verified | `platform/governance/engineering_process.md`, `platform/.agents/skills/muon-audit/SKILL.md`, `platform/docs/audits/` | landed — Phase 0 branch `docs/system-audit-and-governance-reset` |

## Delegation

None: the owner approves every phase gate (`merge to main`, `ADR-031`, OpenSpec archive, and branch/worktree deletions).

## Revisions

| Date | What changed | Affected artifacts | Approvals reopened |
|---|---|---|---|
| 2026-12-27 | Created master serial 5-phase stabilization iteration with machine-enforced institutionalization ratchet (`governance.py` + `tech_debt_ledger.yml`) | `platform/work/index.yml`, `platform/docs/audits/*`, `platform/tools/muon/src/muon_cli/governance.py`, `platform/.agents/skills/muon-audit/SKILL.md` | None |

## Risks and verification limits

- **Unmasked TSan races in Phase 1:** Removing `g_tsan_zmq_sync_anchor` (`TD-P0-07`) may surface real data races previously hidden across `backbone`/`instrument`/`daq`; budget extra `T3` remote TSan iteration on `jw-x86-verify` inside Phase 1.
- **Standalone single-repo builds in Phase 2:** `platform/cmake/superbuild/` must preserve `if(NOT TARGET Muon::...) find_package(...) endif()` in every component repo so standalone clones still pass `package_consumer` tests (`engineering_process.md` §6).
- **Hardware bench deferral:** Physical `OK3568-C` / `jw-muon-150test` bench checks run under explicit `muon wt lease` holds; do not touch `shentie-device-3` while under `maintenance` lease.
