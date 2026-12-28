# Calibration & Verification Guide

This guide walks you through verifying `voron-tap-auto-z` on your own printer, checking your accelerometer's timing lag (`ADXL345` / `LIS2DW` / `MPU9250` — the latter two are supported in code but untested on hardware), measuring your hotend's linear thermal expansion coefficient (`thermal_expansion_coeff`), and dialing in `z_adjust`.

---

## 1. Dry-Run & Sensor Timing-Lag Verification (Low Risk)

Before letting `voron-tap-auto-z` touch your live Z-offset, run a back-to-back speed sweep (`APPLY=0`, the default) at a stable temperature:

```gcode
SET_GCODE_OFFSET Z=0
G28
QUAD_GANTRY_LEVEL   # or Z_TILT_ADJUST on a Trident
G90
G1 X150 Y150 Z10 F6000
TAP_AUTO_Z_CALIBRATE SPEED=6 SOAK=0
TAP_AUTO_Z_CALIBRATE SPEED=8 SOAK=0
```

Each run heats the nozzle to 150 °C; `SOAK=0` above assumes it is already there and stable (otherwise each run heat-soaks for 300 s first). Never reach under a hot nozzle.

*(Optionally include `TAP_AUTO_Z_CALIBRATE SPEED=4 SOAK=0`. On the reference setup the hot 4 mm/s condition was the marginal one — the noise floor rises sharply there — so treat a poor 4 mm/s result as information about the speed, not the printer.)*

Check the console output for:
1. **Repeatability:** `spread` should be well under `0.015 mm` (typically `0.002–0.005 mm` on a clean nozzle; 1.6–5.4 µm across the reference printer's reported runs).
2. **Impact SNR:** Median `SNR` is typically well above `10.0` on the reference setup (rejection floor is `6.0`); hot textured PEI at 6 mm/s measured 9.5σ there, so treat a value under ~10 as a prompt to check the nozzle and the speed, not as a pass.
3. **Sensor Clock / Filter Lag Check:** In the reported `travel`, true detection lag and a velocity-dependent trigger shift are mixed: $\text{travel}_{\text{meas}}(v) = D_{\text{true}} + (t_{\text{lag}} + k) \cdot v$, and a two-speed sweep bounds only the sum — it cannot separate the two. (The anchored `z_bed` the module applies cancels the trigger-shift term, which is why the module's result is less sensitive to this than the raw travel suggests.)
   - If `travel` at `SPEED=6` and `SPEED=8` agrees within `~0.005 mm`, the combined speed-dependent effect is bounded at `~2.5 ms` — up to `~20 µm` at 8 mm/s. That is a bound, not zero: 20 µm is most of the `0.025 mm` spread tolerance.
   - If `travel` drops noticeably as speed increases (possible with higher internal DLPF settings on some `MPU9250` or `LIS2DW` boards), keep `probe_speed: 8.0` fixed and trim the small constant residual once via `z_adjust` using §2 below. If `travel` *rises* with speed — the direction seen on textured PEI — the trigger-shift term dominates; the same `z_adjust` route applies, with the opposite sign.

---

## 2. Physical Paper / Feeler Gauge Verification

Check that `APPLY=1` lands on the calibrated contact reference, `Z = 0.000`, using a caliper-measured sheet of paper (e.g., `0.09 mm`) or a `0.10 mm` feeler gauge. Treat this as a gross check, not micrometre ground truth: paper compresses, the method's own uncertainty is ~10–20 µm, and independent 1 µm metrology of the contact point (the paper's Test B) is still open:

```gcode
SET_GCODE_OFFSET Z=0
G28
G90
G1 X150 Y150 Z10 F6000
TAP_AUTO_Z_CALIBRATE SPEED=8 APPLY=1 SOAK=0
```

Only if the console shows the calibration was **accepted** (a `TAP_AUTO_Z result:` line, no rejection), move down for the drag check:

```gcode
G1 X150 Y150 Z0.09 F1500
```

- At `Z = 0.09 mm` (for `0.09 mm` paper), you should feel clean, firm drag.
- Stepping up `+0.01 mm` to `Z = 0.10 mm` should let the paper slide freely. (You are feeling for a step change in drag, not resolving 0.01 mm.)
- If your `[probe] z_offset` in `printer.cfg` is more than `0.25 mm` away from actual travel and triggers the `max_deviation` safety guard, do **not** reach for `FORCE=1`: the seeding run is the least-verified state the printer is ever in and must pass the spread and deviation guards unaided (`FORCE=1` also bypasses the spread check; the temperature abort can never be forced). Instead, verify the dry-run numbers, hand-edit `[probe] z_offset` closer to the dry-run `base_z_offset`, then seed **once** with `TAP_AUTO_Z_CALIBRATE APPLY=1 SAVE=1` followed by `SAVE_CONFIG`.

---

## 3. Measuring Your Hotend's `thermal_expansion_coeff`

Apparent hotend expansion varies by hotend geometry (e.g., Bambu-style, Rapido, Dragon, Revo), so the shipped default — measured on the reference setup — may not be exact for yours. The included `CALIBRATE_TAP_THERMAL` macro (with the `tap_thermal_ladder.py` Klipper extra) measures your own coefficient in ~30 minutes. This is optional: the shipped default is a reasonable starting point, but it is one hotend's value — the reference hotend's own accepted automated fits span 0.000253–0.000319 mm/°C, and a different nozzle style can sit well outside that (a Bambu-style nozzle on the reference printer fitted ~0.00046 mm/°C). For accuracy on a different hotend, measure your own or set `0.0`.

**What it does:** a bracketed `150 °C → 200 °C → 250 °C → 300 °C → 150 °C` ladder at bed centre, probing with Voron Tap's own optical switch, dwelling 5 minutes at each step. It corrects linear frame drift between the opening and closing `150 °C` anchors — $\Delta z_{\mathrm{expand}}(T) = z_{\mathrm{med}}(T) - \left[z_{150,\mathrm{start}} + f_T \cdot (z_{150,\mathrm{end}} - z_{150,\mathrm{start}})\right]$, where $f_T$ is the elapsed-time fraction of each measurement — then fits the slope $\alpha$ in **mm/°C** by least squares over the four drift-corrected ascending points (free intercept), checks the result (next subsection), and prints the `thermal_expansion_coeff` line ready to paste.

**To run it:**

1. Filament **unloaded**, nozzle wiped clean, **bare spring steel or glass plate** fitted — the 300 °C step will damage PEI. (Glass is permitted by the macro but untested; every reference ladder run used bare steel.)
2. **`[probe] activate_gcode` must not cap the nozzle temperature.** The stock Voron Tap pattern cools the nozzle toward 150 °C before probing; left active, every step above 150 °C is measured while the nozzle cools back down, and the fit is meaningless. Comment the temperature cap out for the ladder (the ladder also checks the live nozzle temperature at each step and aborts if it is not within 10 °C of the step target). If you have just edited the config, run `FIRMWARE_RESTART` before the ladder — Klipper only loads config changes at restart, so an unrestarted edit leaves the cap active. **When the ladder is done, restore the cap (uncomment it) and `FIRMWARE_RESTART` again** — until you do, ordinary Klipper probing (`G28`, QGL, mesh) runs with no temperature protection, and this module's own abort does not cover those moves.
3. Toolhead thermally settled: heat-soak the bed and chamber first (e.g., `110 °C` bed, `55 °C` chamber held for at least 30–45 minutes, temperature traces flat). The macro aborts if the bed is under 50 °C; the only alternative is a deliberately cold-bed run (bed off throughout, `ALLOW_COLD_BED=1`) with the nozzle held at 150 °C for 20–30 minutes beforehand. A toolhead or bed that is still warming up ruins the run — see "Reading the result".
4. Home and level (`G28`, then `QUAD_GANTRY_LEVEL` or `Z_TILT_ADJUST` — the macro's checklist requires both), confirm your extruder `max_temp` is at least 305 °C for the 300 °C step, then run `CALIBRATE_TAP_THERMAL` and read the safety checklist, then `CALIBRATE_TAP_THERMAL CONFIRM=1`. The macro cools the hotend toward `END_TEMP` (0 °C by default) and parks afterwards; it also clears the live Z offset at the start, so recalibrate (`AUTO_Z_OFFSET`) before printing.

> **Tip:** If you prefer zero temperature modeling, set `thermal_expansion_coeff: 0.0` in the `[vtap_auto_z]` section of your config. The shipped config sets `0.000279`; `0.0` is only the module's fallback when the line is omitted entirely.

### Reading the result — and when to trust it

The ladder's job is to produce ONE number: your hotend's `thermal_expansion_coeff`, in **mm/°C** — how much the nozzle effectively lengthens for each degree the print temperature sits above the probing temperature. At print time the module applies `coeff × (T_print − T_probe)` as extra Z lift, so a wrong coefficient is worse than none: it shifts every first layer by that error, every print.

The macro therefore checks its own run before offering a value. Its result block prints six gates, each with the measured value and the limit:

- **Slope check** — the fitted slope must be positive; expansion lengthens the hotend, it does not shorten it.
- **R² check** — R² ≥ 0.90; the points must actually fit a line.
- **Drift check** — the opening-to-closing 150 °C drift must be ≤ 25% of the fitted 150→300 °C lift. Drift larger than that means the run mostly measured the machine warming up, not the hotend expanding.
- **Monotonicity check** — after drift correction, each hotter step must read at least as high as the one before (5 µm tolerance).
- **Step spread check** — at each step, the probes' trimmed range (single highest and lowest sample dropped, with 5+ samples) must stay within `max_step_spread` (0.025 mm in the shipped config; 0 disables the gate). A step whose probes scatter is not measuring expansion, whatever the fit says.
- **Fit sanity check** — the fit needs at least 3 distinct step temperatures (a 2-point fit has R² = 1 by construction) and a physically plausible slope (≤ 1.0 µm/°C; the reference hotend's automated fits measure 0.253–0.319 µm/°C; shipped default 0.279).

**If all six pass**, the macro prints `RESULT: ACCEPT` and the line to copy into `vtap_auto_z.cfg` under `[vtap_auto_z]`, exactly as printed:

```
thermal_expansion_coeff: 0.000279
```

**If any gate fails**, it prints `RESULT: DO NOT USE` with the fitted number shown as a diagnostic only. Do not paste anything; keep the shipped default (or your previously configured value) and fix the run first. The usual cause is a toolhead that was still warming up: the ladder measures through the Tap optical trigger, so it sees the whole toolhead's thermal state, not just the hotend's. Before re-running:

1. Hold the nozzle at **150 °C for 20–30 minutes** so the toolhead equilibrates at the baseline temperature.
2. Keep the bed state unchanged for the whole run — fully heat-soaked, or (with `ALLOW_COLD_BED=1`) off throughout.
3. Nozzle clean, bare spring steel or glass fitted, then re-run.

Worked examples, both real runs on the reference printer:

- **ACCEPT** — medians 0.0360 / 0.0510 / 0.0660 / 0.0810 mm, return 0.0410 mm; drift +5.0 µm against a fitted lift of 41.8 µm (12%); corrected points 0.0 / 13.9 / 27.9 / 41.8 µm. Verdict value: **0.000279 mm/°C** — this is the shipped default. (This example is the 25 December 2026 manual ladder — `PROBE_ACCURACY`, 120 s dwells — that produced the shipped default, shown because its arithmetic is worked in full in the paper, §4.3; the macro's own runs print the six-gate block above.)
- **DO NOT USE** — slope fitted 0.000616, but R² 0.70, drift +110 µm against a fitted lift of 92 µm (119%), corrected points 0.0 / +0.2 / +90.4 / +72.7 µm (the 300 °C point reads *below* the 250 °C point). The toolhead had started stone cold and warmed throughout the run. The fitted number is an artefact; the default stays.

### Using with Klipper's `[z_thermal_adjust]`

Klipper's own `[z_thermal_adjust]` compensates Z movement as temperatures change, and it can overlap with this module's `thermal_expansion_coeff`. Mainline Klipper allows only one `[z_thermal_adjust]` section, so a printer runs it in one of two ways:

- **Keyed to the extruder** — Klipper's Load Cell documentation prescribes this for nozzle growth (`sensor_list: extruder`, a negative `temp_coeff`, around −0.00045 mm/°C in the documented example); Kalico exposes the same idea as `[z_thermal_adjust nozzle]`, with an automated `Z_THERMAL_ADJUST_CALIBRATE`. This corrects the *same* nozzle growth that `thermal_expansion_coeff` corrects. **Never run both.** Either remove the extruder-referenced `[z_thermal_adjust]` section, or set `thermal_expansion_coeff: 0.0` in `[vtap_auto_z]`. Over a 150 → 270 °C heat-up, running both double-counts roughly 30–55 µm of lift.
- **Keyed to a frame sensor** — this compensates frame expansion, a different movement, and works alongside Tap Auto-Z. Keep the sequence tight: home Z (`G28 Z`) immediately before `AUTO_Z_OFFSET`, so the frame adjustment latched at homing and the calibration describe the same thermal state. Then re-latch the reference immediately after `AUTO_Z_OFFSET` — before `BED_MESH_CALIBRATE` — and only after an *accepted* calibration. Do not paste the `SET_Z_THERMAL_ADJUST REF_TEMP={...}` line into the same print-start macro: the expression is evaluated when that macro renders, before `AUTO_Z_OFFSET` and its soak run, so it would latch the pre-soak temperature. Put it in its own one-line macro and call that after `AUTO_Z_OFFSET` (the pattern is in `config/vtap_auto_z_macros.cfg`). Done that way, the re-latch zeroes the frame adjustment at the thermal state the calibration just measured, so frame warming during the mesh and the print is tracked by `[z_thermal_adjust]` alone: no double count, and no uncompensated gap. (Re-latching only after the mesh would fold the drift accumulated during meshing into the new reference and leave it uncompensated.)

The module warns once at startup if it finds a `[z_thermal_adjust]` section (check the console after a restart), but it cannot see the live adjustment during a print — its deviation guard compares against the saved offset only — so the extruder-keyed double-count check is yours to make once, at install time.

---

## 4. Dialing In `z_adjust` vs. Slicer First-Layer Flow

Because `voron-tap-auto-z` sets `Z = 0.000` at its calibrated contact reference, keep these points in mind when evaluating a single-layer test square:

1. **Check your slicer's `First layer flow ratio` first.** A high first-layer flow ratio (such as `1.20`) extrudes `+20%` surplus plastic volume (`+0.050 mm` equivalent height on a `0.25 mm` first layer). On textured PEI, surface valleys absorb part of that excess; on smooth PEI or bare steel, it creates wavy ridges and fish-scale buckling that look identical to a too-low Z-offset even when nozzle height is physically exact. Set `First layer flow ratio` to **`1.00–1.05`** while evaluating `z_adjust`.
2. **Verify edge thickness on a smooth plate.** Print a `60 × 60 mm` single-layer square (`0.25 mm` height, `1.00` first-layer flow) with `z_adjust: 0.0`. Measure the perimeter edge with calipers — expect it near nominal on smooth plates and about `+0.01–0.02 mm` over on textured PEI (texture peak-to-valley). Read these numbers loosely: a 0.01 mm caliper's own error is ±0.02–0.03 mm, so the check catches gross errors, not 10 µm ones.
3. **Apply personal preference in `z_adjust`:**
   - Need slightly more squish (negative): e.g., `z_adjust: -0.020`
   - Need slightly less squish (positive): e.g., `z_adjust: +0.020`
   - Remember: `z_adjust` follows standard Klipper `SET_GCODE_OFFSET` sign conventions.
