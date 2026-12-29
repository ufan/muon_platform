#!/usr/bin/env python3
"""Standard L1 S-Curve Threshold & Cosmic Track-Purity Working-Point Scanner.

Supports both `field_relative` (0x4000 mask, e.g. `shentie-device-4`) and `lab_absolute`
(0x000000 mask, e.g. `jw-muon-150test`) FX3/ADM front-ends running under `~/muon-bench`
(`--profile daq` or `--profile daq-pipe`).

Workflow:
  1. Uses an existing `planar.pedestal.cond.ecsv` (or captures a fresh `0x0F` baseline via
     `--capture-baseline-s` + `muon-pipe calibrate`).
  2. Sweeps `k_sigma` across `--k-values` (e.g. `2.4,2.6,2.8,3.0,3.25,3.5,3.75,4.0,4.5,5.0`),
     building a deterministic 4-col wire CSV via `muon-pipe build-thresholds` and applying it
     online via `muonctl daq set-thresholds`.
  3. Dwells `--dwell-s` seconds per point, recording:
       - 3-ADM trigger rate (Hz) & WireFx3 CRC error delta (`muonctl daq status --json`)
       - Online 3D track rate (Hz) & track-per-trigger purity when `muon-piped` is active
         (`muonctl pipe status --json`)
  4. Selects the recommended operating `k_sigma` working point (lowest `k_sigma` past the
     electronic noise knee achieving `crc_errors == 0` and `track_purity >= --min-purity`, or
     entering the `< --noise-floor-hz` plateau in HV-off electronic noise scans) and writes
     `scurve_scan.json` + optional `scurve_scan.png`.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import subprocess
import sys
import time
from typing import Any


def _run_json(cmd: list[str], env: dict[str, str]) -> dict[str, Any]:
    out = subprocess.check_output(cmd, env=env, text=True)
    return json.loads(out)


def _daq_counters(muonctl: str, env: dict[str, str]) -> dict[str, Any]:
    st = _run_json([muonctl, "daq", "status", "--json"], env=env)
    return {
        "state": st.get("state", ""),
        "valid_frames": int(st.get("valid_frames", 0)),
        "crc_errors": int(st.get("crc_errors", 0)),
        "dropped_frames": int(st.get("dropped_frames", 0)),
        "online_adm_mask": int(st.get("online_adm_mask", 0)),
    }


def _pipe_counters(muonctl: str, env: dict[str, str]) -> dict[str, Any] | None:
    res = subprocess.run([muonctl, "pipe", "status", "--json"], env=env, capture_output=True, text=True)
    if res.returncode != 0:
        return None
    try:
        doc = json.loads(res.stdout)
    except ValueError:
        return None
    sat_digis = 0.0
    for st in doc.get("stages", []):
        if st.get("stageId") == "ped_sub" or st.get("stage_id") == "ped_sub":
            gauges = st.get("customGauges") or st.get("custom_gauges") or {}
            if isinstance(gauges, dict):
                sat_digis = float(gauges.get("adc_saturated_digis", 0.0))
    return {
        "total_events": int(doc.get("totalEvents", doc.get("total_events", 0))),
        "total_tracks": int(doc.get("totalTracks", doc.get("total_tracks", 0))),
        "adc_saturated_digis": sat_digis,
    }


def recommend_working_point(
    points: list[dict[str, Any]],
    *,
    hv_on: bool,
    min_purity: float,
    noise_floor_hz: float,
) -> dict[str, Any]:
    ordered = sorted(points, key=lambda p: float(p["k_sigma"]))
    clean = [p for p in ordered if int(p.get("crc_errors_delta", 0)) == 0]
    if not clean:
        return {"recommended_k_sigma": None, "reason": "All scan points observed non-zero CRC errors"}

    if not hv_on:
        for pt in clean:
            if float(pt["trigger_rate_hz"]) <= noise_floor_hz:
                rec = round(float(pt["k_sigma"]) + 0.25, 3)
                return {
                    "recommended_k_sigma": rec,
                    "electronic_noise_wall_k_sigma": pt["k_sigma"],
                    "reason": (
                        f"HV-off electronic noise floor (<= {noise_floor_hz} Hz) reached at "
                        f"k_sigma={pt['k_sigma']}; adding +0.25 sigma safety margin -> {rec}"
                    ),
                }
        return {
            "recommended_k_sigma": clean[-1]["k_sigma"],
            "reason": "Electronic noise remained above floor across scanned range; picked highest k_sigma",
        }

    with_pipe = [p for p in clean if p.get("track_purity") is not None]
    if with_pipe:
        plateau = [p for p in with_pipe if float(p["track_purity"]) >= min_purity and float(p["track_rate_hz"]) > 0.2]
        if plateau:
            best = max(plateau, key=lambda p: float(p["track_rate_hz"]))
            return {
                "recommended_k_sigma": best["k_sigma"],
                "expected_trigger_rate_hz": best["trigger_rate_hz"],
                "expected_track_rate_hz": best["track_rate_hz"],
                "expected_track_purity": best["track_purity"],
                "reason": (
                    f"Maximizes 3D cosmic track yield ({best['track_rate_hz']:.2f} Hz) on the high-purity "
                    f"plateau (purity={best['track_purity']*100:.1f}% >= {min_purity*100:.0f}%, 0 CRC errors)"
                ),
            }

    # Fallback knee detection on trigger rate log-slope when muon-piped is not running.
    for idx in range(1, len(clean)):
        r_prev = max(float(clean[idx - 1]["trigger_rate_hz"]), 1e-3)
        r_cur = max(float(clean[idx]["trigger_rate_hz"]), 1e-3)
        dk = max(float(clean[idx]["k_sigma"]) - float(clean[idx - 1]["k_sigma"]), 1e-3)
        rel_drop_per_sigma = abs(r_prev - r_cur) / (r_prev * dk)
        if rel_drop_per_sigma < 0.65 and r_cur < 25.0:
            return {
                "recommended_k_sigma": clean[idx]["k_sigma"],
                "expected_trigger_rate_hz": clean[idx]["trigger_rate_hz"],
                "reason": "First trigger-rate plateau point past steep electronic noise wall",
            }
    return {
        "recommended_k_sigma": clean[-1]["k_sigma"],
        "reason": "No clear plateau detected; selected conservative highest k_sigma",
    }


def plot_scurve(report: dict[str, Any], out_png: pathlib.Path) -> None:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return

    pts = sorted(report["points"], key=lambda p: p["k_sigma"])
    ks = [p["k_sigma"] for p in pts]
    trig = [max(p["trigger_rate_hz"], 0.01) for p in pts]
    has_trk = any(p.get("track_rate_hz") is not None for p in pts)

    fig, ax1 = plt.subplots(figsize=(8.6, 5.2), dpi=160)
    ax1.plot(ks, trig, "o-", lw=2.0, color="#1D4ED8", label="3-Chamber Trigger Rate [Hz]")
    if has_trk:
        trk = [max(float(p.get("track_rate_hz") or 0.0), 0.01) for p in pts]
        ax1.plot(ks, trk, "s-", lw=2.0, color="#059669", label="Reconstructed 3D Track Rate [Hz]")
        ax2 = ax1.twinx()
        pur = [float(p.get("track_purity") or 0.0) * 100.0 for p in pts]
        ax2.plot(ks, pur, "^--", lw=1.6, color="#D97706", label="Track / Trigger Purity [%]")
        ax2.set_ylabel("Track / Trigger Purity [%]", color="#B45309")
        ax2.set_ylim(0, 105)

    rec_k = report.get("recommendation", {}).get("recommended_k_sigma")
    if rec_k is not None:
        ax1.axvline(float(rec_k), color="#DC2626", ls=":", lw=1.8, label=f"Recommended k_σ = {rec_k}")

    ax1.set_yscale("log")
    ax1.set_xlabel(f"Threshold Multiplier k_σ ({report['convention']}, fired_strips={report['fired_strips']})")
    ax1.set_ylabel("Rate [Hz] (log)")
    ax1.grid(True, ls="--", alpha=0.5)
    ax1.set_title(f"Muon L1 Threshold S-Curve & Purity Scan — {report['detector']}")
    ax1.legend(loc="upper right")
    fig.tight_layout()
    fig.savefig(out_png)
    plt.close(fig)


def main() -> int:
    ap = argparse.ArgumentParser(description="Automated L1 S-Curve threshold & track-purity scanner")
    ap.add_argument("--bench-dir", default=os.environ.get("MUON_BENCH_DIR", os.path.expanduser("~/muon-bench")))
    ap.add_argument("--pedestal", required=True, help="Path to planar.pedestal.cond.ecsv")
    ap.add_argument("--conditions-package", default="", help="Optional conditions package directory")
    ap.add_argument("--detector", default=os.environ.get("MUON_PIPE_DETECTOR", "shentie"))
    ap.add_argument("--convention", choices=("field_relative", "lab_absolute"),
                    default=os.environ.get("MUON_DAQ_THRESHOLD_CONVENTION", "field_relative"))
    ap.add_argument("--k-values", default="2.5,2.75,3.0,3.25,3.5,3.75,4.0,4.5,5.0")
    ap.add_argument("--fired-strips", type=int, default=2)
    ap.add_argument("--trigger-layers", type=int, default=3)
    ap.add_argument("--adc-gain-code", type=int, default=0, help="Optional ADAS1128 REG0 F[7:0] gain code (1..255)")
    ap.add_argument("--active-adms", type=int, default=3, help="Active ADM boards per trigger event (default: 3)")
    ap.add_argument("--dwell-s", type=float, default=15.0)
    ap.add_argument("--hv-on", action="store_true", default=True)
    ap.add_argument("--hv-off", action="store_false", dest="hv_on")
    ap.add_argument("--min-purity", type=float, default=0.70)
    ap.add_argument("--noise-floor-hz", type=float, default=0.2)
    ap.add_argument("-o", "--output-dir", required=True)
    args = ap.parse_args()

    bench_dir = pathlib.Path(args.bench_dir).expanduser().resolve()
    out_dir = pathlib.Path(args.output_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    muonctl = str(bench_dir / "bin" / "muonctl")
    muon_pipe = str(bench_dir / "bin" / "muon-pipe")
    run_dir = bench_dir / "run"
    env = dict(os.environ)
    env["MUON_BENCH_DIR"] = str(bench_dir)
    env["MUON_IPC_DIR"] = str(run_dir)
    env["MUON_DAQ_CONTROL"] = f"ipc://{run_dir}/muon-daq.control.ipc"
    env["MUON_DAQ_STATE"] = f"ipc://{run_dir}/muon-daq.state.ipc"
    env["MUON_PIPE_CONTROL"] = f"ipc://{run_dir}/muon-pipe.control.ipc"
    env["MUON_PIPE_STATE"] = f"ipc://{run_dir}/muon-pipe.state.ipc"
    env["PATH"] = f"{bench_dir / 'bin'}:{env.get('PATH', '/usr/bin:/bin')}"
    ld_parts = [str(bench_dir / "lib"), str(bench_dir / "lib64")]
    if (run_dir / "missing_syslibs").is_dir():
        ld_parts.append(str(run_dir / "missing_syslibs"))
    if env.get("LD_LIBRARY_PATH"):
        ld_parts.append(env["LD_LIBRARY_PATH"])
    env["LD_LIBRARY_PATH"] = ":".join(ld_parts)

    policy = "field_tbm_4sigma" if args.convention == "field_relative" else "lab_3sigma"
    k_list = [float(x.strip()) for x in args.k_values.split(",") if x.strip()]

    subprocess.run([muonctl, "daq", "--break-glass", "stop-run"], env=env, check=False)
    time.sleep(1.2)
    subprocess.run([muonctl, "daq", "--break-glass", "prepare"], env=env, check=True)
    points: list[dict[str, Any]] = []

    for k_val in k_list:
        tag = f"k_{k_val:.2f}".replace(".", "p")
        th_ecsv = out_dir / f"th_{tag}.cond.ecsv"
        th_wire = out_dir / f"daq_th_{tag}.csv"
        bcmd = [
            muon_pipe, "build-thresholds",
            "--pedestal", args.pedestal,
            "--policy", policy,
            "--k-sigma", str(k_val),
            "--detector", args.detector,
            "-o", str(th_ecsv),
            "--daq-th-csv", str(th_wire),
        ]
        if args.conditions_package:
            bcmd.extend(["--conditions-package", args.conditions_package])
        subprocess.run(bcmd, env=env, check=True)

        cfg_cmd = [
            muonctl, "daq", "--break-glass", "configure",
            "--work-mode", "cosmic",
            "--threshold-convention", args.convention,
            "--threshold-file", str(th_wire),
            "--trigger-layers", str(args.trigger_layers),
            "--threshold-count", str(args.fired_strips),
        ]
        if args.adc_gain_code > 0:
            cfg_cmd.extend(["--adc-gain-code", str(args.adc_gain_code)])
        subprocess.run(cfg_cmd, env=env, check=True)

        c0 = _daq_counters(muonctl, env)
        p0 = _pipe_counters(muonctl, env)
        t0 = time.monotonic()
        subprocess.run(
            [muonctl, "daq", "--break-glass", "start-run", "--mode", "cosmic", "--no-record-mcap"],
            env=env,
            check=True,
        )
        time.sleep(max(1.0, args.dwell_s))
        subprocess.run([muonctl, "daq", "--break-glass", "stop-run"], env=env, check=True)
        dt = max(1e-3, time.monotonic() - t0)
        time.sleep(1.2)
        c1 = _daq_counters(muonctl, env)
        p1 = _pipe_counters(muonctl, env)

        df = max(0, c1["valid_frames"] - c0["valid_frames"])
        trig_events = df / max(1, args.active_adms)
        trig_hz = round(trig_events / dt, 4)
        crc_d = max(0, c1["crc_errors"] - c0["crc_errors"])

        pt: dict[str, Any] = {
            "k_sigma": k_val,
            "dwell_s": round(dt, 3),
            "fx3_frames_delta": df,
            "trigger_rate_hz": trig_hz,
            "crc_errors_delta": crc_d,
            "dropped_frames_delta": max(0, c1["dropped_frames"] - c0["dropped_frames"]),
            "wire_csv": str(th_wire),
            "cond_ecsv": str(th_ecsv),
        }
        if p0 is not None and p1 is not None:
            d_trk = max(0, p1["total_tracks"] - p0["total_tracks"])
            d_ev = max(0, p1["total_events"] - p0["total_events"])
            pt["track_rate_hz"] = round(d_trk / dt, 4)
            denom = d_ev if d_ev > 0 else trig_events
            pt["track_purity"] = round(min(1.0, d_trk / denom), 4) if denom > 0 else 0.0
        points.append(pt)
        print(
            f"[S-Curve] k_sigma={k_val:5.2f} -> trig={trig_hz:8.2f} Hz "
            f"trk={pt.get('track_rate_hz', '-')} Hz purity={pt.get('track_purity', '-')} crc={crc_d}"
        )

    rec = recommend_working_point(
        points, hv_on=args.hv_on, min_purity=args.min_purity, noise_floor_hz=args.noise_floor_hz
    )
    report = {
        "schema": "muon.qual.scurve_scan.v1",
        "detector": args.detector,
        "convention": args.convention,
        "fired_strips": args.fired_strips,
        "trigger_layers": args.trigger_layers,
        "hv_on": args.hv_on,
        "points": points,
        "recommendation": rec,
    }
    json_path = out_dir / "scurve_scan.json"
    json_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    plot_scurve(report, out_dir / "scurve_scan.png")
    print(f"[OK] wrote {json_path} (recommended k_sigma={rec.get('recommended_k_sigma')}: {rec.get('reason')})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
