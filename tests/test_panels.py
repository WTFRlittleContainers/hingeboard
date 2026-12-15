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
            if "rows" in spec:
                controls = [c for r in spec["rows"] for c in r["controls"]]
                self.assertTrue(controls, pid)
                for r in spec["rows"]:
                    for c in r["controls"]:
                        self.assertGreater(r.get("h", 0), 0, (pid, c))
                        if "w" in c:
                            self.assertGreater(c["w"], 0, (pid, c))
                        # the pin glyphs are drawn shapes: no label or dyn
                        self.assertTrue("label" in c or "dyn" in c or c.get("kind") == "pin", (pid, c))
            else:
                controls = spec.get("controls")
                self.assertTrue(controls, pid)
                self.assertIn("title", spec, pid)
            ids = [c["id"] for c in controls]
            self.assertEqual(len(ids), len(set(ids)), pid)
            for c in controls:
                self.assertIn(c["kind"], ("button", "toggle", "step", "label", "preview", "stepper", "tile", "joy", "pin", "wand"), (pid, c))
            if "timeout_s" in spec:
                self.assertGreater(spec["timeout_s"], 0, pid)

    def test_exit_confirm_layout(self):
        """The exit panel: three buttons (Switch | Cancel | Settings), centred row."""
        w, h0 = 720.0, 474.0
        top = h0 * 0.14                      # keys mode: TOP_PAD fraction
        self.app.mode = "keys"
        self.app.open_panel("exit")
        self.assertEqual(self.app.panel, "exit")
        got = self.app.panel_items(w, h0)
        bw, bh, y = w * 0.26, h0 * 0.24, top + (h0 - top) * 0.52
        want = [("panel", ("exit", "yes"), "Switch", w * 0.03, y, bw, bh),
                ("panel", ("exit", "no"), "Cancel", w * 0.37, y, bw, bh),
                ("panel", ("exit", "settings"), "Settings", w * 0.71, y, bw, bh)]
        self.assertEqual([it[:3] for it in got], [it[:3] for it in want])
        for g, wnt in zip(got, want):
            for a, b in zip(g[3:], wnt[3:]):
                self.assertAlmostEqual(a, b, places=6)

    def test_settings_entry_opens_appearance(self):
        """The exit panel's third control opens the Appearance pane, no timeout."""
        self.app.open_panel("exit")
        settings = next(it for it in self.app.items() if it[1] == ("exit", "settings"))
        self.app.release(settings)
        self.assertEqual(self.app.panel, "appearance")
        self.assertIsNone(self.app.panel_timer)     # the pane has no auto-cancel
        kinds = {it[0] for it in self.app.items()}
        self.assertEqual(kinds, {"panel"})

    def test_panel_is_modal(self):
        """While a panel is open only its controls are live; closing restores the keyboard."""
        self.app.open_panel("exit")
        items = self.app.items()
        self.assertEqual({it[0] for it in items}, {"panel"})
        self.assertEqual(len(items), 3)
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


class AppearancePaneTests(unittest.TestCase):
    """Tap-applies: every control writes its one-word file and re-applies.

    HOME is sandboxed for the whole class so the pane's writes land in a
    throwaway dir and this host's real config is never touched; the env
    overrides are cleared (then restored) so the file lane is what drives
    Style.apply().
    """
    @classmethod
    def setUpClass(cls):
        import hb_app_smoke as s
        cls.s, cls.app, cls.ns = s, s.app, s.ns
        cls.old = {k: os.environ.get(k) for k in
                   ("HOME", "HINGEBOARD_GLOW", "HINGEBOARD_NOISE", "HINGEBOARD_EROSION",
                    "HINGEBOARD_BAR_THEME", "HINGEBOARD_FONT_MASK",
                    "HINGEBOARD_GLOW_POWER", "HINGEBOARD_GLOW_SIZE")}
        import tempfile
        cls.home = tempfile.mkdtemp(prefix="hb-appear-")
        os.environ["HOME"] = cls.home
        for k in cls.old:
            if k != "HOME":
                os.environ.pop(k, None)
        cls.app.st.apply()

    @classmethod
    def tearDownClass(cls):
        for k, v in cls.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        cls.app.panel = None
        cls.app.st.apply()

    def setUp(self):
        self.app.panel = None
        self.app.panel_timer = None
        self.app.last_hold = 0.0
        self.cfg = os.path.join(self.home, ".config", "hingeboard")
        import shutil
        shutil.rmtree(os.path.join(self.cfg, "saved"), ignore_errors=True)  # §88's saved store
        self.ns["DIRTY"].clear()                     # the saved-mode buffer is per-test state
        # every shared knob word and the mode file go too: a test starts in
        # LIVE mode on a clean pool
        for f in ("glow", "mode") + self.ns["MODE_KNOBS"]:
            try:
                os.unlink(os.path.join(self.cfg, f))
            except OSError:
                pass
        self.app.st.apply()

    def word(self, name):
        """The knob's effective word under the current mode (§88: live reads
        the shared pool, saved the dirty buffer then the saved store)."""
        return self.ns["knob_file_word"](name) or None

    def release(self, cid):
        self.app.release(("panel", ("appearance", cid), "", 0, 0, 10, 10))

    def test_theme_step_writes_and_applies(self):
        self.assertEqual(self.app.st.style, "chromo")     # repo default, no files
        self.app.open_panel("appearance")
        self.release("theme-next")
        self.assertEqual(self.word("glow"), "chromo-ice")  # next in preset order
        self.assertEqual(self.app.st.style, "chromo-ice")  # applied live
        self.release("theme-prev")
        self.assertEqual(self.app.st.style, "chromo")
        self.release("theme-prev")                        # wraps around
        self.assertEqual(self.app.st.style, "amber")
        label = next(it for it in self.app.items() if it[1] == ("appearance", "theme"))[2]
        self.assertEqual(label, "amber")

    def test_incomplete_mark(self):
        themes = self.ns["GLOW_PRESETS"]
        self.assertIn("chromo-raised", themes)
        # walk the carousel until the incomplete theme is on show
        for _ in range(len(themes)):
            label = next(it for it in self.app.items() if it[1] == ("appearance", "theme"))[2] \
                if self.app.panel == "appearance" else None
            if label and "incomplete" in label:
                break
            if self.app.panel != "appearance":
                self.app.open_panel("appearance")
            self.release("theme-next")
        label = next(it for it in self.app.items() if it[1] == ("appearance", "theme"))[2]
        self.assertIn("incomplete", label)

    def test_noise_and_erosion_are_independent(self):
        """Both knobs own exactly their file; both may be active at once."""
        self.app.open_panel("appearance")
        # chromo default 0.6 -> +1 on the 0.1 ladder
        self.release("noise+")
        self.assertEqual(self.word("noise"), "0.7")
        self.assertEqual(self.app.st.noise, 0.7)
        # erosion takes over nothing: its own file, noise untouched
        self.release("erosion+")
        self.assertEqual(self.word("erosion"), "0.5")     # the ladder starts at 0.5 now
        self.assertEqual(self.word("noise"), "0.7")
        self.assertEqual(self.app.st.noise, 0.7)
        self.assertEqual(self.app.st.erosion, 0.5)
        # a second + steps the erosion ladder
        self.release("erosion+")
        self.assertEqual(self.word("erosion"), "1")
        self.assertEqual(self.app.st.erosion, 1.0)
        # erosion off removes its file; noise survives (§87: a fresh config
        # has no materialised pins - the knob's file is simply gone)
        self.release("erosion-")
        self.release("erosion-")
        self.assertIsNone(self.word("erosion"))
        self.assertEqual(self.app.st.erosion, 0)
        self.assertEqual(self.word("noise"), "0.7")
        self.assertEqual(self.app.st.noise, 0.7)
        # noise off is explicit and leaves erosion alone
        self.release("erosion+")
        for _ in range(12):
            self.release("noise-")
            if self.word("noise") == "off":
                break
        self.assertEqual(self.word("noise"), "off")
        self.assertEqual(self.app.st.noise, 0)
        self.assertEqual(self.word("erosion"), "0.5")
        self.assertEqual(self.app.st.erosion, 0.5)

    def test_stepper_ladders_clamp(self):
        self.app.open_panel("appearance")
        for _ in range(25):
            self.release("noise+")
        self.assertEqual(self.word("noise"), "2")      # the fine ladder now tops out at 2
        self.assertEqual(self.app.st.noise, 2)
        self.release("noise+")                        # already at the top: stays
        self.assertEqual(self.app.st.noise, 2)
        for _ in range(15):
            self.release("erosion+")
        self.assertEqual(self.word("erosion"), "8")
        self.assertEqual(self.app.st.erosion, 8)
        for _ in range(25):
            self.release("noise-")
        self.assertEqual(self.word("noise"), "off")    # the bottom is explicit off
        for _ in range(15):
            self.release("erosion-")
        self.assertIsNone(self.word("erosion"))    # the bottom removes the file

    def test_toggles_write_files(self):
        self.assertTrue(self.app.st.bar_theme)            # default follow, no file
        self.app.open_panel("appearance")
        self.release("bar")
        self.assertEqual(self.word("bar-theme"), "0")
        self.assertFalse(self.app.st.bar_theme)
        self.release("bar")
        self.assertEqual(self.word("bar-theme"), "1")
        self.assertTrue(self.app.st.bar_theme)
        # the mask chips flip ONE layer each in the element's mask set
        self.release("font-noise")                       # {} -> {noise}
        self.assertEqual(self.word("font-mask"), "noise")
        self.assertEqual(self.app.st.font_mask, "noise")
        self.release("font-erosion")                    # -> {noise, erosion}
        self.assertEqual(self.word("font-mask"), "erosion,noise")
        self.release("font-gradient")                   # -> all three
        self.assertEqual(self.word("font-mask"), "erosion,gradient,noise")
        self.release("font-noise")                      # -> {erosion, gradient}
        self.assertEqual(self.word("font-mask"), "erosion,gradient")
        self.release("font-erosion")
        self.release("font-gradient")
        self.assertEqual(self.word("font-mask"), "off")  # the empty set is explicit off
        self.release("fill-gradient")                   # the fill chips are independent
        self.assertEqual(self.word("fill-mask"), "gradient")
        self.assertEqual(self.app.st.fill_mask, "gradient")
        self.release("fill-gradient")
        self.assertEqual(self.word("fill-mask"), "off")
        # a legacy 'both' file still reads as the two-layer full set (through
        # the knob's routing: the pin file, which is what apply() reads)
        with open(os.path.join(self.cfg, "font-mask"), "w") as f:
            f.write("both\n")
        self.app.st.apply()
        self.assertEqual(self.app.st.font_mask, "both")

    def test_revert_cancels_this_pane(self):
        """Revert restores the knob files as they were when the pane opened
        (presence included) and stays open; Done still closes."""
        self.app.open_panel("appearance")
        self.release("noise+")                          # an edit on the pin file
        self.assertEqual(self.word("noise"), "0.7")     # chromo's default 0.6 + one grade
        self.release("revert")
        self.assertIsNone(self.word("noise"))            # restored to absent
        self.assertEqual(self.app.st.noise, 0.6)        # the chromo default again
        self.assertEqual(self.app.panel, "appearance")  # revert keeps the pane open
        self.release("theme-next")                       # a second edit round
        self.assertEqual(self.word("glow"), "chromo-ice")
        self.release("revert")
        self.assertIsNone(self.word("glow"))
        self.assertEqual(self.app.st.style, "chromo")
        self.release("done")                             # done still closes
        self.assertIsNone(self.app.panel)

    def test_env_override_badges_and_blocks(self):
        """Each knob's env gates only that knob; the others still write."""
        os.environ["HINGEBOARD_GLOW"] = "white"
        os.environ["HINGEBOARD_EROSION"] = "3"
        try:
            self.app.st.apply()
            self.app.open_panel("appearance")
            self.release("theme-next")
            self.assertIsNone(self.word("glow"))          # no losing file written
            self.assertEqual(self.app.st.style, "white")   # env still wins
            self.release("erosion+")
            self.assertIsNone(self.word("erosion"))        # its env owns it
            self.assertEqual(self.app.st.erosion, 3.0)
            self.release("noise+")                        # noise is NOT blocked by the erosion env
            self.assertEqual(self.word("noise"), "0.1")   # white's default is 0 -> first grade
            self.assertEqual(self.app.st.noise, 0.1)
            label = next(it for it in self.app.items() if it[1] == ("appearance", "theme"))[2]
            self.assertIn("[env]", label)
            elabel = next(it for it in self.app.items() if it[1] == ("appearance", "erosion-v"))[2]
            self.assertIn("env", elabel)
            nlabel = next(it for it in self.app.items() if it[1] == ("appearance", "noise-v"))[2]
            self.assertNotIn("env", nlabel)
        finally:
            os.environ.pop("HINGEBOARD_GLOW")
            os.environ.pop("HINGEBOARD_EROSION")
            self.app.st.apply()

    def test_done_closes(self):
        self.app.open_panel("appearance")
        self.release("done")
        self.assertIsNone(self.app.panel)

    def test_pane_draws_sample_and_controls(self):
        """Headless: the preview row renders the current theme's real colours."""
        import cairo
        old_rot, self.ns["ROT"] = self.ns["ROT"], 0
        old_size = (self.app.area.w, self.app.area.h)
        self.app.area.w, self.app.area.h = 720, 474
        try:
            self.app.st.apply()                            # chromo outline, no files
            self.app.open_panel("appearance")
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 720, 474)
            self.app.draw(self.app.area, cairo.Context(surf), 720, 474)
            surf.flush()
            data, stride = bytes(surf.get_data()), surf.get_stride()

            def px(x, y):
                i = int(y) * stride + int(x) * 4
                b, g, r, a = data[i:i + 4]
                return r, g, b

            # the preview cell: blue edge pixels and a red label pixel must exist
            prev = next(it for it in self.app.items() if it[1] == ("appearance", "theme"))
            x0, y0, iw, ih = int(prev[3]), int(prev[4]), int(prev[5]), int(prev[6])
            blues = reds = 0
            for y in range(y0 + 4, y0 + ih - 24, 2):
                for x in range(x0 + 4, x0 + iw - 4, 2):
                    r, g, b = px(x, y)
                    if b > 100 and r < 80 and g < 90:
                        blues += 1
                    elif r > 150 and g < 60 and b < 60:
                        reds += 1
            self.assertGreater(blues, 10, "no chromo blue in the sample")
            self.assertGreater(reds, 1, "no red label in the sample")
        finally:
            self.ns["ROT"] = old_rot
            self.app.area.w, self.app.area.h = old_size

    def test_appearance_preview_shows_the_dither(self):
        """The Appearance preview renders the Noise and Erosion layers with
        the board's fill/font parity (request 2026-12-10: 'the appearance
        preview does not show noise or erosion show both')."""
        import cairo
        st = self.app.st
        st.style, st.chromo, st.red_labels, st.filled = "chromo-filled", True, True, True
        st.raised, st.glow_noise, st.rgb, st.wave = False, True, (1.0, 0.02, 0.0), 0
        st.noise, st.erosion, st.bar_theme = 1.0, 0, True
        old_rot, self.ns["ROT"] = self.ns["ROT"], 0
        old_size = (self.app.area.w, self.app.area.h)
        self.app.area.w, self.app.area.h = 654, 245
        try:
            self.app.open_panel("appearance")

            def black_in_first_cell():
                surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 654, 245)
                self.app.draw(self.app.area, cairo.Context(surf), 654, 245)
                surf.flush()
                data, stride = bytes(surf.get_data()), surf.get_stride()
                prev = next(it for it in self.app.items() if it[1] == ("appearance", "theme"))
                px0, py0, pw, ph = int(prev[3]) + 5, int(prev[4]) + 5, int(prev[5]) - 10, int(prev[6]) - 22
                # a label-free strip at the q cell's left edge: black there is
                # the dither's cells (the chromo base is pure blue)
                black = 0
                # the middle band only (the 90 row change shrank the sample:
                # the cell's own edge strokes no longer clear a full-height
                # scan at the smaller kh)
                band = max(4, ph // 3)
                for yy in range(py0 + band, py0 + ph - band):
                    for xx in range(px0 + 4, px0 + int(pw / 4 * 0.2)):
                        i = yy * stride + xx * 4
                        if data[i] == 0 and data[i + 1] == 0 and data[i + 2] == 0:
                            black += 1
                return black

            self.assertGreater(black_in_first_cell(), 10, "noise 1.0 but the preview stays clean")
            st.noise = 0
            self.assertEqual(black_in_first_cell(), 0, "the strip should return to pure blue")
            st.erosion, st.fill_mask = 1.0, "erosion"    # the fill mask: cells minus the ink carve
            self.assertEqual(black_in_first_cell(), 0, "a masked layer must not show outside the ink")
        finally:
            self.app.close_panel()
            self.ns["ROT"] = old_rot
            self.app.area.w, self.app.area.h = old_size
            st.fill_mask = "off"

    def test_glow_power_and_size_steppers(self):
        """The pressed-key backlight's intensity and size (request
        2026-12-10: 'expose the backlight glow around pressed keys to
        settings. the user should be able to control intensity and size'):
        Power walks glow-power (0 = the explicit word off), Size walks
        glow-size, Revert restores pre-open absence, and the preview's
        pressed cell shows the bleed live through the knobs."""
        import cairo
        st = self.app.st
        st.glow_power, st.glow_size = 1.0, 1.0
        self.app.open_panel("appearance")
        self.release("power+")                    # 1.0 -> 1.1
        self.assertEqual(self.word("glow-power"), "1.1")
        self.assertAlmostEqual(st.glow_power, 1.1)
        st.glow_power = 0.2
        self.release("power-")                    # the ladder floor: an explicit off
        self.assertEqual(self.word("glow-power"), "off")
        self.assertEqual(st.glow_power, 0)
        self.release("size+")                      # 1.0 -> 1.25
        self.assertEqual(self.word("glow-size"), "1.25")
        self.assertAlmostEqual(st.glow_size, 1.25)
        self.release("size-")                      # back to 1.0
        self.assertAlmostEqual(st.glow_size, 1.0)
        self.release("revert")                      # pre-open absence restored
        self.assertIsNone(self.word("glow-power"))
        self.assertIsNone(self.word("glow-size"))
        self.assertAlmostEqual(st.glow_power, 1.0)

        # the preview shows the bleed around its pressed cell, live through
        # the knobs.  No clean gap pixel exists between the sample's cells
        # (both 1.5px edge strokes eat the 2px seam), so the pin is a
        # render-diff: the sample box must change between power 2 and off
        # (the smooth preset with the dither off - either would speckle).
        old_rot, self.ns["ROT"] = self.ns["ROT"], 0
        old_size = (self.app.area.w, self.app.area.h)
        self.app.area.w, self.app.area.h = 654, 245
        st.noise, st.glow_noise = 0, False
        try:
            def render_bytes():
                surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 654, 245)
                self.app.draw(self.app.area, cairo.Context(surf), 654, 245)
                surf.flush()
                prev = next(it for it in self.app.items() if it[1] == ("appearance", "theme"))
                x0, y0 = int(prev[3]) + 4, int(prev[4]) + 4
                w0, h0 = int(prev[5]) - 8, int(prev[6]) - 24
                return bytes(surf.get_data()), surf.get_stride(), x0, y0, w0, h0

            st.glow_power = 2.0
            lit, stride, x0, y0, w0, h0 = render_bytes()
            st.glow_power = 0
            dark = render_bytes()[0]
            diff = sum(1 for yy in range(y0, y0 + h0) for xx in range(x0, x0 + w0)
                       if lit[yy * stride + xx * 4:yy * stride + xx * 4 + 3]
                       != dark[yy * stride + xx * 4:yy * stride + xx * 4 + 3])
            self.assertGreater(diff, 5, "the preview must show the pressed cell's bleed")
        finally:
            self.ns["ROT"] = old_rot
            self.app.area.w, self.app.area.h = old_size
            self.app.close_panel()

    def test_env_owns_the_glow_knobs(self):
        """HINGEBOARD_GLOW_POWER badges Power and blocks its write; Size
        stays free until its own env appears."""
        st = self.app.st
        os.environ["HINGEBOARD_GLOW_POWER"] = "0.4"
        try:
            st.glow_power, st.glow_size = 1.0, 1.0
            self.app.open_panel("appearance")
            self.assertEqual(self.app.panel_text("power"), "(env override)")
            self.release("power-")                 # inert: the env owns the knob
            self.assertIsNone(self.word("glow-power"))
            self.release("size+")
            self.assertEqual(self.word("glow-size"), "1.25")
        finally:
            del os.environ["HINGEBOARD_GLOW_POWER"]
            self.app.close_panel()

    def test_preview_carves_coarse_erosion_around_the_pressed_cell(self):
        """Above 1.5 the pressed cell and its bleed ignore the erosion layer
        (request 2026-12-10: 'backlight glow and grabbed / pressed key should
        ignore erosion above 1.5') - the Appearance preview shows the carve
        exactly as the board paints it."""
        import cairo
        st = self.app.st
        st.style, st.chromo, st.red_labels, st.filled = "chromo-filled", True, True, True
        st.raised, st.glow_noise, st.rgb, st.wave = False, True, (1.0, 0.02, 0.0), 0
        st.noise, st.bar_theme = 0, True
        st.font_mask, st.fill_mask = "off", "off"
        st.glow_power, st.glow_size = 1.0, 1.0
        old_rot, self.ns["ROT"] = self.ns["ROT"], 0
        old_size = (self.app.area.w, self.app.area.h)
        self.app.area.w, self.app.area.h = 654, 245
        try:
            self.app.open_panel("appearance")

            def black_in_down_cell():
                surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 654, 245)
                self.app.draw(self.app.area, cairo.Context(surf), 654, 245)
                surf.flush()
                data, stride = bytes(surf.get_data()), surf.get_stride()
                prev = next(it for it in self.app.items() if it[1] == ("appearance", "theme"))
                px0, py0, pw, ph = int(prev[3]) + 5, int(prev[4]) + 5, int(prev[5]) - 10, int(prev[6]) - 22
                # the down cell's top-left region: label-free (the 'G' and its
                # halo sit mid-cell), black there is the dither's cells
                black = 0
                for yy in range(py0 + 3, py0 + 10):
                    for xx in range(px0 + int(3 * pw / 4) + 4, px0 + int(3.25 * pw / 4) - 2):
                        i = yy * stride + xx * 4
                        if data[i] == 0 and data[i + 1] == 0 and data[i + 2] == 0:
                            black += 1
                return black

            st.erosion = 3
            self.assertEqual(black_in_down_cell(), 0, "the pressed preview cell must stay clean")
            st.erosion = 1.5
            self.assertGreater(black_in_down_cell(), 2, "the fine grades still cut the cell")
        finally:
            self.app.close_panel()
            self.ns["ROT"] = old_rot
            self.app.area.w, self.app.area.h = old_size
            st.erosion = 0

    def test_the_file_glyph_cycles_modes_and_saves(self):
        """§88: a TAP on the file glyph cycles saved | live; a saved-mode
        edit is DIRTY (orange, nothing written to disk) until a double tap
        and a hold writes it into the saved store; the dirty buffer survives
        the double tap's own mode cycles, so the save lands what the user
        edited.  Live mode writes the shared pool and stays stateful."""
        st = self.app.st
        app = self.app
        DIRTY = self.ns["DIRTY"]
        saved = os.path.join(self.cfg, "saved")
        self.app.open_panel("appearance")
        try:
            # live mode: the edit lands in the shared pool
            self.release("noise+")
            self.assertEqual(self.word("noise"), "0.7")
            DIRTY.clear()
            # tap: into saved mode - the shipped default renders, nothing dirty
            app.last_hold = 0.0
            self.release("pin")
            self.assertEqual(self.ns["mode_choice"](), "saved")
            st.apply()
            self.assertAlmostEqual(st.noise, 0.6)     # chromo's shipped default
            self.assertFalse(DIRTY)
            # an edit in saved mode: dirty on the active theme, nothing on disk
            self.release("noise+")
            self.assertEqual(DIRTY.get(st.style, {}).get("noise"), "0.7")
            self.assertFalse(os.path.exists(os.path.join(saved, st.style, "noise")))
            st.apply()
            self.assertAlmostEqual(st.noise, 0.7)
            # the double tap's cycles keep the buffer; the hold saves it
            app.last_hold = 0.0
            self.release("pin")                       # saved -> live
            self.assertEqual(self.ns["mode_choice"](), "live")
            app.last_hold = 0.0
            self.release("pin")                       # live -> saved (net zero)
            self.assertEqual(DIRTY.get(st.style, {}).get("noise"), "0.7")
            app.last_hold = 1.0
            self.release("pin")                       # the hold: the save
            self.assertEqual(open(os.path.join(saved, st.style, "noise")).read().strip(), "0.7")
            self.assertFalse(DIRTY)
            st.apply()
            self.assertAlmostEqual(st.noise, 0.7)    # still the saved word
            # a solitary tap cycles to live: the shared pool renders again
            app.last_hold = 0.0
            self.release("pin")
            self.assertEqual(self.ns["mode_choice"](), "live")
            st.apply()
            self.assertAlmostEqual(st.noise, 0.7)     # the pool still holds the live edit
        finally:
            app.last_hold = 0.0
            app.file_taps = []
            DIRTY.clear()
            self.app.close_panel()
            with open(os.path.join(self.cfg, "mode"), "w") as f:
                f.write("live\n")
            st.apply()

    def test_chromo_quake_copies_chromo_raised_with_the_quake_palette_and_font(self):
        """\u00a794: chromo-quake is chromo-raised copied verbatim, the colours
        shifted to Quake's menu coloration (measured from the operator's own
        pak0.pak: the QUAKE logo/cursor rose over the menu plaque browns) -
        every preset field matches raised except the glow, the palette is
        the measured pair, and ONLY this theme blits the embedded Quake
        console font for its labels (request: 'also use quake font. only
        for this theme')."""
        import cairo
        st = self.app.st
        raised = self.ns["GLOW_PRESETS"]["chromo-raised"]
        quake = self.ns["GLOW_PRESETS"]["chromo-quake"]
        self.assertEqual(quake[1:], raised[1:], "the copy: every field but the glow")
        self.assertNotEqual(quake[0], raised[0], "the glow carries the QUAKE rose")
        self.ns["write_word"]("glow", "chromo-quake")
        st.apply()
        self.assertEqual(st.c_base, self.ns["QUAKE_BASE"])         # the menu slab brown
        self.assertEqual(st.c_base_dim, self.ns["QUAKE_BASE_DIM"])
        self.assertEqual(st.c_accent, self.ns["QUAKE_ACCENT"])    # the QUAKE logo rose
        self.assertEqual(st.c_accent_dim, self.ns["QUAKE_ACCENT_DIM"])
        self.assertEqual(st.rgb, self.ns["QUAKE_ACCENT"])         # the backlight follows
        old_rot, self.ns["ROT"] = self.ns["ROT"], 0
        old_size = (self.app.area.w, self.app.area.h)
        old_mode = (self.app.mode, self.app.pack_id, self.app.lrt)
        self.app.mode, self.app.pack_id, self.app.lrt = "keys", None, None
        self.app.area.w, self.app.area.h = 654, 245
        st.noise = st.erosion = 0
        try:
            def render():
                surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 654, 245)
                self.app.draw(self.app.area, cairo.Context(surf), 654, 245)
                return bytes(surf.get_data())

            def near(data, rgb, tol=12):
                # cairo stores BGRA: R at +2, G at +1, B at +0
                return sum(1 for j in range(0, len(data), 4)
                           if all(abs(data[j + (2 - k)] - rgb[k]) <= tol for k in range(3)))

            data = render()
            self.assertGreater(near(data, (159, 91, 83)), 3000,
                               "the raised faces/labels must read the QUAKE rose")
            self.assertGreater(near(data, (47, 35, 19), 8), 300,
                               "the edges must read the menu slab brown")
            # the classic console lettering: neutral gray/silver strokes
            # (123,123,123) with the baked (31,31,31) drop shadow
            self.assertGreater(near(data, (123, 123, 123), 10), 300,
                               "the console font's silver strokes must paint the labels")
            # 96: the ARROWS render in the font too (< > ^ v), not chevrons
            K = self.ns["K"]
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 654, 245)
            self.app.draw(self.app.area, cairo.Context(surf), 654, 245)
            data, stride = bytes(surf.get_data()), surf.get_stride()
            for it in self.app.items():
                if it[0] == "key" and it[1] in (K.KEY_LEFT, K.KEY_UP, K.KEY_DOWN, K.KEY_RIGHT):
                    ax, ay, aw, ah = [int(v) for v in it[3:7]]
                    found = sum(1 for yy in range(ay, ay + ah) for xx in range(ax, ax + aw)
                                if abs(data[yy * stride + xx * 4 + 2] - 123) <= 10
                                and abs(data[yy * stride + xx * 4 + 1] - 123) <= 10
                                and abs(data[yy * stride + xx * 4] - 123) <= 10)
                    self.assertGreater(found, 4,
                                       "the arrow keys must carry the font's glyphs")
            self.assertGreater(near(data, (31, 31, 31), 5), 300,
                               "the glyphs' baked shadow must ride along")
            # only this theme: chromo-raised carries none of the glyphs'
            # baked drop-shadow ramp (its own neutral greys are too few to
            # confuse - the silver family grazes its antialiasing)
            self.ns["write_word"]("glow", "chromo-raised")
            st.apply()
            data = render()
            self.assertLess(near(data, (31, 31, 31), 5), 150,
                            "only chromo-quake carries the font (the raised "
                            "theme's own ambient greys stay far below the "
                            "font's 1600+ shadow pixels)")
        finally:
            self.ns["write_word"]("glow", "chromo")
            st.apply()
            self.ns["ROT"] = old_rot
            self.app.area.w, self.app.area.h = old_size
            self.app.mode, self.app.pack_id, self.app.lrt = old_mode

    def test_the_gradient_paints_on_outline_and_white_themes(self):
        """\u00a790 (B): the flow stops requiring the theme's fill - outline
        chromo and the white family paint their gradient faces whenever the
        gradient is on, exactly as the Appearance preview shows.  The four
        looks stay orthogonal: fill off + gradient off = pure outline."""
        import cairo
        st = self.app.st
        old_rot, self.ns["ROT"] = self.ns["ROT"], 0
        old_size = (self.app.area.w, self.app.area.h)
        self.app.area.w, self.app.area.h = 654, 245
        try:
            def render():
                surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 654, 245)
                self.app.draw(self.app.area, cairo.Context(surf), 654, 245)
                return bytes(surf.get_data())

            def diff_px(a, b):
                return sum(1 for j in range(0, len(a), 4) if a[j:j + 3] != b[j:j + 3])

            for theme in ("chromo", "white"):
                self.ns["write_word"]("glow", theme)
                st.apply()
                st.grad_orient, st.flow_on = "tide", True
                lit = render()
                st.flow_on = False
                flat = render()
                self.assertGreater(diff_px(lit, flat), 1000,
                                   f"{theme}: the gradient must paint without a fill")
        finally:
            st.grad_orient, st.flow_on = "off", False
            self.ns["write_word"]("glow", "chromo")
            st.apply()
            self.ns["ROT"] = old_rot
            self.app.area.w, self.app.area.h = old_size

    def test_the_face_fill_knob_swaps_the_chromo_look(self):
        """\u00a790 (C): the chromo face fill is a knob - 'on' gains the filled
        look, 'off' drops a filled theme to outline, and an ABSENT word is
        the canonical state (the outline look is never lost).  Inert on the
        non-chromo themes."""
        st = self.app.st
        self.ns["write_word"]("glow", "chromo")
        st.apply()
        self.assertFalse(st.filled)                 # chromo's canonical outline
        self.ns["write_word"]("face-fill", "on")
        st.apply()
        self.assertTrue(st.filled)                  # the filled look gained
        self.ns["write_word"]("glow", "chromo-tide")
        self.ns["write_word"]("face-fill", "off")
        st.apply()
        self.assertFalse(st.filled)                 # the tide dropped to outline
        os.unlink(os.path.join(self.cfg, "face-fill"))      # canonical returns
        st.apply()
        self.assertTrue(st.filled)
        # the white family has no fill machinery: the word stays inert
        self.ns["write_word"]("glow", "white")
        self.ns["write_word"]("face-fill", "on")
        st.apply()
        self.assertFalse(st.filled)
        os.unlink(os.path.join(self.cfg, "face-fill"))
        self.ns["write_word"]("glow", "chromo")
        st.apply()

    def test_the_opacity_knob_thins_the_backdrop(self):
        """\u00a790 (D): the OSK backdrop's alpha - 10-100 in steps of 10, 100
        the opaque default; the compositor sees the thinned surface through
        the gaps.  The theme's own ink stays opaque."""
        import cairo
        st = self.app.st
        old_rot, self.ns["ROT"] = self.ns["ROT"], 0
        old_size = (self.app.area.w, self.app.area.h)
        self.app.area.w, self.app.area.h = 654, 245
        try:
            def strip_alpha():
                surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 654, 245)
                self.app.draw(self.app.area, cairo.Context(surf), 654, 245)
                data, stride = bytes(surf.get_data()), surf.get_stride()
                return [data[yy * stride + 3] for yy in range(4, 40)]

            self.ns["write_word"]("opacity", "50")
            st.apply()
            a = strip_alpha()
            self.assertIn(128, a, "the backdrop must show the knob's alpha")
            self.ns["write_word"]("opacity", "100")
            st.apply()
            self.assertEqual(strip_alpha(), [255] * 36, "100 is the opaque default")
            # the stepper's ladder: 10 floor, 100 ceiling
            self.ns["write_word"]("opacity", "50")
            st.apply()
            self.app.open_panel("appearance")
            for _ in range(9):
                self.release("opacity+")
            self.assertEqual(self.word("opacity"), "100")
            for _ in range(12):
                self.release("opacity-")
            self.assertEqual(self.word("opacity"), "10")
        finally:
            self.app.close_panel()
            try:
                os.unlink(os.path.join(self.cfg, "opacity"))
            except OSError:
                pass
            st.apply()
            self.ns["ROT"] = old_rot
            self.app.area.w, self.app.area.h = old_size

    def test_crop_composite_crops_the_window_rect(self):
        """\u00a791: the capture's crop - the window's own rect is the top
        `frac` of the displayed output at full width (grim applies the
        transform, so the capture is already in display orientation)."""
        import cairo
        import shutil
        import tempfile
        full = os.path.join(tempfile.mkdtemp(prefix="hb-crop-"), "full.png")
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 4, 8)
        cr = cairo.Context(surf)
        for y in range(8):                       # every row its own color
            cr.set_source_rgb(y / 16.0, 0.2, 0.8)
            cr.rectangle(0, y, 4, 1)
            cr.fill()
        surf.write_to_png(full)
        out = full + ".crop.png"
        self.assertTrue(self.ns["crop_composite"](full, 0.5, out))
        got = cairo.ImageSurface.create_from_png(out)
        self.assertEqual((got.get_width(), got.get_height()), (4, 4))
        data, stride = bytes(got.get_data()), got.get_stride()
        i = 2 * stride + 2 * 4                  # a middle pixel of the crop
        self.assertAlmostEqual(data[i + 2] / 255.0, 2 / 16.0, delta=0.02,
                               msg="the crop keeps the TOP rows (y=0..3)")
        shutil.rmtree(os.path.dirname(full), ignore_errors=True)

    def test_the_composite_backdrop_paints_the_captured_still(self):
        """\u00a791: with the knob on and a still in hand the backdrop is the
        captured desktop - the gradient and its blend modes then act on the
        wallpaper's own pixels - and the opacity knob is inert while the
        still is the backdrop.  Without a still the backdrop falls back to
        flat black and the toggle reads (no capture)."""
        import cairo
        st = self.app.st
        old_rot, self.ns["ROT"] = self.ns["ROT"], 0
        old_size = (self.app.area.w, self.app.area.h)
        self.app.area.w, self.app.area.h = 654, 245
        old_surf = getattr(self.app, "composite_surface", None)
        try:
            # a 2x2 red still: scaled over the whole surface, every backdrop
            # pixel is red
            still = cairo.ImageSurface(cairo.FORMAT_ARGB32, 2, 2)
            c = cairo.Context(still)
            c.set_source_rgb(0.8, 0.1, 0.1); c.paint()
            self.app.composite_surface = still
            self.ns["write_word"]("composite", "on")
            st.apply()
            self.assertTrue(st.composite)
            # the still covers the whole surface; the keys paint over it, so
            # the still's red shows through the gutters and gaps - count it
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 654, 245)
            self.app.draw(self.app.area, cairo.Context(surf), 654, 245)
            data, stride = bytes(surf.get_data()), surf.get_stride()
            # the still's own bytes (cairo stores 0.1 as 25); the scaled
            # paint antialiases, so count a tight band around them
            red = sum(1 for j in range(0, len(data), 4)
                      if abs(data[j + 2] - 204) <= 10 and abs(data[j + 1] - 25) <= 10
                      and abs(data[j] - 25) <= 10)
            self.assertGreater(red, 20, "the backdrop must be the still, not black")
            # the opacity knob is inert while the still is the backdrop
            self.ns["write_word"]("opacity", "50")
            st.apply()
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 654, 245)
            self.app.draw(self.app.area, cairo.Context(surf), 654, 245)
            data, stride = bytes(surf.get_data()), surf.get_stride()
            red = sum(1 for j in range(0, len(data), 4)
                      if abs(data[j + 2] - 204) <= 10 and abs(data[j + 1] - 25) <= 10
                      and abs(data[j] - 25) <= 10)
            self.assertGreater(red, 20, "the still paints opaque; the glass knob rests")
            # no still in hand: the honest label, flat-black fallback
            self.app.composite_surface = None
            self.assertIn("(no capture)", self.app.panel_text("composite"))
        finally:
            self.app.composite_surface = old_surf
            self.ns["remove_word"]("composite")
            self.ns["remove_word"]("opacity")
            st.apply()
            self.ns["ROT"] = old_rot
            self.app.area.w, self.app.area.h = old_size

    def test_hsv_offsets_shift_the_palette(self):
        """\u00a792: the palette as HSV offsets - zero offsets return the
        theme's own colours VERBATIM (no float drift on an untouched
        theme), hue wraps the wheel, saturation clamps to greyscale, and
        removing the word restores the canonical palette."""
        import colorsys
        st = self.app.st
        self.ns["write_word"]("glow", "chromo-tide")
        st.apply()
        base = (st.c_base, st.c_accent)
        self.ns["write_word"]("hue", "180")
        st.apply()
        h0 = colorsys.rgb_to_hsv(*base[0])[0]
        h1 = colorsys.rgb_to_hsv(*st.c_base)[0]
        self.assertAlmostEqual((h1 - h0 - 0.5) % 1.0, 0.0, places=5,
                               msg="hue 180 must rotate the palette half a wheel")
        self.assertNotEqual(st.c_base, base[0])
        self.ns["remove_word"]("hue")
        self.ns["write_word"]("sat", "-100")
        st.apply()
        r, g, b = st.c_base
        self.assertLess(abs(r - g) + abs(g - b), 1e-6,
                        "sat -100 must grey the palette")
        self.ns["remove_word"]("sat")
        self.ns["write_word"]("val", "50")
        st.apply()
        self.assertGreater(sum(st.c_base), sum(base[0]),
                           "val +50 must brighten the palette")
        # canonical: every word removed, the palette is the preset verbatim
        self.ns["remove_word"]("val")
        st.apply()
        self.assertEqual((st.c_base, st.c_accent), base,
                         "an absent word is the canonical palette")
        self.ns["write_word"]("glow", "chromo")
        st.apply()

    def test_the_colors_pane_routes_and_steps(self):
        """\u00a792's Colors pane: opened from the Appearance title row, hue
        steps 15 degrees and WRAPS the wheel at +/-180, sat and val step 10
        and clamp, back returns to the Appearance pane, and Revert restores
        the pane-entry snapshot."""
        st = self.app.st
        self.app.open_panel("appearance")
        try:
            self.release("hsv")                # the appearance-bound helper
            self.assertEqual(self.app.panel, "hsv")
            hsv = lambda cid: self.app.panel_release("hsv", cid)
            hsv("hue+")
            self.assertEqual(self.word("hue"), "15")
            hsv("hue+")
            self.assertEqual(self.word("hue"), "30")
            self.ns["write_word"]("hue", "180")
            st.apply()
            hsv("hue+")
            self.assertEqual(self.word("hue"), "-165", "the wheel wraps")
            for _ in range(14):
                hsv("sat+")
            self.assertEqual(self.word("sat"), "100")
            hsv("sat+")                        # clamped, not wrapped
            self.assertEqual(self.word("sat"), "100")
            hsv("revert")
            self.assertIsNone(self.word("hue"))
            self.assertIsNone(self.word("sat"))
            hsv("back")
            self.assertEqual(self.app.panel, "appearance")
        finally:
            self.app.close_panel()
            for k in ("hue", "sat", "val"):
                self.ns["remove_word"](k)
            st.apply()

    def test_face_fill_toggles_the_raised_look_too(self):
        """\u00a797: the face-fill knob works on the RAISED themes like every
        other theme - off means the outline look (the resting faces drop,
        the edges stay, the pressed faces keep their fill as press
        feedback), canonical restores the filled look.  chromo-quake is
        the reported theme; the raised paint branches simply ignored
        st.filled before."""
        import cairo
        st = self.app.st
        self.ns["write_word"]("glow", "chromo-quake")
        st.apply()
        rose_fam = lambda r, g, b: r > 140 and r > g + 20 and r > b + 20 and g < 200 and b < 200
        old_rot, self.ns["ROT"] = self.ns["ROT"], 0
        old_size = (self.app.area.w, self.app.area.h)
        old_mode = (self.app.mode, self.app.pack_id, self.app.lrt)
        self.app.mode, self.app.pack_id, self.app.lrt = "keys", None, None
        self.app.area.w, self.app.area.h = 654, 245
        try:
            def render():
                surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 654, 245)
                self.app.draw(self.app.area, cairo.Context(surf), 654, 245)
                return bytes(surf.get_data())

            def count(data, pred):
                return sum(1 for j in range(0, len(data), 4)
                           if pred(data[j + 2], data[j + 1], data[j]))

            filled = render()
            self.ns["write_word"]("face-fill", "off")
            st.apply()
            self.assertFalse(st.filled)
            outline = render()
            nf, no = count(filled, rose_fam), count(outline, rose_fam)
            self.assertLess(no, nf * 0.2, "the resting faces drop (the outline look)")
            slab = count(outline, lambda r, g, b: abs(r - 47) <= 8 and abs(g - 35) <= 8 and abs(b - 19) <= 8)
            self.assertGreater(slab, 300, "the outline edges stay")
            self.ns["remove_word"]("face-fill")
            st.apply()
            self.assertTrue(st.filled)
            self.assertEqual(count(render(), rose_fam), nf, "canonical restores verbatim")
        finally:
            self.ns["remove_word"]("face-fill")
            self.ns["write_word"]("glow", "chromo")
            st.apply()
            self.ns["ROT"] = old_rot
            self.app.area.w, self.app.area.h = old_size
            self.app.mode, self.app.pack_id, self.app.lrt = old_mode

    def test_saved_mode_targets_only_the_theme_being_adjusted(self):
        """§89 (1a): a saved-mode change targets ONLY the theme being
        adjusted - the dirty edit stays on that theme and the
        double-tap-hold save writes that theme's store alone; every other
        theme keeps its own store.  LIVE mode stays the shared pool: a
        change there propagates across all themes."""
        st = self.app.st
        DIRTY = self.ns["DIRTY"]
        saved = os.path.join(self.cfg, "saved")
        self.app.open_panel("appearance")
        try:
            # seed two themes' stores differently
            for theme, word in (("chromo", "4"), ("chromo-filled", "2")):
                os.makedirs(os.path.join(saved, theme), exist_ok=True)
                with open(os.path.join(saved, theme, "erosion"), "w") as f:
                    f.write(word + "\n")
            with open(os.path.join(self.cfg, "mode"), "w") as f:
                f.write("saved\n")
            st.apply()
            self.assertAlmostEqual(st.erosion, 4.0)      # chromo's own store
            # a dirty edit on chromo isolates
            self.release("noise+")
            self.assertEqual(DIRTY.get("chromo", {}).get("noise"), "0.7")
            with open(os.path.join(self.cfg, "glow"), "w") as f:
                f.write("chromo-filled\n")
            st.apply()
            self.assertAlmostEqual(st.erosion, 2.0)      # the other theme's own store
            self.assertAlmostEqual(st.noise, 0.6)        # chromo-filled's shipped default
            with open(os.path.join(self.cfg, "glow"), "w") as f:
                f.write("chromo\n")
            st.apply()
            self.assertAlmostEqual(st.noise, 0.7)       # the dirty edit renders here
            # the save writes chromo's store alone
            app = self.app
            app.last_hold = 0.0; self.release("pin")     # saved -> live
            app.last_hold = 0.0; self.release("pin")     # live -> saved
            app.last_hold = 1.0; self.release("pin")     # the hold: the save
            self.assertEqual(open(os.path.join(saved, "chromo", "noise")).read().strip(), "0.7")
            self.assertFalse(os.path.exists(os.path.join(saved, "chromo-filled", "noise")))
            # live mode propagates as ever
            with open(os.path.join(self.cfg, "mode"), "w") as f:
                f.write("live\n")
            DIRTY.clear()
            st.apply()
            self.release("noise+")
            self.assertEqual(self.word("noise"), "0.7")   # the shared pool
            with open(os.path.join(self.cfg, "glow"), "w") as f:
                f.write("chromo-filled\n")
            st.apply()
            self.assertAlmostEqual(st.noise, 0.7)        # the edit travelled
        finally:
            app = self.app
            app.last_hold = 0.0
            app.file_taps = []
            DIRTY.clear()
            self.app.close_panel()
            with open(os.path.join(self.cfg, "mode"), "w") as f:
                f.write("live\n")
            st.apply()

    def test_every_theme_can_switch_the_gradient(self):
        """The Orient cycle's 'off' is the gradient switch (request
        2026-12-11: 'all themes should be able to have gradients enabled and
        disabled'): a non-flow theme starts disabled exactly as before, and
        cycling to tide paints the flow over that theme's own base."""
        import cairo
        st = self.app.st
        self.ns["write_word"]("glow", "chromo-filled")
        st.apply()
        self.assertEqual(st.style, "chromo-filled")
        self.assertFalse(st.flow_on)               # starts disabled, as it always rendered
        self.assertEqual(st.grad_orient, "off")
        old_rot, self.ns["ROT"] = self.ns["ROT"], 0
        old_size = (self.app.area.w, self.app.area.h)
        old_mode = (self.app.mode, self.app.pack_id, self.app.lrt)
        self.app.mode, self.app.pack_id, self.app.lrt = "keys", None, None
        self.app.area.w, self.app.area.h = 654, 245
        st.noise = st.erosion = 0
        items = self.app.items()
        qk = next(it for it in items if it[0] == "key" and len(it[2]) == 1
                  and it[2].isalpha() and it[2].islower())
        try:
            def face_pixel():
                surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 654, 245)
                self.app.draw(self.app.area, cairo.Context(surf), 654, 245)
                surf.flush()
                data, stride = bytes(surf.get_data()), surf.get_stride()
                i = (int(qk[4]) + 8) * stride + (int(qk[3]) + int(qk[5] * 0.2)) * 4
                return data[i + 2], data[i + 1], data[i]      # r, g, b

            r, g, b = face_pixel()
            self.assertLess(r, 100, "the disabled default is the flat blue fill")
            self.assertGreater(b, 200)

            # the user's switch: the Orient cycle crosses tide
            self.app.open_panel("gradient")
            self.app.gradient_release("orient")
            self.app.close_panel()
            self.assertTrue(st.flow_on)
            self.assertEqual(self.word("grad-orient"), "tide")
            r, g, b = face_pixel()
            self.assertGreater(r, 120, "the flow paints over chromo-filled's own base")
            self.assertGreater(b, 200)             # the light plateau: lerp(blue -> white, 0.62)

            # back to off: flat again, the theme's own look
            for _ in range(5):   # tide->horizontal->vertical->concentric->contour->off
                self.app.open_panel("gradient")
                self.app.gradient_release("orient")
                self.app.close_panel()
            self.assertFalse(st.flow_on)
            r, g, b = face_pixel()
            self.assertLess(r, 100)
        finally:
            self.ns["ROT"] = old_rot
            self.app.area.w, self.app.area.h = old_size
            self.app.mode, self.app.pack_id, self.app.lrt = old_mode
            # leave the sandbox fresh: the theme word and the gradient words
            # this test wrote go, or the next test's apply materialises pins
            for f in ("glow", "grad-orient"):
                try:
                    os.unlink(os.path.join(self.cfg, f))
                except OSError:
                    pass
            st.apply()

    def test_chromo_key_preserves_chromo_tide(self):
        """chromo-key is chromo-tide's exact copy (request 2026-12-11: 'copy
        the current active hingeboard chromo-tide to preserve its state call
        it chromo-key') - the two theme names render byte-identically
        through the real apply() path."""
        import cairo
        st = self.app.st
        old_rot, self.ns["ROT"] = self.ns["ROT"], 0
        old_size = (self.app.area.w, self.app.area.h)
        old_mode = (self.app.mode, self.app.pack_id, self.app.lrt)
        self.app.mode, self.app.pack_id, self.app.lrt = "keys", None, None
        self.app.area.w, self.app.area.h = 654, 245
        try:
            renders = {}
            for name in ("chromo-tide", "chromo-key"):
                self.ns["write_word"]("glow", name)
                st.apply()
                self.assertEqual(st.style, name)
                self.assertEqual(st.c_base, (0.0, 0.06, 1.0))   # the classic pair either way
                self.assertEqual(st.c_accent, (1.0, 0.02, 0.0))
                surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 654, 245)
                self.app.draw(self.app.area, cairo.Context(surf), 654, 245)
                surf.flush()
                renders[name] = bytes(surf.get_data())
            self.assertEqual(renders["chromo-tide"], renders["chromo-key"])
        finally:
            self.ns["ROT"] = old_rot
            self.app.area.w, self.app.area.h = old_size
            self.app.mode, self.app.pack_id, self.app.lrt = old_mode
            st.apply()

    def test_chromo_red_exchanges_red_and_blue(self):
        """chromo-red is chromo-tide with the two chroma exchanged, exact
        values (request 2026-12-11: 'make all that is currently blue the red
        and all that is red make it blue. use the exact same values'): the
        resting faces read the old red, the labels and the pressed face the
        old blue, and the tide's light plateau follows the red base."""
        import cairo
        st = self.app.st
        self.ns["write_word"]("glow", "chromo-red")
        st.apply()
        self.assertEqual(st.style, "chromo-red")
        self.assertEqual(st.c_base, (1.0, 0.02, 0.0))     # the old CHROMO_RED, verbatim
        self.assertEqual(st.c_base_dim, (0.55, 0.02, 0.0))
        self.assertEqual(st.c_accent, (0.0, 0.06, 1.0))    # the old CHROMO_BLUE, verbatim
        self.assertEqual(st.c_accent_dim, (0.0, 0.03, 0.55))
        self.assertEqual(st.rgb, (0.0, 0.06, 1.0))         # the backlight follows the pressed face
        old_rot, self.ns["ROT"] = self.ns["ROT"], 0
        old_size = (self.app.area.w, self.app.area.h)
        old_mode = (self.app.mode, self.app.pack_id, self.app.lrt)
        self.app.mode, self.app.pack_id, self.app.lrt = "keys", None, None
        self.app.area.w, self.app.area.h = 654, 245
        st.noise = st.erosion = 0
        app = self.app
        items = app.items()
        qk = next(it for it in items if it[0] == "key" and len(it[2]) == 1
                  and it[2].isalpha() and it[2].islower())   # the first letter key (no 'q' label in this layout)
        try:
            def render():
                surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 654, 245)
                app.draw(app.area, cairo.Context(surf), 654, 245)
                surf.flush()
                return bytes(surf.get_data()), surf.get_stride()

            data, stride = render()                       # resting: the face is red family
            i = (int(qk[4]) + 6) * stride + (int(qk[3]) + 8) * 4
            self.assertGreater(data[i + 2], 150, "the resting face should read the old red")
            self.assertLess(data[i], 200)
            app.touch = {"t": qk}
            data, stride = render()                        # pressed: the old blue, verbatim
            i = (int(qk[4]) + 10) * stride + (int(qk[3]) + 10) * 4
            self.assertLess(data[i + 2], 100, "the pressed face should read the old blue")
            self.assertGreater(data[i], 200)
        finally:
            app.touch = {}
            self.ns["ROT"] = old_rot
            self.app.area.w, self.app.area.h = old_size
            self.app.mode, self.app.pack_id, self.app.lrt = old_mode
            st.apply()


class GradientPaneTests(unittest.TestCase):
    """The Gradient pane (request 2026-12-10: "nesting the gradient knobs
    specifically inside the settings menu under 'gradient'"): nested from
    the Appearance pane, the theme-elements preview on top, the joystick
    and the orient toggle under it.  HOME is sandboxed for the class so
    the pane's writes land in a throwaway dir, never this host's config."""
    @classmethod
    def setUpClass(cls):
        import hb_app_smoke as s
        cls.s, cls.app, cls.ns = s, s.app, s.ns
        cls.old = {k: os.environ.get(k) for k in
                   ("HOME", "HINGEBOARD_GRAD_ORIENT", "HINGEBOARD_GRAD_ANGLE")}
        import tempfile
        cls.home = tempfile.mkdtemp(prefix="hb-grad-")
        os.environ["HOME"] = cls.home
        for k in cls.old:
            if k != "HOME":
                os.environ.pop(k, None)
        cls.app.st.apply()

    @classmethod
    def tearDownClass(cls):
        for k, v in cls.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        cls.app.panel = None
        cls.app.st.apply()

    def setUp(self):
        self.app.panel = None
        self.app.panel_timer = None
        self.cfg = os.path.join(self.home, ".config", "hingeboard")
        import shutil
        shutil.rmtree(os.path.join(self.cfg, "saved"), ignore_errors=True)  # §88's saved store
        self.ns["DIRTY"].clear()                     # the saved-mode buffer is per-test state
        with open(os.path.join(self.cfg, "mode"), "w") as f:
            f.write("live\n")                        # every gradient test starts in live mode
        for f in ("grad-orient", "grad-angle", "grad-origin", "grad-blend", "grad-flip", "grad-invert"):
            try:
                os.unlink(os.path.join(self.cfg, f))
            except OSError:
                pass
        # remigrate from the clean shared pool: the pin files hold the same
        # tide/0/+0,0/normal/0/0 defaults the direct sets below establish, so
        # a release()'s apply() re-reads exactly these
        self.app.st.apply()
        self.app.st.grad_orient, self.app.st.grad_angle = "tide", 0.0
        self.app.st.grad_ox, self.app.st.grad_oy = 0.0, 0.0
        self.app.st.grad_blend, self.app.st.grad_flip = "normal", False
        self.app.st.grad_invert = False

    def word(self, name):
        """The knob's effective word under the current mode (§88: live reads
        the shared pool, saved the dirty buffer then the saved store)."""
        return self.ns["knob_file_word"](name) or None

    def release(self, cid):
        self.app.release(("panel", ("gradient", cid), "", 0, 0, 10, 10))

    def test_saved_mode_dirty_means_differs_from_the_store(self):
        """\u00a796: in saved mode a knob is dirty only while it DIFFERS from
        the written store - an edit stepped back to the stored value leaves
        the buffer (the operator: 'when the default value for the theme is
        returned to (The one in the written file) it still displays orange
        it should not'), a removal against a stored word is a pending
        change, and only the genuinely changed knobs light - no group
        firing across noise/erosion/gradient."""
        import os
        st = self.app.st
        DIRTY = self.ns["DIRTY"]
        saved = os.path.join(self.cfg, "saved", "chromo-quake")
        os.makedirs(saved, exist_ok=True)
        with open(os.path.join(saved, "noise"), "w") as f:
            f.write("0.5\n")
        with open(os.path.join(saved, "erosion"), "w") as f:
            f.write("1\n")
        with open(os.path.join(self.cfg, "glow"), "w") as f:
            f.write("chromo-quake\n")
        with open(os.path.join(self.cfg, "mode"), "w") as f:
            f.write("saved\n")
        st.apply()
        self.assertEqual(self.ns["glow_choice"](), "chromo-quake")
        try:
            # one edit: only that knob is dirty
            self.ns["write_word"]("noise", "0.9")
            self.assertEqual(DIRTY.get("chromo-quake"), {"noise": "0.9"})
            # back at the written store: not dirty
            self.ns["write_word"]("noise", "0.5")
            self.assertFalse(DIRTY.get("chromo-quake"),
                             "a value returned to the store is not a change")
            # a removal against a stored word is a pending change
            self.ns["remove_word"]("erosion")
            self.assertEqual(DIRTY.get("chromo-quake"), {"erosion": ""})
            # a removal with no stored word is canonical
            self.ns["remove_word"]("sat")
            self.assertEqual(DIRTY.get("chromo-quake"), {"erosion": ""})
            # the save gesture writes the removal itself
            app = self.app
            app.last_hold = 0.0; self.release("pin")
            app.last_hold = 0.0; self.release("pin")
            app.last_hold = 1.0; self.release("pin")
            self.assertFalse(os.path.exists(os.path.join(saved, "erosion")),
                             "the save must write the removal")
            self.assertNotIn("chromo-quake", DIRTY)
        finally:
            self.app.close_panel()
            self.ns["remove_word"]("noise")
            DIRTY.clear()
            with open(os.path.join(self.cfg, "mode"), "w") as f:
                f.write("live\n")
            st.apply()

    def test_the_preview_mirrors_the_raised_faces(self):
        """\u00a797: the Gradient pane's preview anchors the RAISED look's own
        face colours - chromo-raised is a red theme and must read red
        (the letters' vibrant accent), chromo-quake the QUAKE rose, not
        the plain-chromo blue the preview anchored before."""
        import cairo
        st = self.app.st
        old_rot, self.ns["ROT"] = self.ns["ROT"], 0
        old_size = (self.app.area.w, self.app.area.h)
        self.app.area.w, self.app.area.h = 654, 245
        try:
            def render():
                surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 654, 245)
                self.app.draw(self.app.area, cairo.Context(surf), 654, 245)
                return bytes(surf.get_data())

            def count(data, pred):
                return sum(1 for j in range(0, len(data), 4)
                           if pred(data[j + 2], data[j + 1], data[j]))

            red = lambda r, g, b: r > 190 and g < 80 and b < 80
            blue = lambda r, g, b: b > 190 and r < 90 and g < 90
            rose_fam = lambda r, g, b: r > 140 and r > g + 20 and r > b + 20 and g < 200 and b < 200
            self.ns["write_word"]("glow", "chromo-raised")
            st.apply()
            self.app.open_panel("gradient")
            d = render()
            self.app.close_panel()
            self.assertGreater(count(d, red), 4000, "chromo-raised reads red here")
            self.assertLess(count(d, blue), count(d, red) / 4.0,
                            "not the plain-chromo blue anchor")
            self.ns["write_word"]("glow", "chromo-quake")
            st.apply()
            self.app.open_panel("gradient")
            d = render()
            self.app.close_panel()
            self.assertGreater(count(d, rose_fam), 4000, "chromo-quake reads the rose")
            self.assertLess(count(d, blue), 200)
        finally:
            self.app.close_panel()
            self.ns["write_word"]("glow", "chromo")
            st.apply()
            self.ns["ROT"] = old_rot
            self.app.area.w, self.app.area.h = old_size

    def test_the_preview_carries_the_palette_and_omits_the_dither(self):
        """\u00a793: the Gradient pane's preview displays the Colors menu's
        changes on EVERY theme - the flow's anchor is the shifted palette
        (an outline theme's c_base, the non-chromo family's rgb, the filled
        themes' own face fill, unchanged) - and the dither layers stay
        omitted ('as it currently is')."""
        import cairo
        st = self.app.st
        old_rot, self.ns["ROT"] = self.ns["ROT"], 0
        old_size = (self.app.area.w, self.app.area.h)
        self.app.area.w, self.app.area.h = 654, 245
        try:
            def render():
                surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 654, 245)
                self.app.draw(self.app.area, cairo.Context(surf), 654, 245)
                return bytes(surf.get_data())

            def diff_px(a, b):
                return sum(1 for j in range(0, len(a), 4) if a[j:j + 3] != b[j:j + 3])

            for theme, knob, word in (("chromo", "hue", "180"),     # outline: the flow anchors c_base
                                      ("white", "val", "-50"),      # non-chromo: the anchor is rgb
                                      ("chromo-tide", "hue", "180")):
                self.ns["write_word"]("glow", theme)
                st.apply()
                self.app.open_panel("gradient")
                base = render()
                self.app.close_panel()
                self.ns["write_word"](knob, word)
                st.apply()
                self.app.open_panel("gradient")
                lit = render()
                self.app.close_panel()
                self.assertGreater(diff_px(base, lit), 5000,
                                   f"{theme}: the Colors changes must display here")
                self.ns["remove_word"](knob)
                st.apply()
            # the dither stays omitted: noise on changes nothing in this preview
            self.ns["write_word"]("glow", "chromo-tide")
            st.apply()
            self.app.open_panel("gradient")
            clean = render()
            self.app.close_panel()
            self.ns["write_word"]("noise", "1")
            st.apply()
            self.app.open_panel("gradient")
            noisy = render()
            self.app.close_panel()
            self.assertEqual(diff_px(clean, noisy), 0,
                             "noise and erosion are omitted from this preview")
            self.ns["remove_word"]("noise")
        finally:
            self.app.close_panel()
            self.ns["write_word"]("glow", "chromo")
            st.apply()
            self.ns["ROT"] = old_rot
            self.app.area.w, self.app.area.h = old_size

    def test_appearance_nests_gradient(self):
        self.app.open_panel("appearance")
        self.app.release(("panel", ("appearance", "gradient"), "", 0, 0, 10, 10))
        self.assertEqual(self.app.panel, "gradient")

    def test_pane_layout_preview_on_top(self):
        """The theme preview sits above every gradient knob; both joystick
        cells are real finger targets in the half-height landscape surface,
        each with its pin glyph beside it."""
        self.app.open_panel("gradient")
        got = self.app.panel_items(654.0, 245.0)
        ids = [it[1][1] for it in got]
        self.assertEqual(ids, ["pin", "title", "back", "revert", "done", "theme", "orient",
                               "blend", "flip", "invert", "adv", "rotate",
                               "origin", "spread", "readout"])
        self.assertLess(got[4][4], got[5][4])          # the preview row is above the knobs
        for cid in ("rotate", "origin", "spread"):
            stick = next(it for it in got if it[1][1] == cid)
            self.assertGreater(min(stick[5], stick[6]), 40.0)

    def test_back_returns_to_appearance_and_revert_cancels(self):
        """Back returns to the parent pane with edits kept; Revert cancels
        the gradient pane's edits and stays open."""
        st = self.app.st
        self.app.open_panel("gradient")
        self.app.drag(next(it for it in self.app.items() if it[1] == ("gradient", "rotate")),
                      0, 0)                          # a no-op drag position (dead centre)
        st.grad_angle = 45.0                          # ...the edit lands live
        self.app.release(("panel", ("gradient", "rotate"), "", 0, 0, 10, 10))
        self.assertEqual(self.word("grad-angle"), "45")
        self.release("revert")
        self.assertIsNone(self.word("grad-angle"))    # cancelled back to absent
        self.assertAlmostEqual(st.grad_angle, 0.0)
        self.assertEqual(self.app.panel, "gradient")   # still open
        self.release("back")
        self.assertEqual(self.app.panel, "appearance")  # the parent pane, edits kept
        self.assertAlmostEqual(st.grad_angle, 0.0)      # reverted state applied

    def test_orient_cycle_and_clean_starts(self):
        """tide -> horizontal -> vertical -> off -> tide; the horizontal and
        vertical orientations are independent clean starts: landing on one
        zeroes the angle and the origin, untouched by the tide's state.
        'off' is the gradient switch (2026-12-11): nothing paints until the
        cycle crosses a real orientation again."""
        st = self.app.st
        st.grad_orient, st.grad_angle = "tide", 0.0
        st.grad_ox, st.grad_oy = 0.25, -0.1           # the tide's current state
        self.app.open_panel("gradient")
        self.release("orient")
        self.assertEqual(self.word("grad-orient"), "horizontal")
        self.assertEqual(st.grad_orient, "horizontal")
        self.assertEqual(self.word("grad-angle"), "0")      # exactly horizontal
        self.assertEqual(self.word("grad-origin"), "0,0")
        self.assertAlmostEqual(st.grad_angle, 0.0)
        self.assertAlmostEqual(st.grad_ox, 0.0)
        self.assertAlmostEqual(st.grad_oy, 0.0)
        self.release("orient")                        # horizontal keeps the clean start too
        self.assertEqual(self.word("grad-orient"), "vertical")
        self.assertEqual(self.word("grad-angle"), "0")
        self.assertEqual(self.word("grad-origin"), "0,0")
        self.assertEqual(st.grad_orient, "vertical")
        self.release("orient")
        self.assertEqual(self.word("grad-orient"), "concentric",
                         "103: the banded rings sit before the contour")
        self.assertEqual(st.grad_orient, "concentric")
        self.release("orient")
        self.assertEqual(self.word("grad-orient"), "contour",
                         "107: the edge-anchored companion")
        self.assertEqual(st.grad_orient, "contour")
        self.release("orient")
        self.assertEqual(self.word("grad-orient"), "off")   # the switch: gradients disabled
        self.assertEqual(st.grad_orient, "off")
        self.assertFalse(st.flow_on)
        self.release("orient")
        self.assertEqual(self.word("grad-orient"), "tide")  # wraps to chromo-tide's own
        self.assertEqual(st.grad_orient, "tide")

    def test_orient_word_wave_reads_as_tide(self):
        """A pre-rename 'wave' file (or env) still lands on the tide mode."""
        with open(os.path.join(self.cfg, "grad-orient"), "w") as f:
            f.write("wave\n")
        self.app.st.apply()
        self.assertEqual(self.app.st.grad_orient, "tide")

    def test_blend_cycle_writes_and_revert_cancels(self):
        """Blend cycles through all eight modes and writes its file; Revert
        cancels it back to the pane-open state (the file removed again)."""
        st = self.app.st
        st.grad_blend = "normal"
        self.app.open_panel("gradient")
        for want in ("multiply", "overlay", "screen", "hue", "hsl", "hardmix", "pinlight", "normal"):
            self.release("blend")
            self.assertEqual(self.word("grad-blend"), want)
            self.assertEqual(st.grad_blend, want)
        self.release("revert")                        # cancelled: back to the open-time state
        self.assertIsNone(self.word("grad-blend"))    # the file was absent at open
        self.assertEqual(st.grad_blend, "normal")

    def test_flip_mirrors_the_ramp_and_toggles(self):
        """Flip reverses every unit's ramp polarity (the +180 mirror) and
        writes 1/0; it is not a blend mode - blend stays untouched."""
        st = self.app.st
        st.grad_orient, st.grad_angle = "tide", 0.0
        st.grad_blend, st.grad_flip = "multiply", False
        self.assertAlmostEqual(st.flow_phase(100, 60), 40.0)
        self.app.open_panel("gradient")
        self.release("flip")
        self.assertEqual(self.word("grad-flip"), "1")
        self.assertTrue(st.grad_flip)
        self.assertAlmostEqual(st.flow_phase(100, 60), 220.0)   # the mirror
        self.assertEqual(self.word("grad-blend"), None)       # not a blend mode
        self.release("flip")
        self.assertEqual(self.word("grad-flip"), "0")
        self.assertFalse(st.grad_flip)
        self.assertAlmostEqual(st.flow_phase(100, 60), 40.0)

    def test_invert_complements_colours(self):
        """\u00a798/\u00a7101: invert mirrors the gradient's OWN FEATURES within the
        base's OWN HUE - the light plateau becomes a shade (base scaled
        down), the dip's floor a highlight toward white - rising back onto
        the UNTOUCHED base.  No per-channel complement anywhere (the \u00a776/\u00a798
        amber flip read as 'the color shift from the base color of the
        fill', and Sheen could only sharpen it).  It still touches neither
        blend, flip, nor the axis."""
        import cairo
        st = self.app.st
        st.grad_orient, st.grad_angle = "tide", 0.0
        self.app.open_panel("gradient")
        self.release("invert")
        self.assertEqual(self.word("grad-invert"), "1")
        self.assertTrue(st.grad_invert)
        self.assertAlmostEqual(st.flow_phase(100, 60), 40.0)   # the axis is untouched
        self.assertEqual(self.word("grad-blend"), None)       # not a blend mode
        self.assertEqual(self.word("grad-flip"), None)        # nor the flip
        old_rot, self.ns["ROT"] = self.ns["ROT"], 0
        old_size = (self.app.area.w, self.app.area.h)
        self.app.area.w, self.app.area.h = 654, 245
        old_mode = (self.app.mode, self.app.pack_id, self.app.lrt)
        self.app.mode, self.app.pack_id, self.app.lrt = "keys", None, None
        old_latched, self.app.latched = self.app.latched, set()
        old_caps, self.app.caps = self.app.caps, False
        old_touch, self.app.touch = self.app.touch, {}
        self.app.close_panel()          # items() is panel-only while open
        try:
            st.style, st.chromo, st.filled, st.raised = "chromo-tide", True, True, False
            st.wave, st.flow_on, st.noise, st.erosion = "flow", True, 0, 0
            st.glow_noise, st.font_mask, st.fill_mask = False, None, None
            st.rgb, st.red_labels, st.bar_theme = (0.0, 0.06, 1.0), True, True
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 654, 245)
            self.app.draw(self.app.area, cairo.Context(surf), 654, 245)
            data, stride = bytes(surf.get_data()), surf.get_stride()
            qk = next(it for it in self.app.items()
                      if it[0] == "key" and it[2] == "q")
            x, y, iw, ih = [int(v) for v in qk[3:7]]
            row = y + ih // 2
            def px(fx):
                j = row * stride + (x + 4 + int((iw - 8) * fx)) * 4
                return tuple(data[j + k] for k in (2, 1, 0))
            light, dark = px(0.18), px(0.8)
            self.assertGreater(light[2], light[0] + 40,
                               "\u00a7101: the inverted sheen is a SHADE in the base's "
                               "own hue - a dark blue, never the amber complement")
            self.assertLess(sum(light), sum(dark),
                            "the sheen inverted: the bright wash became the dark shade")
            self.assertEqual(dark, (0, 15, 255),
                             "the dark plateau is the BASE - the fill stays blue")
            self.ns["write_word"]("grad-light", "0")
            st.apply()
            st.style, st.chromo, st.filled, st.raised = "chromo-tide", True, True, False
            st.wave, st.flow_on, st.noise, st.erosion = "flow", True, 0, 0
            st.glow_noise, st.font_mask, st.fill_mask = False, None, None
            st.rgb, st.red_labels, st.bar_theme = (0.0, 0.06, 1.0), True, True
            st.grad_orient, st.grad_angle = "tide", 0.0
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 654, 245)
            self.app.draw(self.app.area, cairo.Context(surf), 654, 245)
            data, stride = bytes(surf.get_data()), surf.get_stride()
            self.assertEqual(px(0.18), (0, 15, 255),
                             "\u00a7101: Sheen 0 flattens the inverted sheen onto the base")
            self.ns["remove_word"]("grad-light")
            st.apply()
            st.style, st.chromo, st.filled, st.raised = "chromo-tide", True, True, False
            st.wave, st.flow_on, st.noise, st.erosion = "flow", True, 0, 0
            st.glow_noise, st.font_mask, st.fill_mask = False, None, None
            st.rgb, st.red_labels, st.bar_theme = (0.0, 0.06, 1.0), True, True
            st.grad_orient, st.grad_angle = "tide", 0.0
        finally:
            self.release("invert")
            self.assertEqual(self.word("grad-invert"), "0")
            self.assertFalse(st.grad_invert)
            self.ns["ROT"] = old_rot
            self.app.area.w, self.app.area.h = old_size
            self.app.mode, self.app.pack_id, self.app.lrt = old_mode
            self.app.latched = old_latched
            self.app.caps = old_caps
            self.app.touch = old_touch
            self.app.close_panel()

    def test_the_advanced_block_hides_until_tapped(self):
        """\u00a799: the Gradient pane's Advanced block is hidden until the
        user taps to expose it - the adv toggle writes the grad-adv word,
        the block (Alpha, Trough, Hue/Sat/Val) appears in place of the
        joystick row, and one more tap hides it again.  The hsv steppers
        write the very words the Colors pane owns."""
        st = self.app.st
        self.app.open_panel("gradient")
        ids = [it[1][1] for it in self.app.items()]
        self.assertNotIn("alpha-", ids, "hidden by default")
        self.assertIn("rotate", ids)
        self.release("adv")
        ids = [it[1][1] for it in self.app.items()]
        for want in ("alpha-", "alpha+", "trough-", "sheen-", "sheen+",
                     "hue-", "sat-", "val+"):
            self.assertIn(want, ids, "the block is exposed")
        self.assertNotIn("rotate", ids, "the stick steps aside while exposed")
        self.assertEqual(self.word("grad-adv"), "on")
        self.release("hue+")                       # 102: the SHEEN's own word now
        self.assertEqual(self.word("grad-hue"), "15")
        self.assertIsNone(self.word("hue"),
                          "the theme-wide hue word is never touched from here")
        self.release("adv")
        ids = [it[1][1] for it in self.app.items()]
        self.assertNotIn("alpha-", ids, "hidden again")
        self.assertIn("rotate", ids, "the stick returns")
        self.assertIsNone(self.word("grad-adv"))
        self.app.close_panel()
        self.ns["remove_word"]("grad-hue")
        self.app.st.apply()

    def test_concentric_rings_on_every_face(self):
        """\u00a7103: the 'concentric' orient maps the SAME ramp stops radially
        from each face's own centre - the pressed-key glow's circular
        shape as the reference - so every key reads rings no matter its
        shape: bright centre, the base at ALL four edges (a linear ramp
        cannot do that), the full ramp completing inside the face, and the
        per-key phase stepping the ring's start like the tide's drift.
        The Orient cycle passes through it; unselected themes render
        byte-identically."""
        import cairo
        st = self.app.st
        self.ns["write_word"]("grad-orient", "concentric")
        st.apply()
        base = (0.0, 0.06, 1.0)
        try:
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 200, 80)
            cr = cairo.Context(surf)

            def ring(phase):
                cr.set_source_rgb(*base); cr.paint()
                self.app.paint_flow(cr, 0, 0, 200, 80, base, phase)
                d, stride = bytes(surf.get_data()), surf.get_stride()
                def px(x, y):
                    j = int(y) * stride + int(x) * 4
                    return tuple(d[j + k] for k in (2, 1, 0))
                return px, d, stride

            px, d, stride = ring(0.0)
            c, l, r = px(100, 40), px(8, 40), px(192, 40)
            t_, b = px(100, 6), px(100, 74)
            self.assertGreater(sum(c), sum(l) + 60,
                               "bright centre, dark both x-ends")
            self.assertGreater(sum(c), sum(t_) + 60,
                               "dark above - the full ramp inside the face")
            self.assertLess(abs(sum(l) - sum(r)), 30, "x-symmetric rings")
            self.assertEqual((0, 15, 255), l, "the rim reads the base")
            # 104: the rings FOLLOW THE FACE - points at the same
            # edge-distance read the same colour (a clipped circle differs)
            self.assertEqual(px(100, 6), px(30, 6),
                             "the rings follow the shape, not a circle")
            self.assertEqual(px(170, 6), px(30, 6),
                             "both sides of the wide face agree")
            self.assertEqual(px(192, 74), px(192, 40),
                             "distance-from-EDGE governs, not the centre")
            # the phase steps the ring's start: the band region moves
            _, d180, _ = ring(180.0)
            j = 40 * stride + 30 * 4
            self.assertNotEqual(tuple(d[j + k] for k in (2, 1, 0)),
                                tuple(d180[j + k] for k in (2, 1, 0)),
                                "the per-key phase steps the ring's start")
            # the Orient cycle passes through it
            self.app.open_panel("gradient")
            seen = []
            for _ in range(6):
                self.release("orient")
                seen.append(self.word("grad-orient"))
            self.assertEqual(seen, ["contour", "off", "tide", "horizontal",
                                     "vertical", "concentric"],
                             "the full cycle from concentric, wrapping home")
            self.app.close_panel()
        finally:
            self.ns["remove_word"]("grad-orient")
            st.apply()

    def test_the_advanced_hue_tunes_only_the_sheen(self):
        """\u00a7102: the Gradient pane's Hue/Sat/Val steppers tune ONLY the
        sheen - the grad-hue/grad-sat/grad-val words rotate the light
        plateau's own colour while the fill, the trough and the rest of
        the theme stay verbatim; they compose with invert (the shade
        rotates too, never complementing); zero restores byte-verbatim."""
        import cairo
        st = self.app.st
        old_rot, self.ns["ROT"] = self.ns["ROT"], 0
        old_size = (self.app.area.w, self.app.area.h)
        self.app.area.w, self.app.area.h = 654, 245
        old_mode = (self.app.mode, self.app.pack_id, self.app.lrt)
        self.app.mode, self.app.pack_id, self.app.lrt = "keys", None, None
        old_latched, self.app.latched = self.app.latched, set()
        old_caps, self.app.caps = self.app.caps, False
        old_touch, self.app.touch = self.app.touch, {}

        def own():
            self.ns["write_word"]("glow", "chromo-tide")   # the palette follows the word
            st.apply()
            st.style, st.chromo, st.filled, st.raised = "chromo-tide", True, True, False
            st.wave, st.flow_on, st.noise, st.erosion = "flow", True, 0, 0
            st.glow_noise, st.font_mask, st.fill_mask = False, None, None
            st.rgb, st.red_labels, st.bar_theme = (0.0, 0.06, 1.0), True, True
            st.grad_orient, st.grad_angle, st.grad_blend = "tide", 0.0, "normal"
        try:
            own()

            def render():
                surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 654, 245)
                self.app.draw(self.app.area, cairo.Context(surf), 654, 245)
                return bytes(surf.get_data())

            def px(d, fx):
                qk = next(it for it in self.app.items()
                          if it[0] == "key" and it[2] == "q")
                x, y, iw, ih = [int(v) for v in qk[3:7]]
                row = y + ih // 3
                j = row * 654 * 4 + (x + 4 + int((iw - 8) * fx)) * 4
                return tuple(d[j + k] for k in (2, 1, 0))

            base = render()
            self.assertEqual(px(base, 0.95), (0, 15, 255), "the canonical fill")
            self.ns["write_word"]("grad-hue", "180")
            st.apply(); own()
            tuned = render()
            self.assertEqual(px(tuned, 0.95), (0, 15, 255),
                             "the FILL stays verbatim - the hue is sheen-only")
            self.assertNotEqual(px(tuned, 0.05), px(base, 0.05),
                                "the sheen's hue rotated")
            self.ns["remove_word"]("grad-hue")
            st.apply(); own()
            self.assertEqual(render(), base, "zero restores byte-verbatim")
            st.grad_invert = True
            self.ns["write_word"]("grad-hue", "90")
            st.apply(); own()
            inv = render()
            self.assertEqual(px(inv, 0.95), (0, 15, 255),
                             "under invert the fill still stays verbatim")
            self.ns["remove_word"]("grad-hue")
        finally:
            st.grad_invert = False
            self.ns["remove_word"]("grad-hue")
            self.ns["remove_word"]("grad-sat")
            self.ns["remove_word"]("grad-val")
            self.ns["write_word"]("glow", "chromo")
            st.apply()
            self.ns["ROT"] = old_rot
            self.app.area.w, self.app.area.h = old_size
            self.app.mode, self.app.pack_id, self.app.lrt = old_mode
            self.app.latched = old_latched
            self.app.caps = old_caps
            self.app.touch = old_touch

    def test_contour_lands_the_cornsweet_center_on_the_boundary(self):
        """\u00a7107: 'contour' - the companion to the banded concentric rings
        (the operator: 'keep it as concentric and name the fixed gradient
        im requesting something else. both gradients should reach the
        boundry of the fill').  The Cornsweet ramp's CENTER - the trough -
        lands directly on the fill's boundary edge; the interior rises
        smoothly onto the plateau (the base unflipped, the LIGHT plateau
        flipped - the polarity mirror behaving exactly as the other
        gradients' toggle); both modes reach the boundary; the origin
        moves the landing inward at single weight; the cycle carries
        both."""
        import cairo
        st = self.app.st
        base = (0.0, 0.06, 1.0)
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 200, 80)
        cr = cairo.Context(surf)
        stride = surf.get_stride()

        def px(d, x, y):
            j = int(y) * stride + int(x) * 4
            return tuple(d[j + k] for k in (2, 1, 0))

        def render(orient, flip=False, ox=0.0):
            self.ns["write_word"]("grad-orient", orient)
            if flip:
                self.ns["write_word"]("grad-flip", "1")
            else:
                self.ns["remove_word"]("grad-flip")
            st.apply()
            st.grad_angle = 0.0
            cr.set_source_rgb(*base); cr.paint()
            self.app.paint_grad(cr, 0, 0, 200, 80, base, 0.0, ox, 0.0)
            return bytes(surf.get_data())
        try:
            dc = render("concentric")
            self.assertEqual(px(dc, 8, 40), (0, 15, 255),
                             "concentric verbatim: the rim is the base")
            self.assertEqual(px(dc, 100, 40), (158, 164, 255),
                             "concentric verbatim: the light core")
            dt = render("contour")
            edge, dip, mid, core = px(dt, 1, 40), px(dt, 4, 40), px(dt, 100, 26), px(dt, 100, 40)
            self.assertLessEqual(edge[2], 170,
                                 "the trough lands on the boundary")
            self.assertLess(edge[2], dip[2],
                            "and the interior rises monotonically")
            self.assertLess(dip[2], mid[2])
            self.assertEqual(core, (0, 15, 255),
                             "the core is the base plateau")
            self.assertLessEqual(px(dt, 100, 1)[2], 170,
                                 "all four edges carry the dip - it reaches the boundary")
            self.assertLessEqual(px(dt, 100, 79)[2], 170)
            df = render("contour", flip=True)
            edgef, coref = px(df, 1, 40), px(df, 100, 40)
            self.assertLessEqual(edgef[2], 170,
                                 "flipped: the trough still on the boundary")
            self.assertGreater(sum(coref), 350,
                               "flipped: the interior rises onto the LIGHT plateau")
            d25 = render("contour", ox=0.25)
            moved = sum(1 for j in range(0, len(dt), 4)
                        if dt[j:j + 3] != d25[j:j + 3])
            self.assertGreater(moved, 300, "the origin moves the landing inward")
            self.app.open_panel("gradient")
            seen = []
            for _ in range(7):
                self.release("orient")
                seen.append(self.word("grad-orient"))
            self.assertIn("contour", seen)
            self.assertIn("concentric", seen)
            self.assertEqual(seen[-1], "off", "the cycle wraps through both")
            self.app.close_panel()
        finally:
            self.ns["remove_word"]("grad-orient")
            self.ns["remove_word"]("grad-flip")
            st.apply()

    def test_the_spread_stick_and_settleable_quantization(self):
        """\u00a7106/\u00a7106b: Spread is a THIRD joystick beside angle and origin
        (the steppers leave the Advanced row); its x-axis walks 50-500 in
        10s with a dead centre at the canonical 100, the release writes
        the word (100 removes it), and every joystick is STIFF
        (PANE_JOY_GAIN: full range needs dragging past the ring's drawn
        edge) with settleable steps - the angle in 1-degree, the origin
        in 0.01s."""
        st = self.app.st
        old_size = (self.app.area.w, self.app.area.h)
        self.app.area.w, self.app.area.h = 654, 245
        old_rot, self.ns["ROT"] = self.ns["ROT"], 0
        try:
            self.app.open_panel("gradient")
            items = {it[1][1]: it for it in self.app.items()}
            self.assertIn("spread", items, "the third stick")
            sj = items["spread"]
            x, y, w, h = sj[3], sj[4], sj[5], sj[6]
            cx, cy, R = x + w / 2, y + h / 2, min(w, h) * 0.5
            lim = 1.0 / self.ns["PANE_JOY_GAIN"]
            self.app.drag(sj, cx + lim * R, cy)
            self.assertEqual(st.grad_spread, 500, "the full stiff push reaches 500")
            self.app.drag(sj, cx + R, cy)
            self.assertEqual(st.grad_spread, 340,
                             "the ring's drawn edge no longer maxes it - stiffer")
            self.app.drag(sj, cx + 0.05 * R, cy)
            self.assertEqual(st.grad_spread, 100, "the dead centre")
            self.app.drag(sj, cx - lim * R, cy)
            self.assertEqual(st.grad_spread, 50, "clamped at 50")
            self.release("spread")
            self.assertEqual(self.word("grad-spread"), "50")
            self.app.drag(sj, cx, cy)
            self.release("spread")
            self.assertIsNone(self.word("grad-spread"), "100 removes the word")
            rj = items["rotate"]
            rx, ry, rw, rh = rj[3], rj[4], rj[5], rj[6]
            self.app.drag(rj, rx + rw / 2 + 0.8 * min(rw, rh) * 0.5,
                          ry + rh / 2 - 0.3 * min(rw, rh) * 0.5)
            self.assertLess(abs(st.grad_angle - round(st.grad_angle)), 1e-9,
                            "the angle settles in 1-degree steps")
            oj = items["origin"]
            ox_, oy_, ow, oh = oj[3], oj[4], oj[5], oj[6]
            oR = min(ow, oh) * 0.5
            self.app.drag(oj, ox_ + ow / 2 + 0.6 * oR, oy_ + oh / 2 + 0.4 * oR)
            self.assertLess(abs(st.grad_ox / 0.01 - round(st.grad_ox / 0.01)), 1e-9,
                            "the origin settles in 0.01 steps")
            self.assertLess(abs(st.grad_oy / 0.01 - round(st.grad_oy / 0.01)), 1e-9)
            self.assertIn("Spread", self.app.panel_text("readout"))
            self.release("adv")
            ids = [it[1][1] for it in self.app.items()]
            self.assertNotIn("spread-", ids, "the stepper is gone from the block")
            self.assertIn("alpha-", ids)
        finally:
            self.app.close_panel()
            self.ns["remove_word"]("grad-spread")
            self.ns["remove_word"]("grad-angle")
            self.ns["remove_word"]("grad-origin")
            st.apply()
            self.ns["ROT"] = old_rot
            self.app.area.w, self.app.area.h = old_size

    def test_spread_scales_the_ramp_and_concentric_rides_inwards(self):
        """\u00a7105: the Advanced Spread scales every stop position around the
        midline - one knob for EVERY style (tide, horizontal, vertical,
        concentric): 200 widens the transition (the light plateau shrinks),
        50 tightens it, and BOTH the absent word and the explicit 100
        render byte-verbatim.  In concentric the origin joystick moves
        the gradient INWARDS alongside the angle's phase."""
        import cairo
        st = self.app.st
        base = (0.0, 0.06, 1.0)
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 200, 80)
        cr = cairo.Context(surf)
        stride = surf.get_stride()

        def px(d, x, y):
            j = int(y) * stride + int(x) * 4
            return tuple(d[j + k] for k in (2, 1, 0))

        try:
            for orient in ("tide", "horizontal", "vertical", "concentric"):
                self.ns["write_word"]("grad-orient", orient)
                st.apply()
                st.grad_angle = 0.0
                cr.set_source_rgb(*base); cr.paint()
                self.app.paint_grad(cr, 0, 0, 200, 80, base, 0.0, 0.0, 0.0)
                a = bytes(surf.get_data())
                self.ns["write_word"]("grad-spread", "100")
                st.apply()
                st.grad_angle = 0.0
                cr.set_source_rgb(*base); cr.paint()
                self.app.paint_grad(cr, 0, 0, 200, 80, base, 0.0, 0.0, 0.0)
                self.assertEqual(bytes(surf.get_data()), a,
                                 f"{orient}: the explicit 100 renders verbatim")
                self.ns["remove_word"]("grad-spread")

            def light_edge(d):
                for x in range(10, 100):
                    if abs(px(d, x, 40)[0] - 158) > 8:
                        return x
                return 100

            self.ns["write_word"]("grad-orient", "horizontal")
            st.apply()
            st.grad_angle = 0.0
            cr.set_source_rgb(*base); cr.paint()
            self.app.paint_grad(cr, 0, 0, 200, 80, base, 0.0, 0.0, 0.0)
            canon = bytes(surf.get_data())
            for word, expect in (("200", "wider"), ("50", "tighter")):
                self.ns["write_word"]("grad-spread", word)
                st.apply()
                st.grad_angle = 0.0
                cr.set_source_rgb(*base); cr.paint()
                self.app.paint_grad(cr, 0, 0, 200, 80, base, 0.0, 0.0, 0.0)
                e = light_edge(bytes(surf.get_data()))
                if expect == "wider":
                    self.assertLess(e, light_edge(canon),
                                    "200 widens: the plateau shrinks")
                else:
                    self.assertGreater(e, light_edge(canon),
                                       "50 tightens: the plateau grows")
            self.ns["remove_word"]("grad-spread")

            self.ns["write_word"]("grad-orient", "concentric")
            st.apply()
            st.grad_angle = 0.0
            cr.set_source_rgb(*base); cr.paint()
            self.app.paint_grad(cr, 0, 0, 200, 80, base, 0.0, 0.0, 0.0)
            c0 = bytes(surf.get_data())
            cr.set_source_rgb(*base); cr.paint()
            self.app.paint_grad(cr, 0, 0, 200, 80, base, 0.0, 0.25, 0.0)
            c1 = bytes(surf.get_data())
            moved = sum(1 for j in range(0, len(c0), 4) if c0[j:j + 3] != c1[j:j + 3])
            # 106c: the origin rides the ring start at DOUBLE weight - the
            # single-weight 105 moved 4,936 px at 0.25, the doubled > 5,500
            self.assertGreater(moved, 5500,
                              "the origin moves the gradient inwards at 2x")
        finally:
            self.ns["remove_word"]("grad-spread")
            self.ns["remove_word"]("grad-orient")
            st.apply()

    def test_alpha_and_trough_tune_the_flow(self):
        """\u00a799: the Advanced knobs reach the engine - Trough 0 lifts the
        dip (the face's band brightens), Alpha 50 thins the whole gradient
        layer (the face darkens toward what is under it), and the absent
        words render byte-identically to the canonical flow."""
        import cairo
        st = self.app.st
        old_rot, self.ns["ROT"] = self.ns["ROT"], 0
        old_size = (self.app.area.w, self.app.area.h)
        self.app.area.w, self.app.area.h = 654, 245
        old_mode = (self.app.mode, self.app.pack_id, self.app.lrt)
        self.app.mode, self.app.pack_id, self.app.lrt = "keys", None, None
        old_latched, self.app.latched = self.app.latched, set()
        old_caps, self.app.caps = self.app.caps, False
        old_touch, self.app.touch = self.app.touch, {}
        try:
            st.style, st.chromo, st.filled, st.raised = "chromo-tide", True, True, False
            st.wave, st.flow_on, st.noise, st.erosion = "flow", True, 0, 0
            st.glow_noise, st.font_mask, st.fill_mask = False, None, None
            st.rgb, st.red_labels, st.bar_theme = (0.0, 0.06, 1.0), True, True
            st.grad_orient, st.grad_angle = "tide", 0.0

            def render():
                surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 654, 245)
                self.app.draw(self.app.area, cairo.Context(surf), 654, 245)
                return bytes(surf.get_data())

            def qlum(d):
                qk = next(it for it in self.app.items()
                          if it[0] == "key" and it[2] == "q")
                x, y, iw, ih = [int(v) for v in qk[3:7]]
                stride = 654 * 4
                n = t = 0
                for yy in range(y, y + ih):
                    for xx in range(x, x + iw):
                        j = yy * stride + xx * 4
                        t += d[j + 2] + d[j + 1] + d[j]
                        n += 1
                return t / n

            base = render()
            self.ns["write_word"]("grad-trough", "0")
            st.apply()
            st.style, st.chromo, st.filled, st.raised = "chromo-tide", True, True, False
            st.wave, st.flow_on, st.noise, st.erosion = "flow", True, 0, 0
            st.glow_noise, st.font_mask, st.fill_mask = False, None, None
            st.rgb, st.red_labels, st.bar_theme = (0.0, 0.06, 1.0), True, True
            st.grad_orient, st.grad_angle = "tide", 0.0
            self.assertGreater(qlum(render()), qlum(base),
                               "Trough 0 lifts the dip: the band brightens")
            self.ns["remove_word"]("grad-trough")
            st.apply()
            st.style, st.chromo, st.filled, st.raised = "chromo-tide", True, True, False
            st.wave, st.flow_on, st.noise, st.erosion = "flow", True, 0, 0
            st.glow_noise, st.font_mask, st.fill_mask = False, None, None
            st.rgb, st.red_labels, st.bar_theme = (0.0, 0.06, 1.0), True, True
            st.grad_orient, st.grad_angle = "tide", 0.0
            self.assertEqual(render(), base, "the canonical restores verbatim")
            self.ns["write_word"]("grad-light", "0")
            st.apply()
            st.style, st.chromo, st.filled, st.raised = "chromo-tide", True, True, False
            st.wave, st.flow_on, st.noise, st.erosion = "flow", True, 0, 0
            st.glow_noise, st.font_mask, st.fill_mask = False, None, None
            st.rgb, st.red_labels, st.bar_theme = (0.0, 0.06, 1.0), True, True
            st.grad_orient, st.grad_angle = "tide", 0.0
            sheen0 = render()
            qk = next(it for it in self.app.items()
                      if it[0] == "key" and it[2] == "q")
            x, y, iw, ih = [int(v) for v in qk[3:7]]
            stride = 654 * 4
            row = y + ih // 3
            j = row * stride + (x + 4 + int((iw - 8) * 0.05)) * 4
            end = tuple(sheen0[j + k] for k in (2, 1, 0))
            self.assertLess(abs(end[0] - 0), 60,
                            "Sheen 0 lands the plateau AT the base's own colour")
            j2 = row * stride + (x + 4 + int((iw - 8) * 0.95)) * 4
            end2 = tuple(sheen0[j2 + k] for k in (2, 1, 0))
            self.assertEqual(end, end2,
                             "no hue shift: the light end equals the dark end")
            self.ns["remove_word"]("grad-light")
            st.apply()
            st.style, st.chromo, st.filled, st.raised = "chromo-tide", True, True, False
            st.wave, st.flow_on, st.noise, st.erosion = "flow", True, 0, 0
            st.glow_noise, st.font_mask, st.fill_mask = False, None, None
            st.rgb, st.red_labels, st.bar_theme = (0.0, 0.06, 1.0), True, True
            st.grad_orient, st.grad_angle = "tide", 0.0
            self.assertEqual(render(), base, "the canonical restores verbatim")
            self.ns["write_word"]("grad-alpha", "50")
            st.apply()
            st.style, st.chromo, st.filled, st.raised = "chromo-tide", True, True, False
            st.wave, st.flow_on, st.noise, st.erosion = "flow", True, 0, 0
            st.glow_noise, st.font_mask, st.fill_mask = False, None, None
            st.rgb, st.red_labels, st.bar_theme = (0.0, 0.06, 1.0), True, True
            st.grad_orient, st.grad_angle = "tide", 0.0
            self.assertLess(qlum(render()), qlum(base),
                            "Alpha 50 thins the gradient layer")
            self.ns["remove_word"]("grad-alpha")
            st.apply()
            st.style, st.chromo, st.filled, st.raised = "chromo-tide", True, True, False
            st.wave, st.flow_on, st.noise, st.erosion = "flow", True, 0, 0
            st.glow_noise, st.font_mask, st.fill_mask = False, None, None
            st.rgb, st.red_labels, st.bar_theme = (0.0, 0.06, 1.0), True, True
            st.grad_orient, st.grad_angle = "tide", 0.0
            self.assertEqual(render(), base, "absent words are the canonical")
        finally:
            self.ns["remove_word"]("grad-trough")
            self.ns["remove_word"]("grad-light")
            self.ns["remove_word"]("grad-alpha")
            st.apply()
            self.ns["ROT"] = old_rot
            self.app.area.w, self.app.area.h = old_size
            self.app.mode, self.app.pack_id, self.app.lrt = old_mode
            self.app.latched = old_latched
            self.app.caps = old_caps
            self.app.touch = old_touch

    def test_gradient_preview_shows_every_affected_element(self):
        """The pane's preview renders the flow on every element kind the
        board paints it on (letter, dim, mode, wide) - not only the letter
        cell (request 2026-12-10: 'only the first square with q previews')
        - and a fill mask flattens the cell that has no ink to keep it."""
        import cairo
        st = self.app.st
        st.style, st.chromo, st.red_labels, st.filled = "chromo-tide", True, True, True
        st.raised, st.glow_noise, st.rgb, st.wave = False, True, (1.0, 0.02, 0.0), "flow"
        st.noise, st.erosion, st.bar_theme = 0, 0, True
        st.grad_blend, st.grad_flip, st.grad_invert = "normal", False, False
        st.flow_on = True                      # §88: the preview gates on the switch (owned here)
        old_rot, self.ns["ROT"] = self.ns["ROT"], 0
        old_size = (self.app.area.w, self.app.area.h)
        self.app.area.w, self.app.area.h = 654, 245
        try:
            self.app.open_panel("gradient")

            def light_counts():
                surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 654, 245)
                self.app.draw(self.app.area, cairo.Context(surf), 654, 245)
                surf.flush()
                data, stride = bytes(surf.get_data()), surf.get_stride()
                prev = next(it for it in self.app.items() if it[1] == ("gradient", "theme"))
                px0, py0, pw, ph = int(prev[3]) + 5, int(prev[4]) + 5, int(prev[5]) - 10, int(prev[6]) - 22
                out = {}
                for name, fx, cwf in (("q", 0.000, 0.20), ("1", 0.213, 0.20),
                                      ("Shift", 0.426, 0.20), ("wide", 0.64, 0.36)):
                    x0 = px0 + int(fx * pw)
                    x1 = x0 + int(cwf * pw) - 6
                    light = 0
                    for yy in range(py0 + 3, py0 + ph - 4, 2):
                        for xx in range(x0 + 4, x1, 2):
                            i = yy * stride + xx * 4
                            if 0.299 * data[i + 2] + 0.587 * data[i + 1] + 0.114 * data[i] > 140:
                                light += 1
                    out[name] = light
                return out

            counts = light_counts()
            for name, light in counts.items():
                self.assertGreater(light, 40, "a preview cell without the gradient: " + name)
            st.fill_mask = "gradient"          # the wide cell has no ink box: nothing keeps the flow
            self.assertEqual(light_counts()["wide"], 0)
        finally:
            self.app.close_panel()
            self.ns["ROT"] = old_rot
            self.app.area.w, self.app.area.h = old_size
            st.font_mask, st.fill_mask = "off", "off"

    def test_flow_phase_modes(self):
        """tide steps diagonally with position; horizontal/vertical hold
        every face uniform; the rotation joystick's angle turns the axis
        in every mode."""
        st = self.app.st
        st.grad_orient, st.grad_angle = "tide", 0.0
        self.assertAlmostEqual(st.flow_phase(100, 60), 40.0)
        st.grad_angle = 45.0
        self.assertAlmostEqual(st.flow_phase(100, 60), 85.0)
        st.grad_orient = "horizontal"
        self.assertAlmostEqual(st.flow_phase(100, 60), 45.0)
        st.grad_orient = "vertical"
        self.assertAlmostEqual(st.flow_phase(100, 60), 135.0)

    def test_rotate_joystick_sets_angle_and_release_writes(self):
        """A deliberate push rotates the axis to the stick's angle (live in
        st, so the preview follows the finger); release writes the file."""
        self.app.open_panel("gradient")
        stick = next(it for it in self.app.items() if it[1] == ("gradient", "rotate"))
        _, _, _, x, y, w, h = stick
        cx, cy, R = x + w / 2, y + h / 2, min(w, h) * 0.5
        self.app.drag(stick, cx + 0.7 * R, cy)            # push right
        self.assertAlmostEqual(self.app.st.grad_angle, 0.0)
        self.assertIsNone(self.word("grad-angle"))        # live only until release
        self.app.drag(stick, cx, cy - 0.7 * R)             # push up
        self.assertAlmostEqual(self.app.st.grad_angle, 90.0)
        self.app.drag(stick, cx - 0.7 * R, cy - 0.7 * R)   # up-left diagonal
        self.assertAlmostEqual(self.app.st.grad_angle, 135.0)
        self.app.release(stick)
        self.assertEqual(self.word("grad-angle"), "135")
        self.app.st.apply()
        self.assertAlmostEqual(self.app.st.grad_angle, 135.0)

    def test_rotate_joystick_dead_centre_keeps_angle(self):
        """A resting tap near the origin must not spin the axis."""
        self.app.open_panel("gradient")
        stick = next(it for it in self.app.items() if it[1] == ("gradient", "rotate"))
        _, _, _, x, y, w, h = stick
        cx, cy, R = x + w / 2, y + h / 2, min(w, h) * 0.5
        self.app.st.grad_angle = 90.0
        self.app.drag(stick, cx + 0.1 * R, cy + 0.1 * R)   # inside the dead zone
        self.assertAlmostEqual(self.app.st.grad_angle, 90.0)
        self.app.release(stick)
        self.assertEqual(self.word("grad-angle"), "90")

    def test_origin_joystick_offsets_and_release_writes(self):
        """The origin joystick's vector IS the offset: full deflection
        puts the gradient's centre on the face's edge (0.5), a centre tap
        recentres; release writes the pair."""
        st = self.app.st
        self.app.open_panel("gradient")
        stick = next(it for it in self.app.items() if it[1] == ("gradient", "origin"))
        _, _, _, x, y, w, h = stick
        cx, cy, R = x + w / 2, y + h / 2, min(w, h) * 0.5
        lim = 1.0 / self.ns["PANE_JOY_GAIN"]               # 106b: the stiff push
        self.app.drag(stick, cx + lim * R, cy)             # full right (past the ring)
        self.assertAlmostEqual(st.grad_ox, 0.5, places=4)
        self.assertAlmostEqual(st.grad_oy, 0.0, places=4)
        self.assertIsNone(self.word("grad-origin"))        # live only until release
        self.app.drag(stick, cx + 0.4 * lim * R, cy + 0.6 * lim * R)   # down-right partial
        self.assertAlmostEqual(st.grad_ox, 0.2, places=4)
        self.assertAlmostEqual(st.grad_oy, 0.3, places=4)
        self.app.drag(stick, cx, cy)                       # centre tap recentres
        self.assertAlmostEqual(st.grad_ox, 0.0, places=4)
        self.assertAlmostEqual(st.grad_oy, 0.0, places=4)
        self.app.drag(stick, cx - 0.6 * lim * R, cy - 0.6 * lim * R)   # up-left, the stiff push
        self.app.release(stick)
        self.assertEqual(self.word("grad-origin"), "-0.3,-0.3")
        self.app.st.apply()
        self.assertAlmostEqual(st.grad_ox, -0.3, places=4)

    def test_env_override_badges_and_blocks(self):
        os.environ["HINGEBOARD_GRAD_ANGLE"] = "45"
        try:
            self.app.st.apply()
            self.assertAlmostEqual(self.app.st.grad_angle, 45.0)
            self.app.open_panel("gradient")
            stick = next(it for it in self.app.items() if it[1] == ("gradient", "rotate"))
            _, _, _, x, y, w, h = stick
            cx, cy, R = x + w / 2, y + h / 2, min(w, h) * 0.5
            self.app.drag(stick, cx, cy - 0.7 * R)        # the drag is inert under env
            self.assertAlmostEqual(self.app.st.grad_angle, 45.0)
            self.app.release(stick)
            self.assertIsNone(self.word("grad-angle"))     # no losing file written
            rlabel = next(it for it in self.app.items() if it[1] == ("gradient", "readout"))[2]
            self.assertIn("env", rlabel)                   # the readout badges the angle
            ostick = next(it for it in self.app.items() if it[1] == ("gradient", "origin"))
            _, _, _, ox0, oy0, ow, oh = ostick
            ocx, ocy, oR = ox0 + ow / 2, oy0 + oh / 2, min(ow, oh) * 0.5
            olim = 1.0 / self.ns["PANE_JOY_GAIN"]
            self.app.drag(ostick, ocx + olim * oR, ocy)    # origin is NOT blocked by the angle env
            self.assertAlmostEqual(self.app.st.grad_ox, 0.5, places=4)
            self.app.release(ostick)
            self.assertEqual(self.word("grad-origin"), "0.5,0")
            self.release("orient")                        # orient is not blocked either
            # (apply() left orient on chromo's new theme default 'off'; one
            # tap crosses into tide - the point is that it moved at all)
            self.assertEqual(self.word("grad-orient"), "tide")
        finally:
            os.environ.pop("HINGEBOARD_GRAD_ANGLE")
            self.app.st.apply()

    def test_done_closes(self):
        self.app.open_panel("gradient")
        self.release("done")
        self.assertIsNone(self.app.panel)


if __name__ == "__main__":
    unittest.main()

