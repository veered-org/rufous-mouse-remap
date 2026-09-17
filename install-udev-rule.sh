#!/usr/bin/env bash
# Give the logged-in desktop user access to ONE mouse and to /dev/uinput, so
# mouse-remap can run as a normal user service instead of as root.
#
#   sudo ./install-udev-rule.sh --profile ~/.config/cosmic-tools/mouse-remap.toml
#   sudo ./install-udev-rule.sh --vendor 1a7c --product 0197
#   sudo ./install-udev-rule.sh --name "My Bluetooth Mouse"
#   ./install-udev-rule.sh --dry-run --vendor 1a7c --product 0197   # print only
#   sudo ./install-udev-rule.sh --remove
#
# Writes /etc/udev/rules.d/70-mouse-remap.rules and
# /etc/modules-load.d/mouse-remap-uinput.conf. The rules use TAG+="uaccess",
# which grants access only to the user at the active local seat.
set -euo pipefail

RULES=/etc/udev/rules.d/70-mouse-remap.rules
MODULES=/etc/modules-load.d/mouse-remap-uinput.conf
VENDOR="" PRODUCT="" NAME="" DRY=0 REMOVE=0

hex4() { printf '%04x' "$1"; }

while [ $# -gt 0 ]; do
    case "$1" in
        --vendor) VENDOR="$2"; shift 2 ;;
        --product) PRODUCT="$2"; shift 2 ;;
        --name) NAME="$2"; shift 2 ;;
        --profile)
            read -r VENDOR PRODUCT NAME < <(python3 - "$2" <<'PY'
import sys, tomllib
d = tomllib.load(open(sys.argv[1], "rb")).get("device", {})
v, p, n = d.get("vendor"), d.get("product"), d.get("name", "")
print("%04x" % v if v is not None else "-", "%04x" % p if p is not None else "-", n or "-")
PY
)
            [ "$VENDOR" = "-" ] && VENDOR=""
            [ "$PRODUCT" = "-" ] && PRODUCT=""
            [ "$NAME" = "-" ] && NAME=""
            shift 2 ;;
        --dry-run) DRY=1; shift ;;
        --remove) REMOVE=1; shift ;;
        -h|--help) sed -n '2,14p' "$0"; exit 0 ;;
        *) echo "unknown option: $1" >&2; exit 2 ;;
    esac
done

if [ "$REMOVE" = 1 ]; then
    [ "$(id -u)" = 0 ] || { echo "run with sudo" >&2; exit 1; }
    rm -f "$RULES" "$MODULES"
    udevadm control --reload-rules
    echo "removed $RULES and $MODULES"
    exit 0
fi

VENDOR="${VENDOR#0x}" PRODUCT="${PRODUCT#0x}"
if [ -n "$VENDOR" ] && [ -n "$PRODUCT" ]; then
    MATCH="ATTRS{idVendor}==\"${VENDOR,,}\", ATTRS{idProduct}==\"${PRODUCT,,}\""
elif [ -n "$NAME" ]; then
    # Profile names are substrings; udev globs need the exact name or wildcards.
    MATCH="ATTRS{name}==\"*${NAME}*\""
else
    echo "need --vendor and --product, --name, or a --profile that has them" >&2
    exit 2
fi

RULE_TEXT="# Installed by cosmic-tools mouse-remap (install-udev-rule.sh).
# uinput: lets the active seat user create virtual input devices.
KERNEL==\"uinput\", SUBSYSTEM==\"misc\", OPTIONS+=\"static_node=uinput\", TAG+=\"uaccess\"
# The mouse's event nodes: readable by the active seat user.
SUBSYSTEM==\"input\", KERNEL==\"event*\", $MATCH, TAG+=\"uaccess\""

if [ "$DRY" = 1 ]; then
    echo "--- would write $RULES:"
    echo "$RULE_TEXT"
    echo "--- would write $MODULES:"
    echo "uinput"
    exit 0
fi

[ "$(id -u)" = 0 ] || { echo "run with sudo (or use --dry-run)" >&2; exit 1; }
printf '%s\n' "$RULE_TEXT" > "$RULES"
echo uinput > "$MODULES"
modprobe uinput || true
udevadm control --reload-rules
udevadm trigger --subsystem-match=misc --subsystem-match=input --action=change
echo "installed $RULES"
echo "If access is still denied, unplug and replug the mouse, or log out and back in."
