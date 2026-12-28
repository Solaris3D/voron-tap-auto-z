"""Verdict replay: every gated ladder run in the December console logs
(7 runs, 28-29 Dec 2026) must reproduce its printed fit, gates and
verdict through the current module.

Tolerances exist because the printed report rounds step times to
0.1 min and medians to 1e-6 mm; the drift figure depends only on the
two anchor medians and reproduces exactly. Observed worst diffs when
the fixtures were built (28 Dec code): slope 0.0024 um/C, R^2 0.0027,
intercept 0.10 um, max_resid 0.22 um, coeff 2.4e-6 -- tolerances are
set at roughly 2-4x those values.
"""
import re
from conftest import records_from_run
from stubs import run_report

TOL = {'slope': 0.005, 'intercept': 0.25, 'r2': 0.006,
       'max_resid': 0.5, 'drift_um': 0.6, 'coeff': 5e-6}
GATE_LINE = re.compile(r'(Slope|R\^2|Drift|Monotonicity|Step spread|Fit sanity) check: (PASS|FAIL|SKIPPED)')

def test_all_runs_replay(log_fixtures):
    n = 0
    for fname, data in log_fixtures.items():
        for j, run in enumerate(data['runs']):
            records = records_from_run(run, data['summaries'][j * 5:(j + 1) * 5])
            res, lines, accepted = run_report(records)
            tag = f"{fname} run{j + 1}"
            assert ('ACCEPT' if accepted else 'DO NOT USE') == run['verdict'], tag
            assert abs(res['slope_um_c'] - run['ols']['slope']) <= TOL['slope'], tag
            assert abs(res['intercept_um'] - run['ols']['intercept']) <= TOL['intercept'], tag
            assert abs(res['r2'] - run['ols']['r2']) <= TOL['r2'], tag
            assert abs(max(abs(r) for r in res['residuals_um']) - run['ols']['max_resid']) <= TOL['max_resid'], tag
            assert abs(res['drift_um'] - run['drift']['drift_um']) <= TOL['drift_um'], tag
            assert abs(res['coeff_mm_c'] - run['coeff']) <= TOL['coeff'], tag
            mine = {m.group(1): m.group(2) for l in lines if (m := GATE_LINE.search(l))}
            assert mine == run['gates'], (tag, mine, run['gates'])
            n += 1
    assert n == 7
