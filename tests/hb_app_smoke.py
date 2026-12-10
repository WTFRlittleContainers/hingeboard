#!/usr/bin/python3
"""Headless smoke test of the Hingeboard <-> layout-pack wiring.

Loads the real app source with fake gi/evdev modules (no compositor, no
uinput), instantiates App, and drives layout/press/release/drag.  Lives in
scratch on purpose: it proves the wiring without becoming a brittle repo test.
"""
import os
import sys
import types

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRATCH = os.path.expanduser("~/.hermes/cache/scratch/hb-smoke")
os.makedirs(SCRATCH, exist_ok=True)
os.environ["XDG_RUNTIME_DIR"] = SCRATCH
os.environ["XDG_STATE_HOME"] = os.path.join(SCRATCH, "state")
os.makedirs(os.path.join(SCRATCH, "state", "hingeboard"), exist_ok=True)
try:
    os.unlink(os.path.join(SCRATCH, "state", "hingeboard", "pack"))
except OSError:
    pass
os.environ.pop("HINGEBOARD_MODE", None)
os.environ.pop("HINGEBOARD_PACK", None)

# ---- fake gi -------------------------------------------------------------
gi = types.ModuleType("gi")
gi.require_version = lambda *a, **k: None
repo_mod = types.ModuleType("gi.repository")


class _Win:
    def __init__(self, **kw):
        self.kw = kw
    def set_child(self, child): self.child = child
    def present(self): pass
    def close(self): pass
    def get_application(self): return None


class _Area:
    def __init__(self, **kw): self.kw = kw; self.w, self.h = 654, 1145
    def set_draw_func(self, fn): self.draw_func = fn
    def add_controller(self, c): pass
    def get_width(self): return self.w
    def get_height(self): return self.h
    def queue_draw(self): pass


class _Ctrl:
    def __init__(self, *a, **k): pass
    def connect(self, *a, **k): pass
    def get_current_event(self): return None


class _App:
    def __init__(self, **kw): pass
    def connect(self, *a, **k): pass
    def run(self, argv): pass
    def get_windows(self): return []


Gtk = types.SimpleNamespace(ApplicationWindow=_Win, DrawingArea=_Area,
                            EventControllerLegacy=_Ctrl, Application=_App)


class _Mon:
    def get_connector(self): return "DSI-1"
    def get_width_mm(self): return 90
    def get_height_mm(self): return 160
    def get_geometry(self):
        return types.SimpleNamespace(width=654, height=1145)


class _Display:
    def get_monitors(self): return types.SimpleNamespace(get_n_items=lambda: 0, get_item=lambda i: _Mon())


class _EventType:
    TOUCH_BEGIN = 1; TOUCH_UPDATE = 2; TOUCH_END = 3; TOUCH_CANCEL = 4
    BUTTON_PRESS = 5; BUTTON_RELEASE = 6; MOTION_NOTIFY = 7


Gdk = types.SimpleNamespace(Display=types.SimpleNamespace(get_default=lambda: _Display()),
                            EventType=_EventType)


class _GLib:
    PRIORITY_DEFAULT = 0
    SOURCE_CONTINUE = True
    SOURCE_REMOVE = False
    def timeout_add(self, ms, fn, *a):
        self.last_timeout = (ms, fn, a)
        return 1
    def source_remove(self, sid): pass
    def unix_signal_add(self, *a): return 1


GLib = _GLib()
LS = types.SimpleNamespace(
    Layer=types.SimpleNamespace(TOP=1, BOTTOM=2, OVERLAY=3),
    KeyboardMode=types.SimpleNamespace(NONE=0),
    init_for_window=lambda *a: None, set_layer=lambda *a: None,
    set_namespace=lambda *a: None, set_keyboard_mode=lambda *a: None,
    set_monitor=lambda *a: None,
)
repo_mod.Gtk, repo_mod.Gdk, repo_mod.GLib, repo_mod.Gtk4LayerShell = Gtk, Gdk, GLib, LS
gi.repository = repo_mod

# ---- fake evdev ----------------------------------------------------------
evdev = types.ModuleType("evdev")


class _Codes:
    def __getattr__(self, name):
        # Deterministic across processes.  The historical abs(hash(name)) was
        # salted per run, so key picks, dim/letter classification and probe
        # baselines wobbled run to run (caught 2026-12-09: unchanged code,
        # different numbers).  Collisions between codes are still possible -
        # that harness character is kept.
        value = (sum(name.encode()) * 2654435761 + 0x9E3779B1) % 600 + 100
        setattr(self, name, value)
        return value


codes = _Codes()
UInput_log = []
LED_STATE = {"capsl": False}


class _UInput:
    def __init__(self, caps, **kw):
        self.caps, self.kw, self.writes = caps, kw, []
        self.device = "/dev/input/fake"
        UInput_log.append(self)
    def write(self, t, c, v):
        self.writes.append((t, c, v))
        if t == codes.EV_KEY and c == codes.KEY_CAPSLOCK and v == 1:
            LED_STATE["capsl"] = not LED_STATE["capsl"]
    def syn(self): self.writes.append(("syn",))
    def close(self): pass


class _InputDevice:
    def __init__(self, path): self.path = path
    def leds(self, code=None):
        return [codes.LED_CAPSL] if LED_STATE["capsl"] else []
    def close(self): pass


evdev.ecodes = codes
evdev.UInput = _UInput
evdev.InputDevice = _InputDevice
evdev.AbsInfo = lambda *a: a

sys.modules["gi"] = gi
sys.modules["gi.repository"] = repo_mod
sys.modules["evdev"] = evdev

# ---- load the app source without its Gtk.Application tail ----------------
src = open(os.path.join(REPO, "hingeboard"), encoding="utf-8").read()
src = src.split("\napp = Gtk.Application(", 1)[0]

import glob as _glob
_real_glob = _glob.glob
_glob.glob = lambda pat, *a, **k: [] if "gtk4-layer-shell" in pat else _real_glob(pat, *a, **k)

ns = {"__name__": "__hingeboard_smoke__", "__file__": os.path.join(REPO, "hingeboard")}
exec(compile(src, "hingeboard", "exec"), ns)
_glob.glob = _real_glob

App = ns["App"]
app = App(None)
assert app.mode == "keys", app.mode
items = app.items()
assert len(items) > 30, len(items)
print("keys items:", len(items))

# modifier defaults: clean latches, and unlatching clears a held modifier
K = ns["K"]
kbd = UInput_log[0]
kbd.writes.clear()
ctrl = next(it for it in items if it[1] == K.KEY_LEFTCTRL)
app.press(ctrl)
assert app.latched == {K.KEY_LEFTCTRL}, app.latched
app.press(ctrl)
assert app.latched == set(), app.latched
assert any(w[:3] == (codes.EV_KEY, K.KEY_LEFTCTRL, 0) for w in kbd.writes), kbd.writes

# CapsLock starts off and is a complete tap (down+up) on press, nothing on release
caps = next(it for it in items if it[1] == K.KEY_CAPSLOCK)
assert app.caps is False
kbd.writes.clear()
app.press(caps)
assert app.caps is True
assert [w[:3] for w in kbd.writes if len(w) >= 3] == [(codes.EV_KEY, K.KEY_CAPSLOCK, 1),
                                                       (codes.EV_KEY, K.KEY_CAPSLOCK, 0)], kbd.writes
app.release(caps)
assert len([w for w in kbd.writes if len(w) >= 3]) == 2, kbd.writes

# packs are discovered
assert ns["PACKSET"].ids() == ["blender", "blender-focus", "blender-nav", "quake-brush", "terminal"], ns["PACKSET"].ids()
assert app.set_pack("quake-brush"), "set_pack failed"
assert app.mode == "pack" and app.pack_id == "quake-brush"
items = app.items()
kinds = {it[0] for it in items}
assert {"pbtn", "pzone", "bar"} <= kinds, kinds
assert any(it[1] == "packenter" for it in items if it[0] == "bar"), "no pack button"
assert any(it[1] == "brush" for it in items), "no brush cell"
print("pack items:", len(items), sorted(kinds))
# a grid pack draws key cells
app.set_pack("terminal")
tkinds = {it[0] for it in app.items()}
assert "pkey" in tkinds, tkinds
app.set_pack("quake-brush")

kbd, mouse, pad = UInput_log[0], UInput_log[1], UInput_log[2]
# the devices must advertise what packs emit, or the kernel drops the events
assert 59 in kbd.caps[codes.EV_KEY] and 78 in kbd.caps[codes.EV_KEY]   # KEY_F1, KEY_KPADD
assert codes.BTN_MIDDLE in mouse.caps[codes.EV_KEY]                    # middle button declared
kbd.writes.clear(); mouse.writes.clear(); pad.writes.clear()

# keyboard-base pack: keys + F row, stick strip below
app.set_pack("blender-nav")
items = app.items()
keys = [it for it in items if it[0] == "key"]
zones = [it for it in items if it[0] == "pzone"]
fkeys = [it for it in keys if it[2].startswith("F") and it[2][1:].isdigit()]
assert len(fkeys) == 12, fkeys
assert len(zones) == 2, zones
assert len(keys) >= 72, len(keys)
bar = [it[1] for it in items if it[0] == "bar"]
assert "packenter" in bar, bar
assert "packnext" not in bar and "packexit" not in bar, bar
kbd.writes.clear(); mouse.writes.clear()
zone = next(it for it in zones if it[1] == "orbit")
app.stick_origin["orbit"] = (zone[3] + zone[5] / 2, zone[4] + zone[6] / 2, 40)
app.drag(zone, zone[3] + zone[5] / 2 + 30, zone[4] + zone[6] / 2)
assert any(w[:3] == (codes.EV_KEY, codes.BTN_MIDDLE, 1) for w in mouse.writes), mouse.writes
app.release(zone)

# the M3 pad button switches to the Blender focus pad; its back button returns
m3 = next(it for it in items if it[1] == "m3")
app.press(m3)
assert app.pack_id == "blender-focus", app.pack_id
# a latched modifier applies to the next hotkey and clears (Hingeboard keys behaviour)
shift_btn = next(it for it in app.items() if it[1] == "shift")
g_btn = next(it for it in app.items() if it[1] == "g")
kbd.writes.clear()
app.press(shift_btn)
assert app.lrt.is_mod_latched("shift")
app.press(g_btn)
assert any(w[:3] == (codes.EV_KEY, K.KEY_LEFTSHIFT, 1) for w in kbd.writes), kbd.writes
assert any(w[:3] == (codes.EV_KEY, K.KEY_G, 1) for w in kbd.writes), kbd.writes
assert not app.lrt.is_mod_latched("shift")
back_btn = next(it for it in app.items() if it[1] == "back")
app.press(back_btn)
assert app.pack_id == "blender-nav", app.pack_id
app.release((("bar", "packenter", "", 0, 0, 10, 10)))
assert app.mode == "keys", app.mode

# the pack button chooses the pack for the focused app, else the last one
ns["focused_app"] = lambda: ("TrenchBroom", "TrenchBroom")
app.release(("bar", "packenter", "", 0, 0, 10, 10))
assert app.mode == "pack" and app.pack_id == "quake-brush", (app.mode, app.pack_id)
app.release(("bar", "packenter", "", 0, 0, 10, 10))
ns["focused_app"] = lambda: ("blender", "Blender")
app.release(("bar", "packenter", "", 0, 0, 10, 10))
assert app.mode == "pack" and app.pack_id == "blender-nav", (app.mode, app.pack_id)
app.release(("bar", "packenter", "", 0, 0, 10, 10))
ns["focused_app"] = lambda: (None, None)
app.release(("bar", "packenter", "", 0, 0, 10, 10))
assert app.mode == "pack" and app.pack_id == "blender-nav", (app.mode, app.pack_id)
app.release(("bar", "packenter", "", 0, 0, 10, 10))
assert app.mode == "keys", app.mode
app.set_pack("quake-brush")
kbd.writes.clear(); mouse.writes.clear(); pad.writes.clear()
print("keyboard-base -> ok")

# a tap button goes through the runtime to the virtual keyboard
app.press(("pbtn", "brush", "B", 0, 0, 10, 10))
assert any(w[:3] == (codes.EV_KEY, codes.KEY_B, 1) for w in kbd.writes), kbd.writes
assert any(w[:3] == (codes.EV_KEY, codes.KEY_B, 0) for w in kbd.writes), kbd.writes
print("tap ->", [w for w in kbd.writes if w[0] != 0][:4])

# a hold button stays down until release
kbd.writes.clear()
app.press(("pbtn", "select", "sel", 0, 0, 10, 10))
assert (codes.EV_KEY, codes.BTN_LEFT, 1) in mouse.writes, mouse.writes
mouse.writes.clear()
app.release(("pbtn", "select", "sel", 0, 0, 10, 10))
assert (codes.EV_KEY, codes.BTN_LEFT, 0) in mouse.writes, mouse.writes

# a floating zone drag -> held WASD, release -> all up
kbd.writes.clear()
stick = next(it for it in app.items() if it[1] == "move")
cx, cy = stick[3] + stick[5] / 2, stick[4] + stick[6] / 2
app.stick_origin["move"] = (cx, cy, 0.42 * min(stick[5], stick[6]))
app.touch["seq1"] = stick
app.drag(stick, cx - 40, cy)
assert (codes.EV_KEY, codes.KEY_A, 1) in kbd.writes, kbd.writes
kbd.writes.clear()
app.release(stick)
assert (codes.EV_KEY, codes.KEY_A, 0) in kbd.writes, kbd.writes
print("stick -> ok")

# bar: the single pack entry toggles out and back
app.release(("bar", "packenter", "", 0, 0, 10, 10))
assert app.mode == "keys", app.mode
bar_codes = [it[1] for it in app.items() if it[0] == "bar"]
assert "packenter" in bar_codes, bar_codes
app.release(("bar", "packenter", "", 0, 0, 10, 10))
assert app.mode == "pack" and app.pack_id == "quake-brush", (app.mode, app.pack_id)
print("bar -> ok")

# effects: text, exec, sleep scheduling
kbd.writes.clear()
app.apply_effects([{"ev": "text", "text": "hi"}, {"ev": "sleep", "ms": 5},
                   {"ev": "exec", "argv": ["true"]}])
assert (codes.EV_KEY, codes.KEY_H, 1) in kbd.writes and (codes.EV_KEY, codes.KEY_I, 1) in kbd.writes, kbd.writes
assert GLib.last_timeout[0] == 5, GLib.last_timeout
print("effects -> ok")

print("SMOKE OK")
