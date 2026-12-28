"""Multi-session & /swarm lane worktrees (.worktrees/<lane>/) and bench hardware leases.

A lane is an opt-in, self-contained workspace view under `<trunk>/.worktrees/<lane>/`:
  - [rw] repositories: branched `git worktree` checkouts (never `main` or trunk's active branch)
  - [ro] product repositories: detached-HEAD `git worktree` checkouts at a coherent snapshot,
    guarded by a per-worktree refusing `pre-commit` hook and `muon verify` / `muon doctor` checks
  - support (`testdata`, `study`, unless [rw]) & `legacy/*`: symlinks to trunk (zero 85 GB copy)
  - `.muon/lane.yml`, `.muon/lane.env`, `.muon/gateway.toml`: isolated IPC dir, HTTP port, scratch
  - `<trunk>/.muon/bench/leases.yml`: exclusive hardware leases validated against `bench.yml`
"""

import contextlib
from datetime import datetime
import errno
import fcntl
import getpass
import hashlib
import os
import re
import shlex
import shutil
import socket
import stat
import subprocess
import tempfile
import yaml

from . import agents, deploy
from .workspace import CONFIG_FILE, LANE_FILE, Workspace, WorkspaceError

WORKTREES_DIR = ".worktrees"
WT_LOCK_FILE = os.path.join(".muon", "wt.lock")
LANE_ENV_FILE = os.path.join(".muon", "lane.env")
LANE_GATEWAY_TOML = os.path.join(".muon", "gateway.toml")
RO_HOOKS_DIR = os.path.join(".muon", "ro-hooks")
BENCH_DIR = os.path.join(".muon", "bench")
BENCH_FILE = os.path.join(BENCH_DIR, "bench.yml")
LEASES_FILE = os.path.join(BENCH_DIR, "leases.yml")
BASE_HTTP_PORT = 18080

LANE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,47}$")
RESERVED_LEASE_HOLDERS = frozenset({"trunk", "maintenance"})
RESOURCE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
SYMBOLIC_HEAD_RE = re.compile(
    r"(?:^|/)(?:HEAD|@|(?:FETCH|ORIG|MERGE|CHERRY_PICK|REVERT|REBASE|BISECT)_HEAD|AUTO_MERGE)(?:$|[~^@{:])"
)

_HELD_WT_LOCKS = {}  # {real_lock_path: [fd, depth]}


@contextlib.contextmanager
def _wt_lock(trunk_topdir):
    """Exclusive cross-process flock on `<trunk>/.muon/wt.lock` (re-entrant in-process)."""
    lfile = os.path.join(os.path.realpath(trunk_topdir), WT_LOCK_FILE)
    entry = _HELD_WT_LOCKS.get(lfile)
    if entry is not None:
        entry[1] += 1
        try:
            yield
        finally:
            entry[1] -= 1
        return

    os.makedirs(os.path.dirname(lfile), exist_ok=True)
    fd = os.open(lfile, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
    except Exception:
        os.close(fd)
        raise
    _HELD_WT_LOCKS[lfile] = [fd, 1]
    try:
        yield
    finally:
        _HELD_WT_LOCKS.pop(lfile, None)
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _atomic_write(path, content, mode=None):
    """Write `content` to a sibling temp file, fsync, and atomically `os.replace` onto `path`."""
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=f".{os.path.basename(path)}.", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        if mode is not None:
            os.chmod(tmp_path, mode)
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _git_res(path, *args):
    try:
        r = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True)
        return r.returncode, r.stdout.strip(), (r.stderr or r.stdout).strip()
    except OSError as exc:
        return 128, "", str(exc)


def _git(path, *args, check=False):
    rc, out, err = _git_res(path, *args)
    if check and rc != 0:
        raise RuntimeError(f"git {' '.join(args)} in {path}: {err}")
    return out if rc == 0 else ""


def _git_ok(path, *args):
    return _git_res(path, *args)[0] == 0


def trunk_workspace(ws):
    """Return a Workspace rooted at the trunk topdir (even when invoked from inside a lane or component worktree)."""
    tdir = getattr(ws, "trunk_topdir", None) or ws.topdir
    if (getattr(ws, "is_lane", False)
            or getattr(ws, "worktree", None) is not None
            or os.path.realpath(tdir) != os.path.realpath(ws.topdir)):
        return Workspace(start=tdir, topdir=tdir)
    return ws


def validate_lane_name(name):
    if not LANE_NAME_RE.match(name or ""):
        raise ValueError(
            f"invalid lane name '{name}': use lowercase letters, digits, '.', '_' or '-' (1..48 chars)"
        )


def lane_dir(trunk_topdir, name):
    return os.path.join(trunk_topdir, WORKTREES_DIR, name)


def load_lane(lpath):
    lf = os.path.join(lpath, LANE_FILE)
    if not os.path.isfile(lf):
        raise ValueError(f"lane metadata missing: {lf}")
    try:
        with open(lf, encoding="utf-8") as fh:
            doc = yaml.safe_load(fh)
    except (OSError, yaml.YAMLError) as exc:
        raise ValueError(f"invalid lane metadata {lf}: {exc}") from exc
    if not isinstance(doc, dict) or not doc:
        raise ValueError(f"empty or invalid lane metadata: {lf}")
    return doc


def save_lane(lpath, data):
    lf = os.path.join(lpath, LANE_FILE)
    content = "# Managed by `muon wt`; do not edit by hand.\n" + yaml.safe_dump(data, sort_keys=False)
    _atomic_write(lf, content)


def iter_lanes(trunk_topdir):
    """Yield (name, lane_path, lane_dict_or_None) for every directory under <trunk>/.worktrees/."""
    wroot = os.path.join(trunk_topdir, WORKTREES_DIR)
    if not os.path.isdir(wroot):
        return
    for entry in sorted(os.listdir(wroot)):
        if entry.startswith("."):
            continue
        p = os.path.join(wroot, entry)
        if not os.path.isdir(p) or os.path.islink(p):
            continue
        lf = os.path.join(p, LANE_FILE)
        data = None
        if os.path.isfile(lf):
            try:
                with open(lf, encoding="utf-8") as fh:
                    parsed = yaml.safe_load(fh)
                if isinstance(parsed, dict) and parsed:
                    data = parsed
            except (OSError, yaml.YAMLError):
                data = None
        yield entry, p, data


def _compute_ipc_dir(trunk_topdir, lane_name):
    """User- and workspace-scoped `/tmp` IPC directory keeping socket paths well under 107 bytes."""
    uid = os.getuid()
    ws_hash = hashlib.sha256(os.path.realpath(trunk_topdir).encode("utf-8")).hexdigest()[:6]
    if len(lane_name) <= 32:
        slug = lane_name
    else:
        nhash = hashlib.sha256(lane_name.encode("utf-8")).hexdigest()[:6]
        slug = f"{lane_name[:25]}-{nhash}"
    return f"/tmp/muon-{uid}-{ws_hash}-{slug}"


def _ensure_ipc_dir(ipc_dir):
    os.makedirs(ipc_dir, mode=0o700, exist_ok=True)
    try:
        os.chmod(ipc_dir, 0o700)
    except OSError:
        pass


def _is_unix_socket_active(path):
    """Return True if UNIX domain socket `path` has a live bound listener (SOCK_STREAM / SOCK_DGRAM / SOCK_SEQPACKET)."""
    for stype in (socket.SOCK_STREAM, socket.SOCK_DGRAM, getattr(socket, "SOCK_SEQPACKET", None)):
        if stype is None:
            continue
        with socket.socket(socket.AF_UNIX, stype) as s:
            s.settimeout(0.2)
            try:
                s.connect(path)
                return True
            except (ConnectionRefusedError, FileNotFoundError):
                return False
            except OSError as exc:
                if exc.errno != errno.EPROTOTYPE:
                    return True
    return True


def _active_ipc_sockets(ipc_dir):
    """Return relative names of UNIX domain sockets under `ipc_dir` that have a live listening process."""
    if not ipc_dir or not os.path.isdir(ipc_dir) or os.path.islink(ipc_dir):
        return []
    active = []
    for root, dirs, files in os.walk(ipc_dir, topdown=True, followlinks=False):
        dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(root, d))]
        for fname in sorted(files):
            p = os.path.join(root, fname)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if not stat.S_ISSOCK(st.st_mode):
                continue
            rel = os.path.relpath(p, ipc_dir)
            if _is_unix_socket_active(p):
                active.append(rel)
    return active


def _cleanup_ipc_dir(ipc_dir):
    if not ipc_dir:
        return
    ap = os.path.abspath(ipc_dir)
    if ap.startswith("/tmp/muon-") and not os.path.islink(ap) and os.path.isdir(ap):
        shutil.rmtree(ap, ignore_errors=True)


def _ensure_bench_symlink(trunk_topdir, lpath):
    """Symlink `<lane>/.muon/bench -> <trunk>/.muon/bench` when trunk has `.muon/bench`
    (never reads, copies, or modifies `credentials.env`)."""
    src = os.path.join(trunk_topdir, BENCH_DIR)
    dst = os.path.join(lpath, BENCH_DIR)
    if os.path.isdir(src) and not os.path.lexists(dst):
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        os.symlink(src, dst)


# ---------------------------------------------------------------- bench leases
def _current_user():
    try:
        return getpass.getuser()
    except Exception:
        return os.environ.get("USER") or "unknown"


def _load_bench_hosts(trunk_topdir):
    """Return {alias_or_key: canonical_name} from .muon/bench/bench.yml (never touches credentials.env)."""
    bf = os.path.join(trunk_topdir, BENCH_FILE)
    if not os.path.isfile(bf):
        return None
    with open(bf, encoding="utf-8") as fh:
        doc = yaml.safe_load(fh) or {}
    hosts = doc.get("hosts")
    if not isinstance(hosts, dict):
        return {}
    mapping = {}
    for key, info in hosts.items():
        if isinstance(info, list):
            for alias in info:
                if isinstance(alias, str) and alias:
                    mapping[alias] = alias
            continue
        if not isinstance(info, dict):
            continue
        canonical = str(info.get("ssh_alias") or key)
        mapping[str(key)] = canonical
        mapping[canonical] = canonical
    return mapping


def normalize_resource(trunk_topdir, raw):
    if not RESOURCE_RE.match(raw or ""):
        raise ValueError(f"invalid hardware resource '{raw}'")
    if raw.startswith("custom:"):
        if len(raw) <= len("custom:"):
            raise ValueError("custom hardware resource must be 'custom:<name>'")
        return raw
    host_map = _load_bench_hosts(trunk_topdir)
    if host_map is None:
        return raw
    base, sep, sub = raw.partition(":")
    if base not in host_map:
        known = ", ".join(sorted(set(host_map.values()))) or "(none)"
        raise ValueError(
            f"unknown bench host '{base}' (not in {BENCH_FILE}: {known}; "
            f"use one of those or 'custom:{raw}')"
        )
    if sep and not sub:
        raise ValueError(f"empty sub-lock in '{raw}' (expected '<host>:<sublock>')")
    return f"{host_map[base]}:{sub}" if sep else host_map[base]


def _resources_conflict(a, b):
    if a == b:
        return True
    a_base, a_sep, _ = a.partition(":")
    b_base, b_sep, _ = b.partition(":")
    if a.startswith("custom:") or b.startswith("custom:"):
        return a == b
    if a_base != b_base:
        return False
    # Whole-host lock conflicts with any sub-lock on the same host (e.g. jw-ok3568-dev vs jw-ok3568-dev:bsp).
    return (not a_sep) or (not b_sep)


def load_leases(trunk_topdir):
    lf = os.path.join(trunk_topdir, LEASES_FILE)
    if not os.path.isfile(lf):
        return {}
    try:
        with open(lf, encoding="utf-8") as fh:
            doc = yaml.safe_load(fh) or {}
    except (OSError, yaml.YAMLError):
        return {}
    leases = doc.get("leases") if isinstance(doc, dict) else None
    return dict(leases) if isinstance(leases, dict) else {}


def _save_leases(trunk_topdir, leases):
    bdir = os.path.join(trunk_topdir, BENCH_DIR)
    os.makedirs(bdir, exist_ok=True)
    lf = os.path.join(trunk_topdir, LEASES_FILE)
    content = (
        "# Active local bench hardware leases (managed by `muon wt`, git-ignored).\n"
        + yaml.safe_dump({"leases": leases}, sort_keys=False)
    )
    _atomic_write(lf, content, mode=stat.S_IRUSR | stat.S_IWUSR)


def acquire_leases(trunk_topdir, lane_name, raw_resources, note=""):
    if not raw_resources:
        return []
    with _wt_lock(trunk_topdir):
        normalized = []
        for r in raw_resources:
            n = normalize_resource(trunk_topdir, r)
            if n not in normalized:
                normalized.append(n)
        leases = load_leases(trunk_topdir)
        for req in normalized:
            for held_res, info in leases.items():
                holder = (info or {}).get("lane", "?")
                if holder != lane_name and _resources_conflict(req, held_res):
                    since = (info or {}).get("since", "?")
                    raise WorkspaceError(
                        f"hardware resource '{req}' conflicts with active lease '{held_res}' "
                        f"held by lane '{holder}' (since {since}); release with `muon wt release {holder}`"
                    )
        now = datetime.now().isoformat(timespec="seconds")
        user = _current_user()
        host = socket.gethostname()
        for req in normalized:
            leases[req] = {
                "lane": lane_name,
                "since": now,
                "user": user,
                "host": host,
                **({"note": note} if note else {}),
            }
        _save_leases(trunk_topdir, leases)
        lpath = lane_dir(trunk_topdir, lane_name)
        if os.path.isfile(os.path.join(lpath, LANE_FILE)):
            _ensure_bench_symlink(trunk_topdir, lpath)
            data = load_lane(lpath)
            cur = list(data.get("hw_leases") or [])
            for req in normalized:
                if req not in cur:
                    cur.append(req)
            data["hw_leases"] = cur
            _refresh_lane_files(lpath, data)
        return normalized


def release_leases(trunk_topdir, lane_name, raw_resources=None):
    with _wt_lock(trunk_topdir):
        leases = load_leases(trunk_topdir)
        targets = None
        if raw_resources:
            targets = {normalize_resource(trunk_topdir, r) for r in raw_resources}
        released = []
        for res in list(leases.keys()):
            holder = (leases[res] or {}).get("lane")
            if holder == lane_name and (targets is None or res in targets):
                released.append(res)
                del leases[res]
        _save_leases(trunk_topdir, leases)
        lpath = lane_dir(trunk_topdir, lane_name)
        if os.path.isfile(os.path.join(lpath, LANE_FILE)):
            data = load_lane(lpath)
            remaining = [r for r in (data.get("hw_leases") or []) if r not in released]
            data["hw_leases"] = remaining
            _refresh_lane_files(lpath, data)
        return released


# ---------------------------------------------------------------- ports & runtime files
def _port_bindable(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def _allocate_http_port(trunk_topdir):
    used = set()
    for _, _, data in iter_lanes(trunk_topdir):
        if data and data.get("http_port"):
            used.add(int(data["http_port"]))
    port = BASE_HTTP_PORT
    while port < BASE_HTTP_PORT + 1000:
        if port not in used and _port_bindable(port):
            return port
        port += 1
    raise RuntimeError("no free HTTP port found in range 18080..19079")


def _lane_data_root(lpath, data):
    cf = os.path.join(lpath, CONFIG_FILE)
    if os.path.isfile(cf):
        try:
            with open(cf, encoding="utf-8") as fh:
                cfg = yaml.safe_load(fh) or {}
            if isinstance(cfg, dict) and cfg.get("data_root"):
                return os.path.abspath(os.path.expanduser(str(cfg["data_root"])))
        except (OSError, yaml.YAMLError):
            pass
    td_golden = os.path.join(lpath, "testdata", "golden")
    if os.path.isdir(td_golden):
        return td_golden
    trunk = data.get("trunk")
    if trunk and os.path.isdir(os.path.join(trunk, "testdata", "golden")):
        return os.path.join(trunk, "testdata", "golden")
    return None


def env_vars_for_lane(lpath, data):
    ipc = data["ipc_dir"]
    port = str(data["http_port"])
    scratch = data["scratch_dir"]
    hw = ",".join(data.get("hw_leases") or []) or "none"
    env = {
        "MUON_LANE": data["name"],
        "MUON_LANE_DIR": lpath,
        "MUON_IPC_DIR": ipc,
        "MUON_HTTP_PORT": port,
        "MUON_GATEWAY_PORT": port,
        "MUON_GATEWAY_URL": f"http://127.0.0.1:{port}",
        "MUON_GATEWAY_CONFIG": os.path.join(lpath, LANE_GATEWAY_TOML),
        "MUON_SCRATCH_DIR": scratch,
        "MUON_DB_DIR": os.path.join(scratch, "db"),
        "MUON_WORK_DIR": os.path.join(scratch, "work"),
        "MUON_DAQ_OUTPUT_DIR": os.path.join(scratch, "daq"),
        "MUON_HW_LEASE": hw,
        "MUON_DAQ_CONTROL": f"ipc://{ipc}/muon-daq.control.ipc",
        "MUON_DAQ_STATE": f"ipc://{ipc}/muon-daq.state.ipc",
        "MUON_DAQ_DATA": f"ipc://{ipc}/muon-daq.data.ipc",
        "MUON_REPLAY_DATA": f"ipc://{ipc}/muon-daq.data.ipc",
        "MUON_REPLAY_CONTROL": f"ipc://{ipc}/muon-daq-replay.control.ipc",
        "MUON_REPLAY_STATE": f"ipc://{ipc}/muon-daq-replay.state.ipc",
        "MUON_PIPE_CONTROL": f"ipc://{ipc}/muon-pipe.control.ipc",
        "MUON_PIPE_STATE": f"ipc://{ipc}/muon-pipe.state.ipc",
        "MUON_STATION_CONTROL": f"ipc://{ipc}/muon-station.control.ipc",
        "MUON_STATION_STATE": f"ipc://{ipc}/muon-station.state.ipc",
        "MUON_CONFIG_CONTROL": f"ipc://{ipc}/muon-station.control.ipc",
        "MUON_TELEM_CONTROL": f"ipc://{ipc}/muon-telem.control.ipc",
        "MUON_WORKBENCH_REPLAY_CONTROL": f"ipc://{ipc}/muon-workbench-replay.control.ipc",
        "MUON_WORKBENCH_REPLAY_STATE": f"ipc://{ipc}/muon-workbench-replay.state.ipc",
    }
    droot = _lane_data_root(lpath, data)
    if droot:
        env["MUON_DATA_ROOT"] = droot
    return env


def format_env_exports(lpath, data):
    lines = [f"# Runtime isolation envelope for lane '{data['name']}' (source or eval `muon wt env {data['name']}`)"]
    for k, v in env_vars_for_lane(lpath, data).items():
        lines.append(f"export {k}={shlex.quote(str(v))}")
    lines.append('mkdir -p -m 700 "$MUON_IPC_DIR"')
    lines.append('mkdir -p "$MUON_SCRATCH_DIR/logs" "$MUON_DB_DIR" "$MUON_WORK_DIR" "$MUON_DAQ_OUTPUT_DIR"')
    return "\n".join(lines) + "\n"


def _gateway_template_path(lpath, data):
    pkg_tpl = os.path.normpath(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", "templates", "systemd", "gateway.toml")
    )
    for cand in (
        os.path.join(lpath, "platform", "templates", "systemd", "gateway.toml"),
        os.path.join(data.get("trunk") or "", "platform", "templates", "systemd", "gateway.toml"),
        pkg_tpl,
    ):
        if cand and os.path.isfile(cand):
            return cand
    raise WorkspaceError("canonical gateway.toml template missing under platform/templates/systemd/gateway.toml")


def _resolve_lane_web_root(lpath, data):
    lane_ui_web = os.path.join(lpath, "ui", "build", "dev", "web_dist")
    trunk = data.get("trunk") or ""
    trunk_ui_web = os.path.join(trunk, "ui", "build", "dev", "web_dist") if trunk else ""
    if "ui" in (data.get("writable_repos") or []) or os.path.isdir(lane_ui_web):
        return lane_ui_web
    if trunk_ui_web and os.path.isdir(trunk_ui_web):
        return trunk_ui_web
    if os.path.isdir(os.path.join(lpath, "ui")):
        return lane_ui_web
    return os.path.join(lpath, "gateway", "web")


def _resolve_lane_descriptor_path(lpath):
    for cand, check_fn in (
        (os.path.join(lpath, "contracts", "build", "dev", "contracts.d"), os.path.isdir),
        (
            os.path.join(
                lpath, "gateway", "build", "dev", "_deps", "contracts_stage", "share", "muon_contracts", "contracts.pb.bin"
            ),
            os.path.isfile,
        ),
    ):
        if check_fn(cand):
            return cand
    return None


def _render_gateway_toml(lpath, data):
    """Render <lane>/.muon/gateway.toml directly from platform/templates/systemd/gateway.toml (single source of truth)."""
    ipc = data["ipc_dir"].rstrip("/")
    port = int(data["http_port"])
    scratch = data["scratch_dir"].rstrip("/")
    web_root = _resolve_lane_web_root(lpath, data)
    desc = _resolve_lane_descriptor_path(lpath)
    with open(_gateway_template_path(lpath, data), encoding="utf-8") as fh:
        raw = fh.read()
    rendered = deploy.render_template(raw, {
        "@PREFIX@/share/muon_gateway/web": web_root,
        "@PREFIX@/share/muon_contracts/contracts.pb.bin": desc or "__AUTO_DISCOVER_DESCRIPTOR__",
        "@PREFIX@": lpath.rstrip("/"),
        "@DATA_DIR@": scratch,
        "@CONFIG_DIR@": os.path.join(lpath, ".muon"),
        "@RUNTIME_DIR@": ipc,
        "@USER@": os.environ.get("USER", "muon"),
    })
    if not desc:
        rendered = re.sub(
            r'(?m)^descriptor_file\s*=\s*"__AUTO_DISCOVER_DESCRIPTOR__"$',
            "# descriptor_file omitted: muon-gatewayd auto-discovers compiled-in contracts descriptors",
            rendered,
        )
    rendered = re.sub(r'(?m)^bind_host\s*=\s*"[^"]*"', 'bind_host = "127.0.0.1"', rendered)
    rendered = re.sub(r'(?m)^bind_port\s*=\s*\d+', f"bind_port = {port}", rendered)
    header = (
        f"# Pre-wired isolated muon-gatewayd config for lane '{data['name']}'\n"
        "# Rendered from platform/templates/systemd/gateway.toml (single source of truth).\n"
        "# Launch: ./gateway/build/dev/muon-gatewayd --config .muon/gateway.toml\n\n"
    )
    return header + rendered


def write_runtime_files(lpath, data):
    _atomic_write(os.path.join(lpath, LANE_ENV_FILE), format_env_exports(lpath, data))
    _atomic_write(os.path.join(lpath, LANE_GATEWAY_TOML), _render_gateway_toml(lpath, data))


def _refresh_lane_files(lpath, data):
    save_lane(lpath, data)
    write_runtime_files(lpath, data)
    if os.path.isfile(os.path.join(lpath, "platform", "repos", "workspace.repos")):
        agents.run(agents.build_plan(Workspace(start=lpath, topdir=lpath)), log=lambda *_: None)


# ---------------------------------------------------------------- [ro] hook & ignore
def _ensure_ro_hook_script(lpath, lane_name):
    hdir = os.path.join(lpath, RO_HOOKS_DIR)
    os.makedirs(hdir, exist_ok=True)
    hook = os.path.join(hdir, "pre-commit")
    script = (
        "#!/bin/sh\n"
        f"echo \"error: repository is read-only [ro] in lane '{lane_name}'; "
        f"promote with: muon wt add-repo {lane_name} <repo>\" >&2\n"
        "exit 1\n"
    )
    _atomic_write(hook, script, mode=0o755)
    return hdir


def _install_ro_hook(trunk_repo_dir, wt_repo_dir, hooks_dir):
    _git(trunk_repo_dir, "config", "extensions.worktreeConfig", "true", check=True)
    _git(wt_repo_dir, "config", "--worktree", "core.hooksPath", hooks_dir, check=True)


def _ensure_git_excludes(repo_dir, wanted_lines):
    excl = _git(repo_dir, "rev-parse", "--git-path", "info/exclude")
    if not excl:
        return
    if not os.path.isabs(excl):
        excl = os.path.join(repo_dir, excl)
    os.makedirs(os.path.dirname(excl), exist_ok=True)
    existing = open(excl, encoding="utf-8").read() if os.path.isfile(excl) else ""
    existing_lines = set(existing.splitlines())
    missing = [l for l in wanted_lines if l not in existing_lines]
    if missing:
        with open(excl, "a", encoding="utf-8") as fh:
            if existing and not existing.endswith("\n"):
                fh.write("\n")
            fh.write("\n".join(missing) + "\n")


def _ensure_agent_excludes(repo_dir, is_platform=False):
    """Ensure generated agent files are excluded in git info/exclude even if .gitignore wasn't committed."""
    wanted = [l for l in agents.GITIGNORE_LINES if not (is_platform and "/skills/" in l)]
    _ensure_git_excludes(repo_dir, wanted)


def _ensure_rw_testdata_golden(trunk_ws, lpath, data):
    """When `testdata` is [rw] (git worktree instead of directory symlink), auto-link `testdata/golden`
    to `<data_root>` and exclude `/golden` in info/exclude so relative golden paths keep working cleanly."""
    rec = ((data.get("repos") or {}).get("testdata")) or {}
    if rec.get("mode") != "rw":
        return
    td_dst = os.path.join(lpath, "testdata")
    if not os.path.isdir(td_dst) or os.path.islink(td_dst):
        return
    data_root, _ = trunk_ws.data_root
    if data_root and os.path.isdir(data_root):
        glink = os.path.join(td_dst, "golden")
        if not os.path.lexists(glink):
            os.symlink(data_root, glink)
        _ensure_git_excludes(td_dst, ["/golden"])


def _remove_ro_hook(wt_repo_dir):
    subprocess.run(
        ["git", "-C", wt_repo_dir, "config", "--worktree", "--unset", "core.hooksPath"],
        capture_output=True,
        text=True,
    )


def _ensure_trunk_ignore(trunk_topdir):
    ig = os.path.join(trunk_topdir, ".ignore")
    entry = f"{WORKTREES_DIR}/"
    existing = ""
    if os.path.isfile(ig):
        with open(ig, encoding="utf-8") as fh:
            existing = fh.read()
        if any(line.strip() in (WORKTREES_DIR, entry, f"/{WORKTREES_DIR}", f"/{entry}")
               for line in existing.splitlines()):
            return
    with open(ig, "a", encoding="utf-8") as fh:
        if existing and not existing.endswith("\n"):
            fh.write("\n")
        fh.write(f"# Ignore lane worktrees during root rg / search indexing (managed by muon wt)\n{entry}\n")


# ---------------------------------------------------------------- Option 1+ base resolution
def _product_repos(trunk_ws):
    return [r for r in trunk_ws.repos if not r.is_legacy and r.maturity != "support" and r.cloned]


def _is_symbolic_head_ref(ref):
    s = (ref or "").strip()
    return bool(SYMBOLIC_HEAD_RE.search(s))


def _reject_symbolic_head(ref, flag="--base"):
    if _is_symbolic_head_ref(ref):
        raise WorkspaceError(
            f"symbolic ref '{ref}' is not allowed for {flag}; "
            "omit --base to snapshot uniform trunk HEAD, or pass a concrete branch, tag, or commit SHA"
        )


def _parse_repo_bases(trunk_ws, repo_bases):
    if not repo_bases:
        return {}
    items = repo_bases.items() if isinstance(repo_bases, dict) else [
        s.split("=", 1) if "=" in str(s) else (str(s), "") for s in repo_bases
    ]
    parsed = {}
    for repo_key, ref in items:
        repo_key = repo_key.strip()
        ref = ref.strip()
        if not repo_key or not ref:
            raise ValueError(f"invalid --repo-base '{repo_key}={ref}' (expected `<repo>=<ref>`)")
        r = trunk_ws.get(repo_key)
        if r is None:
            raise ValueError(f"unknown repository in --repo-base: '{repo_key}'")
        if r.is_legacy:
            raise WorkspaceError(f"{r.path}: legacy repositories cannot be targeted by --repo-base")
        if not r.cloned:
            raise WorkspaceError(f"{r.path}: not cloned in trunk")
        if r.path in parsed:
            raise ValueError(f"duplicate --repo-base entry for '{r.path}'")
        _reject_symbolic_head(ref, flag="--repo-base")
        parsed[r.path] = ref
    return parsed


def _resolve_explicit_ref(repo, ref):
    sha = _git(repo.abspath, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    if not sha:
        raise WorkspaceError(f"{repo.path}: base ref '{ref}' not found")
    is_named = any(
        _git_ok(repo.abspath, "show-ref", "--verify", "--quiet", cand)
        for cand in (f"refs/heads/{ref}", f"refs/tags/{ref}", f"refs/remotes/{ref}")
    )
    return {"base_ref": ref if is_named else sha, "base_sha": sha}


def _resolve_base_commits(trunk_ws, target_repos, explicit_base=None, repo_bases=(), log=print):
    """Option 1+ ('Guarded Trunk HEAD'):
    - Without --base: require all cloned product repos in trunk (not overridden by --repo-base)
      to sit on one uniform named branch; warn if off-pin or dirty; snapshot committed HEAD per repo.
    - With --base / --repo-base: strictly resolve `<ref>^{commit}` per repo (forbidding symbolic HEAD/@).
    Returns {repo.path: {"base_ref": str, "base_sha": str}}.
    """
    overrides = _parse_repo_bases(trunk_ws, repo_bases)
    if explicit_base:
        _reject_symbolic_head(explicit_base, flag="--base")
    products = _product_repos(trunk_ws)
    override_repos = [trunk_ws.get(p) for p in overrides if trunk_ws.get(p) is not None]
    all_targets = list({r.path: r for r in [*products, *target_repos, *override_repos]}.values())

    if explicit_base:
        resolved = {}
        for r in all_targets:
            ref = overrides.get(r.path, explicit_base)
            resolved[r.path] = _resolve_explicit_ref(r, ref)
        return resolved

    resolved = {}
    for r in all_targets:
        if r.path in overrides:
            resolved[r.path] = _resolve_explicit_ref(r, overrides[r.path])

    rem_products = [r for r in products if r.path not in overrides]
    branches = {}
    detached = []
    for r in rem_products:
        b = _git(r.abspath, "branch", "--show-current")
        if not b:
            detached.append(r.path)
        else:
            branches[r.path] = b
    if detached:
        raise WorkspaceError(
            f"trunk has detached HEAD in {', '.join(detached)}; "
            "align trunk on a branch or pass `--base <ref>` / `--repo-base <repo>=<ref>`"
        )
    unique_branches = sorted(set(branches.values()))
    if len(unique_branches) > 1:
        summary = ", ".join(f"{p}={b}" for p, b in sorted(branches.items()))
        raise WorkspaceError(
            f"trunk product repositories are on mixed branches ({summary}); "
            "align trunk or pass explicit `--base <ref>` (with optional `--repo-base <repo>=<ref>`)"
        )
    uniform_branch = unique_branches[0] if unique_branches else "main"
    off_pin = [r.path for r in rem_products if r.version and branches.get(r.path) != r.version]
    if off_pin:
        pins = sorted({r.version for r in rem_products if r.version})
        log(f"note: branching from uniform trunk branch '{uniform_branch}' (manifest pin is '{'/'.join(pins)}')")

    rem_targets = [r for r in all_targets if r.path not in overrides]
    dirty = [r.path for r in rem_targets if _git(r.abspath, "status", "--porcelain")]
    if dirty:
        log(f"warning: trunk has uncommitted changes in {', '.join(dirty)}; worktrees snapshot committed HEAD only")

    for r in rem_targets:
        rb = _git(r.abspath, "branch", "--show-current") or uniform_branch
        sha = _git(r.abspath, "rev-parse", "HEAD", check=True)
        resolved[r.path] = {"base_ref": rb, "base_sha": sha}
    return resolved


def _checked_out_branches(repo_dir):
    """Return {branch_name: worktree_path} across all worktrees of `repo_dir`."""
    raw = _git(repo_dir, "worktree", "list", "--porcelain")
    out = {}
    cur_wt = None
    for line in raw.splitlines():
        if line.startswith("worktree "):
            cur_wt = line[len("worktree "):].strip()
        elif line.startswith("branch refs/heads/") and cur_wt:
            out[line[len("branch refs/heads/"):].strip()] = cur_wt
    return out


def _validate_branch_ref_format(branch):
    if not isinstance(branch, str) or not branch or branch.startswith("-") or _is_symbolic_head_ref(branch):
        raise WorkspaceError(f"invalid git branch name '{branch}'")
    res = subprocess.run(
        ["git", "check-ref-format", "--branch", branch],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0 or res.stdout.rstrip("\r\n") != branch:
        raise WorkspaceError(f"invalid git branch name '{branch}'")


def _validate_rw_branch(trunk_repo, branch, reuse_branch=False, allow_worktree=None):
    _validate_branch_ref_format(branch)
    if branch == "main":
        raise WorkspaceError("lane [rw] branch cannot be 'main' (trunk stays free to use 'main')")
    trunk_cur = _git(trunk_repo.abspath, "branch", "--show-current")
    if trunk_cur and branch == trunk_cur:
        raise WorkspaceError(
            f"{trunk_repo.path}: branch '{branch}' is currently checked out in trunk; choose another `--branch`"
        )
    in_use = _checked_out_branches(trunk_repo.abspath)
    if branch in in_use:
        holder = in_use[branch]
        if not allow_worktree or os.path.realpath(holder) != os.path.realpath(allow_worktree):
            raise WorkspaceError(
                f"{trunk_repo.path}: branch '{branch}' is already checked out in worktree {holder}"
            )
    exists = _git_ok(trunk_repo.abspath, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")
    if exists and not reuse_branch:
        raise WorkspaceError(
            f"{trunk_repo.path}: branch '{branch}' already exists; pass `--reuse-branch` or choose a new `--branch`"
        )
    return exists


def validate_branch_available(repos, branch_name):
    """Pre-validate `branch_name` across all target `repos` before switching any checkout."""
    _validate_branch_ref_format(branch_name)
    for r in repos:
        if r.is_legacy or not r.cloned:
            continue
        in_use = _checked_out_branches(r.abspath)
        if branch_name in in_use and os.path.realpath(in_use[branch_name]) != os.path.realpath(r.abspath):
            raise WorkspaceError(
                f"{r.path}: branch '{branch_name}' is already checked out in worktree {in_use[branch_name]}"
            )


def switch_lane_branch(ws, repos, branch_name, log=print):
    """Switch [rw] repositories inside a lane to `branch_name`, enforcing lane branch invariants and updating lane.yml."""
    tws = trunk_workspace(ws)
    with _wt_lock(tws.topdir):
        data = load_lane(ws.topdir)
        lname = data.get("name") or os.path.basename(ws.topdir)
        rw_paths = list(data.get("writable_repos") or [])
        if not rw_paths:
            raise WorkspaceError(
                f"lane '{lname}' has 0 [rw] repositories; promote a repository first with `muon wt add-repo {lname} <repo>`"
            )
        req_paths = [r.path for r in repos]
        if branch_name != data.get("branch") and set(req_paths) != set(rw_paths):
            raise WorkspaceError(
                f"lane '{lname}' maintains one shared task branch across all [rw] repositories "
                f"({', '.join(rw_paths)}); pass all [rw] repos: `muon branch {branch_name} {' '.join(rw_paths)}`"
            )
        existing_map = {}
        for r in repos:
            tr = tws.get(r.path)
            if tr is None or not tr.cloned:
                raise WorkspaceError(f"{r.path}: not cloned in trunk")
            existing_map[r.path] = _validate_rw_branch(tr, branch_name, reuse_branch=True, allow_worktree=r.abspath)

        for r in repos:
            cmd = ["switch", branch_name] if existing_map[r.path] else ["switch", "-c", branch_name]
            if subprocess.run(["git", "-C", r.abspath, *cmd]).returncode != 0:
                raise RuntimeError(f"{r.path}: 'git {' '.join(cmd)}' failed")
            log(f"{r.path}: on {branch_name}")

        if data.get("branch") != branch_name:
            data["branch"] = branch_name
            _refresh_lane_files(ws.topdir, data)


# ---------------------------------------------------------------- commands
def create(ws, name, repo_keys=(), branch=None, base=None, repo_bases=(), hw_resources=(), reuse_branch=False, log=print):
    tws = trunk_workspace(ws)
    validate_lane_name(name)
    if name in RESERVED_LEASE_HOLDERS:
        raise WorkspaceError(
            f"lane name '{name}' is reserved for non-worktree bench leases "
            f"({', '.join(sorted(RESERVED_LEASE_HOLDERS))})"
        )
    with _wt_lock(tws.topdir):
        lpath = lane_dir(tws.topdir, name)
        if os.path.exists(lpath):
            raise WorkspaceError(f"lane '{name}' already exists at {lpath}")

        rw_repos = tws.select(repo_keys) if repo_keys else []
        for r in rw_repos:
            if r.is_legacy:
                raise WorkspaceError(f"{r.path}: legacy repositories are strictly read-only and cannot be [rw]")
            if not r.cloned:
                raise WorkspaceError(f"{r.path}: not cloned in trunk (run `muon ws sync` first)")

        branch_name = branch or f"lane/{name}"
        existing_branches = {}
        for r in rw_repos:
            existing_branches[r.path] = _validate_rw_branch(r, branch_name, reuse_branch=reuse_branch)

        bases = _resolve_base_commits(tws, rw_repos, explicit_base=base, repo_bases=repo_bases, log=log)
        for res in hw_resources:
            normalize_resource(tws.topdir, res)

        port = _allocate_http_port(tws.topdir)
        ipc_dir = _compute_ipc_dir(tws.topdir, name)
        ipc_existed = os.path.exists(ipc_dir)
        td = tws.get("testdata")
        scratch_base = os.path.join(td.abspath, "scratch") if td and td.cloned else os.path.join(tws.topdir, ".scratch")
        scratch_dir = os.path.join(scratch_base, "lanes", name)
        scratch_existed = os.path.exists(scratch_dir)

        created_worktrees = []   # [(trunk_repo_abspath, wt_path)]
        created_branches = []    # [(trunk_repo_abspath, branch_name, expected_sha)]
        leased = []
        created_lpath = False
        try:
            if hw_resources:
                leased = acquire_leases(tws.topdir, name, hw_resources)
            os.makedirs(lpath, exist_ok=False)
            created_lpath = True
            hooks_dir = _ensure_ro_hook_script(lpath, name)
            rw_paths = {r.path for r in rw_repos}
            repo_records = {}

            for r in tws.repos:
                if not r.cloned:
                    continue
                dst = os.path.normpath(os.path.join(lpath, r.path))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                if r.path in rw_paths:
                    binfo = bases[r.path]
                    eff_base_sha = binfo["base_sha"]
                    if existing_branches[r.path]:
                        _git(r.abspath, "worktree", "add", dst, branch_name, check=True)
                        mb = _git(r.abspath, "merge-base", binfo["base_sha"], branch_name)
                        if mb:
                            eff_base_sha = mb
                    else:
                        _git(r.abspath, "worktree", "add", "-b", branch_name, dst, binfo["base_sha"], check=True)
                        created_branches.append((r.abspath, branch_name, binfo["base_sha"]))
                    created_worktrees.append((r.abspath, dst))
                    _ensure_agent_excludes(dst, is_platform=(r.path == "platform"))
                    repo_records[r.path] = {
                        "mode": "rw",
                        "base_ref": binfo["base_ref"],
                        "base_sha": eff_base_sha,
                    }
                elif not r.is_legacy and r.maturity != "support":
                    binfo = bases[r.path]
                    _git(r.abspath, "worktree", "add", "--detach", dst, binfo["base_sha"], check=True)
                    created_worktrees.append((r.abspath, dst))
                    _install_ro_hook(r.abspath, dst, hooks_dir)
                    _ensure_agent_excludes(dst, is_platform=(r.path == "platform"))
                    repo_records[r.path] = {
                        "mode": "ro",
                        "base_ref": binfo["base_ref"],
                        "pinned_sha": binfo["base_sha"],
                    }
                else:
                    os.symlink(r.abspath, dst)
                    repo_records[r.path] = {"mode": "symlink", "target": r.abspath}

            for sub in ("logs", "db", "work", "daq"):
                os.makedirs(os.path.join(scratch_dir, sub), exist_ok=True)
            _ensure_ipc_dir(ipc_dir)

            data_root, _ = tws.data_root
            wcfg = {"name": f"{os.path.basename(tws.topdir)}:{name}", "created": datetime.now().date().isoformat()}
            if data_root:
                wcfg["data_root"] = data_root
            wcfg_text = "# Lane workspace settings (managed by `muon wt`).\n" + yaml.safe_dump(wcfg, sort_keys=False)
            _atomic_write(os.path.join(lpath, CONFIG_FILE), wcfg_text)
            _ensure_bench_symlink(tws.topdir, lpath)

            lane_data = {
                "schema_version": 1,
                "name": name,
                "trunk": tws.topdir,
                "branch": branch_name,
                "created": datetime.now().isoformat(timespec="seconds"),
                "writable_repos": [r.path for r in rw_repos],
                "ipc_dir": ipc_dir,
                "http_port": port,
                "scratch_dir": scratch_dir,
                "hw_leases": leased,
                "repos": repo_records,
            }
            _ensure_rw_testdata_golden(tws, lpath, lane_data)
            _refresh_lane_files(lpath, lane_data)
            _ensure_trunk_ignore(tws.topdir)
        except Exception:
            if leased:
                release_leases(tws.topdir, name)
            if created_lpath and os.path.isdir(lpath):
                _unlink_lane_external_symlinks(tws, lpath)
            for trunk_repo_dir, wt_dst in reversed(created_worktrees):
                subprocess.run(["git", "-C", trunk_repo_dir, "worktree", "remove", "--force", wt_dst],
                               capture_output=True, text=True)
                subprocess.run(["git", "-C", trunk_repo_dir, "worktree", "prune"],
                               capture_output=True, text=True)
            for trunk_repo_dir, bname, expected_sha in reversed(created_branches):
                cur_sha = _git(trunk_repo_dir, "rev-parse", "--verify", "--quiet", f"refs/heads/{bname}")
                if cur_sha and cur_sha == expected_sha:
                    subprocess.run(["git", "-C", trunk_repo_dir, "branch", "-D", bname],
                                   capture_output=True, text=True)
            if not ipc_existed:
                _cleanup_ipc_dir(ipc_dir)
            if not scratch_existed and os.path.isdir(scratch_dir):
                shutil.rmtree(scratch_dir, ignore_errors=True)
            if created_lpath and os.path.isdir(lpath):
                _safe_remove_lane_tree(lpath)
            raise

    rw_label = ", ".join(r.path for r in rw_repos) or "(none - read-only lane)"
    log(f"lane '{name}' ready: {lpath}")
    log(f"  branch:  {branch_name}  rw: [{rw_label}]")
    log(f"  runtime: ipc={ipc_dir}  http=127.0.0.1:{port}  hw={','.join(leased) or 'none'}")
    log(f"  next:    cd {lpath} && agy")
    return lane_data


def add_repo(ws, lane_name, repo_key, use_trunk=False, reuse_branch=False, log=print):
    tws = trunk_workspace(ws)
    with _wt_lock(tws.topdir):
        lpath = lane_dir(tws.topdir, lane_name)
        data = load_lane(lpath)
        r = tws.get(repo_key)
        if r is None:
            raise ValueError(f"unknown repository: {repo_key}")
        if r.is_legacy:
            raise WorkspaceError(f"{r.path}: legacy repositories cannot be promoted to [rw]")
        if not r.cloned:
            raise WorkspaceError(f"{r.path}: not cloned in trunk")
        if r.path in (data.get("writable_repos") or []):
            log(f"{r.path}: already [rw] in lane '{lane_name}'")
            return data

        branch_name = data["branch"]
        exists = _validate_rw_branch(r, branch_name, reuse_branch=reuse_branch)
        dst = os.path.normpath(os.path.join(lpath, r.path))
        rec = (data.get("repos") or {}).get(r.path) or {}
        mode = rec.get("mode")

        if mode == "ro" and os.path.exists(dst) and not os.path.islink(dst):
            pinned = rec.get("pinned_sha") or _git(dst, "rev-parse", "HEAD")
            cur_head = _git(dst, "rev-parse", "HEAD")
            if not cur_head or cur_head != pinned:
                raise WorkspaceError(
                    f"{r.path}: [ro] worktree HEAD drifted ({(cur_head or '?')[:8]} != {(pinned or '?')[:8]}); "
                    f"reset with `git -C {dst} checkout --detach {pinned}` before add-repo"
                )
            if use_trunk:
                if _git(dst, "status", "--porcelain"):
                    raise WorkspaceError(f"{r.path}: clean uncommitted changes before `add-repo --trunk`")
                base_sha = _git(r.abspath, "rev-parse", "HEAD", check=True)
                base_ref = _git(r.abspath, "branch", "--show-current") or base_sha
            else:
                base_ref = rec.get("base_ref") or pinned
                base_sha = pinned
            if exists:
                if _git(dst, "status", "--porcelain"):
                    raise WorkspaceError(f"{r.path}: clean uncommitted changes before attaching existing branch '{branch_name}'")
                _git(dst, "checkout", branch_name, check=True)
                mb = _git(r.abspath, "merge-base", base_sha, branch_name)
                if mb:
                    base_sha = mb
            elif use_trunk and base_sha != cur_head:
                _git(dst, "checkout", "-b", branch_name, base_sha, check=True)
            else:
                # Preserves any working-tree edits made in dst at pinned_sha!
                _git(dst, "checkout", "-b", branch_name, check=True)
            _remove_ro_hook(dst)
            _ensure_agent_excludes(dst, is_platform=(r.path == "platform"))
        else:
            # Symlinked support repo (e.g. testdata, study) or missing directory
            prev_link = None
            if os.path.islink(dst):
                prev_link = os.readlink(dst)
                os.unlink(dst)
            elif os.path.exists(dst):
                raise WorkspaceError(f"{r.path}: unexpected non-symlink path at {dst}")
            base_sha = _git(r.abspath, "rev-parse", "HEAD", check=True)
            base_ref = _git(r.abspath, "branch", "--show-current") or base_sha
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            try:
                if exists:
                    _git(r.abspath, "worktree", "add", dst, branch_name, check=True)
                    mb = _git(r.abspath, "merge-base", base_sha, branch_name)
                    if mb:
                        base_sha = mb
                else:
                    _git(r.abspath, "worktree", "add", "-b", branch_name, dst, base_sha, check=True)
            except Exception:
                if prev_link is not None and not os.path.lexists(dst):
                    os.symlink(prev_link, dst)
                raise
            _ensure_agent_excludes(dst, is_platform=(r.path == "platform"))

        data.setdefault("writable_repos", []).append(r.path)
        data.setdefault("repos", {})[r.path] = {"mode": "rw", "base_ref": base_ref, "base_sha": base_sha}
        _ensure_rw_testdata_golden(tws, lpath, data)
        _ensure_bench_symlink(tws.topdir, lpath)
        _refresh_lane_files(lpath, data)
        log(f"promoted {r.path} -> [rw] on branch '{branch_name}' (base {base_sha[:8]})")
        return data


def sync_ro(ws, lane_name, base=None, repo_bases=(), log=print):
    tws = trunk_workspace(ws)
    with _wt_lock(tws.topdir):
        lpath = lane_dir(tws.topdir, lane_name)
        data = load_lane(lpath)
        ro_violations = check_ro_integrity(lpath, data)
        blocking = [msg for msg in ro_violations if "dirty" in msg or "failed" in msg]
        if blocking:
            raise WorkspaceError(
                "cannot sync-ro while [ro] worktrees are dirty or broken:\n  " + "\n  ".join(blocking)
            )
        bases = _resolve_base_commits(tws, [], explicit_base=base, repo_bases=repo_bases, log=log)
        hooks_dir = _ensure_ro_hook_script(lpath, lane_name)
        repos_map = data.setdefault("repos", {})
        updated = []

        for rpath, rec in list(repos_map.items()):
            if (rec or {}).get("mode") != "ro" or rpath not in bases:
                continue
            dst = os.path.normpath(os.path.join(lpath, rpath))
            tr = tws.get(rpath)
            binfo = bases[rpath]
            old_sha = rec.get("pinned_sha", "")
            if not os.path.isdir(dst) and tr and tr.cloned:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                _git(tr.abspath, "worktree", "add", "--detach", dst, binfo["base_sha"], check=True)
                _install_ro_hook(tr.abspath, dst, hooks_dir)
                _ensure_agent_excludes(dst, is_platform=(rpath == "platform"))
                updated.append(f"{rpath} (materialized @ {binfo['base_sha'][:8]})")
            elif old_sha != binfo["base_sha"] or _git(dst, "rev-parse", "HEAD") != binfo["base_sha"]:
                _git(dst, "checkout", "--detach", binfo["base_sha"], check=True)
                if tr and tr.cloned:
                    _install_ro_hook(tr.abspath, dst, hooks_dir)
                _ensure_agent_excludes(dst, is_platform=(rpath == "platform"))
                updated.append(f"{rpath} ({old_sha[:8] or '?'} -> {binfo['base_sha'][:8]})")
            rec["base_ref"] = binfo["base_ref"]
            rec["pinned_sha"] = binfo["base_sha"]

        # Materialize any new product/support/legacy repositories added on trunk after lane creation
        for r in tws.repos:
            if not r.cloned:
                continue
            dst = os.path.normpath(os.path.join(lpath, r.path))
            if r.path in repos_map:
                if (repos_map[r.path] or {}).get("mode") == "symlink" and not os.path.lexists(dst):
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    os.symlink(r.abspath, dst)
                    updated.append(f"{r.path} (restored symlink)")
                continue
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if not r.is_legacy and r.maturity != "support":
                binfo = bases[r.path]
                _git(r.abspath, "worktree", "add", "--detach", dst, binfo["base_sha"], check=True)
                _install_ro_hook(r.abspath, dst, hooks_dir)
                _ensure_agent_excludes(dst, is_platform=(r.path == "platform"))
                repos_map[r.path] = {
                    "mode": "ro",
                    "base_ref": binfo["base_ref"],
                    "pinned_sha": binfo["base_sha"],
                }
                updated.append(f"{r.path} (new [ro] @ {binfo['base_sha'][:8]})")
            else:
                if not os.path.lexists(dst):
                    os.symlink(r.abspath, dst)
                repos_map[r.path] = {"mode": "symlink", "target": r.abspath}
                updated.append(f"{r.path} (new symlink)")

        _ensure_bench_symlink(tws.topdir, lpath)
        _ensure_rw_testdata_golden(tws, lpath, data)
        _refresh_lane_files(lpath, data)
        log(f"lane '{lane_name}' [ro] pins synchronized: {', '.join(updated) or 'already up to date'}")
        return data


def check_ro_integrity(lpath, data):
    """Return a list of human-readable violation strings for any dirty, drifted, or broken [ro] worktree."""
    lane_name = data.get("name", os.path.basename(lpath))
    issues = []
    for rpath, rec in sorted((data.get("repos") or {}).items()):
        if (rec or {}).get("mode") != "ro":
            continue
        dst = os.path.normpath(os.path.join(lpath, rpath))
        if not os.path.isdir(dst) or os.path.islink(dst):
            issues.append(f"{rpath}: [ro] worktree missing at {dst}")
            continue
        pinned = rec.get("pinned_sha", "")
        rc_hd, head, err_hd = _git_res(dst, "rev-parse", "--verify", "HEAD")
        if rc_hd != 0 or not head:
            issues.append(
                f"{rpath}: [ro] git rev-parse failed ({err_hd or 'broken worktree pointer'}); "
                "run `git worktree repair` or pass `--force`"
            )
            continue
        if not pinned:
            issues.append(f"{rpath}: [ro] missing pinned_sha in {LANE_FILE}")
        elif head != pinned:
            issues.append(
                f"{rpath}: [ro] HEAD drifted ({head[:8]} != pinned {pinned[:8]}); "
                f"reset with `git -C {dst} checkout --detach {pinned}` or advance pins with `muon wt sync-ro {lane_name}`"
            )
        rc_st, dirty, err_st = _git_res(dst, "status", "--porcelain")
        if rc_st != 0:
            issues.append(
                f"{rpath}: [ro] git status failed ({err_st or 'broken worktree'}); "
                "run `git worktree repair` or pass `--force`"
            )
        elif dirty:
            n = len(dirty.splitlines())
            issues.append(
                f"{rpath}: [ro] worktree has {n} dirty file(s); "
                f"promote with `muon wt add-repo {lane_name} {rpath}` or revert (`git -C {dst} checkout -- .`)"
            )
    return issues


def _active_git_sequencer(repo_dir):
    for marker in ("rebase-merge", "rebase-apply", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_LOG"):
        gp = _git(repo_dir, "rev-parse", "--git-path", marker)
        if not gp:
            continue
        full = gp if os.path.isabs(gp) else os.path.join(repo_dir, gp)
        if os.path.lexists(full):
            return marker
    return None


def _resolve_trunk_target_sha(trunk_ws, rpath, base_ref, base_sha, exclude_branches=()):
    """Resolve `base_ref` in trunk to a concrete 40-hex commit SHA (never symbolic HEAD/@ or the lane's own branch),
    falling back to `base_sha`."""
    trunk_repo = trunk_ws.get(rpath) if trunk_ws else None
    if (trunk_repo and trunk_repo.cloned and base_ref
            and not _is_symbolic_head_ref(base_ref)
            and base_ref not in exclude_branches):
        for cand in (f"refs/heads/{base_ref}", f"refs/tags/{base_ref}", f"refs/remotes/{base_ref}", f"{base_ref}^{{commit}}"):
            sha = _git(trunk_repo.abspath, "rev-parse", "--verify", "--quiet", cand)
            if sha:
                return sha
    if base_sha and not _is_symbolic_head_ref(base_sha):
        return base_sha
    return None


def _rw_repo_summary(trunk_ws, lpath, rpath, rec, lane_branch=None):
    dst = os.path.normpath(os.path.join(lpath, rpath))
    if not os.path.isdir(dst) or os.path.islink(dst):
        return {
            "repo": rpath,
            "missing": True,
            "git_error": "unexpected symlink" if os.path.islink(dst) else "worktree missing",
            "dirty": 0,
            "ahead": 0,
            "state": "missing",
        }
    rc_st, st_out, err_st = _git_res(dst, "status", "--porcelain")
    rc_hd, head, err_hd = _git_res(dst, "rev-parse", "--verify", "HEAD")
    if rc_st != 0 or rc_hd != 0 or not head:
        return {
            "repo": rpath,
            "missing": False,
            "git_error": err_st or err_hd or "git inspection failed",
            "dirty": 0,
            "ahead": 0,
            "state": "git-error",
        }
    dirty = len(st_out.splitlines())
    cur_branch = _git(dst, "branch", "--show-current")
    sequencer = _active_git_sequencer(dst)
    branch_sha = (
        _git(dst, "rev-parse", "--verify", "--quiet", f"refs/heads/{lane_branch}")
        if lane_branch else ""
    )
    base_sha = rec.get("base_sha", "")
    base_ref = rec.get("base_ref", "")
    exclude = {b for b in (lane_branch, cur_branch) if b}
    target_sha = _resolve_trunk_target_sha(trunk_ws, rpath, base_ref, base_sha, exclude_branches=exclude)
    label_ref = (
        base_ref
        if (base_ref and not _is_symbolic_head_ref(base_ref) and base_ref not in exclude and len(base_ref) != 40)
        else (base_sha[:8] if base_sha else "?")
    )

    ahead = 0
    merged = False
    git_error = None
    at_base = bool(base_sha and head == base_sha and (not branch_sha or branch_sha == base_sha) and not sequencer)
    if at_base:
        state = "at base"
    elif target_sha:
        tips = [head]
        if branch_sha and branch_sha != head:
            tips.append(branch_sha)
        counts = []
        for tip in tips:
            rc_cnt, cnt, err_cnt = _git_res(dst, "rev-list", "--count", f"{target_sha}..{tip}")
            if rc_cnt != 0 or not cnt.isdigit():
                git_error = err_cnt or f"git rev-list {target_sha}..{tip} failed"
                break
            counts.append(int(cnt))
        if git_error:
            state = "git-error"
        else:
            ahead = max(counts) if counts else 0
            if ahead == 0:
                merged = True
                state = f"merged->{label_ref}"
            else:
                state = f"{ahead} ahead"
    else:
        git_error = "missing base_ref/base_sha in lane.yml"
        state = "unknown"

    branch_mismatch = None
    if lane_branch and cur_branch != lane_branch:
        branch_mismatch = cur_branch or "detached"
        state = f"{state} [{'detached' if not cur_branch else f'on {cur_branch}'}]"
    if sequencer:
        state = f"{state} [{sequencer}]"
    return {
        "repo": rpath,
        "missing": False,
        "git_error": git_error,
        "sequencer": sequencer,
        "branch_mismatch": branch_mismatch,
        "dirty": dirty,
        "ahead": ahead,
        "merged": merged,
        "at_base": at_base,
        "state": state,
    }


def summarize_lanes(ws):
    tws = trunk_workspace(ws)
    leases = load_leases(tws.topdir)
    by_lane_leases = {}
    for res, info in sorted(leases.items()):
        holder = (info or {}).get("lane", "?")
        by_lane_leases.setdefault(holder, []).append(res)

    rows = []
    seen = set()
    for name, lpath, data in iter_lanes(tws.topdir):
        seen.add(name)
        if not data or not isinstance(data.get("repos"), dict):
            rows.append({
                "name": name, "path": lpath, "broken": True, "branch": "?",
                "rw": [], "state": "BROKEN (missing or invalid lane.yml)", "port": "-", "hw": by_lane_leases.get(name, []),
            })
            continue
        rw = list(data.get("writable_repos") or [])
        rw_stats = [
            _rw_repo_summary(tws, lpath, rp, (data.get("repos") or {}).get(rp) or {}, lane_branch=data.get("branch"))
            for rp in rw
        ]
        ro_issues = check_ro_integrity(lpath, data)
        rw_broken = any(s.get("missing") or s.get("git_error") for s in rw_stats)
        total_dirty = sum(s["dirty"] for s in rw_stats)
        parts = []
        if total_dirty:
            parts.append(f"{total_dirty} dirty")
        else:
            parts.append("clean")
        if rw_stats:
            states = sorted({s["state"] for s in rw_stats})
            parts.append("/".join(states))
        else:
            parts.append("read-only")
        if ro_issues:
            parts.append("RO-DIRTY!")
        if rw_broken:
            parts.append("GIT-ERROR!")
        hw = sorted(set((data.get("hw_leases") or []) + by_lane_leases.get(name, [])))
        rows.append({
            "name": name,
            "path": lpath,
            "broken": rw_broken,
            "branch": data.get("branch", "-"),
            "rw": rw,
            "rw_stats": rw_stats,
            "ro_issues": ro_issues,
            "state": ", ".join(parts),
            "port": data.get("http_port", "-"),
            "ipc_dir": data.get("ipc_dir", "-"),
            "hw": hw,
        })
    # Orphan leases whose lane directory no longer exists (reserved non-worktree holders are valid)
    for holder, res_list in sorted(by_lane_leases.items()):
        if holder not in seen and holder not in RESERVED_LEASE_HOLDERS:
            rows.append({
                "name": holder, "path": "-", "broken": True, "branch": "-",
                "rw": [], "state": "ORPHAN-LEASE (lane dir removed)", "port": "-", "hw": res_list,
            })
    return rows


def format_leases_table(leases, header=True):
    if not leases:
        return ""
    lines = []
    if header:
        lines.append("bench leases (.muon/bench/leases.yml):")
    for res in sorted(leases.keys()):
        info = leases[res] or {}
        holder = info.get("lane", "?")
        since = info.get("since", "?")
        note = info.get("note", "")
        note_txt = f"  note={note}" if note else ""
        lines.append(f"  {res:28} holder={holder:16} since={since}{note_txt}")
    return "\n".join(lines)


def format_lanes_table(rows, header=True, leases=None):
    parts = []
    if not rows:
        parts.append("no active lanes (.worktrees/)")
    else:
        lines = []
        if header:
            lines.append("lanes (.worktrees/):")
        for r in rows:
            rw_txt = ",".join(r["rw"]) if r["rw"] else "-"
            hw_txt = ",".join(r["hw"]) if r["hw"] else "-"
            lines.append(
                f"  {r['name']:16} branch={r['branch']:22} rw=[{rw_txt}]  ({r['state']})  port={r['port']}  hw={hw_txt}"
            )
        parts.append("\n".join(lines))
    if leases:
        parts.append(format_leases_table(leases, header=header))
    return "\n".join(parts)


def _unlink_lane_external_symlinks(tws, lpath, repos_map=None):
    """Unlink lane-managed external directory symlinks (`.muon/bench`, `testdata/golden`, symlinked support/legacy repos)
    without touching tracked symlinks inside git worktrees (such as `platform/.claude/skills`)."""
    for ext_link in (
        os.path.join(lpath, BENCH_DIR),
        os.path.join(lpath, "testdata", "golden"),
    ):
        if os.path.islink(ext_link):
            os.unlink(ext_link)
    rel_paths = set(r.path for r in tws.repos)
    if isinstance(repos_map, dict):
        rel_paths.update(repos_map.keys())
    for rpath in sorted(rel_paths):
        dst = os.path.normpath(os.path.join(lpath, rpath))
        if os.path.islink(dst):
            os.unlink(dst)


def _unlink_symlinks_in_tree(lpath):
    """Unlink every symlink inside `lpath` without traversing symlink targets."""
    if not os.path.isdir(lpath) or os.path.islink(lpath):
        return
    for root, dirs, files in os.walk(lpath, topdown=True, followlinks=False):
        for d in list(dirs):
            p = os.path.join(root, d)
            if os.path.islink(p):
                os.unlink(p)
                dirs.remove(d)
        for f in files:
            p = os.path.join(root, f)
            if os.path.islink(p):
                os.unlink(p)


def _safe_remove_lane_tree(lpath):
    """Unlink all symlinks inside `lpath` first so symlink targets (testdata/golden, .muon/bench, legacy) are never traversed."""
    real_lane = os.path.realpath(lpath)
    _unlink_symlinks_in_tree(lpath)
    if os.path.islink(lpath):
        os.unlink(lpath)
    elif os.path.isdir(lpath) and os.path.realpath(lpath) == real_lane:
        shutil.rmtree(lpath)


def _find_unaccounted_worktrees(tws, lpath, repos_map):
    """Return paths of any unaccounted worktrees, directories, or user files inside `lpath` outside `lane.yml`
    and tool-generated lane/agent files."""
    accounted_repos = {os.path.normpath(rp) for rp in (repos_map or {})}
    repo_containers = set()
    for rp in accounted_repos:
        parent = os.path.dirname(rp)
        while parent and parent != ".":
            repo_containers.add(parent)
            parent = os.path.dirname(parent)

    managed_root_files = {"AGENTS.md", "CLAUDE.md", "GEMINI.md", "opencode.json"}
    managed_claude_files = {"settings.local.json", ".muon-adapter.json"}
    managed_agent_dirs = {".agents", os.path.join(".agents", "skills"), ".claude", os.path.join(".claude", "skills")}
    skill_dirs = {os.path.join(".agents", "skills"), os.path.join(".claude", "skills")}

    unaccounted = set()
    for r in tws.repos:
        nrp = os.path.normpath(r.path)
        dst = os.path.join(lpath, nrp)
        if os.path.exists(dst) and not os.path.islink(dst) and nrp not in accounted_repos:
            unaccounted.add(nrp)

    for root, dirs, files in os.walk(lpath, topdown=True, followlinks=False):
        rel_root = os.path.normpath(os.path.relpath(root, lpath))
        for d in list(dirs):
            p = os.path.join(root, d)
            rel = d if rel_root == "." else os.path.normpath(os.path.join(rel_root, d))
            if rel in accounted_repos:
                dirs.remove(d)
            elif rel_root == "." and d in (".muon", ".legacy-build") and not os.path.islink(p):
                dirs.remove(d)
            elif rel_root in skill_dirs and d.startswith(agents.SKILL_PREFIX) and os.path.islink(p):
                dirs.remove(d)
            elif (rel in repo_containers or rel in managed_agent_dirs) and not os.path.islink(p):
                continue
            else:
                unaccounted.add(rel)
                dirs.remove(d)
        for f in files:
            p = os.path.join(root, f)
            rel = f if rel_root == "." else os.path.normpath(os.path.join(rel_root, f))
            if rel in accounted_repos and os.path.islink(p):
                continue
            if rel_root == "." and f in managed_root_files and not os.path.islink(p):
                continue
            if rel_root == ".claude" and f in managed_claude_files and not os.path.islink(p):
                continue
            if rel_root in skill_dirs and f.startswith(agents.SKILL_PREFIX) and os.path.islink(p):
                continue
            unaccounted.add(rel)
    return sorted(unaccounted)


def remove(ws, name, force=False, log=print):
    tws = trunk_workspace(ws)
    validate_lane_name(name)
    lpath = lane_dir(tws.topdir, name)
    for start_p, lane_p in (
        (os.path.abspath(ws.start), os.path.abspath(lpath)),
        (os.path.realpath(ws.start), os.path.realpath(lpath)),
    ):
        if os.path.commonpath([start_p, lane_p]) == lane_p:
            raise WorkspaceError(
                f"cannot remove lane '{name}' while current working directory is inside it; `cd {tws.topdir}` first"
            )

    with _wt_lock(tws.topdir):
        if not os.path.lexists(lpath):
            released = release_leases(tws.topdir, name)
            _cleanup_ipc_dir(_compute_ipc_dir(tws.topdir, name))
            if released:
                log(f"released orphan lease(s) for '{name}': {', '.join(released)}")
                return
            raise WorkspaceError(f"lane '{name}' does not exist")

        data = None
        lane_err = None
        try:
            data = load_lane(lpath)
        except ValueError as exc:
            lane_err = str(exc)

        repos_map = data.get("repos") if (isinstance(data, dict) and isinstance(data.get("repos"), dict)) else None
        if not force:
            if data is None or repos_map is None:
                raise WorkspaceError(
                    f"refusing to remove broken lane '{name}' ({lane_err or f'missing or invalid {LANE_FILE}'}); "
                    "inspect the directory and pass `--force` to remove"
                )
            blockers = []
            active_socks = _active_ipc_sockets(data.get("ipc_dir"))
            if active_socks:
                blockers.append(
                    f"active daemon socket(s) listening in {data.get('ipc_dir')}: {', '.join(active_socks)} "
                    "(stop lane daemons first or pass `--force`)"
                )
            for upath in _find_unaccounted_worktrees(tws, lpath, repos_map):
                blockers.append(f"{upath}: unaccounted file or directory on disk is not recorded in {LANE_FILE}")

            rw_set = list(dict.fromkeys(
                list(data.get("writable_repos") or [])
                + [rp for rp, rc in repos_map.items() if (rc or {}).get("mode") == "rw"]
            ))
            for rp in rw_set:
                st = _rw_repo_summary(tws, lpath, rp, repos_map.get(rp) or {}, lane_branch=data.get("branch"))
                if st.get("missing"):
                    blockers.append(f"{rp}: [rw] worktree missing or invalid ({st.get('git_error', 'missing')})")
                elif st.get("git_error"):
                    blockers.append(
                        f"{rp}: git inspection failed ({st['git_error']}); run `git worktree repair` or pass `--force`"
                    )
                else:
                    if st.get("sequencer"):
                        blockers.append(f"{rp}: in-progress git operation ({st['sequencer']}) in worktree")
                    if st["dirty"]:
                        blockers.append(f"{rp}: {st['dirty']} uncommitted change(s)")
                    if st.get("ahead", 0) > 0:
                        blockers.append(f"{rp}: {st['ahead']} unmerged commit(s) on '{data.get('branch')}'")
                    if st.get("state", "").startswith("unknown"):
                        blockers.append(f"{rp}: cannot verify merge status against base")

            for issue in check_ro_integrity(lpath, data):
                blockers.append(issue)

            if blockers:
                raise WorkspaceError(
                    f"refusing to remove lane '{name}' (pass `--force` to discard worktree state; git branches are always kept):\n  "
                    + "\n  ".join(blockers)
                )

        data = data if isinstance(data, dict) else {}
        released = release_leases(tws.topdir, name)

        # Unlink lane-managed external symlinks (.muon/bench, testdata/golden, legacy/*, support links)
        # BEFORE git worktree remove, while preserving tracked symlinks inside git worktrees (e.g. platform/.claude/skills).
        _unlink_lane_external_symlinks(tws, lpath, repos_map=repos_map)

        # Remove git worktrees cleanly (branches are NEVER deleted per AGENTS.md).
        known_wt_repos = {r.path: r.abspath for r in tws.repos if r.cloned}
        if isinstance(repos_map, dict):
            for rp in repos_map:
                cand_trunk = os.path.normpath(os.path.join(tws.topdir, rp))
                if rp not in known_wt_repos and os.path.exists(os.path.join(cand_trunk, ".git")):
                    known_wt_repos[rp] = cand_trunk
        for rpath, trunk_repo_abspath in sorted(known_wt_repos.items()):
            dst = os.path.normpath(os.path.join(lpath, rpath))
            if os.path.isdir(dst) and not os.path.islink(dst):
                if force:
                    _git(trunk_repo_abspath, "worktree", "remove", "--force", dst)
                elif not _git_ok(trunk_repo_abspath, "worktree", "remove", dst):
                    # Re-verify git status is 0-exit and completely clean (meaning only git-ignored artifacts like build/ or .venv/ remain).
                    rc_st, st_out, err_st = _git_res(dst, "status", "--porcelain")
                    if rc_st != 0 or st_out != "":
                        raise WorkspaceError(
                            f"{rpath}: refusing to force-remove worktree ({err_st or 'uncommitted changes detected'}); pass `--force`"
                        )
                    if not _git_ok(trunk_repo_abspath, "worktree", "remove", "--force", dst):
                        raise WorkspaceError(f"{rpath}: `git worktree remove` failed; pass `--force`")
                _git(trunk_repo_abspath, "worktree", "prune")

        _safe_remove_lane_tree(lpath)
        _cleanup_ipc_dir(data.get("ipc_dir") or _compute_ipc_dir(tws.topdir, name))

    scratch = data.get("scratch_dir")
    branch_note = f" (git branch '{data['branch']}' preserved)" if data.get("writable_repos") and data.get("branch") else ""
    log(f"removed lane '{name}'{branch_note}")
    if released:
        log(f"  released hardware lease(s): {', '.join(released)}")
    if scratch and os.path.isdir(scratch):
        log(f"  scratch outputs preserved at: {scratch}")
