#!/usr/bin/python3
"""Headless style probe for the live Style state (docs/settings.md).

Renders the real app source with fake gi/evdev (via hb_app_smoke, which runs
first) and drives app.st directly -- the supported preview/probe seam since
the style moved off module globals.  Asserts the pixel facts the session
probes established: a press lights the gutter, the neighbouring outline key
stays black inside, the filled neighbour reads blue, and the dither roughness
ratios hold.  Then proves the point of the Phase 0 refactor: flipping style
fields re-renders differently in the same process, and flipping back
reproduces the exact counts; the dither cache is keyed per scale.

Optional: STYLE_PROBE_OUT=<dir> writes the comparison sheet there.
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
# Hermetic since §93: the probe owns every field it reads, so it must not
# see the operator's live words -- the real glow=chromo-raised +
# face-fill=on (set on the board while testing §90/§92) paints the raised
# neighbour's face accent-red and broke the "outline interior stays
# black" pin.  The battery pins the CANONICAL defaults; the real-config
# carry-through is the evidence scripts' job, not the probe's.
_HOME = tempfile.mkdtemp(prefix="hb-probe-")
os.environ["HOME"] = _HOME
import hb_app_smoke as s          # runs the wiring smoke, leaves app/ns in globals
import cairo

app, ns = s.app, s.ns
K = ns["K"]
ns["ROT"] = 0                      # draw() rotates the canvas; items() does not
app.area.w, app.area.h = 720, 474
app.mode, app.pack_id, app.lrt = "keys", None, None
app.latched, app.caps, app.touch = set(), False, set()

items = app.items()
key = next(it for it in items if it[0] == "key" and it[1] == K.KEY_SPACE)
row = [it for it in items if it[0] == "key" and abs(it[4] - key[4]) < 2 and it[3] > key[3] + key[5]]
nbr = min(row, key=lambda it: it[3])
tkey = min((it for it in items if it[0] == "key"), key=lambda it: it[4])   # the top row: dead gap above

# (label, chromo, red_labels, filled, glow_noise, rgb, noise) -- the same variants
# the glow/erosion probes rendered, now assigned through the Style object.
VARIANTS = [
    ("plain",      False, False, False, False, (0.80, 0.90, 1.0), 0),
    ("chromo",     True,  True,  False, True,  (1.0, 0.02, 0.0), 2),
    ("ice",        True,  False, False, True,  (1.0, 0.02, 0.0), 2),
    ("filled",     True,  True,  True,  True,  (1.0, 0.02, 0.0), 1),
    ("filled-ice", True,  False, True,  True,  (1.0, 0.02, 0.0), 1),
    ("flip-a",     True,  True,  False, True,  (1.0, 0.02, 0.0), 0),
    ("flip-b",     True,  True,  True,  True,  (1.0, 0.02, 0.0), 0),
]


def render(label, chromo, red_labels, filled, glow_noise, rgb, noise):
    """Assign the style fields directly (the preview seam), then draw."""
    st = app.st
    st.style = label
    st.chromo, st.red_labels, st.filled = chromo, red_labels, filled
    st.glow_noise, st.rgb, st.noise = glow_noise, rgb, noise
    st.erosion = 0                     # the probe owns both dither fields
    st.fill_mask = "off"               # ...and the fill mask
    st.font_mask = "off"               # ...and the font mask
    st.wave = 0                        # ...and the wave flag
    st.flow_on = False                 # ...and the gradient switch (a new Style field: owned here too)
    st.grad_blend = "normal"           # ...and the blend/flip/invert (new Style fields must be owned here)
    st.grad_flip = False
    st.grad_invert = False
    st.glow_power, st.glow_size = 1.0, 1.0   # ...and the pressed-glow knobs (same reason)
    st.c_base, st.c_base_dim = ns["CHROMO_BLUE"], ns["CHROMO_BLUE_DIM"]   # ...and the chromo palette fields
    st.c_accent, st.c_accent_dim = ns["CHROMO_RED"], ns["CHROMO_RED_DIM"]
    app.latched = {K.KEY_LEFTSHIFT, K.KEY_LEFTCTRL, K.KEY_LEFTALT} if filled else set()
    app.caps = filled
    app.touch = {"glow": key}
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 720, 474)
    app.draw(app.area, cairo.Context(surf), 720, 474)
    surf.flush()
    return surf


def px(surf, x, y):
    stride = surf.get_stride()
    data = bytes(surf.get_data())
    i = int(y) * stride + int(x) * 4
    b, gr, r, a = data[i:i + 4]
    return r, gr, b


def roughness(surf):
    # the 3.5 px gap above the wide key, sampled pixel by pixel across its width
    y = key[4] - 1.75
    vals = [sum(px(surf, x, y)) for x in range(int(key[3] + 6), int(key[3] + key[5] - 6))]
    return sum(abs(vals[i + 1] - vals[i]) for i in range(len(vals) - 1)) / max(1, len(vals) - 1)


def count(surf, x, y, w, h, match):
    """pixels in the rect whose colour satisfies match(r, g, b)"""
    stride = surf.get_stride()
    data = bytes(surf.get_data())
    n = 0
    for yy in range(int(y), int(y + h)):
        base = yy * stride
        for xx in range(int(x), int(x + w)):
            b, gr, r, a = data[base + xx * 4: base + xx * 4 + 4]
            if match(r, gr, b):
                n += 1
    return n


def is_blue(r, g, b):    # CHROMO_BLUE (0, 15, 255) and CHROMO_BLUE_DIM (0, 7, 140)
    return b > 100 and r < 80 and g < 90


surfs = {v[0]: render(*v) for v in VARIANTS}
plain, chromo, ice, filled, filled_ice = (surfs[v[0]] for v in VARIANTS[:5])
flip_a, flip_b = surfs["flip-a"], surfs["flip-b"]

kx, ky = key[3] + key[5], key[4] + key[6] / 2
plain_gutter = px(plain, (kx + nbr[3]) / 2, ky)
chromo_gutter = max((px(chromo, (kx + nbr[3]) / 2, ky + dy) for dy in (-2, -1, 0, 1, 2)), key=sum)
filled_gutter = max((px(filled, (kx + nbr[3]) / 2, ky + dy) for dy in (-2, -1, 0, 1, 2)), key=sum)
neighbour = px(chromo, nbr[3] + 10, nbr[4] + 10)      # outline variant: interior must stay black
plain_rough, chromo_rough, filled_rough = roughness(plain), roughness(chromo), roughness(filled)
print("key", key[1], key[3:], "neighbour", nbr[1], nbr[3:])
print("plain gutter", plain_gutter, "chromo gutter", chromo_gutter, "filled gutter", filled_gutter)
print("neighbour outline", neighbour)
print("roughness plain %.2f chromo %.2f filled %.2f" % (plain_rough, chromo_rough, filled_rough))
assert sum(plain_gutter) > 20, "plain gutter did not light up"
assert sum(chromo_gutter) > 20, "chromo gutter did not light up"
assert sum(filled_gutter) > 20, "filled gutter did not light up"
assert sum(neighbour) < 6, "glow leaked inside the neighbouring outline key"
# the filled face: enough blue inside the neighbour to rule out the edge ring
assert count(filled, nbr[3] + 5, nbr[4] + 5, nbr[5] - 10, nbr[6] - 10, is_blue) > 500
assert chromo_rough > max(8.0, 2.5 * plain_rough), (plain_rough, chromo_rough)

# ---- the Phase 0 acceptance: a live style flip re-renders in the same process ----
# the neighbour is idle in every render, so its interior is the discriminant:
# black under the outline theme, the (dim) blue face under the filled one.
kw, kh = int(nbr[5] - 10), int(nbr[6] - 10)
ka = count(flip_a, nbr[3] + 5, nbr[4] + 5, kw, kh, is_blue)
kb = count(flip_b, nbr[3] + 5, nbr[4] + 5, kw, kh, is_blue)
print("neighbour blue: outline %d vs filled %d (same process, no restart)" % (ka, kb))
assert kb > 500 + 10 * ka, (ka, kb)
# and it is reversible: the same fields give the same pixels again
flip_a2 = render(*next(v for v in VARIANTS if v[0] == "flip-a"))
ka2 = count(flip_a2, nbr[3] + 5, nbr[4] + 5, kw, kh, is_blue)
assert ka2 == ka, (ka, ka2)

# dither cache is keyed per scale; equal scales share one pattern
kn = ns["key_noise_pattern"]
assert kn(1.0) is not kn(2.0) and kn(2.0) is kn(2.0)

# ---- the fill mask: whole key cells and the bar, per layer -------------------
# (request 2026-12-09: the keys must be occluded in EVERY theme - whole cells,
# outlines included - and the mode selects which dither layer: off / noise /
# erosion / both)
st = app.st
st.style, st.chromo, st.red_labels = "chromo", True, True
st.filled, st.raised, st.glow_noise, st.rgb = False, False, True, (1.0, 0.02, 0.0)
st.noise, st.erosion, st.bar_theme, st.font_mask = 1, 0, True, 0
app.latched, app.caps, app.touch = set(), False, {}       # nothing pressed


def render_surface(fill_mask, font_mask="off"):
    st.fill_mask = fill_mask
    st.font_mask = font_mask
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 720, 474)
    app.draw(app.area, cairo.Context(surf), 720, 474)
    surf.flush()
    return bytes(surf.get_data()), surf.get_stride()


def strict_black(data, stride, x, y):
    i = int(y) * stride + int(x) * 4
    b, g, r, a = data[i:i + 4]
    return r < 8 and g < 8 and b < 8 and a


# the resting spacebar's top strip carries the blue outline stroke.  The
# masked render defines where the stroke is; the unmasked render must have
# dither holes exactly there, and the masked one none.
ys = range(int(key[4]) + 1, int(key[4]) + 12)
xs = range(int(key[3]) + 8, int(key[3] + key[5]) - 8)
clean_data, stride = render_surface("both")
stroke = [(x, y) for y in ys for x in xs if not strict_black(clean_data, stride, x, y)]
dirty_data, _ = render_surface("off")
holed = sum(1 for x, y in stroke if strict_black(dirty_data, stride, x, y))
print("fill mask: stroke pixels %d, holed without the mask %d" % (len(stroke), holed))
assert len(stroke) > 100, len(stroke)
assert holed > 30, holed                      # the grain really sat on the keys
assert not any(strict_black(clean_data, stride, x, y) for x, y in stroke)

# pressed keys are occluded too (whole cells, every theme)
app.touch = {"glow": key}
pdirty, _ = render_surface("off")
pclean, _ = render_surface("both")
pys = range(int(key[4]) + 8, int(key[4]) + 28)
n_off = sum(1 for y in pys for x in xs if strict_black(pdirty, stride, x, y))
n_on = sum(1 for y in pys for x in xs if strict_black(pclean, stride, x, y))
print("fill mask: pressed face holes %d (off) vs %d (both)" % (n_off, n_on))
assert n_off > 100, n_off
assert n_on < 3, n_on

# ---- the pressed-key backlight's two knobs (request 2026-12-10: "expose
# the backlight glow around pressed keys to settings. the user should be
# able to control intensity and size") - multipliers on the presets'
# constants, so 1.0/1.0 is the landed look.  The smooth preset gives
# deterministic pins: above the top-left key lies the bar-free dead gap,
# pure black unless the bleed reaches into it.
app.touch = {"glow": tkey}
st.chromo, st.red_labels, st.filled = True, True, True
st.glow_noise, st.rgb = False, (1.0, 0.02, 0.0)
st.raised, st.wave = False, 0
st.noise = st.erosion = 0
st.font_mask = st.fill_mask = "off"
st.glow_power, st.glow_size = 1.0, 1.0
ty = int(tkey[4]); tcx = int(tkey[3] + tkey[5] / 2)


def glow_col(y0, y1):
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 720, 474)
    app.draw(app.area, cairo.Context(surf), 720, 474)
    surf.flush()
    data, stride = bytes(surf.get_data()), surf.get_stride()
    return sum(data[yy * stride + tcx * 4 + c] for yy in range(y0, y1) for c in (0, 1, 2))


near = glow_col(ty - 3, ty - 1)          # the gap strip hugging the pressed face
st.glow_power = 0
p0 = glow_col(ty - 3, ty - 1)
st.glow_power = 2.0
p2 = glow_col(ty - 3, ty - 1)
st.glow_power = 1.0
st.glow_size = 0.5
s05 = glow_col(ty - 40, ty - 10)         # the dead gap above: outside a half-size reach
st.glow_size = 2.0
s2 = glow_col(ty - 40, ty - 10)
st.glow_size = 1.0
print("glow: near %d, power0 %d, power2 %d; dead gap size0.5 %d, size2 %d"
      % (near, p0, p2, s05, s2))
assert near > 80, near                    # the bleed hugs the pressed face (measured 120: 2 rows of the 3.5px seam)
assert p0 == 0, p0                        # power off: no bleed at all
assert p2 > near * 1.5, (near, p2)        # the intensity scales the alpha
assert s05 == 0, s05                      # half size: the reach no longer crosses the gap
assert s2 > 1000, s2                      # double size: the dead gap floods

# the coarse-erosion carve (request 2026-12-10: 'backlight glow and grabbed
# / pressed key should ignore erosion above 1.5'): above 1.5 the pressed
# face and its bleed stay clean - the press feedback reads as a smooth
# backlight, not a holed stencil - while a resting neighbour keeps the grain
# and the fine grades (<= 1.5) still cut the face itself.
st.noise = 0


def ecount(x0, y0, x1, y1):
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 720, 474)
    app.draw(app.area, cairo.Context(surf), 720, 474)
    surf.flush()
    data, stride = bytes(surf.get_data()), surf.get_stride()
    n = 0
    for yy in range(y0, y1):
        for xx in range(x0, x1):
            i = yy * stride + xx * 4
            if data[i] < 8 and data[i + 1] < 8 and data[i + 2] < 8:
                n += 1
    return n


fx0, fx1 = int(tkey[3]) + 6, int(tkey[3] + tkey[5]) - 6
fy0, fy1 = int(tkey[4]) + 8, int(tkey[4] + tkey[6]) - 8
rk = min((it for it in items if it[0] == "key" and abs(it[4] - tkey[4]) < 2
          and it[3] > tkey[3] + tkey[5]), key=lambda it: it[3])   # the resting neighbour right of it
rx0, rx1 = int(rk[3]) + 6, int(rk[3] + rk[5]) - 6


def edge_strips(x0, x1, y0, y1):
    """The face's label-free frame: the glyph's halo is black regardless of
    the dither, so the pin samples the cell's top and bottom bands instead -
    a wide label ('Esc' spans 30 of 42px) can reach the side strips."""
    return ((x0, y0, x1, y0 + 8), (x0, y1 - 8, x1, y1))


def estrip(rects):
    return sum(ecount(*r) for r in rects)


st.erosion = 3
c3_face = estrip(edge_strips(fx0, fx1, fy0, fy1))
c3_seam = ecount(tcx - 20, ty - 4, tcx + 20, ty - 1)             # the glow's seam above the key
c3_nbr = estrip(edge_strips(rx0, rx1, fy0, fy1))
st.erosion = 1.5
c15_face = estrip(edge_strips(fx0, fx1, fy0, fy1))
st.erosion = 0
print("erosion carve: face@3 %d, seam@3 %d, neighbour@3 %d, face@1.5 %d"
      % (c3_face, c3_seam, c3_nbr, c15_face))
assert c3_face == 0, c3_face                 # the grabbed face ignores the coarse layer
assert c3_seam == 0, c3_seam                # ...and its bleed stays smooth
assert c3_nbr > 50, c3_nbr                  # the resting neighbour keeps it
assert c15_face > 20, c15_face              # the fine grades still cut the face

# ---- chromo-red: chromo-tide's exact values with red and blue exchanged
# (request 2026-12-11: 'make another copy called chromo-red where you will
# make all that is currently blue the red and all that is red make it blue.
# use the exact same values').  The palette fields carry the swap, so every
# draw site inverts together: the resting faces read the old red base (the
# tide's light plateau follows it), the label ink and the pressed face the
# old blue accent.  chromo-key (the preserved chromo-tide copy) is pinned
# byte-identical in tests/test_panels.py, where apply() can read the two
# theme names from a sandboxed HOME.
lkey = next(it for it in items if it[0] == "key" and len(it[2]) == 1
            and it[2].isalpha() and it[2].islower())
st.chromo, st.red_labels, st.filled = True, True, True
st.raised, st.wave, st.glow_noise = False, "flow", True
st.flow_on = True                        # the switch is on for the red tide (owned)
st.noise = st.erosion = 0
st.font_mask = st.fill_mask = "off"
st.glow_power, st.glow_size = 1.0, 1.0
st.rgb = ns["CHROMO_BLUE"]                      # the backlight follows the pressed face's new colour
st.c_base, st.c_base_dim = ns["CHROMO_RED"], ns["CHROMO_RED_DIM"]
st.c_accent, st.c_accent_dim = ns["CHROMO_BLUE"], ns["CHROMO_BLUE_DIM"]
st.grad_orient, st.grad_angle = "tide", 0.0     # own the gradient fields too: the operator's live
st.grad_ox, st.grad_oy = 0.0, 0.0               # grad-origin file would shift the unit off the pin
st.grad_blend, st.grad_flip, st.grad_invert = "normal", False, False
app.latched, app.caps, app.touch = set(), False, {}
surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 720, 474)
app.draw(app.area, cairo.Context(surf), 720, 474)
surf.flush()
rdata, rs = bytes(surf.get_data()), surf.get_stride()
# inset past the rounded corners (radius ~8-13: the +4 row grazes them)
lx0, lx1 = int(lkey[3]) + 8, int(lkey[3] + lkey[5]) - 8
red_face = sum(1 for xx in range(lx0, lx1)
               if rdata[(int(lkey[4]) + 6) * rs + xx * 4 + 2] > 100
               and rdata[(int(lkey[4]) + 6) * rs + xx * 4] < 200)
print("chromo-red red-family face pixels:", red_face, "of", lx1 - lx0)
assert red_face == lx1 - lx0, red_face          # every stop of the red base's tide is red-family (trough 140, base 255, plateau 255/160/158)
blue_lab = sum(1 for yy in range(int(lkey[4]) + 10, int(lkey[4] + lkey[6]) - 10)
               for xx in range(lx0, lx1, 2)
               if (lambda j: rdata[j + 2] < 100 and rdata[j + 1] < 130 and rdata[j] > 150)
               (yy * rs + xx * 4))
print("chromo-red blue label pixels:", blue_lab)
assert blue_lab > 5, blue_lab                  # the label ink reads the old blue accent
app.touch = {"glow": lkey}
surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 720, 474)
app.draw(app.area, cairo.Context(surf), 720, 474)
surf.flush()
pdata = bytes(surf.get_data())
j = (int(lkey[4]) + 10) * rs + (lx0 + 6) * 4
print("chromo-red pressed face:", pdata[j + 2], pdata[j + 1], pdata[j])
assert pdata[j + 2] < 100 and pdata[j] > 200, (pdata[j + 2], pdata[j])   # the old CHROMO_BLUE, verbatim
# restore the default palette, the red backlight, the pressed spacebar and
# the wave flag for the sections below
st.rgb = (1.0, 0.02, 0.0)
st.c_base, st.c_base_dim = ns["CHROMO_BLUE"], ns["CHROMO_BLUE_DIM"]
st.c_accent, st.c_accent_dim = ns["CHROMO_RED"], ns["CHROMO_RED_DIM"]
st.wave = 0
st.flow_on = False
app.touch = {"glow": key}

# restore the probe's convention for the sections below: the outline-theme
# fields render_surface inherits (filled=False), the chromo grain preset,
# and the pressed spacebar (this section borrowed all three)
st.glow_noise = True
st.filled = False
app.touch = {"glow": key}

# the mode matrix: a pressed bar cell, Noise 1 + Erosion 1.5 both active.
# (Erosion runs at 1.5, not 3: the coarse-erosion carve (2026-12-10, 'backlight
# glow and grabbed / pressed key should ignore erosion above 1.5') would clip
# the layer out of the pressed bar cell at 3 - the matrix measures both
# layers ON it, so it sits just under the threshold.  Density is
# scale-invariant, so the counts are the same numbers either way.)
hover = next(it for it in items if it[0] == "bar" and it[1] == "hover")
app.touch = {"barprobe": hover}
st.noise, st.erosion = 1, 1.5
bys = range(int(hover[4]) + 6, int(hover[4] + hover[6]) - 6)
bxs = range(int(hover[3]) + 6, int(hover[3] + hover[5]) - 6)
counts = {}
for mode in ("off", "noise", "erosion", "both"):
    data, _ = render_surface(mode)
    counts[mode] = sum(1 for y in bys for x in bxs if strict_black(data, stride, x, y))
print("fill mask: pressed bar cell holes per mode", counts)
# density is scale-invariant (0.32 at any cell size), so one unmasked layer
# scores the same whichever pattern it is; two layers union denser; both
# masked leaves nothing.
assert counts["both"] < 5, counts
assert counts["off"] > 400, counts                      # both layers painted
assert counts["noise"] > 10 and counts["erosion"] > 10, counts   # one layer still paints
assert counts["off"] > counts["noise"] and counts["off"] > counts["erosion"], counts
assert abs(counts["noise"] - counts["erosion"]) < 150, counts   # same density, different placement
app.touch = {"glow": key}

# ---- the font mask: per-layer ink protection (parity with the fill mask) ----
# A resting letter key's interior is black plus its red glyph; the masked
# render defines the ink positions, each mode counts how many got holed.
qk = next(it for it in items if it[0] == "key" and len(it[2]) == 1 and it[2].isalpha() and it[2].islower())
st.fill_mask = "off"                      # isolate the font mask
app.touch = {}
st.noise, st.erosion = 1, 3
ink_data, stride = render_surface("off", "both")
pos = [(x, y) for y in range(int(qk[4]) + 2, int(qk[4] + qk[6]) - 2)
             for x in range(int(qk[3]) + 2, int(qk[3] + qk[5]) - 2)
             if not strict_black(ink_data, stride, x, y)]
fmodes = {}
for m in ("off", "noise", "erosion", "both"):
    data, _ = render_surface("off", m)
    fmodes[m] = sum(1 for x, y in pos if strict_black(data, stride, x, y))
print("font mask: label ink holes per mode (of %d ink px)" % len(pos), fmodes)
assert len(pos) > 40, len(pos)
assert fmodes["both"] == 0, fmodes
assert fmodes["off"] > len(pos) // 4, fmodes                    # both layers cut the glyph
assert 0 < fmodes["noise"] < fmodes["off"], fmodes              # erosion still cuts
assert 0 < fmodes["erosion"] < fmodes["off"], fmodes             # noise still cuts

# ---- the fill mask carves the ink back out (request 2026-12-10) -----------
# The operator saw noise vanish from the glyphs even with the font mask off -
# their fill mask was 'noise' and the fill clip owned the whole cell.  Now the
# fill clip is the cell MINUS the ink: fill=noise + font=off leaves the noise
# layer cutting the glyphs; font=noise closes them.
st.erosion = 0                                    # isolate the noise layer
carve = {}
for tmode in ("off", "noise"):
    data, _ = render_surface("noise", tmode)
    carve[tmode] = sum(1 for x, y in pos if strict_black(data, stride, x, y))
print("fill mask ink carve (fill=noise):", carve)
assert carve["off"] > 5, carve                     # noise reaches the glyphs through the fill mask
assert carve["noise"] == 0, carve                  # the font mask closes them
app.touch = {"glow": key}

# ---- chromo-wave: Type IV asymmetric luminance steps (Kitaoka) ------------
# The waving illusion the operator pointed at (psy.ritsumei.ac.jp
# /akitaoka/wave-expe.html): repeated asymmetric luminance steps drive
# peripheral drift.  Each resting filled face is one sawtooth cycle -
# black, dark, base, light - so the light-to-black junction repeats at
# every key's left edge and the board appears to wave when not fixated.
st.wave = 1
st.flow_on = False                  # the steps are chromo-wave's own preset, not the flow
st.style, st.chromo, st.red_labels, st.filled = "chromo-wave", True, True, True
st.raised, st.glow_noise, st.rgb = False, True, (1.0, 0.02, 0.0)
st.noise, st.erosion, st.bar_theme = 0, 0, True
st.font_mask, st.fill_mask = "off", "off"
app.latched, app.caps, app.touch = set(), False, {}
wdata, wstride = render_surface("off", "off")


def lum(data, stride, x, y):
    i = int(y) * stride + int(x) * 4
    b, g, r, a = data[i:i + 4]
    return 0.299 * r + 0.587 * g + 0.114 * b


fx0, fy0 = int(qk[3]) + 4, int(qk[4]) + 4
fw = int(qk[5]) - 8
bw = fw / 4.0
row = fy0 + 6                                   # a strip clear of the centered label
vals = [lum(wdata, wstride, fx0 + int(bw * i + bw / 2), row) for i in range(4)]
print("wave band luminance:", ["%.0f" % v for v in vals])
assert vals[0] < 8, vals                        # the black band
assert vals[1] < vals[2] < vals[3], vals        # the asymmetric ramp rises
assert vals[3] > 140, vals                      # the light step
# the pressed key stays flat red: unambiguous feedback over the waving rest
app.touch = {"glow": key}
pdata, _ = render_surface("off", "off")
i = int(key[4] + key[6] / 2) * wstride + int(key[3] + 20) * 4
b, g, r, a = pdata[i:i + 4]
print("wave pressed face:", r, g, b)
assert r > 200 and b < 80 and g < 80, (r, g, b)
app.touch = {"glow": key}

# ---- chromo-tide: Type IV's gradient form, as measured on the chart ------
# Two vision models read Kitaoka's classification chart (2026-12-10) and
# agreed on the geometry: Type IV is NOT the staircase (that is Type IIa)
# but two flat plateaus joined by a smooth biphasic edge that dips BELOW
# the dark plateau at the midline cusp - the Craik-O'Brien-Cornsweet
# profile.  chromo-tide paints one such unit per face, its axis
# phase-stepped by key position (the Rice wave's mechanism).  Pin the
# profile directly on a scratch surface, then prove the branch fires
# end-to-end against the same board with flat fills.
st.wave = "flow"
st.flow_on = True                   # the switch is on (owned - the sections below inherit)
st.style, st.chromo, st.red_labels, st.filled = "chromo-tide", True, True, True
st.raised, st.glow_noise, st.rgb = False, True, (1.0, 0.02, 0.0)
st.noise, st.erosion, st.bar_theme = 0, 0, True
st.font_mask, st.fill_mask = "off", "off"
st.grad_orient, st.grad_angle = "tide", 0.0   # the Gradient pane's defaults: byte-identical to the landed theme
st.grad_ox, st.grad_oy = 0.0, 0.0
st.grad_blend, st.grad_flip = "normal", False  # owned, not the host's live blend file
st.grad_invert = False
app.latched, app.caps, app.touch = set(), False, {}
tdata, tstride = render_surface("off", "off")

_sfc = cairo.ImageSurface(cairo.FORMAT_ARGB32, 100, 100)
_scr = cairo.Context(_sfc)
app.paint_flow(_scr, 0, 0, 100, 100, (0.0, 0.06, 1.0), 0.0)
_sfc.flush()
_sdat = _sfc.get_data()
_prof = [lum(_sdat, 400, int(t * 100), 50) for t in (0.18, 0.5, 0.8)]
print("tide profile luminance (light, trough, dark):", ["%.0f" % v for v in _prof])
assert _prof[0] > 140, _prof             # the light plateau (~L171; chart L176)
assert _prof[2] > _prof[1] + 10, _prof  # the trough dips below the dark plateau
assert _prof[0] > _prof[2] + 60, _prof   # light >> dark plateaus
assert _prof[1] < 45, _prof              # the overshoot below the dark plateau (~L21)

st.flow_on = False                     # the identical board, flat fills (the switch, not the wave flag)
fdata, fstride = render_surface("off", "off")
_x0, _y0, _w, _h = int(qk[3]), int(qk[4]), int(qk[5]), int(qk[6])
_diff = 0
for _yy in range(_y0 + 4, _y0 + _h - 4, 2):
    for _xx in range(_x0 + 4, _x0 + _w - 4, 2):
        _i = _yy * tstride + _xx * 4
        if (abs(tdata[_i] - fdata[_i]) > 20
                or abs(tdata[_i + 1] - fdata[_i + 1]) > 20):
            _diff += 1
print("tide vs flat q-face pixels differing:", _diff)
assert _diff > (_w - 8) * (_h - 8) / 4 * 0.10, _diff    # the gradient landed
st.flow_on = True                      # the knob sections below render the flow

# ---- gradient knobs: the Gradient pane's joysticks + orientation -------
# Defaults (tide, 0, centred) are what the tide section above pinned - the
# landed theme is unchanged.  Here the knobs act: 'horizontal'/'vertical'
# are clean starts (light plateau -> dip -> dark plateau along the axis),
# the rotation joystick moves real pixels in tide mode (it rotates the
# phase origin), and the origin joystick shifts the whole gradient so the
# dip rides toward the face's far edge.
st.wave = "flow"                                 # back from the flat-fill comparison render
st.grad_orient, st.grad_angle = "horizontal", 0.0
st.grad_ox, st.grad_oy = 0.0, 0.0
hdata, hstride = render_surface("off", "off")
_row = _y0 + 6                                  # near the top edge, clear of the label ink
prof_h = [lum(hdata, hstride, _x0 + 4 + int((_w - 8) * t), _row) for t in (0.18, 0.5, 0.8)]
print("tide horizontal profile (light, trough, dark):", ["%.0f" % v for v in prof_h])
assert prof_h[0] > 140, prof_h                  # the light plateau
assert prof_h[1] < 45, prof_h                   # the trough at the face centre
assert prof_h[2] > prof_h[1] + 5, prof_h        # the dark plateau sits above the trough

st.grad_orient = "vertical"
vdata, vstride = render_surface("off", "off")
_col = _x0 + 6                                  # near the left edge, clear of the ink
prof_v = [lum(vdata, vstride, _col, _y0 + 4 + int((_h - 8) * t)) for t in (0.18, 0.5, 0.8)]
print("tide vertical profile (light, dip, dark):", ["%.0f" % v for v in prof_v])
assert prof_v[0] > 140, prof_v                  # the light plateau at the top
assert prof_v[1] < 60, prof_v                   # the dip: the trough zone is ~1.6 px wide
assert prof_v[2] < 50, prof_v                   # the dark plateau at the bottom
assert prof_v[0] > prof_v[2] + 60, prof_v       # light >> dark, top to bottom

st.grad_orient, st.grad_angle = "tide", 90.0     # the rotation joystick turns the phase origin
w2data, w2stride = render_surface("off", "off")
_diff2 = 0
for _yy in range(_y0, _y0 + _h, 2):
    for _xx in range(_x0, _x0 + _w, 2):
        _i = _yy * tstride + _xx * 4
        _j = _yy * w2stride + _xx * 4
        if abs(tdata[_i] - w2data[_j]) > 20:
            _diff2 += 1
print("tide-mode angle 90 moved q-face pixels:", _diff2)
assert _diff2 > 100, _diff2

# the origin joystick: +0.4 right shifts the whole gradient right - the old
# centre sample is now pure light plateau, the dip arrives near the right edge
st.grad_orient, st.grad_angle = "horizontal", 0.0
st.grad_ox, st.grad_oy = 0.4, 0.0
odata, ostride = render_surface("off", "off")
prof_o = [lum(odata, ostride, _x0 + 4 + int((_w - 8) * t), _row) for t in (0.18, 0.5, 0.95)]
print("origin +0.4 profile (light, still-light, dip-at-edge):", ["%.0f" % v for v in prof_o])
assert prof_o[0] > 140, prof_o                  # light plateau, unchanged
assert prof_o[1] > 140, prof_o                   # the old centre: the dip has moved right
assert prof_o[2] < 60, prof_o                   # the dip now rides the face's right edge
_diffo = 0
for _yy in range(_y0, _y0 + _h, 2):
    for _xx in range(_x0, _x0 + _w, 2):
        _i = _yy * hstride + _xx * 4
        _j = _yy * ostride + _xx * 4
        if abs(hdata[_i] - odata[_j]) > 20:
            _diffo += 1
print("origin +0.4 moved q-face pixels:", _diffo)
assert _diffo > 100, _diffo

# ---- gradient under the masks: the parity rule, pinned ---------------------
# The layer vocabulary in action (request 2026-12-10: "include gradient into
# font mask and fill mask").  Horizontal mode + an origin shift of +0.3 so
# the light plateau crosses the label's ink band (in the centred default the
# band sits over the dip/dark half and shows no contrast to pin).  The two
# masks disagree exactly on that band: font-masked -> flat pad there,
# fill-masked -> the flow survives ONLY there, both -> fully flat face.
st.grad_orient, st.grad_angle, st.grad_ox, st.grad_oy = "horizontal", 0.0, 0.3, 0.0
st.font_mask, st.fill_mask = "off", "off"
mbdata, mbstride = render_surface("off", "off")
_band = (int((_w - 8) * 0.32), int((_w - 8) * 0.60),     # inside the ink box's measured span
         int((_h - 8) * 0.40), int((_h - 8) * 0.65))     # (x 0.24-0.74, y 0.29-0.75)
_bx0, _bx1, _by0, _by1 = (_x0 + 4 + _band[0], _x0 + 4 + _band[1],
                          _y0 + 4 + _band[2], _y0 + 4 + _band[3])
_band_light = sum(1 for _yy in range(_by0, _by1, 2) for _xx in range(_bx0, _bx1, 2)
                  if lum(mbdata, mbstride, _xx, _yy) > 140)
print("baseline band pixels above 140:", _band_light)
assert _band_light > 0, _band_light              # the light plateau crosses the band

st.font_mask, st.fill_mask = "gradient", "off"
gmfdata, gmfstride = render_surface("off", "gradient")
_pad_hot = sum(1 for _yy in range(_by0, _by1, 2) for _xx in range(_bx0, _bx1, 2)
               if lum(gmfdata, gmfstride, _xx, _yy) > 100)
print("font-masked band pixels above 100:", _pad_hot)
assert _pad_hot == 0, _pad_hot                    # the ink box is a flat pad: no plateau light
assert lum(gmfdata, gmfstride, _x0 + 4 + int((_w - 8) * 0.20), _y0 + 4 + int((_h - 8) * 0.5)) > 140
# ^ left of the box the flow is intact

st.font_mask, st.fill_mask = "off", "gradient"
gffdata, gffstride = render_surface("gradient", "off")
_box_light = sum(1 for _yy in range(_by0, _by1, 2) for _xx in range(_bx0, _bx1, 2)
                 if lum(gffdata, gffstride, _xx, _yy) > 140)
print("fill-masked band pixels above 140:", _box_light)
assert _box_light > 0, _box_light                 # the flow survives ONLY under the glyphs
assert lum(gffdata, gffstride, _x0 + 4 + int((_w - 8) * 0.20), _y0 + 4 + int((_h - 8) * 0.5)) < 50
# ^ the rest of the face reverted to flat

st.font_mask, st.fill_mask = "gradient", "gradient"
gbdata, gbstride = render_surface("gradient", "gradient")
_face_hot = sum(1 for _yy in range(_y0 + 4, _y0 + 4 + (_h - 8), 2)
                for _xx in range(_x0 + 4, _x0 + 4 + (_w - 8), 2)
                if lum(gbdata, gbstride, _xx, _yy) > 100)
print("both-masks face pixels above 100:", _face_hot)
assert _face_hot == 0, _face_hot                 # both name it: the layer is gone everywhere
st.font_mask, st.fill_mask = "off", "off"
st.grad_orient, st.grad_angle = "tide", 0.0
st.grad_ox, st.grad_oy = 0.0, 0.0
st.wave = "flow"
st.flow_on = True                   # the switch is on (owned - the sections below inherit)

# ---- gradient blend: how the layer composites over the base fill (3.7) ----
# 'normal' replaces the base (pinned above, byte-identical); multiply /
# overlay / screen composite over it.  Pinned on the G channel, where the
# chromo base's own hue lives: multiply keeps only the base's colour (G ~9
# at the light stop, the R of the light stop gone), screen lifts the darks
# (G doubles), overlay deepens the darks and half-lifts the lights.
st.grad_orient, st.grad_angle, st.grad_ox, st.grad_oy = "horizontal", 0.0, 0.0, 0.0


def _g_at(data, stride, t):
    i = _row * stride + (_x0 + 4 + int((_w - 8) * t)) * 4
    return data[i + 1]


st.grad_blend = "multiply"
mdata, mstride = render_surface("off", "off")
print("blend multiply G (light, dark):", _g_at(mdata, mstride, 0.18), _g_at(mdata, mstride, 0.8))
assert 4 <= _g_at(mdata, mstride, 0.18) <= 30, "the base's own hue only"
assert _g_at(mdata, mstride, 0.8) < 3, "the darks multiplied toward black"

st.grad_blend = "screen"
sdata, sstride = render_surface("off", "off")
print("blend screen G (light, dark):", _g_at(sdata, sstride, 0.18), _g_at(sdata, sstride, 0.8))
assert _g_at(sdata, sstride, 0.18) > 150, "the lights stay light"
assert _g_at(sdata, sstride, 0.8) > 20, "the darks lifted"

st.grad_blend = "overlay"
odata, ostride = render_surface("off", "off")
print("blend overlay G (light, dark):", _g_at(odata, ostride, 0.18), _g_at(odata, ostride, 0.8))
# cairo's OVERLAY is driven by the DESTINATION (the base fill): the chromo
# base is dark, so the whole face takes the multiply side - 2*base*light
assert 10 <= _g_at(odata, ostride, 0.18) <= 30, "2x base-scaled lights"
assert _g_at(odata, ostride, 0.8) < 5, "deepened darks"


def _px_at(data, stride, t):
    i = _row * stride + (_x0 + 4 + int((_w - 8) * t)) * 4
    return data[i + 2], data[i + 1], data[i]      # r, g, b


st.grad_blend = "hue"
hdata, hstride = render_surface("off", "off")
print("blend hue (light rgb, dark rgb):", _px_at(hdata, hstride, 0.18), _px_at(hdata, hstride, 0.8))
# HSL_HUE keeps only hue+sat from the gradient, luminosity from the base:
# over the flat chromo base the whole face sits at the base's luminosity
assert abs(_px_at(hdata, hstride, 0.18)[1] - _px_at(hdata, hstride, 0.8)[1]) <= 3
assert 10 <= _px_at(hdata, hstride, 0.18)[1] <= 20, "the base's luminosity everywhere"

st.grad_blend = "hsl"
s2data, s2stride = render_surface("off", "off")
print("blend hsl (light rgb, dark rgb):", _px_at(s2data, s2stride, 0.18), _px_at(s2data, s2stride, 0.8))
# HSL_LUMINOSITY: the gradient's luminance in the theme's hue - the
# illusion-relevant transfer, the structure survives in the base's colour
assert _px_at(s2data, s2stride, 0.18)[1] > 150, "the lights stay light"
assert _px_at(s2data, s2stride, 0.8)[1] < 20, "the darks stay the base"

st.grad_blend = "hardmix"
h2data, h2stride = render_surface("off", "off")
print("blend hardmix (light rgb, dark rgb):", _px_at(h2data, h2stride, 0.18), _px_at(h2data, h2stride, 0.8))
# the posterize: 255 iff src+dst >= 255 - over the dark chromo base the
# whole face collapses to pure blue, the honest behaviour of the mode
assert _px_at(h2data, h2stride, 0.18) == (0, 0, 255)
assert _px_at(h2data, h2stride, 0.8) == (0, 0, 255)

st.grad_blend = "pinlight"
p2data, p2stride = render_surface("off", "off")
print("blend pinlight (light rgb, dark rgb):", _px_at(p2data, p2stride, 0.18), _px_at(p2data, p2stride, 0.8))
# the destination picks the side per channel: the dark base multiplies -
# min(src, 2*dst): light G 30 (min(162, 30)), dark G 15 (min(15, 30))
assert 24 <= _px_at(p2data, p2stride, 0.18)[1] <= 36, "min(src, 2*base) at the lights"
assert 10 <= _px_at(p2data, p2stride, 0.8)[1] <= 20, "the darks clamp to the base"

# the flip toggle: the ramp's polarity mirrors (not a blend mode)
st.grad_blend, st.grad_flip = "normal", True
fdata, fstride = render_surface("off", "off")
fprof = [lum(fdata, fstride, _x0 + 4 + int((_w - 8) * t), _row) for t in (0.18, 0.8)]
print("flip profile (was light, was dark):", ["%.0f" % v for v in fprof])
assert fprof[0] < 50 and fprof[1] > 140, "the mirror: dark-to-light swapped"
st.grad_flip = False

# the invert toggle: the gradient's OWN FEATURES mirror WITHIN the base's
# own hue (101) - the light plateau becomes a SHADE (base scaled down, hue
# verbatim), the dip's floor a highlight toward white - while the dark
# plateau - the BASE, the fill's own colour - stays untouched.  No
# per-channel complement anywhere: the 76/98 amber flip read as 'the color
# shift from the base color of the fill', and Sheen could only sharpen it.
# Exact arithmetic on the tide base: light -> base x 0.38 = (0,6,97) a
# dark blue, dark = the base (0,15,255) unchanged.
st.grad_invert = True
idata, istride = render_surface("off", "off")
ipx = [_px_at(idata, istride, t) for t in (0.18, 0.8)]
print("invert (light rgb, dark rgb):", ipx)
assert ipx[0][2] > ipx[0][0] + 40, "the inverted sheen is a shade IN the base's hue"
assert ipx[0][2] < ipx[1][2], "and it is darker than the base plateau"
assert ipx[1][2] > 200, "the dark plateau is the BASE: the fill stays blue"
st.grad_invert = False
st.grad_blend = "normal"
st.grad_orient, st.grad_angle = "tide", 0.0
st.wave = "flow"
st.flow_on = True                   # the switch is on (owned - the sections below inherit)

# Style.apply() rules, sandboxed away from this host's config files: env wins,
# a chromo theme defaults to Noise 0.6, a non-chromo theme to 0, explicit wins,
# and Noise/Erosion are independent - both may be active at once.
import tempfile
Style = ns["Style"]
old_home, old_glow, old_noise, old_erosion, old_fill, old_font = (
    os.environ.get("HOME"), os.environ.get("HINGEBOARD_GLOW"),
    os.environ.get("HINGEBOARD_NOISE"), os.environ.get("HINGEBOARD_EROSION"),
    os.environ.get("HINGEBOARD_FILL_MASK"), os.environ.get("HINGEBOARD_FONT_MASK"))
try:
    os.environ["HOME"] = tempfile.mkdtemp(prefix="hb-style-")
    for k in ("HINGEBOARD_GLOW", "HINGEBOARD_NOISE", "HINGEBOARD_EROSION",
              "HINGEBOARD_FILL_MASK", "HINGEBOARD_FONT_MASK"):
        os.environ.pop(k, None)
    os.environ["HINGEBOARD_GLOW"] = "chromo-filled"
    st = Style()
    assert st.style == "chromo-filled" and st.chromo and st.filled, st.style
    assert st.noise == 0.6 and st.erosion == 0, (st.noise, st.erosion)
    os.environ["HINGEBOARD_GLOW"] = "white"
    st.apply()
    assert st.style == "white" and not st.chromo and st.noise == 0.0, (st.style, st.noise)
    os.environ["HINGEBOARD_NOISE"] = "1"           # in range now: the fine knob reaches 2
    st.apply()
    assert st.noise == 1.0, st.noise
    os.environ["HINGEBOARD_NOISE"] = "2.5"        # out of range clamps to the top
    st.apply()
    assert st.noise == 2.0, st.noise
    os.environ["HINGEBOARD_NOISE"] = "1"
    os.environ["HINGEBOARD_EROSION"] = "3"         # independent: both active at once
    st.apply()
    assert st.noise == 1.0 and st.erosion == 3.0, (st.noise, st.erosion)
    os.environ.pop("HINGEBOARD_NOISE")
    st.apply()
    assert st.noise == 0.0 and st.erosion == 3.0, (st.noise, st.erosion)
    os.environ["HINGEBOARD_EROSION"] = "1"        # in range now: the second layer reaches 0.5
    st.apply()
    assert st.erosion == 1.0, st.erosion
    os.environ["HINGEBOARD_EROSION"] = "0.1"       # below the range: clamps to 0.5
    st.apply()
    assert st.erosion == 0.5, st.erosion
    os.environ["HINGEBOARD_NOISE"] = "off"
    st.apply()
    assert st.noise == 0, st.noise
    assert st.fill_mask == "off", st.fill_mask       # the fill mask defaults off
    assert st.font_mask == "off", st.font_mask       # ...and the font mask
    os.environ["HINGEBOARD_FILL_MASK"] = "1"        # legacy on-words read as both
    st.apply()
    assert st.fill_mask == "both", st.fill_mask
    os.environ["HINGEBOARD_FILL_MASK"] = "noise"    # the mode words pass through
    st.apply()
    assert st.fill_mask == "noise", st.fill_mask
    os.environ["HINGEBOARD_FONT_MASK"] = "1"        # the font mask reads the same words
    st.apply()
    assert st.font_mask == "both", st.font_mask
    os.environ["HINGEBOARD_FONT_MASK"] = "erosion"
    st.apply()
    assert st.font_mask == "erosion", st.font_mask
finally:
    for k, v in (("HOME", old_home), ("HINGEBOARD_GLOW", old_glow),
                 ("HINGEBOARD_NOISE", old_noise), ("HINGEBOARD_EROSION", old_erosion),
                 ("HINGEBOARD_FILL_MASK", old_fill), ("HINGEBOARD_FONT_MASK", old_font)):
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v

out = os.environ.get("STYLE_PROBE_OUT")
if out:
    try:
        from PIL import Image, ImageDraw
        os.makedirs(out, exist_ok=True)
        variants = [("filled off", "filled", 0), ("filled noise 1", "filled", 1),
                    ("filled noise 2", "filled", 2), ("filled erosion 3", "filled", 3)]
        labelh = 38
        sheet = Image.new("RGB", (720 * len(variants), 474 + labelh), (0, 0, 0))
        draw = ImageDraw.Draw(sheet)
        for i, (label, style, scale) in enumerate(variants):
            v = next(v for v in VARIANTS if v[0] == style)
            surf = render(*(v[:6] + (scale,)))
            path = os.path.join(out, "style-probe-%s-s%d.png" % (style, scale))
            surf.write_to_png(path)
            im = Image.open(path).convert("RGB")
            x = i * 720
            sheet.paste(im, (x, labelh))
            draw.text((x + 12, 10), label, fill=(225, 235, 255))
        sheet.save(os.path.join(out, "style-probe-sheet.png"))
        print("sheet", os.path.join(out, "style-probe-sheet.png"))
    except ImportError:
        print("PIL unavailable; skipped the sheet")

# ---- R3: the frame store's regional patch is byte-identical ----------
# The patch route is driven exactly the way the live board drives it:
# mutate the observable state, call draw, let _paint's state diff pick the
# region - then compare against a forced full render of the same state.
print()
print("R3 damage parity (the frame store):")
st3, K3 = app.st, K
W3, H3 = 720, 474
app.area.w, app.area.h = W3, H3
cfg3 = os.path.join(os.environ["HOME"], ".config/hingeboard")
os.makedirs(cfg3, exist_ok=True)


def _w3(w):
    for root, dirs, files in os.walk(cfg3, topdown=False):
        for f in files:
            os.unlink(os.path.join(root, f))
        for d in dirs:
            os.rmdir(os.path.join(root, d))
    for k, v in w.items():
        with open(os.path.join(cfg3, k), "w") as fh:
            fh.write(str(v) + "\n")
    st3.apply()


def _b3(w=W3, h=H3):
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    app.draw(app.area, cairo.Context(surf), w, h)
    surf.flush()
    return bytes(surf.get_data())


def _case3(label, mutate):
    mutate()
    patched = _b3()                     # the state diff drives the region
    app._snap = None
    forced = _b3()                      # a reset snap forces the full path
    assert patched == forced, label + ": the patch is not byte-identical to the full render"
    print("  %-40s OK" % label)


space3 = next(it for it in app.items() if it[0] == "key" and it[1] == K3.KEY_SPACE)
nbr3 = next(it for it in app.items() if it[0] == "key" and it[1] == K3.KEY_X)

_w3({"glow": "chromo-quake"})
app.touch = {}
_b3()                                   # establish the store at this style
_case3("no-op redraw (blit only)", lambda: None)
_case3("quake: press the space key", lambda: app.touch.update({"t": space3}))
_case3("quake: release", lambda: app.touch.clear())

_w3({"glow": "chromo", "erosion": 8})    # the coarse carve rides the press
app.touch = {}
_b3()
_case3("chromo erosion8: press", lambda: app.touch.update({"t": space3}))
_case3("chromo erosion8: release", lambda: app.touch.clear())

_w3({"glow": "chromo-tide", "grad-orient": "contour"})
app.touch = {}
_b3()
_case3("contour: press", lambda: app.touch.update({"t": space3}))
_case3("contour: drag onto a neighbour", lambda: app.touch.update({"t": nbr3}))
_case3("contour: release", lambda: app.touch.clear())

_w3({"glow": "chromo-tide", "grad-blend": "hardmix"})
app.touch = {}
_b3()
_case3("hardmix: press", lambda: app.touch.update({"t": space3}))
_case3("hardmix: release", lambda: app.touch.clear())

# the rotated frame: _rot_rect carries the closure into widget coords
old_rot3 = ns["ROT"]
ns["ROT"] = 90
app.area.w, app.area.h = H3, W3
_w3({"glow": "chromo-quake"})
app.touch = {}
_b3(H3, W3)
_case3("rot90: press", lambda: app.touch.update({"t": space3}))
_case3("rot90: release", lambda: app.touch.clear())
ns["ROT"] = old_rot3
app.area.w, app.area.h = W3, H3
app.touch = {}

# ---- the opt-in rotorelief flair (render/flair.py): the byte contract.
# Knob absent/0 must be the canonical bytes verbatim; a live shift must be
# deterministic and visible; the regional patch must stay parity-clean
# under a shift; and the knob's return must leave zero residue.
_w3({"glow": "chromo-quake"})              # canonical, no parallax word
app.touch = {}
app._snap = None
canonical = _b3()

_w3({"glow": "chromo-quake", "parallax": 0})
app.touch = {}
app._snap = None
assert _b3() == canonical, "flair: the knob at 0 is not the canonical byte path"
print("  %-40s OK" % "flair: knob 0 == canonical bytes")

for _ in range(80):                        # the startup posture IS the origin
    app.flair.feed(0.0, 5.0, 0.0, 100)     # (pre-seeded); a CHANGE moves the keys
for _ in range(80):                        # so: swing to a different tilt
    app.flair.feed(0.0, 9.0, 0.0, 100)
app.st.parallax = 40                      # the probe's direct-field pattern: the knob is on
assert app.flair.shifts(ns["ROT"])[1] != (0.0, 0.0), "flair: the tilt moved nothing"
app._snap = None
a = _b3()
app._snap = None
b = _b3()
assert a == b, "flair: the shifted render is not deterministic"
assert b != canonical, "flair: the shift left the bytes unchanged"
print("  %-40s OK" % "flair: shift deterministic, nonzero")

for _ in range(600):                     # the posture reference catches up:
    app.flair.feed(0.0, 9.0, 0.0, 100)   # a HELD tilt is the new origin
assert app.flair.qx == 0.0 and app.flair.qy == 0.0, "flair: a held posture must settle at the origin"
app._snap = None
assert _b3() == canonical, "flair: the settled board is not the canonical bytes"
print("  %-40s OK" % "flair: a held tilt settles at the origin")

for _ in range(80):                      # re-swing at a DIFFERENT tilt: the
    app.flair.feed(0.0, 5.0, 0.0, 100)   # reference still holds the old one
assert app.flair.shifts(ns["ROT"])[0] != (0.0, 0.0), "flair: the re-swing moved nothing"

# R-smooth: the flow follows the tilt's FULL 2D direction - the axis snap
# is retired (the operator's verdict: "its jagged almost 8 defined
# directions. can we interpolate the movement to be smoother?").  A
# tilt CHANGE from a settled origin must flow on BOTH axes when diagonal;
# a cardinal change stays pure by its own physics.
app.flair.reset()
for _ in range(80):
    app.flair.feed(0.0, 0.0, 0.0, 100)     # settle the origin
for _ in range(80):
    app.flair.feed(0.0, 7.0, 5.0, 100)     # the diagonal change: both axes
fx, fy = app.flair.shifts(0)[0]
assert fx != 0.0 and fy != 0.0, "flair: a diagonal tilt did not flow on both axes"
app.flair.reset()
for _ in range(80):
    app.flair.feed(0.0, 0.0, 0.0, 100)     # settle the origin
for _ in range(80):
    app.flair.feed(0.0, 9.0, 0.0, 100)     # the cardinal change: pure
fx, fy = app.flair.shifts(0)[0]
assert fx == 0.0 and fy != 0.0, "flair: a cardinal tilt bled onto the other axis"
app.flair.reset()
for _ in range(80):
    app.flair.feed(0.0, 0.0, 0.0, 100)     # settle the origin
for _ in range(80):
    app.flair.feed(0.0, 9.0, 0.0, 100)     # the parity cases below re-swing
print("  %-40s OK" % "flair: the flow follows the full 2D direction")

# R8: the layer split's identity law - ground (with the anchored glow) +
# picture composited at ZERO shift is the direct render byte-for-byte:
# the composite keeps the direct paint's occlusion order (the rims
# cover the halo's spill, the picture covers the rims, the grain rides
# over both), and at rest no layer overlaps another (the inset fill
# sits past the rim's line).  The pin renders with a FRESH zero-state
# flair - the law's domain is the true rest state, not the probe's
# swung one - and the pins above (determinism, the press/release
# parity under a live shift) already ride the layered path through
# app.draw.
import hashlib
from render import board as _rboard
from render import Flair as _RFlair
_surfG = cairo.ImageSurface(cairo.FORMAT_ARGB32, W3, H3)
_surfP = cairo.ImageSurface(cairo.FORMAT_ARGB32, W3, H3)
_rctx = app._render_ctx()
_rctx.flair = _RFlair()          # zero shifts: the composite law's domain
_rboard.render_board(_rctx, cairo.Context(_surfG), W3, H3, None, layer="ground")
_rboard.render_board(_rctx, cairo.Context(_surfP), W3, H3, None, layer="picture")
_comp = cairo.ImageSurface(cairo.FORMAT_ARGB32, W3, H3)
_cC = cairo.Context(_comp)
_cC.set_source_surface(_surfG, 0, 0); _cC.paint()
_cC.set_source_surface(_surfP, 0, 0); _cC.paint()
_direct = cairo.ImageSurface(cairo.FORMAT_ARGB32, W3, H3)
_rboard.render_board(_rctx, cairo.Context(_direct), W3, H3, None)
_hc = lambda s: hashlib.sha256(s.get_data()).hexdigest()
assert _hc(_comp) == _hc(_direct), "flair: the layer composite at rest is not the direct bytes"
print("  %-40s OK" % "flair: composite at rest == direct bytes")

# The double-shift law, pinned: the LAYER renders must not depend on the
# flair's shift - the composite owns the offset.  (The defect: the layers
# baked the translate AND the composite re-applied it - every moving
# element rode at 2x the tuned shift; the operator's eye caught it,
# 2026-12-15: 'the blue pressed key glow isnt stationary it mves with
# the keys' - and the parity pins could not, both sides having doubled
# identically.  Resumed at his word from the 41a1e33 fresh start.)
def _layer_bytes(flair_obj):
    r = app._render_ctx()
    r.flair = flair_obj
    sg = cairo.ImageSurface(cairo.FORMAT_ARGB32, W3, H3)
    sp = cairo.ImageSurface(cairo.FORMAT_ARGB32, W3, H3)
    _rboard.render_board(r, cairo.Context(sg), W3, H3, None, layer="ground")
    _rboard.render_board(r, cairo.Context(sp), W3, H3, None, layer="picture")
    return _hc(sg), _hc(sp)

assert (app.flair.qx or app.flair.qy), "flair: the double-shift pin needs a live swing"
_swung = _layer_bytes(app.flair)
app.flair.reset()
_zero = _layer_bytes(app.flair)
assert _swung == _zero, "flair: the layer renders baked the shift (the double-shift defect)"
print("  %-40s OK" % "flair: layers ignore the shift (no double)")
for _ in range(80):                        # restore the live swing for the parity cases below
    app.flair.feed(0.0, 0.0, 0.0, 100)
for _ in range(80):
    app.flair.feed(0.0, 9.0, 0.0, 100)

_case3("flair: press under a live shift", lambda: app.touch.update({"t": space3}))
_case3("flair: release under a live shift", lambda: app.touch.clear())

_w3({"glow": "chromo-quake"})              # the word gone: the draw path itself must reset
app.touch = {}
app._snap = None
assert _b3() == canonical, "flair: returning to the byte path left residue"
print("  %-40s OK" % "flair: knob off returns to canonical")

# ---- R7: the ssccli line parser (the ecosystem-native input, pure and
# pinned - the live stream is a real child, untestable headlessly, so its
# contract is pinned on captured lines)
from render.flair import parse_accel_line, Y_GAIN as _YGAIN, pass_shifts as _pass_shifts
line = "Accelerometer sensor measurement: X=9.574075 Y=-0.731389 Z=3.675572 m/s²"
assert parse_accel_line(line) == (9.574075, -0.731389, 3.675572), "flair: the ssccli line misparsed"
assert parse_accel_line("Accelerometer sensor measurement: X=-1.5e-2 Y=0.25 Z=-3.0 m/s²") == (-0.015, 0.25, -3.0)
assert parse_accel_line("** (ssccli:2759561): WARNING **: 19:46:12.090: Mount matrix provided by firmware is all 0, falling back to identity matrix!") is None
assert parse_accel_line("Specify a supported sensor: 'proximity', 'light', 'accelerometer'") is None
app.flair.reset()
for _ in range(60):
    app.flair.feed(0.0, 0.0, 0.0, 60)      # settle the origin
xyz = parse_accel_line(line)
assert xyz is not None
for _ in range(60):
    app.flair.feed(*xyz, 60)               # the parsed swing
tx = app.flair.qx
app.flair.reset()
for _ in range(60):
    app.flair.feed(0.0, 0.0, 0.0, 60)      # settle the origin
for _ in range(60):
    app.flair.feed(9.574075, -0.731389, 3.675572, 60)   # the direct swing (the in-plane pair reads ay, az)
assert app.flair.qx == tx, "flair: the parsed feed diverged from the direct feed"
print("  %-40s OK" % "flair: ssccli lines parse, feed identical")

# ---- the Rotorelief settings lane (the operator's UI round, 2026-12-15):
# the pane's knob words configure the LIVE flair through the per-draw
# sync; every absent word holds the canonical constant, so the lane is
# byte-neutral until touched; the panes carry their controls.
_w3({"glow": "chromo-quake", "flair-response": "lazy"})
app.touch = {}; app._snap = None
app.flair.reset()
app._render_ctx()                      # the per-draw sync: Style -> Flair
assert abs(app.flair.alpha - 0.10) < 1e-9, "flair: the response word did not reach the flair"
_w3({"glow": "chromo-quake", "flair-response": "snappy"})
app.touch = {}; app._snap = None
app._render_ctx()
assert abs(app.flair.alpha - 0.25) < 1e-9, "flair: the canonical response did not return"
_w3({"glow": "chromo-quake", "flair-reach": "20", "flair-depth-glyph": "40"})
app.touch = {}; app._snap = None
app._render_ctx()
assert abs(app.flair.reach - 20.0) < 1e-9 and abs(app.flair.depth_labels - 0.4) < 1e-9, \
    "flair: the advanced words did not reach the flair"
# the per-axis inversions (the operator: 'lets add a way to invert
# movement per axis'): the flip word negates EXACTLY its axis - taken
# from a CLEAN canonical baseline so every snapshot compares like-for-
# like (the previous pin's reach-20 word must not ride along)
_w3({"glow": "chromo-quake"})              # the canonical knobs only
app.flair.reset()
for _ in range(80):
    app.flair.feed(0.0, 0.0, 0.0, 100)
for _ in range(80):
    app.flair.feed(0.0, 9.0, 5.0, 100)     # DIAGONAL: both axes carry motion
app._render_ctx()
s0 = app.flair.shifts(0)
assert s0[0][0] != 0.0 and s0[0][1] != 0.0, "flair: the flip pin's swing moved nothing"
_w3({"glow": "chromo-quake", "flair-flip-x": "on"})
app.touch = {}; app._snap = None
app._render_ctx()
s1 = app.flair.shifts(0)
assert s1[0][0] == -s0[0][0] and s1[0][1] == s0[0][1], \
    "flair: the flip word did not invert its axis"
_w3({"glow": "chromo-quake"})              # the word gone: the axis returns
app.touch = {}; app._snap = None
app._render_ctx()
assert app.flair.shifts(0) == s0, "flair: the flip's removal did not restore the axis"
print("  %-40s OK" % "flair: flip X negates exactly its axis")
# the flip-y injection (the operator: 'the flip y UI toggle should be
# in its OFF state, but behave if it were on'): the ABSENT word IS the
# on-behavior he observed - the resting state renders the inverted y;
# the toggle's active word negates FROM that injected default, and its
# removal restores it
app._render_ctx()
assert app.flair.sign_y == -1.0, "flair: the injected flip-y default is not live"
assert app.flair.sign_x == -1.0, "flair: the injected flip-x default (his 16-way) is not live"
_w3({"glow": "chromo-quake", "flair-flip-y": "on"})
app.touch = {}; app._snap = None
app._render_ctx()
assert app.flair.sign_y == 1.0, "flair: the flip-y word did not negate from the injected default"
_w3({"glow": "chromo-quake"})
app.touch = {}; app._snap = None
app._render_ctx()
assert app.flair.sign_y == -1.0, "flair: the word's removal did not restore the injected default"
print("  %-40s OK" % "flair: both flips rest OFF, behave ON")
# the screen alignment (2026-12-15, the operator: 'why is it so hard to
# achieve the exact same effect the x-axis has?!'): at the rotated
# postures the flip terms SWAP onto the user frame - Flip X owns the
# screen HORIZONTAL (the shift's second term at 90), Flip Y its
# VERTICAL (the first) - the demo's axes, the operator's axes
_w3({"glow": "chromo-quake", "flair-flip-x": "on"})
app.touch = {}; app._snap = None
app._render_ctx()
s90x = app.flair.shifts(90)
app.flair.sign_x = -1.0                     # the injected resting reference (his 16-way)
s90 = app.flair.shifts(90)
assert s90x[0][1] == -s90[0][1] and s90x[0][0] == s90[0][0], \
    "flair: at rot 90 flip X did not own the screen horizontal"
app.flair.sign_y = 1.0
t90 = app.flair.shifts(90)
assert t90[0][0] == -s90[0][0] and t90[0][1] == s90[0][1], \
    "flair: at rot 90 flip Y did not own the screen vertical"
app._render_ctx()                          # restore the synced signs (the flip-x word rides)
print("  %-40s OK" % "flair: the flips own the screen axes")
# the equalizer owns the screen vertical too (2026-12-15: 'y-axis tilt
# appears less pronounced. it almost takes a swinging motion...'):
# a BALANCED diagonal renders the screen-vertical term 1.35x the
# other at every orientation - the gain rides the axis the eye sees
app.flair.reset()
app.flair.qx, app.flair.qy = 3.0, 3.0
app._render_ctx()
_d90 = app.flair.shifts(90)
_d0 = app.flair.shifts(0)
assert abs(abs(_d90[0][0]) - _YGAIN * abs(_d90[0][1])) < 1e-9, \
    "flair: at rot 90 the equalizer did not own the screen vertical"
assert abs(abs(_d0[0][1]) - _YGAIN * abs(_d0[0][0])) < 1e-9, \
    "flair: at rot 0 the equalizer left the screen vertical"
app.flair.reset()
print("  %-40s OK" % "flair: the gain owns the screen vertical")
# the per-axis gain steppers (the operator's round, 2026-12-15: 'lets
# add gain steppers for each axis in the root rotorelief settings'):
# absent words carry the canonical defaults, the words step them, and
# the screen law holds - gain_y owns the vertical at EVERY posture
app.flair.reset()
app._render_ctx()
assert app.flair.gain_x == 1.0 and app.flair.gain_y == _YGAIN, \
    "flair: the gain steppers' defaults did not carry"
_w3({"glow": "chromo-quake", "flair-gain-y": "2"})
app.touch = {}; app._snap = None
app._render_ctx()
assert app.flair.gain_y == 2.0, "flair: the gain-y word did not step"
app.flair.qx, app.flair.qy = 3.0, 3.0
_g90 = app.flair.shifts(90)
assert abs(abs(_g90[0][0]) - 2.0 * abs(_g90[0][1])) < 1e-9, \
    "flair: at rot 90 gain Y did not own the screen vertical"
_w3({"glow": "chromo-quake", "flair-gain-x": "0.5", "flair-gain-y": "2"})
app.touch = {}; app._snap = None
app._render_ctx()
_g0 = app.flair.shifts(0)
assert abs(abs(_g0[0][1]) - (2.0 / 0.5) * abs(_g0[0][0])) < 1e-9, \
    "flair: at rot 0 the gains did not own their screen axes"
_w3({"glow": "chromo-quake"})
app.touch = {}; app._snap = None
app._render_ctx()
app.flair.reset()
assert app.flair.gain_x == 1.0 and app.flair.gain_y == _YGAIN, \
    "flair: the words' removal did not restore the canonical gains"
print("  %-40s OK" % "flair: the gain steppers own their axes")
# his portrait FOUR-WAY (the operator, 2026-12-16, in portrait: 'a dip
# left produces down movement of keys. a dip right produces up movement
# of keys. a dip up produces left and down diagonal movement of keys
# should be up. a dip down produces up and right diagonal movement
# should be down.') - his OBSERVED directions all match the pre-fix law
# (the report doubles as its proof), and his should-be names the fix:
# the portrait law is the landscape law with the HORIZONTAL term
# negated - a left-dip (chip +y) reads LEFT, a top-dip (chip -x) reads
# UP, the vertical identical to the landscape
app.flair.reset()
app.flair.qx, app.flair.qy = 4.0, 2.0
_L = app.flair.shifts(0)
app.flair.sys_transform = 0
_P = app.flair.shifts(0)
app.flair.reset()
app.flair.qx, app.flair.qy = 0.0, -4.0
_L4 = app.flair.shifts(0)
assert _L4[0][0] < 0.0, "flair: a portrait left-dip must read LEFT (the 16-way: the corrected input frame swings it at qy<0)"
app.flair.reset()
app.flair.qx, app.flair.qy = -3.0, 0.0
_T4 = app.flair.shifts(0)
assert _T4[0][1] < 0.0, "flair: a portrait top-dip must read UP (his verdict)"
app.flair.sys_transform = 0
app.flair.reset()
print("  %-40s OK" % "flair: the portrait law is his four-way")
# B: ONE law, rotated per state (the operator's A+B+C round, 2026-12-16:
# 'the turning of the device from portrait to landscape is only 90
# degrees. ill follow what reads as 0 degrees as the natural base
# orientation.') - the base law L rides T=0 (portrait, the natural base:
# the panels are portrait-native, identity IS portrait); each state's
# row is L by the content rotation R(T).  Asserted relationally at a
# fixed diagonal feed: the four rows close the 90-degree orbit
app.flair.reset()
app.flair.qx, app.flair.qy = 4.0, 2.0
_rows = {}
for _t in (0, 90, 180, 270):
    app.flair.sys_transform = _t
    _rows[_t] = app.flair.shifts(0)[0]
app.flair.sys_transform = 0
app.flair.reset()
# the rows above are POST-application (the screen-frame gains and the
# injected flip-y multiply the y term by -1.35); divide that out to
# compare the MAP rows, where the rotations live
def _m(row):
    return (row[0] / -1.0, row[1] / -_YGAIN)   # divide out the injected signs
_t0, _t90, _t180, _t270 = (_m(_rows[0]), _m(_rows[90]), _m(_rows[180]), _m(_rows[270]))
assert abs(_t180[0] + _t0[0]) < 1e-9 and abs(_t180[1] + _t0[1]) < 1e-9, \
    "flair: T=180 must be the negated base row"
assert abs(_t270[0] - _t0[1]) < 1e-9 and abs(_t270[1] + _t0[0]) < 1e-9, \
    "flair: T=270 must be the base row rotated (l2, -l1)"
assert abs(_t90[0] + _t0[1]) < 1e-9 and abs(_t90[1] + _t0[0]) < 1e-9, \
    "flair: T=90 must be the base row MIRRORED (-l2, -l1) - his 16-way"
print("  %-40s OK" % "flair: one law, rotated per state")
# his 16-way four-state verdict (2026-12-16, all four system states, all
# four edges): solved against the chip swings each state's gestures
# produce - the injected flip-x default carries the every-state
# horizontal inversion, the CW row is the mirror, and every state reads
# toward the dip
for _t, _sw in {0:   {"top": (-1.0, 0.0), "left": (0.0, -1.0)},
                270: {"top": (0.0, 1.0),  "left": (-1.0, 0.0)},
                180: {"top": (1.0, 0.0),  "left": (0.0, 1.0)},
                90:  {"top": (0.0, 1.0),  "left": (1.0, 0.0)}}.items():
    app.flair.sys_transform = _t
    app.flair.reset()
    app.flair.qx, app.flair.qy = _sw["top"]
    _v = app.flair.shifts(0)[0]
    assert _v[0] == 0.0 and _v[1] < 0.0, f"flair: T={_t} a top-dip must read UP"
    app.flair.reset()
    app.flair.qx, app.flair.qy = _sw["left"]
    _v = app.flair.shifts(0)[0]
    assert _v[0] < 0.0 and _v[1] == 0.0, f"flair: T={_t} a left-dip must read LEFT"
app.flair.sys_transform = 0
app.flair.reset()
print("  %-40s OK" % "flair: the four states read toward the dip")
# the hit test follows the picture (the operator, 2026-12-15: 'typing is
# missing keystrokes alot!' while tilting - the visible glyphs ride up to
# `reach` px from their anchored hitboxes, so a tap aimed at the SHIFTED
# glyph missed the key): a touch at the glyph's VISIBLE position resolves
# the key the eye aims at, while the raw (uncorrected) geometry at the
# same point does not - proving the correction is load-bearing
if app.panel:
    app.close_panel()
app.mode, app.pack_id, app.lrt = "keys", None, None
app.flair.reset()
app.flair.qx, app.flair.qy = 6.0, 0.0
app.st.parallax = 100
_lx, _ly = _pass_shifts(app.flair, ns["ROT"])[1]
assert abs(_ly) > 2.0, "flair: the hit-follow pin needs a live shift"
_cells = [it for it in app.items() if it[0] == "key"
          and isinstance(it[2], str) and len(it[2]) == 1]
_K = _cells[len(_cells) // 2]
_kx, _ky, _kw, _kh = _K[3], _K[4], _K[5], _K[6]
_tapx = _kx + _kw / 2.0
# the glyph rides the shift: place the tap at the rim the shift CLEARS
# (the bottom rim when the shift runs down, the top rim when it runs up)
# so the corrected hit lands inside the key while the raw geometry at
# the same point falls past its edge
_tapy = (_ky + _kh - 2.0 + _ly) if _ly > 0 else (_ky + _ly + 1.0)
_raw = app.hit(*app.to_frame(_tapx, _tapy))
app.touch.clear()
app.t_begin("pin-follow", _tapx, _tapy)
_got = app.touch.get("pin-follow")
app.t_end("pin-follow")
app.st.parallax = 0
app.flair.reset()
assert _got is not None and _got[1] == _K[1], \
    "flair: a tap at the shifted glyph did not resolve its key"
assert not (_raw is not None and _raw[1] == _K[1]), \
    "flair: the raw geometry already hit the key - the pin proves nothing"
print("  %-40s OK" % "flair: the hit test follows the picture")
app.open_panel("appearance")
ids = {it[1][1] for it in app.panel_items(720.0, 474.0)}
assert "wand" in ids, "flair: the wand is not in the Appearance row"
app.open_panel("rotorelief")
app.flair_adv_show = True
ids = {it[1][1] for it in app.panel_items(720.0, 474.0)}
assert {"on", "adv", "demo", "fill+", "glyph+", "grain+",
        "reach+", "settle", "sleep", "glowride"} <= ids, \
    "flair: the rotorelief pane is missing controls"
app.flair_adv_show = False
app.close_panel()
print("  %-40s OK" % "flair: settings lane drives the flair")

print("STYLE PROBE OK")
