# Calibration & Verification Guide

This guide walks you through verifying `voron-tap-auto-z` on your own printer, checking your accelerometer's timing lag (`ADXL345` / `LIS2DW` / `MPU9250`), measuring your hotend's linear thermal expansion coefficient (`thermal_expansion_coeff`), and dialing in `z_adjust`.

---

## 1. Dry-Run & Sensor Timing-Lag Verification (Zero Risk)

Before letting `voron-tap-auto-z` touch your live Z-offset, run a back-to-back speed sweep (`APPLY=0`, the default) at a stable temperature:

```gcode
SET_GCODE_OFFSET Z=0
G28
G90
G1 X150 Y150 Z10 F6000
TAP_AUTO_Z_CALIBRATE SPEED=6
TAP_AUTO_Z_CALIBRATE SPEED=8
```

*(Optionally include `TAP_AUTO_Z_CALIBRATE SPEED=4` if the chamber is cool and fans are off.)*

Check the console output for:
1. **Repeatability:** `spread` should be well under `0.015 mm` (typically `0.002–0.006 mm` on a clean nozzle).
2. **Impact SNR:** Median `SNR` should be comfortably above `10.0` (rejection floor is `6.0`).
3. **Sensor Clock / Filter Lag Check:** Because $\text{travel}_{\text{meas}}(v) = D_{\text{true}} - v \cdot t_{\text{lag}}$:
   - If `z_bed` at `SPEED=6` and `SPEED=8` agrees within `~0.005 mm`, your sensor/MCU chain has effectively zero pipeline lag.
   - If `travel` drops noticeably as speed increases (possible with higher internal DLPF settings on some `MPU9250` or `LIS2DW` boards), the lag is constant at a fixed `probe_speed`. Keep `probe_speed: 8.0` fixed and trim the small constant residual once via `z_adjust` using Step 2 below.

---

## 2. Physical Paper / Feeler Gauge Verification

Confirm that `APPLY=1` lands on true mechanical `Z = 0.000` using a caliper-measured sheet of paper (e.g., `0.09 mm`) or a `0.10 mm` feeler gauge:

```gcode
SET_GCODE_OFFSET Z=0
G28
G90
G1 X150 Y150 Z10 F6000
TAP_AUTO_Z_CALIBRATE SPEED=8 APPLY=1
G1 X150 Y150 Z0.09 F1500
```

- At `Z = 0.09 mm` (for `0.09 mm` paper), you should feel clean, firm drag.
- Stepping up `+0.01 mm` to `Z = 0.10 mm` should let the paper slide freely.
- If your `[probe] z_offset` in `printer.cfg` is more than `0.25 mm` away from actual travel and triggers the `max_deviation` safety guard, verify the dry-run numbers first, then seed `[probe] z_offset` **once** with `TAP_AUTO_Z_CALIBRATE APPLY=1 SAVE=1 FORCE=1` followed by `SAVE_CONFIG`.

---

## 3. Measuring Your Hotend's `thermal_expansion_coeff`

Apparent hotend expansion varies by hotend geometry (e.g., Bambu-style, Rapido, Dragon, Revo), so the shipped default — measured on the reference setup — may not be exact for yours. The included `CALIBRATE_TAP_THERMAL` macro (with the `tap_thermal_ladder.py` Klipper extra) measures your exact coefficient in ~30 minutes. This is optional: the shipped default is good enough for most users.

**What it does:** a bracketed `150 °C → 200 °C → 250 °C → 300 °C → 150 °C` ladder at bed centre, probing with Voron Tap's own optical switch, dwelling 5 minutes at each step. It corrects linear frame drift between the opening and closing `150 °C` anchors — $\Delta z_{\mathrm{expand}}(T) = z_{\mathrm{med}}(T) - \left[z_{150,\mathrm{start}} + f_T \cdot (z_{150,\mathrm{end}} - z_{150,\mathrm{start}})\right]$, where $f_T$ is the elapsed-time fraction of each measurement — then fits the slope $\alpha = \Delta z_{\mathrm{expand}} / (T - 150)$ in **mm/°C** by least squares, checks the result (next subsection), and prints the `thermal_expansion_coeff` line ready to paste.

**To run it:**

1. Filament **unloaded**, nozzle wiped clean, **bare spring steel or glass plate** fitted — the 300 °C step will damage PEI.
2. **`[probe] activate_gcode` must not cap the nozzle temperature.** The stock Voron Tap pattern cools the nozzle toward 150 °C before probing; left active, every step above 150 °C is measured while the nozzle cools back down, and the fit is meaningless. Comment the temperature cap out for the ladder (the ladder also checks the live nozzle temperature at each step and aborts if it is not within 10 °C of the step target). If you have just edited the config, run `FIRMWARE_RESTART` before the ladder — Klipper only loads config changes at restart, so an unrestarted edit leaves the cap active.
3. Toolhead thermally settled: heat-soak bed and chamber (e.g., `110 °C` bed, `55 °C` chamber for 15–20 min), or hold the nozzle at 150 °C for 20–30 minutes. A toolhead that is still warming up ruins the run — see "Reading the result".
4. Home (`G28`), then run `CALIBRATE_TAP_THERMAL` and read the safety checklist, then `CALIBRATE_TAP_THERMAL CONFIRM=1`. The macro always cools the hotend down and parks afterwards.

> **Tip:** If you prefer zero temperature modeling, set `thermal_expansion_coeff: 0.0` in the `[vtap_auto_z]` section of your config. The shipped config sets `0.000279`; `0.0` is only the module's fallback when the line is omitted entirely.

### Reading the result — and when to trust it

The ladder's job is to produce ONE number: your hotend's `thermal_expansion_coeff`, in **mm/°C** — how much the nozzle effectively lengthens for each degree the print temperature sits above the probing temperature. At print time the module applies `coeff × (T_print − T_probe)` as extra Z lift, so a wrong coefficient is worse than none: it shifts every first layer by that error, every print.

The macro therefore checks its own run before offering a value. Its result block prints six gates, each with the measured value and the limit:

- **Slope check** — the fitted slope must be positive; expansion lengthens the hotend, it does not shorten it.
- **R² check** — R² ≥ 0.90; the points must actually fit a line.
- **Drift check** — the opening-to-closing 150 °C drift must be ≤ 25% of the fitted 150→300 °C lift. Drift larger than that means the run mostly measured the machine warming up, not the hotend expanding.
- **Monotonicity check** — after drift correction, each hotter step must read at least as high as the one before (5 µm tolerance).
- **Step spread check** — at each step, the probes' trimmed range (single highest and lowest sample dropped, with 5+ samples) must stay within `max_step_spread` (0.025 mm in the shipped config; 0 disables the gate). A step whose probes scatter is not measuring expansion, whatever the fit says.
- **Fit sanity check** — the fit needs at least 3 distinct step temperatures (a 2-point fit has R² = 1 by construction) and a physically plausible slope (≤ 1.0 µm/°C; the reference hotend measures 0.279 µm/°C).

**If all six pass**, the macro prints `RESULT: ACCEPT` and the line to copy into `vtap_auto_z.cfg` under `[vtap_auto_z]`, exactly as printed:

```
thermal_expansion_coeff: 0.000279
```

**If any gate fails**, it prints `RESULT: DO NOT USE` with the fitted number shown as a diagnostic only. Do not paste anything; keep the shipped default (or your previously configured value) and fix the run first. The usual cause is a toolhead that was still warming up: the ladder measures through the Tap optical trigger, so it sees the whole toolhead's thermal state, not just the hotend's. Before re-running:

1. Hold the nozzle at **150 °C for 20–30 minutes** so the toolhead equilibrates at the baseline temperature.
2. Keep the bed state unchanged for the whole run — fully heat-soaked, or (with `ALLOW_COLD_BED=1`) off throughout.
3. Nozzle clean, bare spring steel or glass fitted, then re-run.

Worked examples, both real runs on the reference printer:

- **ACCEPT** — medians 0.0360 / 0.0510 / 0.0660 / 0.0810 mm, return 0.0410 mm; drift +5.0 µm against a fitted lift of 41.8 µm (12%); corrected points 0.0 / 13.9 / 27.9 / 41.8 µm. Verdict value: **0.000279 mm/°C** — this is the shipped default.
- **DO NOT USE** — slope fitted 0.000616, but R² 0.70, drift +110 µm against a fitted lift of 92 µm (119%), corrected points 0.0 / +0.2 / +90.4 / +72.7 µm (the 300 °C point reads *below* the 250 °C point). The toolhead had started stone cold and warmed throughout the run. The fitted number is an artefact; the default stays.

### Using with Klipper's `[z_thermal_adjust]`

Klipper's own `[z_thermal_adjust]` compensates Z movement as temperatures change, and it can overlap with this module's `thermal_expansion_coeff`. Mainline Klipper allows only one `[z_thermal_adjust]` section, so a printer runs it in one of two ways:

- **Keyed to the extruder** — Klipper's Load Cell documentation prescribes this for nozzle growth (`sensor_list: extruder`, a negative `temp_coeff`, around −0.00045 mm/°C in the documented example); Kalico exposes the same idea as `[z_thermal_adjust nozzle]`, with an automated `Z_THERMAL_ADJUST_CALIBRATE`. This corrects the *same* nozzle growth that `thermal_expansion_coeff` corrects. **Never run both.** Either remove the extruder-referenced `[z_thermal_adjust]` section, or set `thermal_expansion_coeff: 0.0` in `[vtap_auto_z]`. Over a 150 → 270 °C heat-up, running both double-counts roughly 30–55 µm of lift.
- **Keyed to a frame sensor** — this compensates frame expansion, a different movement, and works alongside Tap Auto-Z. Keep the sequence tight: home Z (`G28 Z`) immediately before `AUTO_Z_OFFSET`, so the frame adjustment latched at homing and the calibration describe the same thermal state. Then re-latch the reference immediately after `AUTO_Z_OFFSET` — before `BED_MESH_CALIBRATE` — with `SET_Z_THERMAL_ADJUST REF_TEMP={printer.z_thermal_adjust.temperature}`. That zeroes the frame adjustment at the thermal state the calibration just measured, so frame warming during the mesh and the print is tracked by `[z_thermal_adjust]` alone: no double count, and no uncompensated gap. (Re-latching only after the mesh would fold the drift accumulated during meshing into the new reference and leave it uncompensated.)

`vtap_auto_z.py` cannot see an active `[z_thermal_adjust]` adjustment — its deviation guard compares against the saved offset only — so this check is yours to make once, at install time.

---

## 4. Dialing In `z_adjust` vs. Slicer First-Layer Flow

Because `voron-tap-auto-z` sets `Z = 0.000` at true mechanical nozzle contact, keep these two points in mind when evaluating a single-layer test square:

1. **Check your slicer's `First layer flow ratio` first.** A high first-layer flow ratio (such as `1.20`) extrudes `+20%` surplus plastic volume (`+0.050 mm` equivalent height on a `0.25 mm` first layer). On textured PEI, surface valleys absorb part of that excess; on smooth PEI or bare steel, it creates wavy ridges and fish-scale buckling that look identical to a too-low Z-offset even when nozzle height is physically exact. Set `First layer flow ratio` to **`1.00–1.05`** while evaluating `z_adjust`.
2. **Verify edge thickness on a smooth plate.** Print a `60 × 60 mm` single-layer square (`0.25 mm` height, `1.00` first-layer flow) with `z_adjust: 0.0`. Measure the perimeter edge with calipers — it should land within `±0.01–0.02 mm` of nominal on smooth plates (`+0.02–0.04 mm` on textured PEI due to texture peak-to-valley roughness).
3. **Apply personal preference in `z_adjust`:**
   - Need slightly more squish (negative): e.g., `z_adjust: -0.020`
   - Need slightly less squish (positive): e.g., `z_adjust: +0.020`
   - Remember: `z_adjust` follows standard Klipper `SET_GCODE_OFFSET` sign conventions.
