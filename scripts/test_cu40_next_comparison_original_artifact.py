"""Existing private Host artifact -> independently evaluated comparison original."""
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
import hashlib,json,tempfile,unittest,zipfile
from unittest.mock import patch
from cu40_next_runtime import Conflict
from cu40_next_comparison import read_comparison_host_original,compare_original_trials,IDENTITY,COUNTS,TIMES

class OriginalArtifactTests(unittest.TestCase):
    def setUp(self):
        self.owner='https://github.com/G-ACE-inc/server-core/issues/445'
        self.snapshot={'owner_current':self.owner}
        self.ref=self.owner
        self.trial=dict(pair_id='actual-pair',engine='next',run_identity='original-next',
            condition={k:('a'*40 if k=='start_sha' else 'b'*64 if k.endswith('_digest') else 'same') for k in IDENTITY},
            result='COMPLETE',evidence_refs=[self.ref],accepted_requirements=['r'],required_requirements=['r'],
            cost=0,**{k:0 for k in COUNTS},**{k:1.0 for k in TIMES})
        self.raw=json.dumps(self.trial,separators=(',',':')).encode()
        self.sha=hashlib.sha256(self.raw).hexdigest()
        self.loc=dict(request_id='req_'+'1'*24,source_run_id=11,private_run_id=22,artifact_id=33)
        self.row=dict(pair_id='actual-pair',engine='next',run_identity='original-next',ref=self.ref,sha256=self.sha,host_original=self.loc)
        self.streams={'stdout':dict(bytes=len(self.raw),chars=len(self.raw.decode()),sha256=self.sha),
                      'stderr':dict(bytes=0,chars=0,sha256=hashlib.sha256(b'').hexdigest())}
        self.proof={'repository':'seigo-gace/TGserver','run_id':22,'artifact_id':33,'request_id':self.loc['request_id'],
            'output_complete':True,'streams':self.streams}
        self.observed={'repository':'G-ACE-inc/server-core','run_id':11,'request_id':self.loc['request_id'],
            'result_verified':True,'stream_metadata':self.streams}
    @contextmanager
    def private(self,run_id,request,streams,**kwargs):
        self.assertEqual((run_id,request,streams),(22,self.loc['request_id'],self.streams))
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'output.zip'
            with zipfile.ZipFile(path,'w') as z:z.writestr('stdout.txt',self.raw)
            yield path,self.proof
    def test_real_existing_reader_path_and_inventory_authorization(self):
        with patch('scripts.chat_host_observation_gh_restore.restore',return_value=self.observed) as restore, \
                patch('scripts.chat_host_observation_gh_restore.private_host_output',side_effect=self.private) as private:
            self.assertEqual(read_comparison_host_original(self.row,self.snapshot),self.raw)
            self.assertEqual(restore.call_args.args,('G-ACE-inc/server-core',11,self.loc['request_id']))
            self.assertEqual(private.call_args.args,(22,self.loc['request_id'],self.streams))
            result=compare_original_trials(self.snapshot,inventory_reader=lambda _: [self.row],
                inventory_authorizer=lambda *_:True,original_reader=lambda *_:self.fail('alternate reader used'))
            self.assertEqual(result['missing_originals'],[])
            self.assertEqual(result['pairs'][0]['classification'],'PAIR_MISSING')
            self.assertFalse(result['formal_accepted'])
            before=restore.call_count
            with self.assertRaisesRegex(Conflict,'COMPARISON_ORIGINAL_INVENTORY_UNAUTHORIZED'):
                compare_original_trials(self.snapshot,inventory_reader=lambda _: [self.row],
                    inventory_authorizer=lambda *_:False,original_reader=lambda *_:self.fail('read'))
            self.assertEqual(restore.call_count,before)
    def test_wrong_private_artifact_retained_missing(self):
        self.proof['artifact_id']=999
        with patch('scripts.chat_host_observation_gh_restore.restore',return_value=self.observed), \
                patch('scripts.chat_host_observation_gh_restore.private_host_output',side_effect=self.private):
            result=compare_original_trials(self.snapshot,inventory_reader=lambda _: [self.row],
                inventory_authorizer=lambda *_:True,original_reader=lambda *_:self.fail('alternate reader used'))
            self.assertEqual(len(result['missing_originals']),1)
            self.assertEqual(result['total_pairs'],1)
            self.assertFalse(result['minimum_candidate'])
    def test_unverified_receipt_or_different_digest_never_reads_private_output(self):
        self.observed['result_verified']=False
        with patch('scripts.chat_host_observation_gh_restore.restore',return_value=self.observed), \
                patch('scripts.chat_host_observation_gh_restore.private_host_output') as private:
            with self.assertRaisesRegex(Conflict,'COMPARISON_HOST_RECEIPT_UNVERIFIED'):
                read_comparison_host_original(self.row,self.snapshot)
            self.observed['result_verified']=True
            row={**self.row,'sha256':'0'*64}
            with self.assertRaisesRegex(Conflict,'COMPARISON_HOST_TRIAL_DIGEST_UNVERIFIED'):
                read_comparison_host_original(row,self.snapshot)
            private.assert_not_called()

    def test_multi_record_stdout_exact_trial_bytes(self):
        # Existing producer may retain progress lines and both trial records
        # in a single original. The selected record remains byte-for-byte.
        selected=self.raw
        prefix='{"progress":"日本語"}\n{"comparison_trials":['.encode()
        suffix=b',{"other":"unselected"}]}\n'
        self.raw=prefix+selected+suffix
        self.streams['stdout'].update(bytes=len(self.raw),chars=len(self.raw.decode()),
                                      sha256=hashlib.sha256(self.raw).hexdigest())
        span={'offset':len(prefix),'length':len(selected),'stdout_sha256':self.streams['stdout']['sha256']}
        row={**self.row,'host_original':{**self.loc,'stdout_span':span}}
        with patch('scripts.chat_host_observation_gh_restore.restore',return_value=self.observed), \
                patch('scripts.chat_host_observation_gh_restore.private_host_output',side_effect=self.private) as private:
            self.assertEqual(read_comparison_host_original(row,self.snapshot),selected)
            result=compare_original_trials(self.snapshot,inventory_reader=lambda _: [row],
                inventory_authorizer=lambda *_:True,original_reader=lambda *_:self.fail('alternate reader used'))
            self.assertEqual(result['missing_originals'],[])
            self.assertEqual(result['pairs'][0]['classification'],'PAIR_MISSING')
            self.assertFalse(result['formal_accepted'])
            bad={**row,'host_original':{**row['host_original'],'stdout_span':{**span,'offset':span['offset']+1}}}
            with self.assertRaisesRegex(Conflict,'COMPARISON_HOST_TRIAL_DIGEST_UNVERIFIED'):
                read_comparison_host_original(bad,self.snapshot)
            bad={**row,'host_original':{**row['host_original'],'stdout_span':{**span,'length':len(self.raw)}}}
            with self.assertRaisesRegex(Conflict,'COMPARISON_HOST_ORIGINAL_SPAN_INVALID'):
                read_comparison_host_original(bad,self.snapshot)
            calls=private.call_count
            bad={**row,'host_original':{**row['host_original'],'stdout_span':{**span,'stdout_sha256':'0'*64}}}
            with self.assertRaisesRegex(Conflict,'COMPARISON_HOST_TRIAL_DIGEST_UNVERIFIED'):
                read_comparison_host_original(bad,self.snapshot)
            self.assertEqual(private.call_count,calls)
            bad={**row,'host_original':{**row['host_original'],'stdout_span':{**span,'offset':True}}}
            with self.assertRaisesRegex(Conflict,'COMPARISON_HOST_ORIGINAL_SPAN_INVALID'):
                read_comparison_host_original(bad,self.snapshot)

    def test_mapped_trial_checks_apply_to_existing_host_original_route(self):
        from cu40_next_adapters import OWNER_PRODUCT_PAIRS
        from cu40_next_runtime import digest
        from cu40_next_comparison import comparison_original_observation
        _,parent,follow,effect,resource,req=next(p for p in OWNER_PRODUCT_PAIRS if p[0]=='comparison')
        a=dict(owner_current=self.owner,intent='fixture',effect=effect,resources=[resource],
               requirements=req.split(),verification_route='owner_execution_readback',depends_on=[])
        goal='a'*64;rev='b'*40
        i=dict(action=parent,id='next-parent',state='AWAIT_ACCEPTANCE',binding={'goal_identity':goal},
               payload_digest=digest(a),owner_comparison_readback_only=True)
        s=dict(owner_current=self.owner,goal_identity=goal,revision=9,goal={'scope':{'current':self.owner,'intent':'fixture'},'actions':{parent:a,follow:{**a,'effect':'observe','depends_on':[parent]}}},
               intents={parent:i},turn={'pending_actions':{parent:i['id']},'completed_actions':[]},observations={},mapping_history=[])
        rows=[];originals={}
        for j in range(3):
            for engine in ('baseline','next'):
                name=parent+'-actual-'+str(j)+'-'+engine;ident='next-'+str(j)+'-'+engine
                value={**deepcopy(self.trial),'pair_id':str(j),'engine':engine,'run_identity':ident}
                spec={k:deepcopy(value[k]) for k in ('pair_id','engine','condition','required_requirements')}
                child={**a,'owner_trial':spec,'owner_delivery_parent':{'action':parent,'kind':'comparison','digest':digest(a)}}
                s['goal']['actions'][name]=child
                s['intents'][name]={'id':ident,'payload_digest':digest(child),'binding':{'goal_identity':goal}}
                originals[ident]=value
                rows.append({**self.row,'pair_id':str(j),'engine':engine,'run_identity':ident})
        def observe():
            for row in rows:
                row['sha256']=hashlib.sha256(json.dumps(originals[row['run_identity']]).encode()).hexdigest()
            return comparison_original_observation(s,a,i,{},installed_revision=rev,
                inventory_reader=lambda _:deepcopy(rows),original_reader=lambda *_:self.fail('alternate reader used'),
                inventory_authorizer=lambda *_:True)
        def host_read(row,_):return json.dumps(originals[row['run_identity']]).encode()
        with patch('cu40_next_comparison.read_comparison_host_original',side_effect=host_read) as reader:
            # Authentic fixture bytes with no independently settled work may
            # not count as a completed comparison. The real child evaluator
            # sees missing completion and work receipt in this snapshot.
            self.assertEqual(observe().kind,'UNKNOWN')
            self.assertEqual(reader.call_count,6)
            for value in originals.values():value.update(result='CENSORED',accepted_requirements=[])
            self.assertEqual(observe().kind,'OBSERVED')
            originals['next-0-next']['condition']['model']='different'
            self.assertEqual(observe().kind,'UNKNOWN')
            originals['next-0-next']['condition']['model']=self.trial['condition']['model']
            originals['next-0-next']['required_requirements']=['unmapped']
            self.assertEqual(observe().kind,'UNKNOWN')
