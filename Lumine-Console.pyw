"""Open this installation's console or resume its foreground game session."""
import ctypes
import json
from pathlib import Path
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request
import webbrowser

from console_backend import PORT, SERVICE, serve


ROOT = Path(__file__).resolve().parent
URL = f"http://127.0.0.1:{PORT}/"
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def ready():
    try:
        with HTTP.open(URL + "api/health", timeout=.5) as reply:
            state = json.load(reply)
    except (OSError, ValueError):
        return False
    if state.get("service") != SERVICE or state.get("installation") != "nishuihan-local-training":
        raise RuntimeError(f"Port {PORT} is in use by another program.")
    return True


def resume():
    if not ready():
        subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve()), "--background"],
                         cwd=ROOT, creationflags=subprocess.CREATE_NO_WINDOW)
        deadline = time.monotonic() + 30
        while not ready():
            if time.monotonic() >= deadline:
                raise RuntimeError("Training console failed to start.See logs/console-startup.log.")
            time.sleep(.25)
    request = urllib.request.Request(URL + "api/start",
                                    data=b'{"gameId":"nishuihan","mode":"auto"}',
                                    headers={"Content-Type":"application/json"})
    try:
        with HTTP.open(request, timeout=20) as reply:
            state = json.load(reply)
    except urllib.error.HTTPError as exc:
        detail = json.loads(exc.read()).get("error", str(exc))
        webbrowser.open(URL)
        raise RuntimeError(detail) from exc
    if state.get("gameOpen"):
        from live_session import is_nishuihan
        import game_window
        matches = [win for win in game_window.list_windows() if is_nishuihan(win)]
        if len(matches) == 1:
            game_window.focus_window(matches[0].hwnd)


if __name__ == "__main__":
    try:
        if "--play" in sys.argv[1:]:
            resume()
        else:
            serve(open_browser="--background" not in sys.argv[1:], foreground_only=True)
    except Exception as exc:
        try:
            log_path = ROOT / "logs" / "console-startup.log"
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_path.write_text(traceback.format_exc(), encoding="utf-8")
        except OSError:
            pass
        if "--background" not in sys.argv[1:]:
            ctypes.windll.user32.MessageBoxW(None, str(exc), "Lumine 2 · Local training console", 0x10)
        sys.exit(1)
