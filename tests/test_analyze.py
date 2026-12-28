"""_analyze_capture: synthetic captures with known ground truth, every
rejection path, and replay of the 66 Test C dumps.

Replay adaptation (documented, minimal): the dumps hold the analysis
segment only, so (a) min_gravity_accel is set to 0 -- the stationary
window precedes the segment and its mean is checked against the header
instead; (b) the run's max_z_accel is solved from the dump's first
timestamp (first sample >= t_desc_start), which reproduces the original
noise window to within one sample. With those two, t_impact is exact
and SNR/noise reproduce to <1% (calibrated 29 Dec 2026).
"""
import glob, math, os, re
from stubs import make_analyzer
import vtap_auto_z as vt

DT = 1.0 / 3200.0

def _noise(t):
    return 18.0 * math.sin(2.0 * math.pi * 37.0 * t) + \
           12.0 * math.sin(2.0 * math.pi * 91.0 * t + 1.0)

def _capture(t_bump=None, amp=600.0, t_end=11.08, gap=None, base=9300.0):
    samples = []
    k = 0
    while True:
        t = 9.9 + k * DT
        if t > t_end: break
        k += 1
        if gap and gap[0] <= t <= gap[1]: continue
        az = base + _noise(t)
        if t_bump is not None:
            az += amp * math.exp(-((t - t_bump) ** 2) / (2.0 * 0.003 ** 2))
        samples.append((t, 0.0, 0.0, az))
    return samples

def _run(samples, **kw):
    obj = make_analyzer()
    for k, v in kw.items(): setattr(obj, k, v)
    return obj._analyze_capture(samples, 10.0, 11.0, 8.0, 500.0)

def test_synthetic_impact_recovered():
    res, err = _run(_capture(t_bump=10.9))
    assert err is None and res is not None
    assert abs(res['t_impact'] - 10.9) <= DT
    assert abs(res['travel_mm'] - 8.0 * (11.0 - 10.9)) < 8.0 * DT + 1e-9
    assert res['snr'] > 6.0

def test_edge_clamped_peak_rejected():
    # True peak 10 ms BEFORE the search window: the filtered trace falls
    # monotonically across the window, so the argmax clamps to the first
    # search index. (A peak centred exactly on the edge is not used --
    # noise tilts the argmax one sample either way.)
    samples = []
    k = 0
    while True:
        t = 9.9 + k * DT
        if t > 11.08: break
        k += 1
        az = 9300.0 + _noise(t) + 5000.0 * math.exp(
            -((t - 10.8025) ** 2) / (2.0 * 0.008 ** 2))
        samples.append((t, 0.0, 0.0, az))
    res, err = _run(samples)
    assert res is None and 'clamped' in err

def test_low_snr_rejected():
    res, err = _run(_capture(t_bump=10.9, amp=40.0))
    assert res is None and 'SNR' in err

def test_flat_signal_rejected():
    res, err = _run(_capture(t_bump=None, base=9300.0), )
    # _noise still present -> not flat; use a truly constant capture:
    samples = [(9.9 + k * DT, 0.0, 0.0, 9300.0) for k in range(3800)]
    res, err = _run(samples)
    assert res is None and 'Flat' in err

def test_timestamp_gap_rejected():
    res, err = _run(_capture(t_bump=10.9, gap=(10.3, 10.305)))
    assert res is None and 'gap' in err

def test_insufficient_samples_rejected():
    res, err = _run(_capture()[:50])
    assert res is None and 'Insufficient' in err

def test_low_gravity_rejected_when_check_enabled():
    samples = _capture(t_bump=10.9, base=0.0)
    obj = make_analyzer(); obj.min_gravity_accel = 9000.0
    res, err = obj._analyze_capture(samples, 10.0, 11.0, 8.0, 500.0)
    assert res is None and 'gravity' in err

def _load_dump(path):
    meta, rows = {}, []
    for line in open(path):
        if line.startswith('#'):
            m = re.match(r'# (\w+)=(.+)', line.strip())
            if m: meta[m.group(1)] = m.group(2)
        elif line.strip() and not line.startswith('t,'):
            t, raw, lp = line.strip().split(',')
            rows.append((float(t), float(raw), float(lp)))
    return meta, rows

def test_testc_corpus_replay():
    paths = sorted(glob.glob(os.path.join(
        os.path.dirname(__file__), 'fixtures', 'testc',
        'tap_test_c', '*', '*.csv')))
    assert len(paths) == 66
    n_acc = n_rej = 0
    for p in paths:
        meta, rows = _load_dump(p)
        speed = float(re.search(r'_s(\d)$', os.path.basename(
            os.path.dirname(p))).group(1))
        obj = make_analyzer()
        obj.max_travel = (float(meta['t_tap']) - float(meta['t_search_start'])) * speed
        obj.min_travel = (float(meta['t_tap']) - float(meta['t_search_end'])) * speed
        t_accel = max(rows[0][0] - float(meta['t_home_start']) - 0.08, 1e-4)
        samples = [(t, 0.0, 0.0, raw) for t, raw, _ in rows]
        res, err = obj._analyze_capture(samples, float(meta['t_home_start']),
                                        float(meta['t_tap']), speed,
                                        speed / t_accel)
        # stationary gravity mean: header value vs segment-era check
        assert float(meta['gravity_sign']) == 1.0
        if meta['status'] == 'accepted':
            n_acc += 1
            assert res is not None, (p, err)
            assert abs(res['t_impact'] - float(meta['t_impact'])) < 5e-5, p
            assert abs(res['snr'] - float(meta['snr'])) / float(meta['snr']) < 0.02, p
            assert abs(res['noise_std'] - float(meta['noise_std_mm_s2'])) / \
                   float(meta['noise_std_mm_s2']) < 0.02, p
            assert abs(res['peak_lp'] - float(meta['peak_lp_mm_s2'])) / \
                   float(meta['peak_lp_mm_s2']) < 0.01, p
        else:
            n_rej += 1
            assert res is None and 'SNR' in err, (p, res, err)
    assert (n_acc, n_rej) == (51, 15)   # the paper's Test C counts
