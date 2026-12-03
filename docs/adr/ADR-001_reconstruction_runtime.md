# ADR-001 Reconstruction runtime

Status: Accepted (re-baselined 2026-10-25; confirmed by owner 2026-10-26); extended by [ADR-016](ADR-016_edge_buildroot_and_multi_backend_analytics.md) (pins C++17 `Taskflow v3.11.x` for ARM64 Buildroot compatibility)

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
