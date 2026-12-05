"""Game profiles for the local control panel. Only verified game windows can match."""
import base64
import binascii
import contextlib
import hashlib
import json
import ntpath
import os
from pathlib import Path
import re
import tempfile
import time
import unicodedata
import uuid
import winreg
from dataclasses import dataclass


ROOT = Path(__file__).resolve().parent
DEFAULT_GOAL = "Track current quest, Move toward the objective and advance the story."
ID = re.compile(r"[a-z][a-z0-9_-]{0,47}\Z", re.ASCII)
EDITABLE = {"name", "englishName", "category", "processName", "goal", "coverData"}
COVER_HASH = re.compile(r"[a-f0-9]{64}\Z", re.ASCII)
COVER_PREFIX = "data:image/jpeg;base64,"
COVER_BYTES = 400 * 1024
NON_GAME = set("""
chrome msedge firefox brave opera vivaldi chromium iexplore browser 360chrome 360se
explorer applicationframehost msedgewebview2 windowsterminal conhost cmd powershell pwsh
python pythonw py pyw java javaw node electron code notepad taskmgr regedit searchhost
systemsettings chatgpt codex workbuddy steam steamwebhelper discord wegame obs64
winlogon wininit dwm lsass services svchost rundll32 dllhost taskhostw mmc
mshta wscript cscript magnify sihost shellhost control ffmpeg loothoarder hoyoplay
""".split())

BUILTINS = (
    dict(id="nishuihan", name="Sword of Justice", englishName="Sword of Justice", category="Martial arts MMORPG",
         processName="nshm.exe", engine="quest", art="justice",
         goal="Track the gold main quest on the left, Wait during cutscenes or dialogue."),
    dict(id="where-winds-meet", name="Where Winds Meet", englishName="Where Winds Meet", category="Open-world martial arts",
         processName="yysls.exe", engine="general", art="wuxia", goal=DEFAULT_GOAL),
    dict(id="zenless-zone-zero", name="Zenless Zone Zero", englishName="Zenless Zone Zero", category="Action RPG",
         processName="ZenlessZoneZero.exe", engine="general", art="urban", goal=DEFAULT_GOAL),
)
ALIASES = {"where-winds-meet": ("wwm.exe",)}
VERIFIED_TITLES = {"nishuihan": ("\u9006\u6c34\u5bd2\u624b\u6e38\u684c\u9762\u7248",)}
from settings import game_paths
EXE_LOCATIONS = game_paths()

@dataclass(frozen=True)
class GameEntry:
    path: Path
    kind: str
    arguments: tuple = ()


# Optional local game paths come from config.local.json; no developer paths are bundled.
PUBLISHER_ENTRIES = {}
DEDICATED_LAUNCHERS = {"nishuihan": ("\u9006\u6c34\u5bd2\u624b\u6e38", "loothoarder.exe")}


def dedicated_launcher(profile, windows):
    expected = DEDICATED_LAUNCHERS.get(profile["id"])
    if not expected:
        return None
    title, exe = expected
    return next((w for w in windows if w.hwnd and w.pid and w.title.strip() == title
                 and (not w.exe or ntpath.basename(w.exe).casefold() == exe)), None)


def launch_entry(profile):
    """Resolve a local official launcher or the exact registered game executable."""
    key = profile["id"]
    for name, arguments in PUBLISHER_ENTRIES.get(key, ()):
        path = Path(name)
        if path.is_file():
            return GameEntry(path, "launcher", arguments)
    for name in EXE_LOCATIONS.get(key, ()):
        path = Path(name)
        if path.is_file():
            return GameEntry(path, "client")
    for exe in _executables(profile):
        for base in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(base, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths" + "\\" + exe) as item:
                    value = winreg.QueryValueEx(item, "")[0]
                path = Path(os.path.expandvars(value.strip().strip('"')))
                if (path.drive and not str(path).startswith("\\\\") and path.is_absolute()
                        and path.name.casefold() == exe and path.is_file()):
                    return GameEntry(path, "client")
            except (OSError, AttributeError, ValueError):
                continue
    return None


class CatalogError(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def _identifier(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise CatalogError(400, "Game ID must start with a lowercase ASCII letter, limited to 48  characters, digits are allowed, hyphens and underscores.")
    return value


def _text(value, limit, field, *, required=False, multiline=False):
    if not isinstance(value, str):
        raise CatalogError(400, f"{field} must be text.")
    value = unicodedata.normalize("NFC", value).strip()
    if len(value) > limit or (required and not value):
        raise CatalogError(400, f"Enter a valid {field}, at most {limit}  characters.")
    if any(unicodedata.category(c).startswith("C") and
           not (multiline and c in "\r\n\t") for c in value):
        raise CatalogError(400, f"{field} contains control characters.")
    return value


def _non_game(exe):
    stem = exe[:-4].casefold()
    return (stem in NON_GAME or any(x in stem for x in
            ("launcher", "webhelper", "crash", "uninstall", "updater", "patcher", "\u542f\u52a8\u5668")))


def _process(value):
    name = _text(value, 150, "Game process name", required=True)
    if (name != ntpath.basename(name) or any(c in name for c in '<>:"/\\|?*')
            or not name.lower().endswith(".exe") or not name[:-4].strip(" .")
            or ntpath.isreserved(name) or _non_game(name)):
        raise CatalogError(400, "Enter the main game process .exe  filename, for example GameClient.exe.")
    return name


def _profile(identifier, payload):
    return {
        "id": _identifier(identifier),
        "name": _text(payload.get("name"), 64, "Game name", required=True),
        "englishName": _text(payload.get("englishName", ""), 96, "English name"),
        "category": _text(payload.get("category", ""), 32, "Category") or "Custom",
        "processName": _process(payload.get("processName")),
        "goal": _text(payload.get("goal", ""), 500, "Game objective", multiline=True) or DEFAULT_GOAL,
    }


def _executables(profile):
    return {profile["processName"].casefold(), *ALIASES.get(profile["id"], ())}


def _decode_cover(value):
    if value is None or value == "":
        return None
    if not isinstance(value, str) or not value.startswith(COVER_PREFIX):
        raise CatalogError(400, "Upload a local JPEG Cover.")
    encoded = value[len(COVER_PREFIX):]
    if len(encoded) > ((COVER_BYTES + 2) // 3) * 4:
        raise CatalogError(413, "Cover size must not exceed 400 KiB.")
    try:
        data = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise CatalogError(400, "Invalid cover encoding.") from exc
    if len(data) > COVER_BYTES:
        raise CatalogError(413, "Cover size must not exceed 400 KiB.")
    if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
        raise CatalogError(400, "Cover is not a complete JPEG Image.")
    # Check the frame size before exposing the image. Canvas exports use JPEG SOF0/1/2.
    offset = 2
    has_frame = False
    while offset + 4 <= len(data):
        if data[offset] != 0xff:
            break
        while offset < len(data) and data[offset] == 0xff:
            offset += 1
        if offset + 3 > len(data):
            break
        marker = data[offset]
        offset += 1
        size = int.from_bytes(data[offset:offset+2], "big")
        if size < 2 or offset + size > len(data) - 2:
            break
        if marker in (0xc0, 0xc1, 0xc2):
            if size < 11 or has_frame:
                break
            height = int.from_bytes(data[offset+3:offset+5], "big")
            width = int.from_bytes(data[offset+5:offset+7], "big")
            components = data[offset+7]
            if components not in (1, 3, 4) or size != 8 + 3 * components:
                break
            if not 1 <= min(height, width) <= max(height, width) <= 1920:
                raise CatalogError(400, "Cover width and height must be within 1  to  1920  pixels.")
            has_frame = True
        if marker == 0xda:
            if (has_frame and size >= 8 and size == 6 + 2 * data[offset+2]
                    and offset + size < len(data) - 2):
                return data
            break
        offset += size
    raise CatalogError(400, "JPEG Cover lacks valid dimensions or pixel data.")


def matches(profile, window):
    """Identify the client by exact process, falling back to a verified protected-window title."""
    title = (window.title or "").strip()
    if not window.hwnd or not window.pid or not title or any(s in title for s in ("\u542f\u52a8\u5668", "\u542f\u52a8\u5e73\u53f0", "\u542f\u52a8\u4e2d\u5fc3")):
        return False
    exe = ntpath.basename(window.exe or "").casefold()
    if exe:
        return exe.endswith(".exe") and not _non_game(exe) and exe in _executables(profile)
    return title in VERIFIED_TITLES.get(profile["id"], ())


class GameCatalog:
    def __init__(self, path=None):
        self.path = Path(path) if path is not None else ROOT / "data" / "custom-games.json"

    def _story_routes(self):
        path = self.path.with_name("story-routes.json")
        try:
            routes = json.loads(path.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            return {}
        except (OSError, UnicodeError, ValueError) as exc:
            raise CatalogError(500, "Cannot read story route preferences.") from exc
        if not isinstance(routes, dict) or not all(ID.fullmatch(key) and type(value) is bool
                                                  for key, value in routes.items()):
            raise CatalogError(500, "Invalid story route preferences file.")
        return routes

    def auto_story_routes(self, game_id):
        return self._story_routes().get(game_id, False)

    def set_auto_story_routes(self, game_id, enabled):
        if self.get(game_id)["engine"] != "quest":
            raise CatalogError(400, "Story route selection is not supported for this game.")
        if type(enabled) is not bool:
            raise CatalogError(400, "Choose whether to allow Let AI choose story routes.")
        with self._writer():
            routes = self._story_routes()
            routes[game_id] = enabled
            data = json.dumps(routes, indent=2) + "\n"
            self._atomic_write(self.path.with_name("story-routes.json"), data.encode("utf-8"))

    def _read(self):
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            return []
        except (OSError, UnicodeError, ValueError) as exc:
            raise CatalogError(500, "Cannot read custom game library.") from exc
        if not isinstance(raw, dict) or raw.get("version") != 1 or not isinstance(raw.get("games"), list):
            raise CatalogError(500, "Invalid custom game library format.")
        try:
            rows = []
            for entry in raw["games"]:
                item = _profile(entry["id"], entry)
                if entry.get("coverHash") is not None:
                    if not isinstance(entry["coverHash"], str) or not COVER_HASH.fullmatch(entry["coverHash"]):
                        raise ValueError("Invalid cover hash")
                    item["coverHash"] = entry["coverHash"]
                self._unique(rows, item)
                rows.append(item)
            return rows
        except (TypeError, KeyError, ValueError) as exc:
            raise CatalogError(500, "Custom library contains invalid or duplicate profiles.") from exc

    @contextlib.contextmanager
    def _writer(self):
        # All panel processes take the same lock for the complete read/modify/replace cycle.
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.with_suffix(".lock").open("a+b") as lock:
                if os.name == "nt":
                    import msvcrt
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock, fcntl.LOCK_EX)
                yield
        except OSError as exc:
            raise CatalogError(500, "Cannot update custom game library.") from exc

    @staticmethod
    def _atomic_write(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile("wb", dir=path.parent, prefix=path.name + ".",
                                             suffix=".tmp", delete=False) as out:
                temporary = Path(out.name)
                out.write(data)
                out.flush()
                os.fsync(out.fileno())
            for attempt in range(8):
                try:
                    temporary.replace(path)
                    break
                except PermissionError:
                    if attempt == 7:
                        raise
                    time.sleep(0.025)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def _save(self, rows):
        data = json.dumps({"version": 1, "games": rows}, ensure_ascii=False, indent=2) + "\n"
        self._atomic_write(self.path, data.encode("utf-8"))

    def _image_path(self, digest):
        return self.path.parent / "covers" / (digest + ".jpg")

    def _commit(self, previous, rows, image=None):
        before = {r["coverHash"] for r in previous if "coverHash" in r}
        after = {r["coverHash"] for r in rows if "coverHash" in r}
        added = None
        if image is not None:
            digest = hashlib.sha256(image).hexdigest()
            image_path = self._image_path(digest)
            if not image_path.is_file() or image_path.is_symlink():
                self._atomic_write(image_path, image)
                if digest not in before:
                    added = image_path
        try:
            self._save(rows)
        except OSError:
            if added is not None:
                with contextlib.suppress(OSError):
                    added.unlink(missing_ok=True)
            raise
        # A failed cleanup never invalidates a committed catalog; unlinked URLs are not served.
        for retired in before - after:
            with contextlib.suppress(OSError):
                self._image_path(retired).unlink(missing_ok=True)

    def cover_path(self, filename):
        if not isinstance(filename, str) or not filename.endswith(".jpg") or not COVER_HASH.fullmatch(filename[:-4]):
            raise CatalogError(404, "Game cover not found.")
        digest = filename[:-4]
        image = self._image_path(digest)
        if image.is_symlink() or not image.is_file() or not any(r.get("coverHash") == digest for r in self._read()):
            raise CatalogError(404, "Game cover not found.")
        return image

    @staticmethod
    def _unique(rows, item):
        for other in (*BUILTINS, *rows):
            if other["id"] == item["id"]:
                raise CatalogError(409, "This game ID is already in use.")
            if _executables(other) & _executables(item):
                raise CatalogError(409, "This game process already has a profile.")

    @staticmethod
    def _public(item, builtin):
        data = item.copy()
        digest = data.pop("coverHash", None)
        return {**data, "coverUrl": f"/api/covers/{digest}.jpg" if digest else None,
                "builtin": builtin, "engine": item.get("engine", "general"),
                "art": item.get("art", "custom"), "trained": item.get("engine") == "quest",
                "installed": True if any(Path(f).is_file() for f in EXE_LOCATIONS.get(item["id"], ())) else None}

    def list_games(self):
        return ([self._public(x, True) for x in BUILTINS] +
                [self._public(x, False) for x in self._read()])

    def get(self, identifier):
        identifier = _identifier(identifier)
        for item in self.list_games():
            if item["id"] == identifier:
                return item
        raise CatalogError(404, "Game profile not found.")

    def match(self, identifier, windows):
        profile = self.get(identifier)
        return [w for w in windows if matches(profile, w)]

    def create(self, payload):
        if not isinstance(payload, dict) or set(payload) - (EDITABLE | {"id"}):
            raise CatalogError(400, "Create request contains invalid fields.")
        item = _profile(payload.get("id", "game-" + uuid.uuid4().hex[:12]), payload)
        image = _decode_cover(payload.get("coverData"))
        if image is not None:
            item["coverHash"] = hashlib.sha256(image).hexdigest()
        with self._writer():
            rows = self._read()
            self._unique(rows, item)
            self._commit(rows, [*rows, item], image)
        return self._public(item, False)

    def _check_custom(self, identifier):
        _identifier(identifier)
        if any(x["id"] == identifier for x in BUILTINS):
            raise CatalogError(403, "Built-in game profiles cannot be edited or removed.")

    def update(self, identifier, payload):
        self._check_custom(identifier)
        if not isinstance(payload, dict) or not payload or set(payload) - (EDITABLE | {"id"}):
            raise CatalogError(400, "Update request contains invalid fields.")
        if payload.get("id", identifier) != identifier:
            raise CatalogError(400, "Game ID cannot be changed.")
        image = _decode_cover(payload.get("coverData"))
        with self._writer():
            rows = self._read()
            for i, old in enumerate(rows):
                if old["id"] == identifier:
                    item = _profile(identifier, old | payload)
                    if image is not None:
                        item["coverHash"] = hashlib.sha256(image).hexdigest()
                    elif "coverData" not in payload and "coverHash" in old:
                        item["coverHash"] = old["coverHash"]
                    self._unique(rows[:i] + rows[i+1:], item)
                    self._commit(rows, [*rows[:i], item, *rows[i+1:]], image)
                    return self._public(item, False)
        raise CatalogError(404, "Game profile not found.")

    def remove(self, identifier):
        self._check_custom(identifier)
        with self._writer():
            rows = self._read()
            remaining = [x for x in rows if x["id"] != identifier]
            if len(remaining) == len(rows):
                raise CatalogError(404, "Game profile not found.")
            self._commit(rows, remaining)
