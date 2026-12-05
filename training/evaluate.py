"""Replay a frozen adapter against a reviewed manifest without changing its weights."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from features import ROOT, KEY_PREFIX, service, greedy, token_id
from train import read_manifest


def evaluate(manifest, run, output, allow_prompt_change=False):
    rows = read_manifest(manifest)
    report = json.loads((run / 'report.json').read_text(encoding='utf-8-sig'))
    adapter = (run / report['adapter']).resolve()
    if not adapter.is_relative_to(run.resolve()):
        raise ValueError('Adapter must remain inside its run directory.')
    with adapter.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != report['adapter_sha256']:
            raise ValueError('Frozen adapter checksum mismatch.')
    prompt_hash = hashlib.sha256((ROOT / 'game-prompt.txt').read_bytes()).hexdigest()
    old_hash = report.get('system_prompt_sha256')
    if old_hash and old_hash != prompt_hash and not allow_prompt_change:
        raise ValueError('System prompt changed. Use --allow-prompt-change for a separately labeled comparison.')
    output.mkdir(parents=True, exist_ok=False)
    keys = sorted({row['key'] for row in rows} | {'WAIT', 'LB', 'F', 'W', 'V', 'Space'})
    samples = [{k: row[k] for k in ('scene', 'split', 'key', 'sha256')} for row in rows]
    with service(output / 'replay.log', adapter) as (call, marker):
        ids = {token_id(call, key): key for key in keys}
        for variant, scale in (('base', 0.), ('adapter', 1.)):
            call('/lora-adapters', [{'id': 0, 'scale': scale}])
            for row, sample in zip(rows, samples, strict=True):
                tid = greedy(call, marker, row)
                sample[variant] = ids.get(tid, f'other-token-{tid}')
    metrics = {}
    for split in ('train', 'test'):
        group = [r for r in samples if r['split'] == split]
        metrics[split] = {'n': len(group), 'events': len({r['scene'] for r in group}),
                          **{variant: sum(r[variant] == r['key'] for r in group) for variant in ('base', 'adapter')}}
    result = {'scope': 'First action token only; not game completion or cursor localization.',
              'system_prompt_sha256': prompt_hash, 'prompt_changed': bool(old_hash and old_hash != prompt_hash),
              'adapter_sha256': report['adapter_sha256'],
              'manifest_sha256': hashlib.sha256(manifest.read_bytes()).hexdigest(),
              'metrics': metrics, 'samples': samples}
    (output / 'evaluation.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(metrics, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--allow-prompt-change', action='store_true')
    args = parser.parse_args()
    evaluate(args.manifest.resolve(), args.run.resolve(), args.out.resolve(), args.allow_prompt_change)
