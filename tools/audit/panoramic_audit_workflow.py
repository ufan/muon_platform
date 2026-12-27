"""Reusable parameterized panoramic multi-repo read-only audit workflow (`run_workflow`).

Invocation via Antigravity `run_workflow`:
  - `ScriptPath`: `<workspace>/platform/tools/audit/panoramic_audit_workflow.py`
  - `Args` (all optional):
      - `workspace`: absolute workspace root path (defaults to current working directory)
      - `focus`: extra focus prompt appended to every lens (e.g. "verify Phase 1 P0 closures")
      - `lenses`: list of lens IDs to run (defaults to all 6 lenses: L1..L6)
      - `max_seconds`: budget timeout in seconds (default 1500)
      - `max_agents`: budget agent cap (default 8)
"""

import json
import os

WORKSPACE = args.get("workspace") or os.getcwd()
FOCUS = (args.get("focus") or "").strip()
SELECTED_LENSES = args.get("lenses")
MAX_SECONDS = int(args.get("max_seconds") or 1500)
MAX_AGENTS = int(args.get("max_agents") or 8)

FOCUS_BLOCK = f"\nADDITIONAL AUDIT FOCUS FOR THIS RUN:\n{FOCUS}\n" if FOCUS else ""

COMMON_RULES = f"""You are an independent senior systems & software architect auditing the Muon Platform workspace at `{WORKSPACE}`.

STRICT OPERATING CONSTRAINTS (MANDATORY):
1. STRICTLY READ-ONLY: Do NOT create, edit, chmod, or delete any file. Do NOT run any build, compile, ctest, sanitizer, npm build, or git mutation command. Do NOT touch `.muon/bench/credentials.env` or `legacy/`.
2. LIVE CODE VERIFICATION: Inspect actual trunk files under `{WORKSPACE}/<repo>/`. Read `platform/docs/audits/tech_debt_ledger.yml` first to reconcile open/quarantined/resolved items. Prefer `codebase-memory-mcp` (`search_graph`, `get_code_snippet`, `trace_path`, `get_file_outline`) and `read_file`, plus fast read-only shell commands (`rg`, `git log -n 5`, `wc -l`). Never repeat an old audit claim without verifying live lines.
3. DUAL AUDIT POSTURE (守正对账 + 破框反思):
   - Convergent check: verify real cross-repo seam bugs, half-wired features, UX/DX footguns, doc drift, and residual technical debt.
   - First-principles / Challenger check: do NOT treat existing ADRs, module boundaries, or abstractions as untouchable dogma. Explicitly call out over-engineering, entangled layering, redundant concepts, or structural boundaries that should be simplified or redesigned.
4. LANGUAGE & EVIDENCE: Write titles, impacts, reflections, and recommendations in clear, concise Chinese (keeping technical identifiers, symbols, and file paths exact). Every finding MUST cite exact repo-relative file paths and line numbers.
5. OUTPUT: Call `finish` with a JSON object matching the required schema (5-10 deduplicated high-signal findings ranked P0 -> P1 -> P2).
{FOCUS_BLOCK}"""

AUDIT_SCHEMA = {
    "type": "object",
    "required": [
        "lens_id",
        "executive_assessment",
        "ledger_reconciliation",
        "findings",
        "architectural_reflections",
        "mechanization_candidates",
        "top_priorities",
    ],
    "properties": {
        "lens_id": {"type": "string"},
        "executive_assessment": {"type": "string"},
        "ledger_reconciliation": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["ledger_id", "status_on_main", "evidence"],
                "properties": {
                    "ledger_id": {"type": "string"},
                    "status_on_main": {
                        "type": "string",
                        "enum": [
                            "RESOLVED",
                            "PARTIALLY_RESOLVED",
                            "STILL_OPEN",
                            "REGRESSED_OR_NEW_SEAM_ISSUE",
                        ],
                    },
                    "evidence": {"type": "string"},
                },
            },
        },
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "required": [
                    "id",
                    "severity",
                    "category",
                    "repos",
                    "title",
                    "detail_and_impact",
                    "evidence_paths",
                    "recommendation",
                ],
                "properties": {
                    "id": {"type": "string"},
                    "severity": {"type": "string", "enum": ["P0", "P1", "P2"]},
                    "category": {
                        "type": "string",
                        "enum": [
                            "BUG_OR_SAFETY",
                            "CROSS_REPO_SEAM",
                            "ARCH_OVERENGINEERING_OR_ENTANGLEMENT",
                            "UX_FOOTGUN",
                            "DX_EXTENSIBILITY_OR_DOC_DRIFT",
                            "TECH_DEBT_OR_OPS",
                        ],
                    },
                    "repos": {"type": "array", "items": {"type": "string"}},
                    "title": {"type": "string"},
                    "detail_and_impact": {"type": "string"},
                    "evidence_paths": {"type": "array", "items": {"type": "string"}},
                    "recommendation": {"type": "string"},
                },
            },
        },
        "architectural_reflections": {"type": "array", "items": {"type": "string"}},
        "mechanization_candidates": {"type": "array", "items": {"type": "string"}},
        "top_priorities": {"type": "array", "items": {"type": "string"}},
    },
}

ALL_LENSES = [
    {
        "id": "L1",
        "role": "Lens 1: System Architecture & Cornerstone (contracts + backbone + DAG)",
        "prompt": COMMON_RULES + """
YOUR ASSIGNED LENS (`L1_SYSTEM_CORNERSTONE`):
Audit the 8-repo dependency DAG (`platform/docs/architecture/repository_model.md`, active ADRs) and cornerstone repositories `contracts/` and `backbone/` (plus their coupling with downstream consumers). Check schema/proto single-source-of-truth, authority token symmetry, plugin ABI seams, sanitizer hygiene, reactor threading, queue bounds, multipart `EINTR` handling, and IPC zero-copy claims. Challenge excessive repo/target granularity where simplification pays off.
""",
    },
    {
        "id": "L2",
        "role": "Lens 2: Science Core & DAQ Data Plane (core + daq + online_pipe)",
        "prompt": COMMON_RULES + """
YOUR ASSIGNED LENS (`L2_SCIENCE_AND_DAQ_DATAPLANE`):
Audit the end-to-end scientific and acquisition data plane across `core/`, `daq/`, and `instrument/online_pipe/`. Verify `core/` purity (zero IPC/USB/Protobuf links), `Muon::Conditions` / `Muon::Imaging` / `Muon::Io` completeness, threshold polarity alignment (`lab_absolute` vs `field_relative`), `stationd -> daqd` config passthrough, `McapFileSource` memory bounds, replay timestamp fidelity, and hardware-extension readiness for future readout boards.
""",
    },
    {
        "id": "L3",
        "role": "Lens 3: Control Plane, Hardware Domains, Gateway & SDK (instrument + gateway)",
        "prompt": COMMON_RULES + """
YOUR ASSIGNED LENS (`L3_CONTROL_DOMAINS_GATEWAY_SDK`):
Audit `instrument/` and `gateway/`: `InstrumentCore` vs any lingering legacy coordinators/stub SDK FSMs, N-instance `extra_*` domain safety interlocks and HV write locks, negative-polarity HV math, `IDomainBackend` / `BoardSessionRegistry` parity, `gateway` perimeter enforcement (`ADR-025` RBAC/anti-spoofing), streaming endpoint bounds, and duplicated topic/error-code routing tables.
""",
    },
    {
        "id": "L4",
        "role": "Lens 4: User & Operator Experience (4 Web/Desktop UIs + CLIs + Runbooks)",
        "prompt": COMMON_RULES + """
YOUR ASSIGNED LENS (`L4_USER_OPERATOR_SCIENTIST_UX`):
Audit from the perspective of `/monitor/` observers, `/operator/` operators, `/workbench/` engineers, `/lab/` & `muon-desktop` physicists, and `muonctl` / `muon_daqctl` / `muon-pipe` CLI users. Verify zero fake-data injection (`ADR-008`), `/monitor/` zero-RPC purity, `ADR-030` capability adaptation, theme contrast & sensor-unit correctness, remote Case 1 control paths, and CLI/systemd socket defaults.
""",
    },
    {
        "id": "L5",
        "role": "Lens 5: Developer Experience, Extensibility & Documentation Truth",
        "prompt": COMMON_RULES + """
YOUR ASSIGNED LENS (`L5_DEVELOPER_DX_AND_DOC_TRUTH`):
Audit onboarding clarity, accuracy of `SPEC.md` / `system_architecture.md` / `openspec/specs/` versus live code, build system ergonomics (`CMakeSuperbuild` / `CMakePresets.json` / configure-time sub-builds / hardcoded user paths), and concrete extension friction when adding a new slow-control board, DAQ board, or RPC/topic.
""",
    },
    {
        "id": "L6",
        "role": "Lens 6: Maintainer, 7x24 Operations, Packaging & Zero-Tech-Debt Hygiene",
        "prompt": COMMON_RULES + """
YOUR ASSIGNED LENS (`L6_MAINTAINER_ZERO_DEBT_AND_OPS`):
Audit 7x24 eMMC wear/pruning (MCAP, SQLite WAL, logs), systemd permissions/targets/udev, cross-target fragment hygiene (`muon_ok3568_fragment.config`), packaging/install collisions, OpenSpec & iteration ledger accuracy, stale worktrees, dead code, and propose new fast (< 2 s) programmatic checks for `platform/tools/muon/src/muon_cli/governance.py`.
""",
    },
]

ACTIVE_LENSES = (
    [lens for lens in ALL_LENSES if lens["id"] in set(SELECTED_LENSES)]
    if SELECTED_LENSES
    else ALL_LENSES
)


async def run_audit(scope):
    phase("Parallel Panoramic Read-Only System Audit")
    log(f"Running {len(ACTIVE_LENSES)} read-only lenses on {WORKSPACE}...")
    results = await parallel(
        ACTIVE_LENSES,
        lambda item: agent(
            prompt=item["prompt"],
            schema=AUDIT_SCHEMA,
            role=item["role"],
            type_name="self",
            workspace="inherit",
        ),
    )
    usage = tokens_used(scope)
    log(f"Completed {len(results)} lenses. Tokens used: {usage}")
    return {"tokens": usage, "results": results}


try:
    out = await with_budget(run_audit, max_agents=MAX_AGENTS, max_seconds=MAX_SECONDS)
    print(json.dumps(out, ensure_ascii=False, indent=2))
except BudgetExceeded as exc:
    log(f"Audit workflow hit budget/time limit: {exc}")
    raise
