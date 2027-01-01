"""Centralized pytest teardown for platform/tools/muon tests.

Several CLI tests exercise `muon ws init --legacy` / `legacy.lock()`, which
legitimately makes nested working-tree directories and files read-only (`a-w`).
Without restoring owner write permissions during test teardown, pytest's
`tmp_path` retention cleanup fails with `PermissionError` when deleting older
`pytest-*` directories, leaking temporary checkouts under `/tmp`.
"""

from __future__ import annotations

import os
import stat
from collections.abc import Iterator
from pathlib import Path

import pytest

_DIR_OWNER_RWX = stat.S_IRUSR | stat.S_IWUSR | stat.S_IXUSR


def restore_owner_write_permissions(root: Path) -> None:
    """Restore owner write permissions recursively inside `root` without following symlinks.

    - Refuses symlinked roots and skips every symlink encountered during traversal.
    - Walks top-down so read-only (or even `0o000`) directories become traversable
      and writable before descending into their children.
    - Leaves non-regular/non-directory special entries and missing paths untouched.
    """
    try:
        root_st = os.lstat(root)
    except OSError:
        return

    if stat.S_ISLNK(root_st.st_mode) or not stat.S_ISDIR(root_st.st_mode):
        return

    stack: list[Path] = [root]
    while stack:
        current = stack.pop()
        try:
            st = os.lstat(current)
        except OSError:
            continue
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            continue

        mode = stat.S_IMODE(st.st_mode)
        needed = mode | _DIR_OWNER_RWX
        if needed != mode:
            try:
                os.chmod(current, needed)
            except OSError:
                continue

        try:
            with os.scandir(current) as it:
                entries = list(it)
        except OSError:
            continue

        for entry in entries:
            try:
                if entry.is_symlink():
                    continue
                est = entry.stat(follow_symlinks=False)
            except OSError:
                continue

            if stat.S_ISDIR(est.st_mode):
                stack.append(Path(entry.path))
            elif stat.S_ISREG(est.st_mode):
                emode = stat.S_IMODE(est.st_mode)
                eneeded = emode | stat.S_IWUSR
                if eneeded != emode:
                    try:
                        os.chmod(entry.path, eneeded)
                    except OSError:
                        pass


@pytest.fixture
def tmp_path(tmp_path: Path, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """Ensure every test-owned `tmp_path` is owner-writable on teardown (pass or fail)."""
    try:
        yield tmp_path
    finally:
        try:
            basetemp = tmp_path_factory.getbasetemp().resolve()
            if not tmp_path.is_symlink():
                target = tmp_path.resolve()
                if target == basetemp or basetemp in target.parents:
                    restore_owner_write_permissions(tmp_path)
        except OSError:
            pass
