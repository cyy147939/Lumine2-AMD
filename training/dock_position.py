"""Confirm a stationary ferry passenger at the reviewed in-game map position."""
import struct
import zlib

from .quest_anchor import _glyph_pair_matches, _normalise_roi, frame_rows


# Fixed minimap numerals in the recorded 853,843 dock HUD. A one-unit
# rounding difference in either direction of the observed 852/853,842/843
# readings is admitted only for the final numeral in that axis.
_PREFIX = (
    (1133, (-34, 68, 69, 104, 130, 136, -166, -196, -197, 199, 259, 264, 290, -358, 360, 387, 389, 391)),
    (1142, (-6, -33, -65, 68, 70, 71, -161, -193, 196, 197, -231, -295, -321, 328, -357, 387, 390, 391)),
    (1165, (-34, -35, 68, 69, -97, 104, 130, -166, 168, -196, -197, 259, 264, 290, -327, -358, 387, 391)),
    (1173, (-38, -39, -70, 104, -132, -133, 168, -195, 197, 200, -226, -258, -262, -263, 323, 325, 360, 392)),
)
_THREE_X = (-34, -35, 68, 69, -97, 104, 130, -134, 136, -195, -197, -289, 296, -358, 360, 387, 390, 391)
_THREE_Y = (-34, -35, -65, 68, -102, 130, -134, 168, -196, -197, -289, 296, -321, -327, -356, -358, 387, 391)
_TWO = (-35, -37, -66, 69, 99, -135, -229, 231, -259, 262, -290, -356, -358, -359, 386, 387, 390, 391)


def at_boarding_pier(image):
    if not isinstance(image, (bytes, bytearray)):
        return False
    try:
        decoded = frame_rows(image, 151)
    except (ValueError, struct.error, zlib.error):
        return False
    if decoded is None:
        return False
    w, h, rows = decoded
    box = _normalise_roi(rows, w, h, 1128, 132, 1197, 151)
    for dx in (0, -1, 1):
        if (all(_glyph_pair_matches(box, x+dx, 134, pairs) for x, pairs in _PREFIX)
                and all(_glyph_pair_matches(box, x+dx, 134, three) or _glyph_pair_matches(box, x+dx, 134, _TWO)
                        for x, three in ((1151, _THREE_X), (1183, _THREE_Y)))):
            return True
    return False
