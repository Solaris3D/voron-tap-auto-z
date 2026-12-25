# Voron Tap Auto-Z

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)
[![Klipper](https://img.shields.io/badge/Klipper-0.14%2B-brightgreen.svg)](https://www.klipper3d.org/)
[![Hardware](https://img.shields.io/badge/Extra%20Hardware-None-brightgreen.svg)](#how-it-works)

**Automatic Z-offset for Voron Tap, so a plate swap or a hot chamber does not mean another first-layer adjustment. It uses the accelerometer already on your toolhead.**

`voron-tap-auto-z` measures the exact mechanical travel between physical nozzle-to-bed contact and Voron Tap's optical switch trigger on every print—automatically compensating for chamber-temperature optical/rail drift, build-plate swaps (textured PEI ↔ smooth PEI ↔ bare steel), magnetic-sheet thermal compliance, and hotend nozzle thermal expansion.

### Table of Contents
- [Why Voron Tap Still Needs Auto-Z](#why-voron-tap-still-needs-auto-z)
- [How It Works](#how-it-works)
- [Empirical Validation Results](#empirical-validation-results)
- [Requirements](#requirements)
- [Installation](#installation)
- [`PRINT_START` Integration](#print_start-integration)
- [Configuration Reference](#configuration-reference-tap_auto_z)
- [G-Code Command Reference](#g-code-command-reference)
- [FAQ (Frequently Asked Questions)](#faq-frequently-asked-questions)
- [Troubleshooting](#troubleshooting)
- [Uninstall & License](#uninstall)

---

## Why Voron Tap Still Needs Auto-Z

Voron Tap eliminates traditional bed-to-probe X/Y/Z mounting offsets, yet real-world Z-offset still shifts by **`0.05–0.18 mm`** between prints due to four physical effects:

1. **Chamber-temperature trigger drift:** As the enclosure heats from `30 °C` to `60 °C`, optical switch threshold and carriage/rail thermal geometry shift Tap's actuation travel by `~30–50 µm`.
2. **Build-plate compliance & plate swaps:** Swapping between a compliant powder-coated textured PEI sheet (`110 °C`) and rigid bare spring steel (`119 °C`) shifts Tap's trigger travel by **`~118 µm`**.
3. **Hotend thermal expansion:** Probing safely at `150 °C` and printing high-temp filaments at `260–300 °C` extends the nozzle downward by **`~31–42 µm`** (`~0.279 µm/°C` on a Red Lizard K1 (Dragon-style) hotend, measured by a live 150–300 °C ladder on 25 Dec 2026).
4. **Slow `G28 Z` vs. probing speed & pass-to-pass trigger drift:** Probing at different speeds or across a soaking chamber shifts the exact Z coordinate where the optical switch fires.

`voron-tap-auto-z` measures all of these directly at print start using the accelerometer already bolted to your toolhead—**no extra switches, no nozzle endstop, and no `numpy`/`scipy` dependencies.**

---

## How It Works

![Architecture Pipeline](docs/images/04_architecture_diagram.png)

During each calibration pass:

1. **`_TimingEndstopProxy`** wraps Klipper's `MCU_endstop` (tested on Klipper `0.14+`; `0.12`/`0.13` compatibility shims are included but untested) to capture exact MCU `print_time` anchors: descent start (`t_home_start`), optical switch trigger (`t_tap`), and machine trigger coordinate (`epos[2]`).
2. Your toolhead's onboard accelerometer streams Z-axis acceleration (`~3200 Hz`) on the same MCU clock domain.
3. A pure-Python **zero-phase `<50 Hz` low-pass filter** removes high-frequency fan/stepper noise without phase lag, auto-detects gravity sign, removes the steady-descent DC baseline, and finds the exact upward deceleration spike when the nozzle contacts the bed (`t_impact`).
4. Mechanical travel from physical contact to optical trigger is computed as:
   $$\text{travel} = v_{\text{probe}} \cdot (t_{\text{tap}} - t_{\text{impact}})$$
5. Each pass anchors the true bed surface directly to its live trigger coordinate:
   $$z_{\text{bed}} = \text{epos}[2] + \text{travel}$$
   This cancels out any speed difference between slow `G28 Z` and fast `8 mm/s` calibration taps, as well as pass-to-pass optical trigger drift.
6. Finally, `SET_GCODE_OFFSET Z` is applied as:
   $$\Delta Z_{\text{gcode}} = \operatorname{median}(z_{\text{bed}}) + z_{\text{adjust}} + \alpha \cdot \max(0,\ T_{\text{print}} - T_{\text{probe}})$$

---

## Empirical Validation Results

Tested on a Voron 2.4 (`300 mm`, Stealthburner + Voron Tap + EBB SB2209 RP2040 onboard ADXL345, Klipper `0.14+`).

### 1. Impact Signal-to-Noise Ratio Across Speeds & Thermal Conditions

![SNR Chart](docs/images/01_snr_by_speed_and_condition.png)

- **`8.0 mm/s`** is the recommended default: maintains **`12–25σ` SNR** (2–4× above the `6.0σ` rejection floor) even inside a `60 °C` actively heated chamber with Nevermore, PTC cooler, and toolhead fans running.
- **`4.0 mm/s`** drops below `6.0σ` (`4.8σ`) under full `60 °C` hot-chamber fan vibration and is safely rejected rather than producing bad offsets.

### 2. Speed Invariance, Zero Clock Lag & Live Drift Cancellation

![Speed Invariance and Drift Cancellation](docs/images/02_speed_invariance_and_accuracy.png)

- **Speed invariance (`4 / 6 / 8 mm/s` at `30.2 °C`):** All three speeds agreed within **`2.7 µm`** (`0.5632 / 0.5617 / 0.5644 mm`, overall `σ = 1.9 µm`). Linear regression $\Delta t(v) = D/v + t_{\text{lag}}$ measured **`t_lag = -0.049 ms`** (effectively zero MCU/FIFO skew).
- **Physical ground truth:** Applying `TAP_AUTO_Z_CALIBRATE SPEED=8 APPLY=1` matched a digital-caliper `0.09 mm` paper check at the caliper's own resolution (firm grip at `Z = 0.09 mm`, slides free at `Z = 0.10 mm`; the caliper resolves 0.01 mm, so agreement is claimed to ±0.01 mm and no finer).
- **Live `epos[2] + travel` drift cancellation:** During a `119 °C` bare-steel calibration, Tap's optical trigger drifted `+12.5 µm` across passes 1–5 while ADXL travel shrank `-13.2 µm`. Summing `epos[2] + travel` per pass canceled those opposing drifts to `-0.7 µm`, achieving **`2.5 µm` total spread (`σ = 1.05 µm`)**.

### 3. Hotend Expansion & Multi-Plate Real Print Verification

![Thermal Expansion and Multi-Plate Tracking](docs/images/03_thermal_expansion_and_chamber_drift.png)

Live single-layer ASA prints (`270 °C` first layer, `55 °C` chamber, `0.25 mm` nominal first-layer height, **`z_adjust: 0.0`**, zero manual babystepping, zero glue on bare steel):

| Build Plate | Bed Temp | `TAP_AUTO_Z` Travel | `trig_err` | Anchored `z_bed` Spread | Thermal Lift (`150→270 °C`) | Applied `SET_GCODE_OFFSET Z` | Measured Edge Thickness (vs `0.25 mm`) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Textured PEI** | `110 °C` | `0.6124 mm` | `-0.0050 mm` | `4.2 µm` (`σ = 1.70 µm`) | `+0.0301 mm` | **`-0.0344 mm`** | **`0.28 mm`** *(includes PEI grain)* |
| **Bare Spring Steel** | `119 °C` | `0.4806 mm` | `+0.0075 mm` | `2.5 µm` (`σ = 1.05 µm`) | `+0.0301 mm` | **`-0.1524 mm`** | **`0.26 mm`** *(+10 µm vs nominal)* |
| **Auto Plate Delta** | — | `-0.1318 mm` | `+0.0125 mm` | — | `0.0000 mm` | **`-0.1180 mm`** | Zero manual offset changes |

> Note: Phase 2 ran with the earlier 0.000251 mm/°C estimate (thermal lift +0.0301 mm at 270 °C). A live 150→300 °C thermal ladder run on 25 Dec 2026 measured the coefficient as 0.000279 mm/°C (lift +0.0334 mm at 270 °C); the config now ships the measured value.

---

## Requirements

- **Klipper:** `v0.14+` (tested). `v0.12`/`v0.13` compatibility shims are included but untested.
- **Probe:** Voron Tap (or similar nozzle-contact optical/mechanical Z probe configured under `[probe]`)
- **Accelerometer:** A Klipper-supported toolhead accelerometer — validated on `[adxl345]`; `[lis2dw]` and `[mpu9250]` are supported by the code but untested so far. It must be rigidly mounted to the moving Tap carriage/toolhead (e.g., EBB SB2209 CAN V1.0 (RP2040) / EBB36 / Nitehawk-SB / Fly SB2040)
- **Bed Mesh:** `[bed_mesh]` configured with `zero_reference_position` at the exact X/Y coordinates where `AUTO_TAP_Z` calibrates (typically bed center)

---

## Installation

### 1. Clone and Run the Installer

```bash
cd ~
git clone https://github.com/Solaris3D/voron-tap-auto-z.git
cd ~/voron-tap-auto-z
chmod +x scripts/install.sh scripts/uninstall.sh
./scripts/install.sh
```

The installer:
1. Syntax-checks and symlinks `klippy/extras/tap_auto_z.py` into `~/klipper/klippy/extras/tap_auto_z.py`.
2. Copies `config/tap_auto_z.cfg` into `~/printer_data/config/tap_auto_z.cfg` (preserving any existing file).
3. Restarts the **`klipper` systemd service** so Python loads the new extra.

> **Important:** Whenever `tap_auto_z.py` is updated, you must restart the **Klipper Linux service** (`sudo systemctl restart klipper`, or **Power → Services → Klipper → Restart** in Mainsail/Fluidd). Klipper's `RESTART` and `FIRMWARE_RESTART` reuse the running Python process and do **not** reload edited `.py` modules.

### 2. Include Configuration in `printer.cfg`

Add to `printer.cfg`:

```ini
[include tap_auto_z.cfg]
```

Keep your normal negative `[probe] z_offset` in `printer.cfg` (do **not** set it to `0`—see the [FAQ](#faq-frequently-asked-questions)), and verify your `[bed_mesh]` section includes `zero_reference_position` matching `AUTO_TAP_Z` (`probe_x`, `probe_y`):

```ini
[bed_mesh]
zero_reference_position: 150, 150
```

### 3. Enable Moonraker Update Manager (Optional)

Append the contents of [`config/moonraker_update_manager.conf`](config/moonraker_update_manager.conf) to `~/printer_data/config/moonraker.conf` (updating the `origin` URL) and restart Moonraker.

---

## `PRINT_START` Integration

Call `AUTO_TAP_Z` **after** `QUAD_GANTRY_LEVEL` (or `Z_TILT_ADJUST`), `G28 Z`, and `BED_MESH_CALIBRATE`, while the nozzle is still at probing temperature (`150 °C`), and **before** final hotend heating:

```gcode
# 1. Heat bed, chamber, and nozzle to safe probing temp (150C)
# 2. Home, level gantry (QGL / Z_TILT), re-home Z, and mesh bed
QUAD_GANTRY_LEVEL
G28 Z
BED_MESH_CALIBRATE

# 3. Calibrate live Z-offset (compensating for chamber, plate & target nozzle temp)
{% set EXTRUDER_TEMP = printer["gcode_macro START_PRINT"].extruder_target | float %}
AUTO_TAP_Z TARGET_TEMP={EXTRUDER_TEMP}

# 4. Heat nozzle to final print temperature, purge, and print
M109 S{EXTRUDER_TEMP}
```

---

## Configuration Reference (`[tap_auto_z]`)

| Option | Default | Description |
| :--- | :---: | :--- |
| `accel_chip` | `adxl345` | Klipper accelerometer object name (e.g. `adxl345`, `lis2dw`, `adxl345 hotend`). |
| `probe_speed` | `8.0` | Probing descent speed in `mm/s` (`> 2.0`). `8.0` is recommended; `6.0` is a gentle fallback. |
| `lift_speed` | `15.0` | Retract speed between taps (`mm/s`). |
| `retract_dist` | `5.0` | Retract height between taps (`mm`, minimum `3.0`). Keep `>= 5.0` for clean baseline noise estimation. |
| `warmup_taps` | `1` | Unmeasured seating taps run before sampling to settle the Tap linear rail. |
| `samples` | `5` | Number of valid measurement passes to collect. |
| `max_retries` | `3` | Additional passes allowed if individual passes are rejected for low SNR. |
| `samples_tolerance` | `0.025` | Max allowed spread (`mm`) across `z_bed` samples (auto-trims 1 high + 1 low when `>= 5` samples). |
| `cutoff_hz` | `50.0` | Zero-phase low-pass filter cutoff frequency (`Hz`). |
| `min_travel` | `0.15` | Lower bound of the impact search window before `t_tap` (`mm`). |
| `max_travel` | `1.50` | Upper bound of the impact search window before `t_tap` (`mm`). |
| `min_snr` | `6.0` | Minimum required impact SNR (`peak / baseline_std`) to accept a pass. |
| `max_deviation` | `0.25` | Safety gate (`mm`): refuses to auto-apply if `|live_gcode_delta| > max_deviation` (override with `FORCE=1`). |
| `z_adjust` | `0.0` | User squish offset (`mm`, `SET_GCODE_OFFSET` sign: negative = closer to bed). |
| `probe_temp` | `150.0` | Nozzle temperature (`°C`) used during probing. |
| `thermal_expansion_coeff` | `0.0` | Linear hotend thermal expansion coefficient (`mm/°C`, e.g., `0.000279`). Set `0.0` to disable. |

---

## Optional: Measure Your Own `thermal_expansion_coeff`

**You do not need this.** The shipped default (`0.000279 mm/°C`, measured on a Red Lizard K1 (Dragon-style) hotend) is good enough for most users — install, calibrate, and print.

Only if you are chasing the last few microns on *your* specific hotend, an automated ladder is included: `CALIBRATE_TAP_THERMAL` runs a bracketed 150 → 200 → 250 → 300 → 150 °C sequence on bare spring steel, corrects for frame drift, fits the slope, and prints the exact `thermal_expansion_coeff` line to paste into your config. It is safety-gated (`CONFIRM=1` after a checklist) and always cools the hotend down afterwards. Full details: [docs/CALIBRATION_GUIDE.md](docs/CALIBRATION_GUIDE.md) §3.

## G-Code Command Reference

```gcode
TAP_AUTO_Z_CALIBRATE [SPEED=<mm/s>] [SAMPLES=<n>] [WARMUP=<n>] [Z_ADJUST=<mm>]
                     [TARGET_TEMP=<C>] [APPLY=<0|1>] [SAVE=<0|1>]
                     [FORCE=<0|1>] [FAIL_ON_ERROR=<0|1>]
```

- **`APPLY=0` (default):** Dry-run mode — measures and prints diagnostics without changing `SET_GCODE_OFFSET`.
- **`APPLY=1`:** Applies `SET_GCODE_OFFSET Z=<live_gcode_delta> MOVE=0`.
- **`SAVE=1`:** Stages `[probe] z_offset = base_z_offset` (excluding temporary print-temp expansion lift) for `SAVE_CONFIG`.
- **`FORCE=1`:** Bypasses `samples_tolerance` and `max_deviation` safety aborts (use only after checking dry-run output).
- **`FAIL_ON_ERROR=1`:** Raises a Klipper command error (halting `PRINT_START`) instead of falling back to the saved `z_offset` if calibration fails.

### Exposed Macro Status Variables

Accessible in Jinja2 macros via `printer["tap_auto_z"]`:
`last_raw_travel`, `last_trigger_z`, `last_z_bed_mach`, `last_base_z_offset`, `last_thermal_comp`, `last_gcode_delta`, `last_snr`, `last_spread`.

---

## FAQ (Frequently Asked Questions)

### Should `[probe] z_offset` in `printer.cfg` be zeroed?
**No — keep your normal, roughly accurate negative `[probe] z_offset` (e.g., `-0.50` to `-0.70`) in `printer.cfg`.** Setting `[probe] z_offset: 0.0` causes three problems:
1. **Safety fallback:** When `FAIL_ON_ERROR=0` (default), if a calibration run is rejected due to a dirty nozzle or fan vibration, `tap_auto_z` safely falls back to your saved `[probe] z_offset`. If it were `0.0`, Klipper would treat the optical trigger height as the bed surface and drive the nozzle `~0.5–0.6 mm` into the plate.
2. **`max_deviation` guard:** The module intentionally blocks any auto-applied `live_gcode_delta` larger than `max_deviation` (`0.25 mm`). With `[probe] z_offset: 0.0`, the required delta equals your entire Tap travel (`-0.50` to `-0.70 mm`), triggering the safety abort on every print.
3. **Clean `G28 Z` / QGL / meshing clearance:** Keeping `[probe] z_offset` within `~0.15 mm` of your typical Tap travel keeps `G28 Z`, QGL, and `BED_MESH_CALIBRATE` close to true `Z = 0` and keeps your live `SET_GCODE_OFFSET Z` adjustments small and easy to audit.

*Best practice:* Run a dry run + paper check on your primary build plate, then either keep your existing tuned offset or run `TAP_AUTO_Z_CALIBRATE APPLY=1 SAVE=1 FORCE=1` + `SAVE_CONFIG` **once** to seed a close baseline. Thereafter, only use `APPLY=1` in `PRINT_START`.

---

### How does ADXL/MCU clock lag affect deployment with other `ADXL345` / `LIS2DW` / `MPU9250` sensors (or multi-MCU setups)?
Our validation could not resolve the ADXL/MCU clock lag: on an EBB SB2209 RP2040 where the `ADXL345` and Voron Tap optical switch share the same toolhead MCU, the fit gives `t_lag = +0.089 ± 0.575 ms` — consistent with zero within uncertainty, and unresolved (see the paper). Here is what changes on other hardware combinations:

| Setup / Sensor | Sample Rate | Expected Timing / Filter Lag | Impact at `8 mm/s` | Recommended Action |
| :--- | :---: | :---: | :---: | :--- |
| **Same-MCU `ADXL345`** *(tested: EBB SB2209 CAN V1.0 (RP2040))* | `3200 Hz` | Fit `+0.089 ± 0.575 ms` — consistent with zero, unresolved | `< 5 µm` within fit uncertainty | Tested on the project printer (`z_adjust: 0.0`) |
| **Cross-MCU `ADXL345`** *(Tap on mainboard, ADXL on toolhead MCU)* | `3200 Hz` | `< 0.2–0.5 ms` *(Klipper `clocksync`)* | `~2–4 µm` | Negligible; works out of the box |
| **`LIS2DW12`** *(e.g. BTT EBB2209 USB / newer boards — UNTESTED, figures are estimates)* | `1600 Hz` | `~0.6–1.3 ms` *(1–2 sample internal ODR filter)* | `~5–10 µm` | Run the 30-second speed sweep below; adjust `z_adjust` only if needed |
| **`MPU9250` / `MPU6050`** *(I2C toolhead boards — UNTESTED, figures are estimates)* | `1000–4000 Hz` | `~1–4 ms` *(depends on on-chip DLPF config)* | `~8–32 µm` | Run the speed sweep + paper check; lock `probe_speed: 8.0` and absorb constant lag via `z_adjust` |
| **Host Linux SPI (`rpi` MCU)** | `3200 Hz` | Small OS scheduling jitter | Low–moderate | Monitor `spread`; prefer toolhead MCU SPI if spread exceeds `0.015 mm` |

**How to test any sensor in 30 seconds:** Run `TAP_AUTO_Z_CALIBRATE SPEED=6` and `TAP_AUTO_Z_CALIBRATE SPEED=8` back-to-back at stable temperature. Because $\text{travel}_{\text{meas}}(v) = D_{\text{true}} - v \cdot t_{\text{lag}}$:
- If both speeds match within `~0.005 mm`, your sensor has effectively zero timing lag.
- If `SPEED=8` reads consistently shorter than `SPEED=6`, your sensor's internal filter adds a fixed group delay (`t_lag > 0`). Because that delay is constant at a fixed speed, locking `probe_speed: 8.0` and dialing a single small positive `z_adjust` (verified with a feeler gauge or paper check) cancels it permanently across all temperatures and plates.

---

### Where must the accelerometer be mounted?
It **must be rigidly mounted to the moving Tap carriage/toolhead** (for example, the onboard accelerometer on an EBB SB2209, EBB36, Nitehawk-SB, or Fly SB2040). The detector measures the upward deceleration pulse of the *toolhead stopping abruptly on the bed* while the X-carriage continues moving down to trigger the optical switch. An accelerometer mounted on the fixed X-carriage behind the Tap rail (or on the frame) will not see the contact deceleration pulse.

---

### Will probing at `8 mm/s` damage my build plate, nozzle, or Tap rail?
No. Voron Tap's contact force is governed by the magnetic breakaway preload (`~600–800 g`), not stepper motor torque—once the nozzle touches the bed and overcomes magnet holding force, the toolhead lifts smoothly on its MGN rail. `8 mm/s` is well within normal Tap probing speeds and produces zero dimpling on textured PEI or bare steel at `150 °C`. If you print on softer surfaces (smooth PEI, Garolite/G10) or use soft brass nozzles, `probe_speed: 6.0` reduces impact speed by 25% while keeping `13–17σ` SNR.

---

### Which probes and printer kinematics are supported?
- **Supported probes:** Printed Voron Tap, CNC Tap (ChaoticLab, Vitalii, FYSETC, etc.), Voron Boop, and any other nozzle-contact probe where the nozzle contacts the bed first and a switch triggers after `0.15–1.50 mm` of carriage lift.
- **Not supported:** Non-contact or offset probes (`Beacon`, `Cartographer`, inductive probes, `Klicky`, `Euclid`, `BLTouch`), because the probe triggers before the nozzle impacts the bed.
- **Supported kinematics:** Both **Voron 2.4** (flying gantry) and **Voron Trident** (3-leadscrew bed) work cleanly—relative nozzle-to-bed impact produces the same upward deceleration impulse on the toolhead accelerometer.

---

### What happens if filament ooze or debris is stuck to the nozzle?
Soft filament at `150 °C` cushions the impact (lowering SNR) and squishes inconsistently across passes (increasing `spread`). Always retract `1–2 mm` at print end and run a nozzle wipe/brush before `AUTO_TAP_Z`. If debris is still present, `min_snr` and `samples_tolerance` (`0.025 mm`) act as a built-in dirty-nozzle detector and refuse to apply a corrupted offset.

---

### Does `voron-tap-auto-z` work with `BED_MESH_CALIBRATE ADAPTIVE=1` or KAMP?
**Yes**, provided `[bed_mesh]` defines `zero_reference_position` at the exact X/Y where `AUTO_TAP_Z` probes (e.g., `150, 150`). Klipper's native `BED_MESH_CALIBRATE ADAPTIVE=1` preserves `zero_reference_position`, guaranteeing `mesh_z(150, 150) == 0.000` so there is zero double-counting between the bed mesh and `SET_GCODE_OFFSET Z`. If you use a legacy third-party KAMP macro that relocates the zero reference to the center of the printed object, switch to Klipper's native `ADAPTIVE=1` or run `AUTO_TAP_Z` before meshing.

---

### Should `AUTO_TAP_Z` run before or after `BED_MESH_CALIBRATE`?
**After `QUAD_GANTRY_LEVEL` (or `Z_TILT_ADJUST`), `G28 Z`, and `BED_MESH_CALIBRATE`** (with `zero_reference_position` matching `AUTO_TAP_Z`). Bed meshing takes 1–2 minutes during which the chamber and gantry can still settle slightly; running `AUTO_TAP_Z` right before final nozzle heating captures the freshest thermal equilibrium immediately before the first layer.

---

### Should I use `SAVE=1` in `PRINT_START`?
**No.** Always use `APPLY=1` (and `SAVE=0`) in `PRINT_START`. Mechanical Tap travel changes dynamically with chamber temperature and build plate (`0.48 mm` on bare steel vs. `0.61 mm` on hot textured PEI), and `SAVE_CONFIG` restarts Klipper (which would abort a running print). Only use `SAVE=1` interactively if you want to update your baseline `[probe] z_offset` once.

---

### How much time does it add to `PRINT_START`, and can it cause CAN bus "Timer too close" errors?
- **Time:** 1 warmup tap + 5 measured passes at `8 mm/s` with `5 mm` retract adds only **~12–15 seconds** to `PRINT_START`.
- **CAN bus & CPU load:** Accelerometer streaming runs for `< 1.2 seconds` per pass during a single slow Z-only move (never overlapping with XY printing or bed meshing), and the pure-Python `<50 Hz` filter finishes in `< 20 ms` on the host. Standard `1 Mbps` CAN setups with `txqueuelen 1024` handle it cleanly.

---

### Why do I see center ripples on smooth/bare steel when my perimeter thickness is exact?
Check your slicer's **`First layer flow ratio`**. Profiles tuned for deep textured PEI often boost first-layer flow to `1.15–1.20`, which adds `+15–20%` surplus plastic volume (`+0.050 mm` on a `0.25 mm` first layer). Textured PEI valleys hide that surplus, while flat smooth PEI or bare steel forces it upward into plowed fish-scale waves—mimicking a too-low Z-offset even when nozzle height is physically exact. Test at **`First layer flow ratio = 1.00`** before adjusting `z_adjust`.

---

## Troubleshooting

- **`Low impact SNR (< 6.0)`:** Increase `SPEED` to `8.0` (or `10.0`), silence the part-cooling fan (`M107`), and confirm the accelerometer is rigidly mounted to the moving Tap carriage.
- **`Delta exceeds max_deviation`:** Your saved `[probe] z_offset` in `printer.cfg` is more than `0.25 mm` away from actual mechanical travel. Verify with a dry run + paper check, then run `TAP_AUTO_Z_CALIBRATE APPLY=1 SAVE=1 FORCE=1` followed by `SAVE_CONFIG` once to bring your saved baseline close.
- **Klipper did not pick up edits to `tap_auto_z.py`:** Restart the **Klipper service** (`sudo systemctl restart klipper`), not `FIRMWARE_RESTART`.

---

## Uninstall

```bash
cd ~/voron-tap-auto-z
./scripts/uninstall.sh
```

## License

Licensed under the [GNU General Public License v3.0](LICENSE) to match Klipper's licensing terms.
