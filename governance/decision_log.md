# Decision log

Status: current (active decision log; [engineering process](engineering_process.md) §4). Every session skims this file, so keep it short.

## When to log

Log a decision only if all three hold:

1. The owner chose between real alternatives. Events and facts go in commit messages.
2. It constrains future work across sessions or repositories.
3. Its content or rationale is not fully captured by a document it changes.

Otherwise: a decision that changes a document is recorded by that edit and its commit message; a
consequential choice with alternatives becomes an ADR; an undecided question becomes an open point
in the owning document; an iteration item awaiting approval is a decision request in its iteration.

**Product or process.** This log belongs to the project process (`governance/`); it is never the
authority for the product. A product decision (requirements, architecture, interfaces, data formats,
scientific behaviour) may be logged when it is made, but must name its home in `docs/` or a component
repository, and lands there (engineering process §4). `log-only` is allowed only for process decisions.

## Format and lifecycle

One line, newest first: `YYYY-MM-DD [area] decision — why, when known. Home: <document> (pending) | <document> | log-only`.

- **Active:** listed below. `(pending)` marks a product decision its home does not state yet.
- **Folded:** once the home document states it, move the entry to [`decision_log/<year>.md`](decision_log/2026.md)
  with its home. Archived entries stay searchable for rationale.
- **Superseded:** replace the entry with the new one and archive the old one.

Fold entries at the end of each domain iteration, or when `muon doctor` warns (more than 30 active
entries). A product entry is never folded while its home is pending: land it first (skill `muon-promote`).
`muon doctor` warns about pending homes older than 30 days and about approved, unlanded decision
requests in completed iterations.

## Active decisions

- 2026-12-27 [architecture/science/governance] Settle `Muon::Observables` (`core/observables/`) as an open-set pre-inversion observables module in `MuonCore` (retiring the misleading `imaging` module label in `system_architecture.md` §5: tomographic density/image inversion requires external priors and belongs strictly to downstream applications, while `Muon::Observables` stays open via `Muon::Component` + `BatchFrame` to arbitrary future `Recon` outputs and newly mined observables); adopt `ADR-016` §3 Option A for `Muon::Io` exports (always-on `.edm`/`.mcap`/`.arrow` `nanoarrow`/`.csv`/`.json`/`.svg` + genuine optional `-DMUON_WITH_ROOT=ON` CERN ROOT and `-DMUON_WITH_ARROW=ON` Apache Parquet, deleting DIY binary encoders); and enforce tiered pre-execution planning plus zero-tolerance anti-fabrication / explicit mock lifecycle rules across machine-global and workspace charters. Home: `docs/architecture/system_architecture.md`, `governance/engineering_process.md`, `AGENTS.md`.

- 2026-12-27 [architecture/governance/audit] Post-4-lane stabilization proceeds strictly serially across 5 phases (`Phase 0 governance/ratchet -> Phase 1 P0 & 7x24 stop-bleed + OpenSpec archive -> Phase 2 Option 2A CMake Superbuild + 2 Proto libs [ADR-031] -> Phase 3A InstrumentCore/InstrumentSdk/ADR-030 subtractive unification -> Phase 3B MuonCore Imaging/Io & DesktopEngine shadow removal`) instead of mixing build refactoring with P0 fixes; formalize open goal-driven `muon-audit` (`Mode A/B/C/D/X`) and enforce an institutionalization ratchet (`governance.py` + `docs/audits/tech_debt_ledger.yml` in `muon doctor`, requiring `mechanized_as` on every resolved item) so prose rules cannot drift into dead letters across sessions. Home: `governance/engineering_process.md`, `iterations/2026-12-system-stabilization-iteration-1/proposal.md`, `docs/adr/ADR-031_cmake_superbuild_and_proto_consolidation.md`.

- 2026-12-26 [workflow/tooling/verification] Offload heavy x86_64 ASan/UBSan/TSan gates from laptops to dedicated Ubuntu 24.04 KVM VM `muon-verify-noble` (`jw-x86-verify`, `10 vCPU / 24 GiB / 80 GiB` SSD pool `muon-images`, cold baseline pool `muon-cold`, isolated from `forlinx-*` and `/data`) via `muon verify --remote` with tracked third-party suppressions (`platform/cmake/sanitizers/`) and local `MemAvailable` + `nice/ionice` throttling; chose `virsh`/KVM over Docker for hard isolation from production services and native `vm.mmap_rnd_bits=28`/`ptrace_scope=0`/`systemd`. Unify `/teamwork`, `/boost` (SVL `DeepCoder`/`DeepInvestigator`), and `/swarm` under shared skill `muon-orchestration` (tier-tagged subagent briefs, 3–5 round `P0`/`P1`-only & 20–30 min timeout circuit breakers, and mandatory 5-part Human-Readable Review Reports). Home: `governance/x86_64_remote_verify.md`, `governance/engineering_process.md`.

- 2026-12-22 [science/conditions/instrument/ui] Adopt the 4-ADR Scientific Conditions & Calibration Governance baseline (`ADR-026..029`): single-file SQLite v3 store & `.cond.db.zst` bundles (100% inline `json.zst`/`arrow.zst` payloads, `PRAGMA synchronous=NORMAL` stream WAL + explicit promotion `wal_checkpoint`), `[meta]+[calibration]+[params]` across `.cond.toml` & `ECSV 1.0` `.cond.ecsv` (RFC 8785 `[params]`-only `sha256` + per-window `cond_validity_windows.calibration_json`), canonical-only runtime + standalone `muon-legacy-convert`, 12 orthogonal built-in types (`station.*` [removing `[site]` from `station_topology.toml`], `gas.operating_state`, `planar.*` `chamber -> views[]`) + `.so` detector plugins, 1-hop CoW timeline branches + Lamport `cond_set_cuts`, 3-tier precedence (`P3 > P2 > P1`) with `[conditions.{sources,defaults,bindings}]` & `--pre-iov-grace-s` opt-in, preserved `ADR-025` 5-service gateway perimeter + streaming `/api/v1/conditions/bundle` (crypto-free in Waves 1–3; `Monocypher` Ed25519 deferred to sold untrusted-USB appliances), two-phase `0x04` canary + `CONTROLLED_QUIESCE_NOW` + `PROBATION` LKG auto-revert, 1-hour `.mcap` + `/conditions/stream_deltas`, 4-layer `muon.provenance.v1`, and `ExposureEpochSummary` (`IAcceptanceModel`). Home: `docs/adr/ADR-026_unified_conditions_architecture_iov_and_precedence.md`, `docs/adr/ADR-027_conditions_history_viewer_semantic_diff_and_offline_editor.md`, `docs/adr/ADR-028_canonical_condition_representation_formats_genesis_and_legacy_converter.md`, `docs/adr/ADR-029_calibration_lifecycle_management_certificates_and_cascade_governance.md`.

- 2026-12-17 [workflow/tooling] Standardize opt-in multi-session and `/swarm` parallel development on `<trunk>/.worktrees/<lane>/` (`muon wt`, `muon-workspace >= 0.2.1`) with branched `[rw]` worktrees (forbidding `main` and trunk's active branch), detached-HEAD `[ro]` product worktrees (Option A guardrails: generated `<lane>/AGENTS.md` active-lane scope + Claude/OpenCode edit-deny rules + per-worktree `pre-commit` hook + pre/post `muon verify` `check_ro_integrity()`), strict `--base`/`--repo-base` resolution (forbidding symbolic `HEAD`/`@`), zero-copy symlinks (`testdata/`, `study/`, `legacy/*`, `.muon/bench/`), cross-process `.muon/wt.lock` + atomic metadata writes, isolated `.muon/lane.env` & template-rendered `.muon/gateway.toml`, and exclusive sub-lockable bench leases (`.muon/bench/leases.yml`). Home: `governance/lanes.md`.

- 2026-12-14 [gateway/instrument/ui] Replace multi-user gateway IAM (`accounts.toml`, Argon2id/`libsodium`, Sign-In modals) with build-time opt-in `ISecurityPolicy` (`-DMUON_ENABLE_SECURITY=OFF` default compiling `NoopSecurityPolicy`; `ON` compiling `TokenMutationPolicy` with Bearer/unlock-cookie + `Sec-Fetch-Site`/`Origin` checks on mutating RPCs only while reads and ZMQ/WS/SSE data streams stay open to concurrent nodes); delete deprecated `StationService` and v1 `CampaignStateMachine` so `InstrumentCore` is the sole 4-region `hfsm2` engine with 128-bit CSPRNG session grants. Home: `docs/adr/ADR-025_control_authority_and_access_governance.md`.

- 2026-12-11 [deployment/gateway/instrument] Standardize 7x24 station service packaging on systemd templates (`install_systemd_units.sh --system|--user`), bounded eMMC/SSD ring retention across raw DAQ MCAP (`--max-retained-segments`/`--max-retained-bytes`), segmented track MCAP (`--tracks-max-retained-segments`), and SQLite telemetry WAL truncation (`PRAGMA wal_checkpoint(TRUNCATE)`), standalone `gateway.toml` (`CLI/envvar > gateway.toml > default`, with `ipc://%t` `XDG_RUNTIME_DIR` expansion), and cross-file preflight validation (`muon station validate`). Home: `templates/systemd/README.md`.

- 2026-12-10 [build/ok3568/verification] Track only wire/IDL schemas in Git (`contracts/wire/fx3/schema/fx3_wire.xml` deduced from ground-truth wire specs, plus `.proto` files; generated C++ stays git-ignored), use SHA-256-verified dev-host pre-generation (`pregen_host_codegen.sh` + `-DMUON_CODEGEN_PREGENERATED_DIR`) as an interim OK3568 cross-compile workflow (avoiding custom `commsdsl2comms` host builds on the vendor VM until a pinned CI container or custom Buildroot SDK supplies `host-protobuf` + `host-commsdsl`), and validate full-stack ARM64 deployments on hardware-less `ok3568-device-1` via a direct read-only MySQL/MongoDB + `.dat` live replay feeder (`muon_plant_replayd` + `muon_replay`) running on `jw-srv-dev`. Home: `governance/ok3568_cross_compile.md`.

- 2026-12-10 [science/qc/instrument] Standardize scientific histograms on `Boost.Histogram` (pImpl-isolated in `.cc`), modularize QC into `Muon::Qc` (`IQcComponent` registry + declarative TOML profiles + 5-state `UsabilityStatus`), support mixed detector variants (`0.4×384`, `0.8×512` 8-chip, `1.0×384`, `1.6×256`, TPC) with 3-zone spatial apertures and offline 5-stage `muon_calib tune` (`T1..T5`), adopt Two-Tier track quality scoring (Tier-1 explainable `analytic_baseline` default in `T1_standard_muon.toml`; Tier-2 learned MVA `gbdt_phys`/`mlp_phys`/`svd_qda` in `libmuon_mva_recon_plugin.so` + `T8_advanced_mva_muon.toml`), and default `CampaignConfig.alignment_policy` to `"stage_for_approval"`. Home: `docs/adr/ADR-021_unified_boost_histogram_alignment_lifecycle_and_modular_qc.md`.

- 2026-12-07 [architecture/ui] Split `contracts/proto/muon/v1/` into per-domain `SHARED` CMake targets (`Envelope`, `Common`, `Daq`, `Lv`, `Hv`, `Gas`, `Env`, `Vibration`, `Pose`, `Regime`, `Telemetry`, `Instrument`) with typed `service` declarations; isolate `Backbone` (`Envelope` only) and `Gateway` (dynamic `contracts.d/*.pb.bin`); organize `MuonCore` into 3 tiers (Readout Variant -> Detector Topology -> Universal `Recon`); adopt `uPlot v1.6.32` (`P1 > ECharts P2 > Plotly P3`) for the self-hosted `gateway/web/` desktop UI. *(§1 `SHARED` library granularity consolidated to `ContractsEnvelope` + `ContractsProto` by `ADR-031`, 2026-12-27.)* Home: `docs/adr/ADR-020_v3_modular_contracts_edm_layering_and_webui.md`.

- 2026-12-06 [instrument/verification] Use curated historical TBM records (`shentie.device_2_detector_api` and `analysis_tmp.shield_ring`, manually extracted from field TBM excavation logs and uploaded to the DB — not live PLC telemetry) to build a TBM PLC Simulator for replay development and verification — enables end-to-end testing of `muon_regimed`, `OperationalContext` regime transitions (`停止`/`拼装`/`掘进`), ring backfill, and `ExtrinsicsSynthesizer` without live TBM PLC access. Home: `docs/adr/ADR-018_multi_domain_instrument_context_pose_and_threshold_model.md`.

- 2026-12-04 [process] Two-stage technical stack evaluation & priority-ranked fallback stack (`x86_64` Ubuntu desktop + hardware bench first, then OK3568-C/ARM64 SBC cross-compile): Stage 1 surveys standards/tools (`search_web`) for 2–3 candidates per layer; Stage 2 verifies docs/source (`codebase-memory-mcp`) and prototypes via subagents, then ranks 2–3 verified candidates (`P1` > `P2` > `P3`) for owner confirmation — implementing `P1` as the baseline behind a clean interface and keeping `P2`/`P3` as vetted fallbacks if bench/dev exposes limits in `P1`. Home: `governance/engineering_process.md`.

- 2026-10-27 [process] Adopt the agent-native workflow gradually: review stays human in the loop (owner, or a separate agent session at the owner's request) until DAQ iteration 1 is complete; no agent review skill or delegation before then. Why: the project is still in its documentation and infrastructure phase; finish one iteration and fix more serious gaps first. Revisit at the end of DAQ iteration 1. Home: log-only.

- 2026-10-21 [workflow] Development is bottom-up, one domain at a time: DAQ first (rewrite from spec; legacy is reference only), then preprocess. Home: log-only.
- 2026-10-21 [repos] GitHub (`ufan`) is the default remote; legacy and support repositories may keep gitee or other remotes. Home: log-only.
