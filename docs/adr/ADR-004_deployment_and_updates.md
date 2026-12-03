# ADR-004 Deployment and updates

Status: Accepted (re-baselined 2026-10-25; confirmed by owner 2026-10-26); partially superseded by [ADR-016](ADR-016_edge_buildroot_and_multi_backend_analytics.md) (adds Forlinx OK3568-C Buildroot C++17 target and dual `/dev/watchdog` + `systemd` supervision)

## Decision

- Target: Linux ARM64 edge appliance (and Linux desktops); development on x86_64.
- systemd manages service lifecycle. Software ships as Debian packages first.
- Atomic OTA (RAUC, Mender or SWUpdate) is reserved for production scale.
- Configuration, calibration and geometry are versioned data, never compiled into software.

## Why

Instruments live 5–10 years in the field, need offline and remote maintenance, and must reproduce
any past state.

## Alternatives

- Containers: extra runtime and awkward hardware access; possible later for server or cloud
  parts, not for hardware services.
- AppImage or custom bundles: rejected, weak dependency management for a long-lived product.
- OTA tool (RAUC, Mender, SWUpdate): choice deferred to production scale.

## Consequences

- The instrument release manifest (bill of materials) starts with the first instrument release
  ([engineering process §5](../../governance/engineering_process.md#5-staged-rigor)).

## Open

- Release and version model: not decided. Rough idea: layered tiers (hardware and firmware;
  software; algorithms; data, i.e. calibration and configuration).
