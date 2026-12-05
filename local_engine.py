"""Run Lumine 2 locally on screenshot files or captured game frames."""
import base64
import json
import re
import secrets
import socket
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path


ROOT = Path(__file__).resolve().parent
from settings import assets_root
SHARED_ASSETS = assets_root()
SEP = "<|action_sep|>"
START = "<|action_start|>"
END = "<|action_end|>"
KEY_NAMES = frozenset(
    "LB RB MB Zero One Two Three Four Five Six Seven Eight Nine "
    "Caps Esc Alt Ctrl Shift RAlt RCtrl RShift Space Tab Backspace Enter "
    "PrintScreen Insert Delete Home End PageUp PageDown Left Up Right Down".split()
) | frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ;=,-./`[\\]'") | frozenset(f"F{i}" for i in range(1, 13))
LOCAL_HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class Engine:
    def __init__(self):
        self.process = None
        self.log_path = None
        self.url = ""
        self.api_key = secrets.token_urlsafe(24)
        self.lock = threading.Lock()
        self.closed = threading.Event()
        self.system_prompt = (ROOT / "game-prompt.txt").read_text(encoding="utf-8-sig")

    def _start(self):
        with self.lock:
            if self.closed.is_set():
                raise RuntimeError("Window closed.")
            if self.process is None or self.process.poll() is not None:
                exe = SHARED_ASSETS / "runtime" / "llama-server.exe"
                model = SHARED_ASSETS / "models" / "Lumine2.Q4_K_M.gguf"
                vision = SHARED_ASSETS / "models" / "Lumine2.mmproj-f16.gguf"
                template = ROOT / "model-template.jinja"
                for path in (exe, model, vision, template):
                    if not path.is_file():
                        raise FileNotFoundError(f"Missing file {path}")
                with socket.socket() as probe:
                    probe.bind(("127.0.0.1", 0))
                    port = probe.getsockname()[1]
                self.url = f"http://127.0.0.1:{port}"
                args = [str(exe), "-m", str(model), "--mmproj", str(vision),
                        "--alias", "Lumine2", "--device", "Vulkan0", "--split-mode", "none",
                        "-ngl", "99", "-c", "8192", "--parallel", "1", "--special",
                        "--image-min-tokens", "1024",
                        "--jinja", "--chat-template-file", str(template), "--skip-chat-parsing",
                        "-lv", "4", "--host", "127.0.0.1", "--port", str(port),
                        "--api-key", self.api_key]
                log_dir = ROOT / "logs"
                log_dir.mkdir(exist_ok=True)
                with tempfile.NamedTemporaryFile(dir=log_dir, prefix="lumine2-", suffix=".log", delete=False) as log:
                    self.log_path = Path(log.name)
                    self.process = subprocess.Popen(
                        args, cwd=exe.parent, stdin=subprocess.DEVNULL,
                        stdout=log, stderr=subprocess.STDOUT,
                        creationflags=subprocess.CREATE_NO_WINDOW,
                    )
            proc = self.process
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline:
            if self.closed.is_set():
                raise RuntimeError("Window closed.")
            if proc.poll() is not None:
                raise RuntimeError(f"Model service exited early.Log: {self.log_path}")
            try:
                with LOCAL_HTTP.open(self.url + "/health", timeout=2) as reply:
                    if json.load(reply).get("status") == "ok":
                        return
            except (OSError, ValueError):
                pass
            self.closed.wait(0.2)
        raise RuntimeError(f"Model loading timed out.Log: {self.log_path}")

    def predict(self, path, instruction):
        text, elapsed = self._infer(Path(path).read_bytes(), instruction)
        return format_result(text, elapsed)

    def predict_action(self, image_bytes, instruction):
        """Return the total mouse motion, wheel delta, six held-key tuples and inference seconds."""
        text, elapsed = self._infer(image_bytes, instruction)
        return (*parse_action(text), elapsed)

    def _infer(self, image, instruction):
        if not (image.startswith(b"\x89PNG\r\n\x1a\n") or image.startswith(b"\xff\xd8")):
            raise ValueError("Select PNG  or  JPEG Screenshot.")
        if not instruction.strip():
            raise ValueError("Enter the intended action for this step.")
        self._start()
        system = self.system_prompt.replace("<thinking_mode>", "Adaptive Thinking").replace(
            "<instruction>", instruction.strip())
        mime = "image/png" if image.startswith(b"\x89PNG") else "image/jpeg"
        data_url = f"data:{mime};base64," + base64.b64encode(image).decode("ascii")
        body = {"model": "Lumine2", "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": [{"type": "image_url", "image_url": {"url": data_url}}]}],
                "max_tokens": 256, "temperature": 0,
                "chat_template_kwargs": {"response_prefix": "<|thought_start|>"}}
        request = urllib.request.Request(self.url + "/v1/chat/completions", data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json",
                                                  "Authorization": "Bearer " + self.api_key})
        started = time.monotonic()
        try:
            with LOCAL_HTTP.open(request, timeout=150) as response:
                result = json.load(response)
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Inference failed(HTTP {error.code}): {detail[:700]}") from error
        text = (result["choices"][0]["message"].get("content") or "").strip().removesuffix("<|im_end|>")
        elapsed = time.monotonic() - started
        return text, elapsed

    def close(self):
        self.closed.set()
        with self.lock:
            proc = self.process
            if proc is not None and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def parse_action(text):
    if not isinstance(text, str) or text.count(START) != 1 or text.count(END) != 1:
        raise ValueError("Model did not return one complete keyboard and mouse action.")
    prefix, _, action = text.partition(START)
    if prefix.strip() and not prefix.rstrip().endswith("<|thought_end|>"):
        raise ValueError("Unfinished reasoning or unknown text before the action.")
    body, end, trailing = action.partition(END)
    if not end or trailing.strip():
        raise ValueError("Invalid action end marker.")
    fields = body.split(SEP)
    if len(fields) != 7:
        raise ValueError("Each action must contain six key slices.")
    if not re.fullmatch(r"\s*[+-]?[0-9]+\s+[+-]?[0-9]+\s+[+-]?[0-9]+\s*", fields[0]):
        raise ValueError("Mouse movement and wheel must be three integers.")
    dx, dy, wheel = (int(n) for n in fields[0].split())
    if abs(dx) > 10_000 or abs(dy) > 10_000 or abs(wheel) > 120:
        raise ValueError("Mouse movement or wheel exceeds protocol limits.")
    slices = tuple(tuple(part.split()) for part in fields[1:])
    for keys in slices:
        for key in keys:
            if key not in KEY_NAMES:
                raise ValueError(f"Model returned an unknown key {key!r}.")
    return dx, dy, wheel, slices


def format_result(text, elapsed):
    try:
        dx, dy, wheel, slices = parse_action(text)
    except ValueError as exc:
        return f"No complete six-slice keyboard and mouse action recognized({elapsed:.2f} seconds).{exc}\n\nModel output\n{text}"
    keys = " → ".join(" ".join(chunk) or "Release" for chunk in slices)
    action = START + text.partition(START)[2].strip()
    return (f"Inference time {elapsed:.2f} seconds\nMouse movement  X {dx:+d}, Y {dy:+d}　Wheel {wheel:+d}\n"
            f"Key sequence(Each slice is about 33  ms)\n{keys}\n\nRaw action\n{action}")


if __name__ == "__main__":
    import sys
    engine = Engine()
    try:
        for name in sys.argv[1:]:
            print(engine.predict(name, "This is keyboard training.Read the uppercase letter inside the white box in the center, Immediately hold the corresponding letter key, for six time slices."), flush=True)
    finally:
        engine.close()
