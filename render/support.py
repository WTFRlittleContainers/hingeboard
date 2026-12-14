"""Shared render helpers (docs/render-layer.md 1.2): path geometry, mask
word parsing, the HSV palette transform, and the constants every pass reads.
No app imports here - the package is imported BY the app, never the other
way around."""
import colorsys
import math

CHROMO_ICE = (0.82, 0.93, 1.0)            # legible labels for the chromo-ice variant
CHROMO_ICE_DIM = (0.55, 0.66, 0.80)
# The kinds a pressed-cell glow may attach to (the pre-scan's membership test)
GLOW_KINDS = ("key", "pkey", "pbtn", "pad", "dir", "bar", "rect", "win")

# Every paintable effect is a named LAYER; an element mask (font ink, fill
# cells) is the SET of layers clipped from that element's region, stored as
# a comma list ("noise,gradient").  The old 4-state words are legacy aliases
# that map onto sets exactly; a 4th layer joins by adding a chip, not cycle
# stops.  Not layers: the pressed glow (interaction feedback) and the
# gradient's parameters (angle/origin - knobs, not paint).
MASK_LAYERS = ("noise", "erosion", "gradient")


def mask_layers(word):
    """A mask word/file value -> the set of layer names it masks.  Legacy:
    'both'/'1'/'on' reads as noise+erosion (the two-layer era's full set);
    'off'/empty/unknown reads as nothing; anything else is a comma list."""
    w = (word or "").strip().lower()
    if w in ("both", "1", "on", "yes", "true"):
        return {"noise", "erosion"}
    if w in ("off", "", "none", "all-off"):
        return set()
    return {p.strip() for p in w.split(",") if p.strip() in MASK_LAYERS}


def mask_has(word, layer):
    return layer in mask_layers(word)


def hsv_shift(rgb, h_deg, s_off, v_off):
    """92: a palette colour as HSV offsets.  All-zero offsets return the
    colour VERBATIM - the theme's canonical bytes, no float drift ever
    touching an untouched theme.  Hue wraps the wheel; saturation clamps
    to 0..1; value scales multiplicatively (a brightening, not an
    additive lift, so a dark base stays controllable)."""
    if not (h_deg or s_off or v_off):
        return rgb
    h, s, v = colorsys.rgb_to_hsv(rgb[0], rgb[1], rgb[2])
    h = (h + h_deg / 360.0) % 1.0
    s = min(1.0, max(0.0, s + s_off / 100.0))
    v = min(1.0, max(0.0, v * (1.0 + v_off / 100.0)))
    return colorsys.hsv_to_rgb(h, s, v)


def merge_rects(rects):
    """Pairwise-disjoint union of rects (n is the pressed set, 1-4): the
    coarse-erosion carve composes through even-odd parity, and two
    overlapping rects toggle their intersection back on - two held keys'
    bleeds must merge first so nothing cancels."""
    while True:
        out, merged = [], False
        for r in rects:
            for i, o in enumerate(out):
                if r[0] < o[0] + o[2] and o[0] < r[0] + r[2] and r[1] < o[1] + o[3] and o[1] < r[1] + r[3]:
                    nx, ny = min(r[0], o[0]), min(r[1], o[1])
                    out[i] = (nx, ny, max(r[0] + r[2], o[0] + o[2]) - nx,
                              max(r[1] + r[3], o[1] + r[3]) - ny)
                    merged = True
                    break
            else:
                out.append(r)
        if not merged:
            return out
        rects = out


def rrect(cr, x0, y0, w, h, r):
    """a rounded-rectangle path"""
    cr.new_sub_path()
    cr.arc(x0 + w - r, y0 + r, r, -math.pi / 2, 0); cr.arc(x0 + w - r, y0 + h - r, r, 0, math.pi / 2)
    cr.arc(x0 + r, y0 + h - r, r, math.pi / 2, math.pi); cr.arc(x0 + r, y0 + r, r, math.pi, 1.5 * math.pi)
    cr.close_path()


def glow_reach(iw, ih, st):
    """A pressed glow item's paint inflation (dx, dy) beyond its cell
    (R3): the smooth preset is a radial STRETCHED by max(1, iw/ih) along X
    (draw_glow's cr.scale), the grain preset is shape-following bands -
    and an item that the glow spills onto must itself repaint, because
    its opaque face covers the spill exactly as a full render would.  The
    coarse-erosion carve's 10px ring plus a margin is the floor."""
    half = min(iw, ih) / 2
    if st.glow_power <= 0:
        return 3.0, 3.0                       # no glow: the carve hugs the cell
    if st.glow_noise:
        d = 2.0 + half * 1.05 * st.glow_size
        return d + 11.0, d + 11.0
    sx = max(1.0, iw / ih)
    dy = 2.0 + half * 2.1 * st.glow_size
    return dy * sx + 11.0, dy + 11.0
