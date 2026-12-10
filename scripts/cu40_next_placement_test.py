"""Candidate-only placement smoke test for the existing isolated dev.job lane.

Checks the actual Git checkout and pinned source, not an authority grant.
"""
import json, pathlib, subprocess, sys, unittest
HERE=pathlib.Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(HERE))
from cu40_next_installed import candidate_revision
from cu40_next_adapters import verify_adopted_manifest_authority,verify_adopted_source_tree

class CandidatePlacementTests(unittest.TestCase):
    def test_tracked_source_and_native_cli(self):
        manifest=json.loads((ROOT/'operations/cu40-next-adopted-source-manifest.json').read_text())
        verify_adopted_manifest_authority(manifest)
        self.assertEqual(verify_adopted_source_tree(ROOT,manifest['blobs']),ROOT)
        head=subprocess.run(['git','-C',str(ROOT),'rev-parse','HEAD'],check=True,capture_output=True,text=True,timeout=5).stdout.strip()
        self.assertEqual(candidate_revision(),head)
        for argv in ([sys.executable,'-B',str(HERE/'cu40_next_cli.py'),'--help'],[sys.executable,'-B','-m','scripts.cu40_next_cli','--help']):
            result=subprocess.run(argv,cwd=ROOT,check=True,capture_output=True,timeout=5)
            self.assertIn(b'--active-only',result.stdout)

class CandidateNativeContractTests(unittest.TestCase):
    """Focused candidate CI regression; not a live Host or formal acceptance."""
    def test_gpt_submit_runs_next_actual_runtime_operation(self):
        import tempfile
        from types import SimpleNamespace
        from cu40_next_runtime import Runtime, Route, Observation
        from cu40_next_isolated_store import IsolatedStore
        from cu40_next_cli import execute_operation
        from scripts.github_project_chat_turn_gate import plan_goal_actions,evaluate
        owner='https://github.com/G-ACE-inc/server-core/issues/445'
        rev='2fdf07d65a6dbe73b6b7e12b00e4f93f753e6f60'
        scope={'current':owner,'intent':'candidate-only native regression'}
        def action(name,deps,route=None):
            return dict(requirements=['r'],depends_on=deps,resources=[name],owner_current=owner,intent=scope['intent'],effect='observe',runtime_route=route,source_revision=rev,verification_route='candidate-test')
        actions={'gpt':action('gpt',[]),'next':action('next',['gpt'],'read')}
        goal=dict(scope=scope,objective='Verify candidate native chain',requirements={'r':{'status':'MISSING','description':'CI only'}},actions=actions)
        turn=dict(scope=scope,phase='START',profile='GPT_CHAT',manifest_verified=True,rule_plane_read=True,current_verified=True,purpose_verified=True,cu_verified=True,purpose_cu_aligned=True,source_evidence=owner,mutation_scope='read_only',remaining_actions=list(actions),independent_actions=[],completed_actions=[])
        with tempfile.TemporaryDirectory() as tmp:
            path=pathlib.Path(tmp);(path/'.cu40-next-test-only').write_text('TEST ONLY\n');store=IsolatedStore(path);effects=[]
            def read(a,i):effects.append(i['id']);return Observation('OBSERVED',owner,rev)
            rt=Runtime(store,owner,plan_goal_actions,{'read':Route(read)},gate=evaluate,verifiers={'candidate-test':lambda a,i,c:Observation('OBSERVED',owner,rev)})
            state=rt.start(goal,turn);state=execute_operation(rt,SimpleNamespace(operation='advance',expected_revision=state['snapshot_revision']),{})
            packet=state['native_work']['work'][0];self.assertEqual(packet['stage'],'EXECUTE_MAPPED_WORK');self.assertIsNotNone(packet['operation_id']);self.assertEqual(effects,[])
            # Candidate submission is not acceptance, and the CLI must execute
            # the newly unlocked dependent operation within the same call.
            payload={**packet['candidate_identity'],'result':{'fixture':'candidate CI'}};f=path/'candidate.json';f.write_text(json.dumps(payload))
            state=execute_operation(rt,SimpleNamespace(operation='submit',expected_revision=state['snapshot_revision'],action='gpt',input=str(f)),{})
            snap=store.load();self.assertEqual(snap['observations']['gpt']['id'],packet['operation_id']);self.assertEqual(effects,[snap['observations']['next']['id']]);self.assertFalse(state['native_work']['completion_is_verified'])
    def test_completed_skip_is_not_positive_coverage(self):
        from cu40_next_adapters import verified_skip_count
        log='test_one (suite.Test.test_one) ... skipped missing input\n\nRan 1 test in 0.001s\n\nOK (skipped=1)\n'
        self.assertEqual(verified_skip_count(log),1)
        self.assertEqual(verified_skip_count(log.replace('skipped=1','skipped=2')),0)

if __name__=='__main__':unittest.main()
