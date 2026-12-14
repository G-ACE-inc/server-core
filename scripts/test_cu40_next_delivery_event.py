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
    read=isolated_source_routes(pathlib.Path(os.environ.get('CU445_TEST_ADOPTED_ROOT',str(root))),m['blobs'],rev)['isolated_blob_read'];store=IsolatedStore(directory);started=threading.Event()
    def mark(action,intent):
        # Actual invocation evidence in the test process, not a fake receipt.
        marker=directory/(intent['action']+'.started')
        temporary=marker.with_suffix('.started.tmp')
        temporary.write_text(intent['id'])
        os.replace(temporary,marker)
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
    return main(['--isolated-dir',str(directory),'--source-root',os.environ.get('CU445_TEST_ADOPTED_ROOT',str(root)),'--manifest',str(manifest),'--expected-revision',str(s['snapshot_revision']),'advance'],isolated_runtime=rt)

class DeliveryEventTests(unittest.TestCase):
    def test_first_mechanical_completion_refills_and_reaches_caller(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=pathlib.Path(tmp);(d/'.cu40-next-test-only').write_text('TEST ONLY\n')
            root=pathlib.Path.cwd();env={**os.environ,'PYTHONPATH':os.pathsep.join((os.environ.get('CU445_TEST_ADOPTED_ROOT',str(root)),str(root/'scripts'),str(root)))}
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


class CanonicalDevlogOriginalTests(unittest.TestCase):
    def test_fixed_reader_uses_real_original_sources_and_rejects_wrong_identity(self):
        import hashlib,zipfile
        from contextlib import contextmanager
        from unittest.mock import patch
        from cu40_next_adapters import canonical_devlog_original_reader
        from cu40_next_runtime import digest,Conflict
        owner='https://github.com/G-ACE-inc/server-core/issues/445';repo='G-ACE-inc/server-core';tg='seigo-gace/TGserver'
        sha='a'*40;goal='b'*64;source_id='next-'+'1'*32;oid='next-'+'2'*32
        sa={'requirements':['T19'],'depends_on':[]};a={'depends_on':['source']}
        i={'action':'zero','id':oid,'payload_digest':digest(a),'binding':{'goal_identity':goal}}
        ref=f'https://github.com/{repo}/commit/{sha}'
        snapshot={'owner_current':owner,'goal_identity':goal,'goal':{'actions':{'source':sa,'zero':a}},
            'intents':{'source':{'id':source_id,'state':'OBSERVED','payload_digest':digest(sa),'binding':{'goal_identity':goal}}},
            'observations':{'source':{'id':source_id,'kind':'OBSERVED','revision':sha,'evidence':ref}},
            'turn':{'completed_actions':['source']}}
        raw={'kind':'gace-chat-devlog','occurred_at':'2026-12-13T00:00:00Z','session_id':'isolated-original','sequence':1,
            'repo':repo,'stream':'default','event_type':'CI_RESULT','severity':'info','summary':'Verified original',
            'outcome':'PASS','evidence':[ref],'privacy':{'redacted':True,'contains_internal_reasoning':False},
            'task_issue':owner,'commit_sha':sha,'workflow_run_id':12}
        event_id=hashlib.sha256('\n'.join(('gace.development.event.v1','chat',repo,'default','isolated-original','1')).encode()).hexdigest()
        relay={'schema':'gace-chat-devlog-relay-meta/v1','event_id':event_id,'gateway_receipt':{'event_id':event_id,'gateway_event_id':'gateway-id'}}
        gateway={'event_id':event_id,'expected_gateway_event_id':'gateway-id','mutation_performed':False}
        gateway_bytes=json.dumps(gateway).encode();gs=hashlib.sha256(gateway_bytes).hexdigest()
        streams={'stdout':{'bytes':len(gateway_bytes),'chars':len(gateway_bytes),'sha256':gs},
                 'stderr':{'bytes':0,'chars':0,'sha256':hashlib.sha256(b'').hexdigest()}}
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp);archive=base/'relay.zip';host_zip=base/'host.zip'
            with zipfile.ZipFile(archive,'w') as z:z.writestr('chat-development-event-meta.json',json.dumps(relay))
            with zipfile.ZipFile(host_zip,'w') as z:z.writestr('stdout.txt',gateway_bytes)
            h=hashlib.sha256(archive.read_bytes()).hexdigest();locator={
                'operation_id':oid,'goal_identity':goal,'payload_digest':digest(a),'source_action':'source',
                'source_operation_id':source_id,'source_action_digest':digest(sa),'relay_issue':3,'comment_id':4,
                'relay_run_id':5,'relay_artifact_id':6,'relay_archive_sha256':h,
                'gateway_host':{'request_id':'req_'+'a'*24,'source_run_id':7,'source_commit':sha,'private_run_id':8,'artifact_id':9,'stdout_sha256':gs},
                'zero':{'zero_issue':10,'zero_run_id':11,'zero_artifact_id':12,'zero_archive_sha256':'c'*64,'source_revision':sha,'telegram_message_id':13}}
            url=f'https://github.com/{tg}/issues/3#issuecomment-4';runurl=f'https://github.com/{tg}/actions/runs/5'
            comment={'id':4,'html_url':url,'issue_url':f'https://api.github.com/repos/{tg}/issues/3',
                     'user':{'login':'seigo-gace'},'body':'[DEVLOG]'+json.dumps(raw)}
            calls=[];bad_page=False;changed_count=False;issue_reads=0
            def api(path,**kw):
                nonlocal issue_reads
                calls.append(path)
                if path.endswith('/issues/comments/4'):return comment
                if path.endswith('/issues/3'):
                    issue_reads+=1
                    return {'number':3,'comments':117 if changed_count and issue_reads%2==0 else 116,'updated_at':'2026-12-13T00:00:00Z'}
                if path.endswith('/actions/runs/5'):return {'id':5,'head_sha':sha,'repository':{'full_name':tg},'event':'issue_comment','status':'completed','conclusion':'success','actor':{'login':'seigo-gace'},'path':'.github/workflows/tgserver-zero-devlog-relay.yml'}
                if '/contents/' in path:
                    p=path.split('/contents/',1)[1].split('?')[0]
                    blob='d7a7797ef92d3e40f9625455166c1f440960443f' if p.startswith('.github') else '27089ac1fd2fecf308390412fdc3ed1360f7d1e3'
                    return {'path':p,'type':'file','sha':blob}
                if '/artifacts?' in path:return {'total_count':1,'artifacts':[{'id':6,'name':'tgserver-chat-devlog-5','expired':False,'digest':'sha256:'+h,'workflow_run':{'id':5,'head_sha':sha},'size_in_bytes':archive.stat().st_size}]}
                if '/comments?' in path:
                    if '&page=2' in path:
                        rows=[{'id':n,'user':{'login':'seigo-gace'},'body':'unrelated'} for n in range(101,116)]
                        rows.append({'id':1 if bad_page else 116,'user':{'login':'github-actions[bot]'},'body':f'- event_id: {event_id}\n- gateway_event_id: gateway-id\n- artifact: tgserver-chat-devlog-5\n- workflow run: {runurl}'})
                        return rows
                    return [{'id':n,'user':{'login':'seigo-gace'},'body':'unrelated'} for n in range(1,101)]
                raise AssertionError(path)
            def download(repository,artifact_id,path,limit,run):
                self.assertEqual((repository,artifact_id),(tg,6));path.write_bytes(archive.read_bytes())
            def restore(repo_arg,rid,rq,**kw):
                self.assertEqual((repo_arg,rid,rq),(repo,7,locator['gateway_host']['request_id']))
                return {'repository':repo,'run_id':7,'request_id':rq,'source_sha':sha,'result_verified':True,'exit_code':0,'command_id':'host.command','stream_metadata':streams}
            @contextmanager
            def private(rid,rq,expected,**kw):
                self.assertEqual((rid,rq,expected),(8,locator['gateway_host']['request_id'],streams))
                yield host_zip,{'repository':tg,'run_id':8,'artifact_id':9,'request_id':rq,'output_complete':True,'streams':streams}
            reader=canonical_devlog_original_reader(lambda *_:locator)
            with patch('scripts.chat_cu_continuation.api_read',side_effect=api),patch('scripts.chat_host_observation_gh_restore._download_artifact',side_effect=download),patch('scripts.chat_host_observation_gh_restore.restore',side_effect=restore),patch('scripts.chat_host_observation_gh_restore.private_host_output',side_effect=private):
                record=reader(a,i,snapshot)
                self.assertEqual(record['event']['event_id'],event_id);self.assertEqual(record['source_ref'],url)
                self.assertEqual(record['gateway'],gateway);self.assertEqual(record['zero'],locator['zero'])
                self.assertTrue(any('&page=2' in p for p in calls))
                bad_page=True
                with self.assertRaisesRegex(Conflict,'OWNER_ZERO_RELAY_RECEIPT_UNVERIFIED'):reader(a,i,snapshot)
                bad_page=False;changed_count=True;issue_reads=0
                with self.assertRaisesRegex(Conflict,'OWNER_ZERO_RELAY_RECEIPT_UNVERIFIED'):reader(a,i,snapshot)
                changed_count=False
                before=len(calls);locator['source_operation_id']='next-'+'9'*32
                with self.assertRaisesRegex(Conflict,'OWNER_ZERO_SOURCE_BINDING_INVALID'):reader(a,i,snapshot)
                self.assertEqual(len(calls),before)
                locator['source_operation_id']=source_id;locator['relay_archive_sha256']='0'*64
                with self.assertRaisesRegex(Conflict,'OWNER_ZERO_RELAY_ARTIFACT_UNVERIFIED'):reader(a,i,snapshot)

if __name__=='__main__' and len(sys.argv)==3 and sys.argv[1]=='--child':raise SystemExit(child(pathlib.Path(sys.argv[2])))
