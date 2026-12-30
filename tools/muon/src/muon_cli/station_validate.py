"""Unified Station Bundle cross-file preflight validator (`muon station validate`)."""

from __future__ import annotations

import csv
import json
import os
import pathlib
import re
from dataclasses import asdict, dataclass, field
from typing import Any

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python < 3.11 fallback
    import tomli as tomllib  # type: ignore[no-redef]


VALID_STATION_MODES = {"sim", "gen1", "replay"}
VALID_CONVENTIONS = {"field_relative", "lab_absolute"}
VALID_PRESENCE = {"disabled", "optional", "required"}
SLOW_CONTROL_DOMAINS = {
    "lv",
    "hv",
    "gas",
    "env/internal",
    "env/external",
    "vibration/internal",
    "vibration/external",
    "pose",
}


def _normalize_slow_control_domain(dname: str) -> str:
    if dname.startswith("env_") and len(dname) > 4:
        return "env/" + dname[4:]
    if dname.startswith("vibration_") and len(dname) > 10:
        return "vibration/" + dname[10:]
    return dname
EMMC_WARN_BYTES = 16 * 1024 * 1024 * 1024  # 16 GiB
SQLITE_WARN_ROWS = 5_000_000


@dataclass
class Finding:
    severity: str  # "ERROR" | "WARN"
    code: str
    message: str
    files: list[str] = field(default_factory=list)


@dataclass
class ValidationReport:
    config_dir: str
    files_checked: list[str] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)

    @property
    def errors(self) -> int:
        return sum(1 for f in self.findings if f.severity == "ERROR")

    @property
    def warnings(self) -> int:
        return sum(1 for f in self.findings if f.severity == "WARN")

    def ok(self, strict: bool = False) -> bool:
        if self.errors > 0:
            return False
        if strict and self.warnings > 0:
            return False
        return True

    def to_dict(self, strict: bool = False) -> dict[str, Any]:
        return {
            "ok": self.ok(strict=strict),
            "strict": strict,
            "config_dir": self.config_dir,
            "files_checked": self.files_checked,
            "errors": self.errors,
            "warnings": self.warnings,
            "findings": [asdict(f) for f in self.findings],
        }


def _add(report: ValidationReport, severity: str, code: str, message: str, *files: str) -> None:
    report.findings.append(Finding(severity=severity, code=code, message=message, files=list(files)))


def _parse_env_file(path: pathlib.Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip("'\"")
    return out


def _load_toml(path: pathlib.Path, report: ValidationReport) -> dict[str, Any] | None:
    try:
        with path.open("rb") as fh:
            data = tomllib.load(fh)
        report.files_checked.append(path.name)
        return data
    except Exception as exc:
        _add(report, "ERROR", "TOML_PARSE_ERROR", f"failed to parse {path.name}: {exc}", path.name)
        return None


def _parse_nonneg_int(env: dict[str, str], key: str, report: ValidationReport) -> int | None:
    if key not in env or env[key] == "":
        return None
    try:
        v = int(env[key])
    except ValueError:
        _add(report, "ERROR", "ENV_INVALID_INT", f"{key}='{env[key]}' is not an integer", "muon.env")
        return None
    if v < 0:
        _add(report, "ERROR", "ENV_NEGATIVE_INT", f"{key}={v} must be >= 0", "muon.env")
        return None
    return v


def _find_campaign_file(cfg_dir: pathlib.Path) -> pathlib.Path | None:
    direct = cfg_dir / "campaign.toml"
    if direct.is_file():
        return direct
    matches = sorted(cfg_dir.glob("*_campaign.toml"))
    return matches[0] if matches else None


VALID_GATEWAY_UI_APPS = {
    "monitor",
    "operator",
    "workbench",
    "lab",
    "daq",
    "slowctrl",
    "qc",
    "ops",
    "replay",
    "lab-desktop",
}

CANONICAL_UDS_BASENAME_RE = re.compile(r"^muon-[a-z0-9-]+\.(?:control|state|data)\.ipc$")


def _validate_ipc_uri_canonical(
    uri: str,
    expected_bus: str | None,
    field_desc: str,
    file_name: str,
    report: ValidationReport,
) -> None:
    if not uri.startswith("ipc://"):
        return
    sock_path = uri[len("ipc://") :]
    bname = os.path.basename(sock_path)
    if not CANONICAL_UDS_BASENAME_RE.match(bname):
        _add(
            report,
            "WARN",
            "IPC_NONCANONICAL_UDS_NAME",
            f"{field_desc}='{uri}' does not follow ADR-033 canonical UDS naming 'muon-<service>.<control|state|data>.ipc'",
            file_name,
        )
    elif expected_bus and not bname.endswith(f".{expected_bus}.ipc"):
        _add(
            report,
            "WARN",
            "IPC_NONCANONICAL_UDS_NAME",
            f"{field_desc}='{uri}' uses wrong bus suffix (expected '.{expected_bus}.ipc' per ADR-033)",
            file_name,
        )


def _validate_gateway(gw: dict[str, Any], report: ValidationReport) -> None:
    allowed_top = {"schema_version", "station_id", "http", "security", "backbone", "ui", "logging"}
    for k in gw:
        if k not in allowed_top:
            _add(report, "ERROR", "GATEWAY_UNKNOWN_SECTION", f"unknown top-level key '{k}' in gateway.toml", "gateway.toml")
    http = gw.get("http", {})
    if not isinstance(http, dict):
        _add(report, "ERROR", "GATEWAY_BAD_HTTP", "[http] must be a table", "gateway.toml")
    else:
        port = http.get("bind_port", 8080)
        if not isinstance(port, int) or isinstance(port, bool) or not (0 <= port <= 65535):
            _add(report, "ERROR", "GATEWAY_BAD_PORT", f"[http].bind_port={port!r} must be in [0, 65535]", "gateway.toml")
        cors = http.get("cors_allowed_origin")
        if cors is not None and not isinstance(cors, str):
            _add(report, "ERROR", "GATEWAY_BAD_CORS", "[http].cors_allowed_origin must be a string", "gateway.toml")

    ui = gw.get("ui")
    if ui is not None:
        if not isinstance(ui, dict):
            _add(report, "ERROR", "GATEWAY_BAD_UI", "[ui] must be a table", "gateway.toml")
        else:
            def_app = ui.get("default_app")
            if def_app is not None and (not isinstance(def_app, str) or def_app not in VALID_GATEWAY_UI_APPS):
                _add(report, "ERROR", "GATEWAY_BAD_UI_APP", f"[ui].default_app={def_app!r} invalid", "gateway.toml")
            en_apps = ui.get("enabled_apps")
            if en_apps is not None:
                if not isinstance(en_apps, list) or not all(
                    isinstance(a, str) and a in VALID_GATEWAY_UI_APPS for a in en_apps
                ):
                    _add(report, "ERROR", "GATEWAY_BAD_UI_APPS", "[ui].enabled_apps contains invalid app names", "gateway.toml")

    bb = gw.get("backbone", {})
    if not isinstance(bb, dict):
        _add(report, "ERROR", "GATEWAY_BAD_BACKBONE", "[backbone] must be a table", "gateway.toml")
    else:
        allowed_bb = {
            "descriptor_file",
            "state_endpoints",
            "steady_state_topics",
            "control_endpoints",
            "control_timeout_ms",
            "io_threads",
        }
        for bk in bb:
            if bk not in allowed_bb:
                _add(
                    report,
                    "ERROR",
                    "GATEWAY_UNKNOWN_BACKBONE_KEY",
                    f"unknown or retired [backbone] key '{bk}' in gateway.toml (use control_endpoints / control_timeout_ms)",
                    "gateway.toml",
                )
        ctrls = bb.get("control_endpoints")
        states = bb.get("state_endpoints", [])
        if not isinstance(ctrls, dict) or not ctrls:
            _add(report, "ERROR", "GATEWAY_EMPTY_CONTROL", "[backbone.control_endpoints] must be a non-empty table", "gateway.toml")
        else:
            for svc, uri in ctrls.items():
                if not isinstance(uri, str) or not uri.strip():
                    _add(report, "ERROR", "GATEWAY_BAD_CONTROL_URI", f"control_endpoints['{svc}'] must be a non-empty URI", "gateway.toml")
                else:
                    _validate_ipc_uri_canonical(
                        uri.strip(), "control", f"control_endpoints['{svc}']", "gateway.toml", report
                    )
        if not isinstance(states, list) or not states:
            _add(report, "ERROR", "GATEWAY_EMPTY_STATE", "[backbone].state_endpoints must be a non-empty list", "gateway.toml")
        else:
            for idx, uri in enumerate(states):
                if not isinstance(uri, str) or not uri.strip():
                    _add(report, "ERROR", "GATEWAY_BAD_STATE_URI", f"state_endpoints[{idx}] must be a non-empty URI", "gateway.toml")
                else:
                    _validate_ipc_uri_canonical(
                        uri.strip(), "state", f"state_endpoints[{idx}]", "gateway.toml", report
                    )

    sec = gw.get("security")
    if sec is not None:
        if not isinstance(sec, dict):
            _add(report, "ERROR", "GATEWAY_BAD_SECURITY", "[security] must be a table", "gateway.toml")
        else:
            allowed_sec = {"product", "control_token", "allow_insecure_dev", "cookie_secure", "control_role"}
            for sk in sec:
                if sk not in allowed_sec:
                    _add(report, "ERROR", "GATEWAY_UNKNOWN_SECURITY_KEY", f"unknown [security] key '{sk}'", "gateway.toml")


VALID_BUS_TRANSPORTS = {"modbus_rtu", "modbus_tcp", "canfd", "scpi", "sim", "replay"}
VALID_BUS_URI_RE = re.compile(r"^(?:rtu|rtu-tcp|tcp|canfd|scpi|sim|replay)://.+")
VALID_MUX_URI_RE = re.compile(r"^tcp://.+")
MAX_CAN_NODE_ID = 0x1FFFFFFF
DEVMAP_V1_ROOT_KEYS = {"schema_version", "machine_id", "buses", "devices"}
DEVMAP_V2_ROOT_KEYS = {"schema_version", "machine_id", "buses", "boards", "bindings"}
DEVMAP_BUS_KEYS = {"transport", "uri", "shared", "mux_listen_uri", "command_delay_ms", "timeout_ms"}
DEVMAP_V2_BOARD_KEYS = {"bus_id", "address", "model", "params"}
DEVMAP_V2_BINDING_KEYS = {"domain_instance", "backend", "params"}


def _validate_device_map(dmap: dict[str, Any], report: ValidationReport) -> set[str]:
    buses = dmap.get("buses", {})
    bound_domains: set[str] = set()
    mid = dmap.get("machine_id")
    if not isinstance(mid, str) or not mid.strip():
        _add(report, "ERROR", "DEVMAP_BAD_MACHINE_ID", "device_map missing non-empty string machine_id", "device_map.toml")
    if not isinstance(buses, dict) or not buses:
        _add(report, "ERROR", "DEVMAP_BAD_BUSES", "[buses] must be a non-empty table", "device_map.toml")
        return bound_domains

    for bus_id, bcfg in buses.items():
        if not isinstance(bus_id, str) or not bus_id or not isinstance(bcfg, dict):
            _add(report, "ERROR", "DEVMAP_BAD_BUS_ENTRY", f"bus '{bus_id}' must be a table", "device_map.toml")
            continue
        for bk in bcfg:
            if bk not in DEVMAP_BUS_KEYS:
                _add(
                    report,
                    "ERROR",
                    "DEVMAP_UNKNOWN_BUS_KEY",
                    f"bus '{bus_id}' contains unknown key '{bk}'",
                    "device_map.toml",
                )
        uri = bcfg.get("uri")
        if not isinstance(uri, str) or not VALID_BUS_URI_RE.match(uri):
            _add(
                report,
                "ERROR",
                "DEVMAP_BAD_BUS_URI",
                f"bus '{bus_id}' has invalid uri {uri!r} (expected scheme rtu|rtu-tcp|tcp|canfd|scpi|sim|replay://...)",
                "device_map.toml",
            )
        if "transport" in bcfg:
            transport = bcfg["transport"]
            if not isinstance(transport, str) or transport not in VALID_BUS_TRANSPORTS:
                _add(
                    report,
                    "ERROR",
                    "DEVMAP_BAD_BUS_TRANSPORT",
                    f"bus '{bus_id}' has invalid transport {transport!r}",
                    "device_map.toml",
                )
        if "mux_listen_uri" in bcfg:
            mux = bcfg["mux_listen_uri"]
            if not isinstance(mux, str) or (mux != "" and not VALID_MUX_URI_RE.match(mux)):
                _add(
                    report,
                    "ERROR",
                    "DEVMAP_BAD_MUX_URI",
                    f"bus '{bus_id}' mux_listen_uri {mux!r} must use tcp:// scheme",
                    "device_map.toml",
                )

    sv = dmap.get("schema_version", 1)
    if isinstance(sv, bool) or not isinstance(sv, int):
        _add(
            report,
            "ERROR",
            "DEVMAP_BAD_SCHEMA_VERSION",
            f"schema_version={sv!r} must be an integer (1 or 2)",
            "device_map.toml",
        )
        return bound_domains

    if sv == 1:
        for rk in dmap:
            if rk not in DEVMAP_V1_ROOT_KEYS:
                _add(
                    report,
                    "ERROR",
                    "DEVMAP_UNKNOWN_ROOT_KEY",
                    f"disallowed root key '{rk}' in device_map schema_version=1",
                    "device_map.toml",
                )
        if "devices" not in dmap:
            _add(report, "ERROR", "DEVMAP_MISSING_DEVICES", "device_map v1 requires [[devices]] list", "device_map.toml")
            return bound_domains
        devices = dmap["devices"]
        if not isinstance(devices, list):
            _add(report, "ERROR", "DEVMAP_BAD_DEVICES", "[[devices]] must be a list", "device_map.toml")
            return bound_domains

        seen_bus_unit: dict[tuple[str, int], str] = {}
        for idx, dev in enumerate(devices):
            if not isinstance(dev, dict):
                _add(report, "ERROR", "DEVMAP_BAD_DEVICE_ENTRY", f"devices[{idx}] must be a table", "device_map.toml")
                continue
            bus_id = dev.get("bus_id")
            unit_id = dev.get("unit_id")
            dom = dev.get("domain_instance")
            cid = str(dev.get("component_id", f"devices[{idx}]"))
            if not isinstance(bus_id, str) or bus_id not in buses:
                _add(
                    report,
                    "ERROR",
                    "DEVMAP_UNKNOWN_BUS",
                    f"device '{cid}' references undefined bus_id '{bus_id}'",
                    "device_map.toml",
                )
            if not isinstance(unit_id, int) or isinstance(unit_id, bool) or not (0 <= unit_id <= 255):
                _add(
                    report,
                    "ERROR",
                    "DEVMAP_BAD_UNIT_ID",
                    f"device '{cid}' has invalid unit_id {unit_id!r}",
                    "device_map.toml",
                )
            elif isinstance(bus_id, str):
                key = (bus_id, unit_id)
                if key in seen_bus_unit:
                    _add(
                        report,
                        "ERROR",
                        "DEVMAP_DUPLICATE_BUS_UNIT",
                        f"duplicate (bus_id='{bus_id}', unit_id={unit_id}) between '{seen_bus_unit[key]}' and '{cid}'",
                        "device_map.toml",
                    )
                else:
                    seen_bus_unit[key] = cid
            if isinstance(dom, str) and dom:
                bound_domains.add(_normalize_slow_control_domain(dom))
        return bound_domains

    if sv == 2:
        for rk in dmap:
            if rk not in DEVMAP_V2_ROOT_KEYS:
                _add(
                    report,
                    "ERROR",
                    "DEVMAP_UNKNOWN_ROOT_KEY",
                    f"disallowed root key '{rk}' in device_map schema_version=2",
                    "device_map.toml",
                )
        raw_boards = dmap.get("boards")
        boards: dict[str, dict[str, Any]] = {}
        if raw_boards is not None:
            if not isinstance(raw_boards, dict):
                _add(report, "ERROR", "DEVMAP_BAD_BOARDS", "[boards] must be a table", "device_map.toml")
            else:
                seen_board_slaves: dict[tuple[str, int], str] = {}
                seen_board_nodes: dict[tuple[str, int], str] = {}
                for board_id, brd in raw_boards.items():
                    if not isinstance(board_id, str) or not board_id or not isinstance(brd, dict):
                        _add(
                            report,
                            "ERROR",
                            "DEVMAP_BAD_BOARD_ENTRY",
                            f"board '{board_id}' must be a table",
                            "device_map.toml",
                        )
                        continue
                    for bk in brd:
                        if bk not in DEVMAP_V2_BOARD_KEYS:
                            _add(
                                report,
                                "ERROR",
                                "DEVMAP_UNKNOWN_BOARD_KEY",
                                f"board '{board_id}' contains unknown key '{bk}'",
                                "device_map.toml",
                            )
                    boards[board_id] = brd
                    bus_id = brd.get("bus_id")
                    if not isinstance(bus_id, str) or not bus_id or bus_id not in buses:
                        _add(
                            report,
                            "ERROR",
                            "DEVMAP_UNKNOWN_BUS",
                            f"board '{board_id}' references undefined bus_id '{bus_id}'",
                            "device_map.toml",
                        )
                    model = brd.get("model")
                    if not isinstance(model, str) or not model.strip():
                        _add(
                            report,
                            "ERROR",
                            "DEVMAP_BAD_BOARD_MODEL",
                            f"board '{board_id}' missing non-empty string model",
                            "device_map.toml",
                        )
                    addr = brd.get("address")
                    if not isinstance(addr, dict) or not addr:
                        _add(
                            report,
                            "ERROR",
                            "DEVMAP_BAD_BOARD_ADDRESS",
                            f"board '{board_id}' missing non-empty address table",
                            "device_map.toml",
                        )
                    else:
                        if "slave_id" in addr or "unit_id" in addr:
                            sid = addr["slave_id"] if "slave_id" in addr else addr["unit_id"]
                            if isinstance(sid, bool) or not isinstance(sid, int) or not (1 <= sid <= 247):
                                _add(
                                    report,
                                    "ERROR",
                                    "DEVMAP_BAD_SLAVE_ID",
                                    f"board '{board_id}' has invalid slave_id/unit_id {sid!r} (must be in [1, 247])",
                                    "device_map.toml",
                                )
                            elif isinstance(bus_id, str) and bus_id:
                                skey = (bus_id, sid)
                                if skey in seen_board_slaves:
                                    _add(
                                        report,
                                        "ERROR",
                                        "DEVMAP_DUPLICATE_BUS_SLAVE",
                                        f"duplicate (bus_id='{bus_id}', slave_id/unit_id={sid}) between '{seen_board_slaves[skey]}' and '{board_id}'",
                                        "device_map.toml",
                                    )
                                else:
                                    seen_board_slaves[skey] = board_id
                        if "node_id" in addr:
                            nid = addr["node_id"]
                            if isinstance(nid, bool) or not isinstance(nid, int) or not (0 <= nid <= MAX_CAN_NODE_ID):
                                _add(
                                    report,
                                    "ERROR",
                                    "DEVMAP_BAD_NODE_ID",
                                    f"board '{board_id}' has invalid node_id {nid!r} (must be in [0, 0x1FFFFFFF])",
                                    "device_map.toml",
                                )
                            elif isinstance(bus_id, str) and bus_id:
                                nkey = (bus_id, nid)
                                if nkey in seen_board_nodes:
                                    _add(
                                        report,
                                        "ERROR",
                                        "DEVMAP_DUPLICATE_BUS_NODE",
                                        f"duplicate (bus_id='{bus_id}', node_id={nid}) between '{seen_board_nodes[nkey]}' and '{board_id}'",
                                        "device_map.toml",
                                    )
                                else:
                                    seen_board_nodes[nkey] = board_id
                        if "endpoint" in addr:
                            ep = addr["endpoint"]
                            if not isinstance(ep, str) or not ep.strip():
                                _add(
                                    report,
                                    "ERROR",
                                    "DEVMAP_BAD_BOARD_ENDPOINT",
                                    f"board '{board_id}' address.endpoint must be a non-empty string",
                                    "device_map.toml",
                                )
                    if "params" in brd and not isinstance(brd["params"], dict):
                        _add(
                            report,
                            "ERROR",
                            "DEVMAP_BAD_BOARD_PARAMS",
                            f"board '{board_id}' params must be a table",
                            "device_map.toml",
                        )

        if "bindings" not in dmap or not isinstance(dmap["bindings"], list):
            _add(report, "ERROR", "DEVMAP_MISSING_BINDINGS", "device_map v2 requires [[bindings]] list", "device_map.toml")
            return bound_domains

        seen_domains: set[str] = set()
        for idx, bnd in enumerate(dmap["bindings"]):
            if not isinstance(bnd, dict):
                _add(
                    report,
                    "ERROR",
                    "DEVMAP_BAD_BINDING_ENTRY",
                    f"bindings[{idx}] must be a table",
                    "device_map.toml",
                )
                continue
            dom = bnd.get("domain_instance")
            label = dom if isinstance(dom, str) and dom.strip() else f"bindings[{idx}]"
            for bnk in bnd:
                if bnk not in DEVMAP_V2_BINDING_KEYS:
                    _add(
                        report,
                        "ERROR",
                        "DEVMAP_UNKNOWN_BINDING_KEY",
                        f"binding '{label}' contains unknown key '{bnk}'",
                        "device_map.toml",
                    )
            if not isinstance(dom, str) or not dom.strip():
                _add(
                    report,
                    "ERROR",
                    "DEVMAP_BAD_BINDING_DOMAIN",
                    f"bindings[{idx}] missing non-empty domain_instance",
                    "device_map.toml",
                )
            elif dom in seen_domains:
                _add(
                    report,
                    "ERROR",
                    "DEVMAP_DUPLICATE_DOMAIN_BINDING",
                    f"duplicate binding for domain_instance '{dom}'",
                    "device_map.toml",
                )
            else:
                seen_domains.add(dom)
                bound_domains.add(_normalize_slow_control_domain(dom))

            backend = bnd.get("backend")
            if not isinstance(backend, str) or not backend.strip():
                _add(
                    report,
                    "ERROR",
                    "DEVMAP_BAD_BINDING_BACKEND",
                    f"binding '{label}' missing non-empty backend",
                    "device_map.toml",
                )

            if "params" in bnd:
                params = bnd["params"]
                if not isinstance(params, dict):
                    _add(
                        report,
                        "ERROR",
                        "DEVMAP_BAD_BINDING_PARAMS",
                        f"binding '{label}' params must be a table",
                        "device_map.toml",
                    )
                else:
                    bref = params.get("board")
                    if bref is not None:
                        if not isinstance(bref, str):
                            _add(
                                report,
                                "ERROR",
                                "DEVMAP_BAD_BOARD_REF",
                                f"binding '{label}' params.board must be a string",
                                "device_map.toml",
                            )
                        elif bref and bref not in boards:
                            _add(
                                report,
                                "ERROR",
                                "DEVMAP_UNKNOWN_BOARD",
                                f"binding '{label}' references unknown board '{bref}'",
                                "device_map.toml",
                            )
                    channels = params.get("channels")
                    if isinstance(channels, list):
                        for cidx, ch in enumerate(channels):
                            if isinstance(ch, dict) and "board" in ch:
                                cbref = ch["board"]
                                if not isinstance(cbref, str):
                                    _add(
                                        report,
                                        "ERROR",
                                        "DEVMAP_BAD_BOARD_REF",
                                        f"binding '{label}' params.channels[{cidx}].board must be a string",
                                        "device_map.toml",
                                    )
                                elif cbref and cbref not in boards:
                                    _add(
                                        report,
                                        "ERROR",
                                        "DEVMAP_UNKNOWN_BOARD",
                                        f"binding '{label}' channel[{cidx}] references unknown board '{cbref}'",
                                        "device_map.toml",
                                    )
        return bound_domains

    _add(
        report,
        "ERROR",
        "DEVMAP_BAD_SCHEMA_VERSION",
        f"unsupported schema_version={sv!r} (expected 1 or 2)",
        "device_map.toml",
    )
    return bound_domains


def _validate_site_config(site_dir: pathlib.Path, report: ValidationReport) -> tuple[int | None, set[int]]:
    report.files_checked.append(site_dir.name + "/")
    layer_nr: int | None = None
    active_layers: set[int] = set()

    sys_json = site_dir / "system.json"
    if not sys_json.is_file():
        _add(report, "ERROR", "SITE_MISSING_SYSTEM_JSON", f"missing {sys_json.name} in {site_dir.name}/", "site_config/system.json")
    else:
        try:
            sj = json.loads(sys_json.read_text(encoding="utf-8"))
            geom = sj.get("geometry", {})
            ln = geom.get("layer_nr")
            if isinstance(ln, int) and ln > 0:
                layer_nr = ln
            else:
                _add(report, "ERROR", "SITE_BAD_LAYER_NR", f"invalid geometry.layer_nr={ln!r}", "site_config/system.json")
        except Exception as exc:
            _add(report, "ERROR", "SITE_SYSTEM_JSON_PARSE", f"failed to parse system.json: {exc}", "site_config/system.json")

    lm_csv = site_dir / "link_mapping.csv"
    if not lm_csv.is_file():
        _add(report, "ERROR", "SITE_MISSING_LINK_MAPPING", f"missing {lm_csv.name} in {site_dir.name}/", "site_config/link_mapping.csv")
    else:
        try:
            with lm_csv.open("r", encoding="utf-8") as fh:
                reader = csv.DictReader(fh)
                for row in reader:
                    norm = {k.strip(): (v.strip() if isinstance(v, str) else "") for k, v in row.items() if k}
                    if "layer" in norm and norm["layer"]:
                        lv = int(norm["layer"])
                        if lv >= 0:
                            active_layers.add(lv)
        except Exception as exc:
            _add(report, "ERROR", "SITE_LINK_MAPPING_PARSE", f"failed to parse link_mapping.csv: {exc}", "site_config/link_mapping.csv")

    ch_dir = site_dir / "channel_mapping"
    if not ch_dir.is_dir() or not list(ch_dir.glob("*.csv")):
        _add(report, "ERROR", "SITE_MISSING_CHANNEL_MAPPING", "missing channel_mapping/*.csv", "site_config/channel_mapping")

    if layer_nr is not None and active_layers and len(active_layers) != layer_nr:
        _add(
            report,
            "ERROR",
            "SITE_LAYER_LINK_MISMATCH",
            f"system.json layer_nr={layer_nr} != active layers in link_mapping.csv ({sorted(active_layers)})",
            "site_config/system.json",
            "site_config/link_mapping.csv",
        )
    return layer_nr, active_layers


def validate_station_bundle(config_dir: str | os.PathLike[str]) -> ValidationReport:
    cfg_path = pathlib.Path(config_dir).expanduser().resolve()
    report = ValidationReport(config_dir=str(cfg_path))
    if not cfg_path.is_dir():
        _add(report, "ERROR", "CONFIG_DIR_MISSING", f"config directory not found: {cfg_path}")
        return report

    # 1. Parse present files in the station bundle.
    env: dict[str, str] = {}
    env_file = cfg_path / "muon.env"
    if env_file.is_file():
        report.files_checked.append("muon.env")
        env = _parse_env_file(env_file)

    topo = _load_toml(cfg_path / "station_topology.toml", report) if (cfg_path / "station_topology.toml").is_file() else None
    extrinsics_cond = (
        _load_toml(cfg_path / "station.extrinsics.cond.toml", report)
        if (cfg_path / "station.extrinsics.cond.toml").is_file()
        else None
    )
    dmap = _load_toml(cfg_path / "device_map.toml", report) if (cfg_path / "device_map.toml").is_file() else None
    gw = _load_toml(cfg_path / "gateway.toml", report) if (cfg_path / "gateway.toml").is_file() else None
    pipe = _load_toml(cfg_path / "pipeline.toml", report) if (cfg_path / "pipeline.toml").is_file() else None
    qc = _load_toml(cfg_path / "qc.toml", report) if (cfg_path / "qc.toml").is_file() else None

    camp_path = _find_campaign_file(cfg_path)
    camp = _load_toml(camp_path, report) if camp_path is not None else None
    camp_name = camp_path.name if camp_path is not None else "campaign.toml"

    site_dir: pathlib.Path | None = None
    if (cfg_path / "site_config").is_dir():
        site_dir = cfg_path / "site_config"
    elif env.get("MUON_PIPE_SITE_CONFIG") and pathlib.Path(env["MUON_PIPE_SITE_CONFIG"]).is_dir():
        site_dir = pathlib.Path(env["MUON_PIPE_SITE_CONFIG"])

    if not report.files_checked and site_dir is None:
        _add(report, "ERROR", "EMPTY_BUNDLE", f"no recognized station configuration files found in {cfg_path}")
        return report

    # 2. Individual file checks.
    if env:
        mode = env.get("MUON_STATION_MODE")
        if mode and mode not in VALID_STATION_MODES:
            _add(report, "ERROR", "ENV_BAD_STATION_MODE", f"MUON_STATION_MODE='{mode}' not in {sorted(VALID_STATION_MODES)}", "muon.env")
        conv = env.get("MUON_DAQ_THRESHOLD_CONVENTION")
        if conv and conv not in VALID_CONVENTIONS:
            _add(report, "ERROR", "ENV_BAD_CONVENTION", f"MUON_DAQ_THRESHOLD_CONVENTION='{conv}' not in {sorted(VALID_CONVENTIONS)}", "muon.env")
        chips = _parse_nonneg_int(env, "MUON_DAQ_CHIPS_PER_ADM", report)
        if chips is not None and not (1 <= chips <= 255):
            _add(report, "ERROR", "ENV_BAD_CHIPS_PER_ADM", f"MUON_DAQ_CHIPS_PER_ADM={chips} must be in [1, 255]", "muon.env")

        seg_b = _parse_nonneg_int(env, "MUON_DAQ_SEGMENT_MAX_BYTES", report)
        ret_n = _parse_nonneg_int(env, "MUON_DAQ_MAX_RETAINED_SEGMENTS", report)
        ret_b = _parse_nonneg_int(env, "MUON_DAQ_MAX_RETAINED_BYTES", report)
        trk_b = _parse_nonneg_int(env, "MUON_TRACKS_MAX_SEGMENT_BYTES", report)
        trk_n = _parse_nonneg_int(env, "MUON_TRACKS_MAX_RETAINED_SEGMENTS", report)
        _parse_nonneg_int(env, "MUON_TRACKS_MAX_SEGMENT_SECONDS", report)
        sql_r = _parse_nonneg_int(env, "MUON_TELEM_MAX_ROWS", report)
        _parse_nonneg_int(env, "MUON_TELEM_MAX_SPOOL_BYTES", report)

        if ret_b is not None and ret_b > EMMC_WARN_BYTES:
            _add(report, "WARN", "EMMC_BUDGET_HIGH", f"MUON_DAQ_MAX_RETAINED_BYTES={ret_b} exceeds 16 GiB eMMC guidance", "muon.env")
        if seg_b and ret_n and (seg_b * ret_n) > EMMC_WARN_BYTES and (ret_b is None or ret_b == 0):
            _add(report, "WARN", "EMMC_BUDGET_HIGH", f"DAQ segment budget ({seg_b * ret_n} B) exceeds 16 GiB eMMC guidance", "muon.env")
        if trk_b and trk_n and (trk_b * trk_n) > EMMC_WARN_BYTES:
            _add(report, "WARN", "EMMC_BUDGET_HIGH", f"Track segment budget ({trk_b * trk_n} B) exceeds 16 GiB eMMC guidance", "muon.env")
        if sql_r is not None and sql_r > SQLITE_WARN_ROWS:
            _add(report, "WARN", "EMMC_BUDGET_HIGH", f"MUON_TELEM_MAX_ROWS={sql_r} exceeds 5M row eMMC guidance", "muon.env")

    bound_domains: set[str] = set()
    if dmap is not None:
        bound_domains = _validate_device_map(dmap, report)

    if gw is not None:
        _validate_gateway(gw, report)

    layer_nr: int | None = None
    if site_dir is not None:
        layer_nr, _ = _validate_site_config(site_dir, report)

    if camp is not None:
        c_conv = camp.get("firmware_convention")
        if c_conv is not None and c_conv not in VALID_CONVENTIONS:
            _add(report, "ERROR", "CAMPAIGN_BAD_CONVENTION", f"firmware_convention='{c_conv}' invalid", camp_name)
        hw_pol = camp.get("hardware_threshold_policy")
        if hw_pol is not None and hw_pol not in {"frozen", "safety_guard_only", "monitor_only", "drift_trend", "adaptive_bounded", "rate_stabilized"}:
            _add(report, "ERROR", "CAMPAIGN_BAD_HW_POLICY", f"hardware_threshold_policy='{hw_pol}' invalid", camp_name)
        re_pol = camp.get("rethreshold_policy")
        if re_pol is not None and re_pol not in {"frozen", "drift_deadband", "monitor_only"}:
            _add(report, "ERROR", "CAMPAIGN_BAD_RETHRESH_POLICY", f"rethreshold_policy='{re_pol}' invalid", camp_name)

    if topo is not None:
        if "site" in topo or "site_origin_id" in topo:
            _add(
                report,
                "ERROR",
                "TOPO_LEGACY_SITE_FORBIDDEN",
                "legacy [site] / site_origin_id is forbidden in station_topology.toml (OD-05); migrate pose to station.extrinsics in v3 conditions",
                "station_topology.toml",
            )
        if extrinsics_cond is None:
            _add(
                report,
                "WARN",
                "TOPO_MISSING_EXTRINSICS_COND",
                "station.extrinsics.cond.toml missing alongside station_topology.toml (OD-05)",
                "station.extrinsics.cond.toml",
            )
        safety = topo.get("safety")
        if safety is not None:
            if not isinstance(safety, dict):
                _add(
                    report,
                    "ERROR",
                    "TOPO_BAD_SAFETY",
                    "[safety] in station_topology.toml must be a TOML table",
                    "station_topology.toml",
                )
            else:
                sw = safety.get("stale_warn_s")
                si = safety.get("stale_interlock_s")
                sw_ok = True
                si_ok = True
                if sw is not None:
                    if isinstance(sw, bool) or not isinstance(sw, (int, float)) or sw <= 0:
                        sw_ok = False
                        _add(
                            report,
                            "ERROR",
                            "TOPO_BAD_STALE_WARN",
                            f"safety.stale_warn_s={sw!r} must be a positive number",
                            "station_topology.toml",
                        )
                if si is not None:
                    if isinstance(si, bool) or not isinstance(si, (int, float)) or si <= 0:
                        si_ok = False
                        _add(
                            report,
                            "ERROR",
                            "TOPO_BAD_STALE_INTERLOCK",
                            f"safety.stale_interlock_s={si!r} must be a positive number",
                            "station_topology.toml",
                        )
                if sw is not None and si is not None and sw_ok and si_ok and si < sw:
                    _add(
                        report,
                        "ERROR",
                        "TOPO_STALE_THRESHOLD_ORDER",
                        f"safety.stale_interlock_s={si} must be >= safety.stale_warn_s={sw}",
                        "station_topology.toml",
                    )
        if "domains" in topo and not isinstance(topo["domains"], dict):
            _add(
                report,
                "ERROR",
                "TOPO_BAD_DOMAINS",
                "'domains' in station_topology.toml must be a TOML table",
                "station_topology.toml",
            )
        else:
            domains = topo.get("domains", {})
            if isinstance(domains, dict):
                def _validate_domain_slot(slot_name: str, dcfg: dict[str, Any]) -> None:
                    pres = dcfg.get("presence")
                    if pres not in VALID_PRESENCE:
                        _add(report, "ERROR", "TOPO_BAD_PRESENCE", f"domains.{slot_name}.presence='{pres}' invalid", "station_topology.toml")
                    if "rpc_endpoint" in dcfg:
                        _add(
                            report,
                            "WARN",
                            "IPC_NONCANONICAL_UDS_NAME",
                            f"domains.{slot_name} uses retired key 'rpc_endpoint'; migrate to 'control_endpoint' (ADR-033)",
                            "station_topology.toml",
                        )
                    if pres != "disabled":
                        for ep_key, bus_kind in (
                            ("control_endpoint", "control"),
                            ("rpc_endpoint", "control"),
                            ("state_endpoint", "state"),
                            ("data_endpoint", "data"),
                        ):
                            ep_val = dcfg.get(ep_key)
                            if isinstance(ep_val, str) and ep_val.strip():
                                _validate_ipc_uri_canonical(
                                    ep_val.strip(),
                                    bus_kind,
                                    f"domains.{slot_name}.{ep_key}",
                                    "station_topology.toml",
                                    report,
                                )

                for dname, dcfg in domains.items():
                    if not isinstance(dcfg, dict):
                        _add(
                            report,
                            "ERROR",
                            "TOPO_BAD_DOMAINS",
                            f"domains.{dname} must be a TOML table",
                            "station_topology.toml",
                        )
                        continue
                    if (
                        dname in ("env", "vibration")
                        and "presence" not in dcfg
                        and "control_endpoint" not in dcfg
                        and "rpc_endpoint" not in dcfg
                        and "url" not in dcfg
                    ):
                        for subname, subcfg in dcfg.items():
                            if not isinstance(subcfg, dict):
                                _add(
                                    report,
                                    "ERROR",
                                    "TOPO_BAD_DOMAINS",
                                    f"domains.{dname}.{subname} must be a TOML table",
                                    "station_topology.toml",
                                )
                                continue
                            _validate_domain_slot(f"{dname}.{subname}", subcfg)
                    else:
                        _validate_domain_slot(dname, dcfg)

    if extrinsics_cond is not None:
        ctype = extrinsics_cond.get("condition_type")
        params = extrinsics_cond.get("params")
        if ctype != "station.extrinsics" or not isinstance(params, dict):
            _add(
                report,
                "ERROR",
                "EXTRINSICS_COND_INVALID",
                "station.extrinsics.cond.toml must declare condition_type='station.extrinsics' and [params]",
                "station.extrinsics.cond.toml",
            )
        else:
            for req_key in ("parent_frame_id", "child_frame_id", "site_origin_id", "t_m", "q_xyzw"):
                if req_key not in params:
                    _add(
                        report,
                        "ERROR",
                        "EXTRINSICS_COND_MISSING_FIELD",
                        f"station.extrinsics.cond.toml [params] missing '{req_key}'",
                        "station.extrinsics.cond.toml",
                    )

    # 3. Cross-file invariant checks.
    # 3a. IPC Socket Consistency: station_topology.toml <-> gateway.toml <-> muon.env
    if topo is not None and gw is not None:
        domains = topo.get("domains", {}) if isinstance(topo.get("domains"), dict) else {}
        bb = gw.get("backbone", {}) if isinstance(gw.get("backbone"), dict) else {}
        gw_ctrls = bb.get("control_endpoints", {}) if isinstance(bb.get("control_endpoints"), dict) else {}
        gw_states = set(bb.get("state_endpoints", [])) if isinstance(bb.get("state_endpoints"), list) else set()

        pair_checks = [("daq", "daq"), ("dqm", "pipeline")]
        for topo_dom, gw_svc in pair_checks:
            dcfg = domains.get(topo_dom)
            if isinstance(dcfg, dict) and dcfg.get("presence") != "disabled":
                t_ctrl = dcfg.get("control_endpoint") or dcfg.get("rpc_endpoint")
                g_ctrl = gw_ctrls.get(gw_svc)
                if t_ctrl and g_ctrl and t_ctrl != g_ctrl:
                    _add(
                        report,
                        "ERROR",
                        "IPC_CONTROL_MISMATCH",
                        f"station_topology domains.{topo_dom} control_endpoint='{t_ctrl}' != gateway control_endpoints.{gw_svc}='{g_ctrl}'",
                        "station_topology.toml",
                        "gateway.toml",
                    )
                t_state = dcfg.get("state_endpoint")
                if t_state and gw_states and t_state not in gw_states:
                    _add(
                        report,
                        "ERROR",
                        "IPC_STATE_MISMATCH",
                        f"station_topology domains.{topo_dom}.state_endpoint='{t_state}' missing from gateway state_endpoints",
                        "station_topology.toml",
                        "gateway.toml",
                    )

    if env.get("MUON_RUNTIME_DIR") and gw is not None:
        rdir = env["MUON_RUNTIME_DIR"].rstrip("/")
        bb = gw.get("backbone", {}) if isinstance(gw.get("backbone"), dict) else {}
        for svc, uri in (bb.get("control_endpoints") or {}).items():
            if isinstance(uri, str) and uri.startswith("ipc://") and not uri.startswith(f"ipc://{rdir}/"):
                _add(
                    report,
                    "ERROR",
                    "IPC_RUNTIME_DIR_MISMATCH",
                    f"gateway control_endpoints.{svc}='{uri}' does not match MUON_RUNTIME_DIR='{rdir}'",
                    "muon.env",
                    "gateway.toml",
                )

    # 3b. DAQ / Campaign / Site-Config Consistency
    env_conv = env.get("MUON_DAQ_THRESHOLD_CONVENTION")
    camp_conv = camp.get("firmware_convention") if isinstance(camp, dict) else None
    if env_conv and camp_conv and env_conv != camp_conv:
        _add(
            report,
            "ERROR",
            "CONVENTION_MISMATCH",
            f"muon.env MUON_DAQ_THRESHOLD_CONVENTION='{env_conv}' != {camp_name} firmware_convention='{camp_conv}'",
            "muon.env",
            camp_name,
        )

    env_tl = _parse_nonneg_int(env, "MUON_DAQ_TRIGGER_LAYERS", report)
    env_fs = _parse_nonneg_int(env, "MUON_DAQ_FIRED_STRIPS", report)
    camp_trig = camp.get("trigger", {}) if isinstance(camp, dict) and isinstance(camp.get("trigger"), dict) else {}
    camp_tl = camp_trig.get("trigger_layers") if isinstance(camp_trig.get("trigger_layers"), int) else None
    camp_fs = camp_trig.get("fired_strips") if isinstance(camp_trig.get("fired_strips"), int) else None

    if env_tl is not None and camp_tl is not None and env_tl != camp_tl:
        _add(
            report,
            "ERROR",
            "TRIGGER_LAYERS_MISMATCH",
            f"muon.env MUON_DAQ_TRIGGER_LAYERS={env_tl} != {camp_name} trigger.trigger_layers={camp_tl}",
            "muon.env",
            camp_name,
        )
    if env_fs is not None and camp_fs is not None and env_fs != camp_fs:
        _add(
            report,
            "ERROR",
            "FIRED_STRIPS_MISMATCH",
            f"muon.env MUON_DAQ_FIRED_STRIPS={env_fs} != {camp_name} trigger.fired_strips={camp_fs}",
            "muon.env",
            camp_name,
        )

    eff_tl = camp_tl if camp_tl is not None else env_tl
    if layer_nr is not None and eff_tl is not None and eff_tl > layer_nr:
        _add(
            report,
            "ERROR",
            "TRIGGER_LAYERS_EXCEEDS_GEOMETRY",
            f"trigger_layers={eff_tl} exceeds site_config geometry layer_nr={layer_nr}",
            camp_name if camp_tl is not None else "muon.env",
            "site_config/system.json",
        )

    # 3c. Pipeline / DUT layers vs geometry
    if pipe is not None:
        cond = pipe.get("conditions", {})
        if isinstance(cond, dict) and "dut_layers" in cond:
            duts = cond["dut_layers"]
            if not isinstance(duts, list) or not all(isinstance(x, int) and not isinstance(x, bool) and x >= 0 for x in duts):
                _add(report, "ERROR", "PIPELINE_BAD_DUT_LAYERS", "[conditions].dut_layers must be non-negative integers", "pipeline.toml")
            elif layer_nr is not None:
                for dl in duts:
                    if dl >= layer_nr:
                        _add(
                            report,
                            "ERROR",
                            "DUT_LAYER_OUT_OF_RANGE",
                            f"pipeline.toml dut_layer={dl} >= site_config layer_nr={layer_nr}",
                            "pipeline.toml",
                            "site_config/system.json",
                        )

    # 3d. Slow-Control Topology vs device_map.toml (in gen1 mode or when device_map.toml present)
    station_mode = env.get("MUON_STATION_MODE", "gen1")
    if topo is not None and station_mode == "gen1":
        domains = topo.get("domains", {}) if isinstance(topo.get("domains"), dict) else {}
        flat_domains: list[tuple[str, dict[str, Any]]] = []
        for dname, dcfg in domains.items():
            if not isinstance(dcfg, dict):
                continue
            if (
                "presence" not in dcfg
                and "control_endpoint" not in dcfg
                and "rpc_endpoint" not in dcfg
                and "url" not in dcfg
            ):
                for subname, subcfg in dcfg.items():
                    if isinstance(subcfg, dict):
                        flat_domains.append((f"{dname}/{subname}", subcfg))
            else:
                flat_domains.append((dname, dcfg))
        for raw_dname, dcfg in flat_domains:
            dname = _normalize_slow_control_domain(raw_dname)
            base_domain = dname.split("/")[0]
            if dname not in SLOW_CONTROL_DOMAINS and base_domain not in SLOW_CONTROL_DOMAINS:
                continue
            if dcfg.get("presence") == "required":
                if dmap is None:
                    _add(
                        report,
                        "ERROR",
                        "MISSING_DEVICE_MAP",
                        f"required slow-control domain '{dname}' has no device_map.toml",
                        "station_topology.toml",
                    )
                elif dname not in bound_domains and (
                    "/" in dname or not any(b.startswith(dname + "/") for b in bound_domains)
                ):
                    _add(
                        report,
                        "ERROR",
                        "MISSING_REQUIRED_DEVICE",
                        f"required slow-control domain '{dname}' in station_topology.toml has no binding in device_map.toml",
                        "station_topology.toml",
                        "device_map.toml",
                    )

    # Silence unused qc parse variable while ensuring qc.toml was parsed above.
    _ = qc
    return report


def format_report_text(report: ValidationReport, strict: bool = False) -> str:
    lines = [
        f"muon station validate: {report.config_dir}",
        f"  files  : {', '.join(report.files_checked) if report.files_checked else '(none)'}",
        f"  status : {'PASS' if report.ok(strict=strict) else 'FAIL'} "
        f"(errors={report.errors}, warnings={report.warnings})",
    ]
    for f in report.findings:
        fspec = f" [{' '.join(f.files)}]" if f.files else ""
        lines.append(f"  [{f.severity}] {f.code}{fspec}: {f.message}")
    return "\n".join(lines) + "\n"
