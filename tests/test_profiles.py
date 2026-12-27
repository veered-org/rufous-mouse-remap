"""Profile loader and generic-logic tests. No device access, no uinput."""
import importlib.util
import os
import sys
import tempfile
import tomllib
import unittest
from importlib.machinery import SourceFileLoader

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from evdev import ecodes as e  # noqa: E402

from remap_logic import Remapper  # noqa: E402
from remap_profile import ProfileError, load_profile, parse_profile  # noqa: E402

P, S = ("pass",), ("swallow",)
KEY, REL = e.EV_KEY, e.EV_REL


def parse(text):
    return parse_profile(tomllib.loads(text))


class LoaderTests(unittest.TestCase):
    def test_bundled_profiles_load(self):
        d = os.path.join(ROOT, "profiles")
        names = sorted(f for f in os.listdir(d) if f.endswith(".toml"))
        self.assertIn("evoluent-verticalmouse-d.toml", names)
        self.assertIn("generic-example.toml", names)
        for f in names:
            load_profile(os.path.join(d, f))

    def test_evoluent_profile_contents(self):
        p = load_profile(os.path.join(ROOT, "profiles", "evoluent-verticalmouse-d.toml"))
        self.assertEqual((p.device.vendor, p.device.product), (0x1A7C, 0x0197))
        self.assertEqual(p.scroll_divisor, 1.6)
        self.assertAlmostEqual(p.click_gap, 0.05)
        self.assertEqual(p.buttons[e.BTN_MIDDLE], ("click", 2))
        self.assertEqual(set(p.layers), {e.BTN_EXTRA})
        self.assertEqual(p.layers[e.BTN_EXTRA].tap, ("key", e.KEY_PLAY))

    def test_layer_key_cannot_be_chorded_or_double_pressed(self):
        base = '[device]\nname = "x"\n[layers.BTN_EXTRA]\ntap = { key = "KEY_PLAY" }\n'
        for extra in ('[chords.BTN_EXTRA]\nBTN_SIDE = "disable"',
                      '[chords.BTN_LEFT]\nBTN_EXTRA = "disable"',
                      '[chords.BTN_LEFT]\nBTN_LEFT = "disable"',
                      '[double_press]\nBTN_EXTRA = { key = "KEY_F5" }'):
            with self.assertRaises(ProfileError):
                parse(base + extra)

    def test_action_forms(self):
        p = parse('''
[device]
name = "x"
[buttons]
BTN_LEFT = "pass"
BTN_RIGHT = "disable"
BTN_MIDDLE = { click = 2 }
BTN_SIDE = { button = "BTN_MIDDLE" }
BTN_EXTRA = { key = "KEY_PLAYPAUSE" }
BTN_FORWARD = { hold_key = "KEY_LEFTCTRL" }
BTN_BACK = { combo = ["KEY_LEFTCTRL", "KEY_C"] }
"280" = { exec = ["notify-send", "hi"] }
''')
        self.assertEqual(p.buttons, {
            e.BTN_LEFT: ("pass",), e.BTN_RIGHT: ("swallow",), e.BTN_MIDDLE: ("click", 2),
            e.BTN_SIDE: ("btn", e.BTN_MIDDLE), e.BTN_EXTRA: ("key", e.KEY_PLAYPAUSE),
            e.BTN_FORWARD: ("keystate", e.KEY_LEFTCTRL),
            e.BTN_BACK: ("combo", [e.KEY_LEFTCTRL, e.KEY_C]),
            280: ("exec", ["notify-send", "hi"]),
        })
        self.assertEqual(p.scroll_divisor, 1)

    def test_device_matching(self):
        p = parse('[device]\nname = "vertical"\nvendor = 0x1a7c\n')
        self.assertTrue(p.device.matches("Kingsis Evoluent VerticalMouse D", 0x1A7C, 0x197))
        self.assertFalse(p.device.matches("Kingsis Evoluent VerticalMouse D", 0x046D, 0x197))
        self.assertFalse(p.device.matches("Other Mouse", 0x1A7C, 0x197))
        with tempfile.NamedTemporaryFile() as fh:
            q = parse(f'[device]\npath = "{fh.name}"\n')
            self.assertTrue(q.device.matches("anything", 1, 2, fh.name))
            self.assertFalse(q.device.matches("anything", 1, 2, "/nonexistent"))

    def assertError(self, text, fragment):
        with self.assertRaises(ProfileError) as cm:
            parse(text)
        self.assertIn(fragment, str(cm.exception))

    def test_errors(self):
        self.assertError('[buttons]\nBTN_LEFT = "pass"\n', "[device] section is required")
        self.assertError("[device]\n", "needs at least one of")
        self.assertError('[device]\nname="x"\nserial="1"\n', "unknown field")
        self.assertError('[device]\nname="x"\n[buttons]\nBTN_NOPE = "pass"\n', "unknown evdev name")
        self.assertError('[device]\nname="x"\n[buttons]\nKEY_A = "pass"\n', "must start with BTN_")
        self.assertError('[device]\nname="x"\n[buttons]\nBTN_LEFT = "maybe"\n', "action must be")
        self.assertError('[device]\nname="x"\n[buttons]\nBTN_LEFT = { click = 9 }\n', "1 to 5")
        self.assertError('[device]\nname="x"\n[buttons]\nBTN_LEFT = { exec = "rm -rf /" }\n',
                         "list of strings")
        self.assertError('[device]\nname="x"\n[buttons]\nBTN_LEFT = { key = "KEY_A", click = 1 }\n',
                         "exactly one")
        self.assertError('[device]\nname="x"\n[buttons]\nBTN_LEFT = { combo = ["BTN_LEFT"] }\n',
                         "must start with KEY_")
        self.assertError('[device]\nname="x"\n[options]\nscroll_divisor = 0\n', "scroll_divisor")
        self.assertError('[device]\nname="x"\n[buttons]\nBTN_EXTRA = "pass"\n'
                         '[layers.BTN_EXTRA]\ntap = { key = "KEY_A" }\n', "also mapped")
        self.assertError('[device]\nname="x"\n[layers.BTN_EXTRA]\ntap = { button = "BTN_LEFT" }\n',
                         "needs a button that is held")
        self.assertError('[device]\nname="x"\n[layers.BTN_EXTRA.buttons]\nBTN_EXTRA = "pass"\n',
                         "cannot map itself")
        self.assertError('[device]\nname="x"\n[extra]\n', "unknown top-level")

    def test_load_profile_errors_name_the_file(self):
        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as fh:
            fh.write("[device\n")
        try:
            with self.assertRaises(ProfileError) as cm:
                load_profile(fh.name)
            self.assertIn(fh.name, str(cm.exception))
            self.assertIn("invalid TOML", str(cm.exception))
        finally:
            os.unlink(fh.name)
        with self.assertRaises(ProfileError):
            load_profile("/nonexistent/profile.toml")


class GenericLogicTests(unittest.TestCase):
    def test_hold_key_follows_button(self):
        p = parse('[device]\nname="x"\n[buttons]\nBTN_SIDE = { hold_key = "KEY_LEFTCTRL" }\n')
        r = Remapper(p)
        out = [a for ev in [(KEY, e.BTN_SIDE, 1), (KEY, e.BTN_SIDE, 0)] for a in r.handle(*ev)]
        self.assertEqual(out, [("keystate", e.KEY_LEFTCTRL, 1), S, ("keystate", e.KEY_LEFTCTRL, 0), S])

    def test_disable_swallows_both(self):
        p = parse('[device]\nname="x"\n[buttons]\nBTN_SIDE = "disable"\n')
        r = Remapper(p)
        self.assertEqual(r.handle(KEY, e.BTN_SIDE, 1) + r.handle(KEY, e.BTN_SIDE, 0), [S, S])

    def test_coarse_only_wheel_divided(self):
        p = parse('[device]\nname="x"\n[options]\nscroll_divisor = 2\n')
        r = Remapper(p, has_hi_res=False)
        out = []
        for _ in range(4):
            out.extend(r.handle(REL, e.REL_WHEEL, 1))
        self.assertEqual(out, [S, ("rel", e.REL_WHEEL, 1), S, S, ("rel", e.REL_WHEEL, 1), S])

    def test_layer_without_scroll_leaves_wheel_alone(self):
        p = parse('[device]\nname="x"\n[layers.BTN_EXTRA]\ntap = { key = "KEY_MUTE" }\n')
        r = Remapper(p)
        self.assertEqual(r.handle(KEY, e.BTN_EXTRA, 1), [S])
        self.assertEqual(r.handle(REL, e.REL_WHEEL, 1), [P])
        self.assertEqual(r.handle(KEY, e.BTN_EXTRA, 0), [("key", e.KEY_MUTE), S])

    def test_unmapped_button_during_layer_uses_normal_mapping(self):
        p = parse('[device]\nname="x"\n[buttons]\nBTN_MIDDLE = { click = 2 }\n'
                  '[layers.BTN_EXTRA]\ntap = { key = "KEY_MUTE" }\n'
                  '[layers.BTN_EXTRA.buttons]\nBTN_LEFT = { key = "KEY_VOLUMEDOWN" }\n')
        r = Remapper(p)
        seq = [(KEY, e.BTN_EXTRA, 1), (KEY, e.BTN_MIDDLE, 1), (KEY, e.BTN_MIDDLE, 0),
               (KEY, e.BTN_EXTRA, 0)]
        out = [a for ev in seq for a in r.handle(*ev)]
        # the middle click did not "use" the layer, so the tap still fires
        self.assertEqual(out, [S, ("click", 2), S, S, ("key", e.KEY_MUTE), S])

    def test_layer_button_hold_released_after_layer(self):
        p = parse('[device]\nname="x"\n[layers.BTN_EXTRA.buttons]\nBTN_LEFT = { button = "BTN_RIGHT" }\n')
        r = Remapper(p)
        seq = [(KEY, e.BTN_EXTRA, 1), (KEY, e.BTN_LEFT, 1), (KEY, e.BTN_EXTRA, 0), (KEY, e.BTN_LEFT, 0)]
        out = [a for ev in seq for a in r.handle(*ev)]
        self.assertEqual(out, [S, ("btn", e.BTN_RIGHT, 1), S, S, ("btn", e.BTN_RIGHT, 0), S])


class DaemonCliTests(unittest.TestCase):
    """Only paths that fail before any device is opened."""

    def load(self):
        loader = SourceFileLoader("mouse_remap_cli", os.path.join(ROOT, "mouse-remap"))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)
        return mod

    def test_invalid_profile_exits_2(self):
        mod = self.load()
        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as fh:
            fh.write('[device]\nname = "x"\n[buttons]\nBTN_LEFT = { click = 0 }\n')
        try:
            import io
            import contextlib
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(mod.main(["--check", "--profile", fh.name]), 2)
            self.assertIn("1 to 5", err.getvalue())
        finally:
            os.unlink(fh.name)


class InstallerTests(unittest.TestCase):
    """install.sh / uninstall.sh against a throwaway HOME. The service is not
    enabled and no device is probed."""

    def test_install_uninstall(self):
        import subprocess
        with tempfile.TemporaryDirectory() as home:
            cfg = os.path.join(home, ".config")
            env = {"HOME": home, "XDG_CONFIG_HOME": cfg,
                   "XDG_DATA_HOME": os.path.join(home, ".local", "share"),
                   "PATH": "/usr/bin:/bin"}
            r = subprocess.run(["bash", os.path.join(ROOT, "install.sh"),
                                "--profile", "evoluent-verticalmouse-d"],
                               env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("profile ok", r.stdout)
            self.assertNotIn("device:", r.stdout)
            conf = os.path.join(cfg, "cosmic-tools", "mouse-remap.toml")
            self.assertEqual(load_profile(conf).device.vendor, 0x1A7C)
            self.assertTrue(os.path.exists(os.path.join(cfg, "systemd", "user",
                                                        "mouse-remap.service")))
            self.assertTrue(os.path.islink(os.path.join(home, ".local", "bin", "mouse-remap")))
            # a stub systemctl keeps uninstall away from the real user manager
            stub = os.path.join(home, "stub-bin")
            os.makedirs(stub)
            with open(os.path.join(stub, "systemctl"), "w") as fh:
                fh.write("#!/bin/sh\nexit 0\n")
            os.chmod(os.path.join(stub, "systemctl"), 0o755)
            env["PATH"] = stub + ":/usr/bin:/bin"
            r = subprocess.run(["/bin/bash", os.path.join(ROOT, "uninstall.sh")],
                               env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertFalse(os.path.lexists(os.path.join(home, ".local", "bin", "mouse-remap")))
            self.assertTrue(os.path.exists(conf))


if __name__ == "__main__":
    unittest.main()
