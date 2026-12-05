"""Summarize actual controller reports without inspecting or sending game inputs."""
import re
from datetime import datetime


STEP_RE = re.compile(r"^Step (\d+) · ([\d.]+) s · (.*)$")
NO_INPUT = re.compile(r"(?:Execute|Suggested)\s+Mouse \(0,\s*0\)\s+Wheel 0\s+[—|\s]+")
TRACE_HEADER = "Session activity　"


def now_iso():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def age(stamp, now):
    if stamp is None:
        return None
    return max(0, int(now - datetime.fromisoformat(stamp).timestamp()))


class ActionTrace:
    def __init__(self):
        self.data = {}

    def record(self, stamp, message):
        match = STEP_RE.match(message)
        if not match:
            return
        step, action = int(match[1]), match[3]
        previous = self.data
        reason = action.rsplit(" · ", 1)[-1]
        waiting = action.startswith("Waiting") or bool(NO_INPUT.fullmatch(action))
        actual = not waiting and action.startswith(("Clicked ", "Pressed ", "Execute"))
        kind = "waiting" if waiting else "action" if actual else "suggestion"
        blocked = waiting and (
            reason.startswith(("Current objective already clicked", "Pressed F Enter Maritime Trade Office", "Model abstained", "On recheck"))
            or (reason.startswith("Main quest not matched") and ("Model LB" in action or "· LB ·" in action)))
        # A requested WAIT or an unchanged/inactive general action gives no evidence of a blockage.
        cause = reason if waiting else kind
        same = (previous.get("step") == step-1 and previous.get("cause") == cause
                and previous.get("blocked") == blocked)
        block_count = 0
        block_cause = block_since = last_block = None
        old_cause = previous.get("blockCause")
        contiguous = previous.get("step") == step-1
        neutral_model_wait = waiting and reason == "Model chose to wait"
        if contiguous and old_cause and waiting and (old_cause == reason or neutral_model_wait):
            gap = (datetime.fromisoformat(stamp) - datetime.fromisoformat(previous["lastBlockAt"])).total_seconds()
            if (previous.get("blocked") and blocked) or 0 <= gap <= 8:
                block_cause, block_since = old_cause, previous["blockSince"]
                block_count, last_block = previous["blockCount"], previous["lastBlockAt"]
        if blocked:
            block_cause, block_since = reason, block_since or stamp
            block_count, last_block = block_count + 1, stamp
        self.data = {"step": step, "stepAt": stamp, "kind": kind, "cause": cause,
                     "blocked": blocked, "count": previous["count"]+1 if same else 1,
                     "since": previous["since"] if same else stamp,
                     "blockCause": block_cause, "blockSince": block_since,
                     "blockCount": block_count, "lastBlockAt": last_block,
                     "lastActionAt": stamp if actual else previous.get("lastActionAt"),
                     "detail": reason if waiting and not NO_INPUT.fullmatch(action) else action}


def indicator(game_id, mode, phase, phase_at=None, trace=None, *, now=None):
    now = datetime.now().timestamp() if now is None else now
    trace = trace or {}
    elapsed = age(phase_at, now)
    stages = {
        "idle": ("idle", "Not running", "No game session recorded."),
        "waiting_game": ("waiting_game", "Waiting for game window", "Enter the game through its launcher."),
        "waiting_foreground": ("waiting_foreground", "Waiting for game foreground", "Return to the game, Press F8 or cancel waiting in the console."),
        "background_wait": ("background_wait", "Background standby · Return to resume", "Session preserved.Return to the game to recheck the frame and resume."),
        "background_observing": ("background_observing", "Observing in background", "Reading game window frame."),
        "background_playing": ("background_playing", "Guiding in background", "Executing verified background inputs from current game frames."),
        "starting": ("loading", "Connecting model", "Waiting for first inference result."),
        "stopping": ("stopping", "Stopping", "Stop requested, Releasing game session."),
        "unknown": ("waiting", "Waiting for session report", "External controller detected, No verified session events received."),
    }
    if phase in stages:
        kind, label, detail = stages[phase]
        if phase in ("background_observing", "background_playing") and trace.get("step"):
            detail = f"Step {trace['step']} · {trace['detail']}"
    elif not trace:
        kind, label, detail = stages["unknown"]
    else:
        seconds_since_step = age(trace["stepAt"], now)
        elapsed = age(trace["since"], now)
        detail = f"Step {trace['step']} · {trace['detail']}"
        if seconds_since_step >= 30:
            kind, label = "waiting", "Waiting for inference report"
            detail = f"Already  {seconds_since_step}  seconds without a new inference event."
            elapsed = seconds_since_step
        elif mode == "observe":
            kind, label = "observing", "Observing"
            elapsed = age(phase_at, now)
        elif trace["kind"] == "waiting":
            span = (age(trace["blockSince"], datetime.fromisoformat(trace["lastBlockAt"]).timestamp())
                    if trace.get("blockCount") else 0)
            if trace["detail"] == "Cutscene playing":
                kind, label = "dialogue", "Playing · Cutscene"
            elif trace["detail"].startswith("Choose a story route"):
                kind, label = "waiting", "Waiting for your story route choice"
            elif trace["detail"] == "Checking story route options":
                kind, label = "waiting", "Playing · Selecting route"
            elif trace["detail"] == "Story route selected, Waiting for story branch":
                kind, label = "waiting", "Route selected · Waiting for cutscene"
            elif trace.get("blockCount", 0) >= 3 and span >= 30:
                kind, label = "stalled", "Quest may be stalled"
                elapsed = age(trace["blockSince"], now)
                detail = f"During this interval, {trace['blockCount']}  attempts blocked for the same reason: {trace['blockCause']}."
            else:
                kind, label = "waiting", "Playing · Waiting for frame"
        elif trace["kind"] == "action" and mode == "auto":
            kind, label = "playing", "Playing"
        else:
            kind, label = "waiting", "Waiting for game action"
    return {"kind": kind, "label": label, "detail": detail,
            "gameId": game_id, "elapsedSeconds": elapsed, "lastActionAt": trace.get("lastActionAt")}
