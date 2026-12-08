#!/usr/bin/python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Offline tests for the layout-pack format. No GTK, no uinput, no devices."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import hingeboard_packs as hp  # noqa: E402


def read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read().strip()


def write(tmp, name, data):
    path = os.path.join(tmp, name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)
    return path


class FormatTests(unittest.TestCase):
    def test_keyspec(self):
        self.assertEqual(hp.parse_keyspec("KEY_B"), ("KEY_B", ()))
        self.assertEqual(hp.parse_keyspec("shift+KEY_EQUAL"), ("KEY_EQUAL", ("KEY_LEFTSHIFT",)))
        self.assertEqual(hp.parse_keyspec("b"), ("KEY_B", ()))
        self.assertEqual(hp.parse_keyspec("ctrl+shift+z"), ("KEY_Z", ("KEY_LEFTCTRL", "KEY_LEFTSHIFT")))
        with self.assertRaises(hp.PackError):
            hp.parse_keyspec("shift+")
        with self.assertRaises(hp.PackError):
            hp.parse_keyspec("a+b")

    def test_key_label(self):
        self.assertEqual(hp.key_label("KEY_B"), "b")
        self.assertEqual(hp.key_label("shift+KEY_EQUAL"), "+")
        self.assertEqual(hp.key_label("KEY_MINUS"), "-")
        self.assertEqual(hp.key_label("KEY_ENTER"), "enter")

    def test_shipped_packs(self):
        ps = hp.PackSet([os.path.join(ROOT, "packs")])
        self.assertEqual(ps.errors, [], ps.errors)
        self.assertEqual(ps.ids(), ["blender", "blender-focus", "blender-nav", "quake-brush", "terminal"])

    def test_keyboard_base_pack(self):
        ps = hp.PackSet([os.path.join(ROOT, "packs")])
        pack = ps.get("blender-nav")
        self.assertEqual(pack.base, "keyboard")
        self.assertTrue(pack.fkeys)
        self.assertAlmostEqual(pack.strip_height, 0.24)
        items = pack.layout(720, 114)
        kinds = [kind for kind, *_ in items]
        self.assertEqual(kinds.count("pzone"), 2)
        self.assertTrue(any(kind == "pbtn" for kind in kinds))
        for kind, code, label, x, y, iw, ih in items:
            self.assertLessEqual(x + iw, 720.01, code)
            self.assertLessEqual(y + ih, 114.01, code)

    def test_keyboard_base_rejects_grid_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "bad.json", {
                "schema": 1, "id": "bad", "base": "keyboard",
                "grid": {"rows": [["a"]]},
                "buttons": {"a": {"action": {"key": "KEY_A"}}},
            })
            ps = hp.PackSet([tmp])
            self.assertTrue(any("uses the built-in rows" in e for e in ps.errors), ps.errors)

    def test_zone_needs_a_stick_action(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "bad.json", {
                "schema": 1, "id": "bad", "base": "keyboard",
                "items": [{"id": "z", "type": "zone", "x": 0, "y": 0, "w": 0.3, "h": 1,
                           "action": {"key": "KEY_A"}}],
            })
            ps = hp.PackSet([tmp])
            self.assertTrue(any("zone z" in e for e in ps.errors), ps.errors)

    def test_extends_and_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "base.json", {
                "schema": 1, "id": "base", "name": "Base",
                "grid": {"gap": 4, "rows": [["a"]]},
                "buttons": {"a": {"label": "A", "action": {"key": "KEY_A"}},
                            "b": {"label": "B", "action": {"key": "KEY_B"}}},
            })
            write(tmp, "child.json", {
                "schema": 1, "id": "child", "name": "Child", "extends": "base",
                "grid": {"rows": [["b"]]},
                "buttons": {"b": {"label": "Bee", "action": {"key": "KEY_C"}}},
            })
            ps = hp.PackSet([tmp])
            self.assertEqual(ps.errors, [])
            child = ps.get("child")
            self.assertEqual(child.grid["gap"], 4)                  # inherited option
            self.assertEqual(child.grid["rows"], [["b"]])           # replaced rows
            self.assertEqual(child.label("b"), "Bee")               # overridden button
            self.assertEqual(child.label("a"), "A")                 # inherited button
            self.assertEqual(child.action_for("b"), {"key": "KEY_C"})

    def test_cycle_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "a.json", {"schema": 1, "id": "a", "extends": "b"})
            write(tmp, "b.json", {"schema": 1, "id": "b", "extends": "a"})
            ps = hp.PackSet([tmp])
            self.assertTrue(any("cycle" in e for e in ps.errors), ps.errors)

    def test_bad_actions_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "bad.json", {
                "schema": 1, "id": "bad",
                "grid": {"rows": [["ghost"]]},
                "buttons": {
                    "missing": {"action": {"key": "KEY_NOT_A_KEY"}},
                    "two": {"action": {"key": "KEY_A", "text": "x"}},
                },
                "items": [{"id": "s", "type": "stick", "x": 1.4, "y": 0.5, "size": 0.05,
                           "action": {"stick": "keys"}}],
            })
            ps = hp.PackSet([tmp])
            joined = "\n".join(ps.errors)
            self.assertIn("unknown button", joined)
            self.assertIn("exactly one", joined)
            self.assertIn("outside 0..1", joined)
            self.assertIn("needs left", joined)


class LayoutTests(unittest.TestCase):
    def setUp(self):
        self.ps = hp.PackSet([os.path.join(ROOT, "packs")])

    def test_every_rect_is_inside_the_surface(self):
        for pid in self.ps.ids():
            pack = self.ps.get(pid)
            for w, h in ((490, 560), (654, 380), (300, 700)):
                # a keyboard-base pack is laid out in its bottom strip
                if pack.base == "keyboard":
                    items = pack.layout(w, h * pack.strip_height)
                else:
                    items = pack.layout(w, h)
                self.assertTrue(items)
                for kind, code, label, x, y, iw, ih in items:
                    self.assertIn(kind, ("pkey", "pbtn", "pstick", "pzone"))
                    self.assertGreater(iw, 0)
                    self.assertGreater(ih, 0)
                    self.assertGreaterEqual(x, -0.01, f"{pid} {code} x")
                    self.assertGreaterEqual(y, -0.01, f"{pid} {code} y")
                    self.assertLessEqual(x + iw, w + 0.01, f"{pid} {code} right")
                    self.assertLessEqual(y + ih, (h * pack.strip_height if pack.base == "keyboard" else h) + 0.01,
                                         f"{pid} {code} bottom")

    def test_quake_tools_and_blender_grid(self):
        quake = self.ps.get("quake-brush")
        codes = [it[1] for it in quake.layout(490, 560)]
        for code in ("select", "brush", "vertex", "clip", "face", "deselect",
                     "rotate", "scale", "grid-down", "grid-up", "view", "look",
                     "move", "aim"):
            self.assertIn(code, codes)
        self.assertEqual(len([c for c in codes if c in ("move", "aim")]), 2)   # two floating sticks
        blender = self.ps.get("blender")
        self.assertEqual(len(blender.layout(490, 560)), 32)     # 4 rows x 8 buttons

    def test_dpad_still_lays_out_four_arms(self):
        pack = hp.Pack({"schema": 1, "id": "d", "items": [
            {"id": "t", "type": "dpad", "x": 0.5, "y": 0.5, "size": 0.05,
             "actions": {"up": {"key": "KEY_1"}, "down": {"key": "KEY_2"},
                         "left": {"key": "KEY_3"}, "right": {"key": "KEY_4"}}}]})
        codes = [it[1] for it in pack.layout(490, 560)]
        self.assertEqual(sorted(codes), ["t.down", "t.left", "t.right", "t.up"])


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.ps = hp.PackSet([os.path.join(ROOT, "packs")])
        self.effects = []
        self.quake = self.ps.get("quake-brush")
        self.rt = hp.Runtime(self.quake, self.effects.extend)

    def test_tap_and_hold(self):
        self.rt.press("brush")
        self.assertEqual(self.effects, [{"ev": "keytap", "code": "KEY_B", "mods": []}])
        self.rt.press("deselect")
        self.assertEqual(self.effects[-1], {"ev": "keytap", "code": "KEY_ESC", "mods": []})
        # a hold action stays down until release
        rt = hp.Runtime(self.ps.get("terminal"), self.effects.extend)
        rt.press("cc")
        self.assertEqual(self.effects[-1], {"ev": "keytap", "code": "KEY_C",
                                            "mods": ["KEY_LEFTCTRL"]})

    def test_hold_key_orders_modifiers(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "hold.json", {
                "schema": 1, "id": "hold",
                "grid": {"rows": [["h"]]},
                "buttons": {"h": {"label": "H", "action": {"key": "shift+KEY_EQUAL", "hold": True}}},
            })
            pack = hp.PackSet([tmp]).get("hold")
            out = []
            rt = hp.Runtime(pack, out.extend)
            rt.press("h")
            self.assertEqual(out, [{"ev": "key", "code": "KEY_LEFTSHIFT", "down": True},
                                   {"ev": "key", "code": "KEY_EQUAL", "down": True}])
            out.clear()
            rt.release("h")
            self.assertEqual(out, [{"ev": "key", "code": "KEY_EQUAL", "down": False},
                                   {"ev": "key", "code": "KEY_LEFTSHIFT", "down": False}])

    def test_mouse_button_hold(self):
        self.rt.press("select")
        self.assertEqual(self.effects, [{"ev": "mousebtn", "code": "BTN_LEFT", "down": True}])
        self.effects.clear()
        self.rt.release("select")
        self.assertEqual(self.effects, [{"ev": "mousebtn", "code": "BTN_LEFT", "down": False}])

    def test_pack_switch_and_exec_and_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "acts.json", {
                "schema": 1, "id": "acts",
                "grid": {"rows": [["go", "run", "say", "macro"]]},
                "buttons": {
                    "go": {"action": {"pack": "terminal"}},
                    "run": {"action": {"exec": ["playerctl", "play-pause"]}},
                    "say": {"action": {"text": "hello"}},
                    "macro": {"action": {"macro": [{"key": "KEY_1"}, {"sleep_ms": 120},
                                                   {"text": "x"}, {"pack": "terminal"}]}},
                },
            })
            ps = hp.PackSet([tmp, os.path.join(ROOT, "packs")])
            self.assertEqual(ps.errors, [])
            out = []
            rt = hp.Runtime(ps.get("acts"), out.extend)
            rt.press("go")
            rt.press("run")
            rt.press("say")
            rt.press("macro")
            self.assertEqual(out, [
                {"ev": "pack", "id": "terminal"},
                {"ev": "exec", "argv": ["playerctl", "play-pause"]},
                {"ev": "text", "text": "hello"},
                {"ev": "keytap", "code": "KEY_1", "mods": []},
                {"ev": "sleep", "ms": 120},
                {"ev": "text", "text": "x"},
                {"ev": "pack", "id": "terminal"},
            ])

    def test_stick_keys_with_release_margin(self):
        self.rt.drag("move", -100, -100, 0, 0, 100)    # far up-left
        downs = [e for e in self.effects if e.get("down")]
        self.assertIn({"ev": "key", "code": "KEY_W", "down": True}, downs)
        self.assertIn({"ev": "key", "code": "KEY_A", "down": True}, downs)
        self.effects.clear()
        # 0.30 of the radius on the same side is below the 0.35 deadzone but
        # inside the hold margin: the key must stay down (no chatter)
        self.rt.drag("move", -30, 0, 0, 0, 100)
        self.assertEqual([e for e in self.effects if e["code"] in ("KEY_A", "KEY_D")], [])
        self.effects.clear()
        self.rt.drag("move", 80, 0, 0, 0, 100)
        self.assertIn({"ev": "key", "code": "KEY_A", "down": False}, self.effects)
        self.assertIn({"ev": "key", "code": "KEY_D", "down": True}, self.effects)
        self.effects.clear()
        self.rt.release("move")
        self.assertIn({"ev": "key", "code": "KEY_D", "down": False}, self.effects)

    def test_mouse_stick_moves_and_releases_after_delay(self):
        clock = [0.0]
        out = []
        rt = hp.Runtime(self.quake, out.extend, clock=lambda: clock[0])
        rt.drag("aim", 80, 0, 0, 0, 100)
        self.assertIn({"ev": "mousebtn", "code": "BTN_RIGHT", "down": True}, out)
        out.clear()
        clock[0] = 0.02
        rt.tick()
        moves = [e for e in out if e["ev"] == "mousemove"]
        self.assertTrue(moves and moves[0]["dx"] > 0 and abs(moves[0]["dy"]) < 0.001)
        out.clear()
        rt.drag("aim", 0, 0, 0, 0, 100)              # centred
        clock[0] = 0.10
        rt.tick()
        self.assertFalse([e for e in out if e["ev"] == "mousebtn"])  # still inside the delay
        clock[0] = 0.40
        rt.tick()
        self.assertIn({"ev": "mousebtn", "code": "BTN_RIGHT", "down": False}, out)

    def test_repeated_drag_does_not_leak_stick_mods(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "zones.json", {
                "schema": 1, "id": "zones",
                "items": [
                    {"id": "pan", "type": "zone", "x": 0.0, "y": 0.0, "w": 0.4, "h": 1.0,
                     "action": {"stick": "mouse", "hold": "middle", "mods": ["KEY_LEFTSHIFT"],
                                "deadzone": 0.1}},
                    {"id": "orbit", "type": "zone", "x": 0.6, "y": 0.0, "w": 0.4, "h": 1.0,
                     "action": {"stick": "mouse", "hold": "middle", "deadzone": 0.1}},
                ],
            })
            ps = hp.PackSet([tmp])
            self.assertEqual(ps.errors, [])
            out = []
            rt = hp.Runtime(ps.get("zones"), out.extend)
            shift, _ = hp.parse_keyspec("KEY_LEFTSHIFT")
            rt.press("pan")
            for step in (0.1, 0.2, 0.3, 0.4):           # every touch move re-enters the hold
                rt.drag("pan", step, 0.5, 0.0, 0.5, 0.5)
            rt.release("pan")
            self.assertEqual([e for e in out if e["ev"] == "key" and e["code"] == shift and not e["down"]],
                             [{"ev": "key", "code": shift, "down": False}])
            self.assertEqual(len([e for e in out if e["ev"] == "mousebtn" and not e["down"]]), 1)
            out.clear()
            rt.press("orbit")
            rt.drag("orbit", 0.8, 0.5, 0.6, 0.5, 0.4)
            self.assertEqual([e for e in out if e["ev"] == "key" and e["code"] == shift], [])
            self.assertEqual([e for e in out if e["ev"] == "mousebtn" and e["down"]],
                             [{"ev": "mousebtn", "code": "BTN_MIDDLE", "down": True}])

    def test_mod_latch_applies_to_the_next_key_and_clears(self):
        pack = hp.Pack({"schema": 1, "id": "m", "items": [
            {"id": "shift", "type": "button", "x": 0.2, "y": 0.2, "size": 0.1, "action": {"mod": "shift"}},
            {"id": "g", "type": "button", "x": 0.5, "y": 0.5, "size": 0.1, "action": {"key": "KEY_G"}},
            {"id": "dup", "type": "button", "x": 0.8, "y": 0.8, "size": 0.1, "action": {"key": "shift+KEY_D"}},
        ]})
        out = []
        rt = hp.Runtime(pack, out.extend)
        rt.press("shift")
        self.assertTrue(rt.is_mod_latched("shift"))
        rt.press("g")
        self.assertEqual(out[-1], {"ev": "keytap", "code": "KEY_G", "mods": ["KEY_LEFTSHIFT"]})
        self.assertFalse(rt.is_mod_latched("shift"))
        rt.press("shift")
        rt.press("dup")
        self.assertEqual(out[-1], {"ev": "keytap", "code": "KEY_D", "mods": ["KEY_LEFTSHIFT"]})

    def test_mouse_toggle_latches(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "tog.json", {
                "schema": 1, "id": "tog",
                "items": [{"id": "m3", "type": "button", "x": 0.5, "y": 0.5, "size": 0.1,
                           "action": {"mouse": "middle", "toggle": True}}],
            })
            ps = hp.PackSet([tmp])
            self.assertEqual(ps.errors, [])
            out = []
            rt = hp.Runtime(ps.get("tog"), out.extend)
            rt.press("m3")
            self.assertEqual(out, [{"ev": "mousebtn", "code": "BTN_MIDDLE", "down": True}])
            out.clear(); rt.release("m3")
            self.assertEqual(out, [])                    # lifting does not release a toggle
            self.assertTrue(rt.is_toggled("m3"))
            rt.press("m3")
            self.assertEqual(out, [{"ev": "mousebtn", "code": "BTN_MIDDLE", "down": False}])
            self.assertFalse(rt.is_toggled("m3"))

    def test_pad_stick_writes_axes(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "pad.json", {
                "schema": 1, "id": "pad",
                "items": [{"id": "s", "type": "stick", "x": 0.5, "y": 0.5, "size": 0.1,
                           "action": {"stick": "pad", "axes": ["ABS_X", "ABS_Y"]}}],
            })
            ps = hp.PackSet([tmp])
            self.assertEqual(ps.errors, [])
            out = []
            rt = hp.Runtime(ps.get("pad"), out.extend)
            rt.drag("s", 50, -25, 0, 0, 100)
            self.assertIn({"ev": "abs", "axis": "ABS_X", "value": 16383}, out)
            self.assertIn({"ev": "abs", "axis": "ABS_Y", "value": 8191}, out)

    def test_release_all_clears_everything(self):
        self.rt.press("select")
        self.rt.drag("move", 0, -100, 0, 0, 100)
        self.effects.clear()
        self.rt.release_all()
        codes = {(e["code"], e["down"]) for e in self.effects if e["ev"] in ("key", "mousebtn")}
        self.assertIn(("BTN_LEFT", False), codes)
        self.assertIn(("KEY_W", False), codes)


class StateAndMatchTests(unittest.TestCase):
    def test_state_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = os.environ.get("XDG_STATE_HOME")
            os.environ["XDG_STATE_HOME"] = tmp
            try:
                self.assertEqual(hp.read_state(), "keys")
                self.assertIsNone(hp.read_last_pack())
                hp.write_state("quake-brush")
                hp.write_last_pack("quake-brush")
                self.assertEqual(hp.read_state(), "quake-brush")
                self.assertEqual(hp.read_last_pack(), "quake-brush")
                # leaving a pack keeps the way back
                hp.write_state("keys")
                self.assertEqual(hp.read_state(), "keys")
                self.assertEqual(hp.read_last_pack(), "quake-brush")
            finally:
                if old is None:
                    os.environ.pop("XDG_STATE_HOME", None)
                else:
                    os.environ["XDG_STATE_HOME"] = old

    def test_match_priority(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "low.json", {"schema": 1, "id": "low", "match": {"app_ids": ["^Foo$"], "priority": 1}})
            write(tmp, "high.json", {"schema": 1, "id": "high", "match": {"titles": ["Foo"], "priority": 9}})
            ps = hp.PackSet([tmp])
            self.assertEqual(ps.match("Foo", None).id, "low")
            self.assertEqual(ps.match("Foo", "Foo window").id, "high")
            self.assertIsNone(ps.match("Bar", "Bar"))

    def test_next_id_wraps(self):
        with tempfile.TemporaryDirectory() as tmp:
            for pid in ("a", "b", "c"):
                write(tmp, f"{pid}.json", {"schema": 1, "id": pid})
            ps = hp.PackSet([tmp])
            self.assertEqual(ps.next_id("a"), "b")
            self.assertEqual(ps.next_id("c"), "a")
            self.assertEqual(ps.next_id("missing"), "a")


class CliTests(unittest.TestCase):
    def test_list_and_validate(self):
        exe = os.path.join(ROOT, "hb-packs")
        out = subprocess.run([sys.executable, exe, "validate"], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("5 pack(s) checked", out.stdout)
        out = subprocess.run([sys.executable, exe, "list"], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("quake-brush", out.stdout)
        out = subprocess.run([sys.executable, exe, "match", "--app-id", "TrenchBroom"],
                             capture_output=True, text=True)
        self.assertEqual(out.stdout.strip(), "quake-brush")

    def test_use_remembers_the_last_pack(self):
        exe = os.path.join(ROOT, "hb-packs")
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, XDG_STATE_HOME=tmp)
            out = subprocess.run([sys.executable, exe, "use", "terminal"], capture_output=True,
                                 text=True, env=env)
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            self.assertEqual(read_text(os.path.join(tmp, "hingeboard", "pack")), "terminal")
            self.assertEqual(read_text(os.path.join(tmp, "hingeboard", "last-pack")), "terminal")
            out = subprocess.run([sys.executable, exe, "use", "keys"], capture_output=True,
                                 text=True, env=env)
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            self.assertEqual(read_text(os.path.join(tmp, "hingeboard", "pack")), "keys")
            self.assertEqual(read_text(os.path.join(tmp, "hingeboard", "last-pack")), "terminal")


if __name__ == "__main__":
    unittest.main()
