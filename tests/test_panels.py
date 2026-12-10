#!/usr/bin/python3
"""Unit tests for the panel framework (docs/settings.md, Phase 1).

Imports the wiring smoke to reuse its fake gi/evdev harness; running the smoke
as an import side effect is intended - these tests want the same wired App.
The exit confirm is pinned to the pre-framework geometry, labels and timeout:
it must stay byte-identical to the "are you sure" panel it replaced.
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import hb_app_smoke as s            # module import runs the wiring smoke


class PanelFrameworkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app, cls.ns = s.app, s.ns

    def setUp(self):
        self.app.panel = None
        self.app.panel_timer = None

    def tearDown(self):
        self.app.panel = None
        self.app.panel_timer = None
        self.app.__dict__.pop("display_mode", None)   # reveal the real method again
        self.app.quitting = False

    def test_registry_shape(self):
        """Every registered panel is well-formed; a new pane is an entry."""
        PANELS = self.ns["PANELS"]
        self.assertIn("exit", PANELS)
        for pid, spec in PANELS.items():
            self.assertIn("title", spec, pid)
            controls = spec.get("controls")
            self.assertTrue(controls, pid)
            ids = [c["id"] for c in controls]
            self.assertEqual(len(ids), len(set(ids)), pid)
            for c in controls:
                self.assertIn(c["kind"], ("button", "toggle", "stepper", "tile"), (pid, c))
                self.assertIn("label", c, (pid, c))
            if "timeout_s" in spec:
                self.assertGreater(spec["timeout_s"], 0, pid)

    def test_exit_confirm_geometry_unchanged(self):
        """The exit panel reproduces the old confirm rects exactly."""
        w, h0 = 720.0, 474.0
        top = h0 * 0.14                      # keys mode: TOP_PAD fraction
        self.app.mode = "keys"
        self.app.open_panel("exit")
        self.assertEqual(self.app.panel, "exit")
        got = self.app.panel_items(w, h0)
        bw, bh, y = w * 0.34, h0 * 0.24, top + (h0 - top) * 0.52
        want = [("panel", ("exit", "yes"), "Switch", w * 0.12, y, bw, bh),
                ("panel", ("exit", "no"), "Cancel", w * 0.54, y, bw, bh)]
        self.assertEqual([it[:3] for it in got], [it[:3] for it in want])
        for g, wnt in zip(got, want):       # the centred row reproduces 0.12/0.54
            for a, b in zip(g[3:], wnt[3:]):
                self.assertAlmostEqual(a, b, places=6)

    def test_panel_is_modal(self):
        """While a panel is open only its controls are live; closing restores the keyboard."""
        self.app.open_panel("exit")
        items = self.app.items()
        self.assertEqual({it[0] for it in items}, {"panel"})
        self.assertEqual(len(items), 2)
        self.app.close_panel()
        kinds = {it[0] for it in self.app.items()}
        self.assertIn("key", kinds)

    def test_exit_bar_opens_panel_with_timeout(self):
        """The far-right bar entry opens the exit panel and arms its 6 s auto-cancel."""
        self.app.release(("bar", "exit", "", 0, 0, 10, 10))
        self.assertEqual(self.app.panel, "exit")
        ms, fn, _args = s.GLib.last_timeout
        self.assertEqual(ms, 6000)
        self.assertFalse(fn())               # one-shot; fires once and closes
        self.assertIsNone(self.app.panel)
        self.assertFalse(fn())               # a second (stale) fire is inert

    def test_cancel_closes_without_side_effects(self):
        self.app.open_panel("exit")
        kbd = s.UInput_log[0]
        kbd.writes.clear()
        self.app.release(self.app.items()[1])          # Cancel
        self.assertIsNone(self.app.panel)
        self.assertEqual(kbd.writes, [])
        self.assertFalse(getattr(self.app, "quitting", False))

    def test_switch_quits_cleanly(self):
        """Switch closes the panel and takes the clean Exit path."""
        self.app.display_mode = lambda mode: None      # never run the real script headless
        self.app.open_panel("exit")
        self.app.release(self.app.items()[0])         # Switch
        self.assertIsNone(self.app.panel)
        self.assertTrue(self.app.quitting)

    def test_unknown_control_and_panel_ids(self):
        self.app.open_panel("exit")
        self.app.panel_release("exit", "bogus")        # closes, does not quit
        self.assertIsNone(self.app.panel)
        self.assertFalse(getattr(self.app, "quitting", False))
        self.app.open_panel("nonexistent")            # a bad id is a no-op
        self.assertIsNone(self.app.panel)

    def test_stale_exit_timer_spares_another_panel(self):
        """A timer abandoned by a panel switch must not close the next panel."""
        self.app.open_panel("exit")
        _ms, stale, _args = s.GLib.last_timeout
        PANELS = self.ns["PANELS"]
        PANELS["probe"] = {"title": "probe",
                          "controls": [{"kind": "button", "id": "no", "label": "Close"}]}
        try:
            self.app.open_panel("probe")
            self.assertEqual(self.app.panel, "probe")
            self.assertIsNone(self.app.panel_timer)   # probe has no timeout
            stale()                                   # the abandoned exit timer fires late
            self.assertEqual(self.app.panel, "probe")
        finally:
            del PANELS["probe"]

    def test_panel_draws_in_neutral_colours(self):
        """The panel renders headlessly: title and buttons, white on black."""
        import cairo
        old_rot, self.ns["ROT"] = self.ns["ROT"], 0
        old_size = (self.app.area.w, self.app.area.h)
        self.app.area.w, self.app.area.h = 720, 474
        try:
            self.app.open_panel("exit")
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 720, 474)
            self.app.draw(self.app.area, cairo.Context(surf), 720, 474)
            surf.flush()
            data, stride = bytes(surf.get_data()), surf.get_stride()

            def px(x, y):
                i = int(y) * stride + int(x) * 4
                b, g, r, a = data[i:i + 4]
                return r, g, b

            h0, top = 474.0, 474.0 * 0.14
            y = int(top + (h0 - top) * 0.30)
            lit = sum(1 for x in range(0, 720, 4) if sum(px(x, y)) > 60)
            self.assertGreater(lit, 20, "the panel title did not render")
            # the Switch button's outline is the accent orange
            bx, by = int(720 * 0.12), int(top + (h0 - top) * 0.52)
            accents = sum(1 for x in range(bx, int(bx + 720 * 0.34), 2)
                          if abs(px(x, by)[0] - 242) < 60 and 80 < px(x, by)[1] < 200)
            self.assertGreater(accents, 4, "the accent outline did not render")
            self.app.close_panel()
        finally:
            self.ns["ROT"] = old_rot
            self.app.area.w, self.app.area.h = old_size


if __name__ == "__main__":
    unittest.main()
