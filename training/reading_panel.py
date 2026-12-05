"""Find a blank dismissal target on the game's single-page letter viewer."""
import struct
import zlib

from .quest_anchor import _glyph_pair_matches, _normalise_roi, frame_rows


DISMISS = "reading-panel-dismiss"
_PNG_END = b"\x00\x00\x00\x00IEND\xaeB\x60\x82"
# Click a blank area to close, seven independently checked characters above the paper.
_CLOSE_HINT = (
    (-76, -104, 111, -199, 234, 239, 359, -394, -450, 492, 520, 529),
    (-103, 139, 143, -260, -264, 307, 389, -399, -451, -456, 465, 517),
    (-77, -131, 137, 144, 263, 270, -299, -455, -460, -464, 517, 521),
    (-7, 73, -133, -140, 199, 209, -291, 330, 389, -398, -425, 460),
    (-6, -101, -137, -195, -208, -257, 274, 297, 391, 453, 530, 559),
    (-11, -37, 77, -137, 172, 198, -271, -291, 331, 337, 455, 517),
    (-5, -14, 71, 76, 165, -201, -227, -295, -355, -393, 459, 528),
)
# Footer 1/1 on the reviewed viewer. Check both digits as well as the slash.
_SINGLE_PAGE = (
    0, 0x40000, 0x60000, 0x6060180, 0x7060180, 0x38201e0, 0x3e301e0, 0x1b100d8,
    0x18100c0, 0x18180c0, 0x18180c0, 0x18080c0, 0x18080c0, 0x180c0c0, 0x18040c0,
    0x18060c0, 0x18060c0, 0x18060c0, 0x18060c0, 0x1002080, 0x3000, 0,
)


def _page_one_of_one(rows, x, y):
    actual = [sum(1 << u for u in range(30) if min(row[(x+u)*3:(x+u+1)*3]) >= 145)
              for row in rows[y:y+len(_SINGLE_PAGE)]]
    for mask in (0x3ff, 0xffc00, 0x3ff00000):
        overlap = sum((a & b & mask).bit_count() for a, b in zip(actual, _SINGLE_PAGE))
        union = sum(((a | b) & mask).bit_count() for a, b in zip(actual, _SINGLE_PAGE))
        if overlap < .66*union:
            return False
    return True


def locate_reading_dismiss(image, *, foreground=True):
    """Return a dark, unoccupied point outside the paper, only when dismissal is explicit."""
    if not foreground or not isinstance(image, (bytes, bytearray)) or not image.endswith(_PNG_END):
        return None
    try:
        decoded = frame_rows(image, 42)
    except (ValueError, struct.error, zlib.error):
        return None
    if decoded is None:
        return None
    w, h, rows = decoded
    header = _normalise_roi(rows, w, h, 565, 14, 716, 42)
    if not any(all(_glyph_pair_matches(header, 570+20*i+dx, 18+dy, pairs)
                   for i, pairs in enumerate(_CLOSE_HINT))
               for dy in (0, -1, 1, -2, 2) for dx in (0, -1, 1, -2, 2)):
        return None
    # Only a candidate letter needs the footer or a full, intact set of rows.
    try:
        decoded = frame_rows(image, 720)
    except (ValueError, struct.error, zlib.error):
        return None
    if decoded is None:
        return None
    w, h, rows = decoded
    footer = _normalise_roi(rows, w, h, 620, 677, 660, 706)
    if not any(_page_one_of_one(footer, 624+dx, 680+dy)
               for dy in (0, -1, 1, -2, 2) for dx in (0, -1, 1, -2, 2)):
        return None

    def pixel(x, y):
        i = round(x*w/1280)*3
        return rows[round(y*h/720)][i:i+3]

    # Paper edges should bracket the page at three separate heights.
    for y in (214, 364, 510):
        if any(sum(pixel(inside,y))-sum(pixel(outside,y)) < 180
               for inside, outside in ((382,324), (882,936))):
            return None
    # This box lies to the right of the entire viewer by >70 px, above its
    # bottom-right menu. Inspect every source pixel in the target surround.
    left, right = round(984*w/1280), round(1016*w/1280)
    top, bottom = round(244*h/720), round(276*h/720)
    if any(max(row[left*3:(right+1)*3]) > 100 for row in rows[top:bottom+1]):
        return None
    return round(1000*w/1280), round(260*h/720), w, h, DISMISS
