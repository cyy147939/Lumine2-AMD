"""Continue the frozen v1 output-head LoRA with per-action logit corrections."""
import argparse
import array
import math
from pathlib import Path
import statistics
import struct

from time_stats import ActivityTimer
from features import KEY_PREFIX, MODEL, RUNTIME, greedy, hidden, service, token_id
from gguf_head import integer, load_rows, skip_values, string, write_adapter
from train import solve_spd
from train_expanded import HERE, KEYS, digest, evaluate, load, reviewed, training_fingerprint, write_json


def read_v1_head(path, tokens, width, vocabulary):
    with path.open('rb') as f:
        if f.read(8) != b'GGUF\x03\0\0\0':
            raise ValueError('Expected the original GGUF v3 adapter')
        tensors, metadata = struct.unpack('<QQ', f.read(16))
        alpha, alignment = None, 32
        for _ in range(metadata):
            k, t = string(f), integer(f, '<I')
            if k == 'adapter.lora.alpha' and t == 6:
                alpha = integer(f, '<f')
            elif k == 'general.alignment' and t == 4:
                alignment = integer(f, '<I')
            else:
                skip_values(f, t, 1)
        info = {}
        for _ in range(tensors):
            name, ndim = string(f), integer(f, '<I')
            dims = struct.unpack('<' + 'Q' * ndim, f.read(ndim * 8))
            kind, offset = struct.unpack('<IQ', f.read(12))
            if kind != 0 or len(dims) != 2:
                raise ValueError('Expected the original two F32 output matrices')
            info[name] = (dims, offset)
        start = ((f.tell() + alignment - 1) // alignment) * alignment
        (w, rank), oa = info['output.weight.lora_a']
        (rank_b, voc), ob = info['output.weight.lora_b']
        if (w, voc, rank_b, alpha, len(info)) != (width, vocabulary, rank, float(rank), 2):
            raise ValueError('Incompatible adapter shape or scale')
        f.seek(start + oa)
        basis = []
        for _ in range(rank):
            a = array.array('f')
            a.fromfile(f, w)
            basis.append(a)
        f.seek(start + ob)
        b = array.array('f')
        b.fromfile(f, voc * rank)
        tracked = set(tokens)
        if any(value and i // rank not in tracked for i, value in enumerate(b)):
            raise ValueError('Original output coefficients include an untracked token')
        return basis, [list(b[t*rank:(t+1)*rank]) for t in tokens]


def fit_margin_residual(x, labels, weights, basis, coeff, alpha=.002, margin=7.):
    # Label corrections have a dead zone: a sufficiently confident parent stays unchanged.
    scale = statistics.median(math.sumprod(v, v) for v in x)
    gram = [[math.sumprod(a, b)/scale + (alpha if i == j else 0.) for j, b in enumerate(x)] for i, a in enumerate(x)]
    adjustments = []
    for v, y in zip(x, labels, strict=True):
        z = [math.sumprod(v, a) for a in basis]
        logits = [math.sumprod(v, w) + math.sumprod(c, z) for w, c in zip(weights, coeff, strict=True)]
        gold = KEYS.index(y)
        max_other = max(s for j, s in enumerate(logits) if j != gold)
        deficit = max(0., max_other + margin - logits[gold])
        adjustments.append([deficit if j == gold else 0. for j in range(len(KEYS))])
    for j, deltas in enumerate(zip(*adjustments)):
        if not any(deltas):
            continue
        dual = solve_spd(gram, deltas)
        basis.append([math.sumprod(dual, column)/scale for column in zip(*x)])
        for i, c in enumerate(coeff):
            c.append(float(i == j))
    return basis, coeff


def fit_v3(rows, out):
    out.mkdir(parents=True, exist_ok=True)
    path = out/'nishuihan-actions-v3.gguf'
    if path.exists():
        raise FileExistsError('Use a new directory when fitting another candidate')
    train = [r for r in rows if r['split'] == 'train']
    v1 = load(HERE/'nishuihan-v1'/'report.json')
    parent = HERE/'nishuihan-v1'/v1['adapter']
    if digest(parent) != v1['adapter_sha256']:
        raise ValueError('Original v1 adapter hash mismatch')
    with ActivityTimer('supervised', 'nishuihan'):
        with service(out/'extract.log', cache_offline=True) as (call, marker):
            ids = [token_id(call, key) for key in KEYS]
            x = []
            for i, row in enumerate(train, 1):
                x.append(hidden(call, marker, row))
                print('train',i,'/',len(train),row['phase'],row['key'],flush=True)
        arch, vocab, weights = load_rows(MODEL, RUNTIME, ids)
        basis, coeff = read_v1_head(parent, ids, len(x[0]), vocab)
        old_rank = len(basis)
        basis, coeff = fit_margin_residual(x, [r['key'] for r in train], weights, basis, coeff)
        write_adapter(path, arch, vocab, ids, basis, coeff)
    v2 = load(HERE/'nishuihan-v2'/'report.json')
    report = {'model': MODEL.name, 'adapter': path.name, 'adapter_sha256': digest(path),
              'parent_sha256': v1['adapter_sha256'], 'train_fingerprint': training_fingerprint(rows),
              'goal': train[0]['goal'], 'prefix': KEY_PREFIX, 'actions': sorted({r['key'] for r in train}),
              'target': 'output.weight', 'rank': len(basis), 'frozen_parent_rank': old_rank,
              'method': 'Minimum-norm kernel ridge residual on the frozen v1 output head; existing columns copied unchanged.',
              'ridge': .002, 'target_margin': 7., 'token_ids': dict(zip(KEYS, ids)),
              'system_prompt_sha256': v2['system_prompt_sha256'], 'local_files_sha256': v2['local_files_sha256'],
              'metrics': {}, 'F_evaluation_scope': 'The single verified market-office F demonstration is used for fitting.'}
    write_json(out/'report.json', report)


def same_prompt_comparison(rows, manifest, out):
    report = load(out/'report.json')
    if training_fingerprint(rows) != report['train_fingerprint'] or digest(manifest) != report['manifest_sha256']:
        raise ValueError('Manifest does not match the completed frozen evaluation')
    prev = HERE/'nishuihan-v1'
    legacy = load(prev/'report.json')
    parent = prev/legacy['adapter']
    if digest(parent) != report['parent_sha256']:
        raise ValueError('Original v1 adapter hash mismatch')
    with service(out/'replay-parent-same-goal.log', parent, cache_offline=True) as (call, marker):
        ids = {token_id(call,k):k for k in KEYS}
        call('/lora-adapters',[{'id':0,'scale':1.}])
        for i,(row, sample) in enumerate(zip(rows,report['samples'],strict=True),1):
            if row['sha256'] != sample['sha256']:
                raise ValueError('Unexpected evaluation frame')
            tid = greedy(call,marker,row)
            sample['v1_same_goal_greedy']=ids.get(tid, f'other-token-{tid}')
            print('same-goal v1',i,'/',len(rows),sample['v1_same_goal_greedy'],flush=True)
    for field,metric_map in [('cohort','cohorts'),('split','metrics')]:
        for group,info in report[metric_map].items():
            members=[s for s in report['samples'] if s[field]==group]
            info['v1_same_goal_greedy_correct']=sum(s['key']==s['v1_same_goal_greedy'] for s in members)
            for key,per_key in info['per_key'].items():
                per_key['v1_same_goal_greedy_correct']=sum(s['key']==s['v1_same_goal_greedy'] for s in members if s['key']==key)
    report['comparison'].update(base='Original GGUF with the v3 goal and no adapter.',
        fit='Frozen v3 adapter and v3 goal.',v1_same_goal='Frozen v1 parent adapter using the same v3 goal.')
    from quest_anchor import locate_quest_interaction
    audit = []
    for row, sample in zip(rows, report['samples'], strict=True):
        if sample['fit_greedy'] == 'F':
            audit.append({'sha256': sample['sha256'], 'phase': sample['phase'], 'reference': sample['key'],
                          'runtime_landmark': locate_quest_interaction(row['path'].read_bytes())})
    report['F_landmark_audit'] = audit
    write_json(out/'report.json',report)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('phase', choices=['fit','evaluate','both','same-prompt'])
    ap.add_argument('--manifest',type=Path,default=HERE/'demonstrations-v3'/'manifest.jsonl')
    ap.add_argument('--out',type=Path,default=HERE/'nishuihan-v3')
    args=ap.parse_args()
    rows=reviewed(args.manifest)
    if args.phase in ('fit','both'):
        fit_v3(rows,args.out)
    if args.phase in ('evaluate','both'):
        evaluate(rows,args.manifest,args.out)
    if args.phase != 'fit':
        same_prompt_comparison(rows,args.manifest,args.out)
