# ADR-001 Reconstruction runtime

Status: Superseded in part by [ADR-020](ADR-020_v3_modular_contracts_edm_layering_and_webui.md) and [ADR-021](ADR-021_unified_boost_histogram_alignment_lifecycle_and_modular_qc.md) (execution engine migrated from `Taskflow v3.11.x` to `oneTBB` flow graph + `Muon::Qc` / `Boost.Histogram`; single-process configurable DAG principle retained).

## Decision

- Reconstruction is an internal, configurable DAG of algorithms in one process, not a set of services.
- The first runtime is Taskflow.
- Algorithms exchange only Muon EDM objects ([ADR-002](ADR-002_muon_edm_serialization.md)) and run
  unchanged on live and replayed data.

## Why

Reconstruction needs low latency, shared memory, deterministic execution and fast algorithm
iteration; service boundaries would add cost without benefit.

## Consequences

- Algorithms can be replaced or reordered by configuration.
- Taskflow stays behind the pipeline interface, so the runtime can change later.
