"""Parallel-work evidence for the existing Runtime; no scheduler or extra store.

A packet, claim, candidate and verifier interval are not development execution.
Only the installed receipt reader may attest an actual tool operation. Native
model reasoning is never inferred from that operation.
"""
from copy import deepcopy
from itertools import groupby
from datetime import datetime, timezone, timedelta
import re

WORK_KINDS = {'IMPLEMENTATION_TOOL', 'DEBUG_TOOL', 'TEST_TOOL', 'READ_TOOL'}
HEX = re.compile(r'[0-9a-f]{64}\Z')

CHAT_LANE_LIMIT=3
SLOTS='ABC'
LEGACY_SLOTS='ABCDE'
TERMINAL={'COMPLETE','FAILED'}
LABELS={'FAILED':('❌','失敗'),'COMPLETE':('✅','完了'),'COLLECTED':('📥','結果回収済み（評価待ち）'),
        'RUNNING':('🛠️','実行中'),'WAITING':('⏳','結果待ち'),'UNKNOWN':('❓','状態未確認'),
        'BLOCKED':('⏸️','保留'),'NOT_STARTED':('⬜','未着手')}
TASK_NAMES={'T02':'正式起動認可','T06':'状態保存接続','T07':'所有者制御接続','T10':'コマンド自動実行',
            'T11':'実行原本評価','T14':'連続実行','T15':'中断復旧','T16':'並列実行',
            'T17':'実機・CI検証','T19':'実開発接続','T20':'別CHAT復元','T21':'実案件比較',
            'T22':'実行証拠照合','T23':'未達修正','T24':'正式受入評価','T25':'切替・復帰試験',
            'T26':'採用判断','T27':'承認済み切替'}

def _work_name(name,action,intent):
    if intent.get('mechanical_prepare') and not intent.get('prepared_host'):return 'コマンド自動準備'
    # Only safe single-line existing Japanese labels are projected.
    for field in ('label','description'):
        raw=action.get(field)
        if not isinstance(raw,str):continue
        label=re.sub(r'[^\w\s\u3000-\u303f\u3040-\u30ff\u4e00-\u9fff・（）ー]', ' ',raw.splitlines()[0] if raw.splitlines() else '')
        label=' '.join(label.split())[:38]
        if re.search(r'[\u3040-\u30ff\u4e00-\u9fff]',label) and not re.search(r'https?[:/]|<|>|[\x00-\x1f]',raw):return label
    return TASK_NAMES.get(name.split('-')[0],{'IMPLEMENTATION_TOOL':'実装作業','DEBUG_TOOL':'不具合修正','TEST_TOOL':'実装試験','READ_TOOL':'原本確認'}.get(action.get('work_kind'),'原本確認' if action.get('effect')=='observe' else '開発作業'))

def _state(snapshot,name,plan,blocked,live):
    i=snapshot['intents'].get(name,{});o=snapshot['observations'].get(name,{})
    state=i.get('state');host=i.get('host_stage')
    if state=='FAILED' and o.get('kind')=='FAILED' and o.get('id')==i.get('id'):return 'FAILED','EXECUTION_OR_VERIFICATION_FAILED'
    if name in snapshot['turn'].get('completed_actions',[]) and o.get('kind')=='OBSERVED' and o.get('id')==i.get('id'):return 'COMPLETE',None
    if host=='ORIGINAL_OUTPUT_VERIFIED' and re.fullmatch(r'[0-9a-f]{64}',str(i.get('host_progress',{}).get('streams_sha256',''))):return 'COLLECTED','INDIVIDUAL_EVALUATION_PENDING'
    if host=='RECEIPT_VERIFIED_OUTPUT_PENDING':return 'WAITING','RECEIPT_COLLECTED_ORIGINAL_OUTPUT_PENDING'
    if state=='AWAIT_ACCEPTANCE':
        # Candidate submission alone is not an original tool receipt.
        if o.get('kind')=='UNKNOWN':return 'UNKNOWN','ORIGINAL_RESULT_UNVERIFIED'
        return 'WAITING','VERIFICATION_PENDING'
    if state=='UNKNOWN' or o.get('kind')=='UNKNOWN':return 'UNKNOWN','ORIGINAL_RESULT_UNVERIFIED'
    if state=='IN_FLIGHT' and i.get('id') in live:return 'RUNNING',None
    if host in ('SEND_INTENT_PERSISTED','COMMIT_OBSERVED','RUN_LOCATED','RUN_ACTIVE','RUN_ENDED_RECEIPT_PENDING') or state=='IN_FLIGHT':return 'WAITING','ORIGINAL_RESULT_PENDING'
    if i.get('preflight_diagnostic') or i.get('host_prepare_diagnostic'):return 'BLOCKED','HOST_PREPARATION_UNVERIFIED'
    if name in blocked:return 'BLOCKED',blocked[name]
    if name in plan.get('blocked_actions',{}):return 'BLOCKED','PLANNER_BLOCKED'
    return 'NOT_STARTED',None

def update_progress_slots(previous,snapshot):
    """Keep legacy assignments for drain/readback; allocate only A-C."""
    actions=snapshot['goal']['actions'];pending=snapshot['turn'].get('pending_actions',{})
    retired={n for h in snapshot.get('mapping_history',[]) for n in h['retired']}
    old=previous.get('progress_slots',{})
    slots={slot:n for slot,n in old.items() if slot in LEGACY_SLOTS and n in actions and n not in retired and (slot in SLOTS or n in pending)}
    intents=snapshot.get('intents',{})
    observations=snapshot.get('observations',{})
    def held(n):
        return intents.get(n,{}).get('state')=='UNKNOWN' or observations.get(n,{}).get('kind')=='UNKNOWN'
    waiting=[n for n in pending if n not in slots.values() and n not in retired]
    waiting.sort(key=held)
    for slot in SLOTS:
        if slot not in slots and waiting:slots[slot]=waiting.pop(0)
    for slot in SLOTS:
        if not waiting:break
        if slot in slots and slots[slot] not in pending:slots[slot]=waiting.pop(0)
    for slot in SLOTS:
        if not waiting or held(waiting[0]):break
        if slot in slots and held(slots[slot]):slots[slot]=waiting.pop(0)
    # Keep only the latest terminal notification per displayed slot. This is
    # a bounded view of existing observations, not an additional work ledger.
    terminal=dict(previous.get('progress_terminal',{}))
    for slot,name in old.items():
        if slot not in LEGACY_SLOTS or name not in actions:continue
        state,_=_state(snapshot,name,{}, {}, ())
        if state not in TERMINAL:continue
        intent=intents.get(name,{})
        prior=terminal.get(slot,{})
        if (prior.get('action'),prior.get('operation_id'),prior.get('state'))==(name,intent.get('id'),state):continue
        glyph,label=LABELS[state]
        terminal[slot]={'slot':slot,'action':name,'operation_id':intent.get('id'),'state':state,
            'revision':snapshot['revision'],'line':f'{glyph} {slot}：{_work_name(name,actions[name],intent)} — {label}'}
    snapshot['progress_terminal']={slot:terminal[slot] for slot in LEGACY_SLOTS if slot in terminal}
    snapshot['progress_slots']=slots

def plan_view(snapshot, plan, packets, mechanical, workers, *, mechanical_blocked=None,live_dispatches=(),isolated=None):
    actions = snapshot['goal']['actions']; intents = snapshot['intents']
    observations = snapshot['observations']; completed = set(snapshot['turn'].get('completed_actions', []))
    retired = {n for h in snapshot.get('mapping_history', []) for n in h['retired']}
    pending = snapshot['turn'].get('pending_actions', {})
    reserved = [n for n in pending if intents[n]['state'] in ('AI_REQUIRED','AWAIT_ACCEPTANCE') and not intents[n].get('mechanical_prepare')]
    working = [n for n in reserved if intents[n]['state']=='AI_REQUIRED']
    selected = list(dict.fromkeys(working + [p['action'] for p in packets if p['claim_required']] + mechanical[:workers]))[:CHAT_LANE_LIMIT]
    mechanical_blocked=mechanical_blocked or {}
    view={'goal':snapshot['goal'],'turn':snapshot['turn'],'mapping_history':snapshot.get('mapping_history',[]),'intents':intents,'observations':observations,'revision':snapshot['revision']}
    update_progress_slots(snapshot,view)
    slots=view['progress_slots']
    ready=[n for n in dict.fromkeys(selected+list(mechanical_blocked)) if n in actions and n not in retired and n not in slots.values()]
    for slot in SLOTS:
        if slot not in slots and ready:slots[slot]=ready.pop(0)
    for slot in SLOTS:
        if not ready:break
        if slot in slots and _state(snapshot,slots[slot],plan,mechanical_blocked,live_dispatches)[0] in ('UNKNOWN','BLOCKED'):
            slots[slot]=ready.pop(0)
    progress=[];legacy=[];overflow=[]
    displayed=list(slots.items())+[(None,n) for n in pending if n not in slots.values()]
    for slot,n in displayed:
        i=intents.get(n,{})
        status,reason=_state(snapshot,n,plan,mechanical_blocked,live_dispatches)
        glyph,label=LABELS[status];name=_work_name(n,actions[n],i)
        if status in ('BLOCKED','UNKNOWN'):
            label+='（'+{'OWNER_HOST_SOURCE_READER_UNCONNECTED':'原本読取未接続','OWNER_HOST_SOURCE_REFERENCE_UNBOUND':'原本参照未設定','OWNER_HOST_TRANSPORT_UNCONNECTED':'送信回収未接続','MECHANICAL_ROUTE_NOT_ADMITTED':'認可未確認','MECHANICAL_ROUTE_UNCONNECTED':'実行経路未接続','HOST_PREPARATION_UNVERIFIED':'準備未確認','PLANNER_BLOCKED':'依存条件未成立','ORIGINAL_RESULT_UNVERIFIED':'原本未確認'}.get(reason,'条件未確認')+'）'
        row={'slot':slot,'action':n,'operation_id':i.get('id'),'state':status,'reason':reason,
             'mechanical_prepare':bool(i.get('mechanical_prepare') and not i.get('prepared_host')),
             'line':f'{glyph} {slot or "回収"}：{name} — {label}'}
        (overflow if slot is None else legacy if slot not in SLOTS else progress).append(row)
    progress.sort(key=lambda row:row['slot'])
    evaluation=evaluate_progress(snapshot,progress+legacy+overflow,view['progress_terminal'],isolated=isolated,live_dispatches=live_dispatches)
    lanes = []
    for n in selected:
        a = actions[n]; i = intents.get(n, {}); o = observations.get(n, {})
        lanes.append({'action': n, 'operation_id': i.get('id'), 'stage': i.get('state','SELECTED'),
                      'description': a.get('description'), 'requirements': deepcopy(a['requirements']),
                      'dependencies': deepcopy(a['depends_on']), 'resources': deepcopy(a['resources']),
                      'work_paths': deepcopy(a.get('work_paths', [a['source_path']] if a.get('source_path') else [])),
                      'work_kind': a.get('work_kind','UNKNOWN'), 'expected_tests': deepcopy(a.get('expected_tests',[])),
                      'route': a.get('runtime_route') or 'GPT_PACKET', 'verification_route': a.get('verification_route'),
                      'method': deepcopy(a.get('method_choice')), 'next_dependencies': [k for k,v in actions.items() if k not in retired|completed and n in v['depends_on']],
                      'actual_execution': deepcopy(o.get('work_execution')), 'reservation_is_execution': False})
    return {'goal_identity':snapshot['goal_identity'], 'snapshot_revision':snapshot['revision'],
            'selected_actions': selected, 'reserved_actions': reserved, 'mechanical_preparation_actions':[n for n in pending if intents[n].get('mechanical_prepare') and not intents[n].get('prepared_host')], 'progress':progress, 'progress_lines':[x['line'] for x in progress], 'progress_terminal':list(view['progress_terminal'].values()), 'legacy_progress':legacy, 'overflow_progress':overflow, 'external_evaluation':evaluation, 'mechanical_actions':mechanical[:workers], 'awaiting_verification_or_readback':[n for n in reserved if n not in working], 'ready_actions':list(plan['ready_actions']), 'lanes':lanes,
            'mechanical_worker_limit':workers,'gpt_reservation_limit':CHAT_LANE_LIMIT,
            'remaining_requirements':list(plan['missing_requirements']),
            'actual_independent_gpt_inference':'UNKNOWN',
            'under_three_reason': 'DEPENDENCY_RESOURCE_OR_READY_CAPACITY' if len(selected)<3 else None,
            'instruction':'Explain these mapped lanes before materially changed implementation, dispatch actual admitted operations, then reconcile original IDs and refill; do not infer execution from reservation.'}


def _observed_age(value, now):
    if not isinstance(value,str):return None
    try:
        parsed=datetime.fromisoformat(value.replace('Z','+00:00'))
        if parsed.tzinfo is None:return None
        seconds=(now-parsed).total_seconds()
        return seconds if seconds>=0 else None
    except (ValueError,TypeError,OverflowError):return None


def _original_locator(value, isolated):
    if not isinstance(value,str) or isolated is None:return None
    if isolated and re.fullmatch(r'isolated-sha256:[0-9a-f]{64}',value):return value
    if re.fullmatch(r'https://github\.com/[\w.-]+/[\w.-]+/(?:actions/runs/\d+|issues/\d+#issuecomment-\d+)',value):return value
    # A commit, caller assertion, bare issue or missing original cannot
    # certify an intermediate evaluation.
    return None


def _owner_ledger_locator(action,intent,observation,isolated):
    """Consume the existing authenticated owner-local verifier result.

    A hash alone or a result from an isolated store is not owner evidence.
    This is status evidence only, not an independent development receipt.
    """
    value=observation.get('evidence')
    if not isinstance(value,str) or not value.startswith('owner-ledger-sha256:') or isolated is not False:
        return None,None
    from cu40_next_runtime import digest
    from cu40_next_adapters import owner_readback_spec
    spec=owner_readback_spec(action);progress=observation.get('progress')
    if (spec is None or action.get('effect')!='observe' or action.get('host_request')
            or intent.get('prepared_host') or intent.get('payload_digest')!=digest(action)
            or observation.get('kind')!='OBSERVED' or observation.get('id')!=intent.get('id')
            or observation.get('revision')!=action.get('source_revision')
            or observation.get('detail')!='OWNER_LOCAL_ORIGINAL_READBACK'
            or not isinstance(progress,dict)
            or set(progress)!={'kind','facts_sha256','formal_acceptance','record_sha256','operation_id'}
            or progress['kind']!=spec['kind'] or progress['facts_sha256']!=digest(spec['facts'])
            or progress['formal_acceptance'] is not False or progress['operation_id']!=intent.get('id')
            or not HEX.fullmatch(str(progress['record_sha256'])) or value!='owner-ledger-sha256:'+progress['record_sha256']):
        return None,'OWNER_LEDGER_OBSERVATION_BINDING_MISMATCH'
    return value,None


def _host_state_evidence(snapshot,intent,now):
    """Validate the existing registered readback, never a send or commit alone.

    The run observation is not a remote host-process heartbeat. Mutable run
    states older than one display interval are not current liveness evidence.
    """
    from cu40_next_runtime import digest
    progress=intent.get('host_progress');proof=intent.get('host_progress_observation')
    if not isinstance(progress,dict) or not isinstance(proof,dict):return None,None
    stage=progress.get('stage');packet=intent.get('prepared_host',{})
    if (proof.get('goal_identity')!=snapshot['goal_identity']
            or proof.get('operation_id')!=intent.get('id')
            or proof.get('action_digest')!=intent.get('payload_digest')
            or proof.get('progress_digest')!=digest(progress)
            or not isinstance(packet,dict) or progress.get('request_id')!=packet.get('request_id')
            or not re.fullmatch(r'req_[0-9a-f]{24}',str(progress.get('request_id','')))
            or stage!=intent.get('host_stage')):
        return None,'HOST_OBSERVATION_BINDING_MISMATCH'
    if stage not in ('RUN_LOCATED','RUN_ACTIVE','RUN_ENDED_RECEIPT_PENDING','RECEIPT_VERIFIED_OUTPUT_PENDING','ORIGINAL_OUTPUT_VERIFIED'):
        return None,None
    run=progress.get('run_id');age=_observed_age(proof.get('observed_at'),now)
    if type(run) is not int or run<=0 or age is None:return None,'HOST_OBSERVATION_RUN_OR_TIME_INVALID'
    if stage=='ORIGINAL_OUTPUT_VERIFIED' and not HEX.fullmatch(str(progress.get('streams_sha256',''))):
        return None,'HOST_ORIGINAL_DIGEST_MISMATCH'
    return {'stage':stage,'observed_at':proof['observed_at'],'age_seconds':age,
            'locator':f'https://github.com/G-ACE-inc/server-core/actions/runs/{run}',
            'request_id':progress['request_id'],
            'stale':stage in ('RUN_LOCATED','RUN_ACTIVE') and age>60},None


def evaluate_progress(snapshot, rows, terminal, *, isolated, live_dispatches=(), now=None):
    """Evaluate current identity and independently recorded execution separately.

    A local worker flag or persisted send stage is not a remote live receipt.
    Existing independently verified terminal receipts are usable only in their
    own scope; the display cursor is deliberately not an evidence input.
    """
    actions=snapshot['goal']['actions'];intents=snapshot['intents']
    observations=snapshot['observations'];pending=snapshot['turn'].get('pending_actions',{})
    completed=set(snapshot['turn'].get('completed_actions',[]))
    now=now or datetime.now(timezone.utc)
    metrics=measured_work(snapshot)
    duplicates=set(metrics['reused_receipt_ids'])
    def receipt(name):
        o=observations.get(name,{})
        if isolated is None or o.get('kind')!='OBSERVED':return None
        i=intents.get(name,{})
        if o.get('id')!=i.get('id'):return None
        r=validate_receipt(o.get('work_execution'),actions.get(name,{}),i,isolated=isolated)
        return r if r and r['receipt_id'] not in duplicates else None
    evaluated=[];current_receipts={}
    # Retain terminal notifications after a slot is refilled. They are checked
    # against their own operation, never the replacement's identity.
    terminal_rows=[row for row in terminal.values() if not any(x.get('operation_id')==row.get('operation_id') and x['action']==row['action'] for x in rows)]
    for row in rows+terminal_rows:
        n=row['action'];i=intents.get(n,{});o=observations.get(n,{})
        ident=row.get('operation_id');state=row['state'];r=receipt(n)
        historical=row in terminal_rows and ident!=i.get('id')
        mismatch=not historical and (ident!=i.get('id') or (n in pending and pending[n]!=ident)
                  or (state=='COMPLETE' and (n not in completed or o.get('kind')!='OBSERVED' or o.get('id')!=ident))
                  or (state=='FAILED' and (o.get('kind')!='FAILED' or o.get('id')!=ident)))
        observed_at=o.get('observed_at');age=_observed_age(observed_at,now)
        host,host_error=_host_state_evidence(snapshot,i,now) if state in ('WAITING','COLLECTED') else (None,None)
        original_locator=_original_locator(o.get('evidence'),isolated)
        ledger_locator,ledger_error=_owner_ledger_locator(actions.get(n,{}),i,o,isolated) if state=='COMPLETE' else (None,None)
        kind=None;locator=None;execution='UNKNOWN';dispatch='UNKNOWN'
        local_worker=state=='RUNNING' and ident in live_dispatches
        if historical:verdict,reason='UNKNOWN','HISTORICAL_OPERATION_NO_CURRENT_RECEIPT';r=None
        elif mismatch:verdict,reason='MISMATCH','SNAPSHOT_OPERATION_OR_RESULT_CONTRADICTION'
        elif ledger_error:verdict,reason='MISMATCH',ledger_error
        elif state=='COMPLETE' and r and age is not None:
            verdict,reason='VERIFIED','INDEPENDENT_TERMINAL_TOOL_RECEIPT'
            kind='TOOL_RECEIPT';locator='sha256:'+r['receipt_id']
            execution=dispatch='VERIFIED';current_receipts[n]=r
        elif state=='COMPLETE' and ledger_locator and age is not None:
            verdict,reason='VERIFIED','REGISTERED_OWNER_ORIGINAL_READBACK'
            kind='OWNER_LOCAL_ORIGINAL';locator=ledger_locator
        elif state=='COMPLETE' and original_locator and age is not None and isinstance(o.get('revision'),str) and o['revision']:
            # This is the trusted Runtime's already recorded result evaluation,
            # not independent work timing or proof of native inference.
            verdict,reason='VERIFIED','RECORDED_ORIGINAL_RESULT_EVALUATION'
            kind='ORIGINAL_RESULT';locator=original_locator
        elif state=='FAILED' and o.get('failure_binding') and age is not None:
            from cu40_next_runtime import Observation,checked_observation
            original=Observation('FAILED',o.get('evidence'),o.get('revision'),o.get('detail'),failure_binding=o['failure_binding'])
            valid=checked_observation(actions[n],i,original).kind=='FAILED'
            if valid and original_locator:
                verdict,reason='VERIFIED','INDEPENDENT_FAILURE_OBSERVATION'
                kind='VERIFIED_FAILURE';locator=original_locator
                # A failed CI, input rejection or verification is not by
                # itself a receipt of independent development execution.
            elif not valid:verdict,reason='MISMATCH','FAILURE_BINDING_MISMATCH'
            else:verdict,reason='UNKNOWN','FAILURE_ORIGINAL_LOCATOR_UNVERIFIED'
        elif host_error:
            verdict,reason='MISMATCH',host_error
        elif host and state in ('WAITING','COLLECTED'):
            observed_at=host['observed_at'];age=host['age_seconds']
            kind='REGISTERED_HOST_RUN_READBACK';locator=host['locator']
            dispatch='VERIFIED_RUN_OBSERVED'
            if host['stale']:verdict,reason='UNKNOWN','HOST_RUN_OBSERVATION_STALE'
            elif state=='COLLECTED' and host['stage']!='ORIGINAL_OUTPUT_VERIFIED':
                verdict,reason='MISMATCH','HOST_COLLECTION_STAGE_MISMATCH'
            else:verdict,reason='VERIFIED','HOST_STATE_AT_OBSERVATION_TIME'
        else:verdict,reason='UNKNOWN','NO_INDEPENDENT_CURRENT_STATE_RECEIPT'
        if locator and not (re.fullmatch(r'(?:isolated-|owner-ledger-)?sha256:[0-9a-f]{64}',str(locator)) or re.fullmatch(r'https://github\.com/[\w.-]+/[\w.-]+/(?:actions/runs/\d+|issues/\d+(?:#issuecomment-\d+)?)',str(locator))):
            locator=None
        evaluated.append({'slot':row.get('slot'),'action':n,'operation_id':ident,
            'goal_identity':snapshot['goal_identity'],'snapshot_revision':snapshot['revision'],
            'state':state,'verdict':verdict,'reason':reason,'observed_at':observed_at if not historical else None,
            'evidence_kind':kind,'locator':locator,'execution_verdict':execution,'dispatch_verdict':dispatch,
            'local_worker_observed':local_worker,'remote_host_liveness':'UNKNOWN',
            'terminal_notification':row in terminal_rows,
            'receipt_id':r['receipt_id'] if r else None,'scope':r['scope'] if r else None,
            'evaluation_scope':('ISOLATED' if isolated else 'ADMITTED') if isolated is not None else 'UNKNOWN',
            'line':row['line']+' ｜ 状態照合 '+verdict+' ／ 実働 '+execution
                +' ｜ Rev'+str(snapshot['revision'])+' ｜ 理由 '+reason
                +' ｜ 観測 '+(observed_at if not historical and _observed_age(observed_at,now) is not None else 'UNKNOWN')
                +' ｜ 原本 '+(locator or 'UNKNOWN')})
    # Only exact displayed operations count; distinguish implementation/debug,
    # tests, and read-only. A machine worker is not an independent CHAT bundle.
    scope='ISOLATED_TOOL' if isolated else 'ADMITTED_TOOL'
    def overlap_for(kinds):
        scoped={**snapshot,'observations':{n:observations[n] for n,r in current_receipts.items() if r['kind'] in kinds}}
        m=measured_work(scoped)['all_kinds_by_scope'][scope]
        verdict='MISMATCH' if m['conflicting_overlap_seconds'] else ('VERIFIED' if m['overlap_seconds'] else 'UNKNOWN')
        return {'verdict':verdict,'scope':scope if isolated is not None else None,'metrics':m,'live_coverage':'UNKNOWN'}
    implementation=overlap_for(('IMPLEMENTATION_TOOL','DEBUG_TOOL'))
    development=overlap_for(('IMPLEMENTATION_TOOL','DEBUG_TOOL','TEST_TOOL'))
    refill=[]
    by_id={(r['action'],r['operation_id']):r for r in evaluated if not r['terminal_notification']}
    for row in rows:
        previous=terminal.get(row.get('slot'),{})
        n=row['action'];old=previous.get('action')
        if not old or old==n:continue
        a=receipt(old);b=receipt(n);ev=by_id.get((n,row.get('operation_id')),{})
        gap=None
        if (a and b and previous.get('operation_id')==a['operation_id']
                and row.get('operation_id')==b['operation_id'] and a['clock_id']==b['clock_id']
                and a['scope']==b['scope'] and b['kind'] in ('IMPLEMENTATION_TOOL','DEBUG_TOOL','TEST_TOOL')):
            gap=b['started_ns']-a['ended_ns']
        refill.append({'slot':row['slot'],'previous_operation_id':previous.get('operation_id'),
            'operation_id':row.get('operation_id'),'verdict':'VERIFIED' if gap is not None and gap>=0 else ('MISMATCH' if gap is not None else 'UNKNOWN'),
            'dispatch_verdict':ev.get('dispatch_verdict','UNKNOWN'),
            'gap_ns':gap,'immediacy_verdict':'UNKNOWN'})
    refill_verdict='VERIFIED' if refill and all(x['verdict']=='VERIFIED' for x in refill) else ('MISMATCH' if any(x['verdict']=='MISMATCH' for x in refill) else 'UNKNOWN')
    summary_line=('全体 ｜ 実装重複 '+implementation['verdict']+' ／ 開発重複 '+development['verdict']
                  +' ／ 補充 '+refill_verdict+' ／ 即時性 UNKNOWN ／ CHAT実働上限 UNKNOWN'
                  +' ／ 評価範囲 '+('ISOLATED' if isolated else 'ADMITTED' if isolated is not None else 'UNKNOWN'))
    return {'rows':evaluated,'implementation_overlap':implementation,'development_overlap':development,
            'summary_line':summary_line,
            'chat_bundle_limit_verdict':'UNKNOWN','refill':refill,
            'refill_verdict':refill_verdict,
            'native_inference':'UNKNOWN','chat_delivery':'UNKNOWN','basis':'registered original observations and independent tool receipts; no commit or cursor evidence'}


def validate_receipt(receipt, action, intent, *, isolated):
    """Validate identity and interval; authenticity is the installed reader's job.

    The reader must independently resolve actual tool source/output, not merely
    echo a candidate. Unknown and old snapshots are supported without guessing.
    """
    if not isinstance(receipt,dict): return None
    fields={'operation_id','action_digest','kind','clock_id','started_ns','ended_ns','receipt_id','resources','before','after','scope','exit_code'}
    if set(receipt)!=fields or receipt['operation_id']!=intent.get('id') or receipt['action_digest']!=intent.get('payload_digest'): return None
    if receipt['kind'] not in WORK_KINDS or receipt['kind']!=action.get('work_kind'): return None
    if receipt['scope']!=('ISOLATED_TOOL' if isolated else 'ADMITTED_TOOL'): return None
    if not isinstance(receipt['clock_id'],str) or not receipt['clock_id'] or len(receipt['clock_id'])>128: return None
    if not isinstance(receipt['receipt_id'],str) or not HEX.fullmatch(receipt['receipt_id']): return None
    if any(type(receipt[k]) is not int for k in ('started_ns','ended_ns','exit_code')) or not 0<=receipt['started_ns']<receipt['ended_ns'] or receipt['exit_code']!=0: return None
    if not action.get('resources') or receipt['resources']!=action['resources']: return None
    for field in ('before','after'):
        v=receipt[field]
        if not isinstance(v,dict) or any(not isinstance(k,str) or not isinstance(h,str) or not HEX.fullmatch(h) for k,h in v.items()): return None
    paths=action.get('work_paths',[])
    if receipt['kind'] in ('IMPLEMENTATION_TOOL','DEBUG_TOOL'):
        if not paths or set(receipt['after'])!=set(paths) or set(receipt['before'])-set(paths) or receipt['before']==receipt['after']: return None
    return deepcopy(receipt)


def measured_work(snapshot):
    """Only independently verified, completed actual tool receipts count.
    Clock domains are never mixed. Concurrent conflicting resources or reused
    receipts are excluded rather than counting spurious overlap.
    """
    rows=[]; seen=set(); duplicate=set(); rejected=[]
    for name,o in snapshot.get('observations',{}).items():
        if o.get('kind')!='OBSERVED': continue
        r=o.get('work_execution')
        if not r: continue
        if not isinstance(r,dict):rejected.append(name);continue
        a=snapshot.get('goal',{}).get('actions',{}).get(name,{})
        i=snapshot.get('intents',{}).get(name,{})
        verified=validate_receipt(r,a,i,isolated=r.get('scope')=='ISOLATED_TOOL')
        if not verified or o.get('id')!=verified['operation_id']:
            rejected.append(name);continue
        if verified['receipt_id'] in seen: duplicate.add(verified['receipt_id'])
        seen.add(verified['receipt_id']);rows.append((name,verified))
    rows=[(n,r) for n,r in rows if r['receipt_id'] not in duplicate]
    def summarize(group):
        overlap=0; mixed=0; peak=0; conflicts=0
        for clock,scope in {(r['clock_id'],r['scope']) for r in group}:
            events=[]
            for r in group:
                if r['clock_id']==clock and r['scope']==scope:
                    events.extend([(r['started_ns'],1,r['receipt_id'],r),(r['ended_ns'],-1,r['receipt_id'],r)])
            active={}; previous=None
            for timestamp,at in groupby(sorted(events,key=lambda e:(e[0],e[1])),key=lambda e:e[0]):
                if previous is not None and timestamp>previous and active:
                    resources=set(); shared=False
                    for receipt in active.values():
                        values=set(receipt['resources'])
                        if resources&values: shared=True
                        resources.update(values)
                    if shared: conflicts+=timestamp-previous
                    else:
                        peak=max(peak,len(active))
                        if len(active)>1: overlap+=timestamp-previous
                        if len({r['kind'] for r in active.values()})>1: mixed+=timestamp-previous
                for _,sign,ident,receipt in at:
                    if sign==1: active[ident]=receipt
                    else: active.pop(ident,None)
                previous=timestamp
        return {'observed_count':len(group), 'max_simultaneous':peak if group else None,
                'overlap_seconds':overlap/1e9 if group else None,
                'mixed_kind_overlap_seconds':mixed/1e9 if group else None,
                'conflicting_overlap_seconds':conflicts/1e9 if group else None}
    receipts=[r for _,r in rows]
    # Keep historical per-kind metrics, but use the all-kind view for an
    # independent development claim. A conflict across kinds invalidates
    # that interval in the all-kind view even when a per-kind view is clean.
    result={kind:{k:v for k,v in summarize([r for r in receipts if r['kind']==kind]).items()
                  if k!='mixed_kind_overlap_seconds'} for kind in WORK_KINDS}
    combined={scope:summarize([r for r in receipts if r['scope']==scope])
              for scope in ('ISOLATED_TOOL','ADMITTED_TOOL')}
    missing=[n for n,a in snapshot.get('goal',{}).get('actions',{}).items() if a.get('work_kind') in WORK_KINDS and snapshot.get('observations',{}).get(n,{}).get('kind')=='OBSERVED' and n not in {x for x,_ in rows}]
    return {'by_kind':result,'all_kinds_by_scope':combined,'unverified_execution_actions':missing,'invalid_actions':rejected,'reused_receipt_ids':sorted(duplicate),
            'scope_counts':{scope:sum(r['scope']==scope for _,r in rows) for scope in ('ISOLATED_TOOL','ADMITTED_TOOL')},
            'basis':'independently read tool receipts, same clock and disjoint resources; not GPT inference or product acceptance'}


def render_chat_progress(native, *, goal_identity, snapshot_revision, archived=False):
    """Render the verified packet as plain text, never infer live execution."""
    def stamp(value):
        try:
            t = datetime.fromisoformat(value.replace('Z', '+00:00'))
            if t.tzinfo is not None:
                return t.astimezone(timezone(timedelta(hours=9))).strftime('%m/%d %H:%M:%S JST')
        except (AttributeError, TypeError, ValueError, OverflowError):
            pass
        return '未確認'

    valid = (isinstance(native, dict) and isinstance(goal_identity, str) and bool(goal_identity)
             and type(snapshot_revision) is int and snapshot_revision >= 0
             and native.get('goal_identity') == goal_identity
             and native.get('snapshot_revision') == snapshot_revision)
    evaluation = native.get('external_evaluation') if valid else None
    raw = evaluation.get('rows') if isinstance(evaluation, dict) else None
    valid_rows = isinstance(raw, list) and all(isinstance(r, dict) and
        r.get('goal_identity') == goal_identity and r.get('snapshot_revision') == snapshot_revision
        and r.get('slot') in (None, 'A', 'B', 'C', 'D', 'E')
        and isinstance(r.get('action'), str) and isinstance(r.get('state'), str)
        and r['state'] in LABELS and type(r.get('terminal_notification')) is bool
        and r.get('verdict') in ('VERIFIED', 'UNKNOWN', 'MISMATCH')
        and r.get('evaluation_scope') in ('ISOLATED', 'ADMITTED', 'UNKNOWN')
        and (r.get('operation_id') is None or isinstance(r['operation_id'], str)) for r in raw)
    rows = raw if valid_rows else []
    starts = native.get('dispatch_start_events', []) if valid else []
    starts = starts if isinstance(starts, list) else []
    scope = {r.get('evaluation_scope') for r in rows}
    scope_label = '隔離' if scope == {'ISOLATED'} else '正式認可範囲' if scope == {'ADMITTED'} else '未確認'

    def name(r):
        glyph = LABELS[r['state']][0]
        prefix = f"{glyph} {r['slot'] or '回収'}："
        line = r.get('line')
        if isinstance(line, str) and line.startswith(prefix) and ' — ' in line:
            value = line[len(prefix):].split(' — ', 1)[0].strip()
            if 0 < len(value) <= 80 and not re.search(r'[\x00-\x1f\x7f<>{}]|https?://', value):
                return value
        return '作業名未確認'

    def verified(r):
        locator = r.get('locator')
        return (r.get('verdict') == 'VERIFIED' and bool(r.get('operation_id'))
                and r.get('evaluation_scope') in ('ISOLATED', 'ADMITTED')
                and isinstance(locator, str) and bool(re.fullmatch(
                    r'(?:isolated-|owner-ledger-)?sha256:[0-9a-f]{64}|https://github\.com/[\w.-]+/[\w.-]+/(?:actions/runs/\d+|issues/\d+(?:#issuecomment-\d+)?)', locator))
                and stamp(r.get('observed_at')) != '未確認')

    def state_text(r, previous=False):
        original = r['state']
        state = original
        note = ''
        if original in ('COMPLETE', 'FAILED', 'RUNNING', 'WAITING', 'COLLECTED'):
            if not verified(r) or (archived and original in ('RUNNING', 'WAITING', 'COLLECTED')):
                state, note = 'UNKNOWN', '・原本又は現在の稼働未確認'
            elif original == 'RUNNING' and r.get('dispatch_verdict') != 'VERIFIED':
                state, note = 'UNKNOWN', '・実投入未確認'
        if state in ('COMPLETE', 'FAILED') and verified(r):
            note = '・独立評価済み'
        if original == 'NOT_STARTED':
            note = '・実投入未確認'
        if original == 'BLOCKED':
            note = '・既存計画の保留'
        if r.get('verdict') == 'MISMATCH':
            state, note = 'UNKNOWN', '・照合不一致'
        glyph, label = LABELS[state]
        timing = '実働照合済み' if verified(r) and r.get('execution_verdict') == 'VERIFIED' else '実働未確認'
        prefix = f"前作業：{name(r)} — " if previous else ''
        return f"{glyph} {prefix}{label}（{timing}{note}／観測 {stamp(r.get('observed_at'))}）"

    rev = str(snapshot_revision) if valid else '未確認'
    lines = [f"並列作業状況｜Rev{rev}｜{scope_label}" + ('｜保存原本（現在の稼働ではない）' if archived else '')]
    for slot in 'ABC':
        current = [r for r in rows if r['slot'] == slot and not r['terminal_notification']]
        terminal = [r for r in rows if r['slot'] == slot and r['terminal_notification']]
        if len(current) != 1:
            lines.append(f'{slot}：作業枠')
            if len(terminal) == 1:
                lines.append('　├ ' + state_text(terminal[0], previous=True))
            lines.append('　└ ❓ 状態未確認（割当又は表示原本未確定）')
            continue
        r = current[0]
        lines.append(f'{slot}：{name(r)}')
        if len(terminal) == 1 and (terminal[0]['action'], terminal[0].get('operation_id')) != (r['action'], r.get('operation_id')):
            lines.append('　├ ' + state_text(terminal[0], previous=True))
        matching = [e for e in starts if isinstance(e, dict) and e.get('slot') == slot
                    and e.get('action') == r['action'] and e.get('operation_id') == r.get('operation_id')
                    and bool(r.get('operation_id')) and e.get('locator') == r.get('locator')
                    and e.get('event') in ('DISPATCH_STARTED', 'REFILL_STARTED')]
        if (not archived and len(matching) == 1 and verified(r) and not r['terminal_notification']
                and r['state'] in ('WAITING', 'COLLECTED') and r.get('dispatch_verdict') == 'VERIFIED_RUN_OBSERVED'
                and (matching[0]['event'] != 'REFILL_STARTED' or (len(terminal) == 1
                    and terminal[0]['state'] in ('COMPLETE', 'FAILED') and verified(terminal[0])
                    and terminal[0].get('operation_id') != r.get('operation_id')))):
            lines.append('　├ ▶️ ' + ('次作業開始' if matching[0]['event'] == 'REFILL_STARTED' else '開始') + '（実投入確認）')
        lines.append('　└ ' + state_text(r))
    if valid_rows:
        extra = sum(r['slot'] not in ('A', 'B', 'C') and not r['terminal_notification'] for r in rows)
        lines.append(f'回収枠外：{extra}件（元の作業・原本は既存packetに保持）')
    else:
        lines.append('回収枠外：未確認')
    def overlap(key):
        info = evaluation.get(key) if valid_rows else None
        v = info.get('verdict') if isinstance(info, dict) else None
        return '照合済み' if v == 'VERIFIED' else '照合不一致' if v == 'MISMATCH' else '未確認'
    lines.append('実装並列：'+overlap('implementation_overlap')+'／開発並列：'+overlap('development_overlap')+'（現在の同時稼働とは別）')
    return '\n'.join(lines)
