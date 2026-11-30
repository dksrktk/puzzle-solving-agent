"""Audit delayed local marks; counts are observable proxies, not inferred cognition."""
from compare import audit,BASE,ROOT,Puzzle
import json

solution=set(json.loads((ROOT/'expanded-results.json').read_text(encoding='utf-8'))['solution_edges'])

def examine(directory):
    puzzle=Puzzle(json.loads((directory/'puzzle.json').read_text(encoding='utf-8')))
    rows=[json.loads(line) for line in (directory/'events.jsonl').read_text(encoding='utf-8').splitlines()]
    actions=[r for r in rows if r['kind']=='tool']
    before=rows[0]['state'];cases=[]
    for i,action in enumerate(actions):
        state=action['state'];prior=audit.deductions(puzzle,before)
        touched={v for c in action['changes'] for v in puzzle.edges[c['edge']]}
        if action['name']=='mark' and not action['result'].get('violations'):
            for edge,proofs in audit.deductions(puzzle,state).items():
                for proof in proofs:
                    value=proof['value']
                    if proof.get('vertex') not in touched:continue
                    if any(p['value']==value for p in prior.get(edge,[])):continue
                    if not all(p['state']==int(p['edge'] in solution) for p in proof['premises']):continue
                    assert value==int(edge in solution)
                    later_marks=0;resolved=None;invalidated=None;first_mark_distance=None
                    for j,next_action in enumerate(actions[i+1:],i+2):
                        if any(next_action['state'][p['edge']]!=p['state'] for p in proof['premises']):invalidated=j;break
                        if next_action['name']=='mark' and next_action['changes']:
                            later_marks+=1
                            if first_mark_distance is None:
                                first_mark_distance=audit.separation(puzzle,[proof['vertex']],next_action['arguments']['updates'])
                        if next_action['state'][edge]!=-1:
                            resolved={'request':j,'state':next_action['state'][edge]};break
                    cases.append({'request':i+1,'edge':edge,'value':value,'proof':proof,
                                  'later_mark_requests':later_marks,'first_next_mark_distance':first_mark_distance,
                                  'resolved':resolved,'premises_invalidated_at':invalidated,
                                  'left_unmarked_with_stable_premises':resolved is None and invalidated is None})
                    break
        before=state
    distant=[c for c in cases if c['first_next_mark_distance'] is not None and c['first_next_mark_distance']>=3]
    return {'new_verified_local_pending_marks':len(cases),'next_mark_at_least_three_edges_away':len(distant),
            'stable_unmarked_at_end':sum(c['left_unmarked_with_stable_premises'] for c in cases),
            'cases':cases}

if __name__=='__main__':
    results={}
    for condition in ('propagation_high','public_low'):
        results[condition]={}
        for model in ('astra','sol'):
            treatment=BASE/'private' if (BASE/'private').exists() else BASE
            path=ROOT/'experiments/propagation-comparison-r1'/model if condition=='propagation_high' else treatment/model
            result=examine(path);results[condition][model]=result
            print(condition,model,json.dumps({k:v for k,v in result.items() if k!='cases'}))
    (BASE/'local-propagation-audit.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
