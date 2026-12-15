"""Exact native original readback, including a commit planned before execution."""
import base64,hashlib,unittest,os
from copy import deepcopy
from cu40_next_runtime import digest,Observation,Route,checked_observation
from cu40_next_adapters import canonical_read_routes,native_source_effect_verifier


class NativeVerificationTests(unittest.TestCase):
    def setUp(self):
        self.raw=b'actual mapped source\n';self.rev='a'*40;self.base='b'*40
        self.blob=hashlib.sha1(b'blob '+str(len(self.raw)).encode()+b'\0'+self.raw).hexdigest()
        self.path='scripts/example.py'
        self.check={'run_id':123,'workflow_path':'.github/workflows/ci.yml','event':'push','run_attempt':1,'required_jobs':['verify']}
        self.action={'effect':'observe','source_revision':self.rev,'source_path':self.path,'source_blob':self.blob,
            'required_ci':[self.check],'runtime_route':None,'verification_route':'native_effect_readback'}
        self.candidate={k:deepcopy(self.action[k]) for k in ('source_revision','source_path','source_blob','required_ci')}
        self.intent={'id':'next-'+'1'*32,'payload_digest':digest(self.action)}
        self.calls=[];self.conclusion='success';self.job_revision=self.rev;self.actual=self.raw
        self.parent=self.base;self.changed=[{'filename':self.path,'status':'modified','sha':self.blob}]
        self.verify=native_source_effect_verifier(canonical_read_routes(self.api))
    def api(self,path,intent):
        self.calls.append(path)
        if '/commits/' in path:return {'sha':self.rev,'parents':[{'sha':self.parent}],'files':deepcopy(self.changed)}
        if '/contents/' in path:return {'type':'file','path':self.path,'sha':self.blob}
        if '/git/blobs/' in path:return {'encoding':'base64','sha':self.blob,'content':base64.b64encode(self.actual).decode()}
        if '/attempts/' in path:return {'total_count':1,'jobs':[{'id':456,'name':'verify','head_sha':self.job_revision,'run_id':123,'run_attempt':1,'status':'completed','conclusion':self.conclusion}]}
        if '/actions/runs/' in path:return {'id':123,'head_sha':self.rev,'event':'push','run_attempt':1,'path':'.github/workflows/ci.yml@main','status':'completed','conclusion':'success'}
        raise AssertionError(path)
    def test_source_and_exact_ci_independently_checked(self):
        result=self.verify(self.action,self.intent,self.candidate)
        self.assertEqual(result.kind,'OBSERVED');self.assertEqual(len(self.calls),4)
    def test_candidate_substituted_mapping_rejected_without_reads(self):
        forged=deepcopy(self.candidate);forged['source_blob']='0'*40
        self.assertEqual(self.verify(self.action,self.intent,forged).kind,'UNKNOWN');self.assertFalse(self.calls)
    def test_tampered_source_bytes_not_observed(self):
        self.actual=b'other';self.assertEqual(self.verify(self.action,self.intent,self.candidate).kind,'UNKNOWN');self.assertEqual(len(self.calls),2)
    def test_failed_ci_is_correlated_not_pass(self):
        self.conclusion='failure';r=checked_observation(self.action,self.intent,self.verify(self.action,self.intent,self.candidate));self.assertEqual(r.kind,'FAILED')
    def test_unknown_owner_effect_has_no_default_success(self):
        a={'verification_route':'native_effect_readback'};r=self.verify(a,{'payload_digest':digest(a)},{});self.assertEqual(r.kind,'UNKNOWN');self.assertFalse(self.calls)
    def test_mutating_read_adapter_rejected(self):
        with self.assertRaisesRegex(ValueError,'NATIVE_SOURCE_READ_ONLY_REQUIRED'):
            native_source_effect_verifier({'source_blob_read':Route(lambda a,i:Observation('UNKNOWN'),'mutate'),'ci_read':Route(lambda a,i:Observation('UNKNOWN'))})
    def test_preexisting_source_cannot_prove_mutation(self):
        a={**self.action,'effect':'mutate'}
        self.assertEqual(self.verify(a,{'payload_digest':digest(a)},self.candidate).kind,'UNKNOWN');self.assertFalse(self.calls)
    def test_missing_canonical_route_is_unknown(self):
        self.assertEqual(native_source_effect_verifier({})(self.action,self.intent,self.candidate).kind,'UNKNOWN')
    def mutation(self):
        a={'effect':'mutate','source_revision':self.base,'work_paths':[self.path],'work_kind':'IMPLEMENTATION_TOOL',
            'runtime_route':None,'verification_route':'native_effect_readback',
            'required_ci':[{k:v for k,v in self.check.items() if k not in ('run_id','run_attempt')}]}
        c={'source_revision':self.rev,'source_files':{self.path:self.blob},'required_ci':[deepcopy(self.check)]}
        i={'id':'next-'+'2'*32,'payload_digest':digest(a)}
        return a,i,c
    def test_premapped_new_commit_parent_paths_and_ci(self):
        a,i,c=self.mutation();r=self.verify(a,i,c)
        self.assertEqual(r.kind,'OBSERVED');self.assertEqual(r.revision,self.rev)
        self.assertEqual(r.progress['base_revision'],self.base);self.assertEqual(len(self.calls),5)
    def test_wrong_parent_and_unmapped_change_do_not_pass(self):
        a,i,c=self.mutation();self.parent='c'*40
        self.assertEqual(self.verify(a,i,c).kind,'UNKNOWN')
        self.parent=self.base;self.changed.append({'filename':'scripts/other.py','status':'added','sha':self.blob})
        self.assertEqual(self.verify(a,i,c).kind,'UNKNOWN')
    def test_ci_inventory_cannot_be_reduced_or_replaced(self):
        a,i,c=self.mutation();c['required_ci'][0]['required_jobs']=['different']
        self.assertEqual(self.verify(a,i,c).kind,'UNKNOWN');self.assertFalse(self.calls)
    def test_new_commit_ci_failure_binds_original_reserved_action(self):
        a,i,c=self.mutation();self.conclusion='failure'
        self.assertEqual(checked_observation(a,i,self.verify(a,i,c)).kind,'FAILED')
    def test_large_reserved_commit_is_atomic_readback_in_two_bounded_batches(self):
        a,i,c=self.mutation()
        paths=[f'scripts/source{n:02}.py' for n in range(47)]
        a['work_paths']=paths
        i['payload_digest']=digest(a)
        c['source_files']={p:self.blob for p in paths}
        tree_sha='d'*40
        self.changed=[{'filename':p,'status':'added','sha':self.blob} for p in paths]
        tree=[{'path':p,'type':'blob','sha':self.blob,'mode':'100755' if n==0 else '100644'} for n,p in enumerate(paths)]
        invalid=set()
        def api(path,intent):
            if '/commits/' in path:
                self.calls.append(path)
                return {'sha':self.rev,'parents':[{'sha':self.parent}],'files':deepcopy(self.changed),
                        'commit':{'tree':{'sha':tree_sha}}}
            if '/git/trees/' in path:
                self.calls.append(path)
                return {'sha':tree_sha,'truncated':'truncated' in invalid,'tree':deepcopy(tree)}
            if '/contents/' in path:
                self.calls.append(path)
                p=path.split('/contents/')[1].split('?')[0]
                return {'type':'file','path':p,'sha':'0'*40 if p in invalid else self.blob}
            return self.api(path,intent)
        verify=native_source_effect_verifier(canonical_read_routes(api))
        out=verify(a,i,c)
        self.assertEqual(out.kind,'OBSERVED')
        self.assertEqual(out.progress['source_modes'][paths[0]],'100755')
        self.assertEqual(len([p for p in self.calls if '/contents/' in p]),47)
        self.assertEqual(len([p for p in self.calls if '/commits/' in p]),1)
        for fail in ('truncated',paths[-1]):
            invalid.add(fail);self.calls.clear()
            self.assertEqual(verify(a,i,c).kind,'UNKNOWN')
            self.assertFalse(any('/actions/' in p for p in self.calls))
            invalid.clear()
        self.changed[-1]=deepcopy(self.changed[0])
        self.assertEqual(verify(a,i,c).kind,'UNKNOWN')
        self.changed[-1]={'filename':paths[-1],'status':'added','sha':self.blob}
        self.changed.pop()
        self.assertEqual(verify(a,i,c).kind,'UNKNOWN')
        a['work_paths']=[f'scripts/x{n}.py' for n in range(65)]
        c['source_files']={p:self.blob for p in a['work_paths']}
        i['payload_digest']=digest(a);self.calls.clear()
        self.assertEqual(verify(a,i,c).kind,'UNKNOWN');self.assertFalse(self.calls)

    def test_claimed_parent_cannot_be_returned_as_new_commit(self):
        a,i,c=self.mutation();c['source_revision']=self.base
        self.assertEqual(self.verify(a,i,c).kind,'UNKNOWN');self.assertFalse(self.calls)


class HistoricalIntegrationReadbackTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get('CU445_RECOVER_ORIGINAL')=='1',
                         'explicit one-time historical integration original readback')
    def test_actual_original_47_files_and_ci(self):
        import json,time,zipfile
        from pathlib import Path
        from cu40_next_adapters import bounded_gh_runner
        from scripts.chat_cu_continuation import api_read
        rev='d49b8f3bc8e8df61c94ffbc08835fdf9330e1aea'
        base='b041c2a65910630d1e0d4b2acafa4283fc1a4988'
        prefix='repos/G-ACE-inc/server-core/'
        deadline=time.monotonic()+180
        records={}
        def read(path,intent):
            if path not in records:
                records[path]=api_read(path,run=bounded_gh_runner(deadline))
            return deepcopy(records[path])
        original=read(prefix+'commits/'+rev+'?per_page=100',{})
        files={row['filename']:row['sha'] for row in original['files']}
        self.assertEqual(len(files),47)
        self.assertEqual(digest(files),'2318d19c9247f766285afc4ec80a2047ea1bda5327e08d20d167d54442ba1d54')
        checks=[{'workflow_path':'.github/workflows/'+path,'event':'push','required_jobs':[job],
                 'run_id':rid,'run_attempt':1} for path,job,rid in [
            ('github-project-control-verify.yml','verify',49470100718),
            ('project-control-runtime-readback-command-verify.yml','windows-parser',49470100701),
            ('server-core-guard.yml','guard',49470100675)]]
        candidate={'source_revision':rev,'source_files':files,'required_ci':checks}
        self.assertEqual(digest(candidate),'188e13a3d5dc930b4e0afb6b539e5dcb2251d00be4f21cc9c0e5243c577e0669')
        action={'effect':'mutate','source_revision':base,'work_paths':sorted(files),
                'work_kind':'IMPLEMENTATION_TOOL','runtime_route':None,
                'verification_route':'native_effect_readback',
                'required_ci':[{k:v for k,v in c.items() if k not in ('run_id','run_attempt')} for c in checks]}
        intent={'id':'next-73a90c2cf2a54f48b17cbd5ea93b27ea','payload_digest':digest(action)}
        out=native_source_effect_verifier(canonical_read_routes(read))(action,intent,candidate)
        self.assertEqual(out.kind,'OBSERVED',out.detail)
        self.assertEqual(out.progress['source_modes']['scripts/servercore_dev_job_host_bootstrap.py'],'100755')
        self.assertEqual(len([p for p in records if '/contents/' in p]),47)
        # Public GitHub source and original CI metadata only; no private state.
        destination=Path(os.environ['RUNNER_TEMP'])/'cu445-original-readback.zip'
        with zipfile.ZipFile(destination,'w',compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr('original-api.json',json.dumps(records,ensure_ascii=False))
            for name in ('cu40_next_adapters.py','cu40_next_runtime.py'):
                z.write(Path(__file__).parent/name,name)
            z.writestr('result.json',json.dumps({'historical_candidate':candidate,'observation':out.__dict__,
                        'verifier_revision':os.environ['GITHUB_SHA'],'read_count':len(records)}))
        print('CU445_HISTORICAL_ORIGINAL_READBACK',rev,47,out.kind,len(records))


class ScopedNativeAcceptanceTests(unittest.TestCase):
    """Test only decision semantics; live Host proof is not a fixture PASS."""
    def setUp(self):
        import cu40_next_adapters as a
        from unittest.mock import patch
        self.a=a; self.goal=a._NATIVE_RECOVERY_GOAL
        self.requirements={k:{'status':'MISSING','description':'Isolated actual product contribution only, not formal acceptance'} for k in a._NATIVE_RECOVERY_REQUIREMENTS}
        scope={'current':'https://github.com/G-ACE-inc/server-core/issues/445','intent':a._NATIVE_RECOVERY_SCOPE}
        mapping={}; intents={}; candidates={}; observations={}; self.profiles={}; self.rows=[]
        for i,(name,(identifier,_,revision)) in enumerate(a._NATIVE_RECOVERY_ACTIONS.items()):
            action={'name':name,'requirements':list(self.requirements)};sha=digest(action);url='https://github.com/G-ACE-inc/server-core/commit/'+revision
            self.profiles[name]=(identifier,sha,revision);mapping[name]=action
            intents[name]={'id':identifier,'state':'OBSERVED','payload_digest':sha}
            candidates[name]={'goal_identity':self.goal,'operation_id':identifier,'action_digest':sha,'result':{'source_revision':revision}}
            observations[name]={'id':identifier,'kind':'OBSERVED','revision':revision,'evidence':url,'detail':'verified'}
            self.rows.append({'action':name,'operation_id':identifier,'revision':revision,'kind':'OBSERVED','evidence':url})
        self.state={'goal_identity':self.goal,'owner_current':scope['current'],'goal':{'scope':scope,'objective':scope['intent'],'requirements':self.requirements,'actions':mapping},'turn':{'completed_actions':list(mapping),'pending_actions':{}},'intents':intents,'candidates':candidates,'observations':observations}
        self.lost={'actual_subprocess':True,'same_revision':True,'reconnected_revision':14,'pending':{},'formal_verified_complete':False,'full_observed':self.rows,'fault_injection':'POST_SUBPROCESS_RESPONSE_DISCARD','calls':['resume-existing','status'],'lost_revision':[14],'terminal_event':self.rows[-1]}
        self.stale={'actual_stale_child_calls':['resume-existing','status'],'original_direct_revision':14,'pause_refusal_calls':['resume-existing'],'original_stale_error':{'original_error':'NATIVE_CONSUMER_COMMAND_STALE','original_operation':'resume-existing','replayed':False},'protected_writer_activated':False,'formal_acceptance':False}
        self.saved={'actual_subprocess':True,'candidate_preexisting':True,'request_identity_matched':True,'reconciled':True,'submitted':False,'calls':['status','resume-existing'],'pending_cleared':True,'wrong_request_no_mutation':True,'operation_id_unchanged':True,'formal_acceptance':False,'operation_id':'next-11a099b240d14e568212e761bfd83bbd','canary_goal':'322c982fb61fd09e50f1077f449c720fe0e9f13e5b36a6c296b242736edb11c8','prior_negative_run':49264518377,'original_private_artifact':16740161713,'terminal':{'operation_id':'next-11a099b240d14e568212e761bfd83bbd','kind':'OBSERVED'},'audit':{'goal_identity':self.goal}}
        self.patch=patch.object(a,'_NATIVE_RECOVERY_ACTIONS',self.profiles);self.patch.start();self.addCleanup(self.patch.stop)
        self.original_patch=patch.object(a,'_NATIVE_RECOVERY_ORIGINALS',{k:v for k,v in a._NATIVE_RECOVERY_ORIGINALS.items() if k!='saved_reconcile'});self.original_patch.start();self.addCleanup(self.original_patch.stop)
    def verify(self,action,intent,candidate):
        row=self.state['observations'][action['name']]
        return Observation('OBSERVED',row['evidence'],row['revision'],row['detail'])
    def original(self,locator):
        if locator==self.a._NATIVE_RECOVERY_ORIGINALS['lost_reply']:return self.lost
        if locator==self.a._NATIVE_RECOVERY_ORIGINALS['stale_reply']:return self.stale
        return self.saved
    def facts(self):return self.a._native_recovery_facts(self.state,self.verify,self.original)
    def test_actual_effect_count_is_not_full_semantic_acceptance(self):
        self.assertEqual(set(self.facts()),{'T19','T20'})
    def test_unrelated_or_changed_scope_and_pending_are_rejected(self):
        self.state['goal']['requirements']['A06']['description']='changed'
        self.assertEqual(self.facts(),{})
        self.state['goal']['requirements']['A06']['description']='Isolated actual product contribution only, not formal acceptance'
        self.state['turn']['pending_actions']={'other':'next-x'}
        self.assertEqual(self.facts(),{})
    def test_lost_reply_requires_exact_terminal_and_no_replay(self):
        self.lost['calls'].append('resume-existing')
        self.assertEqual(set(self.facts()),{'T19'})
        self.lost['full_observed']=self.rows[:-1]
        self.assertEqual(self.facts(),{})
    def test_saved_reconcile_is_independent_and_negative_conditions_required(self):
        from unittest.mock import patch
        with patch.dict(self.a._NATIVE_RECOVERY_ORIGINALS,{'saved_reconcile':(1,'test','test','test')}):
            self.assertEqual(set(self.facts()),set(self.requirements))
            self.saved['submitted']=True
            self.assertEqual(set(self.facts()),{'T19','T20'})
    def test_source_readback_failure_does_not_accept(self):
        self.assertEqual(self.a._native_recovery_facts(self.state,lambda *_:Observation('UNKNOWN'),self.original),{})


class BoundSemanticResolutionTests(unittest.TestCase):
    def test_dynamic_bindings_reject_changed_or_unauthorized_requirements(self):
        from cu40_next_adapters import bound_isolated_semantic_resolver
        req={'status':'MISSING','description':'original behavior'}
        state={'goal':{'requirements':{'arbitrary-id':req},'actions':{'actual':{'requirements':['arbitrary-id']}}},'turn':{'completed_actions':['actual']},'mapping_history':[],'observations':{}}
        entry={'requirement_sha256':digest(req),'condition':'actual original','verifier':'trusted'}
        inventory={'arbitrary-id':entry};allow=[True];calls=[]
        def semantic(condition,s):
            calls.append(condition);return Observation('OBSERVED','https://github.com/example/example/issues/1','a'*40,'semantic fixture')
        resolve=bound_isolated_semantic_resolver(lambda s:inventory,lambda *a:allow[0],{'trusted':semantic})
        v=resolve(state)['arbitrary-id'];self.assertEqual(v(req,state).kind,'OBSERVED')
        changed=deepcopy(state);changed['goal']['requirements']['arbitrary-id']['description']='different'
        self.assertEqual(resolve(changed),{});self.assertEqual(v(changed['goal']['requirements']['arbitrary-id'],changed).kind,'UNKNOWN')
        allow[0]=False;self.assertEqual(v(req,state).kind,'UNKNOWN');self.assertEqual(len(calls),1)
        allow[0]=True;state['mapping_history']=[{'retired':['actual']}];self.assertEqual(v(req,state).kind,'UNKNOWN')


class CommittedUnittestOriginalTests(unittest.TestCase):
    def test_exact_one_or_two_line_unittest_result(self):
        from cu40_next_adapters import committed_unittest_passed
        stamp='2026-12-14T12:18:14.6652220Z '
        header='test_pinned (scripts.example.Tests.test_pinned)'
        doc='Real child processes must not run after a reused checkout loses its pin.'
        source='class Tests:\n    def test_pinned(self):\n        """'+doc+'"""\n        pass\n'
        self.assertTrue(committed_unittest_passed(stamp+header+' ... ok\n','test_pinned'))
        self.assertTrue(committed_unittest_passed(stamp+header+'\n'+stamp+doc+' ... ok\n','test_pinned',source.encode()))
        for log in [header+'\nOther test ... ok',header+'\n'+doc+' ... FAIL',header+'\nintervening output\n'+doc+' ... ok',
                    header+' ... ok\n'+header+' ... FAIL','prefix '+header+' ... ok',
                    'test_other (scripts.example.Tests.test_other) ... ok\n'+header]:
            self.assertFalse(committed_unittest_passed(log,'test_pinned',source.encode()),log)
        self.assertFalse(committed_unittest_passed(header+'\n'+doc+' ... ok','test_pinned'))
        self.assertFalse(committed_unittest_passed(header+'\n'+doc+' ... ok','test_pinned',(source+source).encode()))


class ChatProgressPresentationTests(unittest.TestCase):
    def _native(self):
        from cu40_next_parallel import LABELS
        def row(slot, action, state, op, terminal=False):
            return {'goal_identity':'goal','snapshot_revision':7,'slot':slot,
                    'action':action,'state':state,'operation_id':op,
                    'terminal_notification':terminal,'verdict':'VERIFIED',
                    'evaluation_scope':'ISOLATED','observed_at':'2026-12-15T05:00:00Z',
                    'locator':'isolated-sha256:'+'a'*64,
                    'dispatch_verdict':'VERIFIED_RUN_OBSERVED','execution_verdict':'VERIFIED',
                    'line':f"{LABELS[state][0]} {slot}：{action} — {LABELS[state][1]}"}
        rows=[row('A','old','COMPLETE','old-op',True),
              row('A','new','WAITING','new-op'),row('B','blocked','BLOCKED',None),
              row('C','planned','NOT_STARTED',None)]
        return {'goal_identity':'goal','snapshot_revision':7,'work':[{'action':'new'}],
                'external_evaluation':{'rows':rows,'implementation_overlap':{'verdict':'UNKNOWN'},
                                       'development_overlap':{'verdict':'VERIFIED'}},
                'dispatch_start_events':[{'slot':'A','action':'new','operation_id':'new-op',
                                         'locator':rows[1]['locator'],'event':'REFILL_STARTED'}]}

    def test_chat_progress_preserves_original_packet(self):
        from copy import deepcopy
        from cu40_next_parallel import render_chat_progress
        n=self._native(); before=deepcopy(n)
        text=render_chat_progress(n,goal_identity='goal',snapshot_revision=7)
        self.assertEqual(n,before)
        self.assertIn('並列作業状況｜Rev7｜隔離',text)
        self.assertIn('12/15 14:00:00 JST',text)
        self.assertIn('A：new',text)
        self.assertIn('B：blocked',text)
        self.assertIn('C：planned',text)
        self.assertIn('実装並列：未確認／開発並列：照合済み',text)

    def test_chat_progress_refill_and_archived(self):
        from cu40_next_parallel import render_chat_progress
        n=self._native()
        t=render_chat_progress(n,goal_identity='goal',snapshot_revision=7)
        self.assertLess(t.index('前作業：old'),t.index('▶️ 次作業開始'))
        self.assertLess(t.index('▶️ 次作業開始'),t.index('⏳ 結果待ち'))
        a=render_chat_progress(n,goal_identity='goal',snapshot_revision=7,archived=True)
        self.assertIn('保存原本（現在の稼働ではない）',a)
        self.assertNotIn('▶️',a);self.assertNotIn('⏳ 結果待ち',a)
        n['dispatch_start_events'][0]['operation_id']='wrong'
        self.assertNotIn('▶️',render_chat_progress(n,goal_identity='goal',snapshot_revision=7))

    def test_chat_progress_uncertain_evidence(self):
        from cu40_next_parallel import render_chat_progress
        n=self._native(); rows=n['external_evaluation']['rows']
        rows[1]['locator']='invalid'
        t=render_chat_progress(n,goal_identity='goal',snapshot_revision=7)
        self.assertIn('❓ 状態未確認',t);self.assertNotIn('▶️',t)
        self.assertNotIn('⏳ 結果待ち',t)
        self.assertIn('Rev未確認',render_chat_progress(n,goal_identity='other',snapshot_revision=7))
        rows.append(dict(rows[1]))
        self.assertIn('割当又は表示原本未確定',render_chat_progress(n,goal_identity='goal',snapshot_revision=7))
