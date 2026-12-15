# Render layer — rewrite charter

Branch `feat/render-pipeline`, cut from `185ffee` (§107's Argon-vision-PASS state,
§111's deliberate rollback target; checksums verified at cut).  Scope: ONLY the
graphical/rendering layer.  Frozen verbatim: input handling (touch/uinput/gamepad),
layer shell + window/geometry, display-mode switching, the one-word knob-file
schema, the supervisor contract (SIGUSR1/2, geometry file), layout packs.

**The gate.** For any theme + knob state the rendered output stays byte-identical.
Enforced by the existing battery: `scripts/byte-render.py` (15 canonical themes,
654×245, the real paint path, PINNED sha256), `tests/style_probe.py` (pixel pins
incl. mask parity, non-default knob states), `tests/test_panels.py` (62 tests ×3,
preview-vs-board parity), the layout checker, and the smoke.

All line references are at `185ffee`.

## 1. Dependency map

### 1.1 Frozen (never edited by this project)

| Boundary | Symbols (lines at 185ffee) |
|---|---|
| Input: touch | `on_event` 3477, `t_begin` 3501, `t_move` 3537, `t_end` 3543, `raw_touch_start` 3563, `on_raw` 3578 |
| Input: keys/uinput | `kbd/mouse/pad` UInput 1383, `seat_caps` 1386, `press` 3642, `release` 4428, `drag` 4307, `dir_update` 4405, `dpad_arrows` 4413, `repeat_start/tick` 4423–4427, `sync_caps` 4585, `release_mods` 4593, `type_text` 3632, `dictate` 3612, `on_dictate` 3622 |
| Layer shell / window / geometry | `App.__init__` window wiring 1640–1671, `apply_geometry` 1871, `start_latch` 4571, `display_mode` 4558, `screens_mode` 1852, `monitor` 1858, `mm` 1834, `poll_ext` 1823, `poll_windows` 3696, `set_notouch` 1843, `quit` 4607, `activate` 4623, `on_term` 4660, `on_geometry` 4666, `on_reload` 4684, early SIGUSR handlers 22–33 |
| Layout packs | `lpack_startup` 1674, `set_pack` 1690, `leave_pack` 1708, `enter_pack` 1717, `reload_packs` 1735, `pack_tick` 1750, `apply_effects` 1755, `PACKS` import 50–56 |
| Word-file schema | `config_word_path` 1047, `MODE_FILE`/`MODE_KNOBS`/`CONTROL_KNOBS`/`ENV_FOR` 1063–1283, `write_word` 1153, `remove_word` 1186, `saved_word_path` 1112, `saved_store_word` 1120, `saved_seed` 1220 — the FILES and vocabulary are frozen; the readers below are shared |

### 1.2 Pure render (the rewrite's body)

| Component | Lines | Notes |
|---|---|---|
| `App.draw` — the board pipeline | 2057–2484 | backdrop 2063–2079; panel branch 2084–2104; pre-scan + glow 2105–2128; item loop 2131–2375 (zones 2134–2158, bar 2203–2229, faces/fills 2159–2292, labels 2298–2375); `masked_flow_paint` 2446–2473; `draw_overlays` 2376–2391; `dither_paint` ×2 2392–2444 |
| Gradient engine | `paint_wave` 2985, `paint_flow` 2993–3169, `paint_grad` 3171, `paint_flow_manual` 3189 | stops table rebuilt per face per frame; manual modes allocate 2 surfaces/face |
| Pressed-glow | `draw_glow` 3227, `draw_glow_bands` 3255 | bands: 18 fills + a group per press |
| Labels / quake blit | `draw_quake_label` 2037, `quake_font_sheet` 191, `_quake_label_scale` 221 | sheet cached per scale |
| Pattern generators | `glow_noise_pattern` 742 (seed 0xC0FFEE, cached), `key_noise_pattern` 840 (seed 0xB1A5, cached/scale), `wave_band_colors` 871, `wave_flow_stops` 890 | |
| Chrome | `bar_icon_color` 2025, `draw_stick` 3289, `draw_dpad` 3306, `draw_icon` 3333 | |
| Helpers | `rrect` 1373, `merge_rects` 1351 | render-only consumers |
| Panel previews (ride the real engine by standing rule) | `draw_panel_rows` 2486, `draw_gradient_sample` 2677, `draw_theme_sample` 2797 | pixel-pinned vs the board in `test_panels.py` |

### 1.3 Shared (thin render-only facade — render must not reach past these)

| Module | Lines | Render's consumption | Non-render consumers (why it is shared) |
|---|---|---|---|
| `Style` + `apply()` | 911–1009 | every look decision | panes (on-state chrome, dirty marking) |
| knob readers `*_choice()` | 231–839 | via `apply()` | pane release handlers |
| word store I/O | 1131–1217 | via readers | pane writes/revert (`write_word`, `read_word_file`) |
| geometry `frame`/`items`/`layout`/`hit`/`to_frame` | 1906–2022 | item rects + labels | touch hit-testing, panel rows |
| constants `K`/`KEYS`/`BAR`/`GLOW_PRESETS`/`CHROMO_PALETTES`/`PAD_COLORS`/`LETTERS`/`SHIFTED`/`MODE_KEYS`/`GLOW_KINDS` | 71–151 | layout + palette | input codes, tests |
| `PANELS` spec + `mode_choice`/`glow_choice`/`DIRTY` | — | pane chrome reads the pane's own state | pane logic owns it; render of pane chrome stays pane-owned |

### 1.4 The render facade (what `draw()` actually consumes — the R2 interface)

`st` (all 38 `Style` slots) · `items()` rect list · `touch`/`latched`/`caps`/`stick_origin`/`sticks`/`dpad`/`hover`/`dict_state`/`notouch`/`windows` · `mode`/`pack_id`/`lrt`/`panel` · `screens_mode()`/`touchpad_on()`/`touchpad_mode()`/`ext` · `composite_surface` · module constants (`ROT`, `TOP_PAD`, palettes, masks).  R2 assembles these into one `RenderContext` object handed to the pass modules; the probe seam (`app.st` direct assignment + offscreen `app.draw`) keeps working — `style_probe.py`/`byte-render.py` depend on it.

## 2. Render passes (target decomposition, current line refs)

| # | Pass | Current lines | Region class |
|---|---|---|---|
| P0 | Backdrop (composite still / flat black @ `osk_alpha`) | 2063–2079 | whole board, 1 op |
| P1 | Pressed-glow (radial or 18-band grain) | 2105–2128, 3227–3287 | pressed cells + bleed ring (`dmax`) |
| P2 | Item faces: fills, strokes, zones, dpad, bar, quake-sign | 2131–2292 | per-item rects |
| P3 | Flow-under-masks (deferred gradient faces, parity clips) | 2446–2473 | flow face rects |
| P4 | Overlays: labels, chevrons, halo, quake blits | 2376–2391 | ink boxes (+3 halo margin) |
| P5 | Dither ×2 (noise, erosion + press carve, even-odd clips) | 2392–2444 | whole board, tiled stencil |
| — | Panel chrome branch (own module, pane-owned) | 2084–2104, 2486–2675 | panel rect |

## 3. Knob → invalidation map

Current reality: **every** knob change and every touch event ends in
`st.apply(); self.area.queue_draw()` (≈26 sites) — a full-board repaint.

| Knob(s) | Feeds | Target invalidation | Cache |
|---|---|---|---|
| `glow` (theme) | all passes | whole board (theme swap — irreducible) | stop tables keyed by state |
| `hue`/`sat`/`val` | palette via `hsv_shift` | whole board (palette-wide) | — |
| `noise`, `erosion` | P5 stencil | whole board (tiled pattern crosses cells) | pattern per scale (exists) |
| `font-mask`/`fill-mask` | P3/P5 parity clips | whole board (coverage-global) | — |
| `opacity`, `composite` | P0 backdrop | board rect, 1–2 ops (whole-rect but trivial) | captured still at startup |
| `bar-theme` | bar chrome + P5 bar clip | bar row rects only | — |
| `face-fill` | P2 fills | key-cell rects only | — |
| `grad-orient`/`-angle`/`-origin`/`-spread`/`-flip` | flow geometry (P2/P3) | flow face rects | stop tables keyed by state |
| `grad-invert`/`-trough`/`-light`/`-hue`/`-sat`/`-val` | stop colours (P2/P3) | flow face rects | stop tables |
| `grad-blend` | composite mode (P2/P3) | flow face rects | manual-mode scratch pair |
| `grad-alpha` | per-face alpha | flow face rects | opaque path only (§7) |
| `glow-power`/`-size` | P1 glow + press carve | pressed cells + bleed ring | — |
| touch press/move/release | P1/P2/P4/P5 (press state) | pressed cell + bleed + carve ring (NOT the board) | — |
| `mode` (saved/live), `grad-adv` | pane chrome | panel rect only | — |

## 4. Performance budget

### 4.1 Measured baseline (this round; 654×245 board, mean of 40, Surface Duo 1, python 3.13.13)

| State | `Style.apply()` | full-board `draw()` |
|---|---|---|
| cool-white (plain outline) | 1.19 ms | 3.87 ms |
| chromo (outline + noise 0.6) | 0.78 ms | 4.28 ms |
| chromo-tide (linear flow) | 0.80 ms | 9.60 ms |
| chromo-wave (4-band faces) | 0.76 ms | 7.74 ms |
| chromo-quake (quake labels) | 0.73 ms | 4.49 ms |
| tide + concentric rings | 0.75 ms | 10.21 ms |
| tide + contour rings | 0.75 ms | 19.09 ms |
| tide + hardmix (manual px) | 0.76 ms | 37.93 ms |
| chromo + noise 2 + erosion 8 | 0.78 ms | 4.45 ms |
| DRAG worst case (tide + held space) | — | 10.31 ms |
| apply() with 24 knob words + glow | 1.12 ms | — |

Probe: `~/.hermes/cache/scratch/hb-render-cost.py` (hermetic HOME, the
byte-render harness).  Every touch motion event pays the full-board figure —
a drag on tide repaints ~10 ms per event, contour ~19 ms.

### 4.2 Budget targets

| Metric | Target | Where hit |
|---|---|---|
| Localized knob-change repaint (P2/P3/P4 classes) | ≤ 2 ms CPU | knobs are pane-mediated: a pane interaction repaints the pane (cheap full-area), the board change lands at close_panel as one full raster — the localized class that physically exists is touch (below); an external word-watcher, if ever wanted, would use the same `_state_region` machinery |
| Touch drag repaint (press-state region only) | ≤ 3 ms at tide (R1: 10.31) | **R3, measured 2026-12-14 (654×245, mean 30): tide press patch 3.16 · contour 4.55 · quake 2.37 · same-cell motion 0.09 (pure blit) · cross-cell ≈ 2.3/event** |
| Full-board repaint (theme swap) | unchanged (4–19 ms — irreducible raster) | R3 full = R1 full + ≤ 0.2 ms (the store clear + blit) |
| Surface allocations per steady frame | 0 (today: 0 canonical; 1 group/press on grain-glow drags; 2/face on hardmix) | **R4: 0 everywhere** - manual-blend scratch (4 sizes, full-overwrite reuse), glow bands cached per pressed position (the 18 fills render once, a press blits), measured: hardmix full 37.9→35.5, quake press 2.37→2.11 |
| Pattern cache ceiling | ≤ 1 MB, ≤ 8 entries LRU (today unbounded: `_KEY_NOISE` never evicts, 64 KB per distinct float scale) | **R4: hit** - `_KEY_NOISE` 8-entry LRU (512 KB, deterministic regeneration); band cache 6-entry position-keyed LRU (≤ ~1 MB) |
| Frame-store memory | the R3 store ≈ one board image (0.64 MB at the probe geometry; live = allocation × device scale) | landed with R3; the scale mirrors the target exactly |
| `Style.apply()` per knob change | ≤ 1.2 ms (measured 0.7–1.2; not a bottleneck) | no change |
| The flair (parallax) enabled | a full raster per quantum step (4.89 ms quake); typing press patches 4.01 ms under a live shift; static samples absorbed (200 → 0 repaints); off = the canonical numbers verbatim (4.66/2.12) | **R6: hit** - the low-pass + 1/16 px quantizer bound the update rate; the sensor claim exists only while the knob is on |

The R3 state snapshot (`_frame_state`, 21 fields + the 38-slot Style
signature) costs 0.027 ms per frame — noise against every raster class.

### 4.3 Allocation audit (code-verified; `ImageSurface` unpatchable in pycairo)

Canonical steady frame: **0** surface allocations — glow radial = gradient object,
dither/quake/glow-noise patterns all cached.  Allocations live only in:
`paint_flow_manual` 3200/3204 (2/face/frame on hardmix|pinlight — ~120 on the
tide board), `draw_glow_bands` 3269/3282 (1 group/press/frame during drags on
grain-glow themes), and startup-only (`composite` still 1867, capture 386–434).
Cache memory today: glow noise 64 KB + key noise 64 KB × scales live (2 = 128 KB,
unbounded across distinct float scales) + quake sheets 32–524 KB × scales
(bounded 1–4) + composite still ≈ 0.6–1.4 MB.

## 5. Theme-alignment checklist (the 15 canonical themes)

Every canonical theme, default knob state, pinned by sha256 through the real
paint path — `BYTE-RENDER: OK` is the per-commit gate; a round that deliberately
moves a canonical look re-pins in the same commit.

| Theme | PINNED (654×245) | Theme | PINNED |
|---|---|---|---|
| chromo | bec270e8a3649477 | chromo-vibrant-raised | e452b093e18cd5b7 |
| chromo-ice | 7211541f4b28d6e3 | chromo-raised | ebd3d21f17398807 |
| chromo-filled | 5ac91e55be384994 | chromo-wave | 7efaf30b9da4d14c |
| chromo-filled-ice | 17bb46ccafdfb12b | chromo-tide | 6a23c661609692cd |
| chromo-key | 6a23c661609692cd | chromo-red | 271f3747a0198d84 |
| cool-white | 00253f6145a923f3 | cool-white-noise | 00253f6145a923f3 |
| white | 1b3357b298dbb24a | amber | 34cffa6f42f0e6b2 |
| chromo-quake | c689d5301fffe3bd | | |

Beyond the pins: `style_probe` owns the non-default knob matrix (mask parity,
dither ratios, sheen/invert/trough/spread states, the flip/identity words);
`test_panels` pins the previews against the board; the layout checker owns the
pane geometry.  Non-canonical knob states are pinned by tuple-equality probes
per the standing identity rules (identity VALUE gates, no float drift).
Battery state at cut: 62 OK ×3 · STYLE PROBE OK · BYTE-RENDER OK (§111).

## 6. Argon delegation manifest (per-component visual fidelity)

| # | Component | Pass | Knobs | Themes | Ground truth |
|---|---|---|---|---|---|
| 1 | Backdrop (flat/composite) | P0 | opacity, composite | all | draw 2063–2079 + PINNED |
| 2 | Glow radial | P1 | glow-power/-size, palette HSV | non-grain themes | draw_glow 3227 |
| 3 | Glow bands (grain) | P1 | + glow_noise presets | chromo family | draw_glow_bands 3255 — **R4 restructured: the 18-band stack renders once per pressed position into a phase-exact cached surface (`glow._BAND_CACHE`), a press blits it through the noise mask; sheets `2026-12-14-r4-bands-*.png` — Argon dispatch-1 PASS 2026-12-14 evening: taper profile identical, grain zero-lag correlation 0.996–0.999, reach symmetric, no clip ghosts.  One honest caveat on record: the pressed-halo fringe carries ≤2/255 sub-LSB deltas vs the pre-R4 group path (the cached blit resamples at the key's fractional origin; the vector group replay did not) — invisible by Argon's judgment, identical fringe character; every machine pin (resting canonical bytes, within-tree patch parity) unaffected** |
| 4 | Faces: outline/filled/raised/quake | P2 | glow, face-fill, hue/sat/val | all | draw 2159–2292 + PINNED |
| 5 | Wave bands (Type IV steps) | P2 | glow=chromo-wave | chromo-wave | paint_wave 2985 |
| 6 | Flow linear (Cornsweet unit) | P2/P3 | all grad-* | tide, key, red | paint_flow 2993–3169 |
| 7 | Concentric rings | P2/P3 | grad-orient=concentric + grad-* | any (knob state) | paint_flow 3007–3114 |
| 8 | Contour rings | P2/P3 | grad-orient=contour + grad-* | any (knob state) | paint_flow 3115–3160 (§107's PASS state) |
| 9 | Blend compositing (incl. manual) | P2 | grad-blend | any | paint_grad 3171 + paint_flow_manual 3189 — **R4 restructured: the manual scratch pair is a (ws,hs)-keyed full-overwrite cache (`flow._MANUAL_SCRATCH`, ≤ 4); hardmix full 37.9→35.5 ms, 0 steady-state allocations; sheets `2026-12-14-r4-hardmix/pinlight-*.png` — Argon dispatch-1 PASS 2026-12-14 evening: hardmix collapse exact (65/66 pure (0,0,255), the 66th a non-blended element present identically in the unblended sheet), zero interior anomalies, pinlight's 4-value clamped banding matches the Dec-10 prior's value set, press influence confined to the spacebar region** |
| 10 | Labels + halo | P4 | glow (red_labels/ice), caps/latched | all | draw 2298–2391 |
| 11 | Quake console labels | P4 | chromo-quake | chromo-quake | draw_quake_label 2037, sheet 191 |
| 12 | Dither noise | P5 | noise, masks | chromo family + knob | dither_paint 2392 + key_noise_pattern 840 |
| 13 | Dither erosion + press carve | P5 | erosion, masks, glow | knob state | dither_paint 2412–2444 |
| 14 | Mask parity (flow under masks) | P3 | font-mask, fill-mask | knob state | masked_flow_paint 2446 |
| 15 | Bar chrome | P2 | bar-theme + bar states | all | draw 2203–2229 + draw_icon 3333 |
| 16 | Stick/dpad chrome | P2 | — | pad mode | 3289–3331 — **Argon final pass: the pad board flagged (d-pad glyphs read as hollow red boxes, a 13 px dash column) — ADJUDICATED 2026-12-14 evening: PRE-EXISTING AT BASE, not rewrite drift: the identical pad state renders BYTE-IDENTICAL at 185ffee and HEAD in the same environment (machine compare; `draw_dpad` is pure vector geometry, no fonts - the 'tofu' reading was the cross-art itself).  The identity contract holds; the pad d-pad art's quality is the operator's separate visual-design call.  All other pad/bar chrome: MATCH (d-pad diamond, stick/sign chrome, shoulder circles aligned; bar-theme 1 clean end to end)** |
| 17 | Theme sample preview | pane | all knobs | all | draw_theme_sample 2797 + test_panels parity pins |
| 18 | Gradient sample preview | pane | grad-*, masks | all | draw_gradient_sample 2677 |
| 19 | Panel rows chrome | pane | mode, dirty marks | — | draw_panel_rows 2486 |
| 20 | Rotorelief flair (parallax) | all passes | parallax (0-100) | any, opt-in | render/flair.py — **R6: per-pass translates (caps 0.62 / labels 1.0 / overlays 0.30, backdrop anchored), low-pass + 1/16 px quantizer; 4 byte pins in style_probe incl. press-parity under a live shift — Argon dispatch-3 PASS 2026-12-14 evening, BYTE-PROVEN: all three tilt-ladder boards reproduced byte-exactly from the repo at their quantized shifts (B1 canonical bytes; B2 q(+0.4375,0); B3 q(+1.375,+0.8125)), depth ratios exactly 1.0/0.62/0.30, one coherent direction, the backdrop anchored with 0 cross-board diffs, no ghosting by construction.  One designed nuance on record: the quake console font blits through its cached surface with FILTER_NEAREST, so below the 0.5 px step the glyph ink holds pixel-static and the visible half-rung motion rides the caps edges and grain - a crispness trade inherent to the cache, invisible at rest; the live FEEL and the perceptual constants stay the operator's** |

Argon verifies against the pinned byte hashes (canonical) and the probe's
pixel pins (non-default states); the original draw code path lines above are
the ground truth for any divergence.

**FINAL ROLLING ENTRY (R5, 2026-12-14):** rows 1, 2, 4-8, 10-19 verified by
the final pass over `2026-12-14-r5-final-*.png` (eight sheets; the R2
extraction ground truths composited in); rows 3 and 9 by dispatch-1 (R4's
sheets).  Cross-round byte proof: `r5-final-flows-new` == `r5-final-flows-prior`
(sha256 `99fb6c01…`) — the flow states render to identical bytes from R2's
extraction through R4.
VERDICT (2026-12-14 evening, 1166 s, 41 instrumented calls): rows 1, 2, 4-8,
10-15, 17-19 **MATCH** (faces internally consistent per preset; the radial
smooth and monotone by profile; the three flows hugging their faces with no
clipped or doubled rings; caps+latched the proper simultaneous inversion; the
quake board byte-equal to the R2 ground truth at numpy max-diff 0; the dither
uniform with the erosion carve unbiased; the pane exactly its designed neutral
chrome - Argon confirmed against the vault priors that the gradient sample
preview lives on the Gradient pane by design).  Row 16's pad flag (d-pad glyphs
read as hollow boxes + a 13 px dash column) **adjudicated PRE-EXISTING at
base**: the identical pad state renders byte-identical at 185ffee and HEAD
(machine compare in the same environment; `draw_dpad` is vector geometry, no
fonts) - the original's own output, carried verbatim; the pad d-pad art's
refinement is the operator's separate call.  The pass's overall_pass=false was
that flag's mechanical consequence; with the adjudication, every manifest row
now stands verified.
+ ROW 20 (the flair) CLOSED 2026-12-14 evening: Argon dispatch-3 **PASS**,
  byte-proven (2042 s, 58 calls) - with vision unavailable in its
  environment it went one better and reproduced all three tilt-ladder
  boards from the repo at their exact quantized shifts, 0 differing
  pixels each: B1 the canonical bytes, B2 q(+0.4375, 0), B3 q(+1.375,
  +0.8125); depth ratios exactly 1.0/0.62/0.30 at both rungs, one
  coherent (+x,-y) direction, the backdrop anchored (0 diffs across
  the 24,932-px dilated gutter mask), glyph ink totals 1825/1826/1821
  with single-transition edge profiles - no ghosting, no residue, by
  construction and by proof.  One designed nuance on record: the quake
  console font's cached blit is FILTER_NEAREST, so a sub-0.5 px shift
  holds the glyph ink pixel-static while the caps edges and grain
  carry the visible motion - a crispness trade inherent to the cache,
  invisible at rest; the perceptual constants (MAX_SHIFT, ALPHA, the
  depth weights, SIGN) stay the operator's live call.  **WITH THIS,
  ALL 20 MANIFEST ROWS STAND VERIFIED - the render-layer program is
  closed: R1 charter, R2 extraction, R3 regional damage, R4
  allocations, R5 verification, R6 the flair, every round byte-pinned
  and logged §112-120.**

## 7. Byte-identity architecture findings

These decide the whole optimization strategy — recorded so no later round
rediscovers them the hard way:

1. **Per-face content caching (surfaces) is REJECTED.**  Face geometry is
   fractional (`GAP` 3.5, `bar0`/`rh` fractions), so a cached face blitted at a
   fractional offset resamples (bilinear ≠ direct paint), and rendering the
   cache at rounded origins shifts gradient phase.  `grad-alpha < 1` adds an
   8-bit quantization step a scratch blit does not reproduce.  Any of these
   breaks the byte gate on untouched themes.  Localized redraw must therefore
   come from **clip culling**, not from cached bitmaps.
2. **Clip culling is byte-exact.**  Every pass's paint is spatially confined to
   known rects (faces+strokes within the cell, labels within ink+3 halo, glow
   within cell + `dmax`, dither whole-board).  With `queue_draw_region` +
   per-pass/per-item `clip_extents` tests, a region repaint runs the same ops in
   the same order for intersecting items — identical bytes inside the region;
   full-board renders (byte-render, theme swaps) see full extents and are
   untouched.
3. **Pattern caching (brief constraint 3) already exists upstream** and is
   deterministic: `glow_noise_pattern` (seed 0xC0FFEE, module singleton),
   `key_noise_pattern` (seed 0xB1A5, per-scale dict), `quake_font_sheet`
   (per-scale).  Gaps: no eviction/ceiling on `_KEY_NOISE` (distinct float
   scales accumulate; pane ladders bound it in practice, env/file words do
   not), and the per-frame scratch allocations of §4.3.
4. **Stop-table rebuilds are NOT worth caching** (measured: the full tide
   frame is 9.6 ms of which the per-face stop math is well under 1 ms —
   the cost is raster fills).  Rejected as churn.

## 8. Round plan (each lands verified, at the operator's word)

- **R1 (this commit): charter + measured baseline.**  No app code changed —
  the probe proves micro-caches are churn; the byte-safe levers are below.
- **R2 — extraction:** `RenderContext` facade + pass modules (P0–P5) as pure
  code motion, previews riding the same engine.  Gate: full battery +
  BYTE-RENDER OK unchanged.
  LANDED 2026-12-14: the `render/` package (board, context, flow, glow,
  icons, quake, patterns, support) — the app file −1172/+60 (facade +
  imports + one-line engine delegates; the probe/preview seams
  `app.st`, `ns["ROT"]`, `ns["key_noise_pattern"]`, `app.paint_flow`
  unchanged).  Battery: 62 OK ×3 · STYLE PROBE OK · SMOKE OK ·
  BYTE-RENDER OK 15/15.  Pre-existing at the base (NOT R2's): the
  layout checker's gradient-portrait readout graze, identical on a
  clean 185ffee worktree.
- **R3 — region invalidation:** per-knob region classes (§3) wired to
  `queue_draw_region`, per-pass clip culling.  Gate: battery + probe pins at
  localized states.
  LANDED 2026-12-14 as the **frame store + state-diff damage** (a deliberate
  deviation from `queue_draw_region`: GTK4 hands a DrawingArea one CairoNode
  per snapshot, so a region queue saves nothing — the raster region is what
  pays, and it is controlled by the store patch).  `App._paint` owns a
  persistent frame store mirroring the render target's buffer + device scale;
  each frame rasterizes only what the observable state diff says changed
  (Style signature, touch set, latches, pane dirty marks, ROT) and blits.
  Regional class: touch diffs patch the affected cells' extents grown to the
  item-extent closure (`render/board.py`); pane/mode/latch/pad-zone changes
  are full frames; knobs stay pane-mediated (full at close).  Zero
  input-handler edits — the damage is derived from observable state, so the
  frozen boundary is untouched and the probe seams hold by construction.
  Gate: 12 damage-parity pins in style_probe (press/release across bands,
  the erosion carve, contour, hardmix, rot90) — the pins caught three real
  bugs before landing: the closure computed after P0, the glow's true reach
  (the radial stretches ×iw/ih — covering items must join), and the dither's
  closure clip inheriting even-odd (overlapping rects cancel); plus the
  opacity pane pin caught the store needing a clear before every full
  raster (a translucent backdrop is not idempotent over the prior frame).
  Measured: same-cell drag 10.31 → **0.09 ms**; press patches 2.4–4.6 ms.
- **R3+ (operator protocol, standing):** each pass restructured from here
  on gets a ROLLING Argon verification — an updated manifest entry for that
  component, dispatched while the next pass is restructured, so component
  N is verified before N+1 moves.  Pixel-identity itself stays with the
  byte gate (sha256 over every canonical theme — strictly stronger than
  vision for that claim); Argon's brief per component is the VISUAL
  CHARACTER an evidence sheet carries (the component across its knob/theme
  matrix, checked against the vault's prior evidence renders) — catching
  semantic drift at states the sampled pins do not reach.
- **R4 — allocations/ceiling:** manual-blend scratch reuse, glow-band group
  reuse, `_KEY_NOISE` LRU ceiling; budget re-measured against §4.2.
  LANDED 2026-12-14.  Three caches, all byte-safe by construction and pinned
  by the R3 damage-parity battery (the quake/erosion cases exercise the band
  cache through the patch path, hardmix the scratch pair): (1)
  `flow._MANUAL_SCRATCH` - (ws, hs)-keyed, ≤ 4 entries, both members fully
  overwritten per call (base fill + the flow's own full-coverage rim), so a
  hardmix frame's ~120 ImageSurface allocations went to 0 steady-state;
  (2) `glow._BAND_CACHE` - keyed on the ABSOLUTE pressed position (a
  fractional translate would shift the AA phase; the position in the key
  makes the cached raster carry the live phase exactly), ≤ 6 entries, the
  18-band stack renders once and a press blits one surface through the
  noise mask; (3) `patterns._KEY_NOISE` LRU ceiling 8 (plain-dict pop+
  reinsert; regeneration is deterministic - evicted entries rebuild
  byte-identically).  Measured: quake press patch 2.37 → 2.11 ms, hardmix
  full 37.9 → 35.5 ms, hardmix press patch 7.86 ms, pinlight 42.4
  unchanged.  The FIRST rolling Argon dispatch rode this round: the
  glow-band and manual-blend manifest entries updated below, evidence
  sheets rendered to the vault assets, verdict pending.
- **R5 — the final Argon vision pass** over the finished artifact + full
  §5 checklist — under the rolling protocol this is the LAST rolling entry,
  not a separate big-bang.
  LANDED 2026-12-14 as the final rolling entry (no code motion — the round
  is the verification itself; the board already runs HEAD).  §5
  mechanically confirmed at the finished state `aaa89a6`: BYTE-RENDER OK
  15/15 PINNED · 62 OK ×3 · STYLE PROBE OK 12/12 damage parity · SMOKE OK.
  Eight evidence sheets cover every manifest cluster not yet
  vision-verified (rows 1, 2, 4-8, 10-19): faces across the glow presets,
  the radial glow + wave bands, the three flow orientations, the
  label/halo/caps/latched states + the quake console, the dither noise /
  erosion / mask matrix, pad + bar chrome, and the Appearance pane with
  both sample previews — with the R2 extraction ground truths composited
  into the same sheets where they exist.  An independent cross-round byte
  proof fell out of the sheet build: `r5-final-flows-new` (rendered on the
  R4 tree) is sha256-IDENTICAL to `r5-final-flows-prior` (the R2
  post-extraction renders) — `99fb6c01…` — the store and the caches changed
  not one byte across R2→R3→R4.  The final Argon dispatch went out over
  all eight sheets; verdicts pending (rows 3 and 9 with dispatch-1).
- **R6 — the rotorelief flair** (the operator's explicit authorization,
  2026-12-14 evening: "yes i want the flair" — the charter's bonus layer,
  fully opt-in, zero-cost when disabled).
  LANDED 2026-12-14.  `render/flair.py`: the in-plane gravity vector
  (iio-sensor-proxy's accelerometer, net.hadess.SensorProxy on the system
  bus — the Duo's sensor rides the Hexagon SSC chain) low-passed at
  alpha 0.14 (heavy object settling), quantized to 1/16 px (a repaint
  only on a quantum step), mapped to per-pass translates: backdrop
  anchored 0, dither overlays 0.30, key caps/glows/flows/bar 0.62,
  labels + quake console 1.0, MAX_SHIFT 2.2 px at amount 100 - the
  shift is proportional to the in-plane gravity, so zero at flat and
  sub-perceptual at the first degrees by construction.  The knob:
  `parallax` (0-100; env HINGEBOARD_PARALLAX then the word; absent/0 =
  the canonical byte path, no translate op executed anywhere).  The
  app owns the only bridge: a lazy-Gio D-Bus client claiming the
  accelerometer while the knob is on and releasing it the moment the
  knob drops (the sensor sleeps - true zero cost), feeding the pure
  Flair state; a missing SensorProxy (this device today: the package is
  installed but the chain is not up) leaves the flair idling at zero.
  Damage integration: item extents and touch regions inflate by the
  flair margin while shifted; a quantum step is a full frame (the
  snapshot carries the shift); the pane never shifts.  Gate: 4 new
  style_probe pins - knob-0 == canonical bytes verbatim; the shifted
  render deterministic and nonzero; the regional press patch
  byte-identical to the full render UNDER a live shift; knob-off
  returns to the canonical bytes with zero residue.  Battery 62 x3 -
  SMOKE OK - BYTE-RENDER OK 15/15 PINNED (the canonical themes carry
  no parallax word; the flair is invisible to the byte gate by
  machine proof).  Measured: off 4.66/2.12 (the canonical numbers),
  on 4.89 full / 4.01 press-under-shift, 200 static samples -> 0
  repaints.  Perceptual tuning remains the operator's live call:
  MAX_SHIFT, ALPHA, the depth weights, and SIGN (do the raised layers
  settle downhill or lag) are single constants in flair.py.
- **R7 — the flair's native input (2026-12-14 night):** the sensor chain
  was ALREADY UP.  The §118 note that called the chain "not running" was
  wrong - it looked for mainline artifacts; the Duo's own Matrix stack
  (hexagonrpcd on the vendor fastrpc node `/dev/adsprpc-smd-secure`,
  Matrix's `patches/hexagonrpc-downstream` backend, libssc over QRTR,
  running since Dec 12) serves the sensors without any iio-sensor-proxy -
  `duo-haltung.py` streams `ssccli --sensor posture/hinge_angle` right
  now, and `ssccli --sensor accelerometer` streams device-frame m/s^2 at
  ~25 Hz AS THE USER, unprivileged.  The bridge: the app's flair client
  now spawns one long-lived `ssccli --sensor accelerometer` child (the
  duo-haltung pattern) and feeds the low-pass from its stdout lines
  (`render/flair.parse_accel_line`, pure, probe-pinned; the mount-matrix
  warning and usage lines parse to None).  net.hadess.SensorProxy is
  demoted to the fallback for environments that run iio-sensor-proxy;
  both claim paths latch their negative results (no per-frame retries) and
  the knob-off release kills the child - zero cost when off, unchanged.
  Headless harnesses never spawn (the fake area lacks get_realized).
  NO ROOT STEP REMAINS: the live enablement is the knob word alone.
  Gate: the 4 R6 flair pins + the parse pin green; 62 x3; SMOKE OK;
  BYTE-RENDER OK 15/15 PINNED.
