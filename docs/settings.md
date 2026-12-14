# Settings

Hingeboard's knobs are environment variables and one-word files (see the README's
Settings table). That is a developer interface: a user facing a theme they dislike
should not have to know that `~/.config/hingeboard/glow` is a file containing one
word. This branch (`feat/settings`) adds the settings UI itself — nested behind the
bar's far-right button, beside Switch/Cancel — and the live-reloadable style state
it needs underneath.

Scope from the queue: a Settings entry inside the Exit confirm panel; the first
pane handles themes; later panes expose flags and values for the underlying code
(noise/erosion, bar theme, font mask, and further customization).

## Where settings live today

Three owners already exist and none of them moves:

| Owner | Knobs | Read | Changed by |
|---|---|---|---|
| The app (`hingeboard`) | `glow`, `noise`, `erosion`, `bar-theme`, `font-mask` | once, at import | the settings panes (this feature) |
| The app, geometric | `TOP_PAD`, `GAP`, `HEIGHT`-derived fraction | at import | candidate pane, later phase |
| The supervisor (`hingeboard-smart.py`) | rotation, fraction, dock margin, layer | its own protocol (geometry file + SIGUSR2) | read-only in the UI, by decision below |
| Layout packs | per-app surfaces | live (SIGUSR1) | `hb-packs`, unchanged |

The two-lane convention stays: the `HINGEBOARD_*` environment wins, then a
one-word file in `~/.config/hingeboard/`. The file lane is the canonical store
because a dock pin launches the keyboard without a shell environment. The
settings UI **writes the files** and re-applies in-process; it never introduces a
third store.

## Prior art

| Project | Borrowed concept |
|---|---|
| gsettings/dconf schemas | declarative typed keys with a documented default |
| Squeekboard | file-driven customization, no in-app UI (what we have today) |
| AntiMicroX | a real settings dialog over profile files |
| Steam Input | in-app live configuration, per-game profiles, preview before commit |
| kanata | config file with live reload instead of a restart |

The opinionated parts: **tap applies immediately** (this fork's whole tuning
history was live A/B on the AMOLED; an Apply button is friction), and the pane
never needs a restart for anything the app itself owns.

## Decisions (settled)

1. **Entry point:** a third button on the Exit confirm panel — `Switch | Cancel | Settings` — not a new bar cell. The bar's six working buttons keep their width; the confirm is already a modal moment. The confirm keeps its 6 s auto-cancel; the Settings panel has **no timeout**.
2. **Theme tiles:** full-width previews rendered through the real palette rules, not color chips. Landed as a **carousel**: one full-width mini key row at a time (letter, non-letter, mode key, one pressed) with `<` `>` steppers — ten stacked rows do not fit the half-height landscape surface (654×245), and stepping applies immediately so the sample always shows the theme on show. Legibility on a 2.75× panel beats density.
3. **Apply semantics:** every control applies on tap, writes its one-word file, and re-applies in-process. When a `HINGEBOARD_*` env override is active the control shows an "env" badge and disables the write (the environment wins by design).
4. **Phasing:** the live style-state refactor is its own commit before any UI, as the reviewable boundary.

Non-goals: the UI does not write supervisor-owned geometry (rotation/height/margin are the session script's protocol); no raw-touch or `LATCH` toggles in the UI (WIP/debug lanes); the settings panels render in the confirm panel's neutral white-on-black, not the theme — a broken custom theme must never make the settings unreadable.

## The style state object

Phase 0 makes appearance mutable at runtime. All of it becomes one object:

    app.st.style        # preset name, e.g. "chromo"
    app.st.rgb          # the preset's foreground colour
    app.st.glow_noise   # grain (bands) vs smooth radial for the press glow
    app.st.chromo       # the chromo palette is active
    app.st.red_labels   # red vs pale-ice labels
    app.st.filled       # filled faces vs outlines
    app.st.raised       # False | "vibrant" | "chromo"
    app.st.noise        # Noise 0.1–1 / Erosion >1–8 / 0
    app.st.bar_theme     # the bar follows the theme (True) or stays plain
    app.st.font_mask     # labels drawn after the dither (clean font)

`Style.apply()` re-reads `glow_choice() / dither_choice(default) /
bar_theme_choice() / font_mask_choice()` — the same env-then-file order as
today. Assigning fields directly is the supported preview/probe seam: the
dither pattern cache is keyed by scale, so a changed value never reuses a stale
grain and a probe needs no cache fiddling. Before this change the values were
module globals read once at import; the headless probes drove them by rebinding
the module namespace, which is why the probes move into `tests/` with the app.

Default noise follows the settled rule unchanged: 0.6 on every chromo theme,
0 on every other theme, an explicit setting wins on any theme.

## Panes

Panels are a state of the app, not a new surface: `self.panel` replaces the old
`self.confirm`, and a panel is data in a module-level `PANELS` registry — a new
pane is an entry, not drawing code. Landed shape (Phase 1):

    PANELS["exit"] = {
        "title": "Switch to phone mode?",
        "controls": [ {"kind": "button", "id": "yes", "label": "Switch", "accent": True},
                      {"kind": "button", "id": "no", "label": "Cancel"} ],
        "bw": 0.34, "gap": 0.08,      # row fractions; the centred row lands on the old 0.12/0.54 x positions
        "timeout_s": 6,                # auto-cancel; absent = the panel stays open
    }

While a panel is open, `items()` returns only its controls, `draw()` renders it
in the neutral white-on-black (never the theme), and `release()` dispatches to
`panel_release(pid, cid)`. The exit confirm is the first registered panel,
byte-identical in geometry, colours, labels and its 6 s auto-cancel; a timeout
abandoned by a panel switch cannot close the next panel.

Control vocabulary: `button` (tap) is implemented; `toggle` (on/off),
`stepper` (−/+ over tested values) and `tile` (a rendered preview) arrive with
the Appearance pane. Steppers will join the bar's ghost-contact ownership
rules: only the touch sequence that pressed one may release it.

| Phase | Pane | Contents |
|---|---|---|
| 1 (landed) | framework | `PANELS` registry, `open_panel`/`close_panel`, the exit confirm byte-identical |
| 2 (landed) | Appearance | theme carousel (live mini-key preview, `chromo-raised` marked incomplete, **`chromo-wave`** — a novelty added 2026-12-10 before Phase 3, from the operator's Kitaoka reference: every resting filled face is one cycle of an optimized Fraser-Wilcox **Type IV** step ramp, black → dark → base → light, so the light-to-black junction repeats at each key's left edge and the board appears to wave off-centre), **`chromo-tide`** — the gradient form, added 2026-12-10 after measuring the classification chart itself with two vision models: Type IV is two flat plateaus joined by a smooth biphasic edge dipping *below* the dark plateau at the midline cusp (Craik–O'Brien–Cornsweet; the chart's profile traces are continuous curves, the staircase belongs to Type IIa), and the unit's axis phase-steps with key position after the Rice wave's 30°-per-cell rotation, so the drift travels as a wave), Noise stepper (off, 0.1→2 in 0.1 grades), Erosion stepper (off/0.5/1/1.5/2/2.5/3/4/5/6/8) — both independent free dither layers; bar-theme toggle; **font-mask and fill-mask as orthogonal 4-state knobs** (off/noise/erosion/both); every control writes its one-word file, re-applies through `Style.apply()`, and an env override badges that knob's text and blocks its write |
| 3 | Growth | keyboard feel (top pad, gap, repeat delay/rate, stick deadzone); bar editor (hide/reorder); theme files (`themes/*.json` discovered repo → `/usr/share` → `~/.config`, auto-listed); per-app pack bindings (writes pack `match` rules); effective-config dump (read-only) |
| 3.5 (initialized) | Gradient | the **Gradient pane** (Appearance → Gradient, request 2026-12-10: "nesting the gradient knobs specifically inside the settings menu under 'gradient'", a fresh `feat/gradient-engine` branch): the root pane's theme-elements preview on top, every knob under it — the **rotate joystick** (drag = the gradient axis's angle around its origin, live, `grad-angle` written on release; a dead centre keeps the angle), the **origin joystick** (drag = the gradient centre's 2D offset within the face, face-relative ±0.5, `grad-origin`; a centre tap recentres), and the **Orient** toggle cycling `tide` / `horizontal` / `vertical` (`grad-orient`; tide = chromo-tide's diagonal phase step, the mode named after the theme; horizontal and vertical are independent clean starts — entering either zeroes the angle and origin so they begin exactly horizontal / vertical). Defaults reproduce the landed theme byte-identically; env overrides badge and block like every other knob |
| 3.6 (landed) | Layer masks | **gradient joined the masks as a layer set** (the §72 proposal, option B, approved 2026-12-10): `font-mask`/`fill-mask` hold a comma list of layer names (`noise,erosion,gradient`), the legacy 4-state words map onto the same sets; the **Appearance mask row is per-layer chips** (Font:/Fill: × Noise/Eros/Grad, one tap flips one layer — a fourth layer adds a chip, not cycle stops); the gradient layer's semantics: font-masked → flat base-fill pads in the ink boxes (the legibility rescue), fill-masked → the flow survives only under the glyphs (the parity rule), both → gone; the bar needed no new rule (the gradient never paints there); the ink box hugs the glyph at a **3 px halo margin** — the floor below which the dither would cut the halo stroke (operator pick (b), 2026-12-10, softening the fill-masked square). Both panes gained **Revert** (each pane's `undo` knob list is snapshotted at open; restore + stay open — the lightweight cancel; Done still closes with auto-accept) and the Gradient pane gained **Back** (returns to Appearance with edits kept) |
| 3.7 (blending landed) | Effect blending | **the gradient layer's blend over its base** (request 2026-12-10: "blending/color phase… start with blending only first", gradient-first — the operator asked whether HSV should come first; blending-first chosen because the compositing pipeline is the foundation HSV then transforms, and the dither layers are black-cell stencils where blend modes have no meaning yet): the Gradient pane's **Blend** toggle cycles the eight modes `normal` → `multiply` → `overlay` → `screen` → `hue` → `hsl` → `hardmix` → `pinlight` (`grad-blend` + `HINGEBOARD_GRAD_BLEND`); `normal` replaces the base fill (byte-identical); the cairo-native modes paint the flat base first and composite over it; **hue** = `HSL_HUE` (flattens to the base's luminosity over this base), **hsl** = `HSL_LUMINOSITY` (the gradient's lightness in the theme's hue — the illusion-relevant transfer; a one-word swap if `HSL_COLOR` was meant); **hardmix/pinlight** have no cairo operator and run per-pixel on a scratch pair; the masked path and the pane preview honor every mode; Revert covers it. Beside Blend, the **Flip** toggle (`grad-flip`, request: "invert / flip gradient, not a blend mode") mirrors every unit — the axis +180, the ramp's polarity reverses, the origin offset rides with the mirror; and the **Invert** toggle (`grad-invert`, request: "color inversion outside of blend mode") complements the gradient's own colours — every stop its per-channel complement, the blue tide turning amber/yellow while the base fill stays. Three independent switches (geometry mirror, colour complement, compositing); defaults byte-identical; the pane's `undo` list covers all six gradient knobs. The pane's **preview** renders the engine's own faces — a letter, a dim key, a mode key, and a wide space-like face — each exactly as the board paints it, with the mask parity at the preview's own ink boxes; no pressed cell and no dither (request 2026-12-10: "the preview row does not show all elements as they will display. only the first square with q previews. gradient settings should only ever show the gradient and what it affects") |
| 3.8 | Effect color | the operator's tentative HSV/RGB/Lab adjustments — a color transform on the gradient's stops (`wave_flow_stops`), landing on the same knob/undo/env scaffolding once blending is judged live |
| 3.9 (landed) | Pressed-glow knobs | **the pressed-key backlight's intensity and size** (request 2026-12-10: "lets expose the backlight glow around pressed keys to settings. the user should be able to control intensity and size"): two steppers on the Appearance pane — **Glow** (`glow-power`, `HINGEBOARD_GLOW_POWER`, ladder 0/0.2–2.0 in 0.1; 0 writes the explicit word `off` and `draw_glow` returns early — the bleed vanishes) and **Size** (`glow-size`, `HINGEBOARD_GLOW_SIZE`, 0.5–2.5 in 0.25; no off state — a zero-size bleed is power's business). Both are multipliers on the two glow presets' constants (the smooth radial's 0.62/0.38 alphas and 0.75·half/2.1·half radii; the grain bands' 0.11 coefficient and 1.05·half dmax), so 1.0/1.0 reproduces the landed look byte-identically; the alphas clamp at 1.0. The pane keeps its five-row budget: Noise and Erosion share one paired row, Glow and Size the next. The Appearance preview draws the pressed cell's bleed (clipped to the sample box, the board's glows-first order) so both steppers read live; Revert covers both files. **The coarse-erosion carve** (request 2026-12-10: "backlight glow and grabbed / pressed key should ignore erosion above 1.5"): at grades above 1.5 the erosion pass clips out every pressed key — **hugging the press: the face plus a 5 px seam ring** (follow-up 2026-12-10: "i have erosion set to 5 but even at 2 when the backlight has erosion masked it affects erosion in its range / radius making for a jarring visual" — the first cut followed the glow's full reach and read as a hard-edged clean rectangle reaching into the neighbours' faces; the dim tail of the bleed tolerates the grain) — one merged rect per press (`merge_rects`, so two held keys' rings never toggle an overlap back on), applied as a SECOND clip stage separate from the mask parity path so a fill-masked cell and the carve cannot cancel each other. Noise and the fine grades (≤ 1.5) still paint everywhere; the Appearance preview mirrors the carve |
| 4 | Docs/README | README Settings section rewritten around the UI once the panes land (this file and `tests/test_panels.py` already exist) |

Theme `chromo-raised` is marked incomplete in the README; it appears with the
same mark in the pane.

**3.10 — per-theme pins** (request 2026-12-11: "since there is statefulness across themes users
need a way to pin settings per theme that they dont want to change with statefulness across themes"):
the knobs live in one shared `~/.config/hingeboard/` word per name, so switching themes carried
every prior edit along. A **long press (≥ 0.55 s)** on a settings control now snapshots that knob's
live value into `~/.config/hingeboard/pins/<theme>/<knob>` first — the pane's own writes route
there while the pin stands (`write_word` and every read go through `knob_word_path`), so the knob
stops following the shared state; a second long press unpins (the file unlinks, the shared state
returns). Thirteen knobs are pinnable (`PINNABLE`: noise, erosion, glow-power, glow-size,
bar-theme, font-mask, fill-mask, grad-orient, grad-angle, grad-origin, grad-blend, grad-flip,
grad-invert). **The legend glyph**: a pushpin drawn top-left of both panes, lit when at least one
knob is pinned for the active theme — the blue stroke/label colouration every pinned control
wears (settings UI and the nested Gradient menu only, never the keyboard itself; the blue is the
RGB pin blue (0.30, 0.83, 1.00) on the white pane background). A long press on the legend flips
the **whole theme** in or out of the shared state: on, it snapshots every knob (the `ALL` marker
plus one file each); off, it removes them all at once. Under `ALL` a long press on a single control
refreshes that knob's snapshot (it never orphans the theme into a half state). **The joysticks**
pin by tap on their own pin glyphs beside the sticks (a hold on a drag control is ambiguous) —
`rotate-pin` pins `grad-angle`, `origin-pin` pins `grad-origin`; the stick's ring and nub wear the
pin blue while it stands, the env-override orange still outranks it. **The gradient switch**: the
Orient cycle gained a fourth stop, `off` — `Style.flow_on` gates every flow paint site, and themes
that never had the flow (`chromo`, `chromo-ice`, the filled and raised variants) start `off`,
rendering exactly as they always did, while chromo-tide/chromo-key/chromo-red/chromo-wave keep
their flow. Every theme can now switch gradients on and off; the probe and the byte-identity
renderer own `flow_on` explicitly, and the chromo-tide evidence renders unchanged.

**3.10a — the §85 polarity flip** (request 2026-12-11: "i think the default should be pinned for all
existing themes. a user must unpin to change the theme seperately"): pinned is now the DEFAULT.
Every theme holds its own values — an edit on one theme writes that theme's pin and never propagates;
the shared one-word files become a pool a knob only follows after the user opts it out. A long press
on a control **opts the knob out** (the `pins/<theme>/shared/<knob>` marker; a second press re-pins
with a live snapshot, so the look never jumps); the legend's long press opts the **whole theme** out
(the `SHARED` marker — per-knob pin files still pull single knobs back out from under it). The
**migration** (`pin_migrate`, idempotent, runs at apply): every existing theme's missing pin files
were materialised with the value it showed on flip day — its existing pin, else the shared word,
else the theme's own default (only noise 0.6-on-chromo and grad-orient tide-on-flow are
theme-dependent) — so the flip changed nothing on screen and froze everything per theme. Revert's
"restore to absent" became "restore to the pre-open word" (the migration materialises defaults the
moment a stepper removes its file); env overrides still outrank every file; the legacy §84 `ALL`
marker is ignored on read and cleared on the next legend hold. One latent §84 bug surfaced on the
way: the joystick rings' pinned colouring looked up `PIN_KNOBS["rotate"]` (which does not exist — the
map keys on the pin-glyph cids), so the rings were never blue; the draw now maps the stick cids to
their knobs directly.

**3.10b — the §86 colouration** (request 2026-12-11: "yes pinned shouldnt be blue. it should be grey
then unpinned is the default white of interface"): with pinned as the resting state, blue-at-rest was
noise, so the marking moved to the rare state. A **pinned** control renders exactly the pane's
normal look — the grey stroke (0.55, 0.57, 0.65), the neutral label, no coloration anywhere. An
**opted-out** control is marked by its stroke alone rendering the **interface white** (0.92, 0.93,
0.95); the value labels carry no marking. The legend glyph is **not drawn at all** while every knob
is pinned, and appears (in the same white) only when at least one knob is unpinned — it denotes what
the white means, exactly as the §84 spec tied its appearance to the existence of a marking. The
joystick rings follow: grey at rest, white when that stick's knob is opted out (the env orange still
outranks white); the pin glyphs beside the sticks stay always-drawn, dim grey while pinned, white
while opted out. `PIN_BLUE` no longer paints anything (kept defined as §84/§85 history).

**3.10c — §87: a pin is its file, and the factory state is unpinned** (request 2026-12-11: "grey
should be darker and the pin glyph should appear. white for unpinned, and orange for value changed
from pinned 'defaults' that are stateful across our default shipped themes. new configs should ship
with our default values and begin unpinned from there"): `knob_pinned` is now literally the pin
file's existence (no more default-pinned routing), so the gesture works identically in a
materialised world — where the hold opts the knob out — and in a fresh one, where it pins. A fresh
config writes only the `INIT` marker: every knob unpinned at the shared defaults, settings stateful
across themes, pinning opt-in. Pre-§87 configs (a pins root or any shared knob word) are carried
into the pinned world once, materialising every theme's missing pins at the values it showed — the
operator's pins stand untouched. The **three-state marking**: unpinned = the interface white stroke;
pinned at the theme's shipped default (`knob_live_word == knob_default_word`) = a darker grey
(0.38, 0.40, 0.46); pinned and changed from that default = orange. The old toggle on-orange is
subsumed — a toggle away from its default IS the change the orange marks — and plain buttons keep
the neutral grey/accent. The **legend is always drawn** now (white when at least one knob is
unpinned, dim grey otherwise); the joystick rings carry the same three states, and the theme-level
legend hold gained a third branch: a fresh theme (no pin files) pins whole, a pinned one opts out
whole, a shared one pins back in with a full snapshot.

**3.10d — §88: the theme modes replace the pins; the mask chips read truly** (request
2026-12-11: "for pinned mode (themes and their settings saved on disk (the canonical ones we
ship)... the grey should be darker and the text, fonts, buttons and glyphs all should follow this
grey color in this mode only. the pin glyph for this grey mode should instead be a file icon /
glyph..."): §84-87's per-knob/per-theme pin system is REPLACED by two global modes cycled by a TAP
on a **file glyph** (a document outline, both panes). **Saved mode** renders the canonical settings
on disk — one global `saved/` store, so all themes follow one another (parity) — with the ENTIRE
pane in the darker grey (0.38, 0.40, 0.46), accent included; an edit there lands in a module-level
**dirty buffer** (that knob's control AND value label turn orange) and writes nothing until a
**double tap then a hold** on the glyph saves the buffer into the store — the buffer survives the
double tap's own mode cycles (tap, tap cycles twice = net zero), so the save lands exactly what was
edited; a solitary tap cycles away with the buffer intact. **Live mode** is the shared pool as the
panes always wrote it: all-white, edits at once and stateful, the actively-set toggles stroked the
§84 blue (0.30, 0.83, 1.00), no orange. `write_word` routes per mode; the theme selector always
writes the shared `glow` file directly (it is not a knob). The **mask chips' polarity is the
inversion fix**: a chip is ON when its layer still PAINTS that element (lit = present), not when
the mask protects it — the labels finally read as they act. The joystick pin glyphs are gone (the
mode system owns routing); the sticks carry the mode ink with a dirty-orange ring. The Gradient
pane's preview no longer paints the flow when the theme's gradient is off. A pre-§88 config's
shared words seed the saved store once, so the saved mode opens on the operator's tuned look.

**3.10e — §89: per-theme saved stores; the root preview shows the flow** (the operator's picks
1a/2a/3a/4a, 2026-12-11): §88's single global saved store became **per-theme** —
`saved/<theme>/<knob>` — so a saved-mode edit and its double-tap-hold save target ONLY the theme
being adjusted; other themes keep their own stores, and LIVE mode stays the shared pool (an edit
there propagates across all themes, as the operator expects). The dirty buffer is nested
per theme (`DIRTY[theme][knob]`), and the save gesture writes just the active theme's buffer. Each
theme's store was seeded from the operator's tuned look (4a — no theme jumps; the operator's real
config seeded noise 0.3 into every theme's own store). The orange file icon stays (3a — unsaved
edits present). The **root Appearance preview now paints the flow on every resting face** when the
gradient is active (2a — board-faithful: the mask parity at the preview's own ink boxes, the
blend's base, the pressed cell flat; previously only the single letter cell showed it), so the
user can see a gradient is active without entering the Gradient pane. On app close, unsaved
saved-mode edits are discarded (the buffer is memory-only, per the "nothing written to disk"
spec — a spill-to-disk-on-exit remains a one-round option).

**3.10f — §90: B+C+D — the gradient without a fill, the fill as a knob, the glass** (the
operator's picks, 2026-12-12: "can we have b and c? i want the most flexibilty this way i can
get the glass look with the added OSK opacity knob (I want this knob). i would like to return
to chromo (outline only themes easily and not lose that look.)").  The diagnosis first: the board's
flow branches gated on `st.filled`, so outline chromo and the whole white family never painted
their gradients even when switched on — while the Appearance preview did (the §89 preview was the
dishonest half; the operator caught it: "i see a gradient painted in the appearance pane (live
mode) yet nothing appears on the board").  The landed model is deliberately ORTHOGONAL — no knob
implied by another:
- **B — the gradient needs no fill permission**: the `st.filled` gate is gone from both flow
  branches; outline chromo and the white family paint their gradient faces (anchored on black)
  whenever the flow is on.  Evidence: flow-vs-flat diffs 17,869 px (outline chromo) and 26,302 px
  (white); the filled themes' renders byte-identical.
- **C — the chromo face fill is a knob** (`face-fill`, env `HINGEBOARD_FACE_FILL`): `on` gains the
  filled look, `off` drops a filled theme to outline, an ABSENT word is the theme's canonical state
  — "the outline look is one tap away and never lost".  Orthoginality gives four looks per chromo
  theme: outline / outline+gradient / filled / filled+gradient.  Inert on the non-chromo themes
  (the pane's Face toggle reads n/a there).  Evidence: face on-vs-off 31,919 px.
- **D — the OSK backdrop's alpha is a knob** (`opacity`, env `HINGEBOARD_OPACITY`): 10–100 step 10,
  100 the opaque default; the backdrop and the zone/bar/select pads carry `st.osk_alpha`, the
  theme's own ink stays opaque.  Evidence: the top strip's alpha byte 128 at 50%.
- The pane gained a flexibility row (Face toggle + Opacity stepper); the interactive rows all hold
  the 30px floor (title 0.15, preview 0.24, steppers 0.15/0.15, the new row 0.15, masks 0.16 — the
  dither test's strip re-banded to the smaller sample).
- **PARKED** (the operator: "i also want to consider the full compositing option park that as a
  note"): full backdrop compositing — screencopy (wlr-screencopy, exposed by niri) the region under
  the OSK at open/geometry-change while the OSK is hidden, own those pixels, and run the gradient
  and its blend modes over them like any fill.  A cached still, not live video (per-frame capture is
  too heavy for this software-rendered DSI panel); the capture-while-shown self-occlusion and the
  AMOLED battery cost of a lit backdrop are the open questions.  A translucent gradient wash over
  the knob's glass (no capture, blend modes limited to our own surface) rides free on D today.

  **3.10g — §91: the OSK compositing lands** (2026-12-12, the branch `feat/osk-compositing`; the
  operator: "checkout new branch after you commit these changes.  this will be for the OSK
  compositing. then do the work").  The parked option, built: a **captured desktop still** as the
  OSK's backdrop, so the gradient and its blend modes act on the wallpaper's own pixels —
  "could it derive a sort of fill from outside the osk and apply the gradient effect and its blend
  modes to whats behind (wallpaper, windows etc.)".
  - **The knob** (`composite`, env `HINGEBOARD_COMPOSITE`, the Appearance pane's Composite toggle in
    the flexibility row): off by default, so nothing changes for anyone who never touches it.
  - **The capture** (`capture_composite_backdrop`, at startup BEFORE `app.run([])` maps the window):
    `grim -o <output>` photographs the keyboard's output while the OSK is still unmapped — the shot
    has no keyboard in it — then `crop_composite` crops the window's own rect from the geometry file
    (`hingeboard.geometry`: the top `height`-fraction of the displayed output at full width; grim
    applies the transform, so the crop math is orientation-free) into
    `~/.cache/hingeboard/composite.png`.  A still, not live video — refreshed at every launch that
    wants it (`composite_wanted`: the env, the live pool's word, or any theme's saved store), so the
    capture only pays its cost when something will use it.  Calibrated live: DSI-1 is 1350×1800
    physical, scale 2.5, transform 270° — grim's PNG comes out 1800×1350 in DISPLAY orientation, and
    the keyboard's rect is the top 1185 rows (474 logical × 2.5; the dock keeps the strip below,
    confirmed by the black-slab scan of a live capture).
  - **The paint**: the still replaces the flat black backdrop, scaled uniformly (the still's aspect
    is the window's own, so the desktop continues at exactly its own size); the flow faces and the
    fills then composite over it with the blend modes acting on the captured pixels.  The opacity
    knob is inert while the still is the backdrop; without a still the toggle reads "(no capture)"
    and the backdrop falls back to flat black.
  - Mid-session enablement reads honestly: the toggle writes the word and shows "(no capture)"
    until the next launch's clean shot (a running OSK would photograph itself).
  - **Tests**: 48 OK (+2: the crop keeps the top `frac` rows on a synthetic striped PNG; the backdrop
    paints the still, the opacity knob rests, and the honest label).  The expected still bytes are
    (204, 25, 25) — cairo stores 0.1 as 25, not 26; the scaled paint antialiases, so the pins count
    a tight band.  `shutil` needed its own import inside the crop test.

**3.10h — §92: the Colors pane (the HSV offsets) and the Appearance crop fix**
(2026-12-12, the branch `feat/hsv-palette`; the operator: "checkout latest to do the work on HSV
implementation. fix appearance layout it gets cropped").  Two things, one round:
- **The crop, diagnosed**: `panel_items` stacks fractional rows PLUS 0.012-per-row gaps PLUS a
  0.015 start offset — the six-row appearance pane summed 1.00 and its masks row fell off the
  bottom of the surface.  The fix is **shrink-only normalisation**: a pane whose stack fits keeps
  its exact geometry (the gradient pane and the exit confirm are untouched, byte-identical), one
  that overflows has its row heights scaled until rows + gaps + start exactly fill the body.
  The rebuilt layout checker (the scratch prune took the original) now asserts the stack fits AND
  the per-control floors — it caught the portrait grazes ('Appearance' 73px into 71px of text
  room, 'Font:' 30 into 29) fixed by widening the title to 0.20 and the mask labels to 0.11.
- **The HSV implementation** (`hue`/`sat`/`val`, the Colors pane opened from the Appearance
  title row's new Colors button): the palette as HSV offsets — `hsv_shift` returns the theme's
  own colours VERBATIM at zero offsets (no float drift on an untouched theme), hue wraps the
  wheel (−180..180 step 15), sat clamps (−100..100 step 10), val scales multiplicatively.  The
  shift carries the whole chromo palette (`c_base`, `c_base_dim`, `c_accent`, `c_accent_dim`)
  and the pressed-key backlight (`rgb`) follows.  Zero REMOVES the word — the canonical palette
  is the absent-word default; Revert restores the pane-entry snapshot.  The pane mirrors the
  Gradient pane's shape (title + the theme-elements preview, which shows the shifted palette
  live, + three stepper rows).  Evidence: hue +180 rotates the tide's palette hue 0.657 → 0.157
  and diffs 48,741 px; sat −100 greys it; the canonical sha returns on word removal.
- **Tests**: 50 OK (+2: the palette shift with the verbatim-zero and canonical-restore asserts;
  the Colors pane's routing, hue's wrap at 180 → −165, sat's clamp, Revert, back).  The
  appearance-bound `release()` helper is pane-hardcoded — the in-pane calls go through
  `panel_release("hsv", …)` directly.
- **Byte-identity**, checked two-tree (the pruned `gradient-render.py` rebuilt as a driver that
  renders every canonical theme in BOTH the last commit's tree and the working tree): all **16
  canonical themes byte-identical**.

**3.10j — §94: `chromo-quake`** (2026-12-13; the operator: "copy chromo-raised incomplete and
shift the colors as faithful as you can to quake menu coloration. you can reference pak0.pak
pak1.pak i have that installed as well as ironwail. name the new theme chromo-quake", then
"use argon for vision if needed. also use quake font. only for this theme").
- **The copy**: `GLOW_PRESETS["chromo-quake"]` is chromo-raised verbatim — raised mode-keys,
  filled faces, red-labels routing, noise-on, wave off — with the glow carrying the QUAKE rose.
- **The colors, measured from the operator's own `~/Games/quake/id1/pak0.pak`**: the accent is
  **(159, 91, 83)**, the rose-brown dominating `gfx/mainmenu.lmp` (19,760 px — the menu-item
  lettering backdrop and the `menudot*` cursors); the base/dim are `gfx/qplaque.lmp`'s menu-slab
  browns **(47, 35, 19)** / **(31, 23, 11)**; the accent-dim is the logo lettering's own mid
  brown **(115, 55, 35)**.  Every constant is a lump's measured dominant colour, verified
  in-render (22,652 rose px on the raised faces).
- **The Quake font, only for this theme**: `gfx.wad`'s `CONCHARS` + `palette.lmp`, extracted and
  embedded (~9 KB base64 — no runtime dependency on the game files).  The classic console
  lettering is **neutral gray/silver** — (123,123,123)/(107,107,107) strokes — each glyph
  carrying its baked **(31,31,31)** drop shadow; the labels blit nearest-filtered at integer
  scale on the board and in both previews, and no halo pad rides under them.  Pinned: 999 silver
  + 1,633 shadow px on chromo-quake; chromo-raised's own ambient greys stay under 150.
- **Three extraction bugs, caught by the argon vision pass** (the gemini-4-argon subagent the
  operator asked for, reviewing the extracted art and the render): (1) the WAD2 directory read
  used `disksize` as the lump offset — the first embedded blob was noise; (2) the lump is ONE
  row-major 128×128 image, not 256 sequential 64-byte blocks; (3) after the CPU writes the
  sheet's bytes, `surf.mark_dirty()` is required — without it cairo serves its empty creation
  snapshot as the pattern source and the labels blit nothing.  The subagent's verdict on the
  theme itself: "reads unmistakably as Quake-menu colored — every structural hue is an exact
  Quake palette entry, byte-for-byte."  Its other readings folded in: the raised structure
  intentionally paints the rose as FACES (the chromo-raised copy's nature), and the OSK's
  true-black surround is the AMOLED backdrop by design, not palette drift.

**3.10k — §96: dirty means differs from the written store; the quake arrows join the font**
(2026-12-13; the operator: "the orange coloration that appears to denote a change fires on all
noise erosion and gradient buttons again. also, when the default value for the theme is returned
to (The one in the written file) it still displays orange it should not. that non orange
coloration denotes the default value. check this across all settings.  oh and chromo-quake should
use the quake font on all keys. the arrows are chevrons fom the other non-quake font").
Both orange reports were one root: **the dirty buffer never pruned.**  Every knob ever touched
stayed in the buffer — so a saved-mode session of experimenting lit the whole group at once, and
stepping a value back to the store's written word kept it orange.  The fix is a store comparison
at every write (`saved_store_word`, the buffer-ignoring read of the theme's saved file):
- `write_word` in saved mode: the value equals the store's word → the buffer entry is dropped
  (back at the written default, not a change); differs → dirty.  **Only genuinely changed knobs
  light.**
- `remove_word` in saved mode: a removal against a stored word is a pending change (the buffer
  keeps a `""` marker); with no stored word it is canonical and the buffer entry drops.
- The double-tap-hold save writes `""` entries as the REMOVAL itself (the store file is
  unlinked), so an off that was a real change saves as off.
- Verified end to end: one edit lights only its own control (noise 122 orange px, erosion 0);
  returned to the store, 0 orange px anywhere; the removal-save deletes the stored word.
**The arrows:** CONCHARS carries no arrow glyphs, so the console's own punctuation reads the
directions — `<`, `>`, `^`, `v` — blitted for the four arrow keys on chromo-quake only (every
other theme keeps its chevrons); the chevron ink box becomes the glyph box for the dither's
floor.  Pinned: 11–22 silver + 14–21 shadow px inside each arrow key.

**3.10l — §97: the Gradient preview anchors the raised look's faces; the face-fill knob works on
raised themes** (2026-12-13; the operator: "chromo-raised (incomplete) shows as a blue theme in
gradient settings preview pane. it should appear red as the theme is red. make certain the themes
coloration is displayed correctly as it is in other preview panes.  also quake themes fill color
does not behave like all other themes. is it store differently? it should be handled like other
themes fills").
- **The blue preview**: the Gradient pane's flow anchor (§93) read `c_base` for every chromo
theme — the plain-chromo base.  The raised themes paint their resting faces in the ACCENT
(chromo-raised's letters are red), which the Appearance pane's sample already mirrored
correctly; the Gradient pane now anchors `c_accent`/`c_accent_dim` when `st.raised` —
chromo-raised reads **red** (9,780 red-family px in the preview; the residual blue is the
mode-key edge, the real raised look's own), chromo-quake the QUAKE rose (10,141 px, 0 blue).
- **The quake fill**: NOT stored differently — same word, same routing, same store.  The bug was
the paint: the board's `raised_chromo`/`raised` branches assigned the letter/mode-key faces
unconditionally, so the §90 face-fill knob was inert on every raised theme
(chromo-raised, chromo-vibrant-raised, chromo-quake).  The branches now gate on `st.filled`:
the Face toggle's **off** drops the resting faces to the outline look (quake's rose faces
8,773 → 229 px — the pressed faces keep their fill as press feedback — while the slab-brown
edges stay), and the Appearance pane's sample mirrors it.  At the canonical state the board
renders byte-identical — chromo-quake's hash `c689d5301fffe3bd` is unchanged, and the 16
originals compare clean.

**3.10m — §98: invert complements the gradient, not the fill** (2026-12-13; the operator: "why in
chromo-quake theme is the invert toggle in gradient settings inverting fill color and not just
the gradient as it does in all other themes?").
The mechanism was actually IDENTICAL on every theme — and that was the bug: `paint_flow`
complemented **every** ramp stop, including the dark plateau, and the dark plateau IS the anchor —
the fill's own colour (`wave_flow_stops`'s doc: "the dark plateau is the base itself"; the §76
landing's own words: "the base fill untouched").  On a flow theme like chromo-tide the flip reads
as "the gradient" (its faces ARE the gradient), but chromo-quake's resting faces are its fill
colour — the raised rose — so the complement read as "the fill inverted".  The semantics now match
the original spec on EVERY theme: invert complements the light plateau and the trough (the
gradient's own features), then rises smoothly back onto the **untouched base** — the rise-side
mixes blend from the complemented trough onto the original base, so the ramp stays continuous with
no seam.  chromo-quake + invert keeps its rose faces (4,039 → 3,806 rose-family px) while the
gradient itself flips (16,196 px change); chromo-tide keeps its blue base (6,982 → 6,819) with the
sheen complemented (20,841 px).  Invert OFF is untouched — the board renders byte-identical
(chromo-quake's hash unchanged, the 16 originals clean).

**3.10n — §99: the Gradient pane's Advanced block** (2026-12-13; the operator: "give me a advanced
mode in gradient settings to address these concerns. this advanced user control will be hidden in
the gradient menu until the user taps to expose. alpha transparency / transparency of the
gradients 'parts'. maybe hsv here too. if this will add performance overhead focus on the most
important components to allow user to adjust to taste").
An **Adv** toggle joins the pane's toggle row (orient/blend/flip/invert/adv); a tap writes the
`grad-adv` word and the block appears — the joystick row steps aside so the two dense rows fit
WITHOUT any row-shrink (the freed stick row pays for the space; every row keeps its exact height,
both orientations, the layout checker clean at the 30px tap floor):
- **Alpha** (`grad-alpha`, 5–100% step 10, default 100) — the whole gradient layer's transparency:
`paint_flow` ends in `paint_with_alpha` below 100, so a normal-mode flow reads as a tint over the
base instead of the stark complement, and the blend modes soften the same way.  Zero per-pixel
cost.
- **Trough** (`grad-trough`, 0–100% step 10, default 100) — the dip's depth scaled toward the base
(0.55 + 0.45·(1−k)): 100 rebuilds `wave_flow_stops`' own table verbatim, 0 is no dip at all — a
smooth light-to-base ramp, and the inverted mode's bright complement band goes with it.  The
rebuild shares the §98 invert block's light/trough computation, so the two knobs compose.
- **Hue/Sat/Val** steppers — the very ids and words the Colors pane owns (`hue`/`sat`/`val`), one
store, two panes; the Gradient pane's Revert now also carries them.
Both knobs join MODE_KNOBS/CONTROL_KNOBS and the stepper value-label dirty map, so the §96/§88
saved-mode orange semantics cover them; envs `HINGEBOARD_GRAD_ADV/_ALPHA/_TROUGH` badge and block.
The absent words render the canonical flow byte-for-byte — the 16 originals compare clean and
chromo-quake's hash is unchanged.

**3.10p — §101: the inverted sheen mirrors within the base's hue — no amber, ever**
(2026-12-13; the operator: "the offending part is the sheen. with invert on blue turns yellow. i
need a way to adjust this part if i dont want the color shift from the base color of the fill.
right now sheen stepper just sharpens the sheen").
The Sheen knob's direction under invert was indeed backwards: `ilight = 1 − light`, so stepping
Sheen DOWN drove light toward the base — driving its complement toward the PURE base complement,
the most saturated yellow.  The knob could only sharpen what the operator wanted removed.  §101
replaces the per-channel complement for the inverted features entirely: the inverted sheen is a
**shade** — `base × (1 − 0.62·k)`, the hue verbatim — and the dip's floor a **highlight toward
white** — `lerp(base→white, 0.45·k)`.  Both mirror the features' brightness excursions within the
base's own hue; the rise blends back onto the untouched base as before.  Consequences: the blue
tide inverts to a dark-blue sheen + bright-blue band + the blue base — zero yellow pixels
anywhere on the face at any Sheen/Trough setting (pinned: 391 in-hue px, 0 yellow; Sheen 0 under
invert reads the base flat, 0 yellow); the §76/§98 amber look is REPLACED (recoverable later as
an option if ever wanted).  Sheen and Trough now behave identically with and without invert —
stepping either toward 0 flattens its feature toward the base.  Invert OFF is untouched; the
16 originals compare clean and chromo-quake's hash is unchanged.

**3.10q — §102: the Advanced HSV tunes only the sheen** (2026-12-13; the operator: "cant
the advanced 'hue' shift only the 'sheen' of the gradient?").
The Advanced block's Hue/Sat/Val no longer write the Colors pane's theme-wide words — in the
Gradient pane those steppers are SHEEN-SCOPED: `grad-hue` (−180..180 step 15, wraps),
`grad-sat`/`grad-val` (−100..100 step 10), applied by `hsv_shift` (§92's own math) to the light
plateau's stop only — the fill, the trough, the edges, the labels and the rest of the theme stay
verbatim, and the same ids in the Colors pane keep the theme-wide shift (the release routing is
per-pane; the dyn labels are pane-aware).  Verified on chromo-tide: `grad-hue 180` rotates the
sheen to (255,249,158) while the fill reads (0,15,255) byte-verbatim; under invert the SHADE
rotates the same way (never complementing); zero restores byte-verbatim.  The knobs compose with
Sheen/Trough/Alpha (the shared rebuilt-stops path) and join the §96 saved-mode marking via the
pane-aware CONTROL_KNOBS/vk remap.

**3.10x — §107: contour — the Cornsweet center on the fill's boundary** (2026-12-14; the
operator: "shadowbox may not be appropriate. keep it as concentric and name the fixed gradient im
requesting something else. both gradients should reach the boundry of the fill", after the
interrupted first draft of the same geometry).
The banded rings STAY as `concentric` (104/106c verbatim — the doubled origin included); the
fixed geometry is its own mode, `contour`, in the cycle beside it (tide → horizontal → vertical →
concentric → **contour** → off).  The Cornsweet ramp's CENTER — the trough — lands directly on
the fill's boundary edge: the rim band is the dip, the interior rising smoothly onto the plateau
on ~26 interpolated inset fills (the earlier 9-stop fills read as harsh bands — the operator's
complaint), so the character matches the linear styles.  **Flip mirrors the polarity exactly as
the other gradients' toggle** — the interior rises onto the LIGHT plateau while the trough stays
on the boundary (the inset follows the inward progression; only the colour mirrors).  **Both
modes reach the fill's boundary**: the rings' rim is the base, the contour's rim is the trough.
The angle's phase and the origin move the landing inward at single weight (the 106c doubling was
the operator's 'wrong move' and stays with the banded rings only).  Pinned: the edge (1px in)
reads (0,9,166) rising monotonically (0,13,233) → the base (0,15,255) at the core; flipped the
edge reads the exact trough (0,8,140) with the light plateau at the core; the origin 0.25 moves
8,216 px; the smooth monotonic rise on all four edges (the dip reaches the boundary, corners
included).  Two build bugs caught by the probe before landing: the interpolated fills painted
inside-out (the later, larger fills erased the deeper ones — everything read the trough), and
the flip mirrored the INSET along with the colour (the anchor slid off the boundary).

**3.10w — §106c: the origin's concentric weight doubled** (2026-12-14; the operator: "can we
increase the affect origin has on the concentric gradient (only) 2x the affect").
One line: `r0 += 2.0·(ox+oy)·r1` — the origin stick's push on the concentric ring start carries
DOUBLE weight (the linear modes' origin keeps its own single-weight centre shift).  The stick at
0.25 now rides the rings to 0.5·r1 where it rode 0.25·r1; the moved-pixel count at origin 0.25
grows 4,936 → 6,184 (the metric saturates as the bands clamp at 0.95·r1).  The angle's phase
contribution and the clamp are unchanged.

**3.10v — §106b: spread to 500, finer steps, stiffer sticks** (2026-12-14; the operator: "give
me up to 500% spread. angle and origin should return to finer 1%. the joysticks themselves should
feel stiffer").
The spread range becomes **50–500** (rightward from the canonical: `100 + dx·400` — the ring's
edge reaches 340, the full 500 requires the STIFF push past it; leftward stays `100 + dx·50` to
50).  **The angle and origin return to fine steps** — 1-degree and 0.01.  **Stiffness**: the
`PANE_JOY_GAIN` (0.6) constant scales every position stick's deflection — the finger must travel
1/gain × R (past the ring's drawn edge, still inside the item's hit box) for a full deflection, so
values settle instead of twitching; the ring's edge now reads 340 on the spread and 0.30 on the
origin where it used to max them.  The rotate stick keeps its dead centre (direction, not
position, is its value) and settles in single degrees.  The spread nub reads the EFFECTIVE
deflection — 500 at the ring's edge, 100 centred, 50 at the left edge.

**3.10u — §106: the Spread stick; settleable joysticks** (2026-12-14; the operator: "lets
move the spread knob to a joystick alongside angle and origin. adjust the joystick sensitivity
its hard to settle on specific values").
**Spread becomes the third joystick** (rotate | origin | **spread**, the readout carrying all
three): the x-axis walks 50–200 — left 50, centre 100 (a dead zone returns the Cornsweet
canonical), right 200 — SNAPPED to the 10s the stepper walked; the release writes the word, 100
removes it.  The steppers leave the Advanced row (Alpha | Trough | Sheen back at their §100
widths).  **Every joystick now quantizes so a value settles under the finger**: the angle snaps to
5-degree steps, the origin to 0.05 steps, the spread to 10s — the nub visibly snaps with them.
Pinned: dx 0.8 → 180, dead centre → 100, far left clamped at 50, release "50" / centre removes
the word; the angle and the origin land exactly on their steps; the readout reads
"Angle: 20°  Origin: +0.30,+0.20  Spread: 100%".

**3.10t — §105: Spread — the ramp's own tightness; the origin rides the rings inwards**
(2026-12-14; the operator: "i imagined it would place the concentic gradient originating along a
fills bounds and angle and origin could be used to move the gradient inwards. i did consider
asking for a user control to change the spread of all gradients as to widen them or return them
to the cornsweet gradient tightness. maintain the gradients integrity as it is now i want byte
identical look for tide, horizontal, vertical gradient styles").
Two asks, both landed.  **Spread** (`grad-spread`, 50–200% step 10, default 100, env
`HINGEBOARD_GRAD_SPREAD`) joins the Advanced block's first row (Alpha | Trough | Sheen | Spread,
16 controls at the full row height — a separate 0.10 row fell under the 30px tap floor): every
stop position scales around the midline, `p' = 0.5 + (p−0.5)·k`, guarded so the canonical is
float-exact — above 100 the transition zone widens (the plateaus shrink: on a horizontal face the
light-plateau edge moves 76 → 52 px at 200), below 100 it tightens (→ 88 at 50).  ONE knob for
every style — verified byte-verbatim for tide, horizontal, vertical AND concentric at both the
absent word and the explicit 100.  **The joysticks move the concentric gradient inwards**: the
angle's per-key phase always stepped the ring start (§103), and the origin's stick now adds to it
(`r0 += (ox+oy)·r1`, clamped) — 4,936 px moved at origin 0.25 on the test face.

**3.10s — §104: the rings follow the face's own shape** (2026-12-14; the operator: "it looks
like a perfect circle inside of the rectangular buttons i imagined it would follow the shape of
the key").
The first concentric draft built a `RadialGradient` — geometric circles clipped by each face, so
a rectangular key showed a circle inside it.  §104 replaces the circle with **inset rounded-rect
fills**: the same stop table (the same frequency) painted as shapes shrunk stepwise from the
face's own outline, outermost first and each smaller shape on top — the corner radius shrinking
with the inset, so the rings hug the key's rounded corners.  Distance-from-EDGE now governs
(pinned: points at the same edge-distance read the same colour on a wide face's top, both sides
agree, the corner equals the mid-edge — a clipped circle fails all three), the ramp still reads
light-core → dip-band → base-rim, r1 = the short half-axis completes the full ramp inside every
key, and the per-key phase steps each ring's start so the rings drift like the tide's wave.
Every knob composes through the shared stop table: invert mirrors in-hue under the rings (the
core reads the shade (0,5,97) on the tide, never amber), Alpha thins the fills
(paint-with-alpha per fill).  Unselected themes render byte-identically.

**3.10r — §103: concentric — the glow's shape as a gradient mode** (2026-12-14; the
operator: "reference glow for any of the chromo themes for 'shape' then provide a gradient
settings gradient with the same frequency all gradients have. the 'shape' reference is to help
obtain a concentric look on all keys no matter the shape").
The Orient cycle gains `concentric` (tide → horizontal → vertical → **concentric** → off):
`paint_flow` builds a `RadialGradient` from the face's own centre — the pressed-key glow's
circular geometry as the reference — carrying the VERY SAME ramp stops (the same frequency every
gradient has), with **r1 = the face's short half-axis** so the full ramp completes inside every
key: a letter key reads the whole ring set, a wide key reads the rings clipped with the far
corners extending onto the base plateau (cairo's clamp past the last stop) — the concentric look
on every key no matter its shape.  The per-key phase (the tide's diagonal step) offsets each
key's ring START radius, so the rings drift across the board like the tide's wave; the origin
joystick still rides the centre; every existing knob (blend, flip, invert, Alpha, Trough, Sheen,
the sheen HSV) composes because they all act on the shared stop table.  Unselected themes render
byte-identically — all 14 canonical hashes and chromo-quake's unchanged.

**3.10o — §100: Sheen — control over the light plateau, the hue-shifting section** (2026-12-13;
the operator: "how can we control the section of the gradient that is causing the hue of shift in
normal blend mode?").
That section is the **light plateau** — the top 37% of every ramp, whose colour is the base lerped
62% toward white; that lerp is what washes the theme's hue pale in normal blend (and under §98's
invert its complement is what flips the hue outright).  The deferred third knob joins the Advanced
block's first row (Alpha | Trough | Sheen, the HSV row's 12-control shape): **Sheen**
(`grad-light`, 0–100% step 10, default 100) scales the lerp — `light = _mixc(base, white,
0.62·k)`: 100 is the canonical wash, 0 lands the plateau AT the base — the theme's own colour
exactly, no hue shift at all (chromo-quake's face reads (159,91,83) end to end at 0 vs the
canonical (219,193,190)→(159,91,83)).  The knob shares the §98/§99 light/trough computation, so it
composes with Trough and with invert.  Byte-identity: the absent word renders the canonical ramp
verbatim — the 16 originals compare clean, chromo-quake's hash unchanged, the canonical restores
byte-for-byte after the knob.  Both orientations pass the layout checker with the row re-split
(0.13/0.055/0.09 — the first 12-control split grazed 'Trough' in portrait at 39px).

**3.10i — §93: the Gradient preview carries the Colors menu's changes** (2026-12-12; the
operator: "gradient settings preview pane should display the changes active from the color
settings menu. noise and erosion should be omitted from this preview (as it currently is)").
The gap, diagnosed by render diffs: the preview's flow anchored `(0,0,0)` whenever the theme
lacked a chromo face fill, so an outline theme showed a hue shift only on its thin edges
(4,454 px) and the white family showed **nothing at all** — its entire preview was constants.
The fix: the flow's ANCHOR is the shifted palette on every theme — the filled chromo themes
anchor their own face fill exactly as before (byte-identical), an outline theme's flow anchors
the shifted `c_base`, and the non-chromo family anchors `st.rgb` (the one palette colour its HSV
offsets move — note white's preset rgb is achromatic, so its readable axis is Sat/Val, which
move it 17,712 px).  Noise and erosion stay omitted, confirmed by pin (noise 1.0 → 0 px in the
preview).  Evidence: chromo + hue 180 → 21,567 px; `p93-outline-hue180-landscape.png` +
`p93-white-val50-landscape.png`.
One hermeticity fix landed with it: **the style probe now sandboxes HOME**.  It had been reading
the operator's live words all along (hb_app_smoke sets XDG but never HOME), and the live
`glow=chromo-raised` + `face-fill=on` — set on the board while testing §90/§92 — paints the
raised neighbour's face accent-red, breaking the "outline interior stays black" pin.  The probe
owns every field it reads; the real-config carry-through is the evidence scripts' job.

Two follow-up themes landed 2026-12-11 (request: "copy the current active hingeboard chromo-tide to
preserve its state call it chromo-key. make another copy called chromo-red where you will make all
that is currently blue the red and all that is red make it blue. use the exact same values"):
**`chromo-key`** — chromo-tide's preset preserved verbatim as its own entry (byte-identical render,
pinned through the real apply() path on a sandboxed HOME); **`chromo-red`** — the same preset with the
two chroma exchanged through the new per-theme palette (`CHROMO_PALETTES` → Style fields
`c_base`/`c_base_dim`/`c_accent`/`c_accent_dim`, threaded through every chromo draw site — faces,
edges, labels, pressed faces, sticks, the D-pad, the glow bands, the ink pads), so the exact
constants CHROMO_RED (1.0, 0.02, 0.0) and CHROMO_BLUE (0.0, 0.06, 1.0) merely trade places and the
tide's light plateau follows the red base. Both appear in the theme carousel after chromo-tide.

## Rules

Encoded from the session logs so the next phase does not relearn them:

- Pattern caches are keyed by value; a live style change must never repaint
  with the old grain (the `mark_dirty()` and inverse-matrix lessons).
- The one-word files are canonical; env is the developer/testing lane and the
  UI must say when it is overridden instead of writing a losing file.
- No seat-lock persistence from the settings path; CapsLock stays the LED-driven
  tap it is.
- Panels never change uinput capabilities.
- A pane must be reversible with one tap, like every mode in this app.
- The supervisor's geometry (rotation/height/margin) is displayed, not written.

## Verification

- `tests/hb_app_smoke.py` — the headless wiring smoke (fake gi/evdev, no
  compositor), promoted from the session scratch into the repo.
- `tests/style_probe.py` — headless pixel probe: gutter lights up on press,
  the neighbouring key's interior stays black, the filled neighbour reads blue,
  roughness ratios hold across the dither strip; drives `app.st` directly.
- Existing: `python3 -m unittest tests.test_hingeboard_packs` (packs),
  `py_compile`, `hb-packs validate`.
- Live device testing happens only when the operator asks for it, one knob at a
  time, with the fallback recorded below.

## Fallback

Everything lands on `feat/settings` only; `main` and `fix/label-halo` are
untouched. The keyboard's live launch path is this checkout, so the escape
hatch is one command plus a supervisor restart:

    git switch fix/label-halo   # 5228b2e = the settled chromo state (pushed)

A pre-work snapshot of that commit is archived at
`~/backups/2026-12-09-pre-settings-5228b2e.tar.gz` (SHA-256
`7546e18fc3816d358874f08c70aefab5fe5f3d0669a6e754911518c630233d5f`). No
installed file, service, udev rule or user-space config is modified by any
phase of this feature.
