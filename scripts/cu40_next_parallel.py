"""Parallel-work evidence for the existing Runtime; no scheduler or extra store.

A packet, claim, candidate and verifier interval are not development execution.
Only the installed receipt reader may attest an actual tool operation. Native
model reasoning is never inferred from that operation.
"""
from copy import deepcopy
from itertools import groupby
import re

WORK_KINDS = {'IMPLEMENTATION_TOOL', 'DEBUG_TOOL', 'TEST_TOOL', 'READ_TOOL'}
HEX = re.compile(r'[0-9a-f]{64}\Z')

def plan_view(snapshot, plan, packets, mechanical, workers, *, mechanical_blocked=None):
    actions = snapshot['goal']['actions']; intents = snapshot['intents']
    observations = snapshot['observations']; completed = set(snapshot['turn'].get('completed_actions', []))
    retired = {n for h in snapshot.get('mapping_history', []) for n in h['retired']}
    pending = snapshot['turn'].get('pending_actions', {})
    reserved = [n for n in pending if intents[n]['state'] in ('AI_REQUIRED','AWAIT_ACCEPTANCE')]
    working = [n for n in reserved if intents[n]['state']=='AI_REQUIRED' and not intents[n].get('mechanical_prepare')]
    selected = list(dict.fromkeys(mechanical[:workers] + working + [p['action'] for p in packets if p['claim_required']][:max(0,5-len(working))]))
    # Keep legacy selection intact; independently project real pending work,
    # ready work, and recently settled observations from the same snapshot.
    recent=sorted((n for n in observations if n not in pending and n not in retired),
                  key=lambda n:observations[n].get('observed_at',''),reverse=True)[:workers]
    mechanical_blocked=mechanical_blocked or {}
    display_names=list(dict.fromkeys(list(pending)+selected+list(mechanical_blocked)+recent))
    progress=[]
    for n in display_names:
        if n not in actions:continue
        a=actions[n];i=intents.get(n,{});o=observations.get(n,{})
        state=i.get('state');host=i.get('host_stage');reason=None
        if state=='FAILED':status='FAILED';reason='EXECUTION_OR_VERIFICATION_FAILED'
        elif n in completed and o.get('kind')=='OBSERVED' and o.get('id')==i.get('id'):status='COMPLETE'
        elif host=='RECEIPT_VERIFIED_OUTPUT_PENDING':status='WAITING';reason='RECEIPT_COLLECTED_ORIGINAL_OUTPUT_PENDING'
        elif state=='AWAIT_ACCEPTANCE' and o.get('kind')!='UNKNOWN':status='WAITING';reason='VERIFICATION_PENDING'
        elif state=='UNKNOWN' or o.get('kind')=='UNKNOWN':status='UNKNOWN';reason='ORIGINAL_RESULT_UNVERIFIED'
        elif host in ('SEND_INTENT_PERSISTED','COMMIT_OBSERVED','RUN_LOCATED','RUN_ACTIVE','RUN_ENDED_RECEIPT_PENDING'):status='WAITING';reason='ORIGINAL_RESULT_PENDING'
        elif state=='IN_FLIGHT':status='WAITING';reason='DISPATCH_STARTED_RESULT_UNVERIFIED'
        elif i.get('preflight_diagnostic') or i.get('host_prepare_diagnostic'):status='BLOCKED';reason='HOST_PREPARATION_UNVERIFIED'
        elif n in mechanical_blocked:status='BLOCKED';reason=mechanical_blocked[n]
        elif n in plan.get('blocked_actions',{}):status='BLOCKED';reason='PLANNER_BLOCKED'
        else:status='NOT_STARTED'
        # Do not copy arbitrary descriptions/diagnostics (which may carry
        # commands or newlines) into the plain-text CHAT view.
        name=re.sub(r'[^A-Za-z0-9_.-]','_',n)[:72]
        glyph,label={'FAILED':('!','失敗'),'COMPLETE':('✓','完了'),'COLLECTED':('✓','回収済み'),'WAITING':('◷','結果待ち'),'UNKNOWN':('!','不明'),'BLOCKED':('!','保留'),'NOT_STARTED':('○','未着手')}[status]
        progress.append({'action':n,'operation_id':i.get('id'),'state':status,'reason':reason,
                         'line':f'{glyph} {name} — {label}'})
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
            'selected_actions': selected, 'reserved_actions': reserved, 'progress':progress, 'progress_lines':[x['line'] for x in progress], 'awaiting_verification_or_readback':[n for n in reserved if n not in working], 'ready_actions':list(plan['ready_actions']), 'lanes':lanes,
            'mechanical_worker_limit':workers,'gpt_reservation_limit':5,
            'remaining_requirements':list(plan['missing_requirements']),
            'actual_independent_gpt_inference':'UNKNOWN',
            'under_three_reason': 'DEPENDENCY_RESOURCE_OR_READY_CAPACITY' if len(selected)<3 else None,
            'instruction':'Explain these mapped lanes before materially changed implementation, dispatch actual admitted operations, then reconcile original IDs and refill; do not infer execution from reservation.'}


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
