"""Compare transport and summary settings using an identical saved continuation."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import time
import uuid
from run_harness import api,dump,ROOT
from harness import PROGRESS_INSTRUCTION

def continuation(source):
    source=Path(source)
    rows=[json.loads(line) for line in (source/'events.jsonl').read_text(encoding='utf-8').splitlines()]
    start=rows[0]
    config=start['config']
    history=[{'role':'user','content':dump({'puzzle':json.loads((source/'puzzle.json').read_text(encoding='utf-8')),
              'initial_state':'all edges unknown','notes':start['initial_notes'],'budgets':config})}]
    pending=[]
    for row in rows[1:]:
        if row['kind']=='request' and row['call']==2:
            if pending:
                raise ValueError('Unanswered tool calls in saved history')
            break
        if row['kind']=='response':
            history.extend(row['output'])
            pending.extend(x for x in row['output'] if x.get('type')=='function_call')
        elif row['kind']=='tool':
            tool=pending.pop(0)
            assert tool['name']==row['name']
            history.append({'type':'function_call_output','call_id':tool['call_id'],'output':dump(row['result'])})
    else:
        raise ValueError('Source has no second request')
    return {'model':config['model'],'instructions':start['instructions'],'tools':start['tools'],
            'input':history,'parallel_tool_calls':False,'store':False,'include':['reasoning.encrypted_content'],
            'reasoning':{'effort':config['reasoning']},'max_output_tokens':4096}

def run_probe(source,key,followup=False):
    base=continuation(source)
    output=ROOT/'runs'/('summary-probe-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+uuid.uuid4().hex[:6])
    output.mkdir(parents=True,exist_ok=False)
    (output/'conditions.json').write_text(json.dumps({'source':str(Path(source).resolve()),'model':base['model'],
        'input_sha256':hashlib.sha256(dump(base['input']).encode()).hexdigest(),'max_output_tokens':4096,
        'followup':followup,'note':'Transport arms use identical input. Followup arms separately add a new user turn or a progress-update instruction. No returned actions are executed.'},indent=2),encoding='utf-8')
    print('Probe:',output,flush=True)
    def one(setting):
        streaming,mode,variant=setting
        label=variant or (('stream' if streaming else 'json')+'-'+mode)
        payload={**base,'stream':streaming,'reasoning':{**base['reasoning'],'summary':mode}}
        if variant=='new-user-turn':
            payload['input']=[*base['input'],{'role':'user','content':'Continue solving the puzzle.'}]
        elif variant=='progress-message':
            payload['instructions']=base['instructions']+'\n'+PROGRESS_INSTRUCTION
        began=time.monotonic()
        counts={}
        done_texts=[]
        stream_file=(output/(label+'-events.jsonl')).open('w',encoding='utf-8')
        def event(e):
            kind=e.get('type','unknown')
            counts[kind]=counts.get(kind,0)+1
            if kind.startswith('response.reasoning_summary'):
                stream_file.write(dump({'elapsed':round(time.monotonic()-began,3),**e})+'\n')
                stream_file.flush()
            if kind=='response.reasoning_summary_text.done':
                done_texts.append(e['text'])
                print(label+': summary received ('+str(len(e['text']))+' chars)',flush=True)
        try:
            response=api(key,'responses',payload,timeout=300,on_event=event)
            (output/(label+'-response.json')).write_text(json.dumps(response,ensure_ascii=False,indent=2),encoding='utf-8')
            final_texts=[p['text'] for x in response.get('output',[]) if x.get('type')=='reasoning'
                         for p in x.get('summary',[]) if p.get('type')=='summary_text' and p.get('text')]
            messages=[p['text'] for x in response.get('output',[]) if x.get('type')=='message'
                      for p in x.get('content',[]) if p.get('type')=='output_text']
            result={'arm':label,'status':response.get('status'),'incomplete_details':response.get('incomplete_details'),
                    'usage':response.get('usage'),'final_summary_count':len(final_texts),'stream_summary_count':len(done_texts),
                    'final_summary_chars':sum(map(len,final_texts)),'stream_summary_chars':sum(map(len,done_texts)),
                    'message_count':len(messages),'message_chars':sum(map(len,messages)),
                    'event_counts':counts,'error':None}
            (output/(label+'-summary.txt')).write_text('FINAL RESPONSE SUMMARIES\n\n'+'\n\n'.join(final_texts)+
                '\n\nSTREAM SUMMARIES\n\n'+'\n\n'.join(done_texts)+'\n\nASSISTANT MESSAGES\n\n'+'\n\n'.join(messages),encoding='utf-8')
        except Exception as e:
            result={'arm':label,'error':str(e).replace(key,'[redacted]'),'event_counts':counts}
        finally:
            stream_file.close()
        result['seconds']=round(time.monotonic()-began,3)
        (output/(label+'-result.json')).write_text(json.dumps(result,indent=2),encoding='utf-8')
        print(dump(result),flush=True)
        return result
    with ThreadPoolExecutor(max_workers=2) as pool:
        settings=[(True,'auto','new-user-turn'),(True,'auto','progress-message')] if followup else [
            (False,'auto',None),(False,'detailed',None),(True,'auto',None),(True,'detailed',None)]
        results=list(pool.map(one,settings))
    (output/'results.json').write_text(json.dumps(results,indent=2),encoding='utf-8')
    print('PROBE COMPLETE',output,flush=True)
