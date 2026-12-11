"""Multi-session & /swarm lane worktrees (.worktrees/<lane>/) and bench hardware leases.

A lane is an opt-in, self-contained workspace view under `<trunk>/.worktrees/<lane>/`:
  - [rw] repositories: branched `git worktree` checkouts (never `main` or trunk's active branch)
  - [ro] product repositories: detached-HEAD `git worktree` checkouts at a coherent snapshot,
    guarded by a per-worktree refusing `pre-commit` hook and `muon verify` / `muon doctor` checks
  - support (`testdata`, `study`, unless [rw]) & `legacy/*`: symlinks to trunk (zero 85 GB copy)
  - `.muon/lane.yml`, `.muon/lane.env`, `.muon/gateway.toml`: isolated IPC dir, HTTP port, scratch
  - `<trunk>/.muon/bench/leases.yml`: exclusive hardware leases validated against `bench.yml`
"""

from datetime import datetime
import os
import re
import shlex
import shutil
import socket
import stat
import subprocess
import yaml

from . import agents, deploy
from .workspace import CONFIG_FILE, LANE_FILE, Workspace, WorkspaceError

WORKTREES_DIR = ".worktrees"
LANE_ENV_FILE = os.path.join(".muon", "lane.env")
LANE_GATEWAY_TOML = os.path.join(".muon", "gateway.toml")
RO_HOOKS_DIR = os.path.join(".muon", "ro-hooks")
BENCH_DIR = os.path.join(".muon", "bench")
BENCH_FILE = os.path.join(BENCH_DIR, "bench.yml")
LEASES_FILE = os.path.join(BENCH_DIR, "leases.yml")
BASE_HTTP_PORT = 18080

LANE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,47}$")
RESOURCE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")


def _git(path, *args, check=False):
    r = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} in {path}: {(r.stderr or r.stdout).strip()}")
    return r.stdout.strip() if r.returncode == 0 else ""


def _git_ok(path, *args):
    return subprocess.run(["git", "-C", path, *args], capture_output=True, text=True).returncode == 0


def trunk_workspace(ws):
    """Return a Workspace rooted at the trunk topdir (even when invoked from inside a lane or component worktree)."""
    tdir = getattr(ws, "trunk_topdir", None) or ws.topdir
    if getattr(ws, "worktree", None) is not None or os.path.realpath(tdir) != os.path.realpath(ws.topdir):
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
    with open(lf, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def save_lane(lpath, data):
    lf = os.path.join(lpath, LANE_FILE)
    os.makedirs(os.path.dirname(lf), exist_ok=True)
    with open(lf, "w", encoding="utf-8") as fh:
        fh.write("# Managed by `muon wt`; do not edit by hand.\n")
        yaml.safe_dump(data, fh, sort_keys=False)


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
                    data = yaml.safe_load(fh) or {}
            except OSError:
                data = None
        yield entry, p, data


# ---------------------------------------------------------------- bench leases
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
        info = info or {}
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
    with open(lf, encoding="utf-8") as fh:
        doc = yaml.safe_load(fh) or {}
    leases = doc.get("leases")
    return dict(leases) if isinstance(leases, dict) else {}


def _save_leases(trunk_topdir, leases):
    bdir = os.path.join(trunk_topdir, BENCH_DIR)
    os.makedirs(bdir, exist_ok=True)
    lf = os.path.join(trunk_topdir, LEASES_FILE)
    with open(lf, "w", encoding="utf-8") as fh:
        fh.write("# Active local bench hardware leases (managed by `muon wt`, git-ignored).\n")
        yaml.safe_dump({"leases": leases}, fh, sort_keys=False)
    try:
        os.chmod(lf, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass


def acquire_leases(trunk_topdir, lane_name, raw_resources, note=""):
    if not raw_resources:
        return []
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
    for req in normalized:
        leases[req] = {"lane": lane_name, "since": now, "pid": os.getpid(), **({"note": note} if note else {})}
    _save_leases(trunk_topdir, leases)
    lpath = lane_dir(trunk_topdir, lane_name)
    if os.path.isfile(os.path.join(lpath, LANE_FILE)):
        data = load_lane(lpath)
        cur = list(data.get("hw_leases") or [])
        for req in normalized:
            if req not in cur:
                cur.append(req)
        data["hw_leases"] = cur
        save_lane(lpath, data)
        write_runtime_files(lpath, data)
    return normalized


def release_leases(trunk_topdir, lane_name, raw_resources=None):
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
        save_lane(lpath, data)
        write_runtime_files(lpath, data)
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


def env_vars_for_lane(lpath, data):
    ipc = data["ipc_dir"]
    port = str(data["http_port"])
    scratch = data["scratch_dir"]
    hw = ",".join(data.get("hw_leases") or []) or "none"
    return {
        "MUON_LANE": data["name"],
        "MUON_LANE_DIR": lpath,
        "MUON_IPC_DIR": ipc,
        "MUON_HTTP_PORT": port,
        "MUON_GATEWAY_PORT": port,
        "MUON_GATEWAY_CONFIG": os.path.join(lpath, LANE_GATEWAY_TOML),
        "MUON_SCRATCH_DIR": scratch,
        "MUON_HW_LEASE": hw,
        "MUON_DAQ_RPC": f"ipc://{ipc}/daq_rpc.sock",
        "MUON_DAQ_STATE": f"ipc://{ipc}/daq_state.sock",
        "MUON_DAQ_SLAB": f"ipc://{ipc}/daq_slab.sock",
        "MUON_REPLAY_RPC": f"ipc://{ipc}/replay_rpc.sock",
        "MUON_REPLAY_STATE": f"ipc://{ipc}/replay_state.sock",
        "MUON_PIPE_RPC": f"ipc://{ipc}/pipe_rpc.sock",
        "MUON_PIPE_STATE": f"ipc://{ipc}/pipe_state.sock",
        "MUON_STATION_RPC": f"ipc://{ipc}/station_rpc.sock",
        "MUON_STATION_STATE": f"ipc://{ipc}/station_state.sock",
        "MUON_INSTRUMENT_RPC": f"ipc://{ipc}/station_rpc.sock",
        "MUON_CONFIG_RPC": f"ipc://{ipc}/station_rpc.sock",
        "MUON_TELEM_HISTORY_RPC": f"ipc://{ipc}/telem_history_rpc.sock",
    }


def format_env_exports(lpath, data):
    lines = [f"# Runtime isolation envelope for lane '{data['name']}' (source or eval `muon wt env {data['name']}`)"]
    for k, v in env_vars_for_lane(lpath, data).items():
        lines.append(f"export {k}={shlex.quote(str(v))}")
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


def _render_gateway_toml(lpath, data):
    """Render <lane>/.muon/gateway.toml directly from platform/templates/systemd/gateway.toml (single source of truth)."""
    ipc = data["ipc_dir"].rstrip("/")
    port = int(data["http_port"])
    scratch = data["scratch_dir"].rstrip("/")
    ui_dist = os.path.join(lpath, "ui", "dist")
    web_root = ui_dist if os.path.isdir(ui_dist) else os.path.join(lpath, "gateway", "web")
    desc = os.path.join(
        lpath, "gateway", "build", "dev", "_deps", "contracts_stage", "share", "muon_contracts", "contracts.pb.bin"
    )
    with open(_gateway_template_path(lpath, data), encoding="utf-8") as fh:
        raw = fh.read()
    rendered = deploy.render_template(raw, {
        "@PREFIX@/share/muon_gateway/web": web_root,
        "@PREFIX@/share/muon_contracts/contracts.pb.bin": desc,
        "@PREFIX@": lpath.rstrip("/"),
        "@DATA_DIR@": scratch,
        "@CONFIG_DIR@": os.path.join(lpath, ".muon"),
        "@RUNTIME_DIR@": ipc,
        "@USER@": os.environ.get("USER", "muon"),
    })
    rendered = re.sub(r'(?m)^bind_host\s*=\s*"[^"]*"', 'bind_host = "127.0.0.1"', rendered)
    rendered = re.sub(r'(?m)^bind_port\s*=\s*\d+', f"bind_port = {port}", rendered)
    header = (
        f"# Pre-wired isolated muon_gatewayd config for lane '{data['name']}'\n"
        "# Rendered from platform/templates/systemd/gateway.toml (single source of truth).\n"
        "# Launch: ./gateway/build/dev/muon_gatewayd --config .muon/gateway.toml\n\n"
    )
    return header + rendered


def write_runtime_files(lpath, data):
    os.makedirs(os.path.join(lpath, ".muon"), exist_ok=True)
    with open(os.path.join(lpath, LANE_ENV_FILE), "w", encoding="utf-8") as fh:
        fh.write(format_env_exports(lpath, data))
    with open(os.path.join(lpath, LANE_GATEWAY_TOML), "w", encoding="utf-8") as fh:
        fh.write(_render_gateway_toml(lpath, data))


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
    with open(hook, "w", encoding="utf-8") as fh:
        fh.write(script)
    os.chmod(hook, 0o755)
    return hdir


def _install_ro_hook(trunk_repo_dir, wt_repo_dir, hooks_dir):
    _git(trunk_repo_dir, "config", "extensions.worktreeConfig", "true", check=True)
    _git(wt_repo_dir, "config", "--worktree", "core.hooksPath", hooks_dir, check=True)


def _ensure_agent_excludes(repo_dir, is_platform=False):
    """Ensure generated agent files are excluded in git info/exclude even if .gitignore wasn't committed."""
    excl = _git(repo_dir, "rev-parse", "--git-path", "info/exclude")
    if not excl:
        return
    if not os.path.isabs(excl):
        excl = os.path.join(repo_dir, excl)
    os.makedirs(os.path.dirname(excl), exist_ok=True)
    existing = open(excl, encoding="utf-8").read() if os.path.isfile(excl) else ""
    existing_lines = set(existing.splitlines())
    wanted = [l for l in agents.GITIGNORE_LINES if not (is_platform and "/skills/" in l)]
    missing = [l for l in wanted if l not in existing_lines]
    if missing:
        with open(excl, "a", encoding="utf-8") as fh:
            if existing and not existing.endswith("\n"):
                fh.write("\n")
            fh.write("\n".join(missing) + "\n")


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


def _resolve_base_commits(trunk_ws, target_repos, explicit_base=None, log=print):
    """Option 1+ ('Guarded Trunk HEAD'):
    - Without --base: require all cloned product repos in trunk to sit on one uniform named branch;
      warn if off-pin or if trunk has uncommitted edits; snapshot committed HEAD per repo.
    - With --base: resolve `<explicit_base>^{commit}` in every target repo.
    Returns {repo.path: {"base_ref": str, "base_sha": str}}.
    """
    products = _product_repos(trunk_ws)
    all_targets = list({r.path: r for r in [*products, *target_repos]}.values())
    if explicit_base:
        resolved = {}
        for r in all_targets:
            sha = _git(r.abspath, "rev-parse", "--verify", "--quiet", f"{explicit_base}^{{commit}}")
            if not sha:
                raise WorkspaceError(f"{r.path}: base ref '{explicit_base}' not found")
            resolved[r.path] = {"base_ref": explicit_base, "base_sha": sha}
        return resolved

    branches = {}
    detached = []
    for r in products:
        b = _git(r.abspath, "branch", "--show-current")
        if not b:
            detached.append(r.path)
        else:
            branches[r.path] = b
    if detached:
        raise WorkspaceError(
            f"trunk has detached HEAD in {', '.join(detached)}; align trunk on a branch or pass `--base <ref>`"
        )
    unique_branches = sorted(set(branches.values()))
    if len(unique_branches) > 1:
        summary = ", ".join(f"{p}={b}" for p, b in sorted(branches.items()))
        raise WorkspaceError(
            f"trunk product repositories are on mixed branches ({summary}); "
            "align trunk or pass explicit `--base <ref>`"
        )
    uniform_branch = unique_branches[0] if unique_branches else "main"
    off_pin = [r.path for r in products if r.version and branches.get(r.path) != r.version]
    if off_pin:
        pins = sorted({r.version for r in products if r.version})
        log(f"note: branching from uniform trunk branch '{uniform_branch}' (manifest pin is '{'/'.join(pins)}')")

    dirty = [r.path for r in all_targets if _git(r.abspath, "status", "--porcelain")]
    if dirty:
        log(f"warning: trunk has uncommitted changes in {', '.join(dirty)}; worktrees snapshot committed HEAD only")

    resolved = {}
    for r in all_targets:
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


def _validate_rw_branch(trunk_repo, branch, reuse_branch=False):
    if branch == "main":
        raise WorkspaceError("lane [rw] branch cannot be 'main' (trunk stays free to use 'main')")
    trunk_cur = _git(trunk_repo.abspath, "branch", "--show-current")
    if trunk_cur and branch == trunk_cur:
        raise WorkspaceError(
            f"{trunk_repo.path}: branch '{branch}' is currently checked out in trunk; choose another `--branch`"
        )
    in_use = _checked_out_branches(trunk_repo.abspath)
    if branch in in_use:
        raise WorkspaceError(
            f"{trunk_repo.path}: branch '{branch}' is already checked out in worktree {in_use[branch]}"
        )
    exists = _git_ok(trunk_repo.abspath, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")
    if exists and not reuse_branch:
        raise WorkspaceError(
            f"{trunk_repo.path}: branch '{branch}' already exists; pass `--reuse-branch` or choose a new `--branch`"
        )
    return exists


# ---------------------------------------------------------------- commands
def create(ws, name, repo_keys=(), branch=None, base=None, hw_resources=(), reuse_branch=False, log=print):
    tws = trunk_workspace(ws)
    validate_lane_name(name)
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

    bases = _resolve_base_commits(tws, rw_repos, explicit_base=base, log=log)
    # Pre-validate hardware leases before touching disk
    for res in hw_resources:
        normalize_resource(tws.topdir, res)

    port = _allocate_http_port(tws.topdir)
    ipc_dir = f"/tmp/muon-{name}"
    td = tws.get("testdata")
    scratch_base = os.path.join(td.abspath, "scratch") if td and td.cloned else os.path.join(tws.topdir, ".scratch")
    scratch_dir = os.path.join(scratch_base, "lanes", name)

    created_worktrees = []  # [(trunk_repo_abspath, wt_path)]
    leased = []
    try:
        if hw_resources:
            leased = acquire_leases(tws.topdir, name, hw_resources)
        os.makedirs(lpath, exist_ok=False)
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
                if existing_branches[r.path]:
                    _git(r.abspath, "worktree", "add", dst, branch_name, check=True)
                else:
                    _git(r.abspath, "worktree", "add", "-b", branch_name, dst, binfo["base_sha"], check=True)
                created_worktrees.append((r.abspath, dst))
                _ensure_agent_excludes(dst, is_platform=(r.path == "platform"))
                repo_records[r.path] = {
                    "mode": "rw",
                    "base_ref": binfo["base_ref"],
                    "base_sha": binfo["base_sha"],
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

        os.makedirs(os.path.join(scratch_dir, "logs"), exist_ok=True)
        os.makedirs(ipc_dir, exist_ok=True)

        data_root, _ = tws.data_root
        wcfg = {"name": f"{os.path.basename(tws.topdir)}:{name}", "created": datetime.now().date().isoformat()}
        if data_root:
            wcfg["data_root"] = data_root
        os.makedirs(os.path.join(lpath, ".muon"), exist_ok=True)
        with open(os.path.join(lpath, CONFIG_FILE), "w", encoding="utf-8") as fh:
            fh.write("# Lane workspace settings (managed by `muon wt`).\n")
            yaml.safe_dump(wcfg, fh, sort_keys=False)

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
        save_lane(lpath, lane_data)
        write_runtime_files(lpath, lane_data)
        agents.run(agents.build_plan(Workspace(start=lpath, topdir=lpath)), log=lambda *_: None)
        _ensure_trunk_ignore(tws.topdir)
    except Exception:
        if leased:
            release_leases(tws.topdir, name)
        for trunk_repo_dir, wt_dst in reversed(created_worktrees):
            subprocess.run(["git", "-C", trunk_repo_dir, "worktree", "remove", "--force", wt_dst],
                           capture_output=True, text=True)
        if os.path.isdir(lpath):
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
        if cur_head != pinned:
            raise WorkspaceError(
                f"{r.path}: [ro] worktree HEAD drifted ({cur_head[:8]} != {pinned[:8]}); reset before add-repo"
            )
        if use_trunk:
            if _git(dst, "status", "--porcelain"):
                raise WorkspaceError(f"{r.path}: clean uncommitted changes before `add-repo --trunk`")
            base_ref = _git(r.abspath, "branch", "--show-current") or r.version or "main"
            base_sha = _git(r.abspath, "rev-parse", "HEAD", check=True)
        else:
            base_ref = rec.get("base_ref") or r.version or "main"
            base_sha = pinned
        _remove_ro_hook(dst)
        if exists:
            if _git(dst, "status", "--porcelain"):
                raise WorkspaceError(f"{r.path}: clean uncommitted changes before attaching existing branch '{branch_name}'")
            _git(dst, "checkout", branch_name, check=True)
        elif use_trunk and base_sha != cur_head:
            _git(dst, "checkout", "-b", branch_name, base_sha, check=True)
        else:
            # Preserves any working-tree edits made in dst at pinned_sha!
            _git(dst, "checkout", "-b", branch_name, check=True)
    else:
        # Symlinked support repo (e.g. study) or missing directory
        if os.path.islink(dst):
            os.unlink(dst)
        elif os.path.exists(dst):
            raise WorkspaceError(f"{r.path}: unexpected non-symlink path at {dst}")
        base_ref = _git(r.abspath, "branch", "--show-current") or r.version or "main"
        base_sha = _git(r.abspath, "rev-parse", "HEAD", check=True)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if exists:
            _git(r.abspath, "worktree", "add", dst, branch_name, check=True)
        else:
            _git(r.abspath, "worktree", "add", "-b", branch_name, dst, base_sha, check=True)

    data.setdefault("writable_repos", []).append(r.path)
    data.setdefault("repos", {})[r.path] = {"mode": "rw", "base_ref": base_ref, "base_sha": base_sha}
    save_lane(lpath, data)
    agents.run(agents.build_plan(Workspace(start=lpath, topdir=lpath)), log=lambda *_: None)
    log(f"promoted {r.path} -> [rw] on branch '{branch_name}' (base {base_sha[:8]})")
    return data


def sync_ro(ws, lane_name, base=None, log=print):
    tws = trunk_workspace(ws)
    lpath = lane_dir(tws.topdir, lane_name)
    data = load_lane(lpath)
    ro_Violations = check_ro_integrity(lpath, data)
    dirty_only = [msg for msg in ro_Violations if "dirty" in msg]
    if dirty_only:
        raise WorkspaceError(
            "cannot sync-ro while [ro] worktrees have uncommitted changes:\n  " + "\n  ".join(dirty_only)
        )
    bases = _resolve_base_commits(tws, [], explicit_base=base, log=log)
    updated = []
    for rpath, rec in (data.get("repos") or {}).items():
        if (rec or {}).get("mode") != "ro" or rpath not in bases:
            continue
        dst = os.path.normpath(os.path.join(lpath, rpath))
        binfo = bases[rpath]
        old_sha = rec.get("pinned_sha", "")
        if old_sha != binfo["base_sha"] or _git(dst, "rev-parse", "HEAD") != binfo["base_sha"]:
            _git(dst, "checkout", "--detach", binfo["base_sha"], check=True)
            updated.append(f"{rpath} ({old_sha[:8] or '?'} -> {binfo['base_sha'][:8]})")
        rec["base_ref"] = binfo["base_ref"]
        rec["pinned_sha"] = binfo["base_sha"]
    save_lane(lpath, data)
    agents.run(agents.build_plan(Workspace(start=lpath, topdir=lpath)), log=lambda *_: None)
    log(f"lane '{lane_name}' [ro] pins synchronized: {', '.join(updated) or 'already up to date'}")
    return data


def check_ro_integrity(lpath, data):
    """Return a list of human-readable violation strings for any dirty or drifted [ro] worktree."""
    lane_name = data.get("name", os.path.basename(lpath))
    issues = []
    for rpath, rec in sorted((data.get("repos") or {}).items()):
        if (rec or {}).get("mode") != "ro":
            continue
        dst = os.path.normpath(os.path.join(lpath, rpath))
        if not os.path.isdir(dst):
            issues.append(f"{rpath}: [ro] worktree missing at {dst}")
            continue
        pinned = rec.get("pinned_sha", "")
        head = _git(dst, "rev-parse", "HEAD")
        if pinned and head and head != pinned:
            issues.append(
                f"{rpath}: [ro] HEAD drifted ({head[:8]} != pinned {pinned[:8]}); "
                f"promote with `muon wt add-repo {lane_name} {rpath}` or reset"
            )
        dirty = _git(dst, "status", "--porcelain")
        if dirty:
            n = len(dirty.splitlines())
            issues.append(
                f"{rpath}: [ro] worktree has {n} dirty file(s); "
                f"promote with `muon wt add-repo {lane_name} {rpath}` or revert (`git -C {dst} checkout -- .`)"
            )
    return issues


def _rw_repo_summary(trunk_ws, lpath, rpath, rec):
    dst = os.path.normpath(os.path.join(lpath, rpath))
    if not os.path.isdir(dst):
        return {"repo": rpath, "missing": True, "dirty": 0, "ahead": 0, "state": "missing"}
    dirty = len(_git(dst, "status", "--porcelain").splitlines())
    head = _git(dst, "rev-parse", "HEAD")
    base_sha = rec.get("base_sha", "")
    base_ref = rec.get("base_ref", "")
    trunk_repo = trunk_ws.get(rpath)
    target_ref = None
    if trunk_repo and trunk_repo.cloned and base_ref and _git_ok(
        trunk_repo.abspath, "rev-parse", "--verify", "--quiet", base_ref
    ):
        target_ref = base_ref
    elif base_sha:
        target_ref = base_sha

    ahead = 0
    merged = False
    if head and base_sha and head == base_sha:
        state = "at base"
    elif target_ref:
        cnt = _git(dst, "rev-list", "--count", f"{target_ref}..HEAD")
        ahead = int(cnt) if cnt.isdigit() else 0
        if ahead == 0:
            merged = True
            state = f"merged->{base_ref or base_sha[:8]}"
        else:
            state = f"{ahead} ahead"
    else:
        state = "unknown"
    return {
        "repo": rpath,
        "missing": False,
        "dirty": dirty,
        "ahead": ahead,
        "merged": merged,
        "at_base": bool(head and base_sha and head == base_sha),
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
        if not data:
            rows.append({
                "name": name, "path": lpath, "broken": True, "branch": "?",
                "rw": [], "state": "BROKEN (missing lane.yml)", "port": "-", "hw": by_lane_leases.get(name, []),
            })
            continue
        rw = list(data.get("writable_repos") or [])
        rw_stats = [_rw_repo_summary(tws, lpath, rp, (data.get("repos") or {}).get(rp) or {}) for rp in rw]
        ro_issues = check_ro_integrity(lpath, data)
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
        hw = sorted(set((data.get("hw_leases") or []) + by_lane_leases.get(name, [])))
        rows.append({
            "name": name,
            "path": lpath,
            "broken": False,
            "branch": data.get("branch", "-"),
            "rw": rw,
            "rw_stats": rw_stats,
            "ro_issues": ro_issues,
            "state": ", ".join(parts),
            "port": data.get("http_port", "-"),
            "ipc_dir": data.get("ipc_dir", "-"),
            "hw": hw,
        })
    # Orphan leases whose lane directory no longer exists
    for holder, res_list in sorted(by_lane_leases.items()):
        if holder not in seen:
            rows.append({
                "name": holder, "path": "-", "broken": True, "branch": "-",
                "rw": [], "state": "ORPHAN-LEASE (lane dir removed)", "port": "-", "hw": res_list,
            })
    return rows


def format_lanes_table(rows, header=True):
    if not rows:
        return "no active lanes (.worktrees/)"
    lines = []
    if header:
        lines.append("lanes (.worktrees/):")
    for r in rows:
        rw_txt = ",".join(r["rw"]) if r["rw"] else "-"
        hw_txt = ",".join(r["hw"]) if r["hw"] else "-"
        lines.append(
            f"  {r['name']:16} branch={r['branch']:22} rw=[{rw_txt}]  ({r['state']})  port={r['port']}  hw={hw_txt}"
        )
    return "\n".join(lines)


def _safe_remove_lane_tree(lpath):
    """Unlink all symlinks inside `lpath` first so symlink targets (testdata/golden, legacy) are never traversed."""
    real_lane = os.path.realpath(lpath)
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
    if os.path.islink(lpath):
        os.unlink(lpath)
    elif os.path.isdir(lpath) and os.path.realpath(lpath) == real_lane:
        shutil.rmtree(lpath)


def remove(ws, name, force=False, log=print):
    tws = trunk_workspace(ws)
    validate_lane_name(name)
    lpath = lane_dir(tws.topdir, name)
    if os.path.commonpath([os.path.realpath(ws.start), os.path.realpath(lpath)]) == os.path.realpath(lpath):
        raise WorkspaceError(f"cannot remove lane '{name}' while current working directory is inside it; `cd {tws.topdir}` first")
    if not os.path.exists(lpath):
        released = release_leases(tws.topdir, name)
        if released:
            log(f"released orphan lease(s) for '{name}': {', '.join(released)}")
            return
        raise WorkspaceError(f"lane '{name}' does not exist")

    data = load_lane(lpath) if os.path.isfile(os.path.join(lpath, LANE_FILE)) else {}
    if not force and data:
        blockers = []
        for rp in data.get("writable_repos") or []:
            st = _rw_repo_summary(tws, lpath, rp, (data.get("repos") or {}).get(rp) or {})
            if st["dirty"]:
                blockers.append(f"{rp}: {st['dirty']} uncommitted change(s)")
            if st.get("ahead", 0) > 0:
                blockers.append(f"{rp}: {st['ahead']} unmerged commit(s) on '{data.get('branch')}'")
        for issue in check_ro_integrity(lpath, data):
            if "missing" not in issue:
                blockers.append(issue)
        if blockers:
            raise WorkspaceError(
                f"refusing to remove lane '{name}' (pass `--force` to discard worktree state; git branches are always kept):\n  "
                + "\n  ".join(blockers)
            )

    released = release_leases(tws.topdir, name)

    # Remove git worktrees cleanly (branches are NEVER deleted per AGENTS.md)
    for r in tws.repos:
        dst = os.path.normpath(os.path.join(lpath, r.path))
        if os.path.islink(dst):
            os.unlink(dst)
        elif os.path.isdir(dst) and r.cloned:
            cmd = ["worktree", "remove", *(["--force"] if force else []), dst]
            if not _git_ok(r.abspath, *cmd):
                _git(r.abspath, "worktree", "remove", "--force", dst)
            _git(r.abspath, "worktree", "prune")

    _safe_remove_lane_tree(lpath)
    scratch = data.get("scratch_dir")
    branch_note = f" (git branch '{data['branch']}' preserved)" if data.get("writable_repos") and data.get("branch") else ""
    log(f"removed lane '{name}'{branch_note}")
    if released:
        log(f"  released hardware lease(s): {', '.join(released)}")
    if scratch and os.path.isdir(scratch):
        log(f"  scratch outputs preserved at: {scratch}")
