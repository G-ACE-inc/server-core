"""Actual CLI mechanical completion and refill, without waiting for slow original."""
import json, os, pathlib, select, subprocess, sys, tempfile, threading, time, unittest
from cu40_next_runtime import Runtime, Route
from cu40_next_isolated_store import IsolatedStore
from cu40_next_adapters import isolated_source_routes
from cu40_next_cli import main
from scripts.github_project_chat_turn_gate import plan_goal_actions,evaluate


def child(directory):
    root=pathlib.Path.cwd();manifest=root/'operations/cu40-next-adopted-source-manifest.json'
    if not manifest.is_file():manifest=root/'adopted-source-manifest.json'
    m=json.loads(manifest.read_text());owner=m['owner_current'];rev=m['source_revision'];paths=list(m['blobs'])
    scope={'current':owner,'intent':'isolated actual mechanical rolling delivery regression'}
    def a(path,deps,route):
        return dict(requirements=['r'],depends_on=deps,resources=[path],owner_current=owner,intent=scope['intent'],effect='observe',runtime_route=route,source_path=path,source_revision=rev,verification_route='isolated_blob')
    actions={'a-slow':a(paths[0],[],'slow'),'b-fast':a(paths[1],[],'fast'),'c-next':a(paths[2],['b-fast'],'fast')}
    g=dict(scope=scope,objective='return mechanical completion and refill before unrelated read settles',requirements={'r':{'status':'MISSING','description':'mechanical completion event'}},actions=actions)
    t=dict(scope=scope,phase='START',profile='GPT_CHAT',manifest_verified=True,rule_plane_read=True,current_verified=True,purpose_verified=True,cu_verified=True,purpose_cu_aligned=True,source_evidence=owner,mutation_scope='read_only',remaining_actions=list(actions),independent_actions=[],completed_actions=[])
    read=isolated_source_routes(root,m['blobs'],rev)['isolated_blob_read'];store=IsolatedStore(directory);started=threading.Event()
    def mark(action,intent):
        # Actual invocation evidence in the test process, not a fake receipt.
        (directory/(intent['action']+'.started')).write_text(intent['id'])
        return read.run(action,intent)
    def slow(action,intent):
        started.set()
        if not select.select([sys.stdin],[],[],12)[0] or not sys.stdin.readline():raise RuntimeError('caller did not release slow read')
        return mark(action,intent)
    def fast(action,intent):
        if not started.wait(2):raise RuntimeError('slow operation did not start')
        return mark(action,intent)
    rt=Runtime(store,owner,plan_goal_actions,{'slow':Route(slow),'fast':Route(fast)},gate=evaluate,workers=2,budget_seconds=8)
    s=rt.start(g,t)
    return main(['--isolated-dir',str(directory),'--source-root',str(root),'--manifest',str(manifest),'--expected-revision',str(s['snapshot_revision']),'advance'],isolated_runtime=rt)

class DeliveryEventTests(unittest.TestCase):
    def test_first_mechanical_completion_refills_and_reaches_caller(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=pathlib.Path(tmp);(d/'.cu40-next-test-only').write_text('TEST ONLY\n')
            root=pathlib.Path.cwd();env={**os.environ,'PYTHONPATH':os.pathsep.join((str(root),str(root/'scripts')))}
            env.pop('PYTHONUNBUFFERED',None)
            p=subprocess.Popen([sys.executable,str(pathlib.Path(__file__).resolve()),'--child',str(d)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env)
            try:
                self.assertTrue(select.select([p.stdout],[],[],4)[0],'no completion event delivered before unrelated worker')
                s=json.loads(p.stdout.readline());self.assertIsNone(p.poll());self.assertFalse(s['execution_contract']['deadline_reached'])
                self.assertFalse(s['verified_complete']);self.assertFalse((d/'a-slow.started').exists())
                snap=IsolatedStore(d).load();self.assertEqual(snap['observations']['b-fast']['kind'],'OBSERVED');self.assertIn('c-next',snap['intents'])
                self.assertEqual((d/'b-fast.started').read_text(),snap['intents']['b-fast']['id'])
                # The newly dispatched original must actually run, rather than
                # merely being reserved and cancelled on the early return.
                deadline=time.monotonic()+3
                while not (d/'c-next.started').exists() and time.monotonic()<deadline:time.sleep(.01)
                self.assertTrue((d/'c-next.started').is_file());self.assertEqual((d/'c-next.started').read_text(),snap['intents']['c-next']['id']);self.assertFalse((d/'a-slow.started').exists())
                n=s['native_work'];self.assertTrue(n['evaluated_current_lines']);self.assertTrue(any(r['action']=='b-fast' and r['state']=='COMPLETE' for r in n['external_evaluation']['rows']))
                self.assertIn('補充 ',n['evaluated_summary_line'])
            finally:
                if p.poll() is None:
                    p.stdin.write(b'release\n');p.stdin.flush()
                out,err=p.communicate(timeout=14)
            self.assertEqual(p.returncode,0,err.decode());snap=IsolatedStore(d).load()
            self.assertEqual({a:o['kind'] for a,o in snap['observations'].items()},{'a-slow':'OBSERVED','b-fast':'OBSERVED','c-next':'OBSERVED'})
            self.assertEqual(len({i['id'] for i in snap['intents'].values()}),3)
            for name in snap['intents']:self.assertEqual((d/(name+'.started')).read_text(),snap['intents'][name]['id'])

if __name__=='__main__' and len(sys.argv)==3 and sys.argv[1]=='--child':raise SystemExit(child(pathlib.Path(sys.argv[2])))
