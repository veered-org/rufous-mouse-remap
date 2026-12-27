"""Pure decision logic for mouse-remap. No device I/O, so it is testable.

Feed it (type, code, value) from the physical mouse; it returns a list of
actions for the daemon to perform:

    ("pass",)                  re-emit the original event unchanged
    ("swallow",)               drop the event
    ("rel", code, value)       emit a relative event (used to slow the wheel)
    ("click", n)               n synthetic left clicks
    ("btn", code, value)       press (1) or release (0) a mouse button
    ("keystate", code, value)  press (1) or release (0) a key, held with the button
    ("key", code)              tap a key on the virtual keyboard
    ("combo", [codes])         press codes in order, release in reverse
    ("exec", [argv])           run a command, fire-and-forget

Behaviour comes from a Profile (see remap_profile.py). A profile maps buttons to
actions, can divide the scroll wheel down, and can turn any button into a
"layer" key: while it is held, other buttons and the wheel get different
actions, and a clean tap (nothing else used) fires the layer's own tap action.
A chord is lighter than a layer: the held button keeps its normal action, and
only the listed second buttons change. If that normal action is a one-shot
(clicks, a key, a combo, a command) it waits for the release and is dropped when
the chord was used, so the chord does not also click what is under the pointer. A double press swaps the second of two
quick presses for another action; the first one still fires at once.
"""

import time

from evdev import ecodes as e

HI_RES_PER_NOTCH = 120

PASS = ("pass",)
SWALLOW = ("swallow",)


class Remapper:
    def __init__(self, profile, has_hi_res=True):
        self.profile = profile
        # Mice with REL_WHEEL_HI_RES send both streams; libinput reads the
        # hi-res one, so that is the one scaled. Mice without it get the
        # coarse stream scaled instead.
        self.has_hi_res = has_hi_res
        self.reset()

    def reset(self):
        """Clear all state. Called when the device disappears."""
        self.layer = None          # code of the held layer button, or None
        self.layer_used = False    # the held layer did something already
        # Buttons whose press we swallowed, so the release is swallowed too
        # and no dangling button-up leaks out.
        self.swallowed = set()
        # Buttons with a hold-aware mapping that is currently down: code -> action
        self.holding = {}
        self.hi_res_carry = 0.0
        self.coarse_carry = 0.0
        self.scroll_dir = 0
        self.chord_held = []       # chord buttons that are down, oldest first
        self.deferred = {}         # chord button -> action to fire on release
        self.last_press = {}       # double-press buttons: code -> time

    # compatibility names used by the daemon's debug log
    @property
    def wheel_held(self):
        return self.layer is not None

    @property
    def wheel_used(self):
        return self.layer_used

    def handle(self, type_, code, value, now=None):
        self.now = time.monotonic() if now is None else now
        if type_ == e.EV_REL:
            return self._rel(code, value)
        if type_ == e.EV_KEY:
            return self._key(code, value)
        return [PASS]  # sync, MSC_SCAN, everything else

    # -- wheel rotation ------------------------------------------------------
    def _rel(self, code, value):
        if code not in (e.REL_WHEEL, e.REL_WHEEL_HI_RES):
            return [PASS]

        if self.layer is not None:
            layer = self.profile.layers[self.layer]
            if layer.scroll_up is not None or layer.scroll_down is not None:
                # Both streams must be swallowed, or the app scrolls normally
                # on top of the layer action.
                self.layer_used = True
                if code == e.REL_WHEEL_HI_RES:
                    return [SWALLOW]  # the coarse REL_WHEEL carries the action
                act = layer.scroll_up if value > 0 else layer.scroll_down if value < 0 else None
                return ([act] if act else []) + [SWALLOW]

        return self._scroll(code, value)

    def _scroll(self, code, value):
        """Ordinary scrolling, divided down by the profile's scroll_divisor."""
        divisor = self.profile.scroll_divisor
        if divisor == 1:
            return [PASS]

        if not self.has_hi_res:
            if code != e.REL_WHEEL:
                return [PASS]
            if value and self.scroll_dir and (value > 0) != (self.scroll_dir > 0):
                self.coarse_carry = 0.0
            self.scroll_dir = value or self.scroll_dir
            self.coarse_carry += value / divisor
            whole = int(self.coarse_carry)
            if not whole:
                return [SWALLOW]
            self.coarse_carry -= whole
            return [("rel", e.REL_WHEEL, whole), SWALLOW]

        # The coarse stream is rebuilt from the scaled hi-res one below, so
        # the device's own REL_WHEEL never goes through and the two agree.
        if code == e.REL_WHEEL:
            return [SWALLOW]

        # Reversing direction starts fresh, so a half-finished notch from the
        # old direction cannot eat the first notch of the new one.
        if value and self.scroll_dir and (value > 0) != (self.scroll_dir > 0):
            self.hi_res_carry = 0.0
            self.coarse_carry = 0.0
        self.scroll_dir = value or self.scroll_dir

        self.hi_res_carry += value / divisor
        fine = int(self.hi_res_carry)  # truncates toward zero, so sign is safe
        if not fine:
            return [SWALLOW]
        self.hi_res_carry -= fine

        actions = []
        self.coarse_carry += fine
        while self.coarse_carry >= HI_RES_PER_NOTCH:
            self.coarse_carry -= HI_RES_PER_NOTCH
            actions.append(("rel", e.REL_WHEEL, 1))
        while self.coarse_carry <= -HI_RES_PER_NOTCH:
            self.coarse_carry += HI_RES_PER_NOTCH
            actions.append(("rel", e.REL_WHEEL, -1))
        actions.append(("rel", e.REL_WHEEL_HI_RES, fine))
        actions.append(SWALLOW)
        return actions

    # -- buttons -------------------------------------------------------------
    def _owned(self, code):
        p = self.profile
        return (code in p.buttons or code in p.layers
                or code in p.chords or code in p.double_press
                or any(code in second for second in p.chords.values())
                or any(code in layer.buttons for layer in p.layers.values()))

    def _key(self, code, value):
        if not self._owned(code):
            return [PASS]
        if value == 2:  # autorepeat; nothing here wants it
            return [SWALLOW]
        if code in self.profile.layers:
            return self._layer_button(code, value)
        if value == 1:
            return self._press(code)
        return self._release(code)

    def _layer_button(self, code, value):
        layer = self.profile.layers[code]
        if value == 1:
            if self.layer is None:
                self.layer = code
                self.layer_used = False
            else:
                # a second layer key while one is held acts as a used press
                self.layer_used = True
                self.swallowed.add(code)
            return [SWALLOW]
        if code in self.swallowed:
            self.swallowed.discard(code)
            return [SWALLOW]
        if self.layer != code:
            return [SWALLOW]
        used = self.layer_used
        self.layer = None
        self.layer_used = False
        if used or layer.tap is None:
            return [SWALLOW]
        return [layer.tap, SWALLOW]

    def _press(self, code):
        if self.layer is not None:
            layer = self.profile.layers[self.layer]
            if code in layer.buttons:
                self.layer_used = True
                return self._start(code, layer.buttons[code])
        for held in reversed(self.chord_held):
            second = self.profile.chords[held]
            if code in second:
                if held in self.deferred:
                    self.deferred[held] = SWALLOW
                return self._start(code, second[code])
        if code in self.profile.chords:
            self.chord_held.append(code)
        if code in self.profile.double_press:
            last = self.last_press.pop(code, None)
            if last is not None and self.now - last <= self.profile.double_press_window:
                return self._start(code, self.profile.double_press[code])
            self.last_press[code] = self.now  # a third press starts fresh
        if code in self.profile.buttons:
            return self._start(code, self.profile.buttons[code])
        return [PASS]

    def _start(self, code, action):
        kind = action[0]
        if code in self.chord_held and kind in ("click", "key", "combo", "exec"):
            self.deferred[code] = action
            return [SWALLOW]
        if kind == "pass":
            return [PASS]
        if kind == "btn":
            self.holding[code] = action
            return [("btn", action[1], 1), SWALLOW]
        if kind == "keystate":
            self.holding[code] = action
            return [("keystate", action[1], 1), SWALLOW]
        self.swallowed.add(code)
        if kind == "swallow":
            return [SWALLOW]
        return [action, SWALLOW]

    def _release(self, code):
        if code in self.chord_held:
            self.chord_held.remove(code)
        if code in self.deferred:
            action = self.deferred.pop(code)
            return [SWALLOW] if action == SWALLOW else [action, SWALLOW]
        if code in self.swallowed:
            self.swallowed.discard(code)
            return [SWALLOW]
        held = self.holding.pop(code, None)
        if held is not None:
            return [(held[0], held[1], 0), SWALLOW]
        action = self.profile.buttons.get(code)
        if action is None or action[0] == "pass":
            return [PASS]
        return [SWALLOW]
