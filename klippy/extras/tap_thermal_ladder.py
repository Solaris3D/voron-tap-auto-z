# voron-tap-auto-z: Automated bracketed hotend thermal-expansion ladder
# Measures the hotend's apparent linear thermal expansion (system-level,
# mm/deg C) for [vtap_auto_z].
#
# Copyright (C) 2026 DavM
# Distributed under the terms of the GNU GPLv3 license.
#
# Symlink to: ~/klipper/klippy/extras/tap_thermal_ladder.py

import math


def _mean(vals):
    return sum(vals) / float(len(vals))


def _std(vals, m=None):
    if len(vals) < 2:
        return 0.0
    if m is None:
        m = _mean(vals)
    return math.sqrt(sum((v - m) ** 2 for v in vals) / float(len(vals) - 1))


def _median(vals):
    s = sorted(vals)
    n = len(s)
    mid = n // 2
    if n % 2 == 1:
        return s[mid]
    return 0.5 * (s[mid - 1] + s[mid])


def _trimmed_range(vals):
    """Range after dropping the single lowest and highest values.

    Robust to one wild sample on either side (e.g. a single late optical
    trigger). With fewer than 5 samples there is nothing safe to trim,
    so the raw range is returned.
    """
    if len(vals) < 5:
        return max(vals) - min(vals)
    s = sorted(vals)
    return s[-2] - s[1]


def _ols_fit(xs, ys):
    """Pure-Python OLS linear fit returning (slope, intercept, r2, residuals)."""
    xm = _mean(xs)
    ym = _mean(ys)
    num = sum((x - xm) * (y - ym) for x, y in zip(xs, ys))
    den = sum((x - xm) ** 2 for x in xs)
    if den <= 1e-12:
        return 0.0, ym, 0.0, [0.0 for _ in ys]
    slope = num / den
    intercept = ym - slope * xm
    preds = [slope * x + intercept for x in xs]
    residuals = [y - p for y, p in zip(ys, preds)]
    ss_res = sum(r ** 2 for r in residuals)
    ss_tot = sum((y - ym) ** 2 for y in ys)
    r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 1e-12 else 1.0
    return slope, intercept, r2, residuals


def _extract_bed_z(result, z_offset):
    """Normalize Klipper 0.12 ([x,y,z]) and 0.13/0.14+ (ProbeResult) returns."""
    if hasattr(result, 'bed_z'):
        return float(result.bed_z)
    if isinstance(result, (list, tuple)) and len(result) >= 3:
        return float(result[2]) - float(z_offset)
    raise ValueError("Unsupported probe result type: %s" % type(result).__name__)


def analyze_ladder_records(records):
    """Apply linear-in-time drift correction and OLS fit to bracketed records.

    Each record is a dict: {'temp': C, 'time_s': sec, 'median': mm, ...}.
    First and last records must be the opening and closing anchor temperature.
    """
    t0 = records[0]['time_s']
    t_total = records[-1]['time_s'] - t0
    t_anchor = records[0]['temp']
    z0 = records[0]['median']
    z_end = records[-1]['median']

    drift_mm = z_end - z0
    drift_rate_mm_s = (drift_mm / t_total) if t_total > 1e-6 else 0.0

    steps = []
    dts_fit = []
    exp_um_fit = []

    for idx, r in enumerate(records):
        dt_s = r['time_s'] - t0
        base_z = z0 + drift_rate_mm_s * dt_s
        corr_um = (r['median'] - base_z) * 1000.0
        entry = {
            'index': idx + 1,
            'temp': r['temp'],
            'dt_min': dt_s / 60.0,
            'median': r['median'],
            'mean': r.get('mean', r['median']),
            'sd': r.get('sd', 0.0),
            'range': r.get('range', 0.0),
            'trimmed_range': r.get('trimmed_range', r.get('range', 0.0)),
            'samples': r.get('samples', []),
            'base_z': base_z,
            'corr_um': corr_um,
            'is_return': (idx == len(records) - 1),
        }
        steps.append(entry)
        if idx < len(records) - 1:
            dts_fit.append(r['temp'] - t_anchor)
            exp_um_fit.append(corr_um)

    slope_um_c, intercept_um, r2, residuals_um = _ols_fit(dts_fit, exp_um_fit)
    coeff_mm_c = slope_um_c / 1000.0

    return {
        't_anchor': t_anchor,
        'duration_min': t_total / 60.0,
        'drift_mm': drift_mm,
        'drift_um': drift_mm * 1000.0,
        'drift_um_per_min': (drift_rate_mm_s * 60.0) * 1000.0,
        'steps': steps,
        'slope_um_c': slope_um_c,
        'intercept_um': intercept_um,
        'r2': r2,
        'residuals_um': residuals_um,
        'coeff_mm_c': coeff_mm_c,
    }


class TapThermalLadder:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.gcode = self.printer.lookup_object('gcode')

        # Probe point: an explicit [tap_thermal_ladder] probe_x/probe_y
        # wins, otherwise the ladder uses the [vtap_auto_z] calibration
        # point — one bed-centre value for the whole project, set once,
        # so the two can never be edited inconsistently.
        self.probe_x = config.getfloat('probe_x', None)
        self.probe_y = config.getfloat('probe_y', None)
        if self.probe_x is None or self.probe_y is None:
            try:
                vtap_cfg = config.getsection('vtap_auto_z')
                if self.probe_x is None:
                    self.probe_x = vtap_cfg.getfloat('probe_x', 150.0)
                if self.probe_y is None:
                    self.probe_y = vtap_cfg.getfloat('probe_y', 150.0)
            except Exception:
                if self.probe_x is None:
                    self.probe_x = 150.0
                if self.probe_y is None:
                    self.probe_y = 150.0
        self.park_z = config.getfloat('park_z', 20.0, minval=5.0)
        self.lift_speed = config.getfloat('lift_speed', 15.0, above=1.0)
        self.retract_dist = config.getfloat('retract_dist', 2.0, minval=1.0)
        self.samples = config.getint('samples', 5, minval=3)
        self.dwell_sec = config.getfloat('dwell_sec', 300.0, minval=0.0)
        # Within-step spread gate: worst per-step trimmed range (mm) the
        # ladder tolerates before refusing the fit. 0 disables the gate.
        self.max_step_spread = config.getfloat(
            'max_step_spread', 0.025, minval=0.0)

        self.last_coeff = None
        self.last_slope_um_c = None
        self.last_drift_mm = None
        self.last_r2 = None
        self.last_verdict = None

        self.gcode.register_command(
            'TAP_THERMAL_LADDER_RUN',
            self.cmd_TAP_THERMAL_LADDER_RUN,
            desc="Run bracketed thermal-expansion ladder and compute OLS slope"
        )

    def get_status(self, eventtime):
        return {
            'last_coeff': self.last_coeff,
            'last_slope_um_c': self.last_slope_um_c,
            'last_drift_mm': self.last_drift_mm,
            'last_r2': self.last_r2,
            'last_verdict': self.last_verdict,
        }

    def _run_probe_samples(self, probe, toolhead, n_samples, probe_speed):
        """Collect n_samples individual bed-contact Z readings at current XY."""
        _, _, z_offset = probe.get_offsets()
        params = {'SAMPLES': '1'}
        if probe_speed is not None:
            params['PROBE_SPEED'] = '%.3f' % probe_speed
        single_gcmd = self.gcode.create_gcode_command("PROBE", "PROBE", params)
        z_vals = []

        if hasattr(probe, 'start_probe_session'):
            session = probe.start_probe_session(single_gcmd)
            try:
                for _ in range(n_samples):
                    session.run_probe(single_gcmd)
                    cur = toolhead.get_position()
                    toolhead.manual_move(
                        [None, None, cur[2] + self.retract_dist],
                        self.lift_speed
                    )
                    toolhead.wait_moves()
                results = session.pull_probed_results()
                z_vals = [_extract_bed_z(r, z_offset) for r in results]
            finally:
                session.end_probe_session()
        else:
            # Legacy Klipper 0.12 fallback
            mcu_probe = getattr(probe, 'mcu_probe', None)
            if hasattr(mcu_probe, 'multi_probe_begin'):
                mcu_probe.multi_probe_begin()
            try:
                for _ in range(n_samples):
                    pos = probe.run_probe(single_gcmd)
                    z_vals.append(_extract_bed_z(pos, z_offset))
                    cur = toolhead.get_position()
                    toolhead.manual_move(
                        [None, None, cur[2] + self.retract_dist],
                        self.lift_speed
                    )
                    toolhead.wait_moves()
            finally:
                if hasattr(mcu_probe, 'multi_probe_end'):
                    mcu_probe.multi_probe_end()
        return z_vals

    def _get_active_extruder(self, toolhead):
        extruder = None
        if hasattr(toolhead, 'get_extruder'):
            try:
                extruder = toolhead.get_extruder()
            except Exception:
                extruder = None
        if extruder is None:
            extruder = self.printer.lookup_object('extruder', None)
        return extruder

    def _get_extruder_temp(self, toolhead, curtime):
        extruder = self._get_active_extruder(toolhead)
        if extruder is None:
            return None
        try:
            st = extruder.get_status(curtime)
            if isinstance(st, dict) and 'temperature' in st:
                return float(st['temperature'])
        except Exception:
            pass
        return None

    def cmd_TAP_THERMAL_LADDER_RUN(self, gcmd):
        # The CALIBRATE_TAP_THERMAL macro extends idle_timeout to
        # 3600 s before calling and restores it afterwards -- but a
        # raise from this command aborts the macro before its restore
        # line runs, leaving the timeout at 3600 s. When the macro
        # passes IDLE_RESTORE, restore it here, in a finally, so the
        # configured timeout survives an aborted run as well.
        idle_restore = gcmd.get_float('IDLE_RESTORE', None, minval=0.0)
        try:
            self._run_ladder(gcmd)
        finally:
            if idle_restore is not None:
                try:
                    self.gcode.run_script_from_command(
                        "SET_IDLE_TIMEOUT TIMEOUT=%.0f" % idle_restore)
                except Exception:
                    pass

    def _run_ladder(self, gcmd):
        confirm = gcmd.get_int('CONFIRM', 0)
        if confirm != 1:
            raise gcmd.error(
                "Safety gate: re-run with CONFIRM=1 only after verifying "
                "bare spring steel or glass (NOT PEI), unloaded filament, clean nozzle, "
                "and heat-soaked bed/chamber."
            )

        samples = gcmd.get_int('SAMPLES', self.samples, minval=3)
        dwell_sec = gcmd.get_float('DWELL', self.dwell_sec, minval=0.0)
        probe_x = gcmd.get_float('X', self.probe_x)
        probe_y = gcmd.get_float('Y', self.probe_y)
        probe_speed = gcmd.get_float('PROBE_SPEED', None, above=1.0)
        end_temp = gcmd.get_float('END_TEMP', 0.0, minval=0.0, maxval=200.0)

        temps_raw = gcmd.get('TEMPS', '150,200,250,300,150')
        try:
            temps = [float(t.strip()) for t in temps_raw.split(',') if t.strip()]
        except ValueError:
            raise gcmd.error("Invalid TEMPS list: %s" % temps_raw)

        if len(temps) < 3 or abs(temps[0] - temps[-1]) > 1e-3:
            raise gcmd.error(
                "TEMPS must start and end at the same anchor temperature "
                "(e.g., 150,200,250,300,150)."
            )
        if len(set(temps[:-1])) < 3:
            raise gcmd.error(
                "TEMPS must contain at least 3 distinct step temperatures "
                "before the closing anchor (e.g., 150,200,250,300,150); "
                "a 2-point fit is exact by construction and proves nothing."
            )

        forward = temps[:-1]
        if any(b <= a for a, b in zip(forward, forward[1:])):
            raise gcmd.error(
                "TEMPS steps must be strictly ascending before the "
                "closing anchor (e.g., 150,200,250,300,150); the drift "
                "correction and monotonicity check assume acquisition "
                "in ascending temperature order."
            )

        # A new run supersedes the previous one: clear exposed status so
        # a rejected or aborted run never leaves a stale coefficient
        # queryable as if it were current.
        self.last_coeff = None
        self.last_slope_um_c = None
        self.last_drift_mm = None
        self.last_r2 = None
        self.last_verdict = None

        # Enforce extruder max_temp headroom (5 C margin against PID
        # overshoot), against the ACTIVE extruder on toolchangers.
        toolhead = self.printer.lookup_object('toolhead')
        extruder = self._get_active_extruder(toolhead)
        max_ext_temp = getattr(extruder.get_heater(), 'max_temp', 300.0)
        if max(temps) > (max_ext_temp - 5.0):
            raise gcmd.error(
                "Requested max step %.0f C is within 5 C of [extruder] "
                "max_temp (%.0f C) — PID overshoot could trigger a shutdown. "
                "Pass TEMPS=150,200,250,280,150 or verify hotend rating."
                % (max(temps), max_ext_temp)
            )

        reactor = self.printer.get_reactor()
        kin_status = toolhead.get_kinematics().get_status(reactor.monotonic())
        if ('x' not in kin_status['homed_axes']
                or 'y' not in kin_status['homed_axes']
                or 'z' not in kin_status['homed_axes']):
            raise gcmd.error("Must home XYZ (G28) before running thermal ladder.")

        probe = self.printer.lookup_object('probe')
        records = []

        gcmd.respond_info(
            "TAP_THERMAL_LADDER: Running %s C | SAMPLES=%d | DWELL=%.0fs | "
            "XY=(%.1f, %.1f)"
            % (" -> ".join("%g" % t for t in temps), samples, dwell_sec,
               probe_x, probe_y)
        )

        try:
            self.gcode.run_script_from_command(
                "G90\nG1 Z%.2f F1200\nG1 X%.2f Y%.2f F9000"
                % (self.park_z, probe_x, probe_y)
            )
            toolhead.wait_moves()

            for idx, target_c in enumerate(temps):
                tag = "return" if idx == len(temps) - 1 else "step"
                gcmd.respond_info(
                    "TAP_THERMAL_LADDER [%d/%d]: Setting nozzle -> %.0f C (%s)..."
                    % (idx + 1, len(temps), target_c, tag)
                )
                self.gcode.run_script_from_command("M109 S%.1f" % target_c)

                if dwell_sec > 0.0:
                    gcmd.respond_info(
                        "TAP_THERMAL_LADDER [%d/%d]: Dwelling %.0f s at %.0f C..."
                        % (idx + 1, len(temps), dwell_sec, target_c)
                    )
                    # Dwell in <=60 s chunks with a countdown between
                    # them, so the console never sits silent for minutes
                    # at a time (mirrors the main module's heat-soak).
                    remaining = dwell_sec
                    while remaining > 0.0:
                        chunk = min(60.0, remaining)
                        self.gcode.run_script_from_command(
                            "G4 P%d" % int(chunk * 1000.0)
                        )
                        remaining -= chunk
                        if remaining >= 60.0:
                            gcmd.respond_info(
                                "TAP_THERMAL_LADDER [%d/%d]: %.0f C dwell: "
                                "%d min remaining"
                                % (idx + 1, len(temps), target_c,
                                   int(remaining // 60.0))
                            )
                        elif remaining > 0.0:
                            gcmd.respond_info(
                                "TAP_THERMAL_LADDER [%d/%d]: %.0f C dwell: "
                                "%.0f s remaining"
                                % (idx + 1, len(temps), target_c, remaining)
                            )

                toolhead.manual_move([None, None, 10.0], self.lift_speed)
                toolhead.wait_moves()

                # Verify the nozzle is actually at the step temperature
                # before probing. A [probe] activate_gcode that caps
                # probing temperature (the stock Voron Tap pattern cools
                # toward 150 C) would otherwise measure every hot step
                # on a cooling nozzle and silently corrupt the fit.
                actual_c = self._get_extruder_temp(
                    toolhead, reactor.monotonic()
                )
                if actual_c is None or abs(actual_c - target_c) > 10.0:
                    raise gcmd.error(
                        "TAP_THERMAL_LADDER aborted at step %d/%d: nozzle "
                        "is at %s C, expected %.0f C +/-10 C. Check "
                        "[probe] activate_gcode: the stock Voron Tap "
                        "pattern caps probing temperature and must be "
                        "commented out for the ladder."
                        % (idx + 1, len(temps),
                           "an unreadable temperature"
                           if actual_c is None else "%.1f" % actual_c,
                           target_c)
                    )

                t_now = reactor.monotonic()
                z_vals = self._run_probe_samples(
                    probe, toolhead, samples, probe_speed
                )

                # Re-verify AFTER sampling. The pre-probe check cannot
                # see an activate_gcode that fires only once probing
                # starts: the stock Voron Tap cap waits at 150 C inside
                # the first probe of the step and holds the nozzle
                # there for the remaining samples, so a step can pass
                # the pre-probe check and still be measured at 150 C.
                # If the nozzle is no longer at the step temperature,
                # this step's samples were taken at the wrong
                # temperature — abort rather than fit them.
                actual_after = self._get_extruder_temp(
                    toolhead, reactor.monotonic()
                )
                if actual_after is None or abs(actual_after - target_c) > 10.0:
                    raise gcmd.error(
                        "TAP_THERMAL_LADDER aborted at step %d/%d: nozzle "
                        "is at %s C after sampling, expected %.0f C "
                        "+/-10 C — it was moved off the step temperature "
                        "DURING probing. Check [probe] activate_gcode: "
                        "the stock Voron Tap pattern caps probing "
                        "temperature (waits at 150 C inside the first "
                        "probe) and must be commented out for the ladder."
                        % (idx + 1, len(temps),
                           "an unreadable temperature"
                           if actual_after is None else "%.1f" % actual_after,
                           target_c)
                    )

                toolhead.manual_move([None, None, self.park_z], self.lift_speed)
                toolhead.wait_moves()

                med = _median(z_vals)
                avg = _mean(z_vals)
                sd = _std(z_vals, avg)
                rng = max(z_vals) - min(z_vals)
                trng = _trimmed_range(z_vals)
                records.append({
                    'temp': target_c,
                    'time_s': t_now,
                    'median': med,
                    'mean': avg,
                    'sd': sd,
                    'range': rng,
                    'trimmed_range': trng,
                    'samples': list(z_vals),
                })
                gcmd.respond_info(
                    "  [%d/%d] %.0f C: median=%.6f mm | mean=%.6f | "
                    "sd=%.6f | range=%.6f | trng=%.6f"
                    % (idx + 1, len(temps), target_c, med, avg, sd, rng, trng)
                )
        finally:
            # Always cool/restore the hotend and lift the nozzle — the
            # ladder never leaves the nozzle at a step temperature
            # (END_TEMP is capped at 200 C).
            try:
                self.gcode.run_script_from_command("M104 S%.1f" % end_temp)
                self.gcode.run_script_from_command(
                    "G90\nG1 Z%.2f F1200" % self.park_z
                )
                gcmd.respond_info(
                    "TAP_THERMAL_LADDER: Hotend safely set to %.0f C and "
                    "parked at Z=%.1f mm." % (end_temp, self.park_z)
                )
            except Exception as err:
                gcmd.respond_info(
                    "WARNING: TAP_THERMAL_LADDER: cooldown/park cleanup "
                    "failed (%s) — check the hotend state manually; it "
                    "may still be at a step temperature." % err
                )

        res = analyze_ladder_records(records)
        accepted = self._print_report(gcmd, res)
        # Status is published only after the verdict, and carries it: a
        # rejected coefficient is never queryable as if it were current.
        self.last_coeff = res['coeff_mm_c']
        self.last_slope_um_c = res['slope_um_c']
        self.last_drift_mm = res['drift_mm']
        self.last_r2 = res['r2']
        self.last_verdict = 'ACCEPT' if accepted else 'DO NOT USE'

    def _print_report(self, gcmd, res):
        gcmd.respond_info("================ TAP THERMAL LADDER RESULT ================")
        gcmd.respond_info("Raw step medians & linear-in-time drift correction:")
        for s in res['steps']:
            lbl = "%3.0f C (return)" % s['temp'] if s['is_return'] else "%3.0f C         " % s['temp']
            gcmd.respond_info(
                "  %s | t=%4.1f min | med=%.6f mm (sd=%.6f, rng=%.6f, "
                "trng=%.6f) | "
                "base=%.6f mm | corr=%5.1f um"
                % (lbl, s['dt_min'], s['median'], s['sd'], s['range'],
                   s['trimmed_range'], s['base_z'], s['corr_um'])
            )

        gcmd.respond_info(
            "Baseline drift (%.0f C open -> close): %+.4f mm (%+.1f um) "
            "over %.1f min (%+.3f um/min)"
            % (res['t_anchor'], res['drift_mm'], res['drift_um'],
               res['duration_min'], res['drift_um_per_min'])
        )
        gcmd.respond_info(
            "OLS linear fit: slope=%.4f um/C | intercept=%+.2f um | R^2=%.6f | "
            "max_resid=%.2f um"
            % (res['slope_um_c'], res['intercept_um'], res['r2'],
               max(abs(r) for r in res['residuals_um']))
        )

        # Acceptance gates
        forward_steps = [s for s in res['steps'] if not s['is_return']]
        temp_span = (
            max(s['temp'] for s in forward_steps) - res['t_anchor']
            if forward_steps else 150.0
        )
        if temp_span <= 0.0:
            temp_span = 150.0

        # (a) Positive slope
        slope_ok = res['slope_um_c'] > 0.0
        gcmd.respond_info(
            "Slope check: %s (slope %+.4f um/C; limit > 0.0)"
            % ("PASS" if slope_ok else "FAIL", res['slope_um_c'])
        )

        # (b) Linearity R^2 >= 0.90
        r2_ok = res['r2'] >= 0.90
        gcmd.respond_info(
            "R^2 check: %s (R^2=%.4f; limit >= 0.90)"
            % ("PASS" if r2_ok else "FAIL", res['r2'])
        )

        # (c) |baseline drift| <= 25% of fitted full-span lift (slope * span)
        fitted_lift_um = res['slope_um_c'] * temp_span
        if fitted_lift_um > 0.0:
            drift_pct = (abs(res['drift_um']) / fitted_lift_um) * 100.0
            drift_ok = abs(res['drift_um']) <= (0.25 * fitted_lift_um)
            gcmd.respond_info(
                "Drift check: %s (drift %+.1f um is %.1f%% of fitted lift "
                "%.1f um; limit 25%%)"
                % ("PASS" if drift_ok else "FAIL",
                   res['drift_um'], drift_pct, fitted_lift_um)
            )
        else:
            drift_ok = False
            gcmd.respond_info(
                "Drift check: FAIL (drift %+.1f um; fitted lift %.1f um <= 0; "
                "limit 25%%)"
                % (res['drift_um'], fitted_lift_um)
            )

        # (d) Monotonic non-decreasing drift-corrected ramp steps (5 um tolerance)
        min_step_um = None
        min_step_pair = (0.0, 0.0)
        for i in range(1, len(forward_steps)):
            delta_um = (
                forward_steps[i]['corr_um'] - forward_steps[i - 1]['corr_um']
            )
            if min_step_um is None or delta_um < min_step_um:
                min_step_um = delta_um
                min_step_pair = (
                    forward_steps[i - 1]['temp'],
                    forward_steps[i]['temp'],
                )
        if min_step_um is None:
            mono_ok = False
            gcmd.respond_info(
                "Monotonicity check: FAIL (insufficient steps; tolerance 5.0 um)"
            )
        else:
            mono_ok = min_step_um >= -5.0
            gcmd.respond_info(
                "Monotonicity check: %s (min step %+.1f um at %.0f->%.0f C; "
                "tolerance 5.0 um)"
                % ("PASS" if mono_ok else "FAIL",
                   min_step_um, min_step_pair[0], min_step_pair[1])
            )

        # (e) Within-step spread: worst per-step trimmed range must stay
        # within max_step_spread. Trimming makes the gate robust to a
        # single wild sample on either side; it does not catch every
        # dispersion pattern (an opposite-side pair, a tight pair, or
        # uniform smear can still pass), so a PASS here is necessary,
        # not sufficient.
        spread_skipped = False
        if self.max_step_spread > 0.0:
            worst = max(res['steps'], key=lambda s: s['trimmed_range'])
            spread_ok = worst['trimmed_range'] <= self.max_step_spread
            n_worst = len(worst.get('samples', []))
            metric = ("trimmed range" if n_worst >= 5
                      else "range (no trimming below 5 samples)")
            worst_lbl = "step %d, %.0f C%s" % (
                worst['index'], worst['temp'],
                " (return)" if worst['is_return'] else "")
            gcmd.respond_info(
                "Step spread check: %s (worst %s %.6f mm at %s, raw "
                "range %.6f mm; limit %.3f mm)"
                % ("PASS" if spread_ok else "FAIL",
                   metric, worst['trimmed_range'], worst_lbl,
                   worst['range'], self.max_step_spread)
            )
            if not spread_ok and worst.get('samples'):
                gcmd.respond_info(
                    "  Worst-step samples (mm): %s"
                    % ", ".join("%.6f" % v for v in worst['samples'])
                )
        else:
            spread_ok = True
            spread_skipped = True
            gcmd.respond_info(
                "Step spread check: SKIPPED (max_step_spread = 0 "
                "disables the gate)"
            )

        # (f) Fit sanity: the fit needs at least 3 distinct step
        # temperatures (a 2-point fit has R^2 = 1 by construction) and
        # a physically plausible slope (hotend expansion is well under
        # 1.0 um/C; the reference hotend measures 0.279 um/C).
        n_distinct = len(set(
            s['temp'] for s in res['steps'] if not s['is_return']
        ))
        fit_ok = n_distinct >= 3 and 0.0 < res['slope_um_c'] <= 1.0
        gcmd.respond_info(
            "Fit sanity check: %s (%d distinct step temperatures, "
            "limit >= 3; slope %+.4f um/C, limit <= 1.000 um/C)"
            % ("PASS" if fit_ok else "FAIL", n_distinct,
               res['slope_um_c'])
        )

        # Verdict
        accepted = (slope_ok and r2_ok and drift_ok and mono_ok
                    and spread_ok and fit_ok)
        if accepted:
            if spread_skipped:
                gcmd.respond_info(
                    "RESULT: ACCEPT — this coefficient passed the "
                    "remaining checks (spread gate disabled: within-step "
                    "dispersion was not checked)."
                )
            else:
                gcmd.respond_info(
                    "RESULT: ACCEPT — this coefficient passed all six "
                    "internal checks."
                )
            lift_270 = (270.0 - res['t_anchor']) * res['coeff_mm_c']
            gcmd.respond_info(
                "Implied lift at 270 C (vs %.0f C): %+.4f mm (%+.1f um)"
                % (res['t_anchor'], lift_270, lift_270 * 1000.0)
            )
            gcmd.respond_info("Paste into vtap_auto_z.cfg under [vtap_auto_z]:")
            gcmd.respond_info(
                "  thermal_expansion_coeff: %.6f" % res['coeff_mm_c']
            )
        else:
            gcmd.respond_info(
                "RESULT: DO NOT USE — do not paste this value."
            )
            gcmd.respond_info(
                "Fitted coefficient: %.6f mm/C (diagnostic only — not for use)"
                % res['coeff_mm_c']
            )
            gcmd.respond_info(
                "Keep the shipped default (or your previously configured value)."
            )
            gcmd.respond_info(
                "Remediation: equilibrate the toolhead at 150 C for 20-30 min "
                "before starting, keep the bed state unchanged for the whole "
                "run (bed off throughout if ALLOW_COLD_BED=1, or fully "
                "heat-soaked), ensure a clean nozzle on bare spring steel "
                "or glass, and re-run."
            )
            if not spread_ok:
                gcmd.respond_info(
                    "Step spread failure: at least one step's probes were "
                    "too dispersed even after trimming the single highest "
                    "and lowest samples — suspect repeated late optical "
                    "triggers at high temperature. Inspect the per-step "
                    "trng values above and re-run."
                )
        gcmd.respond_info("===========================================================")
        return accepted


def load_config(config):
    return TapThermalLadder(config)