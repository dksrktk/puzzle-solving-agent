import json
import io
from pathlib import Path
import tempfile
import unittest
from harness import Puzzle,Environment,TOOLS,INSTRUCTIONS,PROGRESS_INSTRUCTION
from run_harness import run_episode,read_stream

ROOT=Path(__file__).resolve().parent

class HarnessTests(unittest.TestCase):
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
