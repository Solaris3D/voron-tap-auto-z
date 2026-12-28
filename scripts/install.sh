#!/usr/bin/env bash
set -euo pipefail

# voron-tap-auto-z installer
# Symlinks klippy/extras/vtap_auto_z.py and the macros file into place and
# installs the starter user config (copied once, never overwritten).

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KLIPPER_DIR="${HOME}/klipper"
CONFIG_DIR="${HOME}/printer_data/config"
KLIPPER_SERVICE="klipper"
SKIP_RESTART=0
ALLOW_STALE=0

usage() {
    cat <<EOF
Usage: $(basename "$0") [OPTIONS]

Options:
  -k, --klipper-dir PATH   Path to Klipper repo (default: ~/klipper)
  -c, --config-dir PATH    Path to Klipper config dir (default: ~/printer_data/config)
  -s, --service NAME       Klipper systemd service name (default: klipper)
      --no-restart         Do not restart the Klipper service automatically
      --allow-stale        Install even if this clone is behind its upstream
  -h, --help               Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        -k|--klipper-dir) KLIPPER_DIR="$2"; shift 2 ;;
        -c|--config-dir)  CONFIG_DIR="$2"; shift 2 ;;
        -s|--service)     KLIPPER_SERVICE="$2"; shift 2 ;;
        --no-restart)     SKIP_RESTART=1; shift ;;
        --allow-stale)    ALLOW_STALE=1; shift ;;
        -h|--help)        usage; exit 0 ;;
        *) echo "Unknown option: $1" >&2; usage; exit 1 ;;
    esac
done

SRC_PY="${REPO_DIR}/klippy/extras/vtap_auto_z.py"
DST_PY="${KLIPPER_DIR}/klippy/extras/vtap_auto_z.py"
SRC_PY2="${REPO_DIR}/klippy/extras/tap_thermal_ladder.py"
DST_PY2="${KLIPPER_DIR}/klippy/extras/tap_thermal_ladder.py"
SRC_CFG="${REPO_DIR}/config/vtap_auto_z.cfg"
DST_CFG="${CONFIG_DIR}/vtap_auto_z.cfg"
SRC_CFG2="${REPO_DIR}/config/vtap_auto_z_macros.cfg"
DST_CFG2="${CONFIG_DIR}/vtap_auto_z_macros.cfg"

echo "=== voron-tap-auto-z Installer ==="

if [[ ! -d "${KLIPPER_DIR}/klippy/extras" ]]; then
    echo "ERROR: Klipper extras directory not found at ${KLIPPER_DIR}/klippy/extras" >&2
    echo "Specify the correct path with: $0 --klipper-dir /path/to/klipper" >&2
    exit 1
fi

if [[ ! -f "${SRC_PY}" ]]; then
    echo "ERROR: Source module not found at ${SRC_PY}" >&2
    exit 1
fi

# Freshness check: this installer installs whatever generation the local
# clone is at, so a stale clone installs stale code and a stale starter
# config — silently, and consistently enough that the cfg_version
# handshake cannot catch it. Compare against the upstream before
# touching anything. No upstream / not a git clone: nothing to check.
INSTALL_COMMIT="$(git -C "${REPO_DIR}" rev-parse --short HEAD 2>/dev/null || echo unknown)"
if [[ "${ALLOW_STALE}" -eq 0 ]] \
    && git -C "${REPO_DIR}" rev-parse --abbrev-ref --symbolic-full-name '@{u}' >/dev/null 2>&1; then
    if GIT_TERMINAL_PROMPT=0 timeout 15 git -C "${REPO_DIR}" fetch --quiet 2>/dev/null; then
        BEHIND="$(git -C "${REPO_DIR}" rev-list --count 'HEAD..@{u}' 2>/dev/null || echo 0)"
        if [[ "${BEHIND}" -gt 0 ]]; then
            echo "ERROR: this clone is ${BEHIND} commit(s) behind its upstream (at ${INSTALL_COMMIT})." >&2
            echo "Installing now would install an old generation of the code and starter config." >&2
            echo "Run:  git -C \"${REPO_DIR}\" pull" >&2
            echo "then re-run this installer. To install this older generation anyway: $0 --allow-stale" >&2
            exit 1
        fi
    else
        echo "Note: could not reach the upstream repo to check for updates; installing ${INSTALL_COMMIT} as-is."
    fi
fi

if command -v python3 >/dev/null 2>&1; then
    python3 -m py_compile "${SRC_PY}"
    if [[ -f "${SRC_PY2}" ]]; then
        python3 -m py_compile "${SRC_PY2}"
    fi
fi

echo "[1/3] Symlinking ${DST_PY} -> ${SRC_PY}"
ln -sfn "${SRC_PY}" "${DST_PY}"

if [[ -f "${SRC_PY2}" ]]; then
    echo "      Symlinking ${DST_PY2} -> ${SRC_PY2} (optional thermal ladder)"
    ln -sfn "${SRC_PY2}" "${DST_PY2}"
fi

if [[ -d "${CONFIG_DIR}" ]]; then
    if [[ ! -f "${DST_CFG}" ]]; then
        echo "[2/3] Copying starter config to ${DST_CFG}"
        cp "${SRC_CFG}" "${DST_CFG}"
    else
        echo "[2/3] Existing ${DST_CFG} preserved (not overwritten)."
    fi
    echo "      Symlinking ${DST_CFG2} -> ${SRC_CFG2} (macros; updates with the repo — do not edit)"
    ln -sfn "${SRC_CFG2}" "${DST_CFG2}"
else
    echo "[2/3] Config directory ${CONFIG_DIR} not found; skipping starter config copy."
fi

if [[ "${SKIP_RESTART}" -eq 0 ]]; then
    if command -v systemctl >/dev/null 2>&1 && systemctl list-unit-files "${KLIPPER_SERVICE}.service" >/dev/null 2>&1; then
        echo "[3/3] Restarting ${KLIPPER_SERVICE} service..."
        if [[ "${EUID}" -eq 0 ]]; then
            systemctl restart "${KLIPPER_SERVICE}"
        else
            sudo systemctl restart "${KLIPPER_SERVICE}"
        fi
    else
        echo "[3/3] systemd service '${KLIPPER_SERVICE}' not found; please restart Klipper manually."
    fi
else
    echo "[3/3] Skipping Klipper restart (--no-restart)."
fi

cat <<EOF

Installation complete!
Installed from commit: ${INSTALL_COMMIT}

Next steps:
  1. Add these lines to your printer.cfg:
       [include vtap_auto_z.cfg]
       [include vtap_auto_z_macros.cfg]
  2. Keep your normal negative [probe] z_offset in printer.cfg (do NOT zero it).
  3. Edit ${DST_CFG} to match your accel_chip, bed center (probe_x / probe_y),
     and thermal_expansion_coeff. Never edit ${DST_CFG2} — it is a symlink
     into the repo and updates together with the code.
  4. Ensure [bed_mesh] defines zero_reference_position at the same bed center.
  5. Test in dry-run mode first:
       G28
       G1 X150 Y150 Z10 F6000
       TAP_AUTO_Z_CALIBRATE SPEED=8

Upgrading from the single-file config (pre-split)? Your old copied
vtap_auto_z.cfg contains the macros as well as your settings. Replace it
with the new settings-only file from the repo (carry your tuned values
across — note probe_x / probe_y now live in [vtap_auto_z]; the old
variable_probe_x / variable_probe_y macro variables are gone), delete any
[gcode_macro ...] sections from your copy, and add the second include
line above. Until then the module warns at startup that the config is
out of date (cfg_version).

Note: Whenever vtap_auto_z.py is updated, always restart the Klipper *service*
(not just FIRMWARE_RESTART) so Python loads the new module from disk.
EOF
