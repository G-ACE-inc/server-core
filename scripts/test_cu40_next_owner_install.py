"""Owner launcher/registry readback: isolated actual Git, no Host authorization."""
import hashlib,json,os,re,subprocess,tempfile,types,unittest
from pathlib import Path
from unittest.mock import patch
from cu40_next_installed import InstalledRuntime,registered_dev_job_admission,registered_dev_job_readback,run_registered_owner_operation
from cu40_next_runtime import Conflict

class Tests(unittest.TestCase):

    def test_status_projection_loss_defers_review_without_false_ready(self):
        from cu40_next_cli import projection_limited_status
        status={'schema_version':'cu40-next.status.v1','snapshot_revision':5,'goal_identity':'g',
                'phase':'ACTIVE','disposition':'CONTINUATION_REVIEW_REQUIRED','next_packet':[],
                'continuation_review':{'gpt_review_packet':{'operation':'replan'}},
                'execution_contract':{},'verified_complete':False}
        actual=projection_limited_status(status,[],['blocked'])
        self.assertEqual(actual['disposition'],'WAIT_OR_RECONCILE')
        self.assertIsNone(actual['continuation_review'])
        self.assertEqual(actual['projection_deferred_review'],status['continuation_review'])
        self.assertEqual(actual['dependency_projection_pending'],['blocked'])
        self.assertFalse(actual['verified_complete'])
        self.assertEqual(actual['execution_contract']['next_operation'],'resume_existing_to_verify_dependency_current')
        self.assertEqual(status['disposition'],'CONTINUATION_REVIEW_REQUIRED')

    def test_protected_native_reconcile_projects_settlement_before_refill(self):
        from unittest.mock import Mock
        from cu40_next_runtime import Runtime
        from cu40_next_protected_store import ProtectedStore
        from cu40_next_cli import main
        owner='https://github.com/G-ACE-inc/server-core/issues/445'
        for scenario in ('verified','lost','unverified','newer'):
            with self.subTest(scenario=scenario):
                events=[];state={'revision':5,'phase':'ACTIVE','turn':{'pending_actions':{'original':'next-original'}}}
                runtime=Mock(spec=Runtime);runtime.isolated=False;runtime.product_scope=True;runtime.owner=owner
                runtime.store=Mock(spec=ProtectedStore)
                runtime.store.load.side_effect=lambda:dict(state)
                def settle(revision,action):
                    self.assertEqual((revision,action),(5,'original'))
                    events.append(('reconcile',revision));state['revision']=6
                    return {'snapshot_revision':6,'phase':'ACTIVE'}
                def advance(revision,**kwargs):
                    self.assertEqual(kwargs,{'recover_pending':False})
                    events.append(('advance',revision));state['revision']=7
                    return {'snapshot_revision':7,'phase':'ACTIVE'}
                def project():
                    rev=state['revision'];events.append(('project',rev))
                    if rev==6 and scenario=='lost':raise OSError('lost response')
                    return {'projection':{'revision':rev+1 if rev==6 and scenario=='newer' else rev,
                                          'snapshot_sha256':'a'*64},
                            'readback_verified':not (rev==6 and scenario=='unverified')}
                runtime.reconcile.side_effect=settle;runtime.advance.side_effect=advance
                out=[]
                with patch('cu40_next_cli.verify_adopted_manifest_authority'):
                    code=main(['--expected-revision','5','--action','original','reconcile'],
                              installed_runtime=runtime,installed_manifest={'owner_current':owner},
                              installed_projection=project,result_sink=out.append)
                runtime.reconcile.assert_called_once_with(5,'original')
                if scenario=='verified':
                    self.assertEqual(code,0)
                    self.assertEqual(events,[('project',5),('reconcile',5),('project',6),('advance',6),('project',7)])
                    self.assertEqual(out[0]['snapshot_revision'],7)
                else:
                    self.assertEqual(code,1)
                    self.assertEqual(events,[('project',5),('reconcile',5),('project',6)])
                    runtime.advance.assert_not_called()
                    self.assertEqual(out[0]['error'],'CURRENT_PROJECTION_UNRESOLVED')
                    self.assertTrue(out[0]['local_operation_applied'])
                    self.assertEqual(out[0]['snapshot_revision'],6)


    def test_t17_producer_uses_settled_child_host_originals(self):
        from copy import deepcopy
        from cu40_next_installed import produce_registered_both_hosts_original
        from cu40_next_runtime import digest
        goal='a'*64;parent='T17-parent';action={'requirements':['T17']}
        intent={'action':parent,'id':'next-'+'a'*32,'payload_digest':digest(action)}
        snap={'goal_identity':goal,'goal':{'actions':{parent:action}},'intents':{parent:intent},
              'observations':{},'candidates':{},'turn':{'completed_actions':[]},'mapping_history':[]}
        runs={};jobs={}
        for index,target in enumerate(('contabo','gserver'),1):
            name=parent+'-'+target;op='next-'+str(index)*32
            mapped={'owner_delivery_parent':{'action':parent,'digest':digest(action),'kind':'both-hosts','target':target}}
            rid='req_'+str(index)*24;rev=str(index)*40;run_id=100+index
            bounded={'repository':'G-ACE-inc/server-core' if target=='contabo' else 'seigo-gace/G-ACEserver',
                     'repo_sha':'b'*40}
            if target=='gserver':bounded['host_target']='gserver'
            packet={'operation_id':op,'action_digest':digest(mapped),'request_id':rid,'request_blob':'c'*40,
                'request_sha256':'d'*64,'selected_command_sha256':'e'*64,
                'request_text':json.dumps({'bounded_host_request':bounded})}
            i={'id':op,'state':'OBSERVED','host_stage':'EVALUATED','payload_digest':digest(mapped),
                'binding':{'goal_identity':goal},'prepared_host':packet}
            if index==1:i['host_progress']={'request_id':rid,'commit_sha':rev,'run_id':run_id}
            else:snap['candidates'][name]={'result':{'commit_sha':rev,'run_id':run_id}}
            snap['goal']['actions'][name]=mapped;snap['intents'][name]=i
            snap['observations'][name]={'id':op,'kind':'OBSERVED','revision':rev}
            snap['turn']['completed_actions'].append(name)
            runs[run_id]={'id':run_id,'head_sha':rev,'status':'completed','conclusion':'success',
                'event':'push','path':'.github/workflows/chatgpt-live-api-verify.yml','run_attempt':1}
            jobs[run_id]={'id':200+index,'name':'live-dogfood','run_id':run_id,'head_sha':rev,
                'run_attempt':1,'status':'completed','conclusion':'success'}
        def api(path):
            rid=int(path.split('/runs/')[1].split('/')[0])
            if '/jobs?' in path:return {'total_count':1,'jobs':[jobs[rid]]}
            return runs[rid]
        record={'kind':'both-hosts','operation_id':intent['id'],'action_digest':intent['payload_digest'],
                'goal_identity':goal,'original':{'legacy_before':'f'*64,'legacy_after':'f'*64,'required_ci':[]}}
        def produce(state):return produce_registered_both_hosts_original(action,intent,state,
            original_reader=lambda *a:deepcopy(record),source_api=api)
        result=produce(snap)
        self.assertEqual(result['original']['hosts']['contabo']['run_id'],101)
        self.assertEqual(result['original']['hosts']['gserver']['job_id'],202)
        self.assertNotIn('hosts',record['original'])
        stale=deepcopy(snap);stale['intents'][parent+'-gserver']['state']='UNKNOWN'
        self.assertIsNone(produce(stale))
        stale=deepcopy(snap);stale['candidates'][parent+'-gserver']['result']['commit_sha']='0'*40
        self.assertIsNone(produce(stale))
        jobs[102]['run_attempt']=2
        self.assertIsNone(produce(snap))

    def test_native_both_hosts_parent_requires_two_exact_settled_children(self):
        from copy import deepcopy
        from cu40_next_installed import _ready_both_hosts_parent
        from cu40_next_adapters import OWNER_PRODUCT_PAIRS
        from cu40_next_runtime import digest
        owner='https://github.com/G-ACE-inc/server-core/issues/445';goal='a'*64
        _,parent,_,effect,resource,req=next(p for p in OWNER_PRODUCT_PAIRS if p[0]=='both-hosts')
        action={'owner_current':owner,'intent':'original','effect':effect,'resources':[resource],
                'requirements':req.split(),'verification_route':'owner_execution_readback'}
        snap={'owner_current':owner,'goal_identity':goal,'revision':9,'phase':'ACTIVE',
              'goal':{'scope':{'current':owner,'intent':'original'},'actions':{parent:action}},
              'turn':{'completed_actions':[]},'mapping_history':[],'intents':{},'observations':{}}
        status={'phase':'ACTIVE','goal_identity':goal,'snapshot_revision':9,'ready_actions':[parent]}
        for target in ('contabo','gserver'):
            name=parent+'-actual-'+target
            mapped={'owner_delivery_parent':{'action':parent,'digest':digest(action),'target':target,'kind':'both-hosts'}}
            snap['goal']['actions'][name]=mapped;op='next-'+target
            snap['intents'][name]={'id':op,'state':'OBSERVED','host_stage':'EVALUATED','payload_digest':digest(mapped),
                'binding':{'goal_identity':goal},'prepared_host':{'operation_id':op,'action_digest':digest(mapped)}}
            snap['observations'][name]={'id':op,'kind':'OBSERVED'};snap['turn']['completed_actions'].append(name)
        self.assertEqual(_ready_both_hosts_parent(None,snap,status),parent)
        for field,value in [('state','UNKNOWN'),('host_stage','PREPARED_ONLY'),('payload_digest','wrong')]:
            changed=deepcopy(snap);changed['intents'][parent+'-actual-gserver'][field]=value
            self.assertIsNone(_ready_both_hosts_parent(None,changed,status))
        self.assertIsNone(_ready_both_hosts_parent(None,snap,{**status,'snapshot_revision':8}))
        self.assertIsNone(_ready_both_hosts_parent(None,snap,{**status,'ready_actions':[]}))
        snap['intents'][parent]={'state':'OBSERVED'}
        self.assertIsNone(_ready_both_hosts_parent(None,snap,status))

        # Real persisted owner reservation shape: native general advance
        # deliberately excludes this intent, even after both children settle.
        from types import SimpleNamespace
        rev='f'*40;op='next-'+'e'*32;binding={'goal_identity':goal}
        snap['intents'][parent]={'id':op,'state':'AWAIT_ACCEPTANCE','binding':binding,
            'payload_digest':digest(action),'owner_delivery_readback_only':True,
            'owner_delivery_kind':'both-hosts','owner_delivery_source_revision':rev}
        snap['turn']['pending_actions']={parent:op};snap['turn']['pending_bindings']={parent:binding}
        snap['candidates']={parent:{'operation_id':op,'goal_identity':goal,'action_digest':digest(action),'result':{}}}
        runtime=SimpleNamespace(installed_revision=rev,_packet_allowed=lambda s,n:True)
        pending_status={**status,'ready_actions':[],'pending_actions':{parent:op}}
        self.assertEqual(_ready_both_hosts_parent(runtime,snap,pending_status),parent)
        snap['observations'][parent]={'id':op,'kind':'UNKNOWN','observed_at':'2026-12-13T01:00:00+00:00'}
        for target in ('contabo','gserver'):
            snap['observations'][parent+'-actual-'+target]['observed_at']='2026-12-13T00:00:00+00:00'
        self.assertIsNone(_ready_both_hosts_parent(runtime,snap,pending_status))
        snap['observations'][parent+'-actual-gserver']['observed_at']='2026-12-13T02:00:00+00:00'
        self.assertEqual(_ready_both_hosts_parent(runtime,snap,pending_status),parent)
        for field,value in [('id','another'),('owner_delivery_kind','consumer'),('owner_delivery_source_revision','0'*40),('payload_digest','wrong')]:
            changed=deepcopy(snap);changed['intents'][parent][field]=value
            self.assertIsNone(_ready_both_hosts_parent(runtime,changed,pending_status))
        changed=deepcopy(snap);changed['candidates'][parent]['result']={'invented':True}
        self.assertIsNone(_ready_both_hosts_parent(runtime,changed,pending_status))
        changed=deepcopy(snap);changed['observations'][parent+'-actual-gserver']['observed_at']='invalid'
        self.assertIsNone(_ready_both_hosts_parent(runtime,changed,pending_status))
        runtime._packet_allowed=lambda s,n:False
        self.assertIsNone(_ready_both_hosts_parent(runtime,snap,pending_status))

    def test_native_exchange_reconciles_ready_parent_with_owner_capabilities(self):
        from unittest.mock import Mock
        from cu40_next_runtime import digest
        obj=object.__new__(InstalledRuntime)
        obj.runtime=Mock();saved={'goal_identity':'goal','revision':7,'phase':'ACTIVE'}
        obj.runtime._load.return_value=saved
        obj._project=Mock(return_value={'revision':7})
        obj._read_current_snapshot=Mock(return_value={'snapshot_sha256':digest(saved)})
        status={'schema_version':'cu40-next.status.v1','goal_identity':'goal','snapshot_revision':7,'phase':'ACTIVE',
                'current_projection':{'revision':7,'readback_verified':True,'refresh_required':False}}
        original={'exit_code':0,'result':status};obj.native_result=Mock(return_value=original)
        reader=Mock();authorizer=Mock()
        next_status={**status,'snapshot_revision':9,'native_work':{'work':['next']}}
        projection={'projection':{'revision':9,'snapshot_sha256':'a'*64},'readback_verified':True}
        with patch('cu40_next_installed._ready_both_hosts_parent',return_value='parent') as choose, \
                patch('cu40_next_installed._registered_owner_delivery',return_value={'status':next_status,'projection':projection}) as reconcile:
            self.assertEqual(obj.native_consumer_exchange(goal_identity='goal'),original)
            choose.assert_not_called();reconcile.assert_not_called()
            with self.assertRaisesRegex(Conflict,'CAPABILITY_REQUIRED'):
                obj.native_consumer_exchange(goal_identity='goal',delivery_original_reader=reader)
            result=obj.native_consumer_exchange(goal_identity='goal',delivery_original_reader=reader,delivery_original_authorizer=authorizer)
            self.assertEqual(result['result']['snapshot_revision'],9)
            self.assertEqual(result['result']['native_work']['work'],['next'])
            reconcile.assert_called_once_with(obj,{'operation':'reconcile-owner-delivery','expected_revision':7,
                'action_name':'parent','delivery_kind':'both-hosts','original_reader':reader,'original_authorizer':authorizer})
            reconcile.reset_mock()
            for projection in ({'readback_verified':False},{'readback_verified':True,'revision':6,'refresh_required':False}):
                obj.native_result.return_value={'exit_code':0,'result':{**status,'current_projection':projection}}
                self.assertEqual(obj.native_consumer_exchange(goal_identity='goal',delivery_original_reader=reader,
                    delivery_original_authorizer=authorizer),obj.native_result.return_value)
            reconcile.assert_not_called()

    def test_native_comparison_parent_uses_actual_owner_inventory_and_next_result(self):
        from unittest.mock import Mock
        from cu40_next_runtime import digest
        obj=object.__new__(InstalledRuntime);obj.runtime=Mock()
        saved={'goal_identity':'goal','revision':7,'phase':'ACTIVE'}
        obj.runtime._load.return_value=saved
        obj._project=Mock(return_value={'revision':7})
        obj._read_current_snapshot=Mock(return_value={'snapshot_sha256':digest(saved)})
        status={'schema_version':'cu40-next.status.v1','goal_identity':'goal','snapshot_revision':7,'phase':'ACTIVE',
            'current_projection':{'revision':7,'readback_verified':True,'refresh_required':False}}
        original={'exit_code':0,'result':status};obj.native_result=Mock(return_value=original)
        caps={k:Mock() for k in ('inventory_reader','original_reader','inventory_authorizer')}
        next_status={**status,'snapshot_revision':9,'native_work':{'work':['next']}}
        projection={'projection':{'revision':9,'snapshot_sha256':'a'*64},'readback_verified':True}
        with patch('cu40_next_installed._ready_native_product_parent',return_value=('T21','comparison')) as choose, \
                patch('cu40_next_installed._registered_owner_comparison',return_value={'status':next_status,'projection':projection}) as reconcile:
            self.assertEqual(obj.native_consumer_exchange(goal_identity='goal'),original)
            choose.assert_not_called()
            with self.assertRaisesRegex(Conflict,'COMPARISON_ORIGINAL_CAPABILITY_REQUIRED'):
                obj.native_consumer_exchange(goal_identity='goal',comparison_capabilities={'inventory_reader':Mock()})
            result=obj.native_consumer_exchange(goal_identity='goal',comparison_capabilities=caps)
            self.assertEqual(result['result']['native_work']['work'],['next'])
            reconcile.assert_called_once_with(obj,{'operation':'reconcile-owner-comparison',
                'expected_revision':7,'action_name':'T21',**caps})
            reconcile.reset_mock()
            choose.return_value=None
            self.assertEqual(obj.native_consumer_exchange(goal_identity='goal',comparison_capabilities=caps),original)
            reconcile.assert_not_called()

    def test_native_product_parent_requires_actual_settled_child_receipt(self):
        from copy import deepcopy
        from cu40_next_installed import _ready_native_product_parent
        from cu40_next_adapters import OWNER_PRODUCT_PAIRS
        from cu40_next_runtime import digest
        owner='https://github.com/G-ACE-inc/server-core/issues/445';goal='a'*64
        _,parent,successor,effect,resource,req=next(p for p in OWNER_PRODUCT_PAIRS if p[0]=='comparison')
        action={'owner_current':owner,'intent':'original','effect':effect,'resources':[resource],
                'requirements':req.split(),'verification_route':'owner_execution_readback'}
        child=parent+'-actual-work-1';mapped={'owner_delivery_parent':{'action':parent,'digest':digest(action),'kind':'comparison'},
            'resources':['trial'],'work_kind':'IMPLEMENTATION_TOOL','work_paths':['x.py']}
        op='next-'+'1'*32
        receipt={'operation_id':op,'action_digest':digest(mapped),'kind':'IMPLEMENTATION_TOOL','clock_id':'fixture',
            'started_ns':1,'ended_ns':2,'receipt_id':'b'*64,'resources':['trial'],'before':{'x.py':'c'*64},
            'after':{'x.py':'d'*64},'scope':'ADMITTED_TOOL','exit_code':0}
        snap={'owner_current':owner,'goal_identity':goal,'revision':9,'phase':'ACTIVE',
              'goal':{'scope':{'current':owner,'intent':'original'},'actions':{parent:action,child:mapped}},
              'turn':{'completed_actions':[child]},'mapping_history':[],
              'intents':{child:{'id':op,'state':'OBSERVED','payload_digest':digest(mapped),'binding':{'goal_identity':goal}}},
              'observations':{child:{'kind':'OBSERVED','id':op,'work_execution':receipt}}}
        status={'phase':'ACTIVE','goal_identity':goal,'snapshot_revision':9,'ready_actions':[parent]}
        self.assertEqual(_ready_native_product_parent(snap,status,{'comparison'}),(parent,'comparison'))
        changed=deepcopy(snap);changed['observations'][child].pop('work_execution')
        self.assertIsNone(_ready_native_product_parent(changed,status,{'comparison'}))
        changed=deepcopy(snap);changed['intents'][parent]={'state':'AWAIT_ACCEPTANCE'}
        self.assertIsNone(_ready_native_product_parent(changed,status,{'comparison'}))
        self.assertIsNone(_ready_native_product_parent(snap,{**status,'snapshot_revision':8},{'comparison'}))

    def test_registered_zero_locator_uses_fixed_canonical_reader(self):
        from unittest.mock import Mock
        from cu40_next_runtime import digest,Observation
        owner='https://github.com/G-ACE-inc/server-core/issues/445'
        snapshot={'owner_current':owner,'turn':{},'goal_identity':'a'*64}
        action={'requirements':['T22']};intent={'action':'zero'}
        obj=Mock();runtime=obj.runtime;runtime._load.return_value=snapshot
        runtime.store.assert_authority=Mock()
        runtime.route_authorizer.return_value=True;runtime.budget_seconds=20
        runtime.installed_revision='b'*40
        obj._read_current_snapshot.return_value={'snapshot_sha256':digest(snapshot)}
        locator=lambda *args:None
        canonical=lambda *args:None
        def reconcile(installed,rev,name,reserve,**kw):
            self.assertEqual(kw['verify'](action,intent,{}).kind,'UNKNOWN')
            self.assertEqual(kw['slot'],'_owner_zero_verifier')
            return {'status':'test'}
        control={'operation':'reconcile-owner-zero','expected_revision':1,'action_name':'zero','original_locator_reader':locator}
        with patch.object(InstalledRuntime,'from_registered_dev_job',return_value=obj),patch('cu40_next_adapters.canonical_devlog_original_reader',return_value=canonical) as bind,patch('cu40_next_installed._reconcile_registered_original',side_effect=reconcile),patch('cu40_next_adapters.zero_delivery_original_observation',return_value=Observation('UNKNOWN')) as observe:
            result=run_registered_owner_operation([],owner_job=object(),session='test',owner_admission=lambda *a:False,owner_control=control)
            bind.assert_called_once_with(locator)
            self.assertIs(observe.call_args.kwargs['original_reader'],canonical)
            self.assertEqual(result,{'status':'test'})
            with self.assertRaisesRegex(Conflict,'OWNER_ZERO_ORIGINAL_CAPABILITY_REQUIRED'):
                run_registered_owner_operation([],owner_job=object(),session='test',owner_admission=lambda *a:False,owner_control={**control,'original_reader':canonical})

    def test_zero_original_pair_rejects_unrelated_historical_event(self):
        from copy import deepcopy
        from cu40_next_adapters import OWNER_PRODUCT_PAIRS,zero_delivery_original_observation
        from cu40_next_runtime import digest,Route,Observation
        owner='https://github.com/G-ACE-inc/server-core/issues/445';rev='a'*40;goal='b'*64
        _,producer,successor,effect,resource,req=next(p for p in OWNER_PRODUCT_PAIRS if p[0]=='zero')
        action={'owner_current':owner,'intent':'fixture','effect':effect,'resources':[resource],
                'requirements':req.split(),'verification_route':'owner_execution_readback','depends_on':['actual-mission']}
        source={'requirements':['T19'],'depends_on':[]}
        historical={'requirements':['T22'],'depends_on':[]}
        i={'action':producer,'id':'next-'+'1'*32,'state':'AWAIT_ACCEPTANCE',
            'binding':{'goal_identity':goal},'payload_digest':digest(action),
            'owner_zero_readback_only':True,'owner_zero_source_revision':rev}
        original={'id':'next-'+'2'*32,'state':'OBSERVED','binding':{'goal_identity':goal},'payload_digest':digest(historical)}
        snap={'owner_current':owner,'goal_identity':goal,'goal':{'scope':{'current':owner,'intent':'fixture'},
            'actions':{producer:action,'actual-mission':source,'old-zero':historical}},'intents':{producer:i,'old-zero':original},
            'turn':{'pending_actions':{producer:i['id']},'completed_actions':['old-zero']},
            'observations':{'old-zero':{'id':original['id'],'kind':'OBSERVED','evidence':owner,'revision':rev}}}
        record={'operation_id':i['id'],'goal_identity':goal,'payload_digest':i['payload_digest'],
                'source_action':'old-zero','source_operation_id':original['id'],'source_action_digest':original['payload_digest'],
                'source_ref':owner,'event':{},'relay':{},'gateway':{},'zero':{}}
        reads=[]
        route=Route(lambda *a:Observation('UNKNOWN'),recover=lambda *a:reads.append('zero'))
        def check(proof):
            return zero_delivery_original_observation(snap,action,i,{},installed_revision=rev,
                original_reader=lambda *a:deepcopy(proof),zero_route=route,source_api=lambda *a:reads.append('source'))
        self.assertEqual(check(record).detail,'OWNER_ZERO_SOURCE_OPERATION_UNVERIFIED')
        self.assertEqual(check({**record,'operation_id':'other'}).detail,'OWNER_ZERO_CANONICAL_ORIGINAL_UNAVAILABLE')
        self.assertEqual(check(None).kind,'UNKNOWN')
        self.assertEqual(reads,[])

    def test_zero_original_pair_binds_search_revision_and_repeats_exact_measurement(self):
        from copy import deepcopy
        from cu40_next_adapters import OWNER_PRODUCT_PAIRS,zero_delivery_original_observation
        from cu40_next_runtime import digest,Route,Observation
        owner='https://github.com/G-ACE-inc/server-core/issues/445';rev='a'*40;search='c'*40;goal='b'*64
        _,producer,successor,effect,resource,req=next(p for p in OWNER_PRODUCT_PAIRS if p[0]=='zero')
        a=dict(owner_current=owner,intent='fixture',effect=effect,resources=[resource],requirements=req.split(),verification_route='owner_execution_readback',depends_on=['mission'])
        follow={**a,'effect':'observe','depends_on':[producer]};source={'requirements':['T19'],'depends_on':[]}
        def intent(n,act,num):
            return dict(action=n,id='next-'+num*32,state='AWAIT_ACCEPTANCE',binding={'goal_identity':goal},payload_digest=digest(act),owner_zero_readback_only=True,owner_zero_source_revision=rev)
        i=intent(producer,a,'1');j=intent('mission',source,'2');j['state']='OBSERVED'
        runurl='https://github.com/G-ACE-inc/server-core/actions/runs/10'
        snap=dict(owner_current=owner,goal_identity=goal,goal={'scope':{'current':owner,'intent':'fixture'},'actions':{producer:a,successor:follow,'mission':source}},intents={producer:i,'mission':j},turn={'pending_actions':{producer:i['id']},'completed_actions':['mission']},observations={'mission':{'kind':'OBSERVED','id':j['id'],'evidence':runurl,'revision':rev}})
        e=dict(schema='gace.development.event.v1',project={'repository':'G-ACE-inc/server-core','stream':'default'},source_surface='chat',task_issue=owner,event_id='d'*64,commit_sha=rev,workflow_run_id=10,evidence=[runurl],session_id='fixture',event_type='WORK_COMPLETED',outcome='PASS',sequence=1)
        relay=dict(schema='gace-chat-devlog-relay-meta/v1',repository='G-ACE-inc/server-core',stream='default',**{k:e[k] for k in ('event_id','event_type','outcome','sequence','session_id')},gateway_receipt={'event_id':e['event_id'],'source_id':'gace-devlog-relay','gateway_event_id':'gateway','deliveries':1})
        ge=dict(id='gateway',provider_event_id=e['event_id'],source_id='gace-devlog-relay',event_type=e['schema'],status='received',deliveries=[{'id':'delivery','destination_id':'tgserver-development-events','status':'delivered','last_status_code':200,'delivered_at':'fixture','outbox':{'status':'published'}}])
        gw=dict(mutation_performed=False,api_read_exit=0,source_id='gace-devlog-relay',event_id=e['event_id'],expected_gateway_event_id='gateway',readback={'http_status':200,'events':[ge]})
        z=dict(zero_issue=153,zero_run_id=20,zero_artifact_id=30,zero_archive_sha256='e'*64,source_revision=search,telegram_message_id=40)
        record=dict(operation_id=i['id'],goal_identity=goal,payload_digest=i['payload_digest'],source_action='mission',source_operation_id=j['id'],source_action_digest=j['payload_digest'],source_ref=runurl,event=e,relay=relay,gateway=gw,zero=z)
        def api(path):
            return {'sha':rev} if '/commits/' in path else dict(id=10,head_sha=rev,repository={'full_name':'G-ACE-inc/server-core'},status='completed',conclusion='success')
        observed_rev=[search]
        def recover(q,_):
            return Observation('OBSERVED',runurl,observed_rev[0],progress={**q['zero_event'],'source_revision':rev,'archive_sha256':z['zero_archive_sha256']})
        def observe(n,act,ii):
            return zero_delivery_original_observation(snap,act,ii,{},installed_revision=rev,original_reader=lambda *a:deepcopy(record),zero_route=Route(recover,recover=recover),source_api=api)
        first=observe(producer,a,i);self.assertEqual(first.kind,'OBSERVED');self.assertFalse(first.progress['zero_delivery']['formal_acceptance'])
        observed_rev[0]='f'*40;self.assertEqual(observe(producer,a,i).kind,'UNKNOWN');observed_rev[0]=search
        i['state']='OBSERVED';snap['turn']['completed_actions'].append(producer);k=intent(successor,follow,'3');snap['intents'][successor]=k;snap['turn']['pending_actions']={successor:k['id']};snap['observations'][producer]=dict(kind='OBSERVED',id=i['id'],progress=first.progress)
        self.assertEqual(observe(successor,follow,k).kind,'OBSERVED')
        record['zero']['zero_artifact_id']=31
        self.assertEqual(observe(successor,follow,k).detail,'OWNER_ZERO_PRODUCER_ORIGINAL_MISMATCH')

    def test_terminal_admission_original_is_pin_and_operation_bound(self):
        from copy import deepcopy
        from cu40_next_installed import registered_admission_terminal_verifier
        from cu40_next_runtime import digest, checked_observation
        owner='https://github.com/G-ACE-inc/server-core/issues/445';old='a'*40;new='b'*40
        a={'owner_current':owner,'effect':'mutate','source_revision':old,'verification_route':'owner_placement_readback','runtime_route':None}
        i={'action':'T02-contabo-formal-devjob-admission','id':'next-'+'1'*32,'payload_digest':digest(a),'binding':{'goal_identity':'2'*64}}
        c={'candidate_sha':old,'project_item':'PVTI_fixture','proposed_session':'req_'+'3'*24,'registration_present':False,'authority_granted':False,'dispatch_performed':False}
        record={'owner_current':owner,'expected_sha':old,'project_item':c['project_item'],'session':c['proposed_session'],'operation_id':i['id'],'payload_digest':i['payload_digest'],'goal_identity':i['binding']['goal_identity'],'candidate_digest':digest(c),'decision_evidence':owner,'dispatch_authorized':False,'protected_writer_admitted':False,'dispatch_performed':False,'state':'OWNER_ADMISSION_SUPERSEDED_NO_DISPATCH','terminal_decision':True,'registration_present':False}
        proof={'record':record,'source_revision':old}
        verify=registered_admission_terminal_verifier(lambda *args:deepcopy(proof),lambda *args:True)
        self.assertEqual(checked_observation(a,i,verify(a,i,c)).kind,'FAILED')
        self.assertEqual(verify(a,i,{**c,'candidate_sha':new}).kind,'UNKNOWN')
        for field,value in [('expected_sha',new),('operation_id','wrong'),('dispatch_performed',True),('terminal_decision',False),('registration_present',True)]:
            changed=deepcopy(proof);changed['record'][field]=value
            self.assertEqual(registered_admission_terminal_verifier(lambda *args:changed,lambda *args:True)(a,i,c).kind,'UNKNOWN',field)
        self.assertEqual(registered_admission_terminal_verifier(lambda *args:{**proof,'source_revision':new},lambda *args:True)(a,i,c).kind,'UNKNOWN')
        self.assertEqual(registered_admission_terminal_verifier(lambda *args:proof,lambda *args:False)(a,i,c).kind,'UNKNOWN')
        auth=iter([True,False]);self.assertEqual(registered_admission_terminal_verifier(lambda *args:proof,lambda *args:next(auth))(a,i,c).kind,'UNKNOWN')
        self.assertEqual(registered_admission_terminal_verifier(lambda *args:None,lambda *args:True)(a,i,c).kind,'UNKNOWN')
        self.assertEqual(registered_admission_terminal_verifier(lambda *args:proof,lambda *args:True)(a,i,{**c,'dispatch_performed':True}).kind,'UNKNOWN')
        proof['record'].update(state='REGISTERED_DEV_JOB_READBACK',registration_present=True)
        self.assertEqual(verify(a,i,c).kind,'UNKNOWN')

    def test_registered_admission_successor_requires_typed_original(self):
        from cu40_next_installed import registered_admission_terminal_verifier
        from cu40_next_runtime import digest
        owner='https://github.com/G-ACE-inc/server-core/issues/445';rev='b'*40
        facts={'owner_current':owner,'project_item':'PVTI_fixture','mutation_owner':'GPT_CHAT','change_unit':'CU445','repository':'G-ACE-inc/server-core','root':'/home/admin1/server-core/.worktrees/cu445','branch':'feat/cu445-next-agent-loop','expected_sha':rev,'session':'req_'+'3'*24,'candidate_binding_sha256':'4'*64,'owner_revision':'5'*40,'policy_sha256':'6'*64}
        a={'owner_current':owner,'effect':'mutate','source_revision':rev,'verification_route':'owner_placement_readback','runtime_route':None,'owner_readback':{'kind':'dev_job_admission','facts':facts}}
        i={'action':'T02-approved-successor','id':'next-'+'7'*32,'payload_digest':digest(a),'binding':{'goal_identity':'2'*64}}
        c={};record={**facts,'operation_id':i['id'],'payload_digest':i['payload_digest'],'goal_identity':i['binding']['goal_identity'],'candidate_digest':digest(c),'decision_evidence':owner,'dispatch_authorized':False,'protected_writer_admitted':False,'dispatch_performed':False,'state':'REGISTERED_DEV_JOB_READBACK','registration_present':True}
        verify=registered_admission_terminal_verifier(lambda *args:{'record':record,'source_revision':rev},lambda *args:True)
        result=verify(a,i,c);self.assertEqual(result.kind,'OBSERVED');self.assertFalse(result.progress['formal_acceptance'])
        record['candidate_binding_sha256']='0'*64;self.assertEqual(verify(a,i,c).kind,'UNKNOWN')

    def test_typed_owner_admission_reserves_only_readback_and_refills(self):
        from copy import deepcopy
        from cu40_next_runtime import Runtime,digest,Observation,Route
        from cu40_next_isolated_store import IsolatedStore
        from cu40_next_installed import registered_admission_terminal_verifier
        from cu40_next_adapters import adopted_components
        PLANNER,GATE,*_=adopted_components()
        OWNER='https://github.com/G-ACE-inc/server-core/issues/445';REV='a'*40;new='b'*40
        scope={'current':OWNER,'intent':'isolated owner admission integration fixture'}
        a=dict(requirements=['r'],depends_on=[],resources=['admission'],owner_current=OWNER,intent=scope['intent'],effect='mutate',source_revision=new,runtime_route=None)
        follow=dict(requirements=['r'],depends_on=['admission'],resources=['follow'],owner_current=OWNER,intent=scope['intent'],effect='observe',source_revision=REV,runtime_route='read',verification_route='fixture')
        g=dict(scope=scope,objective='Verify typed owner readback only',requirements={'r':{'status':'MISSING','description':'fixture only'}},actions={})
        t=dict(scope=scope,phase='START',profile='GPT_CHAT',manifest_verified=True,rule_plane_read=True,current_verified=True,purpose_verified=True,cu_verified=True,purpose_cu_aligned=True,source_evidence=OWNER,mutation_scope='routine_fix',remaining_actions=[],independent_actions=[],completed_actions=[])
        facts={'owner_current':OWNER,'project_item':'PVTI_fixture','mutation_owner':'GPT_CHAT','change_unit':'CU445','repository':'G-ACE-inc/server-core','root':'/home/admin1/server-core/.worktrees/cu445','branch':'feat/cu445-next-agent-loop','expected_sha':new,'session':'req_'+'3'*24,'candidate_binding_sha256':'4'*64,'owner_revision':'5'*40,'policy_sha256':'6'*64}
        a.update(effect='mutate',source_revision=new,runtime_route=None,verification_route='owner_placement_readback',owner_readback={'kind':'dev_job_admission','facts':facts})
        g['actions']={'admission':a,'follow':follow};t.update(mutation_scope='routine_fix',remaining_actions=list(g['actions']),design_status='DESIGN_NOT_APPLICABLE')
        allowed=[False];proof=[None];reads=[];follow_calls=[]
        def authorize(stage,action,intent,turn):return stage=='owner-readback' and allowed[0] and turn['pending_actions'].get(intent['action'])==intent['id']
        def read(action,intent,candidate):reads.append(intent['id']);return deepcopy(proof[0])
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'.cu40-next-test-only').write_text('TEST ONLY\n');store=IsolatedStore(root)
            verify=registered_admission_terminal_verifier(read,lambda a,i:authorize('owner-readback',a,i,store.load()['turn']))
            r=Runtime(store,OWNER,PLANNER,{'read':Route(lambda a,i:(follow_calls.append(i['id']),Observation('OBSERVED',OWNER,REV))[1])},gate=GATE,verifiers={'owner_placement_readback':verify},route_authorizer=authorize)
            s=r.start(g,t);before=store.load()
            with self.assertRaisesRegex(Conflict,'READBACK_UNAUTHORIZED'):r.reserve_owner_admission_readback(s['snapshot_revision'],'admission')
            self.assertEqual(store.load(),before);allowed[0]=True
            s=r.reserve_owner_admission_readback(s['snapshot_revision'],'admission');i=store.load()['intents']['admission'];self.assertTrue(i['owner_admission_readback_only']);self.assertEqual(i['state'],'AWAIT_ACCEPTANCE')
            self.assertEqual(s['snapshot_revision'],r.reserve_owner_admission_readback(s['snapshot_revision'],'admission')['snapshot_revision'])
            self.assertEqual(store.load()['metrics']['gpt_claims'],0);self.assertEqual(store.load()['metrics']['gpt_submissions'],0)
            s=r.reconcile(s['snapshot_revision'],'admission');self.assertEqual(store.load()['observations']['admission']['kind'],'UNKNOWN');self.assertFalse(follow_calls)
            record={**facts,'operation_id':i['id'],'payload_digest':i['payload_digest'],'goal_identity':i['binding']['goal_identity'],'candidate_digest':digest({}),'decision_evidence':OWNER,'dispatch_authorized':False,'protected_writer_admitted':False,'dispatch_performed':False,'state':'REGISTERED_DEV_JOB_READBACK','registration_present':True}
            proof[0]={'record':record,'source_revision':new};allowed[0]=False
            s=r.reconcile(s['snapshot_revision'],'admission');self.assertEqual(store.load()['intents']['admission']['state'],'AWAIT_ACCEPTANCE');self.assertEqual(reads,[i['id']])
            allowed[0]=True;s=r.reconcile(s['snapshot_revision'],'admission');self.assertEqual(store.load()['intents']['admission']['state'],'OBSERVED');self.assertIn('follow',s['ready_actions']);self.assertEqual(reads,[i['id'],i['id']]);self.assertFalse(store.load()['observations']['admission']['progress']['formal_acceptance'])
            s=r.advance(s['snapshot_revision']);self.assertEqual(len(follow_calls),1);self.assertEqual(store.load()['intents']['admission']['id'],i['id']);self.assertFalse(s['verified_complete'])

    def test_legacy_admission_reuses_original_intent_before_dependency_replan(self):
        from copy import deepcopy
        from cu40_next_runtime import Runtime,digest,Observation,Route
        from cu40_next_isolated_store import IsolatedStore
        from cu40_next_installed import registered_admission_terminal_verifier
        from cu40_next_adapters import adopted_components
        PLANNER,GATE,*_=adopted_components()
        owner='https://github.com/G-ACE-inc/server-core/issues/445';rev='a'*40
        name='T02-contabo-formal-devjob-admission'
        scope={'current':owner,'intent':'legacy admission recovery test'}
        action=dict(requirements=['r'],depends_on=[],resources=['admission'],owner_current=owner,
            intent=scope['intent'],effect='mutate',source_revision=rev,runtime_route=None,
            verification_route='owner_placement_readback')
        follow=dict(requirements=['r'],depends_on=[name],resources=['follow'],owner_current=owner,
            intent=scope['intent'],effect='observe',source_revision=rev,runtime_route='read',verification_route='fixture')
        goal=dict(scope=scope,objective='preserve pending legacy original',requirements={'r':{'status':'MISSING','description':'fixture only'}},
                  actions={name:action,'follow':follow})
        turn=dict(scope=scope,phase='START',profile='GPT_CHAT',manifest_verified=True,rule_plane_read=True,
            current_verified=True,purpose_verified=True,cu_verified=True,purpose_cu_aligned=True,
            source_evidence=owner,mutation_scope='routine_fix',design_status='DESIGN_NOT_APPLICABLE',
            remaining_actions=list(goal['actions']),independent_actions=[],completed_actions=[])
        allowed=[True];original=[None];executed=[]
        def authorize(stage,a,i,t):
            return stage=='owner-readback' and allowed[0] and t['pending_actions'].get(i['action'])==i['id']
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'.cu40-next-test-only').write_text('TEST ONLY\n');store=IsolatedStore(root)
            verify=registered_admission_terminal_verifier(lambda *args:deepcopy(original[0]),
                lambda a,i:authorize('owner-readback',a,i,store.load()['turn']))
            runtime=Runtime(store,owner,PLANNER,{'read':Route(lambda a,i:(executed.append(i['id']),Observation('OBSERVED',owner,rev))[1])},
                gate=GATE,verifiers={'owner_placement_readback':verify},route_authorizer=authorize)
            status=runtime.start(goal,turn);status=runtime.claim_gpt(status['snapshot_revision'],name)
            intent=store.load()['intents'][name]
            candidate={'candidate_sha':rev,'project_item':'PVTI_fixture','proposed_session':'req_'+'3'*24,
                       'registration_present':False,'authority_granted':False,'dispatch_performed':False}
            status=runtime.submit_current({name:{'operation_id':intent['id'],'goal_identity':status['goal_identity'],
                'action_digest':intent['payload_digest'],'result':candidate}})
            before=store.load()
            self.assertEqual(before['intents'][name]['state'],'AWAIT_ACCEPTANCE')
            allowed[0]=False
            with self.assertRaisesRegex(Conflict,'READBACK_UNAUTHORIZED'):
                runtime.reserve_owner_admission_readback(before['revision'],name)
            self.assertEqual(store.load(),before)
            allowed[0]=True
            status=runtime.reserve_owner_admission_readback(before['revision'],name)
            self.assertEqual(store.load(),before)
            original[0]={'source_revision':rev,'record':{'owner_current':owner,'expected_sha':rev,
                'project_item':candidate['project_item'],'session':candidate['proposed_session'],'operation_id':intent['id'],
                'goal_identity':status['goal_identity'],'payload_digest':intent['payload_digest'],'candidate_digest':digest(candidate),
                'decision_evidence':owner,'dispatch_authorized':False,'protected_writer_admitted':False,'dispatch_performed':False,
                'state':'OWNER_ADMISSION_SUPERSEDED_NO_DISPATCH','terminal_decision':True,'registration_present':False}}
            status=runtime.reconcile(status['snapshot_revision'],name)
            settled=store.load()
            self.assertEqual(settled['intents'][name]['state'],'FAILED')
            self.assertEqual(settled['intents'][name]['id'],intent['id'])
            self.assertNotIn(name,settled['turn']['pending_actions'])
            self.assertEqual(runtime.reserve_owner_admission_readback(settled['revision'],name)['snapshot_revision'],settled['revision'])
            self.assertFalse(executed)
            self.assertEqual(settled['goal']['actions']['follow']['depends_on'],[name])
            self.assertNotIn('follow',status['ready_actions'])
            # Exercise the real native translation and existing DAG replacement,
            # not merely a mocked CLI invocation. This remains isolated fixture
            # evidence: the new owner original is not yet supplied.
            from cu40_next_cli import native_operation_args
            facts={'owner_current':owner,'project_item':candidate['project_item'],'mutation_owner':'GPT_CHAT',
                   'change_unit':'CU445','repository':'G-ACE-inc/server-core',
                   'root':'/home/admin1/server-core/.worktrees/cu445','branch':'feat/cu445-next-agent-loop',
                   'expected_sha':'b'*40,'session':'req_'+'4'*24,'candidate_binding_sha256':'5'*64,
                   'owner_revision':'6'*40,'policy_sha256':'7'*64}
            replacement={**action,'source_revision':'b'*40,'owner_readback':{'kind':'dev_job_admission','facts':facts}}
            proposal={'replaced_action':name,'replacement_name':name+'-successor','replacement':replacement,
                      'reason':'terminal fixture supersession','evidence':owner}
            with self.assertRaisesRegex(Conflict,'SUCCESSOR_MAPPING_INVALID'):
                runtime.replan_dependency(settled['revision'],**{**proposal,'replacement':{**action,'source_revision':'b'*40}})
            self.assertEqual(store.load(),settled)
            command={'operation':'replan','expected_revision':settled['revision'],'goal_identity':settled['goal_identity'],'proposal':proposal}
            with native_operation_args(runtime,settled,goal_identity=settled['goal_identity'],work_command=command) as argv:
                self.assertEqual(argv[-1],'replan-dependency')
                status=runtime.replan_dependency(settled['revision'],**json.loads(Path(argv[-2]).read_text()))
            saved=store.load()
            self.assertEqual(saved['intents'][name]['id'],intent['id'])
            self.assertEqual(saved['observations'][name],settled['observations'][name])
            self.assertEqual(saved['goal']['actions']['follow']['depends_on'],[proposal['replacement_name']])
            self.assertEqual(saved['goal']['actions'][proposal['replacement_name']]['requirements'],action['requirements'])
            self.assertNotIn('follow',status['ready_actions'])
            self.assertFalse(executed)
            self.assertFalse(status['verified_complete'])

    def test_pinned_dependency_namespace_denies_provider_shadow(self):
        from cu40_next_adapters import load_pinned_adopted_components
        import sys
        here=Path(__file__).resolve().parent
        ROOT=here.parent if (here.parent/'operations/cu40-next-adopted-source-manifest.json').is_file() else here
        manifest=ROOT/'operations/cu40-next-adopted-source-manifest.json' if ROOT!=here else here/'adopted-source-manifest.json'
        import os
        ROOT=Path(os.environ.get('CU445_TEST_ADOPTED_ROOT',str(ROOT))).resolve()
        MANIFEST=json.loads(manifest.read_text())
        before=list(sys.path)
        try:
            planner,*_=load_pinned_adopted_components(ROOT,MANIFEST['blobs'])
            self.assertEqual(planner.__module__,'scripts.github_project_chat_turn_gate')
            module=types.SimpleNamespace(__file__='/different-provider/scripts/github_project_control.py')
            with patch.dict(sys.modules,{'scripts.github_project_control':module}):
                with self.assertRaisesRegex(ValueError,'PINNED_IMPORT_ORIGIN_MISMATCH'):load_pinned_adopted_components(ROOT,MANIFEST['blobs'])
            # Current provider's independently loaded top-level module does not
            # replace a pinned scripts.* dependency.
            with patch.dict(sys.modules,{'github_project_control':module}):
                self.assertIs(load_pinned_adopted_components(ROOT,MANIFEST['blobs'])[0],planner)
        finally:sys.path[:]=before

    def test_pinned_late_import_isolation(self):
        # Separate interpreter so the late-import and provider order are real.
        import sys
        here=Path(__file__).resolve().parent
        root=here.parent if (here.parent/'operations/cu40-next-adopted-source-manifest.json').is_file() else here
        manifest=root/'operations/cu40-next-adopted-source-manifest.json' if root!=here else here/'adopted-source-manifest.json'
        import os
        root=Path(os.environ.get("CU445_TEST_ADOPTED_ROOT",str(root))).resolve()
        code="""import sys,json,tempfile,importlib
from pathlib import Path
from cu40_next_adapters import load_pinned_adopted_components
root=Path(sys.argv[1]); manifest=json.loads(Path(sys.argv[2]).read_text())['blobs']
with tempfile.TemporaryDirectory() as tmp:
    other=Path(tmp); (other/'scripts').mkdir(); (other/'scripts/foreign.py').write_text('VALUE=1')
    (other/'provider_probe.py').write_text('VALUE=2')
    sys.path.insert(0,tmp); before=list(sys.path)
    import provider_probe
    load_pinned_adopted_components(root,manifest)
    assert sys.path==before
    assert list(sys.modules['scripts'].__path__)==[str(root/'scripts')]
    from scripts import chat_host_command_prepare
    assert Path(chat_host_command_prepare.__file__).resolve()==root/'scripts/chat_host_command_prepare.py'
    assert provider_probe.VALUE==2
    try: importlib.import_module('scripts.foreign')
    except ImportError: pass
    else: raise AssertionError('manifest-external import succeeded')
    try: load_pinned_adopted_components(root,{**manifest,'scripts/chat_host_command_prepare.py':'0'*40})
    except ValueError: pass
    else: raise AssertionError('wrong pin accepted')
    assert sys.path==before
"""
        run=subprocess.run([sys.executable,'-c',code,str(root),str(manifest)],cwd=here,capture_output=True,text=True,timeout=15)
        self.assertEqual(run.returncode,0,run.stderr)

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
            read=registered_dev_job_readback(module,session,candidate)
            # A real Git checkout with otherwise valid evidence is not a
            # substitute for the fixed Contabo owner location.
            self.assertIsNone(read(current,rev));self.assertEqual(checks,[])
            with patch('cu40_next_installed.CONTABO_OWNER_ROOT',root):
                result=read(current,rev)
                self.assertEqual(result['owner_revision'],rev);self.assertEqual(result['expected_sha'],rev);self.assertEqual(result['root'],str(candidate));self.assertFalse(result['dispatch_authorized']);self.assertFalse(result['protected_writer_admitted']);self.assertEqual(checks,['origin','head'])
                self.assertIsNone(registered_dev_job_readback(module,session,root/'.worktrees/other')(current,rev))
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

    def test_registered_native_result_consumes_exact_cli_output_once(self):
        from cu40_next_installed import InstalledRuntime
        obj=object.__new__(InstalledRuntime)
        obj.runtime=object();obj.manifest=object()
        obj._project=lambda:None;obj._read_current_snapshot=lambda:None
        packet={'schema_version':'cu40-next.status.v1','native_work':{'work':[{'action':'actual-next'}]}}
        def cli(argv,**kwargs):
            self.assertIs(kwargs['installed_runtime'],obj.runtime)
            kwargs['result_sink'](packet)
            return 0
        with patch('cu40_next_cli.main',side_effect=cli) as run:
            self.assertEqual(obj.native_result(['advance']),{'exit_code':0,'result':packet})
            run.assert_called_once()
        with patch('cu40_next_cli.main',return_value=0):
            with self.assertRaisesRegex(Conflict,'RESULT_UNAVAILABLE'):obj.native_result(['advance'])
        with patch.object(InstalledRuntime,'from_registered_dev_job',return_value=obj):
            with patch.object(obj,'native_result',return_value={'exit_code':0,'result':packet}) as run:
                result=run_registered_owner_operation([],owner_job=object(),session='fixture',
                    owner_admission=lambda *args:False,owner_control={'operation':'native-cli','args':['advance']})
                self.assertEqual(result['result'],packet);run.assert_called_once_with(['advance'])
            with self.assertRaisesRegex(Conflict,'REGISTERED_OWNER_CONTROL_INVALID'):
                run_registered_owner_operation(['advance'],owner_job=object(),session='fixture',
                    owner_admission=lambda *args:False,owner_control={'operation':'native-cli','args':['advance']})

    def test_native_translation_stale_returns_exact_rejection(self):
        from unittest.mock import Mock
        from cu40_next_runtime import digest
        obj=object.__new__(InstalledRuntime)
        obj.owner='https://github.com/G-ACE-inc/server-core/issues/445'
        obj.runtime=Mock();saved={'goal_identity':'goal','revision':7,'phase':'ACTIVE','turn':{'pending_actions':{}}}
        obj.runtime._load.return_value=saved
        obj.runtime.status.return_value={'goal_identity':'goal','snapshot_revision':8,'phase':'ACTIVE'}
        obj._project=Mock(return_value={'revision':7})
        obj._read_current_snapshot=Mock(return_value={'snapshot_sha256':digest(saved)})
        obj.native_result=Mock()
        cmd={'action':'a','stage':'CLAIM_BEFORE_WORK','snapshot_revision':7}
        self.assertEqual(obj.native_consumer_exchange(goal_identity='goal',work_command=cmd),
            {'exit_code':1,'result':{'operation':'resume-existing','error':'NATIVE_CONSUMER_COMMAND_STALE','verified_complete':False}})
        obj.native_result.assert_not_called()
        obj.runtime._assert_write_authority.side_effect=Conflict('OWNER_ADMISSION_DENIED')
        with self.assertRaisesRegex(Conflict,'OWNER_ADMISSION_DENIED'):
            obj.native_consumer_exchange(goal_identity='goal',work_command=cmd)
        obj.runtime._assert_write_authority.side_effect=None
        obj._read_current_snapshot.return_value={'snapshot_sha256':'different'}
        rejection=obj.native_consumer_exchange(goal_identity='goal',work_command=cmd)
        self.assertEqual(rejection,{'exit_code':1,'result':{'operation':'resume-existing','error':'CURRENT_PROJECTION_UNRESOLVED',
            'owner_current':obj.owner,'snapshot_revision':7,'pending_actions':{},'phase':'ACTIVE',
            'local_operation_applied':False,'verified_complete':False,'refresh_before_retry':True}})
        obj.native_result.assert_not_called()

    def test_native_consumer_claim_prepare_and_advance_use_exact_packet(self):
        from unittest.mock import Mock
        from cu40_next_runtime import digest
        obj=object.__new__(InstalledRuntime)
        obj.runtime=Mock();saved={'goal_identity':'goal','revision':7,'phase':'ACTIVE'}
        obj.runtime._load.return_value=saved
        obj.runtime.status.return_value={'goal_identity':'goal','snapshot_revision':7,'phase':'ACTIVE'}
        obj._project=Mock(return_value={'revision':7})
        obj._read_current_snapshot=Mock(return_value={'snapshot_sha256':digest(saved)})
        obj.native_result=Mock(return_value={'exit_code':0,'result':{'next':'actual'}})
        command={'action':'a','stage':'CLAIM_BEFORE_WORK','snapshot_revision':7}
        packet={'action':'a','stage':command['stage'],'cli_args':['--expected-revision','7','--action','a','claim-gpt']}
        with patch('cu40_next_cli.native_work_view',return_value={'native_work':{'work':[packet]}}):
            self.assertEqual(obj.native_consumer_exchange(goal_identity='goal',work_command=command),obj.native_result.return_value)
            obj.native_result.assert_called_once_with(packet['cli_args'])
            obj.native_result.reset_mock()
            self.assertEqual(obj.native_consumer_exchange(goal_identity='goal',work_command={**command,'snapshot_revision':6}),
                {'exit_code':1,'result':{'operation':'resume-existing','error':'NATIVE_CONSUMER_COMMAND_STALE','verified_complete':False}})
            with self.assertRaisesRegex(Conflict,'PACKET_CHANGED'):
                obj.native_consumer_exchange(goal_identity='goal',work_command={**command,'stage':'ADVANCE_AUTHORIZED_HOST'})
            with self.assertRaisesRegex(Conflict,'COMMAND_CONFLICT'):
                obj.native_consumer_exchange(goal_identity='goal',work_command=command,candidates={'a':{}})
            obj.native_result.assert_not_called()
            identity={'operation_id':'next-original','goal_identity':'goal','action_digest':'digest'}
            packet.update(stage='PREPARE_HOST_BEFORE_SEND',candidate_identity=identity,cli_args=['--expected-revision','7','--action','a','prepare-host'])
            command.update(stage=packet['stage'],candidate_identity=identity,source='exact source')
            def execute(argv):
                self.assertEqual(argv[0],'--input')
                self.assertEqual(Path(argv[1]).read_bytes(),b'exact source')
                self.assertEqual(argv[2:],packet['cli_args'])
                return {'exit_code':0}
            obj.native_result.side_effect=execute
            self.assertEqual(obj.native_consumer_exchange(goal_identity='goal',work_command=command),{'exit_code':0})
            obj.native_result.reset_mock();obj.native_result.side_effect=None
            with self.assertRaisesRegex(Conflict,'IDENTITY_MISMATCH'):
                obj.native_consumer_exchange(goal_identity='goal',work_command={**command,'candidate_identity':{}})
            obj.native_result.assert_not_called()
            packet.update(stage='ADVANCE_AUTHORIZED_HOST',cli_args=['--expected-revision','7','advance'])
            command.pop('source');command['stage']=packet['stage']
            obj.native_consumer_exchange(goal_identity='goal',work_command=command)
            obj.native_result.assert_called_once_with(packet['cli_args'])

    def test_native_continuation_review_uses_existing_replan(self):
        from unittest.mock import Mock
        from cu40_next_runtime import digest
        from cu40_next_cli import native_work_view
        obj=object.__new__(InstalledRuntime)
        obj.runtime=Mock();saved={'goal_identity':'goal','revision':7,'phase':'ACTIVE'}
        obj.runtime._load.return_value=saved
        review={'gpt_review_packet':{'operation':'replan','expected_revision':7,'goal_identity':'goal','inputs':{'missing_requirements':['T19']}}}
        status={'schema_version':'cu40-next.status.v1','goal_identity':'goal','snapshot_revision':7,'phase':'ACTIVE','disposition':'CONTINUATION_REVIEW_REQUIRED','continuation_review':review}
        obj.runtime.status.return_value=status
        obj._project=Mock(return_value={'revision':7})
        obj._read_current_snapshot=Mock(return_value={'snapshot_sha256':digest(saved)})
        self.assertEqual(native_work_view(status)['native_work']['continuation_review'],review)
        proposal={'add_actions':{'a':{}},'retire_actions':[],'reason':'connect existing route','evidence':'actual review'}
        cmd={'operation':'replan','expected_revision':7,'goal_identity':'goal','proposal':proposal}
        def execute(argv):
            self.assertEqual(argv[:3],['--expected-revision','7','--input'])
            self.assertEqual(json.loads(Path(argv[3]).read_text()),proposal)
            self.assertEqual(argv[4:],['replan'])
            return {'exit_code':0,'result':{'snapshot_revision':8}}
        obj.native_result=Mock(side_effect=execute)
        self.assertEqual(obj.native_consumer_exchange(goal_identity='goal',work_command=cmd)['result']['snapshot_revision'],8)
        obj.native_result.reset_mock()
        self.assertEqual(obj.native_consumer_exchange(goal_identity='goal',work_command={**cmd,'expected_revision':6}),
            {'exit_code':1,'result':{'operation':'resume-existing','error':'NATIVE_CONSUMER_COMMAND_STALE','verified_complete':False}})
        with self.assertRaisesRegex(Conflict,'COMMAND_STALE'):
            obj.native_consumer_exchange(goal_identity='goal',work_command={**cmd,'goal_identity':'other'})
        with self.assertRaisesRegex(Conflict,'COMMAND_INVALID'):
            obj.native_consumer_exchange(goal_identity='goal',work_command={**cmd,'proposal':{**proposal,'_dependency_rebind':['a','b']}})
        obj.runtime.status.return_value={**status,'continuation_review':None}
        with self.assertRaisesRegex(Conflict,'PACKET_CHANGED'):
            obj.native_consumer_exchange(goal_identity='goal',work_command=cmd)
        obj.native_result.assert_not_called()

    def test_native_failed_dependency_replan_preserves_original_obligation(self):
        from unittest.mock import Mock
        from cu40_next_cli import native_operation_args
        from cu40_next_runtime import digest, verified_failure
        owner='https://github.com/G-ACE-inc/server-core/issues/445'
        name='T02-contabo-formal-devjob-admission'
        action={'effect':'mutate','owner_current':owner,'intent':'existing goal',
                'requirements':['r1','r2'],'depends_on':['prior'],'source_revision':'a'*40}
        intent={'id':'next-'+'1'*32,'state':'FAILED','payload_digest':digest(action)}
        failure=verified_failure(action,intent,owner,'a'*40,'OWNER_ADMISSION_SUPERSEDED_NO_DISPATCH',
                                 category='VERIFIED_OBSERVATION_FAILED')
        observation={'id':intent['id'],'kind':'FAILED','evidence':failure.evidence,
                     'revision':failure.revision,'detail':failure.detail,'failure_binding':failure.failure_binding}
        saved={'goal_identity':'goal','revision':7,'phase':'ACTIVE','goal':{'actions':{name:action}},
               'intents':{name:intent},'observations':{name:observation},'turn':{'pending_actions':{}}}
        runtime=Mock()
        runtime.status.return_value={'goal_identity':'goal','snapshot_revision':7,'phase':'ACTIVE',
            'continuation_review':{'gpt_review_packet':{'operation':'replan','expected_revision':7,'goal_identity':'goal'}}}
        proposal={'replaced_action':name,'replacement_name':'T02-successor',
                  'replacement':{**action,'source_revision':'b'*40},'reason':'owner terminal','evidence':owner}
        command={'operation':'replan','expected_revision':7,'goal_identity':'goal','proposal':proposal}
        with native_operation_args(runtime,saved,goal_identity='goal',work_command=command) as argv:
            self.assertEqual(argv[-1],'replan-dependency')
            self.assertEqual(json.loads(Path(argv[-2]).read_text()),proposal)
        for changed in ({**action,'requirements':['r1']},{**action,'depends_on':[]},{**action,'effect':'observe'}):
            with self.assertRaisesRegex(Conflict,'OBLIGATION_CHANGED'):
                with native_operation_args(runtime,saved,goal_identity='goal',
                    work_command={**command,'proposal':{**proposal,'replacement':changed}}): pass
        for state in ('AWAIT_ACCEPTANCE','UNKNOWN'):
            with self.assertRaisesRegex(Conflict,'NOT_TERMINAL'):
                with native_operation_args(runtime,{**saved,'intents':{name:{**intent,'state':state}}},
                    goal_identity='goal',work_command=command): pass
        with self.assertRaisesRegex(Conflict,'FAILURE_UNVERIFIED'):
            with native_operation_args(runtime,{**saved,'observations':{name:{**observation,'failure_binding':None}}},
                goal_identity='goal',work_command=command): pass

    def test_registered_entry_supplies_exact_owner_local_reader(self):
        from cu40_next_runtime import digest
        owner='https://github.com/G-ACE-inc/server-core/issues/445';rev='a'*40;session='req_'+'2'*24
        current={'issue_url':owner,'item_id':'PVTI_fixture'};job=object();admit=lambda c,r:True;auth=lambda a,i:True
        facts={'request_id':'req_'+'1'*24,'session':session,'repository':'G-ACE-inc/server-core','project_item':'PVTI_fixture','base_sha':rev,'candidate_binding_sha256':'b'*64,'workspace_head':rev,'stdout_sha256':'c'*64,'changed':[]}
        action={'owner_current':owner,'effect':'observe','source_revision':rev,'verification_route':'owner_execution_readback','owner_readback':{'kind':'dev_job','facts':facts}}
        intent={'id':'next-'+'1'*32,'payload_digest':digest(action)}
        got={}
        class Capture(InstalledRuntime):
            def __init__(self,**kwargs):got.update(kwargs);self.runtime=types.SimpleNamespace(installed_revision=rev)
        with patch('cu40_next_installed.candidate_revision',return_value=rev),patch('cu40_next_installed.recover_current',return_value={'current':current}),patch('cu40_next_installed.read_registered_owner_original',return_value=facts) as read:
            instance=Capture.from_registered_dev_job(owner_job=job,session=session,owner_admission=admit,owner_current=owner,mutation_owner='GPT_CHAT',change_unit='CU445')
            fn=got['owner_original_reader'];self.assertEqual(fn(action,intent,auth),{'record':facts,'source_revision':rev})
            kwargs=read.call_args.kwargs;self.assertIs(kwargs['owner_job'],job);self.assertIs(kwargs['installed'],instance);self.assertEqual(kwargs['session'],session)
            self.assertTrue(kwargs['readback_authorizer'](action,{}));self.assertFalse(kwargs['readback_authorizer']({**action,'effect':'mutate'},{}))
            with self.assertRaisesRegex(Conflict,'AUTHORITY_UNVERIFIED'):fn(action,intent,lambda *a:False)
            self.assertEqual(read.call_count,1)
            with self.assertRaisesRegex(Conflict,'READER_OVERRIDE_DENIED'):Capture.from_registered_dev_job(owner_job=job,session=session,owner_admission=admit,owner_original_reader=object())

    def test_registered_entry_joins_independent_decision_with_actual_registration(self):
        from copy import deepcopy
        from cu40_next_runtime import digest
        from cu40_next_installed import registered_admission_terminal_verifier
        owner='https://github.com/G-ACE-inc/server-core/issues/445';rev='b'*40;session='req_'+'3'*24
        current={'issue_url':owner,'item_id':'PVTI_fixture'};job=object()
        facts={'owner_current':owner,'project_item':'PVTI_fixture','mutation_owner':'GPT_CHAT','change_unit':'CU445',
            'repository':'G-ACE-inc/server-core','root':'/home/admin1/server-core/.worktrees/cu445',
            'branch':'feat/cu445-next-agent-loop','expected_sha':rev,'session':session,
            'candidate_binding_sha256':'4'*64,'owner_revision':'5'*40,'policy_sha256':'6'*64}
        action={'owner_current':owner,'effect':'mutate','source_revision':rev,'verification_route':'owner_placement_readback',
                'runtime_route':None,'owner_readback':{'kind':'dev_job_admission','facts':facts}}
        intent={'action':'T02-successor','id':'next-'+'7'*32,'payload_digest':digest(action),'binding':{'goal_identity':'2'*64}}
        registration={**facts,'state':'REGISTERED_DEV_JOB_READBACK','dispatch_authorized':False,'protected_writer_admitted':False}
        decision={k:facts[k] for k in ('owner_current','project_item','session','expected_sha')}
        decision.update(state='REGISTERED_DEV_JOB_READBACK',operation_id=intent['id'],payload_digest=intent['payload_digest'],
            goal_identity=intent['binding']['goal_identity'],candidate_digest=digest({}),decision_evidence=owner,
            dispatch_authorized=False,protected_writer_admitted=False,dispatch_performed=False,registration_present=True)
        proof={'record':decision,'source_revision':rev}
        supplied=[proof];live=[registration];allowed=[True];got={}
        class Capture(InstalledRuntime):
            def __init__(self,**kwargs):got.update(kwargs);self.runtime=types.SimpleNamespace(installed_revision=rev)
        def read(*args):return deepcopy(supplied[0])
        def register(*args):return lambda c,r:deepcopy(live[0]) if (c,r)==(current,rev) else None
        with patch('cu40_next_installed.candidate_revision',return_value=rev),patch('cu40_next_installed.recover_current',return_value={'current':current}),patch('cu40_next_installed.registered_dev_job_readback',side_effect=register):
            Capture.from_registered_dev_job(owner_job=job,session=session,owner_admission=lambda *a:allowed[0],
                owner_current=owner,mutation_owner='GPT_CHAT',change_unit='CU445',admission_original_reader=read)
            supplier=got['admission_original_reader'];verify=registered_admission_terminal_verifier(supplier,lambda *a:True)
            self.assertEqual(verify(action,intent,{}).kind,'OBSERVED')
            for invalid in (None,{**registration,'session':'req_'+'8'*24},{**registration,'policy_sha256':'0'*64}):
                live[0]=invalid;self.assertEqual(verify(action,intent,{}).kind,'UNKNOWN')
            live[0]=registration;allowed[0]=False
            self.assertEqual(verify(action,intent,{}).kind,'UNKNOWN')
            allowed[0]=True
            for field,value in (('operation_id','other'),('candidate_digest','0'*64),('dispatch_performed',True),('registration_present',False),('expected_sha','0'*40)):
                supplied[0]={**proof,'record':{**decision,field:value}}
                self.assertEqual(verify(action,intent,{}).kind,'UNKNOWN',field)
            supplied[0]=None;self.assertEqual(verify(action,intent,{}).kind,'UNKNOWN')
            old={**action,'source_revision':'a'*40};old.pop('owner_readback')
            old_intent={**intent,'action':'T02-contabo-formal-devjob-admission','payload_digest':digest(old)}
            candidate={'candidate_sha':'a'*40,'project_item':facts['project_item'],'proposed_session':'req_'+'1'*24,
                'registration_present':False,'authority_granted':False,'dispatch_performed':False}
            historic={**decision,'expected_sha':'a'*40,'session':candidate['proposed_session'],
                'payload_digest':old_intent['payload_digest'],'candidate_digest':digest(candidate),
                'state':'OWNER_ADMISSION_SUPERSEDED_NO_DISPATCH','terminal_decision':True,'registration_present':False}
            supplied[0]={'record':historic,'source_revision':'a'*40};live[0]=None
            self.assertEqual(verify(old,old_intent,candidate).kind,'FAILED')

    def test_registered_transfer_invokes_existing_store_and_never_cli_resume(self):
        from cu40_next_installed import run_registered_owner_transfer
        owner='https://github.com/G-ACE-inc/server-core/issues/445';revision='a'*40
        snap={'owner_current':owner,'phase':'MASTER_PAUSED'};binding={'writer_epoch':1}
        with patch.object(InstalledRuntime,'from_registered_dev_job') as build:
            obj=build.return_value;obj.owner=owner;obj.runtime.installed_revision=revision
            obj.restore_fenced_checkpoint.return_value={'phase':'MASTER_PAUSED'}
            reader=lambda c,r,k:{'snapshot':snap,'binding':binding} if (c,r,k)==(owner,revision,'fenced') else None
            args=dict(owner_job=object(),session='req_'+'a'*24,owner_admission=lambda *a:False,transfer_authorizer=lambda *a:False)
            self.assertEqual(run_registered_owner_transfer(checkpoint_reader=reader,transfer_kind='fenced',**args),{'phase':'MASTER_PAUSED'})
            obj.restore_fenced_checkpoint.assert_called_once_with(binding,snap);obj.main.assert_not_called()
            obj.restore_fenced_checkpoint.reset_mock()
            self.assertEqual(run_registered_owner_operation([],owner_control={'operation':'restore-fenced','checkpoint_reader':reader},**args),{'phase':'MASTER_PAUSED'})
            obj.restore_fenced_checkpoint.assert_called_once_with(binding,snap);obj.main.assert_not_called()
            with self.assertRaisesRegex(Conflict,'CONTROL_INVALID'):run_registered_owner_operation(['status'],owner_control={'operation':'restore-fenced','checkpoint_reader':reader},**args)
            with self.assertRaisesRegex(Conflict,'SCOPE_MISMATCH'):run_registered_owner_transfer(checkpoint_reader=lambda *a:{'snapshot':{'owner_current':'wrong'}},transfer_kind='initial',**args)
            with self.assertRaisesRegex(Conflict,'CAPABILITIES_REQUIRED'):run_registered_owner_transfer(checkpoint_reader=None,transfer_kind='initial',**args)

    def test_registered_owner_successor_advances_only_after_projection(self):
        from unittest.mock import Mock
        request={'operation':'bind-owner-successor','expected_revision':5,'action_name':'read','producer_name':'write','kind':'dev_job','facts':{},'source_revision':'a'*40,'original_reader':Mock(),'mapping_authorizer':Mock(return_value=True)}
        mapped={'snapshot_revision':6,'phase':'ACTIVE'}
        advanced={'snapshot_revision':7,'phase':'ACTIVE'}
        args=dict(owner_job=object(),session='fixture',owner_admission=lambda *a:False,owner_control=request)
        with patch.object(InstalledRuntime,'from_registered_dev_job') as build,patch('cu40_next_adapters.bind_owner_successor',return_value=mapped) as bind,patch('cu40_next_cli.native_work_view',side_effect=lambda value,previous:value):
            installed=build.return_value
            events=[]
            installed._project.side_effect=lambda:events.append('project') or {'revision':len(events)}
            installed.runtime.advance.side_effect=lambda revision:events.append(('advance',revision)) or advanced
            result=run_registered_owner_operation([],**args)
            self.assertEqual(events,['project','project',('advance',6),'project'])
            self.assertEqual(result['status'],advanced)
            bind.assert_called_once_with(installed.runtime,**{k:v for k,v in request.items() if k!='operation'})
            installed.runtime.advance.reset_mock()
            installed._project.side_effect=[{'revision':5},None]
            with self.assertRaisesRegex(Conflict,'CURRENT_PROJECTION_UNRESOLVED'):
                run_registered_owner_operation([],**args)
            installed.runtime.advance.assert_not_called()
            installed._project.side_effect=[{'revision':5},{'revision':6}]
            bind.return_value={'snapshot_revision':6,'phase':'MASTER_PAUSED'}
            result=run_registered_owner_operation([],**args)
            self.assertEqual(result['status']['phase'],'MASTER_PAUSED')
            installed.runtime.advance.assert_not_called()

    def test_registered_owner_effect_binding_uses_existing_runtime_advance_after_projection(self):
        from unittest.mock import Mock
        request={'operation':'bind-owner-host-effect','expected_revision':5,'action_name':'write','verification_name':'read','source_revision':'a'*40,'draft':{},'language':'python','source':'print(1)','authority_evidence':'https://github.com/G-ACE-inc/server-core/issues/445','mapping_authorizer':Mock(return_value=True)}
        status={'schema_version':'cu40-next.status.v1','snapshot_revision':6,'goal_identity':'fixture-goal','phase':'ACTIVE','parallel_plan':{'external_evaluation':{'rows':[{'slot':'A','action':'write','operation_id':'next-fixture','state':'COMPLETE','snapshot_revision':6,'terminal_notification':True,'verdict':'UNKNOWN','line':'✅ A：write — 完了 ｜ 状態照合 UNKNOWN'}]}}}
        with patch.object(InstalledRuntime,'from_registered_dev_job') as build,patch('cu40_next_adapters.bind_owner_host_effect',return_value=status) as bind:
            installed=build.return_value;installed._project.return_value={'revision':6}
            installed.runtime.advance.return_value=status
            args=dict(owner_job=object(),session='fixture',owner_admission=lambda *a:False,owner_control=request)
            result=run_registered_owner_operation([],**args);self.assertEqual(result['status']['snapshot_revision'],6)
            self.assertEqual(result['status']['native_work']['evaluated_terminal_lines'],['✅ A：write — 完了 ｜ 状態照合 UNKNOWN'])
            self.assertEqual(result['projection'],{'revision':6});self.assertNotIn('prepared_host_instruction',result)
            installed.runtime._assert_write_authority.assert_called_once();bind.assert_called_once_with(installed.runtime,**{k:v for k,v in request.items() if k!='operation'});installed.main.assert_not_called();installed.runtime.advance.assert_called_once_with(6)
            installed.runtime.advance.reset_mock()
            installed._project.side_effect=[{'revision':5},None]
            with self.assertRaisesRegex(Conflict,'CURRENT_PROJECTION_UNRESOLVED'):run_registered_owner_operation([],**args)
            installed.runtime.advance.assert_not_called()
            with self.assertRaisesRegex(Conflict,'CONTROL_INVALID'):run_registered_owner_operation(['status'],**args)

    def test_registered_checkpoint_connection_uses_real_protected_store_and_exact_original(self):
        from copy import deepcopy
        from unittest.mock import Mock
        from cu40_next_runtime import Runtime,digest,Observation
        from cu40_next_isolated_store import IsolatedStore
        from cu40_next_protected_store import ProtectedStore,local_host_identity
        from cu40_next_current import host_projection,read_projection
        from cu40_next_adapters import adopted_components
        planner,gate,*_=adopted_components();owner='https://github.com/G-ACE-inc/server-core/issues/445';rev='b'*40
        name='T06-T07-connect-protected-writer';follow='T06-T07-protected-authority-active-v2-delivery-rev520'
        scope={'current':owner,'intent':'local protected connection test only'};requirements=['F02','F24','S04','S11','S12','S14','S15']
        a=dict(requirements=requirements,depends_on=[],resources=['T06-T07-protected-authority'],owner_current=owner,intent=scope['intent'],effect='mutate',source_revision='a'*40,runtime_route=None,verification_route='owner_execution_readback')
        g=dict(scope=scope,objective='Test protected connection readback without live owner grant',requirements={r:{'status':'MISSING','description':'test only'} for r in requirements},actions={name:a,follow:{**deepcopy(a),'effect':'observe','depends_on':[name]},'next-native-work':{**deepcopy(a),'effect':'observe','depends_on':[follow],'resources':['native-consumer'],'verification_route':'local'}})
        t=dict(scope=scope,phase='START',profile='GPT_CHAT',manifest_verified=True,rule_plane_read=True,current_verified=True,purpose_verified=True,cu_verified=True,purpose_cu_aligned=True,source_evidence=owner,mutation_scope='routine_fix',design_status='DESIGN_NOT_APPLICABLE',remaining_actions=list(g['actions']),independent_actions=[],completed_actions=[])
        with tempfile.TemporaryDirectory() as tmp,tempfile.TemporaryDirectory() as dest:
            root=Path(tmp);(root/'.cu40-next-test-only').write_text('TEST ONLY\n');source=IsolatedStore(root)
            rr=Runtime(source,owner,planner,{},gate=gate);s=rr.start(g,t);rr.pause(s['snapshot_revision']);paused=source.load()
            # All admission/Current capabilities below belong solely to this local test.
            path=Path(dest);st=path.stat();binding=dict(owner_current=owner,project_item_id='fixture-item',mutation_owner='GPT_CHAT',change_unit='CU445',root=dest,root_device=st.st_dev,root_inode=st.st_ino,host_identity=local_host_identity(),namespace=digest(['test-only',owner]),writer_epoch=1,authority_evidence=owner)
            store=ProtectedStore(owner,lambda _:deepcopy(binding));allowed=[False];reads=[];originals=[];body={'value':'## fixture Current\n'}
            def auth(stage,mapping,intent,turn):return stage=='owner-readback' and allowed[0] and turn['pending_actions'].get(intent['action'])==intent['id']
            r=Runtime(store,owner,planner,{},gate=gate,production_admission=lambda *a:True,route_authorizer=auth,resume_authorizer=lambda *a:True,installed_revision=rev,verifiers={'owner_execution_readback':lambda *a:Observation('UNKNOWN',detail='GENERIC_ROUTE_NOT_ALLOWED')})
            store.restore_initial_checkpoint(paused,authorize=lambda p:p['source_sha256']==digest(paused) and p['new_binding']==binding,validate_snapshot=r._validate_snapshot)
            def read(o):return {'issue_url':o,'item_id':binding['project_item_id'],'current_body':body['value'],'current_body_sha256':hashlib.sha256(body['value'].encode()).hexdigest()}
            def write(o,item,expected,new):
                self.assertEqual(expected,read(o)['current_body_sha256']);body['value']=new
            def project():return store.reconcile_current(read,write,lambda *a:True)
            def current():
                store.assert_authority();saved=store.load();projection=read_projection(body['value']);self.assertEqual(projection,host_projection(saved,store.locator(saved)))
                return dict(projection=projection,revision=saved['revision'],snapshot_sha256=digest(saved),current_body_sha256=read(owner)['current_body_sha256'],protected_store_readback_verified=True,atomic_writer_verified=False,dispatch_authorized=False)
            project();record=current();facts=dict(owner_current=owner,goal_identity=paused['goal_identity'],snapshot_revision=paused['revision'],phase='MASTER_PAUSED',pending_sha256=digest(paused['turn'].get('pending_actions',{})),snapshot_sha256=digest(paused),protected_store_readback_verified=True)
            r.resume_master(paused['revision'],{},advance=False);project();before=store.load()
            def reader(f):reads.append(deepcopy(f));return deepcopy(originals[0]) if originals else None
            obj=Mock();obj.runtime=r;obj._project.side_effect=project;obj._read_current_snapshot.side_effect=current
            def invoke(action,f=facts):
                control=dict(operation='reconcile-owner-checkpoint',expected_revision=store.load()['revision'],action_name=action,facts=f)
                with patch.object(InstalledRuntime,'from_registered_dev_job',return_value=obj):return run_registered_owner_operation([],owner_job=object(),session='test-only',owner_admission=lambda *a:False,owner_control=control,checkpoint_original_reader=reader)
            with self.assertRaisesRegex(Conflict,'ACTION_NOT_READY'):invoke(follow)
            with self.assertRaisesRegex(Conflict,'READBACK|UNAUTHORIZED'):invoke(name)
            self.assertEqual(store.load(),before);self.assertFalse(reads);allowed[0]=True
            with self.assertRaisesRegex(Conflict,'MAPPING_INVALID'):invoke(name,{**facts,'snapshot_sha256':'0'*64})
            out=invoke(name);saved=store.load();i=saved['intents'][name];self.assertEqual(saved['observations'][name]['kind'],'UNKNOWN');self.assertEqual(i['state'],'AWAIT_ACCEPTANCE')
            self.assertFalse(list(r._pending_entries(saved)))
            with self.assertRaisesRegex(Conflict,'NO_INDEPENDENT_VERIFIER'):r.reconcile(saved['revision'],name)
            originals.append({'snapshot':deepcopy(paused),'record':deepcopy(record)})
            out=invoke(name);saved=store.load();self.assertEqual(saved['intents'][name]['id'],i['id']);self.assertEqual(saved['observations'][name]['kind'],'OBSERVED');self.assertIn(follow,out['status']['ready_actions'])
            self.assertFalse(saved['observations'][name]['progress']['checkpoint_connection']['formal_acceptance'])
            binding['writer_epoch']=2
            with self.assertRaisesRegex(Conflict,'AUTHORITY_CHANGED'):invoke(follow)
            binding['writer_epoch']=1;self.assertEqual(store.load(),saved)
            originals[0]['record']['current_body_sha256']='0'*64
            out=invoke(follow);saved=store.load();sid=saved['intents'][follow]['id'];self.assertEqual(saved['observations'][follow]['detail'],'OWNER_CHECKPOINT_CONNECTION_PRODUCER_MISMATCH')
            originals[0]['record']=deepcopy(record);out=invoke(follow);saved=store.load();self.assertEqual(saved['intents'][follow]['id'],sid);self.assertEqual(saved['observations'][follow]['kind'],'OBSERVED')
            self.assertFalse(out['status']['verified_complete']);self.assertEqual(saved['goal_identity'],paused['goal_identity']);self.assertEqual(source.load(),paused);self.assertIsNone(r._owner_checkpoint_verifier);obj.main.assert_not_called()
            packet=next(p for p in out['status']['next_packet'] if p['action']=='next-native-work')
            self.assertFalse(packet['claim_required']);self.assertEqual(saved['intents']['next-native-work']['id'],packet['operation_id'])
            self.assertEqual(saved['intents']['next-native-work']['state'],'AI_REQUIRED')

    def test_registered_owner_comparison_applies_exact_original_pair_and_rechecks(self):
        from copy import deepcopy
        from unittest.mock import Mock
        from cu40_next_runtime import Runtime,digest,Observation
        from cu40_next_isolated_store import IsolatedStore
        from cu40_next_adapters import adopted_components
        from cu40_next_comparison import IDENTITY,COUNTS,TIMES
        planner,gate,*_=adopted_components()
        owner='https://github.com/G-ACE-inc/server-core/issues/445';rev='b'*40
        name='T21-formal-authorized-matched-missions';follow='T21-comparison-after-control-active-v2-delivery-rev520'
        requirements=['T21','T23','A07','A12','A13','V07','V12','V13']
        scope={'current':owner,'intent':'isolated comparison readback test only'}
        a=dict(requirements=requirements,depends_on=[],resources=['comparison'],owner_current=owner,intent=scope['intent'],effect='mutate',source_revision=rev,runtime_route=None,verification_route='owner_execution_readback')
        g=dict(scope=scope,objective='Exact comparison original application, not formal acceptance',requirements={r:{'status':'MISSING','description':'fixture only'} for r in requirements},actions={name:a,follow:{**deepcopy(a),'effect':'observe','depends_on':[name]}})
        t=dict(scope=scope,phase='START',profile='GPT_CHAT',manifest_verified=True,rule_plane_read=True,current_verified=True,purpose_verified=True,cu_verified=True,purpose_cu_aligned=True,source_evidence=owner,mutation_scope='routine_fix',design_status='DESIGN_NOT_APPLICABLE',remaining_actions=list(g['actions']),independent_actions=[],completed_actions=[])
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'.cu40-next-test-only').write_text('TEST ONLY\n');store=IsolatedStore(root)
            allowed=[False];inventory=[];raw={};calls=[]
            def authorize(stage,mapping,intent,turn):return stage=='owner-readback' and allowed[0] and turn['pending_actions'].get(intent['action'])==intent['id']
            for n in range(3):
                for engine in ('baseline','next'):
                    ident=f'{n}-{engine}';ref=owner+'#issuecomment-'+str(100+n*2+(engine=='next'))
                    condition={k:'a'*64 for k in IDENTITY};condition.update(start_sha='a'*40,model='fixture',load_band='fixture')
                    trial=dict(pair_id=str(n),engine=engine,run_identity=ident,condition=condition,result='COMPLETE',evidence_refs=[ref],accepted_requirements=['r'],required_requirements=['r'],cost=1,**{k:0 for k in COUNTS},**{k:1 for k in TIMES})
                    # The actual failure stays in the denominator and must not
                    # be confused with quality/target acceptance.
                    if ident=='2-next':trial.update(result='FAILED',accepted_requirements=[])
                    raw[ident]=json.dumps(trial).encode();inventory.append(dict(pair_id=str(n),engine=engine,run_identity=ident,ref=ref,sha256=hashlib.sha256(raw[ident]).hexdigest()))
            def read(row,snapshot):calls.append(row['run_identity']);return raw.get(row['run_identity'])
            def invauth(rows,snapshot):return allowed[0] and any(i.get('owner_comparison_readback_only') and i['state']=='AWAIT_ACCEPTANCE' for i in snapshot['intents'].values())
            old=lambda *a:Observation('UNKNOWN',detail='ORIGINAL_NOT_AVAILABLE')
            r=Runtime(store,owner,planner,{},gate=gate,verifiers={'owner_execution_readback':old},route_authorizer=authorize,installed_revision=rev)
            s=r.start(g,t);initial=store.load()
            obj=Mock();obj.runtime=r;obj._project.side_effect=lambda:{'revision':store.load()['revision']};obj._read_current_snapshot.side_effect=lambda:{'snapshot_sha256':digest(store.load())}
            def invoke(action):
                control=dict(operation='reconcile-owner-comparison',expected_revision=store.load()['revision'],action_name=action,inventory_reader=lambda s:deepcopy(inventory),original_reader=read,inventory_authorizer=invauth)
                with patch.object(InstalledRuntime,'from_registered_dev_job',return_value=obj):return run_registered_owner_operation([],owner_job=object(),session='test-only',owner_admission=lambda *a:False,owner_control=control)
            with self.assertRaisesRegex(Conflict,'ACTION_NOT_READY'):invoke(follow)
            with self.assertRaisesRegex(Conflict,'READBACK_UNAUTHORIZED'):invoke(name)
            self.assertEqual(store.load(),initial);self.assertFalse(calls);allowed[0]=True
            removed=raw.pop('2-next');out=invoke(name);i=store.load()['intents'][name];self.assertEqual(i['state'],'AWAIT_ACCEPTANCE');self.assertEqual(store.load()['observations'][name]['kind'],'UNKNOWN')
            with self.assertRaisesRegex(Conflict,'NO_INDEPENDENT_VERIFIER'):r.reconcile(store.load()['revision'],name)
            self.assertFalse(list(r._pending_entries(store.load())))
            raw['2-next']=removed;out=invoke(name);snap=store.load();self.assertEqual(snap['intents'][name]['id'],i['id']);self.assertEqual(snap['observations'][name]['kind'],'OBSERVED');self.assertIn(follow,out['status']['ready_actions']);self.assertFalse(snap['observations'][name]['progress']['comparison']['quality_and_cost_candidate']);self.assertFalse(snap['observations'][name]['progress']['comparison']['formal_acceptance'])
            # Independently re-read the same approved inventory/result. A valid
            # but different set of originals cannot confirm the first result.
            inventory.reverse();out=invoke(follow);sid=store.load()['intents'][follow]['id'];self.assertEqual(store.load()['observations'][follow]['detail'],'OWNER_COMPARISON_PRODUCER_ORIGINAL_MISMATCH')
            inventory.reverse();out=invoke(follow);snap=store.load();self.assertEqual(snap['intents'][follow]['id'],sid);self.assertEqual(snap['observations'][follow]['kind'],'OBSERVED');self.assertEqual(snap['metrics']['gpt_claims'],0);self.assertEqual(snap['metrics']['gpt_submissions'],0);self.assertFalse(out['status']['verified_complete']);self.assertIs(r.verifiers['owner_execution_readback'],old)
            self.assertTrue(any(row['operation_id']==sid and row['state']=='COMPLETE' for row in out['status']['native_work']['evaluated_progress_updates']))
            self.assertIsNone(r._owner_comparison_verifier)
            self.assertEqual(snap['observations'][follow]['progress']['comparison']['failed_or_censored_pairs'],['2'])
            obj.main.assert_not_called()

    def test_pre_adoption_scope_evaluates_real_work_without_final_gate_and_denies_suffix_forgery(self):
        from copy import deepcopy
        from cu40_next_formal import bind_formal_semantic_verifiers,pre_adoption_requirement_scope,_active_phase_role,GROUP_COUNTS
        from cu40_next_runtime import digest,Observation
        owner='https://github.com/G-ACE-inc/server-core/issues/445';rev='b'*40
        root='T24-complete-real-acceptance';name=root+'-replan-'+'a'*12
        decision='T26-owner-adoption-decision';cutover='T27-approved-cutover'
        reqs=['T24','T26','A08','A09','A15','V08','V09','V15']
        scope={'current':owner,'intent':'test phase scope only'}
        def mapping(requirements,resources,effect,depends=()):
            return dict(requirements=requirements,resources=resources,effect=effect,depends_on=list(depends),owner_current=owner,intent=scope['intent'],runtime_route=None,verification_route='owner_execution_readback')
        a=mapping(reqs,['formal-audit'],'mutate',['work'])
        actual=mapping(['T26','A14'],['actual'],'observe')
        canary=mapping(['A14'],['host-placement'],'mutate')
        s=dict(owner_current=owner,phase='ACTIVE',revision=5,goal_identity='a'*64,goal_digest='b'*64,mapping_digest='c'*64,acceptance_evidence={},
            goal={'scope':scope,'requirements':{'T26':{'description':'real approval condition'},'A14':{'description':'actual rollback'}},
                  'actions':{root:a,name:deepcopy(a),'work':actual,'canary':canary,
                    decision:mapping(['T26','T27','A14','V14'],['T26-master-adoption'],'observe',[name]),
                    cutover:mapping(['T27','A14','V14'],['host-placement'],'mutate',[decision])}},
            mapping_history=[{'retired':[root],'added':[name]}],turn={'completed_actions':['work']},
            intents={'work':{'id':'next-work','state':'OBSERVED','payload_digest':digest(actual)}},observations={'work':{'id':'next-work','kind':'OBSERVED'}})
        inv={'owner_current':owner,'groups':{}}
        for group,count in GROUP_COUNTS.items():
            prefix={'additional_acceptance':'A','formal_verification':'V'}.get(group,'fixture-')
            inv['groups'][group]=[{'id':f'{prefix}{i:02}','source':owner,'approved_text_sha256':'d'*64}
                                  for i in range(1,(0 if group=='prior_acceptance' else count or 1)+1)]
        first='additional_acceptance:A01';second='additional_acceptance:A14'
        bindings={first:{'requirement_id':'T26','condition_sha256':digest(inv['groups']['additional_acceptance'][0]),'requirement_sha256':digest(s['goal']['requirements']['T26'])},
                  second:{'requirement_id':'A14','condition_sha256':digest(inv['groups']['additional_acceptance'][13]),'requirement_sha256':digest(s['goal']['requirements']['A14'])}}
        calls=[];allow=[True]
        def semantic(r,snap):calls.append(r);return Observation('OBSERVED',owner,rev)
        def auth(k,b,snap):return allow[0] and 'pre_adoption_scope' in b
        audit=bind_formal_semantic_verifiers(lambda snap:deepcopy(inv),lambda *a:True,bindings,
            {'T26':semantic,'A14':semantic},binding_authorizer=auth)
        before=deepcopy(s)
        result=audit.audit_pre_adoption(s,name)
        self.assertIn(first,result['verified_conditions'])
        self.assertEqual(result['unverified_conditions'][second],'FORMAL_REQUIREMENT_WORK_INCOMPLETE')
        self.assertEqual(result['criterion_scopes'][first]['deferred_actions'],{name:'AUDIT_OBSERVATION',decision:'MASTER_ADOPTION'})
        self.assertEqual(result['criterion_scopes'][second]['missing_actual_actions'],['canary'])
        self.assertEqual(result['missing_prior_acceptance_count'],12)
        self.assertFalse(result['formal_accepted']);self.assertFalse(result['adoption_authorized']);self.assertEqual(s,before)
        self.assertEqual(audit.verifiers[first](inv['groups']['additional_acceptance'][0],s,None).kind,'UNKNOWN')
        with self.assertRaisesRegex(Conflict,'CANONICAL_COUNT_MISMATCH'):audit.audit(s)
        allow[0]=False;self.assertEqual(audit.audit_pre_adoption(s,name)['unverified_conditions'][first],'PRE_ADOPTION_BINDING_UNAUTHORIZED')
        allow[0]=True;s['intents']['work']['payload_digest']='0'*64
        self.assertEqual(audit.audit_pre_adoption(s,name)['unverified_conditions'][first],'FORMAL_REQUIREMENT_WORK_INCOMPLETE')
        forged=deepcopy(before);forged['mapping_history']=[]
        self.assertIsNone(_active_phase_role(forged,root) if root not in forged['goal']['actions'] else _active_phase_role(before,root))
        self.assertIsNone(_active_phase_role(forged,name))
        with self.assertRaisesRegex(Conflict,'SCOPE_INVALID'):audit.audit_pre_adoption(forged,name)

    def test_formal_audit_original_pair_uses_real_evidence_not_own_observation(self):
        from copy import deepcopy
        from cu40_next_formal import bind_formal_semantic_verifiers,pre_adoption_audit_observation,GROUP_COUNTS
        from cu40_next_runtime import digest,Observation
        owner='https://github.com/G-ACE-inc/server-core/issues/445';rev='b'*40
        name='T24-complete-real-acceptance';follow='T24-acceptance-after-control-active-v2-delivery-rev520'
        scope={'current':owner,'intent':'fixture formal result only'}
        reqs=['T24','T26','A08','A09','A15','V08','V09','V15']
        a=dict(requirements=reqs,resources=['formal-audit'],effect='mutate',depends_on=['work'],owner_current=owner,intent=scope['intent'],runtime_route=None,verification_route='owner_execution_readback')
        work={**a,'effect':'observe','resources':['work'],'depends_on':[]}
        definition={'description':'actual criterion'}
        s=dict(owner_current=owner,phase='ACTIVE',revision=5,goal_identity='a'*64,goal_digest='b'*64,mapping_digest='c'*64,
               acceptance_evidence={},goal={'scope':scope,'requirements':{'T24':definition},
                   'actions':{'work':work,name:a,follow:{**deepcopy(a),'effect':'observe','depends_on':[name]}}},
               mapping_history=[],turn={'completed_actions':['work'],'pending_actions':{name:'next-producer'}},
               intents={'work':{'id':'next-work','state':'OBSERVED','payload_digest':digest(work)}},
               observations={'work':{'id':'next-work','kind':'OBSERVED','evidence':owner,'revision':rev}})
        def bind(n,ident):
            act=s['goal']['actions'][n]
            s['intents'][n]=dict(action=n,id=ident,state='AWAIT_ACCEPTANCE',binding={'goal_identity':s['goal_identity']},
                 payload_digest=digest(act),owner_formal_readback_only=True,owner_formal_source_revision=rev)
        bind(name,'next-producer')
        inventory={'owner_current':owner,'groups':{}}
        for group,count in GROUP_COUNTS.items():
            prefix={'additional_acceptance':'A','formal_verification':'V'}.get(group,'fixture-')
            inventory['groups'][group]=[{'id':f'{prefix}{i:02}','source':owner,'approved_text_sha256':'d'*64}
                for i in range(1,(0 if group=='prior_acceptance' else count or 1)+1)]
        key='additional_acceptance:A01'
        bindings={key:{'requirement_id':'T24','condition_sha256':digest(inventory['groups']['additional_acceptance'][0]),'requirement_sha256':digest(definition)}}
        calls=[]
        audit=bind_formal_semantic_verifiers(lambda snap:deepcopy(inventory),lambda *a:True,bindings,
            {'T24':lambda r,snap:calls.append(snap['revision']) or Observation('OBSERVED',owner,rev)},
            binding_authorizer=lambda k,b,snap:'pre_adoption_scope' in b)
        def observe(n):
            return pre_adoption_audit_observation(s,s['goal']['actions'][n],s['intents'][n],{},audit,installed_revision=rev)
        o,report=observe(name);self.assertEqual(o.kind,'OBSERVED');self.assertEqual(o.progress['evaluated_snapshot_sha256'],digest(s))
        self.assertEqual(report['missing_prior_acceptance_count'],12);self.assertFalse(report['adoption_authorized'])
        s['intents'][name]['state']='OBSERVED';s['turn']['completed_actions'].append(name)
        s['observations'][name]={'id':'next-producer','kind':'OBSERVED','progress':deepcopy(o.progress)}
        s['revision']=6;s['turn']['pending_actions']={follow:'next-successor'};bind(follow,'next-successor')
        second,report2=observe(follow);self.assertEqual(second.kind,'OBSERVED');self.assertEqual(calls,[5,6])
        self.assertNotEqual(report['binding_sha256'],report2['binding_sha256'])
        self.assertEqual(o.progress['pre_adoption_audit'],second.progress['pre_adoption_audit'])
        s['observations']['work']['evidence']='different original'
        self.assertEqual(observe(follow)[0].detail,'OWNER_FORMAL_AUDIT_PRODUCER_ORIGINAL_MISMATCH')
        self.assertFalse(second.progress['pre_adoption_audit']['formal_acceptance'])

    def test_legacy_transfer_rechecks_fence_before_write_and_reads_existing_delivery(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from cu40_next_current import deliver_legacy_handoff
        owner='https://github.com/G-ACE-inc/server-core/issues/445'
        runtime=SimpleNamespace(owner=owner)
        checkpoint={'goal_identity':'a'*64,'turn':{}}
        handoff={'legacy_checkpoint':checkpoint,'goal_identity':'a'*64,'snapshot_sha256':'b'*64,'pending_sha256':'c'*64}
        with patch('cu40_next_current.next_rollback_handoff',return_value=handoff):
            writer=Mock()
            fence=Mock(side_effect=[True,False])
            with self.assertRaisesRegex(Conflict,'LEGACY_TRANSFER_FENCE_CHANGED'):
                deliver_legacy_handoff(runtime,934,legacy_reader=lambda owner:None,legacy_writer=writer,fence_authorizer=fence)
            writer.assert_not_called()
            result=deliver_legacy_handoff(runtime,934,legacy_reader=lambda owner:checkpoint,legacy_writer=writer,fence_authorizer=lambda proposal:True)
            self.assertTrue(result['legacy_checkpoint_readback_verified'])
            self.assertFalse(result['dispatch_authorized'])
            self.assertFalse(result['new_writer_activated'])
            writer.assert_not_called()

    def test_master_adoption_scope_requires_completed_t24_original_pair(self):
        from copy import deepcopy
        from cu40_next_adapters import OWNER_PRODUCT_PAIRS
        from cu40_next_formal import pre_adoption_requirement_scope
        from cu40_next_runtime import digest
        owner='https://github.com/G-ACE-inc/server-core/issues/445'
        intent='fixture stage scope'
        actions={}
        for kind,p,q,effect,resource,requirements in OWNER_PRODUCT_PAIRS:
            if kind not in ('acceptance-audit','adoption'):continue
            a=dict(requirements=requirements.split(),resources=[resource],effect=effect,depends_on=[],
                   owner_current=owner,intent=intent,runtime_route=None,verification_route='owner_execution_readback')
            actions[p]=a
            actions[q]={**deepcopy(a),'effect':'observe','depends_on':[p]}
        _,p,q,*_=next(x for x in OWNER_PRODUCT_PAIRS if x[0]=='acceptance-audit')
        _,adopt,follow,*_=next(x for x in OWNER_PRODUCT_PAIRS if x[0]=='adoption')
        actions[adopt]['depends_on']=[q]
        snapshot=dict(owner_current=owner,phase='ACTIVE',goal_identity='a'*64,mapping_digest='b'*64,
                      goal={'scope':{'current':owner,'intent':intent},'requirements':{'T26':{'description':'actual criterion'}},'actions':actions},
                      mapping_history=[],turn={'completed_actions':[]},intents={},observations={})
        early=pre_adoption_requirement_scope(snapshot,p,'T26')
        self.assertIn(p,early['deferred_actions'])
        later=pre_adoption_requirement_scope(snapshot,adopt,'T26')
        self.assertEqual(set(later['required_actions']),{p,q})
        self.assertEqual(set(later['missing_actual_actions']),{p,q})
        self.assertEqual(set(later['deferred_actions']),{adopt,follow})
        for n in (p,q):
            ident='original-'+n
            snapshot['turn']['completed_actions'].append(n)
            snapshot['intents'][n]={'id':ident,'state':'OBSERVED','payload_digest':digest(actions[n])}
            snapshot['observations'][n]={'id':ident,'kind':'OBSERVED'}
        self.assertEqual(pre_adoption_requirement_scope(snapshot,adopt,'T26')['missing_actual_actions'],[])
        snapshot['observations'][q]['id']='wrong-original'
        self.assertEqual(pre_adoption_requirement_scope(snapshot,adopt,'T26')['missing_actual_actions'],[q])

    def test_original_runner_pair_rebind_keeps_exact_historical_roles(self):
        from copy import deepcopy
        from cu40_next_adapters import OWNER_PRODUCT_PAIRS,bound_runner_pair,owner_product_pair_role
        owner='https://github.com/G-ACE-inc/server-core/issues/445'
        _,p,q,effect,resource,requirements=next(x for x in OWNER_PRODUCT_PAIRS if x[0]=='runner')
        producer={'owner_current':owner,'intent':'fixture','effect':effect,'resources':[resource],'requirements':requirements.split(),'runtime_route':None,'verification_route':'owner_execution_readback','depends_on':[],'source_revision':'a'*40}
        successor={**deepcopy(producer),'effect':'observe','depends_on':[p]}
        s={'owner_current':owner,'goal':{'scope':{'current':owner,'intent':'fixture'},'actions':{p:producer,q:successor}},'mapping_history':[]}
        self.assertEqual(owner_product_pair_role(s,p),('runner',p,'execution'))
        bound=p+'-host-'+'a'*12
        b={**deepcopy(producer),'source_revision':'b'*40,'verification_route':'prepared_host_receipt','host_request':{'draft':{}}}
        after={**deepcopy(successor),'depends_on':[bound]}
        s['goal']['actions'].update({bound:b,q:after})
        s['mapping_history'].append({'retired':[p],'added':[bound],'dependency_rebindings':{q:{'before':deepcopy(successor),'after':deepcopy(after)}}})
        self.assertTrue(bound_runner_pair(s,bound,q))
        self.assertFalse(bound_runner_pair(s,p,q))
        forged=deepcopy(s);forged['mapping_history']=[]
        self.assertFalse(bound_runner_pair(forged,bound,q))
        changed=deepcopy(s);changed['goal']['actions'][bound]['requirements'].append('unapproved')
        self.assertFalse(bound_runner_pair(changed,bound,q))
        changed=deepcopy(s);changed['goal']['actions'][q]['resources']=['other']
        self.assertFalse(bound_runner_pair(changed,bound,q))

    def test_original_product_pair_catalog_checks_all_roles_and_lineage(self):
        from copy import deepcopy
        from cu40_next_adapters import OWNER_PRODUCT_PAIRS,owner_product_pair_role
        owner='https://github.com/G-ACE-inc/server-core/issues/445';scope={'current':owner,'intent':'fixture only'}
        s={'owner_current':owner,'goal':{'scope':scope,'actions':{}},'mapping_history':[]}
        actions=s['goal']['actions'];expected={}
        for kind,p,q,effect,resource,requirements in OWNER_PRODUCT_PAIRS:
            a=dict(owner_current=owner,intent=scope['intent'],effect=effect,resources=[resource],
                   requirements=requirements.split(),runtime_route=None,verification_route='owner_execution_readback',depends_on=[])
            actions[p]=a;actions[q]={**deepcopy(a),'effect':'observe','depends_on':[p]}
            p2=p+'-replan-'+'a'*12;q2=q+'-replan-'+'b'*12
            actions[p2]=deepcopy(a);actions[q2]={**deepcopy(actions[q]),'depends_on':[p2]}
            s['mapping_history'].append({'retired':[p,q],'added':[p2,q2]})
            expected[p2]=(kind,p,'execution');expected[q2]=(kind,p,'independent-confirmation')
            self.assertIsNone(owner_product_pair_role(s,p));self.assertIsNone(owner_product_pair_role(s,q))
        self.assertEqual(len(expected),26)
        self.assertEqual({n:owner_product_pair_role(s,n) for n in expected},expected)
        name=next(iter(expected));bad=deepcopy(s);bad['goal']['actions'][name]['resources']=['different']
        self.assertIsNone(owner_product_pair_role(bad,name))
        forged=name+'-replan-'+'c'*12;actions[forged]=deepcopy(actions[name])
        self.assertIsNone(owner_product_pair_role(s,forged))

    def test_zero_development_event_uses_exact_event_and_telegram_not_request_hit(self):
        import zipfile
        from copy import deepcopy
        from contextlib import contextmanager
        from cu40_next_adapters import zero_search_route
        from cu40_next_runtime import digest
        owner='https://github.com/G-ACE-inc/server-core/issues/445';repo='seigo-gace/TGserver';rev='a'*40
        event={'schema':'gace.development.event.v1','event_id':'b'*64,'project':{'repository':'G-ACE-inc/server-core','stream':'default'},
               'source_surface':'chat','commit_sha':'c'*40,'workflow_run_id':30,'session_id':'fixture','task_issue':owner}
        spec={k:event[k] for k in ('event_id','commit_sha','workflow_run_id','session_id','task_issue')}
        spec.update(event_sha256=digest(event),telegram_message_id=42)
        purpose='exact fixture event';title='[TGZERO] fixture';url='https://github.com/'+repo+'/actions/runs/2'
        req={'number':1,'user':{'login':'seigo-gace'},'title':title,'body':json.dumps(dict(kind='tgserver-zero-search',repo='G-ACE-inc/server-core',stream='default',query=event['event_id'],mode='search',purpose=purpose))}
        run=dict(id=2,head_sha=rev,repository={'full_name':repo},path='.github/workflows/tgserver-zero-search.yml',event='issues',actor={'login':'seigo-gace'},display_title=title,status='completed',conclusion='success')
        hit={'project_id':'P008','message':json.dumps({'gace_development_event':event}), 'telegram_message_id':42,'telegram_message_ids':[42]}
        result=dict(schema_version='tgserver-zero-audit-evidence/v2',generation='TGserver ZERO',repository='G-ACE-inc/server-core',
            stream='default',project_id='P008',mode='search',purpose=purpose,hits=[hit],RETURNED_COUNT=1,COMPLETE=True,
            SEARCH_COMPLETENESS='FULL_COMPLETE',INDEX_SEARCH_VERIFIED=True,TELEGRAM_RAW_CORRELATION='ALL_RETURNED_HITS_CORRELATED',TELEGRAM_CORRELATED_HITS=1)
        meta=dict(repo='G-ACE-inc/server-core',stream='default',project_id='P008',mode='search',purpose=purpose)
        a=dict(owner_current=owner,source_revision=rev,zero_issue=1,zero_run_id=2,zero_artifact_id=3,zero_event=spec)
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'output.zip'
            def write():
                with zipfile.ZipFile(p,'w') as z:
                    z.writestr('tgserver-zero-search-result.json',json.dumps(result));z.writestr('tgserver-zero-search-meta.json',json.dumps(meta))
                return hashlib.sha256(p.read_bytes()).hexdigest()
            sha=write()
            @contextmanager
            def download(*args):yield p
            def api(path,intent):
                if path.endswith('/issues/1'):return deepcopy(req)
                if path.endswith('/actions/runs/2'):return deepcopy(run)
                if '/comments?' in path:return [{'user':{'login':'github-actions[bot]'},'body':'- workflow run: '+url+'\n- artifact: tgserver-zero-search-2'}]
                if '/artifacts?' in path:return {'total_count':1,'artifacts':[{'id':3,'name':'tgserver-zero-search-2','expired':False,'digest':'sha256:'+sha}]}
                raise AssertionError(path)
            route=zero_search_route(api,download);o=route.run(a,{})
            self.assertEqual(o.kind,'OBSERVED');self.assertFalse(o.progress['canonical_source_delivery_verified']);self.assertFalse(o.progress['formal_acceptance'])
            self.assertEqual(route.run({**a,'request_id':'req_'+'a'*24},{}).kind,'UNKNOWN')
            hit['telegram_message_id']=43;sha=write()
            self.assertEqual(route.run(a,{}).detail,'ZERO_EVENT_ORIGINAL_IDENTITY_MISMATCH')
            hit['telegram_message_id']=42
            # Old 64hex query upgraded by the new bridge means sha256, not event_id.
            meta['inferred_identity_query']='sha256';sha=write()
            self.assertEqual(route.run(a,{}).detail,'ZERO_EVENT_QUERY_IS_SHA256')
            meta.pop('inferred_identity_query')
            body=json.loads(req['body']);body.pop('query');body['event_id']=event['event_id'];req['body']=json.dumps(body)
            result['IDENTITY_LOOKUP_MODE']='STRUCTURED_EXACT_VERIFICATION';sha=write()
            self.assertEqual(route.run(a,{}).kind,'OBSERVED')
            hit['event_id']='d'*64;sha=write()
            self.assertEqual(route.run(a,{}).detail,'ZERO_EVENT_ORIGINAL_IDENTITY_MISMATCH')
            hit.pop('event_id')
            body['sha256']=body.pop('event_id');req['body']=json.dumps(body)
            self.assertEqual(route.run(a,{}).detail,'ZERO_REQUEST_RUN_CORRELATION_UNVERIFIED')
            body['event_id']=body.pop('sha256');req['body']=json.dumps(body)
            result['RESULT_SOURCE']='RAW_CONFIRMED_PENDING_INDEX';sha=write()
            self.assertEqual(route.run(a,{}).detail,'ZERO_PENDING_INDEX_NOT_SETTLED')
            result.pop('RESULT_SOURCE')
            rid='req_'+'e'*24;body.pop('event_id');body['request_id']=rid;req['body']=json.dumps(body)
            request_action={k:v for k,v in a.items() if k!='zero_event'};request_action['request_id']=rid
            result['hits']=[{'project_id':'P008','request_ids':[rid]}];sha=write()
            self.assertEqual(route.run(request_action,{}).kind,'OBSERVED')
            result['hits'][0]['project_id']='P009';sha=write()
            self.assertEqual(route.run(request_action,{}).detail,'ZERO_EXACT_REQUEST_NOT_INDEXED')
            result['hits']=[{'project_id':'P008','request_ids':[rid+'0']}];sha=write()
            self.assertEqual(route.run(request_action,{}).detail,'ZERO_EXACT_REQUEST_NOT_INDEXED')
            # PR159 legacy scan may return exact tokens without request_ids.
            result['hits']=[{'project_id':'P008','message':'request='+rid+' completed'}];sha=write()
            self.assertEqual(route.run(request_action,{}).kind,'OBSERVED')
            result['hits'][0]['message']='request='+rid+'0';sha=write()
            self.assertEqual(route.run(request_action,{}).detail,'ZERO_EXACT_REQUEST_NOT_INDEXED')
            result['hits'][0]['message']='request='+rid+' completed'
            body['from']='2026-12-15T04:00:00Z';body['to']='2026-12-15T05:00:00Z';req['body']=json.dumps(body)
            result['hits'][0]['event_timestamp']='2026-12-15T04:30:00Z';sha=write()
            self.assertEqual(route.run(request_action,{}).kind,'OBSERVED')
            result['hits'][0]['event_timestamp']='2026-12-15T03:59:59Z'
            result['hits'][0]['ingested_at']='2026-12-15T04:30:00Z';sha=write()
            self.assertEqual(route.run(request_action,{}).detail,'ZERO_RESULT_TIME_WINDOW_UNVERIFIED')
            result['hits'][0].pop('event_timestamp')
            result['hits'][0]['timestamp']='2026-12-15T13:30:00+09:00';sha=write()
            self.assertEqual(route.run(request_action,{}).kind,'OBSERVED')
            body['from']='2026-12-15T06:00:00Z';req['body']=json.dumps(body)
            self.assertEqual(route.run(request_action,{}).detail,'ZERO_REQUEST_TIME_WINDOW_INVALID')
            body.pop('from');body.pop('to')
            body['query']=None;req['body']=json.dumps(body)
            self.assertEqual(route.run(request_action,{}).detail,'ZERO_REQUEST_RUN_CORRELATION_UNVERIFIED')
            body.pop('request_id');body['query']=rid;req['body']=json.dumps(body)
            result['hits']=[{'project_id':'P008','request_id':rid}];sha=write()
            self.assertEqual(route.run(request_action,{}).kind,'OBSERVED')
            body.pop('query');body['event_id']=event['event_id'];req['body']=json.dumps(body)
            result['hits']=[];result['RETURNED_COUNT']=0;sha=write()
            self.assertEqual(route.run(a,{}).kind,'UNKNOWN')

    def test_owner_original_evaluation_entry_is_read_only_and_revision_bound(self):
        from cu40_next_runtime import digest
        from unittest.mock import Mock
        snap={'revision':5,'owner_current':'https://github.com/G-ACE-inc/server-core/issues/445'}
        control={'operation':'compare-original-trials','expected_revision':5,'inventory_reader':Mock(),'original_reader':Mock(),'inventory_authorizer':Mock()}
        with patch.object(InstalledRuntime,'from_registered_dev_job') as build,patch('cu40_next_comparison.compare_original_trials',return_value={'formal_accepted':False}) as compare:
            obj=build.return_value;obj.runtime._load.return_value=snap;obj._read_current_snapshot.return_value={'snapshot_sha256':digest(snap)}
            args=dict(owner_job=object(),session='fixture',owner_admission=lambda *a:False,owner_control=control)
            self.assertEqual(run_registered_owner_operation([],**args),{'formal_accepted':False});compare.assert_called_once_with(snap,**{k:control[k] for k in ('inventory_reader','original_reader','inventory_authorizer')});obj._project.assert_not_called();obj.main.assert_not_called()
            control['expected_revision']=6
            with self.assertRaisesRegex(Conflict,'STALE_REVISION'):run_registered_owner_operation([],**args)


class RegisteredPatchReceiptTests(unittest.TestCase):
    def test_real_source_binding_and_original_interval(self):
        from hashlib import sha256,sha1
        import base64
        from copy import deepcopy
        from cu40_next_runtime import digest,Observation
        from cu40_next_installed import registered_patch_work_receipt
        owner='https://github.com/G-ACE-inc/server-core/issues/445';base='a'*40;rev='b'*40
        before=b'old\n';after=b'new\n';blob=lambda v:sha1(b'blob '+str(len(v)).encode()+b'\0'+v).hexdigest()
        request='req_'+'1'*24;session='req_'+'2'*24;path='src.py'
        action={'owner_current':owner,'request_id':request,'source_revision':base,'effect':'mutate','verification_route':'native_effect_readback','required_ci':[{}],'work_kind':'IMPLEMENTATION_TOOL','work_paths':[path],'resources':['source:src.py']}
        intent={'id':'next-'+'3'*32,'payload_digest':digest(action),'created_at':'2026-12-14T00:00:00+00:00'}
        binding={'owner_current':owner,'expected_sha':base,'session':session,'repository':'G-ACE-inc/server-core','project_item':'item','candidate_binding_sha256':'c'*64}
        original={'paths':[path],'patch':'work.patch','patch_sha256':'d'*64,'before':{path:sha256(before).hexdigest()},'after':{path:sha256(after).hexdigest()},
                  'clock_id':'linux-boot-'+'e'*64,'started_ns':10,'ended_ns':20,'started_unix_ns':1797206401000000000,'ended_unix_ns':1797206402000000000,
                  'exit_code':0,'kind':'GIT_APPLY','scope':'DEV_JOB_SANDBOX'}
        record={**{k:binding[k] for k in ('session','repository','project_item','candidate_binding_sha256')},'request_id':request,'base_sha':base,'workspace_head':base,'job_exit':0,'work_original':original}
        for k in ('timed_out','output_limit_exceeded','workspace_budget_exceeded','stdout_truncated','stderr_truncated'):record[k]=False
        result=Observation('OBSERVED','https://github.com/G-ACE-inc/server-core/commit/'+rev,rev,'NATIVE_PREMAPPED_MUTATION_AND_CI_READBACK',progress={'base_revision':base,'source_files':{path:blob(after)}})
        def api(p):
            if '/commits/' in p:return {'sha':rev,'parents':[{'sha':base}],'files':[{'filename':path,'status':'modified','sha':blob(after)}]}
            if '/contents/' in p:return {'type':'file','path':path,'sha':blob(before if p.endswith(base) else after)}
            raw=before if p.endswith(blob(before)) else after
            return {'sha':blob(raw),'encoding':'base64','content':base64.b64encode(raw).decode()}
        receipt=registered_patch_work_receipt(action,intent,result,record,binding,api)
        self.assertIsNotNone(receipt);self.assertEqual(receipt['operation_id'],intent['id'])
        self.assertEqual(receipt['receipt_id'],digest(record));self.assertEqual(receipt['after'],original['after'])
        for key,value in [('request_id','req_'+'9'*24),('workspace_head',rev),('session','req_'+'8'*24)]:
            bad={**record,key:value};self.assertIsNone(registered_patch_work_receipt(action,intent,result,bad,binding,api))
        for key,value in [('started_unix_ns',1),('after',{path:'0'*64}),('paths',['different.py'])]:
            bad={**record,'work_original':{**original,key:value}}
            self.assertIsNone(registered_patch_work_receipt(action,intent,result,bad,binding,api))
        self.assertIsNone(registered_patch_work_receipt(action,intent,result,{k:v for k,v in record.items() if k!='work_original'},binding,api))

