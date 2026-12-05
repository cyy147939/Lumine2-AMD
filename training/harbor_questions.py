"""Recognise the two verified layouts of the Zhenhai Bay “What should I ask?” conversation."""
import struct
import zlib

from .quest_anchor import _glyph_pair_matches, _normalise_roi, frame_rows


LABELS = {"harbor-island": "About Mirage Dragon Island", "harbor-mirage": "About the mirage",
          "harbor-finish": "No more questions"}

# Contrast pairs from the visible character strokes on the 720p reference
# layout. Each line must match except for at most one glyph under the cursor.
_PROMPT = (
    (565, (460, 305, -48, 433, -9, -197, 232, 109, -453, -365)),
    (587, (145, 271, -233, 429, 300, -369, -173, -518, 72, 47)),
    (616, (-514, 298, 420, 164, -4, -225, 292, 272, -12, 525)),
    (662, (393, 357, 519, -112, 236, 400, -15, 163, 76, 167)),
)
_MIRAGE = (
    (922, (204, -484, -321, -74, -390, -302, -168, -37, 45, 229)),
    (944, (-454, -230, 360, 105, -257, -66, -237, 101, 304, 109)),
    (965, (332, -419, -38, -423, 130, 109, -291, -521, 460, -74)),
    (985, (-353, -394, -105, 264, 269, -101, 450, -109, -225, -358)),
    (1004, (-261, 398, -359, 486, -35, 394, -10, 46, 449, 206)),
    (1025, (-193, 397, 393, 207, 267, -418, -73, 401, -45, -98)),
)
_ISLAND = (
    (922, (202, -302, -166, 486, -74, 207, 369, 357, 362, -494)),
    (944, (-422, 520, -230, 297, -66, 291, 104, -205, 303, 108)),
    (965, (321, -65, 396, 392, 172, -8, 198, -518, 194, -301)),
    (985, (-136, -422, -132, 205, 328, -493, -299, -385, 225, -5)),
    (1004, (108, -6, 165, 526, -291, -421, -425, -269, 200, -73)),
)
_FINISH = (
    (922, (-481, 397, 388, 200, -236, 490, 209, 290, 303, -193)),
    (944, (-489, 293, -66, -361, -137, -205, 514, -417, 163, -9)),
    (1005, (-70, -328, -492, -197, 226, 422, -324, 514, -34, 105)),
    (1025, (431, 303, 395, 107, -130, 482, 258, 204, -10, -523)),
    (1044, (-71, -170, 132, 141, -487, 522, 298, -392, -44)),
)


def _matches(rows, y, glyphs):
    for dy in (0, -1, 1):
        for dx in (0, -1, 1):
            if sum(_glyph_pair_matches(rows, x+dx, y+dy, pairs)
                   for x, pairs in glyphs) >= len(glyphs)-1:
                return True
    return False


def locate_harbor_question(image, asked):
    if not isinstance(image, (bytes, bytearray)) or not image.endswith(b"\x00\x00\x00\x00IEND\xaeB\x60\x82"):
        return None
    try:
        decoded = frame_rows(image, 642)
    except (ValueError, struct.error, zlib.error):
        return None
    if decoded is None:
        return None
    w, h, rows = decoded
    prompt = _normalise_roi(rows, w, h, 563, 615, 684, 640)
    if not _matches(prompt, 617, _PROMPT):
        return None
    options = _normalise_roi(rows, w, h, 920, 325, 1064, 496)
    if (_matches(options, 328, _MIRAGE) and _matches(options, 401, _ISLAND)
            and _matches(options, 474, _FINISH)):
        stage, y = "harbor-finish", 483
    elif _matches(options, 401, _MIRAGE) and _matches(options, 474, _ISLAND):
        stage, y = ("harbor-island", 483) if "harbor-island" not in asked else ("harbor-mirage", 410)
    else:
        return None
    if stage in asked:
        return None
    return round(1030*w/1280), round(y*h/720), w, h, stage
