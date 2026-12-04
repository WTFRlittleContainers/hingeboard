#!/usr/bin/env python3
"""Event-level regression tests for duo-touchpad's gesture state machine.

The tests feed raw contact frames directly to TouchpadCore with a fake uinput mouse.
They do not touch /dev/uinput, /dev/input, the compositor, or the panel.
"""
import importlib.util
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('duo_touchpad', ROOT / 'duo-touchpad.py')
tp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tp)

BTN_LEFT, BTN_RIGHT, BTN_MIDDLE = tp.BTN_LEFT, tp.BTN_RIGHT, tp.BTN_MIDDLE


class FakeMouse:
    def __init__(self):
        self.events = []
        self.held = set()

    def move(self, dx, dy):
        self.events.append(('move', round(dx, 3), round(dy, 3)))

    def pin_corner(self):
        self.events.append(('pin',))

    def scroll(self, wheel_v, wheel_h):
        self.events.append(('scroll', wheel_v, wheel_h))

    def click(self, btn):
        self.events.append(('click', btn))

    def button(self, btn, down):
        if down:
            self.held.add(btn)
        else:
            self.held.discard(btn)
        self.events.append(('button', btn, down))

    def close(self):
        pass


def make_core(mode='relative', **kwargs):
    mouse = FakeMouse()
    rect = {'x': 0, 'y': 0, 'w': 720, 'h': 540, 'scale': 2.5, 'transform': 'Normal'}
    defaults = dict(
        speed=1.0, transform='Normal',
        tap_move=30, tap_time=0.35, double_gap=0.50, drag_slop=30,
        known_corner=lambda: (719, 539),
        close_overview=lambda: None,
        later=lambda delay, fn: None,
        debug=False, logfn=lambda *a: None)
    defaults.update(kwargs)
    core = tp.TouchpadCore(mouse, mode, rect, 1350, 1800, **defaults)
    return core, mouse


def clicks(mouse, btn=BTN_LEFT):
    return [e for e in mouse.events if e[0] == 'click' and e[1] == btn]


def buttons(mouse, btn=BTN_LEFT):
    return [e for e in mouse.events if e[0] == 'button' and e[1] == btn]


def moves(mouse):
    return [e for e in mouse.events if e[0] == 'move']


class TapTests(unittest.TestCase):
    def test_relative_single_tap_clicks(self):
        core, mouse = make_core()
        core.frame(0.00, [(500, 500)])
        core.frame(0.15, [(502, 501)])
        core.frame(0.20, [])
        self.assertEqual(len(clicks(mouse)), 1)
        self.assertFalse(buttons(mouse))

    def test_relative_tap_with_wobble_clicks(self):
        core, mouse = make_core()
        core.frame(0.00, [(500, 500)])
        core.frame(0.10, [(520, 500)])      # 20 px < tap_move 30
        core.frame(0.15, [(500, 500)])
        core.frame(0.20, [])
        self.assertEqual(len(clicks(mouse)), 1)

    def test_relative_large_excursion_does_not_click(self):
        core, mouse = make_core()
        core.frame(0.00, [(500, 500)])
        core.frame(0.10, [(540, 500)])      # 40 px; out and back
        core.frame(0.15, [(500, 500)])
        core.frame(0.20, [])
        self.assertFalse(clicks(mouse))

    def test_slow_tap_does_not_click(self):
        core, mouse = make_core()
        core.frame(0.00, [(500, 500)])
        core.frame(0.40, [(500, 500)])
        core.frame(0.45, [])
        self.assertFalse(clicks(mouse))

    def test_finish_is_idempotent(self):
        core, mouse = make_core()
        core.frame(0.00, [(500, 500)])
        core.frame(0.10, [])
        core.frame(0.10, [])
        self.assertEqual(len(clicks(mouse)), 1)

    def test_finish_without_empty_frame_clicks(self):
        core, mouse = make_core()
        core.frame(0.00, [(500, 500)])
        core.finish(0.10)                  # finish is a public, idempotent API
        core.frame(0.10, [])
        self.assertEqual(len(clicks(mouse)), 1)


class DoubleTapDragTests(unittest.TestCase):
    def first_tap(self, core, t=0.0):
        core.frame(t, [(500, 500)])
        core.frame(t + 0.05, [])

    def test_double_tap_drag_holds_button(self):
        core, mouse = make_core()
        self.first_tap(core)
        self.assertEqual(len(clicks(mouse)), 1)
        core.frame(0.30, [(500, 500)])
        core.frame(0.40, [(540, 500)])      # 40 px > drag_slop 18
        core.frame(0.50, [])
        self.assertEqual(len(clicks(mouse)), 1)       # no click on drag release
        self.assertEqual(buttons(mouse), [('button', BTN_LEFT, True),
                                          ('button', BTN_LEFT, False)])

    def test_double_tap_too_slow_does_not_drag(self):
        core, mouse = make_core()
        self.first_tap(core)
        core.frame(1.00, [(500, 500)])      # > double_gap 0.50
        core.frame(1.10, [(540, 500)])
        core.frame(1.20, [])
        self.assertEqual(len(clicks(mouse)), 1)       # only the first tap
        self.assertFalse(buttons(mouse))

    def test_second_tap_without_movement_is_double_click(self):
        core, mouse = make_core()
        self.first_tap(core)
        core.frame(0.30, [(500, 500)])
        core.frame(0.35, [])
        self.assertEqual(len(clicks(mouse)), 2)
        self.assertFalse(buttons(mouse))

    def test_second_tap_with_wobble_is_double_click(self):
        core, mouse = make_core()
        self.first_tap(core)
        core.frame(0.30, [(500, 500)])
        core.frame(0.35, [(525, 500)])      # 25 px < drag_slop 30
        core.frame(0.40, [])
        self.assertEqual(len(clicks(mouse)), 2)
        self.assertFalse(buttons(mouse))

    def test_second_tap_held_then_moved_still_drags(self):
        core, mouse = make_core()
        self.first_tap(core)
        core.frame(0.30, [(500, 500)])
        core.frame(0.80, [(500, 500)])      # held past tap_time, still down
        core.frame(0.90, [(540, 500)])      # now move
        core.frame(1.00, [])
        self.assertEqual(len(clicks(mouse)), 1)
        self.assertTrue(buttons(mouse))


class AbsoluteTests(unittest.TestCase):
    def make_absolute(self):
        core, mouse = make_core('absolute')
        core.pin()
        core.calibrated = True
        core.pos = [719.0, 539.0]
        mouse.events.clear()
        return core, mouse

    def test_absolute_tap_clicks(self):
        core, mouse = self.make_absolute()
        core.frame(0.00, [(500, 500)])      # pointer moves to (200, 200)
        core.frame(0.15, [])
        self.assertEqual(len(clicks(mouse)), 1)
        self.assertFalse(buttons(mouse))

    def test_first_contact_repins_when_uncalibrated(self):
        core, mouse = make_core('absolute')
        core.calibrated = False
        core.pos = [0.0, 0.0]
        mouse.events.clear()
        core.frame(0.00, [(500, 500)])
        self.assertTrue([e for e in mouse.events if e[0] == 'pin'])
        self.assertTrue(core.calibrated)

    def test_set_rect_leaves_calibration_to_the_next_contact(self):
        core, mouse = self.make_absolute()
        mouse.events.clear()
        core.set_rect({'x': 0, 'y': 540, 'w': 720, 'h': 540,
                       'scale': 2.5, 'transform': 'Normal'})
        self.assertFalse(core.calibrated)
        self.assertTrue([e for e in mouse.events if e[0] == 'pin'])

    def test_pin_without_a_known_corner_does_not_move(self):
        core, mouse = make_core('absolute', known_corner=lambda: None)
        core.calibrated = False
        mouse.events.clear()
        core.pin()
        self.assertFalse(core.calibrated)
        self.assertFalse(mouse.events)

    def test_absolute_without_calibration_does_not_click(self):
        core, mouse = make_core('absolute', known_corner=lambda: None)
        core.calibrated = False
        mouse.events.clear()
        core.frame(0.00, [(500, 500)])
        core.frame(0.15, [])
        self.assertFalse(clicks(mouse))
        self.assertFalse(buttons(mouse))
        self.assertFalse([e for e in mouse.events if e[0] == 'move'])

    def test_absolute_small_wobble_is_a_tap(self):
        core, mouse = self.make_absolute()
        core.frame(0.00, [(500, 500)])
        core.frame(0.10, [(510, 500)])      # 10 px < tap_move 30
        core.frame(0.15, [])
        self.assertEqual(len(clicks(mouse)), 1)
        self.assertFalse(buttons(mouse))

    def test_absolute_wobble_below_tap_move_clicks(self):
        core, mouse = self.make_absolute()
        core.frame(0.00, [(500, 500)])
        core.frame(0.10, [(525, 500)])      # 25 px < tap_move 30
        core.frame(0.15, [])
        self.assertEqual(len(clicks(mouse)), 1)
        self.assertFalse(buttons(mouse))

    def test_absolute_movement_above_tap_move_drags(self):
        core, mouse = self.make_absolute()
        core.frame(0.00, [(500, 500)])
        core.frame(0.10, [(535, 500)])      # 35 px > tap_move 30
        core.frame(0.20, [])
        self.assertFalse(clicks(mouse))
        self.assertTrue(buttons(mouse))

    def test_absolute_two_finger_tap_moves_to_centroid(self):
        core, mouse = self.make_absolute()
        mouse.events.clear()
        core.frame(0.00, [(500, 500), (600, 500)])
        core.frame(0.10, [])
        self.assertTrue([e for e in mouse.events if e[0] == 'move'])
        self.assertEqual(len(clicks(mouse, BTN_RIGHT)), 1)

    def test_cancel_releases_drag_without_click(self):
        core, mouse = self.make_absolute()
        core.frame(0.00, [(500, 500)])
        core.frame(0.10, [(540, 500)])      # drag starts
        core.cancel()
        core.frame(0.20, [])
        self.assertFalse(clicks(mouse))
        self.assertEqual(buttons(mouse), [('button', BTN_LEFT, True),
                                          ('button', BTN_LEFT, False)])

    def test_absolute_press_drag_starts_at_origin(self):
        core, mouse = self.make_absolute()
        core.frame(0.00, [(500, 500)])
        before = len(mouse.events)
        core.frame(0.10, [(540, 500)])      # 40 px > drag_slop
        core.frame(0.20, [])
        self.assertEqual(len(clicks(mouse)), 0)
        self.assertEqual(buttons(mouse), [('button', BTN_LEFT, True),
                                          ('button', BTN_LEFT, False)])
        # The button press must come before the catch-up move, and after the
        # initial positioning move that put the pointer at the touch origin.
        after = mouse.events[before:]
        down = after.index(('button', BTN_LEFT, True))
        self.assertFalse([e for e in after[:down] if e[0] == 'move'])
        self.assertTrue([e for e in after[down + 1:] if e[0] == 'move'])

    def test_absolute_drag_does_not_click_on_release(self):
        core, mouse = self.make_absolute()
        core.frame(0.00, [(500, 500)])
        core.frame(0.10, [(540, 500)])
        core.frame(0.20, [])
        self.assertFalse(clicks(mouse))

    def test_absolute_large_excursion_going_back_still_drags(self):
        core, mouse = self.make_absolute()
        core.frame(0.00, [(500, 500)])
        core.frame(0.10, [(540, 500)])      # drag starts
        core.frame(0.15, [(500, 500)])      # back to origin
        core.frame(0.20, [])
        self.assertFalse(clicks(mouse))
        self.assertEqual(buttons(mouse), [('button', BTN_LEFT, True),
                                          ('button', BTN_LEFT, False)])


class HoverTests(unittest.TestCase):
    """Hover: pointer motion only; no synthesized buttons, clicks or wheel."""

    def make_absolute(self):
        core, mouse = make_core('absolute')
        core.pin()
        core.calibrated = True
        core.pos = [719.0, 539.0]
        mouse.events.clear()
        return core, mouse

    def test_absolute_hover_moves_without_pressing(self):
        core, mouse = self.make_absolute()
        core.set_hover(True)
        core.frame(0.00, [(500, 500)])
        core.frame(0.10, [(540, 500)])      # well over tap_move
        core.frame(0.20, [])
        self.assertTrue(moves(mouse))
        self.assertFalse(buttons(mouse))
        self.assertFalse(clicks(mouse))

    def test_absolute_hover_released_mid_contact_still_does_not_click(self):
        core, mouse = self.make_absolute()
        core.set_hover(True)
        core.frame(0.00, [(500, 500)])
        core.frame(0.10, [(540, 500)])
        core.set_hover(False)               # finger is still down
        core.frame(0.20, [(560, 500)])
        core.frame(0.30, [])
        self.assertTrue(moves(mouse))
        self.assertFalse(buttons(mouse))
        self.assertFalse(clicks(mouse))

    def test_hover_pressed_mid_drag_releases_and_does_not_repress(self):
        core, mouse = self.make_absolute()
        core.frame(0.00, [(500, 500)])
        core.frame(0.10, [(540, 500)])      # drag starts
        self.assertEqual(buttons(mouse), [('button', BTN_LEFT, True)])
        core.set_hover(True)
        core.frame(0.20, [(580, 500)])
        core.frame(0.30, [])
        self.assertEqual(buttons(mouse), [('button', BTN_LEFT, True),
                                          ('button', BTN_LEFT, False)])
        self.assertFalse(clicks(mouse))

    def test_hover_release_does_not_leak_into_next_contact(self):
        core, mouse = self.make_absolute()
        core.set_hover(True)
        core.frame(0.00, [(500, 500)])
        core.frame(0.10, [(540, 500)])
        core.set_hover(False)
        core.frame(0.20, [])
        self.assertFalse(clicks(mouse))
        core.frame(1.00, [(500, 500)])      # fresh contact, hover off
        core.frame(1.10, [])
        self.assertEqual(len(clicks(mouse)), 1)

    def test_relative_hover_suppresses_double_tap_drag(self):
        core, mouse = make_core()
        core.frame(0.00, [(500, 500)])
        core.frame(0.05, [])
        self.assertEqual(len(clicks(mouse)), 1)
        core.set_hover(True)
        core.frame(0.30, [(500, 500)])
        core.frame(0.40, [(540, 500)])      # would normally hold BTN_LEFT
        core.frame(0.50, [])
        self.assertEqual(len(clicks(mouse)), 1)
        self.assertFalse(buttons(mouse))
        self.assertTrue(moves(mouse))

    def test_hover_suppresses_two_finger_tap(self):
        core, mouse = make_core()
        core.set_hover(True)
        core.frame(0.00, [(500, 500), (600, 500)])
        core.frame(0.10, [])
        self.assertFalse(clicks(mouse, BTN_RIGHT))
        self.assertFalse(clicks(mouse, BTN_LEFT))
        self.assertFalse([e for e in mouse.events if e[0] == 'scroll'])

    def test_hover_released_before_two_finger_tap_does_not_suppress(self):
        core, mouse = make_core()
        core.set_hover(True)
        core.set_hover(False)               # no contact while hover was on
        core.frame(0.00, [(500, 500), (600, 500)])
        core.frame(0.10, [])
        self.assertEqual(len(clicks(mouse, BTN_RIGHT)), 1)

    def test_hover_suppresses_two_finger_scroll(self):
        core, mouse = make_core()
        core.set_hover(True)
        core.frame(0.00, [(500, 500), (600, 500)])
        core.frame(0.10, [(600, 500), (700, 500)])
        core.frame(0.20, [])
        self.assertFalse([e for e in mouse.events if e[0] == 'scroll'])
        self.assertFalse(clicks(mouse, BTN_RIGHT))


class HoverFileTests(unittest.TestCase):
    def test_fresh_latch_is_on_and_stale_or_zero_is_off(self):
        with tempfile.TemporaryDirectory() as d:
            old = tp.HOVER_FILE
            tp.HOVER_FILE = os.path.join(d, 'hover')  # type: ignore[attr-defined]
            try:
                with open(tp.HOVER_FILE, 'w') as f:
                    f.write(f'1 {time.monotonic():.3f}\n')
                self.assertTrue(tp.hover_active())
                with open(tp.HOVER_FILE, 'w') as f:
                    f.write(f'1 {time.monotonic() - 10:.3f}\n')
                self.assertFalse(tp.hover_active())
                with open(tp.HOVER_FILE, 'w') as f:
                    f.write('0 0\n')
                self.assertFalse(tp.hover_active())
                os.unlink(tp.HOVER_FILE)
                self.assertFalse(tp.hover_active())
            finally:
                tp.HOVER_FILE = old  # type: ignore[attr-defined]


class MultiFingerTests(unittest.TestCase):
    def test_two_finger_tap_sequential_lift_is_right_click(self):
        core, mouse = make_core()
        core.frame(0.00, [(500, 500), (600, 500)])
        core.frame(0.05, [(500, 500)])      # one finger lifted first
        core.frame(0.10, [])
        self.assertEqual(len(clicks(mouse, BTN_RIGHT)), 1)
        self.assertFalse(clicks(mouse, BTN_LEFT))

    def test_two_finger_tap_remaining_finger_movement_cancels_click(self):
        core, mouse = make_core()
        core.frame(0.00, [(500, 500), (600, 500)])
        core.frame(0.05, [(500, 500)])
        core.frame(0.10, [(560, 500)])      # remaining finger moves
        core.frame(0.15, [])
        self.assertFalse(clicks(mouse, BTN_RIGHT))
        self.assertFalse(clicks(mouse, BTN_LEFT))

    def test_two_finger_tap_simultaneous_lift_is_right_click(self):
        core, mouse = make_core()
        core.frame(0.00, [(500, 500), (600, 500)])
        core.frame(0.10, [])
        self.assertEqual(len(clicks(mouse, BTN_RIGHT)), 1)
        self.assertFalse(clicks(mouse, BTN_LEFT))

    def test_two_finger_scroll_does_not_right_click(self):
        core, mouse = make_core()
        core.frame(0.00, [(500, 500), (600, 500)])
        core.frame(0.10, [(600, 500), (700, 500)])   # centroid +100 -> wheel
        core.frame(0.20, [(600, 500)])
        core.frame(0.30, [])
        self.assertTrue([e for e in mouse.events if e[0] == 'scroll'])
        self.assertFalse(clicks(mouse, BTN_RIGHT))
        self.assertFalse(clicks(mouse, BTN_LEFT))

    def test_three_finger_tap_sequential_lift_is_middle_click(self):
        core, mouse = make_core()
        core.frame(0.00, [(500, 500), (600, 500), (700, 500)])
        core.frame(0.05, [(500, 500), (600, 500)])
        core.frame(0.10, [(500, 500)])
        core.frame(0.15, [])
        self.assertEqual(len(clicks(mouse, BTN_MIDDLE)), 1)
        self.assertFalse(clicks(mouse, BTN_LEFT))
        self.assertFalse(clicks(mouse, BTN_RIGHT))

    def test_single_then_two_fingers_does_not_left_click(self):
        core, mouse = make_core()
        core.frame(0.00, [(500, 500)])
        core.frame(0.05, [(500, 500), (600, 500)])
        core.frame(0.10, [(500, 500)])
        core.frame(0.15, [])
        self.assertFalse(clicks(mouse, BTN_LEFT))

    def test_drag_cancelled_by_second_finger_does_not_click(self):
        core, mouse = make_core('absolute')
        core.pin()
        core.calibrated = True
        core.pos = [719.0, 539.0]
        mouse.events.clear()
        core.frame(0.00, [(500, 500)])
        core.frame(0.10, [(540, 500)])      # drag starts
        core.frame(0.15, [(540, 500), (600, 500)])   # second finger cancels
        core.frame(0.20, [(540, 500)])
        core.frame(0.25, [])
        self.assertFalse(clicks(mouse, BTN_LEFT))
        self.assertEqual(buttons(mouse), [('button', BTN_LEFT, True),
                                          ('button', BTN_LEFT, False)])


class TransformTests(unittest.TestCase):
    def test_to_logical_normal(self):
        self.assertEqual(tp.to_logical(100, 200, 1350, 1800, 'Normal'), (100, 200))

    def test_to_logical_90(self):
        self.assertEqual(tp.to_logical(100, 200, 1350, 1800, '90'), (200, 1250))

    def test_to_logical_270(self):
        self.assertEqual(tp.to_logical(100, 200, 1350, 1800, '270'), (1600, 100))

    def test_rotate_delta(self):
        self.assertEqual(tp.rotate_delta(10, 0, '90'), (0, -10))
        self.assertEqual(tp.rotate_delta(10, 0, '270'), (0, 10))


class ThresholdTests(unittest.TestCase):
    def test_tap_move_is_configurable(self):
        core, mouse = make_core(tap_move=5)
        core.frame(0.00, [(500, 500)])
        core.frame(0.10, [(510, 500)])
        core.frame(0.15, [])
        self.assertFalse(clicks(mouse))

    def test_double_gap_is_configurable(self):
        core, mouse = make_core(double_gap=1.0)
        core.frame(0.00, [(500, 500)])
        core.frame(0.05, [])
        core.frame(0.70, [(500, 500)])      # 0.65 after the lift, within 1.0
        core.frame(0.80, [(540, 500)])
        core.frame(0.90, [])
        self.assertTrue(buttons(mouse))


if __name__ == '__main__':
    unittest.main(verbosity=2)
