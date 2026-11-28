"""Small irregular Slitherlink experiment. Python standard library only.

Run: python pilot.py. Enumerates the entire cycle space AND independently
enumerates simple cycles by DFS. Outputs exact results as JSON.
"""
from itertools import product
from pathlib import Path
import json
import random

OUT = Path(__file__).resolve().parent
POINTS = [(0,0),(1.05,.03),(2.02,0),(3,0),
          (-.17,1.04),(.87,.83),(2.15,1.12),(3,1),
          (0,2.03),(1.14,2.18),(1.88,1.91),(3,2.05),
          (0,3),(1,3),(2.07,3),(3,3)]
# Split the top-left and bottom-right cells, merge one triangle with a quad.
FACES = [[0,1,5], [0,5,9,8,4], [1,2,6,5], [2,3,7,6],
         [5,6,10,9], [6,7,11,10], [8,9,13,12], [9,10,14,13],
         [10,11,15], [10,15,14]]
EDGES = sorted({tuple(sorted((a,b))) for f in FACES
                for a,b in zip(f, f[1:]+f[:1])})
FACE_EDGES = [[EDGES.index(tuple(sorted((a,b))))
               for a,b in zip(f,f[1:]+f[:1])] for f in FACES]
INCIDENT = [[i for i,e in enumerate(EDGES) if v in e] for v in range(len(POINTS))]
FMASK = [sum(1<<e for e in face) for face in FACE_EDGES]
N = len(EDGES)

def valid_loop(mask):
    active = {v for v,es in enumerate(INCIDENT) if any(mask>>e&1 for e in es)}
    if not active or any(sum(mask>>e&1 for e in INCIDENT[v]) != 2 for v in active):
        return False
    seen = {next(iter(active))}
    todo = list(seen)
    while todo:
        v = todo.pop()
        for e in INCIDENT[v]:
            if mask>>e&1:
                w = EDGES[e][0] ^ EDGES[e][1] ^ v
                if w not in seen:
                    seen.add(w)
                    todo.append(w)
    return seen == active

def enumerate_boundaries():
    boundaries = []
    for bits in range(1<<len(FACES)):
        mask = 0
        for f,m in enumerate(FMASK):
            if bits>>f&1:
                mask ^= m
        boundaries.append(mask)
    assert len(set(boundaries)) == 1<<len(FACES)
    return {m for m in boundaries if valid_loop(m)}

def enumerate_dfs():
    cycles = set()
    def visit(start, v, seen, mask):
        for e in INCIDENT[v]:
            w = EDGES[e][0] ^ EDGES[e][1] ^ v
            if w == start and len(seen) >= 3:
                cycles.add(mask | 1<<e)
            elif w > start and w not in seen:
                visit(start, w, seen | {w}, mask | 1<<e)
    for start in range(len(POINTS)):
        visit(start, start, {start}, 0)
    return cycles

def face_label(f):
    label = ''
    while f>=0:
        label = chr(65+f%26)+label
        f = f//26-1
    return label

def constraints(clues):
    return [(FACE_EDGES[f], {n}, f'face {face_label(f)}') for f,n in clues.items()] + [
        (es, {0,2}, f'vertex {v}') for v,es in enumerate(INCIDENT)]

PAIR_CACHE = {}
def pair_table(a, b, na, nb):
    key = (a,b,na,nb)
    if key in PAIR_CACHE:
        return PAIR_CACHE[key]
    shared = set(FACE_EDGES[a]) & set(FACE_EDGES[b])
    assert len(shared) == 1
    u,v = EDGES[next(iter(shared))]
    edges = sorted(set(FACE_EDGES[a]+FACE_EDGES[b]+INCIDENT[u]+INCIDENT[v]))
    local = {e:i for i,e in enumerate(edges)}
    groups = [(FACE_EDGES[a],{na}), (FACE_EDGES[b],{nb}),
              (INCIDENT[u],{0,2}), (INCIDENT[v],{0,2})]
    masks = [(sum(1<<local[e] for e in es),allowed) for es,allowed in groups]
    rows = [bits for bits in range(1<<len(edges))
            if all((bits&m).bit_count() in allowed for m,allowed in masks)]
    PAIR_CACHE[key] = edges, rows
    return edges, rows

def propagate(clues, pairs=False):
    state = [-1]*N
    trace = []
    while True:
        changed = False
        for es,allowed,label in constraints(clues):
            unknown = [e for e in es if state[e]<0]
            used = sum(state[e]==1 for e in es)
            counts = [n-used for n in allowed if used<=n<=used+len(unknown)]
            if not counts:
                return None,trace
            if unknown and (max(counts)==0 or min(counts)==len(unknown)):
                value = int(min(counts)==len(unknown))
                for e in unknown:
                    state[e]=value
                trace.append({'reason':label,'assignments':[[e,value] for e in unknown]})
                changed = True
        if changed:
            continue
        if pairs:
            for a in clues:
                for b in clues:
                    if b<=a or len(set(FACE_EDGES[a]) & set(FACE_EDGES[b])) != 1:
                        continue
                    es,rows = pair_table(a,b,clues[a],clues[b])
                    rows = [r for r in rows if all(state[e]<0 or (r>>i&1)==state[e]
                                                 for i,e in enumerate(es))]
                    if not rows:
                        return None,trace
                    forced = []
                    for i,e in enumerate(es):
                        values = {r>>i&1 for r in rows}
                        if state[e]<0 and len(values)==1:
                            value = values.pop()
                            state[e] = value
                            forced.append([e,value])
                    if forced:
                        trace.append({'reason':f'pair {face_label(a)}+{face_label(b)}',
                                      'assignments':forced,'local_completions':len(rows)})
                        changed = True
        if not changed:
            return state,trace

def geometry_check():
    def cross(a,b,c):
        return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
    for i,(a,b) in enumerate(EDGES):
        for c,d in EDGES[i+1:]:
            if len({a,b,c,d})==4:
                assert not (cross(POINTS[a],POINTS[b],POINTS[c])*cross(POINTS[a],POINTS[b],POINTS[d])<0
                            and cross(POINTS[c],POINTS[d],POINTS[a])*cross(POINTS[c],POINTS[d],POINTS[b])<0)
    assert len(POINTS)-len(EDGES)+len(FACES)==1
    assert all(sum(e in f for f in FACE_EDGES) in (1,2) for e in range(N))

def verify_general_rule():
    """Exhaustive local checks, separate from the board and pair propagator.

    Low face: n sides, clue 1; high face: m sides, clue m-1.
    Shared edge s meets low edge q and high edge t at a degree-3 vertex.
    Only these two clue constraints and this vertex are imposed.
    """
    checks = []
    for n in range(3,9):
        for m in range(3,9):
            count = 0
            for bits in product((0,1), repeat=n+m-1):
                s,q,t = bits[:3]
                low = bits[3:n+1]
                high = bits[n+1:]
                if s+q+sum(low)!=1 or s+t+sum(high)!=m-1 or s+q+t not in (0,2):
                    continue
                count += 1
                assert t==1 and not any(low) and s+q==1
            assert count == m-1
            checks.append({'low_sides':n,'high_sides':m,'valid_local_assignments':count})
    # With a fourth edge r at the vertex, t is no longer forced on.
    s,q,t,r = 1,0,0,1
    assert s+q+t+r==2 and s+q==1 and s+t+1==2 and t==0
    return checks

def main():
    geometry_check()
    general_rule = verify_general_rule()
    loops = sorted(enumerate_boundaries())
    assert set(loops)==enumerate_dfs(), 'Independent exhaustive solvers disagree'
    vectors = {m:[(m&fm).bit_count() for fm in FMASK] for m in loops}
    rng = random.Random(20261127)
    options = []
    for target in rng.sample(loops,min(500,len(loops))):
        full = vectors[target]
        if 0 in full or max(full)<3:
            continue
        clues = dict(enumerate(full))
        order = list(clues)
        rng.shuffle(order)
        for f in order:
            trial = {g:n for g,n in clues.items() if g!=f}
            if sum(all(vectors[m][g]==n for g,n in trial.items()) for m in loops)==1:
                clues=trial
        solutions = [m for m in loops if all(vectors[m][f]==n for f,n in clues.items())]
        assert solutions==[target]
        basic,bt = propagate(clues)
        pair,pt = propagate(clues,True)
        assert basic is not None and pair is not None
        assert all(x<0 or x==(target>>e&1) for e,x in enumerate(pair))
        nb,np = sum(x>=0 for x in basic),sum(x>=0 for x in pair)
        if np>nb:
            options.append(((np==N,np-nb,-nb,-len(clues)), target,clues,basic,pair,bt,pt))
    assert options, 'No suitable local-rule example found'
    _,target,clues,basic,pair,bt,pt = max(options,key=lambda x:x[0])
    removal = {chr(65+f):sum(all(vectors[m][g]==n for g,n in clues.items() if g!=f)
                           for m in loops) for f in clues}
    assert all(n>1 for n in removal.values())
    result = {'vertices':POINTS,'edges':EDGES,'faces':FACES,'face_edges':FACE_EDGES,
              'cycle_space_size':1<<len(FACES),'simple_cycles':len(loops),
              'clues':{chr(65+f):n for f,n in clues.items()},'solution_count':1,
              'solution_edges':[e for e in range(N) if target>>e&1],
              'solution_mask':target,'clue_removal_solution_counts':removal,
              'basic_fixed':sum(x>=0 for x in basic),'pair_fixed':sum(x>=0 for x in pair),
              'edge_count':N,'basic_state':basic,'pair_state':pair,
              'basic_trace':bt,'pair_trace':pt,
              'general_rule_checks':general_rule,
              'general_rule_counterexamples':0}
    (OUT/'results.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k not in
                      ('vertices','edges','faces','face_edges','basic_trace','pair_trace',
                       'basic_state','pair_state','general_rule_checks')},indent=2))
    print('PAIR TRACE',json.dumps(pt))

if __name__=='__main__':
    main()
