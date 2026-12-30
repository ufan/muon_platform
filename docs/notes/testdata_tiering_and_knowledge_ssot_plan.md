# `testdata` 双层存储瘦身、`testdata -> study` 单向桥接与 Dual-SSOT 知识治理执行计划

Status: historical (promoted and executed on 2026-12-30).

All sections of this execution and handoff plan have been implemented, verified, and promoted into
their authoritative homes across `platform/`, `testdata/`, and `study/` on 2026-12-30 (with three
Owner-approved refinements: `MUON_DATA_REMOTE` default `jw-srv-muon:/data/muon/testdata/golden`
[`2755 muon:muon-user`, read-only on `jw-srv-dev`], `study` `ADR-0008`-compliant `external_origins[]`
receipts verified inward by `muon doctor` `INV-GOV-05`, and 9-domain `EXP-PIPE-01` / `Q-PIPE-05`
naming).

| Former section | Current home |
|---|---|
| §1 Overview & architectural decisions (`T1`/`T2` tiering, one-way `testdata -> study` lineage, Dual-SSOT Class A/B) | [`platform/docs/adr/ADR-011_test_data.md`](../adr/ADR-011_test_data.md) (Amendment 2026-12-30), [`platform/.agents/skills/muon-promote/SKILL.md`](../../.agents/skills/muon-promote/SKILL.md), `study/governance/decisions/ADR-0008-cross-topic-lineage-and-agnostic-external-bridge.md` |
| §2 Parallel-session safety guards (`G1` `study/` checkpoint commit, `G2` `testdata/scratch/lanes/` preservation) | Executed during 2026-12-30 trunk landing (`study` checkpoint commit `41c5a70`; `testdata/scratch/lanes/` preserved) |
| §3–§4 Phase 1 (`testdata` `T1`/`T2` storage, `publish`/`fetch`/`evict`/`verify --remote`, `shentie4-v3-quick@v1`, `96.1 GiB -> 259 MiB` local footprint) | [`platform/docs/adr/ADR-011_test_data.md`](../adr/ADR-011_test_data.md), `testdata/README.md`, `testdata/tools/testdata.py`, `testdata/catalog.yml`, `testdata/tests/test_testdata_tiering.py`, and remote archive `jw-srv-muon:/data/muon/testdata/golden/` |
| §5 Phase 2 (`testdata -> study/sources/` one-way provenance receipts without `.mcap` duplication or outer-workspace probing) | `study/governance/specs/SPEC-02-input-and-source-contract.md` §1.3, `study/tools/check_governance.py`, `study/tests/test_study_pull_and_lineage.py`, `study/sources/shentie-device-4-v3-commissioning-and-soak-2026-12/datapackage.json`, `study/sources/README.md` |
| §6.1–§6.2 Phase 3A (Class-A detector physics & `C0..C5` commissioning SOP distillation) | `study/experience/cases/EXP-PIPE-01_adas1128-gain-saturation-and-2d-landau-dedx/{card.md,golden_slice.csv,demo_reproduce.py}`, `study/experience/workflows/factory-qc/WF-FAT-04_multiparameter-commissioning-and-electrical-fingerprint{.md,.zh-CN.md}`, `study/research/QUESTIONS.md` (`Q-PIPE-05`), `study/experience/{INDEX,workflows/INDEX}{.md,.zh-CN.md}` |
| §6.3 Phase 3B (Class-B QC standard deduplication & `muon-promote` Dual-SSOT routing) | [`platform/governance/qualification_and_qc_standard.md`](../../governance/qualification_and_qc_standard.md) §§4.2 & 5, [`platform/.agents/skills/muon-promote/SKILL.md`](../../.agents/skills/muon-promote/SKILL.md) |
| §6.4–§7 `muon doctor` `INV-GOV-05` cross-repo reference & dataset active-status/digest ratchet + verification gates | [`platform/tools/muon/src/muon_cli/governance.py`](../../tools/muon/src/muon_cli/governance.py) (`_check_cross_repo_references`), [`platform/tools/muon/tests/test_governance.py`](../../tools/muon/tests/test_governance.py) |
