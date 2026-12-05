"""Audit and package only the clean source checkout; never include .git."""
import argparse
from pathlib import Path
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit_release import ROOT, audit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    output = args.out.resolve()
    if output.is_relative_to(ROOT):
        parser.error('Place the release archive outside the checkout.')
    _, findings = audit()
    if findings:
        raise SystemExit('Release audit failed:\n' + '\n'.join(findings))
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, 'x', zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(ROOT.rglob('*')):
            rel = path.relative_to(ROOT)
            if path.is_file() and '.git' not in rel.parts:
                archive.write(path, Path('Lumine2-AMD') / rel)
    print(output)


if __name__ == '__main__':
    main()
