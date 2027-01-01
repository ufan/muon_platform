"""Regression tests for centralized pytest `tmp_path` read-only tree teardown."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from conftest import restore_owner_write_permissions


def _make_readonly_nested_tree(base: Path) -> Path:
    nested = base / "ws" / "legacy" / "old" / "src" / "deep"
    nested.mkdir(parents=True)
    target_file = nested / "a.cc"
    target_file.write_text("int a = 1;\n", encoding="utf-8")
    target_file.chmod(0o444)
    nested.chmod(0o555)
    nested.parent.chmod(0o555)
    (base / "ws" / "legacy" / "old").chmod(0o555)
    return base / "ws" / "legacy" / "old"


def test_restore_owner_write_permissions_handles_nested_and_inaccessible_dirs(tmp_path: Path) -> None:
    tree = tmp_path / "tree"
    _make_readonly_nested_tree(tree)
    zero_dir = tree / "zero_perms"
    zero_inner = zero_dir / "inner"
    zero_inner.mkdir(parents=True)
    zero_file = zero_inner / "secret.txt"
    zero_file.write_text("locked", encoding="utf-8")
    zero_file.chmod(0o000)
    zero_inner.chmod(0o000)
    zero_dir.chmod(0o000)

    restore_owner_write_permissions(tree)

    shutil.rmtree(tree)
    assert not tree.exists()


def test_restore_owner_write_permissions_never_follows_symlinks() -> None:
    # Use an independent root outside pytest's tmp_path to verify external targets stay untouched.
    with tempfile.TemporaryDirectory() as outer_str:
        outer = Path(outer_str)
        external_dir = outer / "external_ro"
        external_dir.mkdir()
        external_file = external_dir / "immutable.txt"
        external_file.write_text("do not chmod", encoding="utf-8")
        external_file.chmod(0o444)
        external_dir.chmod(0o555)

        tree = outer / "test_tree"
        tree.mkdir()
        (tree / "link_to_dir").symlink_to(external_dir)
        (tree / "link_to_file").symlink_to(external_file)
        (tree / "broken_link").symlink_to(outer / "does_not_exist")
        root_symlink = outer / "root_symlink"
        root_symlink.symlink_to(external_dir)

        try:
            restore_owner_write_permissions(tree)
            restore_owner_write_permissions(root_symlink)
            restore_owner_write_permissions(outer / "missing_path")

            assert stat.S_IMODE(os.lstat(external_dir).st_mode) == 0o555
            assert stat.S_IMODE(os.lstat(external_file).st_mode) == 0o444
        finally:
            external_dir.chmod(0o755)
            external_file.chmod(0o644)


def test_conftest_teardown_cleans_pass_and_fail_tests_without_touching_symlink_targets() -> None:
    src_conftest = Path(__file__).resolve().with_name("conftest.py")
    with tempfile.TemporaryDirectory() as sandbox_str:
        sandbox = Path(sandbox_str)
        suite_dir = sandbox / "suite"
        suite_dir.mkdir()
        shutil.copy2(src_conftest, suite_dir / "conftest.py")

        external_dir = sandbox / "external_ro"
        external_dir.mkdir()
        external_file = external_dir / "keep_ro.txt"
        external_file.write_text("protected", encoding="utf-8")
        external_file.chmod(0o444)
        external_dir.chmod(0o555)

        (suite_dir / "test_sample.py").write_text(
            f"""
from pathlib import Path

EXTERNAL_DIR = Path({str(external_dir)!r})
EXTERNAL_FILE = Path({str(external_file)!r})


def _lock_nested(tmp_path: Path) -> None:
    deep = tmp_path / "ws" / "legacy" / "old" / "src"
    deep.mkdir(parents=True)
    f = deep / "a.cc"
    f.write_text("int a;\\n", encoding="utf-8")
    f.chmod(0o444)
    deep.chmod(0o555)
    (tmp_path / "ws" / "legacy" / "old").chmod(0o555)
    (tmp_path / "ext_dir_link").symlink_to(EXTERNAL_DIR)
    (tmp_path / "ext_file_link").symlink_to(EXTERNAL_FILE)


def test_passing_case(tmp_path: Path) -> None:
    _lock_nested(tmp_path)


def test_failing_case(tmp_path: Path) -> None:
    _lock_nested(tmp_path)
    assert False, "intentional failure to verify teardown"
""",
            encoding="utf-8",
        )

        basetemp = sandbox / "basetemp"
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", f"--basetemp={basetemp}", str(suite_dir)],
                capture_output=True,
                text=True,
            )
            assert proc.returncode == 1, proc.stdout + proc.stderr
            assert "1 failed, 1 passed" in proc.stdout

            # External symlink targets must remain strictly read-only.
            assert stat.S_IMODE(os.lstat(external_dir).st_mode) == 0o555
            assert stat.S_IMODE(os.lstat(external_file).st_mode) == 0o444

            # Both passing and failing test tmp_path trees must be cleanly removable.
            shutil.rmtree(basetemp)
            assert not basetemp.exists()
        finally:
            external_dir.chmod(0o755)
            external_file.chmod(0o644)


def test_repeated_pytest_runs_prune_old_temp_dirs_without_leakage() -> None:
    """Verify pytest's own retention cleanup removes older `pytest-*` runs cleanly."""
    src_conftest = Path(__file__).resolve().with_name("conftest.py")
    with tempfile.TemporaryDirectory() as sandbox_str:
        sandbox = Path(sandbox_str)
        suite_dir = sandbox / "suite"
        suite_dir.mkdir()
        shutil.copy2(src_conftest, suite_dir / "conftest.py")
        (suite_dir / "test_ro.py").write_text(
            """
from pathlib import Path


def test_nested_ro(tmp_path: Path) -> None:
    deep = tmp_path / "ws" / "legacy" / "old" / "src"
    deep.mkdir(parents=True)
    f = deep / "a.cc"
    f.write_text("int a;\\n", encoding="utf-8")
    f.chmod(0o444)
    deep.chmod(0o555)
    (tmp_path / "ws" / "legacy" / "old").chmod(0o555)
""",
            encoding="utf-8",
        )

        temproot = sandbox / "pytest_temproot"
        temproot.mkdir()
        env = os.environ.copy()
        env["PYTEST_DEBUG_TEMPROOT"] = str(temproot)

        for _ in range(4):
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-q",
                    "-o",
                    "tmp_path_retention_count=1",
                    str(suite_dir),
                ],
                env=env,
                capture_output=True,
                text=True,
            )
            assert proc.returncode == 0, proc.stdout + proc.stderr

        # pytest creates `<temproot>/pytest-of-<user>/pytest-<N>` (or directly under temproot).
        run_dirs = sorted(
            p for p in temproot.rglob("pytest-*")
            if p.is_dir() and not p.is_symlink() and not p.name.startswith("pytest-of-")
        )
        assert len(run_dirs) == 1, f"expected 1 retained pytest run dir, found: {run_dirs}"
