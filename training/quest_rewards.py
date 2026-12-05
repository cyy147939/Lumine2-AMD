"""Recognise the two explicitly dismissible stages of the quest completion screen."""
import struct
import zlib

from .quest_anchor import _glyph_pair_matches, _normalise_roi, frame_rows

ITEMS = "quest-reward:items"
RECAP = "quest-reward:recap"
LABELS = {ITEMS: "Continue after reward", RECAP: "Close quest recap"}
_PNG_END = b"\x00\x00\x00\x00IEND\xaeB\x60\x82"

# Four independent stroke patches of the gold Quest complete title.
_GOLD_TITLE = (
    (528, 206, (21, -39, -167, 213, 243, 336, 337, -357, -389, 399, -451, -577, 586, 709, -790, -794)),
    (611, 222, (-76, -77, -82, -85, -346, -407, -468, -530, -591, 600, 601, -652, -712, 720, -770, 779)),
    (743, 206, (-67, 135, 152, -172, 193, -266, 278, -328, 336, 337, -389, 393, 648, 708, -713, 816)),
    (801, 214, (-18, -78, -139, -200, -260, 312, 336, 406, 457, 500, -590, 594, -684, 720, -724, -725)),
)

# Six glyphs shared by both footers: Click the blank area.
_BLANK_HINT = (
    (-105, -109, 143, 171, 295, 303, -363, -389, 399, 425, -483, -514, -519, 521, 525, 561),
    (75, -137, -141, -167, -265, -301, -306, -322, 360, -393, -493, 497, -515, 529, 552, 554),
    (-41, -110, 172, 173, 177, -195, 197, 260, 303, 327, -361, -457, -520, 553, 557, 561),
    (-41, -103, 137, -166, -174, -227, 241, -259, 261, -271, 273, -329, 389, -399, 401, 560),
    (-100, -104, -106, 140, 166, -173, -356, -361, -420, -492, -493, -497, 549, 554, 557, 561),
    (77, -107, 113, 133, -171, 207, -227, -257, 262, 337, -387, -397, -486, 525, 551, 595),
)

# First-stage suffix Resume.
_CONTINUE = (
    (111, 133, 143, 178, -225, -257, 303, -363, 431, 454, 466, -482, 515, 556, 557, 561),
    (-69, 77, 173, -195, -198, -234, 294, 305, -332, -354, -424, -427, 461, -483, 516, -522),
)

# Recap suffix Close panel.
_CLOSE = (
    (-69, -107, 109, -139, 141, -199, -328, -355, 364, 365, 369, 388, 389, 425, -517, -548),
    (-143, 145, 197, -233, 273, 293, 300, 302, -399, 401, 453, -483, -515, 517, -527, 529),
    (-43, -72, 111, 171, -197, 270, 297, -356, 420, -427, 429, 435, -485, -517, 525, -555),
    (201, -231, -259, 357, 361, 365, 369, 389, 397, 433, -483, -490, -515, 549, 561, 592),
)

# The separate View details control above the recap footer.
_DETAIL_HINT = (
    (599, 563, (-133, -164, -234, 295, 301, -356, -361, 419, 427, -502, 548, 549, 553, -643, -652, -661)),
    (625, 563, (-182, 195, -230, -262, 291, -308, -361, -374, -392, 426, -435, -438, 564, -614, -646, 660)),
    (650, 563, (-163, -180, -181, -208, 229, -290, 339, -364, -368, 391, 402, -417, -493, 610, 625, 657)),
    (675, 563, (-169, -180, -207, 214, 268, 273, -278, 354, -358, -400, -401, 427, -617, -625, 651, -657)),
)


def _matches(rows, layout):
    return all(_glyph_pair_matches(rows, x, y, pairs) for x, y, pairs in layout)


def _footer(rows, left, suffix):
    return all(_glyph_pair_matches(rows, left + i*20, 655, pairs)
               for i, pairs in enumerate(_BLANK_HINT + suffix))


def _three_reward_tiles(rows, w, h):
    # Each of the three distinct item tiles has a bright rarity stripe above
    # the neutral panel. Sample on both sides of each tile, away from its icon.
    for x in (524, 567, 617, 659, 709, 750):
        col = round(x*w/1280)*3
        stripe = rows[round(450*h/720)][col:col+3]
        below = rows[round(456*h/720)][col:col+3]
        if sum(stripe)-sum(below) < 120:
            return False
    return True


def _blank(rows, w, h, x, y):
    left = round((x-12)*w/1280)*3
    right = (round((x+12)*w/1280)+1)*3
    area = b"".join(row[left:right] for row in rows[round((y-12)*h/720):round((y+12)*h/720)+1])
    for i in range(3):
        channel = area[i::3]
        if min(channel) < 38 or max(channel) > 114 or max(channel)-min(channel) > 22:
            return False
    return True


def locate_quest_reward(image):
    """Return the verified blank point for a particular stage in capture coordinates."""
    if not isinstance(image, (bytes, bytearray)) or not image.endswith(_PNG_END):
        return None
    try:
        decoded = frame_rows(image, 253)
        if decoded is None:
            return None
        w, h, rows = decoded
        title = _normalise_roi(rows, w, h, 515, 201, 836, 252, pixel_centres=True)
        if not _matches(title, _GOLD_TITLE):
            return None
        decoded = frame_rows(image, 720)
    except (ValueError, struct.error, zlib.error):
        return None
    if decoded is None:
        return None
    w, h, rows = decoded
    footer = _normalise_roi(rows, w, h, 539, 654, 743, 677, pixel_centres=True)
    if _footer(footer, 560, _CONTINUE) and _three_reward_tiles(rows, w, h):
        x, y, stage = 640, 594, ITEMS
    elif _footer(footer, 540, _CLOSE):
        detail = _normalise_roi(rows, w, h, 598, 562, 700, 588, pixel_centres=True)
        if not _matches(detail, _DETAIL_HINT):
            return None
        x, y, stage = 315, 628, RECAP
    else:
        return None
    if _blank(rows, w, h, x, y):
        return round(x*w/1280), round(y*h/720), w, h, stage
    return None

