"""Capture a visible foreground client area and replay a single Lumine action on Windows."""

import ctypes as c
from ctypes import wintypes as w
from dataclasses import dataclass
import math
import ntpath
from numbers import Real
import operator
import struct
import threading
import time
import zlib


user = c.WinDLL('user32', use_last_error=True)
gdi = c.WinDLL('gdi32', use_last_error=True)
kernel = c.WinDLL('kernel32', use_last_error=True)


def bind(dll, name, result, *args):
    fn = getattr(dll, name)
    fn.restype, fn.argtypes = result, list(args)
    return fn


enum_callback = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
enum_windows = bind(user, 'EnumWindows', w.BOOL, enum_callback, w.LPARAM)
visible = bind(user, 'IsWindowVisible', w.BOOL, w.HWND)
iconic = bind(user, 'IsIconic', w.BOOL, w.HWND)
foreground = bind(user, 'GetForegroundWindow', w.HWND)
shell = bind(user, 'GetShellWindow', w.HWND)
desktop = bind(user, 'GetDesktopWindow', w.HWND)
title_length = bind(user, 'GetWindowTextLengthW', c.c_int, w.HWND)
window_title = bind(user, 'GetWindowTextW', c.c_int, w.HWND, w.LPWSTR, c.c_int)
window_class = bind(user, 'GetClassNameW', c.c_int, w.HWND, w.LPWSTR, c.c_int)
window_pid = bind(user, 'GetWindowThreadProcessId', w.DWORD, w.HWND, c.POINTER(w.DWORD))
open_process = bind(kernel, 'OpenProcess', w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
close_handle = bind(kernel, 'CloseHandle', w.BOOL, w.HANDLE)
image_name = bind(kernel, 'QueryFullProcessImageNameW', w.BOOL, w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD))
set_foreground = bind(user, 'SetForegroundWindow', w.BOOL, w.HWND)
restore = bind(user, 'ShowWindowAsync', w.BOOL, w.HWND, c.c_int)
client_rect = bind(user, 'GetClientRect', w.BOOL, w.HWND, c.POINTER(w.RECT))
to_screen = bind(user, 'ClientToScreen', w.BOOL, w.HWND, c.POINTER(w.POINT))
window_at = bind(user, 'WindowFromPoint', w.HWND, w.POINT)
root_window = bind(user, 'GetAncestor', w.HWND, w.HWND, w.UINT)
cursor_pos = bind(user, 'GetCursorPos', w.BOOL, c.POINTER(w.POINT))
set_cursor_pos = bind(user, 'SetCursorPos', w.BOOL, c.c_int, c.c_int)
system_metric = bind(user, 'GetSystemMetrics', c.c_int, c.c_int)
async_key_state = bind(user, 'GetAsyncKeyState', c.c_short, c.c_int)
get_dc = bind(user, 'GetDC', w.HDC, w.HWND)
release_dc = bind(user, 'ReleaseDC', c.c_int, w.HWND, w.HDC)
create_dc = bind(gdi, 'CreateCompatibleDC', w.HDC, w.HDC)
delete_dc = bind(gdi, 'DeleteDC', w.BOOL, w.HDC)
select = bind(gdi, 'SelectObject', w.HANDLE, w.HDC, w.HANDLE)
delete_object = bind(gdi, 'DeleteObject', w.BOOL, w.HANDLE)
create_dib = bind(gdi, 'CreateDIBSection', w.HBITMAP, w.HDC, c.c_void_p, w.UINT, c.POINTER(c.c_void_p), w.HANDLE, w.DWORD)
blit = bind(gdi, 'StretchBlt', w.BOOL, w.HDC, c.c_int, c.c_int, c.c_int, c.c_int, w.HDC, c.c_int, c.c_int, c.c_int, c.c_int, w.DWORD)
stretch_mode = bind(gdi, 'SetStretchBltMode', c.c_int, w.HDC, c.c_int)
flush = bind(gdi, 'GdiFlush', w.BOOL)
dpi_context = bind(user, 'SetThreadDpiAwarenessContext', w.HANDLE, w.HANDLE)


@dataclass(frozen=True)
class Window:
    hwnd: int
    title: str
    exe: str
    pid: int


def _selectable(hwnd):
    if not hwnd or not visible(hwnd) or hwnd in (desktop(), shell()):
        return False
    name = c.create_unicode_buffer(256)
    window_class(hwnd, name, len(name))
    return name.value not in {'Progman', 'WorkerW', 'Shell_TrayWnd', 'Shell_SecondaryTrayWnd'}


def list_windows():
    windows = []

    @enum_callback
    def visit(hwnd, unused):
        if not _selectable(hwnd) or not title_length(hwnd):
            return True
        name = c.create_unicode_buffer(title_length(hwnd) + 1)
        window_title(hwnd, name, len(name))
        if not name.value.strip():
            return True
        pid = w.DWORD()
        window_pid(hwnd, c.byref(pid))
        proc = open_process(0x1000, False, pid.value)
        exe = ''
        if proc:
            try:
                buf = c.create_unicode_buffer(32768)
                size = w.DWORD(len(buf))
                if image_name(proc, 0, buf, c.byref(size)):
                    exe = ntpath.basename(buf.value)
            finally:
                close_handle(proc)
        windows.append(Window(hwnd, name.value, exe, pid.value))
        return True

    if not enum_windows(visit, 0):
        raise c.WinError(c.get_last_error())
    return windows


class FrameUnavailable(RuntimeError):
    """The same game window may become usable again without restarting the session."""
    possibly_sent = False


def is_foreground(hwnd):
    return bool(hwnd and foreground() == hwnd and not iconic(hwnd) and _selectable(hwnd))


def focus_window(hwnd):
    if not _selectable(hwnd):
        return False
    if iconic(hwnd):
        restore(hwnd, 9)  # SW_RESTORE
    if not is_foreground(hwnd):
        set_foreground(hwnd)
    return is_foreground(hwnd)


def stop_pressed():
    return bool(async_key_state(0x77) & 0x8001)  # F8


def _png(bgra, width, height):
    rgb = bytearray(width * height * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = bgra[2::4], bgra[1::4], bgra[0::4]
    if max(rgb) <= 2:
        raise FrameUnavailable('Current capture is black, Paused.Make sure the game window is visible, or switch to borderless windowed mode.')
    stride = width * 3
    filtered = b''.join(b'\0' + rgb[i:i + stride] for i in range(0, len(rgb), stride))

    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))

    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(filtered, 2)) + chunk(b'IEND', b''))


def _client_bounds(hwnd):
    rect, origin = w.RECT(), w.POINT()
    if not client_rect(hwnd, c.byref(rect)) or not to_screen(hwnd, c.byref(origin)):
        raise RuntimeError('Cannot read game window coordinates.')
    return origin.x, origin.y, rect.right, rect.bottom


_last_frame = threading.local()


def _window_identity(hwnd):
    pid = w.DWORD()
    tid = window_pid(hwnd, c.byref(pid))
    return hwnd, pid.value, tid


def belongs_to_process(hwnd, pid):
    identity = _window_identity(hwnd)
    return bool(identity[2] and identity[1] == pid)


def _uncovered(hwnd, x, y, width, height):
    # Topmost overlays can cover the client while the game remains the foreground window.
    for fy in (0.03, 0.25, 0.5, 0.75, 0.97):
        for fx in (0.03, 0.25, 0.5, 0.75, 0.97):
            p = w.POINT(x + int(width * fx), y + int(height * fy))
            if root_window(window_at(p), 2) != hwnd:
                return False
    return is_foreground(hwnd)


def capture(hwnd):
    _last_frame.geometry = None
    if not is_foreground(hwnd):
        raise FrameUnavailable('Game lost focus, Paused.')
    previous = dpi_context(-4)  # PER_MONITOR_AWARE_V2 for physical client coordinates
    screen = target = bitmap = old = None
    try:
        x, y, width, height = _client_bounds(hwnd)
        if min(width, height) < 32:
            raise FrameUnavailable('Game area is too small.')
        if not _uncovered(hwnd, x, y, width, height):
            raise FrameUnavailable('Game window is covered, Paused.')
        scale = min(1.0, 1280 / width, 720 / height)
        out_w, out_h = max(1, int(width * scale)), max(1, int(height * scale))
        # A top-down 32-bit DIB has a tightly packed BGRA stride.
        header = struct.pack('<IiiHHIIiiII', 40, out_w, -out_h, 1, 32, 0, 0, 0, 0, 0, 0)
        bits = c.c_void_p()
        # Unity can leave stale composited pixels in a window DC. Read the actual visible
        # screen region, with its screen-space offset, and verify window ownership twice.
        screen = get_dc(None)
        if not screen:
            raise RuntimeError('Cannot read game frame.')
        target = create_dc(screen)
        bitmap = create_dib(screen, header, 0, c.byref(bits), None, 0)
        if not target or not bitmap or not bits.value:
            raise RuntimeError('Cannot allocate capture buffer.')
        old = select(target, bitmap)
        if not old or old == c.c_void_p(-1).value:
            raise RuntimeError('Cannot select capture buffer.')
        stretch_mode(target, 3)  # COLORONCOLOR
        if not blit(target, 0, 0, out_w, out_h, screen, x, y, width, height, 0x40CC0020):
            raise RuntimeError('Cannot copy game frame.')
        flush()
        pixels = c.string_at(bits, out_w * out_h * 4)
        if not _uncovered(hwnd, x, y, width, height):
            raise FrameUnavailable('Game lost focus or was covered during capture, Paused.')
        signature = (hwnd, out_w, out_h, zlib.crc32(pixels))
        if getattr(_last_frame, 'signature', None) == signature:
            raise FrameUnavailable('Game frame did not update, Paused.')
        png = _png(pixels, out_w, out_h)
        _last_frame.signature = signature
        _last_frame.geometry = (_window_identity(hwnd), (x, y, width, height), (out_w, out_h))
        return png
    finally:
        if old and old != c.c_void_p(-1).value:
            select(target, old)
        if bitmap:
            delete_object(bitmap)
        if target:
            delete_dc(target)
        if screen:
            release_dc(None, screen)
        if previous:
            dpi_context(previous)


class MOUSEINPUT(c.Structure):
    _fields_ = [('dx', w.LONG), ('dy', w.LONG), ('mouseData', w.DWORD), ('dwFlags', w.DWORD),
                ('time', w.DWORD), ('dwExtraInfo', c.c_size_t)]


class KEYBDINPUT(c.Structure):
    _fields_ = [('wVk', w.WORD), ('wScan', w.WORD), ('dwFlags', w.DWORD),
                ('time', w.DWORD), ('dwExtraInfo', c.c_size_t)]


class InputData(c.Union):
    _fields_ = [('mouse', MOUSEINPUT), ('key', KEYBDINPUT)]


class INPUT(c.Structure):
    _fields_ = [('type', w.DWORD), ('data', InputData)]


send_input = bind(user, 'SendInput', w.UINT, w.UINT, c.POINTER(INPUT), c.c_int)
map_key = bind(user, 'MapVirtualKeyW', w.UINT, w.UINT, w.UINT)
MOUSE = {'LB': (2, 4), 'RB': (8, 16), 'MB': (32, 64)}
KEYS = {chr(i): i for i in range(65, 91)}
KEYS.update({name: 48 + i for i, name in enumerate('Zero One Two Three Four Five Six Seven Eight Nine'.split())})
KEYS.update({f'F{i}': 111 + i for i in range(1, 13)})
KEYS.update({'Esc': 27, 'Alt': 164, 'Ctrl': 162, 'Shift': 160, 'RAlt': 165, 'RCtrl': 163, 'RShift': 161,
             'Space': 32, 'Tab': 9, 'Backspace': 8, 'Enter': 13, 'Caps': 20, 'PrintScreen': 44, 'Insert': 45,
             'Delete': 46, 'Home': 36, 'End': 35, 'PageUp': 33, 'PageDown': 34, 'Left': 37, 'Up': 38,
             'Right': 39, 'Down': 40, ';': 186, '=': 187, ',': 188, '-': 189, '.': 190, '/': 191,
             '`': 192, '[': 219, '\\': 220, ']': 221, "'": 222})


def _send(event):
    c.set_last_error(0)
    count = send_input(1, c.byref(event), c.sizeof(INPUT))
    if count != 1:
        reason = c.get_last_error()
        raise RuntimeError(f'SendInput Return {count}/1, Win32 Error code {reason}.')


def _mouse(flags, dx=0, dy=0, wheel=0):
    _send(INPUT(0, InputData(mouse=MOUSEINPUT(dx, dy, wheel & 0xFFFFFFFF, flags, 0, 0))))


def _key(name, pressed):
    if name in MOUSE:
        _mouse(MOUSE[name][0 if pressed else 1])
        return
    vk = KEYS[name]
    code = map_key(vk, 4)  # MAPVK_VK_TO_VSC_EX
    flags = 2 if not pressed else 0
    if code:
        flags |= 8 | (1 if (code >> 8) == 0xE0 else 0)
    event = KEYBDINPUT(0 if code else vk, code & 0xFF, flags, 0, 0)
    _send(INPUT(1, InputData(key=event)))


def _in_client(hwnd):
    pos = w.POINT()
    if not cursor_pos(c.byref(pos)):
        return False
    x, y, width, height = _client_bounds(hwnd)
    return (x <= pos.x < x + width and y <= pos.y < y + height and root_window(window_at(pos), 2) == hwnd)


def _position_for_click(tx, ty, require_target):
    left, top, width, height = (system_metric(i) for i in (76, 77, 78, 79))
    px, py = tx - left, ty - top
    if not (0 <= px < width and 0 <= py < height):
        raise RuntimeError('Click target is outside virtual desktop bounds, Paused.')
    def arrived():
        deadline = time.monotonic() + 0.2
        while True:
            require_target()
            pt = w.POINT()
            c.set_last_error(0)
            if not cursor_pos(c.byref(pt)):
                raise RuntimeError(f'GetCursorPos Read failed, Win32 Error code {c.get_last_error()}.')
            if (pt.x, pt.y) == (tx, ty):
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.005)

    require_target()
    if set_cursor_pos(tx, ty) and arrived():
        return

    # Center the absolute move in the target virtual-desktop pixel, then verify it.
    ax = ((2 * px + 1) * 65536) // (2 * width)
    ay = ((2 * py + 1) * 65536) // (2 * height)
    require_target()
    _mouse(0x8000 | 0x4000 | 0x0001, ax, ay)
    if not arrived():
        raise FrameUnavailable(f'Cursor did not reach the target ({tx}, {ty}), Click cancelled, Waiting to recapture.')


def click_capture_point(hwnd, x, y, frame_width, frame_height, stopped):
    """Click a pixel in this thread's last capture of the same game client."""
    frame_width, frame_height = operator.index(frame_width), operator.index(frame_height)
    if (not all(isinstance(v, Real) and not isinstance(v, bool) and math.isfinite(v) for v in (x, y))
            or not (0 <= x < frame_width and 0 <= y < frame_height)):
        raise ValueError('Click is outside screenshot bounds.')
    captured = getattr(_last_frame, 'geometry', None)
    if not captured:
        raise FrameUnavailable('Recapture the game frame before clicking.')
    original_id, bounds, dimensions = captured
    if dimensions != (frame_width, frame_height) or original_id != _window_identity(hwnd):
        raise FrameUnavailable('Target window or capture dimensions changed, Click paused.')
    left, top, width, height = bounds
    # The center of each downsampled pixel maps into the corresponding screen pixel.
    tx = left + ((2 * int(x) + 1) * width) // (2 * frame_width)
    ty = top + ((2 * int(y) + 1) * height) // (2 * frame_height)
    point = w.POINT(tx, ty)
    previous = dpi_context(-4)
    pressed = False

    def require_target():
        if stopped() or stop_pressed() or not is_foreground(hwnd):
            raise FrameUnavailable('Click paused or game lost focus.')
        if (_window_identity(hwnd) != original_id or _client_bounds(hwnd) != bounds or
                not _uncovered(hwnd, *bounds) or root_window(window_at(point), 2) != hwnd):
            raise FrameUnavailable('Game window moved or target was covered, Click paused.')

    try:
        require_target()
        _position_for_click(tx, ty, require_target)
        require_target()
        at = w.POINT()
        if not cursor_pos(c.byref(at)) or (at.x, at.y) != (tx, ty):
            raise FrameUnavailable('Game locked the cursor or the cursor moved, Click paused.')
        if async_key_state(0x01) & 0x8000:
            raise FrameUnavailable('Left mouse button is held down, Click paused.')
        _key('LB', True)
        pressed = True
        _last_frame.geometry = None
        for _ in range(4):
            time.sleep(0.01)
            if stopped() or stop_pressed() or not is_foreground(hwnd):
                raise FrameUnavailable('Game paused or lost focus during click.')
    except RuntimeError as error:
        error.possibly_sent = pressed
        raise
    finally:
        try:
            if pressed:
                try:
                    _key('LB', False)
                except RuntimeError as error:
                    error.possibly_sent = True
                    raise
        finally:
            if previous:
                dpi_context(previous)


def _valid_action(dx, dy, wheel, slices):
    if any(type(value) is not int for value in (dx, dy, wheel)) or abs(dx) > 10000 or abs(dy) > 10000 or abs(wheel) > 120:
        raise ValueError('Model returned an out-of-range mouse action.')
    if len(slices) != 6:
        raise ValueError('Keyboard and mouse actions require six time slices.')
    for keys in slices:
        wanted = set(keys)
        if not wanted <= KEYS.keys() | MOUSE.keys():
            raise ValueError('Model returned an unknown key.')
        alt = bool(wanted & {'Alt', 'RAlt'})
        ctrl = bool(wanted & {'Ctrl', 'RCtrl'})
        if (wanted & {'F8', 'PrintScreen'} or alt and wanted & {'Tab', 'F4', 'Esc', 'Space'} or
                ctrl and 'Esc' in wanted or ctrl and alt and 'Delete' in wanted):
            raise ValueError('Model returned a system shortcut, Paused.')


def apply_action(hwnd, dx, dy, wheel, slices, stopped):
    _valid_action(dx, dy, wheel, slices)
    held = []
    sent_any = False
    previous = dpi_context(-4)
    start = time.monotonic()
    try:
        for index, keys in enumerate(slices):
            if stopped() or stop_pressed() or not is_foreground(hwnd):
                raise FrameUnavailable('Input paused or game lost focus.')
            if not _uncovered(hwnd, *_client_bounds(hwnd)):
                raise FrameUnavailable('Game window is covered, Input paused.')
            for key in reversed(held.copy()):
                if key not in keys:
                    _key(key, False)
                    held.remove(key)
            mx = round(dx * (index + 1) / 6) - round(dx * index / 6)
            my = round(dy * (index + 1) / 6) - round(dy * index / 6)
            if mx or my:
                _mouse(1, mx, my)
                sent_any = True
            if set(keys) & MOUSE.keys() or (not index and wheel):
                if not _in_client(hwnd) or not is_foreground(hwnd):
                    raise FrameUnavailable('Cursor is outside the game area, Paused.')
            if not index and wheel:
                _mouse(0x0800, wheel=wheel)
                sent_any = True
            for key in keys:
                if key not in held:
                    _key(key, True)
                    held.append(key)
                    sent_any = True
            time.sleep(max(0, start + (index + 1) / 30 - time.monotonic()))
    except RuntimeError as error:
        error.possibly_sent = sent_any
        raise
    finally:
        try:
            for key in reversed(held):
                try:
                    _key(key, False)
                except RuntimeError:
                    pass
        finally:
            if previous:
                dpi_context(previous)
