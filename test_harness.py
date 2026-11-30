import json
import io
from pathlib import Path
import tempfile
import unittest
from harness import Puzzle,Environment,TOOLS,INSTRUCTIONS,PROGRESS_INSTRUCTION
from run_harness import run_episode,read_stream,latest_overview

ROOT=Path(__file__).resolve().parent

class HarnessTests(unittest.TestCase):
    def test_subagent_bridge_filters_memory_and_enforces_session_actions(self):
        from subagent_session import initialize,action
        def fake(*args,**kwargs):
            return {'status':'completed','usage':{'input_tokens':10,'output_tokens':20},'output':[
                {'type':'function_call','call_id':'one','name':'observe','arguments':'{"face_ids":[0]}'}]}
        with tempfile.TemporaryDirectory() as folder:
            old,out=Path(folder)/'old',Path(folder)/'bridge'
            run_episode(ROOT/'results.json',old,'gpt-6.2-astra','',len,'o200k_base',budget=20,
                        transport=fake,input_mode='selective',incremental=True)
            initialize(old,out,ROOT/'results.json')
            packet=(out/'solver-memory.json').read_text(encoding='utf-8')
            for hidden in ('solution_edges','research_score','encrypted_content','correct_assigned'):
                self.assertNotIn(hidden,packet)
            long_record='Inspect another patch.\n'+'Basis: inspect the visible incident edges before marking.\n'*50
            self.assertGreater(len(long_record),2000)
            with self.assertRaisesRegex(ValueError,'nonempty'):
                action(out,{'id':1,'tool':'observe','arguments':{'face_ids':[3]},'progress':'   '})
            result=action(out,{'id':1,'tool':'observe','arguments':{'face_ids':[3]},'progress':long_record})
            self.assertTrue(result['public']['ok'])
            self.assertNotIn('research_only',result['public'])
            self.assertNotIn('correct_assigned',result['public'])
            reply=Path(result['reply_path']).read_text(encoding='utf-8')
            self.assertNotIn('research_only',reply)
            self.assertNotIn('correct_assigned',reply)
            self.assertEqual(result['remaining_calls'],158)
            with self.assertRaisesRegex(ValueError,'sequential'):
                action(out,{'id':1,'tool':'submit','arguments':{},'progress':'Duplicate request.'})
            known=json.loads((out/'session.json').read_text(encoding='utf-8'))['revealed_edges']
            before=json.loads((out/'session.json').read_text(encoding='utf-8'))['state']
            result=action(out,{'id':2,'tool':'mark','arguments':{'updates':[
                {'edge':e,'state':'line'} for e in known[:9]]},'progress':'Oversized batch test.'})
            self.assertFalse(result['public']['ok'])
            self.assertEqual(json.loads((out/'session.json').read_text(encoding='utf-8'))['state'],before)
            from replay import build_replay
            build_replay(out)
            progress=(out/'progress.txt').read_text(encoding='utf-8')
            self.assertEqual(progress.count('Inspect another patch.'),1)
            self.assertIn(long_record.strip(),progress)
            self.assertIn('Oversized batch test.',progress)
            from subagent_session import unrestrict
            full=Path(folder)/'full'
            handoff=unrestrict(out,full,model='gpt-6.2-sol')
            instructions=Path(handoff['instructions']).read_text(encoding='utf-8')
            self.assertIn(PROGRESS_INSTRUCTION,instructions)
            self.assertIn('repair_edges',instructions)
            self.assertNotIn('any number of simultaneous changes',instructions)
            self.assertEqual(json.loads((full/'session.json').read_text(encoding='utf-8'))['config']['model'],'gpt-6.2-sol')
            snapshot=json.loads((full/'full-view.json').read_text(encoding='utf-8'))
            self.assertEqual(len(snapshot['faces']),len(self.p.faces))
            self.assertEqual(len(snapshot['edges']),len(self.p.edges))
            self.assertNotIn('solution_edges',json.dumps(snapshot))
            self.assertEqual(json.loads((full/'session.json').read_text(encoding='utf-8'))['state'],before)
            result=action(full,{'id':1,'tool':'observe','arguments':{'face_ids':None},'progress':'Full view.'})
            self.assertEqual(len(result['public']['faces']),len(self.p.faces))
            result=action(full,{'id':2,'tool':'mark','arguments':{'updates':[
                {'edge':e,'state':'line'} for e in range(9)]},'progress':'Batch limit still applies.'})
            self.assertFalse(result['public']['ok'])
            self.assertEqual(json.loads((full/'session.json').read_text(encoding='utf-8'))['state'],before)
            action(full,{'id':3,'tool':'checkpoint','arguments':{'name':'base'},'progress':'Save the board.'})
            action(full,{'id':4,'tool':'mark','arguments':{'updates':[{'edge':0,'state':'line'}]},'progress':'Try one edge.'})
            action(full,{'id':5,'tool':'restore','arguments':{'name':'base'},'progress':'Restore the board.'})
            summary=json.loads((full/'summary.json').read_text(encoding='utf-8'))
            self.assertEqual(summary['mark_edge_edits'],1)
            self.assertEqual(summary['restored_edges'],1)
            self.assertEqual(summary['restore_calls'],1)

    def test_latest_overview_keeps_all_text_and_does_not_mutate_history(self):
        old={'type':'input_image','image_url':'old'};new={'type':'input_image','image_url':'new'}
        history=[{'role':'user','content':[{'type':'input_text','text':'initial'},old]},
                 {'type':'reasoning','encrypted_content':'opaque'},
                 {'type':'function_call_output','call_id':'a','output':[
                     {'type':'input_text','text':'local details'},old]},
                 {'type':'function_call_output','call_id':'b','output':[
                     {'type':'input_text','text':'action feedback'},new]}]
        before=json.dumps(history)
        result=latest_overview(history)
        self.assertEqual(json.dumps(history),before)
        self.assertEqual(result[0]['content'],[{'type':'input_text','text':'initial'}])
        self.assertEqual(result[1],history[1])
        self.assertEqual(result[2]['output'],[{'type':'input_text','text':'local details'}])
        self.assertEqual(result[3],history[3])

    def test_selective_resume_restores_observations_marks_and_images(self):
        edge=self.p.face_edges[0][0]
        actions=[('observe',{'face_ids':[0]}),('checkpoint',{'name':'clean'}),
                 ('mark',{'updates':[{'edge':edge,'state':'line'}]})]
        calls=[]
        def initial(*args,**kwargs):
            n=len(calls);calls.append(1)
            output=[{'type':'reasoning','encrypted_content':'opaque','summary':[]}]
            if n<len(actions):
                name,arguments=actions[n]
                output.append({'type':'function_call','call_id':str(n),'name':name,'arguments':json.dumps(arguments)})
            return {'status':'completed' if n<len(actions) else 'incomplete',
                'incomplete_details':{'reason':'max_output_tokens'},
                'usage':{'input_tokens':10,'output_tokens':20},'output':output}
        resumed=[]
        def continuation(key,path,payload,timeout):
            resumed.append(1)
            images=[p for x in payload['input'] for k in ('content','output') if isinstance(x.get(k),list)
                    for p in x[k] if p.get('type')=='input_image']
            self.assertEqual(len(images),1)
            self.assertIn('local_details',json.dumps(payload))
            self.assertNotIn('research_score',json.dumps(payload))
            output=[] if len(resumed)>1 else [{'type':'function_call','call_id':'restore',
                'name':'restore','arguments':'{"name":"clean"}'}]
            return {'status':'completed','usage':{'input_tokens':10,'output_tokens':20},'output':output}
        with tempfile.TemporaryDirectory() as folder:
            old,new=Path(folder)/'old',Path(folder)/'new'
            run_episode(ROOT/'results.json',old,'fake','',len,'test',budget=80,transport=initial,
                        input_mode='selective',incremental=True)
            summary,_=run_episode(ROOT/'results.json',new,'fake','',len,'test',budget=200,resume=old,
                        transport=continuation,input_mode='selective',incremental=True)
            self.assertIsNone(summary['error'])
            self.assertEqual(summary['assigned'],0)
            self.assertEqual(summary['restore_calls'],1)
            self.assertEqual(summary['output_tokens'],120)

    def test_selective_observation_is_local_and_remembers_seen_edges(self):
        from selective_view import SelectiveEnvironment
        env=SelectiveEnvironment(Puzzle.read(ROOT/'expanded-results.json'),len,incremental=True)
        env.execute('checkpoint',{'name':'empty'})
        self.assertFalse({'faces','edges','vertices','clues'} & env.observe(None).keys())
        self.assertFalse(env.execute('observe',{'face_ids':[0,216]})['ok'])
        self.assertFalse(env.execute('observe',{'face_ids':[]})['ok'])
        self.assertFalse(env.execute('mark',{'updates':[{'edge':0,'state':'line'}]})['ok'])
        self.assertEqual(env.revealed_edges,set())
        patch=env.observe([0])
        expected={f for f,es in enumerate(env.puzzle.face_edges) if set(es)&set(env.puzzle.face_edges[0])}
        self.assertEqual({f['id'] for f in patch['faces']},expected)
        self.assertLess(len(patch['faces']),len(env.puzzle.faces))
        seen=env.revealed_edges.copy()
        unseen=next(e for e in range(len(env.state)) if e not in seen)
        self.assertFalse(env.execute('mark',{'updates':[{'edge':unseen,'state':'line'}]})['ok'])
        edge=next(iter(seen))
        self.assertTrue(env.execute('mark',{'updates':[{'edge':edge,'state':'line'}]})['ok'])
        env.execute('restore',{'name':'empty'})
        self.assertEqual(env.revealed_edges,seen)
        env.observe([216])
        self.assertTrue(env.execute('mark',{'updates':[{'edge':edge,'state':'cross'}]})['ok'])

    def test_overview_pixels_do_not_depend_on_clues(self):
        from image_board import render_board
        with tempfile.TemporaryDirectory() as folder:
            a,b=Path(folder)/'a.png',Path(folder)/'b.png'
            render_board(self.p,self.env.state,a,overview=True)
            original=self.p.clues.copy()
            self.p.clues={f:0 for f in range(len(self.p.faces))}
            render_board(self.p,self.env.state,b,overview=True)
            self.assertEqual(a.read_bytes(),b.read_bytes())
            self.p.clues=original

    def test_selective_runner_never_sends_full_details(self):
        actions=[('observe',{'face_ids':None}),('observe',{'face_ids':[0]})]
        calls=[]
        def fake(key,path,payload,timeout):
            calls.append(1)
            first=payload['input'][0]['content']
            if len(calls)==1:
                self.assertEqual(first[1]['type'],'input_image')
            self.assertNotIn('puzzle',json.loads(first[0]['text']))
            self.assertIn('Only one center face',payload['instructions'])
            outputs=[x['output'] for x in payload['input'] if x.get('type')=='function_call_output']
            if outputs:
                result=json.loads(outputs[0][0]['text'])
                self.assertFalse({'faces','edges','vertices','clues'} & result.keys())
            if len(outputs)>1:
                detail=json.loads(outputs[1][0]['text'])
                self.assertEqual(detail['focus_face'],0)
                self.assertLess(len(detail['faces']),217)
                self.assertEqual(outputs[1][1]['type'],'input_image')
            if len(calls)>len(actions): output=[]
            else:
                name,args=actions[len(calls)-1]
                output=[{'type':'function_call','call_id':str(len(calls)),'name':name,'arguments':json.dumps(args)}]
            return {'status':'completed','usage':{'input_tokens':10,'output_tokens':20},'output':output}
        with tempfile.TemporaryDirectory() as folder:
            summary,_=run_episode(ROOT/'expanded-results.json',Path(folder)/'run','fake','',len,'test',
                input_mode='selective',incremental=True,transport=fake)
            self.assertIsNone(summary['error'])
            self.assertEqual(summary['model_calls'],3)

    def test_incremental_limit_and_repair_gate(self):
        env=Environment(self.p,len,incremental=True)
        env.execute('checkpoint',{'name':'clean'})
        original=env.state.copy()
        result=env.execute('mark',{'updates':[{'edge':e,'state':'line'} for e in range(9)]})
        self.assertFalse(result['ok'])
        self.assertEqual(env.state,original)
        bad_edges=self.p.incident[5][:3]
        result=env.execute('mark',{'updates':[{'edge':e,'state':'line'} for e in bad_edges]})
        self.assertTrue(result['ok'])
        self.assertTrue(result['repair_required'])
        bad_state=env.state.copy()
        unrelated=next(e for e in range(len(env.state)) if e not in result['repair_edges'])
        result=env.execute('mark',{'updates':[{'edge':bad_edges[0],'state':'unknown'},
                                            {'edge':unrelated,'state':'line'}]})
        self.assertFalse(result['ok'])
        self.assertEqual(env.state,bad_state)
        self.assertFalse(env.execute('submit',{})['ok'])
        self.assertFalse(env.execute('checkpoint',{'name':'bad'})['ok'])
        self.assertNotIn('bad',env.checkpoints)
        self.assertTrue(env.execute('observe',{'face_ids':[0]})['repair_required'])
        self.assertTrue(env.execute('write_notes',{'text':'repair next'})['ok'])
        repaired=env.execute('mark',{'updates':[{'edge':e,'state':'unknown'} for e in bad_edges]})
        self.assertTrue(repaired['ok'])
        self.assertFalse(repaired['repair_required'])
        env.execute('mark',{'updates':[{'edge':e,'state':'line'} for e in bad_edges]})
        self.assertFalse(env.execute('restore',{'name':'clean'})['repair_required'])
        self.assertEqual(env.state,original)

    def test_incremental_runner_records_and_delivers_feedback(self):
        actions=[('mark',{'updates':[{'edge':e,'state':'line'} for e in self.p.incident[5][:3]]}),
                 ('submit',{}),('mark',{'updates':[{'edge':e,'state':'unknown'} for e in self.p.incident[5][:3]]})]
        calls=[]
        def fake(key,path,payload,timeout):
            calls.append(1)
            self.assertIn('repair_edges',payload['instructions'])
            self.assertNotIn('any number of simultaneous changes',payload['instructions'])
            schema=next(t for t in payload['tools'] if t['name']=='mark')
            self.assertEqual(schema['parameters']['properties']['updates']['maxItems'],8)
            if len(calls)==2:
                result=json.loads(payload['input'][-1]['output'])
                self.assertTrue(result['repair_required'])
                self.assertNotIn('research_score',result)
            if len(calls)>len(actions): output=[]
            else:
                name,args=actions[len(calls)-1]
                output=[{'type':'function_call','call_id':str(len(calls)),'name':name,'arguments':json.dumps(args)}]
            return {'status':'completed','usage':{'input_tokens':10,'output_tokens':20},'output':output}
        with tempfile.TemporaryDirectory() as folder:
            summary,_=run_episode(ROOT/'results.json',Path(folder)/'run','fake','',len,'test',incremental=True,transport=fake)
            self.assertIsNone(summary['error'])
            self.assertEqual(summary['invalid_tool_calls'],1)
            self.assertEqual(summary['assigned'],0)
            self.assertEqual(summary['config']['mark_limit'],8)
        self.assertNotIn('maxItems',TOOLS[1]['parameters']['properties']['updates'])

    def test_resume_chain_keeps_usage_but_does_not_execute_truncated_calls(self):
        calls=[]
        def partial(*args,**kwargs):
            calls.append(1)
            return {'status':'incomplete','incomplete_details':{'reason':'max_output_tokens'},
                    'usage':{'input_tokens':10,'output_tokens':20},'output':[
                        {'type':'reasoning','encrypted_content':'opaque-'+str(len(calls)),'summary':[]},
                        {'type':'function_call','call_id':str(len(calls)),'name':'write_notes',
                         'status':'incomplete','arguments':'{"text":"unterminated'}]}
        def finish(key,path,payload,timeout):
            self.assertNotIn('unterminated',json.dumps(payload))
            self.assertEqual(sum(x.get('type')=='reasoning' for x in payload['input']),2)
            self.assertEqual(sum('budget_extension' in x.get('content','') for x in payload['input'] if x.get('role')=='user'),2)
            return {'status':'completed','usage':{'input_tokens':10,'output_tokens':5},'output':[]}
        with tempfile.TemporaryDirectory() as folder:
            a,b,c=[Path(folder)/x for x in ('a','b','c')]
            run_episode(ROOT/'results.json',a,'fake','',len,'test',budget=20,transport=partial)
            run_episode(ROOT/'results.json',b,'fake','',len,'test',budget=80,per_call=20,resume=a,transport=partial)
            summary,notes=run_episode(ROOT/'results.json',c,'fake','',len,'test',budget=80,resume=b,transport=finish)
            self.assertIsNone(summary['error'])
            self.assertEqual(summary['output_tokens'],45)
            self.assertEqual(summary['tool_calls'],0)
            self.assertEqual(notes,'')

    def test_resumed_reasoning_can_cross_a_per_call_limit(self):
        def incomplete(*args,**kwargs):
            return {'status':'incomplete','incomplete_details':{'reason':'max_output_tokens'},
                    'usage':{'input_tokens':10,'output_tokens':20},
                    'output':[{'type':'reasoning','encrypted_content':'opaque','summary':[]}]}
        calls=[]
        def continued(key,path,payload,timeout):
            calls.append(1)
            if len(calls)==1:
                return incomplete()
            self.assertEqual(sum(x.get('type')=='reasoning' for x in payload['input']),2)
            return {'status':'completed','usage':{'input_tokens':10,'output_tokens':2},'output':[]}
        with tempfile.TemporaryDirectory() as folder:
            old=Path(folder)/'old'; new=Path(folder)/'new'
            run_episode(ROOT/'results.json',old,'fake','',len,'test',budget=20,transport=incomplete)
            summary,_=run_episode(ROOT/'results.json',new,'fake','',len,'test',budget=80,per_call=20,
                                  resume=old,transport=continued)
            self.assertIsNone(summary['error'])
            self.assertEqual(summary['output_tokens'],42)
            self.assertEqual(summary['additional_usage']['output_tokens'],22)
            self.assertEqual(len(calls),2)

    def test_resume_preserves_encrypted_history_board_notes_and_budgets(self):
        actions=[('checkpoint',{'name':'before'}),('mark',{'updates':[{'edge':0,'state':'line'}]}),
                 ('write_notes',{'text':'saved note'})]
        calls=[]
        def initial(*args,**kwargs):
            n=len(calls); calls.append(1)
            output=[{'type':'reasoning','encrypted_content':'opaque-'+str(n),'summary':[]}]
            if n<len(actions):
                name,arguments=actions[n]
                output.append({'type':'function_call','call_id':str(n),'name':name,'arguments':json.dumps(arguments)})
            return {'status':'completed' if n<len(actions) else 'incomplete',
                    'incomplete_details':{'reason':'max_output_tokens'},
                    'usage':{'input_tokens':10,'output_tokens':20},'output':output}
        resumed=[]
        def continuation(key,path,payload,timeout):
            resumed.append(1)
            self.assertEqual(payload['max_output_tokens'],120 if len(resumed)==1 else 100)
            self.assertEqual([x['encrypted_content'] for x in payload['input'] if x.get('type')=='reasoning'],
                             ['opaque-0','opaque-1','opaque-2','opaque-3'])
            self.assertNotIn('research_score',json.dumps(payload))
            self.assertNotIn('solution_edges',json.dumps(payload))
            self.assertTrue(payload['stream'])
            output=[] if len(resumed)>1 else [{'type':'function_call','call_id':'restore',
                    'name':'restore','arguments':'{"name":"before"}'}]
            return {'status':'completed','usage':{'input_tokens':10,'output_tokens':20},'output':output}
        with tempfile.TemporaryDirectory() as folder:
            old=Path(folder)/'old'; new=Path(folder)/'new'
            run_episode(ROOT/'results.json',old,'fake','',len,'test',budget=80,transport=initial)
            summary,notes=run_episode(ROOT/'results.json',new,'fake','',len,'test',budget=200,
                                     resume=old,transport=continuation)
            self.assertIsNone(summary['error'])
            self.assertEqual(summary['assigned'],0)
            self.assertEqual(notes,'saved note')
            self.assertEqual(summary['previous_usage']['output_tokens'],80)
            self.assertEqual(summary['additional_usage']['output_tokens'],40)
            self.assertEqual(summary['output_tokens'],120)
            rows=[json.loads(x) for x in (new/'events.jsonl').read_text().splitlines()]
            self.assertEqual(rows[0]['state'][0],1)
            # Reject stripped public exports before any request.
            text=(old/'events.jsonl').read_text(encoding='utf-8').replace('"encrypted_content":','"removed":')
            (old/'events.jsonl').write_text(text,encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'encrypted reasoning'):
                run_episode(ROOT/'results.json',Path(folder)/'bad','fake','',len,'test',resume=old,transport=continuation)

    def test_image_mode_never_returns_topology_and_refreshes_board(self):
        actions=[('observe',{'face_ids':[0]}),('checkpoint',{'name':'start'}),
                 ('mark',{'updates':[{'edge':0,'state':'line'}]}),('restore',{'name':'start'})]
        requests=[]
        def fake(key,path,payload,timeout):
            requests.append(payload)
            first=payload['input'][0]['content']
            self.assertEqual(first[1]['type'],'input_image')
            self.assertEqual(first[1]['detail'],'original')
            self.assertNotIn('puzzle',json.loads(first[0]['text']))
            for item in payload['input']:
                if item.get('type')=='function_call_output':
                    output=item['output']
                    result=json.loads(output[0]['text'] if isinstance(output,list) else output)
                    self.assertFalse({'faces','vertices','edges','clues','state'} & result.keys())
            n=len(requests)
            output=[] if n>len(actions) else [{'type':'function_call','call_id':str(n),
                'name':actions[n-1][0],'arguments':json.dumps(actions[n-1][1])}]
            return {'status':'completed','usage':{'input_tokens':10,'output_tokens':20},'output':output}
        with tempfile.TemporaryDirectory() as folder:
            out=Path(folder)/'run'
            summary,_=run_episode(ROOT/'results.json',out,'fake','',len,'test',transport=fake,input_mode='image')
            self.assertEqual(summary['assigned'],0)
            self.assertEqual(summary['restore_calls'],1)
            self.assertEqual(len(list(out.glob('board-*.png'))),4)
            images=[x['output'][1]['image_url'] for x in requests[-1]['input']
                    if x.get('type')=='function_call_output' and isinstance(x['output'],list)]
            self.assertEqual(len(images),3)
            self.assertNotEqual(images[1],images[2])
            self.assertEqual(images[2],requests[0]['input'][0]['content'][1]['image_url'])

    def test_progress_messages_continue_and_preserve_phase(self):
        requests=[]
        def fake(key,path,payload,timeout):
            requests.append(payload)
            self.assertEqual(payload['instructions'],INSTRUCTIONS+'\n'+PROGRESS_INSTRUCTION)
            if len(requests)==1:
                output=[{'type':'message','phase':'commentary','role':'assistant',
                         'content':[{'type':'output_text','text':'I am checking shared vertices.'}]}]
            elif len(requests)==2:
                self.assertEqual(payload['input'][-1]['phase'],'commentary')
                output=[{'type':'message','phase':'commentary','role':'assistant',
                         'content':[{'type':'output_text','text':'I am switching to face colors.'}]},
                        {'type':'function_call','call_id':'check','name':'observe','arguments':'{"face_ids":[0]}'}]
            else:
                output=[{'type':'message','phase':'final_answer','role':'assistant',
                         'content':[{'type':'output_text','text':'Stopping this test.'}]}]
            return {'status':'completed','usage':{'input_tokens':12,'output_tokens':20},'output':output}
        with tempfile.TemporaryDirectory() as folder:
            out=Path(folder)/'run'
            summary,_=run_episode(ROOT/'results.json',out,'fake','',len,'test',transport=fake,progress_updates=True)
            self.assertEqual(summary['model_calls'],3)
            self.assertEqual(summary['tool_calls'],1)
            self.assertTrue(summary['config']['progress_updates'])
            text=(out/'progress.txt').read_text(encoding='utf-8')
            self.assertIn('checking shared vertices',text)
            self.assertIn('switching to face colors',text)
            self.assertNotIn('checking shared vertices',(out/'reasoning-summary.txt').read_text(encoding='utf-8'))
            self.assertIn('switching to face colors',(out/'replay.html').read_text(encoding='utf-8'))

    def test_stream_summary_and_terminal_response(self):
        events=[{'type':'response.reasoning_summary_text.delta','delta':'경계'},
                {'type':'response.reasoning_summary_text.done','text':'경계 관계를 살핀다.'},
                {'type':'response.incomplete','response':{'status':'incomplete','output':[
                    {'type':'reasoning','summary':[],'encrypted_content':'preserved'}]}}]
        raw=': heartbeat\r\n\r\n'+''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e,ensure_ascii=False)+'\r\n\r\n' for e in events)
        seen=[]
        result=read_stream(io.BytesIO(raw.encode('utf-8')),seen.append)
        self.assertEqual(seen,events)
        self.assertEqual(result,events[-1]['response'])
        with self.assertRaisesRegex(RuntimeError,'terminal response'):
            read_stream(io.BytesIO(b'data: {"type":"response.created"}\n\n'))
        with self.assertRaisesRegex(RuntimeError,'rate limit'):
            read_stream(io.BytesIO(b'data: {"type":"error","error":{"message":"rate limit"}}\n\n'))
    def setUp(self):
        self.raw=json.loads((ROOT/'results.json').read_text(encoding='utf-8'))
        self.p=Puzzle(self.raw)
        # Deterministic test counter; live runs use the recorded tiktoken encoding.
        self.env=Environment(self.p,len,note_budget=30)

    def test_no_answer_leak(self):
        public=json.dumps(self.p.public())+json.dumps(self.env.observe(None))+json.dumps(TOOLS)
        for key in ('solution_edges','solution_mask','pair_trace','basic_state','research_score'):
            self.assertNotIn(key,public)

    def test_batch_validated_before_mutation(self):
        result=self.env.execute('mark',{'updates':[{'edge':0,'state':'line'},{'edge':999,'state':'cross'}]})
        self.assertFalse(result['ok'])
        self.assertEqual(self.env.state,[-1]*25)
        result=self.env.execute('mark',{'updates':[{'edge':0,'state':'line'},{'edge':0,'state':'cross'}]})
        self.assertFalse(result['ok'])

    def test_branch_retained_and_fixed_atomically(self):
        self.env.mark([{'edge':e,'state':'line'} for e in self.p.incident[5][:3]])
        self.assertTrue(any(v['kind']=='vertex_branch' for v in self.env.violations()))
        self.assertEqual(sum(self.env.state[e]==1 for e in self.p.incident[5]),3)
        result=self.env.mark([{'edge':self.p.incident[5][0],'state':'unknown'}])
        self.assertFalse(any(v.get('vertex')==5 for v in result['violations']))

    def test_face_excess_shortage(self):
        es=self.p.face_edges[4] # E=3, four edges
        self.env.mark([{'edge':e,'state':'cross'} for e in es[:2]])
        self.assertTrue(any(v['kind']=='face_shortage' and v['face']==4 for v in self.env.violations()))
        self.env.mark([{'edge':e,'state':'line'} for e in es])
        self.assertTrue(any(v['kind']=='face_excess' and v['face']==4 for v in self.env.violations()))

    def test_dead_end(self):
        es=self.p.incident[3]
        self.env.mark([{'edge':es[0],'state':'line'},{'edge':es[1],'state':'cross'}])
        self.assertTrue(any(v['kind']=='vertex_dead_end' and v['vertex']==3 for v in self.env.violations()))

    def test_restore_only_board_and_snapshot_immutable(self):
        self.env.checkpoint('start')
        self.env.mark([{'edge':0,'state':'line'}])
        self.env.write_notes('remember contradiction')
        self.env.restore('start')
        self.assertEqual(self.env.state,[-1]*25)
        self.assertEqual(self.env.notes,'remember contradiction')
        self.env.mark([{'edge':1,'state':'line'}])
        self.env.restore('start')
        self.assertEqual(self.env.state,[-1]*25)

    def test_note_overflow_no_truncation(self):
        self.env.write_notes('old')
        self.assertFalse(self.env.execute('write_notes',{'text':'x'*31})['ok'])
        self.assertEqual(self.env.notes,'old')

    def test_success_without_answer_reference(self):
        self.assertFalse(self.env.submit()['success'])
        self.env.mark([{'edge':e,'state':'line'} for e in self.raw['solution_edges']])
        self.assertTrue(self.env.submit()['success'])
        for filename in ('larger-results.json','expanded-results.json'):
            raw=json.loads((ROOT/filename).read_text(encoding='utf-8'))
            env=Environment(Puzzle(raw),len)
            env.mark([{'edge':e,'state':'line'} for e in raw['solution_edges']])
            self.assertTrue(env.submit()['success'])

    def test_multiple_loops_fail_submission_without_local_error(self):
        raw=json.loads((ROOT/'expanded-results.json').read_text(encoding='utf-8'))
        env=Environment(Puzzle(raw),len)
        env.mark([{'edge':e,'state':'line'} for e in raw['relaxed_alternative_edges']])
        self.assertEqual(env.violations(),[])
        self.assertFalse(env.submit()['success'])

    def test_partial_observation_has_complete_vertex_incidence(self):
        observed=self.env.observe([8])
        es={e['id'] for e in observed['edges']}
        for v in observed['vertices']:
            self.assertTrue(set(self.p.incident[v['id']])<=es)

    def test_runner_tool_history_usage_and_replay(self):
        actions=[('checkpoint',{'name':'before'}),('mark',{'updates':[{'edge':0,'state':'line'}]}),
                 ('write_notes',{'text':'test note'}),('restore',{'name':'before'}),
                 ('mark',{'updates':[{'edge':e,'state':'line'} for e in self.raw['solution_edges']]}),
                 ('submit',{}),('write_notes',{'text':'retained'})]
        requests=[]
        def fake(key,path,payload,timeout):
            self.assertEqual(payload['reasoning'],{'effort':'high','summary':'auto'})
            self.assertEqual(payload['instructions'],INSTRUCTIONS)
            requests.append(payload.copy())
            name,args=actions[len(requests)-1]
            return {'id':str(len(requests)),'status':'completed','usage':{'input_tokens':100,'output_tokens':10,
                    'output_tokens_details':{'reasoning_tokens':5}},
                    'output':[{'type':'reasoning','encrypted_content':'opaque-private-test',
                               'summary':[{'type':'summary_text','text':'Testing a different approach </script>'}]},
                              {'type':'function_call','call_id':str(len(requests)),
                               'name':name,'arguments':json.dumps(args)}]}
        with tempfile.TemporaryDirectory() as folder:
            out=Path(folder)/'run'
            summary,notes=run_episode(ROOT/'results.json',out,'fake','',len,'test-characters',transport=fake)
            self.assertTrue(summary['solved'])
            self.assertEqual(summary['restore_calls'],1)
            self.assertEqual(summary['output_tokens'],70)
            self.assertEqual(summary['mark_edge_edits'],15)
            self.assertEqual(notes,'retained')
            self.assertTrue((out/'replay.html').exists())
            self.assertEqual(summary['reasoning_summary_items'],7)
            transcript=(out/'reasoning-summary.txt').read_text(encoding='utf-8')
            self.assertEqual(transcript.count('Testing a different approach'),7)
            self.assertNotIn('opaque-private-test',transcript)
            replay=(out/'replay.html').read_text(encoding='utf-8')
            self.assertNotIn('opaque-private-test',replay)
            self.assertIn('Testing a different approach \\u003c/script>',replay)
            self.assertNotIn('research_score',json.dumps(requests))
            self.assertNotIn('solution_edges',json.dumps(requests))
            self.assertTrue(any(x.get('type')=='function_call_output' for x in requests[-1]['input']))

    def test_budgets_and_api_errors_saved(self):
        def fail(*args,**kwargs):
            raise RuntimeError('offline test')
        with tempfile.TemporaryDirectory() as folder:
            summary,_=run_episode(ROOT/'results.json',Path(folder)/'run','fake','',len,'test',transport=fail)
            self.assertFalse(summary['solved'])
            self.assertEqual(summary['status'],'api_or_runner_error')
            self.assertEqual(summary['model_calls'],0)
            self.assertTrue((Path(folder)/'run'/'summary.json').exists())

    def test_output_budget_stops_before_another_request(self):
        requests=[]
        def fake(*args,**kwargs):
            requests.append(1)
            return {'status':'completed','usage':{'input_tokens':12,'output_tokens':20},
                    'output':[{'type':'function_call','call_id':'one','name':'checkpoint',
                               'arguments':'{"name":"start"}'}]}
        with tempfile.TemporaryDirectory() as folder:
            summary,_=run_episode(ROOT/'results.json',Path(folder)/'run','fake','',len,'test',budget=20,transport=fake)
            self.assertEqual(len(requests),1)
            self.assertEqual(summary['status'],'output_budget')
            self.assertIn('추론 요약이 반환되지 않았습니다',
                          (Path(folder)/'run'/'reasoning-summary.txt').read_text(encoding='utf-8'))

    def test_valid_but_wrong_choice_has_no_oracle_feedback(self):
        self.assertNotIn(2,self.raw['solution_edges'])
        result=self.env.mark([{'edge':2,'state':'line'}])
        self.assertEqual(result,{'applied':1,'violations':[]})

    def test_incomplete_response_preserves_reasoning_summary(self):
        def fake(*args,**kwargs):
            return {'status':'incomplete','incomplete_details':{'reason':'max_output_tokens'},
                    'usage':{'input_tokens':12,'output_tokens':20},
                    'output':[{'type':'reasoning','summary':[{'type':'summary_text','text':'Considering face colors.'}]}]}
        with tempfile.TemporaryDirectory() as folder:
            out=Path(folder)/'run'
            summary,_=run_episode(ROOT/'results.json',out,'fake','',len,'test',budget=20,transport=fake)
            self.assertEqual(summary['status'],'output_budget')
            self.assertEqual(summary['reasoning_summary_items'],1)
            self.assertEqual(summary['mark_edge_edits'],0)
            events=[json.loads(line) for line in (out/'events.jsonl').read_text(encoding='utf-8').splitlines()]
            recorded=next(e for e in events if e['kind']=='reasoning_summary')
            self.assertEqual(recorded['state'],[-1]*25)
            self.assertIn('Considering face colors.',(out/'reasoning-summary.txt').read_text(encoding='utf-8'))

if __name__=='__main__':
    unittest.main()
