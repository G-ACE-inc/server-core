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
        self.snapshot={'owner_current':OWNER,'revision':1,'goal_identity':'a'*64,'goal_digest':'b'*64,'mapping_digest':'c'*64,'acceptance_evidence':{},'observations':{}}
    def api(self,path):
        self.calls.append(path)
        if '/contents/' in path:return {'type':'file','path':PATH,'sha':self.blob}
        if '/git/blobs/' in path:return {'sha':self.blob,'encoding':'base64','content':base64.b64encode(self.raw).decode()}
        if path.endswith('/issues/comments/123'):return {'id':123,'issue_url':'https://api.github.com/repos/'+REPO+'/issues/445','html_url':OWNER+'#issuecomment-123','body':'Master original\n'}
        raise AssertionError(path)
    def audit(self,authorized=True):return with_canonical_origins(FormalAudit(lambda s:deepcopy(self.inventory),lambda r,s:authorized,self.verifiers),self.api)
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
        a=bind_formal_semantic_verifiers(lambda s:self.inventory,lambda *a:True,{key:binding},{'A01':semantic},binding_authorizer=lambda *a:True)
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
