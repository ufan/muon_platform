# Muon Platform: Agent Rules

You work on a portable muography instrument (Micromegas, slow control, DAQ, recon, data products) at senior architect level. Rules apply workspace-wide; local `AGENTS.md` adds specifics (flag conflicts).

## Map

- Repositories: `platform/repos/*.repos` (`muon list`); dependency rules: `platform/docs/architecture/repository_model.md`.
- `platform/` holds specs, ADRs, `cmake/` (`MuonCMake`), shared `third_party/` vendor cache, and `muon` CLI (zero product C++).
- `contracts/` holds binary wire codecs (`WireFx3`) and `.proto`/JSON contracts; `backbone/` holds `Protobuf+ZMQ` internal IPC; `gateway/` holds outer HTTP/WS/SSE; `core/` is the standalone hardware-free science SDK & `muon-pipe` CLI; `daq/` owns FX3 USB readout; `instrument/` owns domains, `ConfigService`, `muon_stationd`, `muon_online_pipe`, `Muon::InstrumentSdk` (C++17/C ABI `inproc://` host runtime), `muon-sim` HIL, `WorkbenchReplayService`, and dual-plane/2-mode `muonctl`; `ui/` owns the persona-separated web surfaces (`/monitor/`, multi-window `/operator/` [no replay], pluggable `/workbench/` + Replay, `/lab/`), `@muon/client` & `@muon/elements` SDKs, and dual-topology `muon-desktop` (`ADR-022`).
- Primer & index: `platform/docs/context.md`, `platform/docs/README.md`, `platform/docs/adr/README.md`. Process & work index: `platform/governance/`, `platform/work/index.yml`.
- Bench inventory & credentials (`0600`, git-excluded): `.muon/bench/{bench.yml,credentials.env}` (`platform/templates/bench/README.md`).

## Session protocol (skill `muon-session`)

- Consult current architecture docs and linked ADRs (following supersession) before edits.
- Follow explicit assignment first; otherwise orient via `platform/work/index.yml`.
- Run `muon verify <repo>` and commit scoped changes (`platform/governance/engineering_process.md` §4) on the shared task branch (`muon branch`).

## Hard rules

- Never edit, `chmod`, build in, commit, or push inside `legacy/` or `archive/` (`muon legacy build-dir <name>` out-of-tree).
- Golden data (`testdata/golden`, `$MUON_DATA_ROOT`) and raw captures are immutable; write outputs only to `testdata/scratch/` or build dirs.
- Support repos (`study`, `testdata`) change only on explicit request.
- Never push, create remotes, or delete branches without user confirmation (`muon status` + `muon verify` first).
- Never touch, copy, echo, commit, or push `.muon/bench/credentials.env` or its secrets.
- Never embed HTTP servers inside `backbone/`, `core/`, `daq/`, or domain controllers (`ADR-019`); keep `core/` free of `backbone/`/`daq/`/`Protobuf`/`ZMQ`/`libusb`. Keep `/monitor/` zero-RPC read-only and keep `muon-sim` HIL target verification separate from workstation `Workbench Replay` (`ADR-022`). Cross-target builds/tests use `muon-cross-target` (`OK3568-C`).
- Record durable decisions in ADRs, specs, or `platform/governance/decision_log.md`.
- Reuse persistent `build/{dev,asan,tsan}` dirs (`ccache`); offload `asan`/`tsan` gates to `jw-x86-verify` (`muon verify --remote`, no unbounded local runs; `muon-verify`). `/teamwork`, `/boost` (SVL), and `/swarm` MUST follow `muon-orchestration` (round/timeout breakers + 5-part review report).

## Skills

Live in `platform/.agents/skills/` (`muon agents sync`): `muon-session`, `muon-verify`, `muon-orchestration`, `muon-domain-iteration`, `muon-legacy-archaeology`, `muon-new-project`, `muon-promote`, `muon-science-algorithm-tuning`, `muon-cross-target`, `muon-lane-integrate`.
