# voron-tap-auto-z: Zero-wiring automatic Z-offset calibration for Voron Tap
# using the toolhead's onboard accelerometer (ADXL345 / LIS2DW / MPU9250).
#
# Copyright (C) 2026 voron-tap-auto-z contributors
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# Symlinked to: ~/klipper/klippy/extras/tap_auto_z.py

import math


def _mean(vals):
    return sum(vals) / float(len(vals))


def _std(vals, m=None):
    if len(vals) < 2:
        return 0.0
    if m is None:
        m = _mean(vals)
    var = sum((v - m) ** 2 for v in vals) / float(len(vals) - 1)
    return math.sqrt(var)


def _median(vals):
    s = sorted(vals)
    n = len(s)
    mid = n // 2
    if n % 2 == 1:
        return s[mid]
    return 0.5 * (s[mid - 1] + s[mid])


def _zero_phase_lowpass(vals, fs, cutoff_hz=50.0, passes=2):
    """Pure-Python zero-phase low-pass filter (no scipy/numpy required)."""
    n = len(vals)
    if n < 4:
        return list(vals)
    dt = 1.0 / fs
    rc = 1.0 / (2.0 * math.pi * cutoff_hz)
    alpha = dt / (rc + dt)
    y = list(vals)
    for _ in range(passes):
        yf = [0.0] * n
        acc = y[0]
        yf[0] = acc
        for i in range(1, n):
            acc += alpha * (y[i] - acc)
            yf[i] = acc
        yb = [0.0] * n
        acc = yf[-1]
        yb[-1] = acc
        for i in range(n - 2, -1, -1):
            acc += alpha * (yf[i] - acc)
            yb[i] = acc
        y = yb
    return y


class _TimingEndstopProxy:
    """Transparent proxy around MCU_endstop to record exact MCU print_times."""

    def __init__(self, mcu_endstop):
        self._es = mcu_endstop
        self.home_start_time = None
        self.trigger_time = None

    def home_start(self, print_time, *args, **kwargs):
        self.home_start_time = print_time
        return self._es.home_start(print_time, *args, **kwargs)

    def home_wait(self, home_end_time):
        trig_time = self._es.home_wait(home_end_time)
        self.trigger_time = trig_time
        return trig_time

    def __getattr__(self, name):
        return getattr(self._es, name)


class TapAutoZ:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.gcode = self.printer.lookup_object('gcode')

        self.accel_chip_name = config.get('accel_chip', 'adxl345')
        self.probe_speed = config.getfloat('probe_speed', 8.0, above=2.0)
        self.lift_speed = config.getfloat('lift_speed', 15.0, above=1.0)
        self.retract_dist = config.getfloat('retract_dist', 5.0, minval=3.0)
        self.warmup_taps = config.getint('warmup_taps', 1, minval=0)
        self.samples = config.getint('samples', 5, minval=1)
        self.max_retries = config.getint('max_retries', 3, minval=0)
        self.samples_tolerance = config.getfloat(
            'samples_tolerance', 0.025, above=0.0
        )
        self.cutoff_hz = config.getfloat('cutoff_hz', 50.0, above=5.0)
        self.min_travel = config.getfloat('min_travel', 0.15, above=0.0)
        self.max_travel = config.getfloat(
            'max_travel', 1.50, above=self.min_travel
        )
        self.min_snr = config.getfloat('min_snr', 6.0, above=1.0)
        self.max_deviation = config.getfloat('max_deviation', 0.25, above=0.0)

        # User squish/bias offset (SET_GCODE_OFFSET sign convention:
        #   negative = closer to bed / more squish, positive = higher)
        self.z_adjust = config.getfloat('z_adjust', 0.0)

        # Optional linear hotend thermal expansion compensation (mm / deg C)
        self.probe_temp = config.getfloat('probe_temp', 150.0, minval=0.0)
        self.thermal_expansion_coeff = config.getfloat(
            'thermal_expansion_coeff', 0.0, minval=0.0
        )

        # Exposed status fields for macros / UI
        self.last_raw_travel = None
        self.last_trigger_z = None
        self.last_z_bed_mach = None
        self.last_base_z_offset = None
        self.last_thermal_comp = None
        self.last_gcode_delta = None
        self.last_snr = None
        self.last_spread = None

        self.gcode.register_command(
            'TAP_AUTO_Z_CALIBRATE',
            self.cmd_TAP_AUTO_Z_CALIBRATE,
            desc="Calibrate Voron Tap Z-offset via onboard accelerometer"
        )

    def get_status(self, eventtime):
        return {
            'last_raw_travel': self.last_raw_travel,
            'last_trigger_z': self.last_trigger_z,
            'last_z_bed_mach': self.last_z_bed_mach,
            'last_base_z_offset': self.last_base_z_offset,
            'last_thermal_comp': self.last_thermal_comp,
            'last_gcode_delta': self.last_gcode_delta,
            'last_snr': self.last_snr,
            'last_spread': self.last_spread,
        }

    def _analyze_capture(self, samples, t_home_start, t_tap,
                         probe_speed, max_z_accel):
        if len(samples) < 100:
            return None, "Insufficient accelerometer samples (%d)" % len(samples)

        times = [s[0] for s in samples]
        az_raw = [s[3] for s in samples]

        dts = [times[i + 1] - times[i] for i in range(len(times) - 1)]
        dt_med = _median(dts)
        if dt_med <= 0.0:
            return None, "Invalid accelerometer timestamps"
        fs = 1.0 / dt_med

        # Auto-detect gravity orientation during stationary pre-move window
        stat_z = [z for t, z in zip(times, az_raw) if t < (t_home_start - 0.02)]
        if len(stat_z) >= 20:
            gravity_sign = 1.0 if _mean(stat_z) >= 0.0 else -1.0
        else:
            gravity_sign = 1.0 if _mean(az_raw) >= 0.0 else -1.0

        # Steady-descent window skipping Z acceleration ramp + settle margin
        t_accel = probe_speed / max(max_z_accel, 1.0)
        t_desc_start = t_home_start + t_accel + 0.08
        t_search_start = t_tap - (self.max_travel / probe_speed)
        t_search_end = t_tap - (self.min_travel / probe_speed)
        t_filt_end = t_tap + 0.04

        if t_search_start <= t_desc_start + 0.06:
            return None, "Descent window too short (increase retract_dist)"

        seg_t = []
        seg_z = []
        for t, z in zip(times, az_raw):
            if t_desc_start <= t <= t_filt_end:
                seg_t.append(t)
                seg_z.append(z * gravity_sign)

        if len(seg_t) < 50:
            return None, "Too few descent samples (%d)" % len(seg_t)

        # Remove steady-descent DC mean strictly before impact search window
        base_z = [z for t, z in zip(seg_t, seg_z) if t < t_search_start]
        if len(base_z) < 30:
            return None, "Baseline descent segment too short"
        base_mean = _mean(base_z)
        seg_z_zero = [z - base_mean for z in seg_z]

        seg_lp = _zero_phase_lowpass(
            seg_z_zero, fs, cutoff_hz=self.cutoff_hz, passes=2
        )

        # Noise floor strictly before search window (skip 20 ms filter edge)
        noise_vals = [
            v for t, v in zip(seg_t, seg_lp)
            if (t_desc_start + 0.02) <= t < (t_search_start - 0.01)
        ]
        if len(noise_vals) < 20:
            return None, "Noise reference window too short"
        noise_std = _std(noise_vals)
        if noise_std <= 1e-6:
            return None, "Flat accelerometer signal (check SPI/CAN connection)"

        # Locate peak upward deceleration inside [t_search_start, t_search_end]
        best_val = None
        best_t = None
        for t, v in zip(seg_t, seg_lp):
            if t_search_start <= t <= t_search_end:
                if best_val is None or v > best_val:
                    best_val = v
                    best_t = t

        if best_val is None:
            return None, "No samples in impact search window"

        snr = best_val / noise_std
        if snr < self.min_snr:
            return None, "Low impact SNR (%.1f < %.1f)" % (snr, self.min_snr)

        dt_contact = t_tap - best_t
        travel_mm = probe_speed * dt_contact
        return {
            't_impact': best_t,
            'dt_ms': dt_contact * 1000.0,
            'travel_mm': travel_mm,
            'peak_lp': best_val,
            'noise_std': noise_std,
            'snr': snr,
            'fs': fs,
        }, None

    def _resolve_probe_endstop(self, probe):
        """Return (mcu_probe_wrapper, mcu_endstop) across Klipper 0.12-0.14+."""
        mcu_probe = getattr(probe, 'mcu_probe', None)
        if mcu_probe is None and hasattr(probe, 'probe_session'):
            mcu_probe = getattr(probe.probe_session, 'mcu_probe', None)
        if mcu_probe is None:
            return None, None

        # Klipper 0.13+/0.14+: ProbeEndstopWrapper wraps mcu_endstop
        endstop = mcu_probe
        if (not hasattr(endstop, 'home_start')
                or not hasattr(endstop, 'home_wait')):
            inner = getattr(endstop, 'mcu_endstop', None)
            if inner is not None:
                endstop = inner
        return mcu_probe, endstop

    def cmd_TAP_AUTO_Z_CALIBRATE(self, gcmd):
        probe_speed = gcmd.get_float('SPEED', self.probe_speed, above=2.0)
        n_samples = gcmd.get_int('SAMPLES', self.samples, minval=1)
        warmup_taps = gcmd.get_int('WARMUP', self.warmup_taps, minval=0)
        z_adjust = gcmd.get_float('Z_ADJUST', self.z_adjust)
        target_temp = gcmd.get_float('TARGET_TEMP', self.probe_temp, minval=0.0)
        apply_offset = gcmd.get_int('APPLY', 0) != 0
        save_offset = gcmd.get_int('SAVE', 0) != 0
        force = gcmd.get_int('FORCE', 0) != 0
        fail_on_error = gcmd.get_int('FAIL_ON_ERROR', 0) != 0

        toolhead = self.printer.lookup_object('toolhead')
        phoming = self.printer.lookup_object('homing')
        probe = self.printer.lookup_object('probe')
        accel_chip = self.printer.lookup_object(self.accel_chip_name)

        curtime = self.printer.get_reactor().monotonic()
        kin = toolhead.get_kinematics()
        kin_status = kin.get_status(curtime)
        if 'x' not in kin_status['homed_axes'] or \
           'y' not in kin_status['homed_axes'] or \
           'z' not in kin_status['homed_axes']:
            raise gcmd.error("Must home XYZ before TAP_AUTO_Z_CALIBRATE")

        z_min = kin_status['axis_minimum'][2]
        max_z_accel = getattr(kin, 'max_z_accel', 500.0)
        _, _, configured_z_offset = probe.get_offsets()

        mcu_probe, mcu_endstop = self._resolve_probe_endstop(probe)
        if mcu_endstop is None or not hasattr(mcu_endstop, 'home_start'):
            raise gcmd.error(
                "Could not locate compatible endstop on [probe] (%s)"
                % type(mcu_probe).__name__
            )

        # Position safely above bed before tapping
        cur_pos = toolhead.get_position()
        start_z = max(self.retract_dist, min(cur_pos[2], self.retract_dist + 2.0))
        toolhead.manual_move([None, None, start_z], self.lift_speed)
        toolhead.wait_moves()

        valid_results = []
        attempts = 0
        max_attempts = n_samples + self.max_retries

        # Start probe session cleanly across Klipper 0.12 / 0.13 / 0.14+
        probe_session = None
        if hasattr(probe, 'start_probe_session'):
            probe_session = probe.start_probe_session(gcmd)
        elif hasattr(mcu_probe, 'multi_probe_begin'):
            mcu_probe.multi_probe_begin()

        try:
            # Optional seating tap(s) to settle linear rail before measurement
            for _ in range(warmup_taps):
                pos = toolhead.get_position()
                pos[2] = z_min
                epos = phoming.probing_move(mcu_endstop, pos, probe_speed)
                toolhead.manual_move(
                    [None, None, epos[2] + self.retract_dist],
                    self.lift_speed
                )
                toolhead.wait_moves()

            while len(valid_results) < n_samples and attempts < max_attempts:
                attempts += 1
                toolhead.wait_moves()
                toolhead.dwell(0.10)

                aclient = accel_chip.start_internal_client()
                proxy = _TimingEndstopProxy(mcu_endstop)
                epos = None
                try:
                    toolhead.dwell(0.15)
                    pos = toolhead.get_position()
                    pos[2] = z_min
                    epos = phoming.probing_move(proxy, pos, probe_speed)
                    toolhead.dwell(0.08)
                    toolhead.wait_moves()
                finally:
                    aclient.finish_measurements()

                samples = aclient.get_samples()

                if epos is not None:
                    toolhead.manual_move(
                        [None, None, epos[2] + self.retract_dist],
                        self.lift_speed
                    )
                    toolhead.wait_moves()

                if epos is None or not proxy.trigger_time or not proxy.home_start_time:
                    gcmd.respond_info(
                        "TAP_AUTO_Z [%d/%d]: skipped (missing trigger timestamp)"
                        % (attempts, max_attempts)
                    )
                    continue

                res, err = self._analyze_capture(
                    samples,
                    proxy.home_start_time,
                    proxy.trigger_time,
                    probe_speed,
                    max_z_accel,
                )
                if err:
                    gcmd.respond_info(
                        "TAP_AUTO_Z [%d/%d]: rejected (%s)"
                        % (attempts, max_attempts, err)
                    )
                    continue

                # Anchor directly to this pass's actual trigger Z (epos[2]) so any
                # speed-dependent trigger shift between slow G28 Z and fast probing
                # cancels out automatically.
                res['trig_z'] = epos[2]
                res['z_bed_mach'] = epos[2] + res['travel_mm']
                valid_results.append(res)
                gcmd.respond_info(
                    "TAP_AUTO_Z pass %d/%d: travel=%.4f mm (dt=%.2f ms, "
                    "trig_z=%.4f, z_bed=%+.4f, LP=+%.0f mm/s^2, SNR=%.1f)"
                    % (
                        len(valid_results), n_samples,
                        res['travel_mm'], res['dt_ms'],
                        res['trig_z'], res['z_bed_mach'],
                        res['peak_lp'], res['snr'],
                    )
                )
        finally:
            if probe_session is not None:
                probe_session.end_probe_session()
            elif hasattr(mcu_probe, 'multi_probe_end'):
                mcu_probe.multi_probe_end()

        if len(valid_results) < max(1, (n_samples + 1) // 2):
            msg = (
                "TAP_AUTO_Z: Failed (%d/%d valid passes). "
                "Keeping configured z_offset=%.4f"
                % (len(valid_results), n_samples, configured_z_offset)
            )
            if fail_on_error:
                raise gcmd.error(msg)
            gcmd.respond_info("WARNING: " + msg)
            return

        travels = [r['travel_mm'] for r in valid_results]
        trig_zs = [r['trig_z'] for r in valid_results]
        z_beds = [r['z_bed_mach'] for r in valid_results]
        snrs = [r['snr'] for r in valid_results]

        med_travel = _median(travels)
        med_trig_z = _median(trig_zs)
        med_z_bed = _median(z_beds)
        med_snr = _median(snrs)
        spread = max(z_beds) - min(z_beds)

        if len(z_beds) >= 3 and spread > self.samples_tolerance:
            if len(z_beds) >= 5:
                ordered = sorted(valid_results, key=lambda r: r['z_bed_mach'])[1:-1]
                z_beds_t = [r['z_bed_mach'] for r in ordered]
                travels_t = [r['travel_mm'] for r in ordered]
                trig_zs_t = [r['trig_z'] for r in ordered]
                spread = max(z_beds_t) - min(z_beds_t)
                med_z_bed = _median(z_beds_t)
                med_travel = _median(travels_t)
                med_trig_z = _median(trig_zs_t)
            if spread > self.samples_tolerance and not force:
                msg = (
                    "TAP_AUTO_Z: Spread %.4f mm exceeds tolerance %.4f mm. "
                    "Check nozzle cleanliness. Keeping configured offset."
                    % (spread, self.samples_tolerance)
                )
                if fail_on_error:
                    raise gcmd.error(msg)
                gcmd.respond_info("WARNING: " + msg)
                return

        # Speed/drift delta between this fast probe trigger and G28 Z reference
        probe_err = med_trig_z - configured_z_offset

        # Effective [probe] z_offset referenced to G28 Z trigger (without temp lift)
        base_z_offset = configured_z_offset - (med_z_bed + z_adjust)

        # Thermal expansion lift when heating from probe_temp -> target_temp
        # Positive thermal_comp lifts nozzle UP to counter downward nozzle growth
        thermal_comp = (
            max(0.0, target_temp - self.probe_temp)
            * self.thermal_expansion_coeff
        )
        gcode_delta = med_z_bed + z_adjust + thermal_comp

        self.last_raw_travel = med_travel
        self.last_trigger_z = med_trig_z
        self.last_z_bed_mach = med_z_bed
        self.last_base_z_offset = base_z_offset
        self.last_thermal_comp = thermal_comp
        self.last_gcode_delta = gcode_delta
        self.last_snr = med_snr
        self.last_spread = spread

        gcmd.respond_info(
            "TAP_AUTO_Z result: travel=%.4f mm (trig_err=%+.4f mm, "
            "spread=%.4f mm, SNR=%.1f) | base_z_offset=%.4f (saved=%.4f) | "
            "thermal_comp=%+.4f mm (%gC->%gC) | live_gcode_delta=%+.4f mm"
            % (
                med_travel, probe_err, spread, med_snr,
                base_z_offset, configured_z_offset,
                thermal_comp, self.probe_temp, target_temp,
                gcode_delta,
            )
        )

        if abs(gcode_delta) > self.max_deviation and not force:
            msg = (
                "TAP_AUTO_Z: Delta %+.4f mm exceeds max_deviation %.4f mm! "
                "Refusing auto-apply. Inspect nozzle or re-run with FORCE=1."
                % (gcode_delta, self.max_deviation)
            )
            if fail_on_error:
                raise gcmd.error(msg)
            gcmd.respond_info("WARNING: " + msg)
            return

        if apply_offset:
            self.gcode.run_script_from_command(
                "SET_GCODE_OFFSET Z=%.4f MOVE=0" % gcode_delta
            )
            gcmd.respond_info(
                "TAP_AUTO_Z: Applied live SET_GCODE_OFFSET Z=%+.4f"
                % gcode_delta
            )

        if save_offset:
            configfile = self.printer.lookup_object('configfile')
            configfile.set('probe', 'z_offset', "%.4f" % base_z_offset)
            gcmd.respond_info(
                "TAP_AUTO_Z: Staged [probe] z_offset=%.4f (without temp lift). "
                "Run SAVE_CONFIG to persist." % base_z_offset
            )


def load_config(config):
    return TapAutoZ(config)
