"""Phase 4 -- the calibration command's multi-pass aggregation, driven
end-to-end through cmd_TAP_AUTO_Z_CALIBRATE with the capture analysis
scripted. Covers the quorum rule, the spread gate (incl. the >=5-pass
trim and the retained-passes temperature rule), the max_deviation gate
and its ordering before status publication, FORCE semantics, the
thermal-comp arithmetic and clamp, and abort/fallback behaviour.
Motion, homing and the accelerometer are stubs; _analyze_capture is
replaced per test with scripted per-pass outcomes, so what is under
test is purely the command's decision logic."""
import pytest
import vtap_auto_z as vt
from stubs import FakeConfig2, FakeGcmd4, FakePrinter3, GcmdError

def make_obj(cfg_values=None, trig_zs=(0.0,), z_offset=0.5, temp=150.0):
    printer = FakePrinter3(trig_zs=trig_zs, z_offset=z_offset)
    values = {'cfg_version': 2, 'warmup_taps': 0}
    values.update(cfg_values or {})
    obj = vt.TapAutoZ(FakeConfig2(values, printer=printer))
    obj._get_extruder_temp = lambda toolhead, curtime: temp
    return obj, printer

def script_analysis(obj, outcomes):
    """outcomes: list of ('ok', travel_mm, snr) or ('err', reason)."""
    queue = list(outcomes)
    def fake(samples, t0, t1, speed, accel, debug_path=None):
        kind = queue.pop(0)
        if kind[0] == 'err':
            return None, kind[1]
        return {'travel_mm': kind[1], 'dt_ms': 60.0, 'peak_lp': 9000.0,
                'snr': kind[2]}, None
    obj._analyze_capture = fake

def run(obj, **params):
    params.setdefault('SOAK', 0)
    gcmd = FakeGcmd4(params)
    obj.cmd_TAP_AUTO_Z_CALIBRATE(gcmd)
    return gcmd

OK5 = [('ok', 0.48, 15.0)] * 5

# ---------- happy path & arithmetic ----------

def test_happy_path_applies_median_delta():
    obj, printer = make_obj(trig_zs=[-0.30] * 5)
    script_analysis(obj, OK5)
    run(obj, APPLY=1)
    st = obj.get_status(0.0)
    assert st['last_raw_travel'] == pytest.approx(0.48)
    assert st['last_z_bed_mach'] == pytest.approx(0.18)     # -0.30 + 0.48
    assert st['last_base_z_offset'] == pytest.approx(0.32)  # 0.50 - 0.18
    assert st['last_gcode_delta'] == pytest.approx(0.18)
    assert st['last_spread'] == 0.0 and st['last_rejected'] == 0
    assert st['last_trimmed'] is False and st['last_forced'] is False
    assert printer.gcode.scripts == ["SET_GCODE_OFFSET Z=0.1800 MOVE=0"]

def test_no_target_temp_means_zero_thermal_comp_with_notice():
    obj, printer = make_obj({'thermal_expansion_coeff': 0.000279},
                            trig_zs=[-0.30] * 5)
    script_analysis(obj, OK5)
    gcmd = run(obj, APPLY=1)
    assert obj.get_status(0.0)['last_thermal_comp'] == 0.0
    assert any('TARGET_TEMP not given' in m for m in gcmd.messages)

def test_thermal_comp_arithmetic_matches_live_run():
    # the 28 Dec print-start run: 0.000279 x (270-150) = +0.0335 mm
    obj, printer = make_obj({'thermal_expansion_coeff': 0.000279},
                            trig_zs=[-0.30] * 5)
    script_analysis(obj, OK5)
    run(obj, APPLY=1, TARGET_TEMP=270)
    st = obj.get_status(0.0)
    assert st['last_thermal_comp'] == pytest.approx(0.03348, abs=1e-5)
    assert st['last_gcode_delta'] == pytest.approx(0.18 + 0.03348, abs=1e-5)
    assert printer.gcode.scripts == ["SET_GCODE_OFFSET Z=0.2135 MOVE=0"]

def test_thermal_comp_clamps_at_zero_below_reference():
    obj, printer = make_obj({'thermal_expansion_coeff': 0.000279},
                            trig_zs=[-0.30] * 5)
    script_analysis(obj, OK5)
    run(obj, APPLY=1, TARGET_TEMP=100)
    assert obj.get_status(0.0)['last_thermal_comp'] == 0.0

def test_save_stages_base_offset_with_z_adjust_included():
    obj, printer = make_obj(trig_zs=[-0.30] * 5)
    script_analysis(obj, OK5)
    run(obj, SAVE=1, Z_ADJUST=-0.02)
    cf = printer.objects['configfile']
    # base = 0.50 - (0.18 + -0.02) = 0.34; thermal lift excluded
    assert cf.sets == [('probe', 'z_offset', '0.3400')]

# ---------- quorum ----------

def test_quorum_failure_aborts_and_resets():
    obj, printer = make_obj(trig_zs=[-0.30] * 8)
    script_analysis(obj, [('ok', 0.48, 15.0)] * 2
                    + [('err', 'rejected_low_snr')] * 6)
    gcmd = run(obj, APPLY=1)
    st = obj.get_status(0.0)
    assert all(v is None for v in st.values())          # status cleared
    assert printer.gcode.scripts == ["SET_GCODE_OFFSET Z=0.0 MOVE=0"]
    assert any('Failed (2/5 valid passes, 6 rejected)' in m
               for m in gcmd.messages)

def test_quorum_failure_raises_with_fail_on_error():
    obj, printer = make_obj(trig_zs=[-0.30] * 8)
    script_analysis(obj, [('err', 'rejected_low_snr')] * 8)
    with pytest.raises(GcmdError):
        run(obj, FAIL_ON_ERROR=1)

def test_quorum_boundary_three_of_five_proceeds():
    obj, printer = make_obj(trig_zs=[-0.30] * 8)
    script_analysis(obj, [('ok', 0.48, 15.0)] * 3
                    + [('err', 'rejected_low_snr')] * 5)
    run(obj, APPLY=1)
    assert obj.get_status(0.0)['last_rejected'] == 5
    assert obj.get_status(0.0)['last_gcode_delta'] == pytest.approx(0.18)

# ---------- spread gate & trim ----------

def test_spread_gate_aborts_below_trim_threshold():
    # 3 valid passes, spread 0.030 > 0.025 tolerance, too few to trim
    obj, printer = make_obj(trig_zs=[-0.300, -0.285, -0.270] + [-0.30] * 5)
    script_analysis(obj, [('ok', 0.48, 15.0)] * 3
                    + [('err', 'rejected_low_snr')] * 5)
    gcmd = run(obj, APPLY=1)
    assert all(v is None for v in obj.get_status(0.0).values())
    assert any('Spread 0.0300 mm exceeds tolerance' in m
               for m in gcmd.messages)

def test_trim_drops_min_max_and_uses_retained_temps():
    # z_beds 0.180..0.183 plus a 0.240 outlier. Pass temps by z-rank are
    # [150, 154, 154, 150, 150]: the median over ALL passes is 150, but
    # the median over the RETAINED passes (z-ranks 2-4) is 154 -- the
    # F27 rule says the retained set sets the reference temperature.
    obj, printer = make_obj({'thermal_expansion_coeff': 0.000279},
                            trig_zs=[-0.300, -0.299, -0.298, -0.297, -0.240])
    temps = iter([150.0, 154.0, 154.0, 150.0, 150.0])
    obj._get_extruder_temp = lambda th, ct: next(temps)
    script_analysis(obj, OK5)
    run(obj, APPLY=1, TARGET_TEMP=270)
    st = obj.get_status(0.0)
    assert st['last_trimmed'] is True
    assert st['last_z_bed_mach'] == pytest.approx(0.182)
    assert st['last_spread'] == pytest.approx(0.002)
    # (270-154) x 0.000279 from retained passes, NOT (270-150) x coeff
    assert st['last_thermal_comp'] == pytest.approx(0.032364, abs=1e-5)

def test_force_bypasses_spread_and_is_recorded():
    obj, printer = make_obj(trig_zs=[-0.300, -0.285, -0.270] + [-0.30] * 5)
    script_analysis(obj, [('ok', 0.48, 15.0)] * 3
                    + [('err', 'rejected_low_snr')] * 5)
    gcmd = run(obj, APPLY=1, FORCE=1)
    st = obj.get_status(0.0)
    assert st['last_forced'] is True
    assert st['last_gcode_delta'] == pytest.approx(0.195)
    assert any('FORCE=1 bypassed guard(s): spread' in m
               for m in gcmd.messages)

# ---------- max_deviation gate ----------

def test_max_deviation_aborts_before_status_publication():
    obj, printer = make_obj(trig_zs=[0.0] * 5)   # z_bed 0.48 -> delta 0.48
    script_analysis(obj, OK5)
    gcmd = run(obj, APPLY=1)
    assert all(v is None for v in obj.get_status(0.0).values())
    assert printer.gcode.scripts == ["SET_GCODE_OFFSET Z=0.0 MOVE=0"]
    assert any('exceeds max_deviation' in m for m in gcmd.messages)

def test_force_bypasses_max_deviation():
    obj, printer = make_obj(trig_zs=[0.0] * 5)
    script_analysis(obj, OK5)
    run(obj, APPLY=1, FORCE=1)
    st = obj.get_status(0.0)
    assert st['last_forced'] is True
    assert st['last_gcode_delta'] == pytest.approx(0.48)
    assert printer.gcode.scripts == ["SET_GCODE_OFFSET Z=0.4800 MOVE=0"]

# ---------- bed-protection abort (never overridable) ----------

def test_over_temp_aborts_even_with_force():
    obj, printer = make_obj(trig_zs=[-0.30] * 5, temp=200.0)
    script_analysis(obj, OK5)
    gcmd = run(obj, APPLY=1, FORCE=1)
    assert all(v is None for v in obj.get_status(0.0).values())
    assert any('exceeds max_probe_temp' in m for m in gcmd.messages)
    assert printer.gcode.scripts == ["SET_GCODE_OFFSET Z=0.0 MOVE=0"]
