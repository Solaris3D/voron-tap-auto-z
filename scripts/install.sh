#!/bin/bash
# Voron Tap Auto-Z — install script
# Symlinks klippy/extras/tap_auto_z.py into Klipper and registers the
# Moonraker Update Manager block. Run from the repo root, or anywhere.
# Standard Moonraker Update Manager layout (as used by KAMP, ShakeTune, etc.).
set -e

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
KLIPPER_EXTRAS="${HOME}/klipper/klippy/extras"
MOONRAKER_CONF="${HOME}/printer_data/config/moonraker.conf"

MODULE_SRC="${REPO_DIR}/klippy/extras/tap_auto_z.py"
MODULE_DST="${KLIPPER_EXTRAS}/tap_auto_z.py"

if [ -f "${MODULE_SRC}" ]; then
    mkdir -p "${KLIPPER_EXTRAS}"
    ln -sf "${MODULE_SRC}" "${MODULE_DST}"
    echo "Linked ${MODULE_DST} -> ${MODULE_SRC}"
else
    echo "NOTE: tap_auto_z.py is not in ${REPO_DIR}/klippy/extras/ yet."
    echo "The module ships with v0.1.0. Continuing with Update Manager registration;"
    echo "re-run this script (or update via Moonraker) once the module lands."
fi

# Register Moonraker Update Manager block if missing
if [ -f "${MOONRAKER_CONF}" ]; then
    if grep -q "^\[update_manager tap_auto_z\]" "${MOONRAKER_CONF}"; then
        echo "Update Manager block already present — skipping."
    else
        cat >> "${MOONRAKER_CONF}" <<'EOF'

[update_manager tap_auto_z]
type: git_repo
path: ~/voron-tap-auto-z
origin: https://github.com/Solaris3D/voron-tap-auto-z.git
managed_services: klipper
primary_branch: main
install_script: scripts/install.sh
EOF
        echo "Added [update_manager tap_auto_z] to moonraker.conf"
    fi
else
    echo "moonraker.conf not found at ${MOONRAKER_CONF} — skipping Update Manager registration."
    echo "Add the [update_manager tap_auto_z] block from the README manually."
fi

echo "Done. Restart Klipper to load tap_auto_z (once the module is installed)."
