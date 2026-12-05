#!/usr/bin/env python3
"""duo-touchpad — laptop-style touchpad on one panel of a dual-screen device.

The companion to Hingeboard's touchpad button: it grabs a touchscreen and drives a uinput
mouse instead of delivering touches, so the panel that is not the keyboard behaves like a
laptop trackpad. It reads the device through the touchfilter mirror when one exists
(`touchfilter-<output>`), otherwise point DUOTOUCH_DEVICE at a /dev/input/eventN node.

Modes (DUOTOUCH_MODE=relative|absolute):

  relative   the pointer moves with the finger, 1:1 in physical distance — a trackpad
  absolute   the pointer lands where the finger lands, like a touchscreen, but it emits
             mouse events: apps that ignore touch still get a pointer and a click in the
             right place

Gestures:

  relative mode
    1 finger, move ............ pointer — motion alone never presses a button
    1 finger, tap ............. left click
    1 finger, double tap + hold ... drag (button held while moving)
    2 fingers, drag ........... scroll
    2 fingers, tap ............ right click
    3 fingers, tap ............ middle click

  absolute mode
    1 finger, tap ............. left click
    1 finger, press + drag .... left button held from the initial touch point; release
                                ends the drag without a click
    2 fingers, drag ........... scroll
    2 fingers, tap ............ right click
    3 fingers, tap ............ middle click

  hover (the Hingeboard bar's hover button, held)
    1 finger, move on either panel ... pointer moves only: no clicks, no button down,
                                        and no wheel scroll; the bar's own mouse buttons
                                        still work. Releasing hover leaves the current
                                        contact move-only until it lifts, so a modal
                                        operator cannot receive a surprise click.

Dragging in relative mode is also done the way a laptop does it: hold the Hingeboard bar's
mouse-1 button with one finger and move on the pad with another — the button stays down
while you move.

Environment (all optional except DUOTOUCH_DEVICE):
  DUOTOUCH_DEVICE        output name (DSI-2) or /dev/input/eventN
  DUOTOUCH_MODE          relative | absolute
  DUOTOUCH_GAIN          pointer speed, 1.0 = 1:1 with physical distance
  DUOTOUCH_ROTATE        0|90|180|270 forces the panel rotation (default: from the
                         compositor, inverted for this digitizer)
  DUOTOUCH_TAP_MOVE      raw px of maximum movement still counted as a tap (default 30)
  DUOTOUCH_TAP_TIME      seconds a contact may last and still be a tap (default 0.35)
  DUOTOUCH_DOUBLE_GAP    seconds between two taps that arms a tap-drag (default 0.50)
  DUOTOUCH_DRAG_SLOP     raw px of movement that turns an armed contact into a drag
                         (default 30)
  DUOTOUCH_OUTPUT_RECT   "x,y,w,h,scale[,transform]" when the compositor is not niri
  DUOTOUCH_LAYOUT_SIZE   "w,h" of the whole output layout when the compositor is not niri
  DUOTOUCH_OVERVIEW_CMD  command that closes an overview the corner pin may open
                         (default "niri msg action close-overview", empty = never)

Stop with SIGTERM/Ctrl+C: the grab is released and the panel is a touchscreen again.
"""
import fcntl, json, os, select, signal, struct, subprocess, sys, threading, time

EVIOCGRAB = 0x40044590
EVIOCGABS = 0x80184540      # _IOR('E', 0x40 + abs, struct input_absinfo) = 6 * s32
EV_FMT = struct.Struct('llHHi')
EV_SYN, EV_KEY, EV_ABS, EV_REL = 0, 1, 3, 2
SYN_REPORT = 0
SYN_DROPPED = 3
BTN_LEFT, BTN_RIGHT, BTN_MIDDLE = 0x110, 0x111, 0x112
REL_X, REL_Y, REL_WHEEL, REL_HWHEEL = 0, 1, 8, 6
ABS_MT_SLOT, ABS_MT_POSITION_X, ABS_MT_POSITION_Y, ABS_MT_TRACKING_ID = 0x2F, 0x35, 0x36, 0x39
UI_DEV_CREATE, UI_DEV_DESTROY = 0x5501, 0x5502
UI_SET_EVBIT, UI_SET_KEYBIT, UI_SET_RELBIT = 0x40045564, 0x40045565, 0x40045566

TAP_MOVE = float(os.environ.get('DUOTOUCH_TAP_MOVE', '30'))       # raw px
TAP_TIME = float(os.environ.get('DUOTOUCH_TAP_TIME', '0.35'))     # s
DOUBLE_GAP = float(os.environ.get('DUOTOUCH_DOUBLE_GAP', '0.50'))  # s
DRAG_SLOP = float(os.environ.get('DUOTOUCH_DRAG_SLOP', '30'))     # raw px
CLICK_PX = 28.0        # logical px of two-finger travel per wheel click
PIN = 40000            # REL units to slam the pointer into the bottom-right corner
DEBUG = os.environ.get('DUOTOUCH_DEBUG', '').strip().lower() not in ('', '0', 'false', 'no', 'off')
CMD_TIMEOUT = 1.0      # s; niri queries run on the input thread
HOVER_FILE = os.path.join(os.environ.get('XDG_RUNTIME_DIR', '/tmp'), 'duotouchpad.hover')
HOVER_STALE = 0.8      # s; a hover file older than this is a dead bar, not a held button


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def hover_active():
    """Read the Hingeboard hover latch: `1 <monotonic>` while the bar button is held.

    The bar refreshes the timestamp while held. A stale file (bar crashed, or the
    process was replaced) must not leave the touchpad permanently buttonless.
    """
    try:
        with open(HOVER_FILE) as f:
            state, stamp = f.read().split()[:2]
        return state == '1' and (time.monotonic() - float(stamp)) <= HOVER_STALE
    except (OSError, ValueError):
        return False


def close_overview():
    """the corner pin can trip an edge gesture that opens an overview; undo it.

    The command is DUOTOUCH_OVERVIEW_CMD (default: niri's close-overview); set it to a
    compositor's own command, or to an empty string to skip this entirely.
    """
    cmd = os.environ.get('DUOTOUCH_OVERVIEW_CMD', 'niri msg action close-overview')
    if not cmd.strip():
        return
    try:
        subprocess.Popen(cmd.split(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def _udev_properties(node):
    try:
        return subprocess.run(['udevadm', 'info', '--query=property', '--name', node],
                              capture_output=True, text=True, timeout=2).stdout
    except (OSError, subprocess.SubprocessError):
        return ''


def find_device(target):
    if target.startswith('/dev/'):
        return target
    want = f'touchfilter-{target}'
    events = []
    for ev in sorted(os.listdir('/sys/class/input')):
        if not ev.startswith('event'):
            continue
        try:
            with open(f'/sys/class/input/{ev}/device/name') as f:
                name = f.read().strip()
        except OSError:
            continue
        events.append((ev, name))
    for ev, name in events:
        if name == want:
            return '/dev/input/' + ev

    # The filter is optional: without it, use the real panel directly. Match by the
    # udev WL_OUTPUT tag first so a renumber (event4/event7) cannot pick the wrong panel.
    for ev, name in events:
        if name.startswith('touchfilter-'):
            continue
        node = '/dev/input/' + ev
        props = _udev_properties(node)
        if f'WL_OUTPUT={target}' in props and 'ID_INPUT_TOUCHSCREEN=1' in props:
            return node

    fallback = {'DSI-1': 'Surface Duo Touch A', 'DSI-2': 'Surface Duo Touch B'}.get(target)
    if fallback:
        for ev, name in events:
            if name == fallback:
                return '/dev/input/' + ev

    sys.exit(f'no device named {want} (is touchfilter running?)')


def output_rect(name):
    """the logical rectangle of an output: x, y, w, h, scale, transform.

    Taken from niri when it is running; otherwise from DUOTOUCH_OUTPUT_RECT
    ("x,y,w,h,scale,transform"), so another compositor can drive the pad by exporting it.
    """
    try:
        out = subprocess.run(['niri', 'msg', '--json', 'outputs'], capture_output=True,
                             text=True, timeout=CMD_TIMEOUT).stdout
        info = json.loads(out).get(name) or {}
        lg = info.get('logical') or {}
        if lg:
            return {'x': lg.get('x', 0), 'y': lg.get('y', 0), 'w': lg.get('width', 490),
                    'h': lg.get('height', 654), 'scale': lg.get('scale', 2.75),
                    'transform': str(lg.get('transform', 'Normal'))}
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    rect = os.environ.get('DUOTOUCH_OUTPUT_RECT', '')
    if rect:
        try:
            x, y, w, h, scale = (float(v) for v in rect.split(',')[:5])
            t = rect.split(',')[5].strip() if rect.count(',') >= 5 else 'Normal'
            return {'x': x, 'y': y, 'w': w, 'h': h, 'scale': scale, 'transform': t}
        except ValueError:
            pass
    return {'x': 0, 'y': 0, 'w': 490, 'h': 654, 'scale': 2.75, 'transform': 'Normal'}


def focused_output():
    """the focused output's name and logical rectangle, or None.

    The corner pin is clamped to the focused output, so that is the corner whose
    coordinates are known after a pin. If the pad's output is not focused, using the
    pad's own rectangle here would make `pos` wrong by the output offset.
    """
    try:
        out = subprocess.run(['niri', 'msg', '--json', 'focused-output'], capture_output=True,
                             text=True, timeout=CMD_TIMEOUT).stdout
        info = json.loads(out) or {}
        lg = info.get('logical') or {}
        if lg:
            return {'name': info.get('name'), 'x': lg.get('x', 0), 'y': lg.get('y', 0),
                    'w': lg.get('width', 490), 'h': lg.get('height', 654),
                    'scale': lg.get('scale', 2.75),
                    'transform': str(lg.get('transform', 'Normal'))}
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def layout_bounds():
    """the full logical size of the output layout (all outputs side by side)."""
    try:
        out = subprocess.run(['niri', 'msg', '--json', 'outputs'], capture_output=True,
                             text=True, timeout=CMD_TIMEOUT).stdout
        xs, ys = [], []
        for info in json.loads(out).values():
            lg = info.get('logical') or {}
            if lg:
                xs.append(lg.get('x', 0) + lg.get('width', 0))
                ys.append(lg.get('y', 0) + lg.get('height', 0))
        if xs:
            return (max(xs), max(ys))
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    try:                                   # other compositors: DUOTOUCH_LAYOUT_SIZE="w,h"
        w, h = (float(v) for v in os.environ['DUOTOUCH_LAYOUT_SIZE'].split(','))
        return (w, h)
    except (KeyError, ValueError):
        return None


def abs_max(fd, axis):
    """the maximum of an absolute axis (ABS_X = 0, ABS_Y = 1), or None"""
    try:
        buf = fcntl.ioctl(fd, EVIOCGABS | axis, bytes(24))
        return struct.unpack('6i', buf)[2]
    except OSError:
        return None


def abs_value(fd, axis):
    """the current value of an absolute axis"""
    try:
        buf = fcntl.ioctl(fd, EVIOCGABS | axis, bytes(24))
        return struct.unpack('6i', buf)[0]
    except OSError:
        return None


def to_logical(x, y, w_raw, h_raw, transform):
    """raw panel coordinates -> logical coordinates on the output (unscaled by `scale`)"""
    t = transform or 'Normal'
    if t == 'Normal':
        return x, y
    if t == '90':                      # rotated 90° counter-clockwise
        return y, w_raw - x
    if t == '180':
        return w_raw - x, h_raw - y
    if t == '270':
        return h_raw - y, x
    if t == 'Flipped':
        return w_raw - x, y
    if t == 'Flipped90':
        return y, x
    if t == 'Flipped180':
        return x, h_raw - y
    if t == 'Flipped270':
        return h_raw - y, w_raw - x
    return x, y


def rotate_delta(dx, dy, transform):
    """the same rotation, for a movement vector"""
    t = transform or 'Normal'
    if t == '90':
        return dy, -dx
    if t == '180':
        return -dx, -dy
    if t == '270':
        return -dy, dx
    if t == 'Flipped':
        return -dx, dy
    if t == 'Flipped90':
        return dy, dx
    if t == 'Flipped180':
        return dx, -dy
    if t == 'Flipped270':
        return -dy, -dx
    return dx, dy


class Mouse:
    def __init__(self):
        self.fd = os.open('/dev/uinput', os.O_WRONLY | os.O_NONBLOCK)
        for bit in (EV_SYN, EV_KEY, EV_REL):
            fcntl.ioctl(self.fd, UI_SET_EVBIT, bit)
        for key in (BTN_LEFT, BTN_RIGHT, BTN_MIDDLE):
            fcntl.ioctl(self.fd, UI_SET_KEYBIT, key)
        for rel in (REL_X, REL_Y, REL_WHEEL, REL_HWHEEL):
            fcntl.ioctl(self.fd, UI_SET_RELBIT, rel)
        uidev = (struct.pack('80sHHHHI', b'duotouchpad mouse', 3, 0x1, 0x3, 1, 0)
                 + struct.pack('64i', *([0] * 64)) * 4)
        os.write(self.fd, uidev)
        fcntl.ioctl(self.fd, UI_DEV_CREATE)
        self.acc_x = self.acc_y = 0.0
        self.held = set()

    def emit(self, typ, code, val):
        os.write(self.fd, EV_FMT.pack(0, 0, typ, code, val))

    def sync(self):
        self.emit(EV_SYN, SYN_REPORT, 0)

    def move(self, dx, dy):
        self.acc_x += dx
        self.acc_y += dy
        ix, iy = int(self.acc_x), int(self.acc_y)
        if ix or iy:
            self.acc_x -= ix
            self.acc_y -= iy
            if DEBUG:
                log(f'move {ix:+d} {iy:+d}')
            if ix:
                self.emit(EV_REL, REL_X, ix)
            if iy:
                self.emit(EV_REL, REL_Y, iy)
            self.sync()

    def pin_corner(self):
        """slam the pointer into the bottom-right corner so its position becomes known"""
        self.acc_x = self.acc_y = 0.0
        if DEBUG:
            log(f'pin +{PIN}')
        self.emit(EV_REL, REL_X, PIN)
        self.emit(EV_REL, REL_Y, PIN)
        self.sync()

    def scroll(self, wheel_v, wheel_h):
        if wheel_v:
            self.emit(EV_REL, REL_WHEEL, wheel_v)
        if wheel_h:
            self.emit(EV_REL, REL_HWHEEL, wheel_h)
        if wheel_v or wheel_h:
            self.sync()

    def click(self, btn):
        if DEBUG:
            log(f'click 0x{btn:x}')
        self.emit(EV_KEY, btn, 1)
        self.emit(EV_KEY, btn, 0)
        self.sync()

    def button(self, btn, down):
        """hold or release a button (used by tap-drag and absolute drag)"""
        if down and btn in self.held:
            return
        if not down and btn not in self.held:
            return
        if down:
            self.held.add(btn)
        else:
            self.held.discard(btn)
        if DEBUG:
            log(f'button 0x{btn:x} {"down" if down else "up"}')
        self.emit(EV_KEY, btn, 1 if down else 0)
        self.sync()

    def close(self):
        for btn in list(self.held):
            self.button(btn, False)
        fcntl.ioctl(self.fd, UI_DEV_DESTROY)
        os.close(self.fd)


def centroid(points):
    return (sum(p[0] for p in points) / len(points),
            sum(p[1] for p in points) / len(points))


class TouchpadCore:
    """The gesture state machine, independent of evdev/uinput.

    `frame(now, points)` receives the active contacts after each SYN. `points` are raw
    digitizer coordinates, in slot order. `frame(now, [])` finalizes a gesture. `finish`
    is idempotent if it is called twice.
    """

    def __init__(self, mouse, mode, rect, w_raw, h_raw, speed=1.0, transform='Normal',
                 tap_move=TAP_MOVE, tap_time=TAP_TIME, double_gap=DOUBLE_GAP,
                 drag_slop=DRAG_SLOP, click_px=CLICK_PX,
                 known_corner=None, close_overview=None, later=None,
                 debug=False, logfn=None):
        self.mouse = mouse
        self.mode = mode
        self.rect = dict(rect)
        self.w_raw = float(w_raw)
        self.h_raw = float(h_raw)
        self.speed = float(speed)
        self.transform = transform or 'Normal'
        self.tap_move = float(tap_move)
        self.tap_time = float(tap_time)
        self.double_gap = float(double_gap)
        self.drag_slop = float(drag_slop)
        self.click_px = float(click_px)
        self.known_corner = known_corner or self._default_corner
        self.close_overview = close_overview or (lambda: None)
        self.later = later or (lambda delay, fn: threading.Timer(delay, fn).start())
        self.debug = debug
        self.log = logfn or log
        self.pos = [0.0, 0.0]
        self.calibrated = False
        self.last_tap = None
        self.hover = False
        self.hover_gesture = False
        self._reset_gesture()

    def _default_corner(self):
        r = self.rect
        return (r['x'] + r['w'] - 1, r['y'] + r['h'] - 1)

    def _reset_gesture(self):
        self.last_n = 0
        self.gesture_max = 0
        self.gesture_t0 = None
        self.down = None
        self.x_prev = self.y_prev = None
        self.max_excursion = 0.0
        self.drag_ready = False
        self.dragging = False
        self.acc_w = self.acc_h = 0.0
        self.multi_start = None
        self.multi_last = None
        self.multi_tail = None
        self.multi_moved = False
        self.multi_max_excursion = 0.0
        self.hover_gesture = False

    def set_hover(self, on):
        """Hover: move the pointer but never synthesize a button, click or wheel.

        The latch is refreshed by the bar; a current gesture stays move-only after the
        button is released, so a modal operator cannot get a click when the finger
        finally lifts. A new contact after release behaves normally again.
        """
        on = bool(on)
        if on == self.hover:
            return
        self.hover = on
        if on:
            self.hover_gesture = True
            self.last_tap = None
            if self.dragging:
                self.mouse.button(BTN_LEFT, False)
                self.dragging = False
            if self.debug:
                self.log('hover on; buttons suppressed')
        elif self.debug:
            self.log('hover off; current contact stays move-only' if self.hover_gesture
                     else 'hover off')
        if not on and self.gesture_max == 0:
            # No contact to protect: do not let a pre-contact hover latch bleed into
            # a later two-finger gesture (which starts without _start_single).
            self.hover_gesture = False

    def pin(self):
        """park the pointer in a corner we can compute from, then undo any gesture it opened.

        Returns True when the corner is known and the pin was emitted, False otherwise.
        """
        corner = self.known_corner()
        if corner is None:
            self.calibrated = False
            if self.debug:
                self.log('pin: no known corner; absolute calibration unavailable')
            return False
        self.mouse.pin_corner()
        self.pos[0], self.pos[1] = corner
        self.close_overview()
        self.later(0.35, self.close_overview)   # the gesture may open after the pin
        if self.debug:
            self.log(f'pin -> {self.pos[0]:.1f},{self.pos[1]:.1f}')
        return True

    def set_rect(self, rect, transform=None):
        """re-read the output geometry; absolute mode has to find its position again."""
        new = dict(rect)
        new_t = transform or self.transform
        changed = new != self.rect or new_t != self.transform
        self.rect = new
        self.transform = new_t
        if changed and self.mode == 'absolute':
            self.calibrated = False
            self.pin()

    def move_to(self, xr, yr):
        """absolute: put the pointer under the finger, given the last known position."""
        r = self.rect
        lx, ly = to_logical(xr, yr, self.w_raw, self.h_raw, self.transform)
        tx = r['x'] + lx / r['scale']
        ty = r['y'] + ly / r['scale']
        if self.debug:
            self.log(f'to raw({xr},{yr}) logical({lx:.1f},{ly:.1f}) target({tx:.1f},{ty:.1f}) '
                     f'from({self.pos[0]:.1f},{self.pos[1]:.1f})')
        dx, dy = tx - self.pos[0], ty - self.pos[1]
        if abs(dx) > 3000 or abs(dy) > 3000:   # drifted (another device moved it): re-pin
            self.pin()
            dx, dy = tx - self.pos[0], ty - self.pos[1]
        self.mouse.move(dx, dy)
        self.pos[0], self.pos[1] = tx, ty

    def _start_single(self, now, x, y):
        self.gesture_max = 1
        self.gesture_t0 = now
        self.down = (now, x, y)
        self.x_prev, self.y_prev = x, y
        self.max_excursion = 0.0
        self.drag_ready = (self.last_tap is not None
                           and (now - self.last_tap) < self.double_gap)
        self.dragging = False
        self.acc_w = self.acc_h = 0.0
        self.multi_start = self.multi_last = None
        self.multi_tail = None
        self.multi_moved = False
        self.multi_max_excursion = 0.0
        self.hover_gesture = bool(self.hover)
        if self.mode == 'absolute':
            if not self.calibrated:
                self.calibrated = self.pin()   # the startup pin may have been dropped
            if self.calibrated:
                self.move_to(x, y)
        if self.debug:
            self.log(f'single down raw({x},{y}) drag_ready={self.drag_ready}')

    def _move_single(self, now, x, y):
        if self.down is None:
            return
        t0, x0, y0 = self.down
        self.max_excursion = max(self.max_excursion, abs(x - x0), abs(y - y0))
        if self.hover_gesture or self.hover:
            if self.mode == 'absolute':
                if self.calibrated:
                    self.move_to(x, y)
            else:
                dx, dy = rotate_delta(x - self.x_prev, y - self.y_prev, self.transform)
                self.mouse.move(dx / self.rect['scale'] * self.speed,
                                dy / self.rect['scale'] * self.speed)
            self.x_prev, self.y_prev = x, y
            return
        if self.mode == 'absolute':
            if not self.calibrated:
                return
            if not self.dragging:
                # In direct-touch mode the tap tolerance is the drag threshold: a
                # touch that stays inside it is a click, one that leaves it is a drag.
                if self.max_excursion > self.tap_move:
                    # Press while the pointer is still at the touch origin, then catch
                    # up: the app sees a drag that starts where the finger landed.
                    self.mouse.button(BTN_LEFT, True)
                    self.dragging = True
                    self.move_to(x, y)
                # else: buffer the movement; the pointer stays at the origin
            else:
                self.move_to(x, y)
        else:
            if not self.dragging and self.drag_ready and self.max_excursion > self.drag_slop:
                self.mouse.button(BTN_LEFT, True)   # tap, tap, hold, move = drag
                self.dragging = True
            dx, dy = rotate_delta(x - self.x_prev, y - self.y_prev, self.transform)
            self.mouse.move(dx / self.rect['scale'] * self.speed,
                            dy / self.rect['scale'] * self.speed)
        self.x_prev, self.y_prev = x, y

    def _start_multi(self, now, points, n):
        if self.gesture_t0 is None:
            self.gesture_t0 = now
        prior_moved = (self.multi_moved if self.gesture_max >= 2 else
                       self.gesture_max == 1 and self.max_excursion > self.tap_move)
        self.gesture_max = max(self.gesture_max, n)
        c = centroid(points)
        self.multi_start = c
        self.multi_last = c
        self.multi_tail = None
        self.multi_max_excursion = 0.0
        self.multi_moved = bool(prior_moved)
        self.hover_gesture = self.hover_gesture or bool(self.hover)
        self.acc_w = self.acc_h = 0.0
        if self.dragging:                  # a second finger cancels a single-finger drag
            self.mouse.button(BTN_LEFT, False)
            self.dragging = False
            self.multi_moved = True        # ... and this is not a two-finger tap
        self.down = None
        if self.mode == 'absolute':
            # A multi-finger tap should click under the fingers, not at the last
            # single-touch position.
            if not self.calibrated:
                self.calibrated = self.pin()
            if self.calibrated:
                self.move_to(c[0], c[1])
        if self.debug:
            self.log(f'multi start n={n} centroid=({c[0]:.1f},{c[1]:.1f})')

    def _move_two(self, now, points):
        c = centroid(points)
        if self.hover_gesture or self.hover:
            self.multi_last = c
            self.multi_moved = True
            return
        if self.multi_start is None or self.multi_last is None:
            self.multi_start = self.multi_last = c
            return
        self.multi_max_excursion = max(self.multi_max_excursion,
                                       abs(c[0] - self.multi_start[0]),
                                       abs(c[1] - self.multi_start[1]))
        dx, dy = rotate_delta(c[0] - self.multi_last[0], c[1] - self.multi_last[1],
                              self.transform)
        self.multi_last = c
        self.acc_w += dx / self.rect['scale'] * self.speed
        self.acc_h += dy / self.rect['scale'] * self.speed
        wheel_v = wheel_h = 0
        while abs(self.acc_w) >= self.click_px:
            step = 1 if self.acc_w > 0 else -1
            wheel_h += -step
            self.acc_w -= step * self.click_px
        while abs(self.acc_h) >= self.click_px:
            step = 1 if self.acc_h > 0 else -1
            wheel_v += step
            self.acc_h -= step * self.click_px
        if wheel_v or wheel_h:
            self.mouse.scroll(wheel_v, wheel_h)
            self.multi_moved = True
        if self.multi_max_excursion > self.tap_move:
            self.multi_moved = True

    def _update_multi(self, now, points, n):
        c = centroid(points)
        if self.last_n < n:
            # A finger joined: the centroid jumps. Start a new baseline, but keep any
            # movement/scroll already seen so a two-finger scroll cannot become a tap.
            self.multi_start = c
            self.multi_last = c
            self.multi_max_excursion = 0.0
        else:
            self.multi_last = c
            if self.multi_start is not None:
                self.multi_max_excursion = max(self.multi_max_excursion,
                                               abs(c[0] - self.multi_start[0]),
                                               abs(c[1] - self.multi_start[1]))
        if self.multi_max_excursion > self.tap_move:
            self.multi_moved = True
        if self.hover_gesture or self.hover:
            self.multi_moved = True
        self.gesture_max = max(self.gesture_max, n)

    def frame(self, now, points):
        """process one SYN frame of active contacts (raw coordinates)."""
        n = len(points)
        if n == 0:
            self.finish(now)
            return
        if self.gesture_max >= 2 and n < self.gesture_max:
            # Fingers are lifting one at a time. Do not start a new single-finger
            # gesture in the middle of a multi-finger one; a two-finger tap must still
            # be a right click even when the lifts are not simultaneous. Movement of
            # the remaining fingers cancels the tap. A three-finger gesture does not
            # become a two-finger scroll after a lift; it ends when all fingers are up.
            c = centroid(points)
            if self.multi_tail is None or self.multi_tail[0] != n:
                self.multi_tail = (n, c)
            elif max(abs(c[0] - self.multi_tail[1][0]),
                     abs(c[1] - self.multi_tail[1][1])) > self.tap_move:
                self.multi_moved = True
            self.last_n = n
            return
        if n == 1:
            x, y = points[0]
            if self.last_n == 0:
                self._start_single(now, x, y)
            elif self.last_n == 1:
                self._move_single(now, x, y)
            self.last_n = 1
            return
        if self.last_n < 2:
            self._start_multi(now, points, n)
        elif n == 2:
            self._move_two(now, points)
        else:
            self._update_multi(now, points, n)
        self.last_n = n

    def cancel(self):
        """drop the current gesture without clicking (e.g. SYN_DROPPED)."""
        if self.dragging:
            self.mouse.button(BTN_LEFT, False)
        self._reset_gesture()
        self.last_tap = None
        if self.debug:
            self.log('gesture cancelled')

    def finish(self, now):
        """finalize the current gesture (all contacts up). Safe to call twice."""
        if self.gesture_max == 0:
            return
        if self.mode == 'absolute' and not self.calibrated:
            # Without a known pointer corner a click would land somewhere arbitrary.
            if self.dragging:
                self.mouse.button(BTN_LEFT, False)
            self.last_tap = None
            self._reset_gesture()
            return
        if self.hover_gesture or self.hover:
            # Hover is pointer-only: no left/right/middle click on lift, even if the
            # bar button was released while the finger was still down.
            if self.dragging:
                self.mouse.button(BTN_LEFT, False)
            self.last_tap = None
            if self.debug:
                self.log('finish: hover contact, no click')
            self._reset_gesture()
            return
        duration = now - (self.gesture_t0 if self.gesture_t0 is not None else now)
        if self.gesture_max == 1:
            if self.dragging:
                self.mouse.button(BTN_LEFT, False)      # end the drag; no click
                self.last_tap = None
            elif (self.down is not None and duration <= self.tap_time
                  and self.max_excursion <= self.tap_move):
                self.mouse.click(BTN_LEFT)              # a tap, or the 2nd tap of a double tap
                self.last_tap = now
            else:
                self.last_tap = None
        elif self.gesture_max == 2:
            if not self.multi_moved and duration <= self.tap_time:
                self.mouse.click(BTN_RIGHT)
            self.last_tap = None
        else:
            if not self.multi_moved and duration <= self.tap_time:
                self.mouse.click(BTN_MIDDLE)
            self.last_tap = None
        if self.debug:
            self.log(f'finish max={self.gesture_max} dur={duration:.2f} '
                     f'moved={self.max_excursion:.0f} multi_moved={self.multi_moved}')
        self._reset_gesture()


def main():
    target = os.environ.get('DUOTOUCH_DEVICE', '')
    if not target:
        sys.exit('set DUOTOUCH_DEVICE to the output to use (e.g. DSI-2), '
                 'or to a /dev/input/eventN node directly')
    speed = float(os.environ.get('DUOTOUCH_GAIN', '1.0'))
    mode = os.environ.get('DUOTOUCH_MODE', 'relative')
    rot = os.environ.get('DUOTOUCH_ROTATE', '')        # '0'|'90'|'180'|'270' overrides niri's transform
    if mode == 'absolute' and focused_output() is None and layout_bounds() is None:
        sys.exit('absolute mode without niri needs DUOTOUCH_LAYOUT_SIZE="w,h" '
                 '(and DUOTOUCH_OUTPUT_RECT for the panel)')
    node = find_device(target)
    dev = os.open(node, os.O_RDONLY | os.O_NONBLOCK)
    fcntl.ioctl(dev, EVIOCGRAB, 1)
    mouse = Mouse()

    rect = output_rect(target)

    def rotation_for(r):
        """the rotation the digitizer actually needs.

        DUOTOUCH_ROTATE=0|90|180|270 forces it; `auto` derives it from niri's output
        transform, inverted: on this device the digitizer is mounted opposite to the
        display, so in the laptop posture niri reports 270 where the correct mapping is
        90 (and the other landscape will report 90 where 270 is right). 90 and 270 are
        each other's inverse, every other transform is self-inverse, so the portrait
        postures keep their own value - which is why portrait worked unmodified.
        """
        if rot in ('0', '90', '180', '270'):
            return 'Normal' if rot == '0' else rot
        t = r['transform']
        return {'90': '270', '270': '90'}.get(t, t) or 'Normal'

    def known_corner():
        """the corner the +40000 pin reaches: the focused output's bottom-right."""
        fr = focused_output()
        if fr:
            if (fr['name'] and not target.startswith('/dev/')
                    and fr['name'] != target):
                log(f'pin: focused output {fr["name"]} != {target}; '
                    f'using {fr["name"]}\'s corner')
            return (fr['x'] + fr['w'] - 1, fr['y'] + fr['h'] - 1)
        # Without niri there is no focused-output query. The pin lands at the
        # compositor's clamp corner; the closest documented equivalent is the
        # whole-layout bottom-right. DUOTOUCH_LAYOUT_SIZE supplies it.
        bounds = layout_bounds()
        if bounds is None:
            log('pin: no focused output and no DUOTOUCH_LAYOUT_SIZE; '
                'absolute calibration unavailable')
            return None
        w, h = bounds
        log(f'pin: no focused output; assuming layout corner {w:.0f},{h:.0f}')
        return (w - 1, h - 1)

    core = TouchpadCore(
        mouse, mode, rect,
        abs_max(dev, ABS_MT_POSITION_X) or abs_max(dev, 0) or 1350,
        abs_max(dev, ABS_MT_POSITION_Y) or abs_max(dev, 1) or 1800,
        speed=speed, transform=rotation_for(rect), known_corner=known_corner,
        close_overview=close_overview,
        later=lambda delay, fn: threading.Timer(delay, fn).start(),
        debug=DEBUG, logfn=log)

    last_hover = [False]

    def sync_hover():
        on = hover_active()
        if on != last_hover[0]:
            last_hover[0] = on
            core.set_hover(on)
            log(f'hover {"on" if on else "off"}')

    sync_hover()

    def refresh():
        """re-read the output geometry: rotation and size change when the panel folds."""
        r = output_rect(target)
        core.set_rect(r, rotation_for(r))

    if mode == 'absolute':
        time.sleep(0.8)                        # let the compositor pick up the new device
        core.pin()                             # known start: the focused corner
        # Leave calibrated=False: the first contact pins again. That is the only
        # recovery if the compositor dropped the startup pin because the uinput
        # device had not appeared yet. It costs one corner hop on the first touch.
        r = core.rect
        log(f'touchpad on {node} ({target}) ABSOLUTE {r["w"]}x{r["h"]} at x={r["x"]}, '
            f'transform {core.transform}{" (forced)" if rot else ""}')
    else:
        log(f'touchpad on {node} ({target}) relative, scale {rect["scale"]} gain {speed}, '
            f'transform {core.transform}{" (forced)" if rot else ""}')
    log(f'thresholds tap_move={core.tap_move:.0f}px tap_time={core.tap_time:.2f}s '
        f'double_gap={core.double_gap:.2f}s drag_slop={core.drag_slop:.0f}px')

    slots = {}            # slot -> [x, y, tracking_id]
    slot = 0
    last_pos = {}             # slot -> [x, y], used to seed a re-used contact
    last_refresh = [0.0]
    stopping = {'v': False}

    def stop(*_):
        stopping['v'] = True
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    try:
        while not stopping['v']:
            r, _, _ = select.select([dev], [], [], 0.25)
            sync_hover()
            if not r:
                if time.monotonic() - last_refresh[0] > 2.0:   # the panel may have folded
                    last_refresh[0] = time.monotonic()
                    refresh()
                continue
            try:
                data = os.read(dev, EV_FMT.size * 128)
            except OSError:
                break
            for off in range(0, len(data) - EV_FMT.size + 1, EV_FMT.size):
                _, _, typ, code, val = EV_FMT.unpack_from(data, off)
                if typ == EV_ABS and code == ABS_MT_SLOT:
                    slot = val
                elif typ == EV_ABS and code == ABS_MT_TRACKING_ID:
                    if val >= 0:
                        # seed from this slot's last position: a frame may carry only the
                        # axis that changed, and the first frame may carry no position
                        lp = last_pos.get(slot) or [None, None]
                        sx = lp[0] if lp[0] is not None else abs_value(dev, ABS_MT_POSITION_X)
                        sy = lp[1] if lp[1] is not None else abs_value(dev, ABS_MT_POSITION_Y)
                        slots[slot] = [sx, sy, val]
                    else:
                        slots.pop(slot, None)
                elif typ == EV_ABS and code == ABS_MT_POSITION_X:
                    last_pos.setdefault(slot, [None, None])[0] = val
                    if slot in slots:
                        slots[slot][0] = val
                elif typ == EV_ABS and code == ABS_MT_POSITION_Y:
                    last_pos.setdefault(slot, [None, None])[1] = val
                    if slot in slots:
                        slots[slot][1] = val
                elif typ == EV_SYN and code == SYN_DROPPED:
                    # The kernel dropped events: a contact may be gone without a
                    # tracking-id removal. Do not leave a button held or a gesture
                    # half-open; start clean on the next frame.
                    core.cancel()
                    slots.clear()
                    last_pos.clear()
                    log('SYN_DROPPED; cleared contacts')
                elif typ == EV_SYN and code == SYN_REPORT:
                    known = [s for s in slots.values() if s[0] is not None and s[1] is not None]
                    pts = [tuple(s[:2]) for s in known]
                    now = time.monotonic()
                    if DEBUG:
                        log(f'frame n={len(pts)} pts={pts}')
                    core.frame(now, pts)
    finally:
        mouse.close()
        os.close(dev)
        log('touchpad released')


if __name__ == '__main__':
    main()
