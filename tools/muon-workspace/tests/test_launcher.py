"""Tests for the muon launcher (developer guide §1): it finds the workspace and runs that workspace's muon."""

import pytest
import subprocess

from muon_workspace import launcher


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch):
    for var in ("MUON_WORKSPACE", "MUON_IMPL", "MUON_LAUNCHER"):
        monkeypatch.delenv(var, raising=False)


def make_ws(path, version="0.2.0", min_launcher=None):
    (path / "platform" / "repos").mkdir(parents=True)
    (path / "platform" / "repos" / "workspace.repos").write_text("repositories: {}\n")
    impl = path / "platform" / "tools" / "muon"
    impl.mkdir(parents=True)
    extra = f'\n[tool.muon]\nmin-launcher = "{min_launcher}"\n' if min_launcher else ""
    impl.joinpath("pyproject.toml").write_text(f'[project]\nname = "muon-cli"\nversion = "{version}"\n{extra}')
    return path


class Recorder:
    def __init__(self, rc=0):
        self.calls, self.rc = [], rc

    def __call__(self, cmd, env=None):
        self.calls.append((cmd, env))
        return self.rc


def test_each_workspace_runs_its_own_implementation(tmp_path, monkeypatch):
    a, b = make_ws(tmp_path / "a"), make_ws(tmp_path / "b")
    (a / "core").mkdir()
    monkeypatch.delenv("MUON_WORKSPACE", raising=False)
    for ws, cwd in ((a, a / "core"), (b, b)):
        run = Recorder()
        monkeypatch.chdir(cwd)
        assert launcher.main(["status"], run=run) == 0
        cmd, env = run.calls[0]
        assert cmd[:6] == ["uv", "run", "--quiet", "--frozen", "--project", str(ws / "platform" / "tools" / "muon")]
        assert cmd[-2:] == ["muon_cli", "status"]
        assert env["MUON_WORKSPACE"] == str(ws) and env["MUON_IMPL"] == "1"


def test_explicit_workspace_option(tmp_path, monkeypatch):
    a = make_ws(tmp_path / "a")
    monkeypatch.chdir(tmp_path)
    run = Recorder()
    assert launcher.main(["-C", str(a), "verify", "core"], run=run) == 0
    assert run.calls[0][1]["MUON_WORKSPACE"] == str(a) and run.calls[0][0][-2:] == ["verify", "core"]


def test_outside_a_workspace_only_bootstrap_works(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MUON_WORKSPACE", raising=False)
    run = Recorder()
    assert launcher.main(["status"], run=run) == 2
    assert "not inside a muon workspace" in capsys.readouterr().err and not run.calls
    assert launcher.main(["which"], run=run) == 0
    assert "workspace       none" in capsys.readouterr().out


def test_ws_init_clones_platform_then_delegates_to_the_new_workspace(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "new"

    def run(cmd, env=None):
        if cmd[:2] == ["git", "clone"]:                    # emulate the clone
            make_ws(target)
            (target / "platform" / ".git").mkdir()
        run.calls.append((cmd, env))
        return 0
    run.calls = []
    assert launcher.main(["ws", "init", str(target), "--data-root", "/d"], run=run) == 0
    clone, impl = run.calls
    assert clone[0][:4] == ["git", "clone", "-b", "main"]
    assert impl[0][-5:] == ["ws", "init", str(target), "--data-root", "/d"]
    assert impl[1]["MUON_WORKSPACE"] == str(target)


def test_old_launcher_warns_but_still_delegates(tmp_path, monkeypatch, capsys):
    a = make_ws(tmp_path / "a", min_launcher="99.0")
    monkeypatch.chdir(a)
    run = Recorder()
    assert launcher.main(["status"], run=run) == 0
    assert "wants muon launcher >= 99.0" in capsys.readouterr().err and run.calls


def git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)


def commit_repo(path):
    git(path, "init", "-q", "-b", "main")
    git(path, "add", ".")
    git(path, "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-qm", "fixture")


@pytest.mark.parametrize("location", ["inside", "outside", "other-workspace"])
def test_launcher_discovers_the_source_workspace_of_component_worktrees(tmp_path, monkeypatch, location):
    ws = make_ws(tmp_path / "source")
    core = ws / "core"
    core.mkdir()
    (core / "tracked").touch()
    commit_repo(core)
    parent = ws if location == "inside" else tmp_path
    if location == "other-workspace":
        parent = make_ws(tmp_path / "other")
    worker = parent / "worker with spaces"
    git(core, "worktree", "add", "-b", "worker", str(worker))
    monkeypatch.chdir(worker)
    run = Recorder()
    assert launcher.main(["verify", "core"], run=run) == 0
    cmd, env = run.calls[0]
    assert env["MUON_WORKSPACE"] == str(ws)
    assert cmd[5] == str(ws / "platform" / "tools" / "muon")


def test_launcher_uses_the_platform_worktrees_own_implementation(tmp_path, monkeypatch):
    ws = make_ws(tmp_path / "source")
    commit_repo(ws / "platform")
    worker = tmp_path / "platform-worker"
    git(ws / "platform", "worktree", "add", "-b", "worker", str(worker))
    monkeypatch.chdir(worker)
    run = Recorder()
    assert launcher.main(["verify", "platform"], run=run) == 0
    cmd, env = run.calls[0]
    assert env["MUON_WORKSPACE"] == str(ws)
    assert cmd[5] == str(worker / "tools" / "muon")


def test_launcher_discovers_lane_worktree_from_root_and_nested_repo_and_honors_explicit_c(tmp_path, monkeypatch):
    trunk = make_ws(tmp_path / "trunk")
    commit_repo(trunk / "platform")
    core = trunk / "core"
    core.mkdir()
    (core / "tracked").touch()
    commit_repo(core)

    lane = trunk / ".worktrees" / "ui-lane"
    lane.mkdir(parents=True)
    git(trunk / "platform", "worktree", "add", "--detach", str(lane / "platform"))
    git(core, "worktree", "add", "-b", "lane/ui-lane", str(lane / "core"))
    (lane / ".muon").mkdir(parents=True, exist_ok=True)
    (lane / ".muon" / "lane.yml").write_text(f"name: ui-lane\ntrunk: {trunk}\n")

    for sub in (lane, lane / "core", lane / "platform"):
        monkeypatch.chdir(sub)
        run = Recorder()
        assert launcher.main(["status"], run=run) == 0
        cmd, env = run.calls[0]
        assert env["MUON_WORKSPACE"] == str(lane)
        assert "MUON_EXPLICIT_WS" not in env
        assert cmd[5] == str(lane / "platform" / "tools" / "muon")

    # Explicit -C <trunk> from inside a nested lane repo targets trunk directly
    monkeypatch.chdir(lane / "core")
    run = Recorder()
    assert launcher.main(["-C", str(trunk), "status"], run=run) == 0
    cmd, env = run.calls[0]
    assert env["MUON_WORKSPACE"] == str(trunk)
    assert env["MUON_EXPLICIT_WS"] == "1"
    assert cmd[5] == str(trunk / "platform" / "tools" / "muon")


def test_launcher_nested_invocation_with_inherited_muon_workspace_discovers_lane(tmp_path, monkeypatch):
    trunk = make_ws(tmp_path / "trunk")
    commit_repo(trunk / "platform")
    core = trunk / "core"
    core.mkdir()
    (core / "tracked").touch()
    commit_repo(core)

    lane = trunk / ".worktrees" / "nested-lane"
    lane.mkdir(parents=True)
    git(trunk / "platform", "worktree", "add", "--detach", str(lane / "platform"))
    git(core, "worktree", "add", "-b", "lane/nested-lane", str(lane / "core"))
    (lane / ".muon").mkdir(parents=True, exist_ok=True)
    (lane / ".muon" / "lane.yml").write_text(f"name: nested-lane\ntrunk: {trunk}\n")

    # Inherited MUON_IMPL=1 + MUON_WORKSPACE=<trunk> (without MUON_EXPLICIT_WS) must NOT trap nested
    # `cd .worktrees/<lane> && muon verify` calls on trunk (P0-5).
    monkeypatch.setenv("MUON_IMPL", "1")
    monkeypatch.setenv("MUON_WORKSPACE", str(trunk))
    monkeypatch.delenv("MUON_EXPLICIT_WS", raising=False)
    monkeypatch.chdir(lane / "core")
    run = Recorder()
    assert launcher.main(["verify"], run=run) == 0
    cmd, env = run.calls[0]
    assert env["MUON_WORKSPACE"] == str(lane)
    assert "MUON_EXPLICIT_WS" not in env
    assert cmd[5] == str(lane / "platform" / "tools" / "muon")

    # User-exported MUON_WORKSPACE in an outer shell (MUON_IMPL unset) remains an explicit pin.
    monkeypatch.delenv("MUON_IMPL", raising=False)
    monkeypatch.setenv("MUON_WORKSPACE", str(trunk))
    run = Recorder()
    assert launcher.main(["status"], run=run) == 0
    _, env = run.calls[0]
    assert env["MUON_WORKSPACE"] == str(trunk)
    assert env["MUON_EXPLICIT_WS"] == "1"


def test_launcher_preserves_lane_discovery_inside_symlinked_subdirs_via_pwd(tmp_path, monkeypatch):
    import os
    trunk = make_ws(tmp_path / "trunk")
    (trunk / "testdata").mkdir()
    lane = trunk / ".worktrees" / "sym-lane"
    make_ws(lane)
    (lane / ".muon").mkdir(parents=True, exist_ok=True)
    (lane / ".muon" / "lane.yml").write_text(f"name: sym-lane\ntrunk: {trunk}\n")
    os.symlink(str(trunk / "testdata"), str(lane / "testdata"))

    monkeypatch.delenv("MUON_EXPLICIT_WS", raising=False)
    monkeypatch.chdir(lane / "testdata")
    monkeypatch.setenv("PWD", str(lane / "testdata"))
    run = Recorder()
    assert launcher.main(["status"], run=run) == 0
    _, env = run.calls[0]
    assert env["MUON_WORKSPACE"] == str(lane)
    assert "MUON_EXPLICIT_WS" not in env


def test_launcher_help_outside_workspace_and_which_help_delegation(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    run = Recorder()
    assert launcher.main(["help"], run=run) == 0
    assert "muon help" in capsys.readouterr().out and not run.calls

    ws = make_ws(tmp_path / "ws")
    monkeypatch.chdir(ws)
    assert launcher.main(["which", "--help"], run=run) == 0
    assert run.calls[0][0][-2:] == ["which", "--help"]
    assert launcher.main(["help", "wt"], run=run) == 0
    assert run.calls[1][0][-2:] == ["help", "wt"]
