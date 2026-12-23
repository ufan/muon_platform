# ADR-030 Pluggable domain backends, backend-agnostic contracts, and shared board sessions

Status: Accepted (confirmed by owner 2026-12-23 in discussion).
Related: Extends [ADR-003](ADR-003_hardware_domains_services_and_controllers.md), [ADR-014](ADR-014_hardware_domains_transports.md), [ADR-018](ADR-018_multi_domain_instrument_context_pose_and_threshold_model.md), and [ADR-023](ADR-023_instrument_control_model_and_recipes.md) (§5 `Muon::Component`).

## Context

`instrument/domains/` and `instrument/hal/` were initially built around migrating legacy Gen-1
stations (`shentie-device-3`, `shentie-device-4`) from Node-RED Modbus flows. That baseline coupled
three Gen-1 assumptions into the core domain runtime:

1. `BackboneDomainServer` hard-owned host C++ state machines (`LvController`, `HvController`,
   `GasController`) above Modbus register adapters, and silently fell back to `Step(dt, nullptr)`
   simulated `HEALTH_OK` telemetry whenever a hardware poll failed or a domain lacked a
   `device_map.toml` entry.
2. `device_map.toml` (`schema_version = 1`) enforced a strict `1:1` `(bus_id, unit_id) <-> domain`
   uniqueness rule.
3. `StationHost`, `StationTopology`, `StationPoller`, and `InstrumentCore` hardcoded 8 fixed domain
   slots and spawned disabled domains unconditionally.

Next-generation dedicated PCB domain controllers (`jw_hvb` 1–2 ch HV + integrated `BME280`
chamber sensor, `jw_lvb` 10-ch capability-described LV, and future RS-485/CAN-FD controllers such as
`gas_control_brd` or COTS SCPI/Modbus instruments) run ramping, current protection, valve loops, and
fault state machines **on the device MCU**, require **N-boards-to-1-domain** channel aggregation
(e.g., two 2-ch `jw_hvb` boards forming one 4-ch Micromegas `hv` domain) as well as
**1-board-to-M-domains** sharing (`jw_hvb` serving both `hv` and `env/internal` on one RS-485 slave),
and must coexist with `shentie-device-4` today while allowing clean legacy retirement later.

## Decision

1. **Backend-agnostic domain contracts (`contracts/proto/muon/v1/`).**
   - Domain protobuf contracts (`lv`, `hv`, `gas`, `env`, `vibration`, `pose`, `daq`) model pure
     detector physics and instrument operations only: logical channels/rails, SI engineering units,
     HV polarity (`HvPolarity`, keeping `voltage_v` and `setpoint_v` as non-negative magnitudes),
     LV `nominal_voltage_v` and `tripped` status, alarms, uniform `ControlLease` +
     `MaintenanceBypass` governance across all domain `Status` messages, and opaque
     `ServiceIdentity.{backend_id, backend_version}`.
   - Contracts carry **zero** dependency on underlying hardware board layouts, register maps, wire
     transports (`Modbus`, `CAN-FD`, `SCPI`), or firmware-specific operating modes. Every backend
     adapts its physical topology and device semantics to the domain contract.

2. **`IDomainBackend` plugin seam above host software controllers (`Muon::Component`).**
   - Elevate the slow-control plugin seam from low-level register drivers to typed domain backends
     (`ILvBackend`, `IHvBackend`, `IGasBackend`, `IEnvBackend`, `IVibrationBackend`, `IPoseBackend`)
     registered in `Muon::Component` (`COMPONENT_KIND_DOMAIN_BACKEND`) with `MuonPluginInfo` ABI
     verification and JSON-Schema `ParamSchemaSpec`.
   - **Common interface & capability discovery (`DomainBackendCapabilities`):** `IDomainBackend`
     exposes a uniform lifecycle (`Initialize`, `SetEventSink`, `Step`, `SafetyPreempt`,
     `Shutdown`), polymorphic status serialization (`SerializeStatusProto`, `state_summary`,
     `health`), structured capability discovery (`DescribeCapabilities` ->
     `muon::v1::DomainBackendCapabilities`: channel/rail topology, protected IDs, feature tokens
     auto-stamped onto `ServiceIdentity.capabilities`, supported modes, measured/writable fields,
     and `DomainNumericLimit` envelopes), and a schema-governed vendor customization escape hatch
     (`ReadCustomTelemetryJson` + `ExecuteCustomCommand` advertised via `DomainCustomActionSpec`
     JSON Schemas). Every domain service exposes `GetCapabilities` and `CustomCommand` RPCs, and
     `InstrumentControlService.GetCapabilities` / `EdgeGateway` `/api/v1/capabilities` surface
     per-domain `backend_capabilities` so clients adapt dynamically without losing board-specific
     actions or telemetry.
   - `DomainServiceHost` (`BackboneDomainServer`) owns only Backbone RPC endpoints, core-held
     `ControlLease` / RBAC / `SO_PEERCRED` break-glass checks (exempting non-mutating custom queries
     where `DomainCustomActionSpec.mutating == false`), JSON-Schema validation of custom action
     parameters, `MaintenanceBypass`, `StateBus` publication, async `BackendEventSink` fault alerts,
     and comm-loss fault latching.
   - **Fail-safe hardware liveness:** Outside explicit `sim` backends, poll failures or unbound
     hardware latch `HEALTH_FAULT` (`COMM_LOST` / `BACKEND_UNBOUND`) and **never** invoke simulation
     steps or advance `observed_at`, preserving `StationPoller` staleness and safety interlocks.
   - **Legacy quarantine:** All Gen-1 Node-RED host state machines (`LvController`, `HvController`,
     `GasController`, `EnvController`, `VibrationController`, `PoseController`) and
     `Gen1*ModbusAdapter` classes live inside the `gen1_modbus` backend module so retiring Gen-1
     stations requires zero changes to `DomainServiceHost` or contracts.

3. **Many-to-many board/domain mapping (`device_map.toml` `schema_version = 2`) & `BoardSessionRegistry`.**
   - `device_map.toml` `schema_version = 2` separates `[buses.*]`, physical `[boards.*]`
     (`bus_id`, transport-specific `address`, `model`, `params`), and logical `[[bindings]]`
     (`domain_instance`, `backend`, arbitrary `params` preserved losslessly by `ConfigService` and
     UI editors). `schema_version = 1` (`[[devices]]`) auto-upgrades in `LoadDeviceMap` for 100%
     backward compatibility with `shentie-device-4`.
   - A shared `BoardSessionRegistry` arbitrates multi-domain access to the same physical board with
     priority scheduling (`Emergency P0 > Command P1 > Poll P2`) and copy-on-write poll snapshots,
     enabling both **N-to-1 channel aggregation** and **1-to-M single-poll multi-domain sharing**.

4. **In-process `Psb::Sdk` integration (`P1 > P2`).**
   - **`P1` (active baseline):** Consume the zero-dependency C++17 `Psb::Sdk` (`psb::PsbBoard`,
     vendored read-only under `platform/third_party/psb_sdk` with recorded upstream provenance)
     in-process inside `Muon::Domains` (`psb_hv`, `psb_lv`, `psb_ext_env`) over a thin
     `muon::hal::IModbusClient -> psb::IModbusTransport` bridge and `BoardSessionRegistry`.
     `SAFETY_PREEMPTION_SAFE_STANDBY` maps to graceful ramp-down (`DisableGraceful`);
     `SAFETY_PREEMPTION_ABORT` maps to immediate `ForceOutputZero` (`emergencyShutdownBoard`).
   - **`P2` (fallback):** Optional out-of-process `psb-svc` Unix-socket gRPC proxy backend for
     standalone lab benches where `psb-svc` exclusively owns the serial port.

5. **Topology-driven spawning & N-instance domain map.**
   - `StationHost` spawns only domain instances whose `presence != disabled` in
     `station_topology.toml`.
   - `StationTopology`, `StationPoller`, and `InstrumentCore` (`DispatchSafetyPreemptToDomains`,
     `HasAnyActiveBreakGlassLease`) index domains by canonical `domain_instance` key (`<domain>` or
     `<domain>/<instance>`) rather than a fixed 8-slot struct, ensuring extra instances (e.g.
     `hv/dut`) participate in safety preemption and break-glass detection.

## Consequences

- `shentie-device-4` runs unchanged through `schema_version = 1 -> gen1_modbus` auto-upgrade while
  eliminating silent simulation masking on RS-485 disconnects and preserving driver calibration
  parameters across `ConfigService` / Operator UI edits.
- Multi-board `jw_hvb` HV stacks, capability-gated 10-ch `jw_lvb` rails, and shared `jw_hvb`
  `BME280` `env/internal` telemetry plug into `Muon::Domains` without touching `contracts/` or
  `InstrumentCore`.
- Future CAN-FD or COTS backends (`gas_control_brd`, `JW-HVB-NEG`, SCPI supplies, commercial MFCs)
  add new `IDomainBackend` components (and a `Muon::Hal` SocketCAN provider after its Stage-2
  tech-stack evaluation) with zero contract churn.

## Alternatives

- **Low-level `IHvDriver` seam beneath host `HvController`/`GasController`:** rejected; causes
  split-brain state machines when dedicated PCBs execute ramping, retries, and protection in MCU
  firmware.
- **Exposing PSB/PCB board IDs, hardware channels, or firmware mode enums in `.proto` contracts:**
  rejected; leaks backend hardware topology into upper orchestration and UI contracts.
- **Mandatory out-of-process `psb-svc` gRPC daemon on `OK3568-C`:** rejected as `P1`; adds gRPC
  build/runtime footprint and a second bus-owning daemon on embedded ARM64 targets when `Psb::Sdk`
  is already zero-dependency C++17.
