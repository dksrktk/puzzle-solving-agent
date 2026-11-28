"""217-face / 472-edge experiment. Run: python expanded.py."""
from collections import Counter
from pathlib import Path
import json
import random
import time
import pilot as p
from larger import make_graph, render
from exact import solve, SearchLimit, load_graph

OUT=Path(__file__).resolve().parent

def target_loop(seed):
    rng=random.Random(seed)
    # Start with the whole board boundary and fold it inward by toggling faces.
    mask=0
    for fm in p.FMASK:
        mask ^= fm
    assert p.valid_loop(mask)
    best=mask
    for step in range(20000):
        candidate=mask ^ rng.choice(p.FMASK)
        if not p.valid_loop(candidate):
            continue
        if candidate.bit_count()>=mask.bit_count() or rng.random()<.52:
            mask=candidate
        if mask.bit_count()>best.bit_count():
            best=mask
        if best.bit_count()>=220:
            return best
    assert best.bit_count()>=180
    return best

def main():
    start=time.perf_counter()
    expected=p.enumerate_boundaries()
    actual,_=solve({},limit=1000)
    assert set(actual)==expected and len(actual)==327
    old=json.loads((OUT/'larger-results.json').read_text(encoding='utf-8'))
    load_graph(old)
    oldtarget=sum(1<<e for e in old['solution_edges'])
    oldclues={int(f):n for f,n in old['clues'].items()}
    found,_=solve(oldclues)
    assert found==[oldtarget]
    found,_=solve(oldclues,exclude=oldtarget)
    assert found==[]
    for f in list(oldclues)[:3]:
        found,_=solve({g:n for g,n in oldclues.items() if f!=g},exclude=oldtarget,limit=1)
        assert len(found)==1 and found[0]!=oldtarget
    print('New solver validated on all 327 small-board loops and previous unique puzzle.',flush=True)
    seed=20261129
    make_graph(seed,width=15,split_count=56,merge_count=64)
    print('Graph:',len(p.FACES),'faces,',p.N,'edges',dict(Counter(map(len,p.FACES))),flush=True)
    target=target_loop(seed)
    print('Target loop:',target.bit_count(),'edges',flush=True)
    clues={f:(target&fm).bit_count() for f,fm in enumerate(p.FMASK)}
    alternatives,nodes=solve(clues,exclude=target)
    assert alternatives==[], 'Full clues not unique; choose a different target.'
    print('Full-clue uniqueness proved, nodes:',nodes,flush=True)
    rng=random.Random(seed)
    order=list(clues)
    rng.shuffle(order)
    order.sort(key=lambda f:clues[f]!=0)
    trials=[]
    for i,f in enumerate(order):
        trial={g:n for g,n in clues.items() if f!=g}
        try:
            alternatives,nodes=solve(trial,exclude=target,limit=1,seconds=1.2,node_limit=6000)
        except SearchLimit:
            trials.append({'face':f,'result':'unknown-kept'})
            continue
        status='multiple-kept' if alternatives else 'unique-removed'
        trials.append({'face':f,'result':status,'nodes':nodes})
        if not alternatives:
            clues=trial
        if (i+1)%20==0:
            print('Removal trials',i+1,'/',len(order),'remaining clues',len(clues),flush=True)
    # All accepted removals have a completed proof; these final searches recheck
    # the entire final instance using both solution counting and exclusion.
    print('Final proof with',len(clues),'clues',flush=True)
    found,nodes=solve(clues,seconds=120,node_limit=1000000)
    assert found==[target]
    alternatives,reverse_nodes=solve(clues,exclude=target,reverse=True,seconds=120)
    assert alternatives==[]
    basic,bt=p.propagate(clues)
    pair,pt=p.propagate(clues,True)
    assert basic is not None and pair is not None
    assert all(x<0 or x==(target>>e&1) for e,x in enumerate(pair))
    nb,np=sum(x>=0 for x in basic),sum(x>=0 for x in pair)
    print('Inference:',nb,'basic,',np,'pairs,',p.N-np,'unresolved.',flush=True)
    relaxed_status='unknown'
    relaxed_edges=[]
    try:
        relaxed,_=solve(clues,exclude=target,limit=1,connected=False,seconds=10)
        if relaxed:
            assert not p.valid_loop(relaxed[0])
            relaxed_status='multiple'
            relaxed_edges=[e for e in range(p.N) if relaxed[0]>>e&1]
        else:
            relaxed_status='unique'
    except SearchLimit:
        pass
    data={'seed':seed,'vertices':p.POINTS,'edges':p.EDGES,'faces':p.FACES,
          'face_edges':p.FACE_EDGES,'clues':{str(f):n for f,n in clues.items()},
          'face_size_counts':dict(Counter(map(len,p.FACES))),
          'solution_count':1,'solution_edges':[e for e in range(p.N) if target>>e&1],
          'basic_fixed':nb,'pair_fixed':np,'basic_state':basic,'pair_state':pair,
          'basic_trace':bt,'pair_trace':pt,'proof_search_nodes':nodes,
          'reverse_order_search_nodes':reverse_nodes,'clue_removal_trials':trials,
          'relaxed_uniqueness':relaxed_status,'relaxed_alternative_edges':relaxed_edges,
          'elapsed_seconds':round(time.perf_counter()-start,2)}
    (OUT/'expanded-results.json').write_text(json.dumps(data,indent=2),encoding='utf-8')
    render(data,prefix='expanded')
    print('RESULT',json.dumps({'faces':len(p.FACES),'edges':p.N,'clues':len(clues),
          'basic_fixed':nb,'pair_fixed':np,'unresolved':p.N-np,'solution_count':1,
          'nodes':nodes,'reverse_nodes':reverse_nodes,'relaxed':relaxed_status,
          'removal_trial_results':dict(Counter(t['result'] for t in trials)),
          'seconds':data['elapsed_seconds']}),flush=True)

if __name__=='__main__':
    main()
