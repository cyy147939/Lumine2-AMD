"""Locate a verified objective in the Sword of Justice Main quest HUD.

Input is the lossless RGB PNG produced by game_window.capture. An unfamiliar
capture layout, marker, tab or link yields no click location.
"""
import struct
import zlib
from collections import Counter


# Binary glyph outlines sampled from the confirmed in-game marker and Main quest badge.
_MARKER = (0x80, 0x1c0, 0x7e0, 0xf70, 0x1e38, 0x3c3c, 0x781e, 0x7c1e,
           0x3e3e, 0x3e7c, 0x1ff8, 0x1ff8, 0xff0, 0xff0, 0x7e0, 0x3e0,
           0x3c0, 0x3c0, 0x180, 0x80)
_BADGE = (0, 0x18c0000, 0x18c0000, 0x8c07f8, 0xfc600c8, 0x820080,
          0x830088, 0x1ffe0f88, 0x420088, 0x7e20088, 0x6020088, 0x2021088,
          0x1c23ffe, 0x3020000, 0, 0)
_BADGE_ALT = (0, 0x80000, 0x10c0000, 0x8c0fe0, 0xf8c00f8, 0xa20080,
              0x820080, 0x1ffd0c90, 0xfc0f90, 0x7e40080, 0xfe40080,
              0x2040080, 0x3443fd8, 0x384000e, 0x3000000, 0)

# The confirmed three-character gold objective Maritime Trade Office is also rendered
# without an underline on bright outdoor HUDs. Never infer this target
# from the title badge alone.
_MARKET_TEXT = (0, 0x60, 0xfc0040800c0, 0xc3c06080000, 0xc0002363fff,
                0xce01f30005f, 0xc0011bc07c0, 0xc4010a004fc,
                0xcdc12bf044c, 0xcc417b7044c, 0xcf410aa044c,
                0xcfc10a2064c, 0xc041ca30440, 0xc001fb10040,
                0xe0000300040, 0x40000000040)
_MARKET_ID = "market-office"
_GUARDS_ID = "follow-market-guards"
_GIFT_ID = "inspect-fang-gift"
_MASTERS_ID = "greet-two-masters"
_WRITE_ID = "write-wuqing-letter"
_BOARD_ID = "board-fusheng-ferry"
# Inspect the gift from Fang Chengyi: the gold verb, the NPC name and the end of the
# white instruction. Avoid the pointer position over the middle character.
_GIFT_TEXT = (
    (87, 204, (-7, -23, 40, -54, 56, -74, -90, -115, -140, -156,
               -181, 189, -259, -275, 294, 310, -330, 374, 411, 438)),
    (119, 204, (-6, -24, 58, -76, -118, 136, 138, 140, -147, -149,
                -154, 187, -197, 262, 293, -322, -360, 362, -374, 382)),
    (150, 204, (-7, -10, -36, 44, 71, 106, -130, -132, 163, 166, 203,
                -229, -234, 267, -323, 361, 387, 390, -394, 427)),
    (195, 204, (78, 90, 126, -143, 153, -155, -186, 189, 220, 238,
                -249, 251, -280, 282, -285, 302, -342, -347, 381, 408)),
)
# Greet the two sect leaders: the gold verb and both white pairs that identify the NPCs.
_MASTERS_TEXT = (
    (87, 204, (-5, 43, 85, 90, -105, -118, -130, 138, 183, -197, 202,
               -226, 260, 298, 312, -322, 341, 355, 362, 371, 382, 412)),
    (119, 204, (-114, -130, -132, -145, -150, 156, 166, 173, 184, -246,
                -274, 296, -338, -345, -349, -362, 396, 405, 407, 409, 411, 413)),
    (149, 204, (-8, -11, 44, -68, 73, -99, 101, 132, -168, -170, 204,
                -232, 234, -261, -263, 298, -323, -328, 356, 362, -392, 426)),
)
# Write a letter to Wuqing. Match the named NPC, the full gold writing objective,
# and the white prefix. The gold link starts after the NPC name.
_WRITE_TEXT = (
    (87, 204, (-40, 68, 74, -98, -103, -161, 165, 168, 231, 234, 260, 290, -294, 328, -353, 356, 364, -390, 424, 427)),
    (103, 204, (-36, -39, 73, 76, 135, -171, -193, -196, 233, 237, 262, -291, 296, 325, -359, -365, 388, 418, 425, 428)),
    (119, 204, (-2, 36, -40, 76, -97, -102, -165, 206, 225, 228, -262, -265, 268, 324, -331, 359, -386, -394, 452, 460)),
    (135, 204, (-34, 42, 45, 70, -97, -105, -132, 139, 168, -202, -227, 261, 268, -295, -298, -321, 355, 363, -393, 458)),
    (151, 204, (-172, -196, -198, -199, -200, -201, -202, -203, -204, -205, 230, 232, 233, 234, 235, 236, 237, 238, 258, 260)),
    (167, 204, (-3, 37, -75, -98, -136, -163, -166, 170, 174, -193, -235, -258, 293, 297, 300, -354, 359, -363, 388, 428)),
    (182, 204, (-10, 38, -68, -77, 133, -163, 205, -225, 229, -232, -291, -295, 325, 330, 334, 360, -364, -387, 421, 425)),
)
# Board the ferry boat on the pier. Only Ferry is gold; the adjacent white text
# distinguishes boarding from earlier objectives that lead to the ferry.
_BOARD_TEXT = (
    (87, 204, (-35, 42, 70, -100, 107, -135, -201, 230, 258, -264,
               270, 298, -324, -359, 389, 393, 396, 417)),
    (103, 204, (-6, 103, -138, -166, 172, 200, 202, 263, -326, -331,
                -354, -357, -360, 388, 391, 394, 396, 398)),
    (119, 204, (67, 76, 102, -106, -132, 162, 168, 171, 197, 259,
                -263, -266, 293, 300, -329, -355, 385, 423)),
    (135, 204, (-102, -105, 135, 139, 164, -170, 171, 196, 203, -227,
                228, 260, -263, -265, -291, 325, 328, 331)),
    (151, 204, (-7, 40, -70, -130, 135, -138, -193, 195, -198,
                -205, 258, 263, 269, 289, -294, 327, -358, 423)),
    (167, 204, (-6, -9, -68, 71, 74, 165, -195, -201, 231, 235,
                238, 257, 261, 298, 324, 328, 387, 426)),
)
_NAMED_VERBS = ((_GIFT_ID, _GIFT_TEXT, (87, 103), 101),
                (_MASTERS_ID, _MASTERS_TEXT, (87, 103), 101),
                (_WRITE_ID, _WRITE_TEXT, (135, 151, 167, 182), 165),
                (_BOARD_ID, _BOARD_TEXT, (119, 135), 132))
# A bag panel keeps the left quest HUD visible but replaces the mini-map
# menu and its Esc keycap. Both top-right glyphs must remain visible in
# the free world. These contrast pairs use the same format as the F label.
_WORLD_MENU = (
    (1226, 16, (-10, -41, -104, 146, -227, -239, -258, -289, 295, 326,
                357, -392, -405, -430, -467, 473, 504, 535, 548, 550, 555, 564, 566, 594)),
    (1212, 3, (-67, 100, 102, -106, -113, -137, -143, 196, 198, -265, 332)),
)
# The dialogue toolbar shows Automatic, x speed, and Pause at the same time. Use
# local stroke contrast for the three controls, away from their spinner
# and keyboard shortcuts, on both dark and bright cutscene backgrounds.
_DIALOGUE_CONTROLS = (
    (931, 25, (-105, 167, 169, -177, -184, -203, 210, 238, 250, 265,
               -330, 338, -361, -399, 410, -420, 454, -462, 485, -488)),
    (1016, 24, (73, -138, -140, 175, 181, 205, -240, 275, -330, 369,
                395, -412, -453, -458, 493, 495, 501, -529, 532, -554)),
    (1041, 24, (-13, -76, 143, 145, 147, -200, -204, -208, -210, 275,
                -304, 326, -332, -360, 367, 369, 371, -387, 521, 526)),
    (1164, 24, (-16, 112, 141, -171, -194, -207, 237, 241, -293, 300,
                305, 355, 369, -389, 400, 456, -489, -492, 522, -581)),
    (1187, 24, (-49, -73, -100, 109, 115, -131, -143, 178, 197, -201,
                -226, 268, 293, 372, -395, -397, 458, 517, -556, 581)),
)
# The gate changes the objective to Follow the guards to the Maritime Trade Office. Match both its gold
# Guards link and the adjacent white Go to, sampled at the two known HUD sizes.
_GUARD_WORDS = (
    ((0, 0x60, 0x38000c0, 0xc03fc0, 0x18383e, 0x4080c02, 0x1f803f3,
      0x3080312, 0x30803f0, 0x10800f0, 0x3fff07d0, 0x3f06f0,
      0x7180218, 0xe0c0718, 0xc040018, 0x20010),
     (0, 0x200, 0x100220, 0x6180020, 0x87ff8, 0x1c04007e, 0x7901860,
      0x6181a7c, 0x16081a40, 0x1f8c1a58, 0x60e1840, 0x6081858,
      0x16081840, 0x1fe81844, 0x80840, 0x80800)),
    ((0, 0x60, 0x1c008c0, 0x741fc6, 0x8183e, 0x7880103, 0xf8033a,
      0x1880318, 0x18803f8, 0x1f8c0018, 0x3fff87f8, 0x880218,
      0x30c0308, 0x60407f8, 0x4020018, 0x10018),
     (0, 0x80100, 0x1880110, 0x10c0080, 0x63ffe, 0x1f890002,
      0x16c0432, 0x10405a6, 0xf0605a6, 0x11e605a6, 0x10505b6,
      0x1040526, 0x1f840426, 0x760636, 0x40420, 0x40400)),
)


def frame_rows(image, end):
    """Decode original RGB rows through end, measured in the canonical 720p HUD."""
    if not 1 <= end <= 720:
        return None
    if not image.startswith(b"\x89PNG\r\n\x1a\n") or image[12:16] != b"IHDR" or len(image) < 33:
        return None
    w, h, depth, color, compression, filtering, interlace = struct.unpack_from(">IIBBBBB", image, 16)
    if (not (540 <= h <= 1440 and abs(w/h - 16/9) <= .035)
            or (depth, color, compression, filtering, interlace) !=
            (8, 2, 0, 0, 0)):
        return None
    count = min(h, max((end*h + 719)//720, round((end-1)*h/720)+1))
    limit = count * (1 + w * 3)
    raw = bytearray()
    cursor = 8
    decoder = zlib.decompressobj()
    while len(raw) < limit and cursor + 12 <= len(image):
        size, kind = struct.unpack_from(">I4s", image, cursor)
        if size > len(image) - cursor - 12:
            return None
        if kind == b"IDAT":
            raw.extend(decoder.decompress(memoryview(image)[cursor+8:cursor+8+size], limit-len(raw)))
        cursor += size+12
    stride = w * 3 + 1
    if len(raw) != limit or any(raw[::stride]):
        return None
    view = memoryview(raw)
    rows = [view[y*stride+1:(y+1)*stride] for y in range(count)]
    return w, h, rows


def _normalise_roi(rows, w, h, left, top, right, bottom, *, pixel_centres=False):
    # Existing 1279/1280 captures share the same integer left-hand layout.
    if h == 720 and (w == 1280 or (w == 1279 and not pixel_centres)):
        return rows
    # The centred full-screen reward overlay scales as a texture. Its sample
    # points lie at pixel centres, unlike the left-aligned in-world HUD.
    def source(n, size, canonical):
        return int((n+.5)*size/canonical) if pixel_centres else round(n*size/canonical)
    xs = [source(x, w, 1280)*3 for x in range(left, right)]
    prefix = bytes(left*3)
    result = [None] * bottom
    for y in range(top, bottom):
        row = rows[source(y, h, 720)]
        result[y] = prefix + b"".join(row[i:i+3] for i in xs)
    return result


def _top_rows(image):
    decoded = frame_rows(image, 244)
    if decoded is None:
        return None
    w, h, rows = decoded
    menu_rows = _normalise_roi(rows, w, h, 1205, 0, 1264, 46)
    if not any(all(_glyph_pair_matches(menu_rows, x+dx, y+dy, pairs)
                   for x, y, pairs in _WORLD_MENU)
               for dy in range(-1, 2) for dx in range(-1, 2)):
        return None
    rows = _normalise_roi(rows, w, h, 72, 133, 364, 244)
    # The badge fill is opaque and identical across outdoor and indoor
    # backgrounds. Its chromaticity provides a reference for global dimming.
    gains = Counter()
    for y in range(146, 171, 2):
        for x in range(139, 332, 2):
            r, g, b = rows[y][3*x:3*x+3]
            if 109 <= r <= 199 and abs(g-r*139/156) < 3 and abs(b-r*72/156) < 4:
                gains[r] += 1
    if gains:
        reference, count = gains.most_common(1)[0]
        if count >= 12 and abs(reference-156) > 5:
            table = bytes(min(255, round(v*156/reference)) for v in range(256))
            rows = list(rows)
            for y in range(133, 244):
                rows[y] = bytes(rows[y][:364*3]).translate(table)
    return w, h, rows


def _glyph(rows, width, reference, xs, ys, bright, tolerance):
    left = xs.start
    right = xs.stop + width - 1
    masks = {}
    for y in range(ys.start, ys.stop + len(reference) - 1):
        row = rows[y]
        masks[y] = sum(1 << (x-left) for x in range(left, right)
                       if bright(*row[x*3:x*3+3]))
    mask = (1 << width) - 1
    best = None
    for y in ys:
        for x in xs:
            score = 0
            for j, glyph_row in enumerate(reference):
                segment = (masks[y+j] >> (x-left)) & mask
                score += (glyph_row ^ segment).bit_count()
                if score > tolerance:
                    break
            else:
                if best is None or score < best[0]:
                    best = score, x, y
    return None if best is None else best[1:]


def _link_gold(r, g, b):
    return (r-g > 25 and g-b > 40 and
            (r-239)**2 + (g-188)**2 + (b-103)**2 <= 40**2)


def _tinted_gold(r, g, b):
    # The in-game blue pointer halo blends the gold ink toward silver-blue.
    # Its red component decreases as blue increases, but green barely shifts.
    return (_link_gold(r, g, b) or
            (140 <= r <= 238 and abs(g-188-.17*(r-239)) < 22
             and abs(b-103+.80*(r-239)) < 27))


def _hover_link(rows, mx, my):
    candidates = []
    for y in range(my+68, my+76):
        runs = []
        first = last = None
        for x in range(mx-2, mx+246):
            pos = x*3
            top, bottom = rows[y][pos:pos+3], rows[y+1][pos:pos+3]
            if (min(top[0], bottom[0]) < 164 or not _tinted_gold(*top) or not _tinted_gold(*bottom)
                    or max(abs(a-b) for a, b in zip(top, bottom)) > 12):
                continue
            if last is None or x-last > 3:  # Pointer tip can hide up to two interior pixels.
                if last is not None:
                    runs.append((first, last))
                first = x
            last = x
        if last is not None:
            runs.append((first, last))
        for left, right in runs:
            span = right-left+1
            if not 12 <= span <= 170:
                continue
            xs = range(left, right+1)
            strict = sum(_link_gold(*rows[y][x*3:x*3+3]) for x in xs)
            silvery = sum(rows[y][x*3] < 200 and _tinted_gold(*rows[y][x*3:x*3+3]) for x in xs)
            contrast = sum(rows[y][x*3] - rows[y+3][x*3] > 30 for x in xs)
            if strict < 4 or silvery < 5 or contrast < .7*span:
                continue
            ink = sum(_tinted_gold(*rows[t][x*3:x*3+3])
                      for t in range(y-18,y-3) for x in xs)
            if ink >= span:
                candidates.append((left, right, y))
    return candidates[0] if len(candidates) == 1 else None


def _link(rows, marker_x, marker_y):
    # Only accept a two-pixel gold rule beneath the first objective and
    # gold glyphs above it. Text to the right of a white verb can be the link.
    candidates = []
    for y in range(marker_y+68, marker_y+76):
        start = None
        for x in range(marker_x-2, marker_x+246):
            offset = x*3
            colored = (_link_gold(*rows[y][offset:offset+3]) and
                       _link_gold(*rows[y+1][offset:offset+3]))
            if colored:
                if start is None:
                    start = x
                continue
            if start is None:
                continue
            span = x-start
            if 12 <= span <= 170:
                midrange = range(start+2, x-2)
                spill = sum(_link_gold(*rows[t][3*u:3*u+3])
                            for t in (y-2, y+3) for u in midrange)
                ink = sum(_link_gold(*rows[t][3*u:3*u+3])
                          for t in range(y-18, y-3) for u in range(start, x))
                if spill < span//3 and ink >= span:
                    candidates.append((start, x-1, y))
            start = None
    return candidates[0] if len(candidates) == 1 else None


def _soft_gold(r, g, b):
    return r >= 150 and 20 <= r-g <= 77 and 27 <= g-b <= 105 and b <= 147


def _resampled_link(rows, mx, my):
    # Scaling can distribute a two-pixel underline across three rows. Require
    # a continuous golden run, strong contrast on both sides and word ink above.
    candidates = []
    for y in range(my+68, my+76):
        start = None
        for x in range(mx-2, mx+246):
            offset = x*3
            r, g, b = rows[y][offset:offset+3]
            if _soft_gold(r, g, b):
                if start is None:
                    start = x
                continue
            if start is None:
                continue
            width = x-start
            if 12 <= width <= 170:
                inside = range(start, x)
                contrast = sum(rows[y][u*3] - max(rows[y-3][u*3], rows[y+3][u*3]) > 30
                               for u in inside)
                if contrast < .72*width:
                    # An opaque gold rule crossing blue sky can be darker in
                    # green and blue, even while brighter in red over stone.
                    # Verify the same ink spans the row before accepting either
                    # polarity of the RGB edge against each neighbouring row.
                    middle = (start+x)//2
                    paint = rows[y][3*middle:3*middle+3]
                    flat = sum(max(abs(c-ref) for c,ref in zip(rows[y][3*u:3*u+3],paint)) <= 6
                               for u in inside)
                    if flat >= .86*width:
                        contrast = sum(all(max(abs(v-bg) for v,bg in zip(rows[y][3*u:3*u+3],
                                                                         rows[t][3*u:3*u+3])) > 34
                                           for t in (y-3,y+3)) for u in inside)
                ink = sum(_soft_gold(*rows[t][3*u:3*u+3])
                          for t in range(y-18, y-3) for u in inside)
                if contrast >= .72*width and ink >= width:
                    candidates.append((start, x-1, y, contrast/width))
            start = None
    if not candidates:
        return None
    best = max(candidates, key=lambda item: item[3])
    if any(abs(left-best[0]) > 4 or abs(right-best[1]) > 4 for left, right, _, _ in candidates):
        return None
    return best[:3]


def _plain_link(rows, mx, my):
    """Recognise a gold word adjacent to white text on the first objective line."""
    first, last = mx-2, mx+174
    top, bottom = my+52, my+70
    gold = [(x,y) for x in range(first, last) for y in range(top, bottom)
            if _link_gold(*rows[y][x*3:x*3+3])]
    if not gold:
        return None
    left, right = gold[0][0], gold[-1][0]
    width = right-left+1
    glyphs = round(width/15)
    if not (2 <= glyphs <= 6 and abs(width-15*glyphs) <= 5):
        return None
    # Every character must contain stroke edges and pixels of the game's
    # opaque gold ink. A gold-coloured patch behind the HUD is insufficient.
    for i in range(glyphs):
        part = [(x,y) for x,y in gold if i*width <= (x-left)*glyphs < (i+1)*width]
        core = sum(max(abs(v-c) for v,c in zip(rows[y][3*x:3*x+3], (239,188,103))) <= 4
                   for x,y in part)
        if (core < 3 or not 17 <= len(part) <= 135 or len({x for x,y in part}) < 5
                or len({y for x,y in part}) < 9):
            return None
    if sum(_link_gold(*rows[y][3*x:3*x+3])
           for y in (top-3, top-2, bottom+1, bottom+2) for x in range(left,right+1)) > 3:
        return None
    # Require adjacent white instruction text with the scale, row coverage
    # and stroke density of a Chinese character, on either side of the word.
    for start, end in ((max(first,left-19), left-1), (right+2, min(last,right+20))):
        white = [(x,y) for x in range(start,end) for y in range(top,bottom)
                 if min(rgb := rows[y][3*x:3*x+3]) >= 222 and max(rgb)-min(rgb) <= 17]
        if 22 <= len(white) <= 135 and len({x for x,y in white}) >= 8 and len({y for x,y in white}) >= 10:
            return left, right, my+73
    return None


def _thin_hover_link(rows, mx, my):
    """Recover a one-pixel gold underline where the black-and-white cursor crosses it."""
    candidates = []
    for y in range(my+68, my+76):
        def pixel(x, row=y):
            return rows[row][3*x:3*x+3]

        runs = []
        start = None
        for x in range(mx-2, mx+247):
            if x < mx+246 and _tinted_gold(*pixel(x)):
                if start is None:
                    start = x
            elif start is not None:
                runs.append((start, x-1))
                start = None
        for (left, first_end), (second_start, right) in zip(runs, runs[1:]):
            gap = [pixel(x) for x in range(first_end+1, second_start)]
            if not (2 <= len(gap) <= 9 and 20 <= right-left+1 <= 170
                    and min(first_end-left+1, right-second_start+1) >= 5):
                continue
            if (not all(max(c)-min(c) < 20 for c in gap)
                    or not any(max(c) < 70 for c in gap) or not any(min(c) > 205 for c in gap)):
                continue
            stroke = [*range(left, first_end+1), *range(second_start, right+1)]
            if (sum(_link_gold(*pixel(x)) for x in stroke) < 3
                    or sum(pixel(x)[0] < 200 for x in stroke) < 5):
                continue
            edge = sum(all(max(abs(a-b) for a,b in zip(pixel(x),pixel(x,t))) > 35
                           for t in (y-1,y+1)) for x in stroke)
            letters = sum(_tinted_gold(*pixel(x,t)) for x in stroke for t in range(y-18,y-3))
            if edge >= .85*len(stroke) and letters >= len(stroke):
                candidates.append((left,right,y))
    return candidates[0] if len(candidates) == 1 else None


def _signature(rows, marker_x, left, right, y):
    # Normalised word shape permits slight shifts and anti-alias differences.
    bits = 0
    for v in range(16):
        row = rows[y-19+v]
        for u in range(32):
            x = left-2 + round(u*(right-left+4)/31)
            rgb = row[3*x:3*x+3]
            if _soft_gold(*rgb) or _tinted_gold(*rgb):
                bits |= 1 << (v*32+u)
    return f"{left-marker_x}:{right-left+1}:{bits:0128x}"


def same_quest(first, second):
    if first is None or second is None:
        return False
    known = (_MARKET_ID, _GUARDS_ID, _GIFT_ID, _MASTERS_ID, _WRITE_ID, _BOARD_ID)
    if first in known or second in known:
        return first == second
    ax, aw, ab = first.split(":")
    bx, bw, bb = second.split(":")
    if abs(int(ax)-int(bx)) > 4 or abs(int(aw)-int(bw)) > 5:
        return False
    a, b = int(ab, 16), int(bb, 16)
    if not a or not b:
        return False
    overlap = (a & b).bit_count() / (a | b).bit_count()
    if overlap >= .53:
        return True
    # Low-resolution anti-aliasing can drop half the stroke pixels. Accept
    # small sampling shifts only when both word shapes have close neighbours.
    if overlap < .34:
        return False
    left_edge = sum(1 << (32*y) for y in range(16))
    def neighbours(mask):
        return (mask | ((mask << 1) & ~left_edge) | ((mask & ~left_edge) >> 1)
                | (mask << 32) | (mask >> 32))
    return ((a & neighbours(b)).bit_count() >= .66*a.bit_count() and
            (b & neighbours(a)).bit_count() >= .66*b.bit_count())


def locate_quest(image_bytes):
    """Return (click_x, click_y, original_width, original_height, signature) or None."""
    try:
        decoded = _top_rows(image_bytes)
    except (struct.error, zlib.error):
        return None
    if decoded is None:
        return None
    width, height, rows = decoded
    marker = _glyph(rows, 17, _MARKER, range(76, 95), range(140, 159),
                    lambda r, g, b: r > 210 and g > 192 and b > 87 and r >= g-3 and r >= b-3, 43)
    if marker is None:
        return None
    mx, my = marker
    xs, ys = range(mx+52, mx+232), range(my-1, my+7)
    white = lambda r, g, b: r > 212 and g > 203 and b > 160 and r >= g-2 and g >= b-2
    badge = (_glyph(rows, 29, _BADGE, xs, ys, white, 49) or
             _glyph(rows, 29, _BADGE_ALT, xs, ys, white, 72) or
             _glyph(rows, 29, _BADGE, xs, ys, white, 72))
    if badge is None:
        return None
    bx, by = badge
    # The badge has an opaque ochre background. Text spacing shifts a pixel
    # between render sizes, so verify its fill across the rectangle.
    ochre = sum(max(abs(channel-ref) for channel, ref in
                    zip(rows[y][3*x:3*x+3], (156,139,72))) <= 31
                for x in range(bx+2, bx+27, 2) for y in range(by+2, by+14, 2))
    if ochre < 22:
        return None
    market_ink = lambda r, g, b: r-g > 14 and g-b > 22 and r > 135
    market = _glyph(rows, 45, _MARKET_TEXT, range(mx+29, mx+40), range(my+51, my+59),
                    market_ink, 106)
    if market is not None:
        x, y = market
        sample = [sum(1<<i for i in range(45) if market_ink(*row[(x+i)*3:(x+i)*3+3]))
                  for row in rows[y:y+16]]
        for start in (0, 15, 30):
            mask = 0x7fff << start
            overlap = sum((a & b & mask).bit_count() for a, b in zip(sample, _MARKET_TEXT))
            total = sum(((a | b) & mask).bit_count() for a, b in zip(sample, _MARKET_TEXT))
            if overlap < .44*total:
                break
        else:
            return round((x+22)*width/1280), round((y+8)*height/720), width, height, _MARKET_ID
    for gold_guards, white_travel in _GUARD_WORDS:
        guard = _glyph(rows, 31, gold_guards, range(mx+15, mx+23), range(my+49, my+59),
                       market_ink, 65)
        if guard is None:
            continue
        x, y = guard
        travel = _glyph(rows, 29, white_travel, range(x+30, x+33), range(y-1, y+2),
                        lambda r, g, b: min(r,g,b) > 192 and max(r,g,b)-min(r,g,b) < 29, 65)
        if travel is not None:
            return round((x+14)*width/1280), round((y+8)*height/720), width, height, _GUARDS_ID
    # A one-pixel underline can disappear when scaled. Require the reviewed
    # glyphs and gold ink in every character of the clickable link.
    for name, words, gold_starts, click_x in _NAMED_VERBS:
        for dx in (0,-1,1):
            for dy in (0,-1,1):
                if (all(_glyph_pair_matches(rows, x+dx, ty+dy, pts) for x,ty,pts in words)
                        and all(sum(_soft_gold(*rows[t][3*u:3*u+3])
                                    for t in range(204+dy,220+dy) for u in range(s+dx,s+dx+15)) >= 8
                                for s in gold_starts)):
                    return round((click_x+dx)*width/1280), round((212+dy)*height/720), width, height, name
    link = _hover_link(rows, mx, my) or _link(rows, mx, my)
    if link is None:
        link = _resampled_link(rows, mx, my)
    if link is None:
        link = _plain_link(rows, mx, my) or _thin_hover_link(rows, mx, my)
    if link is None:
        return None
    left, right, y = link
    return (round(((left+right)//2)*width/1280), round((y-11)*height/720),
            width, height, _signature(rows, mx, left, right, y))


# Nearby light/dark pairs inside the [F] key and each individual character
# of the translucent Maritime Trade Office interaction label. Each pair compares a pixel to
# its immediate lower-right neighbour. The sign records the brighter one;
# abs(n)-1 packs y*32+x within the glyph crop. These pairs were stable in
# separate captures and across 540p–1080p resampling.
_KEY_AND_MARKET = (
    (1009, 516, (18, 20, -71, -86, -102, 104, 107, 110, 153, -166, -183,
                 258, 264, 277, -294, 341, -358, 392, 395, -400, 418, -422, 441, -502)),
    (1061, 537, (8, -67, -69, -71, -74, -76, 100, 104, 107, 109, -163, -166,
                 168, -170, 196, -234, 264, -298, -326, 328, -355, -357, 363, 392)),
    (1077, 537, (12, -35, 37, 43, -66, -73, -104, -108, -130, 138, 141,
                 169, -193, -196, 205, -236, 258, 265, 301, -327, -330, 354, -356, 365)),
    (1092, 537, (-35, 76, -100, -103, 137, -162, -199, 229,
                 233, -291, 297, 300, 324, -354, -363, 396)),
)


def _glyph_pair_matches(rows, x, y, pairs):
    matches = 0
    for n in pairs:
        v, u = divmod(abs(n)-1, 32)
        i = (x+u)*3
        a, b = rows[y+v][i:i+3], rows[y+v+1][i+3:i+6]
        difference = a[0]-b[0] + 2*(a[1]-b[1]) + a[2]-b[2]
        if (difference if n > 0 else -difference) > 36:
            matches += 1
    return matches >= .79*len(pairs)


def is_quest_dialogue(image_bytes):
    """Recognise the cutscene playback toolbar for display only."""
    if not isinstance(image_bytes, (bytes, bytearray)):
        return False
    try:
        decoded = frame_rows(image_bytes, 48)
    except (struct.error, zlib.error):
        return False
    if decoded is None:
        return False
    w, h, raw = decoded
    rows = _normalise_roi(raw, w, h, 925, 18, 1215, 48)
    return any(all(_glyph_pair_matches(rows, x+dx, y+dy, pts)
                   for x, y, pts in _DIALOGUE_CONTROLS)
               for dy in (0, -1, 1) for dx in (0, -1, 1))


def locate_quest_interaction(image_bytes, quest=None):
    """Identify the visible [F] Maritime Trade Office label alongside its matching quest.

    This describes the screen only. It does not verify that pressing the
    key progresses the quest or grant permission to send it.
    """
    if quest is not None and quest[4] != _MARKET_ID:
        return None
    current = locate_quest(image_bytes)
    if current is None or current[4] != _MARKET_ID:
        return None
    try:
        decoded = frame_rows(image_bytes, 556)
    except (zlib.error, struct.error):
        return None
    if decoded is None:
        return None
    w, h, original = decoded
    rows = _normalise_roi(original, w, h, 1004, 509, 1114, 556)
    for dy in range(-2, 3):
        for dx in range(-2, 3):
            if all(_glyph_pair_matches(rows, x+dx, y+dy, pairs)
                   for x, y, pairs in _KEY_AND_MARKET):
                return _MARKET_ID
    return None
