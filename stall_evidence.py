"""Keep a small local record of repeatedly blocked Nishuihan quest decisions."""
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import uuid
from datetime import datetime

from activity import ActionTrace, now_iso


ROOT = Path(__file__).resolve().parent
DIRECTORY = ROOT / "logs" / "stall-evidence"
BLOCK_REASON = "Main quest heading and objective not matched"
REPEATED_TARGET = "Current objective already clicked, Waiting for quest change"
CAPTURE_REASONS = frozenset((BLOCK_REASON, REPEATED_TARGET))
RECORD_NAME = re.compile(r"[0-9a-f]{32}-step-\d{1,10}\.json")
MAX_PER_SESSION = 2
MAX_ON_DISK = 8


def write_atomic(path, data):
    temp = path.with_suffix(path.suffix + ".tmp")
    try:
        temp.write_bytes(data)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def latest(directory=None):
    directory = directory or DIRECTORY
    try:
        record = json.loads((directory / "latest.json").read_text(encoding="utf-8"))
        if (record.get("gameId") != "nishuihan" or not RECORD_NAME.fullmatch(record["file"])
                or record.get("path") != "logs/stall-evidence/" + Path(record["file"]).with_suffix(".png").name
                or not (directory / record["file"]).with_suffix(".png").is_file()):
            return None
        datetime.fromisoformat(record["capturedAt"])
        return record
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


class StallEvidence:
    def __init__(self, directory=None, *, continuous=False):
        self.directory = directory or DIRECTORY
        self.session = uuid.uuid4().hex
        self.trace = ActionTrace()
        self.attempted = set()
        self.intake = None
        if continuous:
            from training.learning_supervisor import ContinuousIntake
            self.intake = ContinuousIntake(self.session)

    def observe(self, image, capture_time, message):
        self.trace.record(capture_time, message)
        trace = self.trace.data
        if self.intake is not None:
            try:
                self.intake.observe(image, capture_time, message, trace)
            except (sqlite3.Error, KeyError, TypeError, ValueError) as exc:
                raise OSError(f"Failed to write continuous learning record · {exc}") from exc
        reason = trace.get("blockCause")
        if (len(self.attempted) >= MAX_PER_SESSION or reason not in CAPTURE_REASONS
                or not trace.get("blocked") or trace["blockCount"] < 3):
            return None
        since = trace["blockSince"]
        episode = (reason, since)
        elapsed = (datetime.fromisoformat(capture_time) - datetime.fromisoformat(since)).total_seconds()
        if elapsed < 30 or episode in self.attempted:
            return None
        self.attempted.add(episode)
        self.directory.mkdir(parents=True, exist_ok=True)
        previous = sorted((p for p in self.directory.glob("*.json") if RECORD_NAME.fullmatch(p.name)),
                          key=lambda p: p.stat().st_mtime_ns)
        for old in previous[:max(0, len(previous)-MAX_ON_DISK+1)]:
            old.with_suffix(".png").unlink(missing_ok=True)
            old.unlink()
        path = self.directory / f"{self.session}-step-{trace['step']}.json"
        relative = "logs/stall-evidence/" + path.with_suffix(".png").name
        record = {"gameId": "nishuihan", "session": self.session, "step": trace["step"],
                  "capturedAt": capture_time, "savedAt": now_iso(), "reason": reason,
                  "decision": "LB", "blockSince": since, "elapsedSeconds": int(elapsed),
                  "lastActionAt": trace.get("lastActionAt"),
                  "blockedAttempts": trace["blockCount"], "sha256": hashlib.sha256(image).hexdigest(),
                  "path": relative, "file": path.name}
        payload = json.dumps(record, ensure_ascii=False, indent=2).encode("utf-8")
        write_atomic(path.with_suffix(".png"), image)
        try:
            write_atomic(path, payload)
        except OSError:
            path.with_suffix(".png").unlink(missing_ok=True)
            raise
        write_atomic(self.directory / "latest.json", payload)
        return record
