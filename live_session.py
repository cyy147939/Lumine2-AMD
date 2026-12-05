"""Control one selected game window using the installed local Lumine 2 model."""
import argparse
import contextlib
import ctypes
import json
import mmap
import os
import queue
import re
import sqlite3
import sys
import tempfile
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from ctypes import wintypes

import game_window as windows
from background_window import BackgroundUnsupported, BackgroundWindow
import game_catalog
from activity import ActionTrace, STEP_RE, TRACE_HEADER, now_iso
from stall_evidence import StallEvidence
from local_engine import Engine


DEFAULT_GOAL = "Track the current main quest, Move toward the quest marker and interact with quest NPC Dialogue; For purchases,, stop before trading or sending chat."
NON_GAME_EXES = {
    "chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "explorer", "applicationframehost",
    "msedgewebview2", "windowsterminal", "cmd", "conhost", "powershell", "pwsh", "code", "notepad",
    "taskmgr", "searchhost", "systemsettings", "chatgpt", "codex", "workbuddy", "steam", "discord",
}


def selectable(window):
    exe = Path(window.exe or "").stem.casefold()
    title = window.title.strip()
    identified = bool(exe) or (title == "\u9006\u6c34\u5bd2\u624b\u6e38\u684c\u9762\u7248" and window.pid > 0)
    return (identified and bool(title) and exe not in NON_GAME_EXES and exe not in game_catalog.NON_GAME and "launcher" not in exe
            and not any(word in title for word in ("\u542f\u52a8\u5668", "\u542f\u52a8\u5e73\u53f0", "\u542f\u52a8\u4e2d\u5fc3"))
            and not title.casefold().startswith("lumine 2"))


_NSH_PROFILE = next(p for p in game_catalog.BUILTINS if p["id"] == "nishuihan")


def is_nishuihan(window):
    return game_catalog.matches(_NSH_PROFILE, window)


_MUTEX = r"Local\Lumine2.AMD.GameController.v1"
_INFO_MAP = _MUTEX + ".info"
_INFO_SIZE = 4096
_SYNCHRONIZE = 0x00100000
_EVENT_MODIFY_STATE = 0x0002
_FILE_MAP_READ = 0x0004
_kernel = ctypes.WinDLL("kernel32", use_last_error=True)
for _name, _types, _result in (
    ("CreateMutexW", (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR), wintypes.HANDLE),
    ("OpenMutexW", (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR), wintypes.HANDLE),
    ("CreateEventW", (wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR), wintypes.HANDLE),
    ("OpenEventW", (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR), wintypes.HANDLE),
    ("SetEvent", (wintypes.HANDLE,), wintypes.BOOL),
    ("WaitForSingleObject", (wintypes.HANDLE, wintypes.DWORD), wintypes.DWORD),
    ("CloseHandle", (wintypes.HANDLE,), wintypes.BOOL),
    ("OpenFileMappingW", (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR), wintypes.HANDLE),
    ("MapViewOfFile", (wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t),
     wintypes.LPVOID),
    ("UnmapViewOfFile", (wintypes.LPVOID,), wintypes.BOOL),
):
    _func = getattr(_kernel, _name)
    _func.argtypes, _func.restype = _types, _result


def controller_busy():
    handle = _kernel.OpenMutexW(_SYNCHRONIZE, False, _MUTEX)
    if handle:
        _kernel.CloseHandle(handle)
        return True
    error = ctypes.get_last_error()
    if error in (2, 5):  # Access denied still means the object is present.
        return error == 5
    raise ctypes.WinError(error)


def _shared_info():
    handle = _kernel.OpenFileMappingW(_FILE_MAP_READ, False, _INFO_MAP)
    if not handle:
        return None
    try:
        view = _kernel.MapViewOfFile(handle, _FILE_MAP_READ, 0, 0, _INFO_SIZE)
        if view:
            try:
                buffer = ctypes.string_at(view, _INFO_SIZE)
                return json.loads(buffer.split(b"\0", 1)[0])
            except (ValueError, UnicodeError):
                return None
            finally:
                _kernel.UnmapViewOfFile(view)
    finally:
        _kernel.CloseHandle(handle)
    return None


def _stop_handle(session_id, access):
    if not isinstance(session_id, str) or not re.fullmatch("[0-9a-f]{32}", session_id):
        return None
    return _kernel.OpenEventW(access, False, f"{_MUTEX}.stop.{session_id}")


def controller_info():
    if not controller_busy():
        return None
    info = _shared_info()
    if isinstance(info, dict) and info.get("mode") in ("auto", "observe"):
        handle = _stop_handle(info.get("sessionId"), _SYNCHRONIZE)
        if handle:
            _kernel.CloseHandle(handle)
            return dict(info, canStop=True)
    if not controller_busy():
        return None
    return {"gameId": None, "mode": "unknown", "pid": None, "sessionId": None,
            "startedAt": None, "canStop": False}


def request_controller_stop(session_id):
    info = controller_info()
    if not info or not info["canStop"] or info["sessionId"] != session_id:
        return False
    handle = _stop_handle(session_id, _EVENT_MODIFY_STATE)
    if not handle:
        return False
    try:
        return bool(_kernel.SetEvent(handle))
    finally:
        _kernel.CloseHandle(handle)


@contextlib.contextmanager
def _publish_controller(game_id, dry_run):
    sid = uuid.uuid4().hex
    info = {"gameId": game_id, "mode": "observe" if dry_run else "auto", "pid": os.getpid(),
            "sessionId": sid, "startedAt": datetime.now(timezone.utc).isoformat()}
    payload = json.dumps(info, ensure_ascii=False).encode("utf-8")
    if len(payload) >= _INFO_SIZE:
        raise ValueError("Game ID is too long.")
    event = _kernel.CreateEventW(None, True, False, f"{_MUTEX}.stop.{sid}")
    if not event:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        with mmap.mmap(-1, _INFO_SIZE, tagname=_INFO_MAP) as metadata:
            metadata[:] = payload.ljust(_INFO_SIZE, b"\0")
            try:
                yield lambda: _kernel.WaitForSingleObject(event, 0) == 0
            finally:
                metadata[0:1] = b"\0"
    finally:
        _kernel.CloseHandle(event)


@contextlib.contextmanager
def single_controller():
    ctypes.set_last_error(0)
    handle = _kernel.CreateMutexW(None, False, _MUTEX)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if ctypes.get_last_error() == 183:
            raise RuntimeError("Another live session is running, First press F8 Stop.")
        yield
    finally:
        _kernel.CloseHandle(handle)


class StepRecorder:
    """Durably journal unreviewed proposals, with separate dispatch and observation state."""

    def __init__(self, directory, target, goal, dry_run):
        directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.root = Path(tempfile.mkdtemp(dir=directory, prefix=f"session-{stamp}-"))
        (self.root / "frames").mkdir()
        (self.root / "steps").mkdir()
        self.step = None
        self.goal = goal
        self.dry_run = dry_run
        self.write_json(self.root / "session.json", {
            "schema_version": 1, "game_title": target.title, "game_exe": target.exe,
            "game_pid": target.pid, "instruction": goal, "dry_run": dry_run,
        })

    @staticmethod
    def write_json(path, value):
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(path)

    def update(self, **fields):
        self.step.update(fields)
        self.write_json(self.root / "steps" / f"{self.step['step']:06d}.json", self.step)

    def observe(self, image, number=None):
        # capture() returns PNG; keeping each observed frame once also links adjacent steps.
        name = "frames/final.png" if number is None else f"frames/{number:06d}.png"
        path = self.root / name
        temp = path.with_suffix(".tmp")
        temp.write_bytes(image)
        temp.replace(path)
        if self.step:
            self.update(after=name, next_step=number)
        if number is not None:
            self.step = {"step": number, "instruction": self.goal, "before": name,
                         "after": None, "next_step": None, "proposal": None,
                         "dispatch_status": "not_sent", "sent": False,
                         "observation_time_utc": datetime.now(timezone.utc).isoformat(),
                         "review_status": "unreviewed", "dry_run": self.dry_run}
            self.update()

    def interrupt(self, reason):
        if self.step and self.step["dispatch_status"] in {"not_sent", "dispatching"}:
            status = "delivery_unknown" if self.step["dispatch_status"] == "dispatching" else "not_sent"
            self.update(dispatch_status=status, stop_reason=reason)


WAITING_FOREGROUND = "Bring the selected game to the foreground.While waiting, press F8 or cancel in the console."
FOREGROUND_READY = "Game window is already in the foreground, Preparing first inference."
FOCUS_PAUSED = "Game frame temporarily unavailable, Session preserved.Recapture and resume when the frame becomes available."
FOCUS_RESUMED = "Game frame recaptured, Resume current session."
BG_OBSERVING = "Capturing the game in background."
BG_PLAYING = "Guiding the game in background, Input is sent only to the game window."


class WindowFocus:
    """A proposal may only run in the uninterrupted window state it was captured in."""

    def __init__(self, session, target, mode, timer):
        self.session, self.target, self.mode, self.timer = session, target, mode, timer
        self.lock = threading.Lock()
        self.front = windows.is_foreground(target.hwnd)
        self.generation = 0

    def sample(self):
        with self.lock:
            front = windows.is_foreground(self.target.hwnd)
            if self.mode != "stop" and not windows.belongs_to_process(self.target.hwnd, self.target.pid):
                self.session.stop("Game window closed or changed")
            if front != self.front:
                self.front = front
                self.generation += 1
                self.timer.set_active(False)
            if not front and self.mode == "stop":
                self.session.stop("Foreground window changed")
            return self.generation, front

    def interrupted(self, epoch):
        if windows.stop_pressed():
            self.session.stop("Pressed F8")
        return self.sample() != epoch or self.session.cancel.is_set()


class LiveSession:
    def __init__(self):
        self.cancel = threading.Event()
        self.reason = ""

    def stop(self, reason="User stopped"):
        if not self.cancel.is_set():
            self.reason = reason
            self.cancel.set()

    def run(self, target, goal, steps, dry_run, report, snapshots=None, record=None, quest_tracker=False,
            game_id=None, auto_story_routes=None, focus_mode="stop"):
        if focus_mode not in ("stop", "resume", "background"):
            raise ValueError("Unsupported window focus mode.")
        if focus_mode == "background" and not quest_tracker:
            raise ValueError("Background capture is available only for the Sword of Justice quest profile.")
        if not goal.strip():
            raise ValueError("Enter a game objective.")
        if quest_tracker and not is_nishuihan(target):
            raise ValueError("Quest tracking requires a Sword of Justice game window.")
        if not any((w.hwnd, w.pid) == (target.hwnd, target.pid) and selectable(w)
                   for w in windows.list_windows()):
            raise RuntimeError("Selected game window closed or changed, Refresh the list.")
        with single_controller():
            if game_id is None and is_nishuihan(target):
                game_id = "nishuihan"
            if quest_tracker and auto_story_routes is None:
                auto_story_routes = game_catalog.GameCatalog().auto_story_routes(game_id)
            from training.time_stats import ActivityTimer
            with (_publish_controller(game_id, dry_run) as remote_stop,
                  ActivityTimer("guided", game_id or "unregistered", enabled=not dry_run,
                                initially_active=False) as timer):
                return self._run(target, goal, steps, dry_run, report, snapshots, record, quest_tracker,
                                 remote_stop, auto_story_routes, focus_mode, timer)

    def _run(self, target, goal, steps, dry_run, report, snapshots, record, quest_tracker, remote_stop,
             auto_story_routes, focus_mode, timer):
        hwnd = target.hwnd
        if focus_mode != "background" and not windows.is_foreground(hwnd):
            report(WAITING_FOREGROUND)
            try:
                windows.focus_window(hwnd)
            except (RuntimeError, OSError):
                pass
            while not windows.is_foreground(hwnd):
                if remote_stop():
                    self.stop("Console requested stop")
                elif windows.stop_pressed():
                    self.stop("Pressed F8")
                if self.cancel.wait(.1):
                    report(f"Stopped({self.reason}), Completed 0 steps.")
                    return 0
                if not windows.belongs_to_process(hwnd, target.pid):
                    raise RuntimeError("Selected game window closed or changed while waiting.")
            if not windows.belongs_to_process(hwnd, target.pid):
                raise RuntimeError("Selected game window changed, Select again.")
        initially_front = windows.is_foreground(hwnd)
        report(FOREGROUND_READY if initially_front else "Connecting background capture.")
        if quest_tracker:
            from training.quest_tracker import QuestTracker
            engine = QuestTracker(auto_story_routes=auto_story_routes)
            goal = engine.goal
            report(f"Quest tracking profile selected · {goal}")
        else:
            engine = Engine()
        background = BackgroundWindow(hwnd, target.pid) if focus_mode == "background" else None
        finished = threading.Event()
        focus = WindowFocus(self, target, focus_mode, timer)
        def watch():
            while not finished.is_set():
                if remote_stop():
                    self.stop("Console requested stop")
                elif windows.stop_pressed():
                    self.stop("Pressed F8")
                focus.sample()
                if self.cancel.is_set():
                    timer.set_active(False)
                    engine.close()
                    return
                finished.wait(.02)
        watcher = threading.Thread(target=watch, daemon=True)
        watcher.start()
        count = 0
        capture_number = 0
        suspended = False
        last_epoch = None
        last_phase = FOREGROUND_READY if initially_front else None
        capture_error = None
        blocked_background_actions = set()
        recorder = None
        evidence = StallEvidence(continuous=steps is None) if quest_tracker and not dry_run else None
        try:
            if snapshots:
                snapshots.mkdir(parents=True, exist_ok=True)
            if record:
                recorder = StepRecorder(record, target, goal, dry_run)
                report(f"Capture directory {recorder.root}(Samples awaiting review)")
            report(f"Selected {target.title}({target.exe}).Press F8 Stop at any time.")
            while not self.cancel.is_set() and (steps is None or count < steps):
                epoch = focus.sample()
                in_background = not epoch[1] and background is not None
                io = background if in_background else windows
                try:
                    if epoch[1]:
                        capture_error = None
                    if (not epoch[1] and not in_background) or (not suspended and last_epoch is not None and epoch != last_epoch):
                        raise windows.FrameUnavailable("Game foreground state changed")
                    last_epoch = epoch
                    def interrupted():
                        return focus.interrupted(epoch)
                    if in_background and capture_error:
                        raise windows.FrameUnavailable(capture_error)
                    image = io.capture(hwnd)
                    captured_at = now_iso() if evidence else None
                    if interrupted():
                        raise windows.FrameUnavailable("Game window changed during capture")
                    if not in_background:
                        timer.set_active(True)
                    capture_number += 1
                    if recorder:
                        recorder.observe(image, capture_number)
                    if snapshots:
                        (snapshots / f"before-{capture_number:04d}.png").write_bytes(image)
                    if quest_tracker:
                        proposal, seconds = engine.plan(image)
                    else:
                        dx, dy, wheel, slices, seconds = engine.predict_action(image, goal)
                        proposal = {"dx": dx, "dy": dy, "wheel": wheel, "slices": slices}
                    if recorder:
                        recorder.update(proposal=proposal, inference_seconds=seconds)
                    if interrupted():
                        raise windows.FrameUnavailable("Game window changed during inference")
                    bg_actions = ((background.supported_actions & {"LB", "F"}) - blocked_background_actions
                                  if in_background else set())
                    blocked = (in_background and proposal["action"] != "WAIT"
                               and (proposal.get("foregroundOnly") or proposal["action"] not in bg_actions))
                    if in_background:
                        timer.set_active(bool(bg_actions) and not blocked)
                    if not dry_run and not blocked:
                        if quest_tracker and proposal["action"] != "WAIT":
                            if in_background:
                                engine.confirm(hwnd, proposal, io=io)
                            else:
                                engine.confirm(hwnd, proposal)
                            if recorder:
                                recorder.update(proposal=proposal)
                        sent = False
                        delivery_unknown = False
                        if not quest_tracker or proposal["action"] != "WAIT":
                            if interrupted():
                                raise windows.FrameUnavailable("Game window changed before input")
                            if recorder:
                                recorder.update(dispatch_status="dispatching", sent=None)
                            if quest_tracker:
                                if in_background:
                                    try:
                                        engine.dispatch(hwnd, proposal, interrupted, io=io)
                                    except BackgroundUnsupported as exc:
                                        blocked_background_actions.add(proposal["action"])
                                        timer.set_active(False)
                                        blocked = True
                                        delivery_unknown = exc.possibly_sent
                                        report(f"Background input unavailable · {exc}")
                                else:
                                    engine.dispatch(hwnd, proposal, interrupted)
                                sent = not blocked
                            else:
                                windows.apply_action(hwnd, dx, dy, wheel, slices, interrupted)
                                sent = bool(dx or dy or wheel or any(slices))
                        if recorder:
                            if delivery_unknown:
                                recorder.update(dispatch_status="delivery_unknown", sent=None)
                            else:
                                recorder.update(dispatch_status="sent" if sent else "no_input", sent=sent)
                    elif recorder:
                        recorder.update(dispatch_status="dry_run" if dry_run else "no_input", sent=False)
                except (windows.FrameUnavailable, BackgroundUnsupported) as exc:
                    if isinstance(exc, BackgroundUnsupported):
                        if not in_background:
                            raise
                        capture_error = str(exc)
                        report(f"Background capture unavailable · {capture_error}")
                    timer.set_active(False)
                    if recorder and recorder.step is not None:
                        if recorder.step["dispatch_status"] == "dispatching" and not getattr(exc, "possibly_sent", True):
                            recorder.update(dispatch_status="not_sent", sent=False, stop_reason=str(exc))
                        else:
                            recorder.interrupt(str(exc))
                        recorder.update(observation_gap=str(exc))
                        recorder.step = None
                    if self.cancel.is_set():
                        break
                    if focus_mode == "stop":
                        raise
                    if quest_tracker:
                        engine.invalidate_observations()
                    if not suspended:
                        report(FOCUS_PAUSED)
                        last_phase = FOCUS_PAUSED
                        if evidence:
                            evidence.trace = ActionTrace()
                    suspended = True
                    self.cancel.wait(.2)
                    continue
                if in_background:
                    phase = BG_PLAYING if bg_actions and not dry_run and not blocked else BG_OBSERVING
                    if phase != last_phase:
                        report(phase)
                    last_phase = phase
                elif suspended or last_phase in (BG_OBSERVING, BG_PLAYING):
                    report(FOCUS_RESUMED)
                    last_phase = FOCUS_RESUMED
                suspended = False
                count += 1
                if quest_tracker:
                    if blocked and not dry_run:
                        result = "Waiting"
                        proposal["reason"] = "Background action recognized, Return to the game and recheck before execution"
                    elif proposal["action"] == "F":
                        result = "Suggested key F" if dry_run else "Pressed F"
                    elif proposal["action"] == "LB":
                        mode = "Suggested click" if dry_run else "Clicked"
                        result = f"{mode} {proposal['point']}"
                    else:
                        result = "Waiting"
                    source = ""
                    if proposal["source"] == "verified_rule":
                        rule = proposal.get("ruleLabel") or ("Maritime Trade Office interaction rule" if
                               proposal.get("signature") == "market-office" else "Reviewed interaction rule")
                        source = f"{rule} · "
                    summary = f"{result} · {source}Model {proposal['decision']} · {proposal['reason']}"
                    if proposal["source"] in ("return_recovery", "stele_observation"):
                        summary = f"{result} · Interface recognition · {proposal['reason']}"
                else:
                    sequence = " | ".join(" ".join(part) or "—" for part in slices)
                    mode = "Suggested" if dry_run else "Execute"
                    summary = f"{mode}　Mouse ({dx}, {dy})　Wheel {wheel}　{sequence}"
                step_message = f"Step {count} · {seconds:.2f} s · {summary}"
                report(step_message)
                if evidence and not blocked and not interrupted():
                    try:
                        saved = evidence.observe(image, captured_at, step_message)
                        if saved:
                            report(f"Stall evidence saved · Step {count} · {saved['path']}")
                    except OSError as exc:
                        report(f"Failed to save stall evidence · {exc}")
                if quest_tracker and proposal["source"] in ("return_recovery", "stele_observation") and (steps is None or count < steps):
                    self.cancel.wait(.8)
            timer.set_active(False)
            if (snapshots or recorder) and count and not self.cancel.is_set() and windows.is_foreground(hwnd):
                if not dry_run:
                    self.cancel.wait(.35)
                if not self.cancel.is_set() and not windows.stop_pressed() and windows.is_foreground(hwnd):
                    image = windows.capture(hwnd)
                    if not self.cancel.is_set() and not windows.stop_pressed() and windows.is_foreground(hwnd):
                        if recorder:
                            recorder.observe(image)
                        if snapshots:
                            (snapshots / "after.png").write_bytes(image)
        except BaseException as exc:
            if recorder:
                recorder.interrupt(self.reason or type(exc).__name__)
            if not self.cancel.is_set():
                raise
        finally:
            finished.set()
            watcher.join()
            engine.close()
            if background is not None:
                background.close()
            if recorder and self.cancel.is_set():
                recorder.interrupt(self.reason)
        report(f"Stopped({self.reason or 'Step limit reached'}), Completed {count} steps.")
        return count


def launch_panel(initial=None):
    import tkinter as tk
    from tkinter import ttk
    from tkinter.scrolledtext import ScrolledText

    root = tk.Tk()
    root.title("Lumine 2 · Live game control")
    root.geometry("720x390")
    panel = ttk.Frame(root, padding=14)
    panel.pack(fill="both", expand=True)
    panel.columnconfigure(0, weight=1)
    panel.rowconfigure(6, weight=1)
    events = queue.Queue()
    targets = []
    state = {"session": None}
    ttk.Label(panel, text="Game window").grid(row=0, column=0, sticky="w")
    target_box = ttk.Combobox(panel, state="readonly")
    target_box.grid(row=1, column=0, sticky="ew", padx=(0,8))

    def refresh():
        nonlocal targets
        selected = target_box.current()
        previous = targets[selected].hwnd if 0 <= selected < len(targets) else initial
        targets = [w for w in windows.list_windows() if selectable(w)]
        target_box["values"] = [f"{w.title}　({w.exe} · {w.pid})" for w in targets]
        target_box.set("")
        matches = [i for i, w in enumerate(targets) if is_nishuihan(w)]
        choose = next((i for i, w in enumerate(targets) if w.hwnd == previous), None)
        if choose is not None or len(matches) == 1:
            target_box.current(choose if choose is not None else matches[0])

    refresh_button = ttk.Button(panel, text="Refresh", command=refresh)
    refresh_button.grid(row=1, column=1)
    ttk.Label(panel, text="Game objective").grid(row=2, column=0, sticky="w", pady=(10,0))
    goal_text = tk.StringVar(value=DEFAULT_GOAL)
    goal = ttk.Entry(panel, textvariable=goal_text)
    goal.grid(row=3, column=0, columnspan=2, sticky="ew")
    bar = ttk.Frame(panel)
    bar.grid(row=4, column=0, columnspan=2, sticky="ew", pady=10)
    dry = tk.BooleanVar()
    check = ttk.Checkbutton(bar, text="Capture only, Preview action", variable=dry)
    check.pack(side="left")
    quest = tk.BooleanVar(value=False)
    general_goal = DEFAULT_GOAL
    def select_mode():
        nonlocal general_goal
        if quest.get():
            general_goal = goal_text.get()
            goal_text.set("Track the main quest in the quest panel(Fixed quest objective)")
        else:
            goal_text.set(general_goal)
        goal.configure(state="disabled" if quest.get() else "normal")
    quest_check = ttk.Checkbutton(bar, text="Quest tracking(Quest adapter)", variable=quest, command=select_mode)
    quest_check.pack(side="left", padx=4)
    status = tk.StringVar(value="Resumes when you return to the game, Press F8 Can stop.")
    ttk.Label(panel, textvariable=status).grid(row=5,column=0,columnspan=2,sticky="w")
    output = ScrolledText(panel, height=8, wrap="word", state="disabled")
    output.grid(row=6, column=0, columnspan=2, sticky="nsew", pady=(5,0))

    def start():
        index = target_box.current()
        if state["session"] or index < 0 or not goal.get().strip():
            status.set("Select a game window and enter an objective.")
            return
        session = state["session"] = LiveSession()
        args = targets[index], goal.get().strip(), None, dry.get(), lambda m: events.put(("message",m))
        use_tracker = quest.get()
        for control in (go, target_box, refresh_button, goal, check, quest_check):
            control.configure(state="disabled")
        stop.configure(state="normal")
        status.set("Connecting game.")
        def work():
            try:
                session.run(*args, quest_tracker=use_tracker, focus_mode="background" if use_tracker else "resume")
            except Exception as exc:
                events.put(("message", f"Stop · {exc}"))
            finally:
                events.put(("done", ""))
        threading.Thread(target=work, daemon=False).start()

    go = ttk.Button(bar, text="Start", command=start)
    go.pack(side="left", padx=6)
    stop = ttk.Button(bar, text="Stop (F8)", state="disabled",
                      command=lambda: state["session"] and state["session"].stop())
    stop.pack(side="left")

    def poll():
        while not events.empty():
            kind, msg = events.get_nowait()
            if kind == "done":
                state["session"] = None
                for control in (go, refresh_button, check, quest_check):
                    control.configure(state="normal")
                goal.configure(state="disabled" if quest.get() else "normal")
                target_box.configure(state="readonly")
                stop.configure(state="disabled")
            else:
                status.set(msg if len(msg) < 85 else "Running · Press F8 Stop")
                output.configure(state="normal")
                output.insert("end", msg+"\n")
                if int(output.index("end-1c").split(".")[0]) > 200:
                    output.delete("1.0","21.0")
                output.see("end")
                output.configure(state="disabled")
        root.after(80, poll)

    def close():
        if state["session"]:
            state["session"].stop("Control window closed")
        root.destroy()
    root.protocol("WM_DELETE_WINDOW", close)
    refresh()
    root.after(80,poll)
    root.mainloop()


class CliStatus:
    CLICK_HEADER = "Last executed click　"

    def __init__(self, path, *, record_actions=False):
        self.path = path
        self.record_actions = record_actions
        self.lines = deque(maxlen=15)
        self.activity = ActionTrace()
        self.session_id = None
        self.activity_phase = "starting"
        self.phase_at = now_iso()
        self.last_click = ""
        self.last_error = ""
        if path is not None and path.is_file():
            try:
                with path.open(encoding="utf-8") as existing:
                    line = existing.readline(4096).rstrip("\r\n")
                if line.startswith(self.CLICK_HEADER):
                    self.last_click = line[len(self.CLICK_HEADER):]
            except (OSError, UnicodeError):
                pass

    def __call__(self, message, *, error=False):
        stream = sys.stderr if error else sys.stdout
        if stream is not None:
            print(message, file=stream, flush=True)
        now = now_iso()
        if self.record_actions and STEP_RE.match(message) and (' · Pressed F · ' in message or ' · Clicked [' in message):
            from training.learning_supervisor import archive_action
            if not self.session_id:
                self.session_id = (controller_info() or {}).get("sessionId")
            try:
                archive_action(self.session_id, now, message)
            except (OSError, ValueError, sqlite3.Error) as exc:
                if sys.stderr is not None:
                    print(f"Failed to save executed game action · {exc}",file=sys.stderr,flush=True)
        if self.path is None:
            return
        if message == FOCUS_PAUSED and self.activity.data:
            self.activity.data.update(cause=None, blockCause=None, blockCount=0, blockSince=None,
                                      lastBlockAt=None, count=0, blocked=False)
        self.activity.record(now, message)
        phase = ("background_observing" if message == BG_OBSERVING else
                 "background_playing" if message == BG_PLAYING else
                 "waiting_foreground" if message == WAITING_FOREGROUND else
                 "background_wait" if message == FOCUS_PAUSED else
                 "starting" if message == FOREGROUND_READY else
                 "running" if message == FOCUS_RESUMED or (STEP_RE.match(message) and self.activity_phase == "starting")
                 else self.activity_phase)
        if phase != self.activity_phase:
            self.activity_phase, self.phase_at = phase, now
        if self.session_id is None and (self.activity.data or message in (WAITING_FOREGROUND, FOREGROUND_READY, BG_OBSERVING, BG_PLAYING)):
            self.session_id = (controller_info() or {}).get("sessionId")
        entry = f"{now}  {' '.join(message.splitlines())}"
        self.lines.append(entry)
        # Both variants are emitted only after a successful dispatch.
        executed = re.fullmatch(r"Step \d+ · [\d.]+ s · Execute　Mouse \([^)]+\)　Wheel -?\d+　(.+)", message)
        if (re.match(r"^Step [0-9]+ · [0-9.]+ s · Clicked ", message)
                or (executed and "LB" in executed.group(1).split())):
            self.last_click = entry
        content = [self.CLICK_HEADER + self.last_click] if self.last_click else []
        summary = {"sessionId": self.session_id, "phase": self.activity_phase,
                   "phaseAt": self.phase_at, "trace": self.activity.data}
        content.append(TRACE_HEADER + json.dumps(summary, ensure_ascii=False, separators=(",", ":")))
        content.extend(self.lines)
        temp = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent,
                                             prefix=self.path.name + ".", suffix=".tmp", delete=False) as file:
                temp = Path(file.name)
                file.write("\n".join(content) + "\n")
            temp.replace(self.path)
            self.last_error = ""
        except OSError as exc:
            if str(exc) != self.last_error:
                if sys.stderr is not None:
                    print(f"Failed to write status file · {exc}", file=sys.stderr, flush=True)
                self.last_error = str(exc)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser()
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--window", type=lambda s: int(s, 0))
    target.add_argument("--game", choices=["nishuihan"])
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--steps", type=int)
    parser.add_argument("--goal", default=DEFAULT_GOAL)
    parser.add_argument("--snapshots", type=Path)
    parser.add_argument("--record", type=Path, help="Save a trajectory for review in a new session directory")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--focus-mode", choices=("stop", "resume", "background"), default="stop",
                        help="Stop when the game loses focus, or preserve the session and resume on return")
    parser.add_argument("--quest-tracker", action="store_true", help="Use the trained Sword of Justice quest policy")
    parser.add_argument("--status-file", type=Path, help="Write recent status to the specified UTF-8  text")
    args = parser.parse_args()
    if args.list:
        targets = [w for w in windows.list_windows() if selectable(w)]
        print(json.dumps([{"window":hex(w.hwnd),"exe":w.exe,"pid":w.pid,"title":w.title}
                          for w in targets], ensure_ascii=False))
        return
    if args.steps is not None and args.steps < 1:
        parser.error("--steps must be greater than 0.")
    if args.quest_tracker and args.window is None:
        args.game = "nishuihan"
    if args.window is None and not args.game:
        if len(sys.argv)>1:
            parser.error("Specify this option for command-line use: --window  or  --game.")
        return launch_panel()
    report = CliStatus(args.status_file, record_actions=args.quest_tracker and not args.dry_run)
    session = LiveSession()
    try:
        report("Connecting game window.")
        targets = [w for w in windows.list_windows() if selectable(w)]
        selected = [w for w in targets if (w.hwnd == args.window if args.window is not None else is_nishuihan(w))]
        if len(selected) != 1:
            report(f"Stopped · Matching game windows: {len(selected)}, Use --list List available game windows.", error=True)
            return 2
        session.run(selected[0], args.goal, args.steps, args.dry_run, report,
                    args.snapshots, args.record, args.quest_tracker, focus_mode=args.focus_mode)
    except (KeyboardInterrupt, Exception) as exc:
        report(f"Stopped · {str(exc) or type(exc).__name__}", error=True)
        return 1
    if session.reason:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
