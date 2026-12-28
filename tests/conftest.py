import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)                                # stubs.py
sys.path.insert(0, os.path.join(REPO, 'klippy', 'extras'))
import pytest

@pytest.fixture(scope='session')
def log_fixtures():
    with open(os.path.join(HERE, 'fixtures', 'log_fixtures.json')) as f:
        return json.load(f)

def records_from_run(run, summaries_group):
    """Build analyze_ladder_records() records from a parsed report block,
    with per-step samples/means from the matching [k/5] summary lines."""
    by_step = {s['step']: s for s in summaries_group}
    records = []
    for k, st in enumerate(run['steps'], start=1):
        summ = by_step[k]
        assert abs(summ['median'] - st['median']) < 1e-9
        records.append({'temp': st['temp'], 'time_s': st['t_min'] * 60.0,
                        'median': st['median'], 'mean': summ['mean'],
                        'sd': st['sd'], 'range': st['range'],
                        'trimmed_range': st['trimmed_range'],
                        'samples': summ['samples']})
    return records
