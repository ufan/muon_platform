# ADR-025 Control Authority, Opt-In Mutation Security, Action Catalog Governance & Local Break-Glass

Status: Accepted & Amended (2026-12-14; owner-confirmed M4/M5 reset for `instrument-control-iteration-1`)
Extends / Fulfills: [ADR-022](ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md), [ADR-023](ADR-023_instrument_control_model_and_recipes.md) (`Authority` region, Action Catalog, and 5-tier `muonctl`), [ADR-019](ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md)
Related: [control glossary](../architecture/control_glossary.md), [platform/iterations/2026-12-instrument-control-iteration-1/proposal.md](../../iterations/2026-12-instrument-control-iteration-1/proposal.md); extended by [ADR-032](ADR-032_modular_bench_slices_multimodal_hmi_and_x86_python_boundary.md) (explicit opt-in `bench_direct_domain_rpc` seam for non-`full` bench slices)

## Decision

1. **Threat Model — Data Plane Open vs. Single-Writer Control Plane:**
   - A portable muography instrument is a dedicated edge appliance connected to a private/cloud backhaul (`P1`) or a single-user desktop/bench setup (`P2`/`P3`), **not** a multi-tenant public web service.
   - **Data & Monitoring Plane (Always Multi-Client, Non-Blocking):** Remote compute/processing nodes (subscribing to `muon_daqd` raw FX3/MCAP or `muon_online_pipe` track/tap ZMQ `PUB` streams) and read-only display terminals (`/monitor/`, `GET /api/v1/state`, `WS /ws/v1/state`, `SSE /api/v1/stream`, `/metrics`, and `.proto` `ROLE_KIND_MONITOR_RO` RPCs) connect concurrently without blocking or per-user login ceremony.
   - **Control & Mutation Plane (Single-Writer Arbitrated):** All remote control and hardware mutation traffic enters exclusively through high-level services on `muon_gatewayd` (`InstrumentControlService`, `ConfigService`, `PipelineService`, `WorkbenchReplayService`, `TelemetryHistoryService`). Raw domain RPCs (`hv`, `lv`, `gas`, `pose`, `env`, `vibration`, `regime`, `daq`) stay quarantined on local `0700` `ipc://` Unix sockets and are rejected (`403`) on `EdgeGateway`.

2. **Build-Time Opt-In Gateway Security (`ISecurityPolicy`):**
   - Gateway mutation gating is selected at build time per product via `-DMUON_ENABLE_SECURITY=OFF|ON` behind the `ISecurityPolicy` boundary:
     - **`OFF` (default for prototyping, desktop `/lab/`, and bench):** Compiles `NoopSecurityPolicy` (zero crypto dependencies, zero unlock UI).
     - **`ON` (hardened edge/appliance builds):** Compiles `TokenMutationPolicy`, gating non-`MONITOR_RO` mutating RPCs with a constant-time single `control_token` (`Authorization: Bearer <token>` or `HttpOnly; SameSite=Strict` unlock cookie via `POST /api/v1/control/unlock`) plus stateless W3C `Sec-Fetch-Site` / `Origin == Host` CSRF verification (failing closed at startup if `control_token` is unconfigured unless `--insecure-dev` is passed). Future cloud/enterprise connectors (`ForwardAuthPolicy`, JWT, mTLS) implement `ISecurityPolicy` cleanly without touching `EdgeGateway` or `.proto`.
   - `/monitor/` deterministic mutation blocking (`403`) remains active regardless of `-DMUON_ENABLE_SECURITY`.

3. **CSPRNG Single-Writer Control Grant & Strict Arbitration (`InstrumentCore`):**
   - `Muon::InstrumentCore` is the sole 4-region `hfsm2` authority/lifecycle/safety/context owner (deprecated `StationService` and v1 `CampaignStateMachine` retired).
   - `RequestAuthority` issues a **128-bit OS CSPRNG `authority_token`** compared in constant time with a sliding TTL (default 120 s in interactive web sessions renewed by a 30 s client heartbeat) so disconnected tabs auto-revert cleanly.
   - Silent peer operator takeover is disallowed: `preempt_existing` succeeds only when presenting the active `authority_token`, escalating `MAINTENANCE` over `OPERATOR`, or invoking local `SO_PEERCRED` `BREAK_GLASS`.

4. **Internal Domain Leases, Local `SO_PEERCRED` & 5-Tier `muonctl`:**
   - Internal domain sockets stay inside a `0700` `--ipc-dir`; `muon_daqd` defaults to `--require-lease` outside `--daq-only`; `same_owner_reacquire` empty-token disclosure and lease verbs in `DomainCommand.generic` are prohibited.
   - Over local `ipc://`, receivers preserve verified `SO_PEERCRED` identity (`peer_uid`/`peer_gid`) across inproc proxies; remote/HTTP calls never forge `local_break_glass` or override journal `principal` via `issued_by`.
   - Active local `break_glass:*` leases cannot be silently reclaimed by `FaultReset` until released.

## Consequences

- `gateway` drops `libsodium`/`OpenSSL` `accounts.toml` multi-user login complexity in favor of zero-dep `NoopSecurityPolicy` / `TokenMutationPolicy`, while testing both policies in `muon verify gateway`.
- Interactive desktop/web iteration runs zero-ceremony by default, while edge appliances opt into `-DMUON_ENABLE_SECURITY=ON` without runtime protocol changes.
