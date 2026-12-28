"""Parse Mav's exported ladder console logs into replay fixtures.

The exports run newest-first (WhatsApp-style, timestamp line after each
message). All extraction is regex-based and order-tolerant: report step
lines are sorted by their printed t= value; runs are clustered by line
proximity and must be complete (5 steps, OLS, drift, 6 gates, verdict).
"""
import json, os, re, sys

TS = re.compile(r'^\d{1,2}:\d{2}\s*[AP]M$')
STEP = re.compile(r'(\d+)\s*C\s*(\(return\))?\s*\|\s*t=\s*([\d.]+)\s*min\s*\|\s*med=([+-]?[\d.]+)\s*mm\s*\(sd=([\d.]+),\s*rng=([\d.]+),\s*trng=([\d.]+)\)')
SUMMARY = re.compile(r'\[(\d)/5\]\s*(\d+)\s*C:\s*median=([+-]?[\d.]+)\s*mm\s*\|\s*mean=([+-]?[\d.]+)\s*\|\s*sd=([\d.]+)\s*\|\s*range=([\d.]+)\s*\|\s*trng=([\d.]+)')
PROBE = re.compile(r'probe: at [\d.]+,[\d.]+ bed will contact at z=([+-]?[\d.]+)')
OLS = re.compile(r'OLS linear fit: slope=([+-]?[\d.]+) um/C \| intercept=([+-]?[\d.]+) um \| R\^2=([\d.]+) \| max_resid=([\d.]+) um')
DRIFT = re.compile(r'Baseline drift \(\d+ C open -> close\): ([+-]?[\d.]+) mm \(([+-]?[\d.]+) um\) over ([\d.]+) min')
GATE = re.compile(r'(Slope|R\^2|Drift|Monotonicity|Step spread|Fit sanity) check: (PASS|FAIL|SKIPPED)')
COEFF = re.compile(r'thermal_expansion_coeff: ([\d.]+)')
FITDIAG = re.compile(r'Fitted coefficient: ([+-]?[\d.]+) mm/C')

def parse_file(path):
    raw = [l.rstrip('\n') for l in open(path)]
    lines = [l for l in raw if not TS.match(l.strip())]
    events = []  # (line_idx, kind, data)
    for i, l in enumerate(lines):
        m = STEP.search(l)
        if m:
            events.append((i, 'step', {'temp': float(m.group(1)), 'is_return': bool(m.group(2)),
                                        't_min': float(m.group(3)), 'median': float(m.group(4)),
                                        'sd': float(m.group(5)), 'range': float(m.group(6)),
                                        'trimmed_range': float(m.group(7))}))
            continue
        m = OLS.search(l)
        if m:
            events.append((i, 'ols', {'slope': float(m.group(1)), 'intercept': float(m.group(2)),
                                      'r2': float(m.group(3)), 'max_resid': float(m.group(4))}))
            continue
        m = DRIFT.search(l)
        if m:
            events.append((i, 'drift', {'drift_mm': float(m.group(1)), 'drift_um': float(m.group(2)),
                                        'duration_min': float(m.group(3))}))
            continue
        m = GATE.search(l)
        if m:
            events.append((i, 'gate', {'gate': m.group(1), 'result': m.group(2)}))
            continue
        if 'RESULT: ACCEPT' in l:
            events.append((i, 'verdict', {'verdict': 'ACCEPT'})); continue
        if 'RESULT: DO NOT USE' in l:
            events.append((i, 'verdict', {'verdict': 'DO NOT USE'})); continue
        m = COEFF.search(l)
        if m:
            events.append((i, 'coeff', {'coeff': float(m.group(1))})); continue
        m = FITDIAG.search(l)
        if m:
            events.append((i, 'coeff', {'coeff': float(m.group(1))})); continue
    # cluster: step lines come in consecutive runs of 5 (one per report
    # block); assign every other event to the nearest step-chunk by line
    # distance (console chatter may interleave in the export).
    events.sort(key=lambda e: e[0])
    step_events = [e for e in events if e[1] == 'step']
    assert len(step_events) % 5 == 0, f"step lines not a multiple of 5: {len(step_events)}"
    chunks = [step_events[i:i + 5] for i in range(0, len(step_events), 5)]
    runs = []
    for ch in chunks:
        lo, hi = ch[0][0], ch[-1][0]
        runs.append({'lo': lo, 'hi': hi, 'steps': sorted([d for _, _, d in ch], key=lambda s: s['t_min']),
                     'ols': [], 'drift': [], 'gates': {}, 'verdict': [], 'coeff': []})
    for idx, kind, d in events:
        if kind == 'step':
            continue
        best = min(runs, key=lambda r: 0 if r['lo'] <= idx <= r['hi'] else min(abs(idx - r['lo']), abs(idx - r['hi'])))
        if kind == 'gate':
            best['gates'][d['gate']] = d['result']
        else:
            best[kind].append(d)
    out = []
    for r in runs:
        assert len(r['ols']) == 1 and len(r['drift']) == 1 and len(r['verdict']) == 1 and len(r['coeff']) == 1, \
            f"incomplete run: ols={len(r['ols'])} drift={len(r['drift'])} verdict={len(r['verdict'])} coeff={len(r['coeff'])} gates={r['gates']}"
        out.append({'steps': r['steps'], 'ols': r['ols'][0], 'drift': r['drift'][0], 'gates': r['gates'],
                    'verdict': r['verdict'][0]['verdict'], 'coeff': r['coeff'][0]['coeff']})
    # step summaries + raw samples (independent of report blocks)
    summaries = []
    cur = None
    for l in lines:
        m = SUMMARY.search(l)
        if m:
            cur = {'step': int(m.group(1)), 'temp': float(m.group(2)), 'median': float(m.group(3)),
                   'mean': float(m.group(4)), 'sd': float(m.group(5)), 'range': float(m.group(6)),
                   'trimmed_range': float(m.group(7)), 'samples': []}
            summaries.append(cur); continue
        m = PROBE.search(l)
        if m and cur is not None and len(cur['samples']) < 5:
            cur['samples'].append(float(m.group(1)))
    return out, summaries

if __name__ == '__main__':
    fixtures = {}
    for name in sys.argv[1:]:
        runs, summaries = parse_file(name)
        fixtures[name.split('/')[-1]] = {'runs': runs, 'summaries': summaries}
        print(f"{name}: {len(runs)} run(s), {len(summaries)} step summaries")
        for r in runs:
            print(f"   {r['verdict']}  coeff={r['coeff']:.6f}  slope={r['ols']['slope']:.4f}  R2={r['ols']['r2']:.4f}  drift={r['drift']['drift_um']:+.1f} um  gates={r['gates']}")
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures', 'log_fixtures.json')
    json.dump(fixtures, open(out, 'w'), indent=1)
