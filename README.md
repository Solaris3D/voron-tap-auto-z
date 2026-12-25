# Voron Tap Auto-Z

> Zero-wiring automatic Z-offset calibration for Voron Tap using your toolhead's onboard accelerometer (ADXL345 / LIS2DW / MPU9250).

**Status: in development.** Phase 1 validation is complete; Phase 2 (thermal expansion) is in progress. The Klipper module and starter config land with v0.1.0, after Phase 2 analysis and live validation. This repo currently holds the project scaffold: install scripts, Moonraker Update Manager support, and documentation.

## The problem

Voron Tap gives you a precise, repeatable Z endstop — but knowing where the nozzle actually is relative to the bed still takes manual work. The Z-offset has to be measured (paper test, babystepping, test prints), and it changes whenever you swap a nozzle or hotend, because every nozzle sits a little differently. So you re-measure, by hand, every time.

The automated options that exist today don't fix this cleanly:

- **Manual calibration** (paper test, babystepping) is slow and imprecise, and you have to redo it after every nozzle or hotend change.
- **klipper_auto_tap** estimates the offset indirectly, stepping Z in 0.005 mm increments to measure the Tap switch's hysteresis, with per-version multipliers — an estimate, not a direct measurement of nozzle contact.
- **adxl345-probe** uses the accelerometer, but needs extra INT1/INT2 interrupt wiring to the toolhead board.
- **Tap-Automatic-Offset-Calibration** needs a continuity circuit wired to the hotend.
- **Beacon Contact, eddy-current and load-cell probes** work well, but they mean buying and fitting new hardware.

No published solution did it with the hardware already on the toolhead, in a single pass, with no extra wiring.

Two things make the error worse, and none of the methods above account for either of them:

- **The trigger is late.** Tap probes with the nozzle itself, but Klipper only learns about the contact when the optical sensor fires — and that happens after the Tap mechanism has already travelled (about 0.67 mm on this printer). So the Z position recorded at the trigger is not the nozzle's position when it first touched the bed; it's the position after the mechanism moved. The Z-offset is a correction for that delay, but it's a single static number you have to measure by hand, and it changes with every nozzle or hotend swap.
- **The nozzle grows as it heats.** The offset is measured with the nozzle at around 150 °C, but printing happens much hotter — 210 °C, 250 °C, 300 °C and beyond. The nozzle gets longer as it heats (measured +0.0325 mm from cold to 150 °C on this printer, and roughly another 0.04–0.07 mm from 150 °C to 300 °C), so by the time you're actually printing, the nozzle sits closer to the bed than the offset assumes. None of the methods above factor this in, so the first layer is laid down with an offset that was true at 150 °C and wrong at print temperature.

## The solution

Use the accelerometer that's already on your toolhead. When the nozzle touches the bed during a probe, the Z deceleration pulse shows up in the accelerometer data — that's the exact instant of contact (`t_impact`). Tap's optical switch gives the exact trigger time (`t_tap`). The distance the Tap mechanism travelled between those two instants is your Z-offset:

```
tap_travel = v_z × (t_tap − t_impact)
z_offset   = −v_z × (t_tap − t_impact)
```

- **Zero wiring, zero new hardware** — it uses the ADXL345 (or LIS2DW / MPU9250 / ICM20948) already on the toolhead, and the Tap switch you already have.
- **Single pass** — one probe gives the offset directly, not an estimate from stepped increments.
- **Automatic** — it runs before every print (`PRINT_START`), so a nozzle or hotend swap is handled without you touching anything.
- **Validated** — against a calibrated Tap offset of −0.672 mm, the method measured −0.6714 mm: 0.6 µm off. A <50 Hz zero-phase low-pass filter isolates the contact pulse from stepper and fan noise; probe speed 8 mm/s.
- **Temperature-aware** — the method measures the contact itself rather than assuming a fixed offset, and Phase 2 measures the nozzle's thermal growth so the offset can be corrected for the actual print temperature instead of the 150 °C value.
- **Safe** — the module checks the measurement (signal strength, physical travel bounds, repeatability) and falls back to your saved Z-offset on failure. It never silently applies a bad measurement.

## Compatibility

- Voron Tap (and Tap toolchangers)
- Accelerometers: ADXL345, LIS2DW, MPU9250, ICM20948 — all expose Klipper's `start_internal_client()` timestamped sample interface, so the module works across toolhead boards with no extra code (just set `accel_chip` in config).
- Klipper 0.14.0

## Install

### Moonraker Update Manager (recommended)

Add to `moonraker.conf`:

```ini
[update_manager tap_auto_z]
type: git_repo
path: ~/voron-tap-auto-z
origin: https://github.com/Solaris3D/voron-tap-auto-z.git
managed_services: klipper
primary_branch: main
install_script: scripts/install.sh
```

Then run the install script, or install via Mainsail/Fluidd's Update Manager.

### Manual install

```bash
cd ~
git clone https://github.com/Solaris3D/voron-tap-auto-z.git
cd voron-tap-auto-z
bash scripts/install.sh
```

The install script symlinks `klippy/extras/tap_auto_z.py` into `~/klipper/klippy/extras/` and registers the Update Manager block above if it is not already present. Restart Klipper afterwards.

To remove: `bash scripts/uninstall.sh` (removes the symlink and the Update Manager block).

## Safety checks (mandatory first time)

1. Dry-run first — verify the measurement (SNR and spread) before applying anything.
2. `G0 Z0.25` visual gap check — confirm the gap looks right before ever enabling `APPLY=1` in `PRINT_START`.
3. The module falls back to your saved Z-offset on failure; it never silently applies a bad measurement.

## PRINT_START guide

Coming with v0.1.0 — the wrapper macro and integration sequence land with the finalized module after Phase 2.

## License

GNU General Public License v3.0 — see [LICENSE](LICENSE). Klipper is GPLv3, and a `klippy/extras` module is a derivative work, so this project is GPLv3 too.
