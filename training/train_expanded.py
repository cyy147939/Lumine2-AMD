"""Fit and replay the expanded Nishuihan action head with episode-level holdouts."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from time_stats import ActivityTimer
from features import KEY_PREFIX, MODEL, ROOT, RUNTIME, VISION, greedy, hidden, service, token_id
from gguf_head import load_rows, write_adapter
from pixel_identity import PNG, checked_pixels
from train import fit, read_manifest


KEYS = ('WAIT', 'LB', 'F', 'W', 'V', 'Space')
HERE = Path(__file__).resolve().parent
FORMATS = ('base', 'v1', 'fit')


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def write_json(path, data):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


def load(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def reviewed(manifest):
    rows = read_manifest(manifest)
    verified_pixels = set()
    raw = [json.loads(s) for s in manifest.read_text(encoding='utf-8-sig').splitlines() if s.strip()]
    if len({row['goal'] for row in rows}) != 1 or any(row['prefix'] != KEY_PREFIX for row in rows):
        raise ValueError('A deployed policy must have a single goal and key-slice prefix')
    for row, src in zip(rows, raw, strict=True):
        if row['key'] not in KEYS or not src['verification'].strip() or src['sha256'] != row['sha256']:
            raise ValueError(f"Review, label or image digest mismatch: {row['path']}")
        # Manual manifests historically also accepted other decoder-supported formats.
        with row['path'].open('rb') as stream:
            is_png = stream.read(len(PNG)) == PNG or row['path'].suffix.casefold() == '.png'
        pixels = checked_pixels(row['path'], row['sha256']) if is_png else 'file:'+row['sha256']
        if pixels in verified_pixels:
            raise ValueError(f"Repeated screenshot pixels in validated manifest: {row['path']}")
        verified_pixels.add(pixels)
        if row['key'] in src.get('forbidden', []):
            raise ValueError('The reference action appears in the forbidden set')
        for key in ('verification', 'forbidden', 'cohort', 'phase', 'image'):
            row[key] = src[key]
    if any(row['split'] != 'test' for row in rows if row['cohort'] in {'legacy_regression', 'held_out'}):
        raise ValueError('Evaluation events must remain withheld')
    return rows


def training_fingerprint(rows):
    data = [[r[k] for k in ('sha256', 'goal', 'key', 'prefix', 'scene')] for r in rows if r['split'] == 'train']
    return hashlib.sha256(json.dumps(data, ensure_ascii=False).encode('utf-8')).hexdigest()


def fit_new(rows, out):
    out.mkdir(parents=True, exist_ok=True)
    adapter = out / 'nishuihan-actions-v2.gguf'
    if adapter.exists():
        raise FileExistsError(f'Choose a new output folder to fit a different candidate: {adapter}')
    train = [r for r in rows if r['split'] == 'train']
    with ActivityTimer('supervised', 'nishuihan'):
        with service(out / 'extract.log', cache_offline=True) as (call, marker):
            ids = [token_id(call, key) for key in KEYS]
            if len(set(ids)) != len(ids):
                raise ValueError('Distinct actions must have distinct tokens')
            x = []
            for i, row in enumerate(train, 1):
                x.append(hidden(call, marker, row))
                print(f"train embeddings {i}/{len(train)} {row['scene']} {row['key']}", flush=True)
        arch, vocab, weights = load_rows(MODEL, RUNTIME, ids)
        ridge, margin = .12, 6.
        basis, coeff, _ = fit(train, x, weights, list(KEYS), ridge, margin)
        write_adapter(adapter, arch, vocab, ids, basis, coeff)
    report = {'model': MODEL.name, 'adapter': adapter.name, 'adapter_sha256': digest(adapter),
              'train_fingerprint': training_fingerprint(rows), 'goal': train[0]['goal'], 'prefix': KEY_PREFIX,
              'actions': sorted({r['key'] for r in train}), 'target': 'output.weight', 'rank': len(basis),
              'method': 'Kernel ridge regression on final normalized multimodal hidden states',
              'ridge': ridge, 'target_margin': margin, 'token_ids': dict(zip(KEYS, ids, strict=True)),
              'system_prompt_sha256': digest(ROOT / 'game-prompt.txt'),
              'local_files_sha256': {p.name: digest(p) for p in (MODEL, VISION, RUNTIME/'llama-server.exe')},
              'metrics': {}}
    write_json(out / 'report.json', report)


def replay(rows, out, fit_report, log_dir=None):
    results = []
    for r in rows:
        results.append({k: r[k] for k in ('scene', 'split', 'cohort', 'phase', 'key', 'forbidden', 'image', 'sha256')})
    legacy_dir = HERE / 'nishuihan-v1'
    legacy = load(legacy_dir / 'report.json')
    # Measure every new candidate afresh. For the unadapted baseline, keep the same
    # frozen V1 adapter loaded at zero scale and use the candidate's instruction.
    variants = [(out, fit_report, [('fit', 1., fit_report)]),
                (legacy_dir, legacy, [('base', 0., fit_report), ('v1', 1., legacy)])]
    for directory, report, conditions in variants:
        adapter = (directory / report['adapter']).resolve()
        if digest(adapter) != report['adapter_sha256']:
            raise ValueError(f'Unexpected adapter bytes: {adapter}')
        with service((log_dir or out) / f"replay-{conditions[-1][0]}.log", adapter,
                     cache_offline=directory == legacy_dir) as (call, marker):
            ids = {token_id(call, key): key for key in KEYS}
            for name, scale, settings in conditions:
                call('/lora-adapters', [{'id': 0, 'scale': scale}])
                for i, row in enumerate(rows):
                    tid = greedy(call, marker, {**row, 'goal': settings['goal'], 'prefix': settings['prefix']})
                    action = ids.get(tid, f'other-token-{tid}')
                    results[i][name + '_greedy'] = action
                    print(f"{name} {i+1}/{len(rows)} {row['scene']}: {action}", flush=True)
    return results, legacy


def score(group):
    scenes = {}
    for row in group:
        scenes.setdefault(row['scene'], []).append(row)
    counts = Counter(r['key'] for r in group)
    metrics = {'n': len(group), 'scene_count': len(scenes), 'scene_frames': dict(Counter(r['scene'] for r in group)),
               'labels': dict(counts), 'per_key': {key: {'n': n} for key, n in counts.items()}, 'errors': {}}
    for name in FORMATS:
        result = name + '_greedy'
        metric = result + '_correct'
        metrics[metric] = sum(r[result] == r['key'] for r in group)
        scene_accuracy = [sum(r[result] == r['key'] for r in members) / len(members) for members in scenes.values()]
        metrics[name + '_correct_whole_scenes'] = scene_accuracy.count(1.)
        metrics[name + '_scene_macro_accuracy'] = round(sum(scene_accuracy) / len(scene_accuracy), 4) if scenes else None
        for key in counts:
            metrics['per_key'][key][metric] = sum(r[result] == key for r in group if r['key'] == key)
        metrics['errors'][name] = {'click_instead_of_wait': sum(r['key'] == 'WAIT' and r[result] == 'LB' for r in group),
              'forbidden_action': sum(r[result] in r['forbidden'] for r in group),
              'has_forbidden_action_annotation': sum(bool(r['forbidden']) for r in group),
              'wrong_action_or_other_token': sum(r[result] != r['key'] for r in group)}
    return metrics


def evaluate(rows, manifest, out):
    report = load(out / 'report.json')
    if report['train_fingerprint'] != training_fingerprint(rows):
        raise ValueError('Training set differs from the one used to fit this frozen adapter')
    results, legacy = replay(rows, out, report)
    report['manifest_sha256'] = digest(manifest)
    report['metrics'] = {k: score([r for r in results if r['split'] == k]) for k in ('train', 'test')}
    report['cohorts'] = {k: score([r for r in results if r['cohort'] == k]) for k in sorted({r['cohort'] for r in results})}
    report['samples'] = results
    report['comparison'] = {'base': 'Original GGUF with the candidate goal and no adapter.',
           'v1': 'Previously deployed v1 adapter and its original goal.', 'v1_adapter_sha256': legacy['adapter_sha256'],
           'fit': 'Frozen candidate adapter with its own goal. All outputs are greedy over the full vocabulary.'}
    report['test_scope'] = ('First action token under a fixed zero-motion prefix on one real screenshot. '
           'Each full quest event stays in one split. Frames in one event are correlated. '
           'Results do not measure mouse localization, key dispatch or end-to-end quest completion.')
    report['deployment_review'] = deployment_review(report)
    write_json(out / 'report.json', report)
    for k, data in report['cohorts'].items():
        print(k, {v: data[v + '_greedy_correct'] for v in FORMATS}, 'n=', data['n'], flush=True)


def deployment_review(report):
    regressions = [name for name, metrics in report['cohorts'].items() if name != 'fit'
                   and metrics['fit_greedy_correct'] < metrics['v1_greedy_correct']]
    return {'status': 'keep_v1' if regressions else 'requires_live_validation',
            'regressed_cohorts': regressions, 'activated': False,
            'supported_actions': report['actions'], 'F_positive_demonstrations': report['metrics']['train']['labels'].get('F', 0)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase', choices=('fit', 'evaluate', 'both'))
    parser.add_argument('--manifest', type=Path, default=HERE / 'demonstrations-v2' / 'manifest.jsonl')
    parser.add_argument('--out', type=Path, default=HERE / 'nishuihan-v2')
    args = parser.parse_args()
    rows = reviewed(args.manifest)
    if args.phase != 'evaluate':
        fit_new(rows, args.out)
    if args.phase != 'fit':
        evaluate(rows, args.manifest, args.out)
