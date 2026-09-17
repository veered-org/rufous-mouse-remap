#!/usr/bin/env bash
# Remove mouse-remap for the current user. Keeps your profile unless --purge.
# The udev rule, if installed, is removed with: sudo ./install-udev-rule.sh --remove
set -euo pipefail
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
SHARE="${XDG_DATA_HOME:-$HOME/.local/share}/cosmic-tools/mouse-remap"
UNIT="$CONFIG_HOME/systemd/user/mouse-remap.service"

if [ -f "$UNIT" ] && command -v systemctl >/dev/null; then
    systemctl --user disable --now mouse-remap.service 2>/dev/null || true
fi
rm -f "$UNIT" "$HOME/.local/bin/mouse-remap"
rm -rf "$SHARE"
command -v systemctl >/dev/null && systemctl --user daemon-reload 2>/dev/null || true
if [ "${1:-}" = "--purge" ]; then
    rm -f "$CONFIG_HOME/cosmic-tools/mouse-remap.toml"
    echo "removed profile"
fi
echo "done"
