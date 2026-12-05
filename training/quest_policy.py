"""Read a game frame using Lumine 2 and the trained Nishuihan action-head adapter."""
import argparse
import contextlib
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import threading
import time

if __package__:
    from .features import KEY_PREFIX, prompt, service, token_id
else:
    from features import KEY_PREFIX, prompt, service, token_id


HERE = Path(__file__).resolve().parent
RUN = HERE / "nishuihan-v1"
MANIFEST = HERE / "demonstrations" / "manifest.jsonl"
EPISODE_RUN = HERE / "nishuihan-episode"
DEPLOYMENT = HERE / "deployed-policy.json"
_live_policy = None
_load_errors = (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, RuntimeError)


def _selected_run():
    try:
        selection = json.loads(DEPLOYMENT.read_text(encoding="utf-8-sig"))["selected"]
    except (OSError, ValueError, KeyError, TypeError):
        return RUN
    return EPISODE_RUN if selection == "episode" else RUN


def deployed_policy_info():
    """Return the live policy, or the checked selection before a session exists."""
    active = _live_policy
    if active is not None and not active.closed.is_set():
        adapter = active.adapter
    else:
        run = _selected_run()
        try:
            adapter, _, _ = read_settings(run, MANIFEST)
        except _load_errors:
            if run == RUN:
                raise
            adapter, _, _ = read_settings(RUN, MANIFEST)
    report = json.loads((adapter.parent / "report.json").read_text(encoding="utf-8-sig"))
    if active is not None and active.fallback_reason:
        report["deployment_warning"] = active.fallback_reason
    return report, adapter


def read_settings(run, manifest):
    report = json.loads((run / "report.json").read_text(encoding="utf-8-sig"))
    adapter = run / report["adapter"]
    with adapter.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest.lower() != report["adapter_sha256"].lower():
        raise ValueError("Adapter checksum does not match its training report.")
    config = report.get("policy", {})
    goal = config.get("goal") or report.get("goal")
    prefix = config.get("prefix", KEY_PREFIX)
    if not goal:
        data = manifest.read_text(encoding="utf-8-sig").strip()
        rows = json.loads(data) if data.startswith("[") else [json.loads(line) for line in data.splitlines() if line.strip()]
        row = next((r for r in rows if r.get("split") == "train"), None)
        if not row:
            raise ValueError("No training goal found in the demonstration manifest.")
        goal, prefix = row["goal"], row.get("prefix", KEY_PREFIX)
    if not isinstance(goal, str) or not goal.strip() or prefix != KEY_PREFIX:
        raise ValueError("This mode requires the fixed action prefix and training goal.")
    return adapter, goal, prefix


class QuestPolicy:
    """A full-vocabulary greedy decision. Every token other than LB/WAIT abstains."""
    def __init__(self, enabled=True, *, run=RUN, manifest=MANIFEST, deployed=False):
        global _live_policy
        self.manifest = Path(manifest)
        self.fallback_reason = None
        run = _selected_run() if deployed else Path(run)
        self.can_fallback = deployed and run == EPISODE_RUN
        try:
            self.adapter, self.goal, self.prefix = read_settings(run, self.manifest)
        except _load_errors as exc:
            if not self.can_fallback:
                raise
            self._select_fallback(exc)
        self.enabled = bool(enabled)
        self.closed = threading.Event()
        self.lifecycle = threading.Lock()
        self.serial = threading.Lock()
        self.stack = contextlib.ExitStack()
        self.call = None
        if deployed:
            _live_policy = self

    def _select_fallback(self, error):
        self.can_fallback = False
        self.adapter, self.goal, self.prefix = read_settings(RUN, self.manifest)
        self.fallback_reason = f"Candidate failed to load, Switched back to v1.{error}"

    def _start(self):
        with self.lifecycle:
            if self.closed.is_set():
                raise RuntimeError("Quest click mode is closed.")
            if self.call is None:
                log_dir = HERE.parent / "logs"
                log_dir.mkdir(exist_ok=True)
                with tempfile.NamedTemporaryFile(dir=log_dir, prefix="quest-policy-", suffix=".log", delete=False) as log:
                    path = Path(log.name)
                with contextlib.ExitStack() as pending:
                    call, marker = pending.enter_context(service(path, self.adapter))
                    adapters = call("/lora-adapters")
                    if len(adapters) != 1 or Path(adapters[0]["path"]).resolve() != self.adapter.resolve():
                        raise RuntimeError("Inference service did not load the expected quest adapter.")
                    self.adapter_id = adapters[0]["id"]
                    call("/lora-adapters", [{"id": self.adapter_id, "scale": float(self.enabled)}])
                    self.actions = {token_id(call, key): key for key in ("LB", "WAIT")}
                    self.stack = pending.pop_all()
                    self.marker, self.call = marker, call
            if self.closed.is_set():
                raise RuntimeError("Quest click mode is closed.")

    def set_enabled(self, enabled):
        with self.serial, self.lifecycle:
            if self.closed.is_set():
                raise RuntimeError("Quest click mode is closed.")
            if self.call is not None:
                self.call("/lora-adapters", [{"id": self.adapter_id, "scale": float(bool(enabled))}])
            self.enabled = bool(enabled)

    def decide(self, image_bytes):
        if not image_bytes.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8")):
            raise ValueError("Select PNG  or  JPEG Game screenshot.")
        with self.serial:
            try:
                self._start()
            except _load_errors as exc:
                if self.closed.is_set() or not self.can_fallback:
                    raise
                self._select_fallback(exc)
                self._start()
            call = self.call
            start = time.monotonic()
            payload = {"prompt": prompt(image_bytes, self.goal, self.marker, self.prefix),
                       "n_predict": 1, "return_tokens": True, "temperature": 0, "cache_prompt": False}
            result = call("/completion", payload)
            if self.closed.is_set():
                raise RuntimeError("Quest click mode is closed.")
            tokens = result["tokens"]
            if len(tokens) == 1:
                decision = self.actions.get(tokens[0], "ABSTAIN")
            else:
                decision = "ABSTAIN"
            return decision, time.monotonic() - start

    def close(self):
        global _live_policy
        self.closed.set()
        with self.lifecycle:
            self.stack.close()
        if _live_policy is self:
            _live_policy = None


def main():
    parser = argparse.ArgumentParser(description="Sword of Justice quest action advice(Read-only), Using a trained Lumine 2 output head.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--frame", type=Path, help="Read one PNG/JPEG.")
    mode.add_argument("--live-observe", action="store_true", help="Observe the foreground Sword of Justice window.")
    parser.add_argument("--steps", type=int, default=1)
    parser.add_argument("--base", action="store_true", help="Use only the base model, Set adapter scale to 0.")
    parser.add_argument("--compare", action="store_true", help="Compare the base model and trained adapter on the same frame.")
    parser.add_argument("--run", type=Path, default=RUN)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    args = parser.parse_args()
    if args.steps <= 0 or (args.frame and args.steps != 1) or (args.base and args.compare):
        parser.error("Single-frame mode requires --steps 1; --base  and  --compare are mutually exclusive.")
    if args.live_observe:
        sys.path.insert(0, str(HERE.parent))
        import game_window
        from live_session import is_nishuihan
        choices = [w for w in game_window.list_windows() if game_window.is_foreground(w.hwnd) and is_nishuihan(w)]
        if len(choices) != 1:
            parser.exit(1, "Bring Sword of Justice to the foreground.\n")
        hwnd = choices[0].hwnd
    policy = QuestPolicy(enabled=not args.base, run=args.run, manifest=args.manifest)
    try:
        for i in range(args.steps):
            if args.live_observe:
                if game_window.stop_pressed() or not game_window.is_foreground(hwnd):
                    break
                image = game_window.capture(hwnd)
            else:
                image = args.frame.read_bytes()
            for enabled in ([False, True] if args.compare else [not args.base]):
                policy.set_enabled(enabled)
                decision, seconds = policy.decide(image)
                print(json.dumps({"step": i+1, "adapter_enabled": enabled,
                                  "decision": decision, "seconds": round(seconds,3)}), flush=True)
    finally:
        policy.close()


if __name__ == "__main__":
    main()
