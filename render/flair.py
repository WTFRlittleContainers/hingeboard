"""The opt-in gyroscope rotorelief flair (docs/render-layer.md; the
operator's demo-scene authorization, 2026-12-14 evening).

Concept (Kitaoka's rotoreliefs, the stereokinetic principle):
https://www.psy.ritsumei.ac.jp/akitaoka/rotorelief21.html - layered
elements shifting a fraction of a pixel at different rates read as
physical depth.  The device's in-plane gravity vector (iio-sensor-proxy's
accelerometer, net.hadess.SensorProxy on the system bus - the Duo's
sensor rides the Hexagon SSC chain) drives a low-passed, quantized
shift, measured against a slow posture reference so a held posture always
settles at the origin.

The operator's depth model (his verdict, 2026-12-14 night): "i was
expecting only the FILL of the keys to parallax against the stroke
outlining them, the stroke being completely stationary as a ground."
The stroke rims, the bar, the zones - the board's furniture - are the
GROUND, anchored; each key is a picture frame: the fill (with its
gradient, its glow, and its printed text) slides beneath the fixed rim;
the dither grain drifts slightly; the backdrop never moves.

Contract: zero-cost and BYTE-IDENTICAL when off.  The knob absent, 0, or
no sensor data leaves the quantized shift at (0, 0) and render_board
applies no translate anywhere - the exact pre-flair op sequence.  The
D-Bus claim is made only while the knob is on and released when it
returns to 0 (the sensor client lives in the app; this module is pure
state the render side reads).

The perceptual tuning the operator owns: MAX_SHIFT (subtle at max tilt),
ALPHA (heavy object settling - no tremor), the depth weights, and SIGN
(whether the raised layers settle downhill or lag the tilt).  All are
single constants; the live feel decides them.
"""

MAX_SHIFT = 12.0         # px at amount=100 and full tilt, the keys' depth.
                         # The operator's live ladder: 2.2 a whisper, 4.0
                         # "still not perceptible enough" (2026-12-14 night)
                         # - 12.0 is demo-visible at hard tilt and clearly
                         # readable at the typing posture (~0.5g -> ~6 px),
                         # his explicit priority over the perf cost, which
                         # is real, diagnosed, and next round's to fix
DEPTH_CAPS = 1.0        # the keys' FILLS ride: the face interiors, glows,
                         # flows - the picture inside each frame
DEPTH_LABELS = 1.0       # the text is PRINTED ON the fill: it rides with it
                         # (never off-center on its key); the STROKE rims,
                         # the bar, the zones are the ground at zero - the
                         # operator's model: "the stroke being completely
                         # stationary as a ground"
DEPTH_OVERLAY = 0.30     # the dither overlays - the board's own grain, slight
ALPHA = 0.25             # the low-pass: snappier follow than 0.14 - a slow
                         # trail reads as stillness; at 25 Hz with the
                         # quantizer this still kills all tremor
ALPHA_REF = 0.013        # the posture reference's own low-pass (~3 s to
                         # re-center): the shift is measured AGAINST the
                         # held posture, not absolute gravity - a tilt
                         # change swings the keys, then they SETTLE BACK
                         # AT THEIR ORIGIN (the operator's verdict: "not
                         # settling at their origin" - absolute coupling
                         # parked them off-center at rest; the reference
                         # makes the origin the equilibrium at any posture)
QUANTUM = 1.0 / 16.0     # shift resolution: a repaint only on a step
X_GAIN = 1.35            # the operator's viewing angle (2026-12-14 night:
                         # "bump the x-axis slightly - the glancing angle
                         # of the display makes it harder to see"): a
                         # gentle horizontal boost so both axes read equal
                         # at his glancing angle.  Applied after the axis
                         # snap - it scales the flow, never the dominance
GRAVITY = 9.80665        # the accelerometer's m/s^2 reference
SIGN = 1.0               # +1: the raised layers settle downhill with the
                         # tilt; flip if the live parallax reads inverted

import re

_ACCEL_RE = re.compile(r"X=(-?[0-9.]+(?:[eE][-+]?[0-9]+)?)\s+Y=(-?[0-9.]+(?:[eE][-+]?[0-9]+)?)\s+Z=(-?[0-9.]+(?:[eE][-+]?[0-9]+)?)")


def parse_accel_line(text):
    """One ssccli accelerometer line -> (ax, ay, az) in m/s^2, or None.
    The Duo's sensor stack (Matrix: hexagonrpcd on the vendor fastrpc node
    + libssc over QRTR) serves the accelerometer through an ssccli child -
    the duo-haltung pattern, unprivileged.  Lines that carry no X/Y/Z
    measurement (the boot warning, the usage message) parse to None and are
    skipped by the feeder."""
    m = _ACCEL_RE.search(text)
    if m is None:
        return None
    try:
        return (float(m.group(1)), float(m.group(2)), float(m.group(3)))
    except ValueError:
        return None


def _board_vec(nx, ny, rot):
    """chip frame -> board frame, CALIBRATED (2026-12-14 night): the chip
    axes are TRANSPOSED relative to the board - chip +x = board +y (down
    the window), chip +y = board +x (right).  The operator's four-tilt
    report in the landscape posture, all four consistent: 'tilting screen
    downward left -> keys up toward the BAR; down right -> keys down;
    top down -> keys left; bottom down -> keys right' - the observed
    response was the transpose of every tilt, which both fixed the
    direction AND reconciled the portrait capture (chip +x = portrait
    down-screen, the same law in the portrait frame).  His fifth note -
    left/right tilts shift ~2x the top/bottom tilts - is the posture's
    yaw-vs-pitch sensitivity at the steep screen angle, physics not a
    bug.  chip +z points into the back of the display.  His follow-up
    (2026-12-14 night: 'x-axis is inverted') fixed the last sign: his
    tilt wording is the FACE leaning (the glass normal direction), so
    the true map is the 90-degree ROTATION of the chip vector, not the
    plain swap - board x = MINUS chip y."""
    x, y = -ny, nx                      # the 90-degree rotation: board x = -chip y
    if rot == 90:
        return (y, -x)
    if rot == 180:
        return (-x, -y)
    if rot == 270:
        return (-y, x)
    return (x, y)


class Flair:
    """The low-passed, quantized parallax state.  Deterministic and
    injectable: no sensor leaves it at zero; tests feed synthetic
    accelerations directly."""

    __slots__ = ("tx", "ty", "qx", "qy", "rx", "ry")

    def __init__(self):
        self.tx = self.ty = 0.0
        self.qx = self.qy = 0.0
        self.rx = self.ry = 0.0              # the posture reference

    def reset(self):
        """Back to the canonical zero state (knob off): the next frame
        renders the exact pre-flair bytes."""
        self.tx = self.ty = 0.0
        self.qx = self.qy = 0.0
        self.rx = self.ry = 0.0

    def feed(self, ax, ay, az, amount):
        """One accelerometer sample (m/s^2, device frame) -> the low-passed
        tilt, measured against the slow posture reference, quantized at the
        knob's amount (0-100).  Returns True when the quantized shift
        changed - a repaint is due.  At a held posture the reference catches
        the tilt and the shift SETTLES AT THE ORIGIN; a tilt change swings
        the keys, then they settle back.  az is accepted and ignored: only
        the in-plane component drives the illusion."""
        gx = max(-1.0, min(1.0, ax / GRAVITY))
        gy = max(-1.0, min(1.0, ay / GRAVITY))
        self.tx += ALPHA * (gx - self.tx)
        self.ty += ALPHA * (gy - self.ty)
        self.rx += ALPHA_REF * (self.tx - self.rx)   # the posture reference
        self.ry += ALPHA_REF * (self.ty - self.ry)
        k = SIGN * MAX_SHIFT * (amount / 100.0)
        nq = (round(max(-1.0, min(1.0, self.tx - self.rx)) * k / QUANTUM) * QUANTUM,
              round(max(-1.0, min(1.0, self.ty - self.ry)) * k / QUANTUM) * QUANTUM)
        if nq == (self.qx, self.qy):
            return False
        self.qx, self.qy = nq
        return True

    def shifts(self, rot=0):
        """Per-pass (dx, dy) in the board frame: (fills, labels, overlay).
        The zero state returns exact zero tuples, so render_board applies
        no translate at all - the byte path.  The flow is AXIS-ALIGNED
        (the operator's verdict 2026-12-14 night: 'i was expecting an
        axis aligned parallax'): a diagonal tilt moves the fills purely
        along its dominant axis - one axis at a time reads as clean
        depth; diagonals read as sway."""
        if self.qx == 0.0 and self.qy == 0.0:
            return ((0.0, 0.0), (0.0, 0.0), (0.0, 0.0))
        bx, by = _board_vec(self.qx, self.qy, rot)
        if abs(bx) > abs(by):            # the axis snap: one axis at a time
            by = 0.0
        else:
            bx = 0.0
        bx *= X_GAIN                      # the glancing-angle equalizer
        return ((bx * DEPTH_CAPS, by * DEPTH_CAPS),
                (bx * DEPTH_LABELS, by * DEPTH_LABELS),
                (bx * DEPTH_OVERLAY, by * DEPTH_OVERLAY))


def pass_shifts(fl, rot=0):
    """The per-pass shifts for a frame: zero triples when the flair is
    absent or resting - the no-op the render path checks first."""
    if fl is None:
        return ((0.0, 0.0), (0.0, 0.0), (0.0, 0.0))
    return fl.shifts(rot)


def margin(fl, rot=0):
    """The conservative per-axis inflation a damage region needs while the
    flair is on: the labels' reach beyond the caps' paint, plus the
    overlays' drift.  Zero when off - the R3 damage math is untouched."""
    caps_s, label_s, over_s = pass_shifts(fl, rot)
    return (abs(label_s[0]) + abs(over_s[0]) + abs(label_s[0] - caps_s[0]),
            abs(label_s[1]) + abs(over_s[1]) + abs(label_s[1] - caps_s[1]))


def inflate(exts, fl, rot=0):
    """Item paint extents grown to cover every shifted reach of a cell -
    the closure and the paint gates then stay conservative while the
    flair is on.  The list is returned verbatim when off."""
    mx, my = margin(fl, rot)
    if mx == 0.0 and my == 0.0:
        return exts
    return [(x - mx, y - my, w + 2 * mx, h + 2 * my) for (x, y, w, h) in exts]
