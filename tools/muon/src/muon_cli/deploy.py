"""Deployment template renderers (systemd units, tmpfiles, environment defaults)."""

import os

from .workspace import WorkspaceError

PLACEHOLDERS = ("@PREFIX@", "@DATA_DIR@", "@CONFIG_DIR@", "@RUNTIME_DIR@", "@USER@")


def render_template(text, replacements):
    for key, value in replacements.items():
        text = text.replace(key, value)
    return text


def deploy_systemd(
    ws,
    dest,
    prefix="/opt/muon",
    data_dir="/data/muon",
    config_dir="/etc/muon",
    user="muon",
    runtime_dir="/run/muon",
):
    """Render systemd unit templates from platform/templates/systemd into `dest`."""
    template_dir = os.path.join(ws.platform_dir, "templates", "systemd")
    if not os.path.isdir(template_dir):
        raise WorkspaceError(f"systemd template directory missing: {template_dir}")

    replacements = {
        "@PREFIX@": prefix.rstrip("/") or "/",
        "@DATA_DIR@": data_dir.rstrip("/") or "/",
        "@CONFIG_DIR@": config_dir.rstrip("/") or "/",
        "@RUNTIME_DIR@": runtime_dir.rstrip("/") or "/",
        "@USER@": user,
    }

    dest_dir = os.path.abspath(dest)
    os.makedirs(dest_dir, exist_ok=True)
    written = []
    for name in sorted(os.listdir(template_dir)):
        src = os.path.join(template_dir, name)
        if not os.path.isfile(src):
            continue
        with open(src, "r", encoding="utf-8") as fh:
            rendered = render_template(fh.read(), replacements)
        out_path = os.path.join(dest_dir, name)
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(rendered)
        written.append(out_path)
    return written
