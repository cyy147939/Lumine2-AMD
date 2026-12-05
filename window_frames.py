"""Capture only the specified HWND using Windows Graphics Capture, without activation."""
import ctypes as c
from ctypes import wintypes as wt
from pathlib import Path
import threading

import game_window as windows


class CaptureUnsupported(RuntimeError):
    """Windows or the application declined window-scoped capture."""


class WindowFrames:
    """A capture session owned by one worker thread. Each capture requires a new frame."""

    def __init__(self, hwnd, pid):
        self.hwnd, self.pid = hwnd, pid
        self._thread = threading.get_ident()
        self._handle = c.c_void_p()
        try:
            from settings import assets_root
            shared = assets_root()
            self._native = c.WinDLL(str(shared / 'runtime' / 'lumine-wgc.dll'))
        except OSError as exc:
            raise CaptureUnsupported('Cannot load Windows Window capture component.') from exc
        self._open = windows.bind(self._native, 'wc_open', c.c_int32, wt.HWND, wt.DWORD,
                                  c.POINTER(c.c_void_p), c.POINTER(c.c_int))
        self._frame = windows.bind(self._native, 'wc_frame', c.c_int32, c.c_void_p, c.c_void_p,
                                   c.POINTER(c.c_int), c.POINTER(c.c_int))
        self._close = windows.bind(self._native, 'wc_close', None, c.c_void_p)
        self._pixels = c.create_string_buffer(1280 * 720 * 4)
        stage = c.c_int()
        previous = windows.dpi_context(-4)
        try:
            hr = self._open(hwnd, pid, c.byref(self._handle), c.byref(stage))
        finally:
            if previous:
                windows.dpi_context(previous)
        self._check(hr, stage.value)

    @staticmethod
    def _check(hr, stage):
        if hr == 1:
            raise windows.FrameUnavailable('Waiting for a fresh background game frame.')
        if hr < 0:
            raise CaptureUnsupported(f'Windows Window capture unavailable(Phase {stage}, 0x{hr & 0xffffffff:08X}).')

    def capture(self):
        if not self._handle.value or threading.get_ident() != self._thread:
            raise RuntimeError('Capture session closed or owner thread changed.')
        dims, stage = (c.c_int * 4)(), c.c_int()
        previous = windows.dpi_context(-4)
        try:
            hr = self._frame(self._handle, self._pixels, dims, c.byref(stage))
        finally:
            if previous:
                windows.dpi_context(previous)
        self._check(hr, stage.value)
        width, height, out_width, out_height = dims
        try:
            png = windows._png(self._pixels[:out_width * out_height * 4], out_width, out_height)
        except RuntimeError as exc:
            raise windows.FrameUnavailable('Game window returned a black frame, Waiting for a usable frame.') from exc
        return png, (width, height), (out_width, out_height)

    def close(self):
        if self._handle.value:
            if threading.get_ident() != self._thread:
                raise RuntimeError('Capture session must be closed by its owner thread.')
            self._close(self._handle)
            self._handle.value = None
