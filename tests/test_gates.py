"""Each acceptance gate tripped in isolation (where the code's gate
coupling allows), plus the coupled negative-slope case, the disabled
spread gate, and a clean baseline ACCEPT."""
from stubs import run_report

TEMPS = [150, 200, 250, 300, 150]
TIMES = [0, 3.5, 7.0, 10.5, 14.0]

def _recs(medians, trng=0.0025, temps=TEMPS):
    return [{'temp': t, 'time_s': tm * 60.0, 'median': m, 'mean': m,
             'sd': 0.003, 'range': 0.0075, 'trimmed_range': trng,
             'samples': [m] * 5} for t, m, tm in zip(temps, medians, TIMES)]

def _gates(lines):
    out = {}
    for l in lines:
        if ' check: ' in l:
            name = l.split(' check:')[0]
            out[name] = 'PASS' if 'PASS' in l else ('SKIPPED' if 'SKIPPED' in l else 'FAIL')
    return out

def test_baseline_accept():
    res, lines, accepted = run_report(_recs([0.0, 0.015, 0.030, 0.045, 0.0]))
    assert accepted and all(v == 'PASS' for v in _gates(lines).values())
    assert abs(res['coeff_mm_c'] - 0.0003) < 1e-9

def test_r2_gate_alone():
    # +-8 um scatter around the ramp, kept monotonic within tolerance
    res, lines, accepted = run_report(_recs([0.0, 0.023, 0.022, 0.045, 0.0]))
    g = _gates(lines)
    assert not accepted and g['R^2'] == 'FAIL'
    assert all(v == 'PASS' for k, v in g.items() if k != 'R^2')

def test_monotonicity_gate():
    # -6 um dip on the last forward step. A consecutive-step dip is also
    # a deviation from the fitted line, so R^2 fails with it -- the two
    # gates are geometrically coupled on a 4-point ladder and cannot be
    # tripped independently; this test pins the monotonicity outcome.
    res, lines, accepted = run_report(_recs([0.0, 0.030, 0.060, 0.054, 0.0]))
    g = _gates(lines)
    assert not accepted and g['Monotonicity'] == 'FAIL'

def test_drift_gate_alone():
    # perfect 0.30 um/C ramp + 24 um linear drift (53% of fitted lift)
    res, lines, accepted = run_report(
        _recs([0.0, 0.021, 0.042, 0.063, 0.024]))
    g = _gates(lines)
    assert not accepted and g['Drift'] == 'FAIL'
    assert all(v == 'PASS' for k, v in g.items() if k != 'Drift')

def test_spread_gate_alone():
    res, lines, accepted = run_report(
        _recs([0.0, 0.015, 0.030, 0.045, 0.0], trng=0.030))
    g = _gates(lines)
    assert not accepted and g['Step spread'] == 'FAIL'
    assert all(v == 'PASS' for k, v in g.items() if k != 'Step spread')

def test_fit_sanity_slope_too_steep_alone():
    res, lines, accepted = run_report(
        _recs([0.0, 0.0667, 0.1333, 0.2000, 0.0]))
    g = _gates(lines)
    assert not accepted and g['Fit sanity'] == 'FAIL'
    assert all(v == 'PASS' for k, v in g.items() if k != 'Fit sanity')

def test_fit_sanity_too_few_distinct_temps_alone():
    res, lines, accepted = run_report(
        _recs([0.0, 0.015, 0.015, 0.015, 0.0], temps=[150, 200, 200, 200, 150]))
    g = _gates(lines)
    assert not accepted and g['Fit sanity'] == 'FAIL'
    assert all(v == 'PASS' for k, v in g.items() if k != 'Fit sanity')

def test_negative_slope_trips_coupled_gates():
    # a descending ramp necessarily fails slope, drift (lift <= 0),
    # monotonicity and fit sanity together -- documented coupling
    res, lines, accepted = run_report(_recs([0.0, -0.015, -0.030, -0.045, 0.0]))
    g = _gates(lines)
    assert not accepted
    assert g['Slope'] == 'FAIL' and g['Fit sanity'] == 'FAIL'
    assert g['Drift'] == 'FAIL' and g['Monotonicity'] == 'FAIL'
    assert g['R^2'] == 'PASS' and g['Step spread'] == 'PASS'

def test_spread_gate_disabled():
    res, lines, accepted = run_report(
        _recs([0.0, 0.015, 0.030, 0.045, 0.0], trng=0.030),
        max_step_spread=0.0)
    g = _gates(lines)
    assert accepted and g['Step spread'] == 'SKIPPED'
    assert any('spread gate disabled' in l for l in lines)
