"""Recognise the four observed login panels and the exact, demonstrated targets."""
import struct
import zlib

from . import return_landmarks
from .quest_anchor import _glyph_pair_matches, _normalise_roi, frame_rows


STAGES = (
    ("return-signin:back", 70, 38, "Return from reunion sign-in", return_landmarks.SIGNIN),
    ("return-monthly:free", 1012, 651, "Claim free monthly gift", return_landmarks.MONTHLY),
    ("return-loot:blank", 832, 625, "Dismiss four-item reward", return_landmarks.LOOT),
    ("return-bulletin:close", 1146, 113, "Close new activity bulletin", return_landmarks.NOTICE),
)
LABELS = {stage: label for stage, _, _, label, _ in STAGES}
ORDER = tuple(LABELS)


def _matches(rows, width, height, patch):
    x, y, pairs = patch
    area = _normalise_roi(rows, width, height, x-1, y-1, x+34, y+34, pixel_centres=True)
    # Different capture resamplers can shift glyph edges by a pixel.
    shifts = ((0, 0), (1, 0), (0, 1), (1, 1), (-1, 0), (0, -1), (-1, -1))
    return any(_glyph_pair_matches(area, x+dx, y+dy, pairs) for dx, dy in shifts)


def _clear_target(rows, width, height, stage):
    def rgb(x, y):
        pos = 3 * int((x+.5) * width / 1280)
        return rows[int((y+.5) * height / 720)][pos:pos+3]

    if stage == "return-monthly:free":
        # Pale-gold margins either side of the two-character claim verb:
        # an extra label, currency icon or price must make the check fail.
        for y in range(638, 665):
            for x in (*range(929, 989), *range(1046, 1103)):
                r, g, b = rgb(x, y)
                if r < 155 or g < 145 or b < 80 or b > min(r, g) + 10:
                    return False
    if stage == "return-loot:blank":
        for y in range(614, 637):
            for x in range(821, 844):
                if max(rgb(x, y)) > 95:
                    return False
    return True


def locate_return_panel(image):
    """Return a target in capture coordinates or abstain on any missing cue."""
    if not isinstance(image, (bytes, bytearray)) or not image.endswith(b"\0\0\0\0IEND\xaeB`\x82"):
        return None
    try:
        header = frame_rows(image, 332)
        if header is None:
            return None
        width, height, rows = header
        for stage, x, y, _, patches in STAGES:
            if not _matches(rows, width, height, patches[0]):
                continue
            rest = header if stage == ORDER[0] else frame_rows(image, 686)
            if rest is None:
                return None
            full = rest[2]
            if all(_matches(full, width, height, patch) for patch in patches[1:]) and _clear_target(full, width, height, stage):
                return round(x*width/1280), round(y*height/720), width, height, stage
    except (struct.error, ValueError, zlib.error):
        return None
    return None
