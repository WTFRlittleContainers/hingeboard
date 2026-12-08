# Layout packs

A **pack** is one JSON file that describes a whole-screen overlay for
Hingeboard: a grid of buttons (like the keyboard), free-positioned controls
(like the gamepad), or both. Every control carries an action — tap a key, hold
a key, hold a mouse button, drive the pointer with a stick, type text, run a
command, or switch to another pack.

The motivating case is the TrenchBroom pad (`~/Games/quakedev/scripts/tb-pad.py`):
a daemon that reads Hingeboard's virtual gamepad with evdev and re-emits
keyboard and mouse events. All of that behaviour — held WASD on the left stick,
mouselook with the right button held, a tool d-pad — is *data* in a pack, so the
bridge stops being a separate program. The same mechanism is what the media pad
mode hinted at: any task can have its own surface, and users can write it.

## What lives where

| Path | Purpose |
|---|---|
| `<repo>/packs/*.json` | packs shipped with Hingeboard (`blender`, `quake-brush`, `terminal`) |
| `/usr/share/hingeboard/packs/*.json` | system-wide packs |
| `~/.config/hingeboard/packs/*.json` | user packs; same id overrides a shipped one |

Search order is lowest to highest priority, so a user file with the id
`quake-brush` replaces the shipped one without touching the repo.

The selected pack is remembered in `$XDG_STATE_HOME/hingeboard/pack`
(`~/.local/state/hingeboard/pack`). `HINGEBOARD_MODE=keys|pad` still wins over
the remembered pack; `HINGEBOARD_PACK=<id>` forces one at start.

## Prior art we borrow from

Nothing below is copied into this tree: the licences are incompatible with
Hingeboard's GPL-2.0-or-later, and the point is the *shape* of the feature, not
the code. The one exception is the Squeekboard **importer**, which converts a
layout the user already has on disk at runtime; it ships no third-party data.

| Project | What it proves | What we took |
|---|---|---|
| **Squeekboard** (Phosh OSK) | Layouts as data: `outlines` for proportional widths, named `buttons`, `views` as pages, `action: set_view` to switch, user overrides in a directory, plus a `test_layout` validator | Grid rows with width units; a validator (`hb-packs validate`); user packs override shipped ones; per-pack action verbs. Squeekboard has no live editor and no app-aware switching — so do we, yet. |
| **Steam Input** | Action **sets** (one active, wholesale replace) and **layers** (incremental overlay), plus per-game configurations and "mode shifts" | `extends` for pack-on-pack inheritance now; layers (a held modifier that swaps a subset of buttons) are the next step. Per-app configs became `match`. |
| **AntiMicroX** | Profiles assigned to the **active window**, checked continuously; "sets" switch at runtime | `match.app_ids` / `match.titles` with a priority, so a window can select its own pack. Unlike AntiMicroX, the match is explicit and testable from the CLI (`hb-packs match`). |
| **Mantis / Panda / Octopus** (Android overlay mappers) | Users drag free-positioned buttons over an app, save a profile per game, and export it | Free-positioned `items` with fractional coordinates; profiles as files; the drag-to-place **editor** is the missing piece they get right. |
| **kanata** | Terse declarative remapping: layers, `tap-hold`, macros, `deflayermap` | Action verbs and hold semantics (`hold: true`, macros with sleeps). We do not embed a key-remapping engine; a pack emits a small effect list. |
| **Stream Deck / Touch Portal** | Task surfaces as pages of buttons with multi-actions | `pack` = page, `macro` = multi-action, `pack: next` = page cycling. |

Two deliberate refusals: no VDF/QML/config language of our own (JSON only, so a
future editor and `jq` both work), and no new daemon (the keyboard process
already owns the uinput devices).

## Format

A minimal pack:

```json
{
  "schema": 1,
  "id": "example",
  "name": "Example",
  "description": "what this surface is for",
  "match": {"app_ids": ["^Foo$"], "titles": ["Foo"], "priority": 10},
  "grid": {"gap": 3.5, "rows": [["one", "two"], ["three"]]},
  "buttons": {
    "one":   {"label": "1", "action": {"key": "KEY_1"}},
    "two":   {"label": "hold", "action": {"key": "KEY_LEFTSHIFT", "hold": true}},
    "three": {"label": "hi", "action": {"text": "hello"}}
  }
}
```

### Top level

| Key | Meaning |
|---|---|
| `schema` | `1`. A different number is an error, not a guess. |
| `id` | Lowercase `[a-z0-9_-]`, max 48 chars; defaults to the filename. |
| `name`, `description` | Shown by `hb-packs list`. |
| `extends` | Another pack id. Its `buttons` merge key-wise, `grid` options merge, and `rows`/`items` replace. Cycles are an error. |
| `base` | `"keyboard"` composes the built-in key rows with an F row and a bottom stick strip. Absent = a whole-screen pack. |
| `fkeys` | With `base: "keyboard"`, adds an F1–F12 row above the number row. |
| `stick_strip` | With `base: "keyboard"`, `{"height": 0.24}` is the fraction of the height given to the strip below the keys (0.15–0.45; default 0.24). |
| `match` | `app_ids` and `titles` are regex lists; `priority` breaks ties (higher wins). Used when the bar's single pack button opens a pack for the focused app, and by `hb-packs match`. |
| `grid` | `gap` (layout px) and `rows`. A row is a list of cells: a button id, `null`/number for a spacer, or `{"button": "id", "units": 1.5}`. |
| `buttons` | Named button definitions used by the grid. |
| `items` | Free-positioned controls (`button`, `stick`, `dpad`). |

### Geometry

- Grid cells divide the pack area by their **units**; a cell is
  `units / row_units` of the width and one row's height. This is Squeekboard's
  `outlines` idea without a separate table.
- Free items use `x`, `y` as fractions of the pack area (0..1) and `size` as a
  fraction of `min(width, height)`: a circle of radius `size`.
- Items are hit-tested **in order**, so list buttons before the large stick
  zones they sit next to. `packs/quake-brush.json` does that.
- A `dpad` is four buttons around its centre (`size * 1.12` away), each with its
  own action. Multi-touch can press two at once for diagonals; there is no
  drag-across d-pad yet (the TrenchBroom tools are safer as separate hit zones).

### Keyboard + stick strip

A pack can keep the familiar keyboard and put controls below it:

```json
{
  "schema": 1, "id": "blender-nav", "base": "keyboard",
  "fkeys": true, "stick_strip": {"height": 0.24},
  "items": [
    {"id": "orbit", "type": "zone", "x": 0.60, "y": 0.0, "w": 0.40, "h": 1.0,
     "action": {"stick": "mouse", "hold": "middle", "speed": 900, "curve": 1.5}},
    {"id": "frame", "type": "button", "label": "frame", "x": 0.44, "y": 0.72,
     "size": 0.16, "action": {"key": "KEY_KPDOT"}}
  ]
}
```

The app draws the **built-in `KEYS` rows unchanged** — same kinds, same evdev
codes, same latching and repeat path as keys mode — with an optional F1–F12 row
on top, and lays the pack's items out in a strip at the bottom. A `zone` is a
floating thumbstick like the native gamepad's: the ring appears where the thumb
lands inside the zone and disappears on release; a faint ring marks the zone
until then. That is the "keyboard above thumbsticks" arrangement rather than a
side rail.

`packs/blender-nav.json` is the first one: the right zone holds the middle mouse
button and moves the pointer (Blender's tumble), the left adds Shift for pan,
and four small buttons do zoom, frame selected and persp/ortho. The centre pad
button opens `packs/blender-focus.json`: the same two navigation sticks at the
bottom (left pan, right orbit), a **far-left column of latched Shift/Ctrl/Alt**,
and a 3x7 hotkey grid above them — transform, duplicate, delete, edit tools,
add/frame/focus, undo/redo, numpad views (1/3/7/5), a latching **M3** button and
a **back** button to the keyboard+sticks. The mods latch for the next key, exactly
like the keys keyboard. The pad is a starter set — edit its `items` for your own
most-used keys.

Blender cannot orbit and pan from two sticks at once: there is one pointer and
one modifier state, so while the pan stick holds Shift the orbit stick's middle
drag is also a pan. A fly/FPS companion pack was tried and parked: Blender's
Shift+F is taken by MACHIN3tools (it framed the selection) and the operator
search (F3 → "Fly Navigation") ran other operators instead. It is not an NDOF
device: a real SpaceMouse needs a 3Dconnexion device or a spacenav emulation
layer that uinput cannot impersonate. The stick drives the viewport under the
pointer, so tap the viewport once before tumbling.

### Actions

Exactly one verb per action:

```json
{"key": "KEY_B"}                         tap a key
{"key": "shift+KEY_EQUAL"}               tap with modifiers
{"key": "KEY_W", "hold": true}           down on press, up on release
{"mouse": "left"}                         held mouse button (default)
{"mouse": "left", "hold": false}          click
{"mouse": "middle", "toggle": true}       latch: press to hold, press again to release
{"mod": "shift"}                          latch a modifier for the next key (tap again to clear)
{"pad": "BTN_SOUTH"}                      held virtual-gamepad button
{"text": "hello"}                         type text through the keyboard
{"exec": ["playerctl", "play-pause"]}     run a command (argv list, detached)
{"pack": "next" | "keys" | "<id>"}        switch overlays
{"macro": [{"key": "KEY_1"}, {"sleep_ms": 120}, {"text": "x"}, {"pack": "blender-focus"}]}
{"nothing": true}                         a deliberately dead key
```

Key names are evdev names (`KEY_*`, `BTN_*`). When `evdev` is importable,
validation proves every name exists; otherwise it shape-checks. `exec` is a
local, user-owned config: it runs as the session user, with no shell.

### Sticks

```json
{"stick": "keys", "deadzone": 0.35, "release_margin": 0.6,
 "up": "KEY_W", "down": "KEY_S", "left": "KEY_A", "right": "KEY_D"}

{"stick": "mouse", "hold": "right", "speed": 1100, "curve": 1.7,
 "deadzone": 0.18, "release_delay_ms": 300, "invert_y": false}

{"stick": "pad", "axes": ["ABS_RX", "ABS_RY"]}
```

`keys` holds movement keys while deflected and keeps them held inside the
release margin so a key at the threshold cannot chatter. `mouse` is the
TrenchBroom look gesture: pointer motion integrated per frame, the right button
held while the stick is deflected, released `release_delay_ms` after it centres.
`pad` writes raw gamepad axes.

## How the app uses it

`hingeboard_packs.py` is GTK-free and uinput-free. It answers two questions:

- `Pack.layout(w, h)` → `(kind, code, label, x, y, w, h)` rectangles;
- `Runtime.press/release/drag/tick` → a list of **effects** such as
  `{"ev": "keytap", "code": "KEY_B", "mods": []}`.

`hingeboard` draws `pkey` (grid) and `pbtn` (free button) like keys, `pstick`
like its floating sticks, and applies effects to its existing `kbd`, `mouse`
and `pad` uinput devices. Because effects are dicts, the whole format is tested
without a compositor or a device node.

The pack bar is the keyboard bar. One grid button next to the mode switch toggles
between the keyboard and a pack: opening uses the pack matching the focused
window's app-id/title, falling back to the last pack. There are no other pack
buttons. The selection survives the supervisor's rotation restarts because it is
a state file, not a process argument.

Editing a pack while the app runs:

```sh
$EDITOR ~/.config/hingeboard/packs/quake-brush.json
hb-packs validate
hb-packs use quake-brush --reload     # SIGUSR1: re-read + redraw
```

## CLI

```
hb-packs dirs                        search path, lowest priority first
hb-packs list [--json]               packs, sources and match rules
hb-packs validate [ID ...]           the files the app would load
hb-packs show ID [--layout]          resolved pack, or its computed rectangles
hb-packs match --app-id X [--title Y]
hb-packs use ID [--reload]           remember a pack; reload running instances
hb-packs new ID                      starter pack in ~/.config/hingeboard/packs
hb-packs import-squeekboard FILE --view base --id sb-us
```

## Folding in existing layouts

Squeekboard ships hundreds of layouts (languages, `terminal`, `number`,
`emoji`). `hb-packs import-squeekboard` converts **one view** into a pack:

- `outlines[].width` becomes grid units;
- `text` becomes `{"text": ...}`;
- `keysym` and `modifier` become `{"key": ...}` (with `hold` for modifiers);
- `erase` becomes Backspace;
- view switches (`set_view`, `lock_view`) become `nothing` with a warning,
  because a pack is one surface — use `{"pack": "<id>"}` by hand if you want
  the second view as its own pack.

What it does not do: text-input hints, key repeat, long-press alternates,
layouts that rely on Squeekboard's own state. Treat an import as a starting
point, not a faithful port. Run it on your own copy of the layout; do not commit
the result to this repo (the source layouts are GPL-3.0-or-later).

## Design notes and next steps

- **Why one file per pack, not one registry:** a pack is shareable as a single
  attachment, and a broken pack is isolated to itself (`hb-packs validate`
  names it; the app skips it and keeps the keyboard).
- **Why effects instead of writing evdev directly in the module:** the module
  stays testable, and the app keeps one place that knows how to write uinput.
  It also makes a future non-uinput output (e.g. a test recorder) trivial.
- **Not done yet, in likely order:** a drag-to-place editor (Mantis's best
  feature), layers (Steam's model) for a held "shift" surface, automatic pack
  switching from the focused window's app-id (`match` is already parsed and
  tested; the app needs the niri event stream the supervisor already reads),
  per-pack bar buttons, and importing AntiMicroX `.amgp` profiles.
- **Auto-switch caution:** the supervisor restarts the app on rotation. Anything
  that selects a pack from window focus must not fight a user's manual choice,
  so the rule should be "apply a match only when the remembered pack is the
  built-in keyboard".
