"""Unit tests for `platform/tools/qual/commission_detector.py` physics, safety & selection models."""

import importlib.util
import pathlib


def _load_commission_module():
    mod_path = pathlib.Path(__file__).resolve().parents[2] / "qual" / "commission_detector.py"
    spec = importlib.util.spec_from_file_location("commission_detector", mod_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_breakdown_watchdog_distinguishes_transient_spike_from_sustained_breakdown():
    mod = _load_commission_module()
    # Isolated 1s 120 nA micro-discharge spike that immediately recovers to 2 nA -> NO emergency shutoff!
    clean_spike = mod.evaluate_hv_breakdown_hazard(
        {"mesh_top": [1.8, 2.0, 120.0, 2.1, 1.9], "mesh_mid": [1.5, 1.6, 1.5, 1.6, 1.5]},
        {"mesh_top": False, "mesh_mid": False},
    )
    assert clean_spike["emergency_shutoff"] is False

    # Sustained rising breakdown current ("持续变大，不是立即下降": 85 -> 110 -> 145 nA) -> IMMEDIATE shutoff!
    breakdown = mod.evaluate_hv_breakdown_hazard(
        {"mesh_top": [2.0, 85.0, 110.0, 145.0], "mesh_mid": [1.5, 1.5, 1.5, 1.5]},
        {"mesh_top": False, "mesh_mid": False},
    )
    assert breakdown["emergency_shutoff"] is True
    assert breakdown["channel"] == "mesh_top"
    assert "sustained/rising breakdown" in breakdown["reason"]


def test_non_destructive_sparking_ceiling_extrapolation_and_clean_lower_bound():
    mod = _load_commission_module()
    # Case A: Pre-breakdown exponential growth in >5sigma dirty baseline & P99 current excess over 850..900 V
    # without actually reaching breakdown (`S < 10`), extrapolating `V_spark` around ~915-925 V.
    vs = [850.0, 860.0, 870.0, 880.0, 890.0, 900.0]
    dirty = [1.0e-6, 1.2e-6, 2.5e-6, 1.8e-5, 6.5e-5, 2.2e-4]
    ip99_ex = [0.6, 0.7, 1.0, 3.5, 9.0, 22.0]
    sp50 = [0.0, 0.0, 0.0, 0.0, 0.0, 0.2]
    res_exp = mod.infer_non_destructive_sparking_ceiling(vs, dirty, ip99_ex, sp50)
    assert res_exp["regime"] == "precursor_extrapolated"
    assert 905.0 <= res_exp["v_spark_est_v"] <= 935.0
    assert res_exp["v_work_max_safe_v"] <= res_exp["v_spark_est_v"] - 15.0 + 0.2

    # Case B: Rock-solid 0-spike clean chamber up to 900 V -> certified lower bound `V_spark >= 920 V`
    res_clean = mod.infer_non_destructive_sparking_ceiling(
        vs,
        [1.0e-6] * 6,
        [0.5, 0.6, 0.5, 0.6, 0.6, 0.7],
        [0.0] * 6,
    )
    assert res_clean["regime"] == "certified_clean_lower_bound"
    assert res_clean["is_lower_bound"] is True
    assert res_clean["v_spark_est_v"] == 920.0
    assert res_clean["v_work_max_safe_v"] == 900.0


def test_adas1128_gain_snr_multi_objective_selector():
    mod = _load_commission_module()
    cands = [
        {"adc_gain_code": 15, "enc_fc": 2.90, "snr_mip": 16.5, "sat_frac_ontrack": 0.186, "multistrip_frac": 0.36, "residual_rms_mm": 0.33},
        {"adc_gain_code": 22, "enc_fc": 3.05, "snr_mip": 15.7, "sat_frac_ontrack": 0.065, "multistrip_frac": 0.42, "residual_rms_mm": 0.31},
        {"adc_gain_code": 30, "enc_fc": 3.25, "snr_mip": 14.8, "sat_frac_ontrack": 0.018, "multistrip_frac": 0.45, "residual_rms_mm": 0.30},
        {"adc_gain_code": 42, "enc_fc": 4.30, "snr_mip": 11.1, "sat_frac_ontrack": 0.004, "multistrip_frac": 0.38, "residual_rms_mm": 0.34},
    ]
    sel = mod.select_optimal_adas1128_gain_code(cands)
    # F=30 cuts saturation to 1.8% (<=3%) while retaining ~89.7% of F=15 SNR (whereas F=42 drops SNR to 67%)!
    assert sel["recommended_adc_gain_code"] == 30


def test_td_qual_27_acyclic_closure_certificate_verification():
    mod = _load_commission_module()
    geom_sha = "1" * 64
    aln_sha = "a" * 64
    resp_sha = "b" * 64
    resp1_sha = "c" * 64

    valid_aln = {"inputs": {"upstream_conditions": {"planar.geometry": geom_sha, "planar.chamber_response": resp1_sha}}}
    valid_resp = {"inputs": {"upstream_conditions": {"planar.geometry": geom_sha, "planar.alignment": aln_sha}}}
    res_ok = mod.verify_acyclic_closure_certificates(
        valid_aln, valid_resp, align_sha256=aln_sha, response_sha256=resp_sha, geometry_sha256=geom_sha
    )
    assert res_ok["ok"] is True
    assert res_ok["errors"] == []

    # Cyclic provenance (Align references final Response SHA) must fail.
    cyclic_aln = {"inputs": {"upstream_conditions": {"planar.geometry": geom_sha, "planar.chamber_response": resp_sha}}}
    res_cyc = mod.verify_acyclic_closure_certificates(
        cyclic_aln, valid_resp, align_sha256=aln_sha, response_sha256=resp_sha, geometry_sha256=geom_sha
    )
    assert res_cyc["ok"] is False
    assert any("cyclic provenance" in e for e in res_cyc["errors"])

    # Mismatched Response -> Align upstream SHA must fail.
    stale_resp = {"inputs": {"upstream_conditions": {"planar.geometry": geom_sha, "planar.alignment": "d" * 64}}}
    res_stale = mod.verify_acyclic_closure_certificates(
        valid_aln, stale_resp, align_sha256=aln_sha, response_sha256=resp_sha, geometry_sha256=geom_sha
    )
    assert res_stale["ok"] is False
    assert any("planar.alignment" in e for e in res_stale["errors"])


def test_td_qual_27_three_stage_closure_plan_and_cli_parser():
    mod = _load_commission_module()
    plan = mod.build_three_stage_closure_plan(
        "/opt/bin/muon-pipe",
        "/opt/share/T1.toml",
        "/data/conditions.db",
        "/data/cosmic",
        "/tmp/work",
        detector="shentie",
        hot_mask_csv="/tmp/hot.csv",
        from_base_survey=True,
        neg_control_input="/data/neg.mcap",
        valid_from_utc_ns=1798527169310807750,
    )
    assert "--from-base-survey" in plan["stage1_seed_align"]
    assert "--hot-mask" in plan["stage1_seed_align"]
    assert "--out-alignment" in plan["stage2_tune_and_polish"]
    assert "--negative-control-input" in plan["stage2_tune_and_polish"]
    assert "--emit-hot-mask" in plan["stage3_verify_qc"]

    ap = mod.build_parser()
    a4 = ap.parse_args(
        ["c4-locked-pedestal-thresholds", "--baseline-input", "/tmp/base.mcap", "--hot-mask-csv", "/tmp/hot.csv"]
    )
    assert a4.cmd == "c4-locked-pedestal-thresholds"
    assert a4.hot_mask_csv == "/tmp/hot.csv"

    a5 = ap.parse_args(
        ["c5-closure", "--db", "/tmp/cond.db", "--cosmic-input", "/tmp/cos.mcap", "--from-base-survey", "--dry-run"]
    )
    assert a5.cmd == "c5-closure"
    assert a5.from_base_survey is True
    assert a5.dry_run is True
