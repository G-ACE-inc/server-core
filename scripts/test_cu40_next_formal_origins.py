"""Exact original bytes and independent authority; not actual formal acceptance."""
import base64,hashlib,unittest
from copy import deepcopy
from cu40_next_formal import canonical_condition_text,with_canonical_origins,FormalAudit,GROUP_COUNTS
from cu40_next_runtime import Conflict,Observation

REPO='G-ACE-inc/server-core';ROOT='https://github.com/'+REPO+'/';REV='a'*40;PATH='docs/CU445_AGENT_LOOP_DESIGN.md';SOURCE=ROOT+'blob/'+REV+'/'+PATH+'#L2-L2';OWNER=ROOT+'issues/445'
class Tests(unittest.TestCase):
    def setUp(self):
        self.raw='first\n原文\nthird\n'.encode();self.blob=hashlib.sha1(b'blob '+str(len(self.raw)).encode()+b'\0'+self.raw).hexdigest();self.calls=[]
        self.inventory={'owner_current':OWNER,'groups':{}};self.verifiers={}
        for group,n in GROUP_COUNTS.items():
            prefix={'additional_acceptance':'A','formal_verification':'V'}.get(group,'fixture-')
            self.inventory['groups'][group]=[{'id':f'{prefix}{i:02}','source':SOURCE,'approved_text_sha256':hashlib.sha256('原文\n'.encode()).hexdigest()} for i in range(1,(n or 1)+1)]
            for row in self.inventory['groups'][group]:self.verifiers[group+':'+row['id']]=lambda r,s,d:Observation('UNKNOWN',detail='NO_REAL_SEMANTIC_VERDICT')
        self.expected_inventory=deepcopy(self.inventory)
        self.snapshot={'owner_current':OWNER,'revision':1,'goal_identity':'a'*64,'goal_digest':'b'*64,'mapping_digest':'c'*64,'acceptance_evidence':{},'observations':{}}
    def api(self,path):
        self.calls.append(path)
        if '/contents/' in path:return {'type':'file','path':PATH,'sha':self.blob}
        if '/git/blobs/' in path:return {'sha':self.blob,'encoding':'base64','content':base64.b64encode(self.raw).decode()}
        if path.endswith('/issues/comments/123'):return {'id':123,'issue_url':'https://api.github.com/repos/'+REPO+'/issues/445','html_url':OWNER+'#issuecomment-123','body':'Master original\n'}
        raise AssertionError(path)
    def audit(self,authorized=True):return with_canonical_origins(FormalAudit(lambda s:deepcopy(self.inventory),lambda r,s:authorized,self.verifiers,expected_inventory_reader=lambda s:deepcopy(self.expected_inventory)),self.api)
    def test_adoption_readiness_rejects_partial_originals_and_missing_pair(self):
        from cu40_next_formal import FormalAudit
        from cu40_next_runtime import digest
        from cu40_next_adapters import OWNER_PRODUCT_PAIRS
        _,name,follow,effect,resource,req=next(p for p in OWNER_PRODUCT_PAIRS if p[0]=='adoption')
        action=dict(owner_current=OWNER,intent='fixture',effect=effect,resources=[resource],requirements=req.split(),verification_route='owner_execution_readback',depends_on=[])
        snapshot={**self.snapshot,'phase':'ACTIVE','goal':{'scope':{'current':OWNER,'intent':'fixture'},'requirements':{},'actions':{name:action}},'turn':{'completed_actions':[]},'intents':{},'mapping_history':[]}
        self.inventory['groups']['prior_acceptance']=[]
        with self.assertRaisesRegex(Conflict,'FORMAL_CANONICAL_COUNT_MISMATCH:prior_acceptance'):
            self.audit().adoption_readiness(snapshot,name)
        self.setUp()
        with self.assertRaisesRegex(Conflict,'ADOPTION_READINESS_INVENTORY_INCOMPLETE'):
            self.audit().adoption_readiness(snapshot,name)
        audit=self.audit();rows=audit.inventory(snapshot)
        # Explicit fixture proof of the criterion check, not a real acceptance.
        # Even a complete report cannot replace actual audit/trial/canary pairs.
        scopes={k:{'missing_actual_actions':[],'required_actions':[], 'deferred_actions':{name:'MASTER_ADOPTION'}} for k in rows}
        report={'inventory_sha256':digest(rows),'missing_prior_acceptance_count':0,'criterion_scopes':scopes,'verified_conditions':{},'unverified_conditions':{k:'DEFERRED_FINAL_STAGE_ONLY' for k in rows}}
        from unittest.mock import patch
        with patch.object(FormalAudit,'audit_pre_adoption',return_value=report):
            with self.assertRaisesRegex(Conflict,'ADOPTION_READINESS_PAIR_MISSING'):
                audit.adoption_readiness(snapshot,name)
            report['unverified_conditions'][next(iter(rows))]='VERIFIER_UNAVAILABLE'
            with self.assertRaisesRegex(Conflict,'ADOPTION_READINESS_CRITERION_UNVERIFIED'):
                audit.adoption_readiness(snapshot,name)

    def test_master_decision_requires_exact_canonical_authority_and_repeats_original(self):
        from cu40_next_formal import master_adoption_observation,FormalAudit
        from cu40_next_runtime import digest,checked_observation
        from cu40_next_adapters import OWNER_PRODUCT_PAIRS
        from unittest.mock import patch
        acts={};roots={}
        for kind,p,q,effect,resource,req in OWNER_PRODUCT_PAIRS:
            if kind not in ('adoption','cutover'):continue
            acts[p]=dict(owner_current=OWNER,intent='fixture',effect=effect,resources=[resource],requirements=req.split(),verification_route='owner_execution_readback',depends_on=[])
            acts[q]={**acts[p],'effect':'observe','depends_on':[p]};roots[kind]=(p,q)
        name,follow=roots['adoption'];a=acts[name]
        def make(n,num):return dict(action=n,id='next-'+num*32,state='AWAIT_ACCEPTANCE',binding={'goal_identity':self.snapshot['goal_identity']},payload_digest=digest(acts[n]),owner_formal_readback_only=True,owner_formal_adoption_only=True,owner_formal_source_revision=REV)
        i=make(name,'1');s={**self.snapshot,'phase':'ACTIVE','goal':{'scope':{'current':OWNER,'intent':'fixture'},'actions':acts},'intents':{name:i},'turn':{'pending_actions':{name:i['id']},'completed_actions':[]}}
        readiness={'preconditions_sha256':'e'*64};record={'operation_id':i['id'],'payload_digest':i['payload_digest'],'goal_identity':s['goal_identity'],'mapping_digest':s['mapping_digest'],'candidate_sha':REV,'preconditions_sha256':readiness['preconditions_sha256'],'cutover_scope':{n:digest(acts[n]) for n in roots['cutover']},'source':OWNER+'#issuecomment-123','approved_text_sha256':hashlib.sha256(b'Master original\n').hexdigest(),'decision':'APPROVE'}
        audit=self.audit();allowed=[True]
        def observe(n,ii):return master_adoption_observation(s,acts[n],ii,{},audit,installed_revision=REV,decision_reader=lambda *a:deepcopy(record),decision_authorizer=lambda *a:allowed[0],source_api=self.api)
        # The fixture only tests original binding; the real readiness evaluator
        # is separately required in the installed path.
        with patch.object(FormalAudit,'adoption_readiness',return_value=readiness):
            allowed[0]=False;self.assertEqual(observe(name,i).kind,'UNKNOWN');allowed[0]=True
            record['candidate_sha']='f'*40;self.assertEqual(observe(name,i).kind,'UNKNOWN');record['candidate_sha']=REV
            record['decision']='DENY';self.assertEqual(checked_observation(a,i,observe(name,i)).kind,'FAILED');record['decision']='APPROVE'
            first=observe(name,i);self.assertEqual(first.kind,'OBSERVED');self.assertFalse(first.progress['master_adoption']['cutover_authorized'])
            i['state']='OBSERVED';s['turn']['completed_actions'].append(name);j=make(follow,'2');s['intents'][follow]=j;s['turn']['pending_actions']={follow:j['id']};s['observations'][name]=dict(kind='OBSERVED',id=i['id'],progress=first.progress)
            self.assertEqual(observe(follow,j).kind,'OBSERVED')
            readiness['preconditions_sha256']='f'*64
            self.assertEqual(observe(follow,j).kind,'UNKNOWN')
        with patch.object(FormalAudit,'adoption_readiness',side_effect=Conflict('MISSING_ORIGINAL')):
            self.assertEqual(observe(follow,j).kind,'UNKNOWN')

    def test_exact_utf8_blob_and_line_range(self):
        cache={};self.assertEqual(canonical_condition_text(SOURCE,self.api,cache),'原文\n'.encode());self.assertEqual(canonical_condition_text(ROOT+'blob/'+REV+'/'+PATH+'#L1',self.api,cache),b'first\n');self.assertEqual(len(self.calls),2)
        with self.assertRaisesRegex(Conflict,'FORMAL_ORIGINAL_LINE_RANGE_INVALID'):canonical_condition_text(ROOT+'blob/'+REV+'/'+PATH+'#L9',self.api,cache)
        with self.assertRaisesRegex(Conflict,'FORMAL_ORIGINAL_SOURCE_UNSUPPORTED'):canonical_condition_text(ROOT+'blob/main/'+PATH,self.api)
    def test_tampered_blob_and_wrong_comment_identity(self):
        self.raw=b'changed\n'
        with self.assertRaisesRegex(Conflict,'FORMAL_ORIGINAL_BLOB_MISMATCH'):canonical_condition_text(SOURCE,self.api)
        self.assertEqual(canonical_condition_text(OWNER+'#issuecomment-123',self.api),b'Master original\n')
        with self.assertRaisesRegex(Conflict,'FORMAL_ORIGINAL_COMMENT_UNVERIFIED'):canonical_condition_text(ROOT+'issues/446#issuecomment-123',self.api)
    def test_shared_original_read_and_no_semantic_pass(self):
        audit=self.audit();rows=audit.inventory(self.snapshot);self.assertEqual(len(rows),60);self.assertEqual(len(self.calls),2)
        with self.assertRaisesRegex(Conflict,'FORMAL_CONDITIONS_UNVERIFIED'):audit.audit(self.snapshot)
    def test_cumulative_nonempty_is_not_complete_without_independent_inventory(self):
        audit=FormalAudit(lambda s:deepcopy(self.inventory),lambda *a:True,self.verifiers)
        report=audit.audit_progress(self.snapshot)
        self.assertIsNone(report['missing_inventory_counts']['cumulative_requirements'])
        with self.assertRaisesRegex(Conflict,'EXPECTED_INVENTORY_UNAVAILABLE'):
            audit.inventory(self.snapshot)
        self.assertFalse(report['formal_accepted'])

    def test_expected_inventory_detects_partial_and_substituted_cumulative_ids(self):
        row=deepcopy(self.expected_inventory['groups']['cumulative_requirements'][0])
        row['id']='second-approved-id'
        self.expected_inventory['groups']['cumulative_requirements'].append(row)
        audit=self.audit()
        report=audit.audit_progress(self.snapshot)
        self.assertEqual(report['missing_inventory_counts']['cumulative_requirements'],1)
        with self.assertRaisesRegex(Conflict,'EXPECTED_INVENTORY_INCOMPLETE'):
            audit.inventory(self.snapshot)
        self.inventory['groups']['cumulative_requirements'].append({**row,'id':'unapproved-id'})
        with self.assertRaisesRegex(Conflict,'EXPECTED_INVENTORY_MISMATCH'):
            audit.audit_progress(self.snapshot)
        self.inventory['groups']['cumulative_requirements'][-1]=row
        self.assertEqual(audit.audit_progress(self.snapshot)['missing_inventory_counts']['cumulative_requirements'],0)
        self.assertEqual(len(audit.inventory(self.snapshot)),61)

    def test_approval_and_old_twelve_remain_mandatory(self):
        with self.assertRaisesRegex(Conflict,'FORMAL_CANONICAL_AUTHORITY_UNVERIFIED'):self.audit(False).inventory(self.snapshot)
        self.assertFalse(self.calls)
        self.inventory['groups']['prior_acceptance']=[]
        with self.assertRaisesRegex(Conflict,'FORMAL_CANONICAL_COUNT_MISMATCH:prior_acceptance'):self.audit().inventory(self.snapshot)
    def test_approved_text_mismatch_not_accepted(self):
        self.inventory['groups']['prior_acceptance'][0]['approved_text_sha256']='0'*64
        with self.assertRaisesRegex(Conflict,'FORMAL_CANONICAL_AUTHORITY_UNVERIFIED'):self.audit().inventory(self.snapshot)

    def test_formal_binding_calls_real_semantic_verifier_and_rejects_missing_work(self):
        from cu40_next_formal import bind_formal_semantic_verifiers
        from cu40_next_runtime import digest
        row=self.inventory['groups']['additional_acceptance'][0];key='additional_acceptance:'+row['id'];calls=[]
        req={'description':'exact requirement'};s={**self.snapshot,'goal':{'requirements':{'A01':req},'actions':{'real':{'requirements':['A01']}}},'turn':{'completed_actions':['real']},'mapping_history':[]}
        binding={'requirement_id':'A01','condition_sha256':digest(row),'requirement_sha256':digest(req)}
        def semantic(r,s):calls.append(r);return Observation('OBSERVED',OWNER,REV)
        a=bind_formal_semantic_verifiers(lambda s:self.inventory,lambda *a:True,{key:binding},{'A01':semantic},binding_authorizer=lambda *a:True,expected_inventory_reader=lambda s:deepcopy(self.expected_inventory))
        self.assertEqual(a.verifiers[key](row,s,None).kind,'OBSERVED');self.assertEqual(calls,[req])
        s['turn']['completed_actions']=[];self.assertEqual(a.verifiers[key](row,s,None).kind,'UNKNOWN');self.assertEqual(len(calls),1)
        with self.assertRaisesRegex(Conflict,'INVENTORY_INCOMPLETE'):a.audit(s)

    def test_missing_old_twelve_does_not_prevent_other_independent_evaluation(self):
        self.inventory['groups']['prior_acceptance']=[]
        first='additional_acceptance:A01';calls=[]
        self.verifiers[first]=lambda r,s,d:calls.append(r) or Observation('OBSERVED',OWNER,REV)
        progress=self.audit().audit_progress(self.snapshot)
        self.assertEqual(progress['missing_prior_acceptance_count'],12);self.assertEqual(set(progress['verified_conditions']),{first})
        self.assertEqual(len(progress['unverified_conditions']),47);self.assertFalse(progress['formal_accepted']);self.assertFalse(progress['adoption_authorized']);self.assertEqual(len(calls),1)
        with self.assertRaisesRegex(Conflict,'FORMAL_CANONICAL_COUNT_MISMATCH:prior_acceptance'):self.audit().audit(self.snapshot)
        with self.assertRaisesRegex(Conflict,'FORMAL_CANONICAL_AUTHORITY_UNVERIFIED'):self.audit(False).audit_progress(self.snapshot)

class DeliveryOriginalTests(unittest.TestCase):
    def fixture(self,kind):
        from cu40_next_adapters import OWNER_PRODUCT_PAIRS
        from cu40_next_runtime import digest
        _,p,q,effect,resource,req=next(x for x in OWNER_PRODUCT_PAIRS if x[0]==kind)
        a=dict(owner_current=OWNER,intent='fixture',effect=effect,resources=[resource],requirements=req.split(),verification_route='owner_execution_readback',depends_on=[])
        s=dict(owner_current=OWNER,phase='ACTIVE',revision=12,goal_identity='a'*64,goal_digest='b'*64,mapping_digest='c'*64,goal={'scope':{'current':OWNER,'intent':'fixture'},'actions':{p:a,q:{**a,'effect':'observe','depends_on':[p]}}},turn={'completed_actions':[],'pending_actions':{}},intents={},observations={})
        def reserve(n,num):
            i=dict(action=n,id='next-'+num*32,state='AWAIT_ACCEPTANCE',binding={'goal_identity':s['goal_identity']},payload_digest=digest(s['goal']['actions'][n]),owner_delivery_readback_only=True,owner_delivery_kind=kind,owner_delivery_source_revision=REV)
            s['intents'][n]=i;s['turn']['pending_actions'][n]=i['id'];return i
        i=reserve(p,'1');record=dict(operation_id=i['id'],action_digest=i['payload_digest'],goal_identity=s['goal_identity'],owner_current=OWNER,source_revision=REV,kind=kind,evidence=OWNER+'#issuecomment-123',original={})
        return s,p,q,reserve,record

    def observe(self,s,n,record,*,auth=lambda *_:True,routes=None,api=lambda _:{}):
        from cu40_next_adapters import owner_delivery_original_observation
        return owner_delivery_original_observation(s,s['goal']['actions'][n],s['intents'][n],{},installed_revision=REV,original_reader=lambda *_:deepcopy(record),original_authorizer=auth,routes=routes or {},source_api=api,active_binding={})

    def test_six_roles_reject_missing_wrong_pin_and_revocation(self):
        from cu40_next_adapters import DELIVERY_ROLES
        for kind in DELIVERY_ROLES:
            with self.subTest(kind=kind):
                s,p,q,reserve,r=self.fixture(kind)
                self.assertEqual(self.observe(s,p,r).kind,'UNKNOWN')
                self.assertEqual(self.observe(s,p,{**r,'source_revision':'f'*40}).detail,'OWNER_DELIVERY_ORIGINAL_BINDING_INVALID')
                self.assertEqual(self.observe(s,p,r,auth=lambda *_:False).detail,'OWNER_DELIVERY_ORIGINAL_UNAUTHORIZED')
                self.assertEqual(self.observe(s,p,{**r,'goal_identity':'f'*64}).kind,'UNKNOWN')
                reserve(q,'2');self.assertEqual(self.observe(s,q,r).kind,'UNKNOWN')

    def test_two_host_originals_and_exact_successor(self):
        import json
        from cu40_next_runtime import Route
        s,p,q,reserve,r=self.fixture('both-hosts');apis={};hosts={};calls=[]
        for j,target in enumerate(('gserver','contabo'),1):
            rid='req_'+str(j)*24;rev=str(j)*40;raw=json.dumps({'bounded_host_request':{'host_target':target if j==1 else None,'repo_sha':REV,'repository':'seigo-gace/G-ACEserver' if j==1 else REPO}}).encode();blob=hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()
            row=dict(request_id=rid,request_blob=blob,commit_sha=rev,run_id=j,request_sha256=hashlib.sha256(raw).hexdigest(),command_sha256='c'*64,repo_sha=REV,run_attempt=1,job_id=j+10);hosts[target]=row
            apis[f'repos/{REPO}/actions/runs/{j}']=dict(id=j,head_sha=rev,run_attempt=1,status='completed',conclusion='success')
            apis[f'repos/{REPO}/actions/jobs/{j+10}']=dict(id=j+10,run_id=j,head_sha=rev,run_attempt=1,status='completed',conclusion='success')
            apis[f'repos/{REPO}/git/blobs/{blob}']=dict(sha=blob,encoding='base64',content=base64.b64encode(raw).decode())
        r['original']=dict(hosts=hosts,required_ci=[{'fixture':1}],legacy_before='d'*64,legacy_after='d'*64)
        def read(a,i):
            calls.append(a['request_id']);return Observation('OBSERVED',r['evidence'],a['source_revision'],'fixture-streams')
        def ci(a,i):return Observation('OBSERVED',r['evidence'],REV,'fixture-ci')
        routes={'existing_host_receipt':Route(read,recover=read),'ci_read':Route(ci,recover=ci)}
        def obs(n):return self.observe(s,n,r,routes=routes,api=apis.__getitem__)
        first=obs(p);self.assertEqual(first.kind,'OBSERVED',first.detail);self.assertEqual(len(calls),2);self.assertFalse(first.progress['owner_delivery']['formal_acceptance'])
        s['intents'][p]['state']='OBSERVED';s['turn']['completed_actions'].append(p);s['observations'][p]=dict(kind='OBSERVED',id=s['intents'][p]['id'],progress=first.progress);s['turn']['pending_actions'].pop(p);reserve(q,'2')
        self.assertEqual(obs(q).kind,'OBSERVED')
        apis[f'repos/{REPO}/actions/jobs/12']['status']='in_progress';self.assertEqual(obs(q).detail,'OWNER_HOST_JOB_OR_ATTEMPT_UNVERIFIED');apis[f'repos/{REPO}/actions/jobs/12']['status']='completed'
        r['original']['legacy_after']='e'*64;self.assertEqual(obs(q).kind,'UNKNOWN');r['original']['legacy_after']='d'*64
        r['evidence']=OWNER+'#issuecomment-456';self.assertEqual(obs(q).detail,'OWNER_DELIVERY_PRODUCER_ORIGINAL_MISMATCH')

    def test_consumer_requires_real_work_chain_and_distinct_freecode(self):
        from cu40_next_runtime import digest
        s,p,q,reserve,r=self.fixture('consumer')
        def work(n,j):
            a=dict(work_kind='IMPLEMENTATION_TOOL',work_paths=[n+'.py'],resources=[n]);i=dict(id='next-'+str(j)*32,payload_digest=digest(a),binding={'goal_identity':s['goal_identity']},state='OBSERVED')
            receipt=dict(operation_id=i['id'],action_digest=i['payload_digest'],kind=a['work_kind'],clock_id='fixture',started_ns=j*10,ended_ns=j*10+5,receipt_id=str(j)*64,resources=a['resources'],before={n+'.py':'a'*64},after={n+'.py':'b'*64},scope='ADMITTED_TOOL',exit_code=0)
            s['goal']['actions'][n]=a;s['intents'][n]=i;s['turn']['completed_actions'].append(n);s['observations'][n]=dict(kind='OBSERVED',id=i['id'],work_execution=receipt)
            return dict(action=n,operation_id=i['id'],goal_identity=s['goal_identity'],action_digest=i['payload_digest'],snapshot_revision=j)
        x,y,z,u,v=[work(n,j) for j,n in enumerate(('x','y','z','u','v'),3)]
        for n in ('m1','m2'):
            a={'runtime_route':'fixture'};i=dict(id=n,state='OBSERVED',payload_digest=digest(a));s['goal']['actions'][n]=a;s['intents'][n]=i;s['turn']['completed_actions'].append(n);s['observations'][n]=dict(id=n,kind='OBSERVED',dispatch_interval={'elapsed_ns':1})
        def cycle(a,b,surface,session,mechs):return dict(surface=surface,session=session,turn='same',packet=a,next_packet=b,receipt_id=s['observations'][a['action']]['work_execution']['receipt_id'],advance_actions=mechs)
        r['original']={'cycles':[cycle(x,y,'GPT_CHAT','a',['m1','m2']),cycle(y,z,'GPT_CHAT','a',[]),cycle(u,v,'FREECODE','b',[])]}
        self.assertEqual(self.observe(s,p,r).kind,'OBSERVED')
        r['original']['cycles'][1]['advance_actions']=['m1'];self.assertEqual(self.observe(s,p,r).kind,'UNKNOWN');r['original']['cycles'][1]['advance_actions']=[]
        r['original']['cycles'].pop();self.assertEqual(self.observe(s,p,r).kind,'UNKNOWN')

    def test_protected_owner_reserve_reconcile_and_refill_preserve_authority(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch,Mock
        from cu40_next_runtime import Runtime,digest
        from cu40_next_adapters import adopted_components
        from cu40_next_protected_store import ProtectedStore,local_host_identity
        from cu40_next_isolated_store import IsolatedStore
        from cu40_next_installed import InstalledRuntime,run_registered_owner_operation
        from cu40_next_current import host_projection,read_projection
        planner,gate,*_=adopted_components();s,p,q,_,_=self.fixture('both-hosts')
        g=s['goal'];g['objective']='fixture original owner route';g['requirements']={n:{'status':'MISSING','description':'fixture'} for n in g['actions'][p]['requirements']}
        for a in g['actions'].values():a['source_revision']=REV;a['runtime_route']=None
        t=dict(scope=g['scope'],phase='START',profile='GPT_CHAT',manifest_verified=True,rule_plane_read=True,current_verified=True,purpose_verified=True,cu_verified=True,purpose_cu_aligned=True,source_evidence=OWNER,mutation_scope='routine_fix',design_status='DESIGN_NOT_APPLICABLE',remaining_actions=list(g['actions']),independent_actions=[],completed_actions=[])
        with tempfile.TemporaryDirectory() as tmp,tempfile.TemporaryDirectory() as dest:
            (Path(tmp)/'.cu40-next-test-only').write_text('TEST ONLY\n');src=IsolatedStore(Path(tmp));rr=Runtime(src,OWNER,planner,{},gate=gate);start=rr.start(g,t);rr.pause(start['snapshot_revision']);paused=src.load()
            st=Path(dest).stat();binding=dict(owner_current=OWNER,project_item_id='fixture-item',mutation_owner='GPT_CHAT',change_unit='CU445',root=dest,root_device=st.st_dev,root_inode=st.st_ino,host_identity=local_host_identity(),namespace=digest(['test-only',OWNER]),writer_epoch=1,authority_evidence=OWNER)
            store=ProtectedStore(OWNER,lambda _:deepcopy(binding));allowed=[False];body={'value':'## fixture Current\n'}
            def auth(stage,mapping,intent,turn):return stage=='owner-readback' and allowed[0] and turn['pending_actions'].get(intent['action'])==intent['id']
            rt=Runtime(store,OWNER,planner,{},gate=gate,production_admission=lambda *a:True,route_authorizer=auth,resume_authorizer=lambda *a:True,installed_revision=REV,verifiers={'owner_execution_readback':lambda *a:Observation('UNKNOWN',detail='GENERIC_ROUTE_NOT_ALLOWED')})
            store.restore_initial_checkpoint(paused,authorize=lambda p:p['source_sha256']==digest(paused),validate_snapshot=rt._validate_snapshot)
            def read(o):return {'issue_url':o,'item_id':binding['project_item_id'],'current_body':body['value'],'current_body_sha256':hashlib.sha256(body['value'].encode()).hexdigest()}
            def write(o,item,expected,new):self.assertEqual(expected,read(o)['current_body_sha256']);body['value']=new
            def project():return store.reconcile_current(read,write,lambda *a:True)
            def current():
                saved=store.load();self.assertEqual(read_projection(body['value']),host_projection(saved,store.locator(saved)));return {'snapshot_sha256':digest(saved)}
            rt.resume_master(paused['revision'],{},advance=False);project();before=store.load();obj=Mock();obj.runtime=rt;obj._project.side_effect=project;obj._read_current_snapshot.side_effect=current
            def invoke(action,operation='reconcile-owner-delivery',kind='both-hosts'):
                control=dict(operation=operation,expected_revision=store.load()['revision'],action_name=action,delivery_kind=kind,original_reader=lambda *_:None,original_authorizer=lambda *_:allowed[0])
                with patch.object(InstalledRuntime,'from_registered_dev_job',return_value=obj):return run_registered_owner_operation([],owner_job=object(),session='fixture',owner_admission=lambda *a:False,owner_control=control)
            with self.assertRaisesRegex(Conflict,'UNAUTHORIZED'):invoke(p)
            self.assertEqual(store.load(),before);allowed[0]=True
            with self.assertRaisesRegex(Conflict,'MAPPING_INVALID'):invoke(p,kind='consumer')
            with self.assertRaisesRegex(Conflict,'ACTION_NOT_READY'):invoke(q)
            reserved=invoke(p,'reserve-owner-delivery');self.assertFalse(reserved['dispatch_authorized']);oid=reserved['operation_id'];self.assertFalse(list(rt._pending_entries(store.load())))
            invoke(p);self.assertEqual(store.load()['intents'][p]['id'],oid);self.assertEqual(store.load()['observations'][p]['kind'],'UNKNOWN')
            with self.assertRaisesRegex(Conflict,'NO_INDEPENDENT_VERIFIER'):rt.reconcile(store.load()['revision'],p)
            # Test plumbing only. Semantic success/failure is tested separately
            # through real adapter functions above; this mock grants nothing.
            def measured(snapshot,*a,**kw):return Observation('OBSERVED',OWNER,REV,'fixture-only',progress={'evaluated_snapshot_sha256':digest(snapshot)})
            with patch('cu40_next_adapters.owner_delivery_original_observation',side_effect=measured):
                out=invoke(p);self.assertEqual(store.load()['intents'][p]['id'],oid);self.assertEqual(store.load()['observations'][p]['kind'],'OBSERVED');self.assertIn(q,out['status']['ready_actions'])
                out=invoke(q);self.assertEqual(store.load()['observations'][q]['kind'],'OBSERVED');self.assertFalse(out['status']['verified_complete'])
            self.assertIsNone(rt._owner_delivery_verifier);obj.main.assert_not_called()

    def test_correction_uses_exact_comparison_and_no_false_effect(self):
        import json
        from cu40_next_runtime import digest
        from cu40_next_adapters import OWNER_PRODUCT_PAIRS
        from cu40_next_comparison import IDENTITY,COUNTS,TIMES,compare_original_trials
        s,p,q,reserve,r=self.fixture('correction');_,a,b,effect,resource,req=next(x for x in OWNER_PRODUCT_PAIRS if x[0]=='comparison')
        act=dict(owner_current=OWNER,intent='fixture',effect=effect,resources=[resource],requirements=req.split(),verification_route='owner_execution_readback',depends_on=[])
        s['goal']['actions'].update({a:act,b:{**act,'effect':'observe','depends_on':[a]}});s['goal']['actions'][p]['depends_on']=[b];reserve(p,'1');r['action_digest']=s['intents'][p]['payload_digest']
        def compare_set(prefix,old,new):
            inv=[];raw={}
            for j in range(3):
                for engine in ('baseline','next'):
                    ident=f'{prefix}-{j}-{engine}';ref=OWNER+'#issuecomment-'+str(200+j*2+(engine=='next'));condition={k:'a'*64 for k in IDENTITY};condition.update(start_sha=REV,model='fixture',load_band='fixture')
                    n=old if engine=='baseline' else new
                    trial=dict(pair_id=str(j),engine=engine,run_identity=ident,condition=condition,result='COMPLETE',evidence_refs=[ref],accepted_requirements=['r'],required_requirements=['r'],cost=1,**{k:n if k in ('tool_roundtrips','master_interventions') else 0 for k in COUNTS},**{k:n for k in TIMES})
                    raw[ident]=json.dumps(trial);inv.append(dict(pair_id=str(j),engine=engine,run_identity=ident,ref=ref,sha256=hashlib.sha256(raw[ident].encode()).hexdigest()))
            return dict(inventory=inv,originals=raw)
        before=compare_set('before',10,4)
        result=compare_original_trials(s,inventory_reader=lambda _:before['inventory'],original_reader=lambda row,_:before['originals'][row['run_identity']].encode(),inventory_authorizer=lambda *_:True)
        s['turn']['completed_actions'].append(b);s['intents'][b]={'id':'comparison-fixture'};s['observations'][b]={'id':'comparison-fixture','kind':'OBSERVED','progress':{'comparison':{'comparison_sha256':digest(result)}}}
        r['original']=dict(before=before,after=None,correction_action=None)
        self.assertEqual(self.observe(s,p,r).kind,'OBSERVED')
        s['observations'][b]['progress']['comparison']['comparison_sha256']='f'*64;self.assertEqual(self.observe(s,p,r).detail,'OWNER_CORRECTION_COMPARISON_UNVERIFIED')
        s['observations'][b]['progress']['comparison']['comparison_sha256']=digest(result);r['original']['after']=before;self.assertEqual(self.observe(s,p,r).detail,'OWNER_CORRECTION_EFFECT_REQUIRED')

class ProducerConnectionTests(unittest.TestCase):
    """Actual local call paths under explicit test-only authority, never Host grants."""
    def installed(self,kind,*,source_reader=None,host_sender=None,host_recoverers=None,verifier=None,work_reader=None):
        import tempfile,json
        from pathlib import Path
        from cu40_next_runtime import Runtime,digest
        from cu40_next_adapters import adopted_components
        from cu40_next_isolated_store import IsolatedStore
        from cu40_next_protected_store import ProtectedStore,local_host_identity
        from cu40_next_installed import InstalledRuntime
        from cu40_next_current import host_projection,read_projection
        s,p,q,_,_=DeliveryOriginalTests().fixture(kind);g=s['goal'];g['objective']='test-only actual producer connection';g['requirements']={k:{'status':'MISSING','description':'test-only'} for k in g['actions'][p]['requirements']}
        for a in g['actions'].values():a.update(source_revision=REV,runtime_route=None)
        t=dict(scope=g['scope'],phase='START',profile='GPT_CHAT',manifest_verified=True,rule_plane_read=True,current_verified=True,purpose_verified=True,cu_verified=True,purpose_cu_aligned=True,source_evidence=OWNER,mutation_scope='routine_fix',design_status='DESIGN_NOT_APPLICABLE',remaining_actions=list(g['actions']),independent_actions=[],completed_actions=[])
        planner,gate,*_=adopted_components();tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);root=Path(tmp.name)
        src=root/'isolated';src.mkdir(mode=0o700);(src/'.cu40-next-test-only').write_text('TEST ONLY\n');old=Runtime(IsolatedStore(src),OWNER,planner,{},gate=gate);old.pause(old.start(g,t)['snapshot_revision']);paused=old._load()
        dest=root/'protected';dest.mkdir(mode=0o700);st=dest.stat();binding=dict(owner_current=OWNER,project_item_id='fixture-item',mutation_owner='GPT_CHAT',change_unit='CU445',root=str(dest),root_device=st.st_dev,root_inode=st.st_ino,host_identity=local_host_identity(),namespace=digest(['fixture',kind]),writer_epoch=1,authority_evidence=OWNER)
        store=ProtectedStore(OWNER,lambda _:deepcopy(binding));body={'value':'## test-only Current\n'}
        rt=Runtime(store,OWNER,planner,{},gate=gate,production_admission=lambda *a:True,route_authorizer=lambda stage,*a:stage in ('host-prepare','owner-readback'),resume_authorizer=lambda *a:True,installed_revision=REV,verifiers={'native_effect_readback':verifier or (lambda *a:Observation('UNKNOWN'))},work_receipt_reader=work_reader,host_source_reader=source_reader,host_sender=host_sender,host_recoverers=host_recoverers)
        store.restore_initial_checkpoint(paused,authorize=lambda p:p['source_sha256']==digest(paused),validate_snapshot=rt._validate_snapshot);rt.resume_master(paused['revision'],{},advance=False)
        def read(o):return {'issue_url':o,'item_id':binding['project_item_id'],'current_body':body['value'],'current_body_sha256':hashlib.sha256(body['value'].encode()).hexdigest()}
        def write(o,item,expected,new):self.assertEqual(expected,read(o)['current_body_sha256']);body['value']=new
        def project():return store.reconcile_current(read,write,lambda *a:True)
        def current():
            saved=store.load();self.assertEqual(read_projection(body['value']),host_projection(saved,store.locator(saved)));return {'snapshot_sha256':digest(saved)}
        obj=object.__new__(InstalledRuntime);obj.runtime=rt;obj.owner=OWNER;obj._project=project;obj._read_current_snapshot=current
        here=Path(__file__).resolve().parent;manifest=here.parent/'operations/cu40-next-adopted-source-manifest.json'
        if not manifest.is_file():manifest=here/'adopted-source-manifest.json'
        obj.manifest=json.loads(manifest.read_text());project();return obj,p,q,root

    def test_two_hosts_producer_uses_real_packet_preparation_without_grant(self):
        from cu40_next_adapters import bind_owner_delivery_hosts,delivery_children
        from cu40_next_runtime import digest
        source='print("test-only actual packet preparation")\n';sent=[]
        obj,p,q,_=self.installed('both-hosts',source_reader=lambda *a:source,host_sender=lambda *a:sent.append(a),host_recoverers={'prepared_host_receipt':lambda *a:Observation('UNKNOWN')})
        rt=obj.runtime;before=rt._load();specs={}
        for target in ('gserver','contabo'):
            checkpoint=deepcopy(before['turn']);checkpoint.update(phase='START',remaining_actions=[p],rule_full_read=True,rule_plane_profile='GPT_CHAT',design_status='DESIGN_VERIFIED',design_adoption='PROPOSED_PR',implementation_context='proposed_pr_staging',source_design_aligned=True)
            h={'enabled':True,'command_id':'host.command','repository':'seigo-gace/G-ACEserver' if target=='gserver' else REPO,'expected_sha':'GITHUB_WORKFLOW_SHA' if target=='gserver' else REV,'repo_sha':'b'*40 if target=='gserver' else REV,'parallel_resources':['checkout:'+target+'/server-core']}
            if target=='gserver':h['host_target']='gserver'
            specs[target]={'draft':{'chat_decision_checkpoint':checkpoint,'bounded_host_request':h,'gitops_request':{'enabled':False},'source_reflect_request':{'enabled':False}},'language':'python','source':source,'source_ref':digest([target,source])}
        with self.assertRaisesRegex(Conflict,'UNAUTHORIZED'):bind_owner_delivery_hosts(rt,before['revision'],action_name=p,host_specs=specs,authority_evidence=OWNER,mapping_authorizer=lambda _:False)
        state=bind_owner_delivery_hosts(rt,before['revision'],action_name=p,host_specs=specs,authority_evidence=OWNER,mapping_authorizer=lambda _:True)
        self.assertEqual(rt._load()['goal']['actions'][p],before['goal']['actions'][p]);self.assertEqual(rt._load()['goal']['actions'][q],before['goal']['actions'][q])
        self.assertEqual(len(delivery_children(rt._load(),p)),2);rt.advance(state['snapshot_revision']);saved=rt._load()
        children=delivery_children(saved,p);self.assertEqual(len(children),2)
        for name in children:
            self.assertIn('prepared_host',saved['intents'][name],saved['intents'].get(name));packet=saved['intents'][name]['prepared_host'];self.assertFalse(packet['dispatch_authorized']);self.assertEqual(saved['intents'][name]['host_stage'],'PREPARED_ONLY')
        self.assertFalse(sent);self.assertFalse(rt.status()['verified_complete'])

    def test_native_consumer_real_local_work_submit_refill(self):
        import time
        from pathlib import Path
        from cu40_next_adapters import bind_owner_native_work
        from cu40_next_runtime import digest
        records={};root_ref=[]
        def verify(a,i,c):
            path=root_ref[0]/a['work_paths'][0];actual=hashlib.sha256(path.read_bytes()).hexdigest()
            return Observation('OBSERVED',OWNER,REV,'test-only independently read file') if c=={'sha256':actual} else Observation('UNKNOWN')
        def reader(a,i,o):return records[i['id']]
        obj,p,q,root=self.installed('consumer',verifier=verify,work_reader=reader);root_ref.append(root);rt=obj.runtime;before=rt._load()
        work=[dict(description='Create distinct local output '+str(j),resources=['file:out'+str(j)],work_paths=['out'+str(j)],expected_tests=['independent-content-read'],after=[j-1] if j>1 else []) for j in range(1,4)]
        initial=obj.native_consumer_exchange(goal_identity=before['goal_identity'])['result']
        self.assertIn(p,initial['ready_actions'])
        self.assertEqual(initial['disposition'],'CONTINUATION_REVIEW_REQUIRED')
        self.assertEqual(initial['native_work']['continuation_review']['gpt_review_packet']['inputs']['mechanical_blocked'][p],'OWNER_ORIGINAL_MAPPING_UNBOUND')
        self.assertFalse(initial['native_work']['work'])
        self.assertNotIn(p,rt._load()['intents'])
        bind_owner_native_work(rt,rt._load()['revision'],action_name=p,work=work,authority_evidence=OWNER,mapping_authorizer=lambda _:True)
        def exchange(c=None,cursor=None):
            result=obj.native_consumer_exchange(goal_identity=before['goal_identity'],cursor=cursor,candidates=c);self.assertEqual(result['exit_code'],0,result);return result['result']['native_work']
        native=exchange()
        for j in range(1,4):
            w=next(x for x in native['work'] if x['action']==p+'-actual-work-'+str(j));self.assertEqual(w['owner_delivery_parent']['action'],p);self.assertEqual(w['stage'],'EXECUTE_MAPPED_WORK')
            path=root/w['work_paths'][0];started=time.monotonic_ns();path.write_text('actual independent local output '+str(j));ended=time.monotonic_ns();value=hashlib.sha256(path.read_bytes()).hexdigest();ident=w['candidate_identity'];record=dict(operation_id=ident['operation_id'],action_digest=ident['action_digest'],kind='IMPLEMENTATION_TOOL',clock_id='test-only-local',started_ns=started,ended_ns=ended,resources=w['resources'],before={},after={w['work_paths'][0]:value},scope='ADMITTED_TOOL',exit_code=0);record['receipt_id']=digest(record);records[ident['operation_id']]=record
            native=exchange({w['action']:{**ident,'result':{'sha256':value}}},native['progress_cursor'])
            self.assertFalse(native['consumer_boundary']['body_delivery_verified'])
            self.assertEqual(rt._load()['observations'][w['action']]['work_execution'],record)
        saved=rt._load();self.assertEqual(saved['goal_identity'],before['goal_identity']);self.assertNotIn(p,saved['turn']['completed_actions']);self.assertNotIn(q,saved['turn']['completed_actions']);self.assertFalse(rt.status()['verified_complete'])
        # The real child-work/submit/refill path must return the next existing
        # producer boundary, not imply execution or hide it behind READY.
        self.assertFalse(native['work']);self.assertEqual(native['next_step'],'CONTINUATION_REVIEW_REQUIRED')
        review=native['continuation_review'];self.assertEqual(review['snapshot_revision'],saved['revision'])
        self.assertEqual(review['gpt_review_packet']['inputs']['mechanical_blocked'][p],'OWNER_ORIGINAL_MAPPING_UNBOUND')
        self.assertNotIn(p,saved['intents'])

    def test_matched_trial_binding_preserves_equal_conditions_and_packet_identity(self):
        from cu40_next_adapters import bind_owner_native_work
        from cu40_next_comparison import IDENTITY
        obj,p,q,_=self.installed('comparison',work_reader=lambda *a:None);rt=obj.runtime;before=rt._load();work=[]
        for j in range(3):
            for engine in ('baseline','next'):
                condition={k:'a'*64 for k in IDENTITY};condition.update(start_sha=REV,model='test-only',load_band='test-only')
                label=str(j)+'-'+engine;work.append(dict(description='Actual approved isolated mission '+label,resources=['trial:'+label],work_paths=[label+'/out.py'],expected_tests=['independent-mission-test'],after=[],trial=dict(pair_id=str(j),engine=engine,condition=condition,required_requirements=['actual-mission-result'])))
        bad=deepcopy(work);bad[1]['trial']['condition']['model']='different'
        with self.assertRaisesRegex(Conflict,'CONDITIONS_DIFFER'):bind_owner_native_work(rt,before['revision'],action_name=p,work=bad,authority_evidence=OWNER,mapping_authorizer=lambda _:True)
        bind_owner_native_work(rt,before['revision'],action_name=p,work=work,authority_evidence=OWNER,mapping_authorizer=lambda _:True)
        result=obj.native_consumer_exchange(goal_identity=before['goal_identity']);self.assertEqual(result['exit_code'],0,result)
        packet=result['result']['native_work']['work'];self.assertTrue(packet);self.assertTrue(all(x['owner_trial']['engine'] in ('baseline','next') for x in packet));self.assertFalse(rt.status()['verified_complete']);self.assertNotIn(p,rt._load()['turn']['completed_actions'])

    def test_canary_same_cu_restore_and_next_actual_work(self):
        import json
        from unittest.mock import patch
        from cu40_next_adapters import adopted_components
        from cu40_next_runtime import Runtime,digest
        from cu40_next_isolated_store import IsolatedStore
        from cu40_next_protected_store import ProtectedStore
        from cu40_next_installed import InstalledRuntime,restore_delivery_checkpoint,run_registered_owner_operation
        obj,p,q,root=self.installed('canary');active=obj.runtime;origin=IsolatedStore(root/'isolated').load()
        before=active._load();active._owner_delivery_verifier=lambda *a:Observation('UNKNOWN')
        active.reserve_owner_delivery_readback(before['revision'],p,'canary');original=active._load()
        a_binding=deepcopy(active.store.binding);planner,gate,*_=adopted_components();namespace=digest(['fixture-canary',origin['goal_identity']])
        def binding(path,epoch):
            path.mkdir(mode=0o700);st=path.stat()
            return {**a_binding,'root':str(path),'root_device':st.st_dev,'root_inode':st.st_ino,'namespace':namespace,'writer_epoch':epoch}
        old=binding(root/'old-canary',1);new=binding(root/'new-canary',2);frozen=[False];second_frozen=[False]
        source_store=ProtectedStore(OWNER,lambda _:old if not frozen[0] else {**old,'writer_epoch':0})
        source_runtime=Runtime(source_store,OWNER,planner,{},gate=gate,production_admission=lambda *a:True,resume_authorizer=lambda *a:True,installed_revision=REV)
        source_store.restore_initial_checkpoint(origin,authorize=lambda proposal:proposal['source_sha256']==digest(origin),validate_snapshot=source_runtime._validate_snapshot)
        source_runtime.resume_master(origin['revision'],{},advance=False);source_runtime.pause(source_runtime._load()['revision']);source=source_runtime._load();frozen[0]=True
        store=ProtectedStore(OWNER,lambda _:new if not second_frozen[0] else {**new,'writer_epoch':0});runtime=Runtime(store,OWNER,planner,{},gate=gate,production_admission=lambda *a:True,installed_revision=REV)
        dest=object.__new__(InstalledRuntime);dest.runtime=runtime;dest.owner=OWNER
        dest._transfer_authorizer=lambda proposal:frozen[0] and proposal['source_sha256']==digest(source) and proposal['new_binding']==new and proposal['old_binding']==old
        record={'binding':old,'snapshot':source,'active_binding':a_binding,'origin_snapshot':origin,'active_snapshot':original}
        restored=restore_delivery_checkpoint(dest,p,'canary',lambda *a:record)
        self.assertEqual(restored['phase'],'MASTER_PAUSED');self.assertFalse(restored['new_writer_activated']);self.assertEqual(active._load(),original)
        # The previous T25 control must not dispatch the legacy writer.
        with patch.object(InstalledRuntime,'from_registered_dev_job',return_value=dest):
            with self.assertRaisesRegex(Conflict,'OWNER_CANARY_SAME_CU_RESTORE_REQUIRED'):
                run_registered_owner_operation([],owner_job=object(),session='fixture',owner_admission=lambda *a:False,owner_control={'operation':'rollback-delivery-canary'})
        entered=runtime._load()
        def rejected(store):
            try:store.assert_authority()
            except Conflict as exc:return str(exc)
            self.fail('old writer still admitted')
        first={'origin_snapshot':origin,'source_binding':old,'target_binding':new,'source_snapshot':source,'target_snapshot':entered,'old_writer_rejection':rejected(source_store)}
        second_frozen[0]=True
        back={**old,'writer_epoch':3};back_store=ProtectedStore(OWNER,lambda _:back)
        receipts={}
        def verify(a,i,c):
            actual=hashlib.sha256((root/a['work_paths'][0]).read_bytes()).hexdigest()
            return Observation('OBSERVED',OWNER,REV,'test-only actual file readback') if c=={'sha256':actual} else Observation('UNKNOWN')
        rr=Runtime(back_store,OWNER,planner,{},gate=gate,production_admission=lambda *a:True,resume_authorizer=lambda *a:True,installed_revision=REV,verifiers={'native_effect_readback':verify},work_receipt_reader=lambda a,i,o:receipts[i['id']])
        returning=object.__new__(InstalledRuntime);returning.runtime=rr;returning.owner=OWNER
        returning._transfer_authorizer=lambda proposal:second_frozen[0] and proposal['source_sha256']==digest(entered) and proposal['new_binding']==back and proposal['old_binding']==new
        out=restore_delivery_checkpoint(returning,p,'canary',lambda *a:{**record,'binding':new,'snapshot':entered})
        self.assertEqual(out['phase'],'MASTER_PAUSED');self.assertFalse(out['new_writer_activated'])
        restored=rr._load();second={'origin_snapshot':origin,'source_binding':new,'target_binding':back,'source_snapshot':entered,'target_snapshot':restored,'old_writer_rejection':rejected(store)}
        self.assertEqual(restored['turn'].get('pending_actions',{}),entered['turn'].get('pending_actions',{}))
        self.assertEqual(active._load(),original)
        # Execute new mapped work after restoring the same CU445, not a
        # synthetic legacy checkpoint or replay of a prior operation.
        rr.resume_master(restored['revision'],{},advance=False)
        import time
        names=['restored-work-1','restored-work-2'];actions={}
        for j,n in enumerate(names):
            actions[n]=dict(owner_current=OWNER,intent=restored['goal']['scope']['intent'],requirements=['T25'],depends_on=names[:j],effect='mutate',runtime_route=None,verification_route='native_effect_readback',source_revision=REV,source_path=n+'.py',resources=['file:'+n],work_paths=[n+'.py'],work_kind='IMPLEMENTATION_TOOL',expected_tests=['actual-content-read'],description='Test-only same-CU restored work')
        rr.replan(rr._load()['revision'],add_actions=actions,retire_actions=[],reason='test-only next work after restored checkpoint',evidence=OWNER)
        packets=[]
        for n in names:
            rr.claim_gpt(rr._load()['revision'],n);s=rr._load();i=s['intents'][n];a=s['goal']['actions'][n]
            path=root/a['work_paths'][0];started=time.monotonic_ns();path.write_text('restored actual work '+n);ended=time.monotonic_ns()
            value=hashlib.sha256(path.read_bytes()).hexdigest();receipt=dict(operation_id=i['id'],action_digest=i['payload_digest'],kind=a['work_kind'],clock_id='test-only-local',started_ns=started,ended_ns=ended,resources=a['resources'],before={},after={a['work_paths'][0]:value},scope='ADMITTED_TOOL',exit_code=0)
            receipt['receipt_id']=digest(receipt);receipts[i['id']]=receipt
            packets.append(dict(action=n,operation_id=i['id'],goal_identity=s['goal_identity'],action_digest=i['payload_digest'],snapshot_revision=s['revision']))
            result=rr.submit(s['revision'],n,{'goal_identity':s['goal_identity'],'operation_id':i['id'],'action_digest':i['payload_digest'],'result':{'sha256':value}})
            rr.reconcile(result['snapshot_revision'],n)
        resumed=rr._load();self.assertEqual(resumed['goal_identity'],origin['goal_identity']);self.assertTrue(set(names)<=set(resumed['turn']['completed_actions']))
        cycle=dict(surface='GPT_CHAT',session='test-only-restored',turn='same',packet=packets[0],next_packet=packets[1],receipt_id=receipts[packets[0]['operation_id']]['receipt_id'],advance_actions=[])
        from cu40_next_adapters import owner_delivery_original_observation
        i=original['intents'][p];original_record=dict(operation_id=i['id'],action_digest=i['payload_digest'],goal_identity=original['goal_identity'],owner_current=OWNER,source_revision=REV,kind='canary',evidence=OWNER+'#issuecomment-123',original=dict(transfer=first,rollback=second,runtime_snapshot=resumed,new_entry_cycle=cycle))
        def observe(r):return owner_delivery_original_observation(original,original['goal']['actions'][p],i,{},installed_revision=REV,original_reader=lambda *_:deepcopy(r),original_authorizer=lambda *_:True,routes={},source_api=lambda *_:{},active_binding=a_binding)
        observed=observe(original_record);self.assertEqual(observed.kind,'OBSERVED',observed.detail)
        bad=deepcopy(original_record);bad['original']['rollback']['target_binding']['root']=a_binding['root'];self.assertEqual(observe(bad).kind,'UNKNOWN')
        bad=deepcopy(original_record);bad['original']['new_entry_cycle']['next_packet']=packets[0];self.assertEqual(observe(bad).kind,'UNKNOWN')
        bad=deepcopy(original_record);bad['original']['runtime_snapshot']['observations'][names[0]].pop('work_execution');self.assertEqual(observe(bad).kind,'UNKNOWN')
        bad=deepcopy(original_record);bad['original']={'transfer':first,'drained_snapshot':entered,'legacy_handoff':{},'legacy_checkpoint':{},'legacy_tool':{}};self.assertEqual(observe(bad).detail,'OWNER_CANARY_SAME_CU_ORIGINALS_REQUIRED')
        self.assertEqual(active._load(),original)


class AdoptedInventoryTests(unittest.TestCase):
    def test_adopted_residual_original_exact_identity_and_text(self):
        from unittest.mock import patch
        from cu40_next_formal import adopted_residual_originals,ADOPTED_RESIDUAL_IDS,ADOPTED_RESIDUAL_SOURCE
        body='### Full residuals and next admissible conditions\n'+''.join(
            f'{i} {key}: original condition {i}\n' for i,key in enumerate(ADOPTED_RESIDUAL_IDS,1))
        raw=body.encode('utf-8')
        record={'id':7570937324,'issue_url':'https://api.github.com/repos/G-ACE-inc/server-core/issues/40',
                'html_url':ADOPTED_RESIDUAL_SOURCE,'body':body}
        with patch('cu40_next_formal.ADOPTED_RESIDUAL_SHA256',hashlib.sha256(raw).hexdigest()):
            rows=adopted_residual_originals(lambda path:record)
            self.assertEqual(tuple(row['id'] for row in rows),ADOPTED_RESIDUAL_IDS)
            self.assertTrue(all(row['source']==ADOPTED_RESIDUAL_SOURCE for row in rows))
            with self.assertRaisesRegex(Conflict,'FORMAL_RESIDUAL_ORIGINAL_CHANGED'):
                adopted_residual_originals(lambda path:{**record,'body':body+'changed'})
            with self.assertRaisesRegex(Conflict,'FORMAL_ORIGINAL_COMMENT_UNVERIFIED'):
                adopted_residual_originals(lambda path:{**record,'id':1})
        wrong=body.replace('8 canonical-downstream:', '8 substitute:')
        with patch('cu40_next_formal.ADOPTED_RESIDUAL_SHA256',hashlib.sha256(wrong.encode()).hexdigest()):
            with self.assertRaisesRegex(Conflict,'FORMAL_RESIDUAL_ORIGINAL_INVENTORY_INVALID'):
                adopted_residual_originals(lambda path:{**record,'body':wrong})

    def test_adopted_av_rules_and_legacy_missing_are_independently_bound(self):
        from unittest.mock import patch
        from cu40_next_formal import adopted_formal_binding,bind_formal_semantic_verifiers,ADOPTED_FORMAL_FILES
        from cu40_next_runtime import digest
        owner=OWNER;goal='1'*64
        source_rows={p:('first\n'+''.join(f'| {prefix}{i:02} | Actual condition {i} |\n' for i in range(1,16))).encode()
            for _,(p,blob,prefix) in ADOPTED_FORMAL_FILES.items()}
        files={g:(p,hashlib.sha1(b'blob '+str(len(source_rows[p])).encode()+b'\0'+source_rows[p]).hexdigest(),prefix)
               for g,(p,blob,prefix) in ADOPTED_FORMAL_FILES.items()}
        rules=('## 絶対遵守の開発実行ルール（GPT CHAT）\n\n'+''.join(f'{i}. Rule {i}\n' for i in range(1,10))+'\n## Other\n').encode()
        ids=[f'{p}{i:02}' for p in ('A','V') for i in range(1,16)]+[f'RULE-{i:02}' for i in range(1,10)]
        snap={'owner_current':owner,'goal_identity':goal,'goal':{'requirements':{i:{'status':'MISSING','description':i} for i in ids},'actions':{}},
              'revision':1,'goal_digest':'2'*64,'mapping_digest':'3'*64,'acceptance_evidence':{},'observations':{},'turn':{'completed_actions':[]}}
        allowed=[False];calls=[]
        def original(source,api,cache):
            if source.endswith('issues/17'):return rules
            path=next(p for p in source_rows if source.endswith(p));return source_rows[path]
        def legacy(s):return {'owner_current':owner,'groups':{'prior_acceptance':[],'residual_requirements':[],'cumulative_requirements':[]}}
        def authorize(rows,s):calls.append(rows);return allowed[0]
        approved={'inventory_reader':legacy,'inventory_authorizer':authorize,'criterion_bindings':{},'binding_authorizer':lambda *a:False}
        with patch('cu40_next_formal.ADOPTED_FORMAL_FILES',files),patch('cu40_next_formal.canonical_condition_text',side_effect=original):
            bound=adopted_formal_binding(snap,approved,lambda p:None)
            self.assertEqual(len(bound['criterion_bindings']),39)
            first=bound['inventory_reader'](snap)['groups']['additional_acceptance'][0]
            self.assertTrue(first['source'].endswith('#L2'));self.assertEqual(bound['criterion_bindings']['additional_acceptance:A01']['condition_sha256'],digest(first))
            audit=bind_formal_semantic_verifiers(bound['inventory_reader'],bound['inventory_authorizer'],bound['criterion_bindings'],{},binding_authorizer=bound['binding_authorizer'])
            with self.assertRaisesRegex(Conflict,'FORMAL_CANONICAL_AUTHORITY_UNVERIFIED'):audit.audit_progress(snap)
            allowed[0]=True;report=audit.audit_progress(snap)
            self.assertEqual(len(report['unverified_conditions']),39)
            self.assertEqual(report['missing_inventory_counts']['prior_acceptance'],12)
            self.assertEqual(report['missing_inventory_counts']['residual_requirements'],8)
            self.assertIsNone(report['missing_inventory_counts']['cumulative_requirements'])
            self.assertFalse(report['formal_accepted'])
            with self.assertRaisesRegex(Conflict,'FORMAL_CANONICAL_COUNT_MISMATCH:prior_acceptance'):audit.audit(snap)
            with self.assertRaisesRegex(Conflict,'FORMAL_ADOPTED_GOAL_CHANGED'):bound['inventory_reader']({**snap,'goal_identity':'f'*64})
            # The expected source is independently supplied, not reconstructed
            # from the available inventory. Only adopted fixed groups are joined.
            expected_calls=[]
            expected=[None]
            def independent(current):
                expected_calls.append(current['goal_identity'])
                return deepcopy(expected[0])
            approved['expected_inventory_reader']=independent
            bound=adopted_formal_binding(snap,approved,lambda p:None)
            self.assertIsNone(bound['expected_inventory_reader'](snap))
            expected[0]=legacy(snap)
            for group,count in [('prior_acceptance',12),('residual_requirements',8),('cumulative_requirements',2)]:
                expected[0]['groups'][group]=[{'id':str(i),'source':f'https://example.test/{group}/{i}',
                    'approved_text_sha256':'a'*64} for i in range(count)]
            joined=bound['expected_inventory_reader'](snap)
            self.assertEqual(joined['groups']['additional_acceptance'],bound['inventory_reader'](snap)['groups']['additional_acceptance'])
            self.assertEqual(joined['groups']['cumulative_requirements'],expected[0]['groups']['cumulative_requirements'])
            audit=bind_formal_semantic_verifiers(bound['inventory_reader'],bound['inventory_authorizer'],bound['criterion_bindings'],{},binding_authorizer=bound['binding_authorizer'],expected_inventory_reader=bound['expected_inventory_reader'])
            report=audit.audit_progress(snap)
            self.assertEqual(report['missing_inventory_counts']['cumulative_requirements'],2)
            self.assertFalse(report['formal_accepted'])
            self.assertEqual(len(expected_calls),3)
            with self.assertRaisesRegex(Conflict,'FORMAL_ADOPTED_GOAL_CHANGED'):bound['expected_inventory_reader']({**snap,'goal_identity':'f'*64})
            expected[0]['groups']['prior_rules']=[{'id':'fake'}]
            with self.assertRaisesRegex(Conflict,'FORMAL_ADOPTED_ORIGINAL_CONFLICT:prior_rules'):bound['expected_inventory_reader'](snap)
            # Recovered old-eight text does not infer individual semantics,
            # old twelve, or cumulative inventory from the aggregate Goal.
            from cu40_next_formal import ADOPTED_RESIDUAL_IDS
            snap['goal']['requirements']['OLD-8-RESIDUAL']={'status':'MISSING','description':'all eight'}
            residual=[{'id':key,'source':'https://example.test/original',
                       'approved_text_sha256':'b'*64} for key in ADOPTED_RESIDUAL_IDS]
            approved.pop('expected_inventory_reader')
            with patch('cu40_next_formal.adopted_residual_originals',return_value=residual):
                recovered=adopted_formal_binding(snap,approved,lambda p:None)
                self.assertEqual(recovered['inventory_reader'](snap)['groups']['residual_requirements'],residual)
                self.assertEqual(len(recovered['criterion_bindings']),39)
                self.assertEqual(recovered['inventory_reader'](snap)['groups']['prior_acceptance'],[])
                self.assertEqual(recovered['inventory_reader'](snap)['groups']['cumulative_requirements'],[])
            with patch('cu40_next_formal.adopted_residual_originals',side_effect=Conflict('MISSING')):
                unavailable=adopted_formal_binding(snap,approved,lambda p:None)
                self.assertEqual(unavailable['inventory_reader'](snap)['groups']['residual_requirements'],[])
                self.assertEqual(len(unavailable['criterion_bindings']),39)
            snap['goal']['requirements'].pop('OLD-8-RESIDUAL')
            approved['criterion_bindings']={'additional_acceptance:A01':{}}
            with self.assertRaisesRegex(Conflict,'FORMAL_ADOPTED_CRITERION_BINDING_CONFLICT'):adopted_formal_binding(snap,approved,lambda p:None)
