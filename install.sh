#!/usr/bin/env bash
# Install mouse-remap for the current user.
#
#   ./install.sh [--profile NAME|FILE] [--enable]
#
#   --profile NAME   copy profiles/NAME.toml (or a FILE path) to
#                    ~/.config/cosmic-tools/mouse-remap.toml if that file does
#                    not exist yet. Default: generic-example.
#   --enable         also enable and start the systemd user service now
#
# Installs into ~/.local/bin, ~/.local/share/cosmic-tools, ~/.config/cosmic-tools
# and ~/.config/systemd/user; no sudo. Device permissions are a separate,
# one-time root step: see install-udev-rule.sh and the README.
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
BIN="$HOME/.local/bin"
SHARE="${XDG_DATA_HOME:-$HOME/.local/share}/cosmic-tools/mouse-remap"
CONF="$CONFIG_HOME/cosmic-tools/mouse-remap.toml"
UNIT_DIR="$CONFIG_HOME/systemd/user"
PROFILE="generic-example" ENABLE=0

while [ $# -gt 0 ]; do
    case "$1" in
        --profile) PROFILE="$2"; shift 2 ;;
        --enable) ENABLE=1; shift ;;
        -h|--help) sed -n '2,14p' "$0"; exit 0 ;;
        *) echo "unknown option: $1" >&2; exit 2 ;;
    esac
done

warn() { printf 'warning: %s\n' "$*" >&2; }
python3 -c 'import evdev, tomllib' 2>/dev/null \
    || warn "needs Python 3.11+ and python-evdev (sudo apt install python3-evdev)"

if [ -f "$PROFILE" ]; then PROFILE_FILE="$PROFILE"
else PROFILE_FILE="$SRC/profiles/$PROFILE.toml"; fi
[ -f "$PROFILE_FILE" ] || { echo "no such profile: $PROFILE" >&2; exit 2; }

mkdir -p "$BIN" "$SHARE/profiles" "$(dirname "$CONF")" "$UNIT_DIR"
install -m 0755 "$SRC/mouse-remap" "$SHARE/mouse-remap"
install -m 0644 "$SRC/remap_logic.py" "$SRC/remap_profile.py" "$SHARE/"
install -m 0644 "$SRC"/profiles/*.toml "$SHARE/profiles/"
ln -sfn "$SHARE/mouse-remap" "$BIN/mouse-remap"
install -m 0644 "$SRC/systemd/mouse-remap.service" "$UNIT_DIR/mouse-remap.service"
echo "installed $BIN/mouse-remap and $UNIT_DIR/mouse-remap.service"

if [ ! -e "$CONF" ]; then
    install -m 0644 "$PROFILE_FILE" "$CONF"
    echo "created $CONF from $(basename "$PROFILE_FILE")"
else
    echo "kept existing $CONF"
fi

"$BIN/mouse-remap" --check --no-probe --profile "$CONF" || warn "fix the profile before starting the service"

if [ ! -w /dev/uinput ]; then
    warn "/dev/uinput is not writable yet; run: sudo $SRC/install-udev-rule.sh --profile $CONF"
fi

if [ "$ENABLE" = 1 ]; then
    systemctl --user daemon-reload
    systemctl --user enable --now mouse-remap.service
    echo "service started; logs: journalctl --user -u mouse-remap -f"
else
    echo
    echo "When the profile and permissions are ready:"
    echo "    systemctl --user daemon-reload && systemctl --user enable --now mouse-remap"
fi
