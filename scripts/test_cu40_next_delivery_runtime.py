"""Initial GPT reservation must be delivered before an unrelated worker settles."""
import json, pathlib, tempfile, threading, time, unittest
from cu40_next_runtime import Runtime, Route
from cu40_next_isolated_store import IsolatedStore
from cu40_next_adapters import isolated_source_routes
from scripts.github_project_chat_turn_gate import plan_goal_actions,evaluate

class DeliveryRuntimeTests(unittest.TestCase):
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
        read=isolated_source_routes(root,m['blobs'],rev)['isolated_blob_read']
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
