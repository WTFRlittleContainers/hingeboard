"""The chrome painters (docs/render-layer.md 1.2): thumbstick, D-pad, the
line-art icon set, and the bar's icon colour - pure functions of (cr, the
rect, the live Style).  Code motion from the App methods at 185ffee."""
import math

from .support import CHROMO_ICE


def bar_icon_color(active, st):
    """The top bar's icon colour: theme foreground when it follows the theme,
    neutral when it does not. Active state fills keep a light icon for contrast."""
    if not st.bar_theme:
        return (0.92, 0.93, 0.95)
    if active:
        return CHROMO_ICE if st.chromo else (0.92, 0.93, 0.95)
    if st.chromo:
        return st.c_accent if st.red_labels else CHROMO_ICE
    return st.rgb


def draw_stick(cr, x, y, d, active, defl, stick, st):
    """thumbstick: a recessed base ring + a knob that follows the deflection"""
    R = d / 2; cx, cy = x + R, y + R      # outlines on black (AMOLED); the knob fills only while held
    cr.set_line_width(1.5)
    ring = st.c_base if st.chromo else (0.38, 0.40, 0.46)
    inner = st.c_base_dim if st.chromo else (0.22, 0.23, 0.28)
    cr.new_path(); cr.set_source_rgb(*ring); cr.arc(cx, cy, R - 1, 0, 2 * math.pi); cr.stroke()
    cr.new_path(); cr.set_source_rgb(*inner); cr.arc(cx, cy, R * 0.55, 0, 2 * math.pi); cr.stroke()
    sx, sy = defl if defl is not None else stick
    kx, ky = cx + sx * R * 0.55, cy + sy * R * 0.55
    cr.new_path(); cr.arc(kx, ky, R * 0.42, 0, 2 * math.pi)
    if active:
        cr.set_source_rgb(*(st.c_accent if st.chromo else (0.25, 0.55, 0.95))); cr.fill()
    else:
        cr.set_source_rgb(*(st.c_accent_dim if st.chromo else (0.55, 0.57, 0.65))); cr.stroke()


def draw_dpad(cr, x, y, d, dpad, st):
    """D-pad: a cross; the pressed arms light up; a small arrow in each arm"""
    a = d / 3                              # the cross as an outline on black; pressed arms fill
    hx, hy = dpad
    arm = st.c_accent if st.chromo else (0.25, 0.55, 0.95)
    outline = st.c_base if st.chromo else (0.38, 0.40, 0.46)
    arrow = st.c_accent if st.chromo else (0.92, 0.93, 0.95)
    cr.set_source_rgb(*arm)
    if hx < 0: cr.rectangle(x, y + a, a, a)
    if hx > 0: cr.rectangle(x + 2 * a, y + a, a, a)
    if hy < 0: cr.rectangle(x + a, y, a, a)
    if hy > 0: cr.rectangle(x + a, y + 2 * a, a, a)
    cr.fill()
    cr.new_path()                          # cross outline: 12 corners
    for px, py in ((a, 0), (2 * a, 0), (2 * a, a), (d, a), (d, 2 * a), (2 * a, 2 * a), (2 * a, d), (a, d),
                   (a, 2 * a), (0, 2 * a), (0, a), (a, a)):
        cr.line_to(x + px, y + py)
    cr.close_path(); cr.set_source_rgb(*outline); cr.set_line_width(1.5); cr.stroke()
    cr.set_source_rgb(*arrow); t = a * 0.28; c = x + d / 2
    for (ax, ay, ux, uy) in ((c, y + a / 2, 0, -1), (c, y + d - a / 2, 0, 1), (x + a / 2, c - x + y, -1, 0), (x + d - a / 2, c - x + y, 1, 0)):
        cr.move_to(ax + ux * t, ay + uy * t)
        cr.line_to(ax - ux * t * 0.6 + uy * t, ay - uy * t * 0.6 + ux * t)
        cr.line_to(ax - ux * t * 0.6 - uy * t, ay - uy * t * 0.6 - ux * t)
        cr.close_path()
    cr.fill()


def draw_icon(cr, x, y, w, h, what, lc, st):
    """a small line-art symbol centred in the box: 'pad' = a gamepad, 'keys' = a keyboard"""
    s = min(w, h) * 0.62; cx, cy = x + w / 2, y + h / 2
    cr.save(); cr.set_source_rgb(*(lc if lc is not None else (CHROMO_ICE if st.chromo else (0.92, 0.93, 0.95)))); cr.set_line_width(max(1.5, s * 0.06))
    def rrect(x0, y0, ww, hh, r):
        cr.new_sub_path()
        cr.arc(x0 + ww - r, y0 + r, r, -math.pi / 2, 0); cr.arc(x0 + ww - r, y0 + hh - r, r, 0, math.pi / 2)
        cr.arc(x0 + r, y0 + hh - r, r, math.pi / 2, math.pi); cr.arc(x0 + r, y0 + r, r, math.pi, 1.5 * math.pi)
        cr.close_path()
    if what == "enter":            # Enter: the return arrow (down, then left, with an arrowhead)
        r = s * 0.5
        cr.move_to(cx + r, cy - r * 0.7); cr.line_to(cx + r, cy + r * 0.2); cr.line_to(cx - r * 0.75, cy + r * 0.2)
        cr.stroke()
        cr.move_to(cx - r, cy + r * 0.2); cr.line_to(cx - r * 0.55, cy - r * 0.15); cr.line_to(cx - r * 0.55, cy + r * 0.55)
        cr.close_path(); cr.fill()
    elif what == "phone":          # back to the phone GUI: a smartphone (body, screen, home bar)
        pw, ph = s * 0.62, s * 1.15
        x0, y0 = cx - pw / 2, cy - ph / 2
        rrect(x0, y0, pw, ph, pw * 0.18); cr.stroke()
        cr.rectangle(x0 + pw * 0.14, y0 + ph * 0.12, pw * 0.72, ph * 0.66); cr.stroke()
        cr.move_to(cx - pw * 0.15, y0 + ph * 0.89); cr.line_to(cx + pw * 0.15, y0 + ph * 0.89); cr.stroke()
    elif what == "touchpad":       # the touchpad: a rounded pad with a finger dot on it (orange while active)
        pw, ph = s * 0.98, s * 0.74
        x0, y0 = cx - pw / 2, cy - ph / 2
        rrect(x0, y0, pw, ph, pw * 0.12); cr.stroke()
        cr.arc(cx, y0 + ph * 0.72, pw * 0.085, 0, 2 * math.pi); cr.fill()
    elif what in ("left", "up", "down", "right"):   # arrow keys: drawn so no font can tofu them
        r = s * 0.34
        lw = max(2.0, s * 0.09)
        if what == "left":
            cr.move_to(cx + r * 0.7, cy - r); cr.line_to(cx - r * 0.7, cy); cr.line_to(cx + r * 0.7, cy + r)
        elif what == "up":
            cr.move_to(cx - r, cy + r * 0.7); cr.line_to(cx, cy - r * 0.7); cr.line_to(cx + r, cy + r * 0.7)
        elif what == "down":
            cr.move_to(cx - r, cy - r * 0.7); cr.line_to(cx, cy + r * 0.7); cr.line_to(cx + r, cy - r * 0.7)
        else:
            cr.move_to(cx - r * 0.7, cy - r); cr.line_to(cx + r * 0.7, cy); cr.line_to(cx - r * 0.7, cy + r)
        if st.filled:                 # same black halo the filled labels get
            cr.set_source_rgb(0, 0, 0); cr.set_line_width(lw + 3.5); cr.stroke_preserve()
        cr.set_source_rgb(*(lc if lc is not None else (CHROMO_ICE if st.chromo else (0.92, 0.93, 0.95))))
        cr.set_line_width(lw); cr.stroke()
    elif what in ("lock", "unlock"):       # the touchpad lock: a padlock, closed = touchpad off (orange)
        bw, bh = s * 0.72, s * 0.52; x0, y0 = cx - bw / 2, cy - bh * 0.15
        if what == "lock": cr.save(); cr.set_source_rgb(1.0, 0.55, 0.1)
        rrect(x0, y0, bw, bh, bw * 0.12); cr.fill()
        sx = cx if what == "lock" else cx + bw * 0.28          # the shackle: on the body, or swung open
        cr.new_path(); cr.arc(sx, y0, bw * 0.3, math.pi, 2 * math.pi)
        if what == "lock": cr.line_to(sx + bw * 0.3, y0)
        cr.stroke()
        if what == "lock": cr.restore()
    elif what == "select":         # Select / View: two overlapping windows
        q = s * 0.42
        rrect(cx - q * 0.9, cy - q * 0.75, q * 1.2, q * 0.95, q * 0.15); cr.stroke()
        rrect(cx - q * 0.3, cy - q * 0.2, q * 1.2, q * 0.95, q * 0.15); cr.stroke()
    elif what == "start":          # Start / Menu: three lines
        q = s * 0.42
        for dy in (-0.45, 0, 0.45):
            cr.move_to(cx - q, cy + dy * q); cr.line_to(cx + q, cy + dy * q)
        cr.stroke()
    elif what == "grid":           # a layout pack: four pads in a square
        q, gp = s * 0.36, s * 0.12
        for ox in (-1, 1):
            for oy in (-1, 1):
                rrect(cx + ox * (q + gp) / 2 - q / 2, cy + oy * (q + gp) / 2 - q / 2,
                      q, q, q * 0.2)
                cr.stroke()
    elif what in ("touch", "touch-off"):   # the touchpad screen: a screen with a fingertip; off = struck through
        sw, sh = s * 0.75, s * 1.1; x0, y0 = cx - sw / 2, cy - sh / 2
        rrect(x0, y0, sw, sh, sw * 0.15); cr.stroke()
        cr.new_path(); cr.arc(cx, cy + sh * 0.08, s * 0.14, 0, 2 * math.pi); cr.fill()
        if what == "touch-off":
            cr.save(); cr.set_source_rgb(1.0, 0.55, 0.1)
            cr.move_to(x0 - s * 0.12, y0 + sh + s * 0.08); cr.line_to(x0 + sw + s * 0.12, y0 - s * 0.08); cr.stroke()
            cr.restore()
    elif what == "swap":           # keyboard <-> desktop screen (above / below in laptop posture): up + down arrows
        r = s * 0.5
        for xx, d in ((cx - r * 0.35, -1), (cx + r * 0.35, 1)):
            cr.move_to(xx, cy - r * d); cr.line_to(xx, cy + r * d); cr.stroke()
            cr.move_to(xx, cy + r * d); cr.line_to(xx - r * 0.3, cy + r * d * 0.55); cr.line_to(xx + r * 0.3, cy + r * d * 0.55)
            cr.close_path(); cr.fill()
    elif what == "flip":           # both screens upside down: a half-turn arrow
        r = s * 0.42
        oy = cy - r * 0.27                 # the half circle runs through the bottom: lift it so it sits centred
        cr.arc(cx, oy, r, 0.15 * math.pi, 1.15 * math.pi); cr.stroke()
        ax, ay = cx + r * math.cos(0.15 * math.pi), oy + r * math.sin(0.15 * math.pi)
        cr.move_to(ax + r * 0.38, ay - r * 0.05); cr.line_to(ax - r * 0.12, ay - r * 0.35); cr.line_to(ax - r * 0.05, ay + r * 0.3)
        cr.close_path(); cr.fill()
    elif what in ("screens", "screens-tv"):   # a monitor + the phone: mirror = both, TV only = the phone crossed out
        mw, mh = s * 1.1, s * 0.72; x0, y0 = cx - mw * 0.62, cy - mh * 0.62
        rrect(x0, y0, mw, mh, s * 0.06); cr.stroke()
        cr.move_to(x0 + mw * 0.32, y0 + mh + s * 0.14); cr.line_to(x0 + mw * 0.68, y0 + mh + s * 0.14); cr.stroke()
        pw, ph = s * 0.34, s * 0.58; px, py = cx + s * 0.22, cy - s * 0.02
        cr.save(); cr.set_source_rgb(0, 0, 0); cr.rectangle(px - s * 0.05, py - s * 0.05, pw + s * 0.1, ph + s * 0.1)
        cr.fill(); cr.restore()
        rrect(px, py, pw, ph, pw * 0.2); cr.stroke()
        if what == "screens-tv":
            cr.save(); cr.set_source_rgb(1.0, 0.55, 0.1)
            cr.move_to(px - s * 0.08, py + ph + s * 0.08); cr.line_to(px + pw + s * 0.08, py - s * 0.08); cr.stroke()
            cr.restore()
    elif what == "mic":            # voice to text: a microphone (capsule, cradle, stem)
        mw, mh = s * 0.42, s * 0.75
        rrect(cx - mw / 2, cy - s * 0.62, mw, mh, mw / 2); cr.fill()
        cr.arc(cx, cy - s * 0.12, s * 0.38, 0.1 * math.pi, 0.9 * math.pi); cr.stroke()
        cr.move_to(cx, cy + s * 0.26); cr.line_to(cx, cy + s * 0.45)
        cr.move_to(cx - s * 0.2, cy + s * 0.45); cr.line_to(cx + s * 0.2, cy + s * 0.45); cr.stroke()
    elif what in ("mouse", "mouse-l"):   # a mouse with the right (or left) button orange
        mw, mh = s * 0.75, s * 1.15
        x0, y0 = cx - mw / 2, cy - mh / 2
        rrect(x0, y0, mw, mh, mw * 0.45); cr.stroke()
        # the button (upper quarter) filled orange, inside the outline
        cr.save(); rrect(x0, y0, mw, mh, mw * 0.45); cr.clip()
        cr.set_source_rgb(1.0, 0.55, 0.1)
        cr.rectangle(cx if what == "mouse" else x0, y0, mw / 2, mh * 0.42); cr.fill(); cr.restore()
        cr.move_to(cx, y0); cr.line_to(cx, y0 + mh * 0.42)                      # split between the buttons
        cr.move_to(x0, y0 + mh * 0.42); cr.line_to(x0 + mw, y0 + mh * 0.42); cr.stroke()
    elif what == "hover":          # a mouse hovering: the body plus two motion arcs above it
        mw, mh = s * 0.62, s * 0.92
        x0, y0 = cx - mw / 2, cy - mh / 2 + s * 0.10
        rrect(x0, y0, mw, mh, mw * 0.45); cr.stroke()
        cr.move_to(cx, y0); cr.line_to(cx, y0 + mh * 0.38); cr.stroke()
        for rr in (s * 0.22, s * 0.34):
            cr.arc(cx, y0 - s * 0.04, rr, 1.18 * math.pi, 1.82 * math.pi); cr.stroke()
    elif what == "pad":
        bw, bh = s * 1.7, s * 0.95
        rrect(cx - bw / 2, cy - bh / 2, bw, bh, bh * 0.45); cr.stroke()
        # D-pad (left) and four buttons (right)
        dx, d = cx - bw * 0.25, s * 0.13
        cr.rectangle(dx - d * 1.5, cy - d / 2, d * 3, d); cr.rectangle(dx - d / 2, cy - d * 1.5, d, d * 3); cr.fill()
        bx, r = cx + bw * 0.25, s * 0.07
        for ox, oy in ((0, -2.2), (2.2, 0), (0, 2.2), (-2.2, 0)):
            cr.arc(bx + ox * r, cy + oy * r, r, 0, 2 * math.pi); cr.fill()
    else:
        bw, bh = s * 1.8, s * 0.9
        rrect(cx - bw / 2, cy - bh / 2, bw, bh, s * 0.1); cr.stroke()
        kw, kh = bw / 10.5, bh / 5.5
        for row in range(3):
            for col in range(8):
                cr.rectangle(cx - bw / 2 + kw * (0.9 + col * 1.15), cy - bh / 2 + kh * (0.8 + row * 1.2), kw * 0.8, kh * 0.75)
        cr.rectangle(cx - bw * 0.25, cy - bh / 2 + kh * 4.4, bw * 0.5, kh * 0.6)   # space bar
        cr.fill()
    cr.restore()
