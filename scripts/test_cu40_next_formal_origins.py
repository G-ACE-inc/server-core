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
