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
