"""The gradient engine (docs/render-layer.md 1.2): the Type IV ramp tables,
the linear/ring/contour painters, and the blend compositing - a pure function
of (cr, geometry, base, phase/origin, the live Style).  Code motion from the
App methods at 185ffee; the statements are the original's."""
import math

import cairo

from .support import hsv_shift, rrect

# The gradient layer's blend with the base fill beneath it (the effect
# blending phase, 3.7 - the gradient is the engine's first citizen; the
# dither layers are black-cell stencils where blend modes have no meaning
# until they become colour overlays).  'normal' replaces the flat fill, the
# logged theme exactly; the others composite over it: multiply deepens the
# base's own hues, screen lifts the darks, overlay does both (cairo's
# OVERLAY is destination-driven, so a dark base takes its multiply side),
# hue/hsl are the HSL transfers ('hsl' maps to cairo's HSL_LUMINOSITY - the
# gradient's luminance in the theme's hue, the illusion-relevant one of the
# four HSL modes; a one-word swap if the operator meant HSL_COLOR instead),
# and hardmix/pinlight have no cairo operator - paint_flow_manual applies
# their channel formulas per pixel.
BLEND_WORDS = ("normal", "multiply", "overlay", "screen", "hue", "hsl", "hardmix", "pinlight")
_BLEND_OPS = {"multiply": cairo.OPERATOR_MULTIPLY,
              "overlay": cairo.OPERATOR_OVERLAY,
              "screen": cairo.OPERATOR_SCREEN,
              "hue": cairo.OPERATOR_HSL_HUE,
              "hsl": cairo.OPERATOR_HSL_LUMINOSITY}
_BLEND_MANUAL = ("hardmix", "pinlight")


def wave_band_colors(base):
    """Kitaoka's optimized Fraser-Wilcox Type IV (the rotating-snakes
    mechanism, referenced from his waving-illusion page 2026-12-10): four
    asymmetric luminance steps - black, dark, base, light.  Repeating the
    cycle per key face puts a light-to-black junction at every key's left
    edge, and the repeated asymmetric steps read as peripheral drift: the
    keys appear to wave when not fixated."""
    return ((0.0, 0.0, 0.0),
            (base[0] * 0.35, base[1] * 0.35, base[2] * 0.35),
            base,
            (base[0] + (1.0 - base[0]) * 0.55,
             base[1] + (1.0 - base[1]) * 0.55,
             base[2] + (1.0 - base[2]) * 0.55))


def _mixc(a, b, t):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))


def wave_flow_stops(base):
    """Type IV as actually measured on Kitaoka's classification chart
    (2026-12-10, two vision models agreeing): a flat LIGHT plateau, a smooth
    accelerating dip to a trough BELOW the dark plateau at the midline
    cusp, then a smooth decelerating rise onto the flat DARK plateau - the
    Craik-O'Brien-Cornsweet-like biphasic edge, smooth continuous curves
    (Type IIa is the staircase).  The light step maps the chart's L=176
    (lerp toward white 0.62 on the face's base colour lands at ~L172);
    the dark plateau is the base itself; the trough dips 45% below it."""
    light = _mixc(base, (1.0, 1.0, 1.0), 0.62)
    dark = base
    trough = tuple(base[i] * 0.55 for i in range(3))
    return ((0.00, light), (0.37, light),
            (0.42, _mixc(light, trough, 0.25)),
            (0.47, _mixc(light, trough, 0.75)),
            (0.50, trough),
            (0.53, _mixc(trough, dark, 0.75)),
            (0.58, _mixc(trough, dark, 0.93)),
            (0.63, dark), (1.00, dark))


def paint_wave(cr, x, y, w, h, base):
    """One Type IV cycle as four vertical bands across a face: black,
    dark, base, light, left to right.  The caller clips to the face."""
    bw = w / 4.0
    for i, col in enumerate(wave_band_colors(base)):
        cr.rectangle(x + i * bw, y, bw + 0.5, h)
        cr.set_source_rgb(*col); cr.fill()


def paint_flow(cr, x, y, w, h, base, phase_deg, ox, oy, inv, st):
    """One Type IV biphasic-gradient unit across a face (the gradient
    effect, measured off Kitaoka's chart 2026-12-10): flat light
    plateau, smooth dip to a below-dark trough at the midline cusp,
    smooth rise onto the dark plateau.  phase_deg rotates the axis per
    key - the Rice wave's phase step - so the ensemble of local drift
    vectors travels as a wave instead of sliding one way.  (ox, oy) is
    the origin joystick's offset of the gradient's centre in
    face-relative fractions (the trough rides with it).  inv inverts
    the gradient's own colours - every stop its per-channel complement,
    the base fill untouched (request 2026-12-10: color inversion
    outside of blend mode).  The caller clips to the face."""
    cx, cy = x + w / 2 + ox * w, y + h / 2 + oy * h
    rings = st.grad_orient in ("concentric", "contour")
    if rings:
        # 103/104/107: the rings FOLLOW THE FACE - inset rounded-rect
        # fills, never a clipped circle.  r1 = the face's SHORT
        # half-axis so the full ramp completes inside every key.
        # CONCENTRIC is 104/106c verbatim - the banded rings, their
        # start stepped by the angle's phase and pushed by the origin
        # at the doubled weight.  CONTOUR (107) is the companion the
        # operator requested: the Cornsweet ramp's CENTER - the
        # trough - lands directly on the fill's boundary edge (the
        # anchor, moved inward by the angle's phase and the origin at
        # single weight), the interior rising smoothly onto the
        # plateau on ~26 interpolated fills; flip mirrors the polarity
        # exactly as the other gradients' toggle, and invert/Sheen/
        # Trough/Spread/Alpha compose on the shared stop table.  BOTH
        # modes reach the boundary: the rings' rim is the base, the
        # contour's rim is the trough.
        r1 = max(2.0, min(w, h) / 2.0)
        if st.grad_orient == "concentric":
            r0 = ((phase_deg % 360.0) / 360.0) * r1 + 2.0 * (ox + oy) * r1
            r0 = max(0.0, min(0.95 * r1, r0))
        else:
            phase0 = (phase_deg - (180.0 if st.grad_flip else 0.0)) % 360.0
            r0 = (phase0 / 360.0) * r1 + (ox + oy) * r1
            r0 = max(0.0, min(0.95 * r1, r0))
    else:
        rad = math.radians(phase_deg % 360.0)
        r = (abs(w * math.cos(rad)) + abs(h * math.sin(rad))) / 2
        g = cairo.LinearGradient(cx - math.cos(rad) * r, cy - math.sin(rad) * r,
                                 cx + math.cos(rad) * r, cy + math.sin(rad) * r)
    stops = wave_flow_stops(base)
    kt = st.grad_trough / 100.0      # 99: the dip's depth, 100 = canonical
    kl = st.grad_light / 100.0       # 100: the light plateau's wash toward white
    gsv = (st.grad_hue_off, st.grad_sat_off, st.grad_val_off)
    sheen_tuned = any(gsv)                # 102: the sheen's own HSV
    if inv or kt < 1.0 or kl < 1.0 or sheen_tuned:
        # 100: the lerp factor scales with the Sheen knob - 0 lands the
        # plateau AT the base (no hue shift); 100 is the canonical 0.62
        light = _mixc(base, (1.0, 1.0, 1.0), 0.62 * kl)
        if sheen_tuned:
            # 102: the Advanced block's Hue/Sat/Val tune ONLY the sheen
            # - the fill, the trough and the rest stay verbatim
            light = hsv_shift(light, *gsv)
        trough = tuple(base[i] * (0.55 + 0.45 * (1.0 - kt)) for i in range(3))
    if inv:
        # 98/101: invert mirrors the gradient's OWN FEATURES within the
        # BASE'S OWN HUE - the sheen becomes a SHADE (base scaled down,
        # hue verbatim), the dip's floor a HIGHLIGHT toward white - and
        # the rise blends back onto the untouched base, so the ramp
        # stays continuous.  No per-channel complement anywhere: the 76
        # amber flip (and 98's complemented sheen, which the Sheen knob
        # could only SHARPEN - stepping it down drove 1-light toward the
        # pure base complement, the most saturated yellow) read as 'the
        # color shift from the base color of the fill'.  With the mirror,
        # the hue cannot leave the fill's colour at any setting, and
        # stepping Sheen or Trough toward 0 flattens the feature toward
        # the base under invert exactly as it does without.
        ilight = tuple(base[i] * (1.0 - 0.62 * kl) for i in range(3))
        if sheen_tuned:
            ilight = hsv_shift(ilight, *gsv)   # 102: the sheen's HSV under invert too
        itrough = _mixc(base, (1.0, 1.0, 1.0), 0.45 * kt)
        stops = ((0.00, ilight), (0.37, ilight),
                 (0.42, _mixc(ilight, itrough, 0.25)),
                 (0.47, _mixc(ilight, itrough, 0.75)),
                 (0.50, itrough),
                 (0.53, _mixc(itrough, base, 0.75)),
                 (0.58, _mixc(itrough, base, 0.93)),
                 (0.63, base), (1.00, base))
    elif kt < 1.0 or kl < 1.0 or sheen_tuned:
        # 99/100/102: the Advanced block's part knobs - the dip scaled
        # toward the base (0 = no dip), the light plateau's wash scaled
        # with Sheen (0 = the plateau AT the base), and the sheen's own
        # HSV; all at their defaults rebuild wave_flow_stops' own table
        # verbatim
        stops = ((0.00, light), (0.37, light),
                 (0.42, _mixc(light, trough, 0.25)),
                 (0.47, _mixc(light, trough, 0.75)),
                 (0.50, trough),
                 (0.53, _mixc(trough, base, 0.75)),
                 (0.58, _mixc(trough, base, 0.93)),
                 (0.63, base), (1.00, base))
    ks = st.grad_spread / 100.0
    if ks != 1.0:
        # 105: the Advanced Spread - every stop position scales around
        # the midline (100 = the Cornsweet tightness verbatim; the
        # guard keeps the canonical float-exact)
        stops = tuple((min(1.0, max(0.0, 0.5 + (p - 0.5) * ks)), col)
                      for p, col in stops)
    if rings:
        # 104/107: the rings painted as inset fills - outermost first,
        # each smaller shape on top, the corner radius shrinking with
        # the inset so the rings follow the face's own rounded shape.
        alpha = st.grad_alpha
        frad = max(2.0, min(8.0, w / 4, h / 4) - 2.5)
        if st.grad_orient == "concentric":
            cr.set_source_rgba(*base, alpha)
            rrect(cr, x, y, w, h, frad)
            cr.fill()                   # the rim: the base (the last stop)
            for pos, col in reversed(stops):
                if pos >= 1.0:
                    continue            # the rim fill already carries it
                i = r0 + (1.0 - pos) * (r1 - r0)
                fw, fh = w - 2 * i, h - 2 * i
                if fw < 2.0 or fh < 2.0:
                    continue
                rrect(cr, x + i, y + i, fw, fh, max(0.0, frad - i))
                cr.set_source_rgba(*col, alpha)
                cr.fill()
            return
        # 107: CONTOUR - the trough ON the boundary edge (the anchor),
        # the interior rising smoothly onto the plateau; flip mirrors
        # which half shows, exactly the other gradients' polarity toggle
        anchor = r0
        pts = [p for p, _ in stops]

        def ramp_at(p):
            # the stop table's colour at an arbitrary position
            if p <= pts[0]:
                return stops[0][1]
            for k in range(len(pts) - 1):
                if pts[k] <= p <= pts[k + 1]:
                    a0, c0 = stops[k]
                    a1, c1 = stops[k + 1]
                    t = (p - a0) / (a1 - a0) if a1 > a0 else 0.0
                    return tuple(c0[j] + (c1[j] - c0[j]) * t for j in range(3))
            return stops[-1][1]
        half = 0.5
        lo = half                        # the trough end of the visible half
        cr.set_source_rgba(*ramp_at(lo), alpha)
        rrect(cr, x, y, w, h, frad)
        cr.fill()                       # the rim band: the trough, at the anchor
        N = 26
        for k in range(1, N + 1):
            t = k / float(N)                 # the inward progression (the inset)
            p = half + (1.0 - half) * t       # the ramp position
            if st.grad_flip:
                p = 1.0 - p                  # the polarity mirror - COLOUR only;
                                                # the trough stays on the boundary
            col = ramp_at(p)
            i = anchor + t * (r1 - anchor)
            fw, fh = w - 2 * i, h - 2 * i
            if fw < 2.0 or fh < 2.0:
                continue
            rrect(cr, x + i, y + i, fw, fh, max(0.0, frad - i))
            cr.set_source_rgba(*col, alpha)
            cr.fill()
        # the innermost core: the plateau the rise lands on
        core = ramp_at(1.0 if not st.grad_flip else 0.0)
        ic = anchor + (1.0 - half) / (1.0 - half) * (r1 - anchor)
        fw, fh = w - 2 * r1, h - 2 * r1
        if fw >= 2.0 and fh >= 2.0:
            rrect(cr, x + r1, y + r1, fw, fh, max(0.0, frad - r1))
            cr.set_source_rgba(*core, alpha)
            cr.fill()
        return
    for pos, col in stops:
        g.add_color_stop_rgb(pos, *col)
    cr.set_source(g)
    if st.grad_alpha < 1.0:
        # 99: the Advanced block's Alpha - the whole gradient layer's
        # transparency; 100 paints exactly as before
        cr.paint_with_alpha(st.grad_alpha)
    else:
        cr.paint()


def paint_grad(cr, x, y, w, h, base, phase, ox, oy, st):
    """The gradient layer composited per st.grad_blend.  'normal' runs
    plain; the cairo-native modes (multiply/overlay/screen/hue/hsl) set
    their operator around paint_flow in the caller's clip; hardmix and
    pinlight have no cairo operator, so paint_flow_manual renders
    base+flow to a scratch pair, applies the channel formula per pixel,
    and blits the result - which includes the base, so those modes must
    not have it pre-painted."""
    mode = st.grad_blend
    if mode in _BLEND_MANUAL:
        paint_flow_manual(cr, x, y, w, h, base, phase, ox, oy, mode, st)
        return
    if mode != "normal":
        cr.set_operator(_BLEND_OPS[mode])
    paint_flow(cr, x, y, w, h, base, phase, ox, oy, st.grad_invert, st)
    if mode != "normal":
        cr.set_operator(cairo.OPERATOR_OVER)


_MANUAL_SCRATCH = {}          # R4: (ws, hs) -> (dsts, srcs).  Both members are FULLY
_MANUAL_SCRATCH_MAX = 4       # overwritten every call (the base fill covers dsts; the
                              # flow's own rim/paint covers srcs), so reuse is byte-safe;
                              # a board carries 2-4 distinct face sizes, so a frame's
                              # manual-mode allocations go from 2/face to 0 steady-state


def _manual_scratch(ws, hs):
    key = (ws, hs)
    pair = _MANUAL_SCRATCH.get(key)
    if pair is None:
        pair = (cairo.ImageSurface(cairo.FORMAT_ARGB32, ws, hs),
                cairo.ImageSurface(cairo.FORMAT_ARGB32, ws, hs))
        _MANUAL_SCRATCH[key] = pair
        while len(_MANUAL_SCRATCH) > _MANUAL_SCRATCH_MAX:
            _MANUAL_SCRATCH.pop(next(iter(_MANUAL_SCRATCH)))
    return pair


def paint_flow_manual(cr, x, y, w, h, base, phase, ox, oy, mode, st):
    """hardmix/pinlight - the blend modes cairo ships no operator for
    (request 2026-12-10).  The base (dst) and the flow (src) render to
    a scratch pair, the channel formula runs per pixel over the BGRA
    bytes, and the result blits into the caller's clip.  hardmix
    posterizes the sum (255 iff src+dst >= 255, per channel - over the
    dark chromo base this collapses to pure blue, the honest behaviour
    of the mode); pinlight clamps per channel on the destination's
    side: dst < 0.5 multiplies (min(src, 2*dst)), else screens
    (max(src, 2*dst - 1))."""
    ws, hs = max(2, int(w)), max(2, int(h))
    dsts, srcs = _manual_scratch(ws, hs)
    dc = cairo.Context(dsts)
    dc.set_source_rgb(*base)
    dc.paint()
    paint_flow(cairo.Context(srcs), 0, 0, ws, hs, base, phase, ox, oy, st.grad_invert, st)
    dsts.flush()
    srcs.flush()
    d, s = dsts.get_data(), srcs.get_data()
    for i in range(0, ws * hs * 4, 4):
        if mode == "hardmix":
            d[i] = 255 if d[i] + s[i] >= 255 else 0
            d[i + 1] = 255 if d[i + 1] + s[i + 1] >= 255 else 0
            d[i + 2] = 255 if d[i + 2] + s[i + 2] >= 255 else 0
        else:                                   # pinlight, per channel
            dv, sv = d[i], s[i]
            d[i] = min(sv, dv * 2) if dv < 128 else max(sv, dv * 2 - 255)
            dv, sv = d[i + 1], s[i + 1]
            d[i + 1] = min(sv, dv * 2) if dv < 128 else max(sv, dv * 2 - 255)
            dv, sv = d[i + 2], s[i + 2]
            d[i + 2] = min(sv, dv * 2) if dv < 128 else max(sv, dv * 2 - 255)
    dsts.mark_dirty()
    cr.save()
    cr.set_source_surface(dsts, x, y)
    cr.paint()
    cr.restore()
