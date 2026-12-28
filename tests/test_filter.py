"""_zero_phase_lowpass: the paper S2.3 response numbers, structural
properties, and exact recomputation of all 66 Test C dump traces."""
import glob, math, os, re
import vtap_auto_z as vt

FS = 3200.0

def _amp_ratio(freq, fs=FS, cutoff=50.0):
    n = int(2.0 * fs)
    x = [math.sin(2.0 * math.pi * freq * i / fs) for i in range(n)]
    y = vt._zero_phase_lowpass(x, fs, cutoff_hz=cutoff, passes=2)
    mid = slice(n // 4, 3 * n // 4)
    rms = lambda v: math.sqrt(sum(t * t for t in v) / len(v))
    return rms(y[mid]) / rms(x[mid])

def test_response_at_50hz_matches_paper():
    db = 20.0 * math.log10(_amp_ratio(50.0))
    assert abs(db - (-12.87)) < 0.25, db

def test_response_at_100hz_matches_paper():
    db = 20.0 * math.log10(_amp_ratio(100.0))
    assert abs(db - (-29.23)) < 0.25, db

def test_minus_3db_corner():
    db = 20.0 * math.log10(_amp_ratio(20.76))
    assert abs(db - (-3.0)) < 0.3, db

def test_dc_unchanged_and_short_input_passthrough():
    assert vt._zero_phase_lowpass([7.5] * 500, FS) == [7.5] * 500
    assert vt._zero_phase_lowpass([1.0, 2.0, 3.0], FS) == [1.0, 2.0, 3.0]

def test_zero_phase_symmetry():
    x = [0.0] * 200 + [100.0] + [0.0] * 200
    y = vt._zero_phase_lowpass(x, FS)
    assert abs(y[200] - max(y)) < 1e-9            # peak stays centred
    for k in range(1, 60):                        # symmetric skirts
        assert abs(y[200 - k] - y[200 + k]) < 1e-6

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

def test_filter_reproduces_all_testc_dumps():
    paths = sorted(glob.glob(os.path.join(
        os.path.dirname(__file__), 'fixtures', 'testc',
        'tap_test_c', '*', '*.csv')))
    assert len(paths) == 66
    for p in paths:
        meta, rows = _load_dump(p)
        seg_in = [raw * float(meta['gravity_sign']) - float(meta['base_mean_mm_s2'])
                  for _, raw, _ in rows]
        lp = vt._zero_phase_lowpass(seg_in, float(meta['fs_hz']),
                                    cutoff_hz=float(meta['cutoff_hz_param']),
                                    passes=2)
        worst = max(abs(a - b) for a, b in zip(lp, [r[2] for r in rows]))
        # CSV stores az to 0.001 mm/s^2; observed worst 0.0056
        assert worst < 0.01, (p, worst)
