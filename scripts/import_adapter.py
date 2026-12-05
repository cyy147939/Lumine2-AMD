"""Install a local, user-owned quest adapter without importing screenshots or logs."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]


def prepare(source):
    source = Path(source).resolve()
    report = json.loads((source / 'report.json').read_text(encoding='utf-8-sig'))
    name = report['adapter']
    if not isinstance(name, str) or Path(name).name != name or not name.endswith('.gguf'):
        raise ValueError('Adapter must be a GGUF filename within the source directory.')
    path = (source / name).resolve()
    if not path.is_relative_to(source):
        raise ValueError('Adapter resolves outside its source directory.')
    with path.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    if digest != report['adapter_sha256']:
        raise ValueError('Adapter checksum does not match the report.')
    policy = report.get('policy', {})
    goal = policy.get('goal') or report.get('goal')
    prefix = policy.get('prefix') or report.get('prefix') or '<|action_start|>0 0 0<|action_sep|>'
    if not goal:
        manifest = source.parent / 'demonstrations' / 'manifest.jsonl'
        raw = manifest.read_text(encoding='utf-8-sig').strip()
        rows = json.loads(raw) if raw.startswith('[') else [json.loads(x) for x in raw.splitlines() if x.strip()]
        row = next(x for x in rows if x.get('split') == 'train')
        goal = row['goal']
        prefix = row.get('prefix', prefix)
    if not isinstance(goal, str) or not goal.strip():
        raise ValueError('A nonempty policy goal is required.')
    if prefix != '<|action_start|>0 0 0<|action_sep|>':
        raise ValueError('The quest controller requires the fixed first-key prefix.')
    clean = {'adapter': name, 'adapter_sha256': digest, 'goal': goal, 'prefix': prefix,
             'imported_locally': True,
             'evaluation_note': 'Historical metrics do not validate the English public prompt.'}
    return path, clean


def install(source, destination):
    path, report = prepare(source)
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(path, destination / path.name)
    (destination / 'report.json').write_text(json.dumps(report, ensure_ascii=True, indent=2) + '\n', encoding='utf-8')
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    args = parser.parse_args()
    dest = install(args.source, ROOT / 'training' / 'nishuihan-v1')
    print(f'Installed local adapter in {dest}. Existing directories are never overwritten.')
    print('Run observation and held-out evaluation before enabling automatic input.')


if __name__ == '__main__':
    main()
