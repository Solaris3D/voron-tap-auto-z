# Voron Tap Auto-Z

> Zero-wiring automatic Z-offset calibration for Voron Tap using your toolhead's onboard accelerometer (ADXL345 / LIS2DW / MPU9250).

**Status: in development.** Phase 1 validation is complete; Phase 2 (thermal expansion) is in progress. The Klipper module and starter config land with v0.1.0, after Phase 2 analysis and live validation. This repo currently holds the project scaffold: install scripts, Moonraker Update Manager support, and documentation.

## How it works

During a probe, the toolhead accelerometer detects the instant the nozzle first contacts the bed (`t_impact`) from the Z deceleration pulse. Klipper's Tap optical switch gives the exact trigger time (`t_tap`). Tap travel is:

```
tap_travel = v_z × (t_tap − t_impact)
z_offset   = −v_z × (t_tap − t_impact)
```

No extra hardware, no extra wiring — it uses the accelerometer already on the toolhead, and runs automatically before every print (`PRINT_START`), including re-measuring after nozzle or hotend swaps.

Development validation against a calibrated Tap offset of −0.672 mm measured −0.6714 mm — 0.6 µm off. A <50 Hz zero-phase low-pass filter isolates the contact pulse from stepper and fan noise; probe speed 8 mm/s.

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
