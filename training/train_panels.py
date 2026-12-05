"""Train and replay an independent, instruction-conditioned map/bag LoRA."""
import argparse
from pathlib import Path

from time_stats import ActivityTimer
from features import KEY_PREFIX, MODEL, RUNTIME, greedy, hidden, service, token_id
from gguf_head import load_rows, write_adapter
from train import fit
from train_expanded import HERE, digest, load, write_json


KEYS = ('WAIT','LB','F','M','B','W','Space','V')


def train(manifest, out):
    data = load(manifest)
    rows = data['samples']
    fit_hashes = {r['sha256'] for r in rows if r['group'] == 'trained_actions'}
    pairs = set()
    for r in rows:
        path=(manifest.parent/r['image']).resolve()
        pair=(r['sha256'],r['goal'])
        if digest(path) != r['sha256'] or pair in pairs or r['key'] not in ('M','B'):
            raise ValueError('Repeated row, invalid label or wrong image digest')
        pairs.add(pair)
        r.update(path=path,prefix=KEY_PREFIX,split='train' if r['group']=='trained_actions' else 'test')
        if r['split']=='test' and r['sha256'] in fit_hashes:
            raise ValueError('A fitted frame cannot be counted as a reserved frame')
    out.mkdir(parents=True,exist_ok=True)
    path=out/'nishuihan-panel-actions.gguf'
    if path.exists():
        raise FileExistsError('Choose an empty directory for a new fit')
    train_rows=[r for r in rows if r['split']=='train']
    with ActivityTimer('supervised', 'nishuihan'):
        with service(out/'extract.log') as (call,marker):
            ids=[token_id(call,k) for k in KEYS]
            if len(set(ids)) != len(ids):
                raise ValueError('Action tokens collide')
            x=[hidden(call,marker,row) for row in train_rows]
        arch,vocab,weights=load_rows(MODEL,RUNTIME,ids)
        ridge,margin=.0005,8.
        a,b,_=fit(train_rows,x,weights,list(KEYS),ridge,margin)
        write_adapter(path,arch,vocab,ids,a,b)
    with service(out/'replay.log',path.resolve()) as (call,marker):
        for name,scale in [('base',0.),('fit',1.)]:
            call('/lora-adapters',[{'id':0,'scale':scale}])
            for i,r in enumerate(rows,1):
                tid=greedy(call,marker,r)
                r[name]=KEYS[ids.index(tid)] if tid in ids else f'other-token-{tid}'
                print(name,i,'/',len(rows),r['trial'],r[name],flush=True)
    for r in rows:
        del r['path']
    groups={}
    for name in dict.fromkeys(r['group'] for r in rows):
        members=[r for r in rows if r['group']==name]
        groups[name]={'n':len(members),'unique_images':len({r['sha256'] for r in members}),
                      'base_correct':sum(r['key']==r['base'] for r in members),
                      'fit_correct':sum(r['key']==r['fit'] for r in members)}
    report={'model':MODEL.name,'adapter':path.name,'adapter_sha256':digest(path),'manifest_sha256':digest(manifest),
            'target':'output.weight','rank':len(a),'goals':{'map':'Open map','bag':'Open inventory','return':'Return to game'},
            'prefix':KEY_PREFIX,'token_ids':dict(zip(KEYS,ids)), 'ridge':ridge,'target_margin':margin,
            'sessions_with_verified_toggles':1,'activated':False,'groups':groups,'samples':rows,
            'scope':'The four verified key transitions come from one courtyard session. Reserved frames are correlated '
            'and test only single-step selections. Archive instruction probes use no live action/outcome ground truth. '
            'There is no WAIT/no-op demonstration for a goal already fulfilled. Weights are independent of the quest policy.'}
    write_json(out/'report.json',report)
    print(groups,flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--manifest',type=Path,default=HERE/'panel-demonstrations'/'manifest.json')
    p.add_argument('--out',type=Path,default=HERE/'nishuihan-panels-v1')
    args=p.parse_args()
    train(args.manifest,args.out)
