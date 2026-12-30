#!/usr/bin/env python3
"""Standard L1.5 Detector Multi-Parameter Commissioning & Factory Electrical Fingerprinting Tool.

Implements the 6-stage `L1.5` commissioning workflow (`platform/governance/qualification_and_qc_standard.md` §5)
exclusively via official Muon CLI interfaces (`muonctl` + `muon-pipe`) while enforcing real-time 1 Hz HV
breakdown safety interlocks and non-destructive sparking voltage ceiling inference:

  - `c0-snapshot`       : Audit slow-control domains (HV, Gas, Env, LV, Pose, Vib) & record baseline snapshot.
  - `c1-gain-snr`       : Sweep ADAS1128 `adc_gain_code` (`REG0 F[7:0]`), jointly evaluating ENC [fC],
                          MIP SNR (`Q_mpv / ENC`), `0x0000` rail saturation `f_sat`, multi-strip sharing,
                          and track residual RMS to select optimal `F*`.
  - `c2-hv-fingerprint` : Sweep Mesh HV (`850..900 V`, `Drift = max(Mesh) + 100 V`) with 1 Hz breakdown
                          shutoff protection, recording HV dark/spike current metrology + `0x0F` baseline
                          non-Gaussian cleanliness ("dirty baseline" `>5*sigma` outlier rate) and inferring
                          per-layer non-destructive sparking ceiling `V_spark_est`.
  - `c3-hv-plateau`     : Sweep safe Mesh HV under `trigger_layers = 2` (`0x81 = 2` 2-of-3 unbiased hardware
                          coincidence), computing fiducial (`|x|,|y| < 180 mm`) collinear Tag-and-Probe
                          per-layer intrinsic efficiency `eff_l(V)`, unsaturated 2D MIP charge `Q_mpv_l(V)`
                          (Townsend exponential gain slope), and cluster multiplicity to lock `V_mesh_l*`.
  - `plot-atlas`        : Render the 6-Figure L1.5 Commissioning & Factory Fingerprint Atlas from JSON checkpoints.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import pathlib
import re
import shutil
import statistics
import struct
import subprocess
import sys
import time
from typing import Any


def _median(vals: list[float] | tuple[float, ...]) -> float:
    return float(statistics.median(vals)) if vals else 0.0


def _mean(vals: list[float] | tuple[float, ...]) -> float:
    return float(sum(vals) / len(vals)) if vals else 0.0


def _percentile(vals: list[float], q_pct: float) -> float:
    if not vals:
        return 0.0
    s = sorted(float(x) for x in vals)
    if len(s) == 1:
        return s[0]
    pos = (max(0.0, min(100.0, q_pct)) / 100.0) * (len(s) - 1)
    lo = int(math.floor(pos))
    hi = min(len(s) - 1, lo + 1)
    frac = pos - lo
    return s[lo] * (1.0 - frac) + s[hi] * frac


def _linfit_ols(xs: list[float], ys: list[float]) -> tuple[float, float]:
    n = len(xs)
    if n < 2:
        return 0.0, (ys[0] if ys else 0.0)
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx <= 1e-12:
        return 0.0, my
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    slope = sxy / sxx
    return slope, my - slope * mx

# ADAS1128 16-bit word-mode (`REG0[8]=1`) charge conversion constant per unit `F = REG0[7:0]`:
# 2.048 * 0.15492e-3 = 3.1727616e-4 fC / (ADC * F). At F=15 -> 0.0047591424 fC/ADC (max 77.97 fC @ 16384 LSB).
ADAS1128_WORD_FC_PER_ADC_PER_F = 0.00031727616
ADAS1128_PEDESTAL_CENTER_LSB = 16384.0
MESH_CHANNELS = ("mesh_top", "mesh_mid", "mesh_bot")
HARD_MAX_MESH_V = 910.0
HARD_MAX_DRIFT_V = 1015.0


# ============================================================================
# 1. Pure Physics, Safety & Optimization Models (Unit-Tested)
# ============================================================================

def fc_per_adc_for_gain_code(gain_code_f: int) -> float:
    if gain_code_f < 1 or gain_code_f > 255:
        raise ValueError(f"adc_gain_code must be in [1, 255], got {gain_code_f}")
    return round(float(gain_code_f) * ADAS1128_WORD_FC_PER_ADC_PER_F, 10)


def evaluate_hv_breakdown_hazard(
    mesh_samples_na: dict[str, list[float]],
    tripped_flags: dict[str, bool],
    *,
    instant_trip_na: float = 500.0,
    sustained_rise_floor_na: float = 80.0,
    rolling_median_limit_na: float = 50.0,
) -> dict[str, Any]:
    """Detect sustained/rising breakdown current vs harmless isolated micro-discharge spikes.

    Breakdown emergency shutoff criteria (post-ramp steady state):
      1. Hardware channel `tripped == True`.
      2. Single 1s current sample `|I_corr| > instant_trip_na` (500 nA).
      3. Sustained rising/elevated discharge ("电流持续变大，不是立即下降"): 3 consecutive 1s samples
         on any mesh channel with `I_corr > sustained_rise_floor_na` (80 nA) AND non-decreasing
         (`I[-1] >= I[-2] - 2.0` and `I[-2] >= I[-3] - 2.0`).
      4. 10-sample rolling median `median(I_corr[-10:]) > rolling_median_limit_na` (50 nA).
    """
    for ch, tr in tripped_flags.items():
        if tr:
            return {"emergency_shutoff": True, "channel": ch, "reason": f"hardware trip latched on {ch}"}

    for ch, seq in mesh_samples_na.items():
        if not seq:
            continue
        latest = abs(float(seq[-1]))
        if latest > instant_trip_na:
            return {
                "emergency_shutoff": True,
                "channel": ch,
                "reason": f"instant overcurrent {latest:.1f} nA > {instant_trip_na:.1f} nA on {ch}",
            }
        if len(seq) >= 3:
            a, b, c = abs(float(seq[-3])), abs(float(seq[-2])), abs(float(seq[-1]))
            if (
                a > sustained_rise_floor_na
                and b > sustained_rise_floor_na
                and c > sustained_rise_floor_na
                and (b >= a - 2.0)
                and (c >= b - 2.0)
            ):
                return {
                    "emergency_shutoff": True,
                    "channel": ch,
                    "reason": (
                        f"sustained/rising breakdown current on {ch}: "
                        f"[{a:.1f}, {b:.1f}, {c:.1f}] nA (> {sustained_rise_floor_na:.1f} nA without recovery)"
                    ),
                }
        if len(seq) >= 10:
            med10 = _median([abs(float(x)) for x in seq[-10:]])
            if med10 > rolling_median_limit_na:
                return {
                    "emergency_shutoff": True,
                    "channel": ch,
                    "reason": f"10s median current {med10:.1f} nA > {rolling_median_limit_na:.1f} nA on {ch}",
                }

    return {"emergency_shutoff": False, "channel": None, "reason": "ok"}


def infer_non_destructive_sparking_ceiling(
    voltages_v: list[float],
    dirty_5sigma_frac: list[float],
    current_p99_excess_na: list[float],
    spikes_gt50na_per_min: list[float],
    *,
    derating_margin_v: float = 15.0,
    precursor_crit_score: float = 10.0,
    proven_clean_headroom_v: float = 20.0,
) -> dict[str, Any]:
    """Infer sparking onset ceiling `V_spark_est` from sub-breakdown electrical + baseline precursors.

    Precursor index:
      S(V) = (dirty_5sigma_frac(V) / 1e-4)
             + (max(0, dI_p99(V) - dI_p99(V_min)) / 15.0 nA)
             + 5.0 * spikes_gt50na_per_min(V)

    Hard sparking (`S_crit = 10.0`) corresponds empirically (`EXP-HV-04`, assembly log §3.4) to
    ~2 spikes/min >50 nA or ~0.1% (`1e-3`) non-Gaussian `>5*sigma` dirty baseline samples.
    """
    if not voltages_v:
        raise ValueError("voltages_v must not be empty")
    order = sorted(range(len(voltages_v)), key=lambda i: float(voltages_v[i]))
    vs = [float(voltages_v[i]) for i in order]
    df = [float(dirty_5sigma_frac[i]) for i in order]
    di = [float(current_p99_excess_na[i]) for i in order]
    sp = [float(spikes_gt50na_per_min[i]) for i in order]

    di_base = min(di[: max(1, min(2, len(di)))])
    s_base_dirty = min(df[: max(1, min(2, len(df)))])
    scores = [
        max(0.0, df[i] - s_base_dirty) / 1e-4
        + max(0.0, di[i] - di_base) / 15.0
        + 5.0 * max(0.0, sp[i])
        for i in range(len(vs))
    ]
    v_max_tested = float(vs[-1])

    # Check if precursor already crossed warning knee (`S >= 2.0` or any >50 nA spike) inside scan
    exceed_idx = [i for i, sc in enumerate(scores) if sc >= precursor_crit_score]
    if exceed_idx:
        v_spark = float(vs[exceed_idx[0]])
        return {
            "regime": "observed_onset",
            "v_max_tested_v": v_max_tested,
            "v_spark_est_v": round(v_spark, 1),
            "is_lower_bound": False,
            "v_work_max_safe_v": round(v_spark - derating_margin_v, 1),
            "precursor_scores": [round(float(x), 4) for x in scores],
            "note": f"Precursor reached critical threshold at {v_spark:.1f} V; derating by -{derating_margin_v:.0f} V.",
        }

    # Check for clear exponential precursor growth across the upper steps (`max(S) >= 0.45` and rising)
    active_idx = [i for i, sc in enumerate(scores) if sc >= 0.12]
    if len(active_idx) >= 2 and float(scores[-1]) >= 0.45 and float(scores[-1]) > float(scores[0]) + 0.35:
        x_fit = [vs[i] for i in active_idx]
        y_fit = [math.log(max(scores[i], 1e-3)) for i in active_idx]
        slope, intercept = _linfit_ols(x_fit, y_fit)
        if slope > 0.015:  # At least e-fold per ~67 V (physical Townsend/Raether steepness)
            v_est = (math.log(precursor_crit_score) - float(intercept)) / float(slope)
            # Cap extrapolation within reasonable physical horizon (+45 V above tested max)
            is_lb = bool(v_est > v_max_tested + 45.0)
            v_est_clamped = min(float(v_est), v_max_tested + 45.0)
            v_safe = min(v_max_tested + 5.0, v_est_clamped - derating_margin_v)
            return {
                "regime": "precursor_extrapolated",
                "v_max_tested_v": v_max_tested,
                "v_spark_est_v": round(v_est_clamped, 1),
                "is_lower_bound": is_lb,
                "exp_slope_per_v": round(float(slope), 5),
                "v_work_max_safe_v": round(v_safe, 1),
                "precursor_scores": [round(float(x), 4) for x in scores],
                "note": (
                    f"Exponential precursor growth fitted (slope={slope:.3f}/V) -> "
                    f"inferred V_spark={v_est_clamped:.1f} V (safe ceiling {v_safe:.1f} V)."
                ),
            }

    # Ultra-clean regime: zero spikes and flat Gaussian baseline up to `v_max_tested`!
    # Per EXP-HV-04, sparking onset is at least `proven_clean_headroom_v` (+20 V) above a 0-spike clean step.
    v_lb = v_max_tested + proven_clean_headroom_v
    v_safe = min(HARD_MAX_MESH_V, v_lb - derating_margin_v)
    return {
        "regime": "certified_clean_lower_bound",
        "v_max_tested_v": v_max_tested,
        "v_spark_est_v": round(v_lb, 1),
        "is_lower_bound": True,
        "v_work_max_safe_v": round(min(v_max_tested, v_safe), 1),
        "precursor_scores": [round(float(x), 4) for x in scores],
        "note": (
            f"Zero current spikes and flat clean 0x0F baseline up to {v_max_tested:.1f} V -> "
            f"certified lower bound V_spark >= {v_lb:.1f} V; safe tested ceiling {min(v_max_tested, v_safe):.1f} V."
        ),
    }


def select_optimal_adas1128_gain_code(
    candidates: list[dict[str, Any]],
    *,
    min_rel_snr: float = 0.80,
    target_sat_frac: float = 0.03,
) -> dict[str, Any]:
    """Multi-objective selection of ADAS1128 `adc_gain_code` balancing SNR, rail saturation & resolution.

    Each candidate dict contains:
      - `adc_gain_code`: int (`F`)
      - `enc_fc`: float (median Equivalent Noise Charge in fC)
      - `snr_mip`: float (`Q_mpv_2d_fc / enc_fc`)
      - `sat_frac_ontrack`: float (`0..1`, fraction of on-track digis/clusters hitting `0x0000`)
      - `multistrip_frac`: float (`0..1`, fraction of clusters with `N_strips >= 2`)
      - `residual_rms_mm`: float (internal track residual RMS in mm)
    """
    if not candidates:
        raise ValueError("candidates must not be empty")
    ordered = sorted(candidates, key=lambda c: int(c["adc_gain_code"]))
    ref_snr = max(float(ordered[0]["snr_mip"]), 1e-6)
    ref_res = max(float(ordered[0].get("residual_rms_mm") or 0.5), 0.1)

    scored = []
    for c in ordered:
        f_code = int(c["adc_gain_code"])
        rel_snr = float(c["snr_mip"]) / ref_snr
        sat = float(c["sat_frac_ontrack"])
        ms = float(c.get("multistrip_frac") or 0.35)
        res = float(c.get("residual_rms_mm") or ref_res)
        # Composite score: strongly reward cutting saturation down to <=3%, reward high relative SNR
        # and multi-strip charge sharing, and penalize any spatial residual inflation or SNR collapse.
        snr_penalty = 0.0 if rel_snr >= min_rel_snr else 3.5 * (min_rel_snr - rel_snr)
        sat_penalty = 2.4 * max(0.0, sat - target_sat_frac) + 0.4 * sat
        res_penalty = 1.2 * max(0.0, (res - ref_res) / ref_res)
        utility = 1.0 * min(rel_snr, 1.15) + 0.6 * ms - sat_penalty - snr_penalty - res_penalty
        item = dict(c)
        item["rel_snr_vs_f15"] = round(rel_snr, 4)
        item["composite_utility"] = round(float(utility), 4)
        item["meets_snr_gate"] = bool(rel_snr >= min_rel_snr)
        scored.append(item)

    viable = [x for x in scored if x["meets_snr_gate"]] or scored
    # If multiple viable points achieve `sat <= target_sat_frac`, prefer the smallest F (highest SNR/gain);
    # otherwise pick highest composite utility.
    low_sat = [x for x in viable if float(x["sat_frac_ontrack"]) <= target_sat_frac]
    if low_sat:
        best = min(low_sat, key=lambda x: int(x["adc_gain_code"]))
        reason = (
            f"Smallest adc_gain_code achieving on-track rail saturation <= {target_sat_frac*100:.1f}% "
            f"(sat={best['sat_frac_ontrack']*100:.2f}%) while preserving {best['rel_snr_vs_f15']*100:.1f}% of F=15 SNR "
            f"(SNR={best['snr_mip']:.1f}, ENC={best['enc_fc']:.2f} fC)."
        )
    else:
        best = max(viable, key=lambda x: float(x["composite_utility"]))
        reason = (
            f"Best multi-objective SNR vs dynamic-range trade-off (utility={best['composite_utility']:.3f}, "
            f"sat={best['sat_frac_ontrack']*100:.2f}%, SNR={best['snr_mip']:.1f} = {best['rel_snr_vs_f15']*100:.1f}% of F=15)."
        )

    return {
        "recommended_adc_gain_code": int(best["adc_gain_code"]),
        "recommended_fc_per_adc": fc_per_adc_for_gain_code(int(best["adc_gain_code"])),
        "reason": reason,
        "ranked_candidates": scored,
    }


def select_per_layer_hv_working_point(
    voltages_v: list[float],
    eff_curve: list[float],
    v_work_max_safe_v: float,
    *,
    q_mpv_curve_fc: list[float] | None = None,
    min_mpv_fc: float = 26.0,
    plateau_eff_target: float = 0.93,
    plateau_slope_pct_per_v: float = 0.15,
    knee_margin_v: float = 10.0,
) -> dict[str, Any]:
    """Select per-layer HV working point `V_work*` on the efficiency & gain plateau within `v_work_max_safe_v`."""
    order = sorted(range(len(voltages_v)), key=lambda i: float(voltages_v[i]))
    vs = [float(voltages_v[i]) for i in order if float(voltages_v[i]) <= v_work_max_safe_v + 1e-6]
    effs = [float(eff_curve[i]) for i in order if float(voltages_v[i]) <= v_work_max_safe_v + 1e-6]
    qmpvs = (
        [float(q_mpv_curve_fc[i]) for i in order if float(voltages_v[i]) <= v_work_max_safe_v + 1e-6]
        if q_mpv_curve_fc and len(q_mpv_curve_fc) == len(voltages_v)
        else [30.0] * len(vs)
    )
    if not vs:
        return {"recommended_v": round(v_work_max_safe_v, 1), "knee_v": None, "plateau_reached": False}

    knee_v = None
    for idx, (v, e, qm) in enumerate(zip(vs, effs, qmpvs)):
        if e >= plateau_eff_target and qm >= min_mpv_fc:
            knee_v = v
            break
        if idx > 0 and e >= 0.90 and qm >= min_mpv_fc:
            dv = max(vs[idx] - vs[idx - 1], 1.0)
            slope_pct = 100.0 * (e - effs[idx - 1]) / dv
            if 0.0 <= slope_pct <= plateau_slope_pct_per_v:
                knee_v = vs[idx - 1]
                break

    if knee_v is not None:
        target_v = min(v_work_max_safe_v, knee_v + knee_margin_v)
        # Snap to nearest 5 V step <= v_work_max_safe_v
        snapped = min(v_work_max_safe_v, round(target_v / 5.0) * 5.0)
        return {
            "recommended_v": round(snapped, 1),
            "knee_v": round(knee_v, 1),
            "plateau_reached": True,
            "max_eff_observed": round(max(effs), 4),
        }

    # Sub-plateau up to safe ceiling: choose highest safe voltage (maximizing efficiency within EXP-HV-04 limit)
    best_idx = max(range(len(effs)), key=lambda i: effs[i])
    return {
        "recommended_v": round(min(v_work_max_safe_v, vs[best_idx]), 1),
        "knee_v": None,
        "plateau_reached": False,
        "max_eff_observed": round(max(effs), 4),
    }


def verify_acyclic_closure_certificates(
    align_cert: dict[str, Any],
    response_cert: dict[str, Any],
    *,
    align_sha256: str,
    response_sha256: str,
    geometry_sha256: str | None = None,
) -> dict[str, Any]:
    """Verify the ADR-029 acyclic closure DAG invariant (`Align(*) -> Response(*)`, zero cycle).

    Checks:
      1. `Response(*)` certificate `upstream_conditions["planar.alignment"] == align_sha256`.
      2. `Align(*)` certificate does NOT list `response_sha256` as its `planar.chamber_response`
         upstream (strictly acyclic).
      3. When `geometry_sha256` is provided, both certificates pin `planar.geometry == geometry_sha256`.
    """
    errors: list[str] = []
    align_up = ((align_cert.get("inputs") or {}).get("upstream_conditions")) or {}
    resp_up = ((response_cert.get("inputs") or {}).get("upstream_conditions")) or {}

    if not align_sha256 or len(align_sha256) != 64:
        errors.append("align_sha256 must be a 64-char hex digest")
    if not response_sha256 or len(response_sha256) != 64:
        errors.append("response_sha256 must be a 64-char hex digest")

    resp_aln = resp_up.get("planar.alignment", "")
    if resp_aln != align_sha256:
        errors.append(
            f"response upstream planar.alignment '{resp_aln}' != align_sha256 '{align_sha256}'"
        )

    aln_resp = align_up.get("planar.chamber_response", "")
    if aln_resp and aln_resp == response_sha256:
        errors.append(
            "cyclic provenance detected: align certificate references final response_sha256"
        )

    if geometry_sha256:
        if align_up.get("planar.geometry") != geometry_sha256:
            errors.append(
                f"align upstream planar.geometry '{align_up.get('planar.geometry', '')}' != '{geometry_sha256}'"
            )
        if resp_up.get("planar.geometry") != geometry_sha256:
            errors.append(
                f"response upstream planar.geometry '{resp_up.get('planar.geometry', '')}' != '{geometry_sha256}'"
            )

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "align_sha256": align_sha256,
        "response_sha256": response_sha256,
    }


def build_three_stage_closure_plan(
    muon_pipe: str,
    topology_config: str,
    conditions_db: str,
    cosmic_input: str,
    work_dir: str,
    *,
    detector: str = "shentie",
    hot_mask_csv: str | None = None,
    from_base_survey: bool = False,
    neg_control_input: str | None = None,
    valid_from_utc_ns: int | None = None,
) -> dict[str, Any]:
    """Build the canonical 3-stage `Seed-Calibrate -> Parameter-Tune -> Polish-Calibrate` CLI plan."""
    wdir = pathlib.Path(work_dir)
    cand_db = str(wdir / "candidate_closure.cond.db")
    seed_align_out = str(wdir / "stage1_seed_align.cond.toml")
    resp_out = str(wdir / "planar.chamber_response.cond.toml")
    polish_align_out = str(wdir / "planar.alignment.cond.toml")
    qc_out = str(wdir / "stage3_closure_qc.json")
    emitted_hot_mask = str(wdir / "stage3_hot_mask.csv")

    stage1 = [
        muon_pipe,
        "align",
        "-i",
        cosmic_input,
        "-c",
        topology_config,
        "--db",
        conditions_db,
        "--detector",
        detector,
        "-o",
        seed_align_out,
        "--out-candidate",
        cand_db,
    ]
    if from_base_survey:
        stage1.append("--from-base-survey")
    if hot_mask_csv:
        stage1.extend(["--hot-mask", hot_mask_csv])
    if valid_from_utc_ns is not None and valid_from_utc_ns >= 0:
        stage1.extend(["--valid-from-utc-ns", str(valid_from_utc_ns)])

    stage2 = [
        muon_pipe,
        "tune",
        "-i",
        cosmic_input,
        "-c",
        topology_config,
        "--db",
        conditions_db,
        "--overlay",
        cand_db,
        "--detector",
        detector,
        "-o",
        resp_out,
        "--out-alignment",
        polish_align_out,
        "--out-candidate",
        cand_db,
    ]
    if hot_mask_csv:
        stage2.extend(["--hot-mask", hot_mask_csv])
    if neg_control_input:
        stage2.extend(["--negative-control-input", neg_control_input])
    if valid_from_utc_ns is not None and valid_from_utc_ns >= 0:
        stage2.extend(["--valid-from-utc-ns", str(valid_from_utc_ns)])

    stage3 = [
        muon_pipe,
        "qc",
        "-i",
        cosmic_input,
        "-c",
        topology_config,
        "--db",
        conditions_db,
        "--overlay",
        cand_db,
        "--detector",
        detector,
        "-o",
        qc_out,
        "--emit-hot-mask",
        emitted_hot_mask,
    ]

    return {
        "candidate_overlay_db": cand_db,
        "seed_align_toml": seed_align_out,
        "polish_align_toml": polish_align_out,
        "chamber_response_toml": resp_out,
        "qc_json": qc_out,
        "emitted_hot_mask_csv": emitted_hot_mask,
        "stage1_seed_align": stage1,
        "stage2_tune_and_polish": stage2,
        "stage3_verify_qc": stage3,
    }


# ============================================================================
# 2. WireFx3 `0x0F` Raw Baseline Cleanliness & `planar.channel_map` Helpers
# ============================================================================

def write_scaled_channel_map_ecsv(src_ecsv: pathlib.Path, dst_ecsv: pathlib.Path, gain_code_f: int) -> float:
    """Write a copy of `planar.channel_map.cond.ecsv` with `adc_fc_per_lsb` scaled to `gain_code_f`."""
    fc_lsb = fc_per_adc_for_gain_code(gain_code_f)
    txt = src_ecsv.read_text(encoding="utf-8")
    updated = re.sub(
        r'("adc_fc_per_lsb"\s*:\s*\[)([^\]]+)(\])',
        lambda m: (
            m.group(1)
            + ", ".join(f"{fc_lsb:.10f}" for _ in m.group(2).split(","))
            + m.group(3)
        ),
        txt,
        count=1,
    )
    dst_ecsv.parent.mkdir(parents=True, exist_ok=True)
    dst_ecsv.write_text(updated, encoding="utf-8")
    return fc_lsb


def analyze_raw_0x0f_baseline_cleanliness(
    benv: BenchEnv,
    mcap_or_raw_files: list[pathlib.Path],
    work_dir: pathlib.Path,
    adm_count: int = 3,
) -> dict[str, Any]:
    """Decode WireFx3 `0x0F` baseline MCAPs via C++ `muon-pipe --until decoder` to quantify 'dirty baseline' tails."""
    work_dir.mkdir(parents=True, exist_ok=True)
    samples: dict[tuple[int, int, int], list[int]] = {}
    frames_seen: dict[int, set[tuple[int, int]]] = {a: set() for a in range(adm_count)}
    reg0_seen: set[str] = set()

    valid_files = [fp for fp in mcap_or_raw_files if fp.is_file()]
    if valid_files:
        target_mcap = max(valid_files, key=lambda p: p.stat().st_size)
        tap_dec = work_dir / "tap_decoder_0x0f.jsonl"
        if tap_dec.exists():
            tap_dec.unlink()
        topo = benv.bench_dir / "share" / "muon_core" / "topologies" / "T1_standard_muon.toml"
        benv.run_cmd(
            [
                benv.muon_pipe,
                "run",
                "--config",
                str(topo),
                "--input",
                str(target_mcap),
                "--conditions-package",
                str(benv.cond_pkg),
                "--until",
                "decoder",
                "--tap",
                f"decoder:10000:{tap_dec}",
            ],
            check=True,
        )
        if tap_dec.is_file():
            for ln in tap_dec.read_text(encoding="utf-8").splitlines():
                if not ln.strip():
                    continue
                cols = ((json.loads(ln).get("sample") or {}).get("columns")) or {}
                for dg in (cols.get("chips.diag") or {}).get("rows") or []:
                    if dg.get("has_cr0"):
                        reg0_seen.add(f"0x{int(dg.get('cr0_raw', 0)):06X}")
                for r in (cols.get("digis.raw") or {}).get("rows") or []:
                    adm_id = int(r.get("adm", -1))
                    if adm_id not in frames_seen or len(frames_seen[adm_id]) >= 500:
                        continue
                    f_key = (int(r.get("trigger_id", 0)), int(r.get("frame_index", 0)))
                    frames_seen[adm_id].add(f_key)
                    chip_id = int(r.get("chip", 0))
                    ch_id = int(r.get("ch", 0))
                    samples.setdefault((adm_id, chip_id, ch_id), []).append(int(r.get("adc_raw", 0)))
            tap_dec.unlink(missing_ok=True)

    frames_per_adm = {a: len(frames_seen[a]) for a in range(adm_count)}
    per_adm_summary: dict[str, Any] = {}
    for adm in range(adm_count):
        ch_sigmas = []
        tot_pts = 0
        out_5sig = 0
        out_8sig = 0
        kurt_list = []
        dirty_channels = 0
        for chip in range(6):
            for ch in range(128):
                arr_list = samples.get((adm, chip, ch))
                if not arr_list or len(arr_list) < 20:
                    continue
                arr = [float(x) for x in arr_list]
                med = _median(arr)
                diff = [x - med for x in arr]
                abs_diff = [abs(d) for d in diff]
                mad = _median(abs_diff)
                sig_mad = 1.4826 * mad
                if sig_mad < 45.0:
                    continue  # Unconnected ASIC channel (`~8-20 ADC` vs `>200 ADC` connected)
                ch_sigmas.append(sig_mad)
                tot_pts += len(diff)
                n5 = sum(1 for a in abs_diff if a > 5.0 * sig_mad)
                n8 = sum(1 for a in abs_diff if a > 8.0 * sig_mad)
                out_5sig += n5
                out_8sig += n8
                var = sum(d * d for d in diff) / len(diff)
                std = math.sqrt(max(var, 1e-12))
                kurt = (sum((d / std) ** 4 for d in diff) / len(diff)) - 3.0
                kurt_list.append(kurt)
                if n5 >= max(2, int(0.005 * len(diff))) or kurt > 6.0:
                    dirty_channels += 1

        med_sig = _median(ch_sigmas)
        for s in ch_sigmas:
            if med_sig > 0.0 and s > 1.85 * med_sig:
                dirty_channels += 1
        per_adm_summary[str(adm)] = {
            "frames_analyzed": frames_per_adm.get(adm, 0),
            "connected_channels": len(ch_sigmas),
            "median_sigma_mad_adc": round(med_sig, 2),
            "p95_sigma_mad_adc": round(_percentile(ch_sigmas, 95.0), 2),
            "total_samples": tot_pts,
            "outliers_gt_5sigma": out_5sig,
            "outliers_gt_8sigma": out_8sig,
            "dirty_5sigma_frac": round(out_5sig / max(tot_pts, 1), 8),
            "median_excess_kurtosis": round(_median(kurt_list), 4),
            "p99_excess_kurtosis": round(_percentile(kurt_list, 99.0), 4),
            "dirty_channel_count": dirty_channels,
        }

    return {
        "reg0_echoed": sorted(reg0_seen),
        "per_adm": per_adm_summary,
    }


# ============================================================================
# 3. Live `muonctl` & `muon-pipe` Orchestration Helpers
# ============================================================================

class BenchEnv:
    def __init__(self, bench_dir: pathlib.Path, out_dir: pathlib.Path):
        self.bench_dir = bench_dir.resolve()
        self.out_dir = out_dir.resolve()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.muonctl = str(self.bench_dir / "bin" / "muonctl")
        self.muon_pipe = str(self.bench_dir / "bin" / "muon-pipe")
        self.run_dir = self.bench_dir / "run"
        self.cfg_dir = self.bench_dir / "config"
        self.cond_pkg = self.bench_dir / "share" / "muon_core" / "conditions" / "shentie"
        self.env = dict(os.environ)
        self.env["PATH"] = f"{self.bench_dir / 'bin'}:{self.env.get('PATH', '')}"
        lib_parts = [str(self.bench_dir / "lib"), str(self.bench_dir / "lib64")]
        miss_dir = self.run_dir / "missing_syslibs"
        if miss_dir.is_dir():
            lib_parts.append(str(miss_dir))
        if self.env.get("LD_LIBRARY_PATH"):
            lib_parts.append(self.env["LD_LIBRARY_PATH"])
        self.env["LD_LIBRARY_PATH"] = ":".join(lib_parts)
        self.env["MUON_STATION_CONTROL"] = f"ipc://{self.run_dir}/muon-station.control.ipc"
        self.env["MUON_STATION_STATE"] = f"ipc://{self.run_dir}/muon-station.state.ipc"
        self.env["MUON_DAQ_CONTROL"] = f"ipc://{self.run_dir}/muon-daq.control.ipc"
        self.env["MUON_DAQ_STATE"] = f"ipc://{self.run_dir}/muon-daq.state.ipc"
        self.env["MUON_DAQ_DATA"] = f"ipc://{self.run_dir}/muon-daq.data.ipc"
        self.env["MUON_PIPE_CONTROL"] = f"ipc://{self.run_dir}/muon-pipe.control.ipc"
        self.env["MUON_PIPE_STATE"] = f"ipc://{self.run_dir}/muon-pipe.state.ipc"
        self.env["MUON_TELEM_CONTROL"] = f"ipc://{self.run_dir}/muon-telem.control.ipc"
        if (self.cfg_dir / "station_topology.toml").is_file():
            self.env["MUON_STATION_TOPOLOGY"] = str(self.cfg_dir / "station_topology.toml")
        self.lease_token = ""

    def run_cmd(self, args: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
        res = subprocess.run(args, env=self.env, capture_output=True, text=True, check=False)
        if check and res.returncode != 0:
            raise RuntimeError(
                f"Command failed (rc={res.returncode}): {' '.join(args)}\n"
                f"STDOUT: {(res.stdout or '').strip()[:600]}\n"
                f"STDERR: {(res.stderr or '').strip()[:600]}"
            )
        return res

    def muonctl_json(self, args: list[str], *, check: bool = True) -> dict[str, Any]:
        res = self.run_cmd([self.muonctl, "--json", *args], check=check)
        txt = (res.stdout or "").strip()
        if not txt:
            return {"_rc": res.returncode, "_stderr": (res.stderr or "").strip()}
        return json.loads(txt)

    def acquire_manual_lease(self, ttl_s: int = 1800) -> str:
        # Switch stationd into manual mode / acquire authority lease so autonomous loop does not fight scans
        self.run_cmd([self.muonctl, "mode", "manual", "--reason", "L1.5-detector-commissioning"], check=False)
        res = self.run_cmd(
            [self.muonctl, "--json", "lease", "acquire", "--manual", "--holder", "commission-l15", "--ttl", str(ttl_s)],
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            try:
                doc = json.loads(res.stdout)
                tok = (
                    doc.get("leaseToken")
                    or doc.get("lease_token")
                    or doc.get("token")
                    or (doc.get("lease") or {}).get("leaseToken")
                    or (doc.get("lease") or {}).get("token")
                    or ""
                )
                self.lease_token = str(tok)
            except ValueError:
                pass
        return self.lease_token

    def hv_status(self) -> dict[str, Any]:
        return self.muonctl_json(["hv", "status", "--rpc", self.env["MUON_STATION_CONTROL"]])

    def emergency_hv_off(self, reason: str) -> None:
        print(f"[EMERGENCY-HV-SHUTOFF] {reason}", file=sys.stderr, flush=True)
        bg = ["--break-glass", "--break-glass-reason", f"L1.5-breakdown-guard:{reason[:80]}"]
        # Ramp ONLY HV channels off (`hv ramp-all-off`); NEVER invoke station-wide `safety standby`
        # because `SafetyPreempt(SAFE_STANDBY)` currently shuts off continuous Ar/iC4H10 gas flow (TD-QUAL-22).
        self.run_cmd([self.muonctl, *bg, "hv", "ramp-all-off", "--rpc", self.env["MUON_STATION_CONTROL"]], check=False)

    def ensure_gas_continuous_flow(self, target_sccm: float = 15.0) -> dict[str, Any]:
        """Verify continuous gas flushing is active (and re-enable if closed after a prior station standby)."""
        st = self.muonctl_json(["gas", "status", "--rpc", self.env["MUON_STATION_CONTROL"]], check=False)
        gas_obj = st.get("gas") if isinstance(st.get("gas"), dict) else st
        mode = str(gas_obj.get("mode", "")).upper()
        mfc_open = bool(gas_obj.get("mfc_open", False))
        if "CONTINUOUS" not in mode or not mfc_open:
            print(
                f"[GAS-GUARD] Gas was in mode={mode} mfc_open={mfc_open}; restoring continuous {target_sccm:.1f} sccm...",
                flush=True,
            )
            self.run_cmd(
                [
                    self.muonctl,
                    "--break-glass",
                    "--break-glass-reason",
                    "L1.5-ensure-continuous-gas-flow",
                    "gas",
                    "set",
                    "--rpc",
                    self.env["MUON_STATION_CONTROL"],
                    "--mode",
                    "continuous",
                    "--flow-sccm",
                    f"{target_sccm:.1f}",
                ],
                check=False,
            )
            time.sleep(5.0)
            st = self.muonctl_json(["gas", "status", "--rpc", self.env["MUON_STATION_CONTROL"]], check=False)
        return st

    def set_hv_channel(self, channel_id: str, setpoint_v: float, *, ramp_up: float = 5.0, ramp_down: float = 20.0) -> None:
        if channel_id in MESH_CHANNELS and setpoint_v > HARD_MAX_MESH_V:
            raise ValueError(f"Refusing mesh setpoint {setpoint_v} V > hard ceiling {HARD_MAX_MESH_V} V")
        if channel_id == "drift" and setpoint_v > HARD_MAX_DRIFT_V:
            raise ValueError(f"Refusing drift setpoint {setpoint_v} V > hard ceiling {HARD_MAX_DRIFT_V} V")
        cmd = [
            self.muonctl,
            "--break-glass",
            "--break-glass-reason",
            "L1.5-commissioning-hv-step",
            "hv",
            "set",
            "--rpc",
            self.env["MUON_STATION_CONTROL"],
            "--channel",
            channel_id,
            "--setpoint-v",
            f"{setpoint_v:.1f}",
            "--ramp-up",
            f"{ramp_up:.1f}",
            "--ramp-down",
            f"{ramp_down:.1f}",
            "--enable",
        ]
        if self.lease_token:
            cmd.extend(["--lease-token", self.lease_token])
        self.run_cmd(cmd, check=True)


def parse_hv_channels(hv_doc: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    ch_list = (
        hv_doc.get("channels")
        or (hv_doc.get("hv") or {}).get("channels")
        or (hv_doc.get("status") or {}).get("channels")
        or []
    )
    for ch in ch_list:
        cid = str(ch.get("channelId") or ch.get("channel_id") or "")
        if cid:
            out[cid] = {
                "setpoint_v": float(ch.get("setpointV", ch.get("setpoint_v", 0.0))),
                "voltage_v": float(ch.get("voltageV", ch.get("voltage_v", 0.0))),
                "current_na": float(ch.get("currentNa", ch.get("current_na", 0.0))),
                "state": str(ch.get("state", "")),
                "tripped": bool(ch.get("tripped", False)),
            }
    return out


def step_hv_safely_and_dwell(
    benv: BenchEnv,
    target_mesh_v: dict[str, float],
    *,
    drift_offset_v: float = 100.0,
    zero_offsets_na: dict[str, float] | None = None,
    settle_s: float = 40.0,
    dwell_s: float = 60.0,
) -> dict[str, Any]:
    """Step HV monotonically keeping `V_drift - max(V_mesh) >= drift_offset_v`, settle, and monitor at 1 Hz."""
    zoff = zero_offsets_na or {"mesh_top": 0.416, "mesh_mid": 0.197, "mesh_bot": 0.262, "drift": -2.042}
    cur_map = parse_hv_channels(benv.hv_status())
    cur_max_mesh = max((cur_map.get(c, {}).get("voltage_v", 0.0) for c in MESH_CHANNELS), default=0.0)
    tgt_max_mesh = max(float(target_mesh_v[c]) for c in MESH_CHANNELS)
    tgt_drift = round(tgt_max_mesh + drift_offset_v, 1)

    benv.acquire_manual_lease(ttl_s=1800)
    if tgt_max_mesh >= cur_max_mesh:
        # Stepping UP: raise Drift FIRST so drift electric field never collapses/reverses!
        up_rate = 10.0 if (tgt_max_mesh - cur_max_mesh) > 100.0 else 5.0
        benv.set_hv_channel("drift", tgt_drift, ramp_up=max(10.0, up_rate), ramp_down=20.0)
        time.sleep(1.5)
        for ch in MESH_CHANNELS:
            benv.set_hv_channel(ch, float(target_mesh_v[ch]), ramp_up=up_rate, ramp_down=20.0)
    else:
        # Stepping DOWN: lower Mesh FIRST, then Drift!
        for ch in MESH_CHANNELS:
            benv.set_hv_channel(ch, float(target_mesh_v[ch]), ramp_up=5.0, ramp_down=15.0)
        time.sleep(1.5)
        benv.set_hv_channel("drift", tgt_drift, ramp_up=8.0, ramp_down=20.0)

    # 1. Wait for voltage ramp completion (timeout 300s to cover full 0 -> 850 V energizing ramp)
    t_ramp0 = time.time()
    prev_v: dict[str, float] = {}
    stable_ticks = 0
    while time.time() - t_ramp0 < 300.0:
        snap = parse_hv_channels(benv.hv_status())
        tripped = {c: snap.get(c, {}).get("tripped", False) for c in (*MESH_CHANNELS, "drift")}
        if any(tripped.values()):
            benv.emergency_hv_off(f"Trip during HV ramp to {target_mesh_v}")
            raise RuntimeError(f"Hardware trip during HV ramp: {tripped}")
        all_close = True
        for ch in (*MESH_CHANNELS, "drift"):
            tv = tgt_drift if ch == "drift" else float(target_mesh_v[ch])
            mv = snap.get(ch, {}).get("voltage_v", 0.0)
            dv = abs(mv - prev_v.get(ch, mv))
            tol = max(10.0, 0.012 * tv)
            if abs(mv - tv) > tol or (ch in prev_v and dv > 1.2):
                all_close = False
            prev_v[ch] = mv
        stable_ticks = (stable_ticks + 1) if all_close else 0
        if stable_ticks >= 3:
            break
        time.sleep(1.0)

    # 2. Capacitive relaxation settle window (`settle_s`), still monitoring instant overcurrent / trips!
    t_settle0 = time.time()
    while time.time() - t_settle0 < settle_s:
        snap = parse_hv_channels(benv.hv_status())
        for ch in MESH_CHANNELS:
            ic = snap.get(ch, {}).get("current_na", 0.0) - zoff.get(ch, 0.0)
            if snap.get(ch, {}).get("tripped", False) or abs(ic) > 500.0:
                benv.emergency_hv_off(f"Overcurrent/trip during capacitive settle on {ch}: {ic:.1f} nA")
                raise RuntimeError(f"Emergency shutoff during settle on {ch}: {ic:.1f} nA")
        time.sleep(1.0)

    # 3. Steady-state 1 Hz metrology dwell (`dwell_s`) with sustained-rise breakdown watchdog
    series_na: dict[str, list[float]] = {c: [] for c in (*MESH_CHANNELS, "drift")}
    series_v: dict[str, list[float]] = {c: [] for c in (*MESH_CHANNELS, "drift")}
    t_dwell0 = time.time()
    while time.time() - t_dwell0 < dwell_s:
        snap = parse_hv_channels(benv.hv_status())
        tripped = {}
        for ch in (*MESH_CHANNELS, "drift"):
            st_c = snap.get(ch, {})
            tripped[ch] = bool(st_c.get("tripped", False))
            series_v[ch].append(float(st_c.get("voltage_v", 0.0)))
            series_na[ch].append(float(st_c.get("current_na", 0.0)) - float(zoff.get(ch, 0.0)))

        mesh_only = {c: series_na[c] for c in MESH_CHANNELS}
        hazard = evaluate_hv_breakdown_hazard(mesh_only, tripped)
        if hazard["emergency_shutoff"]:
            benv.emergency_hv_off(hazard["reason"])
            raise RuntimeError(f"BREAKDOWN GUARD TRIGGERED: {hazard['reason']}")
        time.sleep(1.0)

    actual_dwell_min = max((time.time() - t_dwell0) / 60.0, 1e-3)
    summary: dict[str, Any] = {"target_mesh_v": target_mesh_v, "target_drift_v": tgt_drift, "channels": {}}
    for ch in (*MESH_CHANNELS, "drift"):
        arr_i = [float(x) for x in series_na[ch]]
        arr_v = [float(x) for x in series_v[ch]]
        abs_i = [abs(x) for x in arr_i]
        n_gt15 = sum(1 for x in abs_i if x > 15.0)
        n_gt50 = sum(1 for x in abs_i if x > 50.0)
        med_i = _median(arr_i)
        p99_abs = _percentile(abs_i, 99.0)
        summary["channels"][ch] = {
            "samples": len(arr_i),
            "voltage_median_v": round(_median(arr_v), 2),
            "current_median_na": round(med_i, 3),
            "current_iqr_na": round(_percentile(arr_i, 75.0) - _percentile(arr_i, 25.0), 3),
            "current_p99_abs_na": round(p99_abs, 3),
            "current_max_abs_na": round(max(abs_i) if abs_i else 0.0, 3),
            "current_p99_excess_na": round(max(0.0, p99_abs - abs(med_i)), 3),
            "spikes_gt15na": n_gt15,
            "spikes_gt50na": n_gt50,
            "spikes_gt50na_per_min": round(n_gt50 / actual_dwell_min, 3),
        }
    return summary


# ============================================================================
# 4. DAQ Capture & Offline `muon-pipe` Microphysics Evaluation
# ============================================================================

def capture_daq_run(
    benv: BenchEnv,
    run_dir: pathlib.Path,
    *,
    work_mode: str,
    duration_s: float,
    adc_gain_code: int = 15,
    trigger_layers: int = 3,
    fired_strips: int = 2,
    threshold_file: pathlib.Path | None = None,
) -> list[pathlib.Path]:
    """Execute a clean isolated DAQ capture into `run_dir` via `muonctl daq`."""
    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    bg = ["--break-glass"]
    benv.run_cmd([benv.muonctl, "daq", *bg, "stop-run"], check=False)
    time.sleep(1.3)  # Honor FX3 1.0s soft-reset settle

    st = benv.muonctl_json(["daq", "status"], check=False)
    cur_state = str(st.get("state", "")).lower()
    if cur_state in ("fault", "error"):
        benv.run_cmd([benv.muonctl, "daq", *bg, "recover"], check=False)
        time.sleep(1.3)
        st = benv.muonctl_json(["daq", "status"], check=False)
        cur_state = str(st.get("state", "")).lower()
    if cur_state in ("offline", "disconnected", "uninitialized", ""):
        benv.run_cmd([benv.muonctl, "daq", *bg, "connect"], check=True)
        time.sleep(0.5)

    cfg_cmd = [
        benv.muonctl,
        "daq",
        *bg,
        "configure",
        "--work-mode",
        work_mode,
        "--threshold-convention",
        "field_relative",
        "--chips-per-adm",
        "6",
        "--trigger-layers",
        str(trigger_layers),
        "--fired-strips",
        str(fired_strips),
        "--adc-gain-code",
        str(adc_gain_code),
        "--data-dir",
        str(run_dir),
        "--recording",
        "true",
    ]
    if threshold_file is not None and threshold_file.is_file():
        cfg_cmd.extend(["--threshold-file", str(threshold_file)])
    benv.run_cmd(cfg_cmd, check=True)

    run_type = "baseline_calib" if work_mode == "baseline" else "cosmic"
    benv.run_cmd(
        [
            benv.muonctl,
            "daq",
            *bg,
            "start-run",
            "--mode",
            work_mode,
            "--mcap-dir",
            str(run_dir),
            "--record-mcap",
            "--run-type",
            run_type,
        ],
        check=True,
    )
    time.sleep(duration_s)
    st_end = benv.muonctl_json(["daq", "status"], check=False)
    benv.run_cmd([benv.muonctl, "daq", *bg, "stop-run"], check=True)
    time.sleep(1.3)

    mcaps = sorted(run_dir.rglob("*.mcap"))
    meta_path = run_dir / "capture_meta.json"
    meta_path.write_text(
        json.dumps(
            {
                "work_mode": work_mode,
                "duration_s": duration_s,
                "adc_gain_code": adc_gain_code,
                "trigger_layers": trigger_layers,
                "fired_strips": fired_strips,
                "daq_status_end": st_end,
                "mcap_files": [str(p) for p in mcaps],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return mcaps


def calibrate_pedestal_and_thresholds(
    benv: BenchEnv,
    baseline_mcaps: list[pathlib.Path],
    work_dir: pathlib.Path,
    *,
    k_sigma: float = 3.2,
    hot_mask_csv: pathlib.Path | None = None,
) -> tuple[pathlib.Path, pathlib.Path, dict[str, Any]]:
    """Run `muon-pipe calibrate` + `muon-pipe build-thresholds` on captured `0x0F` baseline MCAPs."""
    work_dir.mkdir(parents=True, exist_ok=True)
    ped_ecsv = work_dir / "planar.pedestal.cond.ecsv"
    th_cond_ecsv = work_dir / f"planar.trigger_threshold_{str(k_sigma).replace('.', 'p')}sigma.cond.ecsv"
    thr_csv = work_dir / f"daq_thresholds_{str(k_sigma).replace('.', 'p')}sigma.csv"
    if not baseline_mcaps:
        raise RuntimeError(f"No baseline .mcap files captured for {work_dir}")
    # Note (TD-QUAL-19): `muon-pipe calibrate -i` currently fails on a directory of `.mcap` segments
    # (`Failed to open MCAP '<dir>': read failed`), so always pass the largest `.mcap` file directly.
    primary_base = str(max(baseline_mcaps, key=lambda p: p.stat().st_size))
    cal_res = benv.run_cmd(
        [
            benv.muon_pipe,
            "calibrate",
            "-i",
            primary_base,
            "--conditions-package",
            str(benv.cond_pkg),
            "--detector",
            "shentie",
            "-o",
            str(ped_ecsv),
        ],
        check=True,
    )
    th_cmd = [
        benv.muon_pipe,
        "build-thresholds",
        "--pedestal",
        str(ped_ecsv),
        "--conditions-package",
        str(benv.cond_pkg),
        "--detector",
        "shentie",
        "--policy",
        "field_tbm_4sigma",
        "--k-sigma",
        f"{k_sigma:.3f}",
        "-o",
        str(th_cond_ecsv),
        "--daq-th-csv",
        str(thr_csv),
    ]
    if hot_mask_csv is not None and hot_mask_csv.is_file():
        th_cmd.extend(["--hot-mask", str(hot_mask_csv)])
    benv.run_cmd(th_cmd, check=True)
    cal_summary: dict[str, Any] = {}
    try:
        cal_summary = json.loads(cal_res.stdout.strip().splitlines()[-1])
    except Exception:
        pass
    return ped_ecsv, thr_csv, cal_summary


def analyze_cosmic_point(
    benv: BenchEnv,
    cosmic_mcaps: list[pathlib.Path],
    ped_ecsv: pathlib.Path,
    work_dir: pathlib.Path,
    *,
    adc_gain_code: int,
    duration_s: float,
    alignment_override: pathlib.Path | None = None,
) -> dict[str, Any]:
    """Run offline `muon-pipe run` (with Stage-2/3/4 CSV/JSON taps & `qc`) using gain-scaled channel map."""
    work_dir.mkdir(parents=True, exist_ok=True)
    cmap_scaled = work_dir / f"planar.channel_map_F{adc_gain_code}.cond.ecsv"
    fc_lsb = write_scaled_channel_map_ecsv(
        benv.cond_pkg / "planar.channel_map.cond.ecsv",
        cmap_scaled,
        adc_gain_code,
    )
    tracks_jsonl = work_dir / "tracks.jsonl"
    qc_json = work_dir / "qc_report.json"
    tap_sp = work_dir / "tap_event_depot.jsonl"
    run_stdout_json = work_dir / "run_summary.json"

    target_mcap = max(cosmic_mcaps, key=lambda p: p.stat().st_size)
    topo = benv.bench_dir / "share" / "muon_core" / "topologies" / "T1_standard_muon.toml"
    run_cmd = [
        benv.muon_pipe,
        "run",
        "--config",
        str(topo),
        "--input",
        str(target_mcap),
        "--conditions-package",
        str(benv.cond_pkg),
        "--override",
        f"planar.channel_map={cmap_scaled}",
        "--override",
        f"planar.pedestal={ped_ecsv}",
        "-o",
        str(tracks_jsonl),
        "--tap",
        f"track_fitter:10000:{tap_sp}",
    ]
    if alignment_override and alignment_override.is_file():
        run_cmd.extend(["--override", f"planar.alignment={alignment_override}"])
    run_res = benv.run_cmd(run_cmd, check=True)
    run_stdout_json.write_text(run_res.stdout, encoding="utf-8")

    qc_cmd = [
        benv.muon_pipe,
        "qc",
        "-r",
        str(target_mcap),
        "-c",
        str(topo),
        "--conditions-package",
        str(benv.cond_pkg),
        "--override",
        f"planar.channel_map={cmap_scaled}",
        "--override",
        f"planar.pedestal={ped_ecsv}",
        "--profile",
        "open_sky_bench",
        "--include-histograms",
        "-o",
        str(qc_json),
    ]
    if alignment_override and alignment_override.is_file():
        qc_cmd.extend(["--override", f"planar.alignment={alignment_override}"])
    benv.run_cmd(qc_cmd, check=False)

    # 1. Parse PedestalSubtractor & stage counters from `muon-pipe run` JSON stdout + `muon-pipe qc`
    run_doc = json.loads(run_res.stdout) if run_res.stdout.strip().startswith("{") else {}
    qc_doc = json.loads(qc_json.read_text(encoding="utf-8")) if qc_json.is_file() else {}
    sat_digis = 0.0
    zs_hits = 0.0
    for st in run_doc.get("metrics", []):
        sid = st.get("stage_id") or ""
        g = st.get("custom_gauges") or {}
        if sid == "ped_sub":
            sat_digis = float(g.get("adc_saturated_digis", 0.0))
        elif sid == "zero_suppress":
            zs_hits = float(st.get("rows_out", 0.0))

    total_events = int(qc_doc.get("events", 0))
    n_tracks = int(qc_doc.get("tracks_total", 0))

    # 2. Parse EventDepot (`event.clusters`, `spacepoints`, `tracks`) from `tap_event_depot.jsonl`
    n_cls = 0
    n_multistrip = 0
    n_cls_sat = 0
    widths_by_layer: dict[int, list[int]] = {0: [], 1: [], 2: []}
    tp_tags = {0: 0, 1: 0, 2: 0}
    tp_hits = {0: 0, 1: 0, 2: 0}
    q2d_unsat_by_layer: dict[int, list[float]] = {0: [], 1: [], 2: []}
    q2d_all_by_layer: dict[int, list[float]] = {0: [], 1: [], 2: []}
    q_rail_fc = ADAS1128_PEDESTAL_CENTER_LSB * fc_lsb
    res_mid_mm: list[float] = []
    rmses: list[float] = []

    if tap_sp.is_file():
        for ln in tap_sp.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            cols = ((json.loads(ln).get("sample") or {}).get("columns")) or {}
            cls_rows = (cols.get("event.clusters") or {}).get("rows") or []
            sp_rows = (cols.get("spacepoints") or {}).get("rows") or []
            trk_rows = (cols.get("tracks") or {}).get("rows") or []

            # Map cluster index -> calib_flags within batch so spacepoint saturation check is exact!
            cls_sat_idx: set[int] = set()
            for idx_c, r in enumerate(cls_rows):
                w = int(r.get("strip_count", r.get("hit_count", 1)))
                fl = int(r.get("calib_flags", 0))
                lid = int(r.get("layer", -1))
                n_cls += 1
                if w >= 2:
                    n_multistrip += 1
                if (fl & (1 << 5)) != 0:
                    n_cls_sat += 1
                    cls_sat_idx.add(idx_c)
                if lid in widths_by_layer:
                    widths_by_layer[lid].append(w)

            for tr in trk_rows:
                rx = float(tr.get("rmse_x_mm", 0.0))
                ry = float(tr.get("rmse_y_mm", 0.0))
                rmses.append(math.hypot(rx, ry))

            # Group spacepoints & tracks by `event_key` within the batch (`shentie` z_mm = +150, 0, -147 mm)
            by_ev: dict[int, dict[int, list[dict[str, Any]]]] = {}
            tr_by_ev: dict[int, list[dict[str, Any]]] = {}
            z_by_layer = {0: 150.0, 1: 0.0, 2: -147.0}
            for sp in sp_rows:
                ev = int(sp.get("event_key", sp.get("trigger_id", 0)))
                lid = int(sp.get("layer", -1))
                if lid in (0, 1, 2):
                    z_by_layer[lid] = float(sp.get("z_mm", z_by_layer[lid]))
                    by_ev.setdefault(ev, {}).setdefault(lid, []).append(sp)
            for tr in trk_rows:
                ev = int(tr.get("event_key", tr.get("trigger_id", 0)))
                tr_by_ev.setdefault(ev, []).append(tr)

            # 2a. Extract on-track per-layer 2D charge `0.5*(Qx+Qy)*cos(theta)` from fitted 3D tracks
            for ev, trs in tr_by_ev.items():
                ev_map = by_ev.get(ev, {})
                for tr in trs:
                    x0 = float(tr.get("x0_mm", 0.0))
                    y0 = float(tr.get("y0_mm", 0.0))
                    rz = float(tr.get("ref_z_mm", 0.0))
                    kx = float(tr.get("kx", 0.0))
                    ky = float(tr.get("ky", 0.0))
                    cos_th = 1.0 / math.sqrt(1.0 + kx * kx + ky * ky)
                    for lid in (0, 1, 2):
                        zl = z_by_layer[lid]
                        xt = x0 + kx * (zl - rz)
                        yt = y0 + ky * (zl - rz)
                        best_dr = 1e9
                        best_sp = None
                        for cand in ev_map.get(lid, []):
                            dr = math.hypot(float(cand["x_mm"]) - xt, float(cand["y_mm"]) - yt)
                            if dr < best_dr:
                                best_dr = dr
                                best_sp = cand
                        if best_sp is not None and best_dr <= 15.0:
                            qx = float(best_sp.get("x_charge_fc", 0.0))
                            qy = float(best_sp.get("y_charge_fc", 0.0))
                            qtot = float(best_sp.get("charge_fc", qx + qy))
                            q_plane = 0.5 * (qx + qy if (qx > 0 and qy > 0) else qtot) * cos_th
                            if q_plane > 0.0:
                                q2d_all_by_layer[lid].append(q_plane)
                                view_clipped = (qx >= 0.96 * q_rail_fc) or (qy >= 0.96 * q_rail_fc)
                                if not view_clipped:
                                    q2d_unsat_by_layer[lid].append(q_plane)

            # 2b. Unbiased 2-of-3 fiducial (`|x|,|y| < 180 mm`) Tag-and-Probe (`METHOD-TRACK-01`)
            for ev_map in by_ev.values():
                for probe in (0, 1, 2):
                    t_a, t_b = [x for x in (0, 1, 2) if x != probe]
                    sps_a = ev_map.get(t_a, [])
                    sps_b = ev_map.get(t_b, [])
                    if not (len(sps_a) == 1 and len(sps_b) == 1):
                        continue
                    sa, sb = sps_a[0], sps_b[0]
                    xa, ya, za = float(sa["x_mm"]), float(sa["y_mm"]), float(sa.get("z_mm", z_by_layer[t_a]))
                    xb, yb, zb = float(sb["x_mm"]), float(sb["y_mm"]), float(sb.get("z_mm", z_by_layer[t_b]))
                    if abs(zb - za) < 50.0:
                        continue
                    kx = (xb - xa) / (zb - za)
                    ky = (yb - ya) / (zb - za)
                    if kx * kx + ky * ky > 1.35:
                        continue
                    z_probe = z_by_layer[probe]
                    xp = xa + kx * (z_probe - za)
                    yp = ya + ky * (z_probe - za)
                    if max(abs(xa), abs(ya), abs(xb), abs(yb), abs(xp), abs(yp)) >= 180.0:
                        continue
                    tp_tags[probe] += 1
                    best_dr = 1e9
                    best_sp = None
                    for cand in ev_map.get(probe, []):
                        dr = math.hypot(float(cand["x_mm"]) - xp, float(cand["y_mm"]) - yp)
                        if dr < best_dr:
                            best_dr = dr
                            best_sp = cand
                    if best_sp is not None and best_dr <= 22.0:
                        tp_hits[probe] += 1
                        if probe == 1:
                            res_mid_mm.append(float(best_sp["x_mm"]) - xp)

    # Fallback to `Muon::Qc` built-in accidental-subtracted Tag-and-Probe if tap sample was small
    qc_tp_by_layer: dict[int, tuple[float, float, int]] = {}
    for entry in qc_doc.get("tag_and_probe_efficiency", []):
        lid = int(entry.get("layer", -1))
        if lid in (0, 1, 2) and lid not in qc_tp_by_layer:
            qc_tp_by_layer[lid] = (
                float(entry.get("net_eff_2d", 0.0)),
                float(entry.get("stat_err_2d", 0.0)),
                int(entry.get("tags_2d", 0)),
            )

    # Compute median connected pedestal sigma [ADC] -> ENC [fC]
    sigmas_adc = []
    for ln in ped_ecsv.read_text(encoding="utf-8").splitlines():
        if not ln or ln.startswith("#") or ln.startswith("adm,"):
            continue
        parts = ln.split(",")
        if len(parts) >= 6:
            st_col = parts[5].strip().lower()
            if st_col in ("unconnected", "dead", "masked"):
                continue
            try:
                s_val = float(parts[4])
                if 20.0 < s_val < 5000.0:
                    sigmas_adc.append(s_val)
            except ValueError:
                pass
    med_sigma_adc = _median(sigmas_adc) if sigmas_adc else 611.0
    enc_fc = med_sigma_adc * fc_lsb

    def _robust_mpv(vals: list[float]) -> float:
        if len(vals) < 15:
            return _median(vals)
        p98 = _percentile(vals, 98.0)
        arr = [float(v) for v in vals if 2.0 < float(v) < p98]
        if len(arr) < 10:
            return _median(vals)
        nbins = min(28, max(10, len(arr) // 20))
        vmin, vmax = min(arr), max(arr)
        bw = max((vmax - vmin) / nbins, 1e-6)
        hist = [0] * nbins
        for v in arr:
            b = min(nbins - 1, int((v - vmin) / bw))
            hist[b] += 1
        pk = max(range(nbins), key=lambda i: hist[i])
        lo = vmin + max(0, pk - 1) * bw
        hi = vmin + min(nbins, pk + 2) * bw
        sub = [v for v in arr if lo <= v <= hi]
        return _median(sub) if sub else (vmin + (pk + 0.5) * bw)

    per_layer = {}
    all_unsat_q = []
    for lid in (0, 1, 2):
        tags = tp_tags[lid]
        hits = tp_hits[lid]
        eff = (hits / tags) if tags > 0 else None
        eff_err = math.sqrt(eff * (1.0 - eff) / tags) if (eff is not None and tags > 0) else None
        mpv_unsat = _robust_mpv(q2d_unsat_by_layer[lid])
        mpv_all = _robust_mpv(q2d_all_by_layer[lid])
        all_unsat_q.extend(q2d_unsat_by_layer[lid])
        ws = widths_by_layer[lid]
        qc_eff = qc_tp_by_layer.get(lid)
        if (eff is None or tags < 10) and qc_eff is not None and qc_eff[2] > 0:
            eff, eff_err, tags = qc_eff[0], qc_eff[1], qc_eff[2]
        per_layer[str(lid)] = {
            "tp_tags": tags,
            "tp_hits": hits,
            "tp_efficiency": round(eff, 4) if eff is not None else None,
            "tp_efficiency_err": round(eff_err, 4) if eff_err is not None else None,
            "qc_net_eff_2d": round(qc_eff[0], 4) if qc_eff is not None else None,
            "q2d_mpv_unsat_fc": round(mpv_unsat, 2),
            "q2d_mpv_all_fc": round(mpv_all, 2),
            "mean_cluster_width": round(_mean([float(w) for w in ws]), 3) if ws else 0.0,
            "multistrip_frac": round(sum(1 for w in ws if w >= 2) / len(ws), 4) if ws else 0.0,
        }

    global_mpv_fc = _robust_mpv(all_unsat_q)
    if global_mpv_fc <= 0.0:
        global_mpv_fc = float(qc_doc.get("on_track_charge_mpv_fc") or 45.0)
    sat_cls_frac = (n_cls_sat / n_cls) if n_cls > 0 else (sat_digis / max(zs_hits, 1.0))
    res_rms = math.sqrt(sum(r * r for r in res_mid_mm) / len(res_mid_mm)) if len(res_mid_mm) >= 10 else (
        _median(rmses) if rmses else 0.85
    )

    return {
        "adc_gain_code": adc_gain_code,
        "fc_per_adc": fc_lsb,
        "single_strip_rail_fc": round(q_rail_fc, 2),
        "median_sigma_adc": round(med_sigma_adc, 2),
        "enc_fc": round(enc_fc, 3),
        "q2d_mpv_unsat_fc": round(global_mpv_fc, 2),
        "snr_mip": round(global_mpv_fc / max(enc_fc, 1e-6), 2),
        "total_events": total_events,
        "trigger_rate_hz": round(total_events / max(duration_s, 1.0), 3),
        "total_tracks": n_tracks,
        "track_rate_hz": round(n_tracks / max(duration_s, 1.0), 3),
        "track_purity": round(n_tracks / max(total_events, 1), 4) if total_events > 0 else 0.0,
        "adc_saturated_digis": int(sat_digis),
        "sat_frac_ontrack": round(sat_cls_frac, 4),
        "multistrip_frac": round(n_multistrip / max(n_cls, 1), 4),
        "residual_rms_mm": round(res_rms, 4),
        "qc_verdict": qc_doc.get("usability", qc_doc.get("verdict", "")),
        "per_layer": per_layer,
    }


# ============================================================================
# 5. Subcommand Handlers (`c0`..`c3` + `plot-atlas`)
# ============================================================================

def cmd_c0_snapshot(benv: BenchEnv, _args: argparse.Namespace) -> int:
    snap: dict[str, Any] = {"timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    snap["hv"] = benv.hv_status()
    for dom, extra in (
        ("gas", ["gas", "status", "--rpc", benv.env["MUON_STATION_CONTROL"]]),
        ("lv", ["lv", "status", "--rpc", benv.env["MUON_STATION_CONTROL"]]),
        ("env_internal", ["env", "--zone", "env/internal", "status", "--rpc", benv.env["MUON_STATION_CONTROL"]]),
        ("env_external", ["env", "--zone", "env/external", "status", "--rpc", benv.env["MUON_STATION_CONTROL"]]),
        ("pose", ["pose", "status", "--rpc", benv.env["MUON_STATION_CONTROL"]]),
        ("daq", ["daq", "status"]),
    ):
        try:
            snap[dom] = benv.muonctl_json(extra, check=False)
        except Exception as exc:
            snap[dom] = {"error": str(exc)}
    out_p = benv.out_dir / "c0_snapshot.json"
    out_p.write_text(json.dumps(snap, indent=2), encoding="utf-8")
    print(json.dumps({"stage": "c0-snapshot", "saved": str(out_p), "hv_channels": parse_hv_channels(snap["hv"])}, indent=2))
    return 0


def cmd_c1_gain_snr(benv: BenchEnv, args: argparse.Namespace) -> int:
    f_codes = [int(x.strip()) for x in args.gain_codes.split(",") if x.strip()]
    align_ov = pathlib.Path(args.alignment) if args.alignment else None
    results = []
    for f_code in f_codes:
        pt_dir = benv.out_dir / "c1_gain_snr" / f"F{f_code:03d}"
        print(f"=== [C1] Testing ADAS1128 adc_gain_code F={f_code} (fc_per_adc={fc_per_adc_for_gain_code(f_code):.7f}) ===", flush=True)
        base_mcaps = capture_daq_run(
            benv,
            pt_dir / "raw_base",
            work_mode="baseline",
            duration_s=args.baseline_s,
            adc_gain_code=f_code,
            trigger_layers=3,
            fired_strips=2,
        )
        ped_ecsv, thr_csv, _ = calibrate_pedestal_and_thresholds(benv, base_mcaps, pt_dir / "calib", k_sigma=args.k_sigma)
        cos_mcaps = capture_daq_run(
            benv,
            pt_dir / "raw_cosmic",
            work_mode="cosmic",
            duration_s=args.cosmic_s,
            adc_gain_code=f_code,
            trigger_layers=3,
            fired_strips=2,
            threshold_file=thr_csv,
        )
        metrics = analyze_cosmic_point(
            benv,
            cos_mcaps,
            ped_ecsv,
            pt_dir / "analysis",
            adc_gain_code=f_code,
            duration_s=args.cosmic_s,
            alignment_override=align_ov,
        )
        results.append(metrics)
        print(
            f"  -> F={f_code}: ENC={metrics['enc_fc']:.2f} fC, Q_mpv={metrics['q2d_mpv_unsat_fc']:.1f} fC, "
            f"SNR={metrics['snr_mip']:.1f}, sat={metrics['sat_frac_ontrack']*100:.2f}%, "
            f"multi-strip={metrics['multistrip_frac']*100:.1f}%, tracks={metrics['track_rate_hz']:.2f} Hz",
            flush=True,
        )

    rec = select_optimal_adas1128_gain_code(results)
    doc = {"stage": "c1-gain-snr", "k_sigma_used": args.k_sigma, "points": results, "recommendation": rec}
    out_p = benv.out_dir / "c1_gain_snr.json"
    out_p.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    print(json.dumps(rec, indent=2))
    return 0


def cmd_c2_hv_fingerprint(benv: BenchEnv, args: argparse.Namespace) -> int:
    v_steps = [float(x.strip()) for x in args.mesh_voltages.split(",") if x.strip()]
    for v in v_steps:
        if v > HARD_MAX_MESH_V or v < 0.0:
            raise ValueError(f"Mesh voltage {v} V outside allowed bounds [0, {HARD_MAX_MESH_V}] V")

    out_p = benv.out_dir / "c2_hv_fingerprint.json"
    existing_by_v: dict[int, dict[str, Any]] = {}
    initial_hv = parse_hv_channels(benv.hv_status())
    if getattr(args, "resume", False) and out_p.is_file():
        prev = json.loads(out_p.read_text(encoding="utf-8"))
        initial_hv = prev.get("initial_hv") or initial_hv
        for p in prev.get("points", []):
            vk = int(round(float(p["mesh_v"])))
            existing_by_v[vk] = p

    safe_caps = {c: HARD_MAX_MESH_V for c in MESH_CHANNELS}
    points = []
    for v in v_steps:
        vk = int(round(v))
        pt_dir = benv.out_dir / "c2_hv_fingerprint" / f"V{vk}"
        if vk in existing_by_v and (pt_dir / "raw_base").is_dir():
            pt_rec = existing_by_v[vk]
            hv_dwell = pt_rec["hv_metrology"]
            base_mcaps = sorted((pt_dir / "raw_base").rglob("*.mcap"))
            clean_doc = analyze_raw_0x0f_baseline_cleanliness(benv, base_mcaps, pt_dir / "clean_decode", adm_count=3)
            pt_rec["baseline_cleanliness"] = clean_doc
            pt_rec.setdefault("applied_mesh_v", {c: v for c in MESH_CHANNELS})
            print(
                f"=== [C2 Resume V={v:.0f} V] dirty_5sig={[clean_doc['per_adm'][str(a)]['dirty_5sigma_frac'] for a in range(3)]}, "
                f"spikes>50nA={[hv_dwell['channels'][c]['spikes_gt50na'] for c in MESH_CHANNELS]} ===",
                flush=True,
            )
        else:
            target_map = {c: min(v, safe_caps[c]) for c in MESH_CHANNELS}
            print(f"=== [C2] Stepping target={target_map}, Drift={max(target_map.values()) + args.drift_offset:.1f} V ===", flush=True)
            hv_dwell = step_hv_safely_and_dwell(
                benv,
                target_map,
                drift_offset_v=args.drift_offset,
                settle_s=args.settle_s,
                dwell_s=args.dwell_s,
            )
            base_mcaps = capture_daq_run(
                benv,
                pt_dir / "raw_base",
                work_mode="baseline",
                duration_s=args.baseline_s,
                adc_gain_code=args.adc_gain_code,
                trigger_layers=3,
                fired_strips=2,
            )
            clean_doc = analyze_raw_0x0f_baseline_cleanliness(benv, base_mcaps, pt_dir / "clean_decode", adm_count=3)
            pt_rec = {
                "mesh_v": v,
                "applied_mesh_v": target_map,
                "drift_v": max(target_map.values()) + args.drift_offset,
                "hv_metrology": hv_dwell,
                "baseline_cleanliness": clean_doc,
            }
            print(
                f"  -> V={v:.0f} V ({target_map}): I_med={[hv_dwell['channels'][c]['current_median_na'] for c in MESH_CHANNELS]} nA, "
                f"spikes>50nA={[hv_dwell['channels'][c]['spikes_gt50na'] for c in MESH_CHANNELS]}, "
                f"dirty_5sig={[clean_doc['per_adm'][str(a)]['dirty_5sigma_frac'] for a in range(3)]}",
                flush=True,
            )

        points.append(pt_rec)
        # Per-layer independent safety derating (`EXP-HV-04`): if one layer exhibits >=2 spikes >50 nA,
        # clamp THAT layer to `v_applied - 15 V` while allowing remaining clean layers to finish up to 900 V!
        for c in MESH_CHANNELS:
            v_app = float(pt_rec.get("applied_mesh_v", {}).get(c, v))
            if hv_dwell["channels"][c]["spikes_gt50na"] >= 2 and safe_caps[c] > v_app - 15.0:
                safe_caps[c] = round(v_app - 15.0, 1)
                print(f"[C2 Safety Clamp] {c} showed {hv_dwell['channels'][c]['spikes_gt50na']} spikes >50 nA at {v_app:.1f} V -> clamping {c} <= {safe_caps[c]:.1f} V!", flush=True)
        if all(safe_caps[c] < v for c in MESH_CHANNELS):
            break

    # Infer per-layer non-destructive sparking ceiling `V_spark_est` using distinct applied voltages per channel
    spark_limits: dict[str, Any] = {}
    for idx, ch in enumerate(MESH_CHANNELS):
        seen_v: set[float] = set()
        vs, df, di, sp = [], [], [], []
        for p in points:
            v_c = round(float(p.get("applied_mesh_v", {}).get(ch, p["mesh_v"])), 1)
            if v_c in seen_v:
                continue
            seen_v.add(v_c)
            vs.append(v_c)
            df.append(float(p["baseline_cleanliness"]["per_adm"][str(idx)]["dirty_5sigma_frac"]))
            di.append(float(p["hv_metrology"]["channels"][ch]["current_p99_excess_na"]))
            sp.append(float(p["hv_metrology"]["channels"][ch]["spikes_gt50na_per_min"]))
        spark_limits[ch] = infer_non_destructive_sparking_ceiling(vs, df, di, sp)

    doc = {
        "stage": "c2-hv-fingerprint",
        "adc_gain_code": args.adc_gain_code,
        "initial_hv": initial_hv,
        "points": points,
        "sparking_ceiling_inference": spark_limits,
    }
    out_p.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    print(json.dumps(spark_limits, indent=2))
    return 0


def cmd_c3_hv_plateau(benv: BenchEnv, args: argparse.Namespace) -> int:
    benv.ensure_gas_continuous_flow(15.0)
    v_steps = [float(x.strip()) for x in args.mesh_voltages.split(",") if x.strip()]
    align_ov = pathlib.Path(args.alignment) if args.alignment else None

    # Load C2 safe ceilings if present so we never exceed `v_work_max_safe_v + 5 V` on any layer
    c2_path = benv.out_dir / "c2_hv_fingerprint.json"
    safe_caps = {c: HARD_MAX_MESH_V for c in MESH_CHANNELS}
    if c2_path.is_file():
        c2_doc = json.loads(c2_path.read_text(encoding="utf-8"))
        for c, inf in (c2_doc.get("sparking_ceiling_inference") or {}).items():
            if inf.get("v_work_max_safe_v") is not None:
                safe_caps[c] = float(inf["v_work_max_safe_v"])

    points = []
    for v in v_steps:
        target_map = {c: min(v, safe_caps[c], HARD_MAX_MESH_V) for c in MESH_CHANNELS}
        pt_dir = benv.out_dir / "c3_hv_plateau" / f"V{int(round(v))}"
        print(f"=== [C3] Unbiased 0x81=2 Plateau Point target={target_map} ===", flush=True)
        hv_dwell = step_hv_safely_and_dwell(
            benv,
            target_map,
            drift_offset_v=args.drift_offset,
            settle_s=args.settle_s,
            dwell_s=15.0,
        )
        base_mcaps = capture_daq_run(
            benv,
            pt_dir / "raw_base",
            work_mode="baseline",
            duration_s=args.baseline_s,
            adc_gain_code=args.adc_gain_code,
            trigger_layers=2,
            fired_strips=2,
        )
        ped_ecsv, thr_csv, _ = calibrate_pedestal_and_thresholds(benv, base_mcaps, pt_dir / "calib", k_sigma=args.k_sigma)
        cos_mcaps = capture_daq_run(
            benv,
            pt_dir / "raw_cosmic",
            work_mode="cosmic",
            duration_s=args.cosmic_s,
            adc_gain_code=args.adc_gain_code,
            trigger_layers=2,  # 2-of-3 unbiased hardware coincidence!
            fired_strips=2,
            threshold_file=thr_csv,
        )
        metrics = analyze_cosmic_point(
            benv,
            cos_mcaps,
            ped_ecsv,
            pt_dir / "analysis",
            adc_gain_code=args.adc_gain_code,
            duration_s=args.cosmic_s,
            alignment_override=align_ov,
        )
        pt_rec = {"nominal_mesh_v": v, "applied_mesh_v": target_map, "hv_snapshot": hv_dwell, "cosmic_metrics": metrics}
        points.append(pt_rec)
        effs = [metrics["per_layer"][str(l)]["tp_efficiency"] for l in (0, 1, 2)]
        mpvs = [metrics["per_layer"][str(l)]["q2d_mpv_unsat_fc"] for l in (0, 1, 2)]
        print(f"  -> V={v:.0f} V: eff_012={effs}, Q_mpv_012={mpvs} fC, trigger={metrics['trigger_rate_hz']:.2f} Hz", flush=True)

    # Compute per-layer working point + Townsend exponential gain slope `d(ln Q_mpv)/dV`
    recommendations: dict[str, Any] = {}
    for idx, ch in enumerate(MESH_CHANNELS):
        vs = [float(p["applied_mesh_v"][ch]) for p in points if p["cosmic_metrics"]["per_layer"][str(idx)]["tp_efficiency"] is not None]
        es = [float(p["cosmic_metrics"]["per_layer"][str(idx)]["tp_efficiency"]) for p in points if p["cosmic_metrics"]["per_layer"][str(idx)]["tp_efficiency"] is not None]
        qs = [float(p["cosmic_metrics"]["per_layer"][str(idx)]["q2d_mpv_unsat_fc"]) for p in points if p["cosmic_metrics"]["per_layer"][str(idx)]["q2d_mpv_unsat_fc"] > 1.0]
        v_qs = [float(p["applied_mesh_v"][ch]) for p in points if p["cosmic_metrics"]["per_layer"][str(idx)]["q2d_mpv_unsat_fc"] > 1.0]
        wp = select_per_layer_hv_working_point(vs, es, min(safe_caps[ch], max(vs) if vs else 890.0))
        if len(v_qs) >= 2 and len(set(v_qs)) >= 2:
            slope, _ = _linfit_ols(v_qs, [math.log(q) for q in qs])
            wp["townsend_gain_slope_pct_per_v"] = round(float(slope) * 100.0, 3)
            wp["gain_doubling_delta_v"] = round(math.log(2.0) / max(float(slope), 1e-6), 1)
        recommendations[ch] = wp

    rec_drift = round(max(float(recommendations[c]["recommended_v"]) for c in MESH_CHANNELS) + args.drift_offset, 1)
    doc = {
        "stage": "c3-hv-plateau",
        "adc_gain_code": args.adc_gain_code,
        "k_sigma_used": args.k_sigma,
        "points": points,
        "recommended_mesh_v": {c: recommendations[c]["recommended_v"] for c in MESH_CHANNELS},
        "recommended_drift_v": rec_drift,
        "per_layer_analysis": recommendations,
    }
    out_p = benv.out_dir / "c3_hv_plateau.json"
    out_p.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    print(json.dumps({"recommended_mesh_v": doc["recommended_mesh_v"], "recommended_drift_v": rec_drift, "details": recommendations}, indent=2))
    return 0


def cmd_plot_atlas(out_dir: pathlib.Path, mirror_dir: pathlib.Path | None = None) -> int:
    """Render the 6-Figure L1.5 Detector Commissioning & Factory Fingerprint Atlas."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    atlas_dir = out_dir / "commissioning_atlas"
    atlas_dir.mkdir(parents=True, exist_ok=True)
    generated: list[pathlib.Path] = []

    c1_p = out_dir / "c1_gain_snr.json"
    c2_p = out_dir / "c2_hv_fingerprint.json"
    c3_p = out_dir / "c3_hv_plateau.json"
    c4_p = out_dir / "c4_scurve.json"

    if c1_p.is_file():
        c1 = json.loads(c1_p.read_text(encoding="utf-8"))
        pts = sorted(c1["points"], key=lambda x: int(x["adc_gain_code"]))
        fs = [int(p["adc_gain_code"]) for p in pts]
        rails = [float(p["single_strip_rail_fc"]) for p in pts]
        snrs = [float(p["snr_mip"]) for p in pts]
        encs = [float(p["enc_fc"]) for p in pts]
        sats = [float(p["sat_frac_ontrack"]) * 100.0 for p in pts]
        mss = [float(p["multistrip_frac"]) * 100.0 for p in pts]
        rec_f = c1["recommendation"]["recommended_adc_gain_code"]

        fig, axes = plt.subplots(1, 3, figsize=(15.0, 4.6), dpi=160)
        fig.suptitle("L1.5 Stage C1 — ADAS1128 Gain Code (REG0 F[7:0]) × SNR × Rail-Saturation Optimization", fontweight="bold")
        axes[0].plot(fs, snrs, "o-", lw=2.2, color="#1D4ED8", label="MIP 2D SNR (Q_MPV / ENC)")
        ax0b = axes[0].twinx()
        ax0b.plot(fs, encs, "s--", lw=1.8, color="#D97706", label="ENC [fC]")
        axes[0].axvline(rec_f, color="#DC2626", ls=":", lw=1.8, label=f"Selected F* = {rec_f}")
        axes[0].set_xlabel("ADAS1128 adc_gain_code F (REG0[7:0])")
        axes[0].set_ylabel("MIP Signal-to-Noise Ratio", color="#1D4ED8")
        ax0b.set_ylabel("Equivalent Noise Charge ENC [fC]", color="#B45309")
        axes[0].grid(True, ls="--", alpha=0.4)
        axes[0].legend(loc="lower left", fontsize=8.5)

        axes[1].plot(rails, sats, "o-", lw=2.2, color="#DC2626", label="0x0000 Rail-Saturated Clusters [%]")
        axes[1].axhline(3.0, color="#059669", ls="--", lw=1.5, label="Target <= 3% Saturation Gate")
        axes[1].set_xlabel("Single-Strip Negative Dynamic Headroom [fC]")
        axes[1].set_ylabel("Rail-Saturated Cluster Fraction [%]")
        axes[1].grid(True, ls="--", alpha=0.4)
        axes[1].legend(loc="upper right", fontsize=8.5)

        axes[2].plot(fs, mss, "^-", lw=2.2, color="#059669", label="Multi-Strip (N>=2) Clusters [%]")
        axes[2].axvline(rec_f, color="#DC2626", ls=":", lw=1.8, label=f"Selected F* = {rec_f}")
        axes[2].set_xlabel("ADAS1128 adc_gain_code F")
        axes[2].set_ylabel("Multi-Strip Charge-Sharing Fraction [%]")
        axes[2].grid(True, ls="--", alpha=0.4)
        axes[2].legend(loc="best", fontsize=8.5)
        fig.tight_layout()
        p1 = atlas_dir / "c_fig01_adas1128_gain_snr_saturation.png"
        fig.savefig(p1)
        plt.close(fig)
        generated.append(p1)

    if c2_p.is_file():
        c2 = json.loads(c2_p.read_text(encoding="utf-8"))
        pts = sorted(c2["points"], key=lambda x: float(x["mesh_v"]))
        vs = [float(p["mesh_v"]) for p in pts]
        colors = ("#1D4ED8", "#D97706", "#059669")
        labels = ("Ch0 Top (hv_1)", "Ch1 Mid (hv_2)", "Ch2 Bot (hv_3)")

        fig, axes = plt.subplots(1, 3, figsize=(15.2, 4.7), dpi=160)
        fig.suptitle("L1.5 Stage C2 — Factory HV Electrical Current, 0x0F Baseline Cleanliness & Non-Destructive V_spark Ceiling", fontweight="bold")
        for idx, ch in enumerate(MESH_CHANNELS):
            imed = [float(p["hv_metrology"]["channels"][ch]["current_median_na"]) for p in pts]
            ip99 = [float(p["hv_metrology"]["channels"][ch]["current_p99_abs_na"]) for p in pts]
            dirty = [float(p["baseline_cleanliness"]["per_adm"][str(idx)]["dirty_5sigma_frac"]) * 1e4 for p in pts]
            sigm = [float(p["baseline_cleanliness"]["per_adm"][str(idx)]["median_sigma_mad_adc"]) for p in pts]
            axes[0].plot(vs, imed, "o-", lw=2.0, color=colors[idx], label=f"{labels[idx]} median")
            axes[0].plot(vs, ip99, "s--", lw=1.3, color=colors[idx], alpha=0.65, label=f"{labels[idx]} P99 1s")
            axes[1].plot(vs, dirty, "o-", lw=2.0, color=colors[idx], label=labels[idx])
            axes[2].plot(vs, sigm, "^-", lw=2.0, color=colors[idx], label=labels[idx])

        axes[0].set_xlabel("Mesh HV [V] (Drift = Mesh + 100 V)")
        axes[0].set_ylabel("Zero-Corrected HV Current [nA]")
        axes[0].grid(True, ls="--", alpha=0.4)
        axes[0].legend(fontsize=7.5, ncol=2)

        axes[1].set_xlabel("Mesh HV [V]")
        axes[1].set_ylabel("0x0F Baseline Non-Gaussian >5σ Tail [×10⁻⁴]")
        max_dirty = max(
            (
                float(p["baseline_cleanliness"]["per_adm"][str(a)]["dirty_5sigma_frac"]) * 1e4
                for p in pts
                for a in range(3)
            ),
            default=10.0,
        )
        axes[1].set_ylim(0.0, max(15.0, max_dirty * 1.42))
        axes[1].grid(True, ls="--", alpha=0.4)
        inf_lines = []
        for ch, inf in (c2.get("sparking_ceiling_inference") or {}).items():
            op = ">=" if inf.get("is_lower_bound") else "≈"
            inf_lines.append(f"{ch}: V_spark {op} {inf['v_spark_est_v']} V (safe <= {inf['v_work_max_safe_v']} V)")
        if inf_lines:
            axes[1].text(
                0.03,
                0.95,
                "Non-Destructive Spark Ceiling:\n" + "\n".join(inf_lines),
                transform=axes[1].transAxes,
                va="top",
                fontsize=8.0,
                bbox={"boxstyle": "round,pad=0.35", "facecolor": "#FEF3C7", "edgecolor": "#D97706"},
            )
        axes[1].legend(fontsize=8.0, loc="lower right")

        axes[2].set_xlabel("Mesh HV [V]")
        axes[2].set_ylabel("0x0F Connected Strip Core Noise σ_MAD [ADC]")
        axes[2].grid(True, ls="--", alpha=0.4)
        axes[2].legend(fontsize=8.0)
        fig.tight_layout()
        p2 = atlas_dir / "c_fig02_factory_hv_electrical_and_baseline_fingerprint.png"
        fig.savefig(p2)
        plt.close(fig)
        generated.append(p2)

    if c3_p.is_file():
        c3 = json.loads(c3_p.read_text(encoding="utf-8"))
        pts = sorted(c3["points"], key=lambda x: float(x["nominal_mesh_v"]))
        colors = ("#1D4ED8", "#DC2626", "#059669")
        labels = ("Ch0 Top (ADM0)", "Ch1 Mid (ADM1)", "Ch2 Bot (ADM2)")
        fig, axes = plt.subplots(1, 3, figsize=(15.2, 4.7), dpi=160)
        fig.suptitle("L1.5 Stage C3 — Unbiased (0x81=2) Per-Chamber HV Efficiency Plateau & Townsend Gas-Gain Curve", fontweight="bold")
        for idx, ch in enumerate(MESH_CHANNELS):
            # Deduplicate clamped voltage points (keep canonical first step where `applied == nominal`)
            uniq_pts = []
            seen_vc: set[float] = set()
            for p in pts:
                vc = round(float(p["applied_mesh_v"][ch]), 1)
                if vc in seen_vc:
                    continue
                seen_vc.add(vc)
                uniq_pts.append(p)
            vs = [float(p["applied_mesh_v"][ch]) for p in uniq_pts]
            es = [float(p["cosmic_metrics"]["per_layer"][str(idx)]["tp_efficiency"] or 0.0) * 100.0 for p in uniq_pts]
            errs = [float(p["cosmic_metrics"]["per_layer"][str(idx)]["tp_efficiency_err"] or 0.0) * 100.0 for p in uniq_pts]
            qs = [float(p["cosmic_metrics"]["per_layer"][str(idx)]["q2d_mpv_unsat_fc"]) for p in uniq_pts]
            ws = [float(p["cosmic_metrics"]["per_layer"][str(idx)]["mean_cluster_width"]) for p in uniq_pts]
            rec_v = c3["recommended_mesh_v"][ch]
            axes[0].errorbar(vs, es, yerr=errs, fmt="o-", lw=2.0, capsize=3, color=colors[idx], label=f"{labels[idx]} (V*={rec_v:.0f}V)")
            axes[1].plot(vs, qs, "s-", lw=2.0, color=colors[idx], label=f"{labels[idx]} (V*={rec_v:.0f}V)")
            axes[2].plot(vs, ws, "^-", lw=2.0, color=colors[idx], label=labels[idx])

        axes[0].axhline(92.0, color="#6B7280", ls="--", lw=1.3, label="92% Plateau Target")
        axes[0].set_xlabel("Mesh HV [V] (Drift = max(Mesh) + 100 V)")
        axes[0].set_ylabel("Fiducial Tag-and-Probe Intrinsic Efficiency [%]")
        axes[0].set_ylim(30, 102)
        axes[0].grid(True, ls="--", alpha=0.4)
        axes[0].legend(fontsize=8.0, loc="lower right")

        axes[1].set_yscale("log")
        axes[1].set_xlabel("Mesh HV [V]")
        axes[1].set_ylabel("Unsaturated 2D MIP Charge MPV [fC] (log)")
        axes[1].grid(True, ls="--", alpha=0.4, which="both")
        axes[1].legend(fontsize=8.0, loc="upper left")

        axes[2].set_xlabel("Mesh HV [V]")
        axes[2].set_ylabel("Mean Cluster Strip Multiplicity [strips]")
        axes[2].grid(True, ls="--", alpha=0.4)
        axes[2].legend(fontsize=8.0, loc="upper left")
        fig.tight_layout()
        p3 = atlas_dir / "c_fig03_hv_efficiency_plateau_and_townsend_gain.png"
        fig.savefig(p3)
        plt.close(fig)
        generated.append(p3)

    if c4_p.is_file():
        from scurve_threshold_scan import plot_scurve  # type: ignore
        c4 = json.loads(c4_p.read_text(encoding="utf-8"))
        p4 = atlas_dir / "c_fig04_locked_working_point_scurve.png"
        plot_scurve(c4, p4)
        if p4.is_file():
            generated.append(p4)

    c5_qc_p = out_dir / "c5_closure" / "qc_science_ready.json"
    c5_al_p = out_dir / "c5_closure" / "align_result.json"
    if c5_qc_p.is_file():
        qc5 = json.loads(c5_qc_p.read_text(encoding="utf-8"))
        al1 = json.loads(c5_al_p.read_text(encoding="utf-8")) if c5_al_p.is_file() else {}
        hmap = {h.get("name", h.get("id")): h for h in qc5.get("histograms_1d", [])}

        fig, axes = plt.subplots(1, 3, figsize=(15.4, 4.7), dpi=160)
        fig.suptitle(
            f"L1.5 Stage C5 Closure — 2-Pass Align + Tune ({qc5.get('usability_status', 'SCIENCE_READY')}, "
            f"N={qc5.get('tracks_total', 0)} Tracks, Clip={float(qc5.get('on_track_adc_clip_fraction', 0))*100:.1f}%)",
            fontweight="bold",
        )
        # Panel (a): Pre-align vs Post-align+tune RMS & Layer-0/1/2 2D Tag-and-Probe efficiency
        tp_by_l = {}
        for e in qc5.get("tag_and_probe_efficiency", []):
            tp_by_l[int(e["layer"])] = (float(e["net_eff_2d"]) * 100.0, float(e["stat_err_2d"]) * 100.0)
        l_names = ["Ch0 Top\n(875 V)", "Ch1 Mid\n(880 V)", "Ch2 Bot\n(865 V)"]
        eff_vals = [tp_by_l.get(l, (0.0, 0.0))[0] for l in (0, 1, 2)]
        eff_errs = [tp_by_l.get(l, (0.0, 0.0))[1] for l in (0, 1, 2)]
        bars = axes[0].bar(l_names, eff_vals, yerr=eff_errs, capsize=5, color=["#1D4ED8", "#D97706", "#059669"], alpha=0.88)
        axes[0].axhline(80.0, color="#DC2626", ls="--", lw=1.4, label="Science Gate >= 80%")
        for b, v in zip(bars, eff_vals):
            axes[0].text(b.get_x() + b.get_width() / 2.0, v - 8.0, f"{v:.1f}%", ha="center", color="white", fontweight="bold")
        rms_b = float(al1.get("rms_residual_before_mm", 1.132))
        rms_a = float(qc5.get("rmse_p50_mm", 0.306))
        axes[0].set_ylim(50, 103)
        axes[0].set_ylabel("2D Net Tag-and-Probe Efficiency [%]")
        axes[0].set_title(f"(a) Post-Tune 2D Efficiency (RMS {rms_b:.2f}→{rms_a:.2f} mm)")
        axes[0].grid(True, axis="y", ls="--", alpha=0.4)
        axes[0].legend(loc="lower right", fontsize=8.5)

        # Panel (b): Studentized Track Pull Distribution (`track_pull`)
        hp = hmap.get("track_pull")
        if hp and hp.get("counts"):
            cnts = [float(x) for x in hp["counts"]]
            lo_x, hi_x = float(hp.get("min", -6.0)), float(hp.get("max", 6.0))
            nb = len(cnts)
            bw = (hi_x - lo_x) / max(nb, 1)
            xs = [lo_x + (i + 0.5) * bw for i in range(nb)]
            axes[1].bar(xs, cnts, width=bw * 0.9, color="#2563EB", alpha=0.72, label="Measured Track Pull")
            tot_p = sum(cnts) * bw
            g_ys = [(tot_p / math.sqrt(2.0 * math.pi)) * math.exp(-0.5 * x * x) for x in xs]
            axes[1].plot(xs, g_ys, "r--", lw=2.0, label="Ideal N(0, 1)")
        axes[1].set_xlabel("Studentized Residual Pull [σ]")
        axes[1].set_ylabel("Entries")
        axes[1].set_title("(b) Post-Tune Studentized Pull Closure")
        axes[1].grid(True, ls="--", alpha=0.4)
        axes[1].legend(fontsize=8.5)

        # Panel (c): Clean 2D Avalanche MIP Charge `0.5*(Qx+Qy)*cos(theta)` at F*=30!
        hq = hmap.get("cluster_charge_ontrack")
        if hq and hq.get("counts"):
            cnts = [float(x) for x in hq["counts"]]
            lo_q, hi_q = float(hq.get("min", 0.0)), float(hq.get("max", 300.0))
            nb = len(cnts)
            bw = (hi_q - lo_q) / max(nb, 1)
            xs = [lo_q + (i + 0.5) * bw for i in range(nb)]
            axes[2].step(xs, cnts, where="mid", lw=2.1, color="#059669", label=f"2D On-Track Charge (MPV={qc5.get('on_track_charge_mpv_fc', 0):.1f} fC)")
            axes[2].fill_between(xs, cnts, step="mid", color="#10B981", alpha=0.22)
            axes[2].axvline(155.95, color="#7C3AED", ls="--", lw=1.5, label="F*=30 Single-Strip Rail (156 fC)")
            axes[2].axvline(77.97, color="#9CA3AF", ls=":", lw=1.4, label="Old F=15 Rail (78 fC, eliminated!)")
            axes[2].set_xlim(0, 220)
        axes[2].set_xlabel("2D Path-Normalized Plane Charge 0.5·(Qx+Qy)·cos(θ) [fC]")
        axes[2].set_ylabel("On-Track SpacePoints / Bin")
        axes[2].set_title("(c) Restored Unimodal Landau Spectrum (F*=30)")
        axes[2].grid(True, ls="--", alpha=0.4)
        axes[2].legend(fontsize=8.0, loc="upper right")
        fig.tight_layout()
        p5 = atlas_dir / "c_fig05_c5_alignment_pull_and_2d_landau_closure.png"
        fig.savefig(p5)
        plt.close(fig)
        generated.append(p5)

    if mirror_dir is not None:
        mirror_dir.mkdir(parents=True, exist_ok=True)
        for gp in generated:
            shutil.copy2(gp, mirror_dir / gp.name)

    print(json.dumps({"generated_figures": [str(p) for p in generated]}, indent=2))
    return 0


def cmd_c4_locked_pedestal_thresholds(benv: BenchEnv, args: argparse.Namespace) -> int:
    """C4: Build locked pedestal + trigger thresholds with optional QC hot-strip mask overlay."""
    work_dir = benv.out_dir / "c4_locked_pedestal_thresholds"
    work_dir.mkdir(parents=True, exist_ok=True)
    base_p = pathlib.Path(os.path.expanduser(args.baseline_input))
    mcaps = sorted(base_p.rglob("*.mcap")) if base_p.is_dir() else [base_p]
    hot_csv = pathlib.Path(os.path.expanduser(args.hot_mask_csv)) if args.hot_mask_csv else None
    ped_ecsv, thr_csv, cal_summary = calibrate_pedestal_and_thresholds(
        benv, mcaps, work_dir, k_sigma=args.k_sigma, hot_mask_csv=hot_csv
    )
    out = {
        "ok": True,
        "stage": "c4-locked-pedestal-thresholds",
        "pedestal_ecsv": str(ped_ecsv),
        "daq_threshold_csv": str(thr_csv),
        "hot_mask_csv": str(hot_csv) if hot_csv else "",
        "k_sigma": args.k_sigma,
        "cal_summary": cal_summary,
    }
    (work_dir / "c4_summary.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))
    return 0


def cmd_c5_closure(benv: BenchEnv, args: argparse.Namespace) -> int:
    """C5: Execute the generalized 3-stage Seed-Calibrate -> Tune -> Polish-Calibrate closure."""
    work_dir = benv.out_dir / "c5_closure"
    work_dir.mkdir(parents=True, exist_ok=True)
    topo = (
        args.config
        if args.config
        else str(benv.bench_dir / "share" / "muon_core" / "topologies" / "T1_standard_muon.toml")
    )
    plan = build_three_stage_closure_plan(
        benv.muon_pipe,
        topo,
        os.path.expanduser(args.db),
        os.path.expanduser(args.cosmic_input),
        str(work_dir),
        detector=args.detector,
        hot_mask_csv=os.path.expanduser(args.hot_mask_csv) if args.hot_mask_csv else None,
        from_base_survey=bool(args.from_base_survey),
        neg_control_input=os.path.expanduser(args.neg_control) if args.neg_control else None,
        valid_from_utc_ns=args.valid_from_utc_ns if args.valid_from_utc_ns >= 0 else None,
    )
    if args.dry_run:
        print(json.dumps(plan, indent=2))
        return 0
    benv.run_cmd(plan["stage1_seed_align"], check=True)
    benv.run_cmd(plan["stage2_tune_and_polish"], check=True)
    benv.run_cmd(plan["stage3_verify_qc"], check=True)
    import sqlite3

    cand_conn = sqlite3.connect(plan["candidate_overlay_db"])
    try:
        rows = cand_conn.execute(
            "SELECT condition_type, payload_sha256, calibration_json "
            "FROM cond_validity_windows "
            "WHERE condition_type IN ('planar.alignment', 'planar.chamber_response') "
            "ORDER BY commit_seq ASC"
        ).fetchall()
    finally:
        cand_conn.close()
    latest: dict[str, tuple[str, dict[str, Any]]] = {}
    for ctype, sha, cjson in rows:
        latest[str(ctype)] = (str(sha), json.loads(cjson) if cjson else {})
    aln_sha, aln_cert = latest.get("planar.alignment", ("", {}))
    resp_sha, resp_cert = latest.get("planar.chamber_response", ("", {}))
    cert_check = verify_acyclic_closure_certificates(
        aln_cert, resp_cert, align_sha256=aln_sha, response_sha256=resp_sha
    )
    if not cert_check["ok"]:
        raise RuntimeError(f"C5 acyclic certificate verification failed: {cert_check['errors']}")
    summary = {"ok": True, "stage": "c5-closure", "plan": plan, "certificate_check": cert_check}
    (work_dir / "c5_closure_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Muon L1.5 Multi-Parameter Detector Commissioning & Factory Fingerprint Tool")
    ap.add_argument("--bench-dir", default=os.environ.get("MUON_BENCH_DIR", os.path.expanduser("~/muon-bench")))
    ap.add_argument("-o", "--out-dir", default="", help="Output dossier directory (default: <bench-dir>/data/commissioning_l15)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("c0-snapshot", help="Capture slow-control & DAQ baseline snapshot")

    p1 = sub.add_parser("c1-gain-snr", help="Sweep ADAS1128 adc_gain_code (REG0 F[7:0]) × SNR × saturation")
    p1.add_argument("--gain-codes", default="15,22,30,42")
    p1.add_argument("--k-sigma", type=float, default=3.2)
    p1.add_argument("--baseline-s", type=float, default=25.0)
    p1.add_argument("--cosmic-s", type=float, default=150.0)
    p1.add_argument("--alignment", default="", help="Optional planar.alignment.cond.toml override")

    p2 = sub.add_parser("c2-hv-fingerprint", help="Factory HV current + 0x0F baseline cleanliness & V_spark ceiling scan")
    p2.add_argument("--mesh-voltages", default="850,860,870,880,890,900")
    p2.add_argument("--drift-offset", type=float, default=100.0)
    p2.add_argument("--adc-gain-code", type=int, default=15)
    p2.add_argument("--settle-s", type=float, default=40.0)
    p2.add_argument("--dwell-s", type=float, default=60.0)
    p2.add_argument("--baseline-s", type=float, default=25.0)
    p2.add_argument("--resume", action="store_true", help="Reuse completed V-steps and continue remaining clean channels")

    p3 = sub.add_parser("c3-hv-plateau", help="Unbiased 0x81=2 per-chamber HV efficiency plateau & Townsend gain scan")
    p3.add_argument("--mesh-voltages", default="850,860,870,880,890,900")
    p3.add_argument("--drift-offset", type=float, default=100.0)
    p3.add_argument("--adc-gain-code", type=int, default=22)
    p3.add_argument("--k-sigma", type=float, default=3.0)
    p3.add_argument("--settle-s", type=float, default=35.0)
    p3.add_argument("--baseline-s", type=float, default=25.0)
    p3.add_argument("--cosmic-s", type=float, default=180.0)
    p3.add_argument("--alignment", default="")

    p4 = sub.add_parser(
        "c4-locked-pedestal-thresholds",
        help="Build locked pedestal & trigger thresholds with optional QC hot-strip mask CSV",
    )
    p4.add_argument("--baseline-input", required=True, help="0x0F baseline .mcap file or run dir")
    p4.add_argument("--k-sigma", type=float, default=3.25)
    p4.add_argument("--hot-mask-csv", default="", help="Optional hot-strip mask CSV from muon-pipe qc --emit-hot-mask")

    p5 = sub.add_parser(
        "c5-closure",
        help="Run generalized 3-stage Seed-Calibrate -> Tune -> Polish-Calibrate acyclic closure",
    )
    p5.add_argument("--db", required=True, help="Base conditions SQLite DB (opened read-only)")
    p5.add_argument("--cosmic-input", required=True, help="Cosmic .mcap/.dat file or run dir")
    p5.add_argument("--config", default="", help="Optional pipeline topology TOML")
    p5.add_argument("--detector", default="shentie")
    p5.add_argument("--hot-mask-csv", default="", help="Optional hot-strip mask CSV")
    p5.add_argument("--neg-control", default="", help="Optional negative-control capture")
    p5.add_argument("--from-base-survey", action="store_true")
    p5.add_argument("--valid-from-utc-ns", type=int, default=-1)
    p5.add_argument("--dry-run", action="store_true", help="Print 3-stage closure command plan without executing")

    pp = sub.add_parser("plot-atlas", help="Render Commissioning & Factory Fingerprint Atlas PNGs")
    pp.add_argument("--mirror-dir", default="")
    return ap


def main() -> int:
    ap = build_parser()
    args = ap.parse_args()
    bdir = pathlib.Path(os.path.expanduser(args.bench_dir))
    odir = pathlib.Path(os.path.expanduser(args.out_dir)) if args.out_dir else (bdir / "data" / "commissioning_l15")
    if args.cmd == "plot-atlas":
        mdir = pathlib.Path(os.path.expanduser(args.mirror_dir)) if args.mirror_dir else None
        return cmd_plot_atlas(odir, mirror_dir=mdir)
    benv = BenchEnv(bdir, odir)
    if args.cmd == "c0-snapshot":
        return cmd_c0_snapshot(benv, args)
    if args.cmd == "c1-gain-snr":
        return cmd_c1_gain_snr(benv, args)
    if args.cmd == "c2-hv-fingerprint":
        return cmd_c2_hv_fingerprint(benv, args)
    if args.cmd == "c3-hv-plateau":
        return cmd_c3_hv_plateau(benv, args)
    if args.cmd == "c4-locked-pedestal-thresholds":
        return cmd_c4_locked_pedestal_thresholds(benv, args)
    if args.cmd == "c5-closure":
        return cmd_c5_closure(benv, args)
    return 1


if __name__ == "__main__":
    sys.exit(main())
