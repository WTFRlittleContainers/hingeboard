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


_BAND_CACHE = {}               # R4: (x, y, iw, ih, kind, rgb, c_base, chromo, power, size) ->
_BAND_CACHE_MAX = 6           # the 18-band stack surface.  Keyed on the ABSOLUTE position:
                               # the cached raster must carry the live phase exactly (a
                               # fractional translate would shift the AA - the R3 parity
                               # pins police this).  One entry per pressed position: a
                               # drag keeps 1-2 hot; the ceiling bounds a multi-press
                               # session at <= ~1 MB.


def _bands_surface(x, y, iw, ih, kind, st):
    dmax = (min(iw, ih) / 2) * 1.05 * st.glow_size
    key = (x, y, iw, ih, kind, st.rgb, st.c_base, st.chromo, st.glow_power, st.glow_size)
    surf = _BAND_CACHE.get(key)
    if surf is not None:
        return surf, dmax
    half = min(iw, ih) / 2
    w = int(math.ceil(iw + 2 * dmax + 4))
    h = int(math.ceil(ih + 2 * dmax + 4))
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, max(1, w), max(1, h))
    bc = cairo.Context(surf)
    bc.translate(dmax + 2 - x, dmax + 2 - y)   # the key's own phase: byte-exact AA
    bc.rectangle(x - dmax - 2, y - dmax - 2, iw + 2 * dmax + 4, ih + 2 * dmax + 4)
    bc.clip()
    n = 18
    cx, cy = x + iw / 2, y + ih / 2
    for i in range(n, 0, -1):
        d = dmax * i / n
        col = (st.rgb if d < min(1.8, dmax * 0.3) else st.c_base) if st.chromo else st.rgb
        # i == n can round d/dmax a hair above 1; a negative base ** 1.5 is complex
        fade = max(0.0, 1.0 - d / dmax)
        bc.set_source_rgba(*col, min(1.0, 0.11 * st.glow_power) * fade ** 1.5)
        if kind in ("pad", "dir", "pbtn"):
            bc.arc(cx, cy, half - 1 + d, 0, 2 * math.pi)
        else:
            r = min(8, iw / 4, ih / 4) + d
            rrect(bc, x + 0.75 - d, y + 0.75 - d, iw - 1.5 + 2 * d, ih - 1.5 + 2 * d, r)
        bc.fill()
    _BAND_CACHE[key] = surf
    while len(_BAND_CACHE) > _BAND_CACHE_MAX:
        _BAND_CACHE.pop(next(iter(_BAND_CACHE)))
    return surf, dmax


def draw_glow_bands(cr, x, y, iw, ih, kind, st):
    """Shape-following halo: 18 expanded copies of the key with a tapered
    alpha, masked once by the tiled noise. Even on a spacebar, no stretch.
    dmax and the alpha coefficient carry the two glow knobs.  R4: the band
    stack renders once per pressed position into a phase-exact cached
    surface; a press now blits one surface through the mask instead of
    pushing a group and filling 18 shapes every frame."""
    half = min(iw, ih) / 2
    if half <= 2:
        return
    surf, dmax = _bands_surface(x, y, iw, ih, kind, st)
    cr.save()
    cr.rectangle(x - dmax - 2, y - dmax - 2, iw + 2 * dmax + 4, ih + 2 * dmax + 4)
    cr.clip()
    cr.set_source_surface(surf, x - dmax - 2, y - dmax - 2)
    pat = glow_noise_pattern()
    pat.set_matrix(cairo.Matrix())
    cr.mask(pat)
    cr.restore()
