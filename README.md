# Voron Tap Auto-Z

**Say goodbye to the paper test and the feeler gauge. Consistent first layers, without setting the Z-offset by hand before every print.**

Voron Tap Auto-Z measures the Z-offset at the start of each print, the way a retail printer sets the first layer for you. It uses the accelerometer already on your toolhead. No extra probe, and no nozzle switch. It adds a short measurement sequence to the start of a print.

On each tap, it detects the nozzle-to-bed impact spike on your toolhead accelerometer and converts the time between impact and the Tap trigger into a live Z-offset correction.

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)
[![Klipper](https://img.shields.io/badge/Klipper-Tested%20on%200.14%2B-brightgreen.svg)](https://www.klipper3d.org/)
[![Status](https://img.shields.io/badge/Status-Early%20preview-orange.svg)](CHANGELOG.md)


![Underside of a first layer printed with Voron Tap Auto-Z: smooth, even and fully wetted against the plate](docs/images/07_first_layer_underside.jpg)

*The underside of a first layer printed with Voron Tap Auto-Z: ASA on a bare steel sheet, with no adhesive application of any kind. Even, glossy and fully adhered — layer consistency and adhesion that come from a nozzle height that is measured precisely, not guessed.*

## The Problem It Solves

[Voron Tap](https://github.com/VoronDesign/Voron-Tap) finds the bed by pressing the nozzle down until the toolhead lifts and the switch triggers. That lift is not a fixed distance. It changes with the plate, the chamber temperature, and the nozzle temperature, so a saved Z-offset can be wrong on the next print.

Voron Tap Auto-Z measures that lift at the start of each print and sets the Z-offset from the measurement. You do not edit `printer.cfg` when you change plates, and you do not keep a separate offset for each filament temperature.

Two different things are handled, and they are not the same:

- **Measured live, every print:** the trigger travel at probing temperature (150 °C or below). Plate differences and chamber/optical drift show up in this measurement.
- **Compensated, not measured:** the nozzle grows downward between the probing temperature and printing temperature. That lift is calculated from `thermal_expansion_coeff`, not measured per print. The shipped config carries `0.000279 mm/°C`, measured on a Red Lizard K1 (Dragon-style) hotend. It is hotend-specific — measure your own with the included ladder, or set it to `0.0` for no compensation.

No new setup ritual: a printer already running Tap already has a working `[probe] z_offset` in its config. That saved value stays in place as the fallback and safety line — it is not used on a successful calibration, and only takes over if a calibration is rejected. Because this is still a new solution, one dry run before your first print is a sensible precaution (and a single paper check on your main plate if you want the extra assurance) — prudent, not required.

**If a calibration is rejected, nothing is applied.** The module prints a warning to the console, clears any live offset, and the print continues on your saved `[probe] z_offset`.

A correction is only applied if it passes three gates: the passes agree within `samples_tolerance` (default 0.025 mm), the impact signal is clean (SNR at least 6.0), and the correction is within `max_deviation` (default 0.25 mm) of your saved offset. A bad measurement cannot drive the nozzle into the plate; it is refused instead.

## A First — and Why This One Works

Accelerometers have been tried for Z probing before. The best-known attempt, [adxl345-probe](https://github.com/jniebuhr/adxl345-probe), uses the ADXL345's hardware tap-detection as a nozzle probe. It is still labelled beta by its author, it needs the sensor's interrupt pins wired to a board, and a [2025 field report](https://klipper.discourse.group/t/find-z-contact-with-accelerometer/25173) on the Klipper forum describes false triggers when the mechanics do not run smoothly. The idea itself goes back to a [2022 proof-of-concept discussion](https://klipper.discourse.group/t/proof-of-concept-using-accelerometer-as-probe/4854), where the low signal-to-noise ratio of a contact spike was already flagged as the obstacle. That is the structural problem with the trigger approach: a threshold crossing is exposed to everything the machine vibrates with, and even a perfect trigger gives you an event, not a measurement — no travel value to compensate with, so plate changes, temperature and drift stay invisible.

Voron Tap Auto-Z is, to our knowledge, the first workable, released solution. It treats the accelerometer as a measuring instrument: it reads the full impact signature, anchors the result to Klipper's live trigger position on every pass, compensates the hotend's thermal growth, and applies the correction automatically at the start of every print — behind safety gates that refuse a bad measurement instead of using it.

## What Testing Has Shown

Measured results, from the plate-swap test (Test A) and the thermal ladder:

- **Plate swap, 3 prints per plate:** moving between bare spring steel and textured PEI changed the measured travel by about **0.13–0.15 mm** across re-seats. The module followed it each time, with no manual offset change.
- **First layers:** on textured PEI the deposited first layer measured uniformly about **20 µm thicker** than on bare steel, at the centre and at the corner — the nozzle references the texture peaks while the plastic fills the valleys. The module equalises the Z reference; it cannot remove that texture effect.
- **Repeatability within a run:** pass-to-pass spread of 0.003–0.005 mm.

![Test A first-layer squares: bare spring steel (B1, B2) and textured PEI (T1, T2), with centre/corner thickness in mm handwritten on each square](docs/images/06_test_a_first_layers.jpg)

*Test A first layers, printed back to back with no manual offset change between plates — bare spring steel (B) and textured PEI (T). The module compensated the ~0.13–0.15 mm travel difference on its own; the textured squares measure ~20 µm thicker because the plastic fills the texture valleys.*

Method, signal processing and full validation tables are in the [technical report](https://gist.github.com/Solaris3D/ed3dbfda74905a0e93633bd55b5b5782).

## Is This for You?

**Yes, if** you already run Voron Tap, or another nozzle-contact probe such as [Voron Boop](https://github.com/PrintersForAnts/Boop), and the accelerometer is rigidly mounted on the moving toolhead.

**Not this, if** you use Beacon, Cartographer, an inductive probe, Klicky, Euclid, or BLTouch. Those probes do not press the nozzle into the bed first, so this method cannot see the contact.

**Works with Voron Tap — including on StealthChanger toolchanger setups.** The reference printer is a StealthChanger machine, and the calibration runs per toolhead at print start.

**Tested and tuned for the BIGTREETECH EBB SB2209 CAN V1.0 (RP2040)** and its onboard ADXL345 — that is the board this was developed on. More toolhead boards are on the tuning list; if you make one and would like it tested and tuned for Voron Tap Auto-Z, we'd love to work with you — see Compatibility Reports below.

## What You Need

- Klipper 0.14 or later (0.12/0.13 compatibility shims included)
- Voron Tap, set up as `[probe]`
- An accelerometer on the moving Tap toolhead, not on the frame
- `[bed_mesh]` with `zero_reference_position` at the same spot where the calibration runs, usually the bed centre

## Install

1. Clone and run the installer:

   ```bash
   cd ~
   git clone https://github.com/Solaris3D/voron-tap-auto-z.git
   cd ~/voron-tap-auto-z
   chmod +x scripts/install.sh scripts/uninstall.sh
   ./scripts/install.sh
   ```

2. Add this to `printer.cfg`:

   ```ini
   [include tap_auto_z.cfg]
   ```

3. Keep your current negative `[probe] z_offset` — the one your printer already runs on. Do not set it to 0. It is the fallback and safety line: unused on a successful calibration, and the offset the print continues on if a calibration is rejected.

4. Set the three printer-specific values in `tap_auto_z.cfg`. Most options can stay at their defaults, except these:

   - `probe_x` / `probe_y` — the point where calibration probes. Set them to your `[bed_mesh] zero_reference_position`, so the calibration runs at the same point your bed mesh treats as zero, sized to your bed: the shipped (150, 150) is the example for a 300 mm bed — use (125, 125) for 250 mm, (175, 175) for 350 mm.
   - `accel_chip` — the exact name of your accelerometer as Klipper knows it. The default `adxl345` fails on boards where the chip has a name such as `adxl345 hotend`, and on LIS2DW boards.
   - `thermal_expansion_coeff` — hotend-specific. The shipped value was measured on one hotend; measure your own (see the calibration guide) or set `0.0`.

5. **Restart the Klipper service**, not `FIRMWARE_RESTART`. Use `sudo systemctl restart klipper`, or **Power → Services → Klipper → Restart** in Mainsail or Fluidd. A firmware restart does not reload the new Python file.

6. *(Optional)* Enable the Moonraker update manager: append the contents of [`config/moonraker_update_manager.conf`](config/moonraker_update_manager.conf) to `~/printer_data/config/moonraker.conf` (updating the `origin` URL) and restart Moonraker.

7. Add `AUTO_TAP_Z` to your print-start macro, after gantry levelling and `G28 Z`, **before** the bed mesh — or run it at your `[bed_mesh] zero_reference_position`. Running it at a different point with a mesh loaded can bias the result; the module warns if it detects this.

   ```gcode
   QUAD_GANTRY_LEVEL
   G28 Z

   {% set EXTRUDER_TEMP = printer["gcode_macro START_PRINT"].extruder_target | float %}
   AUTO_TAP_Z TARGET_TEMP={EXTRUDER_TEMP}

   BED_MESH_CALIBRATE
   M109 S{EXTRUDER_TEMP}
   ```

   This example reads the target temperature from a macro named `START_PRINT`. If yours is named differently, change that name. `TARGET_TEMP` is what turns on the thermal-expansion compensation — without it, no hotend lift is applied.

8. Before the first print, run a dry run. It measures and prints the result, and does not change the offset:

   ```gcode
   TAP_AUTO_Z_CALIBRATE
   ```

   A healthy result looks like this (real run, bare spring steel, abridged):

   ```
   TAP_AUTO_Z result: travel=0.4843 mm (spread=0.0050 mm, rejected=0, SNR=11.7) | thermal_comp=+0.0335 mm | live_gcode_delta=-0.1517 mm
   TAP_AUTO_Z: Applied live SET_GCODE_OFFSET Z=-0.1517
   ```

   Healthy means: SNR at least 6.0, spread no more than 0.025 mm, and the correction within 0.25 mm of your saved offset. Outside those gates, nothing is applied and a warning is printed instead.

## Optional: Measure Your Own `thermal_expansion_coeff`

**You do not need this.** The shipped default (`0.000279 mm/°C`, measured on a Red Lizard K1 (Dragon-style) hotend) is good enough for most users — install, calibrate, and print.

Only if you are chasing the last few microns on *your* specific hotend, an automated ladder is included: `CALIBRATE_TAP_THERMAL` runs a bracketed 150 → 200 → 250 → 300 → 150 °C sequence on bare spring steel, corrects for frame drift, fits the slope, and prints the exact `thermal_expansion_coeff` line to paste into your config. It is safety-gated (`CONFIRM=1` after a checklist) and always cools the hotend down afterwards. Full details: [docs/CALIBRATION_GUIDE.md](docs/CALIBRATION_GUIDE.md) §3.

## Tested and Tuned

| Board | Onboard Accelerometer | Status |
| :--- | :--- | :--- |
| BigTreeTech EBB SB2209 CAN V1.0 (RP2040) | ADXL345 | Tested and tuned — the reference setup |

More toolhead boards are on the tuning list — the EBB36, Nitehawk-SB, SB2040 family and the LIS2DW-based boards among them. **Board makers and sponsors: if you would like your board tested and tuned for Voron Tap Auto-Z, get in touch** — open a [Discussion](https://github.com/Solaris3D/voron-tap-auto-z/discussions). Boards supplied for tuning get measured, tuned, and listed here.

## If Something Looks Wrong

- **The new Python file did not load.** Restart the Klipper service, not `FIRMWARE_RESTART`.
- **The offset was not applied.** Read the dry-run output. A dirty nozzle, or a saved `[probe] z_offset` far from the measured travel, can stop it from applying.
- **The first layer looks rippled or over-squished in the interior, with near-nominal edges.** Check both the slicer's first-layer flow (including the outer perimeter line width) and `z_adjust` — over-extrusion and a low offset can look similar, and edges alone do not separate them.

More checks are in [docs/CALIBRATION_GUIDE.md](docs/CALIBRATION_GUIDE.md).

## For Technical Readers

The method, the signal processing, the timing, and the validation tables are in the technical report:

[Voron Tap Auto-Z Technical Report](https://gist.github.com/Solaris3D/ed3dbfda74905a0e93633bd55b5b5782)

The report's appendix carries the full configuration reference, the G-code command reference, and the extended FAQ.

The configuration options also stay in [`config/tap_auto_z.cfg`](config/tap_auto_z.cfg), commented. The three values in step 4 of Install are the ones to check.

## Compatibility Reports

If you try this, an issue with the result is useful, including a result that did not work. Please include the toolhead board and revision, the accelerometer, the Tap revision, the Klipper version, and the printer.

If you make a toolhead board, we'd love to tune for it: open an issue or a Discussion, and boards supplied for testing join the tuning list and the table above.

## Uninstall

```bash
cd ~/voron-tap-auto-z
./scripts/uninstall.sh
```

## License

Licensed under the [GNU General Public License v3.0](LICENSE), to match Klipper.
