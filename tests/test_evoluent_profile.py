"""Every gesture of the bundled Evoluent VerticalMouse D profile, no hardware.

    python3 -m unittest discover -s tests -v
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from evdev import ecodes as e  # noqa: E402

from remap_logic import HI_RES_PER_NOTCH, Remapper  # noqa: E402
from remap_profile import load_profile  # noqa: E402

PROFILE = load_profile(os.path.join(ROOT, "profiles", "evoluent-verticalmouse-d.toml"))
LEFT, RIGHT, MIDDLE, SIDE_TOP, WHEEL, SIDE_BOTTOM = 272, 273, 274, 275, 276, 277
VOLUME_DOWN = ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "5%-"]
VOLUME_UP = ["wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", "5%+"]
WORKSPACE = [e.KEY_LEFTMETA, e.KEY_W]
KEY, REL = e.EV_KEY, e.EV_REL
P, S = ("pass",), ("swallow",)
DIVISOR = PROFILE.scroll_divisor
FINE = int(HI_RES_PER_NOTCH / DIVISOR)


def feed(events, remapper=None):
    r = remapper or Remapper(PROFILE)
    out = []
    for ev in events:
        out.extend(r.handle(*ev))
    return out


def notch(direction):
    return [(REL, e.REL_WHEEL_HI_RES, direction * HI_RES_PER_NOTCH), (REL, e.REL_WHEEL, direction)]


def scrolled(actions):
    fine = sum(a[2] for a in actions if a[0] == "rel" and a[1] == e.REL_WHEEL_HI_RES)
    coarse = sum(a[2] for a in actions if a[0] == "rel" and a[1] == e.REL_WHEEL)
    return fine, coarse


class Gestures(unittest.TestCase):
    def check(self, events, expect):
        self.assertEqual(feed(events), expect)

    # the six buttons on their own
    def test_left_is_plain_click(self):
        self.check([(KEY, LEFT, 1), (KEY, LEFT, 0)], [P, P])

    def test_middle_is_double_click(self):
        self.check([(KEY, MIDDLE, 1), (KEY, MIDDLE, 0)], [("click", 2), S, S])

    def test_right_is_triple_click(self):
        self.check([(KEY, RIGHT, 1), (KEY, RIGHT, 0)], [S, ("click", 3), S])

    def test_side_top_is_hold_aware_right_click(self):
        self.check([(KEY, SIDE_TOP, 1), (KEY, SIDE_TOP, 0)],
                   [("btn", e.BTN_RIGHT, 1), S, ("btn", e.BTN_RIGHT, 0), S])

    def test_side_bottom_is_workspace_overview(self):
        self.check([(KEY, SIDE_BOTTOM, 1), (KEY, SIDE_BOTTOM, 0)], [("combo", WORKSPACE), S, S])

    def test_wheel_tap_is_play_pause(self):
        self.check([(KEY, WHEEL, 1), (KEY, WHEEL, 0)], [S, ("key", e.KEY_PLAY), S])

    # left held + side top = back
    def test_left_held_side_top_is_back(self):
        self.check([(KEY, LEFT, 1), (KEY, SIDE_TOP, 1), (KEY, SIDE_TOP, 0), (KEY, LEFT, 0)],
                   [P, ("btn", e.BTN_SIDE, 1), S, ("btn", e.BTN_SIDE, 0), S, P])

    def test_side_top_after_left_released_is_right_click(self):
        self.check([(KEY, LEFT, 1), (KEY, LEFT, 0), (KEY, SIDE_TOP, 1), (KEY, SIDE_TOP, 0)],
                   [P, P, ("btn", e.BTN_RIGHT, 1), S, ("btn", e.BTN_RIGHT, 0), S])

    def test_back_releases_cleanly_if_left_goes_first(self):
        self.check([(KEY, LEFT, 1), (KEY, SIDE_TOP, 1), (KEY, LEFT, 0), (KEY, SIDE_TOP, 0)],
                   [P, ("btn", e.BTN_SIDE, 1), S, P, ("btn", e.BTN_SIDE, 0), S])

    def test_volume_down_left_does_not_arm_back(self):
        self.check([(KEY, WHEEL, 1), (KEY, LEFT, 1), (KEY, SIDE_TOP, 1)],
                   [S, ("exec", VOLUME_DOWN), S, ("btn", e.BTN_RIGHT, 1), S])

    # right held + side top = close
    def test_right_held_side_top_is_close(self):
        close = ("combo", [e.KEY_LEFTCTRL, e.KEY_W])
        self.check([(KEY, RIGHT, 1), (KEY, SIDE_TOP, 1), (KEY, SIDE_TOP, 0), (KEY, RIGHT, 0)],
                   [S, close, S, S, S])
        self.check([(KEY, RIGHT, 1), (KEY, SIDE_TOP, 1), (KEY, RIGHT, 0), (KEY, SIDE_TOP, 0)],
                   [S, close, S, S, S])

    def test_right_works_normally_after_close(self):
        r = Remapper(PROFILE)
        feed([(KEY, RIGHT, 1), (KEY, SIDE_TOP, 1), (KEY, SIDE_TOP, 0), (KEY, RIGHT, 0)], r)
        self.assertEqual(feed([(KEY, RIGHT, 1), (KEY, RIGHT, 0)], r), [S, ("click", 3), S])

    # two quick middle presses = F5
    def middle_at(self, *times):
        return feed([ev for t in times
                     for ev in ((KEY, MIDDLE, 1, t), (KEY, MIDDLE, 0, t + 0.05))])

    def test_double_middle_is_refresh(self):
        self.assertEqual(self.middle_at(10, 10.3), [("click", 2), S, S, ("key", e.KEY_F5), S, S])

    def test_slow_middle_presses_stay_double_clicks(self):
        self.assertEqual(self.middle_at(10, 10.5), [("click", 2), S, S] * 2)

    def test_third_middle_press_starts_fresh(self):
        self.assertEqual(self.middle_at(10, 10.2, 10.4),
                         [("click", 2), S, S, ("key", e.KEY_F5), S, S, ("click", 2), S, S])

    # the wheel-held layer
    def test_wheel_left_volume_down(self):
        self.check([(KEY, WHEEL, 1), (KEY, LEFT, 1), (KEY, LEFT, 0), (KEY, WHEEL, 0)],
                   [S, ("exec", VOLUME_DOWN), S, S, S])

    def test_wheel_right_volume_up(self):
        self.check([(KEY, WHEEL, 1), (KEY, RIGHT, 1), (KEY, RIGHT, 0), (KEY, WHEEL, 0)],
                   [S, ("exec", VOLUME_UP), S, S, S])

    def test_wheel_scroll_down_page_down(self):
        self.check([(KEY, WHEEL, 1), (REL, e.REL_WHEEL_HI_RES, -120), (REL, e.REL_WHEEL, -1),
                    (KEY, WHEEL, 0)],
                   [S, S, ("key", e.KEY_PAGEDOWN), S, S])

    def test_wheel_scroll_up_page_up(self):
        self.check([(KEY, WHEEL, 1), (REL, e.REL_WHEEL_HI_RES, 120), (REL, e.REL_WHEEL, 1),
                    (KEY, WHEEL, 0)],
                   [S, S, ("key", e.KEY_PAGEUP), S, S])

    def test_repeated_volume_up_no_play_pause_leak(self):
        self.check([(KEY, WHEEL, 1), (KEY, RIGHT, 1), (KEY, RIGHT, 0),
                    (KEY, RIGHT, 1), (KEY, RIGHT, 0), (KEY, WHEEL, 0)],
                   [S, ("exec", VOLUME_UP), S, S, ("exec", VOLUME_UP), S, S, S])

    # plain scrolling, slowed down
    def test_one_notch_scrolls_a_fraction(self):
        self.check(notch(-1), [("rel", e.REL_WHEEL_HI_RES, -FINE), S, S])

    def test_notches_add_up(self):
        n = 20
        fine, coarse = scrolled(feed([ev for _ in range(n) for ev in notch(1)]))
        want = n * HI_RES_PER_NOTCH / DIVISOR
        self.assertLessEqual(abs(fine - want), 1)
        self.assertEqual(coarse, int(fine / HI_RES_PER_NOTCH))

    def test_reversing_starts_fresh_notch(self):
        r = Remapper(PROFILE)
        feed(notch(-1), r)
        self.assertEqual(scrolled(feed(notch(1), r)), (FINE, 0))

    # things that must not change
    def test_motion_passes(self):
        self.check([(REL, e.REL_X, 5), (REL, e.REL_Y, -3)], [P, P])

    def test_drag_stays_drag(self):
        self.check([(KEY, LEFT, 1), (REL, e.REL_X, 10), (KEY, LEFT, 0)], [P, P, P])

    # edge cases
    def test_wheel_released_before_modified_button(self):
        self.check([(KEY, WHEEL, 1), (KEY, LEFT, 1), (KEY, WHEEL, 0), (KEY, LEFT, 0)],
                   [S, ("exec", VOLUME_DOWN), S, S, S])

    def test_autorepeat_swallowed(self):
        self.check([(KEY, RIGHT, 1), (KEY, RIGHT, 2), (KEY, RIGHT, 0)], [S, S, ("click", 3), S])

    def test_scroll_then_release_wheel_no_play_pause(self):
        self.check([(KEY, WHEEL, 1), (REL, e.REL_WHEEL, -1), (KEY, WHEEL, 0)],
                   [S, ("key", e.KEY_PAGEDOWN), S, S])

    def test_unowned_button_passes(self):
        self.check([(KEY, 278, 1), (KEY, 278, 0)], [P, P])

    def test_reset_clears_layer(self):
        r = Remapper(PROFILE)
        feed([(KEY, WHEEL, 1)], r)
        r.reset()
        self.assertEqual(feed([(KEY, LEFT, 1)], r), [P])


if __name__ == "__main__":
    unittest.main()
