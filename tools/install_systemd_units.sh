#!/usr/bin/env bash
set -euo pipefail

# Render and install Muon platform systemd units for either:
#   --system : root system-wide install (/etc/systemd/system, /etc/muon, /var/lib/muon, /run/muon)
#   --user   : unprivileged user install (~/.config/systemd/user, ~/.config/muon, ~/.local/share/muon, %t/muon)

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TEMPLATE_DIR="${SCRIPT_DIR}/../templates/systemd"

MODE="system"
PREFIX=""
CONFIG_DIR=""
DATA_DIR=""
RUNTIME_DIR=""
UNIT_DIR=""
TMPFILES_DIR=""
USER_NAME="muon"
FORCE_ENV=0
RUN_VALIDATE=0

usage() {
  cat <<'EOF'
Usage: install_systemd_units.sh [--system | --user] [OPTIONS]

Modes:
  --system                 Install system-wide units (default; requires root for default dirs)
  --user                   Install unprivileged systemd --user units

Options:
  --prefix <dir>           Install prefix containing bin/ and share/
  --config-dir <dir>       Config directory for muon.env and TOML configs
  --data-dir <dir>         Persistent data directory (daq/, tracks/, telem/, logs/, ...)
  --runtime-dir <dir>      Runtime socket directory (default: /run/muon or %t/muon)
  --unit-dir <dir>         Override destination systemd unit directory
  --tmpfiles-dir <dir>     Override systemd-tmpfiles.d directory (--system mode only)
  --user-name <name>       Service User=/Group= in --system mode (default: muon)
  --force-env              Overwrite existing muon.env and gateway.toml in --config-dir
  --validate               Run 'muon station validate <config-dir>' after installation
  -h, --help               Show this help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --system) MODE="system"; shift ;;
    --user) MODE="user"; shift ;;
    --prefix) PREFIX="$2"; shift 2 ;;
    --config-dir) CONFIG_DIR="$2"; shift 2 ;;
    --data-dir) DATA_DIR="$2"; shift 2 ;;
    --runtime-dir) RUNTIME_DIR="$2"; shift 2 ;;
    --unit-dir) UNIT_DIR="$2"; shift 2 ;;
    --tmpfiles-dir) TMPFILES_DIR="$2"; shift 2 ;;
    --user-name) USER_NAME="$2"; shift 2 ;;
    --force-env) FORCE_ENV=1; shift ;;
    --validate) RUN_VALIDATE=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "error: unknown option '$1'" >&2; usage >&2; exit 2 ;;
  esac
done

if [[ ! -d "${TEMPLATE_DIR}" ]]; then
  echo "error: template directory not found: ${TEMPLATE_DIR}" >&2
  exit 1
fi

if [[ "${MODE}" == "system" ]]; then
  PREFIX="${PREFIX:-/usr/local}"
  CONFIG_DIR="${CONFIG_DIR:-/etc/muon}"
  DATA_DIR="${DATA_DIR:-/var/lib/muon}"
  RUNTIME_DIR="${RUNTIME_DIR:-/run/muon}"
  UNIT_DIR="${UNIT_DIR:-/etc/systemd/system}"
  TMPFILES_DIR="${TMPFILES_DIR:-/etc/tmpfiles.d}"
else
  XDG_CFG="${XDG_CONFIG_HOME:-${HOME}/.config}"
  XDG_DAT="${XDG_DATA_HOME:-${HOME}/.local/share}"
  PREFIX="${PREFIX:-${HOME}/.local}"
  CONFIG_DIR="${CONFIG_DIR:-${XDG_CFG}/muon}"
  DATA_DIR="${DATA_DIR:-${XDG_DAT}/muon}"
  RUNTIME_DIR="${RUNTIME_DIR:-%t/muon}"
  UNIT_DIR="${UNIT_DIR:-${XDG_CFG}/systemd/user}"
fi

mkdir -p "${UNIT_DIR}" "${CONFIG_DIR}" "${DATA_DIR}/daq" "${DATA_DIR}/tracks" \
  "${DATA_DIR}/conditions" "${DATA_DIR}/work" "${DATA_DIR}/telem" "${DATA_DIR}/logs"

render_file() {
  local src="$1"
  local dst="$2"
  local is_unit="$3"
  python3 - "${src}" "${dst}" "${MODE}" "${PREFIX}" "${CONFIG_DIR}" "${DATA_DIR}" "${RUNTIME_DIR}" "${USER_NAME}" "${is_unit}" <<'PY'
import pathlib, re, sys

src, dst, mode, prefix, config_dir, data_dir, runtime_dir, user_name, is_unit = sys.argv[1:]
text = pathlib.Path(src).read_text(encoding="utf-8")
for k, v in (
    ("@PREFIX@", prefix),
    ("@CONFIG_DIR@", config_dir),
    ("@DATA_DIR@", data_dir),
    ("@RUNTIME_DIR@", runtime_dir),
    ("@USER@", user_name),
):
    text = text.replace(k, v)

if mode == "user" and is_unit == "1":
    out_lines = []
    inserted_mkdir = False
    for line in text.splitlines():
        if line.startswith(("User=", "Group=", "RuntimeDirectory=", "RuntimeDirectoryPreserve=", "RuntimeDirectoryMode=")):
            continue
        if line == "WantedBy=multi-user.target":
            out_lines.append("WantedBy=default.target")
            continue
        if line.startswith("After=network-online.target"):
            out_lines.append("After=default.target")
            continue
        if line.startswith("Wants=network-online.target"):
            line = line.replace("network-online.target ", "").replace("time-sync.target ", "")
        if line.startswith("ExecStart=") and not inserted_mkdir:
            out_lines.append(f"ExecStartPre=/bin/mkdir -p {runtime_dir} {data_dir}/logs")
            inserted_mkdir = True
        out_lines.append(line)
    text = "\n".join(out_lines) + "\n"

leftover = re.findall(r"@[A-Z0-9_]+@", text)
if leftover:
    raise SystemExit(f"Unresolved template tokens in {dst}: {sorted(set(leftover))}")

pathlib.Path(dst).write_text(text, encoding="utf-8")
PY
}

UNITS=(
  muon.target
  muon-mbusd@.service
  muon-daqd.service
  muon-online-pipe.service
  muon-stationd.service
  muon-instrumentd.service
  muon-telem-tap.service
  muon-gatewayd.service
)

for u in "${UNITS[@]}"; do
  render_file "${TEMPLATE_DIR}/${u}" "${UNIT_DIR}/${u}" "1"
done

if [[ ! -f "${CONFIG_DIR}/muon.env" || "${FORCE_ENV}" -eq 1 ]]; then
  render_file "${TEMPLATE_DIR}/muon.env" "${CONFIG_DIR}/muon.env" "0"
fi

if [[ ! -f "${CONFIG_DIR}/gateway.toml" || "${FORCE_ENV}" -eq 1 ]]; then
  render_file "${TEMPLATE_DIR}/gateway.toml" "${CONFIG_DIR}/gateway.toml" "0"
fi

if [[ "${MODE}" == "system" && -n "${TMPFILES_DIR}" ]]; then
  mkdir -p "${TMPFILES_DIR}"
  render_file "${TEMPLATE_DIR}/muon-tmpfiles.conf" "${TMPFILES_DIR}/muon.conf" "0"
fi

echo "Installed Muon systemd units (${MODE} mode):"
echo "  unit_dir    : ${UNIT_DIR}"
echo "  config_dir  : ${CONFIG_DIR}"
echo "  data_dir    : ${DATA_DIR}"
echo "  runtime_dir : ${RUNTIME_DIR}"
echo "  prefix      : ${PREFIX}"

if [[ "${RUN_VALIDATE}" -eq 1 ]]; then
  if command -v muon >/dev/null 2>&1; then
    muon station validate "${CONFIG_DIR}"
  else
    uv run --quiet --project "${SCRIPT_DIR}/muon" muon station validate "${CONFIG_DIR}"
  fi
fi
