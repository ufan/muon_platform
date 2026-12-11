# OK3568-C Cross-Compilation & Board Verification

Status: current (how-to; normative target baseline in [ADR-019](../docs/adr/ADR-019_unified_v3_backbone_gateway_core_and_ok3568_bsp.md)).

Guide for cross-compiling Muon Platform v3 repositories for Forlinx **OK3568-C** (`FET3568-C V1.0` / `OK3568-C V1.1`, Rockchip RK3568 4× Cortex-A55) using the daily build VM and verifying on hardware boards.

## 1. Target Baseline & Hardware Roles

- **OS & Toolchain:** Linux `6.1.118`, Buildroot `2024.02` (`OK3568_C_buildroot_defconfig`), GCC `12.4.0`, `glibc 2.41`, `systemd 254.9`. Do not mix Linux 5.10 artifacts or layouts into this workflow.
- **Board split:** Host-local SSH aliases, reserved IPs, MACs, and USB/debug hosts live in `<workspace>/.muon/bench/bench.yml` (git-excluded, `chmod 600`; template: [`../templates/bench/bench.yml.example`](../templates/bench/bench.yml.example)):
  - **Development verification board (`ok3568-device-1`):** dedicated to cross-compiled app/service checks and `gdb-multiarch` source debugging over SSH stdio.
  - **Bench & integration board (`ok3568-device-2`):** reserved for full system bench and integration testing.
- **Mandatory identity checks:** Before copying or running binaries on a board, verify `/sys/class/net/eth0/address` against `.muon/bench/bench.yml` and compare SHA-256 across VM, workstation, and board. Never flash or reboot a board unless explicitly tasked.

## 2. Build VM & Persistent Job Execution

- **Daily build VM:** `jw-ok3568-dev` (`ok3568-dev-jammy` on `jw-srv-dev`, user `forlinx`). Keep `ok3568-vendor-baseline` powered off except for explicit baseline reference checks.
- **Relocated Application SDK:** `/home/forlinx/app-sdk/aarch64-buildroot-linux-gnu_sdk-buildroot` (auto-detected by [`../cmake/toolchains/ok3568-aarch64.cmake`](../cmake/toolchains/ok3568-aarch64.cmake)).
- **Persistent jobs (`run-job.sh`):** Prefer `/home/forlinx/dev-env/run-job.sh` (`systemd-run --user` + `flock` with user lingering enabled) over `tmux` for non-interactive builds so jobs survive SSH disconnects, serialize shared-tree access cleanly, and support cgroup stop/status/log queries:
  - Shared BSP tree (`/home/forlinx/work/sdk`): `run-job.sh build <configure|kernel|full>` (acquires `--lock bsp`).
  - Independent Muon cross-compiles (outside `/home/forlinx/work/sdk`): `run-job.sh start --name <label> --lock none -- <cmd...>`.
  - Keep `tmux` for interactive PTY work (`./build.sh kconfig`, serial console `115200 8N1`).

## 3. Sysroot Dependencies & `OK3568_EXTRA_SYSROOT`

- **Buildroot alignment & scope boundary:** Custom Muon-dedicated Buildroot SDK/firmware generation and peripheral DTS/kernel checks are deferred until the `ok3568-device-2` testbench is ready. Until then, staged dependencies mirror Forlinx's official Buildroot `2024.02` package recipes (`buildroot/package/*/*.mk`) in version and build options, while non-Buildroot libraries (`platform/third_party/`) follow upstream CMake/header-only conventions.
- **Included in stock Application SDK sysroot:** `libprotobuf 3.21.12` (+ host `protoc 3.21.12`), `libsqlite3`, `libudev`, `libstdc++` (`GCC 12.4.0`), `OpenSSL`.
- **Vendored in `platform/third_party/` (`ADR-021`):** `boost_histogram` (header-only), `eigen3 3.4.0` (header-only), `quill v9.0.3` (header-only), `nanoarrow v0.9.0` (C11 static lib `muon_dep_nanoarrow`), `comms`, `asio`, `cli11`, `hfsm2`, `tomlplusplus`, `libhv` (gateway-only), `mcap`.
- **Staged in `OK3568_EXTRA_SYSROOT`** (before a custom Buildroot image using [`../templates/ok3568/muon_ok3568_fragment.config`](../templates/ok3568/muon_ok3568_fragment.config)):
  - `zstd 1.5.5`, `nlohmann_json 3.11.3`, `zeromq 4.3.5`, `cppzmq 4.10.0`, `oneTBB 2021.11.0`, `libusb 1.0.26` (`--enable-udev`), `libmodbus 3.1.10` (`ac_cv_func_malloc_0_nonnull=yes`), and `Catch2 3.5.2` (static `-DBUILD_SHARED_LIBS=OFF -DCATCH_INSTALL_DOCS=OFF`, matching `catch2.mk`, for `-DBUILD_TESTING=ON`).
  - Install all staged dependencies and Muon packages with `--prefix=/usr` / `-DCMAKE_INSTALL_PREFIX=/usr`, `-DCMAKE_INSTALL_LIBDIR=lib`, and `DESTDIR=<OK3568_EXTRA_SYSROOT>` so `pkg-config` (`PKG_CONFIG_SYSROOT_DIR`) and `find_package()` resolve paths cleanly without multiarch dir drift.
  - Note for `oneTBB 2021.11.0` on GCC 12.4.0: pass `-DTBB_STRICT=OFF -DCMAKE_POLICY_VERSION_MINIMUM=3.5`.

## 4. Codegen Policy & Cross-Compile Flags

- **Schema-only Git tracking & dev-host pre-generation:** Only schemas are tracked in Git ([`contracts/wire/fx3/schema/fx3_wire.xml`](../../contracts/wire/fx3/schema/fx3_wire.xml) and `contracts/proto/muon/v1/*.proto`). Generated C++ headers/sources and descriptor sets remain git-ignored. Any `CommsDSL` `.xml` schema is strictly a derived model deduced from the ground-truth FX3 wire specification (`daq/ref/fx3/gen1/` + immutable golden captures), never the ground truth itself.
- **Dev-host pre-generation (`home-pc`):** Before syncing sources to `jw-ok3568-dev`, run `bash contracts/scripts/pregen_host_codegen.sh /tmp/muon-host-pregen` on `home-pc` (runs `commsdsl2comms 6.3.2 --warn-as-err` and `protoc 3.21.12`, emitting `commsdsl_meta.txt` and `proto_meta.txt` SHA-256 stamps). Pass `-DMUON_CODEGEN_PREGENERATED_DIR=/tmp/muon-arm64/host-pregen` to CMake on `jw-ok3568-dev`; [`MuonCommsDslCodegen.cmake`](../cmake/MuonCommsDslCodegen.cmake) and [`MuonProtoCodegen.cmake`](../cmake/MuonProtoCodegen.cmake) verify all schema SHA-256 digests and `protoc` version (`3.21.12`) and fail fast if stale, with zero `commsdsl2comms` or `protoc` invocations on the build VM.
- **Tradeoffs & migration path:** Dev-host pre-generation is an **interim** workflow so `jw-ok3568-dev` needs no custom host `commsdsl2comms` (Boost/C++17) build on top of the stock Forlinx VM. Its primary constraint is **version coupling**: dev-host `protoc` (`3.21.12`) and `commsdsl2comms` (`6.3.2`) must stay version-locked to the target sysroot's `libprotobuf 3.21.12` and vendored `comms` (do not upgrade workstation `protobuf-compiler` without matching the sysroot), and every schema edit requires re-running `pregen_host_codegen.sh` before syncing. Note that the stock Forlinx Application SDK already ships a version-matched `host/bin/protoc 3.21.12` and only lacks `host-commsdsl`. When CI is added (near-term: pinned host-tools prefix/container on the builder) or the custom Muon Buildroot SDK is built (long-term: Buildroot `host-protobuf` + `host-commsdsl` packages baked into the SDK), drop `-DMUON_CODEGEN_PREGENERATED_DIR` so CMake runs the SDK's version-locked host generators directly in a single self-contained build step.
- **Topological build order:** Build and install into `DESTDIR=$EXTRA` in order:
  `contracts` → `backbone`, `core` → `daq`, `gateway`, `instrument`.

Common CMake configuration flags:

```sh
-G Ninja
-DCMAKE_BUILD_TYPE=RelWithDebInfo
-DCMAKE_TOOLCHAIN_FILE=<src>/platform/cmake/toolchains/ok3568-aarch64.cmake
-DOK3568_EXTRA_SYSROOT=$EXTRA
-DMUON_VENDOR_DIR=<src>/platform/third_party
-DMUON_CODEGEN_PREGENERATED_DIR=/tmp/muon-arm64/host-pregen
-DCMAKE_INSTALL_PREFIX=/usr
-DCMAKE_INSTALL_LIBDIR=lib
-DCMAKE_PREFIX_PATH=$EXTRA/usr
-DBUILD_TESTING=OFF
```

For `gateway/`, also set `-DMUON_CONTRACTS_DESCRIPTOR_DIR=/usr/share/muon_contracts/contracts.d` and `-DMUON_CONTRACTS_DESCRIPTOR_FILE=/usr/share/muon_contracts/contracts.pb.bin` so VM staging paths are not baked into `libmuon_gateway.so` (or point to the staged descriptor path when running `gateway_tests`).

### Cross-Compiling the Full C++ Test Suite (`-DBUILD_TESTING=ON`)

- Pass `-DPython3_EXECUTABLE=/usr/bin/python3` so codegen scripts (`daq/tests/generate_fsm_contract_header.py`) use the VM's Python 3.10 + `PyYAML` rather than the SDK Python.
- Pass `-DCMAKE_CXX_FLAGS_RELWITHDEBINFO="-O2 -g" -DCMAKE_C_FLAGS_RELWITHDEBINFO="-O2 -g"` (keeping `<cassert>` active without `-DNDEBUG` while preserving `-O2` optimization and debug symbols).
- Because CMake bakes source/binary fixture paths into test binaries (`MUON_*_DIR`, `$<TARGET_FILE:...>`), bind-mount the VM workspace to a shared path prefix (`sudo mount --bind /home/forlinx/work/muon-arm64 /tmp/muon-arm64`) and extract the stripped test bundle to `/tmp/muon-arm64` on `ok3568-device-1` so all fixture and helper paths resolve verbatim.

## 5. Verification, Live Replay Bench & References

- **Native ARM64 unit/E2E verification:** `ok3568-device-1` executes all **39 compiled C++ test binaries (`50` test invocations: `38` runnable test executables + `backbone_fault_worker` helper across `contracts`, `backbone`, `core` including `Muon::Qc` & 4 plugins, `daq`, `gateway` including `gateway.toml` `[GW-001]`, and `instrument` including `plant_replayd_test`)** natively under `LD_LIBRARY_PATH=/tmp/muon-arm64/sysroot/usr/lib`. Host-only Python schema checks and CMake `package_consumer` compile checks run on the dev host.
- **Full-system direct-DB live replay bench (`jw-srv-dev` → `ok3568-device-1`):**
  - Because `ok3568-device-1` has no attached DAQ/sensor hardware and `ok3568-device-2` is pending bench integration, end-to-end validation runs the feeder on `jw-srv-dev` (`192.168.101.200`) feeding `ok3568-device-1` (`192.168.101.251`) over the LAN:
    1. Deploy `x86_64` `muon_replay` + `muon_plant_replayd` + `db_stream_prefetcher.py` + `.venv` (`pymysql`, `pymongo`) via `bash instrument/tools/replay_feeder/deploy_feeder_srv.sh` (requires `chmod 600 ~/.muon/bench/credentials.env` copied privately by the operator to `jw-srv-dev`, plus LAN-scoped `ufw` allow rules from `192.168.101.251` on TCP `5560:5563` and `15330,15331,15501,15503,15505`).
    2. Start `run_feeder_srv.sh` on `jw-srv-dev`: streams read-only 30-minute MySQL (`UTC+8` → `UTC`) + MongoDB (`UTC`, `readPreference=secondaryPreferred`) chunks into `muon_plant_replayd` (5 Gen-1 Modbus-TCP buses + TBM `RegimeService` push + `ScenarioReplayService` `:5563`) alongside `muon_replay` (`.dat` raw slabs on `:5560..:5562`).
    3. Preflight-validate the station config bundle with `muon station validate <config-dir> --strict`, then run `instrument/config/ok3568_replay_bench/run_ok3568_stack.sh` (or `platform/tools/install_systemd_units.sh` transient `systemd` units) on `ok3568-device-1`: launches `muon_mbusd` (×3), `muon_stationd --mode gen1`, `muon_online_pipe` (`oneTBB` + `Muon::Qc` + `Boost.Histogram`), `muon_telem_tap`, and `muon_gatewayd --config <config-dir>/gateway.toml` (`:18080`, loading `instrument/config/ok3568_replay_bench/gateway.toml`). Inspect live state via `muon_gwctl --url http://192.168.101.251:18080` and `/metrics`.
- **Emulation:** `qemu-aarch64-static -L "$SYSROOT"` with `LD_LIBRARY_PATH="$EXTRA/usr/lib:$SYSROOT/usr/lib:$SYSROOT/lib"` verifies userspace ELF loading only; it does not test USB/FX3, RS-485/Modbus, DMA, or kernel drivers.
- **Debugging:** Build with `-g` (e.g. `RelWithDebInfo` or `-g -Og`) and attach workstation `gdb-multiarch` to BSP `gdbserver` over SSH stdio (no open debug TCP port needed).
- **External & archive references:** Local Forlinx BSP/manuals/TRMs/pinmux tables (`~/backup/forlinx`), official Forlinx OK3568-C documentation (`docs.forlinx.net/rockchip/ok3568-c/`), and upstream Rockchip RK3568 Linux/Buildroot documentation.
