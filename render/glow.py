"""The pressed-key backlight (docs/render-layer.md 1.2, pass P1): the smooth
radial and the shape-following grain preset - pure functions of (cr, the
key's rect/kind, the live Style).  Code motion from the App methods at
185ffee."""
import math

import cairo

from .patterns import glow_noise_pattern
from .support import rrect


def draw_glow(cr, x, y, iw, ih, kind, st):
    """A soft cool-white backlight bleed behind a pressed key/button. The
    smooth preset is a scaled radial; the grain preset is concentric copies
    of the key's own shape, so a wide key gets an even halo, not an ellipse.
    glow_power scales the alphas (0 kills the bleed), glow_size scales the
    geometry - both multipliers, so 1.0/1.0 is the landed look."""
    if st.glow_power <= 0:
        return
    if st.glow_noise:
        draw_glow_bands(cr, x, y, iw, ih, kind, st)
        return
    half = min(iw, ih) / 2
    if half <= 2:
        return
    cr.save()
    cr.translate(x + iw / 2, y + ih / 2)
    sx = max(1.0, iw / ih)
    if sx > 1.0:
        cr.scale(sx, 1.0)
    g = cairo.RadialGradient(0, 0, half * 0.75 * st.glow_size, 0, 0, half * 2.1 * st.glow_size)
    g.add_color_stop_rgba(0.0, *st.rgb, min(1.0, 0.62 * st.glow_power))
    g.add_color_stop_rgba(0.45, *st.rgb, min(1.0, 0.38 * st.glow_power))
    g.add_color_stop_rgba(1.0, *st.rgb, 0.0)
    cr.set_source(g)
    cr.paint()
    cr.restore()


def draw_glow_bands(cr, x, y, iw, ih, kind, st):
    """Shape-following halo: 18 expanded copies of the key with a tapered
    alpha, masked once by the tiled noise. Even on a spacebar, no stretch.
    dmax and the alpha coefficient carry the two glow knobs."""
    half = min(iw, ih) / 2
    if half <= 2:
        return
    dmax = half * 1.05 * st.glow_size
    n = 18
    cx, cy = x + iw / 2, y + ih / 2
    cr.save()
    cr.rectangle(x - dmax - 2, y - dmax - 2, iw + 2 * dmax + 4, ih + 2 * dmax + 4)
    cr.clip()
    cr.push_group()
    for i in range(n, 0, -1):
        d = dmax * i / n
        col = (st.rgb if d < min(1.8, dmax * 0.3) else st.c_base) if st.chromo else st.rgb
        # i == n can round d/dmax a hair above 1; a negative base ** 1.5 is complex
        fade = max(0.0, 1.0 - d / dmax)
        cr.set_source_rgba(*col, min(1.0, 0.11 * st.glow_power) * fade ** 1.5)
        if kind in ("pad", "dir", "pbtn"):
            cr.arc(cx, cy, half - 1 + d, 0, 2 * math.pi)
        else:
            r = min(8, iw / 4, ih / 4) + d
            rrect(cr, x + 0.75 - d, y + 0.75 - d, iw - 1.5 + 2 * d, ih - 1.5 + 2 * d, r)
        cr.fill()
    src = cr.pop_group()
    cr.set_source(src)
    pat = glow_noise_pattern()
    pat.set_matrix(cairo.Matrix())
    cr.mask(pat)
    cr.restore()
