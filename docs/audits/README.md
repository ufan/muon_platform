# System & Cross-Repo Audits

Status: current (index & institutionalization ratchet rules).

This directory stores durable system-level audit reports (`YYYY-MM-DD-<slug>.md`) and the single
machine-validated technical-debt and institutionalization ledger ([`tech_debt_ledger.yml`](tech_debt_ledger.yml)).
Reports never stay trapped in ephemeral chat/brain folders; new sessions start here and in
[`../../work/index.yml`](../../work/index.yml).

## Institutionalization Ratchet (`棘轮沉淀机制`)

Point-by-point hotfixes drift back whenever a new session starts without chat history. To prevent
"fix once, regress next week", [`tech_debt_ledger.yml`](tech_debt_ledger.yml) is enforced on every
`muon doctor` run (`platform/tools/muon/src/muon_cli/governance.py`):

1. **Category invariants, not one-off grep patches.** Programmatic checks (`INV-GOV-01..04`,
   `INV-ARCH-01..03`) test whole failure classes across the workspace (OpenSpec trunk hygiene,
   active-repo baseline specs, unlanded approved decisions, merged-lane leftovers, deployment-to-CMake
   target integrity, sanitizer anti-tampering, and non-simulator data authenticity).
2. **Transparent quarantine, zero tolerance for new drift.** Pre-existing baseline debt marked
   `status: open` or `in_progress` may list exact `quarantined_checks: ["<INV-ID>:<scope>", ...]`.
   `muon doctor` surfaces quarantined items visibly as `[--]` advisories (exit `0`), while any **new**
   unquarantined violation fails immediately as `[!!]` (exit non-zero).
3. **Closed items MUST graduate into a mechanism.** Changing an item to `status: resolved` lifts its
   quarantine automatically and mechanically requires (`INV-GOV-04`, unquarantinable):
   - `resolved_commit`: commit SHA(s) that removed the defect;
   - `quarantined_checks: []`: no lingering exemptions;
   - `mechanized_as`: `{kind, target, verification, lesson}`, where `kind` is one of
     `doctor_invariant | cmake_link_assert | schema_ci | openspec_contract | adr_or_process | regression_test`.

## Reports

| Date | Report | Mode | Scope |
|---|---|---|---|
| 2026-12-27 | [2026-12-27-post-4lane-system-audit.md](2026-12-27-post-4lane-system-audit.md) | `Mode A + Mode B` (panoramic health + first-principles challenge) | All 8 product repositories on `main` after 4-lane integration (`conditions-arch`, `domain-arch`, `ui-arch`, `daq`) |
| 2026-12-29 | [2026-12-29-three-bench-system-qualification.md](2026-12-29-three-bench-system-qualification.md) | `Mode D + Mode C + Mode X` (3-bench hardware FMEA + offline `muon-pipe` 13-stage physics/parity qualification) | Physical qualification across `jw-muon-150test` (`150only`, `lab_absolute`), `shentie-device-4` (`shentie`, `field_relative`, live Node-RED coexistence), `ok3568-device-1` (`aarch64` Buildroot SBC), and all 16 `muon-pipe` subcommands (`T01`–`T32`) |
| 2026-12-29 | [2026-12-29-shentie4-l15-commissioning-and-cli-audit.md](2026-12-29-shentie4-l15-commissioning-and-cli-audit.md) | `Mode X + Mode D` (`L1.5` multi-parameter detector commissioning + factory HV/baseline fingerprinting + CLI friction audit) | Full `C0`–`C5` coupled optimization on `shentie-device-4` (`ADAS1128 F*=30` gain/SNR/saturation, HV current & `0x0F` dirty-baseline sparking ceiling inference, `0x81=2` HV plateau, `k_sigma*=3.25` S-Curve, `13/13 SCIENCE_READY` closure, `>=6h` campaign launch, and `TD-QUAL-14..22` CLI friction audit) |

## Ledger

- [tech_debt_ledger.yml](tech_debt_ledger.yml) — Schema v1 debt, quarantine, and mechanization ratchet ledger.
