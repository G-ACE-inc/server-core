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

    def test_checkpoint_successor_reads_pinned_original_after_revision_advances(self):
        from copy import deepcopy
        from unittest.mock import Mock
        from cu40_next_installed import InstalledRuntime
        from cu40_next_runtime import digest
        from cu40_next_current import host_projection
        from cu40_next_adapters import owner_original_record
        original={'engine':'cu40-next/v1','owner_current':OWNER,'goal_identity':'a'*64,'goal_digest':'b'*64,
                  'mapping_digest':'c'*64,'revision':5,'phase':'ACTIVE','turn':{'pending_actions':{}}}
        pin=digest(original);namespace='d'*64
        projection=host_projection(original,{'namespace':namespace,'writer_epoch':1,'snapshot_sha256':pin})
        record={'projection':projection,'revision':5,'snapshot_sha256':pin,'current_body_sha256':'e'*64,
                'protected_store_readback_verified':True,'atomic_writer_verified':False,'dispatch_authorized':False}
        facts={k:projection[k] for k in ('owner_current','goal_identity','phase','pending_sha256','snapshot_sha256')}
        facts.update(snapshot_revision=5,protected_store_readback_verified=True)
        self.action={'owner_current':OWNER,'verification_route':'owner_execution_readback','owner_readback':{'kind':'runtime_checkpoint','facts':facts}}
        store=Mock();store.assert_authority=Mock();store.binding={'namespace':namespace,'writer_epoch':2}
        store.load.return_value={**original,'revision':8,'revision_lineage':[{'revision':5,'sha256':pin}],
                                 'writer_transfers':[{'source_revision':6,'from_epoch':1,'to_epoch':2}]}
        installed=object.__new__(InstalledRuntime);installed.owner=OWNER
        installed.runtime=types.SimpleNamespace(store=store,installed_revision=REV,_validate_snapshot=Mock())
        installed._read_current_snapshot=Mock(side_effect=AssertionError('must not substitute current checkpoint'))
        reader=Mock(return_value={'snapshot':original,'record':record})
        with self.assertRaisesRegex(Conflict,'ORIGINAL_READER_UNAVAILABLE'):self.read(installed=installed)
        out=self.read(installed=installed,checkpoint_original_reader=reader)
        self.assertEqual(out,record);self.assertIsNotNone(owner_original_record(self.action,out))
        reader.assert_called_once_with(facts);installed._read_current_snapshot.assert_not_called()
        self.assertEqual(store.assert_authority.call_count,3)
        reader.return_value={'snapshot':{**original,'phase':'MASTER_PAUSED'},'record':record}
        with self.assertRaisesRegex(Conflict,'ORIGINAL_DIGEST_MISMATCH'):self.read(installed=installed,checkpoint_original_reader=reader)
        reader.return_value={'snapshot':original,'record':{**record,'projection':{**projection,'host_state':{**projection['host_state'],'writer_epoch':2}}}}
        with self.assertRaisesRegex(Conflict,'ORIGINAL_PROJECTION_MISMATCH'):self.read(installed=installed,checkpoint_original_reader=reader)
        store.load.return_value['revision_lineage']=[]
        with self.assertRaisesRegex(Conflict,'ORIGINAL_NOT_ANCESTOR'):self.read(installed=installed,checkpoint_original_reader=reader)
        self.assertEqual(reader.call_count,3)

    def test_current_checkpoint_still_uses_existing_reader_without_history_provider(self):
        from unittest.mock import Mock
        from cu40_next_installed import read_registered_checkpoint_original
        from cu40_next_runtime import digest
        saved={'owner_current':OWNER,'goal_identity':'a'*64,'revision':5}
        store=Mock();store.assert_authority=Mock();store.load.return_value=saved
        installed=types.SimpleNamespace(runtime=types.SimpleNamespace(store=store),_read_current_snapshot=Mock(return_value={'existing':'record'}))
        facts={'owner_current':OWNER,'goal_identity':saved['goal_identity'],'snapshot_revision':5,'snapshot_sha256':digest(saved)}
        reader=Mock(side_effect=AssertionError('unneeded original reader'))
        self.assertEqual(read_registered_checkpoint_original(installed,facts,reader),{'existing':'record'})
        installed._read_current_snapshot.assert_called_once_with();reader.assert_not_called()
