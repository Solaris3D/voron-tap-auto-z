#!/bin/bash
# Voron Tap Auto-Z — uninstall script
# Removes the tap_auto_z.py symlink and the Moonraker Update Manager block.
set -e

KLIPPER_EXTRAS="${HOME}/klipper/klippy/extras"
MOONRAKER_CONF="${HOME}/printer_data/config/moonraker.conf"
MODULE_DST="${KLIPPER_EXTRAS}/tap_auto_z.py"

if [ -L "${MODULE_DST}" ]; then
    rm "${MODULE_DST}"
    echo "Removed ${MODULE_DST}"
else
    echo "No tap_auto_z.py symlink found — nothing to remove."
fi

# Remove the [update_manager tap_auto_z] block from moonraker.conf
if [ -f "${MOONRAKER_CONF}" ] && grep -q "^\[update_manager tap_auto_z\]" "${MOONRAKER_CONF}"; then
    python3 - "${MOONRAKER_CONF}" <<'PYEOF'
import sys, re
path = sys.argv[1]
with open(path) as f:
    text = f.read()
# Remove the tap_auto_z update_manager section: header + following key lines
# until the next section header (or EOF).
pattern = re.compile(r'^\[update_manager tap_auto_z\]\n(?:^(?!\[[^\]]+\]).*\n?)*', re.M)
new_text, n = pattern.subn('', text, count=1)
# Collapse 3+ consecutive blank lines left behind into 2.
new_text = re.sub(r'\n{3,}', '\n\n', new_text)
with open(path, 'w') as f:
    f.write(new_text)
print(f"Removed [update_manager tap_auto_z] from {path}" if n else "Block not found.")
PYEOF
else
    echo "No [update_manager tap_auto_z] block found — nothing to remove."
fi

echo "Done. Restart Klipper to unload tap_auto_z."
