# voron-tap-auto-z: Automatic Z-offset calibration for Voron Tap
# using the toolhead's onboard accelerometer (ADXL345; LIS2DW / MPU9250
# are supported by the same interface but untested on the reference setup).
#
# Copyright (C) 2026 DavM
# This file may be distributed under the terms of the GNU GPLv3 license.
#
# Symlinked to: ~/klipper/klippy/extras/vtap_auto_z.py

import logging
import math
import os

# Minimum cfg_version the shipped vtap_auto_z.cfg must declare. The
# extras and the macros now update with the repo, but the user's
# settings file is copied once and never overwritten — if it is ever
# older than the code, startup and every calibration say so loudly
# instead of letting the skew stay silent.
MIN_CFG_VERSION = 2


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
    """Pure-Python zero-phase low-pass smoother (no scipy/numpy required).

    Applies ``passes`` forward-backward iterations of a 1st-order exponential
    moving average (EMA):
        y_f[i] = y_f[i-1] + alpha * (y[i] - y_f[i-1])
        alpha = dt / (rc + dt),  rc = 1 / (2 * pi * cutoff_hz)

    Note on true bandwidth: ``passes=2`` cascades four identical 1-pole EMA
    sections (|H(f)| = |H_1(f)|^4). At fs=3200 Hz with default cutoff_hz=50.0,
    exact discrete evaluation yields an actual -3 dB corner of 20.8 Hz
    (20.76 Hz) and -12.87 dB attenuation at 50 Hz (not a 50 Hz Butterworth).

    Symmetric reflection padding is applied at both ends prior to filtering to
    suppress backward-pass endpoint ringing transients.
    """
    n = len(vals)
    if n < 4:
        return list(vals)
    dt = 1.0 / fs
    rc = 1.0 / (2.0 * math.pi * cutoff_hz)
    alpha = dt / (rc + dt)

    # Mirror-reflect endpoints (~5 time constants) to prevent ringing spikes at
    # t_filt_end from leaking backward into the impact search window.
    pad = min(n - 1, max(16, int(round(5.0 * rc * fs))))
    y0 = vals[0]
    yn = vals[-1]
    left_pad = [2.0 * y0 - vals[i] for i in range(pad, 0, -1)]
    right_pad = [2.0 * yn - vals[n - 1 - i] for i in range(1, pad + 1)]
    y = left_pad + list(vals) + right_pad
    m = len(y)

    for _ in range(passes):
        yf = [0.0] * m
        acc = y[0]
        yf[0] = acc
        for i in range(1, m):
            acc += alpha * (y[i] - acc)
            yf[i] = acc
        yb = [0.0] * m
        acc = yf[-1]
        yb[-1] = acc
        for i in range(m - 2, -1, -1):
            acc += alpha * (yf[i] - acc)
            yb[i] = acc
        y = yb
    return y[pad:pad + n]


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

        self.cfg_version = config.getint('cfg_version', 0)
        self.accel_chip_name = config.get('accel_chip', 'adxl345')
        self.probe_speed = config.getfloat('probe_speed', 8.0, above=2.0)
        self.lift_speed = config.getfloat('lift_speed', 15.0, above=1.0)
        self.retract_dist = config.getfloat('retract_dist', 5.0, minval=3.0)
        self.warmup_taps = config.getint('warmup_taps', 1, minval=0)
        self.samples = config.getint('samples', 5, minval=2)
        self.max_retries = config.getint('max_retries', 3, minval=0)
        self.samples_tolerance = config.getfloat(
            'samples_tolerance', 0.025, above=0.0
        )
        # Nominal single-pole EMA parameter (actual 4-pole -3 dB corner is
        # 20.8 Hz at fs=3200 Hz when cutoff_hz=50.0 and passes=2).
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

        # Optional linear hotend thermal expansion compensation (mm / deg C).
        # Must remain 0.0 by default in code; user-calibrated values belong in
        # vtap_auto_z.cfg / printer.cfg only.
        self.probe_temp = config.getfloat('probe_temp', 150.0, minval=0.0)
        self.max_probe_temp = config.getfloat(
            'max_probe_temp', self.probe_temp + 5.0, minval=0.0
        )
        self.probe_temp_tolerance = config.getfloat(
            'probe_temp_tolerance', 10.0, above=0.0
        )
        # Heat-soak at probe_temp before probing (seconds; 0 skips).
        # 300 s is the default; 600 s is recommended.
        self.soak_time = config.getfloat('soak_time', 300.0, minval=0.0)
        self.thermal_expansion_coeff = config.getfloat(
            'thermal_expansion_coeff', 0.0, minval=0.0
        )

        # Minimum stationary |az| (mm/s^2) expected for a properly mapped Z axis
        # (1 g = 9806.65 mm/s^2; threshold ~0.51 g catches wrong axes_map).
        self.min_gravity_accel = config.getfloat(
            'min_gravity_accel', 5000.0, minval=0.0
        )

        # Calibration point. This object reads the keys itself so they
        # are always parser-consumed: the AUTO_Z_OFFSET macro reads them
        # via configfile settings and the thermal ladder falls back to
        # them, but if a user sets ladder-specific points in
        # [tap_thermal_ladder] the ladder's fallback read is skipped --
        # without the reads here, the [vtap_auto_z] copies would trip
        # Klipper's unused-option startup error.
        self.probe_x = config.getfloat('probe_x', 150.0)
        self.probe_y = config.getfloat('probe_y', 150.0)

        # Exposed status fields for macros / UI
        self._reset_last_status()

        self.gcode.register_command(
            'TAP_AUTO_Z_CALIBRATE',
            self.cmd_TAP_AUTO_Z_CALIBRATE,
            desc="Calibrate Voron Tap Z-offset via onboard accelerometer"
        )
        self.printer.register_event_handler(
            'klippy:ready', self._check_native_thermal_adjust
        )
        self.printer.register_event_handler(
            'klippy:ready', self._check_cfg_version
        )

    def _cfg_version_message(self):
        return (
            "vtap_auto_z: vtap_auto_z.cfg is out of date (cfg_version "
            "%d; this code expects at least %d). The settings file is "
            "never overwritten by updates, so an old copy can be left "
            "behind silently. Replace it with config/vtap_auto_z.cfg "
            "from the current repo (carry your tuned values across), "
            "and make sure printer.cfg includes BOTH vtap_auto_z.cfg "
            "and vtap_auto_z_macros.cfg."
            % (self.cfg_version, MIN_CFG_VERSION)
        )

    def _check_cfg_version(self):
        if self.cfg_version >= MIN_CFG_VERSION:
            return
        msg = self._cfg_version_message()
        logging.warning(msg)
        self.gcode.respond_info("WARNING: " + msg)

    def _check_native_thermal_adjust(self):
        # Passive combined-use warning: vtap_auto_z does
        # not read, modify, or coordinate with [z_thermal_adjust]; it only
        # notes its presence once at startup. An extruder-keyed instance
        # (the docs/Load_Cell.md nozzle-growth recipe) compensates the same
        # post-probe nozzle ramp as thermal_expansion_coeff, so running
        # both double-compensates.
        if self.printer.lookup_object('z_thermal_adjust', None) is None:
            return
        msg = (
            "vtap_auto_z: [z_thermal_adjust] is configured; vtap_auto_z does "
            "not read or modify it. If it is extruder-keyed (the "
            "docs/Load_Cell.md nozzle-growth recipe), set "
            "thermal_expansion_coeff: 0.0 in [vtap_auto_z] to avoid double "
            "compensation."
        )
        logging.warning(msg)
        self.gcode.respond_info("WARNING: " + msg)

    def _reset_last_status(self):
        self.last_raw_travel = None
        self.last_trigger_z = None
        self.last_z_bed_mach = None
        self.last_base_z_offset = None
        self.last_thermal_comp = None
        self.last_gcode_delta = None
        self.last_snr = None
        self.last_spread = None
        self.last_rejected = None
        self.last_trimmed = None
        self.last_forced = None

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
            'last_rejected': self.last_rejected,
            'last_trimmed': self.last_trimmed,
            'last_forced': self.last_forced,
        }

    def _get_extruder_temp(self, toolhead, curtime):
        extruder = None
        if hasattr(toolhead, 'get_extruder'):
            try:
                extruder = toolhead.get_extruder()
            except Exception:
                extruder = None
        if extruder is None:
            extruder = self.printer.lookup_object('extruder', None)
        if extruder is None:
            return None
        try:
            st = extruder.get_status(curtime)
            if isinstance(st, dict) and 'temperature' in st:
                return float(st['temperature'])
        except Exception:
            pass
        return None

    def _prepare_probe_pass(self, mcu_probe):
        """Ensure Klipper's [probe] activate_gcode executes across v0.12-0.14+."""
        if hasattr(mcu_probe, '_probe_prepare'):
            # Klipper 0.14+: ProbeEndstopWrapper._probe_prepare() runs activate_gcode
            mcu_probe._probe_prepare()
        elif hasattr(mcu_probe, 'probe_prepare'):
            # Klipper 0.12/0.13: ProbeEndstopWrapper.probe_prepare(hmove)
            mcu_probe.probe_prepare(None)
        elif hasattr(mcu_probe, 'activate_gcode'):
            # Defensive fallback for custom probe wrappers
            mcu_probe.activate_gcode.run_gcode_from_command()

    def _finish_probe_pass(self, mcu_probe):
        """Ensure Klipper's [probe] deactivate_gcode executes across v0.12-0.14+."""
        if hasattr(mcu_probe, '_probe_finish'):
            mcu_probe._probe_finish()
        elif hasattr(mcu_probe, 'probe_finish'):
            mcu_probe.probe_finish(None)
        elif hasattr(mcu_probe, 'deactivate_gcode'):
            mcu_probe.deactivate_gcode.run_gcode_from_command()

    def _abort_or_fallback(self, gcmd, msg, fail_on_error, apply_offset):
        """Clear stale status and live Z offset on failed/aborted calibration."""
        self._reset_last_status()
        if apply_offset:
            self.gcode.run_script_from_command("SET_GCODE_OFFSET Z=0.0 MOVE=0")
            msg = msg + " Reset live SET_GCODE_OFFSET Z=0.0."
        if fail_on_error:
            raise gcmd.error(msg)
        gcmd.respond_info("WARNING: " + msg)

    def _dump_debug_csv(self, debug_path, seg_t, seg_raw, seg_lp, meta):
        try:
            with open(debug_path, 'w') as fh:
                fh.write("# voron-tap-auto-z debug waveform dump\n")
                for k in sorted(meta.keys()):
                    fh.write("# %s=%s\n" % (k, meta[k]))
                fh.write("t,az_raw,az_lp\n")
                for t, zr, zl in zip(seg_t, seg_raw, seg_lp):
                    fh.write("%.6f,%.3f,%.3f\n" % (t, zr, zl))
            return None
        except Exception as exc:
            return str(exc)

    def _analyze_capture(self, samples, t_home_start, t_tap,
                         probe_speed, max_z_accel, debug_path=None):
        if len(samples) < 100:
            return None, "Insufficient accelerometer samples (%d)" % len(samples)

        times = [s[0] for s in samples]
        az_raw = [s[3] for s in samples]

        dts = [times[i + 1] - times[i] for i in range(len(times) - 1)]
        dt_med = _median(dts)
        if dt_med <= 0.0:
            return None, "Invalid accelerometer timestamps"
        fs = 1.0 / dt_med

        # Auto-detect gravity orientation during stationary pre-move window and
        # verify Z-axis gravity magnitude to catch misconfigured axes_map.
        stat_z = [z for t, z in zip(times, az_raw) if t < (t_home_start - 0.02)]
        if len(stat_z) >= 20:
            stat_mean = _mean(stat_z)
        else:
            stat_mean = _mean(az_raw)
        if self.min_gravity_accel > 0.0 and abs(stat_mean) < self.min_gravity_accel:
            return None, (
                "Low stationary Z gravity (|az|=%.0f < %.0f mm/s^2; "
                "check [%s] axes_map)"
                % (abs(stat_mean), self.min_gravity_accel, self.accel_chip_name)
            )
        gravity_sign = 1.0 if stat_mean >= 0.0 else -1.0

        # Steady-descent window skipping Z acceleration ramp + settle margin.
        # Extend t_filt_end to t_tap + 0.075 s (within the 0.08 s post-tap
        # dwell) so backward-pass endpoints sit well past the impact window.
        t_accel = probe_speed / max(max_z_accel, 1.0)
        t_desc_start = t_home_start + t_accel + 0.08
        t_search_start = t_tap - (self.max_travel / probe_speed)
        t_search_end = t_tap - (self.min_travel / probe_speed)
        t_filt_end = t_tap + 0.075

        if t_search_start <= t_desc_start + 0.06:
            return None, "Descent window too short (increase retract_dist)"

        seg_t = []
        seg_raw = []
        seg_z = []
        for t, z in zip(times, az_raw):
            if t_desc_start <= t <= t_filt_end:
                seg_t.append(t)
                seg_raw.append(z)
                seg_z.append(z * gravity_sign)

        if len(seg_t) < 50:
            return None, "Too few descent samples (%d)" % len(seg_t)

        # Reject captures with dropped SPI/CAN packets inside the analysis window
        seg_dts = [seg_t[i + 1] - seg_t[i] for i in range(len(seg_t) - 1)]
        max_gap = max(seg_dts) if seg_dts else 0.0
        if max_gap > (3.0 * dt_med):
            return None, (
                "Accelerometer timestamp gap %.2f ms (dropped samples; "
                "median dt=%.3f ms)" % (max_gap * 1000.0, dt_med * 1000.0)
            )

        # Remove steady-descent DC mean strictly before impact search window
        base_z = [z for t, z in zip(seg_t, seg_z) if t < t_search_start]
        if len(base_z) < 30:
            return None, "Baseline descent segment too short"
        base_mean = _mean(base_z)
        seg_z_zero = [z - base_mean for z in seg_z]

        seg_lp = _zero_phase_lowpass(
            seg_z_zero, fs, cutoff_hz=self.cutoff_hz, passes=2
        )

        # Waveform dump hook, available from here on: every rejection
        # past this point can dump, and dump failures are logged rather
        # than silently discarded.
        dump_meta = {
            'fs_hz': "%.2f" % fs,
            'cutoff_hz_param': "%.2f" % self.cutoff_hz,
            't_home_start': "%.6f" % t_home_start,
            't_tap': "%.6f" % t_tap,
            't_search_start': "%.6f" % t_search_start,
            't_search_end': "%.6f" % t_search_end,
            'gravity_sign': "%.1f" % gravity_sign,
            'stat_mean_mm_s2': "%.2f" % stat_mean,
            'base_mean_mm_s2': "%.2f" % base_mean,
        }

        def _maybe_dump(status_str):
            if not debug_path:
                return
            meta = dict(dump_meta)
            meta['status'] = status_str
            err = self._dump_debug_csv(
                debug_path, seg_t, seg_raw, seg_lp, meta
            )
            if err is not None:
                logging.warning(
                    "vtap_auto_z: debug dump to %s failed: %s"
                    % (debug_path, err)
                )

        # Noise floor strictly before search window (skip 20 ms filter edge)
        noise_vals = [
            v for t, v in zip(seg_t, seg_lp)
            if (t_desc_start + 0.02) <= t < (t_search_start - 0.01)
        ]
        if len(noise_vals) < 20:
            _maybe_dump("rejected_noise_window")
            return None, "Noise reference window too short"
        noise_std = _std(noise_vals)
        if noise_std <= 1e-6:
            _maybe_dump("rejected_flat_signal")
            return None, "Flat accelerometer signal (check SPI/CAN connection)"

        # Locate peak upward deceleration strictly inside [t_search_start, t_search_end]
        search_indices = [
            i for i, t in enumerate(seg_t)
            if t_search_start <= t <= t_search_end
        ]
        if len(search_indices) < 3:
            _maybe_dump("rejected_search_window")
            return None, "Too few samples in impact search window"

        best_idx = search_indices[0]
        best_val = seg_lp[best_idx]
        for i in search_indices[1:]:
            if seg_lp[i] > best_val:
                best_val = seg_lp[i]
                best_idx = i

        best_t = seg_t[best_idx]
        snr = best_val / noise_std
        dump_meta['t_impact'] = "%.6f" % best_t
        dump_meta['noise_std_mm_s2'] = "%.2f" % noise_std
        dump_meta['peak_lp_mm_s2'] = "%.2f" % best_val
        dump_meta['snr'] = "%.2f" % snr

        # Reject window-edge clamping (peak must be a true interior local max)
        if best_idx == search_indices[0] or best_idx == search_indices[-1]:
            _maybe_dump("rejected_edge_clamped")
            return None, (
                "Impact peak clamped to search window edge "
                "(dt=%.2f ms; check min_travel/max_travel or debris)"
                % ((t_tap - best_t) * 1000.0)
            )
        if (seg_lp[best_idx] <= 0.0 or
                (seg_lp[best_idx] == seg_lp[best_idx - 1] and
                 seg_lp[best_idx] == seg_lp[best_idx + 1])):
            _maybe_dump("rejected_flat_peak")
            return None, "No distinct interior impact peak in search window"

        if snr < self.min_snr:
            _maybe_dump("rejected_low_snr")
            return None, "Low impact SNR (%.1f < %.1f)" % (snr, self.min_snr)

        _maybe_dump("accepted")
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

    def _heat_soak(self, gcmd, soak_secs):
        # Hold the nozzle at probe_temp for soak_secs of in-band time so
        # probing starts from the equilibrated thermal state the ladder
        # calibrations assume (the ladder dwells at each step temperature;
        # its dwell is its own setting, 300 s by default). Only time
        # within the soak band of probe_temp counts. A per-minute
        # countdown is reported; SOAK=0 skips the soak entirely.
        if soak_secs <= 0.0:
            return
        reactor = self.printer.get_reactor()
        # A long soak issues no new commands, so Klipper's idle_timeout
        # (default 600 s) can fire mid-soak on a console-run calibration
        # and drop the heaters. Extend it past the soak's own wall-clock
        # deadline (soak + 900 s) for the duration of the soak and
        # restore it afterwards -- the same pattern the ladder macro
        # uses. Best-effort: a failure here must never break the
        # calibration itself.
        idle_prev = None
        idle_obj = self.printer.lookup_object('idle_timeout', None)
        if idle_obj is not None:
            try:
                cur_idle = float(getattr(idle_obj, 'idle_timeout', 0.0))
                if cur_idle > 0.0 and soak_secs + 900.0 > cur_idle:
                    self.gcode.run_script_from_command(
                        "SET_IDLE_TIMEOUT TIMEOUT=%.0f"
                        % (soak_secs + 900.0))
                    idle_prev = cur_idle
            except Exception:
                idle_prev = None
        try:
            # Heat the ACTIVE extruder's heater (toolchangers may not be on
            # the literal 'extruder'); fall back to the named heater.
            heater = None
            toolhead = self.printer.lookup_object('toolhead')
            if hasattr(toolhead, 'get_extruder'):
                try:
                    extruder = toolhead.get_extruder()
                    if extruder is not None:
                        heater = extruder.get_heater()
                except Exception:
                    heater = None
            if heater is None:
                pheaters = self.printer.lookup_object('heaters')
                heater = pheaters.lookup_heater('extruder')
            # The soak band must not extend past the bed-protection abort
            # limit: a nozzle inside a wider band would complete the soak
            # and then abort on the first pass.
            band = min(self.probe_temp_tolerance,
                       self.max_probe_temp - self.probe_temp)
            if band < 0.5:
                band = 0.5
            res0 = heater.get_temp(reactor.monotonic())
            prev_target = res0[1] if isinstance(res0, tuple) else 0.0
            heater.set_temp(self.probe_temp)
            gcmd.respond_info(
                "TAP_AUTO_Z: heat-soak: holding nozzle at %.0fC for %ds "
                "before probing (600s recommended, 300s minimum; SOAK=0 skips)"
                % (self.probe_temp, soak_secs))
            # Wall-clock guard: waiting for the band plus the soak itself,
            # with generous margin, then give up loudly rather than hang.
            deadline = reactor.monotonic() + soak_secs + 900.0
            soaked = 0.0
            next_announce = soak_secs - 60.0
            was_in_band = False
            while soaked < soak_secs:
                curtime = reactor.monotonic()
                if curtime > deadline:
                    heater.set_temp(prev_target)
                    raise gcmd.error(
                        "TAP_AUTO_Z: heat-soak aborted: nozzle did not stay "
                        "within +/-%.1fC of probe_temp %.0fC (heater target "
                        "restored to %.0fC)"
                        % (band, self.probe_temp, prev_target))
                res = heater.get_temp(curtime)
                temp = res[0] if isinstance(res, tuple) else res
                in_band = (abs(temp - self.probe_temp)
                           <= band)
                if in_band:
                    if not was_in_band:
                        gcmd.respond_info(
                            "TAP_AUTO_Z: heat-soak: nozzle at probe_temp; "
                            "soak running")
                    remaining = soak_secs - soaked
                    if 0.0 < next_announce and remaining <= next_announce + 1.0:
                        gcmd.respond_info(
                            "TAP_AUTO_Z: heat-soak: %d min remaining"
                            % int(next_announce / 60.0 + 0.5))
                        next_announce -= 60.0
                    soaked += 1.0
                reactor.pause(curtime + 1.0)
                was_in_band = in_band
            gcmd.respond_info("TAP_AUTO_Z: heat-soak complete; probing")
        finally:
            if idle_prev is not None:
                try:
                    self.gcode.run_script_from_command(
                        "SET_IDLE_TIMEOUT TIMEOUT=%.0f" % idle_prev)
                except Exception:
                    pass

    def cmd_TAP_AUTO_Z_CALIBRATE(self, gcmd):
        probe_speed = gcmd.get_float('SPEED', self.probe_speed, above=2.0)
        n_samples = gcmd.get_int('SAMPLES', self.samples, minval=2)
        warmup_taps = gcmd.get_int('WARMUP', self.warmup_taps, minval=0)
        z_adjust = gcmd.get_float('Z_ADJUST', self.z_adjust)
        target_temp = gcmd.get_float('TARGET_TEMP', None, minval=0.0)
        soak_secs = gcmd.get_float('SOAK', self.soak_time, minval=0.0)
        apply_offset = gcmd.get_int('APPLY', 0) != 0
        save_offset = gcmd.get_int('SAVE', 0) != 0
        force = gcmd.get_int('FORCE', 0) != 0
        fail_on_error = gcmd.get_int('FAIL_ON_ERROR', 0) != 0
        debug_dump = gcmd.get_int('DEBUG_DUMP', 0) != 0

        for _pname, _pval in (('SPEED', probe_speed),
                              ('Z_ADJUST', z_adjust),
                              ('SOAK', soak_secs),
                              ('TARGET_TEMP', target_temp)):
            if _pval is not None and not math.isfinite(_pval):
                raise gcmd.error(
                    "TAP_AUTO_Z: %s must be a finite number" % _pname
                )

        # A new run supersedes the previous one: clear exposed status so
        # an aborted or failed run never leaves stale results queryable.
        self._reset_last_status()

        if self.cfg_version < MIN_CFG_VERSION:
            gcmd.respond_info("WARNING: " + self._cfg_version_message())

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

        self._heat_soak(gcmd, soak_secs)

        # The soak may have taken minutes; refresh the timestamp used by
        # the status reads below.
        curtime = self.printer.get_reactor().monotonic()

        # Warn if gantry leveling has not been applied or an active bed mesh
        # contributes a non-zero offset at the current XY calibration coordinate.
        qgl = self.printer.lookup_object('quad_gantry_level', None)
        if qgl is not None:
            qgl_status = qgl.get_status(curtime)
            if not qgl_status.get('applied', True):
                gcmd.respond_info(
                    "WARNING: TAP_AUTO_Z: quad_gantry_level is not applied; "
                    "gantry tilt may bias Z calibration."
                )
        ztilt = self.printer.lookup_object('z_tilt', None)
        if ztilt is not None:
            ztilt_status = ztilt.get_status(curtime)
            if not ztilt_status.get('applied', True):
                gcmd.respond_info(
                    "WARNING: TAP_AUTO_Z: z_tilt is not applied; "
                    "bed tilt may bias Z calibration."
                )

        cur_pos = toolhead.get_position()
        bed_mesh = self.printer.lookup_object('bed_mesh', None)
        if bed_mesh is not None:
            bm_status = bed_mesh.get_status(curtime)
            profile_name = bm_status.get('profile_name', '')
            if profile_name:
                mesh = (bed_mesh.get_mesh()
                        if hasattr(bed_mesh, 'get_mesh') else None)
                if mesh is not None and hasattr(mesh, 'calc_z'):
                    mesh_z = mesh.calc_z(cur_pos[0], cur_pos[1])
                    if abs(mesh_z) > 0.001:
                        gcmd.respond_info(
                            "WARNING: TAP_AUTO_Z: Active bed_mesh '%s' adds "
                            "%+.4f mm at (%.1f, %.1f); calibrate at "
                            "zero_reference_position or clear mesh first."
                            % (profile_name, mesh_z, cur_pos[0], cur_pos[1])
                        )
                else:
                    gcmd.respond_info(
                        "WARNING: TAP_AUTO_Z: Active bed_mesh '%s' is loaded; "
                        "ensure calibration is at zero_reference_position."
                        % profile_name
                    )

        z_min = kin_status['axis_minimum'][2]
        max_z_accel = getattr(kin, 'max_z_accel', None)
        if max_z_accel is None or max_z_accel <= 0.0:
            max_z_accel = 100.0
            gcmd.respond_info(
                "NOTICE: TAP_AUTO_Z: max_z_accel unavailable on kinematics; "
                "using conservative fallback %.1f mm/s^2." % max_z_accel
            )
        max_z_velocity = getattr(kin, 'max_z_velocity', None)
        if max_z_velocity is None or max_z_velocity <= 0.0:
            gcmd.respond_info(
                "NOTICE: TAP_AUTO_Z: max_z_velocity unavailable on "
                "kinematics; cannot verify probe_speed against the "
                "printer's Z velocity limit."
            )
        elif probe_speed > max_z_velocity:
            raise gcmd.error(
                "TAP_AUTO_Z: probe_speed %.1f mm/s exceeds this printer's "
                "max_z_velocity %.1f mm/s. Klipper would cap the descent "
                "while the travel calculation assumes the requested "
                "speed, silently corrupting the offset. Lower probe_speed "
                "(config or SPEED=) or raise max_z_velocity."
                % (probe_speed, max_z_velocity)
            )
        _, _, configured_z_offset = probe.get_offsets()

        mcu_probe, mcu_endstop = self._resolve_probe_endstop(probe)
        if mcu_endstop is None or not hasattr(mcu_endstop, 'home_start'):
            raise gcmd.error(
                "Could not locate compatible endstop on [probe] (%s)"
                % type(mcu_probe).__name__
            )

        # Position safely above bed before tapping
        start_z = max(self.retract_dist, min(cur_pos[2], self.retract_dist + 2.0))
        toolhead.manual_move([None, None, start_z], self.lift_speed)
        toolhead.wait_moves()

        valid_results = []
        attempts = 0
        max_attempts = n_samples + self.max_retries
        measured_probe_temp = None
        over_temp_abort = None

        # Start probe session cleanly across Klipper 0.12 / 0.13 / 0.14+
        probe_session = None
        if hasattr(probe, 'start_probe_session'):
            probe_session = probe.start_probe_session(gcmd)
        elif hasattr(mcu_probe, 'multi_probe_begin'):
            mcu_probe.multi_probe_begin()

        try:
            # Optional seating tap(s) to settle linear rail before measurement.
            # Always run [probe] activate_gcode via _prepare_probe_pass() and
            # enforce live max_probe_temp before descending to the bed.
            for _ in range(warmup_taps):
                try:
                    self._prepare_probe_pass(mcu_probe)
                    now = self.printer.get_reactor().monotonic()
                    actual_temp = self._get_extruder_temp(toolhead, now)
                    if actual_temp is None:
                        over_temp_abort = (
                            "TAP_AUTO_Z: Extruder temperature unavailable. "
                            "Aborting to protect bed."
                        )
                        break
                    if actual_temp > self.max_probe_temp:
                        over_temp_abort = (
                            "TAP_AUTO_Z: Extruder temp %.1fC exceeds "
                            "max_probe_temp %.1fC. Aborting to protect bed."
                            % (actual_temp, self.max_probe_temp)
                        )
                        break
                    pos = toolhead.get_position()
                    pos[2] = z_min
                    epos = phoming.probing_move(mcu_endstop, pos, probe_speed)
                finally:
                    self._finish_probe_pass(mcu_probe)
                toolhead.manual_move(
                    [None, None, epos[2] + self.retract_dist],
                    self.lift_speed
                )
                toolhead.wait_moves()

            while (over_temp_abort is None and
                   len(valid_results) < n_samples and
                   attempts < max_attempts):
                attempts += 1
                epos = None
                samples = []
                proxy = _TimingEndstopProxy(mcu_endstop)
                try:
                    self._prepare_probe_pass(mcu_probe)
                    now = self.printer.get_reactor().monotonic()
                    actual_temp = self._get_extruder_temp(toolhead, now)
                    if actual_temp is None:
                        over_temp_abort = (
                            "TAP_AUTO_Z: Extruder temperature unavailable. "
                            "Aborting to protect bed."
                        )
                        break
                    if actual_temp > self.max_probe_temp:
                        over_temp_abort = (
                            "TAP_AUTO_Z: Extruder temp %.1fC exceeds "
                            "max_probe_temp %.1fC. Aborting to protect bed."
                            % (actual_temp, self.max_probe_temp)
                        )
                        break
                    toolhead.wait_moves()
                    toolhead.dwell(0.10)

                    aclient = accel_chip.start_internal_client()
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
                finally:
                    self._finish_probe_pass(mcu_probe)

                if epos is not None:
                    toolhead.manual_move(
                        [None, None, epos[2] + self.retract_dist],
                        self.lift_speed
                    )
                    toolhead.wait_moves()

                if (epos is None or proxy.trigger_time is None or
                        proxy.home_start_time is None):
                    gcmd.respond_info(
                        "TAP_AUTO_Z [%d/%d]: skipped (missing trigger timestamp)"
                        % (attempts, max_attempts)
                    )
                    continue

                debug_path = (
                    "/tmp/vtap_auto_z_pass%d.csv" % attempts
                    if debug_dump else None
                )
                res, err = self._analyze_capture(
                    samples,
                    proxy.home_start_time,
                    proxy.trigger_time,
                    probe_speed,
                    max_z_accel,
                    debug_path=debug_path,
                )
                if debug_path is not None:
                    if os.path.exists(debug_path):
                        gcmd.respond_info(
                            "TAP_AUTO_Z [%d/%d]: dumped waveform to %s"
                            % (attempts, max_attempts, debug_path)
                        )
                    else:
                        gcmd.respond_info(
                            "TAP_AUTO_Z [%d/%d]: no waveform dump (pass "
                            "rejected before waveform analysis)"
                            % (attempts, max_attempts)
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
                res['probe_temp_actual'] = actual_temp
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

        if over_temp_abort is not None:
            self._abort_or_fallback(
                gcmd, over_temp_abort, fail_on_error, apply_offset
            )
            return

        rejected_count = attempts - len(valid_results)
        if len(valid_results) < max(1, (n_samples + 1) // 2):
            msg = (
                "TAP_AUTO_Z: Failed (%d/%d valid passes, %d rejected). "
                "Keeping configured z_offset=%.4f."
                % (
                    len(valid_results), n_samples, rejected_count,
                    configured_z_offset,
                )
            )
            self._abort_or_fallback(gcmd, msg, fail_on_error, apply_offset)
            return

        forced_guards = []

        travels = [r['travel_mm'] for r in valid_results]
        trig_zs = [r['trig_z'] for r in valid_results]
        z_beds = [r['z_bed_mach'] for r in valid_results]
        snrs = [r['snr'] for r in valid_results]

        med_travel = _median(travels)
        med_trig_z = _median(trig_zs)
        med_z_bed = _median(z_beds)
        med_snr = _median(snrs)
        spread = max(z_beds) - min(z_beds)
        trimmed = False

        if len(z_beds) >= 2 and spread > self.samples_tolerance:
            raw_spread = spread
            if len(z_beds) >= 5:
                ordered = sorted(
                    valid_results, key=lambda r: r['z_bed_mach']
                )[1:-1]
                z_beds_t = [r['z_bed_mach'] for r in ordered]
                travels_t = [r['travel_mm'] for r in ordered]
                trig_zs_t = [r['trig_z'] for r in ordered]
                snrs_t = [r['snr'] for r in ordered]
                spread = max(z_beds_t) - min(z_beds_t)
                med_z_bed = _median(z_beds_t)
                med_travel = _median(travels_t)
                med_trig_z = _median(trig_zs_t)
                med_snr = _median(snrs_t)
                trimmed = True
                gcmd.respond_info(
                    "TAP_AUTO_Z: Trimmed min/max outliers from %d passes "
                    "(raw spread=%.4f mm -> trimmed spread=%.4f mm)"
                    % (len(z_beds), raw_spread, spread)
                )
            if spread > self.samples_tolerance:
                if not force:
                    msg = (
                        "TAP_AUTO_Z: Spread %.4f mm exceeds tolerance %.4f mm "
                        "(rejected=%d, trimmed=%s). Check nozzle cleanliness. "
                        "Keeping configured offset."
                        % (
                            spread, self.samples_tolerance,
                            rejected_count, "yes" if trimmed else "no",
                        )
                    )
                    self._abort_or_fallback(gcmd, msg, fail_on_error, apply_offset)
                    return
                forced_guards.append("spread")

        # Thermal reference temperature comes from the RETAINED passes
        # only (the post-trim set when trimming happened): a rejected or
        # trimmed-out pass must not set the temperature that the accepted
        # z_bed values are compensated from.
        _retained = ordered if trimmed else valid_results
        _retained_temps = [r['probe_temp_actual'] for r in _retained
                           if 'probe_temp_actual' in r]
        measured_probe_temp = (_median(_retained_temps)
                               if _retained_temps else None)

        # Speed/drift delta between this fast probe trigger and G28 Z reference
        probe_err = med_trig_z - configured_z_offset

        # Effective [probe] z_offset referenced to G28 Z trigger (without temp lift)
        base_z_offset = configured_z_offset - (med_z_bed + z_adjust)

        # Thermal expansion lift using live measured extruder temperature when
        # TARGET_TEMP is provided; warn if live temp deviates from probe_temp.
        ref_temp = (
            measured_probe_temp
            if measured_probe_temp is not None else self.probe_temp
        )
        if target_temp is None:
            effective_target_temp = ref_temp
            thermal_comp = 0.0
            if self.thermal_expansion_coeff > 0.0:
                gcmd.respond_info(
                    "NOTICE: TAP_AUTO_Z: TARGET_TEMP not given; "
                    "thermal_comp is 0 despite "
                    "thermal_expansion_coeff=%.6f. Pass TARGET_TEMP "
                    "(AUTO_Z_OFFSET does) to apply thermal lift."
                    % self.thermal_expansion_coeff
                )
        else:
            effective_target_temp = target_temp
            if (measured_probe_temp is not None and
                    abs(measured_probe_temp - self.probe_temp)
                    > self.probe_temp_tolerance):
                gcmd.respond_info(
                    "WARNING: TAP_AUTO_Z: Live extruder temp %.1fC differs "
                    "from configured probe_temp %.1fC (>%.1fC); computing "
                    "thermal_comp from live %.1fC -> %.1fC."
                    % (
                        measured_probe_temp, self.probe_temp,
                        self.probe_temp_tolerance,
                        measured_probe_temp, effective_target_temp,
                    )
                )
            elif (measured_probe_temp is None and
                  self.thermal_expansion_coeff > 0.0):
                gcmd.respond_info(
                    "WARNING: TAP_AUTO_Z: Live extruder temperature "
                    "unavailable; using configured probe_temp %.1fC."
                    % self.probe_temp
                )
            thermal_comp = (
                max(0.0, effective_target_temp - ref_temp)
                * self.thermal_expansion_coeff
            )
            if (effective_target_temp > ref_temp and
                    self.thermal_expansion_coeff == 0.0):
                gcmd.respond_info(
                    "NOTICE: TAP_AUTO_Z: thermal_expansion_coeff=0.0; "
                    "no hotend thermal lift applied for %.1fC -> %.1fC."
                    % (ref_temp, effective_target_temp)
                )

        gcode_delta = med_z_bed + z_adjust + thermal_comp
        if not math.isfinite(gcode_delta):
            msg = (
                "TAP_AUTO_Z: Computed delta is not finite. "
                "Keeping configured offset."
            )
            self._abort_or_fallback(gcmd, msg, fail_on_error, apply_offset)
            return

        # Enforce max_deviation BEFORE updating self.last_* so aborted runs
        # never pollute exposed status fields or leave stale live offsets.
        if abs(gcode_delta) > self.max_deviation:
            if not force:
                msg = (
                    "TAP_AUTO_Z: Delta %+.4f mm exceeds max_deviation %.4f mm! "
                    "Refusing auto-apply (rejected=%d, trimmed=%s). "
                    "Inspect nozzle, or re-seed [probe] z_offset closer to the "
                    "dry-run value and re-run. FORCE=1 bypasses this guard "
                    "and the spread check; diagnostics only, never seeding."
                    % (
                        gcode_delta, self.max_deviation,
                        rejected_count, "yes" if trimmed else "no",
                    )
                )
                self._abort_or_fallback(gcmd, msg, fail_on_error, apply_offset)
                return
            forced_guards.append("max_deviation")

        self.last_raw_travel = med_travel
        self.last_trigger_z = med_trig_z
        self.last_z_bed_mach = med_z_bed
        self.last_base_z_offset = base_z_offset
        self.last_thermal_comp = thermal_comp
        self.last_gcode_delta = gcode_delta
        self.last_snr = med_snr
        self.last_spread = spread
        self.last_rejected = rejected_count
        self.last_trimmed = trimmed
        self.last_forced = bool(forced_guards)

        if forced_guards:
            gcmd.respond_info(
                "NOTICE: TAP_AUTO_Z: FORCE=1 bypassed guard(s): %s. "
                "The max_probe_temp bed-protection abort is never "
                "overridable."
                % ", ".join(forced_guards)
            )

        gcmd.respond_info(
            "TAP_AUTO_Z result: travel=%.4f mm (trig_err=%+.4f mm, "
            "spread=%.4f mm, rejected=%d, trimmed=%s, SNR=%.1f) | "
            "base_z_offset=%.4f (saved=%.4f) | "
            "thermal_comp=%+.4f mm (%.1fC->%.1fC) | live_gcode_delta=%+.4f mm"
            % (
                med_travel, probe_err, spread,
                rejected_count, "yes" if trimmed else "no", med_snr,
                base_z_offset, configured_z_offset,
                thermal_comp, ref_temp, effective_target_temp,
                gcode_delta,
            )
        )

        if abs(gcode_delta) > (0.75 * self.max_deviation):
            gcmd.respond_info(
                "NOTICE: TAP_AUTO_Z: Delta %+.4f mm exceeds 75%% of "
                "max_deviation (%.4f mm). Consider re-seeding [probe] z_offset "
                "near the midpoint of your build plates."
                % (gcode_delta, self.max_deviation)
            )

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
                "TAP_AUTO_Z: Staged [probe] z_offset=%.4f (thermal lift "
                "excluded; z_adjust %+.4f is included in this value). "
                "Run SAVE_CONFIG to persist." % (base_z_offset, z_adjust)
            )


def load_config(config):
    return TapAutoZ(config)
