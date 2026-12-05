"""Capture one game window and address its controls without using the desktop input queue."""
import ctypes as c
from ctypes import wintypes as w
import math
from numbers import Real
import operator
from pathlib import Path
import json
import time
import zlib

import game_window as windows


class BackgroundUnsupported(RuntimeError):
    """The capture backend or the client cannot use the requested background operation."""
    possibly_sent = False


_PROOF = Path(__file__).resolve().parent / 'data' / 'background-verification.json'


def _capture_identity(game_id, target=None):
    if game_id != 'nishuihan':
        return None
    from game_catalog import EXE_LOCATIONS
    for name in EXE_LOCATIONS.get(game_id, ()):
        path = Path(name)
        try:
            path = path.resolve(strict=True)
            stat = path.stat()
        except OSError:
            continue
        if target is not None:
            if (target.title != '\u9006\u6c34\u5bd2\u624b\u6e38\u684c\u9762\u7248' or not windows.belongs_to_process(target.hwnd, target.pid)):
                return None
            proc = windows.open_process(0x1000, False, target.pid)
            if not proc:
                return None
            try:
                buf = c.create_unicode_buffer(32768)
                size = w.DWORD(len(buf))
                if not windows.image_name(proc, 0, buf, c.byref(size)) or Path(buf.value) != path:
                    return None
            finally:
                windows.close_handle(proc)
        return {'exe': str(path).casefold(), 'size': stat.st_size, 'mtime': stat.st_mtime_ns}
    return None


def background_capabilities(game_id, target=None):
    """Read only acceptance results from this installation and the tested game build."""
    result = {'capture': False, 'input': False, 'click': False, 'keys': [], 'detail': 'Background capture or input is not verified for this client.'}
    try:
        proof = json.loads(_PROOF.read_text(encoding='utf-8'))[game_id]
        if not proof.get('identity') or proof['identity'] != _capture_identity(game_id, target):
            return result
        if proof.get('capture') is not True:
            return result
        click = proof.get('click') is True
        keys = [key for key in ('M', 'F') if key in proof.get('keys', [])]
        usable = click or 'F' in keys
        return dict(capture=True, input=usable, click=click, keys=keys,
                    detail='Background capture and selected inputs were locally verified.' if usable else 'Background observation available; Input waits until you return to the game.')
    except (OSError, UnicodeError, ValueError, KeyError, AttributeError, TypeError):
        return result


_post = windows.bind(windows.user, 'PostMessageW', w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
_child = windows.bind(windows.user, 'ChildWindowFromPointEx', w.HWND, w.HWND, w.POINT, w.UINT)
_to_client = windows.bind(windows.user, 'ScreenToClient', w.BOOL, w.HWND, c.POINTER(w.POINT))
_target_dpi = windows.bind(windows.user, 'GetWindowDpiAwarenessContext', w.HANDLE, w.HWND)


class BackgroundWindow:
    supported_actions = frozenset()

    def __init__(self, hwnd, pid, game_id='nishuihan'):
        self.hwnd = hwnd
        self.pid = pid
        self.identity = windows._window_identity(hwnd)
        if not self.identity[2] or self.identity[1] != pid:
            raise RuntimeError('Game window changed, Select the game again.')
        self.frames = None
        self.geometry = None
        self.last_signature = None
        self.click_receiver = self.key_receiver = 'child'
        target = next((v for v in windows.list_windows() if v.hwnd == hwnd and v.pid == pid), None)
        caps = background_capabilities(game_id, target) if target else {}
        self.supported_actions = frozenset((['LB'] if caps.get('click') else []) + caps.get('keys', []))

    def _same_game(self, hwnd):
        return (windows._window_identity(self.hwnd) == self.identity and
                windows.belongs_to_process(hwnd, self.pid) and windows.root_window(hwnd, 2) == self.hwnd)

    def _available(self, hwnd):
        if hwnd != self.hwnd or not self._same_game(hwnd):
            raise RuntimeError('Original game window closed or changed.')
        if not windows.visible(hwnd) or windows.iconic(hwnd):
            raise windows.FrameUnavailable('Waiting for game window to recover.')

    def capture(self, hwnd):
        self.geometry = None
        self._available(hwnd)
        try:
            from window_frames import CaptureUnsupported, WindowFrames
        except (ImportError, OSError) as error:
            raise BackgroundUnsupported('Cannot load background capture component.') from error
        try:
            if self.frames is None:
                self.frames = WindowFrames(self.hwnd, self.pid)
            png, client_size, frame_size = self.frames.capture()
        except CaptureUnsupported as error:
            raise BackgroundUnsupported(str(error)) from error
        self._available(hwnd)
        signature = tuple(frame_size), zlib.crc32(png)
        if signature == self.last_signature:
            raise windows.FrameUnavailable('No new background game frame.')
        self.last_signature = signature
        self.geometry = tuple(client_size), tuple(frame_size), time.monotonic()
        return png

    def close(self):
        self.geometry = None
        if self.frames is not None:
            try:
                self.frames.close()
            finally:
                self.frames = None

    def _receiver(self, hwnd, x, y, frame_width, frame_height, stopped, recipient='child'):
        self._available(hwnd)
        if stopped() or windows.stop_pressed():
            raise windows.FrameUnavailable('Background input paused.')
        physical = windows.dpi_context(-4)
        try:
            width, height = windows._client_bounds(hwnd)[2:]
            if (not self.geometry or self.geometry[:2] != ((width, height), (frame_width, frame_height))
                    or time.monotonic() - self.geometry[2] > 3.):
                raise windows.FrameUnavailable('Background game frame changed, Waiting to recheck.')
        finally:
            if physical:
                windows.dpi_context(physical)

        # A window-message position must use the coordinate system of the receiving client.
        previous = windows.dpi_context(_target_dpi(hwnd))
        try:
            width, height = windows._client_bounds(hwnd)[2:]
            p = w.POINT(((2 * int(x) + 1) * width) // (2 * frame_width),
                        ((2 * int(y) + 1) * height) // (2 * frame_height))
            receiver = hwnd
            while recipient == 'child':
                child = _child(receiver, p, 7)  # Ignore hidden, disabled and transparent children.
                if not child or child == receiver:
                    break
                if not self._same_game(child) or not windows.to_screen(receiver, c.byref(p)) or not _to_client(child, c.byref(p)):
                    raise windows.FrameUnavailable('Background input position changed.')
                receiver = child
            if not self._same_game(receiver) or not (0 <= p.x <= 32767 and 0 <= p.y <= 32767):
                raise windows.FrameUnavailable('Background input target is outside the game.')
            return receiver, (p.y << 16) | p.x
        finally:
            if previous:
                windows.dpi_context(previous)

    def _message(self, hwnd, msg, wp, lp):
        if not self._same_game(hwnd):
            raise RuntimeError('Background target closed or changed.')
        c.set_last_error(0)
        if not _post(hwnd, msg, wp, lp):
            raise BackgroundUnsupported(f'Game window rejected background input(Windows Error {c.get_last_error()}).')

    def click_capture_point(self, hwnd, x, y, frame_width, frame_height, stopped):
        if 'LB' not in self.supported_actions:
            raise BackgroundUnsupported('Background clicks are not verified for this client, Foreground input required.')
        frame_width, frame_height = operator.index(frame_width), operator.index(frame_height)
        if (not all(isinstance(v, Real) and not isinstance(v, bool) and math.isfinite(v) for v in (x, y))
                or not (0 <= x < frame_width and 0 <= y < frame_height)):
            raise ValueError('Click is outside background capture bounds.')
        receiver, point = self._receiver(hwnd, x, y, frame_width, frame_height, stopped, self.click_receiver)
        self.geometry = None
        self._message(receiver, 0x0200, 0, point)  # WM_MOUSEMOVE, target client only.
        self._message(receiver, 0x0201, 1, point)
        try:
            try:
                time.sleep(.04)
            finally:
                self._message(receiver, 0x0202, 0, point)
        except RuntimeError as error:
            error.possibly_sent = True
            raise

    def apply_action(self, hwnd, dx, dy, wheel, slices, stopped):
        windows._valid_action(dx, dy, wheel, slices)
        nonempty = [tuple(keys) for keys in slices if keys]
        if not any((dx, dy, wheel)) and not nonempty:
            return
        if (any((dx, dy, wheel)) or not nonempty or len(nonempty[0]) != 1
                or nonempty[0][0] not in ('F', 'M') or any(keys != nonempty[0] for keys in nonempty)
                or [bool(s) for s in slices] != [i < len(nonempty) for i in range(len(slices))]):
            raise BackgroundUnsupported('This action requires the game in the foreground.')
        if nonempty[0][0] not in self.supported_actions:
            raise BackgroundUnsupported('This background key is not verified for this client, Foreground input required.')
        if not self.geometry:
            raise windows.FrameUnavailable('Waiting for a fresh background game frame.')
        fw, fh = self.geometry[1]
        receiver, _ = self._receiver(hwnd, fw//2, fh//2, fw, fh, stopped, self.key_receiver)
        self.geometry = None
        vk = ord(nonempty[0][0])
        scan = windows.map_key(vk, 0)
        down = 1 | ((scan & 255) << 16)
        self._message(receiver, 0x0100, vk, down)
        try:
            try:
                for _ in nonempty:
                    if stopped() or windows.stop_pressed():
                        break
                    time.sleep(1 / 30)
            finally:
                self._message(receiver, 0x0101, vk, down | (3 << 30))
        except RuntimeError as error:
            error.possibly_sent = True
            raise
