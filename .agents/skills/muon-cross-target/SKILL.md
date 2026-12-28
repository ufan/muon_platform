---
name: muon-cross-target
description: Vendor-neutral embedded Linux cross-compilation and native hardware board verification (active default target: OK3568-C via jw-ok3568-dev). Use whenever building, testing, or verifying ARM64/AArch64/SBC/SoM/OK3568 targets, QEMU smoke checks, or board deployments.
---

# Embedded Cross-Target Workflow (`muon target`)

## Hard Rules

1. **NEVER handcraft ad-hoc local `aarch64-linux-gnu-g++` + `qemu-aarch64-static` cross-builds** on the workstation when a target profile and dedicated build host exist under `platform/targets/*.yml` (active default: `ok3568` → `jw-ok3568-dev` on `jw-srv-dev`). Local Ubuntu cross-compilers have a different GCC/glibc ABI than the target Buildroot SDK (`GCC 12.4.0`, `glibc 2.41`) and waste local cycles.
2. **Never hardcode vendor names in product repositories:** Keep `CMakePresets.json` vendor-neutral (`cross` and `cross-test` presets wired through `platform/cmake/toolchains/target-cross.cmake`). Target-specific settings live only in `platform/targets/<target>.yml` and `platform/cmake/toolchains/<target>*.cmake`.
3. **Strict `.muon/bench/` boundary:**
   - `.muon/bench/bench.yml` is **read-only static hardware inventory** (SSH aliases, IPs, MACs, permanent safety rules). Never add `status:` or `lease:` keys to `bench.yml` (`muon doctor` fails on mutable keys).
   - `.muon/bench/leases.yml` is the **single dynamic occupancy & maintenance ledger**, managed exclusively via `muon wt lease` / `release` / `list` (supports `<lane>`, `trunk`, and `maintenance` holders).
4. **Mandatory board safety:** Before copying or running binaries on any physical board, verify `/sys/class/net/eth0/address` against `.muon/bench/bench.yml` and verify 3-way SHA-256 (build VM == workstation == board). Never flash firmware or reboot a board unless explicitly tasked.

## Standard Commands

```sh
muon target list                                  # list registered target profiles (platform/targets/*.yml)
muon target info [--target ok3568]                # show build host, SDK, boards, and active leases
muon target build [repos...] [--with-deps]        # incremental Ninja cross-build on dedicated build host
muon target build --tests [repos...]              # cross-test preset (BUILD_TESTING=ON, -O2 -g)
muon target test [repos...] [--board <alias>]     # native target board C++ test run + /tmp cleanup
muon bench deploy --profile <slice> [<board>]     # modular slice deploy (daq|daq-pipe|slowctrl|full) -> ~/muon-bench/
muon bench diagnose [<board>]                     # 3-layer hardware/process/log first-aid diagnostic report
```

- **Modular bench slices & handoff card (`platform/governance/bench_workflow.md`):** For interactive board/bench debugging, never deploy the full 6-daemon stack when a focused slice (`daq`, `daq-pipe`, `slowctrl`) suffices, never scatter binaries in `/tmp`, and always emit the 5-item Bench Handoff Card (`~/muon-bench/benchctl diagnose`).

- **Build serialization:** `muon target build` acquires a transient `jw-ok3568-dev:muon-cross` lease in `.muon/bench/leases.yml` and runs `run-job.sh start --lock muon-cross --wait-lock` on the build VM (separate from `--lock bsp`), preserving persistent incremental Ninja build directories (`muon-build/`, `test-build/`), `legacy/`, `testdata/`, and `ui/web/node_modules`.
- **Primary + fallback board selection:** For `ok3568`, `ok3568-device-1` is the primary dev verification board and `ok3568-device-2` is the automatic fallback when `ok3568-device-1` is leased by another lane in `.muon/bench/leases.yml` (or pass `--board ok3568-device-2` explicitly).
- **Direct CMake presets (inside build host):** Prepend `<sdk_root>/bin` to `PATH` (provides CMake `3.28.1` + `ninja`) and export `MUON_TARGET=ok3568`, `MUON_TARGET_EXTRA_SYSROOT`, and `MUON_CODEGEN_PREGENERATED_DIR`, then run `cmake --preset cross` or `cmake --preset cross-test`. `target-cross.cmake` keeps `Python3_EXECUTABLE=/usr/bin/python3` so SDK Python never shadows `PyYAML`.

## References

- Target profile: `platform/targets/ok3568.yml`
- Cross-compile & live replay bench guide: `platform/governance/ok3568_cross_compile.md`
- BSP, kernel, DTS, flashing & `gdb-multiarch` guide: `platform/governance/ok3568_bsp_and_board_guide.md`
