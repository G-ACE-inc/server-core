"""Exact native original readback, including a commit planned before execution."""
import base64,hashlib,unittest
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
    def test_claimed_parent_cannot_be_returned_as_new_commit(self):
        a,i,c=self.mutation();c['source_revision']=self.base
        self.assertEqual(self.verify(a,i,c).kind,'UNKNOWN');self.assertFalse(self.calls)
