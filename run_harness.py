"""Responses API runner. Secrets stay in memory; each run gets an exclusive log directory."""
import argparse
import copy
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
import urllib.error
import urllib.request
import uuid

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'.deps'))
os.environ.setdefault('TIKTOKEN_CACHE_DIR',str(ROOT/'.token-cache'))
from harness import Puzzle,Environment,TOOLS,INSTRUCTIONS,PROGRESS_INSTRUCTION

def dump(value):
    return json.dumps(value,ensure_ascii=False,separators=(',',':'))

def tokenizer(model,encoding=None):
    import tiktoken
    enc=tiktoken.get_encoding(encoding) if encoding else tiktoken.encoding_for_model(model)
    return enc,lambda text:len(enc.encode(text,disallowed_special=()))

def read_stream(response,on_event=None):
    data=[]
    final=None
    def consume(lines):
        nonlocal final
        raw='\n'.join(lines)
        if not raw or raw=='[DONE]':
            return
        event=json.loads(raw)
        if on_event:
            on_event(event)
        if event.get('type') in ('response.completed','response.incomplete','response.failed'):
            final=event['response']
        elif event.get('type')=='error':
            raise RuntimeError('API stream error: '+str(event.get('message','unknown error')))
    for raw in response:
        line=raw.decode('utf-8').rstrip('\r\n')
        if not line:
            consume(data)
            data=[]
        elif line.startswith('data:'):
            data.append(line[5:].lstrip(' '))
    consume(data)
    if final is None:
        raise RuntimeError('API stream ended without a terminal response')
    return final

def api(key,path,payload=None,timeout=240,on_event=None):
    body=None if payload is None else dump(payload).encode('utf-8')
    request=urllib.request.Request('https://api.openai.com/v1/'+path,data=body,
              headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(request,timeout=timeout) as response:
            if payload and payload.get('stream'):
                return read_stream(response,on_event)
            return json.load(response)
    except urllib.error.HTTPError as e:
        try:
            message=json.loads(e.read()).get('error',{}).get('message','Request rejected')
        except Exception:
            message='Request rejected'
        message=re.sub(r'sk-[\w-]+','[redacted]',str(message).replace(key,'[redacted]'))
        raise RuntimeError(f'HTTP {e.code}: {message[:800]}') from None

class Recorder:
    def __init__(self,directory,puzzle,solution):
        self.directory=directory
        self.directory.mkdir(parents=True,exist_ok=False)
        self.file=(directory/'events.jsonl').open('x',encoding='utf-8')
        self.solution=set(solution)
        self.start=time.monotonic()
        self.seq=0
        (directory/'puzzle.json').write_text(dump(puzzle.public()),encoding='utf-8')
        (directory/'reasoning-summary.txt').write_text('API 제공 추론 요약 — 내부 추론 원문이 아닙니다.\n\n',encoding='utf-8')
        (directory/'progress.txt').write_text('모델의 진행 메시지 — API 추론 요약과 별도입니다.\n\n',encoding='utf-8')

    def write(self,kind,**fields):
        self.seq+=1
        row={'seq':self.seq,'elapsed':round(time.monotonic()-self.start,4),'kind':kind,**fields}
        self.file.write(dump(row)+'\n')
        self.file.flush()
        if kind=='reasoning_summary':
            with (self.directory/'reasoning-summary.txt').open('a',encoding='utf-8') as transcript:
                transcript.write(f'=== 호출 {fields["call"]} · {row["elapsed"]:.1f}초 ===\n{fields["text"]}\n\n')
        elif kind=='progress':
            with (self.directory/'progress.txt').open('a',encoding='utf-8') as transcript:
                transcript.write(f'=== 호출 {fields["call"]} · {row["elapsed"]:.1f}초 ===\n{fields["text"]}\n\n')

    def score(self,state):
        assigned=[e for e,x in enumerate(state) if x>=0]
        correct=sum(state[e]==int(e in self.solution) for e in assigned)
        return {'assigned':len(assigned),'correct_assigned':correct,'incorrect_assigned':len(assigned)-correct}

def run_episode(source,out,model,key,count_tokens,encoding_name,*,budget=16384,input_budget=200000,
                max_calls=60,per_call=8192,seconds=900,note_budget=2048,initial_notes='',reasoning='high',transport=api,
                progress_updates=False,input_mode='numeric'):
    if input_mode not in ('numeric','image'):
        raise ValueError('input_mode must be numeric or image')
    raw=json.loads(Path(source).read_text(encoding='utf-8'))
    puzzle=Puzzle(raw)
    env=Environment(puzzle,count_tokens,note_budget,initial_notes)
    recorder=Recorder(out,puzzle,raw['solution_edges'])
    instructions=INSTRUCTIONS+('\n'+PROGRESS_INSTRUCTION if progress_updates else '')
    tool_schemas=TOOLS
    if input_mode=='image':
        from image_board import render_board,image_part,LEGEND
        instructions=instructions.replace('Coordinates and face boundary lists describe\nthe board.',LEGEND)
        tool_schemas=copy.deepcopy(TOOLS)
        tool_schemas[0]['description']='View the full board image (null) or a crop around the requested face IDs. No adjacency table is returned.'
    config={'model':model,'reasoning':reasoning,'reasoning_summary':'auto','progress_updates':progress_updates,'input_mode':input_mode,'output_token_budget':budget,'input_token_stop_threshold':input_budget,
            'max_calls':max_calls,'per_call_output_limit':per_call,'seconds':seconds,
            'note_budget':note_budget,'encoding':encoding_name,
            'puzzle_sha256':hashlib.sha256(dump(puzzle.public()).encode()).hexdigest()}
    recorder.write('start',config=config,instructions=instructions,tools=tool_schemas,
                   initial_notes=initial_notes,state=env.state.copy())
    history=[{'role':'user','content':dump({'puzzle':puzzle.public(),
             'initial_state':'all edges unknown','notes':initial_notes,'budgets':config})}]
    if input_mode=='image':
        first_image=render_board(puzzle,env.state,out/'board-initial.png')
        history=[{'role':'user','content':[{'type':'input_text','text':dump({
            'initial_state':'all edges unknown','notes':initial_notes,'budgets':config})},image_part(first_image)]}]
        recorder.write('image',path=first_image.name,sha256=hashlib.sha256(first_image.read_bytes()).hexdigest())
    totals={'input_tokens':0,'output_tokens':0,'cached_tokens':0,'reasoning_tokens':0,
            'model_calls':0,'tool_calls':0,'mark_calls':0,'mark_edge_edits':0,
            'restore_calls':0,'restored_edges':0,'invalid_tool_calls':0,'failed_submissions':0,'reasoning_summary_items':0}
    status='call_budget'
    error=None
    final_note_turn=False
    try:
        for call in range(max_calls):
            elapsed=time.monotonic()-recorder.start
            if elapsed>=seconds:
                status='time_budget'; break
            remaining=budget-totals['output_tokens']
            if remaining<16:
                status='output_budget'; break
            if totals['input_tokens']>=input_budget:
                status='input_budget'; break
            available=[t for t in tool_schemas if t['name']=='write_notes'] if final_note_turn else tool_schemas
            payload={'model':model,'instructions':instructions,'input':history,'tools':available,
                     'parallel_tool_calls':False,'store':False,'include':['reasoning.encrypted_content'],
                     'reasoning':{'effort':reasoning,'summary':'auto'},'max_output_tokens':min(per_call,remaining)}
            recorder.write('request',call=call+1,max_output_tokens=payload['max_output_tokens'])
            response=transport(key,'responses',payload,timeout=min(600,max(1,seconds-elapsed)))
            totals['model_calls']+=1
            usage=response.get('usage') or {}
            for field in ('input_tokens','output_tokens'):
                totals[field]+=usage.get(field,0)
            totals['cached_tokens']+=(usage.get('input_tokens_details') or {}).get('cached_tokens',0)
            totals['reasoning_tokens']+=(usage.get('output_tokens_details') or {}).get('reasoning_tokens',0)
            output=response.get('output',[])
            recorder.write('response',call=call+1,response_id=response.get('id'),model=response.get('model'),
                           service_tier=response.get('service_tier'),status=response.get('status'),
                           incomplete_details=response.get('incomplete_details'),usage=usage,output=output)
            summaries=[part['text'] for item in output if item.get('type')=='reasoning'
                       for part in item.get('summary',[]) if part.get('type')=='summary_text' and part.get('text')]
            totals['reasoning_summary_items']+=len(summaries)
            # Keep any returned summary even if this response exhausted the token budget.
            if summaries:
                recorder.write('reasoning_summary',call=call+1,text='\n\n'.join(summaries),state=env.state.copy())
            messages=[item for item in output if item.get('type')=='message']
            for message in messages:
                text='\n'.join(part['text'] for part in message.get('content',[]) if part.get('type')=='output_text')
                if text:
                    recorder.write('progress',call=call+1,text=text,phase=message.get('phase'),state=env.state.copy())
            if response.get('status')!='completed':
                reason=(response.get('incomplete_details') or {}).get('reason')
                status=('output_budget' if totals['output_tokens']>=budget else 'per_call_output_limit') if reason=='max_output_tokens' else 'model_'+str(response.get('status','invalid_response'))
                break
            if not usage or 'output_tokens' not in usage:
                status='missing_usage'; break
            # Preserve reasoning items (including encrypted reasoning) within this episode.
            history.extend(output)
            calls=[item for item in output if item.get('type')=='function_call']
            if not calls:
                if messages and all(m.get('phase')=='commentary' for m in messages) and not final_note_turn:
                    continue
                status='solved' if env.solved else 'model_stopped'; break
            for tool in calls:
                before=env.state.copy()
                try:
                    args=json.loads(tool['arguments'])
                except (json.JSONDecodeError,TypeError):
                    args=None
                if final_note_turn and tool['name']!='write_notes':
                    result={'ok':False,'error':'The puzzle is complete; only notes may be edited.'}
                else:
                    result=env.execute(tool['name'],args)
                board_image=None
                if input_mode=='image' and result['ok'] and tool['name'] in ('observe','mark','restore'):
                    if tool['name']=='observe':
                        result={k:result[k] for k in ('ok','notes','checkpoints','violations')}
                    if tool['name']=='restore':
                        result.pop('state',None)
                    board_image=render_board(puzzle,env.state,out/f'board-{recorder.seq+1:04d}.png',
                                             args['face_ids'] if tool['name']=='observe' else None)
                    recorder.write('image',path=board_image.name,sha256=hashlib.sha256(board_image.read_bytes()).hexdigest())
                totals['tool_calls']+=1
                changed=[{'edge':e,'before':a,'after':b} for e,(a,b) in enumerate(zip(before,env.state)) if a!=b]
                if not result['ok']:
                    totals['invalid_tool_calls']+=1
                elif tool['name']=='mark':
                    totals['mark_calls']+=1
                    totals['mark_edge_edits']+=len(changed)
                elif tool['name']=='restore':
                    totals['restore_calls']+=1
                    totals['restored_edges']+=len(changed)
                elif tool['name']=='submit' and not result.get('success'):
                    totals['failed_submissions']+=1
                # Research scores are written to disk only. The model gets result, never this event.
                recorder.write('tool',name=tool['name'],arguments=args,result=result,changes=changed,
                               state=env.state.copy(),notes=env.notes,research_score=recorder.score(env.state))
                tool_output=([{'type':'input_text','text':dump(result)},image_part(board_image)]
                             if board_image else dump(result))
                history.append({'type':'function_call_output','call_id':tool['call_id'],'output':tool_output})
            print(f'{out.name}: call {call+1}, tools {totals["tool_calls"]}, edits {totals["mark_edge_edits"]}, output {totals["output_tokens"]}, solved {env.solved}',flush=True)
            if final_note_turn:
                status='solved'; break
            if env.solved:
                final_note_turn=True
    except Exception as e:
        error=f'{type(e).__name__}: {str(e).replace(key,"[redacted]") if key else str(e)}'
        status='api_or_runner_error'
        recorder.write('error',message=error)
    finally:
        final_score=recorder.score(env.state)
        submitted_accuracy=sum((x==1)==(e in recorder.solution) for e,x in enumerate(env.state))
        summary={'status':'solved' if env.solved else status,'solved':env.solved,'stop_reason':status,
                 'vertices':len(puzzle.vertices),'faces':len(puzzle.faces),'edges':len(puzzle.edges),
                 **totals,**final_score,'submitted_edge_accuracy':submitted_accuracy/len(puzzle.edges),
                 'seconds':round(time.monotonic()-recorder.start,3),'notes_tokens':count_tokens(env.notes),
                 'error':error,'config':config}
        recorder.write('end',summary=summary,state=env.state.copy())
        recorder.file.close()
        (out/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
        (out/'notes.txt').write_text(env.notes,encoding='utf-8')
        from replay import build_replay
        build_replay(out)
    return summary,env.notes

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--puzzles',nargs='+',default=['larger-results.json','expanded-results.json'])
    parser.add_argument('--model',default='gpt-6.2-astra')
    parser.add_argument('--reasoning',default='high')
    parser.add_argument('--encoding',default='o200k_base',help='Fixed experimental tokenizer for free notes, not API usage accounting')
    parser.add_argument('--repeats',type=int,default=3)
    parser.add_argument('--workers',type=int,default=2)
    parser.add_argument('--output-budget',type=int,default=16384)
    parser.add_argument('--input-budget',type=int,default=200000)
    parser.add_argument('--max-calls',type=int,default=60)
    parser.add_argument('--per-call',type=int,default=16384)
    parser.add_argument('--seconds',type=int,default=900)
    parser.add_argument('--note-budget',type=int,default=2048)
    parser.add_argument('--carry-notes',action='store_true')
    parser.add_argument('--progress-updates',action='store_true',help='Request brief approach/obstacle updates before tool calls; changes the experimental prompt')
    parser.add_argument('--input-modes',nargs='+',choices=['numeric','image'],default=['numeric'])
    parser.add_argument('--check',action='store_true')
    parser.add_argument('--probe-summaries',type=Path,help='Compare summary modes on the saved second-call input; no board actions are executed')
    parser.add_argument('--probe-continuation',action='store_true',help='With --probe-summaries, test a new user turn and brief progress messages')
    args=parser.parse_args()
    for field in ('repeats','workers','output_budget','input_budget','max_calls','per_call','seconds'):
        if getattr(args,field)<=0:
            parser.error(field+' must be positive')
    if args.note_budget<0:
        parser.error('note-budget cannot be negative')
    key=os.environ.get('OPENAI_API_KEY','').strip()
    if not key:
        parser.error('OPENAI_API_KEY is missing. No requests sent.')
    if args.probe_summaries:
        from probe_summaries import run_probe
        run_probe(args.probe_summaries,key,followup=args.probe_continuation)
        return
    enc,count=tokenizer(args.model,args.encoding)
    count('tokenizer readiness')
    if args.check:
        info=api(key,'models/'+args.model)
        print(dump({'model':info['id'],'encoding':enc.name,'ready':True}))
        return
    batch=ROOT/'runs'/(datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+uuid.uuid4().hex[:6])
    batch.mkdir(parents=True,exist_ok=False)
    jobs=[(ROOT/path,batch/f'{Path(path).stem}-{mode}-r{repeat+1}',mode)
          for path in args.puzzles for mode in args.input_modes for repeat in range(args.repeats)]
    def execute(job,notes=''):
        return run_episode(job[0],job[1],args.model,key,count,enc.name,budget=args.output_budget,
                           input_budget=args.input_budget,max_calls=args.max_calls,per_call=args.per_call,
                           seconds=args.seconds,note_budget=args.note_budget,initial_notes=notes,reasoning=args.reasoning,
                           progress_updates=args.progress_updates,input_mode=job[2])
    print('Batch:',batch,flush=True)
    if args.carry_notes:
        if args.repeats!=1 or len(args.input_modes)!=1:
            parser.error('carry-notes requires repeats=1 and one input mode to avoid reusing the same puzzle as training')
        results=[]
        notes=''
        for job in jobs:
            result,notes=execute(job,notes)
            results.append(result)
    else:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            results=[result for result,notes in pool.map(execute,jobs)]
    aggregate={'model':args.model,'carry_notes':args.carry_notes,'runs':results,
               'solved':sum(r['solved'] for r in results),'total':len(results)}
    (batch/'batch-summary.json').write_text(json.dumps(aggregate,ensure_ascii=False,indent=2),encoding='utf-8')
    print('FINAL',dump({'path':str(batch),'solved':aggregate['solved'],'total':len(results),
                      'input_tokens':sum(r['input_tokens'] for r in results),
                      'output_tokens':sum(r['output_tokens'] for r in results)}),flush=True)

if __name__=='__main__':
    main()
