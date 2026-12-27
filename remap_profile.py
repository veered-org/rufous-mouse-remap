"""Load and validate mouse-remap profiles (TOML).

A profile has these parts, all optional except [device]:

    [device]      which mouse to grab: name substring, vendor/product ids, or path
    [options]     scroll_divisor, click/key/double-press timing
    [buttons]     button -> action
    [layers.X]    button X becomes a hold-to-shift layer key, with its own
                  tap action, scroll_up / scroll_down actions, and [layers.X.buttons]
    [chords.X]    while X is held, button -> action; X itself works as usual
    [double_press]  button -> action for the second of two quick presses

Buttons are evdev names ("BTN_SIDE") or numeric codes ("275"). Actions:

    "pass"                          leave the button alone
    "disable"                       swallow it
    { click = 2 }                   N left clicks (double, triple click...)
    { button = "BTN_RIGHT" }        act as another mouse button (press and hold aware)
    { key = "KEY_PLAYPAUSE" }       tap a key
    { hold_key = "KEY_LEFTCTRL" }   hold a key for as long as the button is held
    { combo = ["KEY_LEFTMETA", "KEY_W"] }   press in order, release in reverse
    { exec = ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "5%+"] }
"""

import os
import tomllib
from dataclasses import dataclass, field

from evdev import ecodes as e


class ProfileError(ValueError):
    pass


@dataclass
class DeviceMatch:
    name: str = ""
    vendor: int = None
    product: int = None
    path: str = ""

    def matches(self, dev_name, vendor, product, path=""):
        if self.path:
            return os.path.realpath(path) == os.path.realpath(self.path)
        if self.name and self.name.lower() not in (dev_name or "").lower():
            return False
        if self.vendor is not None and vendor != self.vendor:
            return False
        if self.product is not None and product != self.product:
            return False
        return True


@dataclass
class Layer:
    tap: tuple = None
    scroll_up: tuple = None
    scroll_down: tuple = None
    buttons: dict = field(default_factory=dict)


@dataclass
class Profile:
    device: DeviceMatch
    buttons: dict = field(default_factory=dict)
    layers: dict = field(default_factory=dict)
    chords: dict = field(default_factory=dict)
    double_press: dict = field(default_factory=dict)
    double_press_window: float = 0.350
    scroll_divisor: float = 1.0
    click_gap: float = 0.050
    click_hold: float = 0.015
    key_gap: float = 0.030
    source: str = ""


def resolve_code(name, where, prefixes=("BTN_", "KEY_")):
    """evdev code for a name like BTN_SIDE / KEY_W, or a numeric string."""
    if isinstance(name, int) and not isinstance(name, bool):
        return name
    if not isinstance(name, str) or not name:
        raise ProfileError(f"{where}: expected a key or button name, got {name!r}")
    if name.isdigit():
        return int(name)
    if not name.startswith(prefixes):
        raise ProfileError(f"{where}: {name!r} must start with {' or '.join(prefixes)}")
    code = e.ecodes.get(name)
    if code is None:
        raise ProfileError(f"{where}: unknown evdev name {name!r}")
    return code


ACTION_KEYS = ("click", "button", "key", "hold_key", "combo", "exec")


def parse_action(value, where, allow_hold=True):
    if value == "pass":
        return ("pass",)
    if value == "disable":
        return ("swallow",)
    if not isinstance(value, dict):
        raise ProfileError(f"{where}: action must be \"pass\", \"disable\" or a table "
                           f"with one of {', '.join(ACTION_KEYS)}")
    keys = [k for k in value if k in ACTION_KEYS]
    unknown = [k for k in value if k not in ACTION_KEYS]
    if unknown:
        raise ProfileError(f"{where}: unknown action field(s) {', '.join(unknown)}")
    if len(keys) != 1:
        raise ProfileError(f"{where}: exactly one of {', '.join(ACTION_KEYS)} is required")
    kind = keys[0]
    arg = value[kind]
    if kind == "click":
        if not isinstance(arg, int) or isinstance(arg, bool) or not 1 <= arg <= 5:
            raise ProfileError(f"{where}: click must be an integer from 1 to 5")
        return ("click", arg)
    if kind in ("button", "hold_key") and not allow_hold:
        raise ProfileError(f"{where}: {kind} needs a button that is held; "
                           "use key, combo, click or exec here")
    if kind == "button":
        return ("btn", resolve_code(arg, where, ("BTN_",)))
    if kind == "hold_key":
        return ("keystate", resolve_code(arg, where, ("KEY_",)))
    if kind == "key":
        return ("key", resolve_code(arg, where, ("KEY_", "BTN_")))
    if kind == "combo":
        if not isinstance(arg, list) or not arg:
            raise ProfileError(f"{where}: combo must be a non-empty list of key names")
        return ("combo", [resolve_code(k, where, ("KEY_",)) for k in arg])
    # exec
    if not isinstance(arg, list) or not arg or not all(isinstance(a, str) and a for a in arg):
        raise ProfileError(f"{where}: exec must be a non-empty list of strings (argv), "
                           "not a shell string")
    return ("exec", list(arg))


def _buttons(table, where):
    if not isinstance(table, dict):
        raise ProfileError(f"{where} must be a table")
    out = {}
    for name, value in table.items():
        if isinstance(value, dict) and not any(k in ACTION_KEYS for k in value):
            raise ProfileError(f"{where}.{name}: not an action table")
        code = resolve_code(name, f"{where}.{name}", ("BTN_",))
        out[code] = parse_action(value, f"{where}.{name}")
    return out


def _number(options, key, default, where, low, high):
    v = options.get(key, default)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not low <= v <= high:
        raise ProfileError(f"{where}.{key}: expected a number from {low} to {high}")
    return v


def parse_profile(data, source=""):
    if not isinstance(data, dict):
        raise ProfileError("profile must be a TOML table")
    known = {"device", "options", "buttons", "layers", "chords", "double_press"}
    extra = set(data) - known
    if extra:
        raise ProfileError(f"unknown top-level section(s): {', '.join(sorted(extra))}")

    dev = data.get("device")
    if not isinstance(dev, dict):
        raise ProfileError("[device] section is required")
    unknown = set(dev) - {"name", "vendor", "product", "path"}
    if unknown:
        raise ProfileError(f"[device]: unknown field(s) {', '.join(sorted(unknown))}")
    match = DeviceMatch(name=dev.get("name", ""), vendor=dev.get("vendor"),
                        product=dev.get("product"), path=dev.get("path", ""))
    for k in ("vendor", "product"):
        v = getattr(match, k)
        if v is not None and (isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 0xFFFF):
            raise ProfileError(f"[device].{k}: expected an integer id such as 0x1a7c")
    if not (match.name or match.vendor is not None or match.product is not None or match.path):
        raise ProfileError("[device] needs at least one of name, vendor, product or path")

    opts = data.get("options", {})
    if not isinstance(opts, dict):
        raise ProfileError("[options] must be a table")
    unknown = set(opts) - {"scroll_divisor", "click_gap_ms", "click_hold_ms", "key_gap_ms",
                           "double_press_ms"}
    if unknown:
        raise ProfileError(f"[options]: unknown field(s) {', '.join(sorted(unknown))}")
    divisor = _number(opts, "scroll_divisor", 1, "[options]", 0.1, 20)

    profile = Profile(
        device=match,
        scroll_divisor=float(divisor) if divisor != 1 else 1,
        click_gap=_number(opts, "click_gap_ms", 50, "[options]", 0, 1000) / 1000,
        click_hold=_number(opts, "click_hold_ms", 15, "[options]", 0, 1000) / 1000,
        key_gap=_number(opts, "key_gap_ms", 30, "[options]", 0, 1000) / 1000,
        double_press_window=_number(opts, "double_press_ms", 350, "[options]", 50, 2000) / 1000,
        buttons=_buttons(data.get("buttons", {}), "[buttons]"),
        double_press=_buttons(data.get("double_press", {}), "[double_press]"),
        source=source,
    )

    layers = data.get("layers", {})
    if not isinstance(layers, dict):
        raise ProfileError("[layers] must be a table")
    for name, spec in layers.items():
        where = f"[layers.{name}]"
        code = resolve_code(name, where, ("BTN_",))
        if not isinstance(spec, dict):
            raise ProfileError(f"{where} must be a table")
        unknown = set(spec) - {"tap", "scroll_up", "scroll_down", "buttons"}
        if unknown:
            raise ProfileError(f"{where}: unknown field(s) {', '.join(sorted(unknown))}")
        if code in profile.buttons:
            raise ProfileError(f"{where}: {name} is also mapped in [buttons]; "
                               "a layer key cannot have a plain mapping too")
        layer = Layer(buttons=_buttons(spec.get("buttons", {}), f"{where}.buttons"))
        for k in ("tap", "scroll_up", "scroll_down"):
            if k in spec:
                setattr(layer, k, parse_action(spec[k], f"{where}.{k}", allow_hold=False))
        if code in layer.buttons:
            raise ProfileError(f"{where}: the layer key cannot map itself")
        profile.layers[code] = layer

    chords = data.get("chords", {})
    if not isinstance(chords, dict):
        raise ProfileError("[chords] must be a table")
    for name, spec in chords.items():
        where = f"[chords.{name}]"
        code = resolve_code(name, where, ("BTN_",))
        second = _buttons(spec, where)
        if code in second:
            raise ProfileError(f"{where}: a button cannot be chorded with itself")
        if code in profile.layers or any(c in profile.layers for c in second):
            raise ProfileError(f"{where}: a layer key cannot be part of a chord")
        profile.chords[code] = second
    if any(c in profile.layers for c in profile.double_press):
        raise ProfileError("[double_press]: a layer key cannot have a double press")
    return profile


def load_profile(path):
    try:
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
    except FileNotFoundError:
        raise ProfileError(f"profile not found: {path}")
    except tomllib.TOMLDecodeError as exc:
        raise ProfileError(f"{path}: invalid TOML: {exc}")
    try:
        return parse_profile(data, source=path)
    except ProfileError as exc:
        raise ProfileError(f"{path}: {exc}")
