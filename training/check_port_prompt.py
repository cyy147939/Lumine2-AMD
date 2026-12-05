"""Offline reviewed-interaction regression. Run python -m training.check_port_prompt [capture-directory]."""
import argparse
from pathlib import Path
import struct
import zlib

from .port_prompt import GREET, QUEST, _selected_word, locate_port_prompt, locate_selected_prompt
from .quest_anchor import frame_rows


def change_area(image, left, top, right, bottom, replacement=None):
    """Redact a component or transplant the corresponding area from a real companion capture."""
    width, height, rows = frame_rows(image, 720)
    assert (width, height) == (1280, 720)
    filtered = bytearray(b"".join(b"\0" + bytes(row) for row in rows))
    other_rows = frame_rows(replacement, bottom)[2] if replacement else None
    for y in range(top, bottom):
        start = y*(width*3+1)+1+left*3
        filtered[start:start+(right-left)*3] = (other_rows[y][left*3:right*3] if other_rows
                                                else bytes((right-left)*3))
    compressed = zlib.compress(filtered, 1)
    kind = b"IDAT"
    return (image[:33] + struct.pack(">I", len(compressed)) + kind + compressed
            + struct.pack(">I", zlib.crc32(kind + compressed)) + image[-12:])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?",
                        default=Path(__file__).resolve().parents[2]/"work"/"round2-real")
    directory = parser.parse_args().directory
    port = sorted(directory.glob("portstall-*.png"))
    hall = [directory/"port_progress_final.png", directory/"hall_current.png"]
    assert len(port) >= 3, "Missing portstall references"
    for quest, paths, wrong in ((QUEST, port, hall[0]), (GREET, hall, port[0])):
        for path in paths:
            frame = path.read_bytes()
            result = locate_selected_prompt(frame)
            assert result and result[4] == quest, (path, result)
            assert bool(locate_port_prompt(frame)) == (quest == QUEST)
            assert not locate_selected_prompt(frame, foreground=False), path
        frame = paths[0].read_bytes()
        for name, region in (("F", (1005, 511, 1035, 538)), ("triangle", (1034, 510, 1056, 537)),
                             ("first character", (1066, 535, 1084, 554)),
                             ("second character", (1084, 535, 1102, 554))):
            assert not _selected_word(change_area(frame, *region), quest), (quest, name)
        for name, region in (("objective", (78, 200, 237, 226)),
                             ("world menu", (1205, 0, 1266, 47))):
            changed = change_area(frame, *region)
            assert _selected_word(changed, quest) and not locate_selected_prompt(changed), (quest, name)
        wrong_word = change_area(frame, 1066, 535, 1104, 554, replacement=wrong.read_bytes())
        assert not locate_selected_prompt(wrong_word), (quest, "other selected word")
    bags = Path(__file__).resolve().parent/"panel-demonstrations"/"frames"
    negatives = [directory/"after_port_inspect.png", directory/"after_conversation.png",
                 bags/"bag-open-after.png", bags/"bag-close-before.png",
                 *sorted(directory.glob("after_port_dialog-*.png")),
                 *sorted(directory.glob("gate-f-*.png"))]
    for path in negatives:
        assert not locate_selected_prompt(path.read_bytes()), path
        if path.name.startswith("gate-f-"):
            for quest in (QUEST, GREET):
                assert not _selected_word(path.read_bytes(), quest), path
    # In the recorded hall interaction the option vanishes on frame 11 while
    # the objective remains visible. The cutscene toolbar appears on frame 17.
    sequence = [directory/f"hall6_go-{i:03d}.png" for i in range(1, 33)]
    for i, path in enumerate(sequence, 1):
        result = locate_selected_prompt(path.read_bytes())
        assert bool(result) == (i <= 10), path
        if result:
            assert result[4] == GREET, path
    print(f"Passed {len(port)} port and {len(hall)} hall frames, {len(negatives)} real negatives, "
          "32 hall transition frames, focus loss, 12 occlusions and two swapped choices.")


if __name__ == "__main__":
    main()
