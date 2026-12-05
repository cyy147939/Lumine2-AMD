"""Read the initial on-screen stele objective; this recogniser offers no action."""
import struct
import zlib

from .port_prompt import _SELECTION, _WRITE_SELECTION
from .quest_anchor import _glyph_pair_matches, _normalise_roi, frame_rows

DESCRIPTION = "Mirage Dragon Appears · Clear debris from the stele, Inspect stele(0/4), Waiting for puzzle input"

# The separate morning visit's real HUD is the only design reference.
# Read the main-quest tag, quest name, both wrapped objective lines and /4.
GLYPHS = (
    (219, 151, (-108, 118, 167, 170, 181, -211, 218, -236, -248, -252, 299, 377, 381, 426, 431, 476)),
    (93, 181, (-38, 46, -75, 130, -134, 143, -152, 199, 249, -298, 312, 326, -333, 375, -422, 464)),
    (127, 181, (-44, 102, -180, 229, -236, 243, 246, 301, -308, 356, 361, -398, -404, 432, 438, 441)),
    (87, 204, (36, 56, -71, -117, 132, 152, 171, -226, 264, 270, 275, 279, -300, 356, -370, 406)),
    (119, 204, (-40, -66, -102, -108, -150, 205, 216, -246, -260, -268, 311, 325, 328, 407, 410, 413)),
    (202, 204, (-20, -35, 55, -65, -113, -154, 162, -175, -198, -241, -303, 327, -343, -369, 435, 440)),
    (87, 225, (-38, 104, -134, 171, 174, 194, -200, -228, 234, -263, 328, -356, -417, 421, 451, 492)),
    (124, 225, (66, -77, -103, 143, 169, 193, 230, 265, -271, -291, -295, 336, 356, 363, 425, 463)),
)


def _zero(rows, dx, dy):
    # Require both side strokes, closed top/bottom, and a *hollow* centre.
    # A changed numerator is unknown; no other progress value is inferred.
    bright = ((116,228),(117,228),(114,230),(119,230),(114,233),(120,233),
              (114,236),(119,236),(115,238),(118,238))
    dark = ((116,229),(116,231),(117,232),(116,233),(117,234),(117,235),(116,236))
    def luma(x, y):
        i = 3 * (x+dx)
        r, g, b = rows[y+dy][i:i+3]
        return (r + 2*g + b) // 4
    return min(luma(x, y) for x,y in bright) - max(luma(x, y) for x,y in dark) >= 65


def stele_zero_visible(image):
    if not isinstance(image, (bytes, bytearray)) or not image.endswith(b"\0\0\0\0IEND\xaeB`\x82"):
        return False
    try:
        hud = frame_rows(image, 250)
        if hud is None:
            return False
        w, h, raw = hud
        rows = _normalise_roi(raw,w,h,83,148,253,248)
        found = any(all(_glyph_pair_matches(rows,x+dx,y+dy,pairs) for x,y,pairs in GLYPHS)
                    and _zero(rows,dx,dy)
                    for dx,dy in ((0,0),(-1,0),(1,0),(0,-1),(0,1)))
        if not found:
            return False
        # Yield to any locally recognised F keycap even if its label is new
        # or no matching clickable quest anchor is present.
        lower = frame_rows(image, 556)
        if lower is None:
            return False
        keys = _normalise_roi(lower[2],w,h,1004,510,1041,549)
        for x,y,pairs in (_SELECTION[0], _WRITE_SELECTION[0]):
            if any(_glyph_pair_matches(keys,x+dx,y+dy,pairs)
                   for dx in (0,-1,1,-2,2) for dy in (0,-1,1,-2,2)):
                return False
    except (ValueError, struct.error, zlib.error):
        return False
    return True
