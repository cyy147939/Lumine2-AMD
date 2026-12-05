"""Locate the left option only on a two-sided Companion selection story ballot."""
from hashlib import blake2s
import struct
import zlib

from .quest_anchor import _glyph_pair_matches, _normalise_roi, frame_rows


# Glyphs in display order from the reviewed letter7-current screenshot. The
# choice percentages change independently and are deliberately excluded.
_LEFT = (196, 325, (
    (-140, 176, 233, 301, 369, -392, -431, 560),  # Travel to Mirage Dragon Island with Fang Chengyi
    (-44, -170, 229, -297, 425, 487, -493, 559),
    (111, -171, -177, -231, -389, -490, 499, 556),
    (112, -172, -201, 242, -327, 425, -453, 561),
    (-75, 110, -133, -172, 233, -305, 427, -433),
    (-169, -298, -305, 360, 427, -486, 552, 561),
    (-42, 263, -325, 370, 397, 465, -523, 558),
    (-105, -172, -197, 333, -359, 369, 461, -467),
    (-73, 143, -231, -298, -429, 490, 545, 561),
))
_RIGHT = (892, 309, (
    (-41, 177, 204, -232, 329, -420, 457, 529),  # Travel to Jingtian Pavilion with Zhuiming
    (79, 174, 178, -229, 296, 370, 558, 595),
    (-43, -137, 237, -298, 307, -393, 433, 545),
    (167, -173, 211, 335, 403, 427, -517, 563),
    (109, -170, 237, -306, -425, -487, 553, 562),
    (-71, -110, -229, 243, -358, -461, 521, -562),
    (-105, 225, 304, 327, 427, -487, 563, 577),
    (-174, 295, 423, 431, -485, 491, 551, 595),
))
_OFFSETS = (0, -1, 1, -2, 2, -3, 3, -4, 4)
_GROUP_OFFSETS = _OFFSETS + (-5, 5, -6, 6, -7, 7, -8, 8, -9, 9, -10, 10, -11, 11,
                            -12, 12, -13, 13, -14, 14, -15, 15)
# The cyan % sign and the four white characters Companion selection on each side.
_LEFT_BALLOT = (170, 191, 286, (
    (-65, 108, 130, -133, -137, 167, 202, -225, -229, 296, 299, 324, 359, 395, 453, 463),
    (134, -140, 201, 262, 301, -328, -388, 394, 454, 529),
    (-6, 72, 107, 113, -175, 198, 241, 390, 465, 518),
    (102, 144, 169, -195, 262, 272, -300, 362, 453, 528),
    (-14, -101, 111, -140, -229, -291, 333, -357, 486, -491),
))
_RIGHT_BALLOT = (1053, 1073, 271, (
    (-34, 76, 102, 130, 139, -168, -229, 233, 292, 299, 327, -366, 390, -394, 431, 461),
    (-40, 75, 114, 173, -233, 274, -300, 366, -432, 498),
    (-8, -16, -43, -101, 167, -229, 295, -357, 423, -463),
    (142, -164, -204, 231, 239, -298, -368, -389, -427, 497),
    (45, 111, 167, -202, 304, 324, -361, -370, 399, 423),
))


def _cyan(rows, x, y):
    r, g, b = rows[y][3*x:3*x+3]
    return b > 120 and b-r > 30 and g-r > 15


def _has_ballot(rows, layout, dx, dy):
    percent, title, top, glyphs = layout
    y = top+dy
    for shift in _GROUP_OFFSETS:
        x, tx = percent+dx+shift, title+dx+shift
        if (not _glyph_pair_matches(rows, x, y, glyphs[0])
                or not all(_glyph_pair_matches(rows, tx+i*19, y, glyph)
                           for i, glyph in enumerate(glyphs[1:]))):
            continue
        # Require coloured numerical ink before the percent sign, at digit
        # height. Its numerical value does not determine the chosen route.
        if (sum(_cyan(rows, x+u, y+v) for u in range(17) for v in range(17)) >= 20
                and sum(any(_cyan(rows, x+u, y+v) for u in range(-52, -2))
                        for v in range(-1, 16)) >= 10):
            return True
    return False


def _option(rows, bubble, ballot):
    bx, by = bubble
    for dy in _OFFSETS:
        for dx in _OFFSETS:
            # The white speech bubble has three distinct dark ellipsis dots.
            y, x = by+dy, bx+dx
            if any(min(rows[y+v][3*(x+u):3*(x+u+1)]) < 170
                   for u, v in ((16, 8), (16, 21), (7, 15), (25, 17))):
                continue
            if any(max(rows[y+16][3*(x+u):3*(x+u+1)]) > 130 for u in (11, 16, 22)):
                continue
            if _has_ballot(rows, ballot, dx, dy):
                return dx, dy
    return None


def _known_text(rows, layout, offset):
    x, y, glyphs = layout
    dx, dy = offset
    return all(_glyph_pair_matches(rows, x+20*i+dx, y+dy, glyph)
               for i, glyph in enumerate(glyphs))


def _label_fingerprint(rows, x, y, direction):
    # Labels on this ballot align to the adjacent bubble on a 20px CJK grid.
    # Require contiguous glyphs with empty space beyond their outer edge.
    letters = []
    end = False
    for n in range(14):
        start = x+20*n*direction
        blocks = [0]*25
        for v in range(20):
            line = rows[y+v]
            for u in range(20):
                i = 3*(start+u)
                ink = line[i:i+3]
                if min(ink) >= 143 and max(ink)-min(ink) < 48:
                    blocks[v//4*5+u//4] += 1
        count = sum(blocks)
        if count <= 3:
            end = True
            continue
        if end or not 22 <= count <= 205:
            return None
        # Coarse stroke density preserves each character and reduces changes
        # from the moving scene behind the translucent choice button.
        letters.append(bytes((v >= 3) + (v >= 7) for v in blocks))
    if not end or len(letters) < 2:
        return None
    return b"".join(letters)


def locate_route_choice(png):
    """Return the selected left ballot's point and a signature for recapture verification."""
    if not isinstance(png, (bytes, bytearray)) or not png.endswith(b"\0\0\0\0IEND\xaeB\x60\x82"):
        return None
    try:
        decoded = frame_rows(png, 355)
    except (ValueError, zlib.error, struct.error):
        return None
    if decoded is None:
        return None
    w, h, rows = decoded
    left = _normalise_roi(rows, w, h, 80, 278, 428, 355)
    lo = _option(left, (390, 318), _LEFT_BALLOT)
    if lo is None:
        return None
    right = _normalise_roi(rows, w, h, 840, 263, 1180, 349)
    ro = _option(right, (848, 303), _RIGHT_BALLOT)
    if ro is None:
        return None
    ltext = _label_fingerprint(left, 356+lo[0], 325+lo[1], -1)
    rtext = _label_fingerprint(right, 892+ro[0], 309+ro[1], 1)
    if not ltext or not rtext:
        return None
    if (len(ltext) == 9*25 and len(rtext) == 8*25
            and _known_text(left, _LEFT, lo) and _known_text(right, _RIGHT, ro)):
        signature = "story-route:fang-chengyi"
    else:
        signature = "story-route:" + blake2s(ltext+b"\xff"+rtext, digest_size=12).hexdigest()
    return round((406+lo[0])*w/1280), round((334+lo[1])*h/720), w, h, signature


def is_route_choice(png):
    return locate_route_choice(png) is not None
