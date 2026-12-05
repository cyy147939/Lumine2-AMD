"""Capture a single teacher demonstration in the selected foreground game."""
import argparse
import json
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import game_window


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("scene")
    parser.add_argument("key", help="Lumine key name")
    parser.add_argument("--delay", type=float, default=1.2)
    args = parser.parse_args()
    if not args.scene.isascii() or not args.scene.replace("_", "").isalnum():
        parser.error("Use a unique scene name containing letters, numbers or underscores.")
    matches = [w for w in game_window.list_windows()
               if w.title == "\u9006\u6c34\u5bd2\u624b\u6e38\u684c\u9762\u7248" and game_window.is_foreground(w.hwnd)]
    if len(matches) != 1:
        parser.exit(1, "Place[Sword of Justice Desktop]in the foreground.\n")
    target = matches[0]
    out = HERE / "demonstrations" / "frames"
    out.mkdir(parents=True, exist_ok=True)
    before = out / (args.scene + "_before.png")
    after = out / (args.scene + "_after.png")
    with before.open("xb") as stream:
        stream.write(game_window.capture(target.hwnd))
    keys = [(args.key,)] * 4 + [(), ()]
    game_window.apply_action(target.hwnd, 0, 0, 0, keys, game_window.stop_pressed)
    time.sleep(args.delay)
    with after.open("xb") as stream:
        stream.write(game_window.capture(target.hwnd))
    print(json.dumps({"scene": args.scene, "key": args.key, "before": before.name,
                      "after": after.name, "status": "awaiting_review"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
