"""Shared CLI dispatch for isolated tests and an owner-installed Runtime.
The standalone entry remains isolated until an actual admitted deployment exists.
"""
import argparse
from contextlib import contextmanager, ExitStack
import tempfile
from copy import deepcopy
import hashlib
import json
import re
import sys
from pathlib import Path
# Both existing Linux entry forms use the same top-level candidate modules.
# The installed Python composition is still supplied only by its owner.
if __name__ == '__main__' and __package__ == 'scripts':
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from cu40_next_runtime import Runtime, Conflict, prepared_host_action
from cu40_next_isolated_store import IsolatedStore
from cu40_next_adapters import isolated_source_routes, isolated_verifiers, isolated_acceptance_verifiers, observation_routes, load_pinned_adopted_components, live_read_only_routes, verify_adopted_manifest_authority


def strict_json(path, *, stream=None):
    def pairs(items):
        data={}
        for k,v in items:
            if k in data: raise ValueError('DUPLICATE_JSON_KEY')
            data[k]=v
        return data
    def reject(_): raise ValueError('NONFINITE_JSON_VALUE')
    raw=stream.read() if stream is not None else Path(path).read_text(encoding='utf-8')
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=reject)


def load_bootstrap_spec(path):
    """Resolve exact archive sidecars when the original CHAT path is absent.

    The existing restore still verifies every digest before writing. Never
    search other directories or substitute an existing mismatching archive.
    """
    locator=Path(path).resolve(strict=True)
    spec=strict_json(locator)
    for role in ('candidate','continuation'):
        original=Path(spec[role])
        if not original.is_absolute():
            original=locator.parent/original
        if not original.is_file():
            sidecar=locator.parent/original.name
            if sidecar.is_file():original=sidecar
        spec[role]=str(original)
    return spec


def _evaluation_rows(plan):
    return (plan.get('external_evaluation') or {}).get('rows',[])


def _evaluation_fingerprints(plan):
    def digest_row(value):
        return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
    fingerprints={}
    for row in _evaluation_rows(plan):
        # Revision is display context, not a new completion. A completed row
        # moving to terminal history on refill is the same observed event.
        comparable={k:v for k,v in row.items() if k not in ('snapshot_revision','terminal_notification')}
        revision=row.get('snapshot_revision');line=comparable.get('line')
        if isinstance(line,str) and type(revision) is int:
            comparable['line']=line.replace(' ｜ Rev'+str(revision)+' ｜ 理由 ',' ｜ 理由 ',1)
        fingerprints[digest_row([row.get('slot'),row['action'],row.get('operation_id')])]=digest_row(comparable)
    return fingerprints


def evaluated_progress_updates(result,previous=None):
    plan=result.get('parallel_plan',{})
    prior=(previous or {}).get('parallel_plan',{})
    old=prior.get('evaluation_fingerprints',_evaluation_fingerprints(prior)) if previous and previous.get('goal_identity')==result.get('goal_identity') else {}
    changes=[]
    for row in _evaluation_rows(plan):
        fingerprint=_evaluation_fingerprints({'external_evaluation':{'rows':[row]}})
        key,value=next(iter(fingerprint.items()))
        if old.get(key)!=value:changes.append(row)
    # A caller must consume the terminal event before displaying the new
    # assignment for its slot. Preserve order inside each group.
    return sorted(changes,key=lambda row:row.get('state') not in ('COMPLETE','FAILED','COLLECTED'))


def _dispatch_key(row):
    return hashlib.sha256(json.dumps([row.get('slot'),row.get('action'),row.get('operation_id')],
        ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def dispatch_start_events(result, previous=None):
    """Display-only start notifications from independently observed dispatch.

    A reservation, claim, local worker flag or submitted candidate is not a
    start. A terminal receipt first seen after reconnect is not a live start.
    Retain a bounded display cursor, never use it for authority or execution.
    """
    plan=result.get('parallel_plan',{})
    same=previous is not None and previous.get('goal_identity')==result.get('goal_identity')
    prior=(previous or {}).get('parallel_plan',{}) if same else {}
    old=set(prior.get('dispatch_starts',[]))
    rows=plan.get('progress',[])
    current={_dispatch_key(r):r for r in rows if r.get('operation_id')}
    terminal={r.get('slot'):r for r in _evaluation_rows(plan)
        if r.get('terminal_notification') and r.get('verdict')=='VERIFIED'
        and r.get('state') in ('COMPLETE','FAILED')}
    starts=old & set(current)
    events=[]
    for row in _evaluation_rows(plan):
        key=_dispatch_key(row)
        plain=current.get(key)
        if (plain is None or row.get('terminal_notification') or row.get('verdict')!='VERIFIED'
                or row.get('dispatch_verdict')!='VERIFIED_RUN_OBSERVED'
                or row.get('state') not in ('WAITING','COLLECTED') or not row.get('locator')):
            continue
        if key not in starts:
            predecessor=terminal.get(row.get('slot'))
            refill=bool(predecessor and predecessor.get('operation_id')!=row.get('operation_id'))
            label='次作業開始' if refill else '開始'
            name=plain['line'].split(' ',1)[-1].rsplit(' — ',1)[0]
            events.append({'slot':row['slot'],'action':row['action'],'operation_id':row['operation_id'],
                'event':'REFILL_STARTED' if refill else 'DISPATCH_STARTED',
                'locator':row['locator'],'line':f'▶️ {name} — {label}（実投入確認）'})
        starts.add(key)
    return events,sorted(starts)


def progress_cursor(result, previous=None):
    """Bounded display-only cursor; the existing snapshot remains authoritative."""
    plan=result.get('parallel_plan',{})
    def rows(key):
        return [{k:row[k] for k in ('slot','action','operation_id','state','line') if k in row}
                for row in plan.get(key,[])][:5]
    fingerprints=_evaluation_fingerprints(plan)
    _,starts=dispatch_start_events(result,previous)
    return {'goal_identity':result['goal_identity'],'snapshot_revision':result['snapshot_revision'],
            'progress':rows('progress'),'progress_terminal':rows('progress_terminal'),
            'evaluation_fingerprints':fingerprints if len(fingerprints)<=64 else {},
            'dispatch_starts':starts}

def previous_progress_cursor(raw,snapshot):
    """Use only for comparing display lines after a disconnected CLI response."""
    if not isinstance(raw,str) or len(raw.encode())>16384:return None
    try:cursor=json.loads(raw)
    except (ValueError,TypeError):return None
    required={'goal_identity','snapshot_revision','progress','progress_terminal'}
    if (not isinstance(cursor,dict) or not required<=set(cursor) or set(cursor)-required-{'evaluation_fingerprints','dispatch_starts'}
            or cursor['goal_identity']!=snapshot.get('goal_identity')
            or type(cursor['snapshot_revision']) is not int
            or not 0<=cursor['snapshot_revision']<=snapshot.get('revision',-1)):return None
    for key in ('progress','progress_terminal'):
        rows=cursor[key]
        if not isinstance(rows,list) or len(rows)>5:return None
        slots=set()
        for row in rows:
            if (not isinstance(row,dict) or set(row)!={'slot','action','operation_id','state','line'}
                    or row['slot'] not in ('A','B','C','D','E') or row['slot'] in slots
                    or any(not isinstance(row[k],str) or not row[k] or len(row[k])>1024 for k in ('action','state','line'))
                    or row['operation_id'] is not None and (not isinstance(row['operation_id'],str) or len(row['operation_id'])>128)):
                return None
            slots.add(row['slot'])
    fingerprints=cursor.get('evaluation_fingerprints',{})
    if not isinstance(fingerprints,dict) or len(fingerprints)>64 or any(not re.fullmatch(r'[0-9a-f]{64}',str(k)) or not isinstance(v,str) or not re.fullmatch(r'[0-9a-f]{64}',v) for k,v in fingerprints.items()):return None
    starts=cursor.get('dispatch_starts',[])
    if not isinstance(starts,list) or len(starts)>5 or any(not isinstance(k,str) or not re.fullmatch(r'[a-f0-9]{64}',k) for k in starts):return None
    return {'goal_identity':cursor['goal_identity'],'parallel_plan':{**{k:cursor[k] for k in ('progress','progress_terminal')},'evaluation_fingerprints':fingerprints,'dispatch_starts':starts}}

def progress_updates(result,previous=None):
    """Project changed plain rows without claiming new execution evidence."""
    plan=result.get('parallel_plan',{})
    current=plan.get('progress',[])
    prior=(previous or {}).get('parallel_plan',{})
    same=previous is not None and previous.get('goal_identity')==result.get('goal_identity')
    old={row['slot']:row for row in prior.get('progress',[])} if same else {}
    seen={(row['slot'],row['action'],row.get('operation_id'),row['state']) for row in prior.get('progress_terminal',[])} if same else set()
    changes=[]
    for row in sorted(plan.get('progress_terminal',[]),key=lambda row:(row['revision'],row['slot'])):
        key=(row['slot'],row['action'],row.get('operation_id'),row['state'])
        if key not in seen:
            changes.append(row)
    for row in current:
        prior_row=old.get(row['slot'],{})
        if any(prior_row.get(k)!=row.get(k) for k in ('action','operation_id','state','line')):
            if not any(all(e.get(k)==row.get(k) for k in ('slot','action','operation_id','state')) for e in changes):
                changes.append(row)
    return changes

def projection_limited_status(status,independent,blocked,independent_mechanical=()):
    """Keep the actual review/evidence but do not request an inadmissible replan."""
    safe={**status,'next_packet':independent,'dependency_projection_pending':blocked,
          'verified_complete':False}
    if status.get('phase')=='ACTIVE':
        if status.get('continuation_review') is not None:
            safe['projection_deferred_review']=deepcopy(status['continuation_review'])
            safe['continuation_review']=None
        if independent:
            safe['disposition']='AI_REQUIRED'
        elif independent_mechanical:
            safe['disposition']='READY'
        elif safe.get('disposition') in ('AI_REQUIRED','READY','CONTINUATION_REVIEW_REQUIRED'):
            safe['disposition']='WAIT_OR_RECONCILE'
        if isinstance(status.get('parallel_plan'),dict):
            plan=status['parallel_plan']
            safe['parallel_plan']={**plan,'mechanical_actions':list(independent_mechanical),
                'projection_deferred_mechanical':[n for n in plan.get('mechanical_actions',[]) if n not in independent_mechanical]}
    safe['execution_contract']={**status.get('execution_contract',{}),
        'next_operation':'resume_existing_to_verify_dependency_current'}
    return safe


def native_work_view(result,previous=None,*,reconnect=False):
    """Return the next actual GPT operation using the existing CLI contract.

    This is a view of the same revision, not a second queue or tool launcher.
    Freecode and normal CHAT can use it without deriving candidate identity
    or mistaking AI_REQUIRED for a completed effect.
    """
    if not isinstance(result,dict):return result
    # Manual preparation returns the durable packet and a nested status. Keep
    # both; a prepared packet is never evidence of an authorized or sent effect.
    if result.get('schema_version')!='cu40-next.status.v1':
        status=result.get('status');prepared=result.get('prepared_host')
        if isinstance(status,dict) and status.get('schema_version')=='cu40-next.status.v1':
            projected={**result,'status':native_work_view(status,previous,reconnect=reconnect)}
            if not isinstance(prepared,dict):return projected
            return {**projected,'prepared_host_instruction':{
                'request_id':prepared['request_id'],'path':prepared['path'],'request_sha256':prepared['request_sha256'],
                'dispatch_authorized':False,'next_step':'READ_EXISTING_REQUEST_OR_OWNER_ADMITTED_CREATE_ONLY',
                'instruction':'Use exact saved packet through the existing authorized connector. Read back the unique request path first. If it exists, recover the same commit and run; if absent, create only with actual admission. Unknown outcome is not permission to resend.'}}
        return result
    rev=result['snapshot_revision'];work=[]
    if result['phase']=='ACTIVE':
        for p in result.get('next_packet',[]):
            action=p['action'];mapping=p['mapping'];claimed=not p['claim_required'] and bool(p['operation_id'])
            entry={'action':action,'operation_id':p['operation_id'],'description':mapping.get('description'),
                   'resources':p['resources'],'work_paths':mapping.get('work_paths',[]),'expected_tests':p['expected_tests'],
                   'verification_route':mapping.get('verification_route'),'execution_is_observed':False,
                   'requirements':list(mapping.get('requirements',[])),'dependencies':list(mapping.get('depends_on',[])),
                   'effect':mapping.get('effect'),'source_revision':mapping.get('source_revision'),
                   'source_path':mapping.get('source_path'),'work_kind':mapping.get('work_kind'),
                   'method':mapping.get('method_choice')}
            for key in ('owner_delivery_parent','owner_trial'):
                if key in mapping:entry[key]=mapping[key]
            # Native consumers must have the exact independent readback inputs
            # without re-deriving them from a second, possibly newer status.
            for key in ('source_blob','required_ci','request_id'):
                if key in mapping:entry[key]=deepcopy(mapping[key])
            host_spec=mapping.get('host_request')
            if isinstance(host_spec,dict):
                entry['host_request']={k:deepcopy(host_spec[k]) for k in ('language','source_sha256') if k in host_spec}
                target=host_spec.get('target')
                if isinstance(target,dict):
                    entry['host_request']['target']={k:deepcopy(target[k]) for k in ('repository','host_target','repo_sha','command_id','parallel_resources') if k in target}
            if not claimed:
                entry.update(stage='CLAIM_BEFORE_WORK',cli_args=['--expected-revision',str(rev),'--action',action,'claim-gpt'])
            else:
                entry['candidate_identity']={k:p[k] for k in ('operation_id','goal_identity','action_digest')}
                host=prepared_host_action(mapping)
                progress=result.get('host_progress',{}).get(action) if host else None
                if host and not progress:
                    entry.update(stage='PREPARE_HOST_BEFORE_SEND',cli_args=['--expected-revision',str(rev),'--action',action,'prepare-host'],input_required='Pass --input <file> with the exact mapped source; preparation is not admission.')
                elif host and progress.get('stage')=='PREPARED_ONLY':
                    diagnostic=p.get('preflight_diagnostic') or progress.get('preflight_diagnostic')
                    if diagnostic:
                        inspect=diagnostic.endswith(('TARGET_CONTRACT_UNVERIFIED','UNKNOWN'))
                        entry.update(stage='INSPECT_HOST_CONTRACT_BEFORE_REPREPARE' if inspect else 'REPREPARE_HOST_BEFORE_SEND',
                            cli_args=['--expected-revision',str(rev),'--action',action,'prepare-host'],host_request_id=progress['request_id'],preflight_diagnostic=diagnostic,
                            input_required=('Inspect the current Host contract or transport first; only after independently verifying the original exact source, ' if inspect else 'Use the original exact source; ')+ 'pass --input <file> to revalidate the same unsent request. No new send or submission is authorized by this packet.')
                    else:
                        entry.update(stage='ADVANCE_AUTHORIZED_HOST',cli_args=['--expected-revision',str(rev),'advance'],host_request_id=progress['request_id'],input_required='Use existing installed owner-authorized sender through advance. Never submit an unstarted effect or use a manual sender to bypass admission.')
                else:
                    entry.update(stage='RECOVER_ORIGINAL_HOST_RESULT' if host else 'EXECUTE_MAPPED_WORK',
                        submit_cli_args=['--expected-revision',str(rev),'--action',action,'submit'],
                        input_required='Actual candidate JSON containing identity and verifier-specific result; pass --input <file>.',
                        after_submit='Existing CLI runs advance automatically; consume returned next work in this turn. Refresh revision if a worker advanced it.',
                        concurrent_submit_cli_args=['submit-current'],concurrent_input='Map action names to exact candidate envelopes; only local CAS is retried, not the executed tool.')
                    if host:entry.update(host_request_id=progress['request_id'],host_safety='Use original request ID and readback; never resend unknown effects. Only the exact original commit/run may be submitted.')
            work.append(entry)
    changes=progress_updates(result,previous)
    starts,_=dispatch_start_events(result,previous)
    # Preserve terminal-before-refill ordering even if the plain status did
    # not change when the first independent dispatch readback arrived.
    display_lines=[r['line'] for r in changes if r.get('state') in ('COMPLETE','FAILED')]
    display_lines.extend(e['line'] for e in starts)
    display_lines.extend(r['line'] for r in changes if r.get('state') not in ('COMPLETE','FAILED'))
    evaluated_changes=evaluated_progress_updates(result,previous)
    external_evaluation=result.get('parallel_plan',{}).get('external_evaluation') or {}
    evaluated_rows=external_evaluation.get('rows',[])
    # The native consumer receives the actual returned event, exact original
    # result locator and next eligible packets together. This is projection
    # only: no inferred running state, approval or UI-delivery receipt.
    refs={(ref.get('action'),ref.get('operation_id')):ref for ref in result.get('evidence_refs',[])}
    changes_with_results=[{'evaluation':row,'result':refs.get((row.get('action'),row.get('operation_id')))}
                          for row in evaluated_changes]
    view = {**result,'native_work':{'snapshot_revision':rev,'goal_identity':result['goal_identity'],'work':work,
        'returned_events':changes_with_results,
        'continuation_review':deepcopy(result.get('continuation_review')) if result['phase']=='ACTIVE' else None,
        'reconcile_candidates':deepcopy(result.get('reconcile_candidates',[])) if result['phase']=='ACTIVE' else [],
        'consumer_boundary':{'initial_or_reconnect':reconnect or previous is None or previous.get('goal_identity')!=result['goal_identity'],
            'continuing_operations':result.get('execution_contract',{}).get('continuing_operations',[]),
            'next_operation':result.get('execution_contract',{}).get('next_operation'),
            'completion_events_before_refill':True,'body_delivery_verified':False},
        'progress_lines':list(result.get('parallel_plan',{}).get('progress_lines',[])),
        'progress_updates':changes,'progress_update_lines':display_lines,
        'dispatch_start_events':starts,
        'progress_cursor':progress_cursor(result,previous),
        'legacy_progress':result.get('parallel_plan',{}).get('legacy_progress',[]),
        'overflow_progress':result.get('parallel_plan',{}).get('overflow_progress',[]),
        'external_evaluation':result.get('parallel_plan',{}).get('external_evaluation'),
        'evaluated_progress_lines':[r['line'] for r in evaluated_rows],
        'evaluated_current_lines':[r['line'] for r in evaluated_rows if not r.get('terminal_notification')],
        'evaluated_terminal_lines':[r['line'] for r in evaluated_rows if r.get('terminal_notification')],
        'evaluated_summary_line':external_evaluation.get('summary_line'),
        'evaluated_progress_updates':evaluated_changes,
        'evaluated_progress_update_lines':[r['line'] for r in evaluated_changes],
        'next_step':'EXECUTE_MAPPED_WORK' if work else ('CONTINUE_EXISTING_RUNTIME' if result.get('disposition')=='READY' else result.get('disposition')),
        'batch_submit_cli_args':['--expected-revision',str(rev),'submit-batch'] if sum('submit_cli_args' in x for x in work)>1 else None,
        'completion_is_verified':result.get('verified_complete') is True}}
    # Presentation only: a rendering failure cannot replay or reject an effect.
    from cu40_next_parallel import render_chat_progress
    try:
        view['native_work']['chat_progress_text'] = render_chat_progress(
            view['native_work'], goal_identity=result['goal_identity'], snapshot_revision=rev)
    except Exception:
        view['native_work']['chat_progress_text'] = render_chat_progress(
            None, goal_identity=result['goal_identity'], snapshot_revision=rev)
    return view


@contextmanager
def native_operation_args(runtime, saved, *, goal_identity, cursor=None, candidates=None, work_command=None, projection_pending=False):
    """Translate a native packet into the existing CLI operation, not authority.

    Both isolated and installed callers consume the same packet/revision checks.
    The caller retains its own Store, admission and projection boundaries.
    Input files live only for the duration of the existing operation.
    """
    if saved['goal_identity']!=goal_identity:raise Conflict('NATIVE_CONSUMER_GOAL_MISMATCH')
    if candidates is not None and work_command is not None:raise Conflict('NATIVE_CONSUMER_COMMAND_CONFLICT')
    if saved['phase']=='MASTER_PAUSED' and (candidates is not None or work_command is not None):raise Conflict('MASTER_PAUSED')
    args=[]
    if cursor is not None:
        encoded=json.dumps(cursor,ensure_ascii=False,allow_nan=False)
        if previous_progress_cursor(encoded,saved) is None:raise Conflict('NATIVE_CONSUMER_CURSOR_INVALID')
        args+=['--progress-cursor',encoded]
    if work_command is not None:
        # Native clients consume exactly one returned packet. Never accept
        # arbitrary CLI arguments, a new goal or caller-selected Host routes.
        if isinstance(work_command,dict) and work_command.get('operation')=='replan':
            if projection_pending:raise Conflict('CURRENT_PROJECTION_UNRESOLVED')
            # Consume the existing continuation review on this same exchange.
            # The normal runtime replan owns all mapping and scope checks.
            required={'operation','expected_revision','goal_identity','proposal'}
            proposal=work_command.get('proposal')
            fields={'add_actions','retire_actions','reason','evidence'}
            dependency_fields={'replaced_action','replacement_name','replacement','reason','evidence'}
            dependency_replan=isinstance(proposal,dict) and set(proposal)==dependency_fields
            if (set(work_command)!=required or type(work_command['expected_revision']) is not int
                    or not isinstance(proposal,dict) or (not dependency_replan and
                    (not fields<=set(proposal) or set(proposal)-fields-{'completed_replacements'}))):
                raise Conflict('NATIVE_CONSUMER_COMMAND_INVALID')
            status=runtime.status()
            review=(status.get('continuation_review') or {}).get('gpt_review_packet') or {}
            if (status['goal_identity']!=goal_identity or status['phase']!='ACTIVE'
                    or status['snapshot_revision']!=saved['revision']
                    or work_command['goal_identity']!=goal_identity
                    or work_command['expected_revision']!=saved['revision']):
                raise Conflict('NATIVE_CONSUMER_COMMAND_STALE')
            if (review.get('operation')!='replan' or review.get('goal_identity')!=goal_identity
                    or review.get('expected_revision')!=saved['revision']):
                raise Conflict('NATIVE_CONSUMER_PACKET_CHANGED')
            operation='replan'
            if dependency_replan:
                # Recover a terminal failed predecessor, never a pending or
                # merely proposed effect. Preserve all original obligations;
                # Runtime.replan_dependency owns the DAG/CAS/history checks.
                from cu40_next_runtime import Observation, checked_observation
                name=proposal['replaced_action']; successor=proposal['replacement_name']
                replacement=proposal['replacement']
                if not isinstance(name,str) or not isinstance(successor,str) or not successor or not isinstance(replacement,dict):
                    raise Conflict('NATIVE_DEPENDENCY_REPLAN_INVALID')
                actions=saved.get('goal',{}).get('actions',{})
                previous=actions.get(name)
                intent=saved.get('intents',{}).get(name,{})
                observation=saved.get('observations',{}).get(name,{})
                if (not isinstance(previous,dict) or successor in actions
                        or intent.get('state')!='FAILED' or observation.get('kind')!='FAILED'
                        or observation.get('id')!=intent.get('id')
                        or name in saved.get('turn',{}).get('pending_actions',{})):
                    raise Conflict('NATIVE_DEPENDENCY_PREDECESSOR_NOT_TERMINAL')
                proof=Observation('FAILED',observation.get('evidence',''),observation.get('revision',''),
                                  observation.get('detail',''),failure_binding=observation.get('failure_binding'))
                if checked_observation(previous,intent,proof).kind!='FAILED':
                    raise Conflict('NATIVE_DEPENDENCY_FAILURE_UNVERIFIED')
                for key in ('effect','owner_current','intent','requirements','depends_on','current_evidence_dependencies'):
                    if replacement.get(key)!=previous.get(key):
                        raise Conflict('NATIVE_DEPENDENCY_OBLIGATION_CHANGED')
                operation='replan-dependency'
            with tempfile.TemporaryDirectory(prefix='cu445-native-owner-') as tmp:
                path=Path(tmp)/'replan.json'
                path.write_text(json.dumps(proposal,ensure_ascii=False,allow_nan=False),encoding='utf-8')
                yield args+['--expected-revision',str(saved['revision']),'--input',str(path),operation]
                return
        required={'action','stage','snapshot_revision'}
        if (not isinstance(work_command,dict) or not required<=set(work_command)
                or type(work_command['snapshot_revision']) is not int
                or not isinstance(work_command['action'],str)
                or not isinstance(work_command['stage'],str)):
            raise Conflict('NATIVE_CONSUMER_COMMAND_INVALID')
        status=runtime.status()
        if (status['goal_identity']!=goal_identity or status['phase']!='ACTIVE'
                or status['snapshot_revision']!=saved['revision']
                or work_command['snapshot_revision']!=saved['revision']):
            raise Conflict('NATIVE_CONSUMER_COMMAND_STALE')
        # A reconnect may find a candidate durably submitted before the
        # independent readback. Use the exact existing reconcile operation;
        # never require a repeat of the effect or resubmission of its result.
        if work_command['stage']=='RECONCILE_EXISTING_CANDIDATE':
            packet=next((w for w in status.get('reconcile_candidates',[])
                         if w['action']==work_command['action']),None)
            if packet is None or work_command!=packet:
                raise Conflict('NATIVE_CONSUMER_RECONCILE_BINDING_INVALID')
            yield args+['--expected-revision',str(saved['revision']),'--action',packet['action'],'reconcile']
            return
        if projection_pending:
            status={**status,'next_packet':runtime._packets(saved,runtime._plan(saved),exclude_dependent=True)}
        packet=next((w for w in native_work_view(status)['native_work']['work']
                     if w['action']==work_command['action']),None)
        if packet is None or packet['stage']!=work_command['stage']:
            raise Conflict('NATIVE_CONSUMER_PACKET_CHANGED')
        stage=packet['stage']
        if stage=='CLAIM_BEFORE_WORK':
            if set(work_command)!=required:raise Conflict('NATIVE_CONSUMER_COMMAND_INVALID')
            yield args+packet['cli_args']
            return
        if ('candidate_identity' not in packet
                or work_command.get('candidate_identity')!=packet['candidate_identity']):
            raise Conflict('NATIVE_CONSUMER_IDENTITY_MISMATCH')
        required.add('candidate_identity')
        if stage=='ADVANCE_AUTHORIZED_HOST':
            if set(work_command)!=required:raise Conflict('NATIVE_CONSUMER_COMMAND_INVALID')
            yield args+packet['cli_args']
            return
        if stage in ('PREPARE_HOST_BEFORE_SEND','REPREPARE_HOST_BEFORE_SEND','INSPECT_HOST_CONTRACT_BEFORE_REPREPARE'):
            if set(work_command)!=required|{'source'} or not isinstance(work_command['source'],str):
                raise Conflict('NATIVE_CONSUMER_COMMAND_INVALID')
            # Existing prepare-host validates the mapped source digest and
            # admission; this is not a caller-controlled send path.
            with tempfile.TemporaryDirectory(prefix='cu445-native-owner-') as tmp:
                path=Path(tmp)/'source.txt';path.write_bytes(work_command['source'].encode('utf-8'))
                yield args+['--input',str(path)]+packet['cli_args']
                return
        raise Conflict('NATIVE_CONSUMER_COMMAND_NOT_ELIGIBLE')
    if candidates is None:
        yield args+['resume-existing']
        return
    if not isinstance(candidates,dict) or not 1<=len(candidates)<=3:raise Conflict('NATIVE_CONSUMER_BATCH_INVALID')
    # The existing submit-current validates the original operation, Goal
    # and action digest. The caller never sends an unobserved Host effect.
    with tempfile.TemporaryDirectory(prefix='cu445-native-owner-') as tmp:
        path=Path(tmp)/'candidate.json';path.write_text(json.dumps(candidates,ensure_ascii=False,allow_nan=False),encoding='utf-8')
        yield args+['--input',str(path),'submit-current']
        return


def execute_operation(runtime,args,manifest,*,project_initial=None,defer_reconcile_advance=False):
    """One operation contract; the caller cannot choose the Store or sender."""
    if args.operation=='advance':
        if args.expected_revision is None: raise Conflict('EXPECTED_REVISION_REQUIRED')
        # Independent callers can use the existing cross-process leases and CAS
        # while keeping each CLI process bounded to one claimed operation.
        # No new worker/daemon is detached and unknown effects are not replayed.
        limit=getattr(args,'max_operations',None)
        result=runtime.advance(args.expected_revision,**({'max_operations':limit} if limit is not None else {}))
    elif args.operation=='resume-existing':
        from cu40_next_bootstrap import resume
        result=resume(runtime)
    elif args.operation=='submit-current':
        if args.expected_revision is not None:raise Conflict('CURRENT_SUBMIT_REQUIRES_EXACT_CANDIDATE_ONLY')
        result=runtime.submit_current(strict_json(args.input))
        try:result=runtime.advance(result['snapshot_revision'])
        except Conflict as exc:
            if str(exc)!='STALE_REVISION':raise
            result=runtime.status()
    elif args.operation=='compare-measurements':
        from cu40_next_comparison import compare
        result=compare(strict_json(args.input))
    elif args.operation=='audit-legacy-handoff':
        from cu40_next_current import audit_legacy_handoff
        if args.input is None:
            from cu40_next_current import next_rollback_handoff
            result=next_rollback_handoff(runtime,args.expected_revision)
            # The protected checkpoint is not exported through a public CLI.
            # An admitted owner uses the same function internally for transfer.
            if not runtime.isolated:result.pop('legacy_checkpoint',None)
        else:
            payload=strict_json(args.input);result=audit_legacy_handoff(payload['goal'],payload['turn'],runtime.owner)
    elif args.operation=='read-project-current':
        if not args.live_read_only: raise Conflict('LIVE_READ_ONLY_REQUIRED')
        from cu40_next_current import recover_current
        payload=strict_json(args.input);result=recover_current(runtime.owner,payload['mutation_owner'],payload['change_unit'])
    elif args.operation=='read-current-snapshot':
        if not args.live_read_only: raise Conflict('LIVE_READ_ONLY_REQUIRED')
        from cu40_next_current import recover_snapshot
        payload=strict_json(args.input);verified=recover_snapshot(runtime.owner,payload['mutation_owner'],payload['change_unit'])
        # Private raw snapshot stays internal; CLI returns safe provenance.
        result={k:v for k,v in verified.items() if k!='snapshot'}
    elif args.operation=='propose-current-checkpoint':
        from cu40_next_current import project_snapshot,replace_projection
        payload=strict_json(args.input);snapshot=runtime._load()
        if args.expected_revision!=snapshot['revision']:raise Conflict('STALE_REVISION')
        result=replace_projection(payload['body'],payload['expected_body_sha256'],payload['expected_previous_revision'],project_snapshot(snapshot,payload['artifact']),snapshot_archive=payload.get('snapshot_archive'),artifact_ref=payload['artifact'])
    elif args.operation=='start':
        payload=strict_json(args.input); result=runtime.start(payload['goal'],payload['turn'])
        # For a new protected mission, publish its initial locator before
        # the first effect; an unknown publication must not trigger dispatch.
        if project_initial is not None and project_initial() is None:return None
        result=runtime.advance(result['snapshot_revision'])
    elif args.operation=='status': result=runtime.status()
    else:
        if args.expected_revision is None: raise Conflict('EXPECTED_REVISION_REQUIRED')
        if args.operation=='submit':
            result=runtime.submit(args.expected_revision,args.action,strict_json(args.input))
            result=runtime.advance(result['snapshot_revision'])
        elif args.operation=='submit-batch':
            result=runtime.submit_batch(args.expected_revision,strict_json(args.input))
            result=runtime.advance(result['snapshot_revision'])
        elif args.operation=='prepare-host':
            required={'scripts/chatgpt_isolated_request_select.py','scripts/servercore_bounded_host_gateway_send.py','scripts/servercore_gserver_target.py','scripts/servercore_terminal_parallel_scope.py','operations/github-project-bounded-host.json'}
            if not required<=set(manifest['blobs']): raise Conflict('PINNED_ASSEMBLY_MANIFEST_INCOMPLETE')
            result=runtime.prepare_host(args.expected_revision,args.action,Path(args.input).read_text(encoding='utf-8'))
            if runtime.host_sender is not None:
                # The same controller now submits the saved request and reads
                # its result; do not give GPT a separate manual send packet.
                result=runtime.advance(result['status']['snapshot_revision'])
        elif args.operation=='refresh-evidence':
            payload=strict_json(args.input)
            if not isinstance(payload,dict) or set(payload)!={'basis'}:raise Conflict('EVIDENCE_REFRESH_INPUT_INVALID')
            result=runtime.refresh_evidence(args.expected_revision,args.action,payload['basis'])
        elif args.operation=='reconcile':
            result=runtime.reconcile(args.expected_revision,args.action)
            # Protected reconciliation must publish and read back its settled
            # revision before dispatching any newly eligible effect. The main
            # entry owns that boundary; isolated callers keep their existing flow.
            if not defer_reconcile_advance:
                result=runtime.advance(result['snapshot_revision'],recover_pending=False)
        elif args.operation=='resume-master':
            payload=strict_json(args.input)
            if not isinstance(payload,dict) or set(payload)!={'approval'}:raise Conflict('MASTER_RESUME_INPUT_INVALID')
            result=runtime.resume_master(args.expected_revision,payload['approval'],advance=False)
        elif args.operation=='request-scope-correction':
            payload=strict_json(args.input)
            if not isinstance(payload,dict) or set(payload)!={'new_scope','reason','approval'}:raise Conflict('MASTER_SCOPE_CORRECTION_INPUT_INVALID')
            result=runtime.request_scope_correction(args.expected_revision,**payload)
        elif args.operation=='claim-gpt': result=runtime.claim_gpt(args.expected_revision,args.action)
        elif args.operation=='audit-acceptance': result=runtime.audit_acceptance(args.expected_revision)
        elif args.operation in ('replan','replan-dependency'):
            method=runtime.replan if args.operation=='replan' else runtime.replan_dependency
            result=method(args.expected_revision,**strict_json(args.input))
            result=runtime.advance(result['snapshot_revision'])
        else: result=getattr(runtime,args.operation)(args.expected_revision)
    return native_work_view(result)


def active_status_view(result, snapshot):
    """Optional native-CHAT projection of the existing status, not new state.

    Keep every current requirement, pending binding, live diagnostic and next
    packet. Omit only historical action details that are not needed by the
    active dependency closure. The ordinary full status and original state
    remain unchanged. Never combine data from different saved revisions.
    """
    if not isinstance(result,dict) or result.get('schema_version')!='cu40-next.status.v1':return result
    if (result.get('snapshot_revision')!=snapshot.get('revision') or
            result.get('goal_identity')!=snapshot.get('goal_identity') or
            result.get('owner_current')!=snapshot.get('owner_current')):
        raise Conflict('ACTIVE_STATUS_REVISION_CHANGED')
    actions=snapshot['goal']['actions']; turn=snapshot['turn']
    retired={name for row in snapshot.get('mapping_history',[]) for name in row['retired']}
    completed=set(turn.get('completed_actions',[]))
    protected=set(result.get('ready_actions',[]))|set(result.get('pending_actions',{}))|set(result.get('unresolved_intents',[]))|set(result.get('awaiting_acceptance',[]))
    active=(set(actions)-retired-completed)|protected
    history=retired-protected
    # Active prerequisite evidence may include completed actions. Follow the
    # actual mapped dependency closure rather than a recent-N cutoff.
    relevant=set(active); stack=list(active)
    while stack:
        name=stack.pop()
        a=actions.get(name,{})
        for dep in [*a.get('depends_on',[]),*a.get('current_evidence_dependencies',[])]:
            if dep not in relevant:relevant.add(dep);stack.append(dep)
    view=dict(result); diagnostics=dict(result['planner_diagnostics'])
    view['blocked']={k:v for k,v in result['blocked'].items() if k not in history}
    diagnostics['dependency_issues']={k:v for k,v in diagnostics['dependency_issues'].items() if k not in history}
    for key in ('unmapped_actions','stalled_actions','out_of_scope_actions'):
        diagnostics[key]=[name for name in diagnostics[key] if name not in history]
    view['planner_diagnostics']=diagnostics
    view['evidence_refs']=[row for row in result['evidence_refs'] if row['action'] in relevant or (row['kind']!='OBSERVED' and row['action'] not in history)]
    view['history_view']={'scope':'ACTIVE_DEPENDENCIES','full_history_retained':True,
        'full_status_available_without_active_only':True,
        'omitted_blocked_actions':len(result['blocked'])-len(view['blocked']),
        'omitted_dependency_issues':len(result['planner_diagnostics']['dependency_issues'])-len(diagnostics['dependency_issues']),
        'omitted_evidence_refs':len(result['evidence_refs'])-len(view['evidence_refs'])}
    return view


def prior_native_progress(runtime, *, snapshot=None):
    """Snapshot-only display baseline shared by CLI and trusted owner controls."""
    if snapshot is None:snapshot=runtime.store.load()
    if not isinstance(snapshot,dict) or not snapshot:return None
    from cu40_next_parallel import plan_view
    return {'goal_identity':snapshot['goal_identity'],'parallel_plan':plan_view(snapshot,
        {'ready_actions':[],'missing_requirements':[]},[],[],runtime.workers,isolated=runtime.isolated)}


def main(argv=None, *, installed_runtime=None, installed_manifest=None, installed_projection=None, installed_readback=None, isolated_runtime=None, result_sink=None):
    # A trusted in-process caller can consume the exact same result without
    # redirecting process-global stdout. The public CLI remains unchanged.
    if result_sink is not None and not callable(result_sink):raise TypeError('CLI_RESULT_SINK_INVALID')
    def emit(value):
        if result_sink is not None:result_sink(value)
        else:print(json.dumps(value,ensure_ascii=False,separators=(',',':')),flush=True)
    p=argparse.ArgumentParser()
    p.add_argument('--isolated-dir',required=installed_runtime is None)
    p.add_argument('--source-root',required=installed_runtime is None)
    p.add_argument('--manifest',required=installed_runtime is None)
    p.add_argument('--expected-revision',type=int)
    p.add_argument('--max-operations',type=int,choices=range(1,51),metavar='1..50',help='Bound a single advance call; independent caller-owned CLI processes retain existing shared leases and CAS')
    p.add_argument('--input')
    p.add_argument('--native-exchange',help='Isolated resume or status: exact native work envelope JSON file, or - for caller stdin')
    p.add_argument('--bootstrap-spec',help='Exact archived isolated checkpoint locator; never production admission')
    p.add_argument('--action')
    p.add_argument('--active-only',action='store_true',help='Return current action and dependency evidence; full historical status remains available without this option')
    p.add_argument('--progress-cursor',help='Previous native progress cursor JSON, display-only across reconnect; never execution authority')
    p.add_argument('--live-read-only',action='store_true',help='Use existing gh read credentials only; no Host dispatch')
    p.add_argument('operation',choices=['resume-existing','start','advance','submit','submit-batch','submit-current','reconcile','refresh-evidence','recover','status','finish','pause','resume-master','request-scope-correction','claim-gpt','replan','replan-dependency','audit-acceptance','prepare-host','compare-measurements','audit-legacy-handoff','read-project-current','read-current-snapshot','propose-current-checkpoint'])
    args=p.parse_args(argv)
    resources=ExitStack()
    prepared=None
    try:
        if args.native_exchange is not None and (installed_runtime is not None or args.operation not in ('resume-existing','status') or args.input or args.expected_revision is not None or args.action or args.progress_cursor is not None or args.max_operations is not None):
            raise Conflict('NATIVE_EXCHANGE_CLI_CONFLICT')
        envelope=None
        if args.native_exchange is not None:
            # Existing interactive callers can deliver their Goal-bound envelope
            # over stdin without sharing a temporary file with the runtime Host.
            # The ordinary file path and all downstream checks remain unchanged.
            envelope=strict_json(args.native_exchange,stream=sys.stdin if args.native_exchange=='-' else None)
            if (not isinstance(envelope,dict) or not isinstance(envelope.get('goal_identity'),str)
                    or not envelope['goal_identity'] or set(envelope)-{'goal_identity','cursor','candidates','work_command'}):
                raise Conflict('NATIVE_EXCHANGE_INPUT_INVALID')
            if args.operation=='status' and (args.bootstrap_spec or envelope.get('candidates') is not None or envelope.get('work_command') is not None):
                raise Conflict('NATIVE_STATUS_READ_ONLY')
            # Restore and reconnect may be one caller operation, but the first
            # exchange must obtain the actual resumed packet before effects.
            if args.bootstrap_spec and (envelope.get('candidates') is not None or envelope.get('work_command') is not None):
                raise Conflict('NATIVE_BOOTSTRAP_RECONNECT_ONLY')
        if args.max_operations is not None and args.operation!='advance':raise Conflict('ADVANCE_OPERATION_BUDGET_ONLY')
        if installed_runtime is not None and isolated_runtime is not None:
            raise Conflict('CLI_COMPOSITION_CONFLICT')
        if isolated_runtime is not None:
            # Fail before any bootstrap writes or live-adapter preparation.
            if (type(isolated_runtime) is not Runtime or not isolated_runtime.isolated
                    or type(isolated_runtime.store) is not IsolatedStore
                    or isolated_runtime.store.root!=Path(args.isolated_dir).resolve()
                    or isolated_runtime.host_sender is not None or isolated_runtime.production_admission is not None
                    or isolated_runtime.route_authorizer is not None or args.live_read_only):
                raise Conflict('ISOLATED_COMPOSITION_SCOPE_INVALID')
        if installed_runtime is not None:
            # Installed entry is a Python composition boundary, never a flag,
            # user-configurable module name, path or asserted admission receipt.
            if (args.isolated_dir or args.source_root or args.manifest or args.live_read_only or args.bootstrap_spec
                    or not isinstance(installed_runtime,Runtime) or installed_runtime.isolated
                    or installed_manifest is None):raise Conflict('INSTALLED_RUNTIME_CONFIGURATION_REQUIRED')
            manifest=installed_manifest
            verify_adopted_manifest_authority(manifest)
            runtime=installed_runtime
            if runtime.owner!=manifest['owner_current'] and (runtime.product_scope or runtime._mission_authority() is None):raise Conflict('INSTALLED_OWNER_MISMATCH')
            runtime._assert_write_authority()
        else:
            if args.bootstrap_spec:
                if args.operation!='resume-existing':raise Conflict('BOOTSTRAP_RESUME_ONLY')
                from cu40_next_bootstrap import restore
                spec=load_bootstrap_spec(args.bootstrap_spec)
                if envelope is not None and envelope['goal_identity']!=spec['goal_identity']:
                    raise Conflict('NATIVE_CONSUMER_GOAL_MISMATCH')
                if Path(args.isolated_dir).resolve()!=Path(args.source_root).resolve()/spec['snapshot_path'].rsplit('/',1)[0]:raise Conflict('BOOTSTRAP_STATE_LOCATION_MISMATCH')
                prepared=restore(args.source_root,spec)
                if prepared['kind']=='AI_REQUIRED':
                    emit(prepared);return 1
            manifest=strict_json(args.manifest)
            verify_adopted_manifest_authority(manifest)
            # Both native CLI entrypoints reuse the same fixed dependency tree
            # and namespace checks. A provider import must never shadow it.
            plan_goal_actions,evaluate,*_=load_pinned_adopted_components(args.source_root,manifest['blobs'])
            store=IsolatedStore(args.isolated_dir)
            routes=isolated_source_routes(args.source_root,manifest['blobs'],manifest['source_revision'])
            recoverers={}
            if args.live_read_only:
                live,recoverers=live_read_only_routes(include_recovery=True);routes.update(live)
            verifiers=isolated_verifiers(args.source_root,manifest['blobs'],manifest['source_revision'])
            if args.live_read_only:
                from cu40_next_host_packet import prepared_host_verifier
                from cu40_next_adapters import native_source_effect_verifier
                verifiers['prepared_host_receipt']=prepared_host_verifier(routes['existing_host_receipt'])
                # The isolated live CLI consumes the same exact source/CI
                # readback contract as InstalledRuntime. No writer or sender
                # is added, and unmapped effects remain UNKNOWN.
                verifiers['native_effect_readback']=native_source_effect_verifier(routes)
            if isolated_runtime is None:
                if args.live_read_only:
                    from cu40_next_adapters import committed_isolated_semantic_resolver
                    # A live requirement cannot be satisfied by a fixture
                    # mapping or by a callback selected by the manifest.
                    acceptance={}
                    acceptance_resolver=committed_isolated_semantic_resolver(store,routes)
                else:
                    acceptance_resolver=None
                    acceptance=isolated_acceptance_verifiers(args.source_root,manifest['blobs'],manifest['source_revision'],manifest.get('isolated_acceptance',{}))
                runtime=Runtime(store,manifest['owner_current'],plan_goal_actions,routes,gate=evaluate,
                                verifiers=verifiers, host_recoverers=recoverers,
                                acceptance_verifiers=acceptance, acceptance_resolver=acceptance_resolver)
            else:
                # A trusted local Python composition can use the same normal CLI
                # with its existing evaluator and original state. No user flag,
                # module loading, alternate writer or Host dispatch is permitted.
                if (type(isolated_runtime) is not Runtime or not isolated_runtime.isolated
                        or type(isolated_runtime.store) is not IsolatedStore
                        or isolated_runtime.store.root!=store.root or isolated_runtime.store.identity!=store.identity
                        or isolated_runtime.owner!=manifest['owner_current']
                        or isolated_runtime.host_sender is not None or isolated_runtime.production_admission is not None
                        or isolated_runtime.route_authorizer is not None or args.live_read_only):
                    raise Conflict('ISOLATED_COMPOSITION_SCOPE_INVALID')
                runtime=isolated_runtime
        if envelope is not None:
            runtime._assert_write_authority()
            saved=runtime._load()
            translated=resources.enter_context(native_operation_args(runtime,saved,**envelope))
            # Recover a lost response using the same Goal/cursor validation,
            # without advancing, claiming, restoring or replaying any work.
            if args.operation=='status':
                if translated[-1]!='resume-existing':raise Conflict('NATIVE_STATUS_READ_ONLY')
                translated=translated[:-1]+['status']
            prefix=['--isolated-dir',args.isolated_dir,'--source-root',args.source_root,'--manifest',args.manifest]
            if args.live_read_only:prefix.append('--live-read-only')
            if args.active_only:prefix.append('--active-only')
            args=p.parse_args(prefix+translated)
        from cu40_next_protected_store import ProtectedStore
        protected=isinstance(runtime.store,ProtectedStore)
        if protected and (installed_runtime is None or not callable(installed_projection)):
            raise Conflict('INSTALLED_CURRENT_PROJECTION_REQUIRED')
        # First repair a previous interrupted projection before new effects.
        # Status remains read-only; it never silently mutates Current.
        updates=args.operation in ('resume-existing','start','advance','submit','submit-batch','submit-current','reconcile','refresh-evidence','recover','finish','pause','resume-master','request-scope-correction','claim-gpt','replan','replan-dependency','audit-acceptance','prepare-host')
        projection_pending=False
        def project_or_pending(*,local_applied=False,expected_revision=None,allow_continuation=False):
            nonlocal projection_pending
            try:
                projected=installed_projection()
                if (not isinstance(projected,dict)
                        or projected.get('readback_verified') is not True
                        or not isinstance(projected.get('projection'),dict)
                        or (expected_revision is not None and projected['projection'].get('revision')!=expected_revision)):
                    raise Conflict('CURRENT_PROJECTION_READBACK_MISMATCH')
                projection_pending=False
                return projected
            except (RuntimeError,ValueError,OSError,KeyError,TypeError) as exc:
                if allow_continuation and runtime._projection_continuation_admitted(runtime.store.load(),exc) is True:
                    projection_pending=True
                    return {'projection':None,'readback_verified':False}
                # The durable local snapshot is still the authority for
                # execution state. Return correlation, not a false success,
                # and do not automatically replay the operation.
                saved=runtime.store.load()
                emit({'operation':args.operation,'error':'CURRENT_PROJECTION_UNRESOLVED',
                    'owner_current':runtime.owner,'snapshot_revision':saved.get('revision'),
                    'pending_actions':saved.get('turn',{}).get('pending_actions',{}),
                    'phase':saved.get('phase'),'local_operation_applied':local_applied,
                    'verified_complete':False,'refresh_before_retry':True})
                return None
        initialized=bool(runtime.store.load()) if protected and updates else False
        # A verified local writer must be able to persist a stop even when
        # remote projection is unavailable. This never bypasses writer admission.
        # While paused, only original receipt recovery is allowed without projection.
        paused_recovery=(protected and initialized and args.operation in ('resume-existing','advance','recover')
                         and runtime.store.load().get('phase')=='MASTER_PAUSED')
        stop_control=args.operation in ('pause','request-scope-correction')
        # Only initialized, same-Goal ordinary continuation and original
        # receipt settlement may proceed during a verified publication outage.
        # No caller flag, new start, replan, prepare-host, finish or resume-master.
        def continuation_allowed():
            if args.operation in ('resume-existing','advance','recover','submit','submit-batch','submit-current','reconcile'):
                return True
            if args.operation=='claim-gpt':
                saved=runtime.store.load()
                return runtime._projection_independent(saved.get('goal',{}).get('actions',{}).get(args.action,{})) is True
            return False
        can_continue=protected and initialized and continuation_allowed()
        if protected and updates and initialized and not (stop_control or paused_recovery):
            if project_or_pending(allow_continuation=can_continue) is None:return 1
        # Snapshot-only baseline; do not call remote admission/Planner just
        # to compute display differences. Terminal rows survive same-call refill.
        prior_snapshot=runtime.store.load()
        # A saved state is not proof the previous consumer received it.
        # Only an explicitly returned consumer cursor may filter prior events.
        previous=None
        if args.progress_cursor is not None:
            # Missing/invalid display cursor must not block an otherwise
            # authorized operation. Fall back to the current full projection.
            previous=previous_progress_cursor(args.progress_cursor,prior_snapshot or {})
        if args.operation=='read-current-snapshot' and protected:
            if not callable(installed_readback):raise Conflict('INSTALLED_CURRENT_READBACK_REQUIRED')
            result=installed_readback()
        elif paused_recovery:
            if args.operation=='resume-existing':
                result=runtime.advance(runtime.status()['snapshot_revision'],paused_only=True)
            else:
                if args.expected_revision is None:raise Conflict('EXPECTED_REVISION_REQUIRED')
                result=runtime.advance(args.expected_revision,paused_only=True,**({'max_operations':args.max_operations} if args.max_operations is not None else {}))
        else:
            result=execute_operation(runtime,args,manifest,project_initial=(lambda:project_or_pending(local_applied=True)) if protected and not initialized and args.operation=='start' else None,
                                     defer_reconcile_advance=protected)
        if result is None:return 1
        if protected and updates and runtime.store.load():
            projection=project_or_pending(local_applied=True,expected_revision=result['snapshot_revision'] if args.operation=='reconcile' else None,allow_continuation=can_continue)
            if projection is None:return 1
            if args.operation=='reconcile':
                # A lost publication response leaves the settled original intact.
                # Reconnect to the same Goal; never repeat the effect or submit.
                result=runtime.advance(result['snapshot_revision'],recover_pending=False)
                projection=project_or_pending(local_applied=True,allow_continuation=can_continue)
                if projection is None:return 1
            if args.operation=='resume-master' or (args.operation=='refresh-evidence' and args.action not in result.get('pending_actions',{})):
                # Only a successfully projected explicitly resumed or refreshed state may
                # proceed to new effects; failure preserves the durable revision.
                result=runtime.advance(result['snapshot_revision'])
                projection=project_or_pending(local_applied=True)
                if projection is None:return 1
            if projection_pending:
                result['current_projection']={'revision':None,'snapshot_sha256':None,'readback_verified':False,'refresh_required':True}
                result['verified_complete']=False
            else:
                projected=projection['projection']['revision']
                result['current_projection']={'revision':projected,
                                              'snapshot_sha256':projection['projection']['snapshot_sha256'],
                                              'readback_verified':projection['readback_verified'],
                                              'refresh_required':projected!=result.get('snapshot_revision')}

        if not protected and (args.operation=='resume-master' or (args.operation=='refresh-evidence' and args.action not in result.get('pending_actions',{}))):
            result=runtime.advance(result['snapshot_revision'])
        if protected and isinstance(result,dict):
            # A read-only status never publishes. A dependent GPT packet may
            # leave the owner boundary only with exact Current readback.
            # Keep independent work and existing candidate reconciliation.
            def bound_packets(status):
                if not isinstance(status,dict) or status.get('schema_version')!='cu40-next.status.v1':return status
                packets=status.get('next_packet',[])
                def independent_packet(p):return runtime._projection_independent(p.get('mapping',{})) is True
                if status.get('phase')!='ACTIVE':return status
                if not packets and not status.get('continuation_review') and not status.get('reconcile_candidates') and status.get('disposition')!='READY':return status
                proof=status.get('current_projection')
                saved=None
                failure=None
                try:
                    saved=runtime.store.load()
                    if not isinstance(proof,dict) and callable(installed_readback):
                        raw=installed_readback()
                        proof={'revision':raw.get('revision'),'snapshot_sha256':raw.get('snapshot_sha256'),
                               'readback_verified':raw.get('protected_store_readback_verified'),'refresh_required':False}
                    from cu40_next_runtime import digest
                    verified=(isinstance(proof,dict) and proof.get('readback_verified') is True
                              and proof.get('refresh_required') is False
                              and proof.get('revision')==saved['revision']==status['snapshot_revision']
                              and saved['goal_identity']==status['goal_identity']
                              and proof.get('snapshot_sha256')==digest(saved))
                    if not verified:failure=Conflict('CURRENT_PROJECTION_READBACK_MISMATCH')
                except (RuntimeError,ValueError,OSError,KeyError,TypeError,AttributeError) as exc:
                    verified=False;failure=exc
                if verified:return status
                # A status read must not advertise fresh work that the next
                # protected call would reject: initial publication, a new
                # resume floor, changed owner or unverified lineage still
                # require the existing projection boundary.
                admitted=False
                try:
                    if (saved is not None and saved['revision']==status['snapshot_revision']
                            and saved['goal_identity']==status['goal_identity']):
                        admitted=runtime._projection_continuation_admitted(saved,failure) is True
                except (RuntimeError,ValueError,OSError,KeyError,TypeError,AttributeError):
                    pass
                blocked=[p['action'] for p in packets if not admitted or not independent_packet(p)]
                independent=[]
                mechanical=[]
                if admitted:
                    # Re-evaluate capacity-limited independent rows only on
                    # the exact admitted snapshot, never a newer Goal.
                    try:
                        independent=runtime._packets(saved,runtime._plan(saved),exclude_dependent=True)
                        actions=saved['goal']['actions']
                        mechanical=[n for n in status.get('parallel_plan',{}).get('mechanical_actions',[])
                                    if runtime._projection_independent(actions.get(n,{})) is True]
                    except (RuntimeError,ValueError,OSError,KeyError,TypeError,AttributeError):
                        independent=[];mechanical=[]
                limited=projection_limited_status(status,independent,blocked,mechanical)
                if not admitted and limited.get('reconcile_candidates'):
                    limited['projection_deferred_reconcile']=limited['reconcile_candidates']
                    limited['reconcile_candidates']=[]
                return limited
            if result.get('schema_version')=='cu40-next.status.v1':result=bound_packets(result)
            elif isinstance(result.get('status'),dict):result={**result,'status':bound_packets(result['status'])}
        if prepared is not None:result['bootstrap']=prepared
        # An explicit entry/resume is a delivery boundary even when the
        # saved Goal and cursor are unchanged. Cursor history still filters
        # duplicate terminal events; it does not attest CHAT body delivery.
        result=native_work_view(result,previous,reconnect=args.operation in ('start','resume-existing'))
        if args.active_only:
            def project_status(status):
                # Display projection is never an execution failure after a
                # committed operation. Return the original full result if
                # another writer advanced or the projection read is unavailable.
                try:return active_status_view(status,runtime.store.load())
                except (Conflict,OSError):
                    return {**status,'history_view':{'scope':'FULL_STATUS_PROJECTION_UNAVAILABLE','full_history_retained':True}}
            if result.get('schema_version')=='cu40-next.status.v1':result=project_status(result)
            elif isinstance(result.get('status'),dict) and result['status'].get('schema_version')=='cu40-next.status.v1':
                result={**result,'status':project_status(result['status'])}
        emit(result)
        return 0
    except (RuntimeError, ValueError, OSError, KeyError, TypeError) as e:
        code=str(e) if re.fullmatch(r'[A-Z][A-Z_0-9]{1,100}',str(e)) else type(e).__name__
        result={'operation':args.operation,'error':code,'verified_complete':False}
        if args.operation=='prepare-host':
            from cu40_next_preflight import classify_preflight
            result['diagnostic_category']=classify_preflight(e)
            if 'runtime' in locals():
                try:
                    state=runtime.status();result.update(snapshot_revision=state['snapshot_revision'],goal_identity=state['goal_identity'],pending_actions=state['pending_actions'],continuation_review=state['continuation_review'])
                except (ValueError,RuntimeError,OSError,KeyError,TypeError):pass
        emit(result)
        return 1
    finally:
        resources.close()


if __name__=='__main__': raise SystemExit(main())
