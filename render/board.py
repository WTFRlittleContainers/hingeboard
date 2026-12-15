"""The board pipeline (docs/render-layer.md 2): P0 backdrop -> P1 the
pressed-glow pre-scan -> P2 the item loop (zones, faces, strokes, label ink)
-> P3 flow-under-masks -> P4 overlays -> P5 dither x2.  Pure code motion from
App.draw at 185ffee: the statements are the original's in the original order,
the app reached only through the RenderContext."""
import math

import cairo

from . import flair as _flair
from . import flow, glow, icons, patterns, quake
from .quake import _quake_label_scale
from .support import CHROMO_ICE, CHROMO_ICE_DIM, glow_reach, mask_has, merge_rects, rrect


def _inter(a, b):
    """True when two (x, y, w, h) rects overlap (merge_rects' test)."""
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def _rot_rect(r, rot, W, H):
    """A frame-coordinate rect as a widget-coordinate rect (draw()'s
    translate/rotate pairs, inverted)."""
    x, y, w, h = r
    if rot == 90:
        return (W - y - h, x, h, w)
    if rot == 270:
        return (y, H - x - w, h, w)
    if rot == 180:
        return (W - x - w, H - y - h, w, h)
    return (x, y, w, h)


def _item_extents(items, pressed, st, glow_kinds):
    """Every item's PAINT extent (frame coords): the cell plus the halo
    margin, or the pressed glow's true reach for pressed glow kinds (see
    support.glow_reach - the radial stretches along X).  Every cairo op
    an item issues lands inside its extent."""
    out = []
    for it in items:
        kind, code, lab, x, y, iw, ih = it
        if it[:3] in pressed and kind in glow_kinds:
            dx, dy = glow_reach(iw, ih, st)
        else:
            dx = dy = 3.0                      # stroke 1.5 + the label halo
        out.append((x - dx, y - dy, iw + 2 * dx, ih + 2 * dy))
    return out


def _closure(exts, clip):
    """The patch region grown to the fixpoint of item extents: a straddling
    item joins (its translucent fills must not double-apply over surviving
    pixels), which may pull in its neighbours, until no extent overlaps.
    Opaque paints are idempotent; the closure exists for the translucent
    ones (osk_alpha fills, glow falloffs, partial-alpha gradients)."""
    region = list(clip)
    changed = True
    while changed:
        changed = False
        for ext in exts:
            if ext in region:
                continue
            if any(_inter(ext, r) for r in region):
                region.append(ext)
                changed = True
    return region


def render_board(ctx, cr, W, H, clip=None, layer=None):
    """clip=None paints the whole board exactly as the pre-R3 draw did.
    clip=[rects] (frame coords) is the R3 patch: the backdrop SOURCE-resets
    the closure region, and only units whose extents intersect it paint -
    a patch is byte-identical, inside the closure, to a full render.
    layer=None is the byte path (everything paints).  layer="ground"/
    "picture" is the R8 layer split: the ground (the ANCHORED pressed
    glow - 'stationry on ground inside the key stroke', the operator -
    plus the backdrop, bar, zones, rims, plain bases: the furniture and
    the keys' frames, at depth zero) and the picture (the inset fills,
    flows, labels, dither - everything that rides the flair's shift,
    one depth since the grain joined the fills) raster into separate
    transparent stores, and the caller composites them ground-then-
    picture: a tilt step costs two blits, not a raster, the rims and
    the pressed halo hold still while the fills slide beneath them,
    and the picture covers the rims per the operator's z-order.  At
    zero shift the layers never overlap (the inset fill sits past the
    rim's line), so the composite is byte-identical to the direct
    paint - pinned."""
    st = ctx.st
    pg = layer is None or layer == "ground"     # this call paints the ground
    pp = layer is None or layer == "picture"    # this call paints the picture
    gl = pg   # the pressed glow is GROUND (the operator: 'stationry on ground inside the key stroke')
    # the opt-in rotorelief flair: zero triples when off, and then NO
    # translate is applied anywhere below - the byte path verbatim.
    # The R8 LAYER calls paint UNSHIFTED - the composite owns the shift:
    # the layer content must not depend on the flair state at all.  The
    # double-shift defect (2026-12-15, the operator's eye: 'the blue
    # pressed key glow isnt stationary it mves with the keys') baked the
    # translate into the moving layers AND re-applied it at the composite,
    # rendering every moving element at 2x the tuned shift - the layered
    # path's equivalence promise, broken since its landing.
    fl = getattr(ctx, "flair", None)
    caps_s, label_s, over_s = _flair.pass_shifts(fl, ctx.rot)
    fl_on = (caps_s != (0.0, 0.0) or label_s != (0.0, 0.0)
             or over_s != (0.0, 0.0)) and layer is None
    if ctx.panel and not pg:
        return                            # the pane is ground-owned: the picture layer paints nothing
    if clip is not None:
        if ctx.panel:
            clip = None                   # the pane branch is pane-owned full-area
        elif not clip:
            return                        # an empty region paints nothing
    # R3: the closure precedes P0 - the reset region IS the closure, not
    # the raw damage: a straddling neighbour joins BEFORE anything paints,
    # so every repaint lands on reset pixels (its AA fringes included).
    if clip is not None:
        exts = _flair.inflate(_item_extents(ctx.items, ctx.pressed, st, ctx.glow_kinds),
                              fl, ctx.rot)
        clip = _closure(exts, clip)
        if not clip:
            return
    # 91: the composite knob's captured still replaces the flat black
    # backdrop - the glass the gradient and its blend modes act on
    # (the still's aspect matches the surface's: both are the window's
    # own rect, so the scale is uniform and the desktop continues at
    # exactly its own size).  The opacity knob is inert while the still
    # is the backdrop; without a capture it falls back to 90's rule:
    # TRUE black (the AMOLED pixels are off) at the default 100%.
    csurf = ctx.composite_surface
    if clip is None:
        if pg:
            if st.composite and csurf is not None:
                cw, chh = csurf.get_width(), csurf.get_height()
                cr.save()
                cr.scale(W / cw, H / chh)
                cr.set_source_surface(csurf, 0, 0)
                cr.paint()
                cr.restore()
            else:
                cr.set_source_rgba(0, 0, 0, st.osk_alpha); cr.paint()
        # the picture layer's full raster stays transparent: no backdrop
    else:
        # R3 patch: reset the closure to the fresh backdrop exactly -
        # SOURCE replaces (a translucent backdrop is not idempotent), and
        # the closure already contains every paint that may land inside.
        # The picture layer's reset is TRANSPARENT (its "backdrop" is
        # nothing - the ground carries the backdrop), so a regional
        # picture patch never leaves stale pixels behind.
        cr.save()
        cr.new_path()
        for r in clip:
            rx, ry, rw, rh = _rot_rect(r, ctx.rot, W, H)
            cr.rectangle(rx, ry, rw, rh)
        cr.clip()
        if layer == "picture":
            cr.set_source_rgba(0.0, 0.0, 0.0, 0.0)
            cr.set_operator(cairo.OPERATOR_SOURCE)
            cr.paint()
        elif st.composite and csurf is not None:
            cw, chh = csurf.get_width(), csurf.get_height()
            cr.save()
            cr.scale(W / cw, H / chh)
            cr.set_source_surface(csurf, 0, 0)
            cr.set_operator(cairo.OPERATOR_SOURCE)
            cr.paint()
            cr.restore()
        else:
            cr.set_source_rgba(0, 0, 0, st.osk_alpha)
            cr.set_operator(cairo.OPERATOR_SOURCE)
            cr.paint()
        cr.restore()
    cr.save()
    if ctx.rot == 90: cr.translate(W, 0); cr.rotate(math.pi / 2)
    elif ctx.rot == 270: cr.translate(0, H); cr.rotate(-math.pi / 2)
    elif ctx.rot == 180: cr.translate(W, H); cr.rotate(math.pi)
    if ctx.panel:                       # a modal panel (the old "are you sure" confirm)
        spec = ctx.panel_spec
        if "rows" in spec:               # the Appearance pane: its own neutral rendering
            ctx.panel_rows(cr, spec)
            cr.restore(); return
        w, h0 = ctx.frame_dims; top = h0 * (ctx.top_pad if ctx.mode == "keys" else 0.03)
        cr.set_source_rgb(0.92, 0.93, 0.95); cr.select_font_face("Sans"); cr.set_font_size(min(26, h0 * 0.07))
        msg = spec.get("title", ""); ext = cr.text_extents(msg)
        cr.move_to((w - ext.width) / 2 - ext.x_bearing, top + (h0 - top) * 0.30); cr.show_text(msg)
        for it in ctx.items:
            _, (pid, cid), lab, x, y, iw, ih = it
            ctl = next((c for c in spec["controls"] if c["id"] == cid), {})
            down = any(v[:3] == it[:3] for v in ctx.touch.values())
            rrect(cr, x, y, iw, ih, 12)
            if down: cr.set_source_rgb(0.25, 0.55, 0.95); cr.fill_preserve()
            cr.set_source_rgb(*((0.95, 0.55, 0.10) if ctl.get("accent") else (0.55, 0.57, 0.65)))
            cr.set_line_width(2); cr.stroke()
            cr.set_source_rgb(0.92, 0.93, 0.95); cr.set_font_size(min(24, ih * 0.35))
            ext = cr.text_extents(lab)
            cr.move_to(x + (iw - ext.width) / 2 - ext.x_bearing, y + (ih - ext.height) / 2 - ext.y_bearing); cr.show_text(lab)
        cr.restore(); return
    items = ctx.items
    pressed = ctx.pressed
    if clip is None:
        exts = _flair.inflate(_item_extents(items, pressed, st, ctx.glow_kinds),
                              fl, ctx.rot)
    if clip is not None:
        def hits(r, _region=clip):
            return any(_inter(r, c) for c in _region)
    else:
        hits = None
    fills = []                            # key-like cell rects: the fill mask occludes whole cells
    flows = []                           # deferred gradient faces: a mask names the layer (parity rules below)
    press_carve = []                      # merged per frame: the pressed cells + their bleed (the coarse-erosion carve below)
    # the pressed glow is GROUND (the operator, 2026-12-15: 'the blue
    # pressed should be stationry on ground inside the key stroke') - it
    # never moves, whatever the flair's shift: the halo sits inside the
    # stroke's frame while the fill slides beneath it.  The earlier
    # anchor attempt read as 'jarring' ONLY because the picture layer
    # carried the double-shift defect then - the glow sat still while
    # the fills rode at 2x; with the defect fixed, the anchored glow
    # detaches by exactly the tuned amplitude.
    for i, it in enumerate(items):
        kind, code, lab, x, y, iw, ih = it
        if kind in ("key", "pkey", "pbtn", "dir", "win"):
            fills.append((x, y, iw, ih))   # the fill mask occludes whole key cells, every theme
        if it[:3] in pressed and kind in ctx.glow_kinds:
            # ONE rect per pressed key, hugging the press: the face plus
            # its immediate seam ring - NOT the glow's full reach, which
            # at coarse grades carved a hard-edged clean rectangle deep
            # into the neighbours' faces and flickered with every press
            # (operator 2026-12-10: 'affects erosion in its range /
            # radius making for a jarring visual').  The dim tail of the
            # bleed tolerates the grain; the face and the bright seam
            # ring do not.
            if st.glow_power > 0:
                press_carve.append((x - 5, y - 5, iw + 10, ih + 10))
            else:
                press_carve.append((x, y, iw, ih))
            if gl and (hits is None or hits(exts[i])):
                glow.draw_glow(cr, x, y, iw, ih, kind, st)   # the GROUND halo: anchored inside the stroke's frame
    press_carve = merge_rects(press_carve)   # disjoint: two held keys' rings must not cancel
    overlays = []                      # labels/icons drawn under the dither; the font mask clips its layers out of their ink
    font_rects = []                    # the ink boxes the font mask protects (labels, chevrons)
    for i, it in enumerate(items):
        kind, code, lab, x, y, iw, ih = it
        down = it[:3] in pressed
        paint = hits is None or hits(exts[i])   # R3: a culled item contributes its collections only
        if kind == "pzone":                      # floating stick zone: hint ring, active under the thumb
            if paint and pg:
                cr.save(); cr.rectangle(x, y, iw, ih); cr.set_source_rgba(0, 0, 0, st.osk_alpha); cr.fill(); cr.restore()
                o = ctx.stick_origin.get(code)
                if o:
                    icons.draw_stick(cr, o[0] - o[2], o[1] - o[2], 2 * o[2], True, ctx.sticks.get(code), ctx.stick, st)
                else:
                    r = 0.42 * min(iw, ih)
                    cr.save(); cr.set_source_rgb(*(st.c_base_dim if st.chromo else (0.24, 0.25, 0.30))); cr.set_line_width(2)
                    cr.new_path(); cr.arc(x + iw / 2, y + ih / 2, r, 0, 2 * math.pi); cr.stroke()
                    if st.chromo:                      # the idle knob still reads as the red foreground layer
                        cr.new_path(); cr.arc(x + iw / 2, y + ih / 2, max(3.0, r * 0.42), 0, 2 * math.pi)
                        cr.set_source_rgb(*st.c_accent_dim); cr.fill()
                    cr.restore()
            continue
        if kind in ("stickzone", "pstick"):          # drawn only while a thumb holds it, centred under the thumb
            if paint and pg:
                cr.save(); cr.rectangle(x, y, iw, ih); cr.set_source_rgb(0, 0, 0); cr.fill(); cr.restore()
                if code == "ls":                         # a small dashed line in the middle: where the halves meet
                    cr.save(); cr.set_source_rgb(*(st.c_base_dim if st.chromo else (0.30, 0.31, 0.36))); cr.set_line_width(1.5); cr.set_dash([6, 8])
                    cr.move_to(x + iw, y + ih * 0.15); cr.line_to(x + iw, y + ih * 0.85); cr.stroke(); cr.restore()
                o = ctx.stick_origin.get(code)
                if o: icons.draw_stick(cr, o[0] - o[2], o[1] - o[2], 2 * o[2], True, ctx.sticks.get(code, (0.0, 0.0)), ctx.stick, st)
            continue
        if kind == "dpad":
            if paint and pg:
                cr.save(); cr.rectangle(x, y, iw, ih); cr.set_source_rgb(0, 0, 0); cr.fill(); cr.restore()
                icons.draw_dpad(cr, x, y, iw, ctx.dpad, st)
            continue
        on = (kind == "key" and (code in ctx.latched or (code == ctx.capslock_code and ctx.caps))) or \
             (kind == "bar" and code == "toggle")
        if kind in ("pkey", "pbtn") and ctx.lrt and (ctx.lrt.is_toggled(code) or ctx.lrt.is_mod_latched(code)):
            on = True                          # a latched mouse button / modifier keeps its edge lit
        # OUTLINE keys on a black background (request 2026-11-06: "can we make the keys only outlines so the bg is
        # also black?" - AMOLED: the inside stays off). Filled only while pressed / while the mic is active.
        # non-letter keys slightly dimmer than a-z (request 2026-11-06: "slightly dim the non-letter keys")
        dim = (kind == "key" and code != "mic" and code not in ctx.letters) or kind == "win"   # by key code: down arrow is "v"
        edge = (0.26, 0.27, 0.31) if dim else (0.38, 0.40, 0.46); fill = (0, 0, 0)
        if on: edge = (0.25, 0.55, 0.95)
        if kind == "pad" and code in ctx.pad_colors: edge = ctx.pad_colors[code]
        if down: fill = ctx.pad_colors.get(code, (0.25, 0.55, 0.95)) if kind == "pad" else (0.25, 0.55, 0.95)
        raised = st.raised and kind in ("key", "pkey", "pbtn", "dir", "win")
        raised_chromo = raised and st.raised == "chromo"
        mode_key = raised_chromo and kind == "key" and code in ctx.mode_keys
        if st.chromo and st.filled and not down and kind in ("key", "pkey", "pbtn", "dir", "win") and not raised:
            fill = st.c_base_dim if dim else st.c_base
        if st.chromo and kind != "pad":
            edge = st.c_base_dim if dim else st.c_base
            if on: edge = st.c_accent
            if raised_chromo and st.filled:
                # 97: the raised look's face fills obey the face-fill
                # knob like every other theme's - off means outline
                # (the pressed faces still paint: that is the press
                # feedback, not the fill)
                if mode_key:                   # popped out when inactive; depressed in the letter-pressed look while active
                    fill = st.c_base if (on or down) else st.c_accent
                    edge = st.c_base
                elif dim:                      # other non-letters: lower-value red face
                    fill = st.c_accent_dim if not down else st.c_base_dim
                else:                          # letters stay vibrant
                    fill = st.c_accent if not down else st.c_base
            elif raised and st.filled:
                fill = st.c_accent if not down else (st.c_base_dim if dim else st.c_base)
            elif down:
                fill = st.c_accent
        if lab in ("&", "\u2212", "+") and ctx.mode == "pad":   # the gamepad's sign buttons: just the sign
            if paint and pg:
                rrect(cr, x, y, iw, ih, 8); cr.set_source_rgb(0, 0, 0); cr.fill()
                if down:
                    rrect(cr, x, y, iw, ih, 8); cr.set_source_rgb(0.16, 0.17, 0.20); cr.fill()
                cr.set_source_rgb(0.92, 0.93, 0.95); cr.select_font_face("Sans", 0, 1); cr.set_font_size(ih * 0.5)
                ext = cr.text_extents(lab)
                cr.move_to(x + (iw - ext.width) / 2 - ext.x_bearing, y + (ih - ext.height) / 2 - ext.y_bearing)
                cr.show_text(lab)
            continue
        if kind == "bar":                            # the top bar: icons only, no outline; a soft grey while pressed
            if paint and pg:
                rrect(cr, x, y, iw, ih, 8); cr.set_source_rgba(0, 0, 0, st.osk_alpha); cr.fill()
                ds = ctx.dict_state if code == "mic" else None
                tp = code == "touchpad" and ctx.touchpad_on   # orange = trackpad, purple = positional
                tp_abs = tp and ctx.touchpad_abs
                hv = code == "hover" and ctx.hover
                bar_active = bool(down or ds or tp or hv)
                if bar_active:                              # mic: orange = loading the model, red = listening
                    rrect(cr, x, y, iw, ih, 8)
                    cr.set_source_rgb(*((0.85, 0.20, 0.18) if ds == "listening"
                                        else (0.55, 0.33, 0.85) if tp_abs
                                        else (0.95, 0.55, 0.10) if (ds or tp)
                                        else (0.25, 0.55, 0.95) if hv
                                        else (0.16, 0.17, 0.20))); cr.fill()
                icons.draw_icon(cr, x, y, iw, ih, {"lclick": "mouse-l", "rclick": "mouse", "exit": "phone", "mic": "mic",
                                                   "touchpad": "touchpad", "hover": "hover",
                                                   "enter": "enter", "swap": "swap", "flip": "flip",
                                                   "packenter": "grid",
                                                   "notouch": "lock" if ctx.notouch else "unlock",
                                                   "screens": "screens-tv" if ctx.screens_tv else "screens"}.get(
                    code, "pad" if ctx.mode == "keys" else "keys"), icons.bar_icon_color(bar_active, st), st)
            continue
        if kind == "rect":                           # Select / Start: icons only, like the rest of the top row
            if paint and pg:
                rrect(cr, x, y, iw, ih, 8); cr.set_source_rgba(0, 0, 0, st.osk_alpha); cr.fill()
                if down:
                    rrect(cr, x, y, iw, ih, 8); cr.set_source_rgb(0.16, 0.17, 0.20); cr.fill()
                icons.draw_icon(cr, x, y, iw, ih, "select" if code == ctx.btn_select_code else "start", None, st)
            continue
        mic = kind == "key" and code == "mic"
        if mic:                                      # orange = loading the model, red = listening
            ds = ctx.dict_state
            fill = (0.85, 0.20, 0.18) if ds == "listening" else (0.95, 0.55, 0.10) if ds == "loading" else fill
        def shape():
            if kind in ("pad", "dir", "pbtn"): cr.new_path(); cr.arc(x + iw / 2, y + ih / 2, iw / 2 - 1, 0, 2 * math.pi)
            else: rrect(cr, x + 0.75, y + 0.75, iw - 1.5, ih - 1.5, min(8, iw / 4, ih / 4))
        def fill_shape():                     # filled chromo: inset face, black ring before the outline
            if kind in ("pad", "dir", "pbtn"):
                cr.new_path(); cr.arc(x + iw / 2, y + ih / 2, max(2.0, iw / 2 - 4.0), 0, 2 * math.pi)
            else:
                rrect(cr, x + 4.0, y + 4.0, max(2.0, iw - 8), max(2.0, ih - 8),
                      max(2, min(8, iw / 4, ih / 4) - 2.5))
        # the fill's two z-classes (the operator's z-order, 2026-12-14
        # night: "the stroke outline of keys should be undeneath occluded
        # by fill"): the INSET picture fills - the filled chromo faces,
        # the flow/wave faces - ride the flair's depth and paint OVER the
        # anchored rim; the PLAIN full-cell bases (the outline themes'
        # black cells, the pads' circles) stay UNDER the rim exactly as
        # they always painted (they ARE the void inside the frame, not
        # the picture - reordering them would swallow the rim, caught by
        # the byte gate as 6 canonical mismatches).
        keyish = kind in ("key", "pkey", "pbtn", "dir", "win")
        inset = bool(fill) and keyish and (st.filled or (st.flow_on and not down))
        if fill and not inset:
            if paint and pg:
                shape()
                cr.set_source_rgb(*fill); cr.fill()
        if paint and pg:
            # the STROKE: the ground, painted before the inset picture;
            # under the flair the sliding fill's edge sweeps across the
            # fixed rim, the rim visible only where the fill retreats.
            # At zero shift the inset fill never overlaps the rim's line
            # - the canonical bytes are identical either order.
            shape(); cr.set_source_rgb(*edge); cr.set_line_width(1.5); cr.stroke()
        if fill and inset and pp:
            if fl_on:
                cr.save(); cr.translate(*caps_s)
            if (st.flow_on and kind in ("key", "pkey", "pbtn", "dir", "win")
                    and not down and not (mask_has(st.fill_mask, "gradient")
                                          or mask_has(st.font_mask, "gradient"))):
                # Type IV's gradient form: one biphasic Cornsweet-like unit
                # per face, its axis angle from st.flow_phase() - the
                # Gradient pane's joystick plus the orient mode's step
                # ('tide' phase-steps diagonally with the key's position,
                # the Rice wave's 30-degrees-per-cell approximation, so the
                # drift travels)
                if paint:
                    if st.grad_blend != "normal" and st.grad_blend not in flow._BLEND_MANUAL:
                        # a cairo-native blend composites the gradient OVER
                        # the flat base fill (3.7): the base must be down
                        # first.  The manual modes carry their own base.
                        fill_shape()
                        cr.set_source_rgb(*fill); cr.fill()
                    cr.save()
                    rrect(cr, x + 4.0, y + 4.0, max(2.0, iw - 8), max(2.0, ih - 8),
                          max(2, min(8, iw / 4, ih / 4) - 2.5))
                    cr.clip()
                    flow.paint_grad(cr, x + 4.0, y + 4.0, max(2.0, iw - 8), max(2.0, ih - 8),
                                    fill, st.flow_phase(x, y), st.grad_ox, st.grad_oy, st)
                    cr.restore()
            elif st.flow_on and kind in ("key", "pkey", "pbtn", "dir", "win") and not down:
                # a mask names the gradient layer: the face reverts to the
                # flat fill now, and the flow is deferred to masked_flow_paint()
                # (after the ink boxes are collected) - the parity rule: the
                # fill mask occludes cells MINUS ink (the gradient survives
                # only under the glyphs), the font mask owns the ink (flat
                # pads there), both remove it entirely
                flows.append((x + 4.0, y + 4.0, max(2.0, iw - 8), max(2.0, ih - 8),
                              fill, st.flow_phase(x, y)))
                if paint:
                    fill_shape()
                    cr.set_source_rgb(*fill); cr.fill()
            elif st.wave and st.filled and kind in ("key", "pkey", "pbtn", "dir", "win") and not down:
                # Type IV: the resting face is one sawtooth cycle; pressed
                # keys stay flat for unambiguous feedback
                if paint:
                    cr.save()
                    rrect(cr, x + 4.0, y + 4.0, max(2.0, iw - 8), max(2.0, ih - 8),
                          max(2, min(8, iw / 4, ih / 4) - 2.5))
                    cr.clip()
                    flow.paint_wave(cr, x + 4.0, y + 4.0, max(2.0, iw - 8), max(2.0, ih - 8), fill)
                    cr.restore()
            elif st.filled and kind in ("key", "pkey", "pbtn", "dir", "win"):
                if paint:
                    fill_shape()
                    cr.set_source_rgb(*fill); cr.fill()
            # the inset chain has no else: every inset case lands in one of
            # the branches above; the plain full-cell base painted before
            # the stroke instead
            if fl_on:
                cr.restore()
        if mic:
            if paint and pp:
                if fl_on:
                    cr.save(); cr.translate(*caps_s)   # the mic icon rides the face's fill
                icons.draw_icon(cr, x, y, iw, ih, "mic", None, st)
                if fl_on:
                    cr.restore()
            continue
        if kind == "bar" and code in ("toggle", "rclick"):
            if paint:
                icons.draw_icon(cr, x, y, iw, ih, "mouse" if code == "rclick" else "pad" if ctx.mode == "keys" else "keys",
                                icons.bar_icon_color(down, st), st)
            continue
        text = lab
        if kind == "key" and len(lab) == 1:
            up = ctx.caps != bool(ctx.latched & ctx.shift_codes)
            text = (lab.upper() if lab.isalpha() and up else ctx.shifted.get(lab, lab) if ctx.latched & ctx.shift_codes else lab)
        lc = ctx.pad_colors[code] if (kind == "pad" and code in ctx.pad_colors and not down) else \
             (0.62, 0.63, 0.66) if (dim and not down and not on) else (0.92, 0.93, 0.95)
        if st.chromo and kind != "pad":
            if raised_chromo:
                if mode_key:                   # bright red label while depressed/active; white when popped out
                    if on or down:
                        lc = st.c_accent if st.red_labels else CHROMO_ICE
                    else:
                        lc = (0.97, 0.98, 1.0)
                elif not down:
                    lc = (0.97, 0.98, 1.0)     # idle looks pressed: white label
                elif dim and not on:
                    lc = st.c_accent_dim if st.red_labels else CHROMO_ICE_DIM
                else:
                    lc = st.c_accent if st.red_labels else CHROMO_ICE
            elif raised:
                if not down:
                    lc = (0.97, 0.98, 1.0)          # idle looks pressed: white label on the red face
                elif dim and not on:
                    lc = st.c_accent_dim if st.red_labels else CHROMO_ICE_DIM
                else:
                    lc = st.c_accent if st.red_labels else CHROMO_ICE
            elif down:
                lc = (0.97, 0.98, 1.0)          # neutral label on the advancing red face
            elif dim and not on:
                lc = st.c_accent_dim if st.red_labels else CHROMO_ICE_DIM
            else:
                lc = st.c_accent if st.red_labels else CHROMO_ICE
        if kind == "key" and code in ctx.arrow_codes:
            if st.style == "chromo-quake":
                # 96: the arrows in the Quake console font too (the
                # operator: 'chromo-quake should use the quake font on
                # all keys. the arrows are chevrons fom the other
                # non-quake font') - CONCHARS carries no arrow glyphs,
                # so the console's own punctuation reads the
                # directions: < > ^ v
                gl = ctx.quake_arrows[code]
                qsc = _quake_label_scale(ih, iw, 1)
                qw, qh = 8 * qsc, 8 * qsc
                font_rects.append((x + (iw - qw) / 2 - 3, y + (ih - qh) / 2 - 3,
                                   qw + 6, qh + 6))
                overlays.append(("qfont", gl, x, y, iw, ih, lc))
                continue
            cs = min(iw, ih) * 0.62          # the chevron ink box the font mask protects
            font_rects.append((x + (iw - cs) / 2, y + (ih - cs) / 2, cs, cs))
            overlays.append(("icon", ctx.arrow_names[code],
                             x, y, iw, ih, lc))
            continue
        cr.select_font_face("Sans")
        size = min(ih * 0.42, 22 if len(text) <= 2 else 15)
        cr.set_font_size(size)
        if kind == "win":                            # window row: shorten the title to fit its button
            size = min(ih * 0.40, 13)
            cr.set_font_size(size)
            while text and cr.text_extents(text + "…").width > iw - 12: text = text[:-1]
            if text != lab: text = text + "…"
        ext = cr.text_extents(text)
        tx = x + (iw - ext.width) / 2 - ext.x_bearing
        ty = y + (ih - ext.height) / 2 - ext.y_bearing
        halo = st.filled and kind in ("key", "pkey", "pbtn", "dir", "win")
        if st.style == "chromo-quake" and text and all(32 <= ord(c) < 128 for c in text):
            # 94: the Quake console font - the ink box is the glyph
            # block, and the overlay blits the embedded glyphs
            qsc = _quake_label_scale(ih, iw, len(text))
            qw, qh = len(text) * 8 * qsc, 8 * qsc
            font_rects.append((x + (iw - qw) / 2 - 3, y + (ih - qh) / 2 - 3,
                               qw + 6, qh + 6))   # margin 3, the dither's floor
            overlays.append(("qfont", text, x, y, iw, ih, lc))
        else:
            font_rects.append((tx + ext.x_bearing - 3, ty + ext.y_bearing - 3,
                               ext.width + 6, ext.height + 6))   # ink + halo, margin 3: the floor below which the dither would cut the halo stroke (operator pick (b) 2026-12-10)
            overlays.append(("text", text, tx, ty, size, lc, halo))
    def draw_overlays():
        # overlays and font_rects are appended in lockstep (the arrow, quake
        # and text branches pair them); on any mismatch the pass paints all
        # - the fail-safe direction (over-painting identical content).
        paired = len(overlays) == len(font_rects)
        for idx, over in enumerate(overlays):
            if hits is not None and paired:
                fx, fy, fw, fh = font_rects[idx]
                if not hits((fx - 2.0, fy - 2.0, fw + 4.0, fh + 4.0)):
                    continue
            if over[0] == "icon":
                _, what, ox, oy, ow, oh, lc = over
                icons.draw_icon(cr, ox, oy, ow, oh, what, lc, st)
            elif over[0] == "qfont":
                # 94: chromo-quake's labels in the embedded console font
                _, text, ox, oy, ow, oh, lc = over
                quake.draw_label(cr, ox, oy, ow, oh, text)
            else:
                _, text, tx, ty, size, lc, halo = over
                cr.select_font_face("Sans"); cr.set_font_size(size)
                if halo:
                    cr.new_path(); cr.move_to(tx, ty); cr.text_path(text)
                    cr.set_source_rgb(0, 0, 0); cr.set_line_width(3.5); cr.stroke()
                cr.move_to(tx, ty); cr.set_source_rgb(*lc); cr.show_text(text)
    def dither_paint(scale, masked, font_masked, carve_pressed=False):
        """One tiled black-cell pass.  When this layer is masked (the fill
        mask's mode: off / noise / erosion / both) the pass is clipped out
        of every key-like cell MINUS the label/chevron ink - the font mask
        owns the ink, so a fill-masked layer still cuts the glyphs unless
        the font mask names it too (even-odd parity: masked adds the ink
        boxes back in, font_masked adds them once more to close them).
        The bar - its cells have no inset fill look - is clipped entirely,
        and its own opt-out (bar-theme plain) clips it for both layers
        regardless.  Noise and Erosion each paint once - their black cells
        union.  The coarse-erosion carve (request 2026-12-10: 'backlight
        glow and grabbed / pressed key should ignore erosion above 1.5'):
        at grades above 1.5 the erosion pass also clips out every pressed
        cell and the bleed it casts - the press feedback reads as a smooth
        backlight, not as a holed stencil.  Noise and the fine erosion
        grades (<= 1.5) still paint everywhere.  The carve is a SECOND
        clip stage, not another set of rects in the parity path above:
        composed in one even-odd path, a fill-masked cell and the carve
        would toggle each other back on; successive clips intersect, and
        the merged rects never overlap, so this stage is exact."""
        carve = carve_pressed and scale > 1.5 and press_carve
        clip_bar = not st.bar_theme or masked
        if hits is None and not clip_bar and not masked and not font_masked and not carve:
            cr.set_source(patterns.key_noise_pattern(scale))
            cr.paint()
        else:                           # even-odd: paint everywhere except the clean rects
            cr.save()
            cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
            cr.rectangle(-2 * W, -2 * H, 4 * W, 4 * H)
            if clip_bar:
                for it in items:
                    if it[0] == "bar":
                        cr.rectangle(it[3], it[4], it[5], it[6])
            if masked:
                for cx, cy, cw, ch in fills:
                    cr.rectangle(cx, cy, cw, ch)
                for fx, fy, fw, fh in font_rects:
                    cr.rectangle(fx, fy, fw, fh)   # carve the ink back out
            if font_masked:
                for fx, fy, fw, fh in font_rects:
                    cr.rectangle(fx, fy, fw, fh)
            cr.clip()
            if hits is not None:
                # R3: the closure, intersected in - the stencil is
                # idempotent outside, but there is no reason to raster it.
                # WINDING, not the surrounding even-odd: the closure's
                # rects OVERLAP by construction (they grew from
                # intersections), and under even-odd their pairwise
                # overlaps cancel out of the clip - holes in the stencil.
                cr.new_path()
                cr.set_fill_rule(cairo.FILL_RULE_WINDING)
                for r in clip:
                    cr.rectangle(*r)
                cr.clip()
                cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
            if carve:
                # the grabbed faces + their bleeds, as their own rule
                cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
                cr.new_path()
                cr.rectangle(-2 * W, -2 * H, 4 * W, 4 * H)
                for px, py, pw, ph in press_carve:
                    cr.rectangle(px, py, pw, ph)
                cr.clip()
            cr.set_source(patterns.key_noise_pattern(scale))
            cr.paint()
            cr.restore()

    def masked_flow_paint():
        """The gradient layer under the masks' parity rule, painted after
        the ink boxes are collected but still UNDER the labels.  The fill
        mask occludes cells MINUS ink - the flow survives only inside the
        ink boxes; the font mask owns the ink - flat pads there, so the
        flow paints the face MINUS the boxes; both name it: gone."""
        fm = mask_has(st.fill_mask, "gradient")
        om = mask_has(st.font_mask, "gradient")
        if fm and om:
            return                          # every region is claimed by a mask
        for fx, fy, fw, fh, base, phase in flows:
            if hits is not None and not hits((fx - 2.0, fy - 2.0, fw + 4.0, fh + 4.0)):
                continue
            cr.save()
            rrect(cr, fx, fy, fw, fh, max(2, min(8, fw / 4, fh / 4) - 2.5))
            cr.clip()
            if fm:                         # only the ink boxes keep the flow
                cr.new_path()
                for bx, by, bw, bh in font_rects:
                    cr.rectangle(bx, by, bw, bh)
                cr.clip()                  # successive clips intersect: face AND ink
            else:                          # flat pads in the ink boxes: face MINUS ink
                cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
                cr.new_path()
                cr.rectangle(fx, fy, fw, fh)
                for bx, by, bw, bh in font_rects:
                    cr.rectangle(bx, by, bw, bh)
                cr.clip()
            flow.paint_grad(cr, fx, fy, fw, fh, base, phase, st.grad_ox, st.grad_oy, st)
            cr.restore()

    active = st.noise or st.erosion
    if flows and pp:
        if fl_on:
            cr.save(); cr.translate(*caps_s)   # the flows decorate the faces: picture depth
        masked_flow_paint()        # under the labels; the masks carved their regions above
        if fl_on:
            cr.restore()
    if pp:
        if fl_on:
            cr.save(); cr.translate(*label_s)      # the labels ride with the picture
        draw_overlays()            # labels/chevrons under the dither; the font mask clips its layers out of their ink
        if fl_on:
            cr.restore()
    if active and pp:
        if st.noise:
            if fl_on:
                cr.save(); cr.translate(*over_s)   # the grain rides the picture
            dither_paint(st.noise, mask_has(st.fill_mask, "noise"), mask_has(st.font_mask, "noise"))
            if fl_on:
                cr.restore()
        if st.erosion:
            if fl_on:
                cr.save(); cr.translate(*over_s)
            dither_paint(st.erosion, mask_has(st.fill_mask, "erosion"), mask_has(st.font_mask, "erosion"), True)
            if fl_on:
                cr.restore()
    cr.restore()
