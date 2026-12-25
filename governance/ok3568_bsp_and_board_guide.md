# OK3568 development guide for AI agents

Use this file as development context, not as an instruction to build, reboot
or flash automatically. Follow the current user task and project rules.

## Target and working environment

- Tested target: FET3568-C V1.0 SoM, OK3568-C V1.1 carrier, 4 GiB DDR4.
- Tested BSP: **Linux 6.1.118**, `OK3568_C_buildroot_defconfig`.
- Daily environment: fresh Ubuntu 22.04 VM `ok3568-dev-jammy` on `jw-srv-dev`.
- Preserve `ok3568-vendor-baseline` for reference. Docker is retired.
- Do not mix Linux 5.10 sources, configurations, loaders or partition layouts
  into this workflow. That branch has not been validated in these VMs.

From the existing workstation account:

```bash
ssh -J jw-srv-dev -i ~/.ssh/code forlinx@192.168.124.20
```

Inside the guest, the BSP is `/home/forlinx/work/sdk`. The configured tree is
shared across sessions: coordinate edits/builds, use a unique tmux session,
and avoid resets, clean builds or environment reinstalls unless needed.

## Find the right layer

Paths below are relative to the BSP root:

| Change | Starting point |
| --- | --- |
| Application | Your project, or vendor examples under `app/forlinx/` |
| Board build selection | `device/rockchip/.chips/rk3568/OK3568_C_buildroot_defconfig` |
| Kernel | `kernel/` (the `kernel-6.1/` tree) |
| Kernel saved configuration | `kernel/arch/arm64/configs/OK3568-C-linux_defconfig` |
| Board device tree | `kernel/arch/arm64/boot/dts/rockchip/OK3568-C-linux.dts` |
| Included board descriptions | `OK3568-C-common.dtsi`, `OK3568-C-cam.dtsi` in the same directory |
| Buildroot package selection | `buildroot/configs/rockchip_ok3568-c_defconfig` |
| Rootfs file overlay | `buildroot/board/rockchip/rk3566_rk3568/fs-overlay/` |
| Default prebuilt rootfs | `prebuilts/forlinx/rk3568/buildroot/rootfs.ext4` |
| Generated firmware | `output/firmware/`, also exposed through `rockdev/` |

The supplied 6.1 package's `u-boot/make.sh` reports `close_uboot_source`.
Treat its supplied bootloader as a prebuilt component; do not assume this
release supports rebuilding U-Boot from complete source.

## Application work

Use the relocated **application SDK**, which matches the target userspace:

```bash
APP_SDK=/home/forlinx/app-sdk/aarch64-buildroot-linux-gnu_sdk-buildroot
CC="$APP_SDK/bin/aarch64-buildroot-linux-gnu-gcc"
CXX="$APP_SDK/bin/aarch64-buildroot-linux-gnu-g++"
"$CC" hello.c -o hello-c
"$CXX" -std=c++17 hello.cpp -o hello-cpp
file hello-cpp
readelf -l hello-cpp
qemu-aarch64-static -L "$("$CXX" -print-sysroot)" ./hello-cpp
```

Expect AArch64 ELF output. Use target headers/libraries from the SDK sysroot;
do not satisfy target dependencies with the VM's native `/usr/include` or
libraries. Configure CMake/pkg-config for cross-compilation when applicable.
Emulation checks userspace execution, not GPIO, DMA, interrupts or drivers.

For a quick board test, transfer the executable to `/tmp` on the confirmed
target and run it there. Resolve `BOARD_IP` from the board's current console
or network state; old DHCP addresses are not durable configuration.

```bash
# From a machine that can reach the physical board; set BOARD_IP first.
scp ./hello-cpp root@"$BOARD_IP":/tmp/hello-cpp
ssh root@"$BOARD_IP" 'chmod +x /tmp/hello-cpp; /tmp/hello-cpp'
```

For permanent inclusion, add the executable/service through the appropriate
rootfs overlay or Buildroot package rather than relying on a manual `/tmp`
deployment. Verify permissions, startup behavior and target dependencies.

## Kernel, drivers and device tree

Start from the existing configured tree. For a saved kernel configuration
change, the vendor command is:

```bash
cd /home/forlinx/work/sdk
./build.sh kconfig
```

The supplied hook runs menuconfig, saves a defconfig and updates
`OK3568-C-linux_defconfig`. Review that source diff. Editing only the generated
`kernel/.config` is not a durable configuration change.

For device-tree work, inspect the included `.dtsi` files and relevant binding
documentation before changing properties. Check pinmux conflicts, GPIO
polarity, voltage/regulator requirements, clocks, resets and interrupts
against the actual carrier schematic. Keep vendor DDR/suspend settings
unless changing them is part of the task. Verify the deployed/live tree and
driver probe result; a source edit alone does not show the board used it.

Build an external module against this BSP's already-built kernel and its
configuration/symbol data, not the Ubuntu VM kernel. Example from a module
directory containing its Kbuild/Makefile:

```bash
KDIR=/home/forlinx/work/sdk/kernel
CROSS=/home/forlinx/work/sdk/prebuilts/gcc/linux-x86/aarch64/gcc-arm-10.3-2021.07-x86_64-aarch64-none-linux-gnu/bin/aarch64-none-linux-gnu-
make -C "$KDIR" M="$PWD" ARCH=arm64 CROSS_COMPILE="$CROSS" modules
modinfo -F vermagic ./your_module.ko
```

Match the running board kernel, configuration and module ABI. Do not install
target modules into the VM's `/lib/modules`. See the kernel's
[external-module guide](https://docs.kernel.org/kbuild/modules.html).

## Build and package the right output

Inside the fresh guest, choose the needed scope:

```bash
# Kernel and modules
bash /home/forlinx/dev-env/run-build.sh kernel

# Complete vendor build and image packaging
bash /home/forlinx/dev-env/run-build.sh full
```

**A kernel-only build does not refresh an existing `update.img`.** Run the
full workflow before distributing a full firmware image. Partial kernel
deployment also needs matching modules and the correct DTB/boot packaging;
do not write raw `Image` bytes to an assumed partition or reuse 5.10 offsets.
The [Forlinx compilation guide](https://docs.forlinx.net/rockchip/ok3568-c/OK3568-C_Linux6_1_118_User_Compilation_Manual.html#source-code-compilation)
describes these build modes.

Results are saved under `/home/forlinx/results/<UTC timestamp>-<action>/`:
check `exit-code.txt`, `build.log`, `time.txt`, configuration snapshots and
`artifacts.sha256`. Use the first substantive error, not only the final
wrapper failure. Preserve changes and logs before any cleanup.

## Root filesystem changes

The normal workflow reuses `rootfs.ext4`, installs kernel modules, applies
the overlay, and packages it. A successful full build does not mean every
Buildroot package and bootloader was rebuilt from source.

For files/configuration, the current hook copies the overlay into that image.
It does not use `rsync --delete`: removing an overlay source file does not
automatically remove a file already copied into a reused image. Use a clean
working copy when checking reproducibility of additions/removals.

For package/library changes, editing the Buildroot defconfig alone is not
enough while the prebuilt image is selected. In a dedicated work copy,
preserve and move the prebuilt image aside to select the source-build path,
then verify the resulting package set. This longer Buildroot rebuild has
not been part of our accepted default build. See the same
[official compilation guide](https://docs.forlinx.net/rockchip/ok3568-c/OK3568-C_Linux6_1_118_User_Compilation_Manual.html#full-compilation-test).

## Network defaults and storage retention

The daily Linux 6.1.118 BSP now configures `eth0` with DHCPv4 and
`ClientIdentifier=mac`. Source files are
`buildroot/board/rockchip/common/base/etc/systemd/network/10-eth0.network`
and `buildroot/board/rockchip/rk3566_rk3568/fs-overlay-c/etc/systemd/network/10-eth0.network`.
The board-specific overlay is required for the vendor prebuilt-rootfs path.
The vendor reference VM remains unchanged.

The local board has a user-configured router reservation at
`192.168.101.251` for MAC `3a:af:62:02:4d:c0`. Workstation SSH alias:
`ok3568-device-1`, user `root`; `ssh ok3568-device-1` was verified against
the expected board MAC and DHCP address. Each other board needs its own
MAC reservation; do not hardcode this board's MAC in firmware. DHCP supplies
gateway and DNS. Recheck the lease after router changes.
The second board, physically connected to `jw-srv-dev`, is named
`ok3568-device-2`, with user-configured router reservation
`192.168.101.253`, MAC `86:8f:a0:e6:7d:19`. The workstation alias
`ok3568-device-2` (root) and board identity were verified.
It passed flash, boot, reboot, stable MAC, SSH from server/workstation and
SCP application execution. Evidence: `results/board-server/`.
Its debug adapter is `7a7d997d264fed119c83c91acdf2b06c`; use the server
udev rule/helper under `tools/board/`, which grants access to dialout.
Its temporary server firmware copy was removed after validation; no raw dump.

Current DHCP firmware: `artifacts/linux-6.1.118-dhcp/update.img`.
Evidence: `results/board-local/dhcp-validation/`.

Avoid unbounded artifact retention. Keep current, previous and vendor-reference
full firmware images (about 6.6 GiB total at present); a new candidate can
temporarily add about 2.2 GiB until acceptance and reviewed pruning.
Do not create routine raw eMMC dumps or full VM clones. The original
29 GiB board dump was deleted on 8 December 2026 after the user declared
it unnecessary; checksum and provenance records remain in
`results/board-local/backup/`. Original board-state recovery from that raw
dump is no longer available. No new dump is required for a configuration-only
firmware test.
Cold VM images belong on server `/srv/forlinx-cold`; future archives belong
on `/srv`, not server root. No automatic retention/pruning job is installed.
Check host filesystems before large jobs; use 100 GiB server-root free space
as a manual stop threshold. Do not delete existing user data automatically.
The local project resides on `/home/yong/backup`, a separate disk; avoid
staging large artifacts on the workstation root SSD.

## Routine application deployment

Run these commands on the workstation from the project directory. This
uses the existing SDK test application; actual applications use their own
build commands with the same SDK/compiler and transfer checks.

```bash
ssh jw-ok3568-dev 'bash /home/forlinx/dev-env/run-build.sh app-smoke'
# Set VM_RUN to the Results directory printed by that invocation.
VM_RUN=/home/forlinx/results/20261208T063337-app-smoke
mkdir -p artifacts/app-current
scp "jw-ok3568-dev:$VM_RUN/hello" artifacts/app-current/hello
ssh jw-ok3568-dev "sha256sum $VM_RUN/hello"
sha256sum artifacts/app-current/hello

# Select the board explicitly and confirm its MAC against the table below.
BOARD=ok3568-device-2
ssh "$BOARD" 'cat /sys/class/net/eth0/address'
scp artifacts/app-current/hello "$BOARD":/tmp/ok3568-app-test
ssh "$BOARD" 'sha256sum /tmp/ok3568-app-test'
# Only after the VM, workstation and board checksums match:
ssh "$BOARD" 'chmod 755 /tmp/ok3568-app-test; /tmp/ok3568-app-test'
ssh "$BOARD" 'rm -- /tmp/ok3568-app-test'
```

| Board alias | Reserved address | Expected eth0 MAC | USB/debug host |
| --- | --- | --- | --- |
| `ok3568-device-1` | `192.168.101.251` | `3a:af:62:02:4d:c0` | home-pc |
| `ok3568-device-2` | `192.168.101.253` | `86:8f:a0:e6:7d:19` | jw-srv-dev |

Expected output is `OK3568 SDK application smoke` and exit status zero.
This complete cycle passed on both named board aliases using fresh build
`20261208T063337-app-smoke`. Records: `results/app-cycle/latest.json` and
the matching timestamped directory. Application-only cycles need no full
firmware build/flash, raw dump or VM clone. The workstation example retains
only one small current executable; temporary board executables can be removed
after the test. Source-level debugging on device1 is verified below;
device2 has not had a debugger-specific acceptance run.

## Source-level application debugging

Verified on `ok3568-device-1`: build with the VM application SDK, fetch the
unstripped executable and source to the workstation, and run workstation
`gdb-multiarch` against the supplied ARM64 `gdbserver` over SSH stdio.
No separate debugger TCP port is needed. See the
[GDB remote debugging manual](https://sourceware.org/gdb/current/onlinedocs/gdb.html/Server.html).

The example source is `examples/debug-counter/main.cpp`. The accepted build
used SDK GCC12.4.0 with `-g -Og -fno-omit-frame-pointer -Wall -Wextra`.
The existing target server came from the BSP toolchain:

```text
/home/forlinx/work/sdk/prebuilts/gcc/linux-x86/aarch64/gcc-arm-10.3-2021.07-x86_64-aarch64-none-linux-gnu/aarch64-none-linux-gnu/libc/usr/bin/gdbserver
```

The workstation already has GDB15.1 (`gdb-multiarch`); no packages were
installed for this test. The supplied host cross-GDB in the VM cannot start
because `libncursesw.so.5` is absent; the verified path uses workstation GDB.
Do not copy host libraries into the board or modify the vendor baseline to
work around this. Target gdbserver10.2.90 ran successfully on the board.

To repeat the accepted example, run on the workstation in the original
project directory (the stored GDB file contains absolute source/binary paths):

```bash
DEBUG_RUN=results/debug/20261208-debug-device1
ssh ok3568-device-1 'mkdir -p /tmp/ok3568-debug-device1'
scp "$DEBUG_RUN/counter-demo" "$DEBUG_RUN/gdbserver" \
  "$DEBUG_RUN/artifacts.sha256" ok3568-device-1:/tmp/ok3568-debug-device1/
ssh ok3568-device-1 \
  'cd /tmp/ok3568-debug-device1 && sha256sum -c artifacts.sha256 && chmod 755 counter-demo gdbserver'
gdb-multiarch -nx -q -x "$DEBUG_RUN/connect.gdb"
```

The command file loads the local executable, maps the VM compile directory
to the local source directory, starts remote gdbserver through SSH, and
stops at `compute_total`. At the GDB prompt:

```gdb
print input
backtrace
next
print adjusted
next
print total
continue
quit
```

Observed values: `input=5`, `adjusted=12`, `total=36`, backtrace
`compute_total -> main`, and normal program exit0. Optimization can combine
source lines: the first `next` reached the return line, and the second
returned to main. Do not assume one source statement per machine step.
For automated repetition, use the same deployment followed by
`gdb-multiarch -nx -q -batch -x "$DEBUG_RUN/validate.gdb"`; it asserts the
breakpoint, variable values and exit status and prints
`DEBUG_VALIDATION_PASSED` only after success.

For new builds, compile into a new VM result directory, fetch that build's
executable/source, verify transfer checksums, and adjust the GDB `file` and
`set substitute-path` entries to those exact files. Preserve the local
unstripped executable; deployed stripped binaries must match that build.
Do not use this userspace gdbserver workflow as a kernel-debugging method.

The older supplied gdbserver produced shared-library list warnings about a
missing `lmid` attribute. Basic application source debugging passed;
shared-library and multithreaded debugging have not been validated. GDB may
read target libraries for symbols; the example disables debuginfod downloads
and uses `set sysroot target:`. No complete SDK/sysroot copy is required.

After the program and debugger have exited, clean up the test on the board:

```bash
ssh ok3568-device-1 \
  'rm -- /tmp/ok3568-debug-device1/counter-demo /tmp/ok3568-debug-device1/gdbserver /tmp/ok3568-debug-device1/artifacts.sha256; rmdir /tmp/ok3568-debug-device1'
```

The validation already removed these board files. Redeploy before repeating.
The local evidence/binaries total about1.4MiB at
`results/debug/20261208-debug-device1/`; see `gdb-session.log`,
`acceptance.json`, `connect.gdb`, and `validate.gdb`. No firmware flash, raw
dump, VM snapshot or persistent debugger service was added.

## Deployment and debugging

Building happens in the VM; USB flashing and serial capture happen on the
physical host with the target board. Fetch `output/firmware/update.img` over
SSH/SCP, follow the output symlink, and compare its SHA-256 with the matching
build manifest. Record which image and board were used.

For this carrier, Debug is Type-C P18; Download is the separate Type-C P13
on the underside. Debug serial is **115200, 8N1, no flow control**. Use stable
`/dev/serial/by-id/` identities when available. The download port needs device
mode (S2 OFF, changed while powered off), board power and a data cable.
See the [hardware manual](https://docs.forlinx.net/rockchip/ok3568-c/OK3568-C_User_Hardware_Manual.html)
and [Linux user manual](https://docs.forlinx.net/rockchip/ok3568-c/OK3568-C_Linux6_1_118_User_Manual.html).

Only when the current task requests flashing: capture serial, confirm the
physical target and recovery options, then use `sync; reboot loader` on the
board. This software Loader transition was verified on our boards. On the
connected physical host, use its supplied tool:

```bash
HOST_SDK=/home/yong/backup/forlinx/bsp/linux-6.1.118/OK3568-linux-source
TOOL="$HOST_SDK/tools/linux/Linux_Upgrade_Tool/Linux_Upgrade_Tool/upgrade_tool"
"$TOOL" LD
# Writes board storage: run only for the requested, verified target/image.
"$TOOL" UF /absolute/path/to/update.img
```

Confirm exactly the intended Loader device and usable USB permissions first.
Keep a suitable rollback image/data backup for the task, not automatically
another permanent full raw dump. Never assume a prior `/dev/bus/usb` ACL
survives reconnection. Do not bypass access problems with privileged Docker.

After deployment, capture the boot log and inspect `uname -a`, `/proc/version`,
`/proc/cmdline`, `dmesg`, module loading, live device-tree properties and the
specific changed hardware/application behavior. A flash-tool success message
is not a boot or functional test.

| Symptom | First check |
| --- | --- |
| Executable exists but reports missing/not executable | `file`, ELF interpreter, target libraries and permissions |
| Module rejected | Board kernel/version, module vermagic/symbol compatibility, `dmesg` |
| Device-tree change has no effect | Image freshness, selected DTB and live tree |
| Driver does not probe | Binding/compatible, status, pinctrl and provider dependencies |
| Full build fails mounting rootfs | Guest sudo, loop support, mount state and first error |

## Completion and known limits

Report changed files, selected configuration, build result, image checksums,
deployment target and actual tests. Separate build success, emulation,
hardware boot and feature validation. Do not claim unperformed stages.

As of 8 December 2026, the fresh VM's default full build and SDK application
tests passed. Its full image was flashed to the local board and booted
Linux 6.1.118 / Buildroot 2024.02 with a read/write ext4 root filesystem.
Systemd reported running with no failed units; the fresh SDK application
passed checksum and execution checks on this image. Evidence is in
`results/board-local/fresh-validation/`. Persistent USB permissions passed
a Loader re-enumeration. Linux 5.10, a source-built rootfs and arbitrary new
peripheral/Qt configurations require their own validation.

The fresh VM disk remains on the server root SSD at
`/var/lib/libvirt/images/forlinx/ok3568-dev-jammy.qcow2`. The cold vendor
reference and original pre-libvirt rollback disk are in `/srv/forlinx-cold`
(pool `forlinx-cold`). Keep the reference powered off during routine work.
Check `df -h / /srv` before large builds, copies or snapshots. Coordinate
storage changes with other sessions; never copy a running guest disk.
