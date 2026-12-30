"""Category-level governance & architecture invariants with a ratchet ledger (`muon doctor`).

Converts prose rules in `platform/governance/engineering_process.md` into fast (< 2 s)
programmatic checks:
  - INV-GOV-01: OpenSpec trunk hygiene (no unarchived changes on `main`, no dangling `Depends on:`).
  - INV-GOV-02: Active/stable component repositories carry baseline specs in `openspec/specs/`.
  - INV-GOV-03: No unlanded `approved` decision requests across ALL iterations, and no leftover
                clean merged `.worktrees/*` lanes.
  - INV-GOV-04: Tech-debt & institutionalization ledger (`docs/audits/tech_debt_ledger.yml`) schema
                validity and mandatory `mechanized_as` closure proof (NEVER quarantines itself).
  - INV-GOV-05: Cross-repo Dual-SSOT knowledge & dataset reference integrity (`study:*`,
                `platform:*`, `testdata:<id>@v<N>`, and `study/sources/*/datapackage.json`
                `external_origins[]` / `testdata_refs` active-status & digest parity).
  - INV-ARCH-01: Deployment template `@PREFIX@/bin/<exe>` refs resolve to real CMake targets.
  - INV-ARCH-02: No sanitizer anti-tamper hooks (`__tsan_default_*`, `__tsan_acquire/release`, ...)
                 in non-test production C/C++ sources or public headers.
  - INV-ARCH-03: No fake track/MC synthesis (`EnsureNonEmptyTracks`, `std::mt19937*`) inside
                 non-simulator runtime paths (`daq/src`, `gateway/src`, `instrument/online_pipe`,
                 `ui/desktop/src`).
  - INV-ARCH-04: CMakePresets.json matrix parity across C++ product repos.
  - INV-ARCH-05: No configure-time nested `execute_process(... --build ...)` or hardcoded developer
                 `/home/<user>/` paths inside CMake build files (excluding `tests/` and VM users).
  - INV-ARCH-06: Control-plane & contract codegen parity (`.proto` -> `@muon/contracts` `*_pb.ts`
                 + `wire_json_pb.ts`, and permanent retirement of duplicate `protocol/src/types.ts`
                 and `instrument_coordinator` / `station_poller`).
  - INV-ARCH-07: Single-source `Muon::Observables` & `Muon::Io` Option-A export purity (permanent
                 retirement of `ui/desktop/src/export_writers.{hh,cc}` and zero DIY Parquet/ROOT
                 binary container byte-packers outside `core/io/`).
  - INV-ARCH-08: Third-party SBOM manifest (`platform/third_party/LICENSES.yml`) 1:1 coverage and
                 strict dynamic-linking boundary (`dynamic_only`) for LGPL dependencies (`libmodbus`,
                 `libusb-1.0`), forbidding static `.a` linkage or unapproved GPL/AGPL vendoring.
  - INV-ARCH-09: Naming constitution, Three-Bus/daemon taxonomy & `x86_64`-only Python SDK boundary
                 (`ADR-032`, `ADR-033`): `kebab-case` / `muonctl` installed executables, 1:1
                 `muon-<role>d` systemd units, `bench_direct_domain_rpc != true` in production
                 `gateway.toml`, zero retired C++ namespaces / Backbone headers, and Python SDK
                 disabled on embedded cross presets & `muon_provide_nanobind`.

Baseline items listed in `tech_debt_ledger.yml` (`status: open | in_progress`) with matching
`quarantined_checks` keys surface visibly as `[--]` advisories without masking ANY new regression,
which immediately fails `muon doctor` (`[!!]`).
"""

import json
import os
import re

import yaml

from . import worktrees

LEDGER_REL = os.path.join("docs", "audits", "tech_debt_ledger.yml")
VALID_SEVERITIES = frozenset({"P0", "P1", "P2", "ARCH"})
VALID_STATUSES = frozenset({"open", "in_progress", "resolved"})
VALID_MECHANIZED_KINDS = frozenset({
    "doctor_invariant",
    "cmake_link_assert",
    "schema_ci",
    "openspec_contract",
    "adr_or_process",
    "regression_test",
})

EXEMPT_OPENSPEC_REPOS = frozenset({"platform", "contracts"})
CPP_PRODUCT_REPOS = frozenset({"contracts", "backbone", "gateway", "core", "daq", "instrument", "ui"})
NO_SYNTHETIC_RNG_PREFIXES = (
    os.path.join("core", "calibration"),
    os.path.join("core", "io"),
    os.path.join("core", "monitoring"),
    os.path.join("core", "observables"),
    os.path.join("core", "preprocess"),
    os.path.join("core", "qc"),
    os.path.join("daq", "src"),
    os.path.join("gateway", "src"),
    os.path.join("instrument", "src"),
    os.path.join("instrument", "online_pipe"),
    os.path.join("ui", "desktop", "src"),
)
NO_IMPLICIT_MOCK_PREFIXES = (
    "core",
    os.path.join("daq", "src"),
    os.path.join("gateway", "src"),
    os.path.join("instrument", "src"),
    os.path.join("instrument", "online_pipe"),
    os.path.join("ui", "desktop", "src"),
    os.path.join("ui", "web", "packages"),
    os.path.join("ui", "web", "apps"),
)
SANCTIONED_SIM_SUBSTRINGS = (
    "muon-sim",
    "muon_sim",
    "mock_fx3_board_adapter",
    "/devtools/",
)
SKIP_DIRS = frozenset({".git", "build", "third_party", "node_modules", "_deps", "dist", "__pycache__"})
CPP_EXTS = (".h", ".hh", ".hpp", ".hxx", ".c", ".cc", ".cpp", ".cxx")
CODE_EXTS = CPP_EXTS + (".ts", ".tsx")

RE_DEPENDS_LINE = re.compile(r"Depends on:\s*([^\n:]+)", re.I)
RE_DEP_REF = re.compile(r"(?:^|[\s`(,])([a-z][a-z0-9_-]*)/([A-Za-z0-9][A-Za-z0-9._-]*)(?=$|[\s`),.;:])")
RE_DEPLOY_BIN = re.compile(r"@PREFIX@/bin/([A-Za-z0-9_.-]+)")
RE_RETIRED_STATION_ID = re.compile(r"\bshentie-device-[34]\b")
REQUIRED_CFG_BUILD_PRESETS = frozenset({"dev", "release", "asan", "tsan", "cross"})
REQUIRED_TEST_PRESETS = frozenset({"dev", "release", "asan", "tsan"})
RE_ADD_EXE = re.compile(r"\badd_executable\s*\(\s*([A-Za-z0-9_.-]+)")
RE_OUTPUT_NAME = re.compile(r'\bOUTPUT_NAME\s+"?([A-Za-z0-9_.-]+)"?')
RE_SANITIZER_TAMPER = re.compile(
    r"\b(?:__(?:tsan|asan|ubsan|lsan)_default_(?:options|suppressions)|__tsan_(?:acquire|release))\b"
)
RE_FAKE_DATA = re.compile(r"\b(?:EnsureNonEmpty[A-Za-z0-9_]*|std::mt19937(?:_64)?)\b")
RE_IMPLICIT_MOCK = re.compile(
    r"\b(?:EnsureNonEmpty[A-Za-z0-9_]*|(?:class|struct)\s+[A-Za-z0-9_]*(?:Mock|Stub|Fake)[A-Za-z0-9_]*)\b"
)
RE_DIY_BINARY_CONTAINER = re.compile(
    r'(?:"StreamerInfo"|\bWriteParquetTrackFile\b|\bWriteRootHistogramFile\b)'
)
RETIRED_DESKTOP_EXPORT_FILES = (
    "ui/desktop/src/export_writers.hh",
    "ui/desktop/src/export_writers.cc",
)
RE_CMAKE_NESTED_BUILD = re.compile(r"\bexecute_process\s*\([^)]*--build\b", re.S)
RE_CMAKE_USER_HOME = re.compile(r"/home/(?!forlinx\b|muon\b)[A-Za-z0-9_.-]+/")
RETIRED_CONTROL_PLANE_FILES = (
    "ui/web/packages/protocol/src/types.ts",
    "instrument/include/muon/instrument/instrument_coordinator.hh",
    "instrument/include/muon/instrument/station_poller.hh",
    "instrument/src/instrument_coordinator.cc",
    "instrument/src/instrument_coordinator_bridge.cc",
    "instrument/src/station_poller.cc",
)


def _git_branch(path):
    import subprocess

    r = subprocess.run(["git", "-C", path, "branch", "--show-current"], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def _should_skip_dir(dirname):
    return dirname in SKIP_DIRS or dirname.startswith("build-") or dirname.startswith("build_")


def _has_test_segment(rel_parts):
    return any(p in ("tests", "test", "testing") for p in rel_parts)


def load_ledger(ws):
    """Load and validate `platform/docs/audits/tech_debt_ledger.yml`.

    Returns `(active_quarantines, ledger_errors, present)`:
      - `active_quarantines`: dict mapping check key -> `"<id> (<phase>)"`
      - `ledger_errors`: list of unquarantinable `INV-GOV-04` error strings
      - `present`: True if the ledger file exists
    """
    if not ws.hub:
        return {}, [], False
    path = os.path.join(ws.hub.abspath, LEDGER_REL)
    if not os.path.isfile(path):
        return {}, [], False
    try:
        with open(path, encoding="utf-8") as fh:
            doc = yaml.safe_load(fh)
    except (OSError, yaml.YAMLError) as exc:
        return {}, [f"INV-GOV-04:ledger unreadable YAML ({exc})"], True
    if not isinstance(doc, dict) or not isinstance(doc.get("items"), list):
        return {}, ["INV-GOV-04:ledger must be a mapping with an `items` list"], True

    quarantines = {}
    errors = []
    seen_ids = set()
    for idx, item in enumerate(doc["items"]):
        if not isinstance(item, dict):
            errors.append(f"INV-GOV-04:items[{idx}] must be a mapping")
            continue
        item_id = str(item.get("id") or "").strip()
        if not item_id:
            errors.append(f"INV-GOV-04:items[{idx}] missing `id`")
            continue
        if item_id in seen_ids:
            errors.append(f"INV-GOV-04:{item_id} duplicate id")
            continue
        seen_ids.add(item_id)

        for field in ("severity", "failure_class", "phase", "repos", "status", "title"):
            val = item.get(field)
            if val is None or val == "" or (field == "repos" and not isinstance(val, list)):
                errors.append(f"INV-GOV-04:{item_id} missing or invalid `{field}`")
        if item.get("severity") not in VALID_SEVERITIES:
            errors.append(f"INV-GOV-04:{item_id} invalid severity `{item.get('severity')}`")
        status = item.get("status")
        if status not in VALID_STATUSES:
            errors.append(f"INV-GOV-04:{item_id} invalid status `{status}`")
            continue

        qchecks = item.get("quarantined_checks") or []
        if not isinstance(qchecks, list) or not all(isinstance(q, str) and q.strip() for q in qchecks):
            errors.append(f"INV-GOV-04:{item_id} `quarantined_checks` must be a list of non-empty strings")
            qchecks = []

        if status == "resolved":
            if qchecks:
                errors.append(f"INV-GOV-04:{item_id} resolved item must have empty `quarantined_checks`")
            if not str(item.get("resolved_commit") or "").strip():
                errors.append(f"INV-GOV-04:{item_id} resolved item requires non-empty `resolved_commit`")
            mech = item.get("mechanized_as")
            if not isinstance(mech, dict):
                errors.append(f"INV-GOV-04:{item_id} resolved item requires `mechanized_as` mapping")
            else:
                kind = str(mech.get("kind") or "").strip()
                if kind not in VALID_MECHANIZED_KINDS:
                    errors.append(f"INV-GOV-04:{item_id} invalid mechanized_as.kind `{kind}`")
                for mk in ("target", "verification", "lesson"):
                    if not str(mech.get(mk) or "").strip():
                        errors.append(f"INV-GOV-04:{item_id} resolved item missing mechanized_as.{mk}")
        else:
            label = f"{item_id} ({item.get('phase', '?')})"
            for qk in qchecks:
                quarantines.setdefault(qk.strip(), label)

    return quarantines, errors, True


def _finding(key, inv, msg, hint, quarantines):
    return {
        "key": key,
        "invariant": inv,
        "message": msg,
        "hint": hint,
        "quarantined_by": quarantines.get(key),
    }


def _check_openspec(ws, quarantines):
    """INV-GOV-01 (trunk unarchived & dangling deps) and INV-GOV-02 (active repo baseline specs)."""
    f1, f2 = [], []
    by_path = {r.path: r for r in ws.repos if r.cloned}
    for r in ws.repos:
        if not (r.is_dev and r.cloned):
            continue
        cur_branch = _git_branch(r.abspath)
        changes_dir = os.path.join(r.abspath, "openspec", "changes")
        if os.path.isdir(changes_dir):
            for entry in sorted(os.listdir(changes_dir)):
                if entry == "archive" or entry.startswith("."):
                    continue
                chg_dir = os.path.join(changes_dir, entry)
                prop = os.path.join(chg_dir, "proposal.md")
                if not (os.path.isdir(chg_dir) and os.path.isfile(prop)):
                    continue
                if cur_branch == "main":
                    key = f"INV-GOV-01:unarchived:{r.path}/{entry}"
                    f1.append(_finding(
                        key, "INV-GOV-01",
                        f"unarchived OpenSpec change on `main`: {r.path}/{entry}",
                        "archive via /opsx:archive after approval or keep work on a task branch",
                        quarantines,
                    ))
                try:
                    text = open(prop, encoding="utf-8").read()
                except OSError:
                    continue
                for line in text.splitlines():
                    m = RE_DEPENDS_LINE.search(line)
                    if not m:
                        continue
                    for dep_repo, dep_name in RE_DEP_REF.findall(m.group(1)):
                        target = by_path.get(dep_repo)
                        if target is None:
                            continue
                        live_dep = os.path.isdir(os.path.join(target.abspath, "openspec", "changes", dep_name))
                        arch_dir = os.path.join(target.abspath, "openspec", "changes", "archive")
                        arch_dep = False
                        if os.path.isdir(arch_dir):
                            arch_dep = any(dep_name in a for a in os.listdir(arch_dir))
                        if not live_dep and not arch_dep:
                            key = f"INV-GOV-01:dangling_dep:{r.path}/{entry}->{dep_repo}/{dep_name}"
                            f1.append(_finding(
                                key, "INV-GOV-01",
                                f"dangling OpenSpec dependency: {r.path}/{entry} -> {dep_repo}/{dep_name}",
                                "create the missing OpenSpec change or remove the stale Depends on reference",
                                quarantines,
                            ))
        if r.path not in EXEMPT_OPENSPEC_REPOS and r.maturity in ("active", "stable"):
            spec_root = os.path.join(r.abspath, "openspec", "specs")
            if os.path.isdir(spec_root):
                has_md = False
                for dirpath, dirnames, filenames in os.walk(spec_root):
                    dirnames[:] = [d for d in dirnames if not d.startswith(".")]
                    if dirpath != spec_root and any(fn.endswith(".md") for fn in filenames):
                        has_md = True
                        break
                if not has_md:
                    key = f"INV-GOV-02:{r.path}"
                    f2.append(_finding(
                        key, "INV-GOV-02",
                        f"maturity `{r.maturity}` repo `{r.path}` has empty openspec/specs/",
                        "baseline at least one capability spec in openspec/specs/<cap>/spec.md",
                        quarantines,
                    ))
    return f1, f2


def _check_iterations_and_lanes(ws, quarantines):
    """INV-GOV-03: unlanded approved decision requests across ALL iterations & leftover merged lanes."""
    findings = []
    if ws.hub:
        index_path = os.path.join(ws.hub.abspath, "work", "index.yml")
        if os.path.isfile(index_path):
            try:
                index = yaml.safe_load(open(index_path, encoding="utf-8")) or {}
            except (OSError, yaml.YAMLError):
                index = {}
            for it in index.get("iterations") or []:
                prop_rel = it.get("proposal")
                if not prop_rel:
                    continue
                prop_path = os.path.join(ws.topdir, prop_rel)
                if not os.path.isfile(prop_path):
                    continue
                try:
                    text = open(prop_path, encoding="utf-8").read()
                except OSError:
                    continue
                cols = None
                for line in text.splitlines():
                    if not line.startswith("|"):
                        cols = None
                        continue
                    cells = [c.strip() for c in line.strip().strip("|").split("|")]
                    if cols is None:
                        cols = cells if {"Id", "Lands in", "Status"} <= set(cells) else []
                    elif cols and len(cells) == len(cols) and not set(cells[0]) <= set("-: "):
                        row = dict(zip(cols, cells))
                        if row["Status"].startswith("approved") and row["Lands in"] not in ("", "—", "-"):
                            it_id = it.get("id", "?")
                            key = f"INV-GOV-03:unlanded:{it_id}/{row['Id']}"
                            findings.append(_finding(
                                key, "INV-GOV-03",
                                f"approved unlanded decision request: {it_id}/{row['Id']} -> {row['Lands in']}",
                                "land it in its home document (skill muon-promote) and mark `landed — <commit>`",
                                quarantines,
                            ))
    if not getattr(ws, "is_lane", False):
        for lane in worktrees.summarize_lanes(ws):
            state = lane.get("state") or ""
            if state == "clean, merged->main" and not lane.get("hw"):
                name = lane.get("name", "?")
                key = f"INV-GOV-03:merged_lane:{name}"
                findings.append(_finding(
                    key, "INV-GOV-03",
                    f"clean merged lane worktree left behind: .worktrees/{name}",
                    f"remove after owner confirmation via `muon wt rm {name}`",
                    quarantines,
                ))
    return findings


def _check_deploy_cmake_refs(ws, quarantines):
    """INV-ARCH-01: `@PREFIX@/bin/<exe>` in `platform/templates/` resolves to real CMake targets."""
    if not ws.hub:
        return [], False
    tpl_dir = os.path.join(ws.hub.abspath, "templates")
    if not os.path.isdir(tpl_dir):
        return [], False
    cpp_repos = [r for r in ws.repos if r.is_dev and r.cloned and r.path in CPP_PRODUCT_REPOS]
    if not cpp_repos:
        return [], False

    referenced = {}
    for dirpath, dirnames, filenames in os.walk(tpl_dir):
        dirnames[:] = [d for d in dirnames if not _should_skip_dir(d)]
        for fn in sorted(filenames):
            fp = os.path.join(dirpath, fn)
            try:
                text = open(fp, encoding="utf-8", errors="ignore").read()
            except OSError:
                continue
            for exe in RE_DEPLOY_BIN.findall(text):
                referenced.setdefault(exe, os.path.relpath(fp, ws.topdir))
    systemd_dir = os.path.join(tpl_dir, "systemd")
    retired_hits = []
    if os.path.isdir(systemd_dir):
        for fn in sorted(os.listdir(systemd_dir)):
            fp = os.path.join(systemd_dir, fn)
            if not os.path.isfile(fp):
                continue
            try:
                text = open(fp, encoding="utf-8", errors="ignore").read()
            except OSError:
                continue
            m = RE_RETIRED_STATION_ID.search(text)
            if m:
                retired_hits.append((os.path.relpath(fp, ws.topdir).replace(os.sep, "/"), m.group(0)))
    if not referenced and not retired_hits:
        return [], False

    targets = set()
    for r in cpp_repos:
        for dirpath, dirnames, filenames in os.walk(r.abspath):
            dirnames[:] = [d for d in dirnames if not _should_skip_dir(d)]
            for fn in filenames:
                if fn != "CMakeLists.txt" and not fn.endswith(".cmake"):
                    continue
                fp = os.path.join(dirpath, fn)
                try:
                    text = open(fp, encoding="utf-8", errors="ignore").read()
                except OSError:
                    continue
                targets.update(RE_ADD_EXE.findall(text))
                targets.update(RE_OUTPUT_NAME.findall(text))

    findings = []
    for exe in sorted(referenced):
        if exe not in targets:
            key = f"INV-ARCH-01:{exe}"
            findings.append(_finding(
                key, "INV-ARCH-01",
                f"deployment template references missing CMake executable `{exe}` ({referenced[exe]})",
                "update the template or restore the target so systemd ExecStart/flags stay valid",
                quarantines,
            ))
    if retired_hits:
        rel_f, sid = retired_hits[0]
        findings.append(_finding(
            "INV-ARCH-01:hardcoded_station_id", "INV-ARCH-01",
            f"systemd template hardcodes retired prototype station ID `{sid}` ({rel_f})",
            "use a neutral placeholder such as `station-unconfigured` in templates/systemd/",
            quarantines,
        ))
    return findings, True


def _check_cmake_presets(ws, quarantines):
    """INV-ARCH-04: CMakePresets.json matrix parity across C++ product repositories."""
    findings = []
    ran = False
    for r in ws.repos:
        if not (r.is_dev and r.cloned and r.path in CPP_PRODUCT_REPOS):
            continue
        pfile = os.path.join(r.abspath, "CMakePresets.json")
        if not os.path.isfile(pfile):
            continue
        ran = True
        try:
            doc = json.load(open(pfile, encoding="utf-8"))
        except (OSError, ValueError) as exc:
            findings.append(_finding(
                f"INV-ARCH-04:{r.path}", "INV-ARCH-04",
                f"{r.path}/CMakePresets.json unreadable JSON ({exc})",
                "fix JSON syntax in CMakePresets.json",
                quarantines,
            ))
            continue
        cfg = {x.get("name") for x in (doc.get("configurePresets") or []) if isinstance(x, dict)}
        bld = {x.get("name") for x in (doc.get("buildPresets") or []) if isinstance(x, dict)}
        tst = {x.get("name") for x in (doc.get("testPresets") or []) if isinstance(x, dict)}
        missing = []
        for label, have, need in (
            ("configure", cfg, REQUIRED_CFG_BUILD_PRESETS),
            ("build", bld, REQUIRED_CFG_BUILD_PRESETS),
            ("test", tst, REQUIRED_TEST_PRESETS),
        ):
            diff = sorted(need - have)
            if diff:
                missing.append(f"{label}={','.join(diff)}")
        if missing:
            findings.append(_finding(
                f"INV-ARCH-04:{r.path}", "INV-ARCH-04",
                f"{r.path}/CMakePresets.json missing preset(s): {'; '.join(missing)}",
                "add dev/release/asan/tsan(/cross) presets matching core/CMakePresets.json",
                quarantines,
            ))
    return findings, ran


def _check_sanitizer_tamper(ws, quarantines):
    """INV-ARCH-02: forbid inline sanitizer override/fake-sync hooks in production C/C++ code."""
    findings = []
    for r in ws.repos:
        if not (r.is_dev and r.cloned and r.path in CPP_PRODUCT_REPOS):
            continue
        for dirpath, dirnames, filenames in os.walk(r.abspath):
            dirnames[:] = [d for d in dirnames if not _should_skip_dir(d) and d not in ("tests", "test", "testing")]
            for fn in sorted(filenames):
                if not fn.endswith(CPP_EXTS):
                    continue
                fp = os.path.join(dirpath, fn)
                rel = os.path.relpath(fp, ws.topdir).replace(os.sep, "/")
                if _has_test_segment(rel.split("/")):
                    continue
                try:
                    text = open(fp, encoding="utf-8", errors="ignore").read()
                except OSError:
                    continue
                m = RE_SANITIZER_TAMPER.search(text)
                if m:
                    key = f"INV-ARCH-02:{rel}"
                    findings.append(_finding(
                        key, "INV-ARCH-02",
                        f"production code injects sanitizer hook `{m.group(0)}`: {rel}",
                        "remove inline hook/anchor; keep third-party suppressions only in platform/cmake/sanitizers/",
                        quarantines,
                    ))
    return findings


def _check_fake_data_shortcuts(ws, quarantines):
    """INV-ARCH-03: forbid fake track/MC RNG synthesis & implicit mocks in non-simulator runtime paths."""
    findings = []
    seen_keys = set()
    for rel_prefix in NO_SYNTHETIC_RNG_PREFIXES:
        root = os.path.join(ws.topdir, rel_prefix)
        if not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not _should_skip_dir(d) and d not in ("tests", "test", "testing")]
            for fn in sorted(filenames):
                if not fn.endswith(CPP_EXTS):
                    continue
                fp = os.path.join(dirpath, fn)
                rel = os.path.relpath(fp, ws.topdir).replace(os.sep, "/")
                if _has_test_segment(rel.split("/")) or any(s in rel for s in SANCTIONED_SIM_SUBSTRINGS):
                    continue
                try:
                    text = open(fp, encoding="utf-8", errors="ignore").read()
                except OSError:
                    continue
                m = RE_FAKE_DATA.search(text)
                if m:
                    key = f"INV-ARCH-03:{rel}"
                    seen_keys.add(key)
                    findings.append(_finding(
                        key, "INV-ARCH-03",
                        f"non-simulator runtime contains synthetic data/RNG symbol `{m.group(0)}`: {rel}",
                        "keep simulation exclusively in muon-sim / explicit boundary mocks (ADR-008); export real or empty data honestly",
                        quarantines,
                    ))

    for rel_prefix in NO_IMPLICIT_MOCK_PREFIXES:
        root = os.path.join(ws.topdir, rel_prefix)
        if not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not _should_skip_dir(d) and d not in ("tests", "test", "testing")]
            for fn in sorted(filenames):
                if not fn.endswith(CODE_EXTS):
                    continue
                fp = os.path.join(dirpath, fn)
                rel = os.path.relpath(fp, ws.topdir).replace(os.sep, "/")
                if _has_test_segment(rel.split("/")) or any(s in rel for s in SANCTIONED_SIM_SUBSTRINGS):
                    continue
                key = f"INV-ARCH-03:{rel}"
                if key in seen_keys:
                    continue
                try:
                    text = open(fp, encoding="utf-8", errors="ignore").read()
                except OSError:
                    continue
                m = RE_IMPLICIT_MOCK.search(text)
                if m:
                    seen_keys.add(key)
                    findings.append(_finding(
                        key, "INV-ARCH-03",
                        f"production runtime defines unapproved mock/fabrication symbol `{m.group(0)}`: {rel}",
                        "move mock/stub types to tests/, devtools/, or an explicit ADR-008 simulator boundary with retirement tracking",
                        quarantines,
                    ))
    return findings


def _check_cmake_hygiene(ws, quarantines):
    """INV-ARCH-05: forbid configure-time nested builds and personal /home/<user>/ paths in CMake."""
    roots = []
    if ws.hub:
        pc = os.path.join(ws.hub.abspath, "cmake")
        if os.path.isdir(pc):
            roots.append(pc)
    for r in ws.repos:
        if r.is_dev and r.cloned and r.path in CPP_PRODUCT_REPOS:
            roots.append(r.abspath)
    if not roots:
        return [], False

    findings = []
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [
                d for d in dirnames
                if not _should_skip_dir(d) and d not in ("tests", "test", "testing")
            ]
            for fn in sorted(filenames):
                if fn != "CMakeLists.txt" and not fn.endswith((".cmake", ".cmake.in")):
                    continue
                fp = os.path.join(dirpath, fn)
                rel = os.path.relpath(fp, ws.topdir).replace(os.sep, "/")
                if _has_test_segment(rel.split("/")):
                    continue
                try:
                    raw = open(fp, encoding="utf-8", errors="ignore").read()
                except OSError:
                    continue
                stripped = "\n".join(line.split("#", 1)[0] for line in raw.splitlines())
                if RE_CMAKE_NESTED_BUILD.search(stripped):
                    findings.append(_finding(
                        f"INV-ARCH-05:nested_build:{rel}", "INV-ARCH-05",
                        f"configure-time nested `execute_process(... --build ...)` in {rel}",
                        "remove _deps nested builds; use platform/cmake/superbuild or shared stage prefix (ADR-031)",
                        quarantines,
                    ))
                m_home = RE_CMAKE_USER_HOME.search(stripped)
                if m_home:
                    findings.append(_finding(
                        f"INV-ARCH-05:home_path:{rel}", "INV-ARCH-05",
                        f"hardcoded developer path `{m_home.group(0)}` in {rel}",
                        "use $ENV{HOME}, relative paths, or cache/env overrides instead of personal /home/<user>/ paths",
                        quarantines,
                    ))
    return findings, True


def _check_control_plane_and_contracts_codegen(ws, quarantines):
    """INV-ARCH-06: enforce .proto -> @muon/contracts parity and forbid retired control-plane/type duplicates."""
    findings = []
    by_path = {r.path: r for r in ws.repos if r.is_dev and r.cloned}
    ran = bool(by_path.keys() & {"contracts", "instrument", "ui"})
    if not ran:
        return findings, False

    for rel in RETIRED_CONTROL_PLANE_FILES:
        repo_name = rel.split("/", 1)[0]
        if repo_name not in by_path:
            continue
        full = os.path.join(ws.topdir, rel)
        if os.path.exists(full):
            findings.append(_finding(
                f"INV-ARCH-06:retired_file:{rel}",
                "INV-ARCH-06",
                f"retired duplicate control-plane/contract file still exists: {rel}",
                "keep control-plane unified on InstrumentCore/StationCoreHost and @muon/contracts codegen (ADR-023, ADR-024)",
                quarantines,
            ))

    contracts_repo = by_path.get("contracts")
    ui_repo = by_path.get("ui")
    if contracts_repo is not None and ui_repo is not None:
        proto_dir = os.path.join(contracts_repo.abspath, "proto", "muon", "v1")
        ui_contracts_dir = os.path.join(ui_repo.abspath, "web", "packages", "contracts")
        if os.path.isdir(proto_dir) and os.path.isdir(ui_contracts_dir):
            proto_files = sorted(fn for fn in os.listdir(proto_dir) if fn.endswith(".proto"))
            index_ts = os.path.join(ui_contracts_dir, "src", "index.ts")
            if os.path.isfile(index_ts):
                try:
                    index_text = open(index_ts, encoding="utf-8", errors="ignore").read()
                except OSError:
                    index_text = ""
                if "wire_json_pb" not in index_text:
                    findings.append(_finding(
                        "INV-ARCH-06:index_missing_wire_json",
                        "INV-ARCH-06",
                        "ui/web/packages/contracts/src/index.ts does not export generated WireJson types (`./gen/wire_json_pb.js`)",
                        "re-export `WireJson` from `./gen/wire_json_pb.js` in @muon/contracts",
                        quarantines,
                    ))
                for fn in proto_files:
                    stem = fn[:-6]
                    if f"muon/v1/{stem}_pb" not in index_text:
                        findings.append(_finding(
                            f"INV-ARCH-06:index_missing_proto:{stem}",
                            "INV-ARCH-06",
                            f"contracts/proto/muon/v1/{fn} is not exported in ui/web/packages/contracts/src/index.ts",
                            f"export `./gen/muon/v1/{stem}_pb.js` in ui/web/packages/contracts/src/index.ts and run codegen",
                            quarantines,
                        ))

            # `src/gen/` is git-ignored and populated by `codegen-contracts.mjs` during build;
            # once generated, verify all proto outputs and WireJson sections are in sync.
            gen_root = os.path.join(ui_contracts_dir, "src", "gen")
            if os.path.isdir(gen_root):
                gen_v1_dir = os.path.join(gen_root, "muon", "v1")
                wire_json_path = os.path.join(gen_root, "wire_json_pb.ts")
                wire_json_text = ""
                if os.path.isfile(wire_json_path):
                    try:
                        wire_json_text = open(wire_json_path, encoding="utf-8", errors="ignore").read()
                    except OSError:
                        wire_json_text = ""
                else:
                    findings.append(_finding(
                        "INV-ARCH-06:missing_wire_json",
                        "INV-ARCH-06",
                        "missing generated @muon/contracts WireJson contract file: ui/web/packages/contracts/src/gen/wire_json_pb.ts",
                        "run `npm --prefix ui/web run codegen:contracts` to regenerate @muon/contracts",
                        quarantines,
                    ))
                for fn in proto_files:
                    stem = fn[:-6]
                    pb_ts = os.path.join(gen_v1_dir, f"{stem}_pb.ts")
                    if not os.path.isfile(pb_ts):
                        findings.append(_finding(
                            f"INV-ARCH-06:missing_pb:{stem}",
                            "INV-ARCH-06",
                            f"contracts/proto/muon/v1/{fn} missing generated ui/web/packages/contracts/src/gen/muon/v1/{stem}_pb.ts",
                            "run `npm --prefix ui/web run codegen:contracts` to regenerate @muon/contracts",
                            quarantines,
                        ))
                    elif wire_json_text and f"// --- muon/v1/{fn} ---" not in wire_json_text:
                        findings.append(_finding(
                            f"INV-ARCH-06:stale_wire_json:{stem}",
                            "INV-ARCH-06",
                            f"ui/web/packages/contracts/src/gen/wire_json_pb.ts missing section for muon/v1/{fn}",
                            "run `npm --prefix ui/web run codegen:contracts` to sync wire_json_pb.ts with contracts/proto/muon/v1/*.proto",
                            quarantines,
                        ))
    return findings, True


def _check_observables_and_io_unification(ws, quarantines):
    """INV-ARCH-07: enforce single-source Muon::Observables/Muon::Io & forbid DIY binary exporters."""
    findings = []
    by_path = {r.path: r for r in ws.repos if r.is_dev and r.cloned}
    ran = bool(by_path.keys() & {"core", "ui"})
    if not ran:
        return findings, False

    for rel in RETIRED_DESKTOP_EXPORT_FILES:
        repo_name = rel.split("/", 1)[0]
        if repo_name in by_path and os.path.exists(os.path.join(ws.topdir, rel)):
            findings.append(_finding(
                f"INV-ARCH-07:retired_file:{rel}",
                "INV-ARCH-07",
                f"retired DIY desktop exporter still exists: {rel}",
                "delegate all dataset exports to Muon::Io::ExportDatasetToFile (ADR-016 §3 Option A)",
                quarantines,
            ))

    for repo_name in ("ui", "instrument", "daq", "gateway"):
        repo = by_path.get(repo_name)
        if repo is None:
            continue
        for dirpath, dirnames, filenames in os.walk(repo.abspath):
            dirnames[:] = [d for d in dirnames if not _should_skip_dir(d) and d not in ("tests", "test", "testing")]
            for fn in sorted(filenames):
                if not fn.endswith(CPP_EXTS):
                    continue
                fp = os.path.join(dirpath, fn)
                rel = os.path.relpath(fp, ws.topdir).replace(os.sep, "/")
                if _has_test_segment(rel.split("/")):
                    continue
                try:
                    text = open(fp, encoding="utf-8", errors="ignore").read()
                except OSError:
                    continue
                m = RE_DIY_BINARY_CONTAINER.search(text)
                if m:
                    findings.append(_finding(
                        f"INV-ARCH-07:diy_encoder:{rel}",
                        "INV-ARCH-07",
                        f"DIY Parquet/ROOT binary container encoder `{m.group(0)}` outside Muon::Io: {rel}",
                        "use Muon::Io::ExportDatasetToFile with official nanoarrow/Parquet/ROOT SDKs (ADR-016 §3)",
                        quarantines,
                    ))
    return findings, True


RE_FORBIDDEN_COPYLEFT_SPDX = re.compile(r"(?<![A-Za-z0-9-])(?:A?GPL)-[0-9]", re.IGNORECASE)
RE_STATIC_LGPL_LINK = re.compile(
    r"\b(?:libmodbus\.a|libusb-1\.0\.a|libusb\.a|MODBUS_STATIC_LIBRARIES|LIBUSB_STATIC_LIBRARIES)\b"
)

RE_ADD_LIB = re.compile(r"\b(?:add_library|nanobind_add_module)\s*\(\s*([A-Za-z0-9_.-]+)")
RE_SET_TARGET_PROPS = re.compile(r"\bset_target_properties\s*\(([^)]*)\)", re.S | re.I)
RE_INSTALL_TARGETS = re.compile(r"\binstall\s*\(\s*TARGETS\b([^)]*)\)", re.S | re.I)
INSTALL_TARGET_CLAUSE_KEYWORDS = frozenset({
    "EXPORT",
    "ARCHIVE",
    "LIBRARY",
    "RUNTIME",
    "OBJECTS",
    "FRAMEWORK",
    "BUNDLE",
    "PUBLIC_HEADER",
    "PRIVATE_HEADER",
    "RESOURCE",
    "FILE_SET",
    "CXX_MODULES_BMI",
    "DESTINATION",
    "PERMISSIONS",
    "CONFIGURATIONS",
    "COMPONENT",
    "NAMELINK_COMPONENT",
    "OPTIONAL",
    "EXCLUDE_FROM_ALL",
    "NAMELINK_ONLY",
    "NAMELINK_SKIP",
    "INCLUDES",
})
RE_VALID_INSTALLED_EXE = re.compile(r"^(?:muonctl|muon-[a-z0-9-]+)$")
RE_VALID_SYSTEMD_DAEMON = re.compile(r"^muon-[a-z0-9-]+d$")
RE_SYSTEMD_EXECSTART_BIN = re.compile(r"(?m)^\s*ExecStart=@PREFIX@/bin/([A-Za-z0-9_.-]+)")
RE_PROD_BENCH_DIRECT_TRUE = re.compile(r"(?m)^\s*bench_direct_domain_rpc\s*=\s*true\b")
RE_CPP_COMMENTS = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)
RE_RETIRED_CPP_NAMESPACE = re.compile(
    r"\bmuon::(?:bb|gw|calib|mon|ctl|telem_tap|online)\b"
    r"|\bnamespace\s+(?:[A-Za-z0-9_]+::)*(?:bb|gw|calib|mon|ctl|telem_tap|online)\b"
)
RE_XREF_STUDY = re.compile(
    r"(?<![A-Za-z0-9_/-])study:(EXP-[A-Z]+-\d+|METHOD-[A-Z]+-\d+|WF-[A-Z]+-\d+|SPEC-\d+|ADR-\d+|Q-[A-Z]+-\d+)\b"
)
RE_XREF_PLATFORM = re.compile(
    r"(?<![A-Za-z0-9_/-])platform:(ADR-\d+|TD-[A-Z0-9-]+|INV-(?:GOV|ARCH)-\d+)\b"
)
RE_XREF_TESTDATA = re.compile(r"(?<![A-Za-z0-9_/-])testdata:([a-z0-9-]+)@(v\d+)\b")
RE_PLAIN_DATASET_REF = re.compile(r"^([a-z0-9-]+)@(v\d+)$")
KNOWN_DOCTOR_INVARIANTS = frozenset(
    {f"INV-GOV-0{i}" for i in range(1, 6)} | {f"INV-ARCH-0{i}" for i in range(1, 10)}
)
XREF_TEXT_EXTS = (".md", ".yml", ".yaml", ".json")
XREF_SKIP_DIRS = SKIP_DIRS | frozenset({"cache", "scratch", ".venv", "raw", "pictures", ".pytest_cache", ".ruff_cache"})
RE_RETIRED_BACKBONE_HEADER = re.compile(r"\bmuon/backbone/(?:rpc|slab_store)\.hh\b")
RE_NANOBIND_BLOCK = re.compile(
    r"\b(?:macro|function)\s*\(\s*muon_provide_nanobind\b(.*?)\b(?:endmacro|endfunction)\s*\(",
    re.S | re.I,
)
RE_CMAKE_NOT_CROSS = re.compile(r"\bNOT\s+CMAKE_CROSSCOMPILING\b", re.I)
RE_CMAKE_X86_64_PROC = re.compile(
    r"\bCMAKE_SYSTEM_PROCESSOR\s+MATCHES\s+[^\n]*(?:x86_64[^\n]*AMD64|AMD64[^\n]*x86_64)",
    re.I,
)
CPP_CONSTITUTION_SCAN_DIRS = frozenset({"include", "src", "apps", "cli", "desktop", "plugins"})


def _resolve_preset_cache_var(presets_by_name, preset_name, var_name, _seen=None):
    if _seen is None:
        _seen = set()
    if preset_name in _seen or preset_name not in presets_by_name:
        return None
    _seen.add(preset_name)
    preset = presets_by_name[preset_name]
    cv = preset.get("cacheVariables")
    if isinstance(cv, dict) and var_name in cv:
        val = cv[var_name]
        return val.get("value") if isinstance(val, dict) else val
    inh = preset.get("inherits")
    parents = [inh] if isinstance(inh, str) else (inh if isinstance(inh, list) else [])
    for parent in parents:
        if isinstance(parent, str):
            found = _resolve_preset_cache_var(presets_by_name, parent, var_name, _seen)
            if found is not None:
                return found
    return None


def _check_naming_and_platform_constitution(ws, quarantines):
    """INV-ARCH-09: enforce ADR-032 & ADR-033 naming constitution, 3-bus/daemon taxonomy & x86_64 Python boundary."""
    cpp_repos = [r for r in ws.repos if r.is_dev and r.cloned and r.path in CPP_PRODUCT_REPOS]
    if not ws.hub and not cpp_repos:
        return [], False

    findings = []

    # (a.1) Installed executable naming across CPP_PRODUCT_REPOS (ADR-033 §3)
    for r in cpp_repos:
        exe_targets = set()
        lib_targets = set()
        output_names = {}
        install_blocks = []  # [(rel_cmake_path, body_str)]

        for dirpath, dirnames, filenames in os.walk(r.abspath):
            dirnames[:] = [
                d for d in dirnames
                if not _should_skip_dir(d) and d not in ("tests", "test", "testing")
            ]
            for fn in sorted(filenames):
                if fn != "CMakeLists.txt" and not fn.endswith(".cmake"):
                    continue
                fp = os.path.join(dirpath, fn)
                rel = os.path.relpath(fp, ws.topdir).replace(os.sep, "/")
                if _has_test_segment(rel.split("/")):
                    continue
                try:
                    raw = open(fp, encoding="utf-8", errors="ignore").read()
                except OSError:
                    continue
                stripped = "\n".join(line.split("#", 1)[0] for line in raw.splitlines())
                for tgt in RE_ADD_EXE.findall(stripped):
                    if "$" not in tgt:
                        exe_targets.add(tgt)
                for tgt in RE_ADD_LIB.findall(stripped):
                    if "$" not in tgt:
                        lib_targets.add(tgt)
                for prop_body in RE_SET_TARGET_PROPS.findall(stripped):
                    tokens = [t.strip('"') for t in re.findall(r'"[^"]*"|\S+', prop_body)]
                    upper_tokens = [t.upper() for t in tokens]
                    if "PROPERTIES" not in upper_tokens:
                        continue
                    p_idx = upper_tokens.index("PROPERTIES")
                    prop_targets = [t for t in tokens[:p_idx] if "$" not in t]
                    props = tokens[p_idx + 1:]
                    for i in range(0, len(props) - 1, 2):
                        if props[i].upper() == "OUTPUT_NAME" and "$" not in props[i + 1]:
                            for pt in prop_targets:
                                output_names[pt] = props[i + 1]
                for inst_body in RE_INSTALL_TARGETS.findall(stripped):
                    install_blocks.append((rel, inst_body))

        seen_bad_bins = set()
        for rel, inst_body in install_blocks:
            tokens = [t.strip('"') for t in re.findall(r'"[^"]*"|\S+', inst_body)]
            inst_targets = []
            rest_idx = len(tokens)
            for idx, tok in enumerate(tokens):
                if tok.upper() in INSTALL_TARGET_CLAUSE_KEYWORDS:
                    rest_idx = idx
                    break
                inst_targets.append(tok)
            rest_upper = {t.upper() for t in tokens[rest_idx:]}
            runtime_only_clause = (
                "RUNTIME" in rest_upper
                and "LIBRARY" not in rest_upper
                and "ARCHIVE" not in rest_upper
            )
            for tgt in inst_targets:
                if "$" in tgt:
                    continue
                is_exe = (tgt in exe_targets) or (tgt not in lib_targets and runtime_only_clause)
                if not is_exe:
                    continue
                bin_name = output_names.get(tgt, tgt)
                valid_name = bool(RE_VALID_INSTALLED_EXE.match(bin_name)) and not (
                    bin_name != "muonctl" and bin_name.endswith("ctl")
                )
                if not valid_name and bin_name not in seen_bad_bins:
                    seen_bad_bins.add(bin_name)
                    findings.append(_finding(
                        f"INV-ARCH-09:exe_name:{r.path}/{bin_name}",
                        "INV-ARCH-09",
                        f"installed executable `{bin_name}` in {rel} violates ADR-033 §3 naming constitution",
                        "use `muonctl` (single CLI), `muon-<tool>` (batch/GUI), or `muon-<role>d` (daemon); zero underscores or extra *ctl binaries",
                        quarantines,
                    ))

    # (a.2) Systemd ExecStart=@PREFIX@/bin/<exe> daemon taxonomy & (b) production gateway.toml quarantine
    if ws.hub:
        systemd_dir = os.path.join(ws.hub.abspath, "templates", "systemd")
        if os.path.isdir(systemd_dir):
            for fn in sorted(os.listdir(systemd_dir)):
                if not fn.endswith(".service"):
                    continue
                fp = os.path.join(systemd_dir, fn)
                if not os.path.isfile(fp):
                    continue
                unit_stem = fn[:-len("@.service")] if fn.endswith("@.service") else fn[:-len(".service")]
                try:
                    raw = open(fp, encoding="utf-8", errors="ignore").read()
                except OSError:
                    continue
                stripped = "\n".join(line.split("#", 1)[0] for line in raw.splitlines())
                for exe in RE_SYSTEMD_EXECSTART_BIN.findall(stripped):
                    if not RE_VALID_SYSTEMD_DAEMON.match(exe) or exe != unit_stem:
                        findings.append(_finding(
                            f"INV-ARCH-09:systemd_daemon:{fn}:{exe}",
                            "INV-ARCH-09",
                            f"systemd unit `platform/templates/systemd/{fn}` ExecStart binary `{exe}` must match `muon-<role>d` and unit stem `{unit_stem}`",
                            "keep background daemons 1:1 with `muon-<role>d` and `muon-<role>d[@].service` (ADR-033 §3)",
                            quarantines,
                        ))

            gw_tpl = os.path.join(systemd_dir, "gateway.toml")
            if os.path.isfile(gw_tpl):
                try:
                    gw_raw = open(gw_tpl, encoding="utf-8", errors="ignore").read()
                except OSError:
                    gw_raw = ""
                gw_stripped = "\n".join(line.split("#", 1)[0] for line in gw_raw.splitlines())
                if RE_PROD_BENCH_DIRECT_TRUE.search(gw_stripped):
                    findings.append(_finding(
                        "INV-ARCH-09:prod_bench_direct_rpc",
                        "INV-ARCH-09",
                        "production template `platform/templates/systemd/gateway.toml` sets `bench_direct_domain_rpc = true`",
                        "keep `bench_direct_domain_rpc = false` (or omit) in production systemd templates (ADR-032 §1)",
                        quarantines,
                    ))

    # (c) Retired C++ namespaces & retired Backbone headers across non-test/non-build C/C++ sources (ADR-033 §1 & §4)
    for r in cpp_repos:
        for dirpath, dirnames, filenames in os.walk(r.abspath):
            dirnames[:] = [
                d for d in dirnames
                if not _should_skip_dir(d) and d not in ("tests", "test", "testing")
            ]
            for fn in sorted(filenames):
                if not fn.endswith(CPP_EXTS):
                    continue
                fp = os.path.join(dirpath, fn)
                rel = os.path.relpath(fp, ws.topdir).replace(os.sep, "/")
                rel_parts = rel.split("/")
                if _has_test_segment(rel_parts):
                    continue
                if not any(seg in CPP_CONSTITUTION_SCAN_DIRS for seg in rel_parts[1:]):
                    continue
                try:
                    raw = open(fp, encoding="utf-8", errors="ignore").read()
                except OSError:
                    continue
                no_comments = RE_CPP_COMMENTS.sub(" ", raw)
                m_ns = RE_RETIRED_CPP_NAMESPACE.search(no_comments)
                if m_ns:
                    findings.append(_finding(
                        f"INV-ARCH-09:retired_namespace:{rel}",
                        "INV-ARCH-09",
                        f"retired C++ namespace `{m_ns.group(0).strip()}` reintroduced in {rel}",
                        "use full-word snake_case namespaces (`muon::backbone`, `muon::gateway`, `muon::calibration`, `muon::monitoring`, `muon::instrument::cli`, `muon::telem_historian`, `muon::online_pipe`; ADR-033 §4)",
                        quarantines,
                    ))
                m_hdr = RE_RETIRED_BACKBONE_HEADER.search(no_comments)
                if m_hdr:
                    findings.append(_finding(
                        f"INV-ARCH-09:retired_header:{rel}",
                        "INV-ARCH-09",
                        f"retired Backbone header `{m_hdr.group(0)}` referenced in {rel}",
                        "use `muon/backbone/{control_bus,state_bus,data_bus,slab_pool,backbone}.hh` (ADR-033 §1)",
                        quarantines,
                    ))

    # (d) Embedded x86_64-only Python SDK boundary (ADR-032 §4)
    inst_repo = next((r for r in cpp_repos if r.path == "instrument"), None)
    if inst_repo is not None:
        inst_presets = os.path.join(inst_repo.abspath, "CMakePresets.json")
        if os.path.isfile(inst_presets):
            try:
                pdoc = json.load(open(inst_presets, encoding="utf-8"))
            except (OSError, ValueError):
                pdoc = None
            if isinstance(pdoc, dict):
                by_name = {
                    p["name"]: p
                    for p in (pdoc.get("configurePresets") or [])
                    if isinstance(p, dict) and isinstance(p.get("name"), str)
                }
                for pname in ("cross", "cross-test"):
                    val = _resolve_preset_cache_var(by_name, pname, "MUON_INSTRUMENT_BUILD_PYTHON")
                    if str(val).upper() != "OFF":
                        findings.append(_finding(
                            f"INV-ARCH-09:embedded_python_preset:{pname}",
                            "INV-ARCH-09",
                            f"instrument/CMakePresets.json preset `{pname}` does not enforce `\"MUON_INSTRUMENT_BUILD_PYTHON\": \"OFF\"` (got {val!r})",
                            "disable Python SDK builds on embedded cross/cross-test presets (ADR-032 §4)",
                            quarantines,
                        ))

    if ws.hub:
        deps_cmake = os.path.join(ws.hub.abspath, "cmake", "MuonDependencies.cmake")
        if os.path.isfile(deps_cmake):
            try:
                deps_raw = open(deps_cmake, encoding="utf-8", errors="ignore").read()
            except OSError:
                deps_raw = ""
            deps_stripped = "\n".join(line.split("#", 1)[0] for line in deps_raw.splitlines())
            m_nb = RE_NANOBIND_BLOCK.search(deps_stripped)
            if not m_nb or not (
                RE_CMAKE_NOT_CROSS.search(m_nb.group(1))
                and RE_CMAKE_X86_64_PROC.search(m_nb.group(1))
            ):
                findings.append(_finding(
                    "INV-ARCH-09:nanobind_x86_64_guard",
                    "INV-ARCH-09",
                    "platform/cmake/MuonDependencies.cmake `muon_provide_nanobind` missing `NOT CMAKE_CROSSCOMPILING` and `x86_64|AMD64` guard",
                    "gate `muon_provide_nanobind` on `NOT CMAKE_CROSSCOMPILING AND CMAKE_SYSTEM_PROCESSOR MATCHES \"^(x86_64|AMD64)$\"` (ADR-032 §4)",
                    quarantines,
                ))

    return findings, True


def _check_sbom_and_lgpl_boundaries(ws, quarantines):
    """INV-ARCH-08: verify platform/third_party/LICENSES.yml 1:1 SBOM coverage & LGPL dynamic-only boundary."""
    if not ws.hub:
        return [], False
    tp_dir = os.path.join(ws.hub.abspath, "third_party")
    if not os.path.isdir(tp_dir):
        return [], False

    findings = []
    lic_file = os.path.join(tp_dir, "LICENSES.yml")
    if not os.path.isfile(lic_file):
        findings.append(_finding(
            "INV-ARCH-08:missing_manifest",
            "INV-ARCH-08",
            "missing third-party SBOM manifest platform/third_party/LICENSES.yml",
            "document every platform/third_party/<dir> and system runtime dependency in platform/third_party/LICENSES.yml",
            quarantines,
        ))
        return findings, True

    try:
        doc = yaml.safe_load(open(lic_file, encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        findings.append(_finding(
            "INV-ARCH-08:invalid_yaml",
            "INV-ARCH-08",
            f"platform/third_party/LICENSES.yml unreadable YAML ({exc})",
            "fix YAML syntax in platform/third_party/LICENSES.yml",
            quarantines,
        ))
        return findings, True

    vendored = doc.get("vendored")
    sys_rt = doc.get("system_runtime")
    if not isinstance(vendored, dict) or not isinstance(sys_rt, dict):
        findings.append(_finding(
            "INV-ARCH-08:schema",
            "INV-ARCH-08",
            "platform/third_party/LICENSES.yml must define mapping sections `vendored` and `system_runtime`",
            "restore `vendored:` and `system_runtime:` mappings in LICENSES.yml",
            quarantines,
        ))
        return findings, True

    actual_dirs = {
        d for d in os.listdir(tp_dir)
        if not d.startswith(".") and os.path.isdir(os.path.join(tp_dir, d))
    }
    declared_dirs = set(vendored.keys())
    for missing_dir in sorted(actual_dirs - declared_dirs):
        findings.append(_finding(
            f"INV-ARCH-08:unlisted_vendor:{missing_dir}",
            "INV-ARCH-08",
            f"vendored directory platform/third_party/{missing_dir} is missing from LICENSES.yml",
            f"add `{missing_dir}:` (upstream, version, spdx, linking, consumers) to platform/third_party/LICENSES.yml",
            quarantines,
        ))
    for stale_dir in sorted(declared_dirs - actual_dirs):
        findings.append(_finding(
            f"INV-ARCH-08:stale_vendor:{stale_dir}",
            "INV-ARCH-08",
            f"LICENSES.yml lists removed directory platform/third_party/{stale_dir}",
            f"remove `{stale_dir}:` from platform/third_party/LICENSES.yml",
            quarantines,
        ))

    for name, meta in sorted(vendored.items()):
        if not isinstance(meta, dict):
            findings.append(_finding(
                f"INV-ARCH-08:vendor_entry:{name}",
                "INV-ARCH-08",
                f"LICENSES.yml vendored.{name} must be a mapping",
                "provide upstream, version, spdx, linking, and consumers",
                quarantines,
            ))
            continue
        spdx = str(meta.get("spdx") or "").strip()
        if not spdx or not meta.get("version") or not meta.get("linking"):
            findings.append(_finding(
                f"INV-ARCH-08:vendor_fields:{name}",
                "INV-ARCH-08",
                f"LICENSES.yml vendored.{name} missing required version/spdx/linking metadata",
                "populate version, spdx, and linking fields",
                quarantines,
            ))
        elif RE_FORBIDDEN_COPYLEFT_SPDX.search(spdx):
            findings.append(_finding(
                f"INV-ARCH-08:forbidden_spdx:{name}",
                "INV-ARCH-08",
                f"vendored dependency `{name}` carries restricted copyleft license `{spdx}`",
                "replace with a permissive/MPL/BSL library or keep LGPL strictly external & dynamic_only",
                quarantines,
            ))

    for lgpl_dep in ("libmodbus", "libusb-1.0"):
        meta = sys_rt.get(lgpl_dep)
        if not isinstance(meta, dict) or meta.get("linking") != "dynamic_only":
            findings.append(_finding(
                f"INV-ARCH-08:lgpl_policy:{lgpl_dep}",
                "INV-ARCH-08",
                f"LICENSES.yml system_runtime.{lgpl_dep} must be declared with `linking: dynamic_only`",
                "keep LGPL dependencies external with `linking: dynamic_only`",
                quarantines,
            ))

    roots = [os.path.join(ws.hub.abspath, "cmake")]
    for r in ws.repos:
        if r.is_dev and r.cloned and r.path in CPP_PRODUCT_REPOS:
            roots.append(r.abspath)
    for root in roots:
        if not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not _should_skip_dir(d)]
            for fn in sorted(filenames):
                if fn != "CMakeLists.txt" and not fn.endswith((".cmake", ".cmake.in")):
                    continue
                fp = os.path.join(dirpath, fn)
                rel = os.path.relpath(fp, ws.topdir).replace(os.sep, "/")
                try:
                    raw = open(fp, encoding="utf-8", errors="ignore").read()
                except OSError:
                    continue
                stripped = "\n".join(line.split("#", 1)[0] for line in raw.splitlines())
                m = RE_STATIC_LGPL_LINK.search(stripped)
                if m:
                    findings.append(_finding(
                        f"INV-ARCH-08:static_lgpl:{rel}",
                        "INV-ARCH-08",
                        f"CMake links static LGPL archive/variable `{m.group(0)}` in {rel}",
                        "link LGPL libraries (libmodbus, libusb-1.0) strictly as shared `.so` targets",
                        quarantines,
                    ))
    return findings, True


def _collect_study_targets(study_dir):
    """Collect canonical IDs present in `study/` (`EXP-*`, `METHOD-*`, `WF-*`, `SPEC-*`, `ADR-*`, `Q-*`)."""
    targets = set()
    cases_dir = os.path.join(study_dir, "experience", "cases")
    if os.path.isdir(cases_dir):
        for entry in os.listdir(cases_dir):
            full = os.path.join(cases_dir, entry)
            m = re.match(r"^(EXP-[A-Z]+-\d+)(?:_|$)", entry)
            if m and os.path.isdir(full) and os.path.isfile(os.path.join(full, "card.md")):
                targets.add(m.group(1))
    methods_dir = os.path.join(study_dir, "experience", "methods")
    if os.path.isdir(methods_dir):
        for entry in os.listdir(methods_dir):
            m = re.match(r"^(METHOD-[A-Z]+-\d+)_.*\.md$", entry)
            if m and not entry.endswith(".zh-CN.md"):
                targets.add(m.group(1))
    wf_root = os.path.join(study_dir, "experience", "workflows")
    if os.path.isdir(wf_root):
        for dirpath, dirnames, filenames in os.walk(wf_root):
            dirnames[:] = [d for d in dirnames if d not in XREF_SKIP_DIRS]
            for fn in filenames:
                if fn.endswith(".zh-CN.md") or not fn.endswith(".md"):
                    continue
                m = re.match(r"^(WF-[A-Z]+-\d+)_.*\.md$", fn)
                if m:
                    targets.add(m.group(1))
    specs_dir = os.path.join(study_dir, "governance", "specs")
    if os.path.isdir(specs_dir):
        for fn in os.listdir(specs_dir):
            if fn.endswith(".zh-CN.md") or not fn.endswith(".md"):
                continue
            m = re.match(r"^(SPEC-\d+)-.*\.md$", fn)
            if m:
                targets.add(m.group(1))
    adrs_dir = os.path.join(study_dir, "governance", "decisions")
    if os.path.isdir(adrs_dir):
        for fn in os.listdir(adrs_dir):
            m = re.match(r"^(ADR-\d+)-.*\.md$", fn)
            if m and fn.endswith(".md"):
                targets.add(m.group(1))
    q_file = os.path.join(study_dir, "research", "QUESTIONS.md")
    if os.path.isfile(q_file):
        try:
            q_txt = open(q_file, encoding="utf-8", errors="ignore").read()
            targets.update(re.findall(r"\bQ-[A-Z]+-\d+\b", q_txt))
        except OSError:
            pass
    return targets


def _collect_platform_targets(hub_dir):
    """Collect canonical `platform:*` IDs (`ADR-*`, `TD-*`, `INV-GOV-*`, `INV-ARCH-*`)."""
    targets = set(KNOWN_DOCTOR_INVARIANTS)
    adr_dir = os.path.join(hub_dir, "docs", "adr")
    if os.path.isdir(adr_dir):
        for fn in os.listdir(adr_dir):
            m = re.match(r"^(ADR-\d+)[_-].*\.md$", fn)
            if m:
                targets.add(m.group(1))
    ledger_path = os.path.join(hub_dir, LEDGER_REL)
    if os.path.isfile(ledger_path):
        try:
            doc = yaml.safe_load(open(ledger_path, encoding="utf-8")) or {}
            for item in (doc.get("items") or []):
                if isinstance(item, dict) and item.get("id"):
                    targets.add(str(item["id"]).strip())
        except (OSError, yaml.YAMLError):
            pass
    return targets


def _load_testdata_catalog(ws):
    cat_path = os.path.join(ws.topdir, "testdata", "catalog.yml")
    if not os.path.isfile(cat_path):
        return None
    try:
        doc = yaml.safe_load(open(cat_path, encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return None
    datasets = doc.get("datasets")
    if not isinstance(datasets, dict):
        return {}
    versions = {}
    for ds_id, entry in datasets.items():
        if not isinstance(entry, dict):
            continue
        for ver, vmeta in (entry.get("versions") or {}).items():
            if isinstance(vmeta, dict):
                versions[(str(ds_id), str(ver))] = vmeta
    return versions


def _check_cross_repo_references(ws, quarantines):
    """INV-GOV-05: enforce Dual-SSOT cross-repo (`study:*`, `platform:*`, `testdata:*`) reference integrity."""
    if not ws.hub:
        return [], False

    hub_dir = ws.hub.abspath
    study_dir = os.path.join(ws.topdir, "study")
    has_study = os.path.isdir(study_dir) and os.path.isfile(os.path.join(study_dir, "AGENTS.md"))
    platform_targets = _collect_platform_targets(hub_dir)
    study_targets = _collect_study_targets(study_dir) if has_study else None
    td_versions = _load_testdata_catalog(ws)

    scan_roots = []
    for sub in (
        os.path.join("docs", "architecture"),
        os.path.join("docs", "requirements"),
        os.path.join("docs", "adr"),
        "governance",
        os.path.join(".agents", "skills"),
    ):
        p = os.path.join(hub_dir, sub)
        if os.path.isdir(p):
            scan_roots.append(p)
    if has_study:
        for sub in ("governance", "sources", "research", "experience"):
            p = os.path.join(study_dir, sub)
            if os.path.isdir(p):
                scan_roots.append(p)

    if not scan_roots:
        return [], False

    findings = []
    seen_keys = set()

    def add_once(key, msg, hint):
        if key not in seen_keys:
            seen_keys.add(key)
            findings.append(_finding(key, "INV-GOV-05", msg, hint, quarantines))

    for root in scan_roots:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in XREF_SKIP_DIRS and not _should_skip_dir(d)]
            for fn in sorted(filenames):
                if not fn.endswith(XREF_TEXT_EXTS):
                    continue
                fp = os.path.join(dirpath, fn)
                if os.path.islink(fp):
                    continue
                rel = os.path.relpath(fp, ws.topdir).replace(os.sep, "/")
                try:
                    text = open(fp, encoding="utf-8", errors="ignore").read()
                except OSError:
                    continue

                if study_targets is not None:
                    for st_id in RE_XREF_STUDY.findall(text):
                        if st_id not in study_targets:
                            add_once(
                                f"INV-GOV-05:study_ref:{rel}:study:{st_id}",
                                f"dangling cross-repo reference `study:{st_id}` in {rel}",
                                "create or fix the target EXP-*/METHOD-*/WF-*/SPEC-*/ADR-*/Q-* asset in study/",
                            )

                for pl_id in RE_XREF_PLATFORM.findall(text):
                    if pl_id not in platform_targets:
                        add_once(
                            f"INV-GOV-05:platform_ref:{rel}:platform:{pl_id}",
                            f"dangling cross-repo reference `platform:{pl_id}` in {rel}",
                            "point to an existing platform/docs/adr/ADR-*.md, tech_debt_ledger.yml TD-*, or doctor INV-*",
                        )

                if td_versions is not None:
                    for ds_id, ver in RE_XREF_TESTDATA.findall(text):
                        if (ds_id, ver) not in td_versions:
                            add_once(
                                f"INV-GOV-05:testdata_ref:{rel}:{ds_id}@{ver}",
                                f"dangling dataset reference `testdata:{ds_id}@{ver}` in {rel}",
                                "import the dataset version into testdata/catalog.yml or fix the referenced version",
                            )

    # Structured check on study/sources/*/datapackage.json active dataset & fingerprint parity
    if has_study and td_versions is not None:
        sources_root = os.path.join(study_dir, "sources")
        if os.path.isdir(sources_root):
            for entry in sorted(os.listdir(sources_root)):
                dp = os.path.join(sources_root, entry, "datapackage.json")
                if not os.path.isfile(dp):
                    continue
                rel = os.path.relpath(dp, ws.topdir).replace(os.sep, "/")
                try:
                    obj = json.load(open(dp, encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                upstream = obj.get("upstream") or {}
                if not isinstance(upstream, dict):
                    continue

                refs_to_check = []
                for orig in (upstream.get("external_origins") or []):
                    if not isinstance(orig, dict):
                        continue
                    uri = str(orig.get("origin_uri_or_path") or "").strip()
                    if uri.startswith("testdata:"):
                        m = RE_XREF_TESTDATA.match(uri)
                        if not m:
                            add_once(
                                f"INV-GOV-05:bad_testdata_uri:{rel}:{uri}",
                                f"malformed logical testdata URI `{uri}` in {rel}",
                                "use canonical `testdata:<dataset-id>@v<N>` syntax",
                            )
                        else:
                            refs_to_check.append((m.group(1), m.group(2), str(orig.get("revision_or_digest") or "").strip()))
                for raw_ref in (upstream.get("testdata_refs") or []):
                    sref = str(raw_ref).strip()
                    m = RE_PLAIN_DATASET_REF.match(sref)
                    if not m:
                        add_once(
                            f"INV-GOV-05:bad_testdata_ref:{rel}:{sref}",
                            f"malformed upstream.testdata_refs entry `{sref}` in {rel}",
                            "use `<dataset-id>@v<N>` syntax",
                        )
                    else:
                        refs_to_check.append((m.group(1), m.group(2), ""))

                for ds_id, ver, digest in refs_to_check:
                    vmeta = td_versions.get((ds_id, ver))
                    if vmeta is None:
                        add_once(
                            f"INV-GOV-05:testdata_ref:{rel}:{ds_id}@{ver}",
                            f"unknown dataset `testdata:{ds_id}@{ver}` referenced in {rel}",
                            "register the dataset version in testdata/catalog.yml",
                        )
                        continue
                    if vmeta.get("status") == "retired":
                        add_once(
                            f"INV-GOV-05:retired_testdata:{rel}:{ds_id}@{ver}",
                            f"active study source {rel} references retired dataset `{ds_id}@{ver}`",
                            "upgrade the datapackage external_origins receipt to the active dataset version",
                        )
                    cat_fp = str(vmeta.get("fingerprint") or "").strip()
                    if digest.startswith("sha256:") and cat_fp and digest != cat_fp:
                        add_once(
                            f"INV-GOV-05:digest_mismatch:{rel}:{ds_id}@{ver}",
                            f"{rel} digest `{digest}` for `{ds_id}@{ver}` does not match testdata/catalog.yml (`{cat_fp}`)",
                            "sync revision_or_digest with testdata/catalog.yml immutable fingerprint",
                        )

    return findings, True


def run_doctor_checks(ws, check, advise):
    """Run all governance & architecture invariants and report through `muon doctor` callbacks."""
    quarantines, ledger_errors, ledger_present = load_ledger(ws)
    if ledger_present:
        if ledger_errors:
            check(
                False,
                f"INV-GOV-04: tech_debt_ledger.yml schema/ratchet errors ({len(ledger_errors)})",
                "; ".join(ledger_errors[:3]),
            )
            for err in ledger_errors:
                check(False, err)
        else:
            check(True, "INV-GOV-04: tech_debt_ledger.yml & experience-ratchet schema valid")

    f_gov1, f_gov2 = _check_openspec(ws, quarantines)
    f_gov3 = _check_iterations_and_lanes(ws, quarantines)
    f_gov5, gov5_ran = _check_cross_repo_references(ws, quarantines)
    f_arch1, arch1_ran = _check_deploy_cmake_refs(ws, quarantines)
    f_arch2 = _check_sanitizer_tamper(ws, quarantines)
    f_arch3 = _check_fake_data_shortcuts(ws, quarantines)
    f_arch4, arch4_ran = _check_cmake_presets(ws, quarantines)
    f_arch5, arch5_ran = _check_cmake_hygiene(ws, quarantines)
    f_arch6, arch6_ran = _check_control_plane_and_contracts_codegen(ws, quarantines)
    f_arch7, arch7_ran = _check_observables_and_io_unification(ws, quarantines)
    f_arch8, arch8_ran = _check_sbom_and_lgpl_boundaries(ws, quarantines)
    f_arch9, arch9_ran = _check_naming_and_platform_constitution(ws, quarantines)

    groups = [
        ("INV-GOV-01", "OpenSpec trunk & dependency integrity", f_gov1, True),
        ("INV-GOV-02", "active/stable repo OpenSpec baselines", f_gov2, True),
        ("INV-GOV-03", "all-iteration decision landing & lane hygiene", f_gov3, True),
        ("INV-GOV-05", "Dual-SSOT cross-repo knowledge & testdata reference integrity", f_gov5, gov5_ran),
        ("INV-ARCH-01", "systemd/template binary refs match CMake targets", f_arch1, arch1_ran),
        ("INV-ARCH-02", "no inline sanitizer suppression/sync hooks in production code", f_arch2, True),
        ("INV-ARCH-03", "no synthetic RNG/fake tracks or implicit mocks in non-simulator runtime paths", f_arch3, True),
        ("INV-ARCH-04", "CMakePresets.json matrix parity across C++ repos", f_arch4, arch4_ran),
        ("INV-ARCH-05", "no configure-time nested builds or hardcoded developer paths in CMake", f_arch5, arch5_ran),
        ("INV-ARCH-06", "control-plane unification & .proto -> @muon/contracts codegen parity", f_arch6, arch6_ran),
        ("INV-ARCH-07", "single-source Muon::Observables/Muon::Io & zero DIY binary exporters", f_arch7, arch7_ran),
        ("INV-ARCH-08", "third-party SBOM coverage & LGPL dynamic-linking boundary", f_arch8, arch8_ran),
        ("INV-ARCH-09", "naming constitution, 3-bus/daemon taxonomy & x86_64-only Python boundary", f_arch9, arch9_ran),
    ]
    for inv_id, label, items, ran in groups:
        if not ran:
            continue
        new_items = [x for x in items if not x["quarantined_by"]]
        quarantined = [x for x in items if x["quarantined_by"]]
        if new_items:
            for item in new_items:
                check(False, f"{inv_id}: {item['message']}", item["hint"])
        elif quarantined:
            owners = ", ".join(sorted({x["quarantined_by"] for x in quarantined}))
            advise(
                False,
                f"{inv_id}: 0 new violations, {len(quarantined)} baseline debt item(s) quarantined ({owners})",
                f"track closure in platform/{LEDGER_REL}",
            )
        else:
            check(True, f"{inv_id}: {label}")
