"""Pair reviewed main-quest objectives with the visibly selected interaction in the field HUD."""
import struct
import zlib

from .quest_anchor import (_KEY_AND_MARKET, _glyph_pair_matches, _normalise_roi,
                           frame_rows, locate_quest)


QUEST = "inspect-fang-gift"
GREET = "greet-two-masters"
WRITE = "write-wuqing-letter"
BOARD = "board-fusheng-ferry"
# The F keycap and adjacent selection triangle have the same geometry for both
# actions. Each entry below encodes local stroke contrast around a reviewed word.
_SELECTION = (
    _KEY_AND_MARKET[0],
    (1036, 514, (-4, -66, -131, -138, -194, -271, 397, 427, -450, 457, 519)),
)
# This rendering of the keycap and triangle was verified on both the
# foreground and window-capture versions of the writing prompt.
_WRITE_SELECTION = (
    (1009, 516, (-1, 4, 18, -45, -71, 98, 105, 108, 111, -161, 168, 226, 267, 270, -289, 296, -385, -390, 456, -481)),
    (1036, 514, (-2, -68, -98, -194, -258, -291, -322, 334, -386, 397, -419, 424, 427, 458, -482, 489, 517, 520, -546, 550)),
)
_WORDS = {
    # Board boat, the selected interaction beside the boat at the pier.
    BOARD: (
        (1069, 537, (-38, 103, -139, -166, -173, 200, 229, 263, -294, 298,
                     327, -332, -353, -356, 387, 390, 393, 397, 418, -427)),
        (1084, 537, (-4, -41, -44, -67, 103, 106, 141, -168, -197, 206,
                     -225, -236, 263, -290, 298, 302, -332, -357, 391, 394)),
    ),
    # Write a letter, the quest-bound interaction for the NPC Wuqing.
    WRITE: (
        (1069, 537, (-10, -36, 46, -65, 70, 76, 99, -164, 168, 172, -202, 260, 268, -295, -298, -321, 355, 358, 363, -393)),
        (1084, 537, (-9, 33, -36, -71, -74, -77, 101, -131, 173, 197, -231, -259, -294, -300, 328, -355, 365, 389, 424, 428)),
    ),
    # Inspect beneath the gift, from portstall-000 through -002.
    QUEST: (
        (1069, 537, (-6, -41, -69, 76, 99, 106, 135, 165, -172, -194, 228, 232,
                     235, 238, -262, 298, -355, -360, -363, -385, 420, 429)),
        (1084, 537, (5, -8, 42, 70, -100, 104, 107, -141, -162, -165, 199,
                     -202, -260, -264, -267, -322, -329, -357, 364, 422, 427)),
    ),
    # Greet at the masters, from port_progress_final and hall_current.
    GREET: (
        (1069, 537, (-12, -35, -40, 69, -105, -131, 139, 165, -168, 204, -225, 260,
                     -265, 290, 295, 299, 302, 355, -361, 426)),
        (1084, 537, (-36, 75, 101, -135, -163, -170, 197, 200, 235, 265, -302, 326,
                     -360, -365, 388, 426, 430)),
    ),
}


def _selected_word(image, quest):
    decoded = frame_rows(image, 556)
    if decoded is None:
        return None
    width, height, original = decoded
    rows = _normalise_roi(original, width, height, 1005, 510, 1104, 556)
    selection = _WRITE_SELECTION if quest in (WRITE, BOARD) else _SELECTION
    for dy in (0, -1, 1, -2, 2):
        for dx in (0, -1, 1, -2, 2):
            if all(_glyph_pair_matches(rows, x+dx, y+dy, pairs)
                   for x, y, pairs in selection + _WORDS[quest]):
                return round((1084+dx)*width/1280), round((544+dy)*height/720), width, height, quest
    return None


def locate_selected_prompt(image, *, foreground=True):
    """Return the matching selected label on a fresh foreground free-world quest capture."""
    if not foreground or not isinstance(image, (bytes, bytearray)):
        return None
    try:
        anchor = locate_quest(image)
        if anchor and isinstance(anchor[4], str) and anchor[4] in _WORDS:
            return _selected_word(image, anchor[4])
    except (struct.error, zlib.error):
        pass
    return None


def locate_port_prompt(image, *, foreground=True):
    """Return the Fang gift prompt for callers that only handle that interaction."""
    selected = locate_selected_prompt(image, foreground=foreground)
    return selected if selected and selected[4] == QUEST else None
