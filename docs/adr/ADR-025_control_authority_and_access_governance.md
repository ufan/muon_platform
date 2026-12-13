# ADR-025 Control Authority, Local Accounts/Tokens, Action Catalog Access Governance & Local Break-Glass

Status: Proposed (2026-12-13; pending owner confirmation at M1 gate for `instrument-control-iteration-1`)
Extends / Fulfills: [ADR-022](ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md) §7 (deferred RBAC/auth), [ADR-023](ADR-023_instrument_control_model_and_recipes.md) (`Authority` region, Action Catalog, and 5-tier `muonctl`), [ADR-019](ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md)
Related: [control glossary](../architecture/control_glossary.md), [platform/iterations/2026-12-instrument-control-iteration-1/proposal.md](../../iterations/2026-12-instrument-control-iteration-1/proposal.md)

## Decision

1. **Offline-Capable Local Accounts & Scoped API Tokens (`0600`, Hashed):**
   - `muon_gatewayd` authenticates human sessions and programmatic clients offline via a `0600`-permissioned local accounts & API tokens store (per-account role, optional scope/expiry, hashed secret, zero plaintext secrets at rest).
   - **Priority-Ranked Credential Hashing Stack (`Layer B`: `P1 > P2 > P3`, Stage-2 Prototype Verified):**
     - **`P1` (Active Baseline): `libsodium` (`1.0.18`, ISC)** — `crypto_pwhash_argon2id` (`OWASP 19 MiB, ops=2`: `11.5 ms` hash / `10.4 ms` verify; or `INTERACTIVE 64 MiB, ops=2`: `44.95 ms` hash / `44.66 ms` verify) strictly for interactive login (`POST /api/v1/auth/login`), paired with `crypto_auth_hmacsha256_verify` / keyed `BLAKE2b` (`~1 us`) for per-request bearer API token verification and `sodium_memzero()` on all plaintext secret buffers (`libsodium.so.23.3.0`: `347 KiB`).
     - **`P2` (First Vetted Fallback): OpenSSL `libcrypto` (`3.0.13+`) `EVP_PBE_scrypt`** (`N=16384`: `25.7 ms`; `N=32768`: `62.1 ms`; note OpenSSL `3.0.13` on Ubuntu 24.04 returns `NULL` for `EVP_KDF_fetch("ARGON2ID")`, which requires OpenSSL `>= 3.2`).
     - **`P3` (Second Fallback): `phc-winner-argon2` (`libargon2`, Buildroot `2024.02`)** (`64 MiB` `ref.c`: `78.9 ms` hash / `80.7 ms` verify, lacks CSPRNG salt and memzero helpers).
   - **Mandatory Buildroot & Runtime Guardrails:** Enable `BR2_PACKAGE_LIBSODIUM=y` and `BR2_PACKAGE_LIBSODIUM_FULL=y` in `platform/templates/ok3568/muon_ok3568_fragment.config` (Buildroot `zeromq.mk` passes `--without-libsodium` unless explicitly selected); bound concurrent password logins behind a semaphore (`max_concurrent_kdf <= 2`) so OK3568-C RAM cannot be exhausted; never run Argon2id on hot-path HTTP/WS requests.

2. **Roles, Action Catalog Allow-Lists & Edge Anti-Spoofing:**
   - Standard roles: **`monitor_ro`**, **`operator`**, **`engineer`**, **`oem_app`**, and **`service`** (OIDC/external federation deferred cleanly behind the Gateway verifier interface).
   - `muon_gatewayd` derives per-method RBAC allow-lists directly from the `contracts/` **Action Catalog** `required_role` metadata, rejecting unauthorized calls with `403` RFC 9457 `ProblemDetails`.
   - **`/monitor/` Read-Only Server Enforcement:** Requests targeting `/monitor/` sessions or unauthenticated/monitor-scoped tokens are restricted strictly to read-only GET/WS telemetry streams (`0` mutating `/api/v1/rpc/` dispatch permitted on the server regardless of UI bundle state).
   - **Anti-Spoofing:** Gateway unconditionally strips/overwrites incoming client `X-Muon-*` identity headers and stamps the verified `(principal, role)` into `RpcEnvelope` before sending over `Muon::Backbone`.

3. **Backbone Principal Propagation & Local Kernel Peer Credentials:**
   - `muon.v1.RpcEnvelope` carries the authenticated caller principal and role across `Muon::Backbone` to `Muon::InstrumentCore` (driving `Authority` ownership checks, Maintenance scope checks, and Instrument Journal attribution).
   - Over local `ipc://` UNIX domain sockets, receivers resolve OS peer credentials via **`SO_PEERCRED`** (`uid`/`gid`), allowing `muonctl` and local instrumentation to establish trusted local identity without HTTP/gateway overhead.

4. **Domain Lease Enforcement & `FORCE_RECLAIM` Restriction:**
   - `Muon::InstrumentCore` acquires and holds all mutating domain leases (`daq`, `hv`, `lv`, `gas`, `pose`, etc.); `require_lease_for_commands = true` is the default in every product profile except explicit loopback `daq_only` bench mode.
   - Outside `daq_only`, domain services return `Authorize() == false` for mutating commands arriving without the active lease token, and restrict `FORCE_RECLAIM` strictly to the `InstrumentCore` principal or an authenticated local `break_glass` principal.

5. **5-Tier `muonctl` & Local-Only Break-Glass Policy:**
   - `muonctl` exposes five explicit tiers aligned with `ADR-023`:
     1. **Normal:** `InstrumentControlService` over `ipc://`, respecting role + active Authority.
     2. **Maintenance:** `engineer` acquires `Maintenance(scope, ttl)` via `RequestAuthority`, then executes scoped guarded `DomainCommand` through `InstrumentCore` (journaled in core).
     3. **Safety (always):** Authenticated `safe-standby` / `abort` routed directly to domains (`safety_exempt`, lease-exempt) and reported to `InstrumentCore`.
     4. **Break-Glass (`muonctl --break-glass`, last resort):** Permitted **only** from a local shell (`muon` group or `root`), authenticated strictly via `SO_PEERCRED` on local `ipc://` domain sockets (never over `tcp://` or `muon_gatewayd`). Writes to a local fallback journal file and announces on StateBus; when `InstrumentCore` recovers/reconciles, it enters **`Fault(cause = break_glass)`** requiring explicit `FaultReset`.
     5. **Ground Truth (`muonctl hw`):** Existing direct `sysfs` / bus-safe Modbus / UDS / SQLite read-only diagnostics (`--direct-maintenance` UART when daemons are stopped).

6. **Product-Specific Secure Defaults:**
   - **`field` (P1):** Bearer/session token authentication **required**, explicit CORS origin allow-list, authenticated bind policy.
   - **`lab` (P2):** Loopback (`127.0.0.1`) bind by default; explicit CLI/config override required before exposing LAN access with authentication enabled.
   - **`daq_only` (minimal bench):** Documented open/convenience mode permitted **only** when bound to loopback.

## Why

- Previously, any HTTP client could forge `X-Muon-*` or domain leases and send direct RPCs to `/api/v1/rpc/hv/*` or `/api/v1/rpc/daq/*` while the Gateway held zero authentication or per-method authorization checks.
- Propagating a verified principal from `muon_gatewayd` (and `SO_PEERCRED` for local IPC) into `Muon::InstrumentCore` and domain lease checks guarantees one tamper-evident audit trail in the SQLite WAL Instrument Journal while keeping a safe, strictly local emergency recovery path via `muonctl --break-glass`.

## Consequences

- `contracts/` must add principal/role/auth metadata to `RpcEnvelope` and Action Catalog options in M2; `gateway/` implements account loading, login/token verification (`libsodium`), and Action Catalog RBAC in M4; `instrument/` and `daq/` enforce `require_lease_for_commands` and `SO_PEERCRED` break-glass verification in M4.
- Station commissioning/deployment docs (`platform/templates/ok3568/` and bench setups) must add `BR2_PACKAGE_LIBSODIUM=y` + `BR2_PACKAGE_LIBSODIUM_FULL=y` and manage a `0600` credentials store per station.
