"""Phase 3 -- config surface: constructor defaults and validation for
both extras, the cfg_version staleness warning, the native
[z_thermal_adjust] startup warning, status-field semantics, the
ladder's probe-point precedence, and structural guards on the shipped
macro/settings files (text-level: the macros' Jinja is rendered by
Klipper, not by this suite)."""
import os
import pytest
import tap_thermal_ladder as lad
import vtap_auto_z as vt
from stubs import FakeConfig2, FakePrinter2

SRC = os.path.join(os.path.dirname(__file__), '..', 'config')

# ---------- vtap_auto_z constructor ----------

def test_vtap_defaults_match_shipped_config():
    o = vt.TapAutoZ(FakeConfig2())
    assert o.probe_speed == 8.0 and o.samples == 5
    assert o.samples_tolerance == 0.025
    assert o.cutoff_hz == 50.0
    assert o.min_travel == 0.15 and o.max_travel == 1.50
    assert o.min_snr == 6.0 and o.max_deviation == 0.25
    assert o.soak_time == 300.0
    assert o.thermal_expansion_coeff == 0.0     # shipped cfg sets the value
    assert o.min_gravity_accel == 5000.0
    assert o.probe_x == 150.0 and o.probe_y == 150.0
    assert o.cfg_version == 0                    # absent -> stale by default

def test_vtap_configured_values_honoured():
    o = vt.TapAutoZ(FakeConfig2({'probe_speed': 6.0,
                                 'thermal_expansion_coeff': 0.00046,
                                 'probe_x': 140.0, 'cfg_version': 2}))
    assert o.probe_speed == 6.0
    assert o.thermal_expansion_coeff == 0.00046
    assert o.probe_x == 140.0 and o.cfg_version == 2

def test_vtap_validation_rejects_out_of_range():
    with pytest.raises(ValueError):
        vt.TapAutoZ(FakeConfig2({'probe_speed': 1.0}))   # above=2.0
    with pytest.raises(ValueError):
        vt.TapAutoZ(FakeConfig2({'samples': 1}))         # minval=2

def test_cfg_version_warning_only_when_stale():
    for stale in (0, 1):
        p = FakePrinter2()
        o = vt.TapAutoZ(FakeConfig2({'cfg_version': stale}, printer=p))
        o._check_cfg_version()
        assert any('out of date' in m for m in p.gcode.messages), stale
    p = FakePrinter2()
    o = vt.TapAutoZ(FakeConfig2({'cfg_version': vt.MIN_CFG_VERSION}, printer=p))
    o._check_cfg_version()
    assert p.gcode.messages == []

def test_native_thermal_adjust_warning():
    p = FakePrinter2({'z_thermal_adjust': object()})
    o = vt.TapAutoZ(FakeConfig2(printer=p))
    o._check_native_thermal_adjust()
    assert any('double' in m and 'compensation' in m for m in p.gcode.messages)
    p2 = FakePrinter2()
    o2 = vt.TapAutoZ(FakeConfig2(printer=p2))
    o2._check_native_thermal_adjust()
    assert p2.gcode.messages == []

def test_vtap_status_starts_empty():
    o = vt.TapAutoZ(FakeConfig2())
    st = o.get_status(0.0)
    assert len(st) == 11 and all(v is None for v in st.values())
    assert 'last_forced' in st and 'last_trimmed' in st

# ---------- tap_thermal_ladder constructor ----------

def test_ladder_defaults():
    o = lad.TapThermalLadder(FakeConfig2())
    assert o.samples == 5 and o.dwell_sec == 300.0
    assert o.max_step_spread == 0.025
    assert o.park_z == 20.0 and o.lift_speed == 15.0
    assert o.retract_dist == 2.0

def test_ladder_status_starts_empty():
    o = lad.TapThermalLadder(FakeConfig2())
    st = o.get_status(0.0)
    assert st['last_coeff'] is None and st['last_verdict'] is None

def test_ladder_probe_point_precedence():
    # explicit [tap_thermal_ladder] values win
    o = lad.TapThermalLadder(FakeConfig2(
        {'probe_x': 111.0, 'probe_y': 112.0},
        sections={'vtap_auto_z': {'probe_x': 140.0, 'probe_y': 141.0}}))
    assert (o.probe_x, o.probe_y) == (111.0, 112.0)
    # otherwise the [vtap_auto_z] point is the fallback
    o = lad.TapThermalLadder(FakeConfig2(
        sections={'vtap_auto_z': {'probe_x': 140.0, 'probe_y': 141.0}}))
    assert (o.probe_x, o.probe_y) == (140.0, 141.0)
    # otherwise bed centre
    o = lad.TapThermalLadder(FakeConfig2())
    assert (o.probe_x, o.probe_y) == (150.0, 150.0)

# ---------- shipped macro / settings files (structural) ----------

def _read(name):
    with open(os.path.join(SRC, name)) as f:
        return f.read()

def test_macros_forward_all_calibrate_params():
    text = _read('vtap_auto_z_macros.cfg')
    call = [l for l in text.splitlines() if 'TAP_AUTO_Z_CALIBRATE' in l][0]
    for token in ('APPLY=', 'SPEED=', 'TARGET_TEMP=', 'Z_ADJUST=', 'SOAK=',
                  'SAMPLES=', 'SAVE=', 'FAIL_ON_ERROR=', 'DEBUG_DUMP='):
        assert token in call, token

def test_macros_pass_idle_restore_at_both_ladder_sites():
    text = _read('vtap_auto_z_macros.cfg')
    calls = [l for l in text.splitlines() if 'TAP_THERMAL_LADDER_RUN' in l]
    assert len(calls) == 2
    assert all('IDLE_RESTORE={idle_restore}' in l for l in calls)

def test_macros_carry_ref_temp_render_time_caveat():
    text = _read('vtap_auto_z_macros.cfg')
    assert 'SET_Z_THERMAL_ADJUST REF_TEMP={printer.z_thermal_adjust.temperature}' in text
    assert 'its own one-line macro' in text
    assert 'evaluated when the macro' in text

def test_macros_checklist_restores_the_cap():
    text = _read('vtap_auto_z_macros.cfg')
    assert 'RESTORE the cap' in text
    assert 'FIRMWARE_RESTART' in text

def test_settings_cfg_shape():
    text = _read('vtap_auto_z.cfg')
    assert 'cfg_version: 2' in text
    assert '\nthermal_expansion_coeff: 0.000279' in text       # K1 active
    assert '#thermal_expansion_coeff: 0.00046' in text         # X1C commented
