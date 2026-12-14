"""Initial GPT reservation must be delivered before an unrelated worker settles."""
import os, json, pathlib, tempfile, threading, time, unittest
from cu40_next_runtime import Runtime, Route
from cu40_next_isolated_store import IsolatedStore
from cu40_next_adapters import isolated_source_routes
from scripts.github_project_chat_turn_gate import plan_goal_actions,evaluate

class DeliveryRuntimeTests(unittest.TestCase):
    def test_recovery_diagnostic_preserves_original_and_deduplicates(self):
        from copy import deepcopy
        from cu40_next_runtime import Observation,recovery_category
        root=pathlib.Path.cwd();manifest=root/'operations/cu40-next-adopted-source-manifest.json'
        if not manifest.is_file():manifest=root/'adopted-source-manifest.json'
        m=json.loads(manifest.read_text());owner=m['owner_current'];rev=m['source_revision'];scope={'current':owner,'intent':'original recovery diagnostic regression'}
        a=dict(requirements=['r'],depends_on=[],resources=['original'],owner_current=owner,intent=scope['intent'],effect='observe',runtime_route='original',source_revision=rev,verification_route=None)
        g=dict(scope=scope,objective='recover the original operation without repeating its effect',requirements={'r':{'status':'MISSING','description':'original recovery'}},actions={'original':a})
        t=dict(scope=scope,phase='START',profile='GPT_CHAT',manifest_verified=True,rule_plane_read=True,current_verified=True,purpose_verified=True,cu_verified=True,purpose_cu_aligned=True,source_evidence=owner,mutation_scope='read_only',remaining_actions=list(g['actions']),independent_actions=[],completed_actions=[])
        calls=[];broken=[True]
        def dispatch(a,i):calls.append(('dispatch',i['id']));raise RuntimeError('sensitive dispatch text')
        def recover(a,i):
            calls.append(('recover',i['id']))
            if broken[0]:raise TimeoutError('sensitive transport text')
            return Observation('OBSERVED',owner,rev,'original recovered')
        with tempfile.TemporaryDirectory() as tmp:
            d=pathlib.Path(tmp);(d/'.cu40-next-test-only').write_text('TEST ONLY\n');store=IsolatedStore(d)
            r=Runtime(store,owner,plan_goal_actions,{'original':Route(dispatch,recover=recover)},gate=evaluate)
            status=r.start(g,t);status=r.advance(status['snapshot_revision']);identifier=status['pending_actions']['original']
            status=r.recover(status['snapshot_revision']);o=store.load()['observations']['original']
            self.assertEqual(o['kind'],'UNKNOWN');self.assertEqual(o['id'],identifier);self.assertNotIn('sensitive',json.dumps(o))
            diag=status['evidence_refs'][0]['recovery_diagnostic'];self.assertEqual(diag['category'],'TRANSIENT_TRANSPORT_FAILURE');self.assertFalse(diag['new_effect_authorized'])
            history=deepcopy(store.load()['observation_history']);status=r.recover(status['snapshot_revision']);self.assertEqual(store.load()['observations']['original'],o);self.assertEqual(store.load()['observation_history'],history)
            broken[0]=False;status=r.recover(status['snapshot_revision']);self.assertEqual(store.load()['observations']['original']['kind'],'OBSERVED');self.assertEqual(store.load()['observations']['original']['id'],identifier)
            self.assertEqual([c for c in calls if c[0]=='dispatch'],[('dispatch',identifier)]);self.assertFalse(status['verified_complete'])
        self.assertEqual(recovery_category('OWNER_ZERO_SOURCE_CI_LOCATOR_MISSING'),'ORIGINAL_RECEIPT_MISSING')
        self.assertEqual(recovery_category('untrusted mismatch text'),'UNCLASSIFIED')

    def test_initial_gpt_packet_is_returned_while_original_worker_unsettled(self):
        root=pathlib.Path.cwd();manifest=root/'operations/cu40-next-adopted-source-manifest.json'
        if not manifest.is_file():manifest=root/'adopted-source-manifest.json'
        m=json.loads(manifest.read_text());owner=m['owner_current'];rev=m['source_revision'];paths=list(m['blobs'])
        scope={'current':owner,'intent':'isolated initial reservation delivery regression'}
        def a(resource,route=None,path=None):
            return dict(requirements=['r'],depends_on=[],resources=[resource],owner_current=owner,intent=scope['intent'],effect='observe',runtime_route=route,source_path=path,source_revision=rev,verification_route='isolated_blob')
        g=dict(scope=scope,objective='return original packet before independent result',requirements={'r':{'status':'MISSING','description':'initial packet delivery'}},actions={'machine':a('machine','gated',paths[0]),'gpt':a('gpt')})
        t=dict(scope=scope,phase='START',profile='GPT_CHAT',manifest_verified=True,rule_plane_read=True,current_verified=True,purpose_verified=True,cu_verified=True,purpose_cu_aligned=True,source_evidence=owner,mutation_scope='read_only',remaining_actions=list(g['actions']),independent_actions=[],completed_actions=[])
        started=threading.Event();release=threading.Event();finished=threading.Event();calls=[]
        read=isolated_source_routes(pathlib.Path(os.environ.get('CU445_TEST_ADOPTED_ROOT',str(root))),m['blobs'],rev)['isolated_blob_read']
        def worker(action,intent):
            calls.append(intent['id']);started.set()
            try:
                if not release.wait(5):raise RuntimeError('caller did not release original read')
                return read.run(action,intent)
            finally:finished.set()
        with tempfile.TemporaryDirectory() as tmp:
            directory=pathlib.Path(tmp);(directory/'.cu40-next-test-only').write_text('TEST ONLY\n');store=IsolatedStore(directory)
            r=Runtime(store,owner,plan_goal_actions,{'gated':Route(worker)},gate=evaluate,workers=2,budget_seconds=2)
            s=r.start(g,t)
            try:
                s=r.advance(s['snapshot_revision']);self.assertTrue(started.wait(1))
                self.assertFalse(finished.is_set());self.assertEqual(s['execution_contract']['next_operation'],'execute_claimed_gpt_and_reconcile_original_ids')
                packet=next(x for x in s['next_packet'] if x['action']=='gpt');self.assertFalse(packet['claim_required']);self.assertTrue(packet['operation_id'])
                self.assertEqual(s['execution_contract']['continuing_operations'][0]['operation_id'],calls[0]);self.assertEqual(store.load()['turn']['pending_actions']['machine'],calls[0])
            finally:
                release.set();deadline=time.monotonic()+5
                while store.load()['intents'].get('machine',{}).get('state') not in ('OBSERVED','FAILED') and time.monotonic()<deadline:time.sleep(.01)
            self.assertEqual(len(calls),1);self.assertEqual(store.load()['observations']['machine']['kind'],'OBSERVED')
