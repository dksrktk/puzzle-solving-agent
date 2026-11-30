"""Research-only baseline/treatment comparison from immutable event records."""
import importlib.util
import json
from pathlib import Path
import sys

BASE=Path(__file__).resolve().parent
ROOT=BASE.parents[1]
sys.path.insert(0,str(ROOT))
from harness import Puzzle,Environment
spec=importlib.util.spec_from_file_location('propagation_audit',ROOT/'experiments/strategy-comparison-r1/audit_propagation.py')
audit=importlib.util.module_from_spec(spec);spec.loader.exec_module(audit)
audit.self_check()
solution=set(json.loads((ROOT/'expanded-results.json').read_text(encoding='utf-8'))['solution_edges'])

def measure(directory):
    rows=[json.loads(line) for line in (directory/'events.jsonl').read_text(encoding='utf-8').splitlines()]
    actions=[r for r in rows if r['kind']=='tool']
    summary=json.loads((directory/'summary.json').read_text(encoding='utf-8'))
    puzzle=Puzzle(json.loads((directory/'puzzle.json').read_text(encoding='utf-8')))
    first_loop=None;first_clues=None;first_full=None
    for i,a in enumerate(actions):
        env=Environment(puzzle,len);env.state=a['state']
        if first_loop is None and env.submit()['success']:first_loop={'request':i+1,'seconds':round(a['elapsed'],3)}
        if first_clues is None and all(sum(a['state'][e]==1 for e in puzzle.face_edges[f])==n for f,n in puzzle.clues.items()):
            first_clues={'request':i+1,'seconds':round(a['elapsed'],3)}
        if first_full is None and -1 not in a['state']:first_full={'request':i+1,'seconds':round(a['elapsed'],3)}
    final=actions[-1]['state']
    deductions=audit.deductions(puzzle,final)
    examples={}
    for edge,premises in ((421,[419,422]),(372,[374,375])):
        appearances=[]
        for i,a in enumerate(actions):
            if all(a['state'][p]==1 for p in premises):
                appearances.append({'request':i+1,'edge_state':a['state'][edge]})
        examples[str(edge)]={'when_two_supporting_lines_present':appearances,'final_state':final[edge]}
    progress=[r['text'] for r in rows if r['kind']=='progress']
    result={'model':summary['config']['model'],'status':summary['status'],'solved':summary['solved'],
        'seconds':summary['seconds'],'tool_calls':len(actions),'mark_calls':sum(a['name']=='mark' for a in actions),
        'mark_edits':sum(len(a['changes']) for a in actions if a['name']=='mark'),
        'assigned_edge_revisions':sum(c['before']!=-1 for a in actions if a['name']=='mark' for c in a['changes']),
        'unknown_to_cross':sum(c['before']==-1 and c['after']==0 for a in actions if a['name']=='mark' for c in a['changes']),
        'incorrect_unknown_to_cross':sum(c['before']==-1 and c['after']==0 and c['edge'] in solution for a in actions if a['name']=='mark' for c in a['changes']),
        'incorrect_new_assignments':sum(c['before']==-1 and c['after']!=int(c['edge'] in solution) for a in actions if a['name']=='mark' for c in a['changes']),
        'restore_calls':sum(a['name']=='restore' for a in actions),
        'restored_edges':sum(len(a['changes']) for a in actions if a['name']=='restore'),
        'local_error_responses':sum(bool(a['result'].get('violations')) for a in actions),
        'rejected_requests':sum(not a['result']['ok'] for a in actions),
        'first_valid_loop':first_loop,'first_all_clues':first_clues,'first_fully_marked':first_full,
        'final_unknown':final.count(-1),'final_wrong':summary['incorrect_assigned'],
        'final_direct_forced_unknowns':len(deductions),
        'fully_labeled_progress':sum(all(label+':' in t for label in ('Observation','Choice','Action','Update')) for t in progress),
        'examples':examples}
    return result

if __name__=='__main__':
    results={}
    for condition in ('baseline','propagation'):
        results[condition]={}
        for model in ('astra','sol'):
            treatment=BASE/'private' if (BASE/'private').exists() else BASE
            path=ROOT/'experiments/strategy-comparison-r1'/model if condition=='baseline' else treatment/model
            if not (path/'summary.json').exists():continue
            result=measure(path);results[condition][model]=result
            print(condition,model,json.dumps({k:v for k,v in result.items() if k!='examples'},ensure_ascii=False))
    (BASE/'baseline-comparison.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
