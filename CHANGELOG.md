# Changelog

All notable changes to **voron-tap-auto-z** are documented in this file.

## [0.1] - 2026-12-25

> Renumbered from 1.0.0 to 0.1 on 2026-12-25. This is an early preview, not a stable 1.0: the accompanying research paper is under peer-review revision and the module is still being enhanced. A 1.0 release will follow once the validation claims are re-tested and the paper is revised.

### Added
- Initial public release of `tap_auto_z.py` Klipper extra (`TAP_AUTO_Z_CALIBRATE`).
- Pure-Python zero-phase `<50 Hz` low-pass impact detector (zero external `numpy`/`scipy` dependencies).
- `_TimingEndstopProxy` anchoring directly to Klipper's MCU `home_start` and `home_wait` timestamps.
- Per-pass live trigger coordinate anchoring (`z_bed = epos[2] + travel`) that cancels `G28 Z` vs. calibration probe-speed differences and pass-to-pass optical trigger drift.
- Full Klipper `0.12`, `0.13`, and `0.14+` compatibility via `start_probe_session()` and `ProbeEndstopWrapper` unwrapping.
- Optional linear hotend thermal expansion compensation (`thermal_expansion_coeff` + `TARGET_TEMP`) and user squish adjustment (`z_adjust`).
- Safety guards: `min_snr`, `samples_tolerance` with 5-sample outlier trimming, `max_deviation` abort gate, and `FAIL_ON_ERROR` macro toggle.
- Starter configuration (`config/tap_auto_z.cfg`), Moonraker update manager snippet, automated `install.sh` / `uninstall.sh` scripts, calibration guide, and comprehensive FAQ covering `[probe] z_offset` baseline setup and multi-sensor (`ADXL345` / `LIS2DW` / `MPU9250`) clock/filter lag verification.

### Changed
- Thermal expansion coefficient corrected from 0.000251 to 0.000279 mm/°C, measured by a live 150→300 °C thermal ladder run on 25 Dec 2026 (drift-corrected points 0.0 / 13.9 / 27.9 / 41.8 µm; slope 0.279 µm/°C, residuals ~0). The lift at 270 °C is +0.0334 mm, not +0.0301 mm. The earlier 0.000251 value was a derived estimate, not a measurement.
