"""Owner-local private receipt access; isolated test authority only."""
import json,os,tempfile,types,unittest
from pathlib import Path
from unittest.mock import patch
from cu40_next_runtime import Conflict
from cu40_next_installed import _read_owner_private_record,read_registered_owner_original

OWNER='https://github.com/G-ACE-inc/server-core/issues/445';REPO='G-ACE-inc/server-core';REV='a'*40;RID='req_'+'1'*24;SESSION='req_'+'2'*24
class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name).resolve();self.root.chmod(0o700)
        self.current={'issue_url':OWNER};self.binding={'project_item':'PVTI_fixture','candidate_binding_sha256':'b'*64}
        self.record={'request_id':RID,'session':SESSION,'repository':REPO,'project_item':'PVTI_fixture','base_sha':REV,'candidate_binding_sha256':'b'*64,'workspace_head':REV,'changed':[]}
        self.facts={**self.record,'stdout_sha256':'c'*64};self.action={'owner_current':OWNER,'verification_route':'owner_execution_readback','owner_readback':{'kind':'dev_job','facts':self.facts}}
        self.path=self.root/(RID+'.json');self.write(self.record)
        self.job=types.SimpleNamespace(STATE_DIR=self.root,state_paths=lambda r,i,s:(r/(i+'.json'),None,None))
        self.kw=dict(owner_job=self.job,session=SESSION,current=self.current,revision=REV,candidate_root=self.root,owner_admission=lambda c,r:True,readback_authorizer=lambda a,b:True)
    def write(self,obj):self.path.write_text(json.dumps(obj));self.path.chmod(0o600)
    def read(self,**kw):
        with patch('cu40_next_installed.registered_dev_job_readback',return_value=lambda c,r:self.binding):return read_registered_owner_original(self.action,**{**self.kw,**kw})
    def test_exact_existing_devjob_receipt(self):
        before=self.path.read_bytes();self.assertEqual(self.read(),self.record);self.assertEqual(self.path.read_bytes(),before);self.assertEqual(len(list(self.root.iterdir())),1)
    def test_admission_and_readback_authorization_mandatory(self):
        for key,fn in [('owner_admission',lambda c,r:False),('readback_authorizer',lambda a,b:False)]:
            with self.assertRaisesRegex(Conflict,'AUTHORITY_UNVERIFIED'):self.read(**{key:fn})
        with self.assertRaisesRegex(Conflict,'SCOPE_MISMATCH'):self.read(session='req_'+'3'*24)
    def test_wrong_record_and_revoked_owner(self):
        self.write({**self.record,'request_id':'req_'+'4'*24})
        with self.assertRaisesRegex(Conflict,'IDENTITY_MISMATCH'):self.read()
        self.write(self.record);checks=iter([True,False])
        with self.assertRaisesRegex(Conflict,'AUTHORITY_CHANGED'):self.read(readback_authorizer=lambda a,b:next(checks))
    def test_private_ledger_permissions_and_symlink(self):
        self.path.chmod(0o644)
        with self.assertRaisesRegex(Conflict,'LEDGER_RECORD_INVALID'):_read_owner_private_record(self.root,self.path)
        self.path.unlink();other=self.root/'other.json';other.write_text('{}');other.chmod(0o600);self.path.symlink_to(other)
        with self.assertRaises(OSError):_read_owner_private_record(self.root,self.path)
    def test_existing_service_deploy_result_not_a_new_dispatch(self):
        f={'request_id':RID,'repository':REPO,'service':'fixture','source_sha':REV,'compose_digest':'c'*64,'compose_override_digests':[],'container_id':'d'*12,'created_image':'2026-12-11T01:23:45Z|sha256:'+'e'*64,'http_health':'HTTP_200'}
        self.action={'owner_current':OWNER,'verification_route':'owner_deploy_readback','owner_readback':{'kind':'service_deploy','facts':f}}
        record={**f,'state':'SERVICE_DEPLOY_PASS','after':{'container_id':f['container_id'],'created_image':f['created_image']}};self.write(record)
        module=types.SimpleNamespace(RESULT_DIR=self.root,result_path=lambda i:self.root/(i+'.json'))
        with self.assertRaisesRegex(Conflict,'DEPLOY_MODULE_UNVERIFIED'):self.read(deploy_owner=module)
        with patch('cu40_next_installed._owner_committed_module',return_value=True):self.assertEqual(self.read(deploy_owner=module),record)
