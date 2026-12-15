"""Owner receipt semantics: actual ZIP bytes, isolated fixture authority only."""
import hashlib,json,tempfile,unittest,zipfile
from pathlib import Path
from copy import deepcopy
from cu40_next_adapters import owner_original_output,owner_readback_spec,owner_readback_verifier
from cu40_next_runtime import Observation,Route,digest

OWNER='https://github.com/G-ACE-inc/server-core/issues/445'
REV='a'*40
RID='req_'+'1'*24
SESSION='req_'+'2'*24
REPO='G-ACE-inc/server-core'

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.zip=Path(self.tmp.name)/'output.zip'
        self.record={'request_id':RID,'session':SESSION,'repository':REPO,'project_item':'PVTI_fixture','base_sha':REV,'candidate_binding_sha256':'b'*64,'workspace_head':REV,'stdout':'test output\n','changed':[' M example.py'],'job_exit':0,'timed_out':False,'output_limit_exceeded':False,'workspace_budget_exceeded':False,'stdout_truncated':False,'stderr_truncated':False}
        self.facts={k:self.record[k] for k in ('request_id','session','repository','project_item','base_sha','candidate_binding_sha256','workspace_head','changed')}
        self.facts['stdout_sha256']=hashlib.sha256(self.record['stdout'].encode()).hexdigest()
        self.action={'owner_current':OWNER,'verification_route':'owner_execution_readback','owner_readback':{'kind':'dev_job','facts':self.facts},'host_request':{'fixture':True}}
    def original(self,record,raw=None):
        raw=json.dumps(record).encode() if raw is None else raw
        with zipfile.ZipFile(self.zip,'w') as z:z.writestr('stdout.txt',raw);z.writestr('stderr.txt',b'')
        return {'streams':{'stdout':{'bytes':len(raw),'chars':len(raw.decode()),'sha256':hashlib.sha256(raw).hexdigest()},'stderr':{'bytes':0}}}
    def test_exact_original_dev_job_facts(self):
        result=owner_original_output(self.action,self.zip,self.original(self.record))
        self.assertEqual(result['kind'],'dev_job');self.assertEqual(result['facts_sha256'],digest(self.facts));self.assertFalse(result['formal_acceptance'])
    def test_wrong_session_revision_output_and_nonzero_rejected(self):
        for key,value in [('session','req_'+'3'*24),('base_sha','f'*40),('stdout','different'),('job_exit',1),('stdout_truncated',True),('changed',[])]:
            record={**self.record,key:value};self.assertIsNone(owner_original_output(self.action,self.zip,self.original(record)),key)
    def test_original_stream_hash_and_duplicate_fields(self):
        proof=self.original(self.record);proof['streams']['stdout']['sha256']='0'*64
        self.assertIsNone(owner_original_output(self.action,self.zip,proof))
        raw=b'{"request_id":"fake",'+json.dumps(self.record).encode()[1:]
        self.assertIsNone(owner_original_output(self.action,self.zip,self.original(None,raw)))
    def test_service_deploy_original_requires_live_identity(self):
        facts={'request_id':RID,'repository':REPO,'service':'fixture','source_sha':REV,'compose_digest':'c'*64,'compose_override_digests':[],'container_id':'d'*12,'created_image':'2026-12-11T01:23:45.123456789Z|sha256:'+'e'*64,'http_health':'HTTP_200'}
        action={'owner_current':OWNER,'verification_route':'owner_deploy_readback','owner_readback':{'kind':'service_deploy','facts':facts}}
        record={**facts,'state':'SERVICE_DEPLOY_PASS','after':{'container_id':facts['container_id'],'created_image':facts['created_image']}}
        self.assertIsNotNone(owner_original_output(action,self.zip,self.original(record)))
        record['after']['created_image']='2026-12-11T01:23:45.123456789Z|sha256:'+'0'*64
        self.assertIsNone(owner_original_output(action,self.zip,self.original(record)))
        record={'state':'SERVICE_DEPLOY_PASS'};self.assertIsNone(owner_original_output(action,self.zip,self.original(record)))
        facts['created_image']='sha256:'+'e'*64;self.assertIsNone(owner_readback_spec(action))
    def test_placement_does_not_become_admission(self):
        facts={'owner_current':OWNER,'project_item_id':'PVTI_fixture','mutation_owner':'GPT_CHAT','change_unit':'CU445','branch':'feat/cu445-next-agent-loop','head':REV,'placement_realpath':'/fixture/.worktrees/cu445','canonical_parent_realpath':'/fixture'}
        action={'owner_current':OWNER,'verification_route':'owner_placement_readback','owner_readback':{'kind':'candidate_placement','facts':facts}}
        record={'state':'CURRENT_AND_ISOLATED_PLACEMENT_VERIFIED','candidate_source_verified':True,'dispatch_authorized':False,'placement':facts,'protected_writer_admitted':False}
        self.assertEqual(owner_original_output(action,self.zip,self.original(record))['kind'],'candidate_placement')
        admission={'owner_current':OWNER,'project_item':'PVTI_fixture','mutation_owner':'GPT_CHAT','change_unit':'CU445','repository':REPO,'root':'/fixture/.worktrees/cu445','branch':facts['branch'],'expected_sha':REV,'session':SESSION,'candidate_binding_sha256':'b'*64,'owner_revision':'c'*40,'policy_sha256':'d'*64}
        action['owner_readback']={'kind':'dev_job_admission','facts':admission}
        self.assertIsNone(owner_original_output(action,self.zip,self.original(record)))
        record={**admission,'state':'REGISTERED_DEV_JOB_READBACK','dispatch_authorized':False,'protected_writer_admitted':False}
        self.assertEqual(owner_original_output(action,self.zip,self.original(record))['kind'],'dev_job_admission')
        record['protected_writer_admitted']=True
        self.assertIsNone(owner_original_output(action,self.zip,self.original(record)))
    def test_no_owner_authority_or_packet_no_positive(self):
        calls=[];route=Route(lambda a,i:calls.append(a) or Observation('OBSERVED',OWNER,REV))
        verifier=owner_readback_verifier(route,lambda a,i:False)
        intent={'id':'next-'+'1'*32,'payload_digest':digest(self.action),'prepared_host':{'request_id':RID}}
        self.assertEqual(verifier(self.action,intent,{}).kind,'UNKNOWN');self.assertFalse(calls)
        verifier=owner_readback_verifier(route,lambda a,i:True)
        intent.pop('prepared_host');self.assertEqual(verifier(self.action,intent,{}).detail,'OWNER_ORIGINAL_PACKET_REQUIRED');self.assertFalse(calls)
        bad=deepcopy(self.action);bad['owner_readback']['facts']={'state':'PASS'}
        self.assertIsNone(owner_readback_spec(bad))

    def test_legacy_owner_verifier_requires_separate_authority(self):
        calls=[];action=dict(self.action);action.pop('host_request');intent={'id':'next-'+'1'*32,'payload_digest':digest(action)}
        fallback=lambda a,i,c:calls.append(a) or Observation('OBSERVED',OWNER,REV)
        route=Route(lambda a,i:Observation('UNKNOWN'))
        self.assertEqual(owner_readback_verifier(route,lambda a,i:False,fallback=fallback)(action,intent,{}).kind,'UNKNOWN');self.assertFalse(calls)
        self.assertEqual(owner_readback_verifier(route,lambda a,i:True,fallback=fallback)(action,intent,{}).kind,'OBSERVED');self.assertEqual(len(calls),1)

    def test_owner_local_original_reuses_semantic_criteria_without_candidate_proof(self):
        from cu40_next_adapters import owner_local_original_verifier
        a=deepcopy(self.action);a.pop('host_request');a.update(effect='observe',source_revision=REV)
        i={'id':'next-'+'1'*32,'payload_digest':digest(a)};calls=[]
        def read(a,i,auth):
            calls.append(i['id']);self.assertTrue(auth(a,i))
            return {'record':deepcopy(self.record),'source_revision':REV}
        verify=owner_local_original_verifier(read,lambda *args:True)
        o=verify(a,i,{})
        self.assertEqual(o.kind,'OBSERVED');self.assertEqual(o.revision,REV)
        self.assertEqual(o.evidence,'owner-ledger-sha256:'+digest(self.record))
        self.assertEqual(o.progress['facts_sha256'],digest(self.facts));self.assertFalse(o.progress['formal_acceptance'])
        self.assertNotIn('stdout',o.progress);self.assertEqual(calls,[i['id']])
        self.assertEqual(verify(a,i,{'state':'PASS'}).kind,'UNKNOWN');self.assertEqual(len(calls),1)
        self.record['stdout']='tampered';self.assertEqual(verify(a,i,{}).kind,'UNKNOWN')

    def test_owner_local_scope_and_authority_failure_never_dispatch(self):
        from cu40_next_adapters import owner_local_original_verifier
        a=deepcopy(self.action);a.pop('host_request');a.update(effect='observe',source_revision=REV)
        i={'id':'next-'+'1'*32,'payload_digest':digest(a)};calls=[]
        def read(*args):calls.append('read');return {'record':self.record,'source_revision':REV}
        self.assertEqual(owner_local_original_verifier(read,lambda *a:False)(a,i,{}).kind,'UNKNOWN');self.assertFalse(calls)
        auth=iter((True,False));self.assertEqual(owner_local_original_verifier(read,lambda *a:next(auth))(a,i,{}).detail,'OWNER_READBACK_AUTHORITY_CHANGED')
        a['effect']='mutate';self.assertEqual(owner_local_original_verifier(read,lambda *a:True)(a,{**i,'payload_digest':digest(a)},{}).kind,'UNKNOWN')
        self.assertEqual(len(calls),1)
        a['effect']='observe';a['source_revision']='f'*40
        self.assertEqual(owner_local_original_verifier(read,lambda *a:True)(a,{**i,'payload_digest':digest(a)},{}).detail,'OWNER_LOCAL_SOURCE_REVISION_MISMATCH')

    def test_successor_requires_actual_observed_predecessor_and_exact_original(self):
        from cu40_next_adapters import bind_owner_successor
        from cu40_next_runtime import Conflict
        from types import SimpleNamespace
        from unittest.mock import Mock
        rt=Mock();rt._load.return_value={'revision':5,'goal_identity':'a'*64,'goal':{'actions':{'read':{'effect':'observe','depends_on':['producer']}}},'intents':{},'observations':{},'turn':{'blocked_actions':{}}}
        with self.assertRaisesRegex(Conflict,'PREDECESSOR_UNVERIFIED'):
            bind_owner_successor(rt,5,action_name='read',producer_name='producer',kind='dev_job',facts={},source_revision='a'*40,original_reader=Mock(),mapping_authorizer=Mock())
        rt.replan_dependency.assert_not_called()

    def test_successor_binds_exact_original_and_keeps_existing_dependency(self):
        from cu40_next_adapters import bind_owner_successor
        from cu40_next_runtime import Conflict
        from unittest.mock import Mock
        rt=Mock();rt.routes={'owner_execution_readback':Route(lambda *a:None)}
        rt._load.return_value={'revision':5,'goal_identity':'a'*64,'goal':{'actions':{'read':{'effect':'observe','owner_current':OWNER,'depends_on':['producer'],'source_revision':'f'*40,'requirements':['A01']}}},'intents':{'producer':{'id':'next-'+'1'*32,'state':'OBSERVED','prepared_host':{'request_id':RID}}},'observations':{'producer':{'id':'next-'+'1'*32,'kind':'OBSERVED','evidence':OWNER}},'turn':{'blocked_actions':{}}}
        args=dict(action_name='read',producer_name='producer',kind='dev_job',facts=self.facts,source_revision=REV,original_reader=lambda *a:{'record':self.record,'source_revision':REV},mapping_authorizer=lambda *a:True)
        bind_owner_successor(rt,5,**args);kw=rt.replan_dependency.call_args.kwargs
        self.assertEqual(kw['replaced_action'],'read');self.assertEqual(kw['replacement']['depends_on'],['producer']);self.assertEqual(kw['replacement']['source_revision'],REV);self.assertEqual(kw['replacement']['runtime_route'],'owner_execution_readback')
        with self.assertRaisesRegex(Conflict,'REQUEST_MISMATCH'):bind_owner_successor(rt,5,**{**args,'facts':{**self.facts,'request_id':'req_'+'3'*24}})
        with self.assertRaisesRegex(Conflict,'ORIGINAL_UNVERIFIED'):bind_owner_successor(rt,5,**{**args,'original_reader':lambda *a:{'record':{**self.record,'stdout':'bad'},'source_revision':REV}})
        self.assertEqual(rt.replan_dependency.call_count,1)

    def test_owner_effect_binding_separates_receipt_from_semantic_verification(self):
        from cu40_next_adapters import bind_owner_host_effect
        from cu40_next_runtime import Conflict
        from unittest.mock import Mock
        rt=Mock();rt.installed_revision=REV
        scope={'current':OWNER,'intent':'approved fixture'}
        effect={'effect':'mutate','owner_current':OWNER,'intent':scope['intent'],'depends_on':['pre'],'resources':['repo:g-ace-inc/server-core'],'requirements':['T10'],'runtime_route':None,'verification_route':'owner_execution_readback','source_revision':'f'*40}
        read={'effect':'observe','verification_route':'owner_execution_readback','depends_on':['write'],'requirements':['T11']}
        turn={'scope':scope,'mutation_scope':'routine_fix','blocked_actions':{}}
        saved={'revision':5,'phase':'ACTIVE','goal_identity':'a'*64,'goal':{'actions':{'write':effect,'read':read}},'intents':{},'turn':turn}
        rt._load.return_value=saved
        d={'chat_decision_checkpoint':{'scope':scope,'mutation_scope':'routine_fix','profile':'GPT_CHAT','phase':'START','remaining_actions':['write']},'bounded_host_request':{'enabled':True,'command_id':'host.command','repository':REPO,'expected_sha':REV,'parallel_resources':effect['resources']},'gitops_request':{'enabled':False},'source_reflect_request':{'enabled':False}}
        approved=[];args=dict(action_name='write',verification_name='read',source_revision=REV,draft=d,language='python',source='print(1)',authority_evidence=OWNER,mapping_authorizer=lambda b:approved.append(b) or True)
        with self.assertRaisesRegex(Conflict,'MAPPING_UNAUTHORIZED'):bind_owner_host_effect(rt,5,**{**args,'mapping_authorizer':lambda *a:False})
        with self.assertRaisesRegex(Conflict,'HOST_CONTRACT_INVALID'):bind_owner_host_effect(rt,5,**{**args,'source':'if :'})
        saved['intents']['write']={'id':'next-'+'a'*32}
        with self.assertRaisesRegex(Conflict,'STAGE_NOT_BINDABLE'):bind_owner_host_effect(rt,5,**args)
        saved['intents'].clear();rt.replan_dependency.assert_not_called()
        bind_owner_host_effect(rt,5,**args);kw=rt.replan_dependency.call_args.kwargs;new=kw['replacement']
        self.assertEqual(new['depends_on'],['pre']);self.assertEqual(new['requirements'],['T10']);self.assertEqual(new['verification_route'],'prepared_host_receipt');self.assertNotIn('owner_readback',new)
        self.assertEqual(approved[0]['new_mapping_sha256'],digest(new));self.assertEqual(approved[0]['semantic_mapping_sha256'],digest(read));self.assertEqual(approved[0],approved[1]);self.assertEqual(d['chat_decision_checkpoint']['remaining_actions'],['write'])

    def test_external_evaluation_consumes_owner_local_verifier_result_not_work_receipt(self):
        from datetime import datetime,timezone
        from cu40_next_adapters import owner_local_original_verifier
        from cu40_next_parallel import evaluate_progress
        a=deepcopy(self.action);a.pop('host_request');a.update(effect='observe',source_revision=REV,resources=['r'])
        i={'id':'next-'+'1'*32,'payload_digest':digest(a),'state':'OBSERVED'}
        result=owner_local_original_verifier(lambda *args:{'record':self.record,'source_revision':REV},lambda *args:True)(a,i,{})
        self.assertEqual(result.kind,'OBSERVED')
        o={**result.__dict__,'id':i['id'],'observed_at':datetime.now(timezone.utc).isoformat()}
        s={'goal':{'actions':{'read':a}},'goal_identity':'a'*64,'revision':5,'turn':{'pending_actions':{},'completed_actions':['read']},'intents':{'read':i},'observations':{'read':o}}
        rows=[{'slot':'A','action':'read','operation_id':i['id'],'state':'COMPLETE','line':'complete'}]
        def row(isolated=False):return evaluate_progress(s,rows,{},isolated=isolated)['rows'][0]
        ev=row();self.assertEqual(ev['verdict'],'VERIFIED');self.assertEqual(ev['evidence_kind'],'OWNER_LOCAL_ORIGINAL');self.assertEqual(ev['locator'],result.evidence)
        self.assertEqual(ev['execution_verdict'],'UNKNOWN');self.assertEqual(ev['dispatch_verdict'],'UNKNOWN')
        self.assertEqual(row(True)['verdict'],'UNKNOWN')
        o['progress']={**o['progress'],'operation_id':'other'}
        self.assertEqual(row()['verdict'],'MISMATCH')
        o['progress']=None;self.assertEqual(row()['verdict'],'MISMATCH')
