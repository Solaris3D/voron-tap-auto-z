# Changelog

All notable changes to **voron-tap-auto-z** are documented in this file.

## [Unreleased]

### Changed (breaking)
- Split the configuration in two. The macros (`AUTO_Z_OFFSET`, `CALIBRATE_TAP_THERMAL`) move out of `vtap_auto_z.cfg` into `config/vtap_auto_z_macros.cfg`, which `scripts/install.sh` now symlinks into the config directory — so a repo update (git pull / Moonraker) refreshes the macros and their safety checklists together with the extras, instead of stranding a copied macro file. `vtap_auto_z.cfg` is now settings-only (`[vtap_auto_z]` + `[tap_thermal_ladder]`) and is never overwritten. `probe_x` / `probe_y` in `[vtap_auto_z]` replace the `AUTO_Z_OFFSET` macro variables `variable_probe_x` / `variable_probe_y` (per-print override: `AUTO_Z_OFFSET X=... Y=...`).
- Migration from the single-file config: replace your copied `vtap_auto_z.cfg` with the new settings-only file (carry your tuned values across, including moving `variable_probe_x` / `variable_probe_y` to `probe_x` / `probe_y`), delete any `[gcode_macro ...]` sections from your copy, add `[include vtap_auto_z_macros.cfg]` to `printer.cfg`, and re-run `scripts/install.sh`.
- Renamed the Klipper extra and its configuration for a consistent namespace: `tap_auto_z.py` -> `vtap_auto_z.py`, `[tap_auto_z]` -> `[vtap_auto_z]`, `config/tap_auto_z.cfg` -> `config/vtap_auto_z.cfg`. The print-start macro `AUTO_TAP_Z` is renamed `AUTO_Z_OFFSET` (it sets the Z offset; the old name said nothing about what it does). The commands `TAP_AUTO_Z_CALIBRATE` and `CALIBRATE_TAP_THERMAL` are unchanged.
- Migration from 1.0.0: rename the `[include tap_auto_z.cfg]` line to `[include vtap_auto_z.cfg]`, rename the `[tap_auto_z]` section header to `[vtap_auto_z]`, and rename the `AUTO_TAP_Z` call in your print-start macro to `AUTO_Z_OFFSET`. Re-run `scripts/install.sh` to refresh the symlinks.

### Added
- README: a tested-hotend values table in the `thermal_expansion_coeff` section, and an invitation for hotend makers to have their hotend ladder-measured and its fitted value published (via Discussions; gated runs only).

### Fixed
- `config/vtap_auto_z.cfg`: the `thermal_expansion_coeff` comment now presents the tested values as per-hotend entries — the shipped Dragon-style (non-UHF) value 0.000279 stays active, an X1-format hotend entry (0.00046, fitted on the reference printer 28 Dec 2026) is included commented out for uncomment-and-use, and other hotends are directed to fit their own value with `CALIBRATE_TAP_THERMAL`.
- Documentation corrections across the README and calibration guide (stage-3 review): the guide no longer advises seeding with `FORCE=1`; the `[z_thermal_adjust]` re-latch instructions now use the separate one-line macro pattern (a `{...}` expression rendered inside the print-start macro reads a stale pre-soak temperature); install step 8 shows a genuine dry run; Test A results name the anchored bed coordinate (travel figures corrected); the thermal ladder sections now include restoring the `[probe] activate_gcode` temperature cap afterwards.
- `vtap_auto_z.py`: the max_deviation abort message no longer suggests re-running with `FORCE=1`; the module now reads `probe_x` / `probe_y` itself (previously consumed only via the ladder's fallback and macro settings access, which could leave them parser-unread in a ladder-override layout); the heat-soak extends Klipper's idle timeout past the soak and restores it afterwards.
- `tap_thermal_ladder.py`: when the macro passes `IDLE_RESTORE`, the configured idle timeout is restored in a `finally` block, so an aborted ladder run no longer leaves it at 3600 s.

### Added
- Config-version handshake: `[vtap_auto_z]` carries `cfg_version` (2 in the split layout), and the extras warn at startup and on every calibration if the settings file is older than the code expects — a stale config left behind by an update is loud instead of silent.
- Heat-soak step (`SOAK`): `TAP_AUTO_Z_CALIBRATE` now holds the nozzle at `probe_temp` before probing, counting only in-band time, with a per-minute countdown, so probing starts from the equilibrated thermal state the ladder calibrations assume. Config `soak_time` (default 300 s; 600 s recommended, 300 s minimum; `SOAK=0` skips). The `AUTO_Z_OFFSET` macro threads `SOAK` through.

## [1.0.0] - 2026-12-25

> First public release (v1.0.0, 25 Dec 2026). An interim renumber to 0.1 was considered and reversed the same day; the release stands as 1.0.0. Validation so far is on a single printer and is being extended under the paper's closure test plan.

### Added
- Initial public release of `tap_auto_z.py` Klipper extra (`TAP_AUTO_Z_CALIBRATE`).
- Pure-Python zero-phase `<50 Hz` low-pass impact detector (zero external `numpy`/`scipy` dependencies).
- `_TimingEndstopProxy` anchoring directly to Klipper's MCU `home_start` and `home_wait` timestamps.
- Per-pass live trigger coordinate anchoring (`z_bed = epos[2] + travel`) that cancels `G28 Z` vs. calibration probe-speed differences and pass-to-pass optical trigger drift.
- Klipper `0.14+` support via `start_probe_session()` and `ProbeEndstopWrapper` unwrapping, with `0.12`/`0.13` compatibility shims included (untested).
- Optional linear hotend thermal expansion compensation (`thermal_expansion_coeff` + `TARGET_TEMP`) and user squish adjustment (`z_adjust`).
- Safety guards: `min_snr`, `samples_tolerance` with 5-sample outlier trimming, `max_deviation` abort gate, and `FAIL_ON_ERROR` macro toggle.
- Starter configuration (`config/tap_auto_z.cfg`), Moonraker update manager snippet, automated `install.sh` / `uninstall.sh` scripts, calibration guide, and comprehensive FAQ covering `[probe] z_offset` baseline setup and multi-sensor (`ADXL345` / `LIS2DW` / `MPU9250`) clock/filter lag verification.

### Changed
- Thermal expansion coefficient corrected from 0.000251 to 0.000279 mm/°C, measured by a live 150→300 °C thermal ladder run on 25 Dec 2026 (drift-corrected points 0.0 / 13.9 / 27.9 / 41.8 µm; slope 0.279 µm/°C, residuals ~0). The lift at 270 °C is +0.0335 mm, not +0.0301 mm. The earlier 0.000251 value was a derived estimate, not a measurement.
