"""Retrospective audit of visible local deductions; never sent to solvers."""
import json
from collections import Counter,deque
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from harness import Puzzle

def deductions(puzzle,state):
    result={}
    def offer(edges,value,kind,scope,premises,**where):
        for edge in edges:
            result.setdefault(edge,[]).append(dict(value=value,kind=kind,scope=scope,
                premises=[{'edge':e,'state':state[e]} for e in premises],**where))
    for f,n in puzzle.clues.items():
        edges=puzzle.face_edges[f]
        lines=[e for e in edges if state[e]==1]
        crosses=[e for e in edges if state[e]==0]
        unknown=[e for e in edges if state[e]==-1]
        if len(lines)==n:offer(unknown,0,'face_saturated',edges,lines,face=f)
        if len(lines)+len(unknown)==n:offer(unknown,1,'face_remaining',edges,crosses,face=f)
    for v,edges in enumerate(puzzle.incident):
        lines=[e for e in edges if state[e]==1]
        unknown=[e for e in edges if state[e]==-1]
        if len(lines)==2:offer(unknown,0,'vertex_two_lines',edges,lines,vertex=v)
        if len(unknown)==1 and len(lines)<=1:
            offer(unknown,len(lines),'vertex_last_unknown',edges,[e for e in edges if state[e]!=-1],vertex=v)
    return result

def separation(puzzle,vertices,updates):
    targets={v for u in updates for v in puzzle.edges[u['edge']]}
    distance={v:0 for v in vertices};todo=deque(vertices)
    while todo:
        v=todo.popleft()
        if v in targets:return distance[v]
        for e in puzzle.incident[v]:
            for w in puzzle.edges[e]:
                if w not in distance:distance[w]=distance[v]+1;todo.append(w)

def audit(directory):
    puzzle=Puzzle(json.loads((directory/'puzzle.json').read_text(encoding='utf-8')))
    raw=json.loads((ROOT/'expanded-results.json').read_text(encoding='utf-8'))
    solution=set(raw['solution_edges'])
    rows=[json.loads(line) for line in (directory/'events.jsonl').read_text(encoding='utf-8').splitlines()]
    actions=[r for r in rows if r['kind']=='tool']
    adjacent=[[] for _ in puzzle.edges]
    for f,edges in enumerate(puzzle.face_edges):
        for e in edges:adjacent[e].append(f)
    numbered={e for e,faces in enumerate(adjacent) if any(f in puzzle.clues for f in faces)}
    first_all_clues=next(i+1 for i,a in enumerate(actions) if all(sum(a['state'][e]==1 for e in puzzle.face_edges[f])==n for f,n in puzzle.clues.items()))
    examples=[];counts=Counter();before=rows[0]['state'];per_step=[]
    for i,a in enumerate(actions):
        state=a['state'];before_deductions=deductions(puzzle,before);after=deductions(puzzle,state)
        blank_changes=[c for c in a['changes'] if c['edge'] not in numbered] if a['name']=='mark' else []
        if i+1<=first_all_clues:counts['blank_edits_before_first_all_clues']+=len(blank_changes)
        if a['name']=='mark':counts['blank_edits_total']+=len(blank_changes)
        nearby={v for c in a['changes'] for v in puzzle.edges[c['edge']]}
        newly_left=[]
        if a['name']=='mark' and not a['result'].get('violations'):
            for e,proofs in after.items():
                for proof in proofs:
                    value=proof['value']
                    if any(p['value']==value for p in before_deductions.get(e,[])):continue
                    if proof.get('vertex') not in nearby:continue
                    if not all(p['state']==int(p['edge'] in solution) for p in proof['premises']):continue
                    assert value==int(e in solution)
                    later=actions[i+1:]
                    first_mark=next((i+2+j for j,b in enumerate(later) if b['state'][e]!=-1),None)
                    stable=all(all(b['state'][p['edge']]==p['state'] for p in proof['premises']) for b in later)
                    next_mark=next((b for b in later if b['name']=='mark'),None)
                    example={'request':i+1,'edge':e,'value':value,'adjacent_faces':adjacent[e],
                             'touches_numbered_face':e in numbered,'proof':proof,'first_later_mark':first_mark,
                             'premises_stable_to_end':stable,'final_state':actions[-1]['state'][e],
                             'next_mark_vertex_distance':separation(puzzle,[proof['vertex']],next_mark['arguments']['updates']) if next_mark else None}
                    newly_left.append(e);examples.append(example);break
        per_step.append({'request':i+1,'tool':a['name'],'blank_changes':blank_changes,
                         'immediate_deductions_left':len(after),'new_verified_nearby_deductions_left':newly_left,
                         'unreported_conflicts':{e:proofs for e,proofs in after.items()
                             if len({p['value'] for p in proofs})>1 and not a['result'].get('violations')}})
        before=state
    final_deductions=deductions(puzzle,actions[-1]['state'])
    result={'first_all_clues_request':first_all_clues,'blank_region_edges':len(puzzle.edges)-len(numbered),
            **counts,'final_unknown':actions[-1]['state'].count(-1),
            'final_directly_deducible_unknowns':len(final_deductions),
            'final_blank_directly_deducible_unknowns':sum(e not in numbered for e in final_deductions),
            'new_verified_nearby_deductions_left':len(examples),
            'per_step':per_step,'examples':examples}
    return result

def self_check():
    from types import SimpleNamespace
    patch=SimpleNamespace(clues={0:3,1:0},face_edges=[[0,1,2,3],[3,4,5,6]],
        incident=[[0,1,9,10],[1,3,4,7],[0,2,11,12],[2,3,6,8],[4,5],[5,6]])
    # The user's 3|0 patch; exterior stubs continue into an unspecified board.
    state=[-1]*13
    for _ in range(3):
        for e,proofs in deductions(patch,state).items():
            values={p['value'] for p in proofs}
            assert len(values)==1
            state[e]=values.pop()
    assert state==[1,1,1,0,0,0,0,1,1,0,0,0,0]

if __name__=='__main__':
    self_check()
    combined={}
    for model in ('astra','sol'):
        result=audit(ROOT/'experiments/strategy-comparison-r1'/model)
        combined[model]=result
        print(model,json.dumps({k:v for k,v in result.items() if k not in ('per_step','examples')},ensure_ascii=False))
        stable=[e for e in result['examples'] if e['premises_stable_to_end'] and e['first_later_mark'] is None and not e['touches_numbered_face']]
        print('Stable unmarked blank-region examples:',json.dumps(stable[:5],ensure_ascii=False))
        print('Early blank-edit requests:',[s['request'] for s in result['per_step'] if s['blank_changes'] and s['request']<=result['first_all_clues_request']])
        print('Requests with unreported cross-rule conflicts:',[s['request'] for s in result['per_step'] if s['unreported_conflicts']])
    Path(__file__).with_name('propagation-audit.json').write_text(json.dumps(combined,ensure_ascii=False,indent=2),encoding='utf-8')
