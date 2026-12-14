"""The pattern generators (docs/render-layer.md 1.2, finding 3): tiled,
deterministic textures cached by construction.  glow noise is a module
singleton (fixed seed 0xC0FFEE); the key-cell dither is cached per scale
(fixed seed 0xB1A5) so a live noise change picks the right grain without
anyone touching the cache.  R4 owns the eviction ceiling."""
import random

import cairo

_GLOW_NOISE = None


def glow_noise_pattern():
    """A tiled white-noise mask; the radial glow is painted through it so the
    grain runs through the whole falloff, not only near the key edge."""
    global _GLOW_NOISE
    if _GLOW_NOISE is None:
        n = 128
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, n, n)
        buf = surf.get_data()
        rnd = random.Random(0xC0FFEE)
        stride = surf.get_stride()
        for y in range(n):
            base = y * stride
            for x in range(n):
                a = rnd.randrange(140, 256)          # 0.55..1.0 alpha
                i = base + x * 4
                buf[i] = buf[i + 1] = buf[i + 2] = buf[i + 3] = a
        surf.mark_dirty()
        pat = cairo.SurfacePattern(surf)
        pat.set_extend(cairo.EXTEND_REPEAT)
        pat.set_filter(cairo.FILTER_NEAREST)
        _GLOW_NOISE = (pat, surf)
    return _GLOW_NOISE[0]


KEY_NOISE_DENSITY = 0.32
_KEY_NOISE = {}                 # scale -> (pattern, surface): a live change never reuses a stale grain
_KEY_NOISE_MAX = 8              # R4: the charter's ceiling - 8 x 64 KB = 512 KB; LRU eviction,
                                # regeneration is deterministic (seed 0xB1A5), so an evicted entry
                                # rebuilds byte-identically on demand


def key_noise_pattern(scale):
    """A tiled black-cell dither painted over the whole overlay after the items.
    The colored marks get black holes; the black background is unchanged.
    Cached per scale so a live noise change (settings pane, probe) picks the
    right grain without anyone touching the cache.  LRU-bounded: a burst of
    stepper taps (or arbitrary env/file scales) can no longer accumulate."""
    if scale in _KEY_NOISE:
        pair = _KEY_NOISE.pop(scale)          # plain-dict LRU: reinsertion is move-to-end
        _KEY_NOISE[scale] = pair
        return pair[0]
    cells = 128
    size = cells
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    buf = surf.get_data()
    stride = surf.get_stride()
    rnd = random.Random(0xB1A5)
    for cy in range(cells):
        for cx in range(cells):
            if rnd.random() >= KEY_NOISE_DENSITY:
                continue
            base = cy * stride
            i = base + cx * 4
            buf[i] = buf[i + 1] = buf[i + 2] = 0
            buf[i + 3] = 255
    surf.mark_dirty()
    pat = cairo.SurfacePattern(surf)
    pat.set_extend(cairo.EXTEND_REPEAT)
    pat.set_filter(cairo.FILTER_NEAREST)
    mat = cairo.Matrix()
    mat.scale(1.0 / scale, 1.0 / scale)
    pat.set_matrix(mat)
    _KEY_NOISE[scale] = (pat, surf)
    while len(_KEY_NOISE) > _KEY_NOISE_MAX:
        _KEY_NOISE.pop(next(iter(_KEY_NOISE)))
    return _KEY_NOISE[scale][0]
