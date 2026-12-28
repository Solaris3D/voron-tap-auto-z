"""Pure statistics helpers + recomputation of every printed per-step
statistic from the raw probe samples in the December ladder logs."""
import math
import tap_thermal_ladder as lad

def test_mean_std_median_known_answers():
    assert lad._mean([1.0, 2.0, 3.0]) == 2.0
    assert lad._median([3.0, 1.0, 2.0]) == 2.0
    assert lad._median([4.0, 1.0, 3.0, 2.0]) == 2.5
    assert lad._std([5.0]) == 0.0                      # n < 2
    assert abs(lad._std([1.0, 2.0, 3.0]) - 1.0) < 1e-12  # sample sd (n-1)

def test_trimmed_range_rules():
    # fewer than 5 samples: raw range, nothing trimmed
    assert lad._trimmed_range([0.0, 5.0, 1.0]) == 5.0
    assert lad._trimmed_range([0.0, 5.0, 1.0, 2.0]) == 5.0
    # 5+ samples: single lowest and highest dropped
    assert lad._trimmed_range([0.0, 1.0, 2.0, 3.0, 100.0]) == 2.0
    assert lad._trimmed_range([-50.0, 1.0, 2.0, 3.0, 4.0]) == 2.0

def test_extract_bed_z_forms():
    assert lad._extract_bed_z([0.0, 0.0, 1.5], 0.25) == 1.25
    class R: bed_z = -0.1025
    assert lad._extract_bed_z(R(), 0.0) == -0.1025

def test_summary_stats_recomputed_from_raw_samples(log_fixtures):
    n = 0
    for fname, data in log_fixtures.items():
        for s in data['summaries']:
            samples = s['samples']
            assert len(samples) == 5, (fname, s)
            assert abs(lad._median(samples) - s['median']) < 5.1e-7, (fname, s)
            assert abs(lad._mean(samples) - s['mean']) < 5.1e-7, (fname, s)
            assert abs(lad._std(samples) - s['sd']) < 5.1e-7, (fname, s)
            assert abs((max(samples) - min(samples)) - s['range']) < 5.1e-7, (fname, s)
            assert abs(lad._trimmed_range(samples) - s['trimmed_range']) < 5.1e-7, (fname, s)
            n += 1
    assert n == 35  # 7 runs x 5 steps
