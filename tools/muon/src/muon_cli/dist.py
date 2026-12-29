"""Self-contained OEM / release artifact bundler (`muon dist`) and zero-source canary harness.

Stages a relocatable `0.3.0-experimental` release distribution under `build/dist/` with zero
workspace source-tree dependencies and zero SSH/rsync transport assumptions:
  - `sdk/` (`bin/`, `lib/` containing pure `libmuon_*.so*`, `include/`, `share/` CMake/C11/C++17 sysroot)
  - `sdk/lib/fallback/` (optional opt-in `--bundle-system-deps` fallback directory isolated outside
    ELF `DT_RUNPATH` so preinstalled host OS libraries in `/usr/lib` are NEVER shadowed or hijacked)
  - `python/` (`muon_sdk-0.3.0a1-py3-none-any.whl` + optional ABI3 native wheel, `x86_64` only)
  - `npm/` (`muon-{contracts,client,elements}-0.3.0-experimental.tgz`)
  - `SBOM.json` (generated from `platform/third_party/LICENSES.yml` + per-repo Git SHAs)
  - `README.md`
"""

import base64
import datetime
import hashlib
import json
import os
import platform as py_platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile

import yaml

from . import ops, remote_verify, target

DIST_VERSION = "0.3.0-experimental"
PYTHON_WHEEL_VERSION = "0.3.0a1"


def host_arch_tag():
    mach = py_platform.machine().lower()
    if mach in ("x86_64", "amd64"):
        return "x86_64"
    if mach in ("aarch64", "arm64"):
        return "aarch64"
    return mach or "unknown"


def _sha256_urlsafe_nopad(data_bytes):
    digest = hashlib.sha256(data_bytes).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def build_python_wheels(py_src_dir, out_dir, *, native_so_dir=None, arch_tag=None):
    """Build PEP 427 `.whl` artifact(s) from `instrument/sdk/python` using stdlib `zipfile`."""
    pkg_dir = os.path.join(py_src_dir, "muon_sdk")
    if not os.path.isfile(os.path.join(pkg_dir, "__init__.py")):
        raise RuntimeError(f"Python package directory missing at {pkg_dir}")

    os.makedirs(out_dir, exist_ok=True)
    built_wheels = []

    def _emit_wheel(wheel_tag, extra_files=()):
        dist_info = f"muon_sdk-{PYTHON_WHEEL_VERSION}.dist-info"
        whl_name = f"muon_sdk-{PYTHON_WHEEL_VERSION}-{wheel_tag}.whl"
        whl_path = os.path.join(out_dir, whl_name)

        metadata = (
            "Metadata-Version: 2.1\n"
            "Name: muon-sdk\n"
            f"Version: {PYTHON_WHEEL_VERSION}\n"
            "Summary: Muon Platform experimental dual-mode Python SDK (HTTP/WS GatewayClient + optional nanobind runtime)\n"
            "Requires-Python: >=3.10\n"
        ).encode("utf-8")
        wheel_meta = (
            "Wheel-Version: 1.0\n"
            "Generator: muon-dist (0.3.0-experimental)\n"
            f"Root-Is-Purelib: {'false' if extra_files else 'true'}\n"
            f"Tag: {wheel_tag}\n"
        ).encode("utf-8")

        entries = []
        for fn in sorted(os.listdir(pkg_dir)):
            fp = os.path.join(pkg_dir, fn)
            if not os.path.isfile(fp) or fn.endswith(".pyc"):
                continue
            entries.append((f"muon_sdk/{fn}", open(fp, "rb").read()))

        for arcname, raw_bytes in extra_files:
            entries.append((arcname, raw_bytes))

        entries.append((f"{dist_info}/METADATA", metadata))
        entries.append((f"{dist_info}/WHEEL", wheel_meta))

        record_lines = []
        for arcname, data in entries:
            h = _sha256_urlsafe_nopad(data)
            record_lines.append(f"{arcname},sha256={h},{len(data)}")
        record_lines.append(f"{dist_info}/RECORD,,")
        entries.append((f"{dist_info}/RECORD", ("\n".join(record_lines) + "\n").encode("utf-8")))

        with zipfile.ZipFile(whl_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for arcname, data in entries:
                zf.writestr(arcname, data)
        return whl_path

    # ADR-032 §4: Python SDK (`muon_sdk`) is supported exclusively on x86_64 hosts;
    # embedded ARM SoM/SBC targets have zero Python runtime or wheel commitment.
    eff_arch = arch_tag or host_arch_tag()
    if eff_arch != "x86_64":
        raise ValueError(
            f"Python muon_sdk wheels are supported on x86_64 hosts only (got arch='{eff_arch}', ADR-032 §4)"
        )

    # 1. Always emit the zero-C++-dependency pure-Python wheel (installable on any x86_64 host).
    built_wheels.append(_emit_wheel("py3-none-any"))

    # 2. When native `_muon_sdk*.so` is staged on x86_64, also emit the ABI3 wheel.
    if native_so_dir and os.path.isdir(native_so_dir):
        so_files = [
            fn for fn in sorted(os.listdir(native_so_dir))
            if fn.startswith("_muon_sdk") and ".so" in fn
        ]
        if so_files:
            extras = [
                (f"muon_sdk/{fn}", open(os.path.join(native_so_dir, fn), "rb").read())
                for fn in so_files
            ]
            built_wheels.append(_emit_wheel(f"cp312-abi3-linux_{eff_arch}", extra_files=extras))

    return built_wheels


def generate_sbom_dict(ws, *, arch_tag=None):
    """Build machine-readable SBOM combining `platform/third_party/LICENSES.yml` and Git SHAs."""
    lic_path = os.path.join(ws.platform_dir, "third_party", "LICENSES.yml")
    lic_doc = {}
    if os.path.isfile(lic_path):
        with open(lic_path, encoding="utf-8") as fh:
            lic_doc = yaml.safe_load(fh) or {}

    repos_meta = {}
    for r in ws.repos:
        if r.is_dev and r.cloned:
            repos_meta[r.path] = {
                "git_sha": ops.git(r.abspath, "rev-parse", "HEAD") or "unknown",
                "branch": ops.git(r.abspath, "branch", "--show-current") or "detached",
                "dirty": bool(ops.git(r.abspath, "status", "--porcelain")),
            }

    return {
        "schema": "muon.sbom.v1",
        "version": DIST_VERSION,
        "experimental": True,
        "arch": arch_tag or host_arch_tag(),
        "generated_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "repositories": repos_meta,
        "vendored_third_party": lic_doc.get("vendored", {}),
        "system_runtime_dependencies": lic_doc.get("system_runtime", {}),
    }


FALLBACK_SYSTEM_RUNTIME_LIB_PREFIXES = (
    "libzmq.so",
    "libmodbus.so",
    "libusb-1.0.so",
    "libprotobuf.so",
    "libtbb.so",
    "libsqlite3.so",
    "libzstd.so",
    "libpgm-",
    "libpgm.so",
    "libnorm.so",
    "libsodium.so",
    "libbsd.so",
    "libmd.so",
)

APT_RUNTIME_PACKAGES_UBUNTU_2404 = (
    "libzmq5",
    "libmodbus5",
    "libusb-1.0-0",
    "libprotobuf32t64",
    "libtbb12",
    "libsqlite3-0",
    "libzstd1",
)


def stage_fallback_system_runtime_libs(sdk_dir, *, log=print):
    """Optionally stage `system_runtime` shared libraries into `<sdk_dir>/lib/fallback/` ONLY.

    CRITICAL ABI INVARIANT:
      - `<sdk_dir>/lib/` stays 100% pure `libmuon_*.so*` so machines with preinstalled OS
        packages (`apt`) ALWAYS resolve native `/usr/lib` libraries via `/etc/ld.so.cache` with
        zero version hijacking or host-process symbol collisions.
      - `<sdk_dir>/lib/fallback/` is NOT on ELF `DT_RUNPATH` (`$ORIGIN/../lib`). On air-gapped
        unprovisioned bench hosts, `benchctl` probes each SONAME on the host OS first and symlinks
        ONLY genuinely missing SONAMEs into `run/missing_syslibs/`.
    """
    if not shutil.which("ldd"):
        return []
    fb_dir = os.path.join(sdk_dir, "lib", "fallback")
    os.makedirs(fb_dir, exist_ok=True)

    elf_targets = []
    for sub in ("bin", "lib", "lib64"):
        sdir = os.path.join(sdk_dir, sub)
        if not os.path.isdir(sdir):
            continue
        for fn in sorted(os.listdir(sdir)):
            fp = os.path.join(sdir, fn)
            if os.path.isfile(fp) and not os.path.islink(fp):
                elf_targets.append(fp)

    bundled = []
    seen_sonames = set(os.listdir(fb_dir))
    for target_fp in elf_targets:
        res = subprocess.run(["ldd", target_fp], capture_output=True, text=True)
        if res.returncode != 0:
            continue
        for raw_line in res.stdout.splitlines():
            line = raw_line.strip()
            if "=>" not in line:
                continue
            lhs, rhs = line.split("=>", 1)
            soname = lhs.strip()
            if not any(soname.startswith(pfx) for pfx in FALLBACK_SYSTEM_RUNTIME_LIB_PREFIXES):
                continue
            if soname in seen_sonames:
                continue
            resolved = rhs.strip().split(" (", 1)[0].strip()
            if not resolved or resolved == "not found" or not os.path.isfile(resolved):
                continue
            real_src = os.path.realpath(resolved)
            real_name = os.path.basename(real_src)
            dst_real = os.path.join(fb_dir, real_name)
            if not os.path.exists(dst_real):
                shutil.copy2(real_src, dst_real)
            dst_soname = os.path.join(fb_dir, soname)
            if real_name != soname and not os.path.exists(dst_soname):
                os.symlink(real_name, dst_soname)
            seen_sonames.add(soname)
            bundled.append(soname)
    if bundled:
        log(f"=== [dist] staged isolated fallback runtime libs into {fb_dir}: {', '.join(sorted(bundled))}")
    return sorted(bundled)


def stage_native_sdk_prefix(ws, sdk_dir, *, repos=None, preset="dev", bundle_system_deps=False, log=print):
    """Install selected native/web repos in topological order into `sdk_dir` (`<sdk_dir>/lib` stays pure Muon `.so`s)."""
    wanted = list(repos or remote_verify.NATIVE_REPO_ORDER)
    needed = set()
    for rname in wanted:
        for dep in ops._upstream_deps_closure(rname):
            needed.add(dep)
        needed.add(rname)
    ordered = [r for r in remote_verify.NATIVE_REPO_ORDER if r in needed]

    os.makedirs(sdk_dir, exist_ok=True)
    bj, _ = remote_verify.compute_safe_local_jobs(preset)
    env = ops._build_verify_env(ws)
    prev_pfx = env.get("CMAKE_PREFIX_PATH", "")
    env["CMAKE_PREFIX_PATH"] = f"{sdk_dir}:{prev_pfx}" if prev_pfx else sdk_dir

    nice_prefix = []
    if shutil.which("nice"):
        nice_prefix = ["nice", "-n", "10"]
        if shutil.which("ionice"):
            nice_prefix.extend(["ionice", "-c", "3"])

    for rname in ordered:
        repo = ws.get(rname)
        if repo is None or not repo.cloned:
            raise RuntimeError(f"required repository '{rname}' is not cloned")
        if not os.path.isfile(os.path.join(repo.abspath, "CMakeLists.txt")):
            continue
        if not ops._stage_repo_to_prefix(repo, preset, sdk_dir, env, bj, nice_prefix, log=log):
            raise RuntimeError(f"failed staging repository '{rname}' (preset={preset}) -> {sdk_dir}")
    if bundle_system_deps:
        stage_fallback_system_runtime_libs(sdk_dir, log=log)
    return ordered


def stage_cross_sdk_prefix(ws, target_name, sdk_dir, *, repos=None, run_build=True, log=print):
    """Cross-build (if `run_build=True`) and pull `<extra_sysroot>/usr/` from target build host into `sdk_dir`."""
    prof = target.resolve_target(ws, target_name)
    if run_build:
        target.target_build(ws, target_name=prof["name"], repos=repos or (), include_deps=True, log=log)
    bh = prof["build_host"]
    build_host = bh["bench_host"]
    remote_usr = f"{bh['remote_root'].rstrip('/')}/{bh.get('extra_sysroot_subdir') or 'sysroot'}/usr/"
    os.makedirs(sdk_dir, exist_ok=True)
    log(f"=== [dist] syncing cross-compiled {prof['arch']} sysroot from {build_host}:{remote_usr} -> {sdk_dir}")
    subprocess.run(["rsync", "-a", f"{build_host}:{remote_usr}", f"{sdk_dir}/"], check=True)
    # ADR-032 §4: prune any stale Python artifacts from incremental remote embedded sysroots.
    if prof.get("arch") != "x86_64":
        for rel_py in ("lib/python", "lib64/python"):
            stale_py = os.path.join(sdk_dir, rel_py)
            if os.path.exists(stale_py):
                shutil.rmtree(stale_py)
    return prof["arch"]


def build_dist(
    ws,
    *,
    output_dir=None,
    preset="dev",
    target_name=None,
    skip_web=False,
    skip_python=False,
    bundle_system_deps=False,
    create_tarball=True,
    verify_canary=False,
    log=print,
):
    """Assemble the complete local `0.3.0-experimental` OEM release distribution archive."""
    if target_name:
        prof = target.resolve_target(ws, target_name)
        arch = str(prof.get("arch") or "aarch64")
    else:
        arch = host_arch_tag()
    dist_root = os.path.abspath(output_dir or os.path.join(ws.topdir, "build", "dist"))
    bundle_name = f"muon-oem-{DIST_VERSION}-{arch}"
    bundle_dir = os.path.join(dist_root, bundle_name)
    if os.path.isdir(bundle_dir):
        shutil.rmtree(bundle_dir)
    os.makedirs(bundle_dir, exist_ok=True)

    sdk_dir = os.path.join(bundle_dir, "sdk")
    if target_name:
        stage_cross_sdk_prefix(ws, target_name, sdk_dir, log=log)
    else:
        log(f"=== [dist] staging native SDK & runtime into {sdk_dir} (preset={preset})")
        stage_native_sdk_prefix(
            ws, sdk_dir, preset=preset, bundle_system_deps=bundle_system_deps, log=log
        )

    # Copy reference examples into bundle_dir/examples/ (Python example only on x86_64 per ADR-032 §4)
    enable_python = (not skip_python) and (not target_name) and (arch == "x86_64")
    examples_dir = os.path.join(bundle_dir, "examples")
    os.makedirs(examples_dir, exist_ok=True)
    inst_repo = ws.get("instrument")
    py_example_src = (
        os.path.join(inst_repo.abspath, "sdk", "examples", "bench_daq_and_qc_check.py")
        if enable_python and inst_repo and inst_repo.cloned else ""
    )
    if py_example_src and os.path.isfile(py_example_src):
        shutil.copy2(py_example_src, os.path.join(examples_dir, "bench_daq_and_qc_check.py"))

    ui_repo = ws.get("ui")
    ui_example_src = (
        os.path.join(ui_repo.abspath, "examples", "oem-web-bench")
        if ui_repo and ui_repo.cloned else ""
    )
    if ui_example_src and os.path.isdir(ui_example_src):
        shutil.copytree(ui_example_src, os.path.join(examples_dir, "oem-web-bench"))

    wheels = []
    if enable_python and inst_repo and inst_repo.cloned:
        py_src = os.path.join(inst_repo.abspath, "sdk", "python")
        native_so = os.path.join(sdk_dir, "lib", "python", "muon_sdk")
        if not os.path.isdir(native_so):
            native_so = os.path.join(sdk_dir, "lib64", "python", "muon_sdk")
        py_out = os.path.join(bundle_dir, "python")
        log(f"=== [dist] packaging x86_64 Python wheel(s) -> {py_out}")
        wheels = build_python_wheels(py_src, py_out, native_so_dir=native_so, arch_tag=arch)

    npm_tarballs = []
    if not skip_web and ui_repo and ui_repo.cloned:
        pack_script = os.path.join(ui_repo.abspath, "web", "scripts", "pack-oem-packages.mjs")
        if not os.path.isfile(pack_script):
            raise RuntimeError(f"missing web OEM packager script: {pack_script}")
        npm_out = os.path.join(bundle_dir, "npm")
        os.makedirs(npm_out, exist_ok=True)
        log(f"=== [dist] packing 3 top-level Web OEM tarballs -> {npm_out}")
        cmd = ["node", pack_script, "--out-dir", npm_out]
        if verify_canary:
            cmd.append("--verify")
        if subprocess.run(cmd, cwd=os.path.join(ui_repo.abspath, "web")).returncode != 0:
            raise RuntimeError("packing or verifying Web OEM tarballs failed")
        npm_tarballs = sorted(
            os.path.join(npm_out, fn) for fn in os.listdir(npm_out) if fn.endswith(".tgz")
        )

    sbom_path = os.path.join(bundle_dir, "SBOM.json")
    with open(sbom_path, "w", encoding="utf-8") as fh:
        json.dump(generate_sbom_dict(ws, arch_tag=arch), fh, indent=2)
        fh.write("\n")

    readme_path = os.path.join(bundle_dir, "README.md")
    with open(readme_path, "w", encoding="utf-8") as fh:
        fh.write(
            f"# Muon Platform OEM & Bench Distribution (`{DIST_VERSION}`, `{arch}`)\n\n"
            "> **Experimental Notice**: Internal / partner integration dry-run bundle (`0.3.0-experimental`).\n"
            "> APIs and schemas remain subject to evolution prior to `1.0` freeze.\n\n"
            "## Contents\n"
            "- `sdk/`: Relocatable C11 / C++17 SDK & daemon binaries (`CMAKE_PREFIX_PATH=<bundle>/sdk`)\n"
            "- `python/`: Dual-mode `muon_sdk` wheel (`py3-none-any` zero-C++-dep HTTP/WS `GatewayClient` + optional native ABI3 wheel)\n"
            "- `npm/`: Top-level compiled ESM + `.d.ts` packages (`@muon/contracts`, `@muon/client`, `@muon/elements`)\n"
            "- `examples/`: Reference Python QC/DAQ script and standalone `oem-web-bench`\n"
            "- `SBOM.json`: Repository Git SHAs and third-party SPDX license inventory\n"
        )

    tar_path = None
    if create_tarball:
        tar_path = os.path.join(dist_root, f"{bundle_name}.tar.gz")
        log(f"=== [dist] archiving {tar_path}")
        with tarfile.open(tar_path, "w:gz") as tf:
            tf.add(bundle_dir, arcname=bundle_name)

    if verify_canary and not target_name:
        verify_zero_source_canary(ws, bundle_dir, log=log)

    return {
        "bundle_dir": bundle_dir,
        "sdk_dir": sdk_dir,
        "wheels": wheels,
        "npm_tarballs": npm_tarballs,
        "sbom_path": sbom_path,
        "tarball": tar_path,
    }


def verify_zero_source_canary(ws, bundle_dir, *, log=print):
    """Execute an isolated `/tmp` out-of-tree canary with ZERO access to `ws.topdir` paths."""
    log("=== [canary] running out-of-tree zero-workspace-source canary in /tmp")
    with tempfile.TemporaryDirectory(prefix="muon-oem-canary-") as tmp:
        canary_dist = os.path.join(tmp, "dist")
        shutil.copytree(bundle_dir, canary_dist, symlinks=True)
        sdk_dir = os.path.join(canary_dist, "sdk")

        # Scrubbed environment with zero references to `ws.topdir`.
        clean_env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": tmp,
            "TMPDIR": tmp,
            "LANG": os.environ.get("LANG", "C.UTF-8"),
        }
        lib_dirs = [
            os.path.join(sdk_dir, "lib"),
            os.path.join(sdk_dir, "lib64"),
        ]
        clean_env["LD_LIBRARY_PATH"] = ":".join(d for d in lib_dirs if os.path.isdir(d))

        # 1. External C11 & C++17 CMake consumer strictly against `<canary_dist>/sdk`
        c_src = os.path.join(tmp, "cpp_consumer")
        c_bld = os.path.join(tmp, "cpp_build")
        os.makedirs(c_src, exist_ok=True)
        with open(os.path.join(c_src, "CMakeLists.txt"), "w", encoding="utf-8") as fh:
            fh.write(
                "cmake_minimum_required(VERSION 3.20)\n"
                "project(oem_zero_source_canary LANGUAGES C CXX)\n"
                "set(CMAKE_C_STANDARD 11)\n"
                "set(CMAKE_CXX_STANDARD 17)\n"
                "find_package(MuonCore CONFIG REQUIRED COMPONENTS Edm Pipeline Io Observables Core)\n"
                "find_package(MuonInstrument CONFIG REQUIRED COMPONENTS InstrumentSdk)\n"
                "add_executable(c11_canary c11_canary.c)\n"
                "target_link_libraries(c11_canary PRIVATE Muon::InstrumentSdk)\n"
                "add_executable(cpp17_canary cpp17_canary.cc)\n"
                "target_link_libraries(cpp17_canary PRIVATE Muon::Core Muon::InstrumentSdk)\n"
            )
        with open(os.path.join(c_src, "c11_canary.c"), "w", encoding="utf-8") as fh:
            fh.write(
                '#include "muon/sdk/instrument_sdk.h"\n'
                "#include <stdio.h>\n"
                "#include <string.h>\n"
                "int main(void) {\n"
                "  muon_sdk_config_t cfg;\n"
                "  muon_sdk_config_init(&cfg);\n"
                '  cfg.station_id = "oem-c11-canary";\n'
                "  cfg.enable_hv_controller = 0;\n"
                '  cfg.deployment_profile = "daq_only";\n'
                "  muon_sdk_runtime_t* rt = muon_sdk_create(&cfg);\n"
                "  if (!rt) return 1;\n"
                "  if (muon_sdk_start(rt) != 0) { muon_sdk_destroy(rt); return 2; }\n"
                "  char* st = muon_sdk_get_status_json(rt);\n"
                '  int ok = (st != NULL && strstr(st, "oem-c11-canary") != NULL);\n'
                "  muon_sdk_free_string(st);\n"
                "  muon_sdk_stop(rt);\n"
                "  muon_sdk_destroy(rt);\n"
                "  return ok ? 0 : 3;\n"
                "}\n"
            )
        with open(os.path.join(c_src, "cpp17_canary.cc"), "w", encoding="utf-8") as fh:
            fh.write(
                '#include "muon/io/dataset_export.hh"\n'
                '#include "muon/observables/observables.hh"\n'
                '#include "muon/pipeline/pipeline_compiler.hh"\n'
                "#include <filesystem>\n"
                "#include <iostream>\n"
                "int main(int argc, char** argv) {\n"
                "  if (argc < 2) return 1;\n"
                "  muon::observables::RegisterBuiltinObservables();\n"
                "  const auto fmts = muon::io::CompiledExportFormats();\n"
                "  if (fmts.empty()) return 2;\n"
                "  muon::pipeline::PipelineConfig pcfg;\n"
                "  std::string err;\n"
                "  if (!muon::pipeline::LoadPipelineConfigFromToml(argv[1], pcfg, err)) {\n"
                "    std::cerr << err << '\\n';\n"
                "    return 3;\n"
                "  }\n"
                "  return pcfg.stages.empty() ? 4 : 0;\n"
                "}\n"
            )

        for joined in (
            open(os.path.join(c_src, "CMakeLists.txt"), encoding="utf-8").read(),
            open(os.path.join(c_src, "c11_canary.c"), encoding="utf-8").read(),
            open(os.path.join(c_src, "cpp17_canary.cc"), encoding="utf-8").read(),
        ):
            if ws.topdir in joined:
                raise RuntimeError("workspace topdir leaked into canary consumer sources")

        subprocess.run(
            ["cmake", "-S", c_src, "-B", c_bld, f"-DCMAKE_PREFIX_PATH={sdk_dir}"],
            env=clean_env, check=True,
        )
        subprocess.run(["cmake", "--build", c_bld, "-j", "2"], env=clean_env, check=True)
        subprocess.run([os.path.join(c_bld, "c11_canary")], env=clean_env, check=True)
        installed_topo = os.path.join(sdk_dir, "share", "muon_core", "topologies", "T1_standard_muon.toml")
        if not os.path.isfile(installed_topo):
            raise RuntimeError(f"relocated SDK missing installed topology: {installed_topo}")
        subprocess.run([os.path.join(c_bld, "cpp17_canary"), installed_topo], env=clean_env, check=True)
        log("  [ok] C11 + C++17 out-of-tree SDK canary passed (zero workspace paths)")

        # 2. Pure-Python `py3-none-any` wheel + live `daq` slice Gateway E2E canary
        py_dir = os.path.join(canary_dist, "python")
        pure_whls = [
            os.path.join(py_dir, fn) for fn in (os.listdir(py_dir) if os.path.isdir(py_dir) else [])
            if fn.endswith("py3-none-any.whl")
        ]
        if pure_whls:
            site_dir = os.path.join(tmp, "py_site")
            os.makedirs(site_dir, exist_ok=True)
            with zipfile.ZipFile(pure_whls[0], "r") as zf:
                zf.extractall(site_dir)

            ipc_dir = os.path.join(tmp, "run")
            os.makedirs(ipc_dir, exist_ok=True)
            daq_control = f"ipc://{ipc_dir}/muon-daq.control.ipc"
            daq_state = f"ipc://{ipc_dir}/muon-daq.state.ipc"
            daq_data = f"ipc://{ipc_dir}/muon-daq.data.ipc"

            daqd_bin = os.path.join(sdk_dir, "bin", "muon-daqd")
            gwd_bin = os.path.join(sdk_dir, "bin", "muon-gatewayd")
            desc_path = os.path.join(sdk_dir, "share", "muon_contracts", "contracts.pb.bin")
            if not os.path.isfile(desc_path):
                for root_d, _, files_d in os.walk(os.path.join(sdk_dir, "share")):
                    if "contracts.pb.bin" in files_d:
                        desc_path = os.path.join(root_d, "contracts.pb.bin")
                        break

            if os.path.isfile(daqd_bin) and os.path.isfile(gwd_bin) and os.path.isfile(desc_path):
                # Pick ephemeral port
                import socket
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                    s.bind(("127.0.0.1", 0))
                    gw_port = s.getsockname()[1]

                mock_fixture = os.path.join(
                    sdk_dir, "share", "muon_daq", "fixtures", "f2_cosmic_t0.dat"
                )
                daqd_cmd = [
                    daqd_bin,
                    "--mode", "mock",
                    "--no-require-lease",
                    "--no-recording",
                    "--control-endpoint", daq_control,
                    "--state-endpoint", daq_state,
                    "--data-endpoint", daq_data,
                    "--quiet",
                ]
                if os.path.isfile(mock_fixture):
                    daqd_cmd.extend([
                        "--mock-fixture", mock_fixture,
                        "--mock-loop",
                        "--mock-rate-hz", "100",
                    ])
                daq_proc = subprocess.Popen(
                    daqd_cmd,
                    env=clean_env,
                )
                gw_proc = subprocess.Popen(
                    [
                        gwd_bin,
                        "--host", "127.0.0.1",
                        "--port", str(gw_port),
                        "--descriptor-file", desc_path,
                        "--control", f"daq={daq_control}",
                        "--state", daq_state,
                        "--topic-prefix", "state/daq/",
                        "--bench-direct-domain-rpc",
                        "--slice-profile", "daq",
                        "--quiet",
                    ],
                    env=clean_env,
                )
                try:
                    gw_url = f"http://127.0.0.1:{gw_port}"
                    deadline = time.time() + 10.0
                    ready = False
                    while time.time() < deadline:
                        try:
                            with urllib.request.urlopen(f"{gw_url}/api/v1/health", timeout=1.0) as resp:
                                if resp.status == 200:
                                    ready = True
                                    break
                        except Exception:
                            time.sleep(0.15)
                    if not ready:
                        raise RuntimeError("canary muon-gatewayd failed to become healthy within 10s")

                    py_test_code = (
                        "import sys\n"
                        f"sys.path.insert(0, {site_dir!r})\n"
                        "import muon_sdk\n"
                        "assert muon_sdk.has_native_runtime() is False\n"
                        f"cli = muon_sdk.GatewayClient({gw_url!r})\n"
                        "caps = cli.capabilities()\n"
                        "assert caps.get('bench_direct_domain_rpc') is True, caps\n"
                        "assert caps.get('slice_profile') == 'daq', caps\n"
                        "st0 = cli.daq.status()\n"
                        "assert 'state' in st0, st0\n"
                        "cli.daq.prepare()\n"
                        "cli.daq.configure(mock_rate_hz=40.0)\n"
                        "cli.daq.start_run(run_id='canary_run', record_mcap=False)\n"
                        "samples = list(cli.iter_ws_tap('daq_raw_diag', max_hz=20.0, count=1, timeout_s=5.0))\n"
                        "assert len(samples) == 1 and samples[0].get('stage_id') == 'daq_raw_diag', samples\n"
                        "cli.daq.stop_run()\n"
                    )
                    py_env = dict(clean_env)
                    py_env["PYTHONNOUSERSITE"] = "1"
                    py_env.pop("LD_LIBRARY_PATH", None)
                    subprocess.run([sys.executable, "-S", "-c", "import site; " + py_test_code], env=py_env, check=True)
                    log("  [ok] Pure-Python wheel + live DAQ slice Gateway RPC & WS raw_diag canary passed")
                finally:
                    for p in (gw_proc, daq_proc):
                        p.terminate()
                    for p in (gw_proc, daq_proc):
                        try:
                            p.wait(timeout=5.0)
                        except subprocess.TimeoutExpired:
                            p.kill()
    return True
