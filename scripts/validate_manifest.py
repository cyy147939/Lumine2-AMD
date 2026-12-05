"""Validate reviewed image labels without starting inference or training."""
import argparse
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'training'))
from train import read_manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    args = parser.parse_args()
    rows = read_manifest(args.manifest.resolve())
    counts = Counter(row['split'] for row in rows)
    print(f"Validated {len(rows)} images across {len({r['scene'] for r in rows})} events: {dict(counts)}")


if __name__ == '__main__':
    main()
