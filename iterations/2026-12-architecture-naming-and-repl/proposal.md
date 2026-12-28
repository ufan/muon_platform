# Architecture Naming, Three-Bus Unification & Interactive REPL Iteration

Status: completed
Owner: project owner (human)
Affected repositories: `platform`, `contracts`, `backbone`, `gateway`, `core`, `daq`, `instrument`, `ui` (shared branch `refactor/three-bus-naming-and-repl`)
Requirements: `SYS`, `WS-004`, `backbone:FR-001..003`, `daq:FR-006`, `GW-004`, `instrument:FR-006..009`, `ui:FR-001..012`

## Capabilities

| Capability | Repository | Playbook step | Stage (§4) |
|---|---|---|---|
| Governance, `ADR-032`/`ADR-033`, `replxx` Onboarding & `x86_64`-Only Python Boundary (CP1-A) | `platform`, `instrument` | 7 (verified on `x86_64` + `OK3568-C` zero-Python dist) | controlled (CP1-A complete) |
| `Muon::Backbone` Three-Bus (`ControlBus`/`StateBus`/`DataBus` + `SlabPool`) & Full-Word C++ Namespaces (CP1-B) | `backbone`, `core`, `daq`, `gateway`, `instrument`, `ui` | 7 (archived to `backbone/openspec/specs/`) | controlled (CP1-B complete) |
| Single Canonical `StateBus` Topic Tree, `TelemHistorian`, 4-Family `kebab-case` Binaries, Unified `muonctl {daq,gateway}` & `INV-ARCH-09` (CP2) | `daq`, `gateway`, `instrument`, `ui`, `platform` | 7 (archived to `openspec/specs/` + `INV-ARCH-09` doctor guard) | controlled (CP2 complete) |
| `muonctl shell` Interactive REPL (`IShellLineEditor` + `P1` `replxx`) & Full `T3` Convergence (CP3) | `instrument`, `platform` | 7 (verified under PTY/pipe CTest, remote `asan`/`tsan` & `OK3568-C` QEMU) | controlled (CP3 complete) |

## Why

Eliminates pre-`1.0` architectural and naming inconsistencies across the 8-repository platform: aligns `Muon::Backbone` on symmetric `ControlBus` / `StateBus` / `DataBus` planes (separating `DataBus` from `SlabPool`), resolves the 4-way overload of `"tap"` (renaming `muon_telem_tap` to `TelemHistorian` / `muon-telemd`), unifies duplicate/mismatched `StateBus` topics and UDS socket conventions, consolidates fragmented `muon_daqctl` + `muon_gwctl` + `muonctl` into one `muonctl` with an interactive `replxx`-backed `muonctl shell` REPL, removes abbreviated C++ namespaces without legacy aliases, scopes Python `muon_sdk` strictly to `x86_64` hosts (zero ARM SBC Python commitment), and mechanizes all rules in `muon doctor` (`INV-ARCH-09`).

## Decision requests

| Id | Class | Capability | Decision | Recommendation | Evidence | If wrong | Confirms when | Lands in | Status |
|---|---|---|---|---|---|---|---|---|---|
| NR-1 | ask | bench-slices-and-python | Formalize modular bench slices + multi-modal HMI (`ADR-032`), adopt `P1` `replxx` > `P2` `linenoise` behind `IShellLineEditor` (`isocline` disqualified), and scope Python `muon_sdk` strictly to `x86_64` hosts | Accept `ADR-032` | Stage-2 `repl_eval` ASan/TSan/PTY/ARM64 audit & M7 dry-run | Embedded sysroot bloat or broken pipe/async REPL | CP3 PTY/pipe tests & `ok3568` zero-Python dist check | `platform/docs/adr/ADR-032_modular_bench_slices_multimodal_hmi_and_x86_python_boundary.md` | landed — approved by owner, human, 2026-12-28 ("均同意你的推荐... agree, use A"), authority: owner; stated in `ADR-032` |
| NR-2 | ask | three-bus-and-naming | Clean-slate Three-Bus (`ControlBus`/`StateBus`/`DataBus` + `SlabPool`), `Tap` vs `TelemHistorian` (`muon-telemd`), canonical `state/*`/`event/*`/`tap/*` topic tree, 4-family `kebab-case` binaries unified under `muonctl`, full-word C++ namespaces (zero legacy aliases), and `INV-ARCH-09` doctor guard | Accept `ADR-033` | 8-repo symbol/topic/binary audit | Residual naming drift or dead prose rules | CP2 `INV-ARCH-09` + CP3 remote `asan`/`tsan` & canary | `platform/docs/adr/ADR-033_three_bus_architecture_tap_taxonomy_and_naming_constitution.md` | landed — approved by owner, human, 2026-12-28 ("均同意你的推荐，同时 旧缩写不必保留... use A"), authority: owner; stated in `ADR-033` |
