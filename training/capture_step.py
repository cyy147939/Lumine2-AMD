"""Record exactly one requested demonstration on the live player's foreground window."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import struct
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import game_window as windows
from live_session import StepRecorder, is_nishuihan, single_controller
from training.quest_anchor import locate_quest


ACTIONS = ("WAIT", "W", "A", "S", "D", "Space", "F", "LB")
DEFAULT_ROOT = HERE / "demonstrations-v2" / "pending"


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def picture(data):
    width, height = struct.unpack_from(">II", data, 16)
    anchor = locate_quest(data)
    return {"sha256": hashlib.sha256(data).hexdigest(), "width": width, "height": height,
            "quest_anchor": None if anchor is None else list(anchor), "capture_utc": utc(),
            "foreground_and_uncovered": True}


def one(scene, action, event, goal, destination=DEFAULT_ROOT, focus=False, settle=0.8,
        wait=10., before_note="", progress=lambda text: None, cancelled=lambda: False):
    if action not in ACTIONS:
        raise ValueError("Unknown demonstration action.")
    if not scene.strip() or not event.strip() or not goal.strip():
        raise ValueError("Scene, Event and objective are required.")
    if not 0 <= settle <= 4 or not 0 <= wait <= 30:
        raise ValueError("Foreground wait must be in 0  to  30  seconds, Post-action observation wait must be in 0  to  4  seconds.")
    with single_controller():
        matches = [w for w in windows.list_windows() if is_nishuihan(w)]
        if len(matches) != 1:
            raise RuntimeError(f"Found {len(matches)}  Sword of Justice windows, Cannot select exactly one.")
        target = matches[0]
        hwnd = target.hwnd
        stopped = lambda: cancelled() or windows.stop_pressed()
        if stopped():
            raise RuntimeError("Capture cancelled.")
        if focus and not windows.is_foreground(hwnd):
            windows.focus_window(hwnd)
        deadline = time.monotonic() + wait
        progress("Waiting for Sword of Justice in the foreground; F8 Cancel.")
        while not windows.is_foreground(hwnd):
            if stopped() or time.monotonic() >= deadline:
                raise RuntimeError("Could not focus the Sword of Justice window, No input sent.")
            time.sleep(.05)

        rec = StepRecorder(Path(destination), target, goal, action == "WAIT")
        progress(str(rec.root))
        def check():
            if stopped() or not windows.is_foreground(hwnd):
                raise RuntimeError("Stop requested or game lost focus.")

        def checked_wait(seconds):
            until = time.monotonic() + seconds
            while True:
                check()
                left = until - time.monotonic()
                if left <= 0:
                    return
                time.sleep(min(.025, left))

        try:
            check()
            image = windows.capture(hwnd)
            before = picture(image)
            rec.observe(image, 1)
            rec.update(scene=scene, event=event, key=action, goal=goal, source="operator_single_step",
                       requested_utc=utc(), before_info=before, before_note=before_note,
                       verified=False, review_note="", before_path=str(rec.root / rec.step["before"]))
            check()
            anchor = before["quest_anchor"]
            if action == "LB":
                if not anchor:
                    raise RuntimeError("No main quest text recognized in this frame, Click cancelled.")
                proposal = {"key": "LB", "point": anchor[:2], "frame_size": anchor[2:4],
                            "quest_signature": anchor[4]}
            elif action == "WAIT":
                proposal = {"key": "WAIT", "slices": [[] for _ in range(6)]}
            else:
                proposal = {"key": action, "slices": [[action]] * 4 + [[], []]}

            rec.update(proposal=proposal)
            if action == "WAIT":
                rec.update(dispatch_status="observation_only", sent=False)
            else:
                rec.update(dispatch_status="dispatching", dispatch_started_utc=utc())
                if action == "LB":
                    windows.click_capture_point(hwnd, *anchor[:4], stopped)
                else:
                    windows.apply_action(hwnd, 0, 0, 0, proposal["slices"], stopped)
                rec.update(dispatch_status="dispatched", sent=True, dispatch_finished_utc=utc())
            checked_wait(settle)
            # A stationary UI can transiently repeat a frame; capture() rejects those frames.
            after_deadline = time.monotonic() + 1.25
            while True:
                check()
                try:
                    after = windows.capture(hwnd)
                    break
                except RuntimeError as ex:
                    if "Frame did not update" not in str(ex) or time.monotonic() >= after_deadline:
                        raise
                    checked_wait(.1)
            after_info = picture(after)
            rec.observe(after)
            rec.update(after_info=after_info, after_path=str(rec.root / rec.step["after"]),
                       frames_changed=before["sha256"] != after_info["sha256"], observed_after_utc=utc())
            return rec.root
        except Exception as ex:
            if rec.step:
                rec.interrupt(str(ex))
                rec.update(error=str(ex))
            StepRecorder.write_json(rec.root / "error.json", {
                "scene": scene, "event": event, "action": action, "error": str(ex), "utc": utc()})
            raise RuntimeError(f"{ex} Record location: {rec.root}") from ex


def gui():
    import queue
    import threading
    import tkinter as tk
    from tkinter import ttk
    root = tk.Tk()
    root.title("Lumine 2 · Single-step demonstration")
    panel = ttk.Frame(root, padding=16)
    panel.pack(fill="both", expand=True)
    panel.columnconfigure(1, weight=1)
    stamp = datetime.now().strftime("game-%Y%m%d-%H%M%S")
    default_goal = "Observe the current scene and quest hints"
    scene, event, goal, action = [tk.StringVar(value=v) for v in ("", stamp, default_goal, "WAIT")]
    status = tk.StringVar(value="Check the game frame first.Execute only the selected action once, F8 Cancel.")
    for row, (name, variable) in enumerate((("Event", event), ("Scene", scene), ("Objective", goal))):
        ttk.Label(panel, text=name).grid(row=row, column=0, sticky="w", padx=(0, 10), pady=5)
        ttk.Entry(panel, textvariable=variable, width=55).grid(row=row, column=1, sticky="ew")
    ttk.Label(panel, text="Action").grid(row=3, column=0, sticky="w", pady=5)
    ttk.Combobox(panel, textvariable=action, values=ACTIONS, state="readonly").grid(row=3, column=1, sticky="ew")
    ttk.Label(panel, text="WAIT Observe only; LB Main quest text only.Use the store, trade or chat interfaces WAIT.",
              wraplength=460).grid(row=4, columnspan=2, sticky="w", pady=7)
    ttk.Label(panel, textvariable=status, wraplength=460).grid(row=6, columnspan=2, sticky="w", pady=7)
    results = queue.Queue()
    cancelled = threading.Event()
    state = {"busy": False}

    def start():
        if state["busy"]:
            return
        current = (scene.get().strip() or datetime.now().strftime("frame-%Y%m%d-%H%M%S"),
                   action.get(), event.get().strip(), goal.get().strip())
        if not current[2] or not current[3]:
            status.set("Enter an event and objective.")
            return
        state["busy"] = True
        cancelled.clear()
        button.configure(state="disabled")
        root.iconify()

        def work():
            try:
                path = one(*current, focus=True, cancelled=cancelled.is_set)
                results.put(f"Captured {current[1]}, Waiting for verification.Recorded at {path}")
            except Exception as ex:
                results.put(str(ex))
        threading.Thread(target=work, daemon=False).start()

    def poll():
        try:
            detail = results.get_nowait()
        except queue.Empty:
            pass
        else:
            state["busy"] = False
            button.configure(state="normal")
            status.set(detail)
            root.deiconify()
        root.after(150, poll)

    def close():
        cancelled.set()
        root.destroy()
    button = ttk.Button(panel, text="Capture this step in the game", command=start)
    button.grid(row=5, column=1, sticky="e", pady=6)
    root.protocol("WM_DELETE_WINDOW", close)
    root.after(150, poll)
    root.mainloop()


def main():
    if sys.argv[1:] == ["--gui"]:
        gui()
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene", help="Name of the current frame")
    parser.add_argument("action", choices=ACTIONS, help="Explicit single action; LB Click only a recognized main quest objective")
    parser.add_argument("--event", help="Identifier for the full event; Reuse this ID for consecutive demonstrations")
    parser.add_argument("--goal", required=True, help="Describe the observable goal of this demonstration")
    parser.add_argument("--before-note", default="", help="Initial state observed by the operator")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--focus", action="store_true", help="Only try to focus an existing Sword of Justice window")
    parser.add_argument("--wait", type=float, default=10.)
    parser.add_argument("--settle", type=float, default=.8)
    args = parser.parse_args()
    try:
        path = one(args.scene, args.action, args.event or args.scene, args.goal, args.root,
                   args.focus, args.settle, args.wait, args.before_note, progress=lambda s: print(s, flush=True))
    except (OSError, ValueError, RuntimeError) as ex:
        parser.exit(1, str(ex) + "\n")
    print(json.dumps({"record": str(path / "steps" / "000001.json"), "status": "unreviewed"},
                     ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
