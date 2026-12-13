# ADR-024 Backend-Authoritative Client State Architecture (MVVM/MVI on `@preact/signals`)

Status: Proposed (2026-12-13; pending owner confirmation at M1 gate for `instrument-control-iteration-1`)
Extends: [ADR-022](ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md) (Web UI `Preact + @preact/signals`, multi-window surfaces, 3-tier SDKs)
Related: [ADR-023](ADR-023_instrument_control_model_and_recipes.md), [ADR-025](ADR-025_control_authority_and_access_governance.md), [control glossary](../architecture/control_glossary.md), [platform/iterations/2026-12-instrument-control-iteration-1/proposal.md](../../iterations/2026-12-instrument-control-iteration-1/proposal.md)

## Decision

1. **Strictly Backend-Authoritative Unidirectional Client Flow (MVVM/MVI):**
   - Replace per-app React/Preact state bags (`useState` hooks, topic `if`-chains, manual string normalization, and local optimistic hardware mutations) with one layered unidirectional reactive flow built on **`@preact/signals`**:
     1. **`@muon/contracts` (Generated):** Generated directly from `contracts/proto/` (`Layer D` `P1` `@bufbuild/protobuf` v2; no hand-written `types.ts` mirror).
     2. **`@muon/client` (100% Framework-Free Transport):** `GatewayClient`, `MultiStationRegistry`, `StationMultiplexer` (`SharedWorker` + `BroadcastChannel`), and typed `InstrumentControlService` RPC helpers. Isolates `fromJson(..., { ignoreUnknownFields: true })` and `toJson(..., { useProtoFieldName: true })` codecs at the transport boundary so `snake_case` `muon_gatewayd` JSON and `uint64` (`bigint`) never leak mismatched `*Json` camelCase casts or `JSON.stringify` `TypeError`s.
     3. **`@muon/station-store` (Passive Mirror Store):** Single StateBus/WS/SSE ingestion point per `station_id` (`instrument`, `daq`, N-instance `domains[instance_id]`, `pipeline`, `journal/alarms`, `authority`, `connection/staleness`, `pendingIntents`). **Prohibits optimistic updates to hardware readbacks, domain states, or authority modes:** intents transition solely through `pendingIntents` until confirmed by arriving StateBus topic updates, RPC errors, or timeouts. Holds the client's own `authority_token` (or `lease_token`) strictly in memory from direct acquisition replies, never copying tokens from broadcasts.
     4. **`@muon/domains` (Pure Selector View-Models):** Pure `computed()` selectors mapping `@muon/station-store` signals + backend `InstrumentStatus.allowed_actions[]` into UI-ready `ActionButtonModel{enabled, reason, confirmation_level, diff_preview}` and domain readouts.
     5. **Thin Views & `@muon/elements`:** Surface views (`monitor`, `operator`, `workbench`, `lab`, `portal`) and standalone Shadow-DOM Web Components (display **and** control elements sharing `StationMultiplexer`) render view-model signals passively and stay under `~600` lines per view module.
     6. **`@muon/intents` (Typed Command Dispatcher):** Dispatches mutating commands **solely** through `muon.v1.InstrumentControlService` (`StartRecipe`, `StopRecipe`, `PauseRecipe`, `ResumeRecipe`, `RequestAuthority`, `ReleaseAuthority`, `DomainCommand`, `SafetyPreempt`, `SafetyAck`, `FaultReset`, `SetBypass`, `AckAlarm`, `SignOffQc`), surfacing RFC 9457 `ProblemDetails` directly without swallowing errors.

2. **Pluggable Extensions (`@muon/extensions`) & Strictly Isolated Devtools (`@muon/devtools`):**
   - Extract and promote workbench's plugin registry into **`@muon/extensions`**: typed `SurfaceProfile` descriptors (`views`, `panels`, `controls`, `allowed_roles` keyed by T1 `product` preset) plus contribution registries keyed by `domain_kind` / `instance_id` for zero-edit extensibility on custom partner/QC benches.
   - Move any synthetic telemetry streams, offline simulators, and fallback fixtures (`DEFAULT_ROI_BOXES` moved to real config source) exclusively into **`@muon/devtools`**, enforced by production bundle purity tests (`0` devtools bytes in `monitor`, `operator`, `workbench`, `lab`, or `portal` production builds).

3. **Priority-Ranked Layer D Stack (`P1 > P2 > P3`, Stage-2 Verified):**
   - **`P1` (Active Baseline): `buf` (offline lint/breaking) + `@bufbuild/protobuf` v2 (`protobuf-es` + `protoc-gen-es`)** — `156.4 KB` min / `47.3 KB` gz multi-domain browser bundle, zero `bigint` loss, native dual snake/camel `fromJson`, discriminated `oneof`, `GenService` typed RPC descriptors.
   - **`P2` (First Vetted Fallback): `buf` + `ts-proto`** (`protoJsonFormat=false, snakeToCamel=false, stringEnums=true, forceLong=string, useOptionals=messages, oneof=unions`) — `355.4 KB` min / `50.8 KB` gz.
   - **Disqualified (`P3`): `protobufjs`** (`716.8 KB` min, silent `snake_case` field drops on Gateway JSON, `uint64` corruption, ESM failures).

4. **Safe Two-Step Strangler Migration & Server-Side Config Persistence:**
   - Migrate `/operator/` in two phases so ongoing layout/plotting tuning merges without conflict:
     - *Step 1:* Replace the internal topic `if`-chain and local `useState` state bags inside `OperatorContext` with a zero-JSX `@muon/station-store` adapter preserving existing context props.
     - *Step 2:* Decompose views one by one (`Overview → DAQ → Slow Control → QC → Settings`) onto direct `@muon/domains` selectors and `@muon/intents`, removing client-side TOML string patching in favor of `ConfigService` RPCs and wiring alarm acks to `AckAlarm` / `QueryJournal`.

## Why

- M0 root-cause audits showed optimistic UI state updates, string-parsed FSM state heuristics, and scattered local state bags hid real safety/lease bugs (`NOMINAL · READY` displayed while faults or idle states occurred).
- Separating passive StateBus mirror signals, backend `allowed_actions[]` selectors, and typed intents aligns `/monitor/`, `/operator/`, `/workbench/`, `/lab/`, and embeddable `<muon-*>` Web Components on one verifiable truth source without breaking `@muon/client` framework independence or ISA-101 visual rules (`ADR-022`).

## Consequences

- `ui/` adds internal workspace packages (`@muon/contracts`, `@muon/station-store`, `@muon/intents`, `@muon/extensions`, `@muon/devtools`), while keeping `/assets/muon-client.js` (zero framework imports) and `/assets/muon-elements.js` (`Shadow DOM` encapsulated) clean for external integrators.
- Server-side read-only enforcement for `/monitor/` and role RBAC live in `gateway/` (`ADR-025`), paired with client-side UI purity checks (`0` mutating RPC code in monitor bundles; `0` devtools imports in production builds).
