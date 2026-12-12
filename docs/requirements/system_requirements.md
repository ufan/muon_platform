# Product and system requirements

Status: draft. Product context (§1–§3) and the agreed top-level requirements (§4–§7). Each domain
adds IDs (`SYS-NNN`, `HV-NNN`, …), numeric targets and acceptance criteria when it enters its
iteration ([engineering process §3](../../governance/engineering_process.md#3-requirement-ids)). How
the system meets them is in the [system architecture](../architecture/system_architecture.md).
Merged 2026-10-25 with the former `product_landscape.md` (full text in git); updated 2026-12-12 from [ui_ux_architecture.md](../notes/ui_ux_architecture.md) and [ADR-022](../adr/ADR-022_omnichannel_capability_adaptive_ui_and_lab_desktop.md).

## 1. Product

A portable scientific sensing instrument for non-invasive density imaging and structural
monitoring of large objects. Micromegas gaseous detectors track natural cosmic-ray muons; dense
regions absorb more of them, so the angular muon flux behind an object reveals its density:

```text
muon -> detector telescope -> trajectories -> angular flux -> density inversion -> 3D density
```

Compared with conventional inspection it is passive, penetrates large volumes and can monitor for
years. The product is a complete sensing system (detector, embedded control, reconstruction, data
platform, interpretation), and its long-term value lies in reconstruction algorithms,
application-specific models, accumulated data and engineering workflows.

## 2. Applications

| Application | Questions answered | Products |
|---|---|---|
| TBM advance geological prediction | geology ahead of the cutter head: cavities, water-bearing zones, abnormal structures | density anomaly map, risk indicator, prediction report |
| Dam and civil infrastructure monitoring | seepage, internal erosion, density degradation, voids, foundation anomalies | density distribution, anomaly evolution, digital twin update |
| Large industrial equipment (blast furnaces) | burden distribution, material density, internal wear of inaccessible hot interiors | density maps |
| Large storage structures (tanks, silos, reactors) | filling distribution, density changes, abnormal regions | density maps |
| Geological exploration and research | subsurface density structure | density models, datasets |

## 3. Deployment modes and roadmap

| Mode | Installation | Processing | Workflow |
|---|---|---|---|
| Survey | mobile, short-term, one or several sites, optimized geometry | offline reconstruction | deploy → acquire → reconstruct → engineering evaluation |
| Continuous monitoring | fixed, long-term, unattended, one or several sites, cloud connection | online reconstruction, quasi-real-time reports over a moving time window | stream → reconstruct → trend analysis → warning |
| Academic / lab desktop | tabletop appliance with integrated SBC, or direct-host loose detector testbench on a Linux PC (zero SBC) | interactive online reconstruction, calibration and multi-format publication export | configure hardware/Z-spacing → acquire → inspect/calibrate → export |
| OEM / partner integration | detector, readout and optional slow-control modules embedded in partner host systems or enterprise SCADA / digital-twin portals | in-process C++17 / C ABI host runtime SDK, or self-describing HTTP/WS APIs, TypeScript SDK and W3C Custom Elements | embed runtime or web components → control/stream → partner workflow |

| Generation | Focus |
|---|---|
| 1 | reliable detector operation, manual deployment, offline reconstruction |
| 2 | online reconstruction, remote monitoring, automated diagnostics |
| 3 | multi-instrument deployment, cloud analytics, AI-assisted interpretation |

## 4. Functions

The system shall:

1. acquire detector data continuously, keep the raw data byte-exact and immutable, timestamp it and
   report acquisition status;
2. generate and ramp the detector bias voltage, measure voltage and current, and protect the
   detector and supply;
3. regulate gas flow, monitor pressure and protect the gas system;
4. measure detector orientation and position, and the operating environment (pressure,
   temperature, humidity);
5. reconstruct hits, clusters and tracks, and produce rates, angular distributions and inputs for
   density reconstruction;
6. process live and replayed data identically;
7. record, for every scientific product, the instrument, firmware, detector configuration, geometry,
   calibration, algorithm and software versions, and time;
8. provide persona-separated operator and analyst surfaces: a strictly read-only customer/stakeholder
   muography delivery monitor, a unified multi-window operator and commissioning console (excluding
   replay), a pluggable R&D and analysis workbench, a scriptable CLI and 2-mode terminal UI able to
   run independently or in parallel alongside active GUIs, and a dual-topology lab desktop instrument;
9. replay historical runs for offline analysis and A/B algorithm comparison directly on workstations
   or compute servers from raw archives, historical telemetry/track databases, run catalogs and local
   files without target-board hardware or slow-control emulation in the loop (keeping target-board
   hardware-in-the-loop simulation separate for engineering verification);
10. expose self-describing HTTP/streaming APIs, a framework-free client SDK, embeddable W3C Custom
    Elements and an in-process Host Instrument Runtime SDK (C++17 and C ABI) for digital-twin, SCADA
    and OEM partner integration.

Out of scope: cooling and dehumidification; they are no longer a required domain.

## 5. Operation and lifecycle

The system shall:

1. run unattended, recover through watchdogs, report faults, allow remote service-plane and
   ground-truth host hardware diagnostics (Linux `sysfs` USB link facts, bus-safe Modbus register
   probes, IPC socket liveness, SQLite WAL health and clock synchronization) and shut down safely;
   HV safety, gas safety and DAQ data integrity are critical;
2. support several instrument variants and independent subsystem upgrades;
3. govern configuration without recompiling through role-partitioned, preflight-validated, atomic and
   reversible updates (zero server mutation on read-only monitors; site/bus commissioning and
   approved-profile selection for operators; pipeline, QC, geometry and calibration authoring with
   replay backtesting in the workbench; and idle/HV safety interlocks before apply);
4. manage manufacturing configuration, calibration, software and firmware updates, and deployment
   records.

## 6. Constraints

- Linux; development and analyst replay on x86_64 workstations/servers, deployment on Linux desktops
  and ARM64 edge appliances.

## 7. Performance

To be defined per domain: detector event rate, reconstruction throughput, processing latency, data
and storage bandwidth, CPU use.
