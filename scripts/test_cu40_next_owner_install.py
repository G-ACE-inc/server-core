"""Owner launcher/registry readback: isolated actual Git, no Host authorization."""
import hashlib,json,os,re,subprocess,tempfile,types,unittest
from pathlib import Path
from unittest.mock import patch
from cu40_next_installed import InstalledRuntime,registered_dev_job_admission,registered_dev_job_readback,run_registered_owner_operation
from cu40_next_runtime import Conflict

class Tests(unittest.TestCase):
    def test_registered_source_and_exact_registry_readback(self):
        repo='G-ACE-inc/server-core';owner='https://github.com/'+repo+'/issues/445';session='req_'+'a'*24
        current={'issue_url':owner,'item_id':'PVTI_fixture','fields':{'Mutation Owner':'GPT_CHAT','Change Unit':'CU445'}}
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'owner';root.mkdir();source=root/'scripts/servercore_dev_job_socket.py';source.parent.mkdir();source.write_text('# fixture owner module\n')
            def git(*args):return subprocess.run(['git','-C',str(root),*args],check=True,capture_output=True,text=True,timeout=5).stdout.strip()
            git('init','-q','-b','main');git('remote','add','origin','https://github.com/'+repo+'.git');git('add','scripts');git('-c','user.name=fixture','-c','user.email=fixture@example.invalid','commit','-qm','fixture')
            rev=git('rev-parse','HEAD');candidate=root/'.worktrees/cu445';candidate.mkdir(parents=True)
            entry={'candidate_binding_sha256':'a'*64,'candidate_primary_root':str(root),'expected_sha':rev,'sessions':[session],'owner_current':owner,'project_item':current['item_id'],'mutation_owner':'GPT_CHAT','change_unit':'CU445','branch':'feat/cu445-next-agent-loop'}
            policy={'registered_repositories':{repo:entry}};checks=[]
            def select(r,value,request,p):
                self.assertEqual((r,value,request,p),(repo,entry,{'expected_sha':rev,'session':session},policy));return dict(entry)
            module=types.SimpleNamespace(ROOT=root,__file__=str(source),load_policy=lambda r:policy,select_registered_checkout=select,check_registered_root=lambda e,r:candidate,verify_candidate_origin=lambda *args:checks.append('origin'),check_head=lambda *args:checks.append('head'))
            read=registered_dev_job_readback(module,session,candidate);result=read(current,rev)
            self.assertEqual(result['owner_revision'],rev);self.assertEqual(result['expected_sha'],rev);self.assertEqual(result['root'],str(candidate));self.assertFalse(result['dispatch_authorized']);self.assertFalse(result['protected_writer_admitted']);self.assertEqual(checks,['origin','head'])
            self.assertIsNone(read({**current,'item_id':'wrong'},rev));source.write_text('# not committed\n');self.assertIsNone(read(current,rev))
    def test_registered_entry_does_not_invent_admission(self):
        # Assert the actual call boundary: the owner capability is mandatory,
        # even if the caller selects an ordinary status operation.
        with self.assertRaisesRegex(Conflict,'INSTALLED_EFFECT_OWNER_CAPABILITIES_REQUIRED'):
            run_registered_owner_operation(['status'],owner_job=None,session='fixture',owner_admission=None)
    def test_entry_calls_existing_native_cli_only_after_composition(self):
        owner=object();auth=lambda *a:False;capability=object()
        with patch.object(InstalledRuntime,'from_registered_dev_job') as build:
            build.return_value.main.return_value=7
            self.assertEqual(run_registered_owner_operation(['status'],owner_job=owner,session='fixture',owner_admission=auth,store_authority_reader=capability),7)
            build.assert_called_once_with(owner_job=owner,session='fixture',owner_admission=auth,store_authority_reader=capability)
            build.return_value.main.assert_called_once_with(['status'])
