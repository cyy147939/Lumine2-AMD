"""Non-activating game status badge. It never paints over the captured game client."""
import ctypes as c
from ctypes import wintypes as w
import json
import logging
import threading
import time
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

from game_catalog import GameCatalog, matches
import game_window as win


TITLE = "Lumine 2 · Game status"
CLASS = "Lumine2.GameActivityIndicator"
COLORS = {
    "playing": "#54e8a5", "observing": "#70ceff", "dialogue": "#ef9fea", "waiting_foreground": "#ffca65",
    "loading": "#a69cff", "waiting_game": "#ffca65", "waiting": "#ffca65", "background_wait": "#ffca65",
    "background_observing": "#70ceff", "background_playing": "#54e8a5",
    "stalled": "#ff707b", "stopping": "#ffad69", "paused": "#ffca65", "idle": "#a9b6c9",
}
LABELS = {"playing": "Running", "observing": "Observing", "dialogue": "Dialogue playing", "waiting_foreground": "Waiting for foreground",
          "loading": "Loading", "waiting_game": "Waiting for game", "waiting": "Waiting", "stalled": "Stalled",
          "stopping": "Stopping", "paused": "Paused", "idle": "Not running"}


def presentation(state, game_id):
    indicator = state.get("activityIndicator") or {}
    if indicator.get("gameId") not in (None, game_id):
        return "idle", "Not running"
    kind = indicator.get("kind", "idle")
    return kind, str(indicator.get("label") or LABELS.get(kind, "Unknown status"))[:24]


def position(window, client, monitor, scale=1.0):
    left, top, right, bottom = client
    ml, mt, mr, mb = monitor
    width, height = round(198*scale), round(24*scale)
    if right-left < width or bottom-top < height or mr-ml < width or mb-mt < height:
        return None
    x = max(ml, min(mr-width, right-round(180*scale)-width))
    y = max(mt, window[1])
    if top-y >= height:
        return x, y+(top-y-height)//2, width, height
    if top-mt >= height+3:
        return x, top-height-3, width, height
    if mb-bottom >= height+3:
        return x, bottom+3, width, height
    if mr-right >= width+3:
        return right+3, max(mt, min(mb-height, top+3)), width, height
    if left-ml >= width+3:
        return left-width-3, max(mt, min(mb-height, top+3)), width, height
    return None


def rgb(hex_color):
    r, g, b = bytes.fromhex(hex_color.strip("#"))
    return r | g << 8 | b << 16


user, gdi, bind = win.user, win.gdi, win.bind
proc_type = c.WINFUNCTYPE(c.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)


class WndClass(c.Structure):
    _fields_ = [("style", w.UINT), ("proc", proc_type), ("cls", c.c_int), ("wnd", c.c_int),
                ("instance", w.HINSTANCE), ("icon", w.HANDLE), ("cursor", w.HANDLE),
                ("brush", w.HBRUSH), ("menu", w.LPCWSTR), ("name", w.LPCWSTR)]


class Paint(c.Structure):
    _fields_ = [("dc", w.HDC), ("erase", w.BOOL), ("rect", w.RECT), ("restore", w.BOOL),
                ("update", w.BOOL), ("reserved", c.c_byte * 32)]


class Monitor(c.Structure):
    _fields_ = [("size", w.DWORD), ("rect", w.RECT), ("work", w.RECT), ("flags", w.DWORD)]


register = bind(user,"RegisterClassW",w.ATOM,c.POINTER(WndClass))
unregister = bind(user,"UnregisterClassW",w.BOOL,w.LPCWSTR,w.HINSTANCE)
instance = bind(win.kernel,"GetModuleHandleW",w.HMODULE,w.LPCWSTR)
default_proc = bind(user,"DefWindowProcW",c.c_ssize_t,w.HWND,w.UINT,w.WPARAM,w.LPARAM)
create = bind(user,"CreateWindowExW",w.HWND,w.DWORD,w.LPCWSTR,w.LPCWSTR,w.DWORD,c.c_int,c.c_int,
              c.c_int,c.c_int,w.HWND,w.HMENU,w.HINSTANCE,c.c_void_p)
destroy = bind(user,"DestroyWindow",w.BOOL,w.HWND)
set_title = bind(user,"SetWindowTextW",w.BOOL,w.HWND,w.LPCWSTR)
show = bind(user,"ShowWindow",w.BOOL,w.HWND,c.c_int)
set_pos = bind(user,"SetWindowPos",w.BOOL,w.HWND,w.HWND,c.c_int,c.c_int,c.c_int,c.c_int,w.UINT)
layer = bind(user,"SetLayeredWindowAttributes",w.BOOL,w.HWND,w.DWORD,w.BYTE,w.DWORD)
get_rect = bind(user,"GetWindowRect",w.BOOL,w.HWND,c.POINTER(w.RECT))
monitor_for = bind(user,"MonitorFromWindow",w.HANDLE,w.HWND,w.DWORD)
monitor_info = bind(user,"GetMonitorInfoW",w.BOOL,w.HANDLE,c.POINTER(Monitor))
dpi_for = bind(user,"GetDpiForWindow",w.UINT,w.HWND)
peek = bind(user,"PeekMessageW",w.BOOL,c.POINTER(w.MSG),w.HWND,w.UINT,w.UINT,w.UINT)
dispatch = bind(user,"DispatchMessageW",c.c_ssize_t,c.POINTER(w.MSG))
invalidate = bind(user,"InvalidateRect",w.BOOL,w.HWND,c.c_void_p,w.BOOL)
update = bind(user,"UpdateWindow",w.BOOL,w.HWND)
begin = bind(user,"BeginPaint",w.HDC,w.HWND,c.POINTER(Paint))
end = bind(user,"EndPaint",w.BOOL,w.HWND,c.POINTER(Paint))
fill = bind(user,"FillRect",c.c_int,w.HDC,c.POINTER(w.RECT),w.HBRUSH)
brush = bind(gdi,"CreateSolidBrush",w.HBRUSH,w.DWORD)
draw = bind(user,"DrawTextW",c.c_int,w.HDC,w.LPCWSTR,c.c_int,c.POINTER(w.RECT),w.UINT)
text_color = bind(gdi,"SetTextColor",w.DWORD,w.HDC,w.DWORD)
text_bg = bind(gdi,"SetBkMode",c.c_int,w.HDC,c.c_int)
font = bind(gdi,"CreateFontW",w.HFONT,*([c.c_int]*5+[w.DWORD]*8+[w.LPCWSTR]))


def _rect(r):
    return (r.left,r.top,r.right,r.bottom)


class Badge:
    def __init__(self):
        self.text = ""
        self.kind = "idle"
        self.scale = 1.
        self.layout = None
        self.proc = proc_type(self._message)
        self.module = instance(None)
        self.wc = WndClass(0,self.proc,0,0,self.module,None,None,None,None,CLASS)
        if not register(c.byref(self.wc)):
            raise c.WinError(c.get_last_error())
        # TOOLWINDOW | NOACTIVATE | LAYERED | TRANSPARENT | TOPMOST
        self.hwnd = create(0x080800A8, CLASS, TITLE, 0x80000000, 0,0,1,1,None,None,self.module,None)
        if not self.hwnd:
            unregister(CLASS,self.module)
            raise c.WinError(c.get_last_error())
        layer(self.hwnd,0,255,2)

    def _message(self, hwnd, msg, wp, lp):
        if msg == 0x84:  # WM_NCHITTEST
            return -1  # HTTRANSPARENT
        if msg == 0x21:  # WM_MOUSEACTIVATE
            return 4  # MA_NOACTIVATEANDEAT
        if msg == 15:
            paint = Paint()
            dc = begin(hwnd,c.byref(paint))
            try:
                area = w.RECT()
                win.client_rect(hwnd,c.byref(area))
                bg = brush(rgb("#182334"))
                fill(dc,c.byref(area),bg)
                win.delete_object(bg)
                accent = brush(rgb(COLORS.get(self.kind,"#a9b6c9")))
                stripe = w.RECT(0,0,round(5*self.scale),area.bottom)
                fill(dc,c.byref(stripe),accent)
                win.delete_object(accent)
                face = font(-round(14*self.scale),0,0,0,600,0,0,0,1,0,0,5,0,"Microsoft YaHei UI")
                old = win.select(dc,face)
                text_bg(dc,1)
                text_color(dc,rgb("#f4f8ff"))
                area.left = round(11*self.scale)
                area.right -= round(5*self.scale)
                draw(dc,"Lumine 2  ·  "+self.text,-1,c.byref(area),0x8024)
                win.select(dc,old)
                win.delete_object(face)
            finally:
                end(hwnd,c.byref(paint))
            return 0
        return default_proc(hwnd,msg,wp,lp)

    def hide(self):
        if self.layout is not None:
            show(self.hwnd,0)
            self.layout = None

    def display(self, target, kind, label):
        area, monitor = w.RECT(), Monitor()
        monitor.size = c.sizeof(monitor)
        if not get_rect(target,c.byref(area)) or not monitor_info(monitor_for(target,2),c.byref(monitor)):
            self.hide()
            return
        try:
            x,y,width,height = win._client_bounds(target)
        except (OSError, RuntimeError):
            self.hide()
            return
        scale = (dpi_for(target) or 96)/96
        place = position(_rect(area),(x,y,x+width,y+height),_rect(monitor.rect),scale)
        if place is None or win.foreground() != target:
            self.hide()
            return
        changed = (kind,label,scale) != (self.kind,self.text,self.scale)
        if label != self.text:
            set_title(self.hwnd, f"Lumine 2 · {label}")
        self.kind,self.text,self.scale = kind,label,scale
        if place != self.layout:
            if not set_pos(self.hwnd,-1,*place,0x0010|0x0040):
                self.hide()
                return
            self.layout = place
            changed = True
        if changed:
            invalidate(self.hwnd,None,False)
            update(self.hwnd)

    def close(self):
        destroy(self.hwnd)
        unregister(CLASS,self.module)


class GameIndicator:
    def __init__(self, port, enabled=True):
        self.enabled, self.port = enabled,port
        self.stop = threading.Event()
        self.threads = []
        self.target_id = None
        self.result = (None, "idle", "Not running")

    def __enter__(self):
        if self.enabled:
            for fn in (self._poll,self._windows):
                thread = threading.Thread(target=fn,name=fn.__name__,daemon=True)
                self.threads.append(thread)
                thread.start()
        return self

    def __exit__(self,*exc):
        self.stop.set()
        for thread in self.threads:
            thread.join(2)

    def _poll(self):
        http = build_opener(ProxyHandler({}))
        while not self.stop.is_set():
            key = self.target_id
            if key:
                url = f"http://127.0.0.1:{self.port}/api/state?" + urlencode({"gameId":key})
                try:
                    with http.open(url,timeout=1) as reply:
                        state = json.load(reply)
                    self.result = (key,*presentation(state,key))
                except (OSError,ValueError):
                    self.result = (key,"paused","Status disconnected")
            self.stop.wait(0.65)

    def _windows(self):
        previous = win.dpi_context(-4)
        badge = None
        try:
            badge = Badge()
            catalog = GameCatalog()
            old, refresh, key = None, 0, None
            msg = w.MSG()
            while not self.stop.is_set():
                while peek(c.byref(msg),None,0,0,1):
                    dispatch(c.byref(msg))
                target = win.foreground()
                now = time.monotonic()
                if target != old or now >= refresh:
                    if target != old:
                        badge.hide()
                    current = next((i for i in win.list_windows() if i.hwnd == target),None)
                    key = next((p["id"] for p in catalog.list_games() if current and matches(p,current)),None)
                    self.target_id = key
                    old,refresh = target,now+2
                if key and target and not win.iconic(target):
                    selected,kind,label = self.result
                    if selected != key:
                        kind,label = "loading","Read status"
                    badge.display(target,kind,label)
                else:
                    badge.hide()
                self.stop.wait(.09)
        except Exception:
            logging.getLogger(__name__).exception("Game status badge stopped")
        finally:
            if badge:
                badge.close()
            if previous:
                win.dpi_context(previous)
