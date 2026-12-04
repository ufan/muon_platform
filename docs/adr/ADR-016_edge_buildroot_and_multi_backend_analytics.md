# ADR-016 Embedded Buildroot edge target, hybrid DAQ streaming and multi-backend EDM I/O

Status: Accepted (confirmed by owner 2026-12-03)
Partially supersedes: [ADR-002](ADR-002_muon_edm_serialization.md) (analytics formats and EDM implementation reference), [ADR-003](ADR-003_hardware_domains_services_and_controllers.md) (edge service protocol on Buildroot targets), [ADR-004](ADR-004_deployment_and_updates.md) (embedded OS, packaging and supervision on SBC targets)
Extends: [ADR-001](ADR-001_reconstruction_runtime.md) (C++17 Taskflow baseline for ARM64 Buildroot)

## Decision

1. **Embedded ARM64 SBC and Buildroot baseline (extends/partially supersedes ADR-004 and ADR-001):**
   - The primary embedded deployment target is **Forlinx OK3568-C** (Rockchip RK3568 4× Cortex-A55, 4 GB RAM, 32 GB onboard eMMC, with optional external NVMe/SATA SSD on high-value SKUs).
   - **Buildroot Linux (Linux 5.10 SDK, GCC 9.3/10.3)** is a first-class supported target OS alongside Debian/Ubuntu Linux. Core edge C++ libraries (`core/`) stay strictly **C++17** (`Taskflow v3.11.x` header-only for DAG execution) with minimal external build dependencies so Buildroot cross-compilation stays reliable without Conan or heavy runtime dependencies.
   - Process supervision supports **both** Linux `/dev/watchdog` + BusyBox `init` (on Buildroot images) and `systemd` (`NOTIFY_SOCKET`, on Debian/Ubuntu images) from the same binary.

2. **Edge control and high-rate raw data transport (partially supersedes ADR-003):**
   - On Buildroot embedded targets where cross-compiling `libgrpc++`/Abseil is unwarranted, domain services may expose **HTTP/JSON + WebSocket/SSE** (`OpenAPI 3.1.0` + `AsyncAPI 3.0.0` + `RFC 9457` + `CloudEvents 1.0` + `OpenMetrics 1.0`) for control, status, and live telemetry, while keeping protobuf/gRPC valid for rich Linux servers and gateways.
   - High-rate raw detector streams (`10 KB/s – 50+ MB/s`) never wrap per-packet payloads in gRPC/Protobuf; DAQ uses a **hybrid tap**: a formalized, crash-isolated **`ZeroMQ` (`libzmq`/`cppzmq` `ipc://` `ZMQ_PUB`/`SUB`)** stream fed zero-copy from a bounded intrusive-refcount `SlabStore` (`zmq_msg_init_data`) for live local `muon_preprocess` (with zero eMMC writes when recording is disabled, and optional `FairMQ` SHM / `iceoryx2` upgrade path if future waveform boards exceed `~500 MB/s`), paired in parallel with optional multi-channel **Foxglove MCAP** segment recording and closed-segment replication.
   - Rollout follows two phases: **Phase 1** on `x86_64` Ubuntu desktop + live FX3 bench hardware (`shentie-device-3` / `jw-muon-150test`) → **Phase 2** ARM64 SBC (`OK3568-C` Buildroot) cross-compile and verification.

3. **Multi-backend EDM serialization and `podio` reference (partially supersedes ADR-002):**
   - `MuonEDM` is implemented in pure C++17 headers (`FlatTable<T>`, pointer-free `OneToOne`/`OneToMany` index relations, `BatchFrameDepot` buffer recycling, and `T::reflect()` tuple metadata, with no custom YAML code generator), treating **`AIDASoft/podio`** as the architectural reference implementation for `Frame` immutability, relation semantics, and future iterations.
   - Serialization sits behind a uniform C++17 `IFrameWriter` / `IFrameReader` interface with three CMake-selectable backends:
     1. **Compact binary (`zstd` + CRC)** — always enabled (OK3568-C Buildroot edge, desktop, cloud);
     2. **CERN ROOT (`TTree` / `RNTuple`, dictionary-free NanoAOD style)** — enabled via `-DMUON_WITH_ROOT=ON` for physics/detector R&D;
     3. **Apache Arrow / Parquet** — enabled via `-DMUON_WITH_ARROW=ON` for cloud data lakes and ML/analytics pipelines.

What remains in force from ADR-001, ADR-002, ADR-003 and ADR-004:
- Hardware stays behind domain services and controllers; DAQ uses a dedicated link;
- Online and offline share identical algorithm code over Muon EDM and immutable conditions;
- Configuration, calibration and geometry remain versioned data outside compiled code; Debian + `systemd` remains supported on server/Ubuntu/Debian deployments.

## Why

- Stock Forlinx OK3568-C Buildroot toolchains ship GCC 9.3/10.3 (solid C++17, incomplete C++20) and benefit from a ~200 MB rootfs with near-zero background OS flash wear on 32 GB soldered eMMC SKUs.
- Standard eMMC-only SKUs need zero-eMMC-wear live local preprocessing (via RAM/SHM ring), while SSD SKUs need durable segmented archives and reliable WAN catch-up.
- Detector physicists require native CERN ROOT files without custom `rootcling` dictionary plugins, while cloud/application pipelines require native Apache Parquet/Arrow.
