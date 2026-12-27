# Remote `x86_64` Build & Sanitizer Verification (`jw-x86-verify`)

Status: current (operational guide for remote `x86_64` `dev`/`release`/`asan`/`tsan` offloading via `muon verify --remote`).

Heavy C++ ASan/UBSan and TSan verification gates are offloaded from developer laptops to a dedicated Ubuntu 24.04 KVM virtual machine (`muon-verify-noble`, SSH alias `jw-x86-verify`) hosted on `jw-srv-dev`, following the same KVM-isolation pattern as `jw-ok3568-dev` (`ok3568_cross_compile.md`).

## 1. Host & Storage Architecture

- **Guest VM:** `muon-verify-noble` (`10` vCPU `host-passthrough`, `24 GiB` hard-capped RAM with `virtio` memballoon, `80 GiB` virtual SSD disk, autostart enabled, static DHCP `192.168.122.30` on libvirt `default` network `virbr0`).
- **Dedicated vendor-neutral libvirt pools** (strictly separate from `forlinx-*` pools/VMs and `/data`):
  - Active SSD pool `muon-images` (`sda`, `ROTA=0`): `/var/lib/libvirt/images/muon-verify`
  - Cold HDD baseline pool `muon-cold` (`sdb`, `ROTA=1`): `/srv/muon-cold` (holds `muon-verify-noble-baseline.qcow2`)
- **Why KVM (`virsh`) instead of Docker:** Hardware-level isolation from `jw-srv-dev`'s production `influxdb`/`grafana`/`mongod` services and `/data` archive; native guest `systemd` (`run-job.sh`) and `/dev/shm` for `SlabStore` tests; guest sysctl `/etc/sysctl.d/99-muon-sanitizers.conf` (`vm.mmap_rnd_bits=28`, `kernel.yama.ptrace_scope=0`) enables native TSan (no `setarch -R`) and LSan `ptrace` without privileged Docker flags.
- **Static inventory vs. dynamic leases:** Static connection metadata lives in `.muon/bench/bench.yml` under `jw_x86_verify` (never write `status:`/`lease:` keys there). Runtime serialization uses transient lease `jw-x86-verify:muon-verify` in `.muon/bench/leases.yml` paired with guest `run-job.sh` (`--lock muon-verify --wait-lock`).
- **Disk safety threshold:** Verify `df -BG / /srv` on `jw-srv-dev` before snapshots or disk expansion (`/` free space must remain `> 100 GiB`).

## 2. Standard Commands

```sh
muon verify --remote --preset asan <repos...>         # ASan/UBSan + LSan (tracked 3rd-party suppressions on)
muon verify --remote --preset tsan <repos...>         # TSan (native, no setarch -R)
muon verify --remote --preset dev --with-deps <repo>  # include upstream repo dependencies
muon verify --remote --preset asan --no-suppressions <repos...>  # raw unsuppressed audit
muon verify --remote --preset asan --dry-run <repos...>          # validate host/leases/DAG without SSH
```

- **Scoped verification:** Pass only changed repositories (and downstream consumers when contracts/public APIs changed). `muon verify --remote` automatically syncs `platform` and upstream sibling repos, incrementally installs upstream packages into the shared remote stage prefix `$REMOTE_ROOT/stage/$PRESET` (`ADR-031`, zero configure-time `_deps/` nested builds), and preserves remote persistent `build/<preset>/` directories and shared `ccache` (`25 GiB`, `/home/muon/.config/ccache/ccache.conf`).
- **Auto-wake:** If `muon-verify-noble` is `shut off`, `muon verify --remote` starts it automatically via `jw-srv-dev`.
- **Missing repo presets:** Repos without `asan`/`tsan`/`release` entries in `CMakePresets.json` (e.g., `contracts`, `ui`) are configured automatically with matching Ninja sanitizer/release flags.

## 3. Third-Party Sanitizer Suppressions

Tracked suppression files live under [`../cmake/sanitizers/`](../cmake/sanitizers/) and are strictly limited to verified upstream non-Muon library diagnostics (never `muon::` or Muon product paths):

- `ubsan.supp`: Ubuntu system `libtbb12` (`2021.11.0`) `oneapi/tbb/detail/_flow_graph_impl.h` internal downcast.
- `lsan.supp`: GCC `libubsan` demangler internal buffers (`__ubsan::`, `__cxa_demangle`).
- `tsan.supp`: uninstrumented system `libzmq.so` background I/O handoff, uninstrumented system `libtbb.so` (`libtbb.so`, `oneapi/tbb/`, `tbb::`, `rml::`), quarantined `third_party/libhv/` (`ADR-019`), and vendored `quill/backend/BackendWorker.h`.

Use `--no-suppressions` for periodic raw audits to confirm no new non-Muon leaks or regressions were masked.

## 4. Guest Environment Notes & Recovery

- **Tool versions:** Ubuntu `24.04` LTS, GCC `13.3.0`, CMake `3.28.3`, Ninja `1.11.1`, `mold 2.30.0`, `ccache 4.9.1`, `protoc 3.21.12`, `buf 1.75.0` (`buf`, `protoc-gen-buf-lint`, `protoc-gen-buf-breaking`), `commsdsl2comms 6.3.2`, Python `jsonschema 4.26.0` (user-installed to match workstation `referencing` resolution).
- **Local fallback throttling:** When running `muon verify` locally on developer laptops, `ops.py` caps parallelism from `/proc/meminfo` `MemAvailable`, replaces unbounded `-j` with the safe cap, and runs under `nice -n 10 ionice -c 3` to prevent swap thrashing.
- **Cold baseline restore:** To reset a polluted guest, shut down `muon-verify-noble` on `jw-srv-dev`, copy `/srv/muon-cold/muon-verify-noble-baseline.qcow2` (`1.1G`, includes `buf 1.75.0`, `jsonschema 4.26.0`, `protoc 3.21.12`, and `commsdsl2comms 6.3.2`) back to `/var/lib/libvirt/images/muon-verify/muon-verify-noble.qcow2` via `qemu-img convert`, and restart the VM.
