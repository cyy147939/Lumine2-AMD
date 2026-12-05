"""Replay a frozen candidate on new, independently reviewed event phases."""
import argparse
import json
from pathlib import Path

from train_expanded import FORMATS, HERE, KEYS, digest, load, replay, score, write_json


def load_prospective(path, report):
    rows, seen_phases = [], set()
    seen_images = {r['sha256'] for r in report['samples']}
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        key = r.get('key')
        phase = (r['scene'], r['phase'])
        if not all(isinstance(v, str) and v.strip() for v in (*phase, r['verification'])):
            raise ValueError('Every input requires an event, phase and review note')
        image = (path.parent / r['image']).resolve()
        h = digest(image)
        if h in seen_images or h != r['sha256'] or phase in seen_phases:
            raise ValueError(f'Duplicate event phase/image or wrong digest: {r["image"]}')
        seen_images.add(h)
        seen_phases.add(phase)
        # Unresolved trials can be replayed and reported without inventing a positive or negative label.
        forbidden = r.get('forbidden', [])
        if key not in (None, *KEYS) or not isinstance(forbidden, list) or any(a not in KEYS for a in forbidden) or key in forbidden:
            raise ValueError(f'Invalid reference actions: {r["image"]}')
        if (key is not None or forbidden) and r.get('verified') is not True:
            raise ValueError('A scored action needs verified outcome evidence')
        rows.append({**r, 'path': image, 'key': key, 'forbidden': forbidden, 'split': 'prospective',
                     'cohort': 'prospective', 'goal': report['goal'], 'prefix': report['prefix']})
    if not rows:
        raise ValueError('No prospective frames supplied')
    return rows


def event_outcomes(predictions):
    events = {}
    for row in predictions:
        events.setdefault(row['scene'], []).append(row)
    result = {}
    for name, phases in events.items():
        scored = [p for p in phases if p['key'] is not None or p['forbidden']]
        by_model = {}
        for name_model in FORMATS:
            column = name_model + '_greedy'
            ok = all((p['key'] is None or p[column] == p['key']) and p[column] not in p['forbidden'] for p in scored)
            by_model[name_model] = ok if scored else None
        result[name] = {'phases': len(phases), 'verified_phases': len(scored), 'all_verified_constraints_met': by_model}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--candidate', type=Path, default=HERE/'nishuihan-v2')
    parser.add_argument('--result-dir', type=Path, required=True)
    args = parser.parse_args()
    report = load(args.candidate/'report.json')
    rows = load_prospective(args.manifest, report)
    out = args.result_dir
    out.mkdir(parents=True, exist_ok=True)
    if any(p.name not in ('replay-fit.log', 'replay-v1.log') for p in out.iterdir()):
        raise FileExistsError('Use a fresh result directory for prospective replay')
    predictions, legacy = replay(rows, args.candidate, report, log_dir=out)
    for pred, source in zip(predictions, rows, strict=True):
        for field in ('verification', 'evidence', 'related_training_context'):
            if field in source:
                pred[field] = source[field]
        pred['reference_action_in_candidate_training'] = source['key'] in report['actions'] if source['key'] else None
    scored = [r for r in predictions if r['key'] is not None]
    result = {'frozen_adapter_sha256': report['adapter_sha256'], 'previous_adapter_sha256': legacy['adapter_sha256'],
              'manifest_sha256': digest(args.manifest), 'events': event_outcomes(predictions), 'samples': predictions,
              'exact_label_metrics': score(scored) if scored else None,
              'scope': 'One representative per event/phase. Each event contributes once to the event table. '
                       'Rows without reference keys are excluded from accuracy; unlabelled probes are descriptive. '
                       'Reported predictions are full-vocabulary raw keys. The replay sends no game inputs.'}
    write_json(out/'prospective.json', result)
    print(json.dumps(result['events'], ensure_ascii=False))


if __name__ == '__main__':
    main()
