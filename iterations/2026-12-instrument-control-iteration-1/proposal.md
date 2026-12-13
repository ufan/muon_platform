# Instrument Control iteration 1: unified control model, recipes, authority & MVI client

Status: active
Owner: project owner (human)
Affected repositories: `platform`, `contracts`, `backbone`, `gateway`, `core`, `daq`, `instrument`, `ui` (task branch `feat/instrument-control-v2`)
Requirements: `platform/docs/requirements/system_requirements.md` (§3–§6), `instrument:FR-001`..`instrument:FR-009`, `daq:FR-001`, `ui:FR-001`..`ui:FR-002`, `ui:FR-004`..`ui:FR-009`, `ui:FR-011`..`ui:FR-012`

## Capabilities

| Capability | Repository | Playbook step | Stage (§4) |
|---|---|---|---|
| Pre-M2 Safety & Backend-Authoritative UI Hotfix (M0) | `instrument`, `ui` | 7 (verified live on `shentie-device-3`) | controlled (M0 complete) |
| Governance, ADRs, Golden Trace & Tech-Stack Evaluation (M1) | `platform`, `instrument`, `ui` | 3 (approved at M1 gate 2026-12-14) | baseline complete |
| Contracts v2 & Action Catalog (`contracts-v2`, M2) | `contracts`, `backbone`, `daq`, `gateway`, `instrument`, `ui` | 3 (in progress) | delta in progress |
| `Muon::InstrumentCore`, Policy Plug-ins, Recipes & Journal (M3) | `instrument`, `daq` | 3 (scheduled) | controlled (`openspec/changes/2026-12-instrument-control-v2`) |
| Control Authority, Accounts/Tokens & Break-Glass (M4) | `gateway`, `instrument`, `daq`, `backbone` | 3 (scheduled) | delta proposed |
| Client State Architecture MVI & Elements (M5) | `ui` | 3 (scheduled; parallel with M3/M4 after M2) | controlled (`openspec/changes/2026-12-client-state-mvi`) |
| SDK, `nanobind` Python Bindings & HAL Driver Parity (M6 — P2) | `instrument`, `daq`, `ui` | 3 (scheduled) | delta proposed |
| Shared Component Framework `Muon::Component` (registry, plugin ABI, param schemas; M2 protos + M3 code) | `core`, `contracts`, `instrument`, `ui` | 3 (scheduled) | delta proposed |
| OEM Productisation, Action-Generated `muonctl` & Release (M7 — P3) | `platform`, `contracts`, `instrument`, `ui` | 3 (scheduled) | delta proposed |

## Why

The v3 control and UI stack entangled four independent concepts (deployment profile, control authority, operational lifecycle, and safety) inside `ManualHold` and TBM-specific FSM states, split coordinator behavior between `muon_stationd`/`muon_instrumentd` and a stubbed `InstrumentRuntime` FSM, allowed web/desktop clients to mutate domain services directly without server-side RBAC, and duplicated ~63 local React/Preact state bags with optimistic hardware mutations.

`instrument-control-iteration-1` cleanly unifies one architecture across **P1** (7×24 headless field instruments), **P2** (desktop lab instruments via integrated SBC or `inproc://` SDK), and **P3** (QC test benches and OEM partner integrations).

## Scope

In scope:
- **M0 (Done & Verified Live):** Safety preemption callback wiring (`RequestSafetyPreempt`), removal of unwired `stop_campaign` fallback, lease token redaction across broadcasts and replies, removal of optimistic UI mutations and offline fake OK paths, real `safety_state · lifecycle_state` Station card, live `ABORT` diff, and live `shentie-device-3` deployment.
- **M1 (Current Gate):** Formal iteration scaffolding, `control_glossary.md`, proposed `ADR-023`..`ADR-025` + `ADR-019` §3 amendment, pre-M3 HIL/coordinator golden trace (`coordinator_v1_golden_trace.json`), pending OpenSpec changes in `instrument/` and `ui/`, and empirical two-stage tech-stack evaluations across Layers A–E.
- **M2–M7:** Breaking lockstep Contracts v2 (`InstrumentControlService`, Action Catalog proto options, `CapabilityDescriptor`, `buf`), `Muon::InstrumentCore` extraction (4-region `HFSM2`, `Paused{reasons}`, policy plug-ins, data-driven recipes, SQLite WAL journal, `muon_stationd --role=coordinator`), `libsodium` local accounts/tokens & Action Catalog RBAC + `SO_PEERCRED` break-glass, backend-authoritative `@preact/signals` MVI client + Shadow-DOM `@muon/elements` + `@muon/extensions` + `@muon/devtools` isolation, `InstrumentCore`-backed SDK + optional `Muon::InstrumentSdk::Fx3` + C ABI v1 + `nanobind` Python package + open HAL plugin registry + N-instance topology, and OEM artifact packaging.

Out of scope:
- Changes inside read-only `legacy/*`, `study/`, or raw capture datasets in `testdata/`.
- External OIDC/SSO federation (deferred behind Gateway auth verifier interface; offline local accounts + scoped API tokens ship in M4).
- Native Qt6 widget UI implementation (`ui/` retains Qt6/QtADS architectural seams per `ADR-022` §8 without adding Qt runtime dependencies to field images).

## Decision requests

Classes and fields: skill `muon-domain-iteration`. Only the integrator edits this section.

| Id | Class | Capability | Decision | Recommendation | Evidence | If wrong | Confirms when | Lands in | Status |
|---|---|---|---|---|---|---|---|---|---|
| IC-1 | ask | instrument-core | Unified 8-axis Instrument Control Model, 4-region `HFSM2` in `Muon::InstrumentCore` (retiring `ManualHold` & TBM lifecycle states), `Paused{reasons}` + policy plug-ins, data recipes, `InstrumentControlService` + Action Catalog, proxy-only domain commands, `muon_stationd --role=coordinator`, and 5-tier `muonctl` | Accept `ADR-023` (partially superseding `ADR-017`, `ADR-018`, `ADR-022` §2/§6) | `framework_state_machine_ui_audit.md`, `instrument_control_model_proposal.md`, `RunCoordinatorV1GoldenTraceParityTest` | Incompatible contract split across P1/P2/P3 | M1 owner confirmation & M3 HIL golden trace parity | `platform/docs/adr/ADR-023_instrument_control_model_and_recipes.md` | landed — approved by owner, human, 2026-12-14 ("yes, go ahead"), authority: owner; stated in `ADR-023` |
| IC-2 | ask | client-state-mvi | Backend-authoritative `@preact/signals` MVI client stack (`@muon/contracts` -> `@muon/client` -> `@muon/station-store` -> `@muon/domains` -> views/`@muon/elements` -> `@muon/intents`), zero optimistic writes, `@muon/extensions` (`SurfaceProfile`), `@muon/devtools` isolation | Accept `ADR-024` (extending `ADR-022`) | M0 live audit (`NOMINAL · READY` bug), `framework_state_machine_ui_audit.md`, Stage-2 `protobuf-es` evaluation | UI state desync persists under faults/reconnects | M1 owner confirmation & M5 Playwright `muon-sim` e2e | `platform/docs/adr/ADR-024_client_state_architecture_mvi.md` | landed — approved by owner, human, 2026-12-14 ("yes, go ahead"), authority: owner; stated in `ADR-024` |
| IC-3 | ask | authority-access | Offline local accounts & hashed scoped API tokens (`0600`), 5 roles, Action Catalog RBAC, server `/monitor/` zero-RPC enforcement, `X-Muon-*` anti-spoofing, `RpcEnvelope` principal + `ipc://` `SO_PEERCRED`, domain `Authorize()` lease check & local `--break-glass` `Fault(break_glass)` | Accept `ADR-025` (fulfilling `ADR-022` §7) | Audit findings on forgeable `X-Muon-*` / direct HTTP domain RPCs | Unauthenticated/unauthorized mutation or unrecoverable wedged domain | M1 owner confirmation & M4 authority security matrix | `platform/docs/adr/ADR-025_control_authority_and_access_governance.md` | landed — approved by owner, human, 2026-12-14 ("yes, go ahead"), authority: owner; stated in `ADR-025` |
| IC-4 | ask | sdk-hal-parity | Amend `ADR-019` §3 to allow optional CMake component `Muon::InstrumentSdk::Fx3` (separate `.so` linking `libusb` + `daq` core) while keeping base `Muon::InstrumentSdk` strictly `libusb`-free | Accept `ADR-019` §3 amendment | Owner decision Q3; `ADR-019` dependency invariant check | Direct-host Case-2 `muon-desktop`/OEM FX3 requires external `daqd` or leaks `libusb` into SBC core | M1 owner confirmation & M6 x86_64/ARM64 `ldd` check | `platform/docs/adr/ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md` | landed — approved by owner, human, 2026-12-14 ("yes, go ahead"), authority: owner; stated in `ADR-019` §3 |
| IC-5 | show | tech-stack (Layer A) | Recipe / sequence engine (`Muon::InstrumentCore`): `P1` `HFSM2 v2.12.1 + C++17 IStep` (`53.2 ns/tick`, `0 B` heap, `47 KB`) > `P2` `BehaviorTree.CPP v4.11.1` (`GROOT=OFF/SQLITE=OFF`, `1.33 MB`, `51.1 us/tick`) > `P3` `SCXML` (disqualified) | Confirm `P1 > P2` ranking behind `IRecipeEngine` | Stage-2 `proto_recipe` benchmark + BT.CPP source audit (`eval-behaviortree-cpp`) | Switch behind `IRecipeEngine` without touching `.proto`/recipes | Owner review of `m1_tech_stack_evaluation.md` | `ADR-023` §2 | landed — approved by owner, human, 2026-12-14 ("yes, go ahead"), authority: owner; stated in `ADR-023` §2 |
| IC-6 | show | tech-stack (Layer B) | Gateway credential hashing: `P1` `libsodium 1.0.18` (`Argon2id` login `11.5–44.9 ms` + `HMAC-SHA256`/`BLAKE2b` bearer `1 us` + `BR2_PACKAGE_LIBSODIUM=y` & `_FULL=y` in OK3568 config) > `P2` `OpenSSL EVP_PBE_scrypt` (`25.7–62.1 ms`) > `P3` `phc-winner-argon2` | Confirm `P1 > P2 > P3` and Buildroot config update | Stage-2 `proto_hash` benchmark + OK3568 Buildroot `zeromq.mk` audit | Swap behind `ICredentialVerifier` | Owner review of `m1_tech_stack_evaluation.md` | `ADR-025` §1 | landed — approved by owner, human, 2026-12-14 ("yes, go ahead"), authority: owner; stated in `ADR-025` §1 & `muon_ok3568_fragment.config` |
| IC-7 | show | tech-stack (Layer C) | Instrument Journal persistence: `P1` `SQLite3 WAL` via `SQLiteCpp v4.0.0` (`12,531 rec/s` batch, `12.4 ms` `SIGKILL` recovery, zero new Buildroot deps) > `P2` `CRC32 NDJSON + .idx` > `P3` `LMDB` (disqualified on OK3568 Buildroot absence & `SIGKILL` reader leak) | Confirm `P1 > P2` behind `IInstrumentJournal` | Stage-2 `proto_journal` benchmark + `SIGKILL` crash test | Swap behind `IInstrumentJournal` | Owner review of `m1_tech_stack_evaluation.md` | `ADR-023` §3 | landed — approved by owner, human, 2026-12-14 ("yes, go ahead"), authority: owner; stated in `ADR-023` §3 |
| IC-8 | show | tech-stack (Layer D) | Contract governance & TS codegen: `P1` offline `buf` v1.75 + `@bufbuild/protobuf` (`protobuf-es` v2, `47.3 KB` gz, exact `bigint`, snake-case `fromJson`, `ignoreUnknownFields:true` guardrail) > `P2` `ts-proto` (`50.8 KB` gz) > `P3` `protobufjs` (disqualified) | Confirm `P1 > P2` behind `@muon/contracts` codec | Stage-2 `proto_ts_codegen` + C++ `ProtoJsonTranscoder` oracle parity tests | Swap behind `@muon/contracts` adapter | Owner review of `m1_tech_stack_evaluation.md` | `ADR-023` §4, `ADR-024` §3 | landed — approved by owner, human, 2026-12-14 ("yes, go ahead"), authority: owner; stated in `ADR-023` §4 & `ADR-024` §3 |
| IC-9 | show | tech-stack (Layer E) | Python SDK bindings (`Muon::InstrumentSdk`): `P1` `nanobind 3.1.0` (`STABLE_ABI` `abi3`, `137 KB` x86_64 / `121 KB` aarch64 `.abi3.so`, `0.665 s` rebuild, `.pyi` stubgen, GIL release across all blocking calls & dtor) > `P2` `pybind11 3.1.0` > `P3` `cffi` > `ctypes` | Confirm `P1 > P2` + vendoring `platform/third_party/nanobind/` | Stage-2 `proto_py_sdk` benchmarks, `aarch64` cross-build, GIL deadlock test | Swap binding layer in `instrument/sdk/` | Owner review of `m1_tech_stack_evaluation.md` | `ADR-023` §4 | landed — approved by owner, human, 2026-12-14 ("yes, go ahead"), authority: owner; stated in `ADR-023` §4 |

| IC-10 | show | shared-component-framework | Share one definition/governance layer between the science pipeline and recipes (not the execution engine): `Muon::Component` in `core/` (`ComponentRegistry<Interface>`, `MuonPluginInfo` ABI handshake, `jsoncons` JSON-Schema typed params, diagnostics), shared `ComponentDescriptor`/`ParamSchema`/`Diagnostic` protos, one `ConfigService` artifact lifecycle, DAG Studio editing both; pipeline stays oneTBB, recipes stay HFSM2 + `IStep` | Accept; migrate `StageRegistry` with unchanged pipeline tests | Current `StageRegistry` (no ABI handshake, stringly `StageParamMap`) and `PipelineCompiler`/`PublishApprovedProfile` duplicate what recipes, policies and HAL drivers need; no off-the-shelf lib covers both dataflow and control flow | Four divergent registries/loaders and untyped params across pipeline, recipes, policies, drivers | Owner review; M3 `core` pipeline tests unchanged after migration | `ADR-023` §5 | landed — approved by owner, human, 2026-12-14 ("yes, go ahead"), authority: owner; stated in `ADR-023` §5 |

## Delegation

None: the owner settles every `ask` and `show` request across milestone gates (`Q11`).

## Revisions

| Date | What changed | Affected artifacts | Approvals reopened |
|---|---|---|---|
| 2026-12-14 | M1 owner gate approved (`IC-1..IC-10`, `"yes, go ahead"`); promoted `ADR-023..025`, `ADR-019` amendment, glossary, OpenSpec changes, and enabled `BR2_PACKAGE_LIBSODIUM` in `muon_ok3568_fragment.config`; started M2 (`Contracts v2`) | `platform/`, `instrument/openspec/`, `ui/openspec/`, `muon_ok3568_fragment.config` | None |
| 2026-12-14 | Added IC-10 shared component framework (`Muon::Component`) and `core` to affected repositories | proposal, tasks, `ADR-023` §5 | M1 owner gate (`IC-10`) |
| 2026-12-13 | Created iteration proposal/tasks (`M0` completed live on `shentie-device-3`; `M1` governance, ADRs `023–025`, `ADR-019` amendment, golden trace, OpenSpec changes, and 5-layer Stage-2/3 evaluations ready for owner confirmation) | `platform/work/index.yml`, `platform/iterations/2026-12-instrument-control-iteration-1/*`, `ADR-017/018/019/022/023/024/025`, `instrument/`, `ui/` | M1 owner gate (`IC-1..IC-9`) |

## Risks and verification limits

- **Breaking M2–M6 scope across 7 repositories:** Mitigated by keeping `main` on the verified M0 live baseline while working on shared branch `feat/instrument-control-v2`, plus committing the pre-M3 HIL golden trace `coordinator_v1_golden_trace.json` before rewriting `InstrumentCore`.
- **Live physical HV safety (`shentie-device-3`):** Destructive physical `SafetyPreempt(ABORT)` / `SAFE_STANDBY` tests against live energized Micromegas (`~879–985 V`) run only in explicit supervised hardware test windows (`RunM0SafetyPreemptAndLeaseRedactionTest` and `RunCoordinatorV1GoldenTraceParityTest` cover state/command parity offline on every `muon verify instrument` invocation).
- **Phase 2 (`OK3568-C`) library delta:** Enabling `libsodium` (`BR2_PACKAGE_LIBSODIUM=y` + `BR2_PACKAGE_LIBSODIUM_FULL=y`) requires syncing `muon_ok3568_fragment.config` and `OK3568_EXTRA_SYSROOT` before Phase-2 cross-compile of M4 Gateway auth.
