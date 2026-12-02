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

Gestures, both modes:

  1 finger, move ............ pointer — motion alone never presses a button
  1 finger, tap ............. left click
  1 finger, double tap + hold ... drag (button held while moving)
  2 fingers, drag ........... scroll
  2 fingers, tap ............ right click
  3 fingers, tap ............ middle click   (Blender: orbit)

Dragging is also done the way a laptop does it: hold the Hingeboard bar's mouse-1 button
with one finger and move on the pad with another — the button stays down while you move.

Environment (all optional except DUOTOUCH_DEVICE):
  DUOTOUCH_DEVICE        output name (DSI-2) or /dev/input/eventN
  DUOTOUCH_MODE          relative | absolute
  DUOTOUCH_GAIN          pointer speed, 1.0 = 1:1 with physical distance
  DUOTOUCH_ROTATE        0|90|180|270 forces the panel rotation (default: from the
                         compositor, inverted for this digitizer)
  DUOTOUCH_OUTPUT_RECT   "x,y,w,h,scale[,transform]" when the compositor is not niri
  DUOTOUCH_LAYOUT_SIZE   "w,h" of the whole output layout when the compositor is not niri
  DUOTOUCH_OVERVIEW_CMD  command that closes an overview the corner pin may open
                         (default "niri msg action close-overview", empty = never)

Stop with SIGTERM/Ctrl+C: the grab is released and the panel is a touchscreen again.
"""
import fcntl, json, os, select, signal, struct, subprocess, sys, threading, time

EVIOCGRAB = 0x40044590
EV_FMT = struct.Struct('llHHi')
EV_SYN, EV_KEY, EV_ABS, EV_REL = 0, 1, 3, 2
SYN_REPORT = 0
BTN_LEFT, BTN_RIGHT, BTN_MIDDLE = 0x110, 0x111, 0x112
REL_X, REL_Y, REL_WHEEL, REL_HWHEEL = 0, 1, 8, 6
ABS_MT_SLOT, ABS_MT_POSITION_X, ABS_MT_POSITION_Y, ABS_MT_TRACKING_ID = 0x2F, 0x35, 0x36, 0x39
UI_DEV_CREATE, UI_DEV_DESTROY = 0x5501, 0x5502
UI_SET_EVBIT, UI_SET_KEYBIT, UI_SET_RELBIT = 0x40045564, 0x40045565, 0x40045566

TAP_MOVE = 12        # raw px of movement still counted as a tap
TAP_TIME = 0.30      # s
DOUBLE_GAP = 0.35    # s between two taps that makes the second one a drag candidate
CLICK_PX = 28.0      # logical px of two-finger travel per wheel click
PIN = 40000          # REL units to slam the pointer into the top-left corner
DEBUG = bool(os.environ.get('DUOTOUCH_DEBUG'))


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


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


def find_device(target):
    if target.startswith('/dev/'):
        return target
    want = f'touchfilter-{target}'
    for ev in sorted(os.listdir('/sys/class/input')):
        if not ev.startswith('event'):
            continue
        try:
            with open(f'/sys/class/input/{ev}/device/name') as f:
                if f.read().strip() == want:
                    return '/dev/input/' + ev
        except OSError:
            continue
    sys.exit(f'no device named {want} (is touchfilter running?)')


def output_rect(name):
    """the logical rectangle of an output: x, y, w, h, scale, transform.

    Taken from niri when it is running; otherwise from DUOTOUCH_OUTPUT_RECT
    ("x,y,w,h,scale,transform"), so another compositor can drive the pad by exporting it.
    """
    try:
        out = subprocess.run(['niri', 'msg', '--json', 'outputs'], capture_output=True,
                             text=True, timeout=5).stdout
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


EVIOCGABS = 0x80184540      # _IOR('E', 0x40 + abs, struct input_absinfo) = 6 * s32


def layout_bounds():
    """the full logical size of the output layout (all outputs side by side)"""
    try:
        out = subprocess.run(['niri', 'msg', '--json', 'outputs'], capture_output=True,
                             text=True, timeout=5).stdout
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
        r = output_rect(os.environ.get('DUOTOUCH_DEVICE', ''))
        return (r['x'] + r['w'], r['y'] + r['h'])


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
        """hold or release a button (used by tap-drag)"""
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


def main():
    target = os.environ.get('DUOTOUCH_DEVICE', '')
    if not target:
        sys.exit('set DUOTOUCH_DEVICE to the output to use (e.g. DSI-2), '
                 'or to a /dev/input/eventN node directly')
    scale = float(os.environ.get('DUOTOUCH_SCALE', '2.75'))
    speed = float(os.environ.get('DUOTOUCH_GAIN', '1.0'))
    mode = os.environ.get('DUOTOUCH_MODE', 'relative')
    rot = os.environ.get('DUOTOUCH_ROTATE', '')        # '0'|'90'|'180'|'270' overrides niri's transform
    node = find_device(target)
    dev = os.open(node, os.O_RDONLY | os.O_NONBLOCK)
    fcntl.ioctl(dev, EVIOCGRAB, 1)
    mouse = Mouse()

    state = {'rect': output_rect(target), 'w_raw': abs_max(dev, 0) or 1350,
             'h_raw': abs_max(dev, 1) or 1800, 'bounds': layout_bounds()}
    pos = [0.0, 0.0]
    calib = [False]        # absolute mode: the first contact re-pins, in case the startup pin was dropped

    def pin():
        """park the pointer in a corner we can compute from, then undo any gesture it opened"""
        mouse.pin_corner()
        r = state['rect']                      # niri keeps the pointer inside the focused
        pos[0] = r['x'] + r['w'] - 1           # output, so that is the corner the pin reaches
        pos[1] = r['y'] + r['h'] - 1
        close_overview()
        threading.Timer(0.35, close_overview).start()   # the gesture may open after the pin

    def refresh():
        """re-read the output geometry: rotation and size change when the panel folds"""
        r = output_rect(target)
        if r != state['rect']:
            state['rect'] = r
            state['bounds'] = layout_bounds()
            if mode == 'absolute':
                pin()                          # the pointer's position is unknown again
        return state['rect']

    def rotation():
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
        t = state['rect']['transform']
        return {'90': '270', '270': '90'}.get(t, t)

    if mode == 'absolute':
        time.sleep(0.8)                        # let the compositor pick up the new device
        pin()                                  # known start: the layout's bottom-right corner
        r = state['rect']
        log(f'touchpad on {node} ({target}) ABSOLUTE {r["w"]}x{r["h"]} at x={r["x"]}, '
            f'transform {rotation()}{" (forced)" if rot else ""}')
    else:
        log(f'touchpad on {node} ({target}) relative, scale {scale} gain {speed}, '
            f'transform {rotation()}{" (forced)" if rot else ""}')

    def move_to(xr, yr):
        """absolute: put the pointer under the finger, given the last known position"""
        r = state['rect']
        lx, ly = to_logical(xr, yr, state['w_raw'], state['h_raw'], rotation())
        tx = r['x'] + lx / r['scale']
        ty = r['y'] + ly / r['scale']
        if DEBUG:
            log(f'to raw({xr},{yr}) logical({lx:.1f},{ly:.1f}) target({tx:.1f},{ty:.1f}) '
                f'from({pos[0]:.1f},{pos[1]:.1f})')
        dx, dy = tx - pos[0], ty - pos[1]
        if abs(dx) > 3000 or abs(dy) > 3000:   # drifted (another device moved it): re-pin
            pin()
            dx, dy = tx - pos[0], ty - pos[1]
        mouse.move(dx, dy)
        pos[0], pos[1] = tx, ty

    slots = {}            # slot -> [x, y, tracking_id]
    slot = 0
    down = None           # (t0, x, y) of a single-finger contact
    last_n = 0
    tap_candidate = None  # (t0, fingers)
    last_two = None       # centroid of two fingers
    acc_w = acc_h = 0.0
    x_prev = y_prev = 0
    last_pos = [None, None]   # last raw position seen, used to seed a new contact
    last_refresh = [0.0]
    last_tap = [0.0]          # when the last single-finger tap completed
    drag_ready = [False]      # this contact is the second tap of a double tap
    dragging = [False]        # ... and it has turned into a held left button drag
    stopping = {'v': False}

    def stop(*_):
        stopping['v'] = True
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    try:
        while not stopping['v']:
            r, _, _ = select.select([dev], [], [], 0.25)
            if not r:
                if time.time() - last_refresh[0] > 2.0:   # the panel may have folded
                    last_refresh[0] = time.time()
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
                        # seed from the last position seen: a frame may carry only the axis
                        # that changed, and the first frame may carry no position at all
                        sx = last_pos[0] if last_pos[0] is not None else abs_value(dev, ABS_MT_POSITION_X)
                        sy = last_pos[1] if last_pos[1] is not None else abs_value(dev, ABS_MT_POSITION_Y)
                        slots[slot] = [sx, sy, val]
                    else:
                        slots.pop(slot, None)
                elif typ == EV_ABS and code == ABS_MT_POSITION_X:
                    last_pos[0] = val
                    if slot in slots:
                        slots[slot][0] = val
                elif typ == EV_ABS and code == ABS_MT_POSITION_Y:
                    last_pos[1] = val
                    if slot in slots:
                        slots[slot][1] = val
                elif typ == EV_SYN and code == SYN_REPORT:
                    known = [s for s in slots.values() if s[0] is not None and s[1] is not None]
                    n = len(known)
                    pts = [tuple(s[:2]) for s in known]
                    if DEBUG:
                        log(f'frame n={n} pts={pts}')
                    now = time.time()
                    if n == 1:
                        x, y = pts[0]
                        if last_n != 1 or down is None:     # fresh contact (or lifted from 2+)
                            down = (now, x, y)
                            tap_candidate = (now, 1)
                            drag_ready[0] = (now - last_tap[0]) < DOUBLE_GAP   # second tap
                            dragging[0] = False
                            refresh()
                            if mode == 'absolute':
                                if not calib[0]:
                                    pin()             # the startup pin may have been dropped
                                    calib[0] = True
                                move_to(x, y)
                        else:
                            t0, x0, y0 = down
                            if drag_ready[0] and not dragging[0] and \
                                    max(abs(x - x0), abs(y - y0)) > TAP_MOVE:
                                mouse.button(BTN_LEFT, True)     # tap, tap, hold, move = drag
                                dragging[0] = True
                            if mode == 'absolute':
                                move_to(x, y)
                            else:
                                dx, dy = rotate_delta(x - x_prev, y - y_prev, rotation())
                                mouse.move(dx / state['rect']['scale'] * speed,
                                           dy / state['rect']['scale'] * speed)
                        x_prev, y_prev = x, y
                        last_two = None
                    elif n == 2:
                        cx = sum(p[0] for p in pts) / 2.0
                        cy = sum(p[1] for p in pts) / 2.0
                        if last_two is None:
                            last_two = (cx, cy)
                            tap_candidate = (now, 2)
                        else:
                            cdx, cdy = rotate_delta(cx - last_two[0], cy - last_two[1],
                                                    rotation())
                            acc_w += cdx / state['rect']['scale'] * speed
                            acc_h += cdy / state['rect']['scale'] * speed
                            last_two = (cx, cy)
                            wheel_v = wheel_h = 0
                            while abs(acc_w) >= CLICK_PX:
                                step = 1 if acc_w > 0 else -1
                                wheel_h += -step
                                acc_w -= step * CLICK_PX
                            while abs(acc_h) >= CLICK_PX:
                                step = 1 if acc_h > 0 else -1
                                wheel_v += step
                                acc_h -= step * CLICK_PX
                            if wheel_v or wheel_h:
                                mouse.scroll(wheel_v, wheel_h)
                        if dragging[0]:
                            mouse.button(BTN_LEFT, False)
                            dragging[0] = False
                        down = None
                    else:
                        if dragging[0]:
                            mouse.button(BTN_LEFT, False)
                            dragging[0] = False
                        down = None
                        last_two = None
                        if n >= 3:
                            tap_candidate = (now, 3)
                    last_n = n
                elif typ == EV_KEY and code == 0x14A and val == 0:
                    # touch lifted (BTN_TOUCH up): a short, still contact is a click
                    if down is not None:
                        t0, x0, y0 = down
                        held = time.time() - t0
                        moved = max(abs(x_prev - x0), abs(y_prev - y0))
                        if dragging[0]:
                            mouse.button(BTN_LEFT, False)          # end the tap-drag
                            last_tap[0] = 0.0
                        elif held < TAP_TIME and moved <= TAP_MOVE:
                            mouse.click(BTN_LEFT)                  # a tap, or the 2nd tap of a double tap
                            last_tap[0] = time.time()
                        else:
                            last_tap[0] = 0.0
                        down = None
                        dragging[0] = False
                        drag_ready[0] = False
                    elif tap_candidate:
                        t0, nf = tap_candidate
                        if time.time() - t0 < TAP_TIME:
                            if nf == 2:
                                mouse.click(BTN_RIGHT)
                            elif nf == 3:
                                mouse.click(BTN_MIDDLE)
                        last_tap[0] = 0.0
                        tap_candidate = None
                        last_two = None
                        acc_w = acc_h = 0.0
    finally:
        mouse.close()
        os.close(dev)
        log('touchpad released')


main()
