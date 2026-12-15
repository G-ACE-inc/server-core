"""Isolated next-generation CU40 controller candidate.

The injected Store is the existing owning Current persistence boundary. No
production mutation adapter is enabled here; the Store must attest atomic CAS.
The adopted Planner remains the only selector; receipts are not acceptance.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from copy import deepcopy
from contextlib import ExitStack
from dataclasses import dataclass
from hashlib import sha256
import json
import re
import time
from typing import Protocol, Callable
from uuid import uuid4
from datetime import datetime, timezone
from cu40_next_parallel import CHAT_LANE_LIMIT, plan_view, measured_work, validate_receipt, update_progress_slots

ENGINE = 'cu40-next/v1'
PRODUCT_CURRENT = 'https://github.com/G-ACE-inc/server-core/issues/445'


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                             separators=(',', ':'), allow_nan=False).encode()).hexdigest()


class Conflict(RuntimeError):
    pass


def rebound_dependencies(action, previous, replacement):
    """Change only unstarted direct dependency references, not action identity."""
    result=deepcopy(action)
    for key in ('depends_on','current_evidence_dependencies'):
        if key in result:
            result[key]=[replacement if dep==previous else dep for dep in result[key]]
    return result


class Store(Protocol):
    """Existing owner-scoped atomic state adapter; never a second live store."""
    def load(self) -> dict: ...
    def cas(self, expected_revision: int, value: dict) -> None: ...
    def operation_lock(self, identifier: str): ...


@dataclass(frozen=True)
class Observation:
    kind: str  # OBSERVED / FAILED / UNKNOWN; not acceptance
    evidence: str = ''
    revision: str = ''
    detail: str = ''
    progress: dict | None = None  # correlated intermediate readback; not acceptance
    failure_binding: dict | None = None  # produced by the trusted result verifier


def verified_failure(action, intent, evidence, revision, detail, *, category='EXECUTION_FAILED'):
    """Bind an actually verified negative result to its exact operation.

    Only installed trusted adapters call this after checking the actual result;
    a digest is correlation, not authorization or evidence authenticity.
    """
    binding={'operation_id':intent.get('id'), 'payload_digest':digest(action),
             'evidence':evidence,'revision':revision,'detail':detail,'category':category}
    return Observation('FAILED',evidence,revision,detail,failure_binding=binding)


def checked_observation(action, intent, result):
    if not isinstance(result,Observation) or result.kind not in ('OBSERVED','FAILED','UNKNOWN'):
        return Observation('UNKNOWN',detail='INVALID_ADAPTER_RESULT')
    if result.kind in ('OBSERVED','FAILED') and (not isinstance(result.evidence,str) or not result.evidence.strip() or not isinstance(result.revision,str) or not result.revision.strip()):
        return Observation('UNKNOWN',detail='UNVERIFIED_'+result.kind+':'+str(result.detail))
    if result.kind=='FAILED':
        binding=result.failure_binding
        if (not isinstance(binding,dict) or binding.get('category') not in ('EXECUTION_FAILED','INPUT_REJECTED','VERIFIED_OBSERVATION_FAILED')
                or binding!=verified_failure(action,intent,result.evidence,result.revision,result.detail,category=binding.get('category')).failure_binding
                or not intent.get('id') or intent.get('payload_digest')!=digest(action)):
            return Observation('UNKNOWN',detail='FAILURE_CORRELATION_UNVERIFIED:'+str(result.detail))
    return result


_RECOVERY_CATEGORIES={
    'PRODUCTION_CURRENT_CAS_AND_AUTHORITY_NOT_VERIFIED':'AUTHORITY_NOT_SUPPLIED',
    'PRE_ADOPTION_TRIAL_AUTHORITY_CHANGED':'AUTHORITY_NOT_SUPPLIED',
    'OWNER_ZERO_SOURCE_CI_LOCATOR_MISSING':'ORIGINAL_RECEIPT_MISSING',
    'OWNER_ZERO_ORIGINAL_READBACK_UNAVAILABLE':'INDEPENDENT_VERIFIER_UNAVAILABLE',
    'OWNER_ORIGINAL_READBACK_AUTHORITY_REQUIRED':'AUTHORITY_NOT_SUPPLIED',
    'CURRENT_SNAPSHOT_READBACK_MISMATCH':'CURRENT_READBACK_MISMATCH',
    'NATIVE_SOURCE_CI_REVISION_MISMATCH':'SOURCE_OR_PIN_MISMATCH',
    'PINNED_SOURCE_DIGEST_MISMATCH':'SOURCE_OR_PIN_MISMATCH',
    'CURRENT_PROJECTION_UNRESOLVED':'CURRENT_READBACK_MISMATCH',
    'MASTER_ADOPTION_CANONICAL_DECISION_UNAVAILABLE':'CANONICAL_DECISION_UNAVAILABLE',
    'FORMAL_REQUIREMENT_VERIFIER_UNAVAILABLE':'INDEPENDENT_VERIFIER_UNAVAILABLE',
    'NO_INDEPENDENT_VERIFIER':'INDEPENDENT_VERIFIER_UNAVAILABLE',
    'HOST_PREFLIGHT_REQUIRED:TARGET_CONTRACT_UNVERIFIED':'HOST_CONTRACT_UNVERIFIED',
    'HOST_CURRENT_CONTRACT_BLOB_MISMATCH':'HOST_CONTRACT_UNVERIFIED',
    'HOST_CURRENT_CONTRACT_READ_UNAVAILABLE':'HOST_CONTRACT_UNVERIFIED',
}

def recovery_category(detail):
    if not isinstance(detail,str):return 'UNCLASSIFIED'
    if detail.startswith(('ORIGINAL_RECOVERY_EXCEPTION:','ORIGINAL_SEND_EXCEPTION:')):
        category=detail.split(':',1)[1].split(';',1)[0]
        return category if category in ('TRANSIENT_TRANSPORT_FAILURE','UNCLASSIFIED') else 'UNCLASSIFIED'
    return _RECOVERY_CATEGORIES.get(detail,'UNCLASSIFIED')

def recovery_exception_observation(exc):
    # Never record an exception message, traceback, URL, credential or payload.
    category='TRANSIENT_TRANSPORT_FAILURE' if isinstance(exc,(TimeoutError,ConnectionError)) else 'UNCLASSIFIED'
    return Observation('UNKNOWN',detail='ORIGINAL_RECOVERY_EXCEPTION:'+category)

def recovery_diagnostic(name,observation,action):
    if observation.get('kind')!='UNKNOWN':return None
    return {'action':name,'operation_id':observation.get('id'),'source_revision':action.get('source_revision'),
            'category':recovery_category(observation.get('detail')),
            'original_readback_only':True,'new_effect_authorized':False}


@dataclass(frozen=True)
class Route:
    run: Callable[[dict, dict], Observation]
    effect: str = 'observe'
    # Explicitly registered read-only re-observation; never a mutation replay.
    recover: Callable[[dict, dict], Observation] | None = None


def prepared_host_action(action):
    if action.get('verification_route')=='prepared_host_receipt':return True
    if not isinstance(action.get('host_request'),dict):return False
    from cu40_next_adapters import OWNER_READBACK_ROUTES,owner_readback_spec
    return action.get('verification_route') in OWNER_READBACK_ROUTES and owner_readback_spec(action) is not None


class Runtime:
    def __init__(self, store: Store, owner_current: str, planner, routes: dict[str, Route],
                 *, gate, verifiers=None, acceptance_verifiers=None, acceptance_resolver=None, host_recoverers=None, resume_authorizer=None, route_authorizer=None, host_sender=None, host_source_reader=None, current_host_contract_reader=None, production_admission=None, formal_audit=None, release_verifier=None, trial_verifier=None, installed_revision=None, evidence_refreshers=None, continuation_planner=None, source_hashes_reader=None, work_receipt_reader=None, dependency_projection=None, projection_continuation=None, workers=4, budget_seconds=20):
        if not isinstance(owner_current, str) or not re.fullmatch(r'https://github\.com/[^/\s]+/[^/\s]+/issues/[1-9][0-9]*', owner_current):
            raise ValueError('OWNER_REQUIRED')
        if type(workers) is not int or not 1 <= workers <= 4 or isinstance(budget_seconds,bool) or not 0 < budget_seconds <= 40:
            raise ValueError('BUDGET_INVALID')
        self.isolated=bool(getattr(store,'isolated_only',False))
        self.production_admission=production_admission
        self.formal_audit=formal_audit
        if not callable(getattr(store,'operation_lock',None)) or (not self.isolated and (production_admission is None or production_admission(store,owner_current) is not True)):
            raise Conflict('PRODUCTION_CURRENT_CAS_AND_AUTHORITY_NOT_VERIFIED')
        self.store, self.owner = store, owner_current
        self.product_scope=owner_current==PRODUCT_CURRENT
        self.release_proof=None
        self.trial_proof=None
        self.trial_verifier=trial_verifier
        self.installed_revision=installed_revision
        if trial_verifier is not None and (self.isolated or self.product_scope or release_verifier is not None):
            raise Conflict('TRIAL_AUTHORITY_SCOPE_INVALID')
        if not self.isolated and not self.product_scope:
            # A limited trial is a distinct installed authority, never a CLI
            # flag, input JSON claim, or substitute for an adopted release.
            if trial_verifier is not None:
                self.trial_proof=self._read_trial_authority()
            else:
                proof=release_verifier(owner_current) if callable(release_verifier) else None
                if (not isinstance(proof,Observation) or proof.kind!='OBSERVED'
                        or not isinstance(proof.evidence,str) or not proof.evidence.startswith('https://')
                        or not re.fullmatch(r'[0-9a-f]{40}',str(proof.revision))):
                    raise Conflict('ADOPTED_ENGINE_RELEASE_UNVERIFIED')
                if installed_revision is not None and proof.revision!=installed_revision:raise Conflict('ADOPTED_ENGINE_REVISION_MISMATCH')
                self.release_proof={'evidence':proof.evidence,'source_revision':proof.revision}
        self.planner, self.gate, self.routes = planner, gate, dict(routes)
        self.workers, self.budget_seconds = workers, budget_seconds
        self._live_dispatches=set()
        # Process-local, immutable proof of the last validated mapping chain.
        # Never cache writer authority, observations or the snapshot itself.
        self._validated_mapping_history=None
        self.verifiers = dict(verifiers or {})
        self._owner_comparison_verifier = None
        self._owner_checkpoint_verifier = None
        self._owner_formal_verifier = None
        self._owner_zero_verifier = None
        self._owner_delivery_verifier = None
        self.acceptance_verifiers = dict(acceptance_verifiers or {})
        # Trusted isolated composition only; formal owner bindings are unchanged.
        if acceptance_resolver is not None and (not self.isolated or not callable(acceptance_resolver)):
            raise Conflict('DYNAMIC_ACCEPTANCE_COMPOSITION_INVALID')
        self._acceptance_resolver = acceptance_resolver
        self.host_recoverers = dict(host_recoverers or {})
        self.evidence_refreshers = dict(evidence_refreshers or {})
        self.continuation_planner = continuation_planner
        self.source_hashes_reader = source_hashes_reader
        self.work_receipt_reader = work_receipt_reader
        if dependency_projection is not None and (self.isolated or not callable(dependency_projection)):
            raise Conflict('DEPENDENCY_PROJECTION_COMPOSITION_INVALID')
        self.dependency_projection = dependency_projection
        if projection_continuation is not None and (self.isolated or dependency_projection is None or not callable(projection_continuation)):
            raise Conflict('PROJECTION_CONTINUATION_COMPOSITION_INVALID')
        self.projection_continuation = projection_continuation
        self.resume_authorizer = resume_authorizer
        self.route_authorizer = route_authorizer
        self.host_sender = host_sender
        if host_source_reader is not None and not callable(host_source_reader):
            raise Conflict('HOST_SOURCE_READER_INVALID')
        self.host_source_reader = host_source_reader
        self.current_host_contract_reader=current_host_contract_reader
        if host_sender is not None and (route_authorizer is None or not self.host_recoverers):
            raise Conflict('HOST_SENDER_REQUIRES_AUTHORITY_AND_RECOVERY')

    def _read_trial_authority(self):
        # This callback must independently read the admitted trial inventory,
        # candidate source, comparison conditions, owner and isolation evidence.
        # Its implementation belongs to the trusted installed effect owner.
        proof=self.trial_verifier(self.owner) if callable(self.trial_verifier) else None
        required={'owner_current','trial_id','candidate_revision','goal_digest','comparison_digest','allowed_actions','evidence'}
        if (not isinstance(proof,dict) or set(proof)!=required or proof['owner_current']!=self.owner
                or not isinstance(proof['trial_id'],str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,100}',proof['trial_id'])
                or not re.fullmatch(r'[0-9a-f]{40}',str(proof['candidate_revision']))
                or proof['candidate_revision']!=self.installed_revision
                or not all(isinstance(proof[k],str) and re.fullmatch(r'[0-9a-f]{64}',proof[k]) for k in ('goal_digest','comparison_digest'))
                or not isinstance(proof['evidence'],str) or not proof['evidence'].startswith('https://')
                or not isinstance(proof['allowed_actions'],dict) or not proof['allowed_actions']
                or not all(isinstance(k,str) and k and isinstance(v,str) and re.fullmatch(r'[0-9a-f]{64}',v) for k,v in proof['allowed_actions'].items())):
            raise Conflict('PRE_ADOPTION_TRIAL_AUTHORITY_UNVERIFIED')
        return deepcopy(proof)

    def _trial_state(self,s):
        if self.trial_proof is None:
            if 'trial_authority_digest' in s:raise Conflict('TRIAL_SNAPSHOT_REQUIRES_TRIAL_AUTHORITY')
            return
        if (s.get('trial_authority_digest')!=digest(self.trial_proof)
                or s.get('goal_digest')!=self.trial_proof['goal_digest']
                or any(self.trial_proof['allowed_actions'].get(name)!=digest(action)
                       for name,action in s['goal']['actions'].items())):
            raise Conflict('TRIAL_GOAL_OR_ACTION_OUTSIDE_AUTHORITY')

    def _mission_authority(self):
        if self.trial_proof is not None:
            return {'kind':'PRE_ADOPTION_TRIAL','trial':deepcopy(self.trial_proof)}
        if self.release_proof is not None:return {'release':deepcopy(self.release_proof)}
        return None

    def _load(self):
        return self._validate_snapshot(self.store.load())

    def _validate_snapshot(self,s):
        if not isinstance(s,dict) or not s:
            raise Conflict('STATE_NOT_INITIALIZED')
        if s.get('snapshot_schema')!='cu40-next.snapshot.v2':
            raise Conflict('SNAPSHOT_MIGRATION_REQUIRED')
        if (s.get('engine') != ENGINE or s.get('owner_current') != self.owner
                or s.get('goal', {}).get('scope', {}).get('current') != self.owner
                or s['turn'].get('scope') != s['goal']['scope']
                or s.get('goal_digest') != digest(s['goal_definition'])):
            raise Conflict('SCOPE_OR_GOAL_INVALID')
        g = s['goal']; definition = s['goal_definition']
        mapping_digest=digest(g['actions'])
        if (g['objective'] != definition['objective'] or g['scope'] != definition['scope']
                or list(g['requirements']) != definition['requirement_order']
                or g['requirements'] != definition['requirements']
                or mapping_digest != s.get('mapping_digest',definition['actions_digest'])):
            raise Conflict('GOAL_DRIFT')
        history=s.get('mapping_history')
        if not isinstance(history,list): raise Conflict('MAPPING_HISTORY_INVALID')
        if set(s.get('acceptance_evidence',{}))-set(g['requirements']): raise Conflict('ACCEPTANCE_SCOPE_INVALID')
        if type(s.get('revision')) is not int or s['revision']<0:
            raise Conflict('REVISION_INVALID')
        pending=s['turn'].get('pending_actions',{}); bindings=s['turn'].get('pending_bindings',{})
        if set(pending)!=set(bindings) or len(set(pending.values()))!=len(pending):
            raise Conflict('PENDING_BINDINGS_INVALID')
        for name, identifier in pending.items():
            intent=s['intents'].get(name,{})
            if (name not in g['actions'] or intent.get('id')!=identifier
                    or intent.get('binding')!=bindings[name]
                    or intent.get('payload_digest')!=digest(g['actions'][name])
                    or bindings[name].get('goal_identity')!=s['goal_identity']
                    or intent.get('state') not in ('DISPATCH_INTENT','IN_FLIGHT','UNKNOWN','AI_REQUIRED','AWAIT_ACCEPTANCE')):
                raise Conflict('PENDING_INTENT_INVALID')
        completed=s['turn'].get('completed_actions',[])
        if not isinstance(completed,list) or len(set(completed))!=len(completed): raise Conflict('COMPLETED_ACTIONS_INVALID')
        retired=self._validate_mapping_history(s,mapping_digest,definition['actions_digest'])
        for name in completed:
            if (name not in g['actions'] or name in pending or name in retired or name not in s['intents']
                    or s['intents'][name].get('state')!='OBSERVED' or s['observations'].get(name,{}).get('kind')!='OBSERVED'
                    or s['observations'][name].get('id')!=s['intents'][name].get('id')):
                raise Conflict('COMPLETED_ACTION_EVIDENCE_INVALID')
        for name,intent in s['intents'].items():
            if 'prepared_host' in intent:
                from cu40_next_host_packet import validate_prepared
                validate_prepared(intent['prepared_host'],g['actions'][name],intent,s['turn'])
                if intent.get('host_stage','SEND_INTENT_PERSISTED') not in ('PREPARED_ONLY','SEND_INTENT_PERSISTED','COMMIT_OBSERVED','RUN_LOCATED','RUN_ACTIVE','RUN_ENDED_RECEIPT_PENDING','RECEIPT_VERIFIED_OUTPUT_PENDING','ORIGINAL_OUTPUT_VERIFIED','EVALUATED'):
                    raise Conflict('HOST_STAGE_INVALID')
        transfers=s.get('writer_transfers',[])
        if not isinstance(transfers,list):raise Conflict('WRITER_TRANSFER_HISTORY_INVALID')
        previous=None
        for event in transfers:
            keys={'from_epoch','to_epoch','from_binding_sha256','to_binding_sha256','source_revision','source_sha256','pending_sha256'}
            if (not isinstance(event,dict) or set(event)!=keys
                    or any(type(event[k]) is not int or event[k]<0 for k in ('from_epoch','to_epoch','source_revision'))
                    or event['to_epoch']!=event['from_epoch']+1 or event['source_revision']>=s['revision']
                    or any(not isinstance(event[k],str) or not re.fullmatch(r'[a-f0-9]{64}',event[k]) for k in ('from_binding_sha256','to_binding_sha256','source_sha256','pending_sha256'))
                    or {'revision':event['source_revision'],'sha256':event['source_sha256']} not in s.get('revision_lineage',[])
                    or (previous is not None and (event['from_epoch']!=previous['to_epoch'] or event['from_binding_sha256']!=previous['to_binding_sha256'] or event['source_revision']<=previous['source_revision']))):
                raise Conflict('WRITER_TRANSFER_HISTORY_INVALID')
            previous=event
        self._trial_state(s)
        return s

    def _replay_mapping_history(self,g,history,original_digest):
        """Reconstruct the complete historical chain before caching its proof."""
        additions=[name for item in history for name in item.get('added',[])]
        if len(set(additions))!=len(additions) or set(additions)-set(g['actions']): raise Conflict('MAPPING_HISTORY_INVALID')
        # Legacy history retains every original definition in actions. Compact
        # rebinds preserve the exact prior definition in that same history.
        # Reverse the rebinds to recover the version at original introduction.
        introduced=dict(g['actions'])
        for event in reversed(history):
            if 'dependency_rebindings' not in event:continue
            changes=event['dependency_rebindings']
            if (not isinstance(changes,dict) or not changes or len(event['retired'])!=1 or len(event['added'])!=1):
                raise Conflict('DEPENDENCY_REBIND_HISTORY_INVALID')
            previous,replacement=event['retired'][0],event['added'][0]
            for name,record in changes.items():
                if (name not in introduced or name in (previous,replacement) or not isinstance(record,dict)
                        or set(record)!={'before','after'} or not isinstance(record['before'],dict)
                        or previous not in record['before'].get('depends_on',[])
                        or record['after']!=rebound_dependencies(record['before'],previous,replacement)
                        or introduced[name]!=record['after']):
                    raise Conflict('DEPENDENCY_REBIND_HISTORY_INVALID')
                introduced[name]=record['before']
        initial={name:a for name,a in introduced.items() if name not in additions}
        if digest(initial)!=original_digest: raise Conflict('ORIGINAL_MAPPING_DRIFT')
        retired={name for event in history for name in event.get('retired',[])}
        reconstructed=deepcopy(initial); seen_retired=set(); last_revision=-1
        for event in history:
            event_rev=event.get('revision')
            if (type(event_rev) is not int or not last_revision<event_rev or event.get('before')!=digest(reconstructed)
                    or set(event.get('retired',[]))-set(reconstructed) or set(event.get('retired',[]))&seen_retired):
                raise Conflict('MAPPING_HISTORY_CHAIN_INVALID')
            seen_retired.update(event.get('retired',[]));last_revision=event_rev
            for name,record in event.get('dependency_rebindings',{}).items():
                if name in seen_retired or name not in reconstructed or reconstructed[name]!=record['before']:
                    raise Conflict('DEPENDENCY_REBIND_HISTORY_INVALID')
                reconstructed[name]=record['after']
            reconstructed.update({name:introduced[name] for name in event['added']})
        if reconstructed!=g['actions']:
            raise Conflict('MAPPING_HISTORY_CHAIN_INVALID')
        return frozenset(retired),last_revision

    def _validate_mapping_history(self,s,mapping_digest,original_digest):
        history=s['mapping_history']
        # Both digests are computed from current bytes (not revision number or
        # a persisted cache). Recheck the original definition binding too.
        key=(mapping_digest,original_digest,digest(history))
        cached=self._validated_mapping_history
        if cached is not None and cached[0]==key:
            retired,last_revision=cached[1:]
        else:
            retired,last_revision=self._replay_mapping_history(s['goal'],history,original_digest)
        # These conditions depend on the current snapshot, not just mapping.
        # A same-revision replacement or rollback cannot bypass them.
        if (last_revision>=s['revision'] or
                any(name not in s['turn'].get('blocked_actions',{}) for name in retired)):
            raise Conflict('MAPPING_HISTORY_CHAIN_INVALID')
        self._validated_mapping_history=(key,retired,last_revision)
        return retired

    def _assert_write_authority(self):
        # Only trusted deployment configuration supplies this callback. No
        # admission booleans or caller-provided JSON can enable a writer.
        if not self.isolated and (self.production_admission is None or self.production_admission(self.store,self.owner) is not True):
            raise Conflict('PRODUCTION_CURRENT_CAS_AND_AUTHORITY_NOT_VERIFIED')
        if self.trial_proof is not None and self._read_trial_authority()!=self.trial_proof:
            raise Conflict('PRE_ADOPTION_TRIAL_AUTHORITY_CHANGED')

    def _save(self, s, expected):
        self._assert_write_authority()
        self._trial_state(s)
        n = deepcopy(s); n['revision'] = expected + 1
        previous=self.store.load()
        if previous.get('revision')!=expected: raise Conflict('CAS_CONFLICT')
        n['revision_lineage']=[*previous.get('revision_lineage',[]), {'revision':expected,'sha256':digest(previous)}]
        if not self.isolated and n['phase']=='ACTIVE' and previous['phase']!='ACTIVE':
            n['projection_release_floor']=n['revision']
        update_progress_slots(previous,n)
        self.store.cas(expected, n)
        return n

    def start(self, goal, turn):
        digest(goal); digest(turn) # strict JSON: reject non-finite values
        if goal.get('scope', {}).get('current') != self.owner or turn.get('scope') != goal['scope']:
            raise Conflict('SCOPE_INVALID')
        if self.gate(turn) != 'PASS':
            raise Conflict('START_GATE_DENIED')
        # No supplied VERIFIED flag is accepted as new runtime evidence.
        if any(not isinstance(x, dict) or x.get('status') not in ('MISSING', 'UNKNOWN') or x.get('evidence') or x.get('revision') for x in goal['requirements'].values()) or goal.get('outcomes') or goal.get('previous'):
            raise Conflict('PREEXISTING_ACCEPTANCE_REQUIRES_VERIFIED_IMPORT')
        if turn.get('pending_actions') or turn.get('completed_actions') or turn.get('pending_bindings') or turn.get('blocked_actions'):
            raise Conflict('USE_RECOVER_FOR_EXISTING_GOAL')
        p = self.planner(turn, goal)
        if p['scope_reprojection_required'] or p['goal_identity_changed']:
            raise Conflict('SCOPE_INVALID')
        definition = {'objective': goal['objective'], 'scope': deepcopy(goal['scope']),
                      'requirements': deepcopy(goal['requirements']), 'requirement_order': list(goal['requirements']), 'actions_digest': digest(goal['actions'])}
        new = dict(engine=ENGINE, snapshot_schema='cu40-next.snapshot.v2', owner_current=self.owner, revision=0,
                   goal_identity=p['goal_identity'], goal=deepcopy(goal), turn=deepcopy(turn),
                   goal_definition=definition, goal_digest=digest(definition),
                   phase='ACTIVE', intents={}, candidates={}, observations={}, mapping_digest=digest(goal['actions']),
                   mapping_history=[], acceptance_evidence={}, acceptance_history=[], acceptance_status={}, revision_lineage=[], metrics={'mechanical_operations': 0, 'gpt_claims':0, 'gpt_submissions':0, 'reconciliations':0, 'mechanical_seconds':0.0})
        if not self.isolated:new['projection_release_floor']=0
        if self.trial_proof is not None:new['trial_authority_digest']=digest(self.trial_proof)
        self._trial_state(new)
        current = self.store.load()
        if current:
            s = self._load()
            if s['goal_digest'] != new['goal_digest']:
                raise Conflict('EXISTING_GOAL_DIFFERENT')
            return self.status()
        self._assert_write_authority()
        self.store.cas(-1, new)
        return self.status()

    def _projection(self,s):
        goal=deepcopy(s['goal'])
        for key,proof in s.get('acceptance_evidence',{}).items():
            goal['requirements'][key].update(status='VERIFIED',evidence=proof['evidence'],revision=proof['revision'])
        return goal

    def _plan(self, s):
        p = self.planner(s['turn'], self._projection(s))
        if p['goal_identity'] != s['goal_identity'] or p['scope_reprojection_required'] or p['goal_identity_changed']:
            raise Conflict('PLANNER_SCOPE_DRIFT')
        # The adopted Planner intentionally treats all missing requirements
        # with no *unfinished* action as uncovered. In this controller an
        # observed work item is distinct from independent acceptance. Preserve
        # the original diagnostic, but identify completed-only proof gaps so
        # they cannot block a disjoint, valid replan or trigger redundant work.
        retired={name for ev in s.get('mapping_history',[]) for name in ev['retired']}
        completed=set(s['turn'].get('completed_actions',[]))
        stale=set(p['stale_completed_actions'])|set(p['reopen_completed_actions'])
        acceptance_wait=[]; mapping_gaps=[]
        for key in p['missing_requirements']:
            linked={name for name,a in s['goal']['actions'].items() if key in a['requirements'] and name not in retired}
            if (linked and linked<=completed and not linked&stale and key not in p['evidence_review_required']
                    and all(s['observations'].get(name,{}).get('kind')=='OBSERVED' for name in linked)):
                acceptance_wait.append(key)
            elif not linked or key in p['unmapped_requirements']:mapping_gaps.append(key)
        return {**p,'acceptance_pending_requirements':acceptance_wait,'actual_mapping_gaps':mapping_gaps,
                'active_dependency_issues':{k:v for k,v in p['dependency_issues'].items() if k not in retired}}

    def _continuation_review(self,s,p,*,packets,mechanical,machine_blocked):
        """No ready work is not proof of exhaustion; preserve both diagnostics."""
        if s['phase']!='ACTIVE':return None
        # Dependency-ready is not executable when the actual owner route or
        # capability is missing. Use the same executable work as _status.
        if packets or mechanical:return None
        if not p['missing_requirements'] and not p['pending_actions']:return None
        retired={n for h in s['mapping_history'] for n in h['retired']}
        active=[n for n in s['goal']['actions'] if n not in retired and n not in s['turn'].get('completed_actions',[])]
        # Do not claim all active steps blocked merely because dependencies wait.
        return {'kind':'CONTINUATION_REVIEW_REQUIRED','goal_identity':s['goal_identity'],
                'owner_current':self.owner,'snapshot_revision':s['revision'],
                'missing_requirements':list(p['missing_requirements']),
                'actual_mapping_gaps':list(p['actual_mapping_gaps']),
                'active_dependency_issues':deepcopy(p['active_dependency_issues']),
                'acceptance_pending_requirements':list(p['acceptance_pending_requirements']),
                'active_unfinished_actions':active,'pending_actions':deepcopy(p['pending_actions']),
                'current_evidence_gaps':[gap for n in active for gap in self._current_evidence_gaps(s,n)],
                'raw_planner_replan_needed':p['replan_needed'],
                'mechanical_blocked':deepcopy(machine_blocked),
                'recovery_diagnostics':[d for n in p['pending_actions'] if (d:=recovery_diagnostic(n,s['observations'].get(n,{}),s['goal']['actions'][n]))],
                'parallel_execution_evidence_gaps':measured_work(s)['unverified_execution_actions'],
                'formal_plan_review_required':True,'all_independent_work_blocked':'NOT_ESTABLISHED',
                'next_operation':'review_formal_plan_then_replan_or_refresh_original_evidence',
                'gpt_review_packet':{'operation':'replan','expected_revision':s['revision'],'goal_identity':s['goal_identity'],
                    'inputs':{'add_actions':'new evidence-bound independent actions','retire_actions':'only superseded unstarted actions or stale observations','reason':'actual change or uncovered work','evidence':'existing plan/source/evidence locator',
                              'mechanical_blocked':deepcopy(machine_blocked)},
                    'must_execute':'Submit the scoped replan through the normal entry and advance; no completion assertion.'},
                'instruction':'Compare original plan, evidence applicability, active dependency closure and failed methods. Add only genuinely independent missing work or record the precise external admission/evidence condition. Never resend an unknown effect.'}

    def status(self):
        return self._status(self._load())

    def _status(self,s,*,fresh_verified_digest=None):
        p = self._plan(s)
        packets=self._packets(s,p)
        # An already submitted candidate is not another GPT work reservation.
        # Project only the exact operation for explicit independent readback;
        # neither candidate bytes nor an effect/authorization crosses this view.
        reconcile_candidates=[]
        if s['phase']=='ACTIVE':
            for name,identifier in s['turn'].get('pending_actions',{}).items():
                i=s['intents'][name];a=s['goal']['actions'][name];c=s['candidates'].get(name)
                if (i['state']!='AWAIT_ACCEPTANCE' or c is None
                        or not callable(self.verifiers.get(a.get('verification_route')))
                        or any(i.get(k) is True for k in ('owner_comparison_readback_only','owner_checkpoint_readback_only','owner_formal_readback_only','owner_zero_readback_only','owner_delivery_readback_only'))):continue
                identity={'operation_id':identifier,'goal_identity':s['goal_identity'],'action_digest':i['payload_digest']}
                if any(c.get(k)!=v for k,v in identity.items()):continue
                reconcile_candidates.append({'action':name,'stage':'RECONCILE_EXISTING_CANDIDATE',
                    'snapshot_revision':s['revision'],'candidate_identity':identity})
        mechanical=[name for name in p['ready_actions'] if name not in s['intents']
            and (self._mechanical_allowed(s,name,self.routes.get(s['goal']['actions'][name].get('runtime_route')),'claim')
                 or (self._owner_host_auto(s['goal']['actions'][name]) and self._packet_allowed(s,name) and not self._machine_gap(s,name)))]
        machine_blocked={n:gap for n in dict.fromkeys(p['ready_actions']+list(p['pending_actions'])) if (gap:=self._machine_gap(s,n))}
        review=self._continuation_review(s,p,packets=packets,mechanical=mechanical,machine_blocked=machine_blocked)
        # Only finish supplies a freshly audited, exact persisted snapshot.
        # A later status call has no such transient receipt and must revalidate.
        formal_complete=(not self.isolated and s['phase']=='VERIFIED_COMPLETE'
                         and fresh_verified_digest is not None and digest(s)==fresh_verified_digest)
        if not formal_complete: formal_complete=self._formal_complete(s)
        trial_authority_current=True
        if self.trial_proof is not None and s['phase']!='VERIFIED_COMPLETE':
            try:self._assert_write_authority()
            except Exception:trial_authority_current=False
        if s['phase']=='MASTER_PAUSED': disposition='MASTER_PAUSED'; packets=[]
        elif s['phase']=='ISOLATED_COMPLETE': disposition='ISOLATED_COMPLETE'; packets=[]
        elif s['phase']=='VERIFIED_COMPLETE': disposition='VERIFIED_COMPLETE' if formal_complete else 'FORMAL_PROOF_REVALIDATION_REQUIRED'; packets=[]
        elif not trial_authority_current: disposition='TRIAL_AUTHORITY_RECHECK_REQUIRED'; packets=[]
        elif mechanical: disposition='READY'
        elif packets: disposition='AI_REQUIRED'
        elif review: disposition='CONTINUATION_REVIEW_REQUIRED'
        elif p['pending_actions']: disposition='WAIT_OR_RECONCILE'
        else: disposition='REPLAN_OR_ACCEPTANCE_AUDIT_REQUIRED'
        return dict(schema_version='cu40-next.status.v1',engine_version=ENGINE, owner_current=self.owner,
                    goal_identity=s['goal_identity'], snapshot_revision=s['revision'], phase=s['phase'],
                    disposition=disposition, ready_actions=p['ready_actions'], pending_actions=p['pending_actions'],
                    missing_requirements=p['missing_requirements'], blocked=p['blocked_actions'],
                    mechanical_blocked=machine_blocked,
                    next_packet=packets, reconcile_candidates=reconcile_candidates, parallel_plan=plan_view(s,p,packets,mechanical,self.workers,mechanical_blocked=machine_blocked,live_dispatches=frozenset(self._live_dispatches),isolated=self.isolated), replan_required=bool(review or p['actual_mapping_gaps'] or p['active_dependency_issues'] or p['evidence_review_required'] or p['stalled_actions'] or p['unmapped_actions'] or p['out_of_scope_actions']),
                    continuation_review=review, raw_planner_replan_required=p['replan_needed'],
                    planner_diagnostics={k:deepcopy(p[k]) for k in ('unmapped_requirements','unmapped_actions','dependency_issues','out_of_scope_actions','stalled_actions','reopen_completed_actions','stale_completed_actions','evidence_review_required','deferred_method_alternatives','unknown_pending_resources','next_action','acceptance_pending_requirements','actual_mapping_gaps','active_dependency_issues')},
                    acceptance_evidence=deepcopy(s.get('acceptance_evidence',{})), acceptance_status=deepcopy(s.get('acceptance_status',{})), isolated_complete=s['phase']=='ISOLATED_COMPLETE',
                    evidence_refs=[dict(action=name,kind=o['kind'],evidence=o['evidence'],revision=o['revision'],operation_id=o['id'],observed_at=o['observed_at'],**({'recovery_diagnostic':recovery_diagnostic(name,o,s['goal']['actions'][name])} if o['kind']=='UNKNOWN' and name in s['turn']['pending_actions'] else {}))
                        for name,o in s['observations'].items()],metrics=self._metrics(s),
                    stop_reason=('SCOPE_CORRECTION_REQUIRES_AUTHORIZED_HANDOFF' if s.get('scope_correction') else 'MASTER_INTERRUPT') if s['phase']=='MASTER_PAUSED' else None,
                    scope_correction_pending=bool(s.get('scope_correction')), 
                    verified_complete=formal_complete,
                    completion_scope='ISOLATED_TEST' if self.isolated else ('PRODUCT_ACCEPTANCE' if self.product_scope else ('PRE_ADOPTION_TRIAL' if self.trial_proof is not None else 'MISSION_ACCEPTANCE')),
                    trial_acceptance_verified=formal_complete and self.trial_proof is not None,
                    trial_id=self.trial_proof['trial_id'] if self.trial_proof is not None else None,
                    product_acceptance_verified=formal_complete and self.product_scope and not self.isolated,
                    execution_contract={'snapshot_is_point_in_time':True,'refresh_before_mutation':True,'late_results':'SAME_INTENT_CAS_ONLY','worker_limit':self.workers},
                    scope_drain={'original_pending':deepcopy(s['scope_correction']['original_pending']), 'remaining':deepcopy(s['turn'].get('pending_actions',{})), 'ready_for_handoff_review':not bool(s['turn'].get('pending_actions')),'new_writer_activated':False} if s.get('scope_correction') else None,
                    unresolved_intents=[k for k,v in s['intents'].items() if v['state'] in ('DISPATCH_INTENT','IN_FLIGHT','UNKNOWN')],
                    awaiting_acceptance=[k for k,v in s['intents'].items() if v['state']=='AWAIT_ACCEPTANCE'],
                    host_progress={k:{**v.get('host_progress',{}),'stage':v.get('host_stage','SEND_INTENT_PERSISTED'),'request_id':v['prepared_host']['request_id'],'preflight_diagnostic':v.get('preflight_diagnostic')} for k,v in s['intents'].items() if 'prepared_host' in v})

    @staticmethod
    def _mission_binding(s):
        return digest({k:s[k] for k in ('owner_current','goal_identity','goal_digest','mapping_digest','acceptance_evidence','observations','acceptance_status')})

    @staticmethod
    def _requirement_applicability(s,key,requirement):
        retired={name for event in s['mapping_history'] for name in event['retired']}
        linked={name for name,a in s['goal']['actions'].items() if key in a['requirements'] and name not in retired}
        return linked,digest([requirement,{name:s['goal']['actions'][name] for name in sorted(linked)}, {name:s['observations'].get(name) for name in sorted(linked)}])

    def _acceptance_for(self,s):
        if self._acceptance_resolver is None:return self.acceptance_verifiers
        try: resolved=self._acceptance_resolver(deepcopy(s))
        except Exception: return self.acceptance_verifiers
        if (not isinstance(resolved,dict) or set(resolved)-set(s['goal']['requirements'])
                or set(resolved)&set(self.acceptance_verifiers) or any(not callable(v) for v in resolved.values())):
            return self.acceptance_verifiers
        return {**self.acceptance_verifiers,**resolved}

    def _mission_complete(self,s):
        proof=s.get('mission_completion')
        authority=self._mission_authority()
        if (authority is None or not isinstance(proof,dict)
                or proof!={**authority,'binding_sha256':self._mission_binding(s),'evaluated_revision':s['revision']-1}
                or set(self.acceptance_verifiers)!=set(s['goal']['requirements'])
                or set(s['acceptance_evidence'])!=set(s['goal']['requirements'])
                or set(s['acceptance_status'])!=set(s['goal']['requirements'])
                or any(v!='VERIFIED' for v in s['acceptance_status'].values())):return False
        p=self._plan(s)
        if any(p[k] for k in ('missing_requirements','pending_actions','unmapped_requirements','unmapped_actions','evidence_review_required','stale_completed_actions','out_of_scope_actions')):return False
        evaluated=deepcopy(s);evaluated['revision']-=1;evaluated['phase']='ACTIVE';evaluated.pop('mission_completion',None)
        retired={name for event in s['mapping_history'] for name in event['retired']}
        completed=set(s['turn'].get('completed_actions',[]))
        if set(s['goal']['actions'])-completed-retired:return False
        if any(self._current_evidence_gaps(s,n) for n in s['goal']['actions'] if n not in retired):return False
        for key,requirement in s['goal']['requirements'].items():
            linked,applicability=self._requirement_applicability(s,key,requirement)
            if not linked or linked-completed:return False
            o=self.acceptance_verifiers[key](deepcopy(requirement),deepcopy(evaluated))
            if (not isinstance(o,Observation) or o.kind!='OBSERVED' or not o.evidence or not o.revision
                    or s['acceptance_evidence'][key]!={'evidence':o.evidence,'revision':o.revision,'detail':o.detail,'applicability':applicability}):return False
        return True

    def _formal_complete(self,s):
        if self.isolated or s['phase']!='VERIFIED_COMPLETE':return False
        try:
            self._assert_write_authority()
            retired={n for event in s['mapping_history'] for n in event['retired']}
            if any(self._current_evidence_gaps(s,n) for n in s['goal']['actions'] if n not in retired):return False
            if not self.product_scope:return self._mission_complete(s)
            return self.formal_audit is not None and self.formal_audit.validate_proof(s,s.get('formal_proof')) is True
        except Exception:return False

    @staticmethod
    def _timed_verification(verifier,*args):
        # Measure the actual worker callback, not GPT reasoning time or a
        # timestamp supplied by a candidate. Monotonic duration survives a
        # wall-clock correction; overlap is only a local wall-clock estimate.
        start=time.monotonic();a=datetime.now(timezone.utc).isoformat()
        try:result=verifier(*args)
        except Exception as exc:result=recovery_exception_observation(exc)
        return result,{'started_at':a,'ended_at':datetime.now(timezone.utc).isoformat(),
                       'elapsed_seconds':round(time.monotonic()-start,6)}

    @staticmethod
    def _metrics(s):
        metrics=deepcopy(s['metrics']);events=[];active=0.0
        for observation in s['observations'].values():
            if not observation.get('started_at'):continue
            a=datetime.fromisoformat(observation['started_at']).timestamp();b=datetime.fromisoformat(observation['observed_at']).timestamp()
            if b<a:continue
            events.extend([(a,1),(b,-1)]);active+=b-a
        parallel=0.0;occupied=0;last=None
        for at,delta in sorted(events):
            if last is not None and occupied>=2:parallel+=at-last
            occupied+=delta;last=at
        verification_events=[];verification_seconds=0.0;verification_count=0
        for observation in s['observations'].values():
            interval=observation.get('verification_interval')
            if not interval:continue
            a=datetime.fromisoformat(interval['started_at']).timestamp();b=datetime.fromisoformat(interval['ended_at']).timestamp()
            verification_count+=1;verification_seconds+=interval['elapsed_seconds']
            if b>=a:verification_events.extend([(a,1),(b,-1)])
        verification_overlap=0.0;occupied=0;last=None
        for at,delta in sorted(verification_events):
            if last is not None and occupied>=2:verification_overlap+=at-last
            occupied+=delta;last=at
        metrics.update(verification_observed_count=verification_count,
            verification_observed_worker_seconds=round(verification_seconds,6),
            verification_observed_overlap_seconds=round(verification_overlap,6),
            verification_timing_basis='latest persisted independent candidate verifier intervals; prior attempts without timing UNKNOWN; not GPT reasoning',
            gpt_parallel_implementation_seconds=None)
        metrics.update(mechanical_observed_worker_seconds=round(active,6),mechanical_observed_overlap_seconds=round(parallel,6),
            timing_basis='local UTC observation intervals; not cross-Host or GPT reasoning parallelism',
            native_tool_roundtrips=None,master_interventions=None,actual_cost=None,
            actual_tool_work=measured_work(s))
        return metrics

    def _mechanical_allowed(self,s,name,route,stage):
        action=s['goal']['actions'][name]
        if not self._packet_allowed(s,name) or route is None or route.effect!=action['effect']:return False
        if action['effect']=='observe':return True
        if action['effect']!='mutate' or self.route_authorizer is None:return False
        # A trusted registered route may execute only its exact admitted effect.
        # The callback is installed by the owning runtime, not supplied by GPT.
        return self.route_authorizer(stage,deepcopy(action),deepcopy(s['intents'].get(name)),deepcopy(s['turn'])) is True

    def _current_evidence_gaps(self,s,name):
        action=s['goal']['actions'][name];refs=action.get('current_evidence_dependencies',[])
        if not refs:return []
        if not isinstance(refs,list) or not set(refs)<=set(action['depends_on']) or not callable(self.source_hashes_reader):
            return [{'action':name,'reason':'CURRENT_EVIDENCE_READER_OR_MAPPING_UNVERIFIED'}]
        try:current=self.source_hashes_reader()
        except Exception:return [{'action':name,'reason':'CURRENT_SOURCE_READBACK_UNAVAILABLE'}]
        missing=[]
        for ref in refs:
            obs=s['observations'].get(ref,{});proof=obs.get('progress',{})
            if (obs.get('kind')!='OBSERVED' or ref not in s['turn'].get('completed_actions',[]) or proof.get('scope')!='LOCAL_REVALIDATION_NOT_FORMAL_ACCEPTANCE'
                    or proof.get('source')!=current or proof.get('unresolved_actions')):
                missing.append({'action':name,'evidence_action':ref,'reason':'CURRENT_EVIDENCE_REVALIDATION_REQUIRED'})
        return missing

    def _dependency_release_binding(self,s,name):
        """Bind only the exact action and completed dependency closure.
        
        A different revision caused by independent work does not invalidate
        an unchanged dependency, but a changed mapping or observation does.
        """
        action=s['goal']['actions'][name]
        deps=action.get('depends_on',[])
        return digest({'goal':s['goal_identity'],'phase':s['phase'],'action':action,
                       'dependencies':{n:{'mapping':s['goal']['actions'].get(n),
                           'observation':s['observations'].get(n),
                           'completed':n in s['turn'].get('completed_actions',[]),
                           'blocked':s['turn'].get('blocked_actions',{}).get(n)} for n in deps}})

    @staticmethod
    def _projection_independent(action):
        # Unknown or write-capable effects and new Host sends are never released
        # by the degraded read-only continuation path.
        return (action.get('effect')=='observe' and not action.get('depends_on')
                and not action.get('current_evidence_dependencies') and not action.get('host_request')
                and not action.get('owner_readback') and not action.get('owner_delivery_parent'))

    def _projection_continuation_admitted(self,s,error):
        if (self.projection_continuation is None or s.get('phase')!='ACTIVE'
                or not (isinstance(error,OSError) or (isinstance(error,Conflict) and str(error) in
                    ('CURRENT_PROJECTION_UNRESOLVED','CURRENT_PROJECTION_READBACK_MISMATCH',
                     'CURRENT_SNAPSHOT_READBACK_MISMATCH','CURRENT_PROJECTION_IN_PROGRESS','CURRENT_BODY_CHANGED')))):
            return False
        try:
            self._assert_write_authority()
            return self.projection_continuation(deepcopy(s)) is True
        except (RuntimeError,ValueError,OSError,KeyError,TypeError,AttributeError):
            return False

    def _projection_exact(self,s):
        if self.dependency_projection is None:return True
        try:
            self._assert_write_authority()
            receipt=self.dependency_projection()
            p=receipt.get('projection',{})
            return (receipt.get('readback_verified') is True
                    and p.get('owner_current')==self.owner
                    and p.get('goal_identity')==s['goal_identity']
                    and p.get('revision')==s['revision']
                    and p.get('snapshot_sha256')==digest(s)
                    and p.get('phase')==s['phase'])
        except (RuntimeError,ValueError,OSError,KeyError,TypeError,AttributeError):
            return False

    def _dependency_projected(self,s,name):
        """Require exact publication for dependencies and protected effects."""
        if self.dependency_projection is None or self._projection_independent(s['goal']['actions'][name]):
            return True
        try:
            self._assert_write_authority()
            receipt=self.dependency_projection()
            p=receipt.get('projection',{})
            return (receipt.get('readback_verified') is True
                    and p.get('owner_current')==self.owner
                    and p.get('goal_identity')==s['goal_identity']
                    and p.get('revision')==s['revision']
                    and p.get('snapshot_sha256')==digest(s)
                    and p.get('phase')==s['phase']
                    and self._dependency_release_binding(self._load(),name)==self._dependency_release_binding(s,name))
        except (RuntimeError,ValueError,OSError,KeyError,TypeError,AttributeError):
            return False

    def _packet_allowed(self,s,name):
        action=s['goal']['actions'][name]
        if self._current_evidence_gaps(s,name):return False
        if action['owner_current']!=self.owner or action['intent']!=s['goal']['scope']['intent']:
            return False
        if self.trial_proof is not None:
            try:
                self._trial_state(s)
            except Exception:return False
        if action['effect']=='mutate' and (s['turn'].get('mutation_scope')=='read_only' or self.gate(s['turn'])!='PASS'):
            return False
        return True

    @staticmethod
    def _packet_mapping(action):
        # The persisted action retains the exact payload; the GPT packet only
        # exposes fields required to perform the work and correlate its result.
        fields=('requirements','depends_on','resources','owner_current','intent','effect','runtime_route',
                'source_path','source_revision','source_blob','verification_route','method','method_choice',
                'retry_context','description','expected_tests','required_ci','request_id','run_id','current_evidence_dependencies','work_kind','work_paths','owner_readback','owner_delivery_parent','owner_trial')
        result={k:deepcopy(action[k]) for k in fields if k in action}
        if isinstance(action.get('host_request'),dict):
            spec=action['host_request'];target=spec.get('draft',{}).get('bounded_host_request',{})
            result['host_request']={'language':spec.get('language'),'source_sha256':spec.get('source_sha256'),
                'target':{k:target[k] for k in ('repository','host_target','repo_sha','command_id','parallel_resources') if k in target}}
        return result

    def _machine_gap(self, s, name):
        """Distinguish an absent mechanical capability from real AI work."""
        from cu40_next_adapters import OWNER_READBACK_ROUTES,owner_product_pair_role
        a=s['goal']['actions'][name]; i=s['intents'].get(name,{})
        if prepared_host_action(a):
            if a.get('owner_host_source_ref') is not None or not self.isolated:
                if not callable(self.host_source_reader):return 'OWNER_HOST_SOURCE_READER_UNCONNECTED'
                if not a.get('owner_host_source_ref'):return 'OWNER_HOST_SOURCE_REFERENCE_UNBOUND'
                if self.host_sender is None or a.get('verification_route') not in self.host_recoverers:return 'OWNER_HOST_TRANSPORT_UNCONNECTED'
                if i.get('preflight_diagnostic'):return 'HOST_PREFLIGHT_REVALIDATION_REQUIRED'
                if i.get('host_prepare_diagnostic'):return i['host_prepare_diagnostic']
            return None
        if a.get('runtime_route') is not None:
            route=self.routes.get(a['runtime_route'])
            if route is None or route.effect!=a['effect']:return 'MECHANICAL_ROUTE_UNCONNECTED'
            if not self._mechanical_allowed(s,name,route,'claim'):return 'MECHANICAL_ROUTE_NOT_ADMITTED'
        if a.get('verification_route') in OWNER_READBACK_ROUTES and a.get('runtime_route') is None:
            # Exact original product pairs must remain available to the
            # owner-only reservation path, including authorized isolated
            # comparison runs. An ordinary GPT claim would occupy that same
            # identity and prevent the independent original reconciliation.
            if not self.isolated or (self.route_authorizer is not None and owner_product_pair_role(s,name) is not None):
                return 'OWNER_ORIGINAL_MAPPING_UNBOUND'
        return None

    def _owner_host_auto(self, action):
        return (prepared_host_action(action) and bool(action.get('owner_host_source_ref'))
                and callable(self.host_source_reader) and self.host_sender is not None
                and action.get('verification_route') in self.host_recoverers)

    def _claim_owner_prepare(self, attempted):
        """Reserve one existing operation for a worker, without reading source."""
        for _ in range(5):
            s=self._load()
            if s['phase']!='ACTIVE':return None
            p=self._plan(s)
            names=list(dict.fromkeys(list(s['turn'].get('pending_actions',{}))+p['ready_actions']))
            for name in names:
                a=s['goal']['actions'][name];i=s['intents'].get(name)
                if not self._owner_host_auto(a) or not self._packet_allowed(s,name):continue
                if i and (i['state']!='AI_REQUIRED' or i.get('prepared_host')):continue
                if ('prepare',name) in attempted:continue
                if not self._dependency_projected(s,name):continue
                if self.route_authorizer('host-prepare',deepcopy(a),deepcopy(i),deepcopy(s['turn'])) is not True:continue
                if i is None or not i.get('mechanical_prepare'):
                    if i is None:i=self._intent(s,name,p,'AI_REQUIRED')
                    i['mechanical_prepare']=True
                    s['metrics']['mechanical_prepare_claims']=s['metrics'].get('mechanical_prepare_claims',0)+1
                    try:self._save(s,s['revision'])
                    except Conflict:break
                return name,deepcopy(i),deepcopy(a)
            else:return None
        return None

    def _prepare_owner_host(self,name,intent,action,deadline):
        """Read under the existing operation lock; retry only local CAS."""
        diagnostic=None
        try:
            with self.store.operation_lock(intent['id']) as acquired:
                if not acquired or time.monotonic()>=deadline:return False
                s=self._load();i=s['intents'].get(name)
                if s['phase']!='ACTIVE' or i!=intent or i.get('prepared_host'):return False
                self._assert_write_authority()
                if self.route_authorizer('host-prepare',deepcopy(action),deepcopy(i),deepcopy(s['turn'])) is not True:return False
                source=self.host_source_reader(deepcopy(action),deepcopy(i),deadline)
            if time.monotonic()>=deadline:return False
            if not isinstance(source,str) or sha256(source.encode()).hexdigest()!=action['host_request']['source_sha256']:
                diagnostic='OWNER_HOST_SOURCE_DIGEST_UNVERIFIED'
            else:
                for _ in range(5):
                    if time.monotonic()>=deadline:return False
                    latest=self._load();i=latest['intents'].get(name,{})
                    if latest['phase']!='ACTIVE' or i.get('id')!=intent['id'] or i.get('state')!='AI_REQUIRED':return False
                    if i.get('prepared_host'):return True
                    if self.route_authorizer('host-prepare',deepcopy(action),deepcopy(i),deepcopy(latest['turn'])) is not True:return False
                    try:
                        self.prepare_host(latest['revision'],name,source)
                        return True
                    except Conflict as exc:
                        if str(exc) not in ('STALE_REVISION','CAS_CONFLICT','HOST_PREPARE_BUSY'):raise
                return False
        except (Conflict,ValueError,OSError,TypeError,KeyError,RuntimeError):
            if time.monotonic()>=deadline:return False
            diagnostic='OWNER_HOST_SOURCE_OR_PREPARATION_UNVERIFIED'
        # A transient missing original is not terminal and is retried only
        # on the next advance, using the same intent. No source is exposed.
        for _ in range(3):
            latest=self._load();i=latest['intents'].get(name,{})
            if i.get('id')!=intent['id'] or i.get('prepared_host') or i.get('state')!='AI_REQUIRED':return False
            if i.get('host_prepare_diagnostic')==diagnostic:return False
            i['host_prepare_diagnostic']=diagnostic
            try:self._save(latest,latest['revision']);return False
            except Conflict:continue
        return False

    def _packets(self, s, p, *, skip_unclaimed=(), exclude_dependent=False):
        packets=[]
        remaining=max(0,CHAT_LANE_LIMIT-sum(i['state']=='AI_REQUIRED' and not i.get('mechanical_prepare') for i in s['intents'].values()))
        names=list(dict.fromkeys([name for name,i in s['intents'].items() if i['state']=='AI_REQUIRED']+p['ready_actions']))
        for name in names:
            if not self._packet_allowed(s,name): continue
            action=s['goal']['actions'][name]
            route=self.routes.get(action.get('runtime_route'))
            intent=s['intents'].get(name)
            if exclude_dependent and not self._projection_independent(action):continue
            if intent is None and name in skip_unclaimed:continue
            if intent and intent['state']!='AI_REQUIRED': continue
            if self._owner_host_auto(action) or self._machine_gap(s,name):continue
            if intent and intent.get('prepared_host') and action.get('verification_route') in self.host_recoverers and not intent.get('preflight_diagnostic'): continue
            if not intent and self._mechanical_allowed(s,name,route,'claim'): continue
            if self.trial_proof is not None and action['effect']=='mutate':
                if self.route_authorizer is None or self.route_authorizer('trial-gpt-packet',deepcopy(action),deepcopy(intent),deepcopy(s['turn'])) is not True:continue
            if intent is None:
                if remaining<=0:continue
                remaining-=1
            packets.append(dict(action=name, goal_identity=s['goal_identity'], owner_current=self.owner,
                                snapshot_revision=s['revision'], purpose=s['goal']['objective'],
                                action_digest=digest(action), operation_id=intent['id'] if intent else None,
                                claim_required=intent is None, mapping=self._packet_mapping(action),
                                requirements=deepcopy(action['requirements']), dependencies=deepcopy(action['depends_on']),
                                resources=deepcopy(action['resources']), source_revision=action.get('source_revision'),
                                expected_tests=deepcopy(action.get('expected_tests',[])),
                                do_not='No unrelated CU, protected effect, or completion self-certification. Reservation is not authorization.',
                                expected_return='operation_id, goal_identity, action_digest, result; candidate only.',
                                preflight_diagnostic=intent.get('preflight_diagnostic') if intent else None,
                                next_operation=('inspect current Host contract or transport and explicitly revalidate original exact source' if intent['preflight_diagnostic'].endswith(('TARGET_CONTRACT_UNVERIFIED','UNKNOWN')) else 'prepare-host with original exact source') if intent and intent.get('preflight_diagnostic') else None))
        return packets

    def _intent(self,s,name,p,state):
        identifier='next-'+uuid4().hex
        binding={**p['dispatch_bindings'][name], 'id':identifier}
        intent=dict(id=identifier,state=state,binding=binding,
                    payload_digest=digest(s['goal']['actions'][name]),action=name,
                    created_at=datetime.now(timezone.utc).isoformat())
        s['intents'][name]=intent
        s['turn'].setdefault('pending_actions',{})[name]=identifier
        s['turn'].setdefault('pending_bindings',{})[name]=binding
        return intent

    def claim_gpt(self,expected_revision,action,*,_projection_skipped=()):
        s=self._load()
        if s['revision']!=expected_revision: raise Conflict('STALE_REVISION')
        p=self._plan(s)
        if s['phase']!='ACTIVE' or action not in p['ready_actions'] or action in s['intents'] or not self._packet_allowed(s,action):
            raise Conflict('ACTION_NOT_READY')
        mapping=s['goal']['actions'][action]
        if (mapping.get('effect')=='mutate' and mapping.get('verification_route')=='native_effect_readback'
                and mapping.get('work_kind') in ('IMPLEMENTATION_TOOL','DEBUG_TOOL')
                and mapping.get('runtime_route') is None and mapping.get('host_request') is None
                and mapping.get('owner_readback') is None and isinstance(mapping.get('required_ci'),list)):
            from cu40_next_adapters import NATIVE_SOURCE_MAX
            paths=mapping.get('work_paths')
            if (not isinstance(paths,list) or not 1<=len(paths)<=NATIVE_SOURCE_MAX
                    or any(not isinstance(p,str) or not p for p in paths) or len(set(paths))!=len(paths)):
                raise Conflict('NATIVE_MUTATION_WORK_INVENTORY_INVALID')
        # Legacy reservations drain with their original IDs; submitted
        # candidates retain resources but no longer occupy GPT slots.
        if sum(i['state']=='AI_REQUIRED' and not i.get('mechanical_prepare') for i in s['intents'].values())>=CHAT_LANE_LIMIT:
            raise Conflict('GPT_CLAIM_CAPACITY_REACHED')
        if not any(x['action']==action and x['claim_required'] for x in self._packets(s,p,skip_unclaimed=_projection_skipped)):
            # The installed CLI may have returned an independent packet from
            # outside the normal capacity-limited prefix during publication
            # loss. Re-establish the outage and the same prior admission here,
            # never trust a caller-selected skip list or release a write.
            eligible=False
            if self.dependency_projection is not None and self._projection_independent(mapping):
                try:
                    receipt=self.dependency_projection()
                    projected=receipt.get('projection',{}) if isinstance(receipt,dict) else {}
                    if (not isinstance(projected,dict) or receipt.get('readback_verified') is not True
                            or projected.get('revision')!=s['revision'] or projected.get('snapshot_sha256')!=digest(s)):
                        raise Conflict('CURRENT_PROJECTION_READBACK_MISMATCH')
                except (Conflict,OSError) as exc:
                    if self._projection_continuation_admitted(s,exc) is True:
                        eligible=any(x['action']==action and x['claim_required'] for x in
                            self._packets(s,p,skip_unclaimed=_projection_skipped,exclude_dependent=True))
            if not eligible:raise Conflict('NOT_GPT_ACTION')
        if not self._dependency_projected(s,action):raise Conflict('DEPENDENCY_CURRENT_PROJECTION_UNVERIFIED')
        self._intent(s,action,p,'AI_REQUIRED')
        s['metrics']['gpt_claims']=s['metrics'].get('gpt_claims',0)+1
        self._save(s,s['revision']); return self.status()

    def _reserve_ready_gpt(self, deadline):
        """Use the existing GPT claim path before slow independent recovery.

        Reservations are not execution. Replan after each claim to preserve
        pending resource constraints and the existing bounded claim capacity.
        """
        claimed=[]
        for _ in range(CHAT_LANE_LIMIT):
            if time.monotonic()>=deadline:break
            latest=self._load()
            if latest['phase']!='ACTIVE':break
            p=self._plan(latest)
            # Projection-blocked ready rows must not occupy all visible GPT
            # slots ahead of genuinely independent work. Retain planner order,
            # reservation capacity and the exact revision for every attempt.
            skipped=set();chosen=None
            while time.monotonic()<deadline:
                names=[x['action'] for x in self._packets(latest,p,skip_unclaimed=skipped) if x['claim_required']]
                if not names:break
                name=names[0]
                try:
                    if skipped:self.claim_gpt(latest['revision'],name,_projection_skipped=skipped)
                    else:self.claim_gpt(latest['revision'],name)
                except Conflict as exc:
                    if str(exc)=='DEPENDENCY_CURRENT_PROJECTION_UNVERIFIED':
                        skipped.add(name);continue
                    break
                chosen=name;break
            if chosen is None:break
            claimed.append(chosen)
        return claimed

    def _claim(self, s, limit):
        if s['phase']!='ACTIVE':return []
        p=self._plan(s); batch=[]
        # Pending reservations still constrain the adopted Planner's resources,
        # but do not occupy workers. advance holds a separate cross-process slot.
        limit=min(limit,self.workers)
        if limit<=0: return batch
        for name in p['ready_actions']:
            a=s['goal']['actions'][name]; route=self.routes.get(a.get('runtime_route'))
            if name in s['intents'] or not self._mechanical_allowed(s,name,route,'claim'):
                continue
            if len(batch) >= limit: break
            if a['owner_current'] != self.owner or a['intent'] != s['goal']['scope']['intent']:
                continue
            if not self._dependency_projected(s,name):continue
            intent=self._intent(s,name,p,'DISPATCH_INTENT')
            batch.append((name,route,deepcopy(a),deepcopy(intent)))
        if batch: self._save(s,s['revision'])
        return batch

    @staticmethod
    def _invoke(entry, deadline=None):
        name,route,action,intent=entry
        try:
            call_intent=deepcopy(intent)
            if deadline is not None: call_intent['io_deadline_monotonic']=deadline
            result=route.run(action,call_intent)
            return checked_observation(action,intent,result)
        except Exception as exc:
            return Observation('UNKNOWN',detail=type(exc).__name__)

    def _record(self, s, action, intent, result, *, mechanical, verification_interval=None, dispatch_interval=None):
        current=s['intents'].get(action)
        if (current != intent or s['turn']['pending_actions'].get(action)!=intent['id']
                or s['turn']['pending_bindings'].get(action)!=intent['binding']
                or intent['payload_digest']!=digest(s['goal']['actions'][action])):
            raise Conflict('INTENT_OR_BINDING_MISMATCH')
        result=checked_observation(s['goal']['actions'][action],intent,result)
        b=intent['binding']
        if intent.get('prepared_host') and result.kind!='UNKNOWN':
            current['host_stage']='EVALUATED'
            if result.progress: current['host_progress']=deepcopy(result.progress)
        previous=s['observations'].get(action)
        if previous and (previous.get('kind'),previous.get('evidence'),previous.get('revision'),previous.get('detail'))!=(result.kind,result.evidence,result.revision,result.detail):
            s.setdefault('observation_history',[]).append({'action':action,'observation':deepcopy(previous),'superseded_at_revision':s['revision']})
        s['observations'][action]=dict(kind=result.kind,evidence=result.evidence,
            revision=result.revision,detail=result.detail,id=intent['id'], observed_at=datetime.now(timezone.utc).isoformat())
        if result.progress is not None and not intent.get('prepared_host'):
            if len(json.dumps(result.progress,allow_nan=False).encode())>65536:raise Conflict('OBSERVATION_PROGRESS_TOO_LARGE')
            s['observations'][action]['progress']=deepcopy(result.progress)
        if mechanical and intent.get('started_at'):
            s['observations'][action]['started_at']=intent['started_at']
        if dispatch_interval is not None:
            s['observations'][action]['dispatch_interval']=deepcopy(dispatch_interval)
        mapping=s['goal']['actions'][action]
        if result.kind=='OBSERVED' and mapping.get('work_kind') and callable(self.work_receipt_reader):
            try:
                receipt=self.work_receipt_reader(deepcopy(mapping),deepcopy(intent),result)
                evidence=validate_receipt(receipt,mapping,intent,isolated=self.isolated)
            except Exception: evidence=None
            if evidence is not None: s['observations'][action]['work_execution']=evidence
            else: s['observations'][action]['work_execution_status']='UNKNOWN'
        if result.kind!='UNKNOWN' or intent['state'] not in ('AI_REQUIRED','AWAIT_ACCEPTANCE'):
            current['state']=result.kind
        if verification_interval is not None:
            s['observations'][action]['verification_interval']=deepcopy(verification_interval)
        if result.failure_binding is not None:
            s['observations'][action]['failure_binding']=deepcopy(result.failure_binding)
        if result.kind!='UNKNOWN':
            s['turn']['pending_actions'].pop(action);s['turn']['pending_bindings'].pop(action)
            if result.kind=='OBSERVED':
                if action not in s['turn'].setdefault('completed_actions',[]): s['turn']['completed_actions'].append(action)
                outcome=dict(kind='EVIDENCE_VERIFIED',fingerprint=digest([result.evidence,result.revision]),
                             method=b['method'],condition=b['condition'],evidence=result.evidence,revision=result.revision)
            else:
                outcome=dict(kind='FAILURE',fingerprint=digest([result.detail,b['method'],b['condition']]),
                             method=b['method'],condition=b['condition'],evidence=result.evidence,revision=result.revision)
            s['goal'].setdefault('outcomes',{})[action]=outcome
        if mechanical:
            s['metrics']['mechanical_operations']+=1
            key='mechanical_'+result.kind.lower()
            s['metrics'][key]=s['metrics'].get(key,0)+1
        else: s['metrics']['reconciliations']=s['metrics'].get('reconciliations',0)+1
        s['goal']['previous']=self._plan(s)['snapshot']
        return self._save(s,s['revision'])

    def _settle_same_intent(self,action,intent,result,*,mechanical,verification_interval=None,dispatch_interval=None):
        # CAS retry only persists the SAME readback, never repeats the effect.
        for attempt in range(5):
            latest=self._load()
            if latest['intents'].get(action)!=intent:
                if latest['observations'].get(action,{}).get('id')==intent['id']:
                    return False
                raise Conflict('INTENT_CHANGED_DURING_OBSERVATION')
            # Scoped formal results bind the exact snapshot evaluated, not
            # just the still-pending operation. A concurrent state change
            # requires a fresh independent readback; never promote stale proof.
            if (any(intent.get(k) is True for k in ('owner_formal_readback_only','owner_zero_readback_only','owner_delivery_readback_only')) and (result.kind=='OBSERVED' or (intent.get('owner_formal_adoption_only') is True and result.kind=='FAILED'))
                    and (result.progress or {}).get('evaluated_snapshot_sha256')!=digest(latest)):
                return False
            prior=latest['observations'].get(action,{})
            if (result.kind=='UNKNOWN' and prior.get('kind')=='UNKNOWN' and prior.get('id')==intent['id']
                    and (prior.get('detail'),prior.get('evidence'),prior.get('revision'),prior.get('progress'))==(result.detail,result.evidence,result.revision,result.progress)):
                return False
            try:
                self._record(latest,action,intent,result,mechanical=mechanical,verification_interval=verification_interval,dispatch_interval=dispatch_interval)
                return True
            except Conflict:
                if attempt==4: raise
        return False

    def _run_and_settle(self,entry,deadline):
        with self.store.operation_lock(entry[3]['id']) as acquired:
            if not acquired: return False
            return self._dispatch_locked(entry,deadline)

    def _dispatch_locked(self,entry,deadline):
        """Only call under the same persisted operation-ID lock."""
        action,_,_,intent=entry
        if intent['state']!='DISPATCH_INTENT': return False
        # Claim can be settled by a recovery that acquired the lock first.
        for _ in range(5):
            latest=self._load()
            if (latest['intents'].get(action)!=intent or latest['phase']!='ACTIVE'
                    or time.monotonic()>=deadline or not self._mechanical_allowed(latest,action,entry[1],'dispatch')): return False
            if not self._dependency_projected(latest,action):return False
            released=self._dependency_release_binding(latest,action)
            latest['intents'][action]['state']='IN_FLIGHT'
            latest['intents'][action]['started_at']=datetime.now(timezone.utc).isoformat()
            latest['metrics']['mechanical_started']=latest['metrics'].get('mechanical_started',0)+1
            try:
                running=self._save(latest,latest['revision'])['intents'][action]
                break
            except Conflict: continue
        else: return False
        saved=self._load()
        if (saved['intents'].get(action)!=running or saved['phase']!='ACTIVE'
                or time.monotonic()>=deadline or not self._mechanical_allowed(saved,action,entry[1],'dispatch')
                or (self.dependency_projection is not None and self._dependency_release_binding(saved,action)!=released)):return False
        self._assert_write_authority()
        began=time.monotonic_ns();start=datetime.now(timezone.utc).isoformat()
        self._live_dispatches.add(running['id'])
        try:result=self._invoke((entry[0],entry[1],entry[2],running),deadline)
        finally:self._live_dispatches.discard(running['id'])
        dispatch_interval={'started_at':start,'ended_at':datetime.now(timezone.utc).isoformat(),'elapsed_ns':time.monotonic_ns()-began}
        return self._settle_same_intent(action,running,result,mechanical=True,dispatch_interval=dispatch_interval)

    def _pending_task(self,name,intent,action,deadline,*,paused_only=False):
        """Read back only the original intent; never dispatch an unknown effect."""
        with self.store.operation_lock(intent['id']) as acquired:
            if not acquired: return False
            latest=self._load()
            paused=latest['phase']=='MASTER_PAUSED'
            draining=paused and bool(latest.get('scope_correction'))
            if (paused_only and not paused) or (latest['phase']!='ACTIVE' and not paused) or latest['intents'].get(name)!=intent: return False
            if draining and name not in latest['scope_correction']['original_pending']: return False
            unstarted=intent['state']=='DISPATCH_INTENT' or intent.get('host_stage')=='PREPARED_ONLY'
            if paused and unstarted and not draining: return False
            if draining and unstarted:
                # The original effect cannot have started: the dispatch path must
                # persist IN_FLIGHT/SEND_INTENT_PERSISTED before calling it, and
                # we own the same operation lock. Archive the cancellation; this
                # is not successful execution or a verified method failure.
                latest['intents'][name]['state']='CANCELLED_UNSTARTED'
                latest['intents'][name]['cancelled_at']=datetime.now(timezone.utc).isoformat()
                latest['turn']['pending_actions'].pop(name);latest['turn']['pending_bindings'].pop(name)
                self._save(latest,latest['revision']);return True
            route=self.routes.get(action.get('runtime_route'))
            if (not paused and not paused_only and intent['state']=='DISPATCH_INTENT' and route
                    and self._mechanical_allowed(latest,name,route,'dispatch') and time.monotonic()<deadline):
                # Resume the same durable pre-effect intent under the same lock;
                # a recovery callback is irrelevant until an effect may have run.
                return self._dispatch_locked((name,route,deepcopy(action),intent),deadline)
            if any(intent.get(k) is True for k in ('owner_comparison_readback_only','owner_checkpoint_readback_only','owner_formal_readback_only','owner_zero_readback_only','owner_delivery_readback_only')):return False
            candidate=latest['candidates'].get(name)
            verification_interval=None
            send_diagnostic=None
            ctx={**deepcopy(intent),'io_deadline_monotonic':deadline}
            try:
                if intent['state']=='AWAIT_ACCEPTANCE' and candidate and action.get('verification_route') in self.verifiers:
                    if self._current_evidence_gaps(latest,name):return False
                    result,verification_interval=self._timed_verification(self.verifiers[action['verification_route']],deepcopy(action),ctx,deepcopy(candidate['result']))
                elif intent.get('prepared_host') and intent['state']=='AI_REQUIRED' and action.get('verification_route') in self.host_recoverers:
                    if intent.get('host_stage')=='PREPARED_ONLY':
                        if paused or paused_only: return False  # no new effects during Master pause
                        if (self.host_sender is None or self.route_authorizer is None or not self._packet_allowed(latest,name)
                                or self.route_authorizer('host-dispatch',deepcopy(action),deepcopy(intent),deepcopy(latest['turn'])) is not True):
                            return False
                        # Preflight is distinct from authority and occurs before any send intent.
                        # Historical sent/unknown packets still follow original receipt recovery.
                        from cu40_next_preflight import require_host_preflight, classify_preflight
                        current_proof=None
                        try:
                            require_host_preflight(intent['prepared_host'],action)
                            if self.current_host_contract_reader is not None:
                                current_proof=self.current_host_contract_reader(deepcopy(action),ctx)
                                packet=intent['prepared_host']
                                if (not isinstance(current_proof,dict) or current_proof.get('append_only') is not True or current_proof.get('admission_granted') is not False
                                    or current_proof.get('request_id')!=packet['request_id'] or current_proof.get('request_sha256')!=packet['request_sha256']
                                    or not re.fullmatch(r'[a-f0-9]{40}',str(current_proof.get('revision'))) or not re.fullmatch(r'[a-f0-9]{40}',str(current_proof.get('blob')))):
                                    raise Conflict('HOST_CURRENT_CONTRACT_EVIDENCE_INVALID')

                        except (ValueError, RuntimeError, OSError, KeyError, TypeError) as exc:
                            detail='HOST_PREFLIGHT_REQUIRED:'+classify_preflight(exc)
                            previous=intent.get('preflight_diagnostic')
                            if previous==detail:return False
                            latest['intents'][name]['preflight_diagnostic']=detail
                            latest['metrics']['host_preflight_rejections']=latest['metrics'].get('host_preflight_rejections',0)+1
                            self._save(latest,latest['revision']);return True
                        # Retry only the durable local transition under the same
                        # operation lock. Other workers may advance the snapshot;
                        # none may change this operation or cause a second send.
                        for _ in range(5):
                            latest=self._load()
                            if (latest['phase']!='ACTIVE' or latest['intents'].get(name)!=intent
                                    or time.monotonic()>=deadline or not self._packet_allowed(latest,name)
                                    or self.route_authorizer('host-dispatch',deepcopy(action),deepcopy(intent),deepcopy(latest['turn'])) is not True):return False
                            if not self._dependency_projected(latest,name):return False
                            released=self._dependency_release_binding(latest,name)
                            if current_proof is not None:latest['intents'][name]['current_host_contract']=deepcopy(current_proof)
                            latest['intents'][name].pop('preflight_diagnostic',None)
                            latest['metrics']['host_preflight_verified']=latest['metrics'].get('host_preflight_verified',0)+1
                            latest['intents'][name]['host_stage']='SEND_INTENT_PERSISTED'
                            latest['intents'][name]['send_intent_at']=datetime.now(timezone.utc).isoformat()
                            latest['metrics']['host_send_intents']=latest['metrics'].get('host_send_intents',0)+1
                            try:
                                intent=self._save(latest,latest['revision'])['intents'][name];break
                            except Conflict:continue
                        else:return False
                        saved=self._load()
                        if (saved['intents'].get(name)!=intent or saved['phase']!='ACTIVE'
                                or (self.dependency_projection is not None and self._dependency_release_binding(saved,name)!=released)):return False
                        # Check authority again at the actual call boundary. An
                        # intervening pause/denial leaves a conservative unknown.
                        if (time.monotonic()>=deadline or not self._packet_allowed(saved,name) or self.route_authorizer('host-dispatch',deepcopy(action),deepcopy(intent),deepcopy(saved['turn'])) is not True):return False
                        self._assert_write_authority()
                        ctx={**deepcopy(intent),'io_deadline_monotonic':deadline}
                        try: self.host_sender(deepcopy(action),ctx)
                        except Exception as exc: send_diagnostic=recovery_exception_observation(exc)  # original readback only
                    result=self.host_recoverers[action['verification_route']](deepcopy(action),ctx)
                elif intent['state'] in ('UNKNOWN','IN_FLIGHT') and route and route.recover and self._mechanical_allowed(latest,name,route,'recover'):
                    result=route.recover(deepcopy(action),ctx)
                    # Preserve the adopted recovery marker for observations;
                    # a negative proof must keep its exact bound detail.
                    if isinstance(result,Observation) and result.kind=='OBSERVED':
                        result=Observation(result.kind,result.evidence,result.revision,'READ_REOBSERVED:'+result.detail,result.progress)
                else: return False
            except Exception as exc:
                # The existing operation lock and CAS bind this diagnostic to
                # the same intent; a lost authority or changed state still
                # rejects the save through _save/_settle_same_intent.
                result=recovery_exception_observation(exc)
            result=checked_observation(action,intent,result)
            if send_diagnostic is not None and result.kind=='UNKNOWN' and not result.progress and recovery_category(result.detail)=='UNCLASSIFIED':
                # Preserve a stable reader reason only, never arbitrary error text.
                reason=result.detail if isinstance(result.detail,str) and re.fullmatch(r'[A-Z][A-Z_0-9:]{0,100}',result.detail) else 'UNCLASSIFIED'
                result=Observation('UNKNOWN',result.evidence,result.revision,
                    'ORIGINAL_SEND_EXCEPTION:'+recovery_category(send_diagnostic.detail)+';READBACK:'+reason)
            if result.kind=='UNKNOWN' and result.progress and intent.get('prepared_host'):
                progress=result.progress; packet=intent['prepared_host']
                stages={'PREPARED_ONLY':-1,'SEND_INTENT_PERSISTED':0,'COMMIT_OBSERVED':1,'RUN_LOCATED':2,'RUN_ACTIVE':3,'RUN_ENDED_RECEIPT_PENDING':4,'RECEIPT_VERIFIED_OUTPUT_PENDING':5,'ORIGINAL_OUTPUT_VERIFIED':6}
                if (progress.get('request_id')!=packet['request_id'] or progress.get('stage') not in stages
                    or not re.fullmatch(r'[0-9a-f]{40}',str(progress.get('commit_sha','')))
                    or (progress.get('stage')=='ORIGINAL_OUTPUT_VERIFIED' and not re.fullmatch(r'[0-9a-f]{64}',str(progress.get('streams_sha256',''))))
                    or (progress.get('stage')!='COMMIT_OBSERVED' and (type(progress.get('run_id')) is not int or progress['run_id']<=0))):
                    return False
                for _ in range(5):
                    current=self._load(); old=current['intents'].get(name)
                    if old!=intent: return False
                    previous=old.get('host_progress',{})
                    if (previous and (previous.get('commit_sha')!=progress['commit_sha'] or (previous.get('run_id') and previous['run_id']!=progress.get('run_id')))) or stages.get(old.get('host_stage'),0)>stages[progress['stage']]: return False
                    if previous==progress and old.get('host_progress_observation'):
                        # Refresh only from a real repeated read, not a timer.
                        # Immutable stages do not need timestamp-only writes.
                        if progress['stage'] not in ('RUN_LOCATED','RUN_ACTIVE'):return False
                        try:
                            observed=datetime.fromisoformat(old['host_progress_observation']['observed_at'])
                            if 0<=(datetime.now(timezone.utc)-observed).total_seconds()<30:return False
                        except (ValueError,TypeError,KeyError,OverflowError):pass
                    old['host_stage']=progress['stage'];old['host_progress']=deepcopy(progress)
                    # This comes only from the registered recovery reader, not
                    # from a candidate, cursor, send intent or local worker flag.
                    old['host_progress_observation']={'goal_identity':current['goal_identity'],
                        'operation_id':intent['id'],'action_digest':intent['payload_digest'],
                        'observed_at':datetime.now(timezone.utc).isoformat(),
                        'progress_digest':digest(progress)}
                    try: self._save(current,current['revision']);return True
                    except Conflict: continue
                return False
            if result.kind=='UNKNOWN':
                # Retain the original binding; persist a changed unknown diagnostic
                # without repeatedly writing the same observation.
                previous=latest['observations'].get(name,{})
                if previous.get('kind')=='UNKNOWN' and previous.get('detail')==result.detail: return False
                if not result.detail: return False
            return self._settle_same_intent(name,intent,result,mechanical=False,verification_interval=verification_interval)

    def _pending_entries(self,s):
        paused=s['phase']=='MASTER_PAUSED'
        draining=paused and bool(s.get('scope_correction'))
        for name,identifier in s['turn'].get('pending_actions',{}).items():
            i=s['intents'][name]; a=s['goal']['actions'][name]; route=self.routes.get(a.get('runtime_route'))
            if any(i.get(k) is True for k in ('owner_comparison_readback_only','owner_checkpoint_readback_only','owner_formal_readback_only','owner_zero_readback_only','owner_delivery_readback_only')):continue
            if draining:
                if name not in s['scope_correction']['original_pending']:continue
                if i.get('host_stage')=='PREPARED_ONLY' or i['state']=='DISPATCH_INTENT':
                    yield name,deepcopy(i),deepcopy(a);continue
            if paused and (i.get('host_stage')=='PREPARED_ONLY' or i['state']=='DISPATCH_INTENT'):continue
            if i.get('host_stage')=='PREPARED_ONLY' and i.get('preflight_diagnostic'):continue
            refresh_reader=self.evidence_refreshers.get(a.get('verification_route')) or self.evidence_refreshers.get(name)
            if (i['state']=='AWAIT_ACCEPTANCE' and callable(refresh_reader) and s['observations'].get(name,{}).get('kind')=='UNKNOWN'):continue
            if ((i['state']=='AWAIT_ACCEPTANCE' and name in s['candidates'] and a.get('verification_route') in self.verifiers)
                or (i['state']=='AI_REQUIRED' and i.get('prepared_host') and a.get('verification_route') in self.host_recoverers)
                or (not paused and i['state']=='DISPATCH_INTENT' and route and self._mechanical_allowed(s,name,route,'dispatch'))
                or (i['state'] in ('UNKNOWN','IN_FLIGHT') and route and route.recover and self._mechanical_allowed(s,name,route,'recover'))):
                yield name,deepcopy(i),deepcopy(a)

    def _free_worker_slot(self):
        """Lease actual worker capacity, not pending/unknown reservations.

        The existing Store lock primitive is process-scoped and nonblocking.
        A stable owner-specific key prevents concurrent advance calls (including
        separate Runtime instances) from exceeding configured capacity.
        """
        for slot in range(self.workers):
            identifier='next-'+digest(['worker-slot',self.owner,slot])[:32]
            lease=self.store.operation_lock(identifier)
            if lease.__enter__(): return lease
            lease.__exit__(None,None,None)
        return None

    @staticmethod
    def _execute_with_slot(lease,method,*args):
        try:return method(*args)
        finally:lease.__exit__(None,None,None)

    def advance(self, expected_revision, *, max_operations=12, auto_finish=True, recover_pending=True, paused_only=False, _allow_continuation=True, _deadline=None, _attempted=None):
        s=self._load()
        if s['revision']!=expected_revision: raise Conflict('STALE_REVISION')
        if type(max_operations) is not int or not 1<=max_operations<=50: raise ValueError('OPERATION_BUDGET_INVALID')
        paused_only=paused_only or s['phase']=='MASTER_PAUSED'
        if paused_only and s['phase']!='MASTER_PAUSED':raise Conflict('NOT_MASTER_PAUSED')
        if s['phase'] not in ('ACTIVE','MASTER_PAUSED'): return self.status()
        start=time.monotonic();deadline=min(start+self.budget_seconds,_deadline) if _deadline is not None else start+self.budget_seconds;count=0;active={};attempted=set() if _attempted is None else _attempted
        pool=ThreadPoolExecutor(max_workers=self.workers)
        capacity_wait=False; worker_errors=[]; gpt_refill=set(); completion_event=False; event_delivery=False
        try:
            # A slow receipt/revalidation must not consume the whole budget
            # before independent GPT work receives its original operation ID.
            if not paused_only:
                gpt_refill.update(self._reserve_ready_gpt(deadline))
            while time.monotonic()<deadline:
                while count<max_operations and len(active)<self.workers and time.monotonic()<deadline:
                    current=self._load()
                    if current['phase'] not in ('ACTIVE','MASTER_PAUSED') or (paused_only and current['phase']!='MASTER_PAUSED'): break
                    lease=self._free_worker_slot()
                    if lease is None:
                        capacity_wait=True;break
                    try:
                        batch=[]
                        # Refill independent ready work first. Unknown operations
                        # remain reserved for their resources, never for a worker.
                        if current['phase']=='ACTIVE' and not paused_only:
                            for _ in range(5):
                                try:
                                    batch=self._claim(self._load(),1);break
                                except Conflict:continue
                        if batch:
                            entry=batch[0];name=entry[0];identifier=entry[3]['id']
                            future=pool.submit(self._execute_with_slot,lease,self._run_and_settle,entry,deadline)
                        else:
                            occupied={identifier for _,identifier in active.values()}
                            pending=next((e for e in self._pending_entries(self._load()) if e[1]['id'] not in attempted and e[1]['id'] not in occupied),None) if recover_pending else None
                            if pending is not None:
                                name,intent,action=pending;identifier=intent['id']
                                from functools import partial
                                future=pool.submit(self._execute_with_slot,lease,partial(self._pending_task,paused_only=paused_only),name,intent,action,deadline)
                            else:
                                prep=self._claim_owner_prepare(attempted) if not paused_only else None
                                if prep is None:break
                                name,intent,action=prep;identifier=intent['id']
                                future=pool.submit(self._execute_with_slot,lease,self._prepare_owner_host,name,intent,action,deadline)
                                attempted.add(('prepare',name))
                                # A prepared operation can still send/recover in
                                # this advance; preparation is not an effect.
                                count+=1;active[future]=(name,identifier)
                                future.add_done_callback(lambda f,held=lease:held.__exit__(None,None,None) if f.cancelled() else None)
                                lease=None
                                continue
                        attempted.add(identifier);count+=1
                        active[future]=(name,identifier)
                        future.add_done_callback(lambda f,held=lease:held.__exit__(None,None,None) if f.cancelled() else None)
                        lease=None
                    finally:
                        if lease is not None: lease.__exit__(None,None,None)
                if not active: break
                # Fill available machine slots first, then hand newly unlocked
                # GPT work back without waiting for unrelated running effects.
                if gpt_refill: break
                # Once an operation has a durable terminal/collected result,
                # dispatch ready replacements and deliver that point-in-time
                # state even without a newly unlocked GPT packet. Do not wait
                # for an unrelated slow original solely to return progress.
                if completion_event and any(not f.done() for f in active):
                    event_delivery=True
                    break
                done,_=wait(active,timeout=max(0,deadline-time.monotonic()),return_when=FIRST_COMPLETED)
                if not done: break
                for future in done:
                    name,identifier=active.pop(future)
                    try:
                        if future.result() is True:
                            current=self._load();intent=current['intents'].get(name,{})
                            # Preparation and an unresolved send are not a
                            # completed operation. Preserve their batch contract.
                            if intent.get('id')==identifier and (intent.get('state') in ('OBSERVED','FAILED')
                                    or intent.get('host_stage')=='ORIGINAL_OUTPUT_VERIFIED'):
                                completion_event=True
                    except Exception as exc:
                        worker_errors.append({'action':name,'operation_id':identifier,'error':type(exc).__name__,'result':'UNKNOWN'})
                        completion_event=True
                if not paused_only:
                    gpt_refill.update(self._reserve_ready_gpt(deadline))
        finally:
            # No cancellation of running effects. Persisted IDs and leases stay
            # in place until worker settlement or process exit. Cancelled queued
            # work retains its original intent; it cannot create another effect.
            # At an intentional event boundary, already claimed replacements
            # still use the same lease, deadline and dispatch authorization.
            # Do not cancel them just because the caller received progress.
            pool.shutdown(wait=False,cancel_futures=not event_delivery)
        if count:
            for _ in range(3):
                latest=self._load()
                latest['metrics']['mechanical_seconds']=round(latest['metrics'].get('mechanical_seconds',0)+time.monotonic()-start,6)
                try: self._save(latest,latest['revision']);break
                except Conflict: continue
        if not paused_only:self._reserve_ready_gpt(deadline)
        latest=self._load()
        retired={name for event in latest['mapping_history'] for name in event['retired']}
        if (auto_finish and not paused_only and not active and time.monotonic()<deadline and latest['phase']=='ACTIVE'
                and not latest['turn'].get('pending_actions') and set(latest['goal']['actions'])<=set(latest['turn'].get('completed_actions',[]))|retired
                and set(self._acceptance_for(latest))==set(latest['goal']['requirements'])
                and self._projection_exact(latest)):
            try: return self.finish(latest['revision'],deadline=deadline)
            except Conflict: pass  # status retains the specific unmet conditions
        result=self.status()
        review=result.get('continuation_review')
        if (_allow_continuation and review and callable(self.continuation_planner) and not active and not paused_only
                and count<max_operations and time.monotonic()<deadline):
            try:
                basis=self._load()
                proposal=self.continuation_planner(deepcopy(basis),deepcopy(review)) if self._projection_exact(basis) else None
            except Exception as exc:
                proposal=None;result['continuation_review']['replan_error']=type(exc).__name__
            if proposal:
                try:
                    next_status=self.replan(result['snapshot_revision'],**proposal)
                except Conflict as exc:
                    result=self.status()
                    if result.get('continuation_review'):result['continuation_review']['replan_error']=str(exc)
                else:
                    if max_operations-count>1:
                        return self.advance(next_status['snapshot_revision'],max_operations=max_operations-count-1,auto_finish=auto_finish,recover_pending=recover_pending,_allow_continuation=True,_deadline=deadline,_attempted=attempted)
                    # Mapping is durable, so return its actual new revision;
                    # no old review can be mistaken for the current state.
                    result=next_status
        running=[{'action':name,'operation_id':identifier,'state':'MAY_HAVE_SETTLED_REFRESH_REQUIRED'} for f,(name,identifier) in active.items()]
        fresh_gpt=any(p['action'] in gpt_refill and p['operation_id'] and not p['claim_required'] for p in result.get('next_packet',[]))
        result['execution_contract'].update(continuing_operations=running,worker_errors=worker_errors,capacity_wait=capacity_wait,deadline_reached=time.monotonic()>=deadline,
            next_operation='execute_claimed_gpt_and_reconcile_original_ids' if fresh_gpt else ('status_then_advance' if running or capacity_wait else ('review_formal_plan_then_replan_or_refresh_original_evidence' if result.get('continuation_review') else 'advance_or_next_packet')))
        return result

    def prepare_host(self, expected_revision, action, source):
        """Persist the actual adopted assembly before GPT can dispatch it.

        No automatic dispatch or live authorization; only local isolated packet.
        Repeating the same operation returns the same request ID/bytes.
        """
        from cu40_next_host_packet import assemble_host_packet, validate_prepared
        s=self._load(); intent=s['intents'].get(action,{})
        if not intent or s['phase']!='ACTIVE' or not self._packet_allowed(s,action):
            raise Conflict('HOST_ACTION_NOT_CLAIMED')
        mapping=s['goal']['actions'][action]
        if not prepared_host_action(mapping) or intent.get('state')!='AI_REQUIRED':
            raise Conflict('HOST_ACTION_NOT_CLAIMED')
        if intent.get('prepared_host'):
            from hashlib import sha256
            if not isinstance(source,str) or sha256(source.encode()).hexdigest()!=mapping['host_request']['source_sha256']:
                raise Conflict('HOST_SOURCE_DIGEST_MISMATCH')
            packet=validate_prepared(intent['prepared_host'],mapping,intent,s['turn'])
            # Revalidate an unsent packet in place without creating another ID.
            # Sent/unknown packets retain original evidence and cannot be replayed.
            if intent.get('host_stage')=='PREPARED_ONLY':
                from cu40_next_preflight import require_host_preflight, host_binding
                try:
                    require_host_preflight(packet,mapping)
                    if intent.get('preflight_diagnostic'):raise Conflict('PREFLIGHT_EXPLICIT_REFRESH_REQUIRED')
                except (ValueError, RuntimeError, OSError, KeyError, TypeError):
                    if s['revision']!=expected_revision:raise Conflict('STALE_REVISION')
                    with self.store.operation_lock(intent['id']) as acquired:
                        if not acquired:raise Conflict('HOST_PREPARE_BUSY')
                        latest=self._load()
                        if latest['revision']!=expected_revision or latest['intents'].get(action)!=intent:raise Conflict('STALE_REVISION')
                        from scripts.chat_host_command_prepare import validate_command
                        validate_command(json.loads(packet['request_text'])['bounded_host_request']['command'])
                        packet=deepcopy(packet);packet['preflight']=host_binding(packet,mapping)
                        latest['intents'][action]['prepared_host']=packet
                        latest['intents'][action].pop('preflight_diagnostic',None)
                        latest['metrics']['host_preflight_refresh']=latest['metrics'].get('host_preflight_refresh',0)+1
                        self._save(latest,expected_revision)
            return {'status':self.status(),'prepared_host':deepcopy(packet)}
        if s['revision']!=expected_revision: raise Conflict('STALE_REVISION')
        if not self._dependency_projected(s,action):raise Conflict('DEPENDENCY_CURRENT_PROJECTION_UNVERIFIED')
        with self.store.operation_lock(intent['id']) as acquired:
            if not acquired: raise Conflict('HOST_PREPARE_BUSY')
            latest=self._load()
            if latest['revision']!=expected_revision or latest['intents'].get(action)!=intent:
                raise Conflict('STALE_REVISION')
            try:
                packet=assemble_host_packet(mapping,intent,latest['turn'],source)
                validate_prepared(packet,mapping,intent,latest['turn'])
            except (ValueError,RuntimeError,OSError,KeyError,TypeError) as exc:
                # Only a directly observed invalid mapped command is terminal.
                # Missing validators, mismatched supplied source and authority
                # uncertainty do not assert failure of an unexecuted Host effect.
                from cu40_next_preflight import classify_preflight
                category=classify_preflight(exc)
                code=str(exc).split(':',1)[0]
                if category=='SYNTAX_ERROR' and isinstance(source,str):
                    from hashlib import sha256
                    actual=sha256(source.encode()).hexdigest()
                    if actual==mapping.get('host_request',{}).get('source_sha256'):
                        proof={'operation_id':intent['id'],'source_sha256':actual,'action_digest':digest(mapping),
                               'diagnostic':code,'category':category,'dispatch_attempted':False}
                        result=verified_failure(mapping,intent,'preflight-sha256:'+digest(proof),mapping['source_revision'],
                            'PRE_SEND_'+code,category='INPUT_REJECTED')
                        result=Observation(result.kind,result.evidence,result.revision,result.detail,proof,result.failure_binding)
                        latest['metrics']['host_preflight_input_failures']=latest['metrics'].get('host_preflight_input_failures',0)+1
                        self._record(latest,action,intent,result,mechanical=False)
                raise
            latest['intents'][action]['prepared_host']=packet
            latest['intents'][action].pop('host_prepare_diagnostic',None)
            latest['intents'][action]['host_stage']='PREPARED_ONLY' if self.host_sender is not None else 'SEND_INTENT_PERSISTED'
            latest['metrics']['host_prepared']=latest['metrics'].get('host_prepared',0)+1
            if intent.get('mechanical_prepare'):
                latest['metrics']['mechanical_prepare_completed']=latest['metrics'].get('mechanical_prepare_completed',0)+1
            saved=self._save(latest,expected_revision)
            actual=self._load()
            if actual['intents'][action].get('prepared_host')!=packet:
                raise Conflict('HOST_PREPARE_READBACK_MISMATCH')
            return {'status':self.status(),'prepared_host':deepcopy(packet)}

    def _stage_candidate(self,s,action,candidate):
        if not isinstance(candidate,dict) or set(candidate)!={'operation_id','goal_identity','action_digest','result'} or not isinstance(candidate['result'],dict):
            raise ValueError('CANDIDATE_ENVELOPE_INVALID')
        if len(json.dumps(candidate,ensure_ascii=False,allow_nan=False).encode())>32768:
            raise ValueError('CANDIDATE_INVALID')
        intent=s['intents'].get(action,{})
        if (candidate['operation_id']!=intent.get('id') or candidate['goal_identity']!=s['goal_identity']
                or candidate['action_digest']!=intent.get('payload_digest')):
            raise Conflict('CANDIDATE_BINDING_MISMATCH')
        mapping=s['goal']['actions'][action]
        from cu40_next_adapters import OWNER_READBACK_ROUTES
        if mapping.get('verification_route') in OWNER_READBACK_ROUTES and mapping.get('host_request') is not None and not prepared_host_action(mapping):
            raise Conflict('OWNER_READBACK_HOST_MAPPING_INVALID')
        if prepared_host_action(mapping) and not intent.get('prepared_host'):
            raise Conflict('HOST_PREPARE_REQUIRED')
        if intent.get('host_stage')=='PREPARED_ONLY': raise Conflict('HOST_AUTOMATIC_SEND_NOT_YET_ADMITTED')
        if action in s['candidates']:
            if s['candidates'][action]==candidate: return False
            raise Conflict('CANDIDATE_ALREADY_EXISTS')
        if s['phase']!='ACTIVE' or intent.get('state')!='AI_REQUIRED' or not self._packet_allowed(s,action):
            raise Conflict('ACTION_NOT_CLAIMED')
        s['candidates'][action]=deepcopy(candidate)
        intent['state']='AWAIT_ACCEPTANCE'
        s['metrics']['gpt_submissions']=s['metrics'].get('gpt_submissions',0)+1
        return True

    def submit(self, expected_revision, action, candidate):
        return self.submit_batch(expected_revision,{action:candidate})

    def submit_current(self, candidates):
        """Accept results from independently finishing callers at the current CAS.

        Existing stage validation binds each candidate to the exact operation,
        goal and action digest. Retry only the local CAS, never the actual tool.
        """
        for _ in range(5):
            revision=self._load()['revision']
            try:return self.submit_batch(revision,candidates)
            except Conflict as exc:
                if str(exc)!='STALE_REVISION':raise
        raise Conflict('CANDIDATE_CURRENT_CAS_BUSY')

    def submit_batch(self,expected_revision,candidates):
        """One CAS for all validated candidates; a batch is not parallel proof.
        The common CLI advances independent evaluation immediately afterwards.
        """
        if not isinstance(candidates,dict) or not 1<=len(candidates)<=5:
            raise Conflict('CANDIDATE_BATCH_INVALID')
        s=self._load(); changed=False
        for action,candidate in candidates.items():
            if action not in s['goal']['actions']:raise Conflict('CANDIDATE_ACTION_UNKNOWN')
            changed=self._stage_candidate(s,action,candidate) or changed
        if not changed:return self.status()
        if s['revision']!=expected_revision:raise Conflict('STALE_REVISION')
        self._save(s,s['revision']);return self.status()

    def reserve_owner_admission_readback(self, expected_revision, action):
        """Reserve a typed, already externally decided admission for readback only.

        No Host effect is run, and the empty candidate is a correlation envelope,
        not evidence. Only the installed owner entry invokes this; the existing
        independent verifier settles the exact operation and may return UNKNOWN.
        """
        from cu40_next_adapters import owner_readback_spec
        self._assert_write_authority()
        s=self._load()
        if s['revision']!=expected_revision:raise Conflict('STALE_REVISION')
        mapping=s['goal']['actions'].get(action,{})
        spec=owner_readback_spec(mapping)
        # The historical T02 predates the typed owner_readback mapping. Its
        # original candidate is already durably reserved; do not create a
        # second intent or rewrite its digest to add the new schema.
        if action=='T02-contabo-formal-devjob-admission' and mapping.get('owner_readback') is None:
            intent=s['intents'].get(action,{})
            candidate=s['candidates'].get(action,{})
            result=candidate.get('result',{})
            if (not self.product_scope or s['phase']!='ACTIVE'
                    or mapping.get('owner_current')!=self.owner or mapping.get('effect')!='mutate'
                    or mapping.get('verification_route')!='owner_placement_readback'
                    or mapping.get('runtime_route') is not None or mapping.get('host_request') is not None
                    or not callable(self.route_authorizer) or not callable(self.verifiers.get('owner_placement_readback'))
                    or not isinstance(result,dict) or not intent.get('id')
                    or intent.get('payload_digest')!=digest(mapping)
                    or candidate.get('operation_id')!=intent['id']
                    or candidate.get('goal_identity')!=s['goal_identity']
                    or candidate.get('action_digest')!=intent['payload_digest']
                    or result.get('candidate_sha')!=mapping.get('source_revision')
                    or result.get('registration_present') is not False
                    or result.get('authority_granted') is not False or result.get('dispatch_performed') is not False
                    or intent.get('prepared_host') or intent.get('host_stage')):
                raise Conflict('OWNER_ADMISSION_READBACK_MAPPING_INVALID')
            if intent.get('state')=='FAILED':
                observed=s['observations'].get(action,{})
                proof=Observation('FAILED',observed.get('evidence',''),observed.get('revision',''),
                                  observed.get('detail',''),failure_binding=observed.get('failure_binding'))
                if (observed.get('id')!=intent['id'] or observed.get('kind')!='FAILED'
                        or proof.detail!='OWNER_ADMISSION_SUPERSEDED_NO_DISPATCH'
                        or checked_observation(mapping,intent,proof).kind!='FAILED'):
                    raise Conflict('OWNER_ADMISSION_READBACK_MAPPING_INVALID')
                return self.status()
            if (intent.get('state')!='AWAIT_ACCEPTANCE'
                    or s['turn']['pending_actions'].get(action)!=intent['id']
                    or not self._packet_allowed(s,action)
                    or self.route_authorizer('owner-readback',deepcopy(mapping),deepcopy(intent),deepcopy(s['turn'])) is not True):
                raise Conflict('OWNER_ADMISSION_READBACK_UNAUTHORIZED')
            return self.status()
        if (not self.product_scope or s['phase']!='ACTIVE' or not spec or spec['kind']!='dev_job_admission'
                or mapping.get('effect')!='mutate' or mapping.get('runtime_route') is not None
                or mapping.get('host_request') is not None or mapping.get('verification_route')!='owner_placement_readback'
                or spec['facts']['expected_sha']!=mapping.get('source_revision')
                or not callable(self.route_authorizer) or not callable(self.verifiers.get('owner_placement_readback'))
                or not self._packet_allowed(s,action)):
            raise Conflict('OWNER_ADMISSION_READBACK_MAPPING_INVALID')
        return self._reserve_owner_original_readback(s,action,mapping,'owner_admission_readback_only','OWNER_ADMISSION_READBACK')

    def reserve_owner_comparison_readback(self, expected_revision, action):
        '''Reserve the existing T21 action for independently retained trial readback.

        This is not a run grant. The trusted owner has to supply actual trial
        originals and exact operation authority; no comparison effect is sent.
        '''
        from cu40_next_adapters import owner_product_pair_role
        self._assert_write_authority();s=self._load()
        if s['revision']!=expected_revision:raise Conflict('STALE_REVISION')
        mapping=s['goal']['actions'].get(action,{})
        role=owner_product_pair_role(s,action)
        if (not self.product_scope or s['phase']!='ACTIVE' or role is None or role[0]!='comparison'
                or not callable(self.route_authorizer) or not callable(self._owner_comparison_verifier)
                or not self._packet_allowed(s,action)):
            raise Conflict('OWNER_COMPARISON_READBACK_MAPPING_INVALID')
        return self._reserve_owner_original_readback(s,action,mapping,'owner_comparison_readback_only','OWNER_COMPARISON_READBACK')

    def reserve_owner_checkpoint_readback(self,expected_revision,action,facts):
        from cu40_next_adapters import owner_readback_spec,owner_product_pair_role
        from cu40_next_protected_store import ProtectedStore
        self._assert_write_authority();s=self._load()
        if s['revision']!=expected_revision:raise Conflict('STALE_REVISION')
        mapping=s['goal']['actions'].get(action,{})
        spec=owner_readback_spec({**mapping,'owner_readback':{'kind':'runtime_checkpoint','facts':facts}})
        role=owner_product_pair_role(s,action)
        if (not self.product_scope or self.isolated or not isinstance(self.store,ProtectedStore) or s['phase']!='ACTIVE'
                or role is None or role[0]!='checkpoint' or spec is None or facts['phase']!='MASTER_PAUSED'
                or facts['goal_identity']!=s['goal_identity'] or facts['snapshot_revision']>=s['revision']
                or {'revision':facts['snapshot_revision'],'sha256':facts['snapshot_sha256']} not in s['revision_lineage']
                or not re.fullmatch(r'[a-f0-9]{40}',str(self.installed_revision)) or not callable(self.route_authorizer)
                or not callable(self._owner_checkpoint_verifier) or not self._packet_allowed(s,action)):
            raise Conflict('OWNER_CHECKPOINT_CONNECTION_MAPPING_INVALID')
        self.store.assert_authority()
        return self._reserve_owner_original_readback(s,action,mapping,'owner_checkpoint_readback_only','OWNER_CHECKPOINT_CONNECTION',
                bound={'owner_checkpoint_facts':deepcopy(facts),'owner_checkpoint_source_revision':self.installed_revision})

    def reserve_owner_formal_readback(self,expected_revision,action):
        from cu40_next_formal import _active_phase_role,FormalAudit
        from cu40_next_protected_store import ProtectedStore
        self._assert_write_authority();s=self._load()
        if s['revision']!=expected_revision:raise Conflict('STALE_REVISION')
        role=_active_phase_role(s,action)
        if (not self.product_scope or self.isolated or not isinstance(self.store,ProtectedStore)
                or s['phase']!='ACTIVE' or role is None or role[0]!='AUDIT_OBSERVATION'
                or not isinstance(self.formal_audit,FormalAudit) or not self.formal_audit._pre_adoption_verifiers
                or not callable(self._owner_formal_verifier) or not callable(self.route_authorizer)
                or not re.fullmatch(r'[a-f0-9]{40}',str(self.installed_revision)) or not self._packet_allowed(s,action)):
            raise Conflict('OWNER_FORMAL_AUDIT_MAPPING_INVALID')
        self.store.assert_authority()
        return self._reserve_owner_original_readback(s,action,s['goal']['actions'][action],
            'owner_formal_readback_only','OWNER_FORMAL_AUDIT',bound={'owner_formal_source_revision':self.installed_revision})

    def reserve_owner_adoption_readback(self,expected_revision,action):
        from cu40_next_formal import _active_phase_role,FormalAudit
        from cu40_next_protected_store import ProtectedStore
        self._assert_write_authority();s=self._load()
        if s['revision']!=expected_revision:raise Conflict('STALE_REVISION')
        role=_active_phase_role(s,action)
        if (not self.product_scope or self.isolated or not isinstance(self.store,ProtectedStore)
                or s['phase']!='ACTIVE' or role is None or role[0]!='MASTER_ADOPTION'
                or not isinstance(self.formal_audit,FormalAudit) or not self.formal_audit._pre_adoption_verifiers
                or not callable(self._owner_formal_verifier) or not callable(self.route_authorizer)
                or not re.fullmatch(r'[a-f0-9]{40}',str(self.installed_revision)) or not self._packet_allowed(s,action)):
            raise Conflict('OWNER_ADOPTION_READBACK_MAPPING_INVALID')
        self.store.assert_authority()
        return self._reserve_owner_original_readback(s,action,s['goal']['actions'][action],
            'owner_formal_readback_only','OWNER_ADOPTION_READBACK',bound={'owner_formal_source_revision':self.installed_revision,'owner_formal_adoption_only':True})

    def reserve_owner_zero_readback(self,expected_revision,action):
        from cu40_next_adapters import owner_product_pair_role
        from cu40_next_protected_store import ProtectedStore
        self._assert_write_authority();s=self._load()
        if s['revision']!=expected_revision:raise Conflict('STALE_REVISION')
        role=owner_product_pair_role(s,action)
        if (not self.product_scope or self.isolated or not isinstance(self.store,ProtectedStore)
                or s['phase']!='ACTIVE' or role is None or role[0]!='zero'
                or not callable(self._owner_zero_verifier) or not callable(self.route_authorizer)
                or not re.fullmatch(r'[a-f0-9]{40}',str(self.installed_revision)) or not self._packet_allowed(s,action)):
            raise Conflict('OWNER_ZERO_READBACK_MAPPING_INVALID')
        self.store.assert_authority()
        return self._reserve_owner_original_readback(s,action,s['goal']['actions'][action],
            'owner_zero_readback_only','OWNER_ZERO_READBACK',bound={'owner_zero_source_revision':self.installed_revision})

    def reserve_owner_delivery_readback(self,expected_revision,action,kind):
        from cu40_next_adapters import owner_product_pair_role,DELIVERY_ROLES
        from cu40_next_protected_store import ProtectedStore
        self._assert_write_authority();s=self._load()
        if s['revision']!=expected_revision:raise Conflict('STALE_REVISION')
        role=owner_product_pair_role(s,action)
        if (not self.product_scope or self.isolated or not isinstance(self.store,ProtectedStore)
                or s['phase']!='ACTIVE' or role is None or role[0]!=kind or kind not in DELIVERY_ROLES
                or not callable(self.route_authorizer) or not callable(self._owner_delivery_verifier)
                or not re.fullmatch(r'[a-f0-9]{40}',str(self.installed_revision)) or not self._packet_allowed(s,action)):
            raise Conflict('OWNER_DELIVERY_READBACK_MAPPING_INVALID')
        self.store.assert_authority()
        return self._reserve_owner_original_readback(s,action,s['goal']['actions'][action],
            'owner_delivery_readback_only','OWNER_DELIVERY_READBACK',bound={
                'owner_delivery_kind':kind,'owner_delivery_source_revision':self.installed_revision})

    def _reserve_owner_original_readback(self,s,action,mapping,marker,error_prefix,*,bound=None):
        bound=bound or {}
        prior=s['intents'].get(action)
        if prior is not None:
            if (prior.get('state') not in ('AWAIT_ACCEPTANCE','OBSERVED','FAILED')
                    or prior.get(marker) is not True or prior.get('payload_digest')!=digest(mapping)
                    or any(prior.get(k)!=v for k,v in bound.items())):
                raise Conflict(error_prefix+'_EXISTING_INTENT')
            return self.status()
        plan=self._plan(s)
        if action not in plan['ready_actions']:raise Conflict('ACTION_NOT_READY')
        intent=self._intent(s,action,plan,'AWAIT_ACCEPTANCE')
        intent[marker]=True
        intent.update(deepcopy(bound))
        if self.route_authorizer('owner-readback',deepcopy(mapping),deepcopy(intent),deepcopy(s['turn'])) is not True:
            raise Conflict(error_prefix+'_UNAUTHORIZED')
        s['candidates'][action]={'operation_id':intent['id'],'goal_identity':s['goal_identity'],
                                 'action_digest':intent['payload_digest'],'result':{}}
        self._save(s,s['revision'])
        return self.status()

    def reconcile(self, expected_revision, action):
        s=self._load()
        if s['revision']!=expected_revision: raise Conflict('STALE_REVISION')
        intent=s['intents'].get(action)
        if s['phase']=='MASTER_PAUSED': raise Conflict('MASTER_PAUSED')
        if intent and intent['state'] in ('OBSERVED','FAILED') and action in s['candidates']: return self.status()
        if not intent or intent['state'] not in ('AWAIT_ACCEPTANCE','UNKNOWN','DISPATCH_INTENT'):
            raise Conflict('NO_UNSETTLED_INTENT')
        # Pending mechanical observations must use their registered recovery
        # path. They cannot be converted into an AI candidate by a verifier.
        if intent['state']!='AWAIT_ACCEPTANCE' or action not in s['candidates']:
            raise Conflict('USE_ORIGINAL_INTENT_RECOVERY')
        mapping=s['goal']['actions'][action]
        verifier=(self._owner_delivery_verifier if intent.get('owner_delivery_readback_only') is True
                  else self._owner_zero_verifier if intent.get('owner_zero_readback_only') is True
                  else self._owner_formal_verifier if intent.get('owner_formal_readback_only') is True
                  else self._owner_checkpoint_verifier if intent.get('owner_checkpoint_readback_only') is True
                  else self._owner_comparison_verifier if intent.get('owner_comparison_readback_only') is True
                  else self.verifiers.get(mapping.get('verification_route')))
        if verifier is None: raise Conflict('NO_INDEPENDENT_VERIFIER')
        lease=self._free_worker_slot()
        if lease is None: return self.status()
        try:
            with self.store.operation_lock(intent['id']) as acquired:
                if not acquired: return self.status()
                latest=self._load()
                if latest['intents'].get(action)!=intent or latest['phase']!='ACTIVE': return self.status()
                if self._current_evidence_gaps(latest,action):raise Conflict('CURRENT_EVIDENCE_REVALIDATION_REQUIRED')
                if intent['payload_digest']!=digest(mapping): raise Conflict('INTENT_PAYLOAD_CHANGED')
                candidate=latest['candidates'][action]
                result,verification_interval=self._timed_verification(verifier,deepcopy(mapping),deepcopy(intent),deepcopy(candidate['result']))
                result=checked_observation(mapping,intent,result)
                if result.kind!='UNKNOWN' or result.detail:
                    self._settle_same_intent(action,intent,result,mechanical=False,verification_interval=verification_interval)
        finally: lease.__exit__(None,None,None)
        return self.status()

    def refresh_evidence(self,expected_revision,action,basis):
        """Explicit changed-condition readback, not a new send or candidate replacement.

        Installed reader owns authenticity and independently reads source. A
        caller basis is only a stable deduplication hint, never positive proof.
        """
        if not isinstance(basis,str) or not basis.strip() or len(basis)>512:raise Conflict('EVIDENCE_REFRESH_BASIS_INVALID')
        s=self._load(); intent=s['intents'].get(action)
        if s['revision']!=expected_revision:raise Conflict('STALE_REVISION')
        # An observed candidate may have an independently missing execution receipt.
        # Refresh its original operation only; never resubmit or rerun the tool.
        prior=s['observations'].get(action,{})
        if s['phase']=='ACTIVE' and intent and intent['state']=='OBSERVED' and prior.get('work_execution_status')=='UNKNOWN':
            mapping=s['goal']['actions'][action]
            if not callable(self.work_receipt_reader):raise Conflict('EVIDENCE_REFRESH_READER_UNAVAILABLE')
            with self.store.operation_lock(intent['id']) as acquired:
                if not acquired:raise Conflict('EVIDENCE_REFRESH_BUSY')
                latest=self._load()
                if latest['revision']!=expected_revision or latest['intents'].get(action)!=intent or latest['observations'].get(action)!=prior:raise Conflict('STALE_REVISION')
                if any(h['operation_id']==intent['id'] and h['basis']==basis for h in latest.get('evidence_refresh_history',[])):raise Conflict('UNCHANGED_EVIDENCE_REFRESH_DENIED')
                observed=Observation(prior['kind'],prior['evidence'],prior['revision'],prior['detail'],progress=prior.get('progress'))
                try:receipt=validate_receipt(self.work_receipt_reader(deepcopy(mapping),deepcopy(intent),observed),mapping,intent,isolated=self.isolated)
                except Exception:receipt=None
                latest.setdefault('evidence_refresh_history',[]).append({'action':action,'operation_id':intent['id'],'basis':basis,'kind':'OBSERVED' if receipt else 'UNKNOWN','evidence':receipt['receipt_id'] if receipt else prior['evidence'],'revision':prior['revision'],'detail':'ORIGINAL_WORK_RECEIPT_READBACK'})
                if receipt:
                    latest['observations'][action]['work_execution']=receipt
                    latest['observations'][action].pop('work_execution_status',None)
                self._save(latest,expected_revision)
            return self.status()
        if s['phase']!='ACTIVE' or not intent or intent['state']!='AWAIT_ACCEPTANCE' or action not in s['candidates']:
            raise Conflict('EVIDENCE_REFRESH_PENDING_CANDIDATE_REQUIRED')
        mapping=s['goal']['actions'][action]
        # Legacy per-action registration is permitted only via trusted composition;
        # new mappings use the generic registered verification route.
        reader=self.evidence_refreshers.get(mapping.get('verification_route')) or self.evidence_refreshers.get(action)
        if not callable(reader):raise Conflict('EVIDENCE_REFRESH_READER_UNAVAILABLE')
        with self.store.operation_lock(intent['id']) as acquired:
            if not acquired:raise Conflict('EVIDENCE_REFRESH_BUSY')
            latest=self._load()
            if latest['revision']!=expected_revision or latest['intents'].get(action)!=intent:raise Conflict('STALE_REVISION')
            if any(h['operation_id']==intent['id'] and h['basis']==basis for h in latest.get('evidence_refresh_history',[])):
                raise Conflict('UNCHANGED_EVIDENCE_REFRESH_DENIED')
            result,interval=self._timed_verification(reader,deepcopy(mapping),deepcopy(intent),deepcopy(latest['candidates'][action]['result']),basis)
            result=checked_observation(mapping,intent,result)
            # A changed read may be unknown. Record it once, retain old candidate
            # and all observation history; CAS cannot cause a second read/send.
            for _ in range(5):
                current=self._load()
                if current['intents'].get(action)!=intent or current['phase']!='ACTIVE':raise Conflict('INTENT_CHANGED_DURING_OBSERVATION')
                current.setdefault('evidence_refresh_history',[]).append({'action':action,'operation_id':intent['id'],'basis':basis,'kind':result.kind,'evidence':result.evidence,'revision':result.revision,'detail':result.detail})
                try:self._record(current,action,intent,result,mechanical=False,verification_interval=interval);break
                except Conflict:continue
            else:raise Conflict('EVIDENCE_REFRESH_CAS_UNRESOLVED')
        return self.status()

    def pause(self, expected_revision):
        s=self._load()
        if s['revision'] != expected_revision: raise Conflict('STALE_REVISION')
        if s['phase'] in ('ISOLATED_COMPLETE','VERIFIED_COMPLETE'): raise Conflict('ALREADY_COMPLETE')
        s['phase']='MASTER_PAUSED'; self._save(s,s['revision']); return self.status()

    def recover(self, expected_revision):
        return self.advance(expected_revision)

    def request_scope_correction(self,expected_revision,new_scope,reason,approval):
        """Freeze the original owner scope; never erase or retag pending IDs.

        A trusted Master authorization is required. New-owner activation is a
        separate handoff, not a replan or auto-resume of the old mission.
        """
        s=self._load()
        if s['revision']!=expected_revision:raise Conflict('STALE_REVISION')
        if s['phase'] not in ('ACTIVE','MASTER_PAUSED'):raise Conflict('SCOPE_CORRECTION_PHASE_INVALID')
        if (not isinstance(new_scope,dict) or set(new_scope)!={'current','intent'} or not isinstance(new_scope['current'],str)
                or not re.fullmatch(r'https://github\.com/[^/\s]+/[^/\s]+/issues/[1-9][0-9]*',new_scope['current'])
                or not isinstance(new_scope['intent'],str) or not new_scope['intent'] or new_scope==s['goal']['scope']
                or not isinstance(reason,str) or not reason or len(reason)>2000):raise Conflict('SCOPE_CORRECTION_INVALID')
        proposal={'old_scope':deepcopy(s['goal']['scope']),'new_scope':deepcopy(new_scope),'reason':reason,
                  'original_goal_digest':s['goal_digest'],'original_pending':deepcopy(s['turn'].get('pending_actions',{})),
                  'requested_at_revision':s['revision']}
        if self.resume_authorizer is None or self.resume_authorizer(deepcopy(s),{'operation':'scope-correction','proposal':deepcopy(proposal),'approval':approval}) is not True:
            raise Conflict('MASTER_SCOPE_CORRECTION_AUTHORIZATION_REQUIRED')
        if s.get('scope_correction'):raise Conflict('SCOPE_CORRECTION_ALREADY_PENDING')
        s['scope_correction']=proposal;s['phase']='MASTER_PAUSED'
        self._save(s,s['revision']);return self.status()

    def resume_master(self,expected_revision,approval,*,advance=True):
        s=self._load()
        if s['revision']!=expected_revision: raise Conflict('STALE_REVISION')
        if s['phase']!='MASTER_PAUSED': raise Conflict('NOT_MASTER_PAUSED')
        if s.get('scope_correction'):raise Conflict('SCOPE_CORRECTION_REQUIRES_AUTHORIZED_HANDOFF')
        if self.resume_authorizer is None or self.resume_authorizer(deepcopy(s),approval) is not True:
            raise Conflict('MASTER_RESUME_AUTHORIZATION_REQUIRED')
        s['phase']='ACTIVE';saved=self._save(s,s['revision']);return self.advance(saved['revision']) if advance else self.status()

    def _completed_host_replacement(self,s,old_name,new_name,plan):
        """A verified, byte-bound equivalent Host effect already completed.

        Only the resource declaration and human description/action label may
        differ. This does not authorize an effect or accept a requirement.
        """
        actions=s['goal']['actions']; old=actions[old_name]; new=actions.get(new_name)
        i=s['intents'].get(new_name,{}); o=s['observations'].get(new_name,{})
        if (not isinstance(new,dict) or old_name==new_name
                or new_name not in s['turn'].get('completed_actions',[])
                or new_name in s['turn'].get('blocked_actions',{})
                or any(new_name in plan.get(k,[]) for k in ('stale_completed_actions','reopen_completed_actions','evidence_review_required'))
                or self._current_evidence_gaps(s,new_name)
                or i.get('state')!='OBSERVED' or i.get('host_stage')!='EVALUATED'
                or not i.get('prepared_host') or i.get('payload_digest')!=digest(new)
                or i.get('binding',{}).get('goal_identity')!=s['goal_identity']
                or o.get('kind')!='OBSERVED' or o.get('id')!=i.get('id')
                or o.get('revision')!=new.get('source_revision') or not o.get('evidence')
                or new_name not in s['candidates']):
            return False
        if any(a.get('effect')!='mutate' or a.get('verification_route')!='prepared_host_receipt'
               or a.get('runtime_route') is not None for a in (old,new)):
            return False
        def effect(a,name):
            v=deepcopy(a);v.pop('description',None);resources=v.pop('resources',None)
            spec=v['host_request'];draft=spec['draft'];checkpoint=draft['chat_decision_checkpoint'];bounded=draft['bounded_host_request']
            if sorted(bounded.pop('parallel_resources'))!=sorted(resources) or checkpoint.pop('remaining_actions')!=[name]:
                raise ValueError('HOST_REPLACEMENT_BINDING_INVALID')
            if not re.fullmatch(r'[a-f0-9]{64}',spec['source_sha256']):raise ValueError('HOST_REPLACEMENT_SOURCE_INVALID')
            return v
        try:
            return effect(old,old_name)==effect(new,new_name)
        except (KeyError,TypeError,ValueError):return False

    def replan(self,expected_revision, *, add_actions, retire_actions, reason, evidence, completed_replacements=None, _dependency_rebind=None):
        """Append a verified changed route; never erase old methods, requirements or pending IDs."""
        s=self._load()
        if s['revision']!=expected_revision: raise Conflict('STALE_REVISION')
        completed_replacements={} if completed_replacements is None else completed_replacements
        if s['phase']!='ACTIVE' or not isinstance(add_actions,dict) or not isinstance(completed_replacements,dict) or not (add_actions or completed_replacements) or not isinstance(retire_actions,list) or not isinstance(reason,str) or not reason.strip() or not isinstance(evidence,str) or not evidence.strip():
            raise Conflict('REPLAN_INPUT_INVALID')
        digest(add_actions)
        g=s['goal']; old=set(g['actions']); pending=set(s['turn'].get('pending_actions',{})); completed=set(s['turn'].get('completed_actions',[]))
        original_plan=self._plan(s)
        stale_observations={name for name in original_plan['reopen_completed_actions']
                            if g['actions'][name]['effect']=='observe'}
        # A reserved manual Host operation cannot have dispatched
        # without a persisted prepared packet. Permit a mapped replacement
        # only in that proven pre-effect state; preserve the original ID.
        # A mutation additionally requires an already verified equivalent effect.
        unstarted=set(retire_actions)&pending
        if set(completed_replacements)-unstarted or any(not isinstance(v,str) or v in retire_actions for v in completed_replacements.values()):
            raise Conflict('REPLAN_COMPLETED_REPLACEMENT_INVALID')
        for name in unstarted:
            a=g['actions'][name]; i=s['intents'][name]
            if (a.get('verification_route')!='prepared_host_receipt'
                    or a.get('runtime_route') is not None or a.get('owner_current')!=self.owner
                    or i.get('state')!='AI_REQUIRED' or 'prepared_host' in i or 'host_stage' in i
                    or name in s['candidates'] or name in s['observations']):
                raise Conflict('REPLAN_EXISTING_OR_PENDING_ACTION')
            if a.get('effect')=='mutate':
                if (name not in completed_replacements or set(i)-{'id','state','binding','payload_digest','action','created_at'}
                        or any(h.get('action')==name for h in s.get('observation_history',[]))
                        or not self._completed_host_replacement(s,name,completed_replacements[name],original_plan)):
                    raise Conflict('REPLAN_COMPLETED_REPLACEMENT_UNVERIFIED')
            elif a.get('effect')!='observe' or name in completed_replacements:
                raise Conflict('REPLAN_EXISTING_OR_PENDING_ACTION')
        if set(add_actions)&old or set(retire_actions)-old or (set(retire_actions)&completed)-stale_observations:
            raise Conflict('REPLAN_EXISTING_OR_PENDING_ACTION')
        # Keep the entire original requirement set and all prior mappings.
        # A retired attempt is not a successful operation.
        for name,a in add_actions.items():
            if a.get('owner_current')!=self.owner or a.get('intent')!=g['scope']['intent']:
                raise Conflict('REPLAN_SCOPE_INVALID')
            if a.get('effect')=='mutate' and s['turn'].get('mutation_scope')=='read_only':
                raise Conflict('REPLAN_MUTATION_SCOPE_DENIED')
            if (a.get('effect')=='mutate' and a.get('verification_route')=='native_effect_readback'
                    and a.get('work_kind') in ('IMPLEMENTATION_TOOL','DEBUG_TOOL')
                    and a.get('runtime_route') is None and a.get('host_request') is None
                    and a.get('owner_readback') is None and isinstance(a.get('required_ci'),list)):
                from cu40_next_adapters import NATIVE_SOURCE_MAX
                paths=a.get('work_paths')
                if (not isinstance(paths,list) or not 1<=len(paths)<=NATIVE_SOURCE_MAX
                        or any(not isinstance(p,str) or not p for p in paths) or len(set(paths))!=len(paths)):
                    raise Conflict('NATIVE_MUTATION_WORK_INVENTORY_INVALID')
        for name in retire_actions:
            previous=g['actions'][name]
            replacements=[a for a in add_actions.values() if a.get('effect')==previous.get('effect') and set(previous['requirements'])<=set(a.get('requirements',[]))]
            if not replacements and name not in completed_replacements: raise Conflict('REPLAN_RETIRED_EFFECT_OR_COVERAGE_LOST')
        # Only this dependency-repair path can rebind existing definitions.
        # Check the entire active closure for begun operations, but modify only
        # direct descendants; their own identities and deeper DAG stay stable.
        rebindings={}
        if _dependency_rebind is not None:
            previous,replacement=_dependency_rebind
            if retire_actions!=[previous] or set(add_actions)!={replacement} or completed_replacements:
                raise Conflict('DEPENDENCY_REBIND_INVALID')
            retired={name for event in s['mapping_history'] for name in event['retired']}
            frontier={previous};descendants=set()
            while frontier:
                found={name for name,a in g['actions'].items() if name not in retired|descendants|{previous}
                       and set(a['depends_on'])&frontier}
                if found&set(s['intents']):raise Conflict('DEPENDENCY_DESCENDANT_ALREADY_STARTED')
                descendants.update(found);frontier=found
            for name in descendants:
                a=g['actions'][name]
                if previous in a['depends_on']:
                    rebindings[name]={'before':deepcopy(a),'after':rebound_dependencies(a,previous,replacement)}
        # Any other active downstream reference to a retired action is invalid.
        if any(set(rebindings.get(name,{}).get('after',a)['depends_on'])&set(retire_actions)
               for name,a in g['actions'].items()
               if name not in retire_actions and name not in s['turn'].get('blocked_actions',{})):
            raise Conflict('REPLAN_DOWNSTREAM_DEPENDENCY_LOST')
        def substantive(item):
            return {k:v for k,v in item.items() if k not in ('method','method_choice','retry_context','description')}
        failed=[g['actions'][name] for name,obs in s['observations'].items() if obs['kind']=='FAILED']
        if any(substantive(a)==substantive(old) for a in add_actions.values() for old in failed):
            raise Conflict('UNCHANGED_FAILED_METHOD_REPLAN_DENIED')
        impacted={r for a in list(add_actions.values())+[g['actions'][name] for name in retire_actions]+[record['before'] for record in rebindings.values()] for r in a['requirements']}
        for key in impacted:
            old_proof=s['acceptance_evidence'].pop(key,None)
            if old_proof: s.setdefault('acceptance_history',[]).append({'requirement':key,'proof':old_proof,'reason':'MAPPING_CHANGED','revision':s['revision']})
            s.setdefault('acceptance_status',{})[key]='REVALIDATION_REQUIRED'
        g['actions'].update({name:record['after'] for name,record in rebindings.items()})
        g['actions'].update(deepcopy(add_actions)); s['turn']['remaining_actions'].extend(add_actions)
        for name in retire_actions:
            if name in unstarted:
                s['intents'][name].update(state='CANCELLED_UNSTARTED',cancelled_at=datetime.now(timezone.utc).isoformat(),cancelled_reason=reason,cancelled_evidence=evidence)
                if name in completed_replacements:
                    replacement=completed_replacements[name]; proof=s['observations'][replacement]
                    s['intents'][name]['completed_replacement']={'action':replacement,'operation_id':proof['id'],'observation_sha256':digest(proof),'evidence':proof['evidence']}
                s['turn']['pending_actions'].pop(name);s['turn']['pending_bindings'].pop(name)
            if name in completed:
                s['turn']['completed_actions'].remove(name)
            s['turn'].setdefault('blocked_actions',{})[name]='RETIRED_BY_REPLAN: '+reason
        s['mapping_history'].append(dict(revision=s['revision'],before=s['mapping_digest'],added=list(add_actions),retired=list(retire_actions),historically_completed_retired=sorted(set(retire_actions)&completed),reason=reason,evidence=evidence))
        if completed_replacements:s['mapping_history'][-1]['completed_replacements']=deepcopy(completed_replacements)
        if rebindings:s['mapping_history'][-1]['dependency_rebindings']=deepcopy(rebindings)
        s['mapping_digest']=digest(g['actions'])
        plan=self._plan(s)
        active_requirements={r for name,a in g['actions'].items() if name not in s['turn'].get('blocked_actions',{}) for r in a['requirements']}
        if set(plan['missing_requirements'])-active_requirements or plan['actual_mapping_gaps'] or any(name in plan['dependency_issues'] or name in plan['out_of_scope_actions'] or name in plan['stalled_actions'] for name in add_actions):
            raise Conflict('REPLAN_UNUSABLE_MAPPING')
        # Use the same per-operation lock as prepare/submit/recovery. The
        # revision CAS rejects a concurrent transition even if another worker
        # prepared the packet before these locks were acquired.
        with ExitStack() as leases:
            for name in sorted(unstarted):
                if not leases.enter_context(self.store.operation_lock(s['intents'][name]['id'])):
                    raise Conflict('REPLAN_PENDING_OPERATION_BUSY')
            if unstarted and self._load()['revision']!=expected_revision:raise Conflict('STALE_REVISION')
            self._save(s,s['revision'])
        return self.status()

    def replan_dependency(self,expected_revision, *, replaced_action, replacement_name, replacement, reason, evidence):
        s=self._load()
        if s['revision']!=expected_revision:raise Conflict('STALE_REVISION')
        if replaced_action not in s['goal']['actions'] or replacement_name in s['goal']['actions']:
            raise Conflict('DEPENDENCY_REPLACEMENT_INVALID')
        replacement=deepcopy(replacement)
        if replaced_action=='T02-contabo-formal-devjob-admission' and self.product_scope:
            # T02's original duty is formal admission, not a generic source
            # or placement result. Only a genuine terminal original may be
            # replaced, and the new route must retain the typed owner check.
            from cu40_next_adapters import owner_readback_spec
            prior=s['goal']['actions'][replaced_action]
            intent=s['intents'].get(replaced_action,{})
            observed=s['observations'].get(replaced_action,{})
            proof=Observation('FAILED',observed.get('evidence',''),observed.get('revision',''),
                              observed.get('detail',''),failure_binding=observed.get('failure_binding'))
            if (intent.get('state')!='FAILED' or observed.get('kind')!='FAILED'
                    or not intent.get('id') or observed.get('id')!=intent['id']
                    or replaced_action in s['turn'].get('pending_actions',{})
                    or proof.detail!='OWNER_ADMISSION_SUPERSEDED_NO_DISPATCH'
                    or checked_observation(prior,intent,proof).kind!='FAILED'):
                raise Conflict('OWNER_ADMISSION_PREDECESSOR_NOT_TERMINAL')
            spec=owner_readback_spec(replacement)
            original=s['candidates'].get(replaced_action,{}).get('result',{})
            if (not spec or spec['kind']!='dev_job_admission'
                    or replacement.get('runtime_route') is not None or replacement.get('host_request') is not None
                    or any(replacement.get(k)!=prior.get(k) for k in ('owner_current','intent','effect','requirements','depends_on','current_evidence_dependencies','resources'))
                    or spec['facts']['expected_sha']!=replacement.get('source_revision')
                    or spec['facts']['expected_sha']==prior.get('source_revision')
                    or spec['facts']['project_item']!=original.get('project_item')
                    or spec['facts']['session']==original.get('proposed_session')):
                raise Conflict('OWNER_ADMISSION_SUCCESSOR_MAPPING_INVALID')
            # This is only a mapping. The actual owner independently grants
            # and verifies the new registration/session via existing readback.
        if replaced_action in replacement.get('depends_on',[]):raise Conflict('REPLACEMENT_DEPENDS_ON_RETIRED')
        # The replaced action really gets a new identity; an unstarted
        # descendant's identity does not change just because a prerequisite did.
        if prepared_host_action(replacement):
            try:checkpoint=replacement['host_request']['draft']['chat_decision_checkpoint']
            except (KeyError,TypeError):raise Conflict('DEPENDENCY_HOST_CHECKPOINT_INVALID') from None
            if checkpoint.get('remaining_actions') not in ([replaced_action],[replacement_name]):
                raise Conflict('DEPENDENCY_HOST_CHECKPOINT_INVALID')
            checkpoint['remaining_actions']=[replacement_name]
        return self.replan(expected_revision,add_actions={replacement_name:replacement},retire_actions=[replaced_action],
                           reason=reason,evidence=evidence,_dependency_rebind=(replaced_action,replacement_name))

    def audit_acceptance(self,expected_revision, *, deadline=None):
        """Run configured independent verifiers, never trust a caller VERIFIED field."""
        s=self._load()
        if s['revision']!=expected_revision: raise Conflict('STALE_REVISION')
        if s['phase'] not in ('ACTIVE','ISOLATED_COMPLETE'): raise Conflict('AUDIT_PHASE_INVALID')
        proofs=deepcopy(s.get('acceptance_evidence',{})); statuses=s.setdefault('acceptance_status',{})
        history=s.setdefault('acceptance_history',[])
        retired={name for event in s['mapping_history'] for name in event['retired']}
        completed=set(s['turn'].get('completed_actions',[]))
        verifiers=self._acceptance_for(s)
        for key, requirement in s['goal']['requirements'].items():
            if deadline is not None and time.monotonic()>=deadline: break
            linked,applicability=self._requirement_applicability(s,key,requirement)
            old=proofs.get(key)
            if old and old.get('applicability')!=applicability:
                history.append({'requirement':key,'proof':proofs.pop(key),'reason':'APPLICABILITY_CHANGED','revision':s['revision']});old=None
                statuses[key]='REVALIDATION_REQUIRED'
            if not linked or linked-completed: continue
            verifier=verifiers.get(key)
            if not verifier:
                if self._acceptance_resolver is not None:
                    statuses[key]='UNAVAILABLE_PREVIOUS_RETAINED' if old else 'UNAVAILABLE'
                continue
            try: result=verifier(deepcopy(requirement),deepcopy(s))
            except Exception: result=Observation('UNKNOWN',detail='VERIFIER_UNAVAILABLE')
            if isinstance(result,Observation) and result.kind=='OBSERVED' and result.evidence and result.revision:
                new=dict(evidence=result.evidence,revision=result.revision,detail=result.detail,applicability=applicability)
                if old and old!=new:history.append({'requirement':key,'proof':old,'reason':'SUPERSEDED','revision':s['revision']})
                proofs[key]=new;statuses[key]='VERIFIED'
            elif isinstance(result,Observation) and result.kind=='FAILED' and result.evidence and result.revision:
                if old:history.append({'requirement':key,'proof':proofs.pop(key),'reason':'VERIFIED_FAILURE','revision':s['revision']})
                statuses[key]='FAILED'
            else: statuses[key]='UNAVAILABLE_PREVIOUS_RETAINED' if old else 'UNAVAILABLE'
        s['acceptance_evidence']=proofs
        s['phase']='ACTIVE'
        s['goal']['previous']=self._plan(s)['snapshot']
        self._save(s,s['revision']); return self.status()

    def finish(self, expected_revision, *, deadline=None):
        s=self._load()
        if s['revision']!=expected_revision: raise Conflict('STALE_REVISION')
        if s['phase'] not in ('ACTIVE','ISOLATED_COMPLETE','VERIFIED_COMPLETE'): raise Conflict('FINISH_PHASE_INVALID')
        if s['phase'] in ('ISOLATED_COMPLETE','VERIFIED_COMPLETE'): return self.status()
        if set(self._acceptance_for(s))!=set(s['goal']['requirements']):
            raise Conflict('FINISH_REQUIRES_INDEPENDENT_ACCEPTANCE_AUDIT')
        # Verify all *test mission* requirements afresh, not cached claims.
        audited=self.audit_acceptance(expected_revision,deadline=deadline); s=self._load(); p=self._plan(s)
        if audited['snapshot_revision']!=s['revision']: raise Conflict('AUDIT_REVISION_CHANGED')
        if deadline is not None and time.monotonic()>=deadline:raise Conflict('ACCEPTANCE_AUDIT_BUDGET_EXHAUSTED')
        if any(v!='VERIFIED' for v in s.get('acceptance_status',{}).values()) or p['missing_requirements'] or p['pending_actions'] or p['unmapped_requirements'] or p['unmapped_actions'] or p['evidence_review_required'] or p['stale_completed_actions'] or p['out_of_scope_actions']:
            raise Conflict('FINISH_REQUIREMENTS_OR_PENDING_REMAIN')
        # All non-retired operations must actually be observed. A replaced,
        # failed attempt may remain historical, not an unfulfilled operation.
        retired={name for event in s['mapping_history'] for name in event['retired']}
        if set(s['goal']['actions'])-set(s['turn'].get('completed_actions',[]))-retired:
            raise Conflict('FINISH_OPERATIONS_REMAIN')
        if any(self._current_evidence_gaps(s,n) for n in s['goal']['actions'] if n not in retired):
            raise Conflict('FINISH_CURRENT_EVIDENCE_REVALIDATION_REQUIRED')
        if self.isolated:
            s['phase']='ISOLATED_COMPLETE'
        elif not self.product_scope:
            self._assert_write_authority()
            authority=self._mission_authority()
            if authority is None:raise Conflict('ADOPTED_ENGINE_RELEASE_UNVERIFIED')
            s['mission_completion']={**authority,'binding_sha256':self._mission_binding(s),'evaluated_revision':s['revision']}
            s['phase']='VERIFIED_COMPLETE'
        else:
            self._assert_write_authority()
            from cu40_next_formal import FormalAudit
            if not isinstance(self.formal_audit,FormalAudit):raise Conflict('FORMAL_ACCEPTANCE_AND_PRODUCTION_AUTHORITY_UNVERIFIED')
            proof=self.formal_audit.audit(deepcopy(s),deadline=deadline)
            # audit() itself independently verifies every authorized condition.
            # Do not repeat those same external reads before the unchanged CAS.
            # A successful write/readback must exactly equal this verified state.
            if deadline is not None and time.monotonic()>=deadline:raise Conflict('FORMAL_AUDIT_BUDGET_EXHAUSTED')
            s['formal_proof']=proof;s['phase']='VERIFIED_COMPLETE'
        saved=self._save(s,s['revision']);actual=self._load()
        if actual!=saved:raise Conflict('COMPLETION_READBACK_CHANGED')
        return self._status(actual,fresh_verified_digest=digest(saved) if not self.isolated else None)
