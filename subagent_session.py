"""Parent-operated environment bridge; never expose its private session files to a solver."""
import argparse
import json
from pathlib import Path
import time

from harness import Puzzle,Environment,STATES,INSTRUCTIONS,INCREMENTAL_INSTRUCTION,PROGRESS_INSTRUCTION
from selective_view import SelectiveEnvironment,LEGEND
from image_board import render_board
from resume_run import restore_run
from run_harness import tokenizer,dump


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def save(path,value):
    temp=path.with_suffix('.tmp')
    temp.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
    temp.replace(path)


def append(out,kind,**fields):
    with (out/'events.jsonl').open('a',encoding='utf-8') as f:
        f.write(dump({'kind':kind,**fields})+'\n')


def memory(history):
    result=[]
    for item in history:
        kind=item.get('type')
        if kind=='function_call':
            result.append({'tool':item['name'],'arguments':json.loads(item['arguments'])})
        elif kind=='function_call_output':
            output=item['output']
            text=output if isinstance(output,str) else next(p['text'] for p in output if p['type']=='input_text')
            result.append({'result':json.loads(text)})
        elif kind=='message':
            result.append({'progress':'\n'.join(p['text'] for p in item.get('content',[]) if p['type']=='output_text')})
        elif kind=='reasoning':
            texts=[p['text'] for p in item.get('summary',[]) if p.get('type')=='summary_text']
            if texts: result.append({'api_summary':'\n'.join(texts)})
    return result


def snapshot(env):
    return {'state':env.state,'notes':env.notes,'checkpoints':env.checkpoints,
            'revealed_edges':sorted(env.revealed_edges),'solved':env.solved}


def initialize(source,out,puzzle_path):
    raw=read(puzzle_path)
    enc,count=tokenizer('gpt-6.2-astra','o200k_base')
    env=SelectiveEnvironment(Puzzle(raw),count,incremental=True)
    restored=restore_run(source,env,'gpt-6.2-astra','high',enc.name,input_mode='selective')
    out.mkdir(parents=True,exist_ok=False)
    config={'execution':'codex_subagent','model':'gpt-6.2-astra','reasoning':'high','input_mode':'selective',
            'incremental':True,'mark_limit':8,'repair_first':True,'max_tool_calls':159,'seconds':2700,
            'generation_tokens_measured':False,'prior_api_output_tokens':restored['summary']['output_tokens']}
    session={'puzzle_path':str(puzzle_path.resolve()),'source':str(source.resolve()),'started_at':time.time(),
             'actions':0,'config':config,**snapshot(env)}
    save(out/'session.json',session)
    save(out/'puzzle.json',env.puzzle.public())
    instructions=INSTRUCTIONS.replace('Coordinates and face boundary lists describe\nthe board.',LEGEND)
    instructions=instructions.replace('Use mark to make any number of simultaneous changes, including erasures.',
                                      'Use mark to make small batches of changes, including erasures.')
    instructions+='\n'+INCREMENTAL_INSTRUCTION+'\n'+PROGRESS_INSTRUCTION
    names={v:k for k,v in STATES.items()}
    packet={'instructions':instructions,'previous_visible_history':memory(restored['history']),
            'current_marks':[{'edge':e,'state':names[s]} for e,s in enumerate(env.state) if s!=-1],
            'notes':env.notes,'checkpoints':list(env.checkpoints),
            'handoff':'Continue the same partially marked puzzle. Hidden reasoning was not transferred. No correctness scores are provided.'}
    (out/'solver-memory.json').write_text(dump(packet),encoding='utf-8')
    image=render_board(env.puzzle,env.state,out/'overview-0000.png',overview=True)
    append(out,'start',seq=1,elapsed=0,config=config,state=env.state,initial_notes=env.notes)
    return {'memory':str((out/'solver-memory.json').resolve()),'overview':str(image.resolve()),'config':config}


def unrestrict(source,out,model=None):
    previous=read(source/'session.json')
    if previous['solved'] or previous['config']['input_mode']!='selective':
        raise ValueError('Expected an unfinished selective native session')
    _,count=tokenizer('gpt-6.2-astra','o200k_base')
    env=Environment(Puzzle(read(previous['puzzle_path'])),count,incremental=True)
    for key in ('state','notes','checkpoints','solved'):setattr(env,key,previous[key])
    config={**previous['config'],'model':model or previous['config']['model'],
            'input_mode':'numeric','prior_native_tool_calls':previous['actions']}
    session={**previous,'source':str(source.resolve()),'started_at':time.time(),'actions':0,'config':config}
    out.mkdir(parents=True,exist_ok=False)
    save(out/'session.json',session)
    save(out/'puzzle.json',env.puzzle.public())
    save(out/'full-view.json',env.observe(None))
    instructions=INSTRUCTIONS.replace('Use mark to make any number of simultaneous changes, including erasures.',
                                      'Use mark to make small batches of changes, including erasures.')
    instructions+='\n'+INCREMENTAL_INSTRUCTION+'\n'+PROGRESS_INSTRUCTION
    (out/'solver-instructions.txt').write_text(instructions,encoding='utf-8')
    image=render_board(env.puzzle,env.state,out/'overview-0000.png',overview=False)
    append(out,'start',seq=1,elapsed=0,config=config,state=env.state,initial_notes=env.notes)
    return {'full_view':str((out/'full-view.json').resolve()),
            'instructions':str((out/'solver-instructions.txt').resolve()),'overview':str(image.resolve()),'config':config}


def action(out,request):
    session=read(out/'session.json')
    elapsed=time.time()-session['started_at']
    if session['solved'] or session['actions']>=session['config']['max_tool_calls'] or elapsed>=session['config']['seconds']:
        raise ValueError('Session solved or action/time budget exhausted')
    if set(request)!={'id','tool','arguments','progress'} or request['id']!=session['actions']+1:
        raise ValueError('Expected the next sequential request ID and tool, arguments, progress fields')
    if not isinstance(request['progress'],str) or not request['progress'].strip():
        raise ValueError('A nonempty public solution record is required')
    raw=read(session['puzzle_path']);_,count=tokenizer(session['config']['model'],'o200k_base')
    selective=session['config']['input_mode']=='selective'
    env=(SelectiveEnvironment if selective else Environment)(Puzzle(raw),count,incremental=True)
    for key in ('state','notes','checkpoints','solved'):setattr(env,key,session[key])
    env.revealed_edges=set(session['revealed_edges'])
    before=env.state.copy()
    result=env.execute(request['tool'],request['arguments'])
    if request['tool']=='restore':result.pop('state',None)
    session['actions']+=1
    session.update(snapshot(env));save(out/'session.json',session)
    changes=[{'edge':i,'before':a,'after':b} for i,(a,b) in enumerate(zip(before,env.state)) if a!=b]
    chosen=set(raw['solution_edges']);assigned=[e for e,s in enumerate(env.state) if s!=-1]
    correct=sum(env.state[e]==int(e in chosen) for e in assigned)
    score={'assigned':len(assigned),'correct_assigned':correct,'incorrect_assigned':len(assigned)-correct}
    append(out,'progress',seq=2*session['actions'],elapsed=elapsed,call=session['actions'],
           text=request['progress'],state=before)
    append(out,'tool',seq=2*session['actions']+1,elapsed=elapsed,name=request['tool'],
           arguments=request['arguments'],result=result,changes=changes,state=env.state,notes=env.notes,research_score=score)
    image=None
    if result['ok'] and request['tool'] in ('observe','mark','restore'):
        image=str(render_board(env.puzzle,env.state,out/f'overview-{session["actions"]:04d}.png',overview=selective).resolve())
    rows=[json.loads(line) for line in (out/'events.jsonl').read_text(encoding='utf-8').splitlines()]
    save(out/'summary.json',{'status':'solved' if env.solved else 'running','solved':env.solved,
        'faces':len(env.puzzle.faces),'edges':len(env.state),'vertices':len(env.puzzle.vertices),
        'seconds':round(elapsed,3),'model_calls':None,'tool_calls':session['actions'],
        'mark_edge_edits':sum(len(row.get('changes',[])) for row in rows if row.get('name')=='mark'),
        'restored_edges':sum(len(row.get('changes',[])) for row in rows if row.get('name')=='restore'),
        'restore_calls':sum(row.get('name')=='restore' for row in rows),**score,'config':session['config']})
    response={'id':request['id'],'public':result,'overview':image,'remaining_calls':session['config']['max_tool_calls']-session['actions']}
    reply=out/f'reply-{request["id"]:04d}.json'
    save(reply,response)
    return {**response,'reply_path':str(reply.resolve()),'research_only':score}


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('mode',choices=['init','unrestrict','act','finish'])
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--source',type=Path)
    parser.add_argument('--puzzle',type=Path)
    parser.add_argument('--request')
    parser.add_argument('--model',help='Model metadata for a new unrestricted native session')
    args=parser.parse_args()
    if args.mode=='init':result=initialize(args.source,args.out,args.puzzle)
    elif args.mode=='unrestrict':result=unrestrict(args.source,args.out,args.model)
    elif args.mode=='act':result=action(args.out,json.loads(args.request))
    else:
        from replay import build_replay
        build_replay(args.out);result={'replay':str((args.out/'replay.html').resolve())}
    print(dump(result))
