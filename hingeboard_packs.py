# SPDX-License-Identifier: GPL-2.0-or-later
"""Data-driven layout packs for Hingeboard.

A pack is one JSON file describing a whole-screen overlay: a grid of buttons
(like the keyboard), free-positioned controls (like the gamepad), or both.
Every control carries an action: tap a key, hold a key, hold a mouse button,
drive the pointer with a stick, run a command, type text, or switch packs.

The module is deliberately GTK-free and uinput-free.  It answers two
questions for the UI:

    pack.layout(w, h)          -> rectangles to draw and hit-test
    runtime.press/release/drag -> a list of *effects* the UI applies

Effects are plain dicts, so the format is testable on a desktop without a
compositor or a device node.

Directories, lowest priority first (a later file with the same pack id wins):

    <repo>/packs                    packs shipped with Hingeboard
    /usr/share/hingeboard/packs     system-wide packs
    ~/.config/hingeboard/packs      user packs

Schema: see docs/layout-packs.md.
"""

from __future__ import annotations

import glob
import json
import math
import os
import re
import time

SCHEMA = 1
PACK_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
KEY_RE = re.compile(r"^(KEY|BTN)_[A-Z0-9_]+$")
MODS = {
    "shift": "KEY_LEFTSHIFT",
    "ctrl": "KEY_LEFTCTRL",
    "control": "KEY_LEFTCTRL",
    "alt": "KEY_LEFTALT",
    "meta": "KEY_LEFTMETA",
    "super": "KEY_LEFTMETA",
}
ACTIONS = ("key", "mouse", "pad", "text", "exec", "pack", "mod", "macro", "nothing")
STICK_MODES = ("keys", "mouse", "pad")
MOUSE_BUTTONS = {"left": "BTN_LEFT", "right": "BTN_RIGHT", "middle": "BTN_MIDDLE"}
DIRECTIONS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
KEY_LABELS = {
    "MINUS": "-", "EQUAL": "=", "LEFTBRACE": "[", "RIGHTBRACE": "]", "BACKSLASH": "\\",
    "SEMICOLON": ";", "APOSTROPHE": "'", "COMMA": ",", "DOT": ".", "SLASH": "/",
    "GRAVE": "`", "SPACE": "space", "ENTER": "enter", "TAB": "tab", "ESC": "esc",
    "BACKSPACE": "bksp", "LEFTSHIFT": "shift", "RIGHTSHIFT": "shift",
    "LEFTCTRL": "ctrl", "LEFTALT": "alt", "LEFTMETA": "super",
    "UP": "up", "DOWN": "down", "LEFT": "left", "RIGHT": "right",
}


class PackError(Exception):
    """A pack file is structurally unusable."""


# ---------------------------------------------------------------- key specs

def parse_keyspec(spec):
    """'KEY_B' | 'shift+KEY_EQUAL' | 'b' -> (code, (mod, ...))."""
    if not isinstance(spec, str) or not spec.strip():
        raise PackError(f"key action needs a string, got {spec!r}")
    mods, code = [], None
    for part in spec.split("+"):
        part = part.strip()
        if not part:
            raise PackError(f"empty part in key spec {spec!r}")
        if part.lower() in MODS:
            mods.append(MODS[part.lower()])
            continue
        if code is not None:
            raise PackError(f"two keys in {spec!r}; use a macro for sequences")
        name = part.upper()
        if not name.startswith(("KEY_", "BTN_")):
            name = "KEY_" + name
        if not KEY_RE.match(name):
            raise PackError(f"bad key name {part!r} in {spec!r}")
        code = name
    if code is None:
        raise PackError(f"no key in {spec!r}")
    return code, tuple(mods)


def key_label(spec):
    """A short on-screen label for a key action ('shift+KEY_EQUAL' -> '+')."""
    try:
        code, mods = parse_keyspec(spec)
    except PackError:
        return str(spec)
    suffix = code.split("_", 1)[1] if "_" in code else code
    shifted = "KEY_LEFTSHIFT" in mods
    if shifted and code == "KEY_EQUAL":
        return "+"
    if shifted and len(suffix) == 1 and suffix.isalpha():
        return suffix
    if suffix in KEY_LABELS:
        return KEY_LABELS[suffix]
    if len(suffix) == 1:
        return suffix.lower()
    return suffix.title()


def _known_key(name):
    """Prove the name exists when evdev is importable; otherwise shape-check."""
    try:
        from evdev import ecodes
    except Exception:
        return True
    return hasattr(ecodes, name)


# ---------------------------------------------------------------- actions

def _check_action(action, where, errors):
    """Validate one action dict; return its verb (or None)."""
    if not isinstance(action, dict):
        errors.append(f"{where}: action must be an object")
        return None
    verbs = [k for k in action if k in ACTIONS]
    if len(verbs) != 1:
        errors.append(f"{where}: action needs exactly one of {', '.join(ACTIONS)}")
        return None
    verb = verbs[0]
    if verb == "key":
        try:
            code, mods = parse_keyspec(action["key"])
        except PackError as ex:
            errors.append(f"{where}: {ex}")
            return verb
        for k in (code, *mods):
            if not _known_key(k):
                errors.append(f"{where}: evdev has no {k}")
    elif verb == "mouse":
        if action["mouse"] not in MOUSE_BUTTONS:
            errors.append(f"{where}: mouse must be one of {', '.join(MOUSE_BUTTONS)}")
        if "toggle" in action and action["toggle"] not in (True, 1):
            errors.append(f"{where}: toggle must be true")
    elif verb == "pad":
        if not isinstance(action["pad"], str) or not KEY_RE.match(action["pad"]) or not action["pad"].startswith("BTN_"):
            errors.append(f"{where}: pad needs a BTN_* name")
        elif not _known_key(action["pad"]):
            errors.append(f"{where}: evdev has no {action['pad']}")
    elif verb == "text":
        if not isinstance(action["text"], str):
            errors.append(f"{where}: text must be a string")
    elif verb == "exec":
        argv = action["exec"]
        if not (isinstance(argv, list) and argv and all(isinstance(a, str) for a in argv)):
            errors.append(f"{where}: exec must be a non-empty list of strings")
    elif verb == "pack":
        if not isinstance(action["pack"], str) or not action["pack"]:
            errors.append(f"{where}: pack must name a pack id, 'next' or 'keys'")
    elif verb == "mod":
        if not isinstance(action["mod"], str) or action["mod"].strip().lower() not in MODS:
            errors.append(f"{where}: mod must be one of {', '.join(sorted(set(MODS)))}")
    elif verb == "macro":
        steps = action["macro"]
        if not isinstance(steps, list) or not steps:
            errors.append(f"{where}: macro must be a non-empty list")
            return verb
        for i, step in enumerate(steps):
            if not isinstance(step, dict):
                errors.append(f"{where}: macro[{i}] must be an object")
            elif "sleep_ms" in step:
                if not isinstance(step["sleep_ms"], (int, float)) or step["sleep_ms"] < 0:
                    errors.append(f"{where}: macro[{i}].sleep_ms must be >= 0")
            elif "text" in step:
                if not isinstance(step["text"], str):
                    errors.append(f"{where}: macro[{i}].text must be a string")
            elif "exec" in step:
                _check_action({"exec": step["exec"]}, f"{where}.macro[{i}]", errors)
            elif "pack" in step:
                _check_action({"pack": step["pack"]}, f"{where}.macro[{i}]", errors)
            elif "key" in step:
                _check_action({"key": step["key"]}, f"{where}.macro[{i}]", errors)
            else:
                errors.append(f"{where}: macro[{i}] needs key, text, exec, pack or sleep_ms")
    elif verb == "nothing":
        if action["nothing"] not in (True, 1):
            errors.append(f"{where}: nothing must be true")
    return verb


# ---------------------------------------------------------------- pack

class Pack:
    def __init__(self, raw, source=""):
        self.raw = raw
        self.source = source
        self.id = raw.get("id") or ""
        self.name = raw.get("name") or self.id
        self.description = raw.get("description") or ""
        self.match = raw.get("match") or {}
        self.grid = raw.get("grid") or {}
        self.items = raw.get("items") or []
        self.buttons = raw.get("buttons") or {}
        self.base = raw.get("base") or ""
        self.fkeys = bool(raw.get("fkeys"))
        default_strip = 0.24 if self.base == "keyboard" else 0.0
        self.strip_height = float((raw.get("stick_strip") or {}).get("height", default_strip) or default_strip)
        self.actions = {}
        self._build_actions()

    # -- action map: every code the layout can emit ----------------------
    def _build_actions(self):
        self.actions = {}
        for bid, spec in self.buttons.items():
            if isinstance(spec, dict) and "action" in spec:
                self.actions[bid] = spec
        for item in self.items:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            iid = item["id"]
            if item.get("type") == "dpad":
                for d in DIRECTIONS:
                    act = (item.get("actions") or {}).get(d)
                    if isinstance(act, dict):
                        self.actions[f"{iid}.{d}"] = {"action": act,
                                                      "label": (item.get("labels") or {}).get(d)}
            elif isinstance(item.get("action"), dict):
                self.actions[iid] = {"action": item["action"], "label": item.get("label")}

    def label(self, code):
        spec = self.actions.get(code) or {}
        if spec.get("label"):
            return str(spec["label"])
        act = spec.get("action") or {}
        if "key" in act:
            return key_label(act["key"])
        if "text" in act:
            return act["text"][:8]
        if "mouse" in act:
            return {"left": "LMB", "right": "RMB", "middle": "MMB"}[act["mouse"]]
        if "pad" in act:
            return act["pad"].split("_", 1)[-1][:3]
        if "exec" in act:
            return os.path.basename(act["exec"][0])[:8]
        if "pack" in act:
            return "\u25b6\u25b6" if act["pack"] == "next" else "\u21aa"
        return code

    def action_for(self, code):
        return (self.actions.get(code) or {}).get("action")

    # -- geometry --------------------------------------------------------
    def layout(self, w, h):
        """Return (kind, code, label, x, y, w, h) rectangles inside w x h."""
        out = []
        gap = float(self.grid.get("gap", 3.5))
        rows = self.grid.get("rows") or []
        if rows:
            rh = h / len(rows)
            for r, row in enumerate(rows):
                cells = [_cell(c) for c in row]
                units = sum(u for _, u in cells) or 1.0
                kw, x = w / units, 0.0
                for bid, u in cells:
                    if bid:
                        out.append(("pkey", bid, self.label(bid),
                                    x + gap, r * rh + gap, kw * u - 2 * gap, rh - 2 * gap))
                        x += kw * u
                    else:
                        x += kw * u
        base = min(w, h)
        for item in self.items:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            s = float(item.get("size", 0.07)) * base
            cx, cy = float(item.get("x", 0.5)) * w, float(item.get("y", 0.5)) * h
            kind = item.get("type", "button")
            if kind == "zone":
                zx = float(item.get("x", 0.0)) * w
                zy = float(item.get("y", 0.0)) * h
                zw = float(item.get("w", 0.5)) * w
                zh = float(item.get("h", 1.0)) * h
                out.append(("pzone", item["id"], "", zx, zy, zw, zh))
            elif kind == "stick":
                out.append(("pstick", item["id"], "", cx - s, cy - s, 2 * s, 2 * s))
            elif kind == "dpad":
                arm = s * 1.12
                for d, (ox, oy) in DIRECTIONS.items():
                    code = f"{item['id']}.{d}"
                    if code not in self.actions:
                        continue
                    out.append(("pbtn", code, self.label(code),
                                cx + ox * arm - s, cy + oy * arm - s, 2 * s, 2 * s))
            else:
                out.append(("pbtn", item["id"], self.label(item["id"]),
                            cx - s, cy - s, 2 * s, 2 * s))
        return out


def _cell(cell):
    """A grid row entry -> (button id or None, width units)."""
    if isinstance(cell, str):
        return cell, 1.0
    if isinstance(cell, (int, float)):
        return None, float(cell)
    if cell is None:
        return None, 1.0
    if isinstance(cell, dict):
        units = float(cell.get("units", cell.get("u", 1.0)))
        return cell.get("button", cell.get("id")), units
    return None, 1.0


# ---------------------------------------------------------------- pack set

class PackSet:
    """Discover, resolve and validate packs from several directories."""

    def __init__(self, dirs=None):
        here = os.path.dirname(os.path.abspath(__file__))
        self.dirs = list(dirs) if dirs else [
            os.path.join(here, "packs"),
            "/usr/share/hingeboard/packs",
            os.path.expanduser("~/.config/hingeboard/packs"),
        ]
        self.raw = {}          # id -> (source path, dict)
        self.packs = {}        # id -> Pack
        self.errors = []
        self.warnings = []
        self.reload()

    def reload(self):
        self.raw, self.packs = {}, {}
        self.errors, self.warnings = [], []
        for directory in self.dirs:
            for path in sorted(glob.glob(os.path.join(directory, "*.json"))):
                self._load_file(path)
        for pid in list(self.raw):
            try:
                self.packs[pid] = self._resolve(pid, [])
            except PackError as ex:
                self.errors.append(f"{pid}: {ex}")
        self._validate()

    def _load_file(self, path):
        try:
            with open(path, encoding="utf-8") as f:
                raw = json.load(f)
        except (OSError, ValueError) as ex:
            self.errors.append(f"{path}: cannot read: {ex}")
            return
        if not isinstance(raw, dict):
            self.errors.append(f"{path}: top level must be an object")
            return
        pid = raw.get("id") or os.path.splitext(os.path.basename(path))[0]
        raw["id"] = pid
        self.raw[pid] = (path, raw)

    def _resolve(self, pid, stack):
        if pid in self.packs and pid not in stack:
            return self.packs[pid]
        if pid not in self.raw:
            raise PackError(f"unknown pack {pid!r}")
        if pid in stack:
            raise PackError(f"extends cycle: {' -> '.join(stack + [pid])}")
        path, raw = self.raw[pid]
        parent_id = raw.get("extends")
        merged = {}
        if parent_id:
            parent = self._resolve(parent_id, stack + [pid])
            merged = json.loads(json.dumps(parent.raw))
            merged["extends"] = None
            merged.pop("id", None)
            merged.pop("name", None)
        merged = _merge(merged, raw)
        merged["id"] = pid
        pack = Pack(merged, path)
        self.packs[pid] = pack
        return pack

    # -- validation ------------------------------------------------------
    def _validate(self):
        used = set()
        for pid, pack in sorted(self.packs.items()):
            if not PACK_ID_RE.match(pid):
                self.errors.append(f"{pid}: id must be lowercase letters, digits, '-' or '_'")
            if "schema" not in pack.raw:
                self.warnings.append(f"{pid}: no \"schema\" field (assumed {SCHEMA})")
            elif pack.raw.get("schema") != SCHEMA:
                self.errors.append(f"{pid}: schema {pack.raw.get('schema')!r} is not {SCHEMA}")
            if pack.base not in ("", "keyboard"):
                self.errors.append(f"{pid}: base must be \"keyboard\" or absent, not {pack.base!r}")
            if pack.base == "keyboard":
                if not 0.15 <= pack.strip_height <= 0.45:
                    self.errors.append(f"{pid}: stick_strip height {pack.strip_height} is outside 0.15..0.45")
                if pack.grid.get("rows"):
                    self.errors.append(f"{pid}: base \"keyboard\" uses the built-in rows; remove grid.rows")
            else:
                if pack.strip_height:
                    self.warnings.append(f"{pid}: stick_strip is ignored without base \"keyboard\"")
                if pack.fkeys:
                    self.warnings.append(f"{pid}: fkeys is ignored without base \"keyboard\"")
            for i, row in enumerate(pack.grid.get("rows") or []):
                for j, cell in enumerate(row):
                    bid, units = _cell(cell)
                    if units <= 0:
                        self.errors.append(f"{pid}: grid row {i} cell {j} has units <= 0")
                    if bid and bid not in pack.buttons:
                        self.errors.append(f"{pid}: grid row {i} cell {j} names unknown button {bid!r}")
                    if bid:
                        used.add(bid)
            ids = set()
            for item in pack.items:
                if not isinstance(item, dict):
                    self.errors.append(f"{pid}: items must be objects")
                    continue
                iid = item.get("id")
                if not iid or not isinstance(iid, str):
                    self.errors.append(f"{pid}: item without an id")
                    continue
                if iid in ids:
                    self.errors.append(f"{pid}: duplicate item id {iid!r}")
                ids.add(iid)
                kind = item.get("type", "button")
                if kind not in ("button", "stick", "dpad", "zone"):
                    self.errors.append(f"{pid}: item {iid} has unknown type {kind!r}")
                for axis in ("x", "y"):
                    v = float(item.get(axis, 0.5))
                    if not 0.0 <= v <= 1.0:
                        self.errors.append(f"{pid}: item {iid} {axis}={v} is outside 0..1")
                size = float(item.get("size", 0.07))
                if kind != "zone" and not 0.02 <= size <= 0.5:
                    self.errors.append(f"{pid}: item {iid} size={size} outside 0.02..0.5")
                if kind == "zone":
                    zw, zh = float(item.get("w", 0.5)), float(item.get("h", 1.0))
                    if not (0.02 <= zw <= 1.0 and 0.02 <= zh <= 1.0):
                        self.errors.append(f"{pid}: zone {iid} w/h outside 0.02..1.0")
                    if float(item.get("x", 0.0)) + zw > 1.001 or float(item.get("y", 0.0)) + zh > 1.001:
                        self.errors.append(f"{pid}: zone {iid} extends past its area")
                    _check_stick(item.get("action"), f"{pid}: zone {iid}", self.errors)
                if kind == "stick":
                    _check_stick(item.get("action"), f"{pid}: stick {iid}", self.errors)
                elif kind == "dpad":
                    acts = item.get("actions") or {}
                    if not acts:
                        self.errors.append(f"{pid}: dpad {iid} has no actions")
                    for d, act in acts.items():
                        if d not in DIRECTIONS:
                            self.errors.append(f"{pid}: dpad {iid} has unknown direction {d!r}")
                        else:
                            _check_action(act, f"{pid}: dpad {iid}.{d}", self.errors)
                elif not isinstance(item.get("action"), dict):
                    self.errors.append(f"{pid}: item {iid} needs an action")
            for bid, spec in pack.buttons.items():
                if not isinstance(spec, dict):
                    self.errors.append(f"{pid}: button {bid} must be an object")
                    continue
                if "action" not in spec:
                    self.errors.append(f"{pid}: button {bid} has no action")
                else:
                    _check_action(spec["action"], f"{pid}: button {bid}", self.errors)
                if bid not in used and not any(i.get("id") == bid for i in pack.items):
                    self.warnings.append(f"{pid}: button {bid} is defined but never placed")
            for code, spec in pack.actions.items():
                act = spec.get("action") or {}
                target = act.get("pack")
                if target and target not in ("next", "keys") and target not in self.packs:
                    self.errors.append(f"{pid}: {code} switches to unknown pack {target!r}")
            m = pack.match
            for key in m:
                if key not in ("app_ids", "titles", "priority"):
                    self.warnings.append(f"{pid}: unknown match key {key!r}")
            for key in ("app_ids", "titles"):
                for rx in m.get(key) or []:
                    try:
                        re.compile(rx)
                    except re.error as ex:
                        self.errors.append(f"{pid}: match {key} regex {rx!r}: {ex}")

    # -- queries ---------------------------------------------------------
    def get(self, pid):
        return self.packs.get(pid)

    def ids(self):
        return sorted(self.packs)

    def next_id(self, current):
        ids = self.ids()
        if not ids:
            return None
        if current not in ids:
            return ids[0]
        return ids[(ids.index(current) + 1) % len(ids)]

    def match(self, app_id=None, title=None):
        """The highest-priority pack whose app/title patterns match."""
        best, best_prio = None, None
        for pid in self.ids():
            pack = self.packs[pid]
            m = pack.match
            hit = False
            for rx in m.get("app_ids") or []:
                if app_id and re.search(rx, app_id, re.I):
                    hit = True
            for rx in m.get("titles") or []:
                if title and re.search(rx, title, re.I):
                    hit = True
            if not hit:
                continue
            prio = int(m.get("priority", 0))
            if best_prio is None or prio > best_prio:
                best, best_prio = pack, prio
        return best


def _merge(base, child):
    """Child overrides base; buttons merge key-wise, grid options merge."""
    out = dict(base)
    for key, value in child.items():
        if key == "buttons" and isinstance(value, dict):
            buttons = dict(base.get("buttons") or {})
            buttons.update(value)
            out["buttons"] = buttons
        elif key == "grid" and isinstance(value, dict):
            grid = dict(base.get("grid") or {})
            grid.update(value)
            out["grid"] = grid
        else:
            out[key] = value
    return out


def _check_stick(action, where, errors):
    if not isinstance(action, dict) or "stick" not in action:
        errors.append(f"{where}: needs an action with \"stick\": {'|'.join(STICK_MODES)}")
        return
    mode = action["stick"]
    if mode not in STICK_MODES:
        errors.append(f"{where}: stick mode must be {'|'.join(STICK_MODES)}")
        return
    if mode == "keys":
        for d in ("up", "down", "left", "right"):
            if d in action:
                _check_action({"key": action[d]}, f"{where}.{d}", errors)
        for d in ("up", "down", "left", "right"):
            if d not in action:
                errors.append(f"{where}: keys stick needs {d}")
    elif mode == "mouse":
        if "hold" in action:
            if action["hold"] not in MOUSE_BUTTONS:
                errors.append(f"{where}: hold must be left|right|middle")
        if float(action.get("speed", 1)) <= 0:
            errors.append(f"{where}: speed must be > 0")
        for spec in action.get("mods") or []:
            try:
                parse_keyspec(spec)
            except PackError as ex:
                errors.append(f"{where}: mods: {ex}")
    elif mode == "pad":
        axes = action.get("axes") or []
        if len(axes) != 2 or any(not isinstance(a, str) or not a.startswith("ABS_") for a in axes):
            errors.append(f"{where}: pad stick needs axes [ABS_X, ABS_Y]")


# ---------------------------------------------------------------- runtime

def _clamp(v, lo=-1.0, hi=1.0):
    return max(lo, min(hi, v))


class Runtime:
    """Turns presses and stick motion into effects for one pack."""

    def __init__(self, pack, emit, clock=time.monotonic):
        self.pack = pack
        self.emit = emit
        self.clock = clock
        self.held = {}          # code -> release effects
        self.vectors = {}       # stick code -> (ax, ay)
        self.move_keys = {}     # stick code -> set of held KEY codes
        self.mouse_hold = {}    # mouse button -> number of owners holding it
        self.mouse_holds = {}   # action code -> button held by press/release
        self.toggled = set()    # buttons latched by a toggle action
        self.mod_latch = set()  # modifier names latched for the next keytap (Hingeboard keys behaviour)
        self.mod_hold = {}      # key code -> number of sticks holding it
        self.stick_mods = {}    # stick code -> key codes held while it moves
        self.last_move = 0.0
        self.last_tick = clock()
        self.dt = 0.0

    # -- helpers ---------------------------------------------------------
    def _action(self, code):
        act = self.pack.action_for(code)
        return act if isinstance(act, dict) else None

    def _key_down(self, spec):
        code, mods = parse_keyspec(spec)
        evs = [{"ev": "key", "code": m, "down": True} for m in mods]
        evs.append({"ev": "key", "code": code, "down": True})
        return evs

    def _key_up(self, spec):
        code, mods = parse_keyspec(spec)
        evs = [{"ev": "key", "code": code, "down": False}]
        evs += [{"ev": "key", "code": m, "down": False} for m in reversed(mods)]
        return evs

    def _btn_down(self, btn):
        n = self.mouse_hold.get(btn, 0)
        self.mouse_hold[btn] = n + 1
        if n == 0:
            self.emit([{"ev": "mousebtn", "code": btn, "down": True}])

    def _btn_up(self, btn):
        n = self.mouse_hold.get(btn, 0)
        if n > 1:
            self.mouse_hold[btn] = n - 1
        elif n == 1:
            del self.mouse_hold[btn]
            self.emit([{"ev": "mousebtn", "code": btn, "down": False}])

    def is_toggled(self, code):
        """True while a toggle action has its mouse button latched down."""
        act = self._action(code)
        return bool(act and "mouse" in act and act.get("toggle")
                    and MOUSE_BUTTONS[act["mouse"]] in self.toggled)

    def is_mod_latched(self, code):
        """True while a mod button is latched for the next keytap."""
        act = self._action(code)
        return bool(act and "mod" in act and act["mod"].strip().lower() in self.mod_latch)

    # -- buttons ---------------------------------------------------------
    def press(self, code):
        act = self._action(code)
        if not act:
            return
        if "mod" in act:
            name = str(act["mod"]).strip().lower()
            if name in self.mod_latch:
                self.mod_latch.discard(name)
            else:
                self.mod_latch.add(name)
            return
        if "key" in act:
            if act.get("hold"):
                self.emit(self._key_down(act["key"]))
                self.held[code] = self._key_up(act["key"])
            else:
                c, mods = parse_keyspec(act["key"])
                mods = tuple(dict.fromkeys(tuple(MODS[m] for m in self.mod_latch) + tuple(mods)))
                self.emit([{"ev": "keytap", "code": c, "mods": list(mods)}])
                self.mod_latch.clear()
        elif "mouse" in act:
            btn = MOUSE_BUTTONS[act["mouse"]]
            if act.get("toggle"):
                if btn in self.toggled:
                    self.toggled.discard(btn)
                    self._btn_up(btn)
                else:
                    self.toggled.add(btn)
                    self._btn_down(btn)
            else:
                self._btn_down(btn)
                if act.get("hold", True):
                    self.mouse_holds[code] = btn
                else:
                    self._btn_up(btn)
        elif "pad" in act:
            self.emit([{"ev": "padbtn", "code": act["pad"], "down": True}])
            if act.get("hold", True):
                self.held[code] = [{"ev": "padbtn", "code": act["pad"], "down": False}]
            else:
                self.emit([{"ev": "padbtn", "code": act["pad"], "down": False}])
        elif "text" in act:
            self.emit([{"ev": "text", "text": act["text"]}])
        elif "exec" in act:
            self.emit([{"ev": "exec", "argv": list(act["exec"])}])
        elif "pack" in act:
            self.emit([{"ev": "pack", "id": act["pack"]}])
        elif "macro" in act:
            self.emit(_macro_effects(act["macro"]))
        # "nothing" and sticks: no press effect

    def release(self, code):
        act = self._action(code)
        if not act:
            return
        if code in self.held:
            self.emit(self.held.pop(code))
        if code in self.mouse_holds:
            self._btn_up(self.mouse_holds.pop(code))
        if "stick" in act:
            self._stop_stick(code, act)

    # -- sticks ----------------------------------------------------------
    def drag(self, code, fx, fy, cx, cy, radius):
        act = self._action(code)
        if not act or "stick" not in act or radius <= 0:
            return
        ax, ay = _clamp((fx - cx) / radius), _clamp((fy - cy) / radius)
        self.vectors[code] = (ax, ay)
        mode = act["stick"]
        if mode == "keys":
            self._stick_keys(code, act, ax, ay)
        elif mode == "pad":
            axes = act.get("axes") or ["ABS_X", "ABS_Y"]
            self.emit([{"ev": "abs", "axis": axes[0], "value": int(ax * 32767)},
                       {"ev": "abs", "axis": axes[1], "value": int(-ay * 32767)}])
        else:                       # mouse: integrate in tick()
            dead = float(act.get("deadzone", 0.18))
            if math.hypot(ax, ay) > dead:
                self._mouse_hold(code, act, True)
                self.last_move = self.clock()

    def _stick_keys(self, code, act, ax, ay):
        dead = float(act.get("deadzone", 0.35))
        keep = dead * float(act.get("release_margin", 0.6))
        active = self.move_keys.setdefault(code, set())
        want = set()
        for direction, value in (("up", -ay), ("down", ay), ("left", -ax), ("right", ax)):
            spec = act.get(direction)
            if not spec:
                continue
            key, _ = parse_keyspec(spec)
            threshold = keep if key in active else dead
            if value >= threshold:
                want.add(key)
        added = want - active
        gone = active - want
        if added:
            self.emit([{"ev": "key", "code": k, "down": True} for k in sorted(added)])
        if gone:
            self.emit([{"ev": "key", "code": k, "down": False} for k in sorted(gone)])
        self.move_keys[code] = want

    def _mouse_hold(self, code, act, down):
        hold = act.get("hold")
        if not hold:
            return
        btn = MOUSE_BUTTONS[hold]
        if down:
            if code in self.stick_mods:      # drag() runs on every touch move: hold once per stick
                return
            mods = []
            for spec in act.get("mods") or []:
                key, _ = parse_keyspec(spec)
                mods.append(key)
                if self.mod_hold.get(key, 0) == 0:
                    self.emit([{"ev": "key", "code": key, "down": True}])
                self.mod_hold[key] = self.mod_hold.get(key, 0) + 1
            self.stick_mods[code] = mods
            self._btn_down(btn)
        else:
            self._btn_up(btn)
            for key in self.stick_mods.pop(code, []):
                m = self.mod_hold.get(key, 0)
                if m > 1:
                    self.mod_hold[key] = m - 1
                elif m == 1:
                    del self.mod_hold[key]
                    self.emit([{"ev": "key", "code": key, "down": False}])

    def _stop_stick(self, code, act):
        mode = act.get("stick")
        self.vectors.pop(code, None)
        if mode == "keys":
            keys = self.move_keys.pop(code, set())
            if keys:
                self.emit([{"ev": "key", "code": k, "down": False} for k in sorted(keys)])
        elif mode == "pad":
            axes = act.get("axes") or ["ABS_X", "ABS_Y"]
            self.emit([{"ev": "abs", "axis": axes[0], "value": 0},
                       {"ev": "abs", "axis": axes[1], "value": 0}])
        else:
            self._mouse_hold(code, act, False)

    def tick(self):
        now = self.clock()
        self.dt = min(0.05, now - self.last_tick)
        self.last_tick = now
        for code, (ax, ay) in list(self.vectors.items()):
            act = self._action(code)
            if not act or act.get("stick") != "mouse":
                continue
            dead = float(act.get("deadzone", 0.18))
            mag = math.hypot(ax, ay)
            if mag > dead:
                speed = float(act.get("speed", 1100))
                curve = float(act.get("curve", 1.7))
                scale = ((mag - dead) / (1.0 - dead)) ** curve
                dx, dy = ax / mag, ay / mag
                if act.get("invert_y"):
                    dy = -dy
                self.emit([{"ev": "mousemove",
                            "dx": dx * scale * speed * self.dt,
                            "dy": dy * scale * speed * self.dt}])
                self.last_move = now
            else:
                delay = float(act.get("release_delay_ms", 300)) / 1000.0
                if now - self.last_move >= delay:
                    self._mouse_hold(code, act, False)

    def release_all(self):
        for code in list(self.held):
            self.emit(self.held.pop(code))
        for code in list(self.move_keys):
            act = self._action(code)
            if act:
                self._stop_stick(code, act)
        for btn in list(self.mouse_hold):
            self.mouse_hold.pop(btn, None)
            self.emit([{"ev": "mousebtn", "code": btn, "down": False}])
        self.mouse_holds.clear()
        self.toggled.clear()
        self.mod_latch.clear()
        self.stick_mods.clear()
        for key in list(self.mod_hold):
            self.mod_hold.pop(key, None)
            self.emit([{"ev": "key", "code": key, "down": False}])


def _macro_effects(steps):
    out = []
    for step in steps:
        if "sleep_ms" in step:
            out.append({"ev": "sleep", "ms": int(step["sleep_ms"])})
        elif "pack" in step:
            out.append({"ev": "pack", "id": str(step["pack"])})
        elif "text" in step:
            out.append({"ev": "text", "text": step["text"]})
        elif "exec" in step:
            out.append({"ev": "exec", "argv": list(step["exec"])})
        elif "key" in step:
            code, mods = parse_keyspec(step["key"])
            out.append({"ev": "keytap", "code": code, "mods": list(mods)})
    return out


# ---------------------------------------------------------------- state

def state_dir():
    base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return os.path.join(base, "hingeboard")


def _read(name, default=None):
    try:
        with open(os.path.join(state_dir(), name), encoding="utf-8") as f:
            value = f.read().strip()
        return value or default
    except OSError:
        return default


def _write(name, value):
    directory = state_dir()
    os.makedirs(directory, exist_ok=True)
    tmp = os.path.join(directory, name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(value + "\n")
    os.replace(tmp, os.path.join(directory, name))


def read_state(default="keys"):
    """The current selection: 'keys', 'pad' or a pack id."""
    return _read("pack", default)


def write_state(selection):
    _write("pack", selection)


def read_last_pack(default=None):
    """The last pack that was open, kept when the user goes back to typing."""
    return _read("last-pack", default)


def write_last_pack(pack_id):
    _write("last-pack", pack_id)
