# ADR-032 Modular Bench Slice Architecture, Controlled Domain-Direct Boundary, Multi-Modal HMI Stack & `x86_64`-Only Python SDK Boundary

Status: Accepted (2026-12-28; confirmed by owner for `architecture-naming-and-repl`)
Extends: [ADR-019](ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md), [ADR-022](ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md), [ADR-024](ADR-024_client_state_architecture_mvi.md), [ADR-025](ADR-025_control_authority_and_access_governance.md)
Amends: [ADR-023](ADR-023_instrument_control_model_and_recipes.md) (§4: scopes Python SDK strictly to `x86_64` hosts with zero embedded ARM SBC Python commitment, and elevates `muonctl` into a unified multi-modal CLI + `replxx` interactive REPL shell), [ADR-025](ADR-025_control_authority_and_access_governance.md) (§1: explicit opt-in `bench_direct_domain_rpc` slice seam strictly forbidden in `full` station templates)
Related: [ADR-033](ADR-033_three_bus_architecture_tap_taxonomy_and_naming_constitution.md), [bench workflow](../../governance/bench_workflow.md), [naming conventions](../architecture/naming_conventions.md)

## Decision

1. **Dual Operational Topologies — Coordinator-Mediated Full Station vs. Explicit Bench Slices:**
   - **`full` (Production & Full-Stack Station Topology):** Enforces `ADR-023` / `ADR-025` single-coordinator arbitration (`muon-stationd --role=coordinator`). `EdgeGateway` (`muon-gatewayd`) defaults to `bench_direct_domain_rpc = false`, rejecting direct HTTP/WS domain mutations (`daq`, `hv`, `lv`, `gas`, `env`, `vibration`, `pose`, `regime`) with `403`. Production `systemd` templates MUST NEVER set `bench_direct_domain_rpc = true` (enforced by `muon doctor` `INV-ARCH-09`).
   - **`daq` | `daq-pipe` | `slowctrl` (Explicit Engineering Bench Slice Profiles):** Provisioned deterministically via `muon bench deploy --profile <slice>` into `~/muon-bench/` (`DEPLOYMENT.json`, zero-flag `env.sh`, 3-layer `./benchctl diagnose`, and mandatory 5-item Bench Handoff Card). Only non-`full` bench slices opt into `bench_direct_domain_rpc = true` and advertise `slice_profile` + `bench_direct_domain_rpc` on `/api/v1/capabilities`.
   - `/monitor/` remains unconditionally zero-RPC read-only (`403` on all mutating RPCs and tap WebSockets) across every profile, including bench slices.
   - Coordinator-free UI degradation: when `slice_profile != "full"`, `/workbench/` and `/lab/` operate without `InstrumentControlService` (`SLICE: <PROFILE>` badge), keeping `PipelineDagPane`, `StageTapPane`, `DaqRawDiagView`, and direct domain parameter controls live over the shared `@muon/station-store` MVI store.

2. **Four-Modality Per-Slice HMI Stack (Zero Reinvented Side-Channels):**
   - Every slice reuses the exact same `Muon::Backbone` three buses (`ADR-033`) and `Muon::Gateway` HTTP/SSE/WS bridges across four complementary operator/developer modalities:
     1. **One-Shot Scriptable CLI (`muonctl <scope> <verb> [--json]`):** Stateless automation, CI, and SSH single-command control with `MUON_IPC_DIR` / `MUON_GATEWAY_URL` auto-discovery and `.toml`/`.json`/`.csv` hot-reload `watch`.
     2. **Conversational Interactive REPL Shell (`muonctl` on TTY / `muonctl shell [--focus <scope>]`):** Persistent control session maintaining open `ControlClient`/`StateSubscriber` sockets and automatic background authority/lease heartbeat renewal, context scoping (`use station|daq|pipe|hv..pose|gateway`), schema-driven multi-token Tab completion/hints/highlighting from compiled Protobuf `(muon.v1.action)` options + `Muon::Component`/`BoardVariantRegistry` `ParamSchema`, thread-safe asynchronous `[ALARM]`/`[LEASE]` notifications without corrupting partial input, two-phase `Ctrl-C` (cancelling active streaming `tap`/`watch` commands without dropping the session or lease), and `< script` non-TTY batch execution.
     3. **Live Terminal Dashboard TUI (`muonctl [daq] tui`):** `FTXUI` 10 Hz cockpit for live register/link/rate monitoring and single-key run control.
     4. **Graphical Workbench & Remote Scripting (`/workbench/`, `/lab/`, `muon-desktop`, `x86_64` Python `muon_sdk`):** Full topology visualization, waveform/occupancy inspection, and notebook/QC automation.

3. **Priority-Ranked Interactive REPL Line-Editor Stack (`P1 > P2 > P3`, Stage-2 Verified):**
   - Encapsulated behind `muon::instrument::IShellLineEditor`:
     - **`P1` (Active Baseline): `replxx` (`BSD-3-Clause`, vendored in `platform/third_party/replxx/`)** — `0` warnings under `-std=c++17 -Wall -Wextra -Wpedantic`, `0` external library deps, `+227.2 KB` stripped binary delta, 100% POSIX clean on `x86_64` and `OK3568-C` ARM64 `glibc`, `0` ASan/UBSan/TSan findings, and the only candidate supporting native self-pipe thread-safe `Replxx::print()` + `set_prompt()` while blocked in `input()`.
     - **`P2` (Vetted Lightweight Fallback): `linenoise` (`BSD-2-Clause`, `2026-05` UTF-8/multiplexing revision)** — `+36.0 KB` stripped delta, `0` external deps, ASan/TSan clean via `EditStart/Feed/Hide/Show` + self-pipe `poll` wrapper; lacks multi-column completion grid, syntax highlighting, and `Ctrl-R` search.
     - **`P3` / Disqualified: `isocline v1.1.0` (`MIT`)** — disqualified due to premature `EOF` abort on blank lines in non-TTY piped scripts (`src/isocline.c:88`), broken `TIOCSTI` `ic_async_stop()` (`EIO` on Linux >= 6.2), invasive 11-signal process-wide `sigaction` hijacking, unimplemented `ic_completion_input()` header declaration, and `Ctrl-C` vs. empty-Enter return ambiguity.
   - **Mandatory `ReplxxLineEditor` Guardrails:** Dynamic `::isatty(STDIN_FILENO)` check on every `read_line()` (falling back to `std::getline` on pipes), UTF-8 byte-offset to Unicode codepoint conversion inside the adapter, `set_word_break_characters(" \t=")`, two-phase `SIGINT` handling, and parent-dir `0700` + RAII `umask(0177)` + `chmod(0600)` around history persistence.

4. **`x86_64`-Only Python SDK Platform Boundary (Amending `ADR-023` §4 Layer E):**
   - Embedded ARM SoM/SBC targets (`OK3568-C` and future embedded targets) are dedicated C/C++17 real-time acquisition, slow-control, and edge-gateway appliances with **zero on-board Python runtime or Python SDK support**. Cross-compilation presets (`cross`, `cross-test`), `muon_provide_nanobind`, and `muon dist --target <embedded>` MUST NOT compile, install, or package Python modules or `aarch64` wheels.
   - Python `muon_sdk` (`0.3.0a1`: zero-C++-dep pure-Python `GatewayClient` `py3-none-any.whl` + local `nanobind` `_muon_sdk` `cp312-abi3-linux_x86_64.whl`) is supported **exclusively on `x86_64` workstations, servers, and laptops** (which control both `x86_64` hosts and remote ARM64 SBC appliances seamlessly over Ethernet HTTP/SSE/WS via `GatewayClient`).

## Why

- Gives hardware and algorithm engineers minimum-footprint slice deployments with complete CLI/REPL/TUI/Web/Python tooling and deterministic 3-layer diagnostics (`~/muon-bench/benchctl diagnose`) without weakening `ADR-025` security on full field stations or bloating embedded ARM64 SBC root filesystems with Python SDK toolchains.
