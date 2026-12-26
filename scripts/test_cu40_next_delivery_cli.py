"""Exercise actual isolated CLI pipe delivery before an independent worker settles."""
import json, os, pathlib, select, subprocess, sys, tempfile, unittest
from cu40_next_runtime import Runtime, Route
from cu40_next_isolated_store import IsolatedStore
from cu40_next_adapters import isolated_source_routes
from cu40_next_cli import main
from scripts.github_project_chat_turn_gate import plan_goal_actions,evaluate


def child(directory):
    root=pathlib.Path.cwd();manifest=root/'operations/cu40-next-adopted-source-manifest.json'
    if not manifest.is_file():manifest=root/'adopted-source-manifest.json'
    m=json.loads(manifest.read_text());owner=m['owner_current'];rev=m['source_revision'];path=next(iter(m['blobs']))
    scope={'current':owner,'intent':'isolated CLI pipe delivery regression'}
    def a(resource,route=None,path=None):
        return dict(requirements=['r'],depends_on=[],resources=[resource],owner_current=owner,intent=scope['intent'],effect='observe',runtime_route=route,source_path=path,source_revision=rev,verification_route='isolated_blob')
    g=dict(scope=scope,objective='deliver native work before worker settles',requirements={'r':{'status':'MISSING','description':'native pipe delivery'}},actions={'machine':a('machine','gated',path),'gpt':a('gpt')})
    t=dict(scope=scope,phase='START',profile='GPT_CHAT',manifest_verified=True,rule_plane_read=True,current_verified=True,purpose_verified=True,cu_verified=True,purpose_cu_aligned=True,source_evidence=owner,mutation_scope='read_only',remaining_actions=list(g['actions']),independent_actions=[],completed_actions=[])
    read=isolated_source_routes(pathlib.Path(os.environ.get('CU445_TEST_ADOPTED_ROOT',str(root))),m['blobs'],rev)['isolated_blob_read'];store=IsolatedStore(directory)
    def worker(action,intent):
        if not select.select([sys.stdin],[],[],10)[0] or not sys.stdin.readline():raise RuntimeError('original caller did not release read')
        return read.run(action,intent)
    rt=Runtime(store,owner,plan_goal_actions,{'gated':Route(worker)},gate=evaluate,workers=2,budget_seconds=3)
    s=rt.start(g,t)
    return main(['--isolated-dir',str(directory),'--source-root',os.environ.get('CU445_TEST_ADOPTED_ROOT',str(root)),'--manifest',str(manifest),'--expected-revision',str(s['snapshot_revision']),'advance'],isolated_runtime=rt)

class DeliveryCliTests(unittest.TestCase):
    def test_pipe_exposes_native_packet_and_evaluation_before_process_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=pathlib.Path(tmp);(d/'.cu40-next-test-only').write_text('TEST ONLY\n')
            root=pathlib.Path.cwd();env={**os.environ,'PYTHONPATH':os.pathsep.join((os.environ.get('CU445_TEST_ADOPTED_ROOT',str(root)),str(root/'scripts'),str(root)))}
            env.pop('PYTHONUNBUFFERED',None)
            p=subprocess.Popen([sys.executable,str(pathlib.Path(__file__).resolve()),'--child',str(d)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env)
            try:
                self.assertTrue(select.select([p.stdout],[],[],4)[0],'no flushed CLI result while worker waits')
                raw=p.stdout.readline();s=json.loads(raw);self.assertIsNone(p.poll())
                w=next(w for w in s['native_work']['work'] if w['action']=='gpt');self.assertEqual(w['stage'],'EXECUTE_MAPPED_WORK')
                self.assertEqual(s['execution_contract']['next_operation'],'execute_claimed_gpt_and_reconcile_original_ids')
                snap=IsolatedStore(d).load();self.assertEqual(snap['intents']['gpt']['id'],w['operation_id'])
                self.assertNotIn('machine',snap['turn']['completed_actions']);self.assertEqual(s['execution_contract']['continuing_operations'][0]['operation_id'],snap['intents']['machine']['id'])
                n=s['native_work'];self.assertEqual(n['evaluated_current_lines'],[r['line'] for r in n['external_evaluation']['rows'] if not r['terminal_notification']])
                self.assertTrue(n['evaluated_current_lines']);self.assertTrue(all('Rev'+str(s['snapshot_revision']) in line and '原本 ' in line and '観測 ' in line and '理由 ' in line for line in n['evaluated_current_lines']))
                self.assertIn('即時性 UNKNOWN',n['evaluated_summary_line']);self.assertIn('CHAT実働上限 UNKNOWN',n['evaluated_summary_line'])
            finally:
                if p.poll() is None:
                    p.stdin.write(b'release\n');p.stdin.flush()
                out,err=p.communicate(timeout=12)
            self.assertEqual(p.returncode,0,err.decode());self.assertEqual(IsolatedStore(d).load()['observations']['machine']['kind'],'OBSERVED')


class NativeCallerStreamTests(unittest.TestCase):
    def test_native_caller_stdin_reconnect_and_invalid_json_do_not_replace_goal(self):
        from unittest.mock import patch
        from io import StringIO
        from cu40_next_runtime import Observation
        root=pathlib.Path.cwd()
        manifest=root/'operations/cu40-next-adopted-source-manifest.json'
        if not manifest.is_file():manifest=root/'adopted-source-manifest.json'
        m=json.loads(manifest.read_text());owner=m['owner_current']
        scope={'current':owner,'intent':'native caller input stream'}
        g=dict(scope=scope,objective='retain existing goal',
            requirements={'r':{'status':'MISSING','description':'native caller input'}},
            actions={'actual':dict(requirements=['r'],depends_on=[],resources=['actual'],
                owner_current=owner,intent=scope['intent'],effect='observe',runtime_route=None,
                source_revision=m['source_revision'],verification_route='local')})
        turn=dict(scope=scope,phase='START',profile='GPT_CHAT',manifest_verified=True,
            rule_plane_read=True,current_verified=True,purpose_verified=True,cu_verified=True,
            purpose_cu_aligned=True,source_evidence=owner,mutation_scope='read_only',
            remaining_actions=['actual'],independent_actions=[],completed_actions=[])
        with tempfile.TemporaryDirectory() as tmp:
            d=pathlib.Path(tmp);(d/'.cu40-next-test-only').write_text('TEST ONLY\n')
            store=IsolatedStore(d)
            rt=Runtime(store,owner,plan_goal_actions,{},gate=evaluate,
                verifiers={'local':lambda *a:Observation('OBSERVED',owner,m['source_revision'])})
            started=rt.start(g,turn)
            goal=started['goal_identity']
            args=['--isolated-dir',tmp,'--source-root',os.environ.get('CU445_TEST_ADOPTED_ROOT',str(root)),'--manifest',str(manifest),
                '--native-exchange','-','resume-existing']
            for raw,error in (('{"goal_identity":"wrong"}','NATIVE_CONSUMER_GOAL_MISMATCH'),
                              ('{"goal_identity":"a","goal_identity":"b"}','DUPLICATE_JSON_KEY'),
                              ('{"goal_identity":NaN}','NONFINITE_JSON_VALUE')):
                before=store.load();out=[]
                with patch('sys.stdin',StringIO(raw)):
                    self.assertEqual(main(args,isolated_runtime=rt,result_sink=out.append),1)
                self.assertEqual(out[0]['error'],error)
                self.assertEqual(store.load(),before)
            out=[]
            with patch('sys.stdin',StringIO(json.dumps({'goal_identity':goal}))):
                self.assertEqual(main(args,isolated_runtime=rt,result_sink=out.append),0)
            self.assertEqual(out[0]['goal_identity'],goal)
            self.assertTrue(out[0]['native_work']['work'])
            self.assertFalse(out[0]['native_work']['consumer_boundary']['body_delivery_verified'])
            cursor=out[0]['native_work']['progress_cursor']
            before=store.load();recovered=[]
            with patch('sys.stdin',StringIO(json.dumps({'goal_identity':goal,'cursor':cursor}))):
                self.assertEqual(main(args[:-1]+['status'],isolated_runtime=rt,result_sink=recovered.append),0)
            self.assertEqual(store.load(),before)
            self.assertEqual(recovered[0]['goal_identity'],goal)
            self.assertEqual(recovered[0]['snapshot_revision'],before['revision'])
            self.assertEqual(recovered[0]['native_work']['work'],out[0]['native_work']['work'])
            for envelope,extra,error in (({'goal_identity':'wrong'},[],'NATIVE_CONSUMER_GOAL_MISMATCH'),
                    ({'goal_identity':goal,'candidates':{}},[],'NATIVE_STATUS_READ_ONLY'),
                    ({'goal_identity':goal,'work_command':{}},[],'NATIVE_STATUS_READ_ONLY'),
                    ({'goal_identity':goal},['--bootstrap-spec','missing.json'],'NATIVE_STATUS_READ_ONLY')):
                denied=[]
                with patch('sys.stdin',StringIO(json.dumps(envelope))):
                    self.assertEqual(main(args[:-1]+extra+['status'],isolated_runtime=rt,result_sink=denied.append),1)
                self.assertEqual(denied[0]['error'],error)
                self.assertEqual(store.load(),before)


    def test_native_reconcile_preserves_exact_pending_and_refills(self):
        from unittest.mock import patch
        from io import StringIO
        from copy import deepcopy
        from cu40_next_runtime import Observation
        root=pathlib.Path.cwd();manifest=root/'operations/cu40-next-adopted-source-manifest.json'
        if not manifest.is_file():manifest=root/'adopted-source-manifest.json'
        m=json.loads(manifest.read_text());owner=m['owner_current'];scope={'current':owner,'intent':'persisted native candidate recovery'}
        def action(resource,deps):return dict(requirements=['r'],depends_on=deps,resources=[resource],owner_current=owner,intent=scope['intent'],effect='observe',runtime_route=None,source_revision=m['source_revision'],verification_route='local')
        g=dict(scope=scope,objective='reconcile one original and refill',requirements={'r':{'status':'MISSING','description':'native candidate recovery'}},actions={'first':action('first',[]),'unrelated':action('unrelated',[]),'next':action('next',['first'])})
        t=dict(scope=scope,phase='START',profile='GPT_CHAT',manifest_verified=True,rule_plane_read=True,current_verified=True,purpose_verified=True,cu_verified=True,purpose_cu_aligned=True,source_evidence=owner,mutation_scope='read_only',remaining_actions=list(g['actions']),independent_actions=[],completed_actions=[])
        calls=[]
        def verify(a,i,c):
            calls.append(i['id']);return Observation('OBSERVED',owner,m['source_revision'])
        with tempfile.TemporaryDirectory() as tmp:
            d=pathlib.Path(tmp);(d/'.cu40-next-test-only').write_text('TEST ONLY\n');store=IsolatedStore(d)
            rt=Runtime(store,owner,plan_goal_actions,{},gate=evaluate,verifiers={'local':verify})
            status=rt.start(g,t);status=rt.advance(status['snapshot_revision'])
            candidates={p['action']:{**{k:p[k] for k in ('operation_id','goal_identity','action_digest')},'result':{}} for p in status['next_packet']}
            self.assertEqual(set(candidates),{'first','unrelated'})
            rt.submit_current(candidates);before=store.load();goal=before['goal_identity']
            args=['--isolated-dir',tmp,'--source-root',os.environ.get('CU445_TEST_ADOPTED_ROOT',str(root)),'--manifest',str(manifest),'--native-exchange','-']
            def invoke(envelope,operation):
                out=[]
                with patch('sys.stdin',StringIO(json.dumps(envelope))):code=main(args+[operation],isolated_runtime=rt,result_sink=out.append)
                return code,out[0]
            code,reconnected=invoke({'goal_identity':goal},'status');self.assertEqual(code,0)
            self.assertEqual(store.load(),before);self.assertEqual(calls,[])
            commands=reconnected['native_work']['reconcile_candidates'];self.assertEqual({c['action'] for c in commands},{'first','unrelated'})
            command=next(c for c in commands if c['action']=='first');bad=deepcopy(command);bad['candidate_identity']['operation_id']='next-'+'0'*32
            code,denied=invoke({'goal_identity':goal,'work_command':bad},'resume-existing');self.assertEqual(code,1);self.assertEqual(denied['error'],'NATIVE_CONSUMER_RECONCILE_BINDING_INVALID')
            self.assertEqual(store.load(),before);self.assertEqual(calls,[])
            code,result=invoke({'goal_identity':goal,'work_command':command},'resume-existing');self.assertEqual(code,0)
            saved=store.load();self.assertEqual(calls,[candidates['first']['operation_id']]);self.assertEqual(saved['intents']['first']['state'],'OBSERVED')
            self.assertEqual(saved['intents']['unrelated'],before['intents']['unrelated']);self.assertEqual(saved['candidates']['unrelated'],before['candidates']['unrelated'])
            self.assertEqual(saved['goal_identity'],goal);self.assertEqual(saved['intents']['next']['state'],'AI_REQUIRED')
            self.assertTrue(any(w['action']=='next' for w in result['native_work']['work']))
            self.assertEqual([c['action'] for c in result['native_work']['reconcile_candidates']],['unrelated'])
            code,stale=invoke({'goal_identity':goal,'work_command':command},'resume-existing');self.assertEqual(code,1);self.assertEqual(stale['error'],'NATIVE_CONSUMER_COMMAND_STALE');self.assertEqual(store.load(),saved);self.assertEqual(calls,[candidates['first']['operation_id']])


class DeliveryCursorTests(unittest.TestCase):
    def test_cli_reconnect_without_acknowledged_cursor_preserves_terminal(self):
        from cu40_next_runtime import Observation
        root=pathlib.Path.cwd();manifest=root/'operations/cu40-next-adopted-source-manifest.json'
        if not manifest.is_file():manifest=root/'adopted-source-manifest.json'
        m=json.loads(manifest.read_text());owner=m['owner_current'];scope={'current':owner,'intent':'actual lost native response regression'}
        def action(resource,deps):return dict(requirements=['r'],depends_on=deps,resources=[resource],owner_current=owner,intent=scope['intent'],effect='observe',runtime_route=None,source_revision=m['source_revision'],verification_route='local')
        g=dict(scope=scope,objective='recover an undelivered terminal event',requirements={'r':{'status':'MISSING','description':'actual cursor delivery'}},actions={'first':action('first',[]),'next':action('next',['first'])})
        t=dict(scope=scope,phase='START',profile='GPT_CHAT',manifest_verified=True,rule_plane_read=True,current_verified=True,purpose_verified=True,cu_verified=True,purpose_cu_aligned=True,source_evidence=owner,mutation_scope='read_only',remaining_actions=list(g['actions']),independent_actions=[],completed_actions=[])
        with tempfile.TemporaryDirectory() as tmp:
            d=pathlib.Path(tmp);(d/'.cu40-next-test-only').write_text('TEST ONLY\n');store=IsolatedStore(d)
            r=Runtime(store,owner,plan_goal_actions,{},gate=evaluate,verifiers={'local':lambda *a:Observation('OBSERVED',owner,m['source_revision'])})
            status=r.start(g,t);status=r.advance(status['snapshot_revision']);packet=status['next_packet'][0]
            payload={k:packet[k] for k in ('operation_id','goal_identity','action_digest')};payload['result']={}
            status=r.submit_current({'first':payload});r.advance(status['snapshot_revision'])
            args=['--isolated-dir',tmp,'--source-root',os.environ.get('CU445_TEST_ADOPTED_ROOT',str(root)),'--manifest',str(manifest)]
            got=[];self.assertEqual(main(args+['status'],isolated_runtime=r,result_sink=got.append),0);n=got[0]['native_work']
            self.assertTrue(n['consumer_boundary']['initial_or_reconnect']);self.assertFalse(n['consumer_boundary']['body_delivery_verified'])
            self.assertTrue(any(e['evaluation'].get('action')=='first' for e in n['returned_events']))
            self.assertTrue(any(w['action']=='next' for w in n['work']))
            acknowledged=[];self.assertEqual(main(args+['--progress-cursor',json.dumps(n['progress_cursor']),'status'],isolated_runtime=r,result_sink=acknowledged.append),0)
            self.assertFalse(any(e['evaluation'].get('action')=='first' for e in acknowledged[0]['native_work']['returned_events']))

    def test_evaluated_completion_precedes_refill_without_revision_only_repeats(self):
        from cu40_next_cli import native_work_view,previous_progress_cursor
        def row(slot,action,state,rev,terminal=False,verdict='UNKNOWN'):
            return {'slot':slot,'action':action,'operation_id':'next-'+action,'state':state,
                    'snapshot_revision':rev,'terminal_notification':terminal,'verdict':verdict,
                    'line':f'{slot}：{action} {state} ｜ 状態照合 {verdict} ｜ Rev{rev} ｜ 理由 fixture'}
        def status(rev,rows):
            return {'schema_version':'cu40-next.status.v1','goal_identity':'g','snapshot_revision':rev,
                    'phase':'ACTIVE','parallel_plan':{'external_evaluation':{'rows':rows}}}
        prior=status(1,[row('A','first','NOT_STARTED',1),row('B','steady','COMPLETE',1)])
        after=status(2,[row('A','next','NOT_STARTED',2),row('B','steady','COMPLETE',2),row('A','first','COMPLETE',2,True,'VERIFIED')])
        cursor=native_work_view(prior)['native_work']['progress_cursor']
        previous=previous_progress_cursor(json.dumps(cursor),{'goal_identity':'g','revision':2})
        n=native_work_view(after,previous)['native_work']
        self.assertEqual([r['action'] for r in n['evaluated_progress_updates']],['first','next'])
        self.assertEqual([e['evaluation']['action'] for e in n['returned_events']],['first','next'])
        self.assertFalse(n['consumer_boundary']['body_delivery_verified'])
        self.assertFalse(n['consumer_boundary']['initial_or_reconnect'])
        resumed=native_work_view(after,previous,reconnect=True)['native_work']
        self.assertTrue(resumed['consumer_boundary']['initial_or_reconnect'])
        self.assertEqual(resumed['evaluated_current_lines'],n['evaluated_current_lines'])
        self.assertEqual(resumed['returned_events'],n['returned_events'])
        self.assertFalse(resumed['consumer_boundary']['body_delivery_verified'])
        self.assertTrue(native_work_view({'status':after},previous,reconnect=True)['status']['native_work']['consumer_boundary']['initial_or_reconnect'])
        after['evidence_refs']=[{'action':'first','operation_id':'next-first','kind':'OBSERVED','evidence':'original-ref'}]
        n=native_work_view(after,previous)['native_work']
        self.assertEqual(n['returned_events'][0]['result']['evidence'],'original-ref')
        self.assertIsNone(n['returned_events'][1]['result'])
        # Trusted owner controls return status with a Current projection, not a prepared Host packet.
        wrapped=native_work_view({'status':after,'projection':{'revision':2}},previous)
        self.assertEqual(wrapped['status']['native_work'],n)
        self.assertEqual(wrapped['projection'],{'revision':2})
        self.assertNotIn('prepared_host_instruction',wrapped)
        self.assertEqual(len(n['evaluated_current_lines']),2)
        self.assertIn('Rev2',n['evaluated_terminal_lines'][0])
        later=status(3,[row('A','next','NOT_STARTED',3),row('B','steady','COMPLETE',3),row('A','first','COMPLETE',3,True,'VERIFIED')])
        self.assertEqual(native_work_view(later,after)['native_work']['evaluated_progress_updates'],[])
        changed=status(4,[row('A','next','NOT_STARTED',4),row('B','steady','COMPLETE',4,False,'VERIFIED'),row('A','first','COMPLETE',4,True,'VERIFIED')])
        self.assertEqual([r['action'] for r in native_work_view(changed,later)['native_work']['evaluated_progress_updates']],['steady'])

class EntryOriginTests(unittest.TestCase):
    def invoke_actual_entry(self, shadow):
        import contextlib, io, types
        from unittest.mock import patch
        root=pathlib.Path.cwd();manifest=root/'operations/cu40-next-adopted-source-manifest.json'
        if not manifest.is_file():manifest=root/'adopted-source-manifest.json'
        m=json.loads(manifest.read_text());owner=m['owner_current']
        scope={'current':owner,'intent':'actual CLI pinned import origin regression'}
        action=dict(requirements=['r'],depends_on=[],resources=['origin'],owner_current=owner,intent=scope['intent'],effect='observe',runtime_route=None,source_revision=m['source_revision'],verification_route='isolated_blob')
        goal=dict(scope=scope,objective='verify native entry source origin',requirements={'r':{'status':'MISSING','description':'entry origin'}},actions={'read':action})
        turn=dict(scope=scope,phase='START',profile='GPT_CHAT',manifest_verified=True,rule_plane_read=True,current_verified=True,purpose_verified=True,cu_verified=True,purpose_cu_aligned=True,source_evidence=owner,mutation_scope='read_only',remaining_actions=['read'],independent_actions=[],completed_actions=[])
        before=list(sys.path)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                d=pathlib.Path(tmp);(d/'.cu40-next-test-only').write_text('TEST ONLY\n')
                inp=d/'start.json';inp.write_text(json.dumps(dict(goal=goal,turn=turn)))
                out=io.StringIO()
                # A distinct module already loaded by a current provider must
                # not be accepted as the adopted scripts.* dependency.
                bad=types.SimpleNamespace(__file__=str(d/'github_project_control.py'))
                changes={'scripts.github_project_control':bad} if shadow else {}
                with patch.dict(sys.modules,changes),contextlib.redirect_stdout(out):
                    rc=main(['--isolated-dir',str(d),'--source-root',os.environ.get('CU445_TEST_ADOPTED_ROOT',str(root)),'--manifest',str(manifest),'--input',str(inp),'start'])
                result=json.loads(out.getvalue().splitlines()[-1]);saved=IsolatedStore(d).load()
                if shadow:
                    self.assertEqual(rc,1);self.assertFalse(saved);self.assertFalse(result['verified_complete'])
                else:
                    self.assertEqual(rc,0,result);self.assertTrue(saved)
                    self.assertEqual(result['native_work']['work'][0]['stage'],'EXECUTE_MAPPED_WORK')
        finally:sys.path[:]=before

    def test_native_exchange_consumes_real_isolated_entry_and_next_packet(self):
        root=pathlib.Path.cwd();manifest=root/'operations/cu40-next-adopted-source-manifest.json'
        if not manifest.is_file():manifest=root/'adopted-source-manifest.json'
        m=json.loads(manifest.read_text());owner=m['owner_current'];paths=list(m['blobs'])[:2]
        scope={'current':owner,'intent':'native exchange CLI operation contract'}
        def action(resource,path,deps):
            return dict(requirements=['r'],depends_on=deps,resources=[resource],owner_current=owner,
                        intent=scope['intent'],effect='observe',runtime_route=None,source_path=path,
                        source_revision=m['source_revision'],verification_route='isolated_blob')
        goal=dict(scope=scope,objective='consume native packets through existing isolated CLI',
                  requirements={'r':{'status':'MISSING','description':'same operation contract'}},
                  actions={'first':action('first',paths[0],[]),'second':action('second',paths[1],['first'])})
        turn=dict(scope=scope,phase='START',profile='GPT_CHAT',manifest_verified=True,
                  rule_plane_read=True,current_verified=True,purpose_verified=True,cu_verified=True,
                  purpose_cu_aligned=True,source_evidence=owner,mutation_scope='read_only',
                  remaining_actions=list(goal['actions']),independent_actions=[],completed_actions=[])
        with tempfile.TemporaryDirectory() as tmp:
            d=pathlib.Path(tmp);(d/'.cu40-next-test-only').write_text('TEST ONLY\n')
            inp=d/'request.json';inp.write_text(json.dumps(dict(goal=goal,turn=turn)))
            args=['--isolated-dir',tmp,'--source-root',os.environ.get('CU445_TEST_ADOPTED_ROOT',str(root)),'--manifest',str(manifest)]
            got=[];self.assertEqual(main(args+['--input',str(inp),'start'],result_sink=got.append),0,got)
            def exchange(envelope,expected=0):
                inp.write_text(json.dumps(envelope));out=[]
                self.assertEqual(main(args+['--native-exchange',str(inp),'resume-existing'],result_sink=out.append),expected,out)
                self.assertEqual(len(out),1);return out[0]
            first=got[0]['native_work'];identity=first['goal_identity'];store=IsolatedStore(d)
            self.assertEqual(first['work'][0]['action'],'first')
            before=store.load();bad=exchange({'goal_identity':'wrong-goal'},1)
            self.assertEqual(bad['error'],'NATIVE_CONSUMER_GOAL_MISMATCH');self.assertEqual(store.load(),before)
            bad=exchange({'goal_identity':identity,'work_command':{'action':'first','stage':'CLAIM_BEFORE_WORK','snapshot_revision':first['snapshot_revision']-1}},1)
            self.assertEqual(bad['error'],'NATIVE_CONSUMER_COMMAND_STALE');self.assertEqual(store.load(),before)
            for name,path in zip(('first','second'),paths):
                native=first;work=next(w for w in native['work'] if w['action']==name)
                if work['stage']=='CLAIM_BEFORE_WORK':
                    out=exchange({'goal_identity':identity,'cursor':native['progress_cursor'],
                                  'work_command':{'action':name,'stage':work['stage'],'snapshot_revision':native['snapshot_revision']}})
                    native=out['native_work'];work=next(w for w in native['work'] if w['action']==name)
                self.assertEqual(work['stage'],'EXECUTE_MAPPED_WORK')
                packet={**work['candidate_identity'],'result':{'actual_path':path}}
                result=exchange({'goal_identity':identity,'cursor':native['progress_cursor'],'candidates':{name:packet}})
                snapshot=store.load();self.assertEqual(snapshot['goal_identity'],identity)
                self.assertEqual(snapshot['observations'][name]['kind'],'OBSERVED')
                self.assertIn(name,snapshot['turn']['completed_actions']);first=result['native_work']
            self.assertEqual(set(store.load()['turn']['completed_actions']),{'first','second'})
            self.assertFalse(result['verified_complete'])

    def test_native_bootstrap_checks_goal_before_restore_or_candidate(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            d=pathlib.Path(tmp);inp=d/'envelope.json';spec=d/'spec.json'
            spec.write_text(json.dumps({'goal_identity':'original','candidate':'missing-candidate.zip','continuation':'missing-continuation.zip'}))
            args=['--isolated-dir',str(d/'state'),'--source-root',str(d),'--manifest',str(d/'manifest.json'),
                  '--bootstrap-spec',str(spec),'--native-exchange',str(inp),'resume-existing']
            with patch('cu40_next_bootstrap.restore') as restore:
                for value,error in (({'goal_identity':'wrong'},'NATIVE_CONSUMER_GOAL_MISMATCH'),
                                    ({'goal_identity':'original','candidates':{}},'NATIVE_BOOTSTRAP_RECONNECT_ONLY'),
                                    ({'goal_identity':'original','work_command':{}},'NATIVE_BOOTSTRAP_RECONNECT_ONLY')):
                    inp.write_text(json.dumps(value));out=[]
                    self.assertEqual(main(args,result_sink=out.append),1)
                    self.assertEqual(out[0]['error'],error)
                restore.assert_not_called()

    def test_actual_cli_uses_pinned_namespace(self):self.invoke_actual_entry(False)
    def test_actual_cli_rejects_loaded_provider_shadow_before_write(self):self.invoke_actual_entry(True)

if __name__=='__main__' and len(sys.argv)==3 and sys.argv[1]=='--child':raise SystemExit(child(pathlib.Path(sys.argv[2])))
