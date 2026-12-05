"""Retain distinct game stalls and the observed effects of actual actions for review."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import threading
from datetime import datetime

from .quest_anchor import frame_rows, is_quest_dialogue, locate_quest
from .quest_rewards import locate_quest_reward
from .reading_panel import locate_reading_dismiss
from .pixel_identity import checked_pixels, rgb_digest


HERE = Path(__file__).resolve().parent
STALL_REASONS = {"Main quest heading and objective not matched", "Current objective already clicked, Waiting for quest change", "Model abstained, Defer interaction"}
ACTION = re.compile(r"^Step (\d+) · [\d.]+ s · (Clicked \[\d+, \d+\]|Pressed F) ·")
OLD_RECORD = re.compile(r"[0-9a-f]{32}-step-\d+\.json")
ACTION_HISTORY_LIMIT = 1024
TRANSITIONS = {
    "letter": ("Dismiss single-page letter", "Single-page letter dismissed, Main quest or dialogue visible in two consecutive frames"),
    "reward": ("Continue after reward", "Quest reward dismissed, Quest recap visible in two consecutive frames"),
    "recap": ("Close quest recap", "Quest recap closed, Main quest world visible in two consecutive frames"),
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp = Path(tmp.name)
        try:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        except BaseException:
            tmp.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def archive_action(session, stamp, message, root=None):
    """Keep confirmed game inputs beyond the UI's short event window, across restarts."""
    matched = ACTION.match(message)
    if not matched or not re.fullmatch(r"[a-f0-9]{32}", session or ""):
        return
    date = datetime.fromisoformat(stamp)
    if date.tzinfo is None:
        raise ValueError("Action timestamp lacks a timezone.")
    root = Path(root) if root is not None else HERE/"continuous"
    path = root/"actions.jsonl"
    step = int(matched[1])
    item = {"gameId":"nishuihan","session":session,"time":stamp,"step":step,
            "key":"F" if matched[2]=="Pressed F" else "LB","message":message}
    db = CaseStore(root).connect()
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            rows = [json.loads(line) for line in path.read_bytes().splitlines()] if path.is_file() else []
            if any((entry["session"],entry["step"]) == (session,step) for entry in rows):
                return
            rows.append(item)
            rows.sort(key=lambda entry:datetime.fromisoformat(entry["time"]))
            data = "".join(json.dumps(row,ensure_ascii=False)+"\n" for row in rows[-ACTION_HISTORY_LIMIT:])
            atomic_write(path,data.encode("utf-8"))
    finally:
        db.close()


def signature(image):
    decoded = frame_rows(image, 720)
    if decoded is None:
        return None
    width, height, rows = decoded
    # Sample both the full view and the quest panel. The panel distinguishes
    # adjacent objectives reached with almost the same camera position.
    result = bytearray()
    for left, top, right, bottom, cols, bands in ((0, 0, 1280, 720, 30, 16), (67, 130, 350, 245, 40, 12)):
        for v in range(bands):
            y = int((top + (v + .5) * (bottom - top) / bands) * height / 720)
            for u in range(cols):
                x = int((left + (u + .5) * (right - left) / cols) * width / 1280)
                points = [rows[y+dy][(x+dx)*3:(x+dx+1)*3] for dx,dy in ((-1,0),(1,0),(0,1),(0,-1))]
                result.append(sum((p[0]+2*p[1]+p[2]) for p in points)//16)
    return bytes(result)


def matches(a, b):
    if len(a) != len(b) or not a:
        return False
    for left,right in ((0,480),(480,960)):
        deltas = [abs(x-y) for x,y in zip(a[left:right],b[left:right])]
        if sum(deltas) > len(deltas)*8 or sum(d>22 for d in deltas) > len(deltas)*.10:
            return False
    return True


def transition_click(tag, image, message):
    action = ACTION.match(message)
    if not action or " · "+TRANSITIONS[tag][0]+" · " not in message:
        return False
    hit = locate_reading_dismiss(image) if tag=="letter" else locate_quest_reward(image)
    if not hit or (tag!="letter" and hit[4] != "quest-reward:"+("items" if tag=="reward" else "recap")):
        return False
    return action[2] == f"Clicked [{hit[0]}, {hit[1]}]"


def transition_outcome(tag, image):
    if tag=="reward":
        hit = locate_quest_reward(image)
        return "recap" if hit and hit[4]=="quest-reward:recap" else None
    if locate_reading_dismiss(image) or locate_quest_reward(image):
        return None
    if locate_quest(image):
        return "world"
    return "dialogue" if tag=="letter" and is_quest_dialogue(image) else None


def validate_transition(row, base):
    """Recheck saved pixels, the actual dispatched click, and the uninterrupted subsequent steps."""
    from .reviewed_runs import contained
    tag = row.get("transition")
    if (tag not in TRANSITIONS or row.get("key") != "LB" or row.get("reviewed_by")!="verified_transition"
            or row.get("evidence_type")!="verified_screen_transition" or len(row.get("evidence",[])) != 2):
        raise ValueError("Unknown automatic review rule.")
    before = contained(base,row["image"],base).read_bytes()
    after = contained(base,row["after"],base).read_bytes()
    first = contained(base,row["evidence"][1],base).read_bytes()
    receipt = json.loads(contained(base,row["evidence"][0],base).read_bytes())
    steps = receipt.get("steps",[])
    if (not 3 <= len(steps) <= 14 or receipt.get("rule") != tag or not receipt.get("session")
            or digest(before) != row["sha256"] or digest(after) != row["after_sha256"]
            or digest(first) != receipt.get("first_sha256") or row["sha256"] != receipt.get("sha256")
            or row["after_sha256"] != receipt.get("after_sha256") or before in (after,first) or first == after
            or not transition_click(tag,before,steps[0]["message"])):
        raise ValueError("Action, Coordinates or before/after frames failed verification.")
    for i, step in enumerate(steps):
        match = re.match(r"^Step (\d+) · [\d.]+ s · (.+)$", step["message"])
        if (not match or int(match[1]) != step["step"] or step["step"] != steps[0]["step"]+i
                or (i and not match[2].startswith("Waiting ·"))):
            raise ValueError("Other input or nonconsecutive steps before transition confirmation.")
    times = [datetime.fromisoformat(s["time"]).timestamp() for s in steps]
    if any(b<=a for a,b in zip(times,times[1:])) or not 0 < times[-1]-times[0] <= 15:
        raise ValueError("Transition confirmation timed out.")
    if len({rgb_digest(frame) for frame in (before, first, after)}) != 3:
        raise ValueError('The transition evidence repeats screenshot pixels')
    target = transition_outcome(tag,first)
    if not target or transition_outcome(tag,after) != target:
        raise ValueError("Two consecutive verifiable target frames are required.")


class CaseStore:
    def __init__(self, root):
        self.root = Path(root)
        self.db = self.root / "cases.sqlite3"

    def connect(self):
        self.root.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.db, timeout=4)
        db.execute("CREATE TABLE IF NOT EXISTS cases (id TEXT PRIMARY KEY, reason TEXT NOT NULL, "
                   "fingerprint BLOB NOT NULL, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS attempts (id TEXT PRIMARY KEY, case_id TEXT NOT NULL, "
                   "key TEXT NOT NULL, fingerprint BLOB NOT NULL)")
        return db

    def record(self, image, fp, meta):
        db = self.connect()
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                reason, stamp = meta["reason"], meta["capturedAt"]
                for case_id, other in db.execute("SELECT id,fingerprint FROM cases WHERE reason=?", (reason,)):
                    if matches(fp, other):
                        db.execute("UPDATE cases SET last_seen=max(last_seen,?) WHERE id=?", (stamp,case_id))
                        return case_id
                sha = digest(image)
                case_id = digest((reason+" "+sha).encode())[:24]
                folder = self.root/"cases"/case_id
                atomic_write(folder/"before.png", image)
                atomic_write(folder/"case.json", encode({**meta, "sha256":sha, "verified":False}))
                db.execute("INSERT INTO cases VALUES (?,?,?,?,?)", (case_id, reason, fp, stamp, stamp))
                return case_id
        finally:
            db.close()

    def attempt(self, case_id, before, after, event):
        fp = signature(after)
        if fp is None or before == after:
            return
        db = self.connect()
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                for other, in db.execute("SELECT fingerprint FROM attempts WHERE case_id=? AND key=?", (case_id,event["key"])):
                    if matches(fp, other):
                        return
                before_sha, after_sha = digest(before), digest(after)
                attempt_id = digest((case_id+before_sha+after_sha+event["key"]).encode())[:24]
                folder = self.root/"cases"/case_id/"attempts"/attempt_id
                atomic_write(folder/"before.png",before)
                atomic_write(folder/"after.png",after)
                atomic_write(folder/"event.json",encode({**event,"sha256":before_sha,"after_sha256":after_sha,
                                                       "case":case_id, "verified":False}))
                db.execute("INSERT INTO attempts VALUES(?,?,?,?)", (attempt_id,case_id,event["key"],fp))
        finally:
            db.close()

    def summary(self):
        file = self.root/"reviewed.jsonl"
        reviewed = sum(1 for line in file.read_bytes().splitlines() if line.strip()) if file.is_file() else 0
        if not self.db.is_file():
            return {"cases":0,"attempts":0,"reviewed":reviewed}
        db = self.connect()
        try:
            totals = {name:db.execute("SELECT count(*) FROM "+name).fetchone()[0] for name in ("cases","attempts")}
            totals["reviewed"] = reviewed
            return totals
        finally:
            db.close()

    def review(self, case_id, attempt_id, *, scene, phase, verification, reviewer, split="train"):
        if (not all(re.fullmatch("[a-f0-9]{24}", v) for v in (case_id,attempt_id))
                or not all(isinstance(v,str) and v.strip() for v in (scene,phase,verification))
                or reviewer not in ("operator","assistant") or split not in ("train","test")):
            raise ValueError("Provide a valid ID, Scene, Phase, Reviewer and observable action outcome.")
        folder = self.root/"cases"/case_id/"attempts"/attempt_id
        meta = json.loads((folder/"event.json").read_text(encoding="utf-8"))
        if (meta["case"] != case_id or meta["key"] not in ("LB","F") or not ACTION.match(meta["message"])
                or digest((folder/"before.png").read_bytes()) != meta["sha256"]
                or digest((folder/"after.png").read_bytes()) != meta["after_sha256"]):
            raise ValueError("Action or before/after frame verification failed.")
        rel = folder.relative_to(self.root).as_posix()
        row = {"image":rel+"/before.png","after":rel+"/after.png","sha256":meta["sha256"],
               "after_sha256":meta["after_sha256"],"scene":scene,"phase":phase,"key":meta["key"],
               "split":split,"cohort":"fit" if split=="train" else "held_out", "forbidden":[],
               "source":rel+"/event.json","evidence":[rel+"/event.json"],"reviewed_by":reviewer,
               "verified":True,"verification":verification,"case":case_id,"evidence_type":"reviewed_live_gameplay"}
        self.submit(row)

    def submit(self,row):
        from .reviewed_runs import baseline_source, contained, latest_baseline, lines
        manifest = self.root/"reviewed.jsonl"
        def pixels(record, directory, boundary, field):
            return checked_pixels(contained(directory,record[field],boundary),
                                  record['sha256' if field=='image' else 'after_sha256'])
        before, after = (pixels(row,self.root,self.root,field) for field in ('image','after'))
        if before==after:
            raise ValueError('Outcome repeats the original screenshot pixels')

        def duplicate(prior, directory, boundary, has_outcome):
            first = pixels(prior,directory,boundary,'image')
            if prior['split'] != row['split']:
                if (row['scene']==prior['scene'] or first in (before,after)
                        or has_outcome and pixels(prior,directory,boundary,'after') in (before,after)):
                    raise ValueError('Overlapping episode or pixels across training and test')
            if first==before:
                if (prior['key'],prior['split'],prior['scene']) != (row['key'],row['split'],row['scene']):
                    raise ValueError('Conflicting labels for the same screenshot pixels')
                return True
            return False
        # Compare to the frozen baseline only on review, outside the per-frame capture path.
        baseline = baseline_source(self.root.parent)
        if baseline is not None:
            published,_ = latest_baseline(self.root.parent,baseline)
            if any(duplicate(r,published.parent,self.root.parent,False) for r in lines(published)):
                return
        db = self.connect()
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                payload = manifest.read_bytes() if manifest.exists() else b""
                for line in payload.decode("utf-8-sig").splitlines():
                    prior = json.loads(line)
                    if row.get("transition") and prior.get("transition")==row["transition"]:
                        return
                    if duplicate(prior,self.root,self.root,True):
                        return
                sep = b"\n" if payload and not payload.endswith(b"\n") else b""
                atomic_write(manifest, payload+sep+(json.dumps(row,ensure_ascii=False)+"\n").encode("utf-8"))
        finally:
            db.close()


class ConfirmedTransitions:
    """Auto-review a small set of specific and independently observable screen changes."""
    def __init__(self, store, session):
        self.store, self.session = store,session
        self.pending = None
        self.done = set()

    def observe(self,image,stamp,message,step):
        event = {"message":message,"step":step,"time":stamp}
        action = ACTION.match(message)
        if action:
            self.pending = None
            for tag,(label,_) in TRANSITIONS.items():
                if tag in self.done or " · "+label+" · " not in message:
                    continue
                if transition_click(tag,image,message):
                    self.pending = {"tag":tag,"before":image,"steps":[event],"first":None,"target":None}
                    break
            return
        p = self.pending
        if p is None:
            return
        steps = p["steps"]
        elapsed = (datetime.fromisoformat(stamp)-datetime.fromisoformat(steps[0]["time"])).total_seconds()
        if (" · Waiting · " not in message or step != steps[-1]["step"]+1 or not 0<=elapsed<=15 or len(steps)>=14):
            self.pending = None
            return
        steps.append(event)
        tag = p["tag"]
        target = transition_outcome(tag,image)
        if not target or p["first"] is None or p["target"] != target:
            p["first"] = image if target else None
            p["target"] = target
            return
        if p["first"] == image or rgb_digest(p["first"]) == rgb_digest(image):
            return
        self.pending = None
        folder = self.store.root/"auto"/tag
        receipt_file = folder/"transition.json"
        if not receipt_file.is_file():
            before_sha,after_sha = digest(p["before"]),digest(image)
            receipt = {"rule":tag,"session":self.session,"steps":steps,"sha256":before_sha,
                       "after_sha256":after_sha,"first_sha256":digest(p["first"])}
            atomic_write(folder/"before.png",p["before"])
            atomic_write(folder/"first-after.png",p["first"])
            atomic_write(folder/"after.png",image)
            atomic_write(receipt_file,encode(receipt))
        self.restore(tag)
        self.done.add(tag)

    def restore(self, tag):
        receipt = json.loads((self.store.root/"auto"/tag/"transition.json").read_bytes())
        rel = "auto/"+tag+"/"
        row = {"image":rel+"before.png","after":rel+"after.png","key":"LB","split":"train","cohort":"fit",
               "scene":"confirmed_"+tag+"_transition","phase":tag,"forbidden":[],
               "sha256":receipt["sha256"],"after_sha256":receipt["after_sha256"],
               "source":rel+"transition.json","evidence":[rel+"transition.json",rel+"first-after.png"],
               "reviewed_by":"verified_transition","evidence_type":"verified_screen_transition",
               "transition":tag,"verified":True,"verification":TRANSITIONS[tag][1]}
        validate_transition(row,self.store.root)
        self.store.submit(row)


class ContinuousIntake:
    def __init__(self, session, root=None):
        self.session = session
        self.store = CaseStore(root or HERE/"continuous")
        self.transitions = ConfirmedTransitions(self.store,session)
        self.reason = self.last_fp = self.open_case = self.pending = None
        self.last_time = self.since = self.next_check = self.expires = 0.
        self.last_step = None

    def observe(self, image, stamp, message, trace):
        if not stamp or not trace.get("step"):
            return
        now = datetime.fromisoformat(stamp).timestamp()
        step = trace["step"]
        if self.last_step is not None and (step != self.last_step+1 or not 0 <= now-self.last_time <= 20):
            self.reason = self.last_fp = self.pending = self.open_case = None
            self.transitions.pending = None
        self.last_step, self.last_time = step, now
        self.transitions.observe(image,stamp,message,step)
        if self.pending:
            before, prior, case_id = self.pending
            self.pending = None
            self.store.attempt(case_id,before,image,{**prior,"after_at":stamp,"after_step":step})
        if now > self.expires:
            self.open_case = None
        act = ACTION.match(message)
        if self.open_case and act:
            event = {"message":message,"key":"LB" if act[2].startswith("Clicked") else "F",
                     "step":step,"time":stamp,"session":self.session}
            self.pending = image, event, self.open_case
            self.open_case = None
        reason = trace["detail"]
        if trace["kind"] == "waiting" and reason == "Model chose to wait" and self.reason and trace.get("blockCause") == self.reason:
            reason = self.reason
        if trace["kind"] != "waiting" or reason not in STALL_REASONS:
            self.reason = self.last_fp = None
            return
        if reason != self.reason:
            self.reason, self.since, self.next_check, self.last_fp = reason,now,now+30,None
        if now < self.next_check:
            return
        fp = signature(image)
        self.next_check = now+8
        if fp and self.last_fp and matches(fp,self.last_fp):
            self.open_case = self.store.record(image,fp,{"gameId":"nishuihan","session":self.session,
                 "step":step,"capturedAt":stamp,"reason":reason,"message":message,"elapsedSeconds":int(now-self.since)})
            self.expires = now+65
            self.next_check = now+40
        self.last_fp = fp


class LearningSupervisor:
    def __init__(self, training=HERE):
        from .reviewed_runs import ReviewedRuns
        self.training = Path(training)
        self.store = CaseStore(self.training/"continuous")
        self.runs = ReviewedRuns(self.training)
        self.stopped = threading.Event()
        self.status = {"enabled":True,"cases":0,"attempts":0, "state":"starting"}
        self.thread = threading.Thread(target=self.loop,name="lumine-learning-supervisor",daemon=True)
        self.thread.start()

    def loop(self):
        imported = set()
        recovered = set()
        while not self.stopped.is_set():
            try:
                # Reconcile evidence from an interrupted service or a previous installation.
                for saved in (self.training.parent/"logs"/"stall-evidence").glob("*.json"):
                    if saved.name in imported or not OLD_RECORD.fullmatch(saved.name):
                        continue
                    try:
                        record = json.loads(saved.read_text(encoding="utf-8"))
                        image = saved.with_suffix(".png").read_bytes()
                        if record["gameId"] == "nishuihan" and digest(image) == record["sha256"]:
                            fp = signature(image)
                            if fp:
                                self.store.record(image,fp,record)
                    except (FileNotFoundError,KeyError,ValueError):
                        pass
                    imported.add(saved.name)
                for tag in TRANSITIONS:
                    if tag not in recovered and (self.store.root/"auto"/tag/"transition.json").is_file():
                        ConfirmedTransitions(self.store,"").restore(tag)
                        recovered.add(tag)
                self.runs.tick()
                self.status = {"enabled":True,"state":"watching",**self.store.summary(), "training":self.runs.snapshot()}
            except Exception as exc:
                self.status = {**self.status,"state":"error","error":str(exc)}
            self.stopped.wait(5)

    def close(self):
        self.stopped.set()
        self.thread.join(timeout=7)
        self.runs.close()


def main():
    parser = argparse.ArgumentParser(description="View continuous learning queue, or review a demonstration with before/after evidence.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status")
    review = sub.add_parser("review")
    review.add_argument("case")
    review.add_argument("attempt")
    for arg in ("scene","phase","verification"):
        review.add_argument("--"+arg,required=True)
    review.add_argument("--reviewed-by", choices=("operator","assistant"), required=True)
    review.add_argument("--split", choices=("train","test"), default="train")
    args = parser.parse_args()
    store = CaseStore(HERE/"continuous")
    if args.command == "review":
        store.review(args.case,args.attempt,scene=args.scene,phase=args.phase,verification=args.verification,
                     reviewer=args.reviewed_by,split=args.split)
    print(json.dumps(store.summary(),ensure_ascii=False))


if __name__ == "__main__":
    main()
