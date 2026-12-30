# Voron Tap Auto-Z

**Achieve consistent first layers without manual Z-offset calibration after initial setup and configuration. Manual methods such as the paper test and feeler gauge are no longer required.**

**_Voron Tap Auto-Z_** automatically calibrates the Z-offset at the start of each print and applies temperature correction based on nozzle temperature. This feature enhances ease of use to match retail printer standards.

It works in conjunction with the toolhead accelerometer already included in a Tap build, requiring no additional probes, nozzle switches, or sensors. Once configured, insert a single Auto Z-Offset calibration command in the 'START_PRINT' macro for ongoing automatic calibration.

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)
[![Klipper](https://img.shields.io/badge/Klipper-Tested%20on%200.14%2B-brightgreen.svg)](https://www.klipper3d.org/)
[![Status](https://img.shields.io/badge/Status-Early%20preview-orange.svg)](CHANGELOG.md)


![Underside of a first layer printed with Voron Tap Auto-Z: smooth, even and fully wetted against the plate](docs/images/07_first_layer_underside.jpg)

*The underside of a first layer printed with **Voron Tap Auto-Z**: ASA on a bare steel sheet plate with no adhesive required. Even, glossy and fully adhered. First-layer consistency and adhesion, as you'd expect from a well-calibrated nozzle height.*

## The Problem It Solves

[Voron Tap](https://github.com/VoronDesign/Voron-Tap) performs Z-axis homing by moving the nozzle towards the print bed until the toolhead lifts and the optical switch triggers. The distance required to trigger the Opto sensor varies with plate type, heat-soak time, chamber temperature, bed temperature, and nozzle temperature, so a saved Z offset is often inaccurate for subsequent prints.

**_Voron Tap Auto-Z_** measures the lift at the start of each print and calibrates the Z-offset based on the print's (bed, nozzle and chamber) target temperature and the build surface in use. You no longer need to manually recalibrate the Z-offset when you change plates, and you don't need to maintain a separate offset for each filament or temperature profile.

Two different quality-of-life improvements:

- **Auto Z-offset calibration:** Manages different build plates, nozzle changes or replacements, toolhead reassembly/installations, OptoTap thermal drift.
  
- **Auto Temperature Compensation:** The nozzle expands between probe and print temperatures. This expansion is calculated using `thermal_expansion_coeff` and applied to each print. The default value in the configuration is `0.000279 mm/°C`, measured on a Dragon-style hotend. You can measure your own value with the `CALIBRATE_TAP_THERMAL` macro on a different hotend, though the default is a reasonable starting point. The Bambu X1C hotend calibrated coefficient value is also provided in the config file.

**No new hardware is required.** A printer already running Voron Tap will have a working `[probe] z_offset` in its configuration. This value serves as a fallback: successful calibration uses the live measurement every print, but if the live measurement is rejected, the print continues using the saved offset. As this is a new solution, we recommend a dry run before your first print and, if desired, a single paper check on your main plate for added reassurance. This is prudent but not essential.

**If calibration is rejected, no changes are applied.** A warning appears in the console, the live offset is cleared, and the print proceeds using the saved `[probe] z_offset` from printer.cfg. This fallback is only as accurate as the saved value for the installed plate; a baseline from one plate may be 0.13–0.15 mm off on another (see section: What Testing Has Shown), so seed the fallback `z_offset` based on your primary plate. Certain faults, such as unhomed axes, incompatible probe setup, or failed heat-soak, will raise an error and stop the print instead of falling back.

The **_Voron Tap Auto-Z_** correction is applied only if the measurement passes its gates: 
- the passes must agree with each other within `samples_tolerance` (default 0.025 mm), 
- the impact signal must be clean (SNR of at least 6.0), and 
- the correction must be within `max_deviation` (default 0.25 mm) of your saved offset.
If the nozzle temperature exceeds `max_probe_temp`, the run is aborted. This check cannot be overridden.

A bad measurement will not drive the nozzle into the plate; it will be rejected.

## A First — and Why It Works

**_Voron Tap Auto-Z_** is the first Klipper module to use a toolhead accelerometer for automatic Z-offset calibration on Voron Tap. Rather than attempting to probe or level the bed with the accelerometer, it uses the accelerometer as a precision measuring instrument alongside Tap's optical sensor. A detailed and elaborated mathematical model—including the full waveform, zero-phase filtering, contact timing anchored to Klipper's live trigger position, and a calibrated model of hotend thermal growth—converts each tap into a measurement. Corrections are applied automatically at the start of every print, with safety gates that reject unreliable measurements.

For Voron Tap builds with a permanently mounted toolhead accelerometer, no additional hardware, wiring, switches, or probes are needed.

## What Testing Has Shown

These results are based on the plate swap test and thermal ladder, conducted with a single reference printer (Voron 2.4, StealthChanger carriage - CNC Shuttle/PPS-GF Stealthburner backplate, BIGTREETECH EBB SB2209 CAN V1.0, Klipper v0.14+). Replicate counts and instruments are detailed in the technical report.

- **Plate swap every sample:** switching between smooth and textured build plates resulted in a shift of the anchored bed coordinate of approximately **0.13-0.15mm** across re-seats (raw travel was 0.12-0.14mm). The calibration module automatically determined and applied the Z-offset, requiring no manual intervention.
- **First layers:** On textured PEI, the first layer was on average **20 µm thicker** than on a smooth bare steel plate at both the centre and corners (centre pairs 0/+30/+30 µm, corners +20 µm each; calliper error ±0.02–0.03 mm). The nozzle references the texture peaks, and the plastic fills the valleys. The module equalises the Z reference.
- **Repeatability within a run:** pass-to-pass spread of 0.002–0.005 mm (1.6–5.4 µm across the reported runs).

![Test A first-layer squares: bare spring steel (B1, B2) and textured PEI (T1, T2), with centre/corner thickness in mm handwritten on each square](docs/images/06_test_a_first_layers.jpg)

*First layers' top surface, printed back to back with no manual offset change between plates — bare spring steel (B) and textured PEI (T). Voron Tap Auto-Z automatically compensated for the ~0.13–0.15 mm difference in anchored bed coordinate between the plates; prints from textured PEI plates measure ~20 µm thicker on average because the plastic fills the texture valleys on the build plate surface.*

![All six Test A squares from the three plate-swap cycles, seen from the back](docs/images/11_all_six_squares.jpg)

*All six squares viewed from the back show that bare steel produces a very smooth, glossy finish, whereas the PEI textured plate clearly imprinted the surface grain into the plastic.*

The [technical report](https://gist.github.com/Solaris3D/fcb72f2ca3d764cc8709303ae3ce20bd) provides details on the method, signal processing, and full validation.

<img src="docs/images/image-a9f6d751.png" width="22" alt="Ko-fi"> If you no longer need to perform manual Z-offset adjustment, you can support DavM on Ko-fi: https://ko-fi.com/davm <img src="docs/images/image-a9f6d751.png" width="22" alt="Ko-fi">

## Who is this for?

This module is intended for users who already operate [Voron Tap](https://github.com/VoronDesign/Voron-Tap), or another nozzle-contact probe such as [Voron Boop](https://github.com/PrintersForAnts/Boop), with a rigidly mounted accelerometer on the toolhead.

Non-contact probes such as Beacon, Cartographer and inductive probes are designed for fast, efficient bed meshing. **_Voron Tap Auto-Z_** does not aim to replace these tools; instead, it aims to provide automatic, precise Z-offset measurement based on the nozzle's direct contact with the bed. These functions are complementary: use the non-contact probe for speedy bed meshing, and use **_Voron Tap Auto-Z_** for accurate Z-offset.

This module is designed for Voron Tap setups, **including the [StealthChanger](https://github.com/DraftShift/StealthChanger)** toolhead. It has been hardware-tested on the StealthChanger CNC shuttle. Voron Tap Stock-rail, Boop, and printed shuttle variants share compatible architecture but have not yet been hardware-tested. 

This module was developed and tuned on the **[BIGTREETECH EBB SB2209 CAN V1.0 (RP2040)](https://github.com/bigtreetech/EBB/tree/master/EBB%20SB2209%20CAN%20(RP2040))** with its onboard ADXL345. If you are a board manufacturer interested in having the **_Voron Tap Auto-Z_** tuned and tested on your product to maximise compatibility, please contact us. See the Compatibility Reports below for more information.

## What You Need

- [Klipper](https://github.com/Klipper3d/klipper) 0.14 or later (0.12/0.13 compatibility shims included, untested on hardware)
- Voron Tap, set up as `[probe]`
- A permanent accelerometer on the moving Tap toolhead, not on the frame*
- `[bed_mesh]` with `zero_reference_position` at the same spot where the calibration runs, usually the bed centre

*_**Please note:** Voron Tap Auto-Z is currently tuned only for the BTT EBB SB2209 CAN V1.0 (RP2040) and its onboard ADXL345. Performance on other boards and accelerometer chips may be unsatisfactory._

## Install

1. Clone and run the installer:

   ```bash
   cd ~
   git clone https://github.com/Solaris3D/voron-tap-auto-z.git
   cd ~/voron-tap-auto-z
   chmod +x scripts/install.sh scripts/uninstall.sh
   ./scripts/install.sh
   ```

   The installer restarts the Klipper service when it finishes — do not run it mid-print (pass `--no-restart` to skip the restart and restart later yourself). That restart happens before the configuration below exists; the service restart in step 5 is the one that loads the module.

2. Add this to `printer.cfg`:

   ```ini
   [include vtap_auto_z.cfg]
   [include vtap_auto_z_macros.cfg]
   ```

   The first file is your settings — copied once, never overwritten by updates. The second holds the macros and is symlinked by the installer, so it refreshes together with the code on every update.

   > Upgrading from the single-file config? Your copied `vtap_auto_z.cfg` also contains the macros. Replace it with the new settings-only file (carry your tuned values across — the old `variable_probe_x` / `variable_probe_y` are now `probe_x` / `probe_y` in `[vtap_auto_z]`), delete any `[gcode_macro ...]` sections from your copy, and add the second include line above. Until then, the module warns at startup that the config is out of date.

3. Keep your current negative `[probe] z_offset` — the one your printer already runs on. Do not set it to 0. It is the fallback and safety line: a successful calibration does not depend on its accuracy, and it is the offset the print continues on if a calibration is rejected.

4. Set the three printer-specific values in `vtap_auto_z.cfg`, in the order you meet them in the file. Most options can stay at their defaults, except these:

   - `accel_chip` — the exact name of your accelerometer as Klipper knows it. The default `adxl345` fails on boards where the chip has a name such as `adxl345 hotend`, and on LIS2DW boards.
   - `probe_x` / `probe_y` — in `[vtap_auto_z]`. These set the point where the pre-print calibration probes. Set them to your `[bed_mesh] zero_reference_position`, so the calibration runs at the same point your bed mesh treats as zero, sized to your bed: the shipped (150, 150) is the example for a 300 mm bed — use (125, 125) for 250 mm, (175, 175) for 350 mm. The thermal ladder uses this same point automatically — set it once, here; it only needs its own `probe_x` / `probe_y` under `[tap_thermal_ladder]` if you ever want it to probe somewhere else.
   - `thermal_expansion_coeff` — hotend-specific. The shipped value was measured on one hotend; treat it as a starting point — for accuracy on a different hotend, measure your own (see the calibration guide) or set `0.0`.

   - `[bed_mesh] zero_reference_position` — in your own `printer.cfg`, not this file. If your `[bed_mesh]` section does not define one, add it, set to the same point as `probe_x` / `probe_y` above. Klipper has no default for it: without one, the mesh is never zeroed at any point, so a mesh loaded while calibrating biases the offset. The module warns if a mesh loaded while calibrating contributes at the calibration point — setting the position is the fix.

     ![The probe point settings: probe_x and probe_y in the vtap_auto_z section of vtap_auto_z.cfg](docs/images/12_probe_xy_variables.png)

5. **Restart the Klipper service**, not `FIRMWARE_RESTART`. Use `sudo systemctl restart klipper`, or **Power → Services → Klipper → Restart** in Mainsail or Fluidd. A firmware restart does not reload the new Python file.

6. *(Optional)* Enable the Moonraker update manager: append the contents of [`config/moonraker_update_manager.conf`](config/moonraker_update_manager.conf) to `~/printer_data/config/moonraker.conf` (updating the `origin` URL) and restart Moonraker. Updates — by Moonraker or `git pull` — refresh the extras and the macros file together; `vtap_auto_z.cfg` is never overwritten, and if it ever falls behind the code, the module warns at startup.

7. Add `AUTO_Z_OFFSET` to your print-start macro, after gantry levelling and `G28 Z`, **before** the bed mesh — or run it at your `[bed_mesh] zero_reference_position`. Running it at a different point with a mesh loaded can bias the result; the module warns if it detects this.

   ```gcode
   QUAD_GANTRY_LEVEL
   G28 Z

   {% set EXTRUDER_TEMP = printer["gcode_macro START_PRINT"].extruder_target | float %}
   AUTO_Z_OFFSET TARGET_TEMP={EXTRUDER_TEMP} SOAK=300

   BED_MESH_CALIBRATE
   M109 S{EXTRUDER_TEMP}
   ```

   Add both lines, not just `AUTO_Z_OFFSET`. The `{% set EXTRUDER_TEMP = ... %}` line defines the variable that `TARGET_TEMP={EXTRUDER_TEMP}` uses — leave it out and the macro fails to render. This example reads the target temperature from a macro named `START_PRINT`. If yours is named differently, change that name. `TARGET_TEMP` is what turns on the thermal-expansion compensation — without it, no hotend lift is applied. Your print-start macro must actually define the `extruder_target` variable holding the print temperature: if it does not, the render fails or a 0 target silently disables the compensation — define the variable, or pass `TARGET_TEMP` another way.

   The macro first heat-soaks the nozzle at the probing temperature (150 °C by default), so probing starts from a settled thermal state: 300 s by default, 600 s recommended where you can afford it. Set `soak_time` in the config to change the default — but the `SOAK=300` in the snippet above overrides the config value on every print that uses it, so change the snippet (or drop its `SOAK` parameter) if you set `soak_time`. `SOAK=0` skips the soak.

   > **Using Klipper's `[z_thermal_adjust]`?** If its temperature source is the extruder — the nozzle-growth recipe in Klipper's Load Cell documentation, or Kalico's `[z_thermal_adjust nozzle]` — do not run both compensations: remove that section, or set `thermal_expansion_coeff: 0.0` here. Nozzle growth would otherwise be corrected twice. A frame-referenced `[z_thermal_adjust]` works alongside Tap Auto-Z — re-latch its reference immediately after `AUTO_Z_OFFSET`, before the bed mesh. Do not paste the `SET_Z_THERMAL_ADJUST REF_TEMP={...}` line into the same print-start macro: a `{...}` expression is evaluated when the containing macro is rendered, before `AUTO_Z_OFFSET` runs, so it would latch the pre-soak temperature, minutes stale. Put it in its own one-line macro and call that macro after `AUTO_Z_OFFSET` — the pattern is in [`config/vtap_auto_z_macros.cfg`](config/vtap_auto_z_macros.cfg). Details: [Calibration Guide](docs/CALIBRATION_GUIDE.md) §3, "Using with Klipper's `[z_thermal_adjust]`".

8. Before the first print, run a dry run. It measures and prints the result, and does not change the offset. The bare command probes at the current XY and heat-soaks first (300 s at 150 °C by default), so home and move to the calibration point first:

   ```gcode
   G28
   G1 X150 Y150 Z10 F6000
   TAP_AUTO_Z_CALIBRATE
   ```

   (Use your own `probe_x` / `probe_y` if they differ from 150, 150.) A healthy dry run looks like this (real run, bare spring steel, abridged):

   ```
   TAP_AUTO_Z result: travel=0.4843 mm (spread=0.0050 mm, rejected=0, SNR=11.7) | thermal_comp=+0.0000 mm | live_gcode_delta=-0.1852 mm
   ```

   Note `thermal_comp=+0.0000` and the absence of an "Applied live" line: without `TARGET_TEMP` no thermal term is computed, and with `APPLY=0` (the default) nothing is applied. The same calibration at print start, with `APPLY=1 TARGET_TEMP=270`, printed `thermal_comp=+0.0335 mm` and `TAP_AUTO_Z: Applied live SET_GCODE_OFFSET Z=-0.1517`.

   Healthy means: SNR at least 6.0, spread no more than 0.025 mm, and the correction within 0.25 mm of your saved offset. Outside those gates, nothing is applied and a warning is printed instead.

## Optional: Measure Your Own `thermal_expansion_coeff`

**You may not need this.** The shipped default (`0.000279 mm/°C`, measured on a Red Lizard K1 (Dragon-style) hotend) is a reasonable starting point — but it is one hotend's value: the reference hotend's own accepted automated ladders fitted 0.000253–0.000319, and a different hotend can sit far outside that range (a Bambu X1C-format hotend on the reference printer fitted ~0.00046). On a different hotend, measuring your own is the accurate route.

**Tested hotend values** (ladder-measured on the reference printer; both ship as entries in `config/vtap_auto_z.cfg`):

| Hotend | Nozzle | `thermal_expansion_coeff` |
|---|---|---|
| Red Lizard K1 (Dragon-style, standard non-UHF) | 0.4 mm hardened-steel CHT | 0.000279 mm/°C |
| Bambu X1C format (integrated nozzle–block unit) | 0.4 mm hardened-steel CHT | 0.00046 mm/°C |

**Hotend makers: if you would like your hotend's value published here, get in touch** — open a [Discussion](https://github.com/Solaris3D/voron-tap-auto-z/discussions). Two routes: run the ladder on your own Tap printer and share the passing log, or send the hotend here to be measured on the reference printer. Either way, published values come from gated `CALIBRATE_TAP_THERMAL` runs only (all six checks passed).

Only if you are chasing the last few microns on *your* specific hotend, an automated ladder is included: `CALIBRATE_TAP_THERMAL` runs a bracketed 150 → 200 → 250 → 300 → 150 °C sequence on bare spring steel or glass, corrects for frame drift, fits the slope, and prints the fitted `thermal_expansion_coeff` line to paste into your config. It checks its own result first: the paste line is only offered when the run passes the macro's acceptance gates — a bad run prints `RESULT: DO NOT USE` with the failed checks and what to fix (see [docs/CALIBRATION_GUIDE.md](docs/CALIBRATION_GUIDE.md) §3, "Reading the result"). It is safety-gated (`CONFIRM=1` after a checklist) and afterwards cools the hotend toward `END_TEMP` (0 °C by default) and parks.

Before you run it, know what the checklist will ask you to confirm: the 300 °C step **will scorch PEI** — bare spring steel or glass only; filament unloaded and the nozzle wiped clean; the stock Tap `[probe] activate_gcode` temperature cap commented out for the run **and restored afterwards** (until it is restored, ordinary Klipper probing has no temperature protection — see the guide); extruder `max_temp` at least 305 °C; and a heat-soaked printer. The run takes roughly 25–30 minutes at the default dwell.

## Tested and Tuned

| Board | Onboard Accelerometer | Status |
| :--- | :--- | :--- |
| [BigTreeTech EBB SB2209 CAN V1.0 (RP2040)](https://github.com/bigtreetech/EBB/tree/master/EBB%20SB2209%20CAN%20(RP2040)) | ADXL345 | Tested and tuned — the reference setup |
| FYSETC H36 Combo | ADXL345 | Board in hand — tuning to follow |
| BigTreeTech EBB36 | ADXL345 | Details on request |
| BigTreeTech EBB42 | ADXL345 | Details on request |
| LDO Nitehawk-SB | ADXL345 | Details on request |
| LDO Nitehawk-36 | ADXL345 | Details on request |
| Mellow Fly SB2040 | ADXL345 | Details on request |
| Mellow Fly SHT-36 / SHT-42 | ADXL345 | Details on request |
| FYSETC SB Combo | ADXL345 | Details on request |
| Mellow Fly SHT36 V3 | LIS2DW12 | Details on request |
| Mellow Fly SB2040 V3 | LIS2DW12 | Details on request |

Other boards can be added as they are tuned. **Board makers and sponsors: if you would like your board tested and tuned for Voron Tap Auto-Z, get in touch** — open a [Discussion](https://github.com/Solaris3D/voron-tap-auto-z/discussions). Boards supplied for tuning get measured, tuned, and listed here.

## If Something Looks Wrong

- **The new Python file did not load.** Restart the Klipper service, not `FIRMWARE_RESTART`.
- **The offset was not applied.** Read the dry-run output. A dirty nozzle, or a saved `[probe] z_offset` far from the measured travel, can stop it from applying.
- **The first layer looks rippled or over-squished in the interior, with near-nominal edges.** Check both the slicer's first-layer flow (including the outer perimeter line width) and `z_adjust` — over-extrusion and a low offset can look similar, and edges alone do not separate them.

More checks are in [docs/CALIBRATION_GUIDE.md](docs/CALIBRATION_GUIDE.md).

## For Technical Readers

The method, the signal processing, the timing, and the validation tables are in the technical report:

[Voron Tap Auto-Z Technical Report](https://gist.github.com/Solaris3D/fcb72f2ca3d764cc8709303ae3ce20bd)

The full config reference and G-code command reference are in the appendix of the report.

The config options are also in [`config/vtap_auto_z.cfg`](config/vtap_auto_z.cfg), as active settings with explanatory comments. The three values to check in step 4 of Install are the ones listed there.

## Compatibility Reports

If you go down this route, a result that doesn't work is useful (i.e., a failure). Please include the toolhead board and revision, the accelerometer, the Tap revision, the Klipper version and the printer.

If you're making a toolhead board, we'd be more than happy to tune one up for you. Just open an issue or a Discussion, and we'll measure, tune, and add the boards supplied for testing to the table above.

## Uninstall

```bash
cd ~/voron-tap-auto-z
chmod +x scripts/uninstall.sh
./scripts/uninstall.sh
```

The uninstaller removes the extras and the macros file but keeps your `vtap_auto_z.cfg` settings file. For a complete removal — settings file and the clone itself included:

```bash
cd ~/voron-tap-auto-z
chmod +x scripts/uninstall.sh
./scripts/uninstall.sh --purge
cd ~
rm -rf ~/voron-tap-auto-z
```

<img src="docs/images/image-a9f6d751.png" width="22" alt="Ko-fi"> If this project has been useful on your printer, you can support DavM on Ko-fi: https://ko-fi.com/davm <img src="docs/images/image-a9f6d751.png" width="22" alt="Ko-fi">

## FAQ

### Should `[probe] z_offset` in `printer.cfg` be zeroed?

**No – keep your normal, broadly accurate negative `[probe] z_offset` (normally somewhere in the region of −0.50 to −0.70 mm).** Zeroing it presents three problems:

1. Under `FAIL_ON_ERROR=0` a rejected calibration just falls back to the saved offset (0.0 mm) which would drive the nozzle some 0.5 to 0.6 mm into the plate.
2. The required live delta would be the full tap travel (0.50 to 0.70 mm), so the `max_deviation` (0.25 mm) guard would be triggered on every print.
3. A close baseline maintains safe clearance during `G28 Z`, `QUAD_GANTRY_LEVEL` and `BED_MESH_CALIBRATE`.

Best practice is to run a dry run and paper check on the primary plate, then seed a close baseline once via `TAP_AUTO_Z_CALIBRATE APPLY=1 SAVE=1` and `SAVE_CONFIG`, using `APPLY=1` alone in `PRINT_START` thereafter. Do not seed with `FORCE=1`: the seeding run is the least-verified state the printer is ever in, and it must pass the spread and deviation guards unaided (the temperature abort cannot be forced in any case).

### How does ADXL/MCU clock lag affect deployment across other sensors or multi-MCU topologies?

On the reference setup, the speed-sweep regression could not resolve hardware clock lag on the tested same-MCU `EBB SB2209 CAN V1.0 (RP2040)`: $t_{\mathrm{lag}} = +0.089 \pm 0.575\,\mathrm{ms}$ SE. That is consistent with zero within uncertainty, yet unresolved. The table below summarises expected timing behaviour across other sensor topologies (all non-ADXL345 rows are unverified estimates). To test any sensor, run `SPEED=6` and `SPEED=8` back-to-back at a stable temperature, with `SOAK=0` if the nozzle is already soaked — each run otherwise heat-soaks for 300 s first, so this is a ten-minute test, not a thirty-second one. Compare the reported travel: if both speeds match within ~0.005 mm, the *combined* speed-dependent effect — hardware lag and velocity-dependent trigger shift together, which this test cannot separate — is bounded at ~2.5 ms, up to ~20 µm of travel at 8 mm/s. That is not negligible against the 0.025 mm spread tolerance, and it is not absorbed by the saved baseline: the module re-anchors on every run, so a repeatable bias is reproduced every print and can only be trimmed out with `z_adjust` against a physical check (Calibration Guide §2). If `SPEED=8` reads consistently shorter, lock `probe_speed: 8.0` and trim the constant once via `z_adjust` verified with a feeler check. If `SPEED=8` reads *longer* — the direction observed on textured PEI in the reference tests (+8 µm cold, +13 µm hot) — the trigger-shift term is dominating; the same `z_adjust` route applies, with the opposite sign.

**Tested and estimated accelerometer timing-lag characteristics across hardware topologies.**

| Setup / Sensor | Sample Rate | Timing / Filter Lag | Impact at 8 mm/s | Recommended Action |
| :--- | :---: | :--- | :---: | :--- |
| **Same-MCU ADXL345** *(tested: EBB SB2209 CAN V1.0 RP2040)* | 3200 Hz | Fit +0.089 ± 0.575 ms (SE; unresolved) | ≈5 µm at +1 SE; 95% CI ≈ ±58 µm | Tested on reference printer (`z_adjust: 0.0`); treat the lag as unresolved, not bounded. |
| **Cross-MCU ADXL345** *(Tap on mainboard, ADXL on toolhead — untested)* | 3200 Hz | < 0.2–0.5 ms (Klipper `clocksync` estimate) | ~2–4 µm | Expected small; a `SPEED=6` vs. `8` sweep bounds the combined effect only (see above). |
| **LIS2DW12** *(e.g., EBB2209 USB — untested estimate)* | 1600 Hz | ~0.6–1.3 ms (1–2 sample internal ODR filter) | ~5–10 µm | Run 30 s speed sweep; trim `z_adjust` if required. |
| **MPU9250 / MPU6050** *(I2C toolhead boards — untested estimate)* | 1000–4000 Hz | ~1–4 ms (depends on on-chip DLPF config) | ~8–32 µm | Lock `probe_speed: 8.0`; absorb fixed lag in `z_adjust`. |
| **Host Linux SPI (`rpi` MCU)** *(untested)* | 3200 Hz | OS scheduling jitter | Low–moderate | Monitor `spread`; prefer toolhead MCU SPI if spread > 0.015 mm. |

### Where must the accelerometer be mounted, and which probes and kinematics are supported?

The accelerometer must be rigidly mounted to the *moving* Tap carriage/toolhead (for example, an EBB SB2209, EBB36, Nitehawk-SB, or Fly SB2040 board); a sensor on the fixed X-carriage behind the Tap rail or on the printer frame cannot detect the nozzle impact deceleration pulse. Supported probes include printed Voron Tap, CNC Tap variants (ChaoticLab, Vitalii, FYSETC), Voron Boop, and any nozzle-contact probe whose switch triggers after 0.15–1.50 mm of carriage lift. Non-contact or offset probes (Beacon, Cartographer, inductive probes, Klicky, Euclid, BLTouch) are unsupported because they trigger before nozzle contact. Both Voron 2.4 (flying gantry) and Voron Trident (three-leadscrew bed) kinematics are architecturally compatible (only Voron 2.4 has been hardware-tested).

### Will probing at 8 mm/s cause wear, and what happens if the nozzle has filament ooze?

Voron Tap's contact force is governed by magnetic preload rather than stepper motor torque (stock Voron Tap specifies a probing force of approximately 500–800 g; the reference StealthChanger shuttle's breakaway force is unmeasured, though it should be around the same figure given the similar magnetic setup — its pins and bushings are preloaded with 6×3 mm N52 magnets), so once that preload is overcome the toolhead lifts smoothly on its pins and bushings; 8 mm/s produced no visible dimpling on textured-PEI or bare-steel build plates at 150 °C (6.0 mm/s remains available for softer surfaces or brass nozzles, though marginal on hot PEI at 9.5σ). Soft filament debris at 150 °C cushions impact (lowering SNR) and compresses inconsistently (increasing spread). Always retract 1–2 mm at print end and wipe the nozzle before `AUTO_Z_OFFSET`; `min_snr` and `samples_tolerance` (0.025 mm) then reject contaminated passes that scatter or weaken the signal. Debris that displaces every pass identically can pass both checks — the wipe is the real guard.

### How does `AUTO_Z_OFFSET` interact with `BED_MESH_CALIBRATE`, `SAVE=1`, cycle time, and CAN bus load?

Run `AUTO_Z_OFFSET` after `QUAD_GANTRY_LEVEL` (or `Z_TILT_ADJUST`) and `G28 Z`, either immediately before `BED_MESH_CALIBRATE` or after meshing strictly at `[bed_mesh] zero_reference_position` (where native Klipper `BED_MESH_CALIBRATE ADAPTIVE=1` guarantees `mesh_z = 0.000 mm`; legacy KAMP macros that relocate the zero reference off-centre should run `AUTO_Z_OFFSET` before meshing). Always use `APPLY=1` (never `SAVE=1`) inside `PRINT_START`, since mechanical Tap travel varies dynamically with plate and chamber temperature and `SAVE_CONFIG` restarts Klipper. The print-start cost is the heat-soak (300 s by default; 600 s recommended, `SOAK=0` skips it), one warmup tap plus five 8 mm/s passes with 5 mm retract. Accelerometer bursts run for < 1.2 s per pass during isolated slow Z-only moves, and the pure-Python EMA smoother finishes in < 20 ms on the host, operating cleanly on standard 1 Mbps CAN setups.

### What if I don't have `zero_reference_position` set in `[bed_mesh]`?

There is no default — Klipper's default is *no zero reference*, so the mesh is never zeroed at any point and every probed height applies as measured. Bed centre is not assumed. If you calibrate after meshing, the mesh height at the calibration point gets folded into your offset and then applied a second time by the mesh during the print (the module warns when an active mesh contributes more than 0.001 mm at the calibration point). Set `zero_reference_position` to your calibration point — normally bed centre, matching `probe_x` / `probe_y` in `[vtap_auto_z]` (Install step 4). That is the robust fix: running `AUTO_Z_OFFSET` before `BED_MESH_CALIBRATE` (or with the mesh cleared) only avoids folding an *existing* mesh into the calibration — a mesh probed afterwards is not guaranteed to contribute zero at the calibration point.

### Why do centre ripples appear on smooth or bare steel build plates when the perimeter thickness is correct?

Before you even touch `z_adjust`, check the slicer's `First layer flow ratio`. Profiles for deep textured-PEI build plates will often have this set at 1.15-1.20 (+15-20% excess volume; at 1.20, a +0.050 mm thickness-equivalent on a 0.25 mm layer if the extra volume had nowhere else to go). The valleys of the textured-PEI build plate take some of that excess, whereas on a flat bare steel build plate the excess polymer is forced upwards into ploughed fish scale waves which can look like you have a too low Z-offset even if your physical Z-zero is spot on. Check at `First layer flow ratio = 1.00` before you go fiddling with `z_adjust`.

### Does the slicer's build-plate selection affect the Z offset?

For the stock Voron profiles, no — select the plate so the filament profile picks the right bed temperature, and leave Z to the module. (One Klipper-based exception exists — Snapmaker's U1, below — because its profile's start G-code applies the trim itself.) OrcaSlicer's plate selection (Textured PEI Plate, Smooth High Temp Plate, and the rest) chooses the per-plate bed temperatures stored in the filament profile; the slicer core applies no plate-dependent Z offset ([OrcaSlicer PR #14030](https://github.com/OrcaSlicer/OrcaSlicer/pull/14030), closed without merging), and the stock Voron profiles contain no plate-based Z logic. Plate Z trims exist only where a start G-code template branches on the `curr_bed_type` placeholder — Bambu Lab's profiles do (a `G29.1` trim of −0.01 to −0.04 mm for textured PEI, because nozzle homing there references the texture peaks). That is the exception, not a standard feature: across all of OrcaSlicer's shipped vendor profiles, only Bambu Lab and Snapmaker apply any plate-based Z trim — Snapmaker's Klipper-based U1 passes −0.07 mm for the High Temp Plate into homing and mesh calibration ([profile source](https://github.com/OrcaSlicer/OrcaSlicer/blob/07a536bc23763bc1cf8b17f714aa0ae3cb6399dc/resources/profiles/Snapmaker/machine/Snapmaker%20U1%20(0.4%20nozzle).json)). Three things will fight the module if they leak into a Klipper setup:

- A non-zero **Z offset** in OrcaSlicer's printer settings. It is added to every exported Z coordinate, stacks on top of the calibrated offset, and is invisible to the module's `max_deviation` check. Keep it at 0.00 mm.
- Plate-conditional `SET_GCODE_OFFSET` blocks pasted into the machine start G-code (the OrcaSlicer wiki's Klipper example is one). Issued after `AUTO_Z_OFFSET`, an absolute `Z=` overwrites the calibrated offset — the example's `Z=0.0` branch for non-textured plates would silently erase it.
- A second trim in `PRINT_START`. If textured PEI still prints under-squished, that is the texture peak-to-valley bias (Test A measured a +20 µm mean first-layer excess on textured PEI), not a thickness error — the module has already measured the plate itself. If it persists, one small trim (about −0.02 mm) through the module's `z_adjust` is a reasonable first step — apply it there only, never in both places.

## Third-Party Products

Voron Tap Auto-Z is an independent open-source project by DavM. Third-party products that work with it, including the toolhead boards listed above, are not made, approved or endorsed by DavM unless stated otherwise in writing.

## License

Licensed under the [GNU General Public License v3.0](LICENSE), to match Klipper.
