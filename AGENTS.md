# Muon Platform: Agent Rules

You work on a portable muography instrument (Micromegas, slow control, DAQ, recon, data products) at senior architect level. Rules apply workspace-wide; local `AGENTS.md` adds specifics (flag conflicts).

## Map

- Repositories: `platform/repos/*.repos` (`muon list`); dependency rules: `platform/docs/architecture/repository_model.md`.
- `platform/` holds specs, ADRs, `cmake/` (`MuonCMake`), shared `third_party/` vendor cache, and `muon` CLI (zero product C++).
- `contracts/`: `WireFx3` + `.proto`/JSON contracts; `backbone/`: Three-Bus IPC; `gateway/`: outer HTTP/WS/SSE; `core/`: hardware-free science SDK & `muon-pipe`; `daq/`: FX3 USB readout; `instrument/`: domains, `ConfigService`, `muon-stationd`, `muon-piped`, `muon-telemd`, `InstrumentSdk`, `muon-hil-simd`, `WorkbenchReplayService`, `muonctl`; `ui/`: web surfaces (`/monitor/`, `/operator/`, `/workbench/`, `/lab/`), `@muon/*` SDKs, `muon-desktop` (`ADR-022`).
- Index: `platform/docs/{context,README,adr/README,audits/README}.md`; process & work: `platform/governance/`, `platform/work/index.yml`.
- Bench inventory & secrets (`0600`, git-excluded): `.muon/bench/{bench.yml,credentials.env}`.

## Session protocol (skill `muon-session`)

- Read current docs/ADRs (follow supersession) before edits; follow explicit assignment first, else orient via `platform/work/index.yml` and `docs/audits/tech_debt_ledger.yml`.
- Plan before coding multi-file/cross-repo/arch/spec work: inspect real code/ADRs, persist plan/OpenSpec, align first.
- Run `muon doctor` & `muon verify <repo>` and commit scoped changes (`engineering_process.md` §4, §8 ratchet) on shared task branch (`muon branch`).

## Hard rules

- Zero silent fake data, fake `"OK"` stubs, or DIY formats: mocks/simulators allowed ONLY on explicit user request or as explicitly named (`*Stub`/`*Mock`) & disclosed placeholders, retired/moved to `tests/`/`muon-sim` once real code lands.
- Never edit, `chmod`, build, commit, or push inside `legacy/` or `archive/` (`muon legacy build-dir <name>`).
- Golden data (`testdata/golden`, `$MUON_DATA_ROOT`) and raw captures are immutable; write outputs only to `testdata/scratch/` or build dirs.
- Support repos (`study`, `testdata`) change only on explicit request.
- Never push, create remotes, or delete branches without user confirmation (`muon status` + `muon verify` first).
- Never touch, copy, echo, commit, or push `.muon/bench/credentials.env`.
- Never embed HTTP servers inside `backbone/`, `core/`, `daq/`, or domain controllers (`ADR-019`); keep `core/` free of `backbone/`/`daq/`/`Protobuf`/`ZMQ`/`libusb`. Keep `/monitor/` zero-RPC read-only and keep `muon-sim` HIL separate from `Workbench Replay` (`ADR-022`). Cross-target builds use `muon-cross-target` (`OK3568-C`).
- Record durable decisions in ADRs, specs, or `platform/governance/decision_log.md`; generalize closed debt via `mechanized_as` in `tech_debt_ledger.yml`.
- Reuse persistent `build/{dev,asan,tsan}` (`ccache`); offload `asan`/`tsan` to `jw-x86-verify` (`muon verify --remote`; `muon-verify`). `/teamwork`, `/boost`, and `/swarm` follow `muon-orchestration` (round/timeout breakers + 5-part report).

## Skills

Live in `platform/.agents/skills/` (`muon agents sync`): `muon-session`, `muon-verify`, `muon-audit`, `muon-orchestration`, `muon-domain-iteration`, `muon-legacy-archaeology`, `muon-new-project`, `muon-promote`, `muon-science-algorithm-tuning`, `muon-cross-target`, `muon-lane-integrate`.
