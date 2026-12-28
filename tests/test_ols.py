"""OLS fit known answers + analyze_ladder_records() on synthetic records
with exact ground truth, plus the two reconstructed historical fixtures."""
import tap_thermal_ladder as lad
from stubs import run_report

def test_ols_perfect_line():
    slope, intercept, r2, resid = lad._ols_fit([0.0, 50.0, 100.0, 150.0],
                                               [0.0, 15.0, 30.0, 45.0])
    assert abs(slope - 0.3) < 1e-12 and abs(intercept) < 1e-12
    assert r2 == 1.0 and all(abs(r) < 1e-9 for r in resid)

def test_ols_degenerate_constant_x():
    slope, intercept, r2, resid = lad._ols_fit([150.0, 150.0], [1.0, 3.0])
    assert slope == 0.0 and intercept == 2.0 and r2 == 0.0

def _recs(temps, medians, times_min, trng=0.0025):
    return [{'temp': t, 'time_s': tm * 60.0, 'median': m, 'mean': m,
             'sd': 0.003, 'range': 0.0075, 'trimmed_range': trng,
             'samples': []} for t, m, tm in zip(temps, medians, times_min)]

def test_analyze_recovers_known_slope_and_drift():
    # ground truth: slope 0.30 um/C, drift +12 um linear over 14 min
    temps = [150, 200, 250, 300, 150]
    times = [0, 3.5, 7.0, 10.5, 14.0]
    medians = [(0.30 * (t - 150) + 12.0 * (tm / 14.0)) / 1000.0
               for t, tm in zip(temps, times)]
    res = lad.analyze_ladder_records(_recs(temps, medians, times))
    assert abs(res['slope_um_c'] - 0.30) < 1e-9
    assert abs(res['drift_um'] - 12.0) < 1e-9
    assert res['r2'] > 0.999999
    assert all(abs(c) < 1e-6 for c in
               [s['corr_um'] for s in res['steps'][:4]]) is False  # corr holds the ramp
    assert abs(res['steps'][1]['corr_um'] - 15.0) < 1e-6

def test_manual_ladder_25dec_reconstructed():
    # Paper Table 4 (25 Dec manual ladder, the source of the shipped
    # 0.000279). Step times are not recorded; uniform spacing over the
    # known 14 min / +5.0 um drift is assumed, so the module's fit is
    # asserted within a reconstruction band, not exactly.
    res, lines, accepted = run_report(
        _recs([150, 200, 250, 300, 150],
              [0.0360, 0.0510, 0.0660, 0.0810, 0.0410],
              [0, 3.5, 7.0, 10.5, 14.0]))
    assert accepted
    assert abs(res['coeff_mm_c'] - 0.000279) < 6e-6
    assert abs(res['drift_um'] - 5.0) < 1e-9

def test_testd_soaked_26dec_reconstructed():
    # Test D heat-soaked ACCEPT (26 Dec): medians and 14.3 min duration
    # from the run writeup; uniform step times assumed (band assert).
    res, lines, accepted = run_report(
        _recs([150, 200, 250, 300, 150],
              [0.0050, 0.0225, 0.0350, 0.0375, -0.0025],
              [0, 3.575, 7.15, 10.725, 14.3]))
    assert accepted
    assert abs(res['coeff_mm_c'] - 0.000253) < 8e-6
    assert abs(res['drift_um'] - (-7.5)) < 1e-9
