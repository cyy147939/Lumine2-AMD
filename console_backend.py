"""Local browser console for the installed Lumine 2 game controllers."""
import argparse
import json
import mimetypes
import os
import re
import socket
import sqlite3
import subprocess
import threading
import time
import traceback
import urllib.error
import urllib.request
import webbrowser
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import game_window as windows
import live_session as live
from activity import ActionTrace, NO_INPUT, STEP_RE, TRACE_HEADER, indicator, now_iso
import stall_evidence
from background_window import background_capabilities
from game_catalog import CatalogError, GameCatalog, dedicated_launcher, launch_entry
from training.time_stats import duration_snapshot

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "console"
LOGS = ROOT / "logs"
from settings import assets_root
SHARED_ASSETS = assets_root()
MODEL = SHARED_ASSETS / "models" / "Lumine2.Q4_K_M.gguf"
SERVICE = "lumine2-local-game-console"
CONSOLE_VERSION = "0.1.0-public"
CONSOLE_BUILD = 10
from settings import console_port
PORT = console_port()
CONTROL_BODY_LIMIT = 32 * 1024
GAME_BODY_LIMIT = 600 * 1024
STATIC_FILES = {"/": "index.html", "/index.html": "index.html", "/style.css": "style.css",
                "/app.js": "app.js"}
STATIC_ASSET = re.compile(r"/(?:assets/)?[a-zA-Z0-9_.-]+\.(?:jpg|jpeg|png|webp|ico|svg|woff2)")


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def status_path(game_id):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", game_id):
        raise ApiError(400, "Invalid game ID.")
    return LOGS / ("quest-status.txt" if game_id == "nishuihan" else f"game-{game_id}-status.txt")


def make_event(timestamp, message, kind=None):
    step = latency = None
    match = STEP_RE.match(message)
    if match:
        step, latency = int(match[1]), float(match[2])
        action = match[3]
        if action.startswith("Clicked ") or (action.startswith("Execute") and re.search(r"\bLB\b", action)):
            kind = "click"
        elif action.startswith("Waiting") or NO_INPUT.fullmatch(action):
            kind = "wait"
    if kind is None:
        if message.startswith(("Stopped ·", "Start failed", "Error")):
            kind = "error"
        elif message.startswith(("Stopped", "Stop request")):
            kind = "stop"
        else:
            kind = "info"
    return {"time": timestamp, "message": message, "step": step, "latency": latency, "kind": kind}


def status_details(path):
    events = []
    click = None
    summary = {}
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        return events, click, summary
    for line in lines:
        if line.startswith(TRACE_HEADER):
            try:
                entry = json.loads(line[len(TRACE_HEADER):])
                if isinstance(entry, dict):
                    summary = entry
            except ValueError:
                pass
            continue
        is_header = line.startswith(live.CliStatus.CLICK_HEADER)
        line = line.removeprefix(live.CliStatus.CLICK_HEADER)
        stamp, sep, message = line.partition("  ")
        if not sep:
            continue
        try:
            datetime.fromisoformat(stamp)
        except ValueError:
            continue
        item = make_event(stamp, message)
        if item["kind"] == "click":
            click = {"time": stamp, "message": message}
        if not is_header:
            events.append(item)
    return events, click, summary


def status_events(path):
    return status_details(path)[:2]


def gpu_name():
    files = sorted(LOGS.glob("lumine2-*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
    for path in files[:20]:
        try:
            with path.open(encoding="utf-8", errors="replace") as file:
                for line in file:
                    hit = re.search(r"using device Vulkan\d+ \(([^)]+)\)", line)
                    if hit:
                        return hit[1]
        except OSError:
            continue
    return None


def training_info(profile):
    if profile["id"] != "nishuihan" or not profile["trained"]:
        return None, None
    try:
        from training.quest_policy import deployed_policy_info
        report, adapter = deployed_policy_info()
    except (OSError, ValueError, KeyError, TypeError):
        return None, None
    try:
        result = {}
        if "metrics" in report:
            for name in ("train", "test"):
                data = report["metrics"][name]
                for label, key in (("Base","base_greedy_correct"), ("Fit","fit_greedy_correct"),
                                   ("Total","n"), ("Scenes","scene_count")):
                    result[name+label] = data[key]
        else:
            for name in ("train", "test"):
                group = report[name]
                result[name+"Fit"] = group["correct"]
                result[name+"Total"] = group["n"]
                result[name+"Base"] = None
                scenes = {s["scene"] for s in report.get("samples", []) if s.get("split") == name and s.get("scene")}
                result[name+"Scenes"] = len(scenes) or None
        return result, adapter.name
    except (OSError, ValueError, KeyError, TypeError):
        return None, adapter.name


def recorded_durations(game_id):
    try:
        return duration_snapshot(game_id)
    except (OSError, sqlite3.Error):
        return {"supervisedSeconds": None, "guidedSeconds": None,
                "supervisedActive": False, "guidedActive": False}


class ConsoleState:
    def __init__(self, catalog=None, learning=None, foreground_only=False):
        self.foreground_only = foreground_only
        self.catalog = catalog if catalog is not None else GameCatalog()
        self.learning = learning
        self.gpu = gpu_name()
        self.lock = threading.RLock()
        self.worker = self.session = self.game_id = None
        self.started = None
        self.mode = "unknown"
        self.phase = "idle"
        self.extra = {}
        self.recent_launch = {}
        self.wait_count = 0
        self.has_step = False
        self.phase_at = None
        self.action_trace = {}

    def _set_phase(self, phase):
        if self.phase != phase:
            self.phase = phase
            self.phase_at = now_iso()

    def _note(self, game_id, message, kind):
        with self.lock:
            entries = self.extra.setdefault(game_id, deque(maxlen=40))
            entries.append(make_event(datetime.now().astimezone().isoformat(timespec="seconds"), message, kind))

    def _matches(self, game_id, visible=None):
        matches = self.catalog.match(game_id, windows.list_windows() if visible is None else visible)
        front = [w for w in matches if windows.is_foreground(w.hwnd)]
        return matches, front

    def _open_entry(self, profile, visible):
        game_id = profile["id"]
        launcher = dedicated_launcher(profile, visible)
        if launcher is not None:
            try:
                windows.focus_window(launcher.hwnd)
            except (OSError, RuntimeError):
                pass
            self.recent_launch[game_id] = (time.monotonic(), "launcher", False)
            self._note(game_id, "Official launcher opened, Enter the game through its launcher.", "info")
            return
        issued = self.recent_launch.get(game_id)
        if issued and issued[2] and time.monotonic() - issued[0] < 12:
            self._note(game_id, "Launch request sent, Waiting for game window.", "info")
            return
        entry = launch_entry(profile)
        if entry is None:
            raise ApiError(409, f"Not found{profile['name']} local launcher or client.First launch the game using its original shortcut, Enable after entering the game AI.")
        try:
            os.startfile(str(entry.path), "open", subprocess.list2cmdline(entry.arguments), str(entry.path.parent))
        except OSError as exc:
            raise ApiError(409, f"Windows Could not open {entry.path.name}(Error {getattr(exc, 'winerror', None) or exc.errno}).Launch from the official game shortcut.") from exc
        self.recent_launch[game_id] = (time.monotonic(), entry.kind, True)
        name = "Official launcher" if entry.kind == "launcher" else "Game client"
        self._note(game_id, f"Sent to Windows Request open{name}({entry.path.name}).", "info")

    def launch(self, game_id):
        profile = self.catalog.get(game_id)
        with self.lock:
            external = live.controller_info() if self.session is None else None
            active = self.game_id if self.session is not None else (external or {}).get("gameId")
            if (self.session is not None or external is not None) and active != game_id:
                raise ApiError(409, "Stop other game sessions first, then switch games.")
            visible = windows.list_windows()
            matches, front = self._matches(game_id, visible)
            if matches:
                if not front and len(matches) == 1:
                    try:
                        windows.focus_window(matches[0].hwnd)
                    except (OSError, RuntimeError):
                        pass
                self._note(game_id, "Game client is already open.", "info")
                self.recent_launch[game_id] = (time.monotonic(), "client", False)
            else:
                self._open_entry(profile, visible)

    def start(self, game_id, mode):
        if mode not in ("auto", "observe"):
            raise ApiError(400, "Select automatic control or observation.")
        profile = self.catalog.get(game_id)
        required = (MODEL, SHARED_ASSETS / 'models' / 'Lumine2.mmproj-f16.gguf',
                    SHARED_ASSETS / 'runtime' / 'llama-server.exe')
        if not all(path.is_file() for path in required):
            raise ApiError(409, 'Model assets are missing. Configure assets_root and run scripts/doctor.py first.')
        with self.lock:
            if self.session is not None:
                if (self.game_id, self.mode) == (game_id, mode) and self.phase != "stopping":
                    return
                raise ApiError(409, "A game session is already active. Stop it first.")
            if live.controller_info() is not None:
                raise ApiError(409, "Another controller is running. Stop its session first.")
            visible = windows.list_windows()
            matches, front = self._matches(game_id, visible)
            choices = front if len(front) == 1 else matches
            if len(choices) > 1:
                raise ApiError(409, "Multiple windows match. Bring the target game to the foreground.")
            if profile["engine"] == "quest" and not training_info(profile)[1]:
                raise ApiError(409, "The quest adapter for this game is not installed.")
            if not choices:
                self._open_entry(profile, visible)
            session = self.session = live.LiveSession()
            self.game_id, self.mode = game_id, mode
            self._set_phase(("starting" if front or profile["engine"] == "quest" else "waiting_foreground") if choices else "waiting_game")
            self.wait_count = 0
            self.has_step = False
            self.action_trace = {}
            self.started = datetime.now().astimezone().isoformat(timespec="seconds")
            self._note(game_id, "Connecting game window." if choices else "Waiting for the game. Control has not started.", "info")
            self.worker = threading.Thread(target=self._play, args=(session, choices[0] if choices else None, profile, mode),
                                           name=f"lumine2-{game_id}", daemon=True)
            self.worker.start()

    def _play(self, session, target, profile, mode):
        game_id = profile["id"]
        log = live.CliStatus(status_path(game_id), record_actions=game_id == "nishuihan" and mode == "auto")
        acquired = False
        def report(message):
            nonlocal acquired
            acquired = True
            log(message)
            with self.lock:
                if self.phase != "stopping" and message == live.WAITING_FOREGROUND:
                    self._set_phase("waiting_foreground")
                elif self.phase != "stopping" and message == live.FOCUS_PAUSED:
                    self._set_phase("background_wait")
                    self.wait_count = 0
                    self.action_trace = {}
                elif self.phase != "stopping" and message in (live.BG_OBSERVING, live.BG_PLAYING):
                    self._set_phase("background_observing" if message == live.BG_OBSERVING else "background_playing")
                    self.wait_count = 0
                    self.action_trace = {}
                elif self.phase in ("background_wait", "background_observing", "background_playing") and message == live.FOCUS_RESUMED:
                    self._set_phase("running" if self.has_step else "starting")
                elif self.phase == "waiting_foreground" and message == live.FOREGROUND_READY:
                    self._set_phase("starting")
                elif STEP_RE.match(message):
                    item = make_event("", message)
                    self.has_step = True
                    self.action_trace = log.activity.data
                    if self.phase == "starting":
                        self._set_phase("running")
                    self.wait_count = self.wait_count + 1 if item["kind"] == "wait" else 0
        try:
            while target is None:
                if session.cancel.wait(.6):
                    self._note(game_id, "Stopped waiting for the game, AI Input has not started.", "stop")
                    return
                if live.controller_info() is not None:
                    raise ApiError(409, "Another game controller has started, Stopped waiting.")
                matches, front = self._matches(game_id)
                choices = front if len(front) == 1 else matches
                if len(choices) == 1:
                    target = choices[0]
                    with self.lock:
                        if self.phase == "waiting_game":
                            self._set_phase("starting")
                    self._note(game_id, "Game client detected, Connecting game window.", "info")
            if session.cancel.is_set():
                self._note(game_id, "Stopped connecting to the game.", "stop")
                return
            session.run(target, profile["goal"], None, mode == "observe", report,
                        quest_tracker=profile["engine"] == "quest", game_id=game_id,
                        focus_mode="background" if profile["engine"] == "quest" and not self.foreground_only else "resume",
                        auto_story_routes=self.catalog.auto_story_routes(game_id) if profile["engine"] == "quest" else False)
        except Exception as exc:
            try:
                LOGS.mkdir(parents=True, exist_ok=True)
                (LOGS / "last-session-error.log").write_text(
                    now_iso() + "\n" + traceback.format_exc(), encoding="utf-8")
            except OSError:
                pass
            message = f"Stopped · {str(exc) or type(exc).__name__}"
            if acquired:
                log(message, error=True)
            else:
                log(f"Start failed · {str(exc) or type(exc).__name__}", error=True)
        finally:
            with self.lock:
                self.session = self.worker = self.game_id = None
                self.started = None
                self.mode = "unknown"
                self._set_phase("idle")

    def stop(self, game_id):
        self.catalog.get(game_id)
        with self.lock:
            if self.session is not None:
                if self.game_id != game_id:
                    raise ApiError(409, "A different game is running, Its session has been preserved.")
                self._set_phase("stopping")
                self.session.stop("Console requested stop")
                return
            info = live.controller_info()
            if info is None:
                return
            if info.get("gameId") not in (None, game_id):
                raise ApiError(409, "A different game is running, Its session has been preserved.")
            if (info.get("gameId") != game_id or not info.get("canStop")
                    or not live.request_controller_stop(info.get("sessionId"))):
                raise ApiError(409, "Cannot confirm the stop request to the external session, In the game, press F8.")
            self._note(game_id, "Stop request sent to external session.", "stop")

    def close(self):
        with self.lock:
            worker = self.worker
            if self.session:
                self.session.stop("Console service closed")
        if worker:
            worker.join(timeout=12)
        if self.learning:
            self.learning.close()

    def _activity_indicator(self, current, selected_id, selected_status):
        if self.session is not None:
            return indicator(self.game_id, self.mode, self.phase, self.phase_at, self.action_trace)

        if current is not None:
            game_id = current.get("gameId")
            started = current.get("startedAt")
            if not isinstance(game_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", game_id):
                return indicator(None, "unknown", "unknown", started)
            events, _, summary = (selected_status if selected_id == game_id else status_details(status_path(game_id)))
            if summary.get("sessionId") and summary["sessionId"] == current.get("sessionId"):
                return indicator(game_id, current["mode"], summary["phase"], summary["phaseAt"], summary["trace"])
            # Older controllers publish a bounded event log. Report only its surviving evidence.
            trace = ActionTrace()
            phase, since = "unknown", started
            if started:
                for event in events:
                    if datetime.fromisoformat(event["time"]).timestamp() < datetime.fromisoformat(started).timestamp():
                        continue
                    text = event["message"]
                    if text in (live.WAITING_FOREGROUND, live.FOREGROUND_READY):
                        phase = "waiting_foreground" if text == live.WAITING_FOREGROUND else "starting"
                        since = event["time"]
                    if event["step"] is not None:
                        trace.record(event["time"], text)
                        if phase != "running":
                            phase, since = "running", event["time"]
            return indicator(game_id, current.get("mode", "unknown"), phase, since, trace.data)

        latest = None
        sources = {"nishuihan", selected_id, *self.extra}
        for path in LOGS.glob("game-*-status.txt"):
            name = path.name[5:-11]
            if re.fullmatch(r"[A-Za-z0-9_-]{1,100}", name):
                sources.add(name)
        for game_id in sources:
            entries, _, summary = (selected_status if game_id == selected_id else status_details(status_path(game_id)))
            for event in (*entries, *self.extra.get(game_id, ())):
                if event["kind"] not in ("error", "stop") or event["message"].startswith("Stop request"):
                    continue
                stamp = datetime.fromisoformat(event["time"]).timestamp()
                if latest is None or stamp > latest[0]:
                    latest = stamp, game_id, event, summary
        if latest is None:
            return indicator(None, "unknown", "idle")
        _, game_id, event, summary = latest
        result = indicator(game_id, "unknown", "idle", event["time"], summary.get("trace"))
        reason = event["message"]
        label = "Start failed" if reason.startswith("Start failed") else "Stopped"
        if any(text in reason for text in ("Foreground changed", "Game lost focus", "Lost foreground", "Game lost focus")):
            label = "Stopped · Game lost foreground"
        return dict(result, label=label, detail=reason)

    def snapshot(self, game_id):
        profile = self.catalog.get(game_id)
        visible = windows.list_windows()
        matches, foreground = self._matches(game_id, visible)
        launcher_open = dedicated_launcher(profile, visible) is not None
        available = bool(matches or launcher_open or launch_entry(profile))
        metrics, adapter = training_info(profile)
        selected_status = status_details(status_path(game_id))
        events, click, _ = selected_status
        with self.lock:
            current = live.controller_info()
            activity_indicator = self._activity_indicator(current, game_id, selected_status)
            owned = self.session is not None
            external = not owned and current is not None
            active = self.game_id if owned else (current or {}).get("gameId")
            mode = self.mode if owned else (current or {}).get("mode", "unknown")
            selected = active == game_id
            phase = (self.phase if owned else "running") if selected else "idle"
            running = selected and (not owned or self.has_step)
            awaiting = phase == "waiting_game"
            can_stop = selected and (owned or bool((current or {}).get("canStop")))
            started = self.started if owned else (current or {}).get("startedAt")
            launch = self.recent_launch.get(game_id)
            wait_count = self.wait_count if selected and owned else None
            events.extend(self.extra.get(game_id, ()))
        events.sort(key=lambda e: datetime.fromisoformat(e["time"]).timestamp())
        unique = {}
        for event in events:
            unique[event["time"], event["message"]] = event
        events = list(unique.values())[-45:]
        start_epoch = int(datetime.fromisoformat(started).timestamp()) if selected and started else None
        steps = [event for event in events if event["step"] is not None and
                 (start_epoch is None or datetime.fromisoformat(event["time"]).timestamp() >= start_epoch)]
        if selected and owned and not running:
            steps = []
        if selected and external and start_epoch is not None and not steps:
            running = False
            phase = "starting"
            for event in reversed(events):
                if datetime.fromisoformat(event["time"]).timestamp() < start_epoch:
                    break
                if event["message"] == live.WAITING_FOREGROUND:
                    phase = "waiting_foreground"
                    break
                if event["message"] == live.FOREGROUND_READY:
                    break
        if selected and external and activity_indicator["kind"] in ("background_wait", "background_observing", "background_playing"):
            phase = activity_indicator["kind"]
        last = steps[-1] if steps else {}
        if wait_count is None:
            wait_count = 0
            for i, event in enumerate(reversed(steps)):
                if event["kind"] != "wait" or event["step"] != last["step"]-i:
                    break
                wait_count += 1
        stopped = next((e["message"] for e in reversed(events) if e["kind"] in ("stop","error")), None)
        recent_launch = launch is not None and time.monotonic() - launch[0] < 45
        launch_stage = "client" if matches else ("launcher" if launcher_open else None)
        if launch_stage is None and launch and (recent_launch or awaiting):
            launch_stage = launch[1]
        if awaiting:
            message = "Waiting for game client.Enter the game through the official launcher, or finish signing in.AI Control not started."
        elif phase == "waiting_foreground":
            message = live.WAITING_FOREGROUND
        elif phase == "background_wait":
            message = live.FOCUS_PAUSED
        elif phase in ("background_observing", "background_playing"):
            message = activity_indicator["detail"]
        elif phase == "starting":
            message = "Game window found, Connecting and waiting for first inference."
        elif phase == "stopping":
            message = "Stopping current session."
        elif running and last.get("message", "").rsplit(" · ", 1)[-1].startswith("Choose a story route"):
            message = last["message"].rsplit(" · ", 1)[-1] + ".Choose directly in the game."
        elif running and wait_count >= 3:
            message = f"Recent consecutive {wait_count}  consecutive waiting steps.{last.get('message','').split(' · ')[-1]}"
            if profile["engine"] == "quest":
                message += ".Confirm a gold main quest objective is visible on the left; Wait during cutscenes and dialogue."
        elif running:
            message = last.get("message") or "Game session started, Waiting for session events."
        elif not matches and (launcher_open or recent_launch):
            message = "Official launcher opened, Enter the game." if launcher_open else "Game launch requested, Waiting for client window."
        elif matches and recent_launch and launch[1] == "client":
            message = "Game client is already open, Ready to observe or control."
        elif stopped:
            message = stopped
        elif matches:
            message = "Game window opened, Ready to observe or control."
        elif available:
            message = "The game is not open. Launch it or choose a session mode."
        else:
            message = "No configured launcher or executable found. Open the game using its own shortcut."
        phase_name = ("waiting_action" if phase == "running" and wait_count >= 3 else
                      "active" if phase == "running" else phase)
        latest_stall = stall_evidence.latest() if "nishuihan" in (game_id, activity_indicator["gameId"]) else None
        if latest_stall and activity_indicator["gameId"] == "nishuihan" and activity_indicator["kind"] == "stalled":
            ago = time.time() - datetime.fromisoformat(latest_stall["capturedAt"]).timestamp()
            if 0 <= ago <= activity_indicator["elapsedSeconds"] + 3:
                activity_indicator["detail"] += " The stalled game frame was saved locally."
        if latest_stall and game_id == "nishuihan" and (phase == "idle" or activity_indicator["kind"] == "stalled"):
            message += f" Latest stall evidence({latest_stall['capturedAt'][11:19]})Saved at {latest_stall['path']}."
        return {"gameId": game_id, "activeGameId": active, "activeMode": mode, "running": running,
                "activityIndicator": activity_indicator,
                "durations": recorded_durations(game_id),
                "continuousLearning": self.learning.status if self.learning and game_id == "nishuihan" else None,
                "background": background_capabilities(game_id, matches[0] if len(matches) == 1 else None),
                "lastStallEvidence": latest_stall if game_id == "nishuihan" else None,
                "external": external, "controllerBusy": owned or external, "canStop": bool(can_stop),
                "mode": mode if selected else "unknown", "state": "starting" if phase in ("waiting_game", "waiting_foreground") else phase,
                "phase": phase_name, "gameOpen": bool(matches), "awaitingGame": awaiting,
                "awaitingForeground": phase == "waiting_foreground",
                "canLaunch": available, "launchAvailable": available, "launchStage": launch_stage,
                "statusMessage": message, "lastStopReason": stopped, "waitSteps": wait_count,
                "sessionStartedAt": started if selected else None,
                "foreground": bool(foreground), "events": events, "lastClick": click,
                "step": last.get("step"), "latency": last.get("latency"), "training": metrics,
                "gpu": self.gpu, "model": MODEL.name if MODEL.is_file() else None, "adapter": adapter,
                "engine": profile["engine"], "trained": profile["trained"],
                "autoStoryRoutes": self.catalog.auto_story_routes(game_id) if profile["engine"] == "quest" else None}


class ConsoleHTTP(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class Handler(BaseHTTPRequestHandler):
    server_version = "Lumine2Console"

    def setup(self):
        super().setup()
        self.connection.settimeout(12)

    def log_message(self, fmt, *args):
        pass

    def _bytes(self, code, content, content_type, cache_control=None):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        if cache_control is None:
            cache_control = "no-store" if content_type.startswith("application/json") else "no-cache"
        self.send_header("Cache-Control", cache_control)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(content)

    def _json(self, value, status=200):
        self._bytes(status, json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8"),
                    "application/json; charset=utf-8")

    def _body(self, optional=False, limit=CONTROL_BODY_LIMIT):
        raw_size = self.headers.get("Content-Length", "0")
        if not raw_size.isascii() or not raw_size.isdigit() or len(raw_size) > 7:
            raise ApiError(400, "Invalid request body length.")
        size = int(raw_size)
        if size > limit:
            raise ApiError(413, "Request body is too large.")
        if self.headers.get("Transfer-Encoding"):
            raise ApiError(400, "Unsupported request encoding.")
        if optional and size == 0:
            return {}
        if self.headers.get_content_type().lower() != "application/json":
            raise ApiError(415, "Submit the action as JSON.")
        try:
            body = json.loads(self.rfile.read(size).decode("utf-8"))
        except (ValueError, UnicodeError):
            raise ApiError(400, "Invalid JSON request.") from None
        if not isinstance(body, dict):
            raise ApiError(400, "Request body must be a JSON object.")
        return body

    def _check_local(self):
        host = self.headers.get("Host", "").lower()
        port = self.server.server_port
        if host not in {f"localhost:{port}", f"127.0.0.1:{port}"}:
            raise ApiError(403, "Use the local console address.")
        origin = self.headers.get("Origin")
        if origin is not None and origin.lower() != f"http://{host}":
            raise ApiError(403, "This operation accepts requests only from the local console.")
        if self.headers.get("Sec-Fetch-Site") == "cross-site" and self.command not in ("GET", "HEAD"):
            raise ApiError(403, "This operation accepts requests only from the local console.")

    def _static(self, path):
        name = STATIC_FILES.get(path)
        if name is None and STATIC_ASSET.fullmatch(path):
            name = path[1:]
        if name is None:
            raise ApiError(404, "Console resource not found.")
        resource = (ASSETS / name).resolve()
        if not resource.is_relative_to(ASSETS.resolve()) or not resource.is_file():
            raise ApiError(404, "This console file is not ready.")
        kind = mimetypes.guess_type(resource.name)[0] or "application/octet-stream"
        if resource.suffix == ".js":
            kind = "text/javascript"
        if kind.startswith("text/"):
            kind += "; charset=utf-8"
        self._bytes(200, resource.read_bytes(), kind)

    def _dispatch(self):
        self._check_local()
        parsed = urlsplit(self.path)
        if parsed.netloc or parsed.scheme:
            raise ApiError(400, "Invalid request path.")
        path, method = parsed.path, self.command
        state = self.server.app
        if method in ("GET", "HEAD"):
            if path == "/api/health":
                return self._json({"service": SERVICE, "ok": True, "version": CONSOLE_VERSION,
                                   "build": CONSOLE_BUILD, "installation": "nishuihan-local-training"})
            if path == "/api/games":
                return self._json({"games": state.catalog.list_games()})
            cover = re.fullmatch(r"/api/covers/([a-f0-9]{64}\.jpg)", path)
            if cover:
                resource = state.catalog.cover_path(cover[1])
                try:
                    content = resource.read_bytes()
                except FileNotFoundError:
                    raise ApiError(404, "Game cover not found.") from None
                return self._bytes(200, content, "image/jpeg",
                                   cache_control="private, max-age=31536000, immutable")
            if path == "/api/state":
                params = parse_qs(parsed.query, keep_blank_values=True)
                return self._json(state.snapshot(params.get("gameId", ["nishuihan"])[0]))
            return self._static(path)
        if method == "POST" and path in ("/api/launch", "/api/start", "/api/stop"):
            body = self._body()
            game_id = body.get("gameId", "nishuihan")
            if not isinstance(game_id, str):
                raise ApiError(400, "Invalid game ID.")
            if path == "/api/launch":
                state.launch(game_id)
            elif path == "/api/start":
                try:
                    state.start(game_id, body.get("mode"))
                except ApiError as exc:
                    with state.lock:
                        if exc.status == 409 and state.session is None and live.controller_info() is None:
                            live.CliStatus(status_path(game_id))(f"Start failed · {exc}", error=True)
                    raise
            else:
                state.stop(game_id)
            return self._json(state.snapshot(game_id))
        if method == "POST" and path == "/api/games":
            return self._json({"game": state.catalog.create(self._body(limit=GAME_BODY_LIMIT))}, 201)
        routes_path = re.fullmatch(r"/api/games/([a-z0-9_-]+)/story-routes", path)
        if method == "PUT" and routes_path:
            body = self._body()
            if set(body) != {"autoStoryRoutes"}:
                raise ApiError(400, "Story route settings require autoStoryRoutes  field.")
            state.catalog.set_auto_story_routes(routes_path[1], body["autoStoryRoutes"])
            return self._json({"autoStoryRoutes": body["autoStoryRoutes"]})
        game_path = re.fullmatch(r"/api/games/([a-z0-9_-]+)", path)
        if game_path and method in ("PATCH", "PUT", "DELETE"):
            game_id = game_path[1]
            body = self._body(optional=method == "DELETE",
                              limit=CONTROL_BODY_LIMIT if method == "DELETE" else GAME_BODY_LIMIT)
            with state.lock:
                active = live.controller_info() or {}
                if game_id == state.game_id or (active and active.get("gameId") in (None, game_id)):
                    raise ApiError(409, "Stop this game session first, then edit the profile.")
                if method == "DELETE":
                    state.catalog.remove(game_id)
                    result = {"ok": True}
                else:
                    result = {"game": state.catalog.update(game_id, body)}
            return self._json(result)
        raise ApiError(404, "API route not found.")

    def _handle(self):
        try:
            self._dispatch()
        except (ApiError, CatalogError) as exc:
            self._json({"error": str(exc)}, exc.status)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass
        except Exception as exc:
            self._json({"error": f"Local console operation failed · {exc}"}, 500)

    do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = _handle


def existing_console(url, local_training=False):
    http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for _ in range(8):
        try:
            with http.open(url + "api/health", timeout=.7) as response:
                status = json.load(response)
                return status.get("service") == SERVICE and (
                    not local_training or status.get("installation") == "nishuihan-local-training")
        except (OSError, ValueError, AttributeError):
            time.sleep(.12)
    return False


def serve(port=PORT, open_browser=False, foreground_only=False):
    from game_indicator import GameIndicator
    url = f"http://127.0.0.1:{port}/"
    try:
        server = ConsoleHTTP(("127.0.0.1", port), Handler)
    except OSError:
        if existing_console(url, local_training=True):
            if open_browser:
                webbrowser.open(url, new=2)
            return
        raise RuntimeError(f"Local port {port} is occupied or inaccessible.") from None
    # The original console draws the same overlay when both installations are open.
    show_indicator = port == PORT
    with server, GameIndicator(port, enabled=show_indicator):
        from training.learning_supervisor import LearningSupervisor
        server.app = ConsoleState(learning=LearningSupervisor() if port == PORT else None,
                                  foreground_only=foreground_only)
        if open_browser:
            webbrowser.open(url, new=2)
        try:
            server.serve_forever(poll_interval=.25)
        finally:
            server.app.close()


def main():
    parser = argparse.ArgumentParser(description="Lumine 2 Local game console")
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--open", action="store_true")
    parser.add_argument("--foreground-only", action="store_true", help="Pause when the game loses focus, Resume when foregrounded.")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Port must be between 1  and  65535  allowed range.")
    try:
        serve(args.port, open_browser=args.open, foreground_only=args.foreground_only)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
