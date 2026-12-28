# Tasks

Iteration: [proposal.md](proposal.md) (`architecture-naming-and-repl`)
Paths are workspace-relative.
Statuses: `todo | draft | provisional | blocked: owner | blocked: external | done`.

| # | Repository | Task | Requirement IDs | OpenSpec change | Verification | Status |
|---|---|---|---|---|---|---|
| CP1 | `platform`, `backbone`, `core`, `daq`, `gateway`, `instrument`, `ui` | Author `ADR-032`, `ADR-033`, `naming_conventions.md`; vendor `replxx` (`LICENSES.yml` + `muon_provide_replxx`); enforce `x86_64`-only Python SDK (`MuonDependencies.cmake`, `instrument`, `dist.py`); refactor `Muon::Backbone` to `ControlBus`/`StateBus`/`DataBus` + `SlabPool` and migrate all C++ namespaces to full-word `snake_case` with zero legacy aliases | `SYS`, `WS-004`, `backbone:FR-001..003`, `instrument:FR-009` | `backbone`, `daq`, `gateway`, `instrument`, `ui`: `2026-12-three-bus-naming-and-repl` | `muon verify` across 8 repos + `INV-ARCH-08` | done (2026-12-28) |
| CP2 | `daq`, `gateway`, `instrument`, `ui`, `platform` | Switch to single canonical `state/*`/`event/*`/`tap/*` topic tree and `muon-<svc>.{control,state,data}.ipc` UDS endpoints; rename `TelemTap` -> `TelemHistorian` (`muon-telemd`) and all daemons to `muon-<role>d`; extract `Muon::DaqHmi` and unify `muon_daqctl` + `muon_gwctl` into `muonctl {daq,gateway}`; update `systemd`/tools and enable `INV-ARCH-09` in `muon doctor` | `daq:FR-006`, `GW-004`, `instrument:FR-006..007`, `ui:FR-001..012` | `daq`, `gateway`, `instrument`, `ui`: `2026-12-three-bus-naming-and-repl` | `muon verify` 8/8 + Superbuild CTest + `muon doctor` (`INV-ARCH-09`) | done (2026-12-28) |
| CP3 | `instrument`, `platform`, `gateway` | Implement `muonctl shell` interactive REPL (`IShellLineEditor` + `P1` `replxx`: persistent session & lease heartbeat, `use <scope>`, schema-driven Tab completion/hints/highlighting, thread-safe async `[ALARM]`/`[LEASE]` print, two-phase `Ctrl-C`, `< script` batch mode); run `/tmp` canary, remote `asan`/`tsan` (`jw-x86-verify`), `OK3568-C` cross-build (`jw-ok3568-dev` zero-Python check), and archive OpenSpec | `instrument:FR-006..007`, `WS-004` | `backbone`, `daq`, `gateway`, `instrument`, `ui`: `2026-12-three-bus-naming-and-repl` | PTY + pipe REPL CTests, `muon dist --verify-canary`, remote `asan`+`tsan`, `muon dist --target ok3568`, `muon doctor` | done (2026-12-28) |

## Next

- Pending Owner merge review for shared branch `refactor/three-bus-naming-and-repl` across all 8 product repositories (`platform`, `contracts`, `backbone`, `core`, `daq`, `gateway`, `instrument`, `ui`), then mark `architecture-naming-and-repl` `completed` in `platform/work/index.yml`.
- Optional physical FX3 bench maneuver validation on `shentie-device-3` / `muon-150test` when hardware bench lease is scheduled.
