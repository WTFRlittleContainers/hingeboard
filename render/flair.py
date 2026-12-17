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
DEPTH_OVERLAY = 1.0      # the dither overlays - the noise and erosion ride
                         # WITH the fills (the operator's spec, 2026-12-14
                         # night: "noise and erosion should follow flair
                         # effect") - the grain is the picture's texture,
                         # not the board's furniture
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
WAKE = 40                # samples of startup sleep (~1.6 s at 25 Hz), the
                         # operator's request: "maybe a sleep for the
                         # effect when the keyboard starts. the keys arent
                         # settled at the center to start" - the FIRST
                         # sample pre-seeds the filter AND the posture
                         # reference together, so the keys begin settled
                         # at center, and the grace holds the shift at
                         # zero while the stream warms
QUANTUM = 1.0 / 16.0     # shift resolution: a repaint only on a step
Y_GAIN = 1.35            # the glancing-angle equalizer, on the VERTICAL
                         # flows (the operator's swap, 2026-12-14 night:
                         # "swap the gain for the axes" - the boost moves
                         # from the horizontal flows to the vertical).
                         # Applied after the axis snap - it scales the
                         # flow, never the dominance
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
    """chip frame -> board frame, CALIBRATED by the operator's explicit
    expectation (2026-12-14 night: 'tilt right downwards shifts keys down.
    the keys should move right'): the response is TRANSPOSED against the
    chip - chip +x = board +y (down the window), chip +y = board +x
    (right) - so the board vector is the chip SWAP.  Verified against his
    thrice-consistent observations on the identity mapping (tilt right
    down -> keys down = chip +y; tilt top down -> keys left = chip +x)
    and his desired downhill rule: the keys settle toward the dipped
    board: chip +z points into the back.  His follow-up (2026-12-14
    night: 'now the top tilt and bottom tilt are flipped') fixed the
    vertical sign: the calibrated map is the swap with the y NEGATED -
    board = (chip y, MINUS chip x)."""
    x, y = ny, -nx                      # the calibrated base: board = (chip y, -chip x)
    if rot == 90:
        return (y, -x)                   # the laptop posture (unadjudicated live)
    if rot == 180:
        return (-x, -y)
    if rot == 270:
        return (-y, x)
    # rot 0, the live posture: ONE law, rotated per state (the operator's
    # A+B+C round, 2026-12-16).  The natural base is PORTRAIT - the panels
    # are portrait-native (1350x1800), the identity transform reads as
    # portrait, every landscape is a transform AWAY from it.  The base law
    # L is his portrait FOUR-WAY (a left-dip reads LEFT, a top-dip reads
    # UP); each system state applies R(T), the content rotation the
    # compositor reports, and the screen-frame gains and flips apply
    # AFTER, so the knob semantics own the screen's own axes at every
    # state.  The rows are geometric structure; the capture round (C)
    # re-anchors L itself on measured data.
    return (-x, y)


class Flair:
    """The low-passed, quantized parallax state.  Deterministic and
    injectable: no sensor leaves it at zero; tests feed synthetic
    accelerations directly.

    The tunables are instance fields defaulting to the module constants -
    the Rotorelief settings pane (the operator's UI round, 2026-12-15)
    configures them from the Style knobs; a fresh Flair renders exactly
    the constants' behavior, so absent words are byte-neutral."""

    __slots__ = ("tx", "ty", "qx", "qy", "rx", "ry", "wake",
                 "alpha", "ref_alpha", "wake_len", "reach",
                 "depth_caps", "depth_labels", "depth_overlay", "depth_glow",
                 "sign_x", "sign_y", "gain_x", "gain_y", "sys_transform")

    def __init__(self):
        self.tx = self.ty = 0.0
        self.qx = self.qy = 0.0
        self.rx = self.ry = 0.0              # the posture reference
        self.wake = 0                        # the startup sleep's counter
        self.alpha = ALPHA                   # the response (the low-pass)
        self.ref_alpha = ALPHA_REF           # the settle (the reference's chase)
        self.wake_len = WAKE                 # the startup sleep, in samples
        self.reach = MAX_SHIFT               # the amplitude ceiling, px
        self.depth_caps = DEPTH_CAPS         # the fills' ride
        self.depth_labels = DEPTH_LABELS     # the glyphs' ride
        self.depth_overlay = DEPTH_OVERLAY   # the grain's ride
        self.depth_glow = 0.0                # the halo's layering: 0 anchored
                                             # with the ground (the operator's
                                             # 'stationry on ground inside the
                                             # key stroke'), 1.0 rides the
                                             # picture
        self.sign_x = 1.0                    # the per-axis movement inversions
        self.sign_y = 1.0                    # (the operator's round, 2026-12-15:
                                             # 'lets add a way to invert
                                             # movement per axis') - applied to
                                             # the BOARD frame's axes, the axes
                                             # the eye sees move
        self.gain_x = 1.0                    # the per-axis amplitude gains (the
        self.gain_y = Y_GAIN                 # operator's steppers round,
                                             # 2026-12-15) - the same screen
                                             # law: gain_x on the horizontal,
                                             # gain_y the vertical; absent
                                             # words carry the canonical
                                             # defaults
        self.sys_transform = 0               # the SYSTEM display transform (the A+B+C
                                             # round, 2026-12-16): the panels are
                                             # portrait-native, 0 IS portrait (the
                                             # natural base - the operator: 'ill
                                             # follow what reads as 0 degrees'),
                                             # 90/180/270 are the content rotations
                                             # the compositor applies away from it.
                                             # The SUPERVISOR writes it to a runtime
                                             # word (compositor IPC stays out of the
                                             # app); the app stats it per sensor
                                             # feed and reads only on change.  The
                                             # map's state rows key off it.

    def reset(self):
        """Back to the canonical zero state (knob off): the next frame
        renders the exact pre-flair bytes."""
        self.tx = self.ty = 0.0
        self.qx = self.qy = 0.0
        self.rx = self.ry = 0.0
        self.wake = 0                        # a re-enable gets a fresh sleep

    def feed(self, ax, ay, az, amount):
        """One accelerometer sample (m/s^2, device frame) -> the low-passed
        tilt, measured against the slow posture reference, quantized at the
        knob's amount (0-100).  Returns True when the quantized shift
        changed - a repaint is due.  The FIRST sample pre-seeds the filter
        and the reference together (the keys start settled at center, the
        operator's request), and the WAKE grace holds the shift at zero
        while the stream warms; at a held posture the reference catches
        the tilt and the shift settles at the origin."""
        gx = max(-1.0, min(1.0, ay / GRAVITY))   # the IN-PLANE gravity pair: chip +Y
        gy = max(-1.0, min(1.0, az / GRAVITY))   # and chip +Z (the 2026-12-16 law
                                                # capture: the flat rest reads
                                                # (10, 0, 1) - chip +X is the
                                                # panel NORMAL, so the in-plane
                                                # downhill - the 2D direction the
                                                # parallax must follow - lives on
                                                # the sensor's Y and Z.  The feed
                                                # had read (X, Y): the normal
                                                # component as one input and ONE
                                                # in-plane axis, missing the third
                                                # axis entirely - the root defect
                                                # under every cross-coupled
                                                # direction report)
        if self.wake == 0:
            self.tx, self.ty = gx, gy       # the first sample IS the origin
            self.rx, self.ry = gx, gy
        self.wake += 1
        self.tx += self.alpha * (gx - self.tx)
        self.ty += self.alpha * (gy - self.ty)
        self.rx += self.ref_alpha * (self.tx - self.rx)   # the posture reference
        self.ry += self.ref_alpha * (self.ty - self.ry)
        if self.wake <= self.wake_len:
            if self.qx == 0.0 and self.qy == 0.0:
                return False                # the startup sleep: zero shift
            self.qx = self.qy = 0.0
            return True
        k = SIGN * self.reach * (amount / 100.0)
        nq = (round(max(-1.0, min(1.0, self.tx - self.rx)) * k / QUANTUM) * QUANTUM,
              round(max(-1.0, min(1.0, self.ty - self.ry)) * k / QUANTUM) * QUANTUM)
        if nq == (self.qx, self.qy):
            return False
        self.qx, self.qy = nq
        return True

    def shifts(self, rot=0):
        """Per-pass (dx, dy) in the board frame: (fills, labels, overlay).
        The zero state returns exact zero tuples, so render_board applies
        no translate at all - the byte path.  The flow follows the tilt's
        FULL 2D direction - smooth, interpolated, downhill in the actual
        tilt direction (the operator's verdict 2026-12-14 night: 'its
        jagged almost 8 defined directions. can we interpolate the
        movement to be smoother?' - the axis snap that quantized flows to
        single axes is retired; it was a remedy for the mapping-confusion
        era, and with the mapping calibrated the continuous flow reads
        naturally).  The low-pass, the posture reference, and the 1/16 px
        quantum remain the smoothness machinery.

        The inversions are named in SCREEN terms (2026-12-15: the
        operator - 'why is it so hard to achieve the exact same effect
        the x-axis has?!' - his x/y are the WIDGET's axes; at the rotated
        postures the render canvas is rotated UNDER them, so the user
        frame's x lands on the screen's vertical.  The signs apply in
        the widget frame: at 90/270 they SWAP onto the user terms, so
        Flip X is always the screen's horizontal and Flip Y its
        vertical - the same axis the live demo mirrors, which is why
        the demo and the device disagreed before this).

        The glancing-angle equalizer owns the SAME screen axis
        (2026-12-15: 'y-axis tilt appears less pronounced. it almost
        takes a swinging motion to have it parallax as much a the
        x-axis does' - the gain had been applied in the renderer's
        frame, boosting the horizontal at landscape): at 90/270 it
        rides the term that lands on the screen's vertical.

        The per-axis GAIN steppers (the operator's root-menu round,
        2026-12-15: 'lets add gain steppers for each axis in the root
        rotorelief settings') follow the same screen law: gain_x owns
        the screen horizontal, gain_y its vertical, at every
        orientation; the absent words carry the canonical defaults
        (1.0 / the equalizer's Y_GAIN)."""
        if self.qx == 0.0 and self.qy == 0.0:
            return ((0.0, 0.0), (0.0, 0.0), (0.0, 0.0))
        bx, by = _board_vec(self.qx, self.qy, rot)
        if rot == 0 and self.sys_transform:
            # B: one law, rotated per state (the operator's 2026-12-16
            # A+B+C round: 'the turning of the device from portrait to
            # landscape is only 90 degrees').  The base law L - his
            # portrait FOUR-WAY (a left-dip reads LEFT, a top-dip reads
            # UP) - rides the identity state; every other state applies
            # the content rotation R(T) the compositor reports (the
            # supervisor's transform word): 180 negates both terms, 270
            # and 90 rotate the pair.  The screen-frame gains and flips
            # apply AFTER, so the knob semantics own the screen's own
            # axes at every state.  The rows are geometric structure;
            # the capture round (C) re-anchors L on measured data.
            T = self.sys_transform
            if T == 180:
                bx, by = -bx, -by            # R(180)
            elif T == 270:
                bx, by = by, -bx             # R(270): (l2, -l1)
            elif T == 90:
                bx, by = -by, -bx            # his 16-way: the CW row is the
                                             # MIRROR (-l2, -l1), not the
                                             # rotation - the vertical read
                                             # inverted under the rotation
                                             # form at every test
        if rot in (90, 270):
            bx *= self.gain_y * self.sign_y         # the screen vertical
            by *= self.gain_x * self.sign_x         # the screen horizontal
        else:
            bx *= self.gain_x * self.sign_x         # the frames align at 0/180
            by *= self.gain_y * self.sign_y
        return ((bx * self.depth_caps, by * self.depth_caps),
                (bx * self.depth_labels, by * self.depth_labels),
                (bx * self.depth_overlay, by * self.depth_overlay))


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
