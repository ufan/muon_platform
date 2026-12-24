# Bench Test Facility & Local Credentials (`<workspace>/.muon/bench/`)

Minimal host-local storage for hardware bench connection aliases, bus safety
constraints, and database/daemon credentials — shared across scripts and AI
tools in this workspace without ever entering Git or public networks.

> **Boundary with `study/ref/`:** Reusable, non-secret domain reference material
> (MySQL/MongoDB schemas, `jw-srv-dev` archive layout, sanitized Grafana
> dashboards, device management portal schemas, and field timelines) lives in
> `study/ref/` and `study/timeline/` so `muon_study` can be cloned or copied
> standalone into other projects. `.muon/bench/` keeps **only** the minimal
> host-local wiring and secrets needed for codebase development and verification.

## Why `<workspace>/.muon/bench/`

- The workspace root (`muon_wkspc/`) is **not a Git repository**; every tracked
  repository (`platform/`, `core/`, `instrument/`, `contracts/`, `study/`, …)
  lives in a subdirectory.
- `<workspace>/.muon/` already holds per-workspace local state
  (`.muon/workspace.yml`, see `platform/governance/developer_guide.md` §1).
- Keeping bench inventory and secrets in `<workspace>/.muon/bench/` makes them:
  1. **Project-wise** — scoped to this workspace and discoverable by any tool
     or script (`AGENTS.md`, shell scripts, Python/C++ test harnesses).
  2. **Never committed** — physically outside every Git repository.
  3. **Permission-hardened** — directory `0700`, files `0600`.
  4. **Three-way separated:**
     - `bench.yml` — **static read-only hardware wiring & permanent safety inventory ONLY** (SSH aliases, IPs, MACs, bus topology, permanent constraints). Never store mutable `status`, `state`, `lease`, or `owner` keys here (enforced by `muon doctor`); agents must treat `bench.yml` as read-only.
     - `leases.yml` — **all dynamic occupancy, cross-lane leases, `trunk` leases, and physical `maintenance` holds**, managed exclusively via `muon wt lease` / `release` / `list` (e.g. `muon wt lease maintenance shentie-device-3 --note "Disassembled for repair"`).
     - `credentials.env` — **secrets only** (`0600`), consumed via environment variables and never read/echoed by agents.

## Setup on a New Dev Host

```sh
mkdir -p .muon/bench && chmod 700 .muon/bench
cp platform/templates/bench/bench.yml.example .muon/bench/bench.yml
cp platform/templates/bench/credentials.env.example .muon/bench/credentials.env
chmod 600 .muon/bench/bench.yml .muon/bench/credentials.env
# Edit .muon/bench/bench.yml and .muon/bench/credentials.env with local values
```

## Sharing Across Multiple Workspaces (Single Source of Truth)

To share the same bench inventory and credentials with sibling workspaces on the
same host (e.g. `../hvb_wkspc`) without duplicating secret files, store the real
files in a user-only directory outside all repositories and symlink them into
each workspace:

```sh
mkdir -p ~/.config/xlab-bench && chmod 700 ~/.config/xlab-bench
mv .muon/bench/bench.yml .muon/bench/credentials.env ~/.config/xlab-bench/
chmod 600 ~/.config/xlab-bench/bench.yml ~/.config/xlab-bench/credentials.env

ln -s ~/.config/xlab-bench/bench.yml .muon/bench/bench.yml
ln -s ~/.config/xlab-bench/credentials.env .muon/bench/credentials.env
```

`load_bench_env.sh` and Python loaders dereference symlinks (`stat -L` /
`Path.stat()`) and enforce `0700` on both `.muon/bench` and the resolved target
directory, plus `0600` on the resolved `credentials.env`. If a sibling workspace
is itself a Git repository, ensure its local bench symlink directory is listed
in `.gitignore` (or load `~/.config/xlab-bench/credentials.env` directly via
`$MUON_BENCH_ENV`).

## Loading Credentials in Scripts & Shells

```sh
# Refuses to load if directory/file permissions are broader than 700/600
source platform/templates/bench/load_bench_env.sh
```

Or in Python (reading `.muon/bench/credentials.env` directly without printing
values):

```python
import os, stat
from pathlib import Path

def load_bench_env(ws_root: Path) -> dict[str, str]:
    env_file = ws_root / ".muon" / "bench" / "credentials.env"
    mode = stat.S_IMODE(env_file.stat().st_mode)
    if mode & 0o077:
        raise PermissionError(f"{env_file} must be chmod 600 (got {oct(mode)})")
    out = {}
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip("'\"")
    return out
```

## Security Rules

1. **Never** copy `.muon/bench/credentials.env` or plaintext passwords into any
   Git repository (`platform/`, `core/`, `instrument/`, `contracts/`, `study/`,
   `testdata/`, `tools/`), artifacts, logs, or commit messages.
2. **SSH hosts** stay in `~/.ssh/config` (key-based auth only); `bench.yml`
   stores only the SSH host alias, never private keys or passwords.
3. **Never** echo secret env vars (`MUON_BENCH_*_PASSWORD`, `MUON_BENCH_MONGO_URI`,
   `MUON_AUTH_TOKEN`) to terminal output, test logs, or telemetry.
4. **Private multi-host sync (optional):** Transfer `.muon/bench/` directly over
   SSH/Tailscale (`scp -p` / `rsync`), or encrypt with `age` using your SSH
   public key (`age -R ~/.ssh/id_ed25519.pub -o bench-creds.age .muon/bench/credentials.env`)
   if storing an offline backup. Never push even encrypted credentials to a
   public Git remote.
