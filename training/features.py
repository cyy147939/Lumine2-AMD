"""Extract image-conditioned final hidden states and measure the real model's greedy key."""
import base64
import contextlib
import functools
import hashlib
import json
import os
import platform
import secrets
import socket
import sqlite3
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
import sys
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from settings import assets_root
SHARED_ASSETS = assets_root()
MODEL = SHARED_ASSETS / "models" / "Lumine2.Q4_K_M.gguf"
VISION = SHARED_ASSETS / "models" / "Lumine2.mmproj-f16.gguf"
RUNTIME = SHARED_ASSETS / "runtime"
KEY_PREFIX = "<|action_start|>0 0 0<|action_sep|>"
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def prompt(image, goal, marker, prefix=KEY_PREFIX):
    system = (ROOT / "game-prompt.txt").read_text(encoding="utf-8-sig")
    system = system.replace("<thinking_mode>", "Instant").replace("<instruction>", goal)
    content = (f"<|im_start|>system\n{system}<|im_end|>\n"
               f"<|im_start|>user\n{marker}<|im_end|>\n<|im_start|>assistant\n{prefix}")
    return {"prompt_string": content, "multimodal_data": [base64.b64encode(image).decode("ascii")]}


def _serialized(obj):
    return json.dumps(obj, ensure_ascii=True, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


@functools.lru_cache(maxsize=128)
def _binary_digest(path, stat_key):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _cpu_identity(args, adapter):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'HARDWARE\DESCRIPTION\System\CentralProcessor\0') as key:
            cpu_info = [repr(winreg.QueryValueEx(key, name)[0]) for name in
                        ('ProcessorNameString', 'Identifier', 'VendorIdentifier', 'FeatureSet', 'Update Revision')]
    except OSError:
        return None  # Unable to verify this device; compute fresh.
    # Digest actual file contents at least once per worker, including selectable CPU backends.
    files = [MODEL, VISION, RUNTIME/'llama-server.exe', *sorted(RUNTIME.glob('*.dll'))]
    if adapter is not None:
        files.append(Path(adapter))
    hashes = []
    for path in files:
        stat = path.stat()
        hashes.append(_binary_digest(path, (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)))
    # Transport secrets and ephemeral ports never enter the persistent identity.
    options = list(args)
    for i, flag in enumerate(args):
        if flag in ('--port', '--api-key', '--lora'):
            options[i + 1] = flag
    environment = {k: v for k, v in os.environ.items() if k.upper().startswith(
        ('GGML', 'LLAMA', 'OMP', 'KMP', 'GOMP', 'MKL', 'PROCESSOR', 'NUMBER_OF_PROCESSORS', 'PATH'))}
    identity = (2, options, [p.name for p in files if p != adapter],
                hashes, environment, platform.uname(), cpu_info, os.cpu_count())
    return hashlib.sha256(_serialized(identity)).hexdigest()


class _CpuReplay:
    """Cache successful raw per-image CPU predictions independently of labels and dataset splits."""
    def __init__(self, call, db, identity):
        self.call, self.db, self.identity = call, db, identity
        self.adapters = []
        self.hits = self.misses = 0
        db.execute('CREATE TABLE IF NOT EXISTS predictions (key TEXT PRIMARY KEY, value BLOB, checksum TEXT)')

    def __call__(self, route, body=None):
        if route == '/lora-adapters' and body is not None:
            result = self.call(route, body)
            self.adapters = json.loads(_serialized(body))
            return result
        if route not in ('/embeddings', '/completion'):
            return self.call(route, body)
        if route == '/completion':
            if body.get('temperature') != 0 or body.get('cache_prompt') is not False or body.get('n_predict') != 1:
                return self.call(route, body)
            body = {**body, 'seed': 42}
        key = hashlib.sha256(_serialized([self.identity, self.adapters, route, body])).hexdigest()
        try:
            cached = self.db.execute('SELECT value,checksum FROM predictions WHERE key=?', (key,)).fetchone()
            if cached and hashlib.sha256(key.encode()+cached[0]).hexdigest() == cached[1]:
                value = json.loads(cached[0])
                self.hits += 1
                return value
        except (sqlite3.Error, ValueError, TypeError):
            pass
        self.misses += 1
        result = self.call(route, body)
        # Keep only the output consumed by hidden()/greedy(), never prompts or images.
        if route == '/embeddings':
            value = result[0]['embedding']
            vector = value[0] if value and isinstance(value[0], list) else value
            if len(vector) != 4096:
                return result
            compact = [{'embedding':value}]
        else:
            if len(result['tokens']) != 1 or type(result['tokens'][0]) is not int:
                return result
            compact = {'tokens':result['tokens']}
        try:
            raw = _serialized(compact)
            self.db.execute('INSERT OR REPLACE INTO predictions VALUES (?,?,?)',
                            (key, raw, hashlib.sha256(key.encode()+raw).hexdigest()))
        except (sqlite3.Error, ValueError):
            pass
        return result


@contextlib.contextmanager
def service(log_path, adapter=None, *, cache_offline=False):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    key = secrets.token_urlsafe(24)
    # Offline runners can request CPU inference when Vulkan is in use by the live game.
    cpu = os.environ.get('LUMINE_FEATURE_DEVICE', '').casefold() == 'cpu'
    placement = (["--device", "none", "-ngl", "0", "--no-mmproj-offload", "-t", "6", "-tb", "6"]
                 if cpu else ["--device", "Vulkan0", "-ngl", "99"])
    args = [str(RUNTIME / "llama-server.exe"), "-m", str(MODEL), "--mmproj", str(VISION),
            *placement, "--split-mode", "none", "-c", "3072",
            "-b", "2560", "-ub", "2560", "--parallel", "1", "--special", "--no-warmup",
            "--host", "127.0.0.1", "--port", str(port), "--api-key", key]
    if adapter is None:
        args.extend(["--embeddings", "--pooling", "last", "--embd-normalize", "-1"])
    else:
        args.extend(["--lora", str(adapter), "--lora-init-without-apply"])
    identity = None
    if cpu and cache_offline and not os.environ.get('GGML_BACKEND_PATH'):
        args.extend(['--no-cache-prompt', '--seed', '42'])
        identity = _cpu_identity(args, adapter)

    def call(route, payload=None):
        req = urllib.request.Request(f"http://127.0.0.1:{port}{route}",
                                     data=None if payload is None else json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json", "Authorization": "Bearer " + key})
        try:
            with HTTP.open(req, timeout=150) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"{route} HTTP {exc.code}: {exc.read().decode(errors='replace')[:500]}") from exc

    with log_path.open("wb") as log:
        proc = subprocess.Popen(args, cwd=RUNTIME, stdout=log, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            limit = time.monotonic() + 180
            while time.monotonic() < limit:
                if proc.poll() is not None:
                    raise RuntimeError(f"Server exited {proc.returncode}. See {log_path}")
                try:
                    if call("/health")["status"] == "ok":
                        break
                except (OSError, RuntimeError):
                    pass
                time.sleep(.25)
            else:
                device_name = 'CPU' if cpu else 'Vulkan'
                raise TimeoutError(f"{device_name} service unavailable. See {log_path}")
            marker = call("/props")["media_marker"]
            with contextlib.ExitStack() as cache_stack:
                api = call
                if identity and identity == _cpu_identity(args, adapter):
                    try:
                        db = sqlite3.connect(ROOT/'training'/'cpu-replay.sqlite3', timeout=1, isolation_level=None)
                        cache_stack.callback(db.close)
                        api = _CpuReplay(call, db, identity)
                    except sqlite3.Error:
                        pass
                yield api, marker
                if isinstance(api, _CpuReplay):
                    print(f'CPU replay {log_path.name}: {api.hits} cache hits, {api.misses} model requests', flush=True)
        finally:
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def token_id(call, key):
    text = "<|action_sep|>" if key == "WAIT" else " " + key
    values = call("/tokenize", {"content": text, "add_special": False, "parse_special": True})["tokens"]
    if len(values) != 1:
        raise ValueError(f"Key {key!r} has {len(values)} tokens. This trainer fits single-token actions.")
    return values[0]


def hidden(call, marker, row):
    body = {"input": prompt(row["path"].read_bytes(), row["goal"], marker, row["prefix"]), "embd_normalize": -1}
    value = call("/embeddings", body)[0]["embedding"]
    if value and isinstance(value[0], list):
        value = value[0]
    if len(value) != 4096:
        raise ValueError(f"Unexpected hidden vector size: {len(value)}")
    return value


def greedy(call, marker, row):
    inp = prompt(row["path"].read_bytes(), row["goal"], marker, row["prefix"])
    response = call("/completion", {"prompt": inp, "n_predict": 1, "return_tokens": True,
                                    "temperature": 0, "cache_prompt": False})
    values = response["tokens"]
    return values[0] if len(values) == 1 else None
