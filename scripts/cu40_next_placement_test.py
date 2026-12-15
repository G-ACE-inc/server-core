"""Candidate-only placement smoke test for the existing isolated dev.job lane.

Checks the actual Git checkout and pinned source, not an authority grant.
"""
import json, os, pathlib, subprocess, sys, unittest
HERE=pathlib.Path(__file__).resolve().parent
ROOT=HERE.parent
ADOPTED=pathlib.Path(os.environ.get('CU445_TEST_ADOPTED_ROOT',str(ROOT))).resolve()
sys.path.insert(0,str(ADOPTED))
sys.path.insert(0,str(HERE))
from cu40_next_installed import candidate_revision
from cu40_next_adapters import verify_adopted_manifest_authority,verify_adopted_source_tree

class CandidatePlacementTests(unittest.TestCase):
    def test_tracked_source_and_native_cli(self):
        manifest=json.loads((ROOT/'operations/cu40-next-adopted-source-manifest.json').read_text())
        verify_adopted_manifest_authority(manifest)
        self.assertEqual(verify_adopted_source_tree(ADOPTED,manifest['blobs']),ADOPTED)
        head=subprocess.run(['git','-C',str(ROOT),'rev-parse','HEAD'],check=True,capture_output=True,text=True,timeout=5).stdout.strip()
        self.assertEqual(candidate_revision(),head)
        for argv in ([sys.executable,'-B',str(HERE/'cu40_next_cli.py'),'--help'],[sys.executable,'-B','-m','scripts.cu40_next_cli','--help']):
            result=subprocess.run(argv,cwd=ROOT,check=True,capture_output=True,timeout=5)
            self.assertIn(b'--active-only',result.stdout)

class FrozenOriginalTests(unittest.TestCase):
    def test_exact_frozen_original_is_read_without_new_writer_or_lock(self):
        import tempfile,os
        from cu40_next_protected_store import ProtectedStore,local_host_identity
        from cu40_next_runtime import Conflict,digest
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);st=root.stat();owner='https://github.com/G-ACE-inc/server-core/issues/445'
            binding=dict(owner_current=owner,project_item_id='fixture',mutation_owner='GPT_CHAT',change_unit='CU445',root=tmp,
                root_device=st.st_dev,root_inode=st.st_ino,host_identity=local_host_identity(),namespace='a'*64,writer_epoch=7,authority_evidence=owner)
            saved=dict(snapshot_schema='cu40-next.snapshot.v2',owner_current=owner,phase='MASTER_PAUSED',goal_identity='b'*64,revision=5)
            store=ProtectedStore(owner,lambda _:binding)
            path=root/'snapshot.json';path.write_text(json.dumps(store._encode(saved)));path.chmod(0o600)
            original=path.read_bytes();pin=dict(snapshot_sha256=digest(saved),snapshot_revision=5,goal_identity='b'*64)
            self.assertEqual(ProtectedStore.read_frozen_original(binding,**pin),{'binding':binding,'snapshot':saved})
            self.assertEqual(path.read_bytes(),original);self.assertFalse((root/'snapshot.lock').exists())
            for changed in ({**pin,'snapshot_revision':6},{**pin,'snapshot_sha256':'c'*64},{**pin,'goal_identity':'d'*64}):
                with self.assertRaises(Conflict):ProtectedStore.read_frozen_original(binding,**changed)
            with self.assertRaises(Conflict):ProtectedStore.read_frozen_original({**binding,'writer_epoch':8},**pin)
            (root/'.cu40-next-test-only').write_text('TEST ONLY')
            with self.assertRaises(Conflict):ProtectedStore.read_frozen_original(binding,**pin)
            self.assertEqual(path.read_bytes(),original);self.assertFalse((root/'snapshot.lock').exists())


class CandidateNativeContractTests(unittest.TestCase):
    def test_work_routine_native_entry_uses_actual_candidate_cli(self):
        """Real gate -> caller -> pinned native CLI, with one isolated snapshot."""
        import tempfile
        from cu40_next_runtime import Runtime
        from cu40_next_isolated_store import IsolatedStore
        from cu40_next_adapters import load_pinned_adopted_components
        manifest = json.loads((ROOT/'operations/cu40-next-adopted-source-manifest.json').read_text())
        planner, evaluate, *_ = load_pinned_adopted_components(ADOPTED, manifest['blobs'])
        owner = manifest['owner_current']; scope = {'current': owner, 'intent': 'actual Work Routine native subprocess regression'}
        goal = dict(scope=scope, objective=scope['intent'], requirements={'r':{'status':'MISSING','description':'fixture only'}},
            actions={'read':dict(requirements=['r'],depends_on=[],resources=['isolated:read'],owner_current=owner,
                intent=scope['intent'],effect='observe',runtime_route=None,source_revision=manifest['source_revision'],verification_route='native_effect_readback')})
        turn = dict(scope=scope,phase='START',profile='GPT_CHAT',manifest_verified=True,rule_plane_read=True,current_verified=True,purpose_verified=True,cu_verified=True,purpose_cu_aligned=True,source_evidence=owner,mutation_scope='read_only',remaining_actions=['read'],independent_actions=[],completed_actions=[])
        state_parent=pathlib.Path.home()/'.local/state';state_parent.mkdir(parents=True,exist_ok=True)
        def git(*args):
            return subprocess.check_output(['git','-C',str(ROOT),*args],text=True,stderr=subprocess.PIPE,timeout=30).strip()
        head=git('rev-parse','HEAD')
        with tempfile.TemporaryDirectory(prefix='cu445-native-entry-',dir=ROOT) as work, tempfile.TemporaryDirectory(prefix='cu445-native-state-',dir=state_parent) as tmp:
            work=pathlib.Path(work);state=pathlib.Path(tmp)
            candidate=work/'candidate'; adopted=work/'adopted';added=[]
            try:
                for directory,sha in ((candidate,head),(adopted,manifest['source_revision'])):
                    git('worktree','add','--detach',str(directory),sha);added.append(directory)
                (state/'.cu40-next-test-only').write_text('TEST ONLY\n')
                store=IsolatedStore(state); runtime=Runtime(store,owner,planner,{},gate=evaluate)
                start=runtime.start(goal,turn);identity=start['goal_identity']
                context=work/'context.json'; envelope=work/'envelope.json'
                context.write_text(json.dumps(dict(candidate_root=str(candidate),candidate_sha=head,adopted_source_root=str(adopted),isolated_dir=str(state),goal_identity=identity)))
                envelope.write_text(json.dumps({'goal_identity':identity}))
                def call(operation):
                    argv=[sys.executable,'-B',str(candidate/'scripts/github_project_chat_turn_gate.py'),'--state',str(work/'absent-state.json'),'--goal-plan',str(work/'absent-plan.json'),'--cu445-native-context',str(context),'--cu445-native-envelope',str(envelope),'--cu445-native-operation',operation]
                    run=subprocess.run(argv,cwd=candidate,capture_output=True,text=True,timeout=90,check=False)
                    self.assertEqual(run.returncode,0,run.stderr[-4000:])
                    result=json.loads(run.stdout);self.assertEqual(result['goal_identity'],identity)
                    self.assertNotIn('CHAT_GOAL_PLAN=',run.stdout)
                    return result
                self.assertEqual(call('status')['snapshot_revision'],start['snapshot_revision'])
                resumed=call('resume-existing')
                self.assertGreaterEqual(resumed['snapshot_revision'],start['snapshot_revision'])
                self.assertEqual(store.load()['goal_identity'],identity)
                self.assertTrue(resumed['native_work']['work'] or resumed.get('continuation_review'))
                self.assertFalse(resumed['verified_complete'])
                print('ACTUAL_WORK_ROUTINE_NATIVE_CLI_TEST_ONLY',head,flush=True)
            finally:
                for directory in reversed(added):git('worktree','remove',str(directory))

    @unittest.skipUnless(os.environ.get('CU445_TEST_LIVE_READBACK') == '1', 'explicit CI read-only live integration')
    def test_work_routine_native_entry_live_readback_and_refill(self):
        """Actual Work Routine subprocess, authenticated read-only Tool and independent native readback."""
        import tempfile, hashlib
        from cu40_next_runtime import Runtime
        from cu40_next_isolated_store import IsolatedStore
        from cu40_next_adapters import load_pinned_adopted_components
        manifest=json.loads((ROOT/'operations/cu40-next-adopted-source-manifest.json').read_text())
        planner,evaluate,*_=load_pinned_adopted_components(ADOPTED,manifest['blobs'])
        owner=manifest['owner_current'];scope={'current':owner,'intent':'actual two-work read-only native caller integration'}
        revision='549ee9b85b7916c284326b110056dd72438d7d03'
        checks=[dict(workflow_path='.github/workflows/server-core-guard.yml',event='push',
                     required_jobs=['guard'],run_id=49459586114,run_attempt=1)]
        sources={'first':('scripts/cu40_next_cli.py','84de9c5a524d51ce55573a73d705f8cdaa41292f'),
                 'second':('scripts/cu40_next_placement_test.py','82df77c46c643a8a5ba71c3a582661d701721f51')}
        actions={}
        for name,(path,blob) in sources.items():
            actions[name]=dict(requirements=[name],depends_on=[] if name=='first' else ['first'],
                resources=['source:'+path],owner_current=owner,intent=scope['intent'],effect='observe',
                runtime_route=None,source_revision=revision,source_path=path,source_blob=blob,
                required_ci=checks,verification_route='native_effect_readback',work_kind='READ_TOOL')
        goal=dict(scope=scope,objective=scope['intent'],requirements={n:{'status':'MISSING','description':n} for n in actions},actions=actions)
        turn=dict(scope=scope,phase='START',profile='GPT_CHAT',manifest_verified=True,rule_plane_read=True,current_verified=True,
                  purpose_verified=True,cu_verified=True,purpose_cu_aligned=True,source_evidence=owner,mutation_scope='read_only',
                  remaining_actions=list(actions),independent_actions=[],completed_actions=[])
        state_parent=pathlib.Path.home()/'.local/state';state_parent.mkdir(parents=True,exist_ok=True)
        def git(*args):
            return subprocess.check_output(['git','-C',str(ROOT),*args],text=True,stderr=subprocess.PIPE,timeout=30).strip()
        head=git('rev-parse','HEAD')
        with tempfile.TemporaryDirectory(prefix='cu445-native-live-',dir=ROOT) as work, tempfile.TemporaryDirectory(prefix='cu445-native-state-',dir=state_parent) as tmp:
            work=pathlib.Path(work);state=pathlib.Path(tmp);candidate=work/'candidate';adopted=work/'adopted';added=[]
            try:
                for directory,sha in ((candidate,head),(adopted,manifest['source_revision'])):
                    git('worktree','add','--detach',str(directory),sha);added.append(directory)
                (state/'.cu40-next-test-only').write_text('TEST ONLY\n')
                store=IsolatedStore(state);runtime=Runtime(store,owner,planner,{},gate=evaluate)
                identity=runtime.start(goal,turn)['goal_identity']
                context=work/'context.json';envelope=work/'envelope.json'
                context.write_text(json.dumps(dict(candidate_root=str(candidate),candidate_sha=head,adopted_source_root=str(adopted),isolated_dir=str(state),goal_identity=identity)))
                def call(operation='resume-existing',**extra):
                    envelope.write_text(json.dumps({'goal_identity':identity,**extra}))
                    argv=[sys.executable,'-B',str(candidate/'scripts/github_project_chat_turn_gate.py'),'--state',str(work/'absent.json'),'--cu445-native-context',str(context),'--cu445-native-envelope',str(envelope),'--cu445-native-operation',operation]
                    run=subprocess.run(argv,cwd=candidate,capture_output=True,text=True,timeout=90)
                    self.assertEqual(run.returncode,0,run.stderr[-2000:]+run.stdout[-2000:])
                    result=json.loads(run.stdout);self.assertEqual(result['goal_identity'],identity)
                    self.assertNotIn('CHAT_GOAL_PLAN=',run.stdout)
                    return result
                status=call()
                operation_ids=[]
                for name,(path,blob) in sources.items():
                    packet=next(p for p in status['native_work']['work'] if p['action']==name)
                    if packet['stage']=='CLAIM_BEFORE_WORK':
                        status=call(work_command=dict(action=name,stage=packet['stage'],snapshot_revision=status['snapshot_revision']))
                        packet=next(p for p in status['native_work']['work'] if p['action']==name)
                    self.assertEqual(packet['stage'],'EXECUTE_MAPPED_WORK')
                    # Actual caller tool read; Runtime independently reads path,
                    # blob bytes and exact completed CI, never trusts this result alone.
                    raw=subprocess.check_output(['gh','api',f'repos/G-ACE-inc/server-core/contents/{path}?ref={revision}'],text=True,stderr=subprocess.PIPE,timeout=20)
                    original=json.loads(raw);self.assertEqual(original['sha'],blob)
                    import base64
                    content=base64.b64decode(''.join(original['content'].split()),validate=True)
                    self.assertEqual(hashlib.sha1(b'blob '+str(len(content)).encode()+b'\0'+content).hexdigest(),blob)
                    ident=packet['candidate_identity'];operation_ids.append(ident['operation_id'])
                    status=call(cursor=status['native_work']['progress_cursor'],candidates={name:{**ident,'result':{k:packet[k] for k in ('source_revision','source_path','source_blob','required_ci')}}})
                    actual=store.load()['observations'][name]
                    self.assertEqual((actual['kind'],actual['id'],actual['revision']),('OBSERVED',ident['operation_id'],revision),actual)
                self.assertEqual(len(set(operation_ids)),2)
                self.assertFalse(status['product_acceptance_verified'])
                print('ACTUAL_WORK_ROUTINE_LIVE_TOOL_SUBMIT_REFILL_TEST_ONLY',head,*operation_ids,flush=True)
            finally:
                for directory in reversed(added):git('worktree','remove',str(directory))

    def test_progress_status_labels_match_master_contract(self):
        from cu40_next_parallel import LABELS
        self.assertEqual(LABELS, {
            'RUNNING': ('🛠️', '実行中'), 'WAITING': ('⏳', '結果待ち'),
            'COLLECTED': ('📥', '結果回収済み（評価待ち）'), 'COMPLETE': ('✅', '完了'),
            'FAILED': ('❌', '失敗'), 'BLOCKED': ('⏸️', '保留'),
            'UNKNOWN': ('❓', '状態未確認'), 'NOT_STARTED': ('⬜', '未着手')})

    def test_native_zero_original_candidate_recovery_is_read_only(self):
        from cu40_next_adapters import native_source_effect_verifier
        from cu40_next_runtime import Route,Observation,digest
        calls=[]
        def forbidden(a,i):raise AssertionError('must not dispatch another search')
        def recover(a,i):
            calls.append((a,i))
            return Observation('UNKNOWN','https://github.com/seigo-gace/TGserver/actions/runs/1','b'*40,'ZERO_NO_HITS:INCONCLUSIVE_INDEX_COVERAGE_UNPROVEN')
        verify=native_source_effect_verifier({'zero_search_read':Route(forbidden,recover=recover)})
        action={'effect':'observe','verification_route':'native_effect_readback','runtime_route':None,'requirements':['T22'],
                'resources':['zero:cu445'],'request_id':'req_'+'a'*24,'source_revision':'a'*40}
        intent={'id':'next-'+'b'*32,'payload_digest':digest(action)}
        candidate={'issue':1,'run_id':2,'artifact_id':3,'sha256':'c'*64,'request_id':action['request_id']}
        result=verify(action,intent,candidate)
        self.assertEqual(result.kind,'UNKNOWN')
        self.assertEqual(result.detail,'ZERO_NO_HITS:INCONCLUSIVE_INDEX_COVERAGE_UNPROVEN')
        self.assertEqual(calls[0][0]['zero_archive_sha256'],candidate['sha256'])
        self.assertEqual(calls[0][0]['source_revision'],action['source_revision'])
        self.assertEqual(calls[0][1],intent)
        self.assertEqual(verify(action,intent,{**candidate,'request_id':'req_'+'d'*24}).detail,'ZERO_ORIGINAL_CANDIDATE_BINDING_MISMATCH')
        self.assertEqual(verify({**action,'effect':'mutate'},intent,candidate).kind,'UNKNOWN')
        self.assertEqual(len(calls),1)

    def test_isolated_candidate_verifier_resolves_exact_scripts_module(self):
        import tempfile,hashlib
        from cu40_next_adapters import isolated_test_candidate_verifier
        from cu40_next_runtime import digest
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp);(base/'scripts').mkdir();out=base/'out';out.mkdir()
            source=base/'scripts/test_exact_local.py'
            source.write_text('import unittest\nclass Tests(unittest.TestCase):\n    def test_ok(self):\n        self.assertEqual(2+2,4)\n')
            test='test_exact_local.Tests.test_ok'
            verify,hashes=isolated_test_candidate_verifier(base,out,allowed_tests=[test],source_paths=['scripts/test_exact_local.py'])
            action={'expected_tests':[test]};intent={'id':'next-'+'1'*32,'payload_digest':digest(action)}
            o=verify(action,intent,{'files':hashes()})
            self.assertEqual(o.kind,'OBSERVED');self.assertIn('scripts/test_exact_local.py',o.progress['preflight']['source'])
            self.assertEqual(o.progress['preflight']['module_roots'],[str(base),str(base/'scripts')])
            (base/'test_exact_local.py').write_text('raise RuntimeError("must not run ambiguous module")\n')
            other={'id':'next-'+'2'*32,'payload_digest':digest(action)}
            self.assertNotEqual(verify(action,other,{'files':hashes()}).kind,'OBSERVED')
            self.assertFalse((out/(other['id']+'-candidate.txt')).exists())

    def test_live_isolated_cli_installs_exact_native_source_verifier_only(self):
        import tempfile
        from unittest.mock import patch
        from types import SimpleNamespace
        import cu40_next_cli as cli
        from cu40_next_runtime import Runtime,Route,Observation,digest
        owner='https://github.com/G-ACE-inc/server-core/issues/445';rev='a'*40
        calls=[]
        def source(a,i):
            calls.append('source');return Observation('OBSERVED',owner,rev,'fixture exact blob')
        def ci(a,i):
            calls.append('ci');return Observation('OBSERVED',owner,rev,'fixture exact CI')
        routes={'source_blob_read':Route(source),'ci_read':Route(ci),'existing_host_receipt':Route(source)}
        manifest={'owner_current':owner,'source_revision':rev,'blobs':{}}
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp);(root/'.cu40-next-test-only').write_text('TEST ONLY\n')
            # Observe actual CLI composition; no mock may grant an effect.
            captured={}
            def build(*args,**kwargs):
                captured.update(kwargs)
                return SimpleNamespace(store=args[0],workers=4)
            with patch.object(cli,'strict_json',return_value=manifest),patch.object(cli,'verify_adopted_manifest_authority'),patch.object(cli,'load_pinned_adopted_components',return_value=(None,None,None,None,None)),patch.object(cli,'isolated_source_routes',return_value={}),patch.object(cli,'isolated_verifiers',return_value={}),patch.object(cli,'isolated_acceptance_verifiers',return_value={}),patch.object(cli,'live_read_only_routes',return_value=(routes,{})),patch.object(cli,'Runtime',side_effect=build),patch.object(cli,'execute_operation',return_value={'fixture':True}):
                self.assertEqual(cli.main(['--isolated-dir',tmp,'--source-root',str(ROOT),'--manifest','fixture','--live-read-only','status']),0)
            self.assertNotIn('host_sender',captured)
            self.assertNotIn('production_admission',captured)
            verify=captured['verifiers']['native_effect_readback']
            action={'effect':'observe','source_revision':rev,'source_path':'scripts/cu40_next_cli.py','source_blob':'b'*40,'required_ci':[{'fixture':'exact'}]}
            candidate={k:action[k] for k in ('source_revision','source_path','source_blob','required_ci')}
            self.assertEqual(verify(action,{'payload_digest':digest(action)},candidate).kind,'OBSERVED')
            self.assertEqual(calls,['source','ci'])
            self.assertEqual(verify({**action,'effect':'mutate'},{},candidate).kind,'UNKNOWN')
            self.assertEqual(calls,['source','ci'])

    def test_progress_completion_survives_refill_and_delta_omits_unchanged_rows(self):
        from cu40_next_parallel import plan_view,update_progress_slots
        from cu40_next_cli import native_work_view,previous_progress_cursor
        from copy import deepcopy
        actions={n:{'description':'実装試験','requirements':[],'depends_on':[],'resources':[n],'effect':'observe'} for n in 'abcdef'}
        s={'goal':{'actions':actions},'goal_identity':'g','revision':1,'turn':{'pending_actions':{n:'id-'+n for n in 'abcde'},'completed_actions':[]},'intents':{n:{'id':'id-'+n,'state':'AI_REQUIRED'} for n in 'abcde'},'observations':{}}
        p={'ready_actions':[],'missing_requirements':[]}
        s['progress_slots']={slot:n for slot,n in zip('ABCDE','abcde')}
        update_progress_slots(s,s)
        def status(s):
            return {'schema_version':'cu40-next.status.v1','snapshot_revision':s['revision'],'goal_identity':'g','phase':'ACTIVE','parallel_plan':plan_view(s,p,[],[],4)}
        before=status(s);previous=deepcopy(s)
        s['revision']=2;s['intents']['a']['state']='OBSERVED';s['observations']['a']={'kind':'OBSERVED','id':'id-a'}
        s['turn']['completed_actions']=['a'];s['turn']['pending_actions'].pop('a')
        s['intents']['f']={'id':'id-f','state':'AI_REQUIRED'};s['turn']['pending_actions']['f']='id-f'
        update_progress_slots(previous,s)
        after=status(s);native=native_work_view(after,before)['native_work']
        self.assertEqual(native['progress_update_lines'],['✅ A：実装試験 — 完了','⬜ A：実装試験 — 未着手'])
        self.assertEqual([x['action'] for x in native['progress_updates']],['a','f'])
        self.assertEqual(native_work_view(after,after)['native_work']['progress_update_lines'],[])
        self.assertEqual(s['progress_terminal']['A']['operation_id'],'id-a')
        self.assertEqual(len(s['progress_terminal']),1)
        # Simulate the last delivered response before the stream disconnect:
        # the actual newer snapshot has already refilled the same slot.
        cursor=native_work_view(before)['native_work']['progress_cursor']
        recovered=previous_progress_cursor(json.dumps(cursor),s)
        self.assertEqual(native_work_view(after,recovered)['native_work']['progress_update_lines'],native['progress_update_lines'])
        cursor=native_work_view(after)['native_work']['progress_cursor']
        recovered=previous_progress_cursor(json.dumps(cursor),s)
        self.assertEqual(native_work_view(after,recovered)['native_work']['progress_update_lines'],[])
        self.assertIsNone(previous_progress_cursor(json.dumps({**cursor,'goal_identity':'other'}),s))
        self.assertIsNone(previous_progress_cursor(json.dumps({**cursor,'snapshot_revision':3}),s))
        self.assertIsNone(previous_progress_cursor('not json',s))

    def test_progress_slots_stable_and_bounded(self):
        from cu40_next_parallel import plan_view,update_progress_slots
        from cu40_next_cli import native_work_view
        actions={n:{'description':'実装試験','requirements':[],'depends_on':[],'resources':[n],'effect':'observe'} for n in 'abcdef'}
        s={'goal':{'actions':actions},'goal_identity':'g','revision':1,'turn':{'pending_actions':{'a':'id-a','b':'id-b'},'completed_actions':[]},'intents':{'a':{'id':'id-a','state':'AI_REQUIRED'},'b':{'id':'id-b','state':'IN_FLIGHT'}},'observations':{}}
        p={'ready_actions':[],'missing_requirements':[]}
        update_progress_slots({},s)
        first=plan_view(s,p,[],[],4,live_dispatches={'id-b'})
        self.assertEqual(first['progress_lines'],['⬜ A：実装試験 — 未着手','🛠️ B：実装試験 — 実行中'])
        self.assertEqual(plan_view(s,p,[],[],4)['progress'][1]['state'],'WAITING')
        s['revision']=2;s['intents']['a']['state']='OBSERVED';s['observations']['a']={'kind':'OBSERVED','id':'id-a'}
        s['turn']['completed_actions']=['a'];s['turn']['pending_actions'].pop('a')
        update_progress_slots(s,s)
        self.assertEqual(plan_view(s,p,[],[],4)['progress'][0]['state'],'COMPLETE')
        for n in 'cdef':
            s['intents'][n]={'id':'id-'+n,'state':'AI_REQUIRED'};s['turn']['pending_actions'][n]='id-'+n
        update_progress_slots(s,s)
        out=plan_view(s,p,[],[],4)
        self.assertEqual(len(out['progress']),3)
        self.assertEqual(len(out['overflow_progress']),2)
        self.assertEqual(next(x for x in out['progress'] if x['action']=='b')['slot'],'B')
        self.assertNotIn('a',[x['action'] for x in out['progress']])
        packet={'schema_version':'cu40-next.status.v1','snapshot_revision':2,'goal_identity':'g','phase':'ACTIVE','parallel_plan':out}
        self.assertEqual(native_work_view(packet)['native_work']['progress_lines'],out['progress_lines'])

    """Focused candidate CI regression; not a live Host or formal acceptance."""

    def test_external_progress_does_not_certify_local_live_or_claim(self):
        from cu40_next_parallel import plan_view
        a={'description':'実装作業','requirements':[],'depends_on':[],'resources':['r'],'effect':'observe'}
        s={'goal':{'actions':{'a':a}},'goal_identity':'g','revision':3,
           'turn':{'pending_actions':{'a':'id-a'},'completed_actions':[]},
           'intents':{'a':{'id':'id-a','state':'IN_FLIGHT'}},'observations':{}}
        p={'ready_actions':[],'missing_requirements':[]}
        out=plan_view(s,p,[],[],4,live_dispatches={'id-a'},isolated=True)
        ev=out['external_evaluation']
        self.assertEqual(out['progress'][0]['state'],'RUNNING')
        self.assertEqual(ev['rows'][0]['verdict'],'UNKNOWN')
        self.assertEqual(ev['implementation_overlap']['verdict'],'UNKNOWN')
        self.assertEqual(ev['refill_verdict'],'UNKNOWN')
        s['turn']['pending_actions']['a']='different'
        self.assertEqual(plan_view(s,p,[],[],4,isolated=True)['external_evaluation']['rows'][0]['verdict'],'MISMATCH')


    def test_host_readback_evaluation_changes_without_state_or_line_change(self):
        from datetime import datetime,timezone,timedelta
        from cu40_next_parallel import plan_view,evaluate_progress
        from cu40_next_cli import native_work_view,previous_progress_cursor
        from cu40_next_runtime import digest
        from copy import deepcopy
        a={'description':'原本確認','requirements':[],'depends_on':[],'resources':['r'],'effect':'observe'}
        rid='req_'+'a'*24;now=datetime.now(timezone.utc)
        i={'id':'id-a','state':'AI_REQUIRED','payload_digest':digest(a),'host_stage':'RUN_ACTIVE',
           'prepared_host':{'request_id':rid},'host_progress':{'request_id':rid,'stage':'RUN_ACTIVE','run_id':1}}
        s={'goal':{'actions':{'a':a}},'goal_identity':'g','revision':1,
           'turn':{'pending_actions':{'a':'id-a'},'completed_actions':[]},'intents':{'a':i},'observations':{}}
        p={'ready_actions':[],'missing_requirements':[]}
        def status():
            return {'schema_version':'cu40-next.status.v1','snapshot_revision':s['revision'],'goal_identity':'g','phase':'ACTIVE','parallel_plan':plan_view(s,p,[],[],4,isolated=True)}
        before=status();self.assertEqual(before['parallel_plan']['external_evaluation']['rows'][0]['verdict'],'UNKNOWN')
        i['host_progress_observation']={'goal_identity':'g','operation_id':'id-a','action_digest':digest(a),
            'progress_digest':digest(i['host_progress']),'observed_at':now.isoformat()}
        s['revision']=2;after=status()
        self.assertEqual(after['parallel_plan']['progress_lines'],before['parallel_plan']['progress_lines'])
        row=after['parallel_plan']['external_evaluation']['rows'][0]
        self.assertEqual(row['verdict'],'VERIFIED');self.assertEqual(row['execution_verdict'],'UNKNOWN')
        self.assertEqual(row['dispatch_verdict'],'VERIFIED_RUN_OBSERVED')
        self.assertEqual(row['remote_host_liveness'],'UNKNOWN')
        cursor=native_work_view(before)['native_work']['progress_cursor']
        previous=previous_progress_cursor(json.dumps(cursor),s)
        view=native_work_view(after,previous)['native_work']
        self.assertEqual(view['progress_updates'],[])
        self.assertEqual(view['evaluated_progress_updates'],[row])
        self.assertEqual(native_work_view(after,after)['native_work']['evaluated_progress_updates'],[])
        i['host_progress_observation']['observed_at']=(now-timedelta(seconds=61)).isoformat()
        self.assertEqual(status()['parallel_plan']['external_evaluation']['rows'][0]['verdict'],'UNKNOWN')
        i['host_progress_observation']['operation_id']='other'
        self.assertEqual(status()['parallel_plan']['external_evaluation']['rows'][0]['verdict'],'MISMATCH')

    def test_native_progress_start_requires_verified_dispatch(self):
        from cu40_next_cli import native_work_view,previous_progress_cursor
        from copy import deepcopy
        plain={'slot':'A','action':'a','operation_id':'next-a','state':'WAITING',
               'line':'⏳ A：実作業 — 結果待ち'}
        row={**plain,'verdict':'UNKNOWN','dispatch_verdict':'UNKNOWN','terminal_notification':False}
        status={'schema_version':'cu40-next.status.v1','snapshot_revision':1,'goal_identity':'g','phase':'ACTIVE',
                'parallel_plan':{'progress':[plain],'external_evaluation':{'rows':[row]}}}
        before=native_work_view(status)['native_work']
        self.assertEqual(before['dispatch_start_events'],[])
        verified=deepcopy(status);verified['snapshot_revision']=2
        observed=verified['parallel_plan']['external_evaluation']['rows'][0]
        observed.update(verdict='VERIFIED',dispatch_verdict='VERIFIED_RUN_OBSERVED',
                        locator='https://github.com/G-ACE-inc/server-core/actions/runs/123')
        prev=previous_progress_cursor(json.dumps(before['progress_cursor']),{'goal_identity':'g','revision':2})
        first=native_work_view(verified,prev)['native_work']
        self.assertEqual(first['progress_update_lines'],['▶️ A：実作業 — 開始（実投入確認）'])
        self.assertEqual(first['dispatch_start_events'][0]['operation_id'],'next-a')
        recovered=previous_progress_cursor(json.dumps(first['progress_cursor']),{'goal_identity':'g','revision':2})
        self.assertEqual(native_work_view(verified,recovered)['native_work']['dispatch_start_events'],[])
        successor=deepcopy(verified);successor['snapshot_revision']=3
        p=successor['parallel_plan'];p['progress'][0].update(action='b',operation_id='next-b')
        old={**observed,'state':'COMPLETE','terminal_notification':True}
        p['external_evaluation']['rows']=[old,{**observed,'action':'b','operation_id':'next-b'}]
        p['progress_terminal']=[{**plain,'state':'COMPLETE','revision':3,'line':'✅ A：実作業 — 完了'}]
        view=native_work_view(successor,recovered)['native_work']
        self.assertEqual(view['progress_update_lines'][:2],['✅ A：実作業 — 完了','▶️ A：実作業 — 次作業開始（実投入確認）'])
        self.assertEqual(view['dispatch_start_events'][0]['operation_id'],'next-b')

    def test_terminal_result_evaluation_never_substitutes_for_work_receipt(self):
        from datetime import datetime,timezone
        from cu40_next_parallel import plan_view
        from cu40_next_runtime import digest,verified_failure
        a={'description':'実装試験','requirements':[],'depends_on':[],'resources':['r'],'effect':'observe','work_kind':'TEST_TOOL'}
        i={'id':'id-a','state':'OBSERVED','payload_digest':digest(a)}
        o={'kind':'OBSERVED','id':'id-a','revision':'b'*40,'observed_at':datetime.now(timezone.utc).isoformat(),
           'evidence':'isolated-sha256:'+'a'*64}
        s={'goal':{'actions':{'a':a}},'goal_identity':'g','revision':1,
           'turn':{'pending_actions':{},'completed_actions':['a']},'intents':{'a':i},'observations':{'a':o},'progress_slots':{'A':'a'}}
        p={'ready_actions':[],'missing_requirements':[]}
        def row(isolated=True):return plan_view(s,p,[],[],4,isolated=isolated)['external_evaluation']['rows'][0]
        self.assertEqual(row()['verdict'],'VERIFIED');self.assertEqual(row()['execution_verdict'],'UNKNOWN')
        self.assertEqual(row(False)['verdict'],'UNKNOWN')
        o['evidence']='https://github.com/G-ACE-inc/server-core/commit/'+'b'*40
        self.assertEqual(row()['verdict'],'UNKNOWN')
        i['state']='FAILED';s['turn']['completed_actions']=[]
        failure=verified_failure(a,i,'isolated-sha256:'+'d'*64,'b'*40,'fixture failure',category='INPUT_REJECTED')
        o.update(kind='FAILED',evidence=failure.evidence,revision=failure.revision,detail=failure.detail,failure_binding=failure.failure_binding)
        self.assertEqual(row()['verdict'],'VERIFIED');self.assertEqual(row()['execution_verdict'],'UNKNOWN')
        o['failure_binding']['operation_id']='other'
        self.assertEqual(row()['verdict'],'MISMATCH')

    def test_legacy_five_slots_preserve_operation_ids_and_drain(self):
        from cu40_next_parallel import plan_view,update_progress_slots
        actions={n:{'description':'実装作業','requirements':[],'depends_on':[],'resources':[n],'effect':'observe'} for n in 'abcdef'}
        s={'goal':{'actions':actions},'goal_identity':'g','revision':1,
           'turn':{'pending_actions':{n:'id-'+n for n in 'abcde'},'completed_actions':[]},
           'intents':{n:{'id':'id-'+n,'state':'AI_REQUIRED'} for n in 'abcde'},
           'observations':{},'progress_slots':dict(zip('ABCDE','abcde'))}
        p={'ready_actions':['f'],'missing_requirements':[]}
        out=plan_view(s,p,[],[],4,isolated=True)
        self.assertEqual(len(out['selected_actions']),3)
        self.assertEqual([x['operation_id'] for x in out['legacy_progress']],['id-d','id-e'])
        self.assertEqual(out['reserved_actions'],list('abcde'))
        self.assertEqual(out['mechanical_worker_limit'],4)
        from copy import deepcopy
        previous=deepcopy(s)
        s['revision']=2;s['turn']['pending_actions'].pop('e')
        s['turn']['completed_actions'].append('e')
        s['intents']['e']['state']='OBSERVED';s['observations']['e']={'kind':'OBSERVED','id':'id-e'}
        update_progress_slots(previous,s)
        out=plan_view(s,p,[],[],4,isolated=True)
        self.assertEqual([x['operation_id'] for x in out['legacy_progress']],['id-d'])
        self.assertEqual(s['progress_terminal']['E']['operation_id'],'id-e')
        self.assertEqual(next(x for x in out['external_evaluation']['rows'] if x['operation_id']=='id-e')['verdict'],'UNKNOWN')

    def test_original_comparison_preserves_unavailable_trial_pairs(self):
        from cu40_next_comparison import compare_original_trials
        from cu40_next_runtime import Conflict
        import json,hashlib
        ref='https://github.com/G-ACE-inc/server-core/issues/445';rows=[];originals={}
        for i in range(4):
            for engine in ('baseline','next'):
                ident=f'{i}-{engine}';value={'pair_id':str(i),'engine':engine,'run_identity':ident,'condition':{'start_sha':'a'*40,'requirements_digest':'b'*64,'model':'same','tools_digest':'c'*64,'authority_digest':'d'*64,'load_band':'same','cost_policy_digest':'e'*64},'result':'COMPLETE','evidence_refs':[ref],'accepted_requirements':['r'],'required_requirements':['r'],'cost':0,'tool_roundtrips':10 if engine=='baseline' else 6,'master_interventions':2 if engine=='baseline' else 1,'master_commands':0,'major_regressions':0,'elapsed_seconds':100 if engine=='baseline' else 60,'active_seconds':40,'wait_seconds':20,'ai_reconnect_seconds':0,'parallel_seconds':10}
                raw=json.dumps(value).encode();rows.append({'pair_id':str(i),'engine':engine,'run_identity':ident,'ref':ref,'sha256':hashlib.sha256(raw).hexdigest()});originals[ident]=raw
        args={'inventory_reader':lambda s:rows,'original_reader':lambda r,s:originals.get(r['run_identity']),'inventory_authorizer':lambda *a:True}
        report=compare_original_trials({'owner_current':ref},**args);self.assertEqual(report['complete_equal_pairs'],4);self.assertTrue(report['minimum_candidate']);self.assertFalse(report['formal_accepted'])
        originals.pop('3-baseline');originals.pop('3-next');report=compare_original_trials({'owner_current':ref},**args);self.assertEqual(report['complete_equal_pairs'],3);self.assertEqual(report['total_pairs'],4);self.assertEqual(len(report['missing_originals']),2);self.assertFalse(report['minimum_candidate']);self.assertEqual(report['pairs'][-1]['classification'],'ORIGINALS_UNAVAILABLE')
        with self.assertRaisesRegex(Conflict,'INVENTORY_UNAUTHORIZED'):compare_original_trials({'owner_current':ref},**{**args,'inventory_authorizer':lambda *a:False})

    def test_committed_multi_effect_requires_all_pinned_work_and_test_originals(self):
        from cu40_next_adapters import committed_criterion_effects,committed_criterion_evidence
        from cu40_next_runtime import Observation,digest,PRODUCT_CURRENT
        from copy import deepcopy
        from types import SimpleNamespace
        owner=PRODUCT_CURRENT;scope={'current':owner,'intent':'multi'};key='r'
        req={'status':'MISSING','description':'two genuine work effects'}
        ci=[dict(workflow_path='.github/workflows/server-core-guard.yml',event='push',required_jobs=['guard','second'])]
        def check(job,name):return dict(workflow_path=ci[0]['workflow_path'],event='push',job=job,
            step='test',test_path='scripts/test.py',test_blob='c'*40,workflow_blob='d'*40,test_name=name)
        def effect(name,**base):return dict(action=name,**base,work_paths=['scripts/'+name+'.py'],
            required_ci=deepcopy(ci),tests=[check('guard','test_'+name),check('second','test_'+name+'_second')])
        effects=[effect('first',base_revision='a'*40),effect('second',base_from='first')]
        c=dict(owner_current=owner,intent='multi',requirement_id=key,effects=effects)
        s=dict(owner_current=owner,goal_identity='f'*64,goal={'scope':scope,'requirements':{key:req},'actions':{}},
            mapping_history=[],intents={},candidates={},observations={},turn={'completed_actions':['first','second']})
        for n,e in enumerate(effects):
            name=e['action'];rev=('b' if n==0 else 'e')*40
            action=dict(requirements=[key],effect='mutate',source_revision=('a' if n==0 else 'b')*40,
                verification_route='native_effect_readback',work_paths=e['work_paths'],required_ci=ci,depends_on=[] if n==0 else ['first'])
            s['goal']['actions'][name]=action;s['intents'][name]={'id':'next-'+name}
            s['candidates'][name]=dict(operation_id='next-'+name,action_digest=digest(action),goal_identity=s['goal_identity'],
                result={'source_revision':rev,'required_ci':[{**ci[0],'run_id':100+n,'run_attempt':1}]})
            s['observations'][name]={'kind':'OBSERVED','revision':rev}
        self.assertEqual(committed_criterion_effects(c,s),effects)
        calls=[];bad=set()
        def verify(action,intent,result):
            calls.append(intent['id']);return Observation('OBSERVED','https://github.com/example/repo',result['source_revision'])
        def read(path,run):
            run_id=int(path.split('/runs/')[1].split('/')[0]);n=run_id-100;rev=('b' if n==0 else 'e')*40
            return {'total_count':2,'jobs':[dict(name=job,id=run_id*10+i,head_sha=rev,run_id=run_id,run_attempt=1,
                status='completed',conclusion='success',steps=[dict(name='test',conclusion='success')]) for i,job in enumerate(('guard','second'))]}
        def runner(deadline):
            def run(argv,**kw):
                jid=int(argv[2].split('/jobs/')[1].split('/')[0]);name='first' if jid//10==100 else 'second'
                name='test_'+name+('_second' if jid%10 else '')
                return SimpleNamespace(stdout=name+' (scripts.test.Tests.'+name+') ... '+('FAIL' if jid in bad else 'ok'))
            return run
        routes={'source_blob_read':SimpleNamespace(run=lambda a,i:Observation('OBSERVED','url',a['source_revision']))}
        # A missing test must never turn a failure into acceptance; the
        # independent source reader returns no usable pinned fallback.
        def api(path,run):
            return {} if '/git/blobs/' in path else read(path,run)
        got=committed_criterion_evidence(c,s,verify,routes,api,runner)
        self.assertEqual(got.kind,'OBSERVED');self.assertEqual(calls,['next-first','next-second'])
        bad.add(1011)
        self.assertEqual(committed_criterion_evidence(c,s,verify,routes,api,runner).kind,'UNKNOWN')
        for changed in ('missing','duplicate','dependency','pin','extra'):
            cc=deepcopy(c);ss=deepcopy(s)
            if changed=='missing':cc['effects'].pop()
            elif changed=='duplicate':cc['effects'][1]['tests'].append(cc['effects'][1]['tests'][0])
            elif changed=='dependency':ss['goal']['actions']['second']['depends_on']=[]
            elif changed=='pin':ss['goal']['actions']['second']['source_revision']='9'*40
            else:ss['goal']['actions']['extra']={**ss['goal']['actions']['first']}
            self.assertIsNone(committed_criterion_effects(cc,ss),changed)

    def test_equal_unknown_comparison_conditions_never_count_as_measured(self):
        from cu40_next_comparison import compare, COUNTS, TIMES
        from copy import deepcopy
        ref='https://github.com/G-ACE-inc/server-core/issues/445'
        condition=dict(start_sha='a'*40,requirements_digest='b'*64,model='model-fixed',tools_digest='c'*64,
                       authority_digest='d'*64,load_band='load-fixed',cost_policy_digest='e'*64)
        trials=[]
        for n in range(3):
            for engine in ('baseline','next'):
                trials.append(dict(pair_id=str(n),engine=engine,run_identity=str(n)+engine,
                    condition=deepcopy(condition),result='COMPLETE',evidence_refs=[ref],
                    accepted_requirements=['r'],required_requirements=['r'],cost=0,
                    **{k:0 for k in COUNTS},**{k:10 if engine=='baseline' else 5 for k in TIMES}))
        self.assertEqual(compare(trials)['complete_equal_pairs'],3)
        for field in ('model','load_band'):
            for unknown in ('UNKNOWN',' unknown ','NOT_MEASURED','UNVERIFIED','MISSING','N/A','NONE','UNAVAILABLE','TBD',' '):
                rows=deepcopy(trials)
                for row in rows:row['condition'][field]=unknown
                result=compare(rows)
                self.assertEqual(result['complete_equal_pairs'],0)
                self.assertEqual(result['total_pairs'],3)
                self.assertFalse(result['minimum_candidate'])
                self.assertFalse(result['quality_and_cost_candidate'])
                self.assertFalse(any(result['targets'].values()))
                self.assertEqual({r['classification'] for r in result['pairs']},{'CONDITIONS_UNVERIFIED'})

    def test_mixed_tool_intervals_are_scope_clock_and_resource_bound(self):
        from cu40_next_parallel import measured_work
        from cu40_next_runtime import digest
        snapshot={'goal':{'actions':{}},'intents':{},'observations':{}}
        def add(n,kind,start,end,resource,clock='same',scope='ISOLATED_TOOL'):
            action={'work_kind':kind,'resources':[resource],'work_paths':[n]}
            intent={'id':'next-'+n,'payload_digest':digest(action)}
            receipt=dict(operation_id=intent['id'],action_digest=intent['payload_digest'],kind=kind,clock_id=clock,
                         started_ns=start,ended_ns=end,receipt_id=digest(n),resources=[resource],before={n:'0'*64},
                         after={n:'1'*64},scope=scope,exit_code=0)
            snapshot['goal']['actions'][n]=action;snapshot['intents'][n]=intent
            snapshot['observations'][n]=dict(kind='OBSERVED',id=intent['id'],work_execution=receipt)
        add('code','IMPLEMENTATION_TOOL',0,20,'source')
        add('test','TEST_TOOL',5,15,'test')
        add('debug','DEBUG_TOOL',10,25,'source')
        add('read','READ_TOOL',20,30,'read')
        add('other-clock','READ_TOOL',0,30,'other',clock='other')
        add('admitted','TEST_TOOL',0,30,'admitted',scope='ADMITTED_TOOL')
        m=measured_work(snapshot);i=m['all_kinds_by_scope']['ISOLATED_TOOL'];a=m['all_kinds_by_scope']['ADMITTED_TOOL']
        self.assertEqual(i,dict(observed_count=5,max_simultaneous=2,overlap_seconds=10e-9,mixed_kind_overlap_seconds=10e-9,conflicting_overlap_seconds=10e-9))
        self.assertEqual(a['overlap_seconds'],0);self.assertEqual(a['max_simultaneous'],1)
        self.assertEqual(m['by_kind']['IMPLEMENTATION_TOOL']['overlap_seconds'],0)
        snapshot['observations']['test']['work_execution']['receipt_id']=snapshot['observations']['code']['work_execution']['receipt_id']
        self.assertEqual(measured_work(snapshot)['all_kinds_by_scope']['ISOLATED_TOOL']['observed_count'],3)

    def test_protected_projection_floor_cannot_be_lowered_by_cas(self):
        import tempfile
        from cu40_next_protected_store import ProtectedStore,local_host_identity
        from cu40_next_runtime import Conflict,digest
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp);st=root.stat()
            owner='https://github.com/G-ACE-inc/server-core/issues/445'
            binding=dict(owner_current=owner,project_item_id='fixture',mutation_owner='GPT_CHAT',change_unit='CU445',root=tmp,
                root_device=st.st_dev,root_inode=st.st_ino,host_identity=local_host_identity(),namespace='a'*64,writer_epoch=1,authority_evidence=owner)
            store=ProtectedStore(owner,lambda _:binding)
            initial=dict(snapshot_schema='cu40-next.snapshot.v2',owner_current=owner,phase='ACTIVE',goal_identity='b'*64,
                goal_digest='c'*64,revision=0,revision_lineage=[],projection_release_floor=0)
            store.cas(-1,initial)
            paused={**initial,'phase':'MASTER_PAUSED','revision':1,'revision_lineage':[{'revision':0,'sha256':digest(initial)}]}
            store.cas(0,paused)
            resumed={**paused,'phase':'ACTIVE','revision':2,'projection_release_floor':2,'revision_lineage':[*paused['revision_lineage'],{'revision':1,'sha256':digest(paused)}]}
            with self.assertRaisesRegex(Conflict,'PROTECTED_PROJECTION_RELEASE_FLOOR_INVALID'):
                store.cas(1,{**resumed,'projection_release_floor':0})
            store.cas(1,resumed)
            next_state={**resumed,'revision':3,'revision_lineage':[*resumed['revision_lineage'],{'revision':2,'sha256':digest(resumed)}]}
            with self.assertRaisesRegex(Conflict,'PROTECTED_PROJECTION_RELEASE_FLOOR_INVALID'):
                store.cas(2,{**next_state,'projection_release_floor':0})
            self.assertEqual(store.load(),resumed)

    def test_protected_advance_projects_accepted_dependency_before_successor(self):
        """Actual protected CAS, independent evaluation, lost projection, same-ID recovery."""
        import tempfile, hashlib
        from cu40_next_runtime import Runtime,Route,Observation,digest
        from cu40_next_protected_store import ProtectedStore,local_host_identity
        from cu40_next_current import read_projection
        from scripts.github_project_chat_turn_gate import plan_goal_actions,evaluate
        owner='https://github.com/G-ACE-inc/server-core/issues/445';rev='2fdf07d65a6dbe73b6b7e12b00e4f93f753e6f60'
        scope={'current':owner,'intent':'protected dependency release fixture'}
        def action(name,deps,route=None):
            return dict(requirements=['r'],depends_on=deps,resources=[name],owner_current=owner,
                intent=scope['intent'],effect='observe',runtime_route=route,source_revision=rev,verification_route='candidate-test')
        actions={'first':action('first',[]),'next':action('next',['first'],'read'),'other':action('other',[],'other')}
        goal=dict(scope=scope,objective=scope['intent'],requirements={'r':{'status':'MISSING','description':'fixture only'}},actions=actions)
        turn=dict(scope=scope,phase='START',profile='GPT_CHAT',manifest_verified=True,rule_plane_read=True,current_verified=True,
            purpose_verified=True,cu_verified=True,purpose_cu_aligned=True,source_evidence=owner,mutation_scope='read_only',
            remaining_actions=list(actions),independent_actions=[],completed_actions=[])
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp);st=root.stat()
            binding=dict(owner_current=owner,project_item_id='fixture',mutation_owner='GPT_CHAT',change_unit='CU445',root=tmp,
                root_device=st.st_dev,root_inode=st.st_ino,host_identity=local_host_identity(),namespace='a'*64,writer_epoch=1,authority_evidence=owner)
            store=ProtectedStore(owner,lambda _:binding)
            current={'body':'fixture'};lost=[False];effects=[];verified=[]
            def read_current(_):
                body=current['body']
                return dict(issue_url=owner,item_id='fixture',current_body=body,current_body_sha256=hashlib.sha256(body.encode()).hexdigest())
            def write_current(_,item,expected,body):
                assert item=='fixture' and expected==hashlib.sha256(current['body'].encode()).hexdigest()
                if lost[0]:raise OSError('fixture lost projection')
                current['body']=body
            def project():
                return store.reconcile_current(read_current,write_current,lambda *a:True)
            def verify(a,i,c):
                verified.append(i['id']);lost[0]=True
                return Observation('OBSERVED',owner,rev)
            def dependent(a,i):
                p=read_projection(current['body']);s=store.load()
                assert p is not None and p['goal_identity']==s['goal_identity']
                assert {'revision':p['revision'],'sha256':p['snapshot_sha256']} in s['revision_lineage']
                assert s['observations']['first']['kind']=='OBSERVED'
                effects.append(('next',i['id']));return Observation('OBSERVED',owner,rev)
            def other(a,i):
                effects.append(('other',i['id']));return Observation('OBSERVED',owner,rev)
            rt=Runtime(store,owner,plan_goal_actions,{'read':Route(dependent),'other':Route(other)},gate=evaluate,
                production_admission=lambda *a:True,dependency_projection=project,
                projection_continuation=lambda saved:store.active_projection_ancestor(saved,read_current(owner),lambda *a:True),
                verifiers={'candidate-test':verify},workers=1)
            s=rt.start(goal,turn);s=rt.claim_gpt(s['snapshot_revision'],'first')
            op=store.load()['intents']['first']['id']
            payload={'operation_id':op,'goal_identity':s['goal_identity'],'action_digest':digest(actions['first']),'result':{'fixture':'actual'}}
            from cu40_next_cli import main
            from cu40_next_current import host_projection
            manifest=json.loads((ROOT/'operations/cu40-next-adopted-source-manifest.json').read_text())
            def readback():
                saved=store.load();p=read_projection(current['body'])
                if p!=host_projection(saved,store.locator(saved)):raise OSError('fixture stale projection')
                return {'revision':saved['revision'],'snapshot_sha256':digest(saved),'protected_store_readback_verified':True}
            def cli(args):
                out=[]
                code=main(args,installed_runtime=rt,installed_manifest=manifest,installed_projection=project,
                          installed_readback=readback,result_sink=out.append)
                self.assertEqual(len(out),1)
                return code,out[0]
            # The local ACTIVE snapshot is not sufficient before its first
            # publication. Status must not advertise an executable packet.
            before=digest(store.load())
            code,unpublished=cli(['status'])
            self.assertEqual(code,0)
            self.assertEqual(digest(store.load()),before)
            self.assertEqual(unpublished['native_work']['work'],[])
            self.assertNotEqual(unpublished['disposition'],'AI_REQUIRED')
            self.assertNotEqual(unpublished['disposition'],'READY')
            project()
            code,published=cli(['status'])
            self.assertEqual(code,0)
            self.assertTrue(any(p['action']=='first' for p in published['native_work']['work']))
            input_path=root/'candidate.json'
            input_path.write_text(json.dumps({'first':payload}))
            code,returned=cli(['--input',str(input_path),'submit-current'])
            self.assertEqual(code,0)
            self.assertFalse(returned['current_projection']['readback_verified'])
            # Continue via actual installed native caller during the outage.
            from cu40_next_installed import InstalledRuntime
            installed=object.__new__(InstalledRuntime)
            installed.runtime=rt;installed.manifest=manifest;installed.owner=owner
            installed._project=project;installed._read_current_snapshot=readback
            for _ in range(3):
                returned=installed.native_consumer_exchange(goal_identity=s['goal_identity'])
                self.assertEqual(returned['exit_code'],0)
                self.assertFalse(returned['result']['current_projection']['readback_verified'])
            saved=store.load()
            self.assertEqual(saved['observations']['first']['id'],op)
            self.assertEqual(verified,[op]);self.assertNotIn('next',saved['intents'])
            self.assertEqual([a for a,i in effects],['other'])
            before=digest(saved)
            code,status=cli(['status'])
            self.assertEqual(code,0);self.assertEqual(digest(store.load()),before)
            self.assertFalse(any(p['action']=='next' for p in status['native_work']['work']))
            lost[0]=False
            for _ in range(3):
                code,status=cli(['resume-existing'])
                self.assertEqual(code,0)
                if store.load()['observations'].get('next',{}).get('kind')=='OBSERVED':break
            saved=store.load()
            self.assertEqual(verified,[op]);self.assertEqual(saved['observations']['first']['id'],op)
            self.assertEqual([a for a,i in effects],['other','next'])
            self.assertEqual(saved['observations']['next']['id'],effects[-1][1])
            self.assertFalse(saved['turn']['pending_actions'])
            print('ACTUAL_PROTECTED_DEPENDENCY_PROJECTION_TEST_ONLY',op,flush=True)

    def test_gpt_submit_runs_next_actual_runtime_operation(self):
        import tempfile, threading, time
        from types import SimpleNamespace
        from cu40_next_runtime import Runtime, Route, Observation
        from cu40_next_isolated_store import IsolatedStore
        from cu40_next_cli import execute_operation
        from scripts.github_project_chat_turn_gate import plan_goal_actions,evaluate
        owner='https://github.com/G-ACE-inc/server-core/issues/445'
        rev='2fdf07d65a6dbe73b6b7e12b00e4f93f753e6f60'
        scope={'current':owner,'intent':'candidate-only native regression'}
        def action(name,deps,route=None):
            return dict(requirements=['r'],depends_on=deps,resources=[name],owner_current=owner,intent=scope['intent'],effect='observe',runtime_route=route,source_revision=rev,verification_route='candidate-test')
        actions={'gpt':action('gpt',[]),'next':action('next',['gpt'],'read')}
        goal=dict(scope=scope,objective='Verify candidate native chain',requirements={'r':{'status':'MISSING','description':'CI only'}},actions=actions)
        turn=dict(scope=scope,phase='START',profile='GPT_CHAT',manifest_verified=True,rule_plane_read=True,current_verified=True,purpose_verified=True,cu_verified=True,purpose_cu_aligned=True,source_evidence=owner,mutation_scope='read_only',remaining_actions=list(actions),independent_actions=[],completed_actions=[])
        with tempfile.TemporaryDirectory() as tmp:
            path=pathlib.Path(tmp);(path/'.cu40-next-test-only').write_text('TEST ONLY\n');store=IsolatedStore(path);effects=[]
            started=threading.Event();release=threading.Event();finished=threading.Event()
            def read(a,i):
                effects.append(i['id']);started.set()
                if not release.wait(5):raise RuntimeError('test worker release missing')
                finished.set();return Observation('OBSERVED',owner,rev)
            rt=Runtime(store,owner,plan_goal_actions,{'read':Route(read)},gate=evaluate,verifiers={'candidate-test':lambda a,i,c:Observation('OBSERVED',owner,rev)})
            state=rt.start(goal,turn);state=execute_operation(rt,SimpleNamespace(operation='advance',expected_revision=state['snapshot_revision']),{})
            packet=state['native_work']['work'][0];self.assertEqual(packet['stage'],'EXECUTE_MAPPED_WORK');self.assertIsNotNone(packet['operation_id']);self.assertEqual(effects,[])
            # Candidate submission is not acceptance, and the CLI must execute
            # the newly unlocked dependent operation within the same call.
            payload={**packet['candidate_identity'],'result':{'fixture':'candidate CI'}};f=path/'candidate.json';f.write_text(json.dumps(payload))
            try:
                state=execute_operation(rt,SimpleNamespace(operation='submit',expected_revision=state['snapshot_revision'],action='gpt',input=str(f)),{})
                self.assertTrue(started.wait(2),'dependent effect was not actually dispatched')
                snap=store.load();self.assertEqual(snap['observations']['gpt']['id'],packet['operation_id'])
                next_id=snap['intents']['next']['id'];self.assertEqual(effects,[next_id]);self.assertFalse(finished.is_set())
                self.assertIn(next_id,[op['operation_id'] for op in state['execution_contract']['continuing_operations']])
                self.assertEqual(state['execution_contract']['next_operation'],'status_then_advance')
                self.assertFalse(state['native_work']['completion_is_verified'])
            finally:
                release.set()
                # Only the test waits for its deliberately gated worker; the
                # consumer must receive the early event and keep the exact ID.
                finished.wait(2);limit=time.monotonic()+3
                while store.load()['intents'].get('next',{}).get('state') not in ('OBSERVED','FAILED') and time.monotonic()<limit:time.sleep(.02)
            snap=store.load();self.assertEqual(snap['observations']['next']['id'],next_id);self.assertEqual(snap['observations']['next']['kind'],'OBSERVED');self.assertEqual(effects,[next_id])
            state=execute_operation(rt,SimpleNamespace(operation='advance',expected_revision=snap['revision']),{})
            self.assertEqual(effects,[next_id]);self.assertEqual(store.load()['observations']['next']['id'],next_id)
    def test_new_gpt_work_returned_before_unrelated_worker_finishes(self):
        import tempfile, threading, time
        from cu40_next_runtime import Runtime, Route, Observation
        from cu40_next_isolated_store import IsolatedStore
        from scripts.github_project_chat_turn_gate import plan_goal_actions,evaluate
        owner='https://github.com/G-ACE-inc/server-core/issues/445';rev='2fdf07d65a6dbe73b6b7e12b00e4f93f753e6f60';scope={'current':owner,'intent':'candidate rolling delivery regression'}
        def action(name,deps,route=None):
            return dict(requirements=['r'],depends_on=deps,resources=[name],owner_current=owner,intent=scope['intent'],effect='observe',runtime_route=route,source_revision=rev,verification_route='candidate-test')
        actions={'slow':action('slow',[],'slow'),'fast':action('fast',[],'fast'),'deliver':action('deliver',['fast'])}
        goal=dict(scope=scope,objective='Return next GPT work while independent worker continues',requirements={'r':{'status':'MISSING','description':'candidate regression only'}},actions=actions)
        turn=dict(scope=scope,phase='START',profile='GPT_CHAT',manifest_verified=True,rule_plane_read=True,current_verified=True,purpose_verified=True,cu_verified=True,purpose_cu_aligned=True,source_evidence=owner,mutation_scope='read_only',remaining_actions=list(actions),independent_actions=[],completed_actions=[])
        with tempfile.TemporaryDirectory() as tmp:
            path=pathlib.Path(tmp);(path/'.cu40-next-test-only').write_text('TEST ONLY\n');store=IsolatedStore(path)
            running=threading.Event();release=threading.Event();finished=threading.Event()
            def slow(a,i):
                running.set();release.wait(5);finished.set();return Observation('OBSERVED',owner,rev)
            def fast(a,i):
                if not running.wait(2):raise RuntimeError('slow worker did not start')
                return Observation('OBSERVED',owner,rev)
            rt=Runtime(store,owner,plan_goal_actions,{'slow':Route(slow),'fast':Route(fast)},gate=evaluate,workers=2,budget_seconds=1.5)
            state=rt.start(goal,turn)
            try:
                state=rt.advance(state['snapshot_revision'])
                self.assertFalse(state['execution_contract']['deadline_reached'])
                packet=next(p for p in state['next_packet'] if p['action']=='deliver')
                self.assertTrue(packet['operation_id']);self.assertFalse(packet['claim_required']);self.assertFalse(finished.is_set())
                self.assertEqual(state['execution_contract']['next_operation'],'execute_claimed_gpt_and_reconcile_original_ids')
                self.assertEqual(store.load()['intents']['slow']['id'],state['execution_contract']['continuing_operations'][0]['operation_id'])
            finally:
                release.set();limit=time.monotonic()+3
                while store.load()['intents'].get('slow',{}).get('state') not in ('OBSERVED','FAILED') and time.monotonic()<limit:time.sleep(.02)

    def test_independent_native_cli_processes_deliver_and_submit(self):
        import tempfile, time
        from cu40_next_runtime import Runtime, Route, Observation
        from cu40_next_isolated_store import IsolatedStore
        from scripts.github_project_chat_turn_gate import plan_goal_actions,evaluate
        owner='https://github.com/G-ACE-inc/server-core/issues/445';rev='2fdf07d65a6dbe73b6b7e12b00e4f93f753e6f60';scope={'current':owner,'intent':'candidate CLI independent process regression'}
        def action(name,deps,route=None):
            return dict(requirements=['r'],depends_on=deps,resources=[name],owner_current=owner,intent=scope['intent'],effect='observe',runtime_route=route,source_revision=rev,verification_route='candidate-test')
        actions={'a-slow':action('a-slow',[],'slow'),'b-fast':action('b-fast',[],'fast'),'c-deliver':action('c-deliver',['b-fast']),'d-next':action('d-next',['c-deliver'],'fast')}
        # Both initial branches unblock work. The adopted Planner prioritizes
        # downstream dependencies and then inventory order, not action names.
        actions['e-slow-next']=action('e-slow-next',['a-slow'],'fast')
        goal=dict(scope=scope,objective='Deliver and submit fast work through real separate CLI processes',requirements={'r':{'status':'MISSING','description':'candidate process regression only'}},actions=actions)
        turn=dict(scope=scope,phase='START',profile='GPT_CHAT',manifest_verified=True,rule_plane_read=True,current_verified=True,purpose_verified=True,cu_verified=True,purpose_cu_aligned=True,source_evidence=owner,mutation_scope='read_only',remaining_actions=list(actions),independent_actions=[],completed_actions=[])
        source_root=ROOT if (ROOT/'operations/cu40-next-adopted-source-manifest.json').is_file() else HERE
        manifest=source_root/'operations/cu40-next-adopted-source-manifest.json' if source_root==ROOT else HERE/'adopted-source-manifest.json'
        source_root=pathlib.Path(os.environ.get('CU445_TEST_ADOPTED_ROOT',str(source_root))).resolve()
        child="""import sys,time,pathlib
sys.path[:0]=[sys.argv[1],sys.argv[2]]
from cu40_next_runtime import Runtime,Route,Observation
from cu40_next_isolated_store import IsolatedStore
from cu40_next_cli import main
from scripts.github_project_chat_turn_gate import plan_goal_actions,evaluate
root=pathlib.Path(sys.argv[3]);owner=sys.argv[4];rev=sys.argv[5]
def slow(a,i):
    (root/'slow-id').write_text(i['id'])
    deadline=time.monotonic()+10
    while not (root/'release').exists() and time.monotonic()<deadline:time.sleep(.02)
    if not (root/'release').exists():raise RuntimeError('test slow release missing')
    (root/'slow-done').write_text(i['id'])
    return Observation('OBSERVED',owner,rev)
def fast(a,i):
    (root/('effect-'+i['action'])).write_text(i['id'])
    return Observation('OBSERVED',owner,rev)
r=Runtime(IsolatedStore(root),owner,plan_goal_actions,{'slow':Route(slow),'fast':Route(fast)},gate=evaluate,verifiers={'candidate-test':lambda a,i,c:Observation('OBSERVED',owner,rev)},workers=4,budget_seconds=12)
raise SystemExit(main(sys.argv[6:],isolated_runtime=r))
"""
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp);(root/'.cu40-next-test-only').write_text('TEST ONLY\n');store=IsolatedStore(root)
            rt=Runtime(store,owner,plan_goal_actions,{'slow':Route(lambda *a:Observation('OBSERVED',owner,rev)),'fast':Route(lambda *a:Observation('OBSERVED',owner,rev))},gate=evaluate)
            state=rt.start(goal,turn)
            base=[sys.executable,'-B','-c',child,str(HERE),str(source_root),str(root),owner,rev,'--isolated-dir',str(root),'--source-root',str(source_root),'--manifest',str(manifest)]
            def advance_args(revision):return ['--expected-revision',str(revision),'--max-operations','1','advance']
            slow=subprocess.Popen(base+advance_args(state['snapshot_revision']),stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            try:
                deadline=time.monotonic()+4
                while not (root/'slow-id').exists() and slow.poll() is None and time.monotonic()<deadline:time.sleep(.02)
                if not (root/'slow-id').exists() and slow.poll() is not None:
                    out,err=slow.communicate();self.fail('slow CLI exited before worker: '+out.decode(errors='replace')[:1500]+err.decode(errors='replace')[:1500])
                self.assertTrue((root/'slow-id').exists(),'slow CLI never started its real worker')
                slow_id=(root/'slow-id').read_text()
                fresh=store.load()['revision']
                fast=subprocess.run(base+advance_args(fresh),capture_output=True,timeout=4,check=True)
                returned=json.loads(fast.stdout)
                packet=next(w for w in returned['native_work']['work'] if w['action']=='c-deliver')
                self.assertEqual(packet['stage'],'EXECUTE_MAPPED_WORK');self.assertIsNone(slow.poll());self.assertFalse((root/'slow-done').exists())
                payload={**packet['candidate_identity'],'result':{'fixture':'real subprocess CLI regression'}};f=root/'candidate.json';f.write_text(json.dumps({'c-deliver':payload}))
                self.assertEqual(packet['concurrent_submit_cli_args'],['submit-current'])
                done=subprocess.run(base+['--input',str(f),'submit-current'],capture_output=True,timeout=4,check=True)
                snap=store.load();self.assertEqual(snap['observations']['c-deliver']['id'],packet['operation_id']);self.assertEqual((root/'effect-d-next').read_text(),snap['observations']['d-next']['id']);self.assertFalse(json.loads(done.stdout)['verified_complete']);self.assertIsNone(slow.poll())
                self.assertEqual(snap['intents']['a-slow']['id'],slow_id)
            finally:
                (root/'release').touch();stdout,stderr=slow.communicate(timeout=6)
            self.assertEqual(slow.returncode,0,stderr.decode(errors='replace'))
            self.assertEqual(store.load()['observations']['a-slow']['id'],slow_id)

    def test_submitted_pending_does_not_starve_independent_gpt_refill(self):
        import tempfile
        from cu40_next_runtime import Runtime
        from cu40_next_isolated_store import IsolatedStore
        from scripts.github_project_chat_turn_gate import plan_goal_actions,evaluate
        owner='https://github.com/G-ACE-inc/server-core/issues/445';rev='2fdf07d65a6dbe73b6b7e12b00e4f93f753e6f60';scope={'current':owner,'intent':'candidate pending refill regression'}
        def action(resource):
            return dict(requirements=['r'],depends_on=[],resources=[resource],owner_current=owner,intent=scope['intent'],effect='observe',runtime_route=None,source_revision=rev,verification_route='candidate-test')
        actions={f'old{i}':action(f'old{i}') for i in range(5)}
        goal=dict(scope=scope,objective='Refill only active GPT slots',requirements={'r':{'status':'MISSING','description':'candidate regression only'}},actions=actions)
        turn=dict(scope=scope,phase='START',profile='GPT_CHAT',manifest_verified=True,rule_plane_read=True,current_verified=True,purpose_verified=True,cu_verified=True,purpose_cu_aligned=True,source_evidence=owner,mutation_scope='read_only',remaining_actions=list(actions),independent_actions=[],completed_actions=[])
        with tempfile.TemporaryDirectory() as tmp:
            path=pathlib.Path(tmp);(path/'.cu40-next-test-only').write_text('TEST ONLY\n');store=IsolatedStore(path)
            rt=Runtime(store,owner,plan_goal_actions,{},gate=evaluate)
            state=rt.start(goal,turn);state=rt.advance(state['snapshot_revision']);self.assertEqual(len(state['next_packet']),3)
            from cu40_next_runtime import Conflict
            fourth=next(n for n in actions if n not in store.load()['intents'])
            with self.assertRaisesRegex(Conflict,'GPT_CLAIM_CAPACITY_REACHED'):rt.claim_gpt(state['snapshot_revision'],fourth)
            self.assertEqual(state['parallel_plan']['mechanical_worker_limit'],4)
            candidates={p['action']:{**{k:p[k] for k in ('operation_id','goal_identity','action_digest')},'result':{'fixture':'pending verification'}} for p in state['next_packet']}
            state=rt.submit_batch(state['snapshot_revision'],candidates)
            original=store.load()['intents'];extra={f'new{i}':action(f'new{i}') for i in range(6)};extra['conflict']=action('old0')
            state=rt.replan(state['snapshot_revision'],add_actions=extra,retire_actions=[],reason='Independent work while prior candidates await verification',evidence=owner)
            self.assertEqual(len(state['parallel_plan']['selected_actions']),3)
            state=rt.advance(state['snapshot_revision']);snap=store.load()
            self.assertEqual(sum(i['state']=='AI_REQUIRED' for i in snap['intents'].values()),3)
            self.assertNotIn('conflict',snap['intents']);self.assertEqual(len(state['parallel_plan']['awaiting_verification_or_readback']),3)
            self.assertTrue(all(snap['intents'][n]==i and i['state']=='AWAIT_ACCEPTANCE' for n,i in original.items()))

    def test_prepared_mutation_receipt_is_observe_only_and_preserves_failure_binding(self):
        from cu40_next_host_packet import prepared_host_verifier
        from cu40_next_runtime import Route,verified_failure,digest
        rev='a'*40;action={'effect':'mutate','source_revision':'b'*40}
        packet={'request_id':'req_'+'c'*24,'request_blob':'d'*40,'request_sha256':'e'*64,'selected_command_sha256':'f'*64}
        intent={'id':'next-'+'0'*32,'payload_digest':digest(action),'prepared_host':packet}
        def observe(mapped,original):
            self.assertEqual(mapped['effect'],'observe')
            self.assertEqual(mapped['request_id'],packet['request_id'])
            self.assertEqual(original,intent)
            return verified_failure(mapped,original,'fixture',rev,'fixture failure')
        result=prepared_host_verifier(Route(observe))(action,intent,{'commit_sha':rev,'run_id':1})
        self.assertEqual(result.failure_binding,verified_failure(action,intent,'fixture',rev,'fixture failure').failure_binding)
        self.assertEqual(action['effect'],'mutate')

    def test_collected_requires_verified_original_not_receipt_only(self):
        from cu40_next_parallel import plan_view
        a={'description':'原本確認','requirements':[],'depends_on':[],'resources':['r'],'effect':'observe'}
        s={'goal':{'actions':{'a':a}},'goal_identity':'g','revision':1,'turn':{'pending_actions':{'a':'id-a'},'completed_actions':[]},'intents':{'a':{'id':'id-a','state':'AI_REQUIRED','host_stage':'RECEIPT_VERIFIED_OUTPUT_PENDING'}},'observations':{}}
        p={'ready_actions':[],'missing_requirements':[]}
        self.assertEqual(plan_view(s,p,[],[],4)['progress'][0]['state'],'WAITING')
        s['intents']['a'].update(host_stage='ORIGINAL_OUTPUT_VERIFIED',host_progress={'streams_sha256':'a'*64})
        self.assertEqual(plan_view(s,p,[],[],4)['progress_lines'],['📥 A：原本確認 — 結果回収済み（評価待ち）'])
        self.assertNotIn('a',s['turn']['completed_actions'])

    def test_owner_preparation_workers_overlap_with_distinct_operation_ids(self):
        import tempfile, hashlib, threading
        from copy import deepcopy
        from cu40_next_runtime import Runtime, Observation
        from cu40_next_isolated_store import IsolatedStore
        from scripts.github_project_chat_turn_gate import plan_goal_actions,evaluate
        owner='https://github.com/G-ACE-inc/server-core/issues/445';rev='2fdf07d65a6dbe73b6b7e12b00e4f93f753e6f60';scope={'current':owner,'intent':'isolated concurrent owner preparation fixture'}
        names=['one','two']
        turn=dict(scope=scope,phase='START',profile='GPT_CHAT',manifest_verified=True,rule_plane_read=True,current_verified=True,purpose_verified=True,cu_verified=True,purpose_cu_aligned=True,source_evidence=owner,mutation_scope='routine_fix',design_status='DESIGN_VERIFIED',design_adoption='PROPOSED_PR',implementation_context='proposed_pr_staging',source_design_aligned=True,rule_full_read=True,remaining_actions=names,independent_actions=[],completed_actions=[])
        source='print("isolated fixture only")\n'
        actions={}
        for name,resource in zip(names,['observe:old-resource','repo:g-ace-inc/server-core']):
            cp=deepcopy(turn);cp['remaining_actions']=[name]
            draft=dict(chat_decision_checkpoint=cp,bounded_host_request=dict(enabled=True,command_id='host.command',repository='G-ACE-inc/server-core',expected_sha=rev,repo_sha=rev,parallel_resources=[resource]),gitops_request={'enabled':False},source_reflect_request={'enabled':False})
            actions[name]=dict(requirements=['r'],depends_on=[],resources=[resource],owner_current=owner,intent=scope['intent'],effect='mutate',runtime_route=None,source_revision=rev,verification_route='prepared_host_receipt',owner_host_source_ref='fixture:'+name,host_request=dict(draft=draft,language='python',source_sha256=hashlib.sha256(source.encode()).hexdigest()))
        goal=dict(scope=scope,objective='Prepare two independent commands concurrently',requirements={'r':{'status':'MISSING','description':'CI fixture only'}},actions=actions)
        barrier=threading.Barrier(2);reads=[];sends=[]
        def reader(a,i,deadline):
            reads.append(i['id']);barrier.wait(timeout=5);return source
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp);(root/'.cu40-next-test-only').write_text('TEST ONLY\n');store=IsolatedStore(root)
            rt=Runtime(store,owner,plan_goal_actions,{},gate=evaluate,workers=2,budget_seconds=20,route_authorizer=lambda *a:True,host_source_reader=reader,host_sender=lambda a,i:sends.append(i['id']),host_recoverers={'prepared_host_receipt':lambda a,i:Observation('UNKNOWN',detail='fixture no real receipt')})
            st=rt.start(goal,turn);rt.advance(st['snapshot_revision'],max_operations=2,auto_finish=False)
            snap=store.load()
            self.assertEqual(len(set(reads)),2)
            self.assertEqual({snap['intents'][n]['id'] for n in names},set(reads))
            self.assertTrue(all(snap['intents'][n].get('prepared_host') and snap['intents'][n].get('mechanical_prepare') for n in names))
            self.assertEqual(snap['metrics']['mechanical_prepare_completed'],2)
            self.assertEqual(sends,[])
            self.assertEqual(rt.status()['next_packet'],[])
            ids=set(reads)
            rt.advance(snap['revision'],max_operations=2,auto_finish=False)
            sent=store.load()
            self.assertEqual(set(sends),ids)
            self.assertEqual(len(sends),2)
            self.assertEqual(sent['metrics']['host_send_intents'],2)
            rt.advance(sent['revision'],max_operations=2,auto_finish=False)
            self.assertEqual(len(sends),2)
            self.assertEqual({store.load()['intents'][n]['id'] for n in names},ids)

    def test_old_unknown_slots_yield_to_new_active_work(self):
        from cu40_next_parallel import plan_view,update_progress_slots
        actions={n:{'description':'実装試験','requirements':[],'depends_on':[],'resources':[n],'effect':'observe'} for n in 'abcdef'}
        s={'goal':{'actions':actions},'goal_identity':'g','revision':1,'turn':{'pending_actions':{n:'id-'+n for n in 'abcde'},'completed_actions':[]},'intents':{n:{'id':'id-'+n,'state':'UNKNOWN'} for n in 'abcde'},'observations':{}}
        update_progress_slots({},s)
        s['intents']['f']={'id':'id-f','state':'AI_REQUIRED'};s['turn']['pending_actions']['f']='id-f'
        update_progress_slots(s,s)
        self.assertEqual(s['progress_slots']['A'],'f')
        self.assertEqual(len(s['turn']['pending_actions']),6)
        out=plan_view(s,{'ready_actions':[],'missing_requirements':[]},[],[],4)
        self.assertEqual(out['progress'][0]['state'],'NOT_STARTED')
        self.assertEqual(len(out['progress']),3)
        self.assertEqual(len(out['overflow_progress']),3)

    def test_host_native_stage_never_treats_preparation_as_execution(self):
        from cu40_next_cli import native_work_view
        from copy import deepcopy
        def packet(name,route):
            return {'action':name,'operation_id':'next-'+name,'claim_required':False,'mapping':{'verification_route':route},'resources':[name],'expected_tests':[],'goal_identity':'g','action_digest':'d'}
        original={'schema_version':'cu40-next.status.v1','snapshot_revision':17,'goal_identity':'g','phase':'ACTIVE','disposition':'AI_REQUIRED','verified_complete':False,'next_packet':[packet('host','prepared_host_receipt'),packet('gpt','other')],'host_progress':{}}
        def verify(stage):
            v=native_work_view(original)['native_work'];h=v['work'][0];self.assertEqual(h['stage'],stage);self.assertFalse(h['execution_is_observed']);return v,h
        v,h=verify('PREPARE_HOST_BEFORE_SEND');self.assertEqual(h['cli_args'][-1],'prepare-host');self.assertNotIn('submit_cli_args',h);self.assertIsNone(v['batch_submit_cli_args'])
        original['host_progress']['host']={'stage':'PREPARED_ONLY','request_id':'req-original'}
        v,h=verify('ADVANCE_AUTHORIZED_HOST');self.assertEqual(h['cli_args'][-1],'advance');self.assertNotIn('submit_cli_args',h);self.assertIsNone(v['batch_submit_cli_args'])
        original['host_progress']['host']['stage']='SEND_INTENT_PERSISTED'
        v,h=verify('RECOVER_ORIGINAL_HOST_RESULT');self.assertEqual(h['host_request_id'],'req-original');self.assertEqual(h['submit_cli_args'][-1],'submit')
        p={'request_id':'req-original','path':'.github/chat-host-requests/req-original.json','request_sha256':'hash','dispatch_authorized':False}
        prepared=native_work_view({'status':deepcopy(original),'prepared_host':p});self.assertEqual(prepared['prepared_host'],p);self.assertFalse(prepared['prepared_host_instruction']['dispatch_authorized']);self.assertEqual(prepared['status']['native_work']['work'][0]['stage'],'RECOVER_ORIGINAL_HOST_RESULT');self.assertIn('Unknown outcome',prepared['prepared_host_instruction']['instruction'])

    def test_unprepared_host_replan_keeps_original_identity(self):
        import tempfile
        from copy import deepcopy
        from cu40_next_runtime import Runtime,Conflict
        from cu40_next_isolated_store import IsolatedStore
        from scripts.github_project_chat_turn_gate import plan_goal_actions,evaluate
        owner='https://github.com/G-ACE-inc/server-core/issues/445';rev='2fdf07d65a6dbe73b6b7e12b00e4f93f753e6f60';scope={'current':owner,'intent':'candidate read-only reservation regression'}
        host=dict(requirements=['r'],depends_on=[],resources=['repo:g-ace-inc/server-core'],owner_current=owner,intent=scope['intent'],effect='observe',runtime_route=None,source_revision=rev,verification_route='prepared_host_receipt')
        goal=dict(scope=scope,objective='Replace an unstarted read-only reservation',requirements={'r':{'status':'MISSING','description':'CI only'}},actions={'host':host})
        turn=dict(scope=scope,phase='START',profile='GPT_CHAT',manifest_verified=True,rule_plane_read=True,current_verified=True,purpose_verified=True,cu_verified=True,purpose_cu_aligned=True,source_evidence=owner,mutation_scope='read_only',remaining_actions=['host'],independent_actions=[],completed_actions=[])
        with tempfile.TemporaryDirectory() as tmp:
            path=pathlib.Path(tmp);(path/'.cu40-next-test-only').write_text('TEST ONLY\n');store=IsolatedStore(path);rt=Runtime(store,owner,plan_goal_actions,{},gate=evaluate)
            state=rt.start(goal,turn);state=rt.claim_gpt(state['snapshot_revision'],'host');before=store.load()['intents']['host'];replacement=deepcopy(host);replacement['verification_route']='readback'
            args=dict(add_actions={'original-readback':replacement},retire_actions=['host'],reason='Already recovered original evidence',evidence=owner)
            with store.operation_lock(before['id']) as acquired:
                self.assertTrue(acquired)
                with self.assertRaisesRegex(Conflict,'REPLAN_PENDING_OPERATION_BUSY'):rt.replan(state['snapshot_revision'],**args)
            state=rt.replan(state['snapshot_revision'],**args);after=store.load();self.assertNotIn('host',state['pending_actions']);self.assertNotIn('host',after['observations']);self.assertEqual(after['intents']['host']['id'],before['id']);self.assertEqual(after['intents']['host']['binding'],before['binding']);self.assertEqual(after['intents']['host']['state'],'CANCELLED_UNSTARTED')

    def test_completed_equivalent_mutation_retires_only_unprepared_reservation(self):
        import tempfile, hashlib
        from copy import deepcopy
        from cu40_next_runtime import Runtime, Conflict, Observation, Route
        from cu40_next_isolated_store import IsolatedStore
        from scripts.github_project_chat_turn_gate import plan_goal_actions,evaluate
        owner='https://github.com/G-ACE-inc/server-core/issues/445';rev='2fdf07d65a6dbe73b6b7e12b00e4f93f753e6f60';scope={'current':owner,'intent':'candidate-only equivalent mutation cancellation'}
        source='print("candidate fixture only")\n'
        turn=dict(scope=scope,phase='START',profile='GPT_CHAT',manifest_verified=True,rule_plane_read=True,current_verified=True,purpose_verified=True,cu_verified=True,purpose_cu_aligned=True,source_evidence=owner,mutation_scope='routine_fix',design_status='DESIGN_VERIFIED',design_adoption='PROPOSED_PR',implementation_context='proposed_pr_staging',source_design_aligned=True,rule_full_read=True,remaining_actions=['old','replacement'],independent_actions=[],completed_actions=[])
        def action(name,resource,body=source):
            cp=deepcopy(turn);cp['remaining_actions']=[name]
            draft=dict(chat_decision_checkpoint=cp,bounded_host_request=dict(enabled=True,command_id='host.command',repository='G-ACE-inc/server-core',expected_sha=rev,repo_sha=rev,parallel_resources=[resource]),gitops_request={'enabled':False},source_reflect_request={'enabled':False})
            return dict(requirements=['r'],depends_on=[],resources=[resource],owner_current=owner,intent=scope['intent'],effect='mutate',runtime_route=None,source_revision=rev,verification_route='prepared_host_receipt',host_request=dict(draft=draft,language='python',source_sha256=hashlib.sha256(body.encode()).hexdigest()))
        for scenario in ('equivalent','different-source','prepared-original','unverified-replacement'):
            with self.subTest(scenario=scenario), tempfile.TemporaryDirectory() as tmp:
                path=pathlib.Path(tmp);(path/'.cu40-next-test-only').write_text('TEST ONLY\n');store=IsolatedStore(path)
                replacement_source=source+'# different\n' if scenario=='different-source' else source
                old=action('old','observe:old-resource');new=action('replacement','repo:g-ace-inc/server-core',replacement_source)
                goal=dict(scope=scope,objective='Preserve actual effect history',requirements={'r':{'status':'MISSING','description':'fixture only'}},actions={'old':old,'replacement':new})
                rt=Runtime(store,owner,plan_goal_actions,{},gate=evaluate,verifiers={'prepared_host_receipt':lambda a,i,c:Observation('OBSERVED',owner,rev,'fixture independent receipt') if scenario!='unverified-replacement' else Observation('UNKNOWN',detail='fixture missing receipt')})
                state=rt.start(goal,turn);state=rt.claim_gpt(state['snapshot_revision'],'old');state=rt.claim_gpt(state['snapshot_revision'],'replacement')
                if scenario=='prepared-original':state=rt.prepare_host(state['snapshot_revision'],'old',source)['status']
                state=rt.prepare_host(state['snapshot_revision'],'replacement',replacement_source)['status'];before=store.load();i=before['intents']['replacement']
                state=rt.submit(before['revision'],'replacement',dict(operation_id=i['id'],goal_identity=before['goal_identity'],action_digest=i['payload_digest'],result={'fixture':'receipt'}));state=rt.reconcile(state['snapshot_revision'],'replacement');before=store.load()
                args=dict(add_actions={},retire_actions=['old'],reason='verified equivalent resource correction',evidence=owner,completed_replacements={'old':'replacement'})
                if scenario!='equivalent':
                    with self.assertRaises(Conflict):rt.replan(before['revision'],**args)
                    self.assertEqual(store.load(),before);continue
                with store.operation_lock(before['intents']['old']['id']) as acquired:
                    self.assertTrue(acquired)
                    with self.assertRaisesRegex(Conflict,'REPLAN_PENDING_OPERATION_BUSY'):rt.replan(before['revision'],**args)
                state=rt.replan(before['revision'],**args);after=store.load()
                self.assertEqual(after['intents']['old']['state'],'CANCELLED_UNSTARTED');self.assertEqual(after['intents']['old']['id'],before['intents']['old']['id']);self.assertEqual(after['observations']['replacement'],before['observations']['replacement']);self.assertEqual(after['goal_identity'],before['goal_identity']);self.assertNotIn('old',state['pending_actions']);self.assertFalse(state['verified_complete']);self.assertFalse(state['next_packet'])
                with self.assertRaises(Conflict):rt.prepare_host(state['snapshot_revision'],'old',source)

    def test_dependency_replan_rebinds_unstarted_host_checkpoint(self):
        import tempfile, hashlib
        from copy import deepcopy
        from cu40_next_runtime import Runtime, Observation
        from cu40_next_isolated_store import IsolatedStore
        from scripts.github_project_chat_turn_gate import plan_goal_actions,evaluate
        owner='https://github.com/G-ACE-inc/server-core/issues/445';rev='2fdf07d65a6dbe73b6b7e12b00e4f93f753e6f60';scope={'current':owner,'intent':'isolated dependency repair'}
        turn=dict(scope=scope,phase='START',profile='GPT_CHAT',manifest_verified=True,rule_plane_read=True,current_verified=True,purpose_verified=True,cu_verified=True,purpose_cu_aligned=True,source_evidence=owner,mutation_scope='read_only',remaining_actions=['prerequisite','host'],independent_actions=[],completed_actions=[])
        src='print("candidate dependency")\n';resource='repo:g-ace-inc/server-core'
        base=dict(requirements=['r'],depends_on=[],resources=['prerequisite'],owner_current=owner,intent=scope['intent'],effect='observe',source_revision=rev,runtime_route=None,verification_route='fixture')
        cp=deepcopy(turn);cp['remaining_actions']=['host']
        host={**base,'depends_on':['prerequisite'],'resources':[resource],'verification_route':'prepared_host_receipt','host_request':{'draft':{'chat_decision_checkpoint':cp,'bounded_host_request':{'enabled':True,'command_id':'host.command','repository':'G-ACE-inc/server-core','expected_sha':rev,'repo_sha':rev,'parallel_resources':[resource]},'gitops_request':{'enabled':False},'source_reflect_request':{'enabled':False}},'language':'python','source_sha256':hashlib.sha256(src.encode()).hexdigest()}}
        goal=dict(scope=scope,objective='Repair dependency without orphaning Host checkpoint',requirements={'r':{'status':'MISSING','description':'CI fixture only'}},actions={'prerequisite':base,'host':host})
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp);(root/'.cu40-next-test-only').write_text('TEST ONLY\n');store=IsolatedStore(root)
            rt=Runtime(store,owner,plan_goal_actions,{},gate=evaluate,verifiers={'fixture':lambda a,i,c:Observation('OBSERVED',owner,rev)})
            st=rt.start(goal,turn);replacement={**base,'resources':['corrected-prerequisite']}
            st=rt.replan_dependency(st['snapshot_revision'],replaced_action='prerequisite',replacement_name='corrected',replacement=replacement,reason='independent dependency corrected',evidence=owner)
            snap=store.load();name='host';event=snap['mapping_history'][-1]
            self.assertEqual(event['added'],['corrected']);self.assertEqual(event['retired'],['prerequisite'])
            self.assertEqual(event['dependency_rebindings']['host']['before'],host);self.assertEqual(snap['goal']['actions'][name]['depends_on'],['corrected'])
            self.assertEqual(event['dependency_rebindings']['host']['after'],snap['goal']['actions'][name])
            self.assertEqual(rt.status()['snapshot_revision'],st['snapshot_revision'])
            self.assertEqual(snap['goal']['actions'][name]['host_request']['draft']['chat_decision_checkpoint']['remaining_actions'],[name])
            st=rt.claim_gpt(st['snapshot_revision'],'corrected');i=store.load()['intents']['corrected']
            st=rt.submit(st['snapshot_revision'],'corrected',dict(operation_id=i['id'],goal_identity=snap['goal_identity'],action_digest=i['payload_digest'],result={'fixture':True}));st=rt.reconcile(st['snapshot_revision'],'corrected')
            st=rt.claim_gpt(st['snapshot_revision'],name);packet=rt.prepare_host(st['snapshot_revision'],name,src)['prepared_host']
            self.assertEqual(json.loads(packet['request_text'])['chat_decision_checkpoint']['remaining_actions'],[name]);self.assertFalse(packet['dispatch_authorized'])

    def test_compact_dependency_history_replays_repeated_rebinds_and_rejects_tamper(self):
        import tempfile
        from copy import deepcopy
        from cu40_next_runtime import Runtime, Conflict, digest
        from cu40_next_isolated_store import IsolatedStore
        from scripts.github_project_chat_turn_gate import plan_goal_actions,evaluate
        owner='https://github.com/G-ACE-inc/server-core/issues/445';rev='2fdf07d65a6dbe73b6b7e12b00e4f93f753e6f60'
        scope={'current':owner,'intent':'compact dependency regression'}
        def action(name,deps):
            return dict(requirements=['r'],depends_on=deps,resources=[name],owner_current=owner,intent=scope['intent'],effect='observe',runtime_route=None,source_revision=rev,verification_route='fixture')
        actions={'root':action('root',[]),'middle':action('middle',['root']),'tail':action('tail',['middle']),'independent':action('independent',[])}
        goal=dict(scope=scope,objective='Retain exact original and direct dependency changes',requirements={'r':{'status':'MISSING','description':'CI fixture only'}},actions=actions)
        turn=dict(scope=scope,phase='START',profile='GPT_CHAT',manifest_verified=True,rule_plane_read=True,current_verified=True,purpose_verified=True,cu_verified=True,purpose_cu_aligned=True,source_evidence=owner,mutation_scope='read_only',remaining_actions=list(actions),independent_actions=[],completed_actions=[])
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp);(root/'.cu40-next-test-only').write_text('TEST ONLY\n');store=IsolatedStore(root)
            rt=Runtime(store,owner,plan_goal_actions,{},gate=evaluate)
            state=rt.start(goal,turn);state=rt.claim_gpt(state['snapshot_revision'],'independent');initial=store.load()
            for old,new in [('root','fixed1'),('fixed1','fixed2')]:
                state=rt.replan_dependency(state['snapshot_revision'],replaced_action=old,replacement_name=new,replacement=action(new,[]),reason='changed prerequisite',evidence=owner)
                actual=store.load();event=actual['mapping_history'][-1]
                self.assertEqual(event['added'],[new]);self.assertEqual(event['retired'],[old]);self.assertEqual(set(event['dependency_rebindings']),{'middle'})
                self.assertEqual(actual['goal']['actions']['middle']['depends_on'],[new]);self.assertEqual(actual['goal']['actions']['tail'],actions['tail'])
                self.assertEqual(actual['intents']['independent'],initial['intents']['independent']);self.assertEqual(actual['goal_identity'],initial['goal_identity'])
            self.assertEqual(len(actual['goal']['actions']),6);self.assertEqual(actual['goal_definition'],initial['goal_definition'])
            self.assertEqual(rt.status()['snapshot_revision'],actual['revision'])
            from cu40_next_current import next_rollback_handoff
            paused=rt.pause(actual['revision']);saved=store.load()
            result=next_rollback_handoff(rt,paused['snapshot_revision'])
            self.assertTrue(result['compact_history_present'])
            self.assertEqual(result['legacy_audit']['pending'],saved['turn']['pending_actions'])
            self.assertNotIn('legacy_checkpoint',result)
            self.assertFalse(result['dispatch_authorized']);self.assertEqual(saved,store.load())
            bad=deepcopy(actual);bad['mapping_history'][-1]['dependency_rebindings']['middle']['before']['resources']=['tampered']
            with self.assertRaisesRegex(Conflict,'DEPENDENCY_REBIND_HISTORY_INVALID'):rt._validate_snapshot(bad)
            bad=deepcopy(actual);bad['goal']['actions']['middle']['resources']=['tampered'];bad['mapping_digest']=digest(bad['goal']['actions'])
            with self.assertRaisesRegex(Conflict,'DEPENDENCY_REBIND_HISTORY_INVALID'):rt._validate_snapshot(bad)

    def test_fenced_legacy_handoff_delivers_existing_checkpoint(self):
        import tempfile
        from copy import deepcopy
        from cu40_next_runtime import Runtime,Conflict
        from cu40_next_isolated_store import IsolatedStore
        from cu40_next_current import deliver_legacy_handoff
        from scripts.github_project_chat_turn_gate import plan_goal_actions,evaluate
        owner='https://github.com/G-ACE-inc/server-core/issues/445';rev='2fdf07d65a6dbe73b6b7e12b00e4f93f753e6f60'
        scope={'current':owner,'intent':'isolated owner transfer regression'}
        action=dict(requirements=['r'],depends_on=[],resources=['r'],owner_current=owner,intent=scope['intent'],effect='observe',runtime_route=None,source_revision=rev,verification_route='candidate-test')
        goal=dict(scope=scope,objective='Verify exact paused legacy handoff',requirements={'r':{'status':'MISSING','description':'CI only'}},actions={'r':action})
        turn=dict(scope=scope,phase='START',profile='GPT_CHAT',manifest_verified=True,rule_plane_read=True,current_verified=True,purpose_verified=True,cu_verified=True,purpose_cu_aligned=True,source_evidence=owner,mutation_scope='read_only',remaining_actions=['r'],independent_actions=[],completed_actions=[])
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp);(root/'.cu40-next-test-only').write_text('TEST ONLY\n');store=IsolatedStore(root)
            rt=Runtime(store,owner,plan_goal_actions,{},gate=evaluate);state=rt.start(goal,turn);state=rt.pause(state['snapshot_revision']);before=store.load();target=root/'legacy.json';writes=[]
            def read(owner):return json.loads(target.read_text()) if target.exists() else None
            def write(owner,data,proposal):target.write_text(json.dumps(data));writes.append(proposal);raise OSError('lost reply after write')
            with self.assertRaisesRegex(Conflict,'FENCE_UNVERIFIED'):deliver_legacy_handoff(rt,state['snapshot_revision'],legacy_reader=read,legacy_writer=write,fence_authorizer=lambda p:False)
            self.assertFalse(target.exists())
            out=deliver_legacy_handoff(rt,state['snapshot_revision'],legacy_reader=read,legacy_writer=write,fence_authorizer=lambda p:True)
            self.assertTrue(out['legacy_checkpoint_readback_verified']);self.assertFalse(out['new_writer_activated']);self.assertEqual(store.load(),before)
            self.assertEqual(plan_goal_actions(read(owner)['turn'],read(owner)['goal'])['goal_identity'],before['goal_identity'])
            deliver_legacy_handoff(rt,state['snapshot_revision'],legacy_reader=read,legacy_writer=write,fence_authorizer=lambda p:True);self.assertEqual(len(writes),1)

    def test_native_consumer_receives_exact_readback_inputs_without_private_source(self):
        from cu40_next_cli import native_work_view
        source={'source_revision':'a'*40,'source_path':'scripts/example.py','source_blob':'b'*40,
                'required_ci':[{'run_id':1,'workflow_path':'.github/workflows/ci.yml','event':'push','run_attempt':1,'required_jobs':['verify']}]}
        target={'repository':'G-ACE-inc/server-core','host_target':'contabo','repo_sha':'c'*40,
                'command_id':'host.command','parallel_resources':['repo:example']}
        def packet(name,mapping):
            return {'action':name,'operation_id':'next-'+name,'claim_required':False,'mapping':mapping,
                    'resources':[name],'expected_tests':[],'goal_identity':'g','action_digest':'d'}
        host={'language':'python','source_sha256':'e'*64,'target':{**target,'secret':'not a mapped input'},
              'source':'not a mapped input','owner_host_source_ref':'not a mapped input'}
        original={'schema_version':'cu40-next.status.v1','snapshot_revision':7,'goal_identity':'g','phase':'ACTIVE',
                  'disposition':'AI_REQUIRED','next_packet':[packet('source',source),
                  packet('host',{'verification_route':'prepared_host_receipt','host_request':host})]}
        work=native_work_view(original)['native_work']['work']
        self.assertEqual({k:work[0][k] for k in source},source)
        self.assertEqual(work[1]['host_request'],{'language':'python','source_sha256':'e'*64,'target':target})
        self.assertEqual(work[1]['stage'],'PREPARE_HOST_BEFORE_SEND')
        self.assertFalse(work[1]['execution_is_observed'])
        work[0]['required_ci'][0]['required_jobs'].append('other')
        work[1]['host_request']['target']['parallel_resources'].append('other')
        self.assertEqual(source['required_ci'][0]['required_jobs'],['verify'])
        self.assertEqual(target['parallel_resources'],['repo:example'])

    def test_native_mapped_readback_requires_exact_source_and_ci(self):
        from cu40_next_adapters import native_source_effect_verifier
        from cu40_next_runtime import Route,Observation,digest
        rev='a'*40;calls=[]
        def read(a,i):
            calls.append('source');return Observation('OBSERVED','https://github.com/G-ACE-inc/server-core/blob/'+rev+'/scripts/example.py',rev)
        def ci(a,i):
            calls.append('ci');return Observation('OBSERVED','https://github.com/G-ACE-inc/server-core/actions/runs/1',rev)
        verify=native_source_effect_verifier({'source_blob_read':Route(read),'ci_read':Route(ci)})
        fields={'source_revision':rev,'source_path':'scripts/example.py','source_blob':'b'*40,'required_ci':[{'run_id':1}]}
        a={**fields,'effect':'observe'};i={'payload_digest':digest(a)}
        self.assertEqual(verify(a,i,{**fields,'source_blob':'c'*40}).kind,'UNKNOWN');self.assertFalse(calls)
        self.assertEqual(verify(a,i,fields).kind,'OBSERVED');self.assertEqual(calls,['source','ci'])
        a['effect']='mutate';self.assertEqual(verify(a,{'payload_digest':digest(a)},fields).kind,'UNKNOWN')
        self.assertEqual(calls,['source','ci'])

    def test_installed_owner_entry_binds_registry_without_granting_writer(self):
        import tempfile, types
        from unittest.mock import patch
        from cu40_next_installed import InstalledRuntime, registered_dev_job_admission
        owner='https://github.com/G-ACE-inc/server-core/issues/445';repo='G-ACE-inc/server-core';session='req_'+'a'*24
        current={'issue_url':owner,'item_id':'PVTI_fixture','fields':{'Mutation Owner':'GPT_CHAT','Change Unit':'CU445'}}
        with tempfile.TemporaryDirectory() as d:
            root=pathlib.Path(d)/'owner';root.mkdir();source=root/'scripts/servercore_dev_job_socket.py';source.parent.mkdir();source.write_text('# test-only owner module\n')
            def git(*args):return subprocess.run(['git','-C',str(root),*args],check=True,capture_output=True,text=True,timeout=5).stdout.strip()
            git('init','-q','-b','main');git('remote','add','origin','https://github.com/'+repo+'.git');git('add','scripts');git('-c','user.name=fixture','-c','user.email=fixture@example.invalid','commit','-qm','fixture')
            rev=git('rev-parse','HEAD');candidate=root/'.worktrees/cu445';candidate.mkdir(parents=True)
            entry={'candidate_binding_sha256':'a'*64,'candidate_primary_root':str(root),'expected_sha':rev,'sessions':[session],'owner_current':owner,'project_item':current['item_id'],'mutation_owner':'GPT_CHAT','change_unit':'CU445'}
            policy={'registered_repositories':{repo:entry}};checks=[]
            def select(repository,value,request,p):
                self.assertEqual((repository,value,request,p),(repo,entry,{'expected_sha':rev,'session':session},policy));return dict(entry)
            module=types.SimpleNamespace(ROOT=root,__file__=str(source),load_policy=lambda r:policy,select_registered_checkout=select,check_registered_root=lambda e,r:candidate,verify_candidate_origin=lambda *args:checks.append('origin'),check_head=lambda *args:checks.append('head'))
            admit=registered_dev_job_admission(module,session,candidate)
            self.assertFalse(admit(current,rev))
            with patch('cu40_next_installed.CONTABO_OWNER_ROOT',root):
                self.assertTrue(admit(current,rev));self.assertEqual(checks,['origin','head'])
                self.assertFalse(admit({**current,'item_id':'PVTI_wrong'},rev));self.assertFalse(admit(current,'0'*40))
                entry.pop('candidate_binding_sha256');self.assertFalse(admit(current,rev));entry['candidate_binding_sha256']='a'*64
                self.assertFalse(registered_dev_job_admission(module,session,root)(current,rev))
                with patch('cu40_next_installed.registered_dev_job_admission',return_value=admit),patch.object(InstalledRuntime,'__init__',return_value=None) as ctor:
                    InstalledRuntime.from_registered_dev_job(owner_job=module,session=session,owner_admission=lambda c,r:False)
                    self.assertFalse(ctor.call_args.kwargs['owner_admission'](current,rev))
                source.write_text('# changed outside committed authority\n');self.assertFalse(admit(current,rev))

    def test_completed_skip_is_not_positive_coverage(self):
        from cu40_next_adapters import verified_skip_count
        log='test_one (suite.Test.test_one) ... skipped missing input\n\nRan 1 test in 0.001s\n\nOK (skipped=1)\n'
        self.assertEqual(verified_skip_count(log),1)
        self.assertEqual(verified_skip_count(log.replace('skipped=1','skipped=2')),0)

class Rev430RecoveryTests(unittest.TestCase):
    """Isolated candidate CI; no Host effect or production acceptance."""
    def test_timeout_original_receipt_is_not_replayed(self):
        import tempfile,time
        from cu40_next_adapters import isolated_test_candidate_verifier
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp);out=base/'evidence';out.mkdir()
            (base/'test_local.py').write_text('import unittest,time\nclass Slow(unittest.TestCase):\n def test_slow(self):\n  print("partial original",flush=True);time.sleep(5)\n')
            v,hashes=isolated_test_candidate_verifier(base,out,allowed_tests=['test_local.Slow'],source_paths=['test_local.py'])
            a={'expected_tests':['test_local.Slow']};i={'id':'next-'+'3'*32,'io_deadline_monotonic':time.monotonic()+2};c={'files':hashes()}
            obs=v(a,i,c);self.assertEqual(obs.kind,'UNKNOWN');self.assertEqual(obs.detail,'LOCAL_CANDIDATE_TEST_TIMEOUT');self.assertIn(b'partial original',(out/(i['id']+'-candidate.txt')).read_bytes())
            before={p.name:p.read_bytes() for p in out.iterdir()};self.assertEqual(v(a,i,c),obs);self.assertEqual(before,{p.name:p.read_bytes() for p in out.iterdir()});self.assertEqual(v({**a,'description':'different'},i,c).detail,'LOCAL_CANDIDATE_RECEIPT_MISMATCH')
    def test_prepared_host_diagnostic_keeps_operation(self):
        from cu40_next_cli import native_work_view
        p={'action':'host','operation_id':'next-original','claim_required':False,'mapping':{'verification_route':'prepared_host_receipt'},'resources':['host'],'expected_tests':[],'goal_identity':'g','action_digest':'d','preflight_diagnostic':'PREFLIGHT_EVIDENCE_REQUIRED'}
        r={'schema_version':'cu40-next.status.v1','snapshot_revision':42,'goal_identity':'g','phase':'ACTIVE','disposition':'AI_REQUIRED','next_packet':[p],'host_progress':{'host':{'stage':'PREPARED_ONLY','request_id':'req-original'}}}
        for diag,stage in [('PREFLIGHT_EVIDENCE_REQUIRED','REPREPARE_HOST_BEFORE_SEND'),('PREPARE:TARGET_CONTRACT_UNVERIFIED','INSPECT_HOST_CONTRACT_BEFORE_REPREPARE')]:
            p['preflight_diagnostic']=diag;w=native_work_view(r)['native_work']['work'][0];self.assertEqual(w['stage'],stage);self.assertEqual(w['cli_args'],['--expected-revision','42','--action','host','prepare-host']);self.assertEqual(w['operation_id'],'next-original');self.assertEqual(w['host_request_id'],'req-original');self.assertNotIn('submit_cli_args',w);self.assertFalse(w['execution_is_observed'])
    def test_bootstrap_relocated_sidecars_keep_digest_and_existing_pin(self):
        import tempfile,hashlib
        from cu40_next_cli import load_bootstrap_spec
        from cu40_next_bootstrap import restore
        from cu40_next_runtime import Conflict
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp);source=root/'previous';source.mkdir();new=root/'download';new.mkdir()
            target=root/'target';target.mkdir(mode=0o700)
            spec={'candidate':str(source/'candidate.zip'),'continuation':str(source/'continuation.zip'),
                  'candidate_sha256':hashlib.sha256(b'expected').hexdigest(),'continuation_sha256':'1'*64}
            locator=new/'bootstrap.json';locator.write_text(json.dumps(spec))
            self.assertEqual(load_bootstrap_spec(locator),spec)
            (new/'candidate.zip').write_bytes(b'wrong');(new/'continuation.zip').write_bytes(b'wrong')
            moved=load_bootstrap_spec(locator);self.assertEqual(moved['candidate'],str(new/'candidate.zip'))
            self.assertEqual(moved['continuation'],str(new/'continuation.zip'));self.assertEqual(moved['candidate_sha256'],spec['candidate_sha256'])
            with self.assertRaisesRegex(Conflict,'BOOTSTRAP_ARCHIVE_DIGEST_MISMATCH'):restore(target,moved)
            self.assertFalse(list(target.iterdir()))
            (source/'candidate.zip').write_bytes(b'wrong original')
            self.assertEqual(load_bootstrap_spec(locator)['candidate'],str(source/'candidate.zip'))
            spec['candidate']='candidate.zip';locator.write_text(json.dumps(spec))
            self.assertEqual(load_bootstrap_spec(locator)['candidate'],str(new/'candidate.zip'))

    def test_unverified_embedded_archive_is_rejected_before_write(self):
        import tempfile,hashlib,zipfile
        from cu40_next_bootstrap import restore
        from cu40_next_runtime import Conflict
        manifest=ROOT/'operations/cu40-next-adopted-source-manifest.json'
        if not manifest.is_file():manifest=HERE/'adopted-source-manifest.json'
        m=json.loads(manifest.read_text());sha=lambda b:hashlib.sha256(b).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp);target=base/'target';target.mkdir(mode=0o700)
            def archive(name,inv,data):
                p=base/name
                with zipfile.ZipFile(p,'w') as z:
                    for n,b in data.items():z.writestr(n,b)
                    z.writestr(inv,json.dumps({n:sha(b) for n,b in data.items()}))
                return str(p),sha(p.read_bytes())
            snap=json.dumps({'revision':1,'owner_current':m['owner_current'],'goal_identity':'g'}).encode()
            c,ch=archive('c.zip','candidate-sha256.json',{'adopted-source-manifest.json':manifest.read_bytes()});d,dh=archive('d.zip','dogfood-continuation-sha256.json',{'snapshot.json':snap})
            spec={'candidate':c,'candidate_sha256':ch,'continuation':d,'continuation_sha256':dh,'snapshot_path':'snapshot.json','snapshot_sha256':sha(snap),'revision':1,'owner_current':m['owner_current'],'goal_identity':'g','source_archives':['absent.zip'],'source_archive_members':['missing.zip']}
            with self.assertRaisesRegex(Conflict,'BOOTSTRAP_SOURCE_MEMBER_INVALID'):restore(target,spec)
            self.assertEqual(list(target.iterdir()),[])

# Run the committed owner and delivery regressions via the existing guard CI.
# No extra workflow, dispatch or test-only authority is installed.
OWNER_TEST_MODULES=('test_cu40_next_owner_readback','test_cu40_next_owner_install',
                    'test_cu40_next_owner_ledger','test_cu40_next_formal_origins')
DELIVERY_TEST_MODULES=('test_cu40_next_delivery_runtime','test_cu40_next_delivery_cli',
                       'test_cu40_next_delivery_event','test_cu40_next_native_verification',
                       'test_cu40_next_comparison_original_artifact','test_cu40_next_runtime')

def load_tests(loader,standard_tests,pattern):
    for name in OWNER_TEST_MODULES+DELIVERY_TEST_MODULES:
        standard_tests.addTests(loader.loadTestsFromName(name))
    return standard_tests

class CandidateOwnerSuiteTests(unittest.TestCase):
    def test_existing_ci_entry_loads_all_owner_regressions(self):
        suite=load_tests(unittest.TestLoader(),unittest.TestSuite(),None)
        def cases(group):
            for item in group:
                if isinstance(item,unittest.TestSuite):yield from cases(item)
                else:yield item
        actual=list(cases(suite))
        self.assertTrue(actual)
        self.assertEqual({t.__class__.__module__ for t in actual},set(OWNER_TEST_MODULES+DELIVERY_TEST_MODULES))
        self.assertTrue(all(isinstance(t,unittest.TestCase) for t in actual))

if __name__=='__main__':unittest.main()
