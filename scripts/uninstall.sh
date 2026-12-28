#!/usr/bin/env bash
set -euo pipefail

KLIPPER_DIR="${HOME}/klipper"
CONFIG_DIR="${HOME}/printer_data/config"
KLIPPER_SERVICE="klipper"
SKIP_RESTART=0
PURGE=0

usage() {
    cat <<EOF
Usage: $(basename "$0") [OPTIONS]

Options:
  -k, --klipper-dir PATH   Path to Klipper repo (default: ~/klipper)
  -c, --config-dir PATH    Path to Klipper config dir (default: ~/printer_data/config)
  -s, --service NAME       Klipper systemd service name (default: klipper)
      --no-restart         Do not restart the Klipper service automatically
      --purge              Also remove your vtap_auto_z.cfg settings file (kept by default)
  -h, --help               Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        -k|--klipper-dir) KLIPPER_DIR="$2"; shift 2 ;;
        -c|--config-dir)  CONFIG_DIR="$2"; shift 2 ;;
        -s|--service)     KLIPPER_SERVICE="$2"; shift 2 ;;
        --no-restart)     SKIP_RESTART=1; shift ;;
        --purge)          PURGE=1; shift ;;
        -h|--help)        usage; exit 0 ;;
        *) echo "Unknown option: $1" >&2; usage; exit 1 ;;
    esac
done

DST_PY="${KLIPPER_DIR}/klippy/extras/vtap_auto_z.py"
DST_PY2="${KLIPPER_DIR}/klippy/extras/tap_thermal_ladder.py"
DST_CFG2="${CONFIG_DIR}/vtap_auto_z_macros.cfg"
DST_CFG="${CONFIG_DIR}/vtap_auto_z.cfg"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "=== voron-tap-auto-z Uninstaller ==="

if [[ -L "${DST_PY}" || -f "${DST_PY}" ]]; then
    echo "Removing ${DST_PY}"
    rm -f "${DST_PY}"
else
    echo "Module ${DST_PY} not found; nothing to remove."
fi

if [[ -L "${DST_PY2}" || -f "${DST_PY2}" ]]; then
    echo "Removing ${DST_PY2}"
    rm -f "${DST_PY2}"
fi

if [[ -L "${DST_CFG2}" ]]; then
    echo "Removing macros symlink ${DST_CFG2}"
    rm -f "${DST_CFG2}"
elif [[ -f "${DST_CFG2}" ]] && grep -q "SHIPPED FILE: do not edit" "${DST_CFG2}"; then
    echo "Removing macros file ${DST_CFG2} (shipped copy)"
    rm -f "${DST_CFG2}"
fi

if [[ "${PURGE}" -eq 1 ]]; then
    if [[ -f "${DST_CFG}" || -L "${DST_CFG}" ]]; then
        echo "Removing settings file ${DST_CFG} (--purge)"
        rm -f "${DST_CFG}"
    fi
fi

if [[ "${SKIP_RESTART}" -eq 0 ]]; then
    if command -v systemctl >/dev/null 2>&1 && systemctl list-unit-files "${KLIPPER_SERVICE}.service" >/dev/null 2>&1; then
        echo "Restarting ${KLIPPER_SERVICE} service..."
        if [[ "${EUID}" -eq 0 ]]; then
            systemctl restart "${KLIPPER_SERVICE}"
        else
            sudo systemctl restart "${KLIPPER_SERVICE}"
        fi
    fi
fi

if [[ "${PURGE}" -eq 1 ]]; then
    echo "Settings file removed (--purge)."
else
    echo "Your vtap_auto_z.cfg settings file is left in place on purpose — delete it manually if you want it gone."
fi

cat <<EOF

Uninstall complete.
Remember to remove:
  - [include vtap_auto_z.cfg] and [include vtap_auto_z_macros.cfg] from printer.cfg
  - AUTO_Z_OFFSET calls from your PRINT_START macro
  - [update_manager voron_vtap_auto_z] from moonraker.conf (if added)
  - the clone itself, if you want it gone:  rm -rf "${REPO_DIR}"
EOF
