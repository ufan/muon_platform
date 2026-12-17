"""Workspace model: the vcs2l `.repos` files in platform/repos/ plus per-repo metadata (engineering process §6).

A workspace is a plain directory with `platform/` in it; no tool state. Repositories come from,
in order (later entries for the same path win):

  platform/repos/workspace.repos   active and support repositories (includes platform itself)
  platform/repos/legacy.repos      managed legacy repositories (read-only, locked)
  <topdir>/local.repos             optional per-host overrides, never committed

Metadata of a repository is its optional `muon:` block in the `.repos` entry, overridden by
`<repo>/.muon/repo.yml` when the repository carries one.
"""

import os
import subprocess
from dataclasses import dataclass, field

import yaml

HUB = "platform"
REPOS_FILES = ("platform/repos/workspace.repos", "platform/repos/legacy.repos", "local.repos")
META_FILE = os.path.join(".muon", "repo.yml")
CONFIG_FILE = os.path.join(".muon", "workspace.yml")   # per workspace, never committed (topdir is not a repo)
LANE_FILE = os.path.join(".muon", "lane.yml")           # present inside <trunk>/.worktrees/<lane>/
DEV_MATURITIES = ("incubating", "active", "stable")


class WorkspaceError(Exception):
    pass


@dataclass
class Repo:
    path: str                      # relative to topdir; the vcs2l key
    url: str = ""
    version: str = ""
    meta: dict = field(default_factory=dict)
    source: str = ""               # the .repos file that defined it
    abspath: str = ""

    @property
    def name(self):
        return self.meta.get("name") or os.path.basename(self.path)

    @property
    def maturity(self):
        return self.meta.get("maturity", "?")

    @property
    def is_legacy(self):
        return self.maturity == "legacy"

    @property
    def is_dev(self):
        return self.maturity in DEV_MATURITIES

    @property
    def informs(self):
        return list(self.meta.get("informs") or [])

    @property
    def cloned(self):
        return os.path.exists(os.path.join(self.abspath, ".git"))


def git_common_dir(path):
    result = subprocess.run(["git", "-C", path, "rev-parse", "--git-common-dir"],
                            capture_output=True, text=True)
    if result.returncode:
        return None
    return os.path.realpath(os.path.join(path, result.stdout.strip()))


def checkout_root(start):
    result = subprocess.run(["git", "-C", start, "rev-parse", "--show-toplevel"],
                            capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else None


def is_linked_checkout(path, common):
    gitfile = os.path.join(path, ".git") if path else ""
    if not os.path.isfile(gitfile) or not common:
        return False
    with open(gitfile, encoding="utf-8") as f:
        target = f.read().strip()
    return (target.startswith("gitdir: ")
            and os.path.realpath(os.path.join(path, target[len("gitdir: "):])) != common)


def _logical_cwd():
    cwd = os.getcwd()
    pwd = os.environ.get("PWD")
    if pwd and os.path.isabs(pwd):
        try:
            if os.path.samefile(pwd, cwd):
                return os.path.normpath(pwd)
        except OSError:
            pass
    return cwd


def _find_above(start):
    d = os.path.abspath(start)
    while True:
        if os.path.isfile(os.path.join(d, REPOS_FILES[0])):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def _find_lane_above(start):
    d = os.path.abspath(start)
    while True:
        if os.path.isfile(os.path.join(d, LANE_FILE)) and os.path.isfile(os.path.join(d, REPOS_FILES[0])):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def _lane_slot_above(start):
    """If `start` is inside `<trunk>/.worktrees/<name>[/...]`, return `<trunk>/.worktrees/<name>`
    even when `.muon/lane.yml` is missing or corrupt."""
    for candidate in dict.fromkeys((os.path.abspath(start), os.path.realpath(start))):
        d = candidate
        while True:
            parent = os.path.dirname(d)
            if parent == d:
                break
            if os.path.basename(parent) == ".worktrees":
                grand = os.path.dirname(parent)
                if (os.path.isfile(os.path.join(grand, REPOS_FILES[0]))
                        or os.path.isfile(os.path.join(grand, CONFIG_FILE))):
                    return d
            d = parent
    return None


def _parse_lane_metadata(lf):
    try:
        with open(lf, encoding="utf-8") as fh:
            doc = yaml.safe_load(fh)
    except (OSError, yaml.YAMLError) as exc:
        raise WorkspaceError(f"invalid lane metadata {lf}: {exc}") from exc
    if not isinstance(doc, dict) or not doc.get("trunk") or not isinstance(doc.get("repos"), dict):
        raise WorkspaceError(f"corrupt or incomplete lane metadata {lf} (missing 'trunk' or 'repos')")
    return doc


def find_topdir(start=None):
    start = os.path.abspath(start or _logical_cwd())
    env = os.environ.get("MUON_WORKSPACE")
    if env:
        env_top = os.path.abspath(env)
        if os.environ.get("MUON_IMPL") == "1" and not os.environ.get("MUON_EXPLICIT_WS"):
            lane = _find_lane_above(start)
            if lane:
                try:
                    with open(os.path.join(lane, LANE_FILE), encoding="utf-8") as fh:
                        ldata = yaml.safe_load(fh) or {}
                    env_trunks = {os.path.realpath(env_top)}
                    env_lf = os.path.join(env_top, LANE_FILE)
                    if os.path.isfile(env_lf):
                        with open(env_lf, encoding="utf-8") as efh:
                            edata = yaml.safe_load(efh) or {}
                        if isinstance(edata, dict) and edata.get("trunk"):
                            env_trunks.add(os.path.realpath(edata["trunk"]))
                    if isinstance(ldata, dict) and ldata.get("trunk") and os.path.realpath(ldata["trunk"]) in env_trunks:
                        return lane
                except (OSError, yaml.YAMLError):
                    pass
        return env_top
    lane = _find_lane_above(start)
    if lane:
        return lane
    checkout = checkout_root(start)
    common = git_common_dir(checkout) if checkout else None
    if is_linked_checkout(checkout, common):
        source = _find_above(common) if common else None
        if source:
            return source
    return _find_above(start)


def load_repos_file(path):
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    repos = data.get("repositories")
    if not isinstance(repos, dict):
        raise WorkspaceError(f"{path}: no 'repositories' mapping (vcs2l format)")
    return repos


class Workspace:
    def __init__(self, start=None, topdir=None):
        explicit_ws = (topdir is not None) or (os.environ.get("MUON_EXPLICIT_WS") == "1")
        self.start = os.path.abspath(start or topdir or _logical_cwd())
        self.topdir = os.path.abspath(topdir) if topdir else find_topdir(self.start)
        if not self.topdir:
            raise WorkspaceError("not inside a muon workspace (no platform/repos/workspace.repos above "
                                 "this directory); create one with `muon ws init <dir>`")
        self.repos = []
        self.worktree = None
        self.lane = None
        lf = os.path.join(self.topdir, LANE_FILE)
        if os.path.isfile(lf):
            self.lane = _parse_lane_metadata(lf)
        top_slot = _lane_slot_above(self.topdir)
        if top_slot and not self.is_lane:
            real_trunk = os.path.dirname(os.path.dirname(top_slot))
            raise WorkspaceError(
                f"broken lane directory '{top_slot}' is missing {LANE_FILE}; "
                f"cd to {real_trunk} or pass `muon -C {real_trunk}`"
            )
        self.trunk_topdir = (
            os.path.abspath(self.lane["trunk"]) if (self.lane and self.lane.get("trunk")) else self.topdir
        )
        start_slot = _lane_slot_above(self.start)
        if start_slot and not self.is_lane and not explicit_ws:
            real_trunk = os.path.dirname(os.path.dirname(start_slot))
            raise WorkspaceError(
                f"broken lane directory '{start_slot}' is missing {LANE_FILE}; "
                f"cd to {real_trunk} or pass `muon -C {real_trunk}`"
            )
        self.checkout = None
        self.common_dir = None
        if not self.is_lane and not explicit_ws and start_slot is None:
            cand_checkout = checkout_root(self.start)
            cand_common = git_common_dir(cand_checkout) if cand_checkout else None
            if is_linked_checkout(cand_checkout, cand_common):
                self.checkout = cand_checkout
                self.common_dir = cand_common
        self.platform_dir = os.path.join(self.topdir, HUB)
        if self.common_dir and self.common_dir == git_common_dir(self.platform_dir):
            self.platform_dir = self.checkout
        self.config = {}
        cf = os.path.join(self.topdir, CONFIG_FILE)
        if os.path.isfile(cf):
            with open(cf, encoding="utf-8") as fh:
                self.config = yaml.safe_load(fh) or {}
        self._load()

    def _load(self):
        by_path = {}
        for rel in REPOS_FILES:
            f = (os.path.join(self.platform_dir, rel[len(HUB) + 1:])
                 if rel.startswith(HUB + "/") else os.path.join(self.topdir, rel))
            if not os.path.isfile(f):
                continue
            for path, entry in load_repos_file(f).items():
                entry = entry or {}
                r = by_path.get(path) or Repo(path=path)
                r.url = entry.get("url", r.url)
                r.version = str(entry.get("version", r.version) or "")
                r.meta = {**r.meta, **(entry.get("muon") or {})}
                r.source = rel
                by_path[path] = r
        for r in by_path.values():
            r.abspath = os.path.normpath(os.path.join(self.topdir, r.path))
            if self.common_dir and self.common_dir == git_common_dir(r.abspath):
                if os.path.realpath(r.abspath) != os.path.realpath(self.checkout):
                    r.abspath = self.checkout
                    self.worktree = r
            mf = os.path.join(r.abspath, META_FILE)
            if os.path.isfile(mf):
                with open(mf, encoding="utf-8") as fh:
                    r.meta = {**r.meta, **(yaml.safe_load(fh) or {})}
        self.repos = list(by_path.values())
        if (is_linked_checkout(self.checkout, self.common_dir)
                and not any(os.path.realpath(r.abspath) == os.path.realpath(self.checkout) for r in self.repos)):
            raise WorkspaceError("current Git worktree is not a repository in the selected workspace; "
                                 "select its source workspace with muon -C <workspace>")

    @property
    def is_lane(self):
        return self.lane is not None

    def repo_lane_mode(self, r):
        if not self.is_lane:
            return None
        rec = ((self.lane.get("repos") or {}).get(r.path)) or {}
        if rec.get("mode"):
            return rec["mode"]
        return "rw" if r.path in (self.lane.get("writable_repos") or []) else "ro"

    def writable_repos(self):
        if not self.is_lane:
            return [r for r in self.repos if not r.is_legacy]
        return [r for r in self.repos if self.repo_lane_mode(r) == "rw"]

    def require_isolated(self, repos=None):
        """A component worktree isolates that repo, not shared workspace maintenance."""
        if self.worktree and (repos is None or any(r is not self.worktree for r in repos)):
            raise WorkspaceError("this component worktree does not isolate the other workspace repositories; "
                                 "use a complete isolated workspace for workspace-wide mutations")
        if self.is_lane:
            lname = self.lane.get("name", os.path.basename(self.topdir))
            if repos is None:
                raise WorkspaceError(
                    f"inside lane '{lname}': run workspace-wide sync from trunk ({self.trunk_topdir})"
                )
            ro = [r.path for r in repos if self.repo_lane_mode(r) != "rw"]
            if ro:
                cmds = "; ".join(f"muon wt add-repo {lname} {p}" for p in ro)
                raise WorkspaceError(
                    f"{', '.join(ro)} read-only in lane '{lname}'; promote first ({cmds})"
                )

    @property
    def data_root(self):
        """(path, source) of the golden test data (ADR-011): $MUON_DATA_ROOT, then
        .muon/workspace.yml `data_root`, then <testdata>/golden; path is None if none applies."""
        if os.environ.get("MUON_DATA_ROOT"):
            return os.path.abspath(os.environ["MUON_DATA_ROOT"]), "MUON_DATA_ROOT"
        if self.config.get("data_root"):
            return os.path.abspath(os.path.expanduser(str(self.config["data_root"]))), CONFIG_FILE
        td = self.get("testdata")
        if td:
            return os.path.join(td.abspath, "golden"), "testdata/golden (default)"
        return None, "none"

    # ---- queries -------------------------------------------------------
    def get(self, key):
        for r in self.repos:
            if key in (r.name, r.path):
                return r
        return None

    @property
    def hub(self):
        return self.get(HUB)

    def hub_dir(self):
        h = self.hub
        if h and os.path.isdir(os.path.join(h.abspath, ".agents", "skills")):
            return h.abspath
        return None

    def members(self):
        return [r for r in self.repos if r.path != HUB]

    def legacy_repos(self):
        return [r for r in self.repos if r.is_legacy]

    def legacy_informing(self, names):
        names = set(names)
        return [r for r in self.repos if r.is_legacy and names & set(r.informs)]

    def legacy_build_dir(self, r):
        return os.path.join(self.topdir, ".legacy-build", os.path.basename(r.path))

    def context_repos(self):
        """The non-legacy repo the user is working in, judged from the start directory;
        at the workspace root or in the hub: every cloned non-legacy repo."""
        best = None
        for r in self.repos:
            if (self.start + os.sep).startswith(r.abspath + os.sep) and (best is None or len(r.abspath) > len(best.abspath)):
                best = r
        if best is not None and not best.is_legacy and best.path != HUB:
            return [best]
        return [r for r in self.members() if not r.is_legacy and r.cloned]

    def select(self, keys=(), include_legacy=False):
        if keys:
            out = []
            for k in keys:
                r = self.get(k)
                if r is None:
                    raise ValueError(f"unknown repository: {k}")
                out.append(r)
            return out
        return [r for r in self.repos if include_legacy or not r.is_legacy]
