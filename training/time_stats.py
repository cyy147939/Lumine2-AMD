"""Persist active training and gameplay intervals and display per-game elapsed time."""
import argparse
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import sys
import threading
import time
import uuid


ROOT = Path(__file__).resolve().parents[1]
KINDS = ('supervised', 'guided')
HEARTBEAT = 2.0
# A sleeping or suspended computer cannot confirm work during the missing interval.
MAX_GAP = 12.0
SCHEMA = '''CREATE TABLE IF NOT EXISTS spans (
    session TEXT NOT NULL, segment INTEGER NOT NULL, game TEXT NOT NULL,
    kind TEXT NOT NULL, started REAL NOT NULL, through REAL NOT NULL,
    heartbeat REAL NOT NULL, active INTEGER NOT NULL,
    PRIMARY KEY(session, segment))'''


def database_path():
    return Path(os.environ.get('LUMINE_TIME_DB') or ROOT / 'data' / 'activity-time.sqlite3')


def _connect():
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=3)
    try:
        db.execute(SCHEMA)
    except BaseException:
        db.close()
        raise
    return db


def _save(values):
    with closing(_connect()) as db, db:
        db.execute('''INSERT INTO spans VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(session,segment) DO UPDATE SET through=excluded.through,
            heartbeat=excluded.heartbeat, active=excluded.active''', values)


class ActivityTimer:
    """Use one context per run. A paused run earns no time until set_active(True)."""
    def __init__(self, kind, game_id, *, initially_active=True, enabled=True):
        if kind not in KINDS or not game_id:
            raise ValueError('Expected a known activity and a game ID')
        self.kind, self.game_id = kind, game_id
        self.initially_active, self.enabled = initially_active, enabled
        self.session = uuid.uuid4().hex
        self.segment = 0
        self.started = self.first_tick = self.last_tick = None
        self.lock = threading.Lock()
        self.finished = threading.Event()
        self.worker = None
        self.warned = False

    def __enter__(self):
        if self.enabled:
            self.set_active(self.initially_active)
            self.worker = threading.Thread(target=self._heartbeat, daemon=True, name='Lumine activity timer')
            self.worker.start()
        return self

    def _heartbeat(self):
        while not self.finished.wait(HEARTBEAT):
            self.checkpoint()

    def _record(self, tick, active):
        through = self.started + max(0., tick - self.first_tick)
        try:
            _save((self.session, self.segment, self.game_id, self.kind, self.started,
                   through, time.time(), int(active)))
        except (OSError, sqlite3.Error) as exc:
            if not self.warned and sys.stderr is not None:
                print(f'Failed to write duration record: {exc}', file=sys.stderr, flush=True)
            self.warned = True

    def _begin(self, tick):
        self.segment += 1
        self.started = time.time()
        self.first_tick = self.last_tick = tick
        self._record(tick, True)

    def _advance(self, tick, active):
        if tick - self.last_tick > MAX_GAP:
            self._record(self.last_tick, False)
            self.started = None
            if active:
                self._begin(tick)
        else:
            self._record(tick, active)
            self.last_tick = tick
            if not active:
                self.started = None

    def set_active(self, active):
        if not self.enabled:
            return
        with self.lock:
            if self.finished.is_set():
                return
            tick = time.monotonic()
            if active and self.started is None:
                self._begin(tick)
            elif not active and self.started is not None:
                self._advance(tick, False)

    def checkpoint(self):
        if not self.enabled:
            return
        with self.lock:
            tick = time.monotonic()
            if self.started is not None and not self.finished.is_set() and tick-self.last_tick >= HEARTBEAT:
                self._advance(tick, True)

    def close(self):
        if not self.enabled:
            return
        with self.lock:
            self.finished.set()
            if self.started is not None:
                self._advance(time.monotonic(), False)
        if self.worker is not None:
            self.worker.join()

    def __exit__(self, *_):
        self.close()


def import_guided_interval(game_id, source_id, start_timestamp, end_timestamp):
    """Import an evidenced historical interval, idempotent by source and boundaries."""
    start, end = float(start_timestamp), float(end_timestamp)
    if not source_id or not game_id or not (0 < start <= end <= time.time()+5):
        raise ValueError('Invalid verified historical interval')
    key = f'archive:{game_id}:{source_id}'
    _save((key, round(start*1000), game_id, 'guided', start, end, end, 0))


def _covered(intervals):
    total = 0.
    through = 0.
    for start, end in sorted(intervals):
        total += max(0., end-max(start, through))
        through = max(through, end)
    return total


def duration_snapshot(game_id='nishuihan'):
    rows = []
    if database_path().is_file():
        with closing(_connect()) as db:
            rows = db.execute('SELECT session,kind,started,through,heartbeat,active FROM spans WHERE game=?',
                              (game_id,)).fetchall()
    now = time.time()
    result = {}
    for kind in KINDS:
        spans = [r for r in rows if r[1] == kind]
        active = {r[0] for r in spans if r[5] and -1 <= now-r[4] <= MAX_GAP}
        result[kind+'Seconds'] = round(_covered((r[2],r[3]) for r in spans), 3)
        result[kind+'Active'] = bool(active)
        result[kind+'CurrentSeconds'] = round(_covered((r[2],r[3]) for r in spans if r[0] in active), 3)
        result[kind+'Runs'] = len({r[0] for r in spans})
    return result


def format_duration(seconds):
    minutes, s = divmod(int(seconds), 60)
    h, m = divmod(minutes, 60)
    return f'{h:02}:{m:02}:{s:02}'


def main():
    parser = argparse.ArgumentParser(description='View recorded supervised training and guided gameplay durations')
    parser.add_argument('--game', default='nishuihan', help='Game ID, Default: nishuihan')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--watch', action='store_true', help='Live refresh, Ctrl+C Exit')
    mode.add_argument('--once', action='store_true', help='Show once and exit')
    args = parser.parse_args()
    print(f'Game {args.game} · Duration format:  when: min:seconds.Counts only recorded active intervals.')
    try:
        while True:
            s = duration_snapshot(args.game)
            fields = []
            for key, title in zip(KINDS, ('Supervised training','Guided gameplay')):
                current = ('This session '+format_duration(s[key+'CurrentSeconds'])) if s[key+'Active'] else 'Not timed'
                fields.append(f'{title}  Total {format_duration(s[key+"Seconds"])}  {current}')
            line = '   |   '.join(fields)
            print(line.ljust(100), end='\r' if args.watch and sys.stdout.isatty() else '\n', flush=True)
            if not args.watch:
                return
            time.sleep(HEARTBEAT)
    except KeyboardInterrupt:
        print()


if __name__ == '__main__':
    main()
