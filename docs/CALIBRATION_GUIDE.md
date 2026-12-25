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

Nozzle-to-heatbreak expansion varies by hotend geometry (e.g., Bambu-style, Rapido, Dragon, Revo). You can measure your exact coefficient in ~10 minutes using **only Voron Tap** (`PROBE_ACCURACY`):

1. **Heat-soak your bed and chamber** (e.g., `110 °C` bed, `55 °C` chamber for 15–20 min) so frame drift is minimal, with filament **unloaded** and the nozzle wiped clean.
2. Run a bracketed `150 °C → 200 °C → 250 °C → 300 °C → 150 °C` sequence at bed center (`150, 150`), dwelling **2 minutes** at each temperature before probing:
   ```gcode
   M109 S150
   G4 P120000
   PROBE_ACCURACY SAMPLES=5
   M109 S200
   G4 P120000
   PROBE_ACCURACY SAMPLES=5
   M109 S250
   G4 P120000
   PROBE_ACCURACY SAMPLES=5
   M109 S300
   G4 P120000
   PROBE_ACCURACY SAMPLES=5
   M109 S150
   G4 P120000
   PROBE_ACCURACY SAMPLES=5
   ```
3. **Subtract linear frame drift** using the opening and closing `150 °C` medians ($z_{150,\text{start}}$ and $z_{150,\text{end}}$):
   $$\Delta z_{\text{expand}}(T) = z_{\text{med}}(T) - \left[z_{150,\text{start}} + f_T \cdot (z_{150,\text{end}} - z_{150,\text{start}})\right]$$
   where $f_T$ is the elapsed-time fraction of each measurement between the two `150 °C` anchors.
4. Fit the slope $\alpha = \Delta z_{\text{expand}} / (T - 150)$ in **mm/°C** (for example, `37.6 µm` over `150 °C` = **`0.000251 mm/°C`**) and enter it as `thermal_expansion_coeff` in `tap_auto_z.cfg`.

> **Tip:** If you prefer zero temperature modeling, simply set `thermal_expansion_coeff: 0.0` (the default in `tap_auto_z.py`).

---

## 4. Dialing In `z_adjust` vs. Slicer First-Layer Flow

Because `voron-tap-auto-z` sets `Z = 0.000` at true mechanical nozzle contact, keep these two points in mind when evaluating a single-layer test square:

1. **Check your slicer's `First layer flow ratio` first.** A high first-layer flow ratio (such as `1.20`) extrudes `+20%` surplus plastic volume (`+0.050 mm` equivalent height on a `0.25 mm` first layer). On textured PEI, surface valleys absorb part of that excess; on smooth PEI or bare steel, it creates wavy ridges and fish-scale buckling that look identical to a too-low Z-offset even when nozzle height is physically exact. Set `First layer flow ratio` to **`1.00–1.05`** while evaluating `z_adjust`.
2. **Verify edge thickness on a smooth plate.** Print a `60 × 60 mm` single-layer square (`0.25 mm` height, `1.00` first-layer flow) with `z_adjust: 0.0`. Measure the perimeter edge with calipers — it should land within `±0.01–0.02 mm` of nominal on smooth plates (`+0.02–0.04 mm` on textured PEI due to texture peak-to-valley roughness).
3. **Apply personal preference in `z_adjust`:**
   - Need slightly more squish (negative): e.g., `z_adjust: -0.020`
   - Need slightly less squish (positive): e.g., `z_adjust: +0.020`
   - Remember: `z_adjust` follows standard Klipper `SET_GCODE_OFFSET` sign conventions.
