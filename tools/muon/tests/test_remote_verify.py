"""Unit tests for `muon verify --remote`, sanitizer suppression env, and local throttling."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from muon_cli import cli, ops, remote_verify, worktrees
from muon_cli.workspace import Workspace, WorkspaceError


def _make_fake_ws(tmp_dir: str) -> Workspace:
    bench_dir = Path(tmp_dir) / ".muon" / "bench"
    bench_dir.mkdir(parents=True)
    bench_yml = {
        "schema_version": 1,
        "hosts": {
            "jw_x86_verify": {
                "ssh_alias": "jw-x86-verify",
                "jump_host": "jw-srv-dev",
                "vm_domain": "muon-verify-noble",
                "guest_ip": "192.168.122.30",
                "remote_root": "/home/muon/work/muon-x86_64",
                "job_runner": "/home/muon/dev-env/run-job.sh",
            }
        },
    }
    (bench_dir / "bench.yml").write_text(yaml.safe_dump(bench_yml), encoding="utf-8")
    for r in ("platform", "contracts", "core"):
        (Path(tmp_dir) / r).mkdir(parents=True, exist_ok=True)
    (Path(tmp_dir) / "platform" / "repos").mkdir(parents=True, exist_ok=True)
    (Path(tmp_dir) / "platform" / "repos" / "workspace.repos").write_text(
        yaml.safe_dump(
            {
                "repositories": {
                    "platform": {"type": "git", "url": "x", "version": "main"},
                    "contracts": {"type": "git", "url": "x", "version": "main"},
                    "core": {"type": "git", "url": "x", "version": "main"},
                }
            }
        ),
        encoding="utf-8",
    )
    return Workspace(start=tmp_dir, topdir=tmp_dir)


class RemoteVerifyTests(unittest.TestCase):
    def test_cli_parses_remote_flags(self):
        parser = cli.build_parser()
        args = parser.parse_args(
            ["verify", "--remote", "--preset", "tsan", "--with-deps", "--no-suppressions", "--dry-run", "-j", "6", "core"]
        )
        self.assertEqual(args.remote, remote_verify.DEFAULT_REMOTE_HOST)
        self.assertEqual(args.preset, "tsan")
        self.assertTrue(args.with_deps)
        self.assertTrue(args.no_suppressions)
        self.assertTrue(args.dry_run)
        self.assertEqual(args.jobs, 6)
        self.assertEqual(args.repos, ["core"])

    def test_cli_parses_agents_sync_lanes_flag(self):
        parser = cli.build_parser()
        args = parser.parse_args(["agents", "sync", "--check", "--lanes"])
        self.assertTrue(args.check)
        self.assertTrue(args.lanes)

    def test_cli_parses_build_flags(self):
        parser = cli.build_parser()
        args = parser.parse_args(["build", "--preset", "release", "--test", "--clean", "-j", "4", "muon_backbone"])
        self.assertEqual(args.cmd, "build")
        self.assertEqual(args.preset, "release")
        self.assertTrue(args.test)
        self.assertTrue(args.clean)
        self.assertEqual(args.jobs, 4)
        self.assertEqual(args.targets, ["muon_backbone"])

        ws_args = parser.parse_args(["build", "--preset", "workstation-full", "--test"])
        self.assertEqual(ws_args.preset, "workstation-full")
        self.assertTrue(ws_args.test)

    def test_cli_parses_remote_with_explicit_host(self):
        parser = cli.build_parser()
        args = parser.parse_args(["verify", "--remote", "custom-host", "--preset", "asan", "contracts"])
        self.assertEqual(args.remote, "custom-host")
        self.assertEqual(args.preset, "asan")
        self.assertEqual(args.repos, ["contracts"])

    def test_resolve_remote_repos_includes_sibling_deps(self):
        build_repos, sync_repos = remote_verify.resolve_remote_repos(["core"], include_deps=False)
        self.assertEqual(build_repos, ["core"])
        self.assertEqual(sync_repos, ["platform", "contracts", "core"])

        build_repos2, sync_repos2 = remote_verify.resolve_remote_repos(["instrument"], include_deps=True)
        self.assertEqual(build_repos2, ["contracts", "backbone", "core", "daq", "instrument"])
        self.assertEqual(sync_repos2, ["platform", "contracts", "backbone", "core", "daq", "instrument"])

    def test_resolve_remote_repos_rejects_platform(self):
        with self.assertRaises(ValueError):
            remote_verify.resolve_remote_repos(["platform"])

    def test_build_sanitizer_env_with_and_without_suppressions(self):
        env_asan = remote_verify.build_sanitizer_env("asan", "/r/src", suppressions=True)
        self.assertIn("ubsan.supp", env_asan["UBSAN_OPTIONS"])
        self.assertIn("lsan.supp", env_asan["LSAN_OPTIONS"])
        self.assertIn("halt_on_error=1", env_asan["ASAN_OPTIONS"])

        env_tsan_raw = remote_verify.build_sanitizer_env("tsan", "/r/src", suppressions=False)
        self.assertNotIn("suppressions=", env_tsan_raw["TSAN_OPTIONS"])
        self.assertIn("die_after_fork=0", env_tsan_raw["TSAN_OPTIONS"])
        self.assertEqual(remote_verify.build_sanitizer_env("dev", "/r/src"), {})

    def test_ui_remote_deps_include_native_siblings(self):
        _, sync_repos = remote_verify.resolve_remote_repos(["ui"], include_deps=False)
        self.assertEqual(
            sync_repos,
            ["platform", "contracts", "backbone", "core", "daq", "instrument", "ui"],
        )

    def test_compute_safe_local_jobs_bounds_memory(self):
        self.assertEqual(remote_verify.compute_safe_local_jobs("asan", avail_gib=20.0, cpu_count=16), (5, 3))
        self.assertEqual(remote_verify.compute_safe_local_jobs("tsan", avail_gib=3.0, cpu_count=16), (1, 1))
        self.assertEqual(remote_verify.compute_safe_local_jobs("asan", avail_gib=64.0, cpu_count=16), (6, 4))
        self.assertEqual(remote_verify.compute_safe_local_jobs("dev", avail_gib=20.0, cpu_count=16), (10, 6))
        self.assertEqual(remote_verify.compute_safe_local_jobs("dev", avail_gib=2.0, cpu_count=16), (2, 1))

    def test_dry_run_and_lease_conflict(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = _make_fake_ws(tmp)
            calls = []

            def fake_runner(cmd, **kwargs):
                calls.append(cmd)
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

            ok = remote_verify.remote_verify(
                ws, ["core"], preset="asan", dry_run=True, runner=fake_runner, log=lambda *_: None
            )
            self.assertTrue(ok)
            self.assertEqual(calls, [])

            # Lease conflict fails closed.
            worktrees.acquire_leases(tmp, "maintenance", ["jw-x86-verify:muon-verify"], note="upgrade")
            with self.assertRaises(WorkspaceError):
                remote_verify.remote_verify(
                    ws, ["core"], preset="asan", dry_run=True, runner=fake_runner, log=lambda *_: None
                )

    def test_remote_verify_script_protects_build_and_uses_suppressions(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = _make_fake_ws(tmp)
            entry = remote_verify.resolve_remote_host(tmp)
            script = remote_verify._build_remote_script(
                entry, ["contracts", "core"], preset="tsan", jobs=8, test_jobs=2, suppressions=True
            )
            self.assertIn("TSAN_OPTIONS=", script)
            self.assertIn("tsan.supp", script)
            self.assertIn("BUILD_JOBS=8", script)
            self.assertIn("TEST_JOBS=2", script)
            self.assertIn("MUON_REMOTE_VERIFY_OK", script)

    def test_local_verify_replaces_unbounded_j(self):
        with tempfile.TemporaryDirectory() as tmp:
            rdir = Path(tmp) / "core"
            rdir.mkdir()
            (rdir / ".muon").mkdir()
            fake_repo = mock.MagicMock()
            fake_repo.cloned = True
            fake_repo.path = "core"
            fake_repo.abspath = str(rdir)
            fake_repo.meta = {"verify": "cmake --build --preset dev -j && ctest --preset dev"}
            seen = {}

            def fake_run(cmd, **kwargs):
                if isinstance(cmd, list) and cmd[:1] == ["git"]:
                    return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
                seen["cmd"] = cmd
                seen["env"] = kwargs.get("env", {})
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

            with mock.patch("muon_cli.ops.subprocess.run", side_effect=fake_run), \
                 mock.patch("muon_cli.remote_verify.read_mem_available_gib", return_value=16.0), \
                 mock.patch("muon_cli.remote_verify.os.cpu_count", return_value=16):
                ok = ops.verify([fake_repo], log=lambda *_: None, throttle_local=True)
            self.assertTrue(ok)
            cmd_str = seen["cmd"][-1] if isinstance(seen["cmd"], list) else seen["cmd"]
            self.assertIn("-j 8", cmd_str)
            self.assertIn("CMAKE_BUILD_PARALLEL_LEVEL", seen["env"])

    def test_local_verify_rewrites_preset_and_throttles_asan(self):
        with tempfile.TemporaryDirectory() as tmp:
            rdir = Path(tmp) / "core"
            rdir.mkdir()
            (rdir / ".muon").mkdir()
            fake_repo = mock.MagicMock()
            fake_repo.cloned = True
            fake_repo.path = "core"
            fake_repo.abspath = str(rdir)
            fake_repo.meta = {
                "verify": "cmake --preset dev && cmake --build --preset dev -j && ctest --preset dev"
            }
            fake_ws = mock.MagicMock()
            fake_ws.topdir = tmp
            fake_ws.data_root = ("", "")
            seen = {}

            def fake_run(cmd, **kwargs):
                if isinstance(cmd, list) and cmd[:1] == ["git"]:
                    return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
                seen["cmd"] = cmd
                seen["env"] = kwargs.get("env", {})
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

            with mock.patch("muon_cli.ops.subprocess.run", side_effect=fake_run), \
                 mock.patch("muon_cli.remote_verify.read_mem_available_gib", return_value=20.0), \
                 mock.patch("muon_cli.remote_verify.os.cpu_count", return_value=16):
                ok = ops.verify([fake_repo], log=lambda *_: None, ws=fake_ws, preset="asan", throttle_local=True)
            self.assertTrue(ok)
            cmd_str = seen["cmd"][-1] if isinstance(seen["cmd"], list) else seen["cmd"]
            self.assertNotIn("--preset dev", cmd_str)
            self.assertIn("--preset asan", cmd_str)
            self.assertIn("-j 5", cmd_str)
            self.assertIn("ASAN_OPTIONS", seen["env"])


if __name__ == "__main__":
    unittest.main()
