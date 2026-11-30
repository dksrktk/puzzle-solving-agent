"""Generate a larger independent puzzle using the existing verified solver."""
import argparse
from collections import Counter
import json
from pathlib import Path
import random
import time

import pilot as p
import larger
from exact import solve, SearchLimit


def target_loop(seed, wanted, downhill_acceptance):
    rng=random.Random(seed)
    mask=0
    for face in p.FMASK:
        mask^=face
    assert p.valid_loop(mask)
    best=mask
    for _ in range(60000):
        candidate=mask^rng.choice(p.FMASK)
        if not p.valid_loop(candidate):
            continue
        if candidate.bit_count()>=mask.bit_count() or rng.random()<downhill_acceptance:
            mask=candidate
        if mask.bit_count()>best.bit_count():
            best=mask
        if best.bit_count()>=wanted:
            return best
    print('Target length not reached; best',best.bit_count(),'wanted',wanted,flush=True)
    return None


def generate(width, seed, out, downhill_acceptance=.52):
    if not 0 < downhill_acceptance <= 1:
        raise ValueError('Downhill acceptance must be in (0, 1]')
    out.mkdir(parents=True,exist_ok=False)
    started=time.perf_counter()
    # Cross-check before replacing pilot's global graph.
    expected=p.enumerate_boundaries()
    actual,_=solve({},limit=1000)
    assert set(actual)==expected and len(actual)==327
    splits=round(width*width*56/225)
    merges=round(width*width*64/225)
    larger.make_graph(seed,width=width,split_count=splits,merge_count=merges)
    print(json.dumps({'phase':'graph','faces':len(p.FACES),'edges':p.N,'vertices':len(p.POINTS)},ensure_ascii=False),flush=True)
    wanted=round(p.N*220/472)
    for attempt in range(8):
        target=target_loop(seed+attempt,wanted,downhill_acceptance)
        if target is None:
            continue
        clues={f:(target&fm).bit_count() for f,fm in enumerate(p.FMASK)}
        try:
            alternatives,full_nodes=solve(clues,exclude=target,seconds=60)
        except SearchLimit:
            print('Full clue proof inconclusive for candidate',attempt,flush=True)
            continue
        if not alternatives:
            break
    else:
        raise RuntimeError('No verified unique full-clue candidate')
    print('Full-clue uniqueness verified; target edges',target.bit_count(),flush=True)
    rng=random.Random(seed)
    order=list(clues)
    rng.shuffle(order)
    order.sort(key=lambda f:clues[f]!=0)
    trials=[]
    # Keep a comparable clue density where the verified removals permit it.
    desired_clues=round(len(p.FACES)*101/217)
    for i,f in enumerate(order):
        if len(clues)<=desired_clues:
            break
        trial={g:n for g,n in clues.items() if f!=g}
        try:
            alternatives,nodes=solve(trial,exclude=target,limit=1,seconds=1.2,node_limit=6000)
        except SearchLimit:
            trials.append({'face':f,'result':'unknown-kept'})
            continue
        trials.append({'face':f,'result':'multiple-kept' if alternatives else 'unique-removed','nodes':nodes})
        if not alternatives:
            clues=trial
        if (i+1)%25==0:
            print('Clue deletion',i+1,'/',len(order),'remaining',len(clues),flush=True)
    print('Final verification with',len(clues),'clues',flush=True)
    # Completed exclusion proves uniqueness; a timeout is never counted as proof.
    alternatives,proof_nodes=solve(clues,exclude=target,seconds=120,node_limit=1000000)
    assert alternatives==[] and p.valid_loop(target)
    assert all((target&p.FMASK[f]).bit_count()==n for f,n in clues.items())
    found,count_nodes=solve(clues,seconds=120,node_limit=1000000)
    assert found==[target]
    alternatives,reverse_nodes=solve(clues,exclude=target,reverse=True,seconds=120,node_limit=1000000)
    assert alternatives==[]
    basic,bt=p.propagate(clues)
    pair,pt=p.propagate(clues,True)
    assert basic is not None and pair is not None
    assert all(s<0 or s==int(bool(target>>e&1)) for e,s in enumerate(pair))
    data={'seed':seed,'target_seed':seed+attempt,'width':width,'split_count':splits,'merge_count':merges,
          'target_downhill_acceptance':downhill_acceptance,'target_search_steps':60000,
          'vertices':p.POINTS,'edges':p.EDGES,'faces':p.FACES,'face_edges':p.FACE_EDGES,
          'clues':{str(f):n for f,n in clues.items()},'face_size_counts':dict(Counter(map(len,p.FACES))),
          'solution_count':1,'solution_edges':[e for e in range(p.N) if target>>e&1],
          'basic_fixed':sum(s>=0 for s in basic),'pair_fixed':sum(s>=0 for s in pair),
          'basic_state':basic,'pair_state':pair,'basic_trace':bt,'pair_trace':pt,
          'full_clue_proof_nodes':full_nodes,'proof_search_nodes':proof_nodes,
          'count_search_nodes':count_nodes,'reverse_order_search_nodes':reverse_nodes,
          'clue_removal_trials':trials,'desired_clue_count':desired_clues,
          'elapsed_seconds':round(time.perf_counter()-started,3)}
    (out/'puzzle.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    larger.OUT=out
    larger.render(data,prefix='board')
    print('VERIFIED',json.dumps({'faces':len(p.FACES),'edges':p.N,'clues':len(clues),'target_edges':target.bit_count(),
                                'basic_fixed':data['basic_fixed'],'pair_fixed':data['pair_fixed'],
                                'solution_count':1,'seconds':data['elapsed_seconds']}),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--width',type=int,required=True)
    parser.add_argument('--seed',type=int,required=True)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--downhill-acceptance',type=float,default=.52)
    args=parser.parse_args()
    generate(args.width,args.seed,args.out.resolve(),args.downhill_acceptance)
