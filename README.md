# Hingeboard

Laptop mode for a two-screen phone. One screen becomes a permanent on-screen keyboard; the other becomes the
desktop, driven like a laptop: its touchscreen turns into a touchpad (relative pointer, tap to click, two-finger
scroll, pinch to zoom).

Built for the Microsoft Surface Duo (first generation) running mainline Linux with postmarketOS and Phosh. Screen
names and touch devices are settings, so other dual-screen devices can use it.

## This fork: `matrix-duo`

Fork of [brysonwf/hingeboard](https://github.com/brysonwf/hingeboard), tracking a Surface Duo running the
matrix-duo image (niri on Fedora aarch64). The `matrix-duo` branch adds, on top of upstream:

- `HINGEBOARD_HEIGHT` — keep the keyboard on a bottom strip and tell windows to reserve that strip.
- `HINGEBOARD_LAYER` — layer-shell level per mode: overlay full screen, top for a split.
- A bar button that runs `duo-touchpad` on the opposite panel: tap starts the trackpad, tap again stops it,
  a long press starts the positional (absolute) mode instead. Orange = trackpad, purple = positional.
- A **hover** bar button: hold it while touching the pad and the pointer moves, but `duo-touchpad` emits no
  clicks, no buttons and no wheel scroll; the bar's own mouse buttons still work. The current contact stays
  move-only until the finger lifts, so a modal operator (e.g. a Blender pie-menu command) cannot receive a
  surprise click when hover is released before the finger.
- A dock-aware landscape strip: the supervisor keeps the Matrix dock's 66 logical-px reserve free below
  Hingeboard instead of covering it; tune with `HINGEBOARD_DOCK_STRIP` (0 disables).
- An in-place geometry update: the supervisor writes
  `$XDG_RUNTIME_DIR/hingeboard.geometry` (`{"output","height","margin"}`) and sends `SIGUSR2` when only
  the height or dock margin changed, so the mapped keyboard resizes without being stopped and restarted.
  A different output still uses the normal restart path.
- `duo-touchpad` / `duo-touchpad.py` — a trackpad that does not need iptsd: it reads the panel through
  `touchfilter-<output>` when present, honours the compositor's output transform (inverted, because the digitizer
  is mounted opposite to the display), and supports relative and absolute modes. Relative mode is a laptop
  trackpad (motion never presses a button; double tap + hold drags). Absolute mode is direct touch: a still tap
  clicks, and a press + drag holds the left button from the initial touch point, with no double tap. Two-finger
  scroll, right click on a two-finger tap, and middle click on three are shared by both modes.

Everything else is upstream's. Device names, commands and rotations are environment variables
(`HINGEBOARD_*`, `DUOTOUCH_*`), so nothing here is specific to one machine beyond the defaults.

## What it does

- **Keyboard** (`hingeboard`): a full-screen GTK4 layer-shell overlay on one screen, drawn for laptop posture (hinge
  at the top). It never takes keyboard focus; keys go to the app on the other screen (or an HDMI display) through a
  virtual keyboard.
  - Standard laptop layout, latching Shift / Ctrl / Alt / Super, Caps Lock, hold to repeat.
  - Chromostereopsis keyboard (`chromo`, default): red labels and blue outlines recede on black,
    while a pressed key fills red with a red-inner/blue-outer halo so it advances; blue sticks with red
    knobs. `chromo-ice` is the pale-ice label variant. Inspired by Akiyoshi Kitaoka's
    chromostereopsis demonstrations: red advances for most viewers on black (~20% see the reverse).
  - Chromo-filled presets (`chromo-filled`, `chromo-filled-ice`): the key faces are filled with the receding
    blue instead of black; red/ice labels and a red pressed key keep the depth. The blue face is inset with a
    black ring before the outline and the labels carry black halos, so red and blue are always separated by
    black spacing — the spacing in the reference's figures is what drives the effect. The black dither cuts
    further gaps through the fields. The filled style is on trial; the outline styles remain the safe ones.
  - `chromo-vibrant-raised`: the original all-key inversion. Idle keys rest in the pressed/active look
    (vibrant red face, white label); pressing a key shows the inactive look (blue face, red label). The
    press backlight still fires normally.
  - `chromo-raised` (incomplete — still being tuned): the corrected raised theme. Letter keys keep the same vibrant red/white idle and
    blue/red press. Non-letter keys rest in the lower-value red face. Caps, Shift, Ctrl, Super and Alt
    rest popped out like the letter keys (vibrant red face, white label); while active/latched they stay
    depressed in the letter-pressed look — vibrant blue face, bright red label — until their release
    condition, with the press backlight firing normally.
  - Earlier glow styles remain selectable with `HINGEBOARD_GLOW`: `cool-white-noise`, `cool-white`, `white`,
    `amber`; the grain follows each key's shape so a wide key stays even.
  - **Noise / Erosion** (black-cell dither): a tiled irregular black-cell grain (32% density) cuts into
    labels, outlines, bar icons, sticks and active fills while the black background stays
    black — the black gaps in Kitaoka's speckled fields. 0.1–1 is the sane **Noise** (fine grain, float
    cells; **0.6 default on chromo themes (outline and filled), 0 everywhere else**); anything above 1 is the coarse **Erosion** (the novelty). `HINGEBOARD_NOISE`/`~/.config/hingeboard/noise`
    picks the noise cell, `HINGEBOARD_EROSION`/`erosion` the erosion cell; 0/off. Noise is available on every
    theme, past and future; only chromo themes default to it, and a future non-chromo theme
    stays at 0 unless it is set explicitly. Legibility degrades as it coarsens.
    The dither is a global pass, independent of `HINGEBOARD_GLOW`: it applies to every style, past and future.
    The top bar follows the selected theme by default: its idle icons use the theme's foreground colour and
    the dither covers it. `HINGEBOARD_BAR_THEME=0` (or `~/.config/hingeboard/bar-theme` = `0`) keeps the bar
    neutral — white icons, no dither — while the keyboard keeps the theme. The mic/touchpad/hover state
    colours stay functional. Labels and arrow chevrons are drawn before the dither by default, so the filled
    font picks up the texture; `HINGEBOARD_FONT_MASK=1` (or `~/.config/hingeboard/font-mask` = `1`) draws them
    after the dither for a clean font.
  - Gamepad mode: D-pad, A B X Y, L R, Select / Start as a virtual gamepad, multi-touch.
  - Microphone key: offline dictation with Vosk (`hingeboard-dictate.py`); nothing leaves the device.
  - Exit puts both screens back to phone mode. Its confirm panel is `Switch | Cancel | Settings`;
    **Settings** opens an Appearance pane — a theme carousel with a live mini-key preview, Noise and
    Erosion steppers, and bar-theme / font-mask toggles. Every control writes its one-word file in
    `~/.config/hingeboard/` and applies without a restart; an active `HINGEBOARD_*` variable shows as
    an override badge and is not fought. See [docs/settings.md](docs/settings.md).
- **Display modes** (`hingeboard-display-mode keyboard|phone`): while the keyboard runs, the other screen becomes
  Phosh's primary display in landscape.
- **Touchpad** (`hingeboard-touchpad.py`, upstream): grabs one screen's touchscreen and drives a virtual mouse.
  - 1 finger: move, tap = click. 2 fingers: tap = right click, move = scroll, pinch = zoom.
  - On this fork the working path is `duo-touchpad` (above), which adds the mode-specific drag behavior; the
    upstream script's `g["drag"]` flag is declared but never set in this copy.
- **Laptop session** (`hingeboard-session desktop|phone`): switches the whole graphical session between Phosh and a
  labwc + LXQt desktop (keyboard on one screen, landscape desktop and touchpad on the other). The "Hingeboard"
  app launcher starts it; Exit on the keyboard comes back.
- **Swap and flip** (laptop session): two keyboard buttons. Swap moves the keyboard to the other screen and the
  desktop to this one; flip turns both upside down. The choice is remembered (`~/.config/hingeboard/layout`).
- **TV / monitor** (laptop session): an external display mirrors the desktop screen by default. A screens button
  appears on the keyboard while one is connected; it switches to **TV only**, where the phone's desktop screen turns
  off and stays a touchpad, and the desktop and pointer live on the TV alone (and back).
- **Dock watcher** (`hingeboard-dock-watch`): plugging in a USB-C dock (DisplayPort / HDMI) while in Phosh switches
  to the laptop session.
- **Layout packs** (this fork): whole-screen overlays described in JSON files — a grid of buttons, free-positioned
  buttons and sticks, or both. Users can add their own under `~/.config/hingeboard/packs/`; a pack can hold keys,
  mouse buttons, pointer motion, text, macros and commands, and can switch to another pack. `blender`, `blender-nav`
  (the keyboard plus an F1–F12 row and a viewport-stick strip), `blender-focus` (navigation sticks + a Blender hotkey grid),
  `quake-brush` (the TrenchBroom pad as data) and `terminal` ship as examples. See `docs/layout-packs.md`.

## Layout packs

    hb-packs list                    # what is installed and where it came from
    hb-packs validate                # the files the app would load
    hb-packs new my-task             # starter file in ~/.config/hingeboard/packs
    hb-packs use my-task --reload    # select it; SIGUSR1 re-reads a running keyboard

A pack opens with the grid button in its bar: it picks the pack matching the app
in front (TrenchBroom → `quake-brush`, Blender → `blender-nav`, a terminal →
`terminal`) and falls back to the last pack. The same button toggles back to plain
typing, so leaving is never a one-way door. The selection is remembered.
`HINGEBOARD_MODE=keys|pad` still forces the built-in modes. Packs can inherit
(`extends`), carry `match` rules for a window's app-id, and Squeekboard YAML
layouts can be imported one view at a time (`hb-packs import-squeekboard`).

## Requirements

postmarketOS (Alpine) with Phosh. Packages:

    apk add py3-gobject3 py3-cairo py3-evdev gtk4-layer-shell wlr-randr doas
    apk add labwc lxqt-panel pcmanfm-qt lxqt-powermanagement breeze-icons wl-mirror   # laptop session
    apk add py3-vosk-api vosk-model-small-en-us                                # dictation (optional)

Debian (trixie or newer, tested with Plasma Mobile on the Surface Duo):

    apt install python3-gi python3-gi-cairo python3-cairo python3-evdev gir1.2-gtk-4.0 \
        gir1.2-gtk4layershell-1.0 libgtk4-layer-shell0 wlr-randr opendoas
    apt install labwc lxqt-panel pcmanfm-qt wl-mirror                          # laptop session

(The keyboard preloads gtk4-layer-shell itself; on Debian the library is in the multiarch directory.)

The session user must be in the `input` group (the udev rule gives it `/dev/uinput`). On the Surface Duo the
touchscreens come from iptsd (multitouch) and the Duo's touch driver.

## Install

On the device, as root:

    sh install.sh                 # everything
    sh install.sh --no-desktop    # keyboard, touchpad and dock watcher only

Into a mounted root from another system: `ROOT=/mnt/root sh install.sh`. The session user defaults to `user`
(postmarketOS's default); set `HB_USER=name` otherwise. `hingeboard-session` restarts tinydm and ends that user's
processes when it switches sessions.

`install.sh` refuses to overwrite an existing `/usr/local/bin/duo-touchpad` that is not this fork's shell
wrapper (some matrix-duo images ship an older C binary and a `duo-touchpad@.service` under that name). The
installer stops before writing anything; back up or remove that binary first, use the `~/.local/bin` symlink, or
install the wrapper manually under another name and set `HINGEBOARD_TOUCHPAD`.

The programs go to `/usr/local/bin`; `install.sh` writes the small configuration files itself (uinput udev rule,
app launcher, dock-watcher autostart, session entry, doas rule, labwc and LXQt settings). Repository contents:

| File | What it is |
|---|---|
| `hingeboard` | the keyboard (Python, GTK4 layer-shell) |
| `hingeboard-touchpad.py` | touchscreen to touchpad |
| `duo-touchpad`, `duo-touchpad.py` | the fork's relative/absolute touchpad and its control wrapper |
| `hingeboard-display-mode` | phone / keyboard display layout (Phosh) |
| `hingeboard-dictate.py` | offline dictation for the microphone key |
| `hingeboard-dock-watch` | dock plugged in = keyboard mode |
| `hingeboard-session` | the laptop session: switch, start, layout (swap / flip), external display |
| `install.sh`, `README.md`, `LICENSE` | |

## Settings

Environment variables for `hingeboard` (defaults are the Surface Duo's):

| Variable | Default | Meaning |
|---|---|---|
| `HINGEBOARD_OUTPUT` | `DSI-1` | the keyboard screen |
| `HINGEBOARD_OTHER` | `DSI-2` | the screen that becomes the desktop |
| `HINGEBOARD_OTHER_TOUCH` | `045E:0C01` | that screen's touchscreen (vendor:product) |
| `HINGEBOARD_ROTATE` | `90` | 0 = portrait, 90 = laptop posture |
| `HINGEBOARD_HEIGHT` | `1` | keyboard height as a screen fraction; values below 1 reserve a bottom strip |
| `HINGEBOARD_BOTTOM_MARGIN` | `0` | logical px between that strip and the bottom edge; used to clear the Matrix dock |
| `HINGEBOARD_MODE` | `keys` | start in `keys` or `pad` (gamepad) mode |
| `HINGEBOARD_TOP_PAD` | `0.14` | free space above the keys (fraction of the screen) |
| `HINGEBOARD_RAW_TOUCH` | unset | opt-in WIP: grab this touchscreen directly instead of relying on compositor touch delivery |
| `HINGEBOARD_RAW_MIRROR_X` | off | WIP raw-touch axis mirror; only meaningful with `HINGEBOARD_RAW_TOUCH` |
| `HINGEBOARD_NO_RAW` | off | never grab a touchscreen directly |
| `HINGEBOARD_GAP` | `3.5` | space around each key (logical px) |
| `HINGEBOARD_GLOW` | `chromo` | keyboard style: `chromo`, `chromo-ice`, `chromo-filled`, `chromo-filled-ice`, `chromo-vibrant-raised`, `chromo-raised`, `chromo-wave`, `chromo-tide`, `chromo-key`, `chromo-red`, `cool-white-noise`, `cool-white`, `white`, `amber` |
| `HINGEBOARD_GRAD_ORIENT` | `tide` | gradient faces' starting orientation: `tide` (chromo-tide's own diagonal phase step; a legacy `wave` reads as `tide`), clean-start `horizontal` / `vertical` (entering either zeroes the angle and origin), `concentric` (§103/§104: the glow's shape — the same ramp stops as inset rounded-rect fills, banded rings that follow each face's own outline), or `contour` (§107: the Cornsweet center on the boundary edge — a smooth edge-anchored rise onto the plateau) |
| `HINGEBOARD_GRAD_ANGLE` | `0` | the rotation joystick's angle around the gradient origin, whole degrees 0–359 |
| `HINGEBOARD_GRAD_ORIGIN` | `0,0` | the origin joystick's offset of the gradient's centre, face-relative `x,y` fractions clamped to ±0.5 |
| `HINGEBOARD_GRAD_BLEND` | `normal` | how the gradient composites over the flat base fill: `normal` (replaces), `multiply`, `overlay`, `screen`, `hue`, `hsl` (the HSL luminosity transfer), `hardmix`, `pinlight` (the last two per-pixel — cairo has no operator for them) |
| `HINGEBOARD_GRAD_FLIP` | off | mirror every gradient unit: the ramp's polarity reverses ("dark to light" ↔ "light to dark"); not a blend mode |
| `HINGEBOARD_GRAD_INVERT` | off | §98/§101: mirror the gradient's OWN features WITHIN the base's own hue — the light plateau becomes a shade (base scaled down), the dip's floor a highlight toward white — rising back onto the untouched base; no per-channel complement anywhere, so the hue can never leave the fill's colour (Sheen/Trough scale the mirrored excursions); not a blend mode |
| `HINGEBOARD_GRAD_ADV` | off | §99: `on` exposes the Gradient pane's Advanced block (Alpha, Trough, Hue/Sat/Val steppers) |
| `HINGEBOARD_GRAD_ALPHA` | 100 | §99, Advanced: the whole gradient layer's transparency, 5–100% step 10 — a partial-alpha normal-mode flow reads as a tint over the base |
| `HINGEBOARD_GRAD_TROUGH` | 100 | §99, Advanced: the dip's depth, 0–100% step 10 — 100 the canonical 0.55 trough, 0 no dip at all |
| `HINGEBOARD_GRAD_LIGHT` | 100 | §100, Advanced: the light plateau's wash toward white, 0–100% step 10 — 100 the canonical 0.62 lerp (the section whose pale tint reads as the normal-mode hue shift), 0 the plateau AT the theme's own colour: no hue shift at all |
| `HINGEBOARD_GRAD_HUE` | 0 | §102, Advanced: the SHEEN's own hue, −180..180 step 15 — rotates only the gradient's light plateau (the shade under invert too); the fill, the trough and the rest of the theme stay verbatim |
| `HINGEBOARD_GRAD_SAT` | 0 | §102, Advanced: the sheen's saturation, −100..100 step 10 |
| `HINGEBOARD_GRAD_VAL` | 0 | §102, Advanced: the sheen's value, −100..100 step 10 multiplicative |
| `HINGEBOARD_GRAD_SPREAD` | 100 | §105/§106: the ramp's spread — a THIRD JOYSTICK beside angle and origin (x-axis: left 50, centre 100, right **500**, snapped to 10s; §106b's stiffness means full range needs dragging past the ring's drawn edge, and the angle/origin settle in fine 1-degree / 0.01 steps).  Every stop position scales around the midline: above 100 the transition zone widens (the plateaus shrink, the dip band spreads), below 100 it tightens; 100 (or the absent word) is the Cornsweet tightness, byte-identical on every style — tide, horizontal, vertical, concentric alike |
| `HINGEBOARD_GLOW_POWER` | 1.0 | the pressed-key backlight's intensity, a multiplier on the glow presets' alphas: 0 (or `off`) kills the bleed entirely, 2.0 doubles it; the Appearance pane's Glow stepper |
| `HINGEBOARD_GLOW_SIZE` | 1.0 | the pressed-key backlight's reach, a multiplier on the glow presets' spans: 0.5 hugs the key, 2.5 washes the neighbourhood; the Appearance pane's Size stepper |
| `HINGEBOARD_GRAD_ORIENT` | `tide*` | the gradient's orientation and its switch: `tide` (chromo-tide's own), `horizontal`, `vertical`, `concentric`, `contour` — or `off`, the gradient disabled for that theme (every theme can now switch gradients on and off; a theme that never had the flow starts `off`, rendering exactly as before); the Gradient pane's Orient cycle: tide → horizontal → vertical → concentric → off.  `concentric` (§103/§104) references the pressed-key glow's shape: the very same ramp stops mapped as **inset rounded-rect fills — rings that FOLLOW each face's own outline** (distance-from-edge governs, corners included; r1 = the face's short half-axis so the full ramp completes inside every key), the per-key phase stepping each ring's start so the rings drift like the tide's wave; the ORIGIN stick rides the ring start at DOUBLE weight (§106c — concentric only; the linear modes keep their single-weight centre shift).  `contour` (§107) is the companion the operator named: the Cornsweet ramp's CENTER — the trough — lands directly on the fill's boundary edge, the interior rising smoothly onto the plateau (the base unflipped, the LIGHT plateau flipped — the polarity mirror behaving exactly as the other gradients' toggle); the angle/origin move the landing inward at single weight; BOTH modes reach the fill's boundary — the rings' rim is the base, the contour's rim is the trough |
| `face-fill` | canonical | §90's fill knob: the chromo look's face fill as a setting — `on` gains the filled look, `off` drops a filled theme to outline, an absent word is the theme's **canonical** state (the outline look is one tap away and never lost). Orthogonal to the gradient (which paints its own faces and needs no fill permission), so the four looks per chromo theme — outline, outline+gradient, filled, filled+gradient — are all reachable. Inert on the non-chromo themes; the Appearance pane's Face toggle; env `HINGEBOARD_FACE_FILL` |
| `hue` / `sat` / `val` | `0` | §92's HSV offsets: the theme's palette as **Hue / Saturation / Value** adjustments — `hue` −180..180 (the wheel wraps), `sat` and `val` −100..100 (saturation clamps, value scales multiplicatively). **Zero — the absent word — is the theme's own palette**, returned verbatim with no float drift, and Revert restores it. The shift carries the whole chromo palette (`c_base`, `c_base_dim`, `c_accent`, `c_accent_dim`) and the pressed-key backlight follows; the Colors pane's steppers, with the theme-elements preview showing the shifted palette live; envs `HINGEBOARD_HUE` / `_SAT` / `_VAL` |
| `composite` | `off` | §91's captured-glass knob: **on**, the OSK's backdrop becomes a **captured desktop still** — at every launch that wants it, `grim` photographs the keyboard's output *while the window is still unmapped* (the shot has no keyboard in it), the window's own rect is cropped (the top `height`-fraction of the displayed output, from the geometry file), and the still replaces the flat black backdrop at exactly the desktop's own scale — **the gradient and its blend modes then act on the wallpaper's own pixels**. A still, not live video (per-frame capture is too heavy for this panel); the opacity knob is inert while the still is the backdrop; without a capture the toggle reads "(no capture)" and the backdrop falls back to flat black. The Appearance pane's Composite toggle; env `HINGEBOARD_COMPOSITE`; the still lives at `~/.cache/hingeboard/composite.png` |
| `opacity` | `100` | the OSK backdrop's alpha: **10–100 step 10**, 100 the opaque default — the compositor shows the desktop through the thinned backdrop (the outline themes' empty faces become the glass). The theme's own ink (chromo fills, flow faces, edges, labels) stays opaque; inert while `composite` is on; the Appearance pane's Opacity stepper; env `HINGEBOARD_OPACITY` |
| `mode` | `live` | §88/§89's two theme modes, cycled by a **tap** on the file glyph at each pane's top-left. `saved` ("pinned mode") renders the theme's **own saved store** (`saved/<theme>/` — an edit and its double-tap-hold **save affect only the theme being adjusted**; each theme's store was seeded from the operator's tuned look, so none jumps) with the whole pane in the **darker grey**; a knob there is **dirty — orange — only while it DIFFERS from the written store** (§96: an edit stepped back to the stored value un-marks; a removal against a stored word is a pending change; only genuinely changed knobs light, no group firing) and writes **nothing** — an app close discards unsaved edits. `live` renders the shared one-word pool — all-white, edits at once and **stateful across all themes** — with the **actively-set toggles stroked blue**. The root Appearance preview paints the flow on every resting face when the gradient is active (mask parity, pressed cell flat), so you can see it's on without entering the Gradient pane |
| `HINGEBOARD_NOISE` | `0.6*` | fine Noise cell px: 0.1–2; 0/off; *default 0.6 on chromo themes, 0 on every other theme |
| `HINGEBOARD_EROSION` | `0` | the second dither layer's cell px: 0.5–8; 0/off — with Noise (0.1–2) these are two free layers, not a fine/coarse split |
| `HINGEBOARD_BAR_THEME` | `1` | top bar follows the theme's colour and dither; `0`/`off`/`plain` keeps it neutral and dither-free |
| `HINGEBOARD_FONT_MASK` | `off` | which dither layers the label/chevron ink is protected from: `off` (default), `noise`, `erosion` or `both` (a legacy `1` reads as `both`); a named layer is clipped out of every ink box, the others still cut the font |
| `HINGEBOARD_FILL_MASK` | `off` | which dither layers the key cells are cleaned of: `off` (default), `noise`, `erosion` or `both` (a legacy `1` reads as `both`); a named layer is clipped out of every key-like cell **minus the label/chevron ink** (the font mask owns the ink) and out of the bar entirely — the grain then lives in the gaps, the cell borders and, unless the font mask names the layer too, the glyphs |
| `HINGEBOARD_LATCH` | off | start with mods latched, e.g. `shift,ctrl,alt,caps` (test/debug) |
| `HINGEBOARD_WINDOWS` | off | show a row of open windows on the keyboard |
| `HINGEBOARD_DISPLAY_TRANSFORM` | `3` | rotation of the desktop screen in keyboard mode (3 = 270) |
| `HINGEBOARD_DEBUG` | off | print every touch and its hit test |

`HINGEBOARD_GLOW` is read at startup: the environment wins, then a one-word
`~/.config/hingeboard/glow`. Use the file for a dock pin, which does not inherit a shell's
environment. `chromo` is the default; `chromo-ice` is the pale-ice label variant; `chromo-filled` and
`chromo-filled-ice` fill the key faces blue with a black ring and black label halos between red and blue;
`chromo-vibrant-raised` inverts the filled resting/pressed states; `chromo-raised` (incomplete) keeps the vibrant
letters, lowers the non-letter red, and pops the modifiers out until they latch.
`chromo-wave` (novelty) paints every resting filled face as one cycle of an **optimized Fraser-Wilcox Type IV** step
ramp — black, dark, base, light, repeating per key (after Akiyoshi Kitaoka's waving-illusion and rotating-snakes work:
the asymmetric light-to-black junction at each key's left edge is what drives the drift). Viewed off-centre the
keyboard appears to wave; pressed keys stay flat red for unambiguous feedback.
`chromo-tide` (novelty) is the gradient form of the same Type IV, this time measured directly off Kitaoka's
classification chart: each face is two flat plateaus — bright and base — joined by a smooth biphasic edge that dips
*below* the dark plateau at the midline cusp (the Craik–O'Brien–Cornsweet profile the chart draws as continuous
curves; the staircase is Type IIa). The unit's axis rotates with key position, the Rice wave's phase step, so the
local drift vectors travel as a wave instead of sliding one way. Pressed keys stay flat red.
`chromo-key` is chromo-tide preserved verbatim (request 2026-12-11: "copy the current active hingeboard
chromo-tide to preserve its state") — an independent preset entry with identical values, so later tide
edits leave the copy untouched; the two render byte-identically (pinned in tests/test_panels.py).
`chromo-red` is chromo-tide with the two chroma exchanged, exact same values (request 2026-12-11: "make
all that is currently blue the red and all that is red make it blue"): resting faces read the old red
(the tide's light plateau follows the red base), labels and pressed faces the old blue, and the
backlight follows the pressed face. Every chromo draw site reads the palette through Style fields
(`c_base`/`c_base_dim`/`c_accent`/`c_accent_dim`), so the whole board inverts together — faces, edges,
labels, sticks, the D-pad, the glow bands, the ink pads — while every other theme keeps the classic
pair and renders byte-identically.
**Settings → Appearance → Gradient** is the gradient engine's pane: the theme preview on top, then two
**joysticks** and an **Orient** toggle. The *rotate* joystick spins the gradient axis around its origin
(drag live, written on release; 0° right, 90° up; a dead centre keeps the angle). The *origin* joystick
moves the gradient's centre within each face (face-relative ±0.5 — full push parks the transition on the
key's edge; a centre tap recentres). The toggle cycles `tide` (the phase-stepping above, the theme's own
name) → `horizontal` → `vertical`, and the latter two are **clean starts**: entering them zeroes the
angle and origin, so they begin exactly horizontal / vertical regardless of the tide's state. All three
knobs persist (`grad-orient` / `grad-angle` / `grad-origin`); the defaults reproduce the landed theme exactly.
A fourth knob sits beside Orient: **Blend** cycles `normal` (the gradient replaces the base fill, the
landed look) → `multiply` → `overlay` → `screen` → `hue` → `hsl` → `hardmix` → `pinlight` — how the
gradient composites *over* the flat base (`grad-blend`): multiply keeps only the base's own hues
deepened, screen lifts the darks, overlay is driven by the backdrop so the dark chromo base takes its
multiply side, hue flattens to the base's luminosity, **hsl is the HSL luminosity transfer — the
gradient's lightness painted in the theme's own colour**, hardmix posterizes (over this base it
collapse to pure blue), pinlight clamps on the base's side (`min(src, 2·base)`). hardmix and pinlight
have no cairo operator — they run per-pixel on a scratch pair. Beside Blend, **Flip** mirrors every
unit (the ramp's polarity reverses, Kitaoka's "dark to light" ↔ "light to dark"; `grad-flip`) and
**Invert** complements the gradient's OWN features — the light plateau and the trough — rising
smoothly back onto the **untouched base** (the dark plateau IS the fill; `grad-invert`) — polarity
and colour toggles, not blend modes. Beside them sits **Adv** (§99): a tap exposes the pane's
**Advanced block** (the `grad-adv` word persists the reveal) — the joystick row steps aside and
two dense rows appear: **Alpha** (`grad-alpha`, 5–100%) — the whole gradient layer's transparency,
so a normal-mode flow reads as a tint instead of the stark complement — **Trough**
(`grad-trough`, 0–100%) — the dip's depth scaled toward the base, 0 = no dip at all — **Sheen**
(`grad-light`, 0–100%) — the light plateau's wash toward white, the very section whose pale tint
reads as the normal-mode hue shift: 100 is the canonical 0.62 lerp, 0 lands the plateau AT the
theme's own colour (§100) — and **Spread** (`grad-spread`, 50–200%): the ramp's own tightness,
every stop position scaling around the midline — widen the transition zone or return to the
Cornsweet tightness, one knob for every style (§105).  In concentric the **angle and origin
joysticks move the gradient inwards** — the phase steps the ring start and the origin's stick adds
to it.  Then **Hue/Sat/Val** steppers tuning ONLY the sheen (§102: the
`grad-hue`/`grad-sat`/`grad-val` words — the light plateau's own HSV, the fill and the rest of
the theme verbatim; the same ids in the Colors pane stay the theme-wide shift). One more tap hides the block and the stick returns; the absent words are the canonical
look, byte-for-byte. Revert cancels the pane's edits including these. The pane's preview is the
engine's own: a letter, a dim key, a mode
key and a wide (space-like) face, each rendered exactly as the board renders it — every element the
gradient affects, and nothing it does not (no pressed cell, no dither). The Appearance pane's preview,
in turn, renders the full theme *including* both dither layers — Noise and Erosion live through the
steppers, with the same fill/font mask parity the board applies (request 2026-12-10: "the
appearance preview does not show noise or erosion show both") — and the pressed cell's backlight
bleed, live through the pane's Glow and Size steppers (request 2026-12-10: "expose the backlight
glow around pressed keys to settings. the user should be able to control intensity and size").
Both knobs are multipliers on the glow presets' constants — `glow-power` 0–2 (0 writes the explicit
word `off` and kills the bleed), `glow-size` 0.5–2.5 — so the defaults reproduce the landed look
byte-identically; the Noise and Erosion steppers share their row, Glow and Size the next. Above
Erosion 1.5 the coarse layer also steps around the press itself: every grabbed key and the bleed it
casts are carved out of the erosion pass (request 2026-12-10: "backlight glow and grabbed / pressed
key should ignore erosion above 1.5") — the press feedback reads as a smooth backlight, not a holed
stencil — while the fine grades (≤ 1.5) still grain the face, and resting keys keep the layer at
every grade. The carve hugs the press: the grabbed face plus a 5 px seam ring, never the glow's full
radius — a radius-sized carve read as a hard-edged clean rectangle reaching into the neighbours'
faces, flickering with every press (operator 2026-12-10: "affects erosion in its range / radius
making for a jarring visual"); the bleed's dim tail tolerates the grain, the face and its bright
seam do not.
`HINGEBOARD_NOISE` is the sane fine grain
(0.1–2, default 0.6 for chromo themes and 0 otherwise, the random cells stay irregular); `HINGEBOARD_EROSION` is the second dither layer (0.5–8); 0 is off.
The two are independent knobs: both may be active at once and their black cells union into one texture. `HINGEBOARD_FONT_MASK`
and `HINGEBOARD_FILL_MASK` are **layer sets** — a comma list of `noise`, `erosion`, `gradient` (the old words
`off`/`noise`/`erosion`/`both`/`1` still read as the same sets): the font mask clips its layers out of every
label/chevron ink box — a masked **gradient** turns each ink box into a flat base-fill pad, the legibility rescue for
the illusion themes; the fill mask clips its layers out of every key-like cell **minus the ink** and out of the bar
entirely — the regions are orthogonal, so a fill-masked layer still cuts the glyphs unless the font mask names it too
(a fill-masked gradient survives only under the glyphs). The Appearance pane's mask row is per-layer chips: one tap
flips one layer in the element's set, and a fourth layer joins by adding a chip, not cycle stops. Both panes carry a
**Revert** (restores the pane's knobs as they were on entry) and the Gradient pane's **Back** returns to Appearance.
The one-word files
`noise`/`erosion`/`font-mask`/`fill-mask` are the dock-pin equivalents. `HINGEBOARD_LATCH` latches
mods at startup for a visual test (`caps,shift,ctrl,alt,super`); tap a mod key to clear it.

`hingeboard-touchpad.py --help` lists the touchpad's options (device, rotation, gain, zoom style).

Raw keyboard touch is opt-in and still work in progress. The default path is the
compositor's touch delivery; `HINGEBOARD_RAW_TOUCH` currently has no complete
orientation mapping and must not be enabled by default.

Environment variables for `duo-touchpad` (raw pixels are digitizer pixels; on the Duo 1 raw px is about
0.063 mm):

| Variable | Default | Meaning |
|---|---|---|
| `DUOTOUCH_MODE` | `relative` | `relative` trackpad or `absolute` direct touch |
| `DUOTOUCH_GAIN` | `1.0` | relative pointer speed, 1.0 = 1:1 physical distance |
| `DUOTOUCH_ROTATE` | auto | force the digitizer rotation (`0`, `90`, `180`, `270`) |
| `DUOTOUCH_TAP_MOVE` | `30` | maximum raw-px excursion still counted as a tap |
| `DUOTOUCH_TAP_TIME` | `0.35` | maximum seconds a contact may last and still be a tap |
| `DUOTOUCH_DOUBLE_GAP` | `0.50` | seconds between two taps that arms a relative-mode drag |
| `DUOTOUCH_DRAG_SLOP` | `30` | raw-px movement that starts a relative-mode double-tap drag |
| `DUOTOUCH_OUTPUT_RECT` | — | `x,y,w,h,scale[,transform]` for the panel when the compositor is not niri |
| `DUOTOUCH_LAYOUT_SIZE` | — | `w,h` of the whole output layout when the compositor is not niri; absolute mode needs this (or niri) |

`duo-touchpad start|stop|toggle|mode|rotate|status` controls it from a shell; the bar button uses the same
wrapper.

In absolute mode “no double tap” means no double-tap-drag: a press-drag holds the button directly. A double
click is still two clicks, exactly as on any mouse.

Hold the bar's **hover** button to move the pointer without any touchpad-synthesized button, click or wheel
event. Release it and the current contact stays move-only until it lifts; the next contact is normal again. The
bar's own left/right buttons are unaffected, so use hover to drive a modal operator and a bar click to confirm
it. The latch is published as `$XDG_RUNTIME_DIR/duotouchpad.hover`; the bar refreshes it while held and
`duo-touchpad` ignores a stale latch (bar exited) after 0.8 s.

The laptop session treats `HINGEBOARD_OUTPUT` / `HINGEBOARD_OTHER` as screens A and B (the keyboard starts on A)
and their touchscreens as `HINGEBOARD_KB_TOUCH` (default `IPTSD Virtual Touchscreen 045E:0C02`) and
`HINGEBOARD_OTHER_TOUCH_NAME` (default `IPTSD Virtual Touchscreen 045E:0C01`); swap and flip work from those.

## License

GPL-2.0-or-later (see [LICENSE](LICENSE) for the GPL version 2 text; each file has an SPDX line).

## How this was made

Written by Claude (Anthropic's AI) working on the phone end to end, with Bryson directing and testing.
