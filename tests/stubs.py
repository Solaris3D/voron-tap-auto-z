"""Minimal Klipper stubs so tap_thermal_ladder imports and runs offline."""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'src'))
import tap_thermal_ladder as lad

class FakeGcode:
    def __init__(self): self.commands = {}
    def register_command(self, name, func, desc=None): self.commands[name] = func

class FakePrinter:
    def __init__(self): self.gcode = FakeGcode()
    def lookup_object(self, name, default=None):
        return self.gcode if name == 'gcode' else default

class FakeSection:
    def getfloat(self, name, default=None, **kw): return default

class FakeConfig:
    def __init__(self, printer): self._p = printer
    def get_printer(self): return self._p
    def getsection(self, name): return FakeSection()
    def getfloat(self, name, default=None, **kw): return default
    def getint(self, name, default=None, **kw): return default

class FakeGcmd:
    def __init__(self): self.lines = []
    def respond_info(self, msg): self.lines.append(msg)

def make_ladder(max_step_spread=0.025):
    obj = lad.TapThermalLadder(FakeConfig(FakePrinter()))
    obj.max_step_spread = max_step_spread
    return obj

def run_report(records, max_step_spread=0.025):
    obj = make_ladder(max_step_spread)
    res = lad.analyze_ladder_records(records)
    gcmd = FakeGcmd()
    accepted = obj._print_report(gcmd, res)
    return res, gcmd.lines, accepted

# ---- phase 2: vtap_auto_z._analyze_capture on a bare instance ----
import vtap_auto_z as vt

def make_analyzer(min_snr=6.0, cutoff_hz=50.0):
    obj = vt.TapAutoZ.__new__(vt.TapAutoZ)
    obj.min_gravity_accel = 0.0      # replay adaptation (see test_analyze)
    obj.accel_chip_name = 'adxl345'
    obj.cutoff_hz = cutoff_hz
    obj.min_snr = min_snr
    obj.min_travel = 0.15
    obj.max_travel = 1.50  # shipped default
    return obj

# ---- phase 3: values-driven config/printer stubs ----
class FakeGcode2(FakeGcode):
    def __init__(self):
        super().__init__()
        self.messages = []
    def respond_info(self, msg): self.messages.append(msg)

class FakePrinter2:
    def __init__(self, objects=None):
        self.gcode = FakeGcode2()
        self.objects = objects or {}
        self.handlers = {}
    def lookup_object(self, name, default=None):
        if name == 'gcode': return self.gcode
        return self.objects.get(name, default)
    def register_event_handler(self, event, func): self.handlers[event] = func

class FakeSection2:
    def __init__(self, values): self.values = values
    def getfloat(self, name, default=None, **kw): return self.values.get(name, default)

def _validated(name, value, kw):
    if value is None: return None
    if 'above' in kw and not value > kw['above']:
        raise ValueError("%s must be above %s" % (name, kw['above']))
    if 'minval' in kw and not value >= kw['minval']:
        raise ValueError("%s must be >= %s" % (name, kw['minval']))
    return value

class FakeConfig2:
    def __init__(self, values=None, sections=None, printer=None):
        self.values = values or {}
        self.sections = sections or {}
        self._p = printer or FakePrinter2()
    def get_printer(self): return self._p
    def getsection(self, name): return FakeSection2(self.sections.get(name, {}))
    def get(self, name, default=None, **kw): return self.values.get(name, default)
    def getint(self, name, default=None, **kw):
        return _validated(name, self.values.get(name, default), kw)
    def getfloat(self, name, default=None, **kw):
        return _validated(name, self.values.get(name, default), kw)

# ---- phase 4: full-command drive stubs for cmd_TAP_AUTO_Z_CALIBRATE ----
class GcmdError(Exception):
    pass

class FakeReactor:
    def __init__(self): self.t = 1000.0
    def monotonic(self):
        self.t += 0.01
        return self.t
    def pause(self, until): self.t = max(self.t, until)

class FakeKinematics:
    max_z_accel = 500.0
    max_z_velocity = 20.0
    def get_status(self, curtime):
        return {'homed_axes': 'xyz', 'axis_minimum': [0.0, 0.0, -2.0]}

class FakeToolhead:
    def __init__(self, kin): self._kin = kin
    def get_kinematics(self): return self._kin
    def get_position(self): return [150.0, 150.0, 10.0]
    def manual_move(self, pos, speed): pass
    def wait_moves(self): pass
    def dwell(self, t): pass

class FakeEndstop:
    def home_start(self, print_time, *a, **k): return None
    def home_wait(self, home_end_time): return home_end_time - 0.05

class FakeMcuProbe:
    def __init__(self):
        self.endstop = FakeEndstop()
    def _probe_prepare(self): pass
    def _probe_finish(self): pass
    # home_start/home_wait live on the wrapper in Klipper 0.14; the
    # module's resolver unwraps via mcu_endstop when absent -- here we
    # expose mcu_endstop so resolution lands on FakeEndstop.
    mcu_endstop = None  # set in __post_init__ below

class FakeProbeSession:
    def end_probe_session(self): pass

class FakeProbe:
    def __init__(self, z_offset=0.5):
        mp = FakeMcuProbe()
        mp.mcu_endstop = mp.endstop
        self.mcu_probe = mp
        self._z = z_offset
    def get_offsets(self): return (0.0, 0.0, self._z)
    def start_probe_session(self, gcmd): return FakeProbeSession()

class FakeHoming:
    """probing_move drives the (proxied) endstop so the timing proxy
    records home_start/trigger times, and returns scripted epos."""
    def __init__(self, trig_zs): self.trig_zs = list(trig_zs)
    def probing_move(self, endstop, pos, speed):
        endstop.home_start(1.0)
        trig_t = endstop.home_wait(1.5)
        z = self.trig_zs.pop(0) if self.trig_zs else 0.0
        return [pos[0], pos[1], z]

class FakeAccelClient:
    def finish_measurements(self): pass
    def get_samples(self): return []

class FakeAccelChip:
    def start_internal_client(self): return FakeAccelClient()

class FakeConfigfile:
    def __init__(self): self.sets = []
    def set(self, section, name, value): self.sets.append((section, name, value))

class FakePrinter3:
    def __init__(self, trig_zs=(0.0,), z_offset=0.5):
        self.gcode = FakeGcode2()
        self.gcode.scripts = []
        self.gcode.run_script_from_command = self.gcode.scripts.append
        self.reactor = FakeReactor()
        kin = FakeKinematics()
        self.objects = {
            'toolhead': FakeToolhead(kin),
            'homing': FakeHoming(trig_zs),
            'probe': FakeProbe(z_offset),
            'adxl345': FakeAccelChip(),
            'configfile': FakeConfigfile(),
        }
        self.handlers = {}
    def lookup_object(self, name, default=None):
        if name == 'gcode': return self.gcode
        return self.objects.get(name, default)
    def register_event_handler(self, event, func): self.handlers[event] = func
    def get_reactor(self): return self.reactor

class FakeGcmd4:
    error = GcmdError
    def __init__(self, params=None):
        self.params = params or {}
        self.messages = []
    def get_float(self, name, default=None, **kw):
        v = self.params.get(name, default)
        return None if v is None else float(v)
    def get_int(self, name, default=None, **kw):
        v = self.params.get(name, default)
        return None if v is None else int(v)
    def get(self, name, default=None, **kw): return self.params.get(name, default)
    def respond_info(self, msg): self.messages.append(msg)
    def respond_raw(self, msg): self.messages.append(msg)
