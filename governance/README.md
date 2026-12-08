# Governance

Status: current (index). How the project is developed and managed. Product documentation
(requirements, architecture, ADRs, notes) is in [`docs/`](../docs/README.md).

| Document | Kind | What it answers |
|---|---|---|
| [engineering_process.md](engineering_process.md) | rules | Development approach, specification levels, requirement IDs, changes and capability stages, staged rigor, maturity, legacy, agents |
| [developer_guide.md](developer_guide.md) | how-to | Host setup, daily loop, commands, cross-repository work, AI tool setup |
| [ok3568_cross_compile.md](ok3568_cross_compile.md) | how-to | OK3568-C ARM64 cross-compilation, `run-job.sh` build VM workflow, staged sysroot, and board verification |
| [release_guide.md](release_guide.md) | how-to | Releasing the `muon-workspace` launcher |
| [decision_log.md](decision_log.md) | log | Process decisions that pass its admission test, and product decisions until they land in their home; folded entries in [decision_log/](decision_log/2026.md) |

Working state stays visible at the platform root: [`work/`](../work/README.md) (iteration index,
session scope) and [`iterations/`](../iterations/README.md) (system-level plans). Agent procedures are the
skills in [`.agents/skills/`](../.agents/skills/).
