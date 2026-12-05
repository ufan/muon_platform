# Repository model

Status: current (binding).

Repository boundaries, dependency directions and contract ownership. Binding; rationale in
[ADR-015](../adr/ADR-015_repository_and_instrument_layering.md). The actual repository list is
`platform/repos/*.repos` (`muon list`). Planned repositories are not existing dependencies.

## Repositories

| Repository | Responsibility |
|---|---|
| `muon_core` (`core/`) | Scientific domain: DAQ, preprocess (`DecodedBoardFrame` + `HitCalibrator`), pure muon-intrinsic `muon_dqm`, recon, conditions store (`conditions.db`), scientific contracts, online/offline runners. |
| Domain repositories (planned: HV, gas, LV, pose, environment, vibration) | Firmware, 3-layer software domain service (`capability API → MCU-simulating controller → hardware/replay adapter`) and simulator/fake with tests. Staged under `instrument/` until split out when hardware/firmware lifecycles diverge ([ADR-018](../adr/ADR-018_multi_domain_instrument_context_pose_and_threshold_model.md)). |
| Slow-control transport (`muon_hal`, planned) | Shared C++17 `IModbusClient` (`rtu://`, `rtu-tcp://`, `tcp://`, `sim://`, `replay://`), `device_map.toml` loader and optional write-priority `muon_mbusd` per-port multiplexer ([ADR-014](../adr/ADR-014_hardware_domains_transports.md), [ADR-018](../adr/ADR-018_multi_domain_instrument_context_pose_and_threshold_model.md)). |
| `muon_instrument` (`instrument/`) | Sole system coordinator in field and lab (`muon_instrumentd` 3-region `HFSM2` + `ConditionsBridge` + `ExtrinsicsSynthesizer`), optional context/ring fusion (`muon_regimed`), optional pure-consumer TSDB projection (`muon_telem_tap`), operator CLI, and station profiles (`station_topology.toml`). Its release manifest is the product bill of materials. |
| `muon_contracts` (`contracts/`) | Shared system contracts: `domain_service`, `time`, `bus/device_map`, hardware-agnostic `domains/` (`lv`, `hv`, `gas`, `env`, `vibration`, `pose`), and `context/` (`ADR-015`, `ADR-017`, `ADR-018`). |
| Conditions payloads (planned at preprocess) | Append-only detector/site payload versions (mapping, topology, geometry, alignment), seeded from `legacy/config`. Schemas and interpretation stay in core. |
| `muon_platform` (`platform/`) | Requirements, architecture, decisions, workflow, change records, repository manifests, the `muon` tool and agent skills. No product code. |
| `muon_testdata` (`testdata/`) | Dataset catalog and tool; bytes stay local and immutable ([ADR-011](../adr/ADR-011_test_data.md)). |
| `study/`, `tools/*` | Support; changed only on explicit request. |
| `legacy/*`, `archive/*` | Read-only references, never dependencies ([legacy inventory](../legacy_inventory.md)). |

**Component repository:** a repository that develops part of the system and has its own
specification index (`SPEC.md`): core, contracts, the domain repositories and instrument. Platform is
the system level; testdata, study, tools and legacy are not components.

Also planned outside core: detector front-end firmware and application-layer software (density
inversion and other application products, data platform, digital twin). The home of imaging (physics
products) is open (system architecture §10). Physics simulation is a separate project, not part of this platform
(ADR-008). They use core packages and contracts, never copies.

## Dependencies

| Consumer | May depend on |
|---|---|
| System contracts (`contracts/`) | Nothing. |
| Slow-control transport (`muon_hal`) | System contracts only; never a domain, core or instrument. |
| Domain repositories | System contracts and optional `muon_hal`; never another domain, core or instrument. |
| Core | System contracts; sensor data only through immutable conditions (`conditions.db`). |
| Instrument | System contracts, `Muon::Conditions` (for single-writer `ConditionsBridge`), and the domain and core service APIs. |
| Offline applications | Core packages and contracts. |
| Conditions payloads | Core schemas, for validation only. |
| Platform | Nothing at build time. |

## Contract ownership

| Contract | Owner |
|---|---|
| Raw capture, EDM, pipeline records, DAQ API and device FSM | `core/contracts/science/` |
| Domain-service pattern, time base, `device_map`, domain capability schemas, operational context | `contracts/system/` (`muon_contracts`) |
| Device ↔ host wire protocol | `core/daq/ref/<target>/` |
| Conditions payload schemas and interpretation | Core |

## Splitting and extraction

- Split a repository only when toolchain, lifecycle or audience differs. A different deployment
  target is a packaging concern; successive processing stages are not a reason to split.
- When a second domain or the first instrument starts, extract `core/contracts/system/` into
  `muon_contracts` with history, publish semver tags and check breaking changes in its CI.
- Create the conditions payload repository when preprocess starts.
