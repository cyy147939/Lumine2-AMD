"""Replay the letter modal and nearby states without running the game or sending input."""
from pathlib import Path
import struct
import zlib

from .check_port_prompt import change_area
from .reading_panel import DISMISS, locate_reading_dismiss


def png_chunk(kind, payload):
    return (struct.pack(">I", len(payload)) + kind + payload
            + struct.pack(">I", zlib.crc32(kind + payload)))


def main():
    app = Path(__file__).resolve().parents[1]
    captures = app.parent/"work"/"round2-real"
    evidence = app/"logs"/"stall-evidence"
    panels = app/"training"/"panel-demonstrations"/"frames"
    positive = [*sorted(captures.glob("stall_seat-*.png")),
                *sorted(evidence.glob("37e29fb22a054c388fce6842a55653b7-step-*.png"))]
    assert len(positive) >= 3, "Missing recorded letter captures"
    for path in positive:
        frame = path.read_bytes()
        assert locate_reading_dismiss(frame) == (1000, 260, 1280, 720, DISMISS), path
        assert not locate_reading_dismiss(frame, foreground=False), path
    frame = positive[0].read_bytes()
    for size in (0, 8, 24, 33, len(frame)//2, len(frame)-12, len(frame)-1):
        assert not locate_reading_dismiss(frame[:size]), size
    for width, height in ((1, 1), (640, 360), (960, 540)):
        header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
        pixels = zlib.compress(bytes(height*(width*3+1)))
        small = frame[:8] + png_chunk(b"IHDR", header) + png_chunk(b"IDAT", pixels) + png_chunk(b"IEND", b"")
        assert not locate_reading_dismiss(small), (width, height)
    for name, area in (("close instruction", (649, 14, 670, 39)),
                       ("footer numerator", (625, 678, 635, 703)),
                       ("footer denominator", (643, 678, 655, 703)),
                       ("paper", (375, 208, 388, 221))):
        assert not locate_reading_dismiss(change_area(frame, *area)), name
    free_field = (captures/"after_masters_today.png").read_bytes()
    assert not locate_reading_dismiss(change_area(frame, 984, 244, 1017, 277, replacement=free_field))
    negatives = [captures/name for name in ("after_masters_today.png", "hall_current.png",
                                              "portstall-000.png", "after_port_inspect.png")]
    negatives.extend(panels.glob("*.png"))
    for path in negatives:
        assert not locate_reading_dismiss(path.read_bytes()), path
    print(f"Passed {len(positive)} letter frames, {len(negatives)} non-letter frames, "
          "focus loss, altered footer, hidden hints and obstructed target.")


if __name__ == "__main__":
    main()
