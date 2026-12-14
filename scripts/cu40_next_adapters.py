"""Read-only adapters for the existing CU40 Python implementation.

No untrusted command string, external AI, host write, or new permission.
The production Current CAS/dispatch adapter is deliberately not represented as
available until actual Project registration and persistence are verified.
"""
import re
from cu40_next_runtime import Observation, Route, verified_failure, digest

SHA = re.compile(r'[0-9a-f]{40}\Z')
REPO = 'G-ACE-inc/server-core'


def adopted_components():
    # Load from the existing source tree. Never download/execute code on demand.
    from scripts.github_project_chat_turn_gate import plan_goal_actions, evaluate
    from scripts.chat_cu_continuation import api_read, discover_common_host_run, resume
    return plan_goal_actions, evaluate, api_read, discover_common_host_run, resume


def observation_routes(api_read, discover_common_host_run):
    def source_read(action, intent):
        sha=action.get('source_revision')
        if not isinstance(sha,str) or not SHA.fullmatch(sha):
            return Observation('FAILED',detail='SOURCE_REVISION_INVALID')
        raw=api_read(f'repos/{REPO}/commits/{sha}')
        if raw.get('sha') != sha:
            return Observation('UNKNOWN',detail='SOURCE_SHA_UNCONFIRMED')
        return Observation('OBSERVED',f'https://github.com/{REPO}/commit/{sha}',sha)

    def run_discovery(action, intent):
        sha=action.get('source_revision')
        if not isinstance(sha,str) or not SHA.fullmatch(sha):
            return Observation('FAILED',detail='SOURCE_REVISION_INVALID')
        record=discover_common_host_run(REPO,sha,api=api_read)
        if (record.get('observation') != 'EXISTING_COMMON_HOST_RUN_FOUND'
                or record.get('source_sha')!=sha or record.get('repository')!=REPO):
            return Observation('UNKNOWN',detail='ORIGINAL_RUN_UNCONFIRMED')
        return Observation('OBSERVED',record['evidence_url'],sha,detail='RUN_LOCATED_NOT_ACCEPTANCE')

    return {'source_read':Route(source_read,recover=source_read),'run_discovery':Route(run_discovery,recover=run_discovery)}


def existing_continuation(checkpoint, turn_state, goal, *, resume, api_read, owner_current, **evidence_options):
    """Recover exact existing receipt using the adopted routine; no resend."""
    if (checkpoint.get('repository') != REPO or checkpoint.get('cu_issue_url')!=owner_current
            or goal.get('scope',{}).get('current')!=owner_current or turn_state.get('scope')!=goal.get('scope')):
        raise ValueError('REPOSITORY_OR_CURRENT_SCOPE_MISMATCH')
    return resume(checkpoint,api=api_read,turn_state=turn_state,goal=goal,**evidence_options)


def isolated_source_routes(root, manifest, revision):
    """Local-only actual byte observation of the approved pinned source.

    Explicit allowlist supplied by the isolated test harness. Never executes
    source, writes files, or treats a verified blob as product acceptance.
    """
    from hashlib import sha1
    from pathlib import Path
    base=Path(root).resolve(strict=True)
    allowed=dict(manifest)
    if not SHA.fullmatch(revision): raise ValueError('PIN_INVALID')
    def verify_blob(action,intent):
        name=action.get('source_path')
        if name not in allowed or action.get('source_revision')!=revision:
            return verified_failure(action,intent,'isolated-manifest:'+digest(allowed),revision,'BLOB_NOT_ALLOWLISTED',category='INPUT_REJECTED')
        path=base/name
        resolved=path.resolve(strict=True)
        if not resolved.is_relative_to(base) or resolved!=path or not resolved.is_file():
            return verified_failure(action,intent,'isolated-manifest:'+digest(allowed),revision,'BLOB_PATH_INVALID',category='INPUT_REJECTED')
        data=resolved.read_bytes()
        blob=sha1(b'blob '+str(len(data)).encode()+b'\x00'+data).hexdigest()
        if blob!=allowed[name]: return verified_failure(action,intent,'isolated-blob:'+digest({'path':name,'actual':blob,'expected':allowed[name]}),revision,'BLOB_SHA_MISMATCH',category='VERIFIED_OBSERVATION_FAILED')
        return Observation('OBSERVED',f'https://github.com/{REPO}/blob/{revision}/{name}',
                           revision,detail='git-blob:'+blob)
    return {'isolated_blob_read':Route(verify_blob,recover=verify_blob)}


def command_syntax_evidence(command):
    """Reuse author-side validation, never send or execute the command."""
    from scripts.chat_host_command_prepare import validate_command
    result=validate_command(command)
    if result.get('syntax_only') is not True or result.get('dispatch_authorized') is not False:
        raise ValueError('UNEXPECTED_COMMAND_VALIDATION_CONTRACT')
    return result


def isolated_verifiers(root, manifest, revision):
    """Independent verification of the mapped file, never a candidate's PASS flag."""
    route=isolated_source_routes(root,manifest,revision)['isolated_blob_read']
    def verify(action,intent,candidate):
        if not isinstance(candidate,dict) or candidate.get('actual_path')!=action.get('source_path'):
            return verified_failure(action,intent,'isolated-candidate:'+digest(candidate),revision,'CANDIDATE_TARGET_MISMATCH',category='INPUT_REJECTED')
        return route.run(action,intent)
    return {'isolated_blob':verify}


def isolated_acceptance_verifiers(root, manifest, revision, requirements):
    """Trusted fixture configuration only; actual blobs re-read for every audit.

    This is not a product/old-12 acceptance verifier. The configuration must
    name exact expected pinned paths; a goal/candidate cannot pick them.
    """
    route=isolated_source_routes(root,manifest,revision)['isolated_blob_read']
    result={}
    for key, paths in requirements.items():
        if not isinstance(paths,list) or not paths or any(path not in manifest for path in paths):
            raise ValueError('FIXTURE_ACCEPTANCE_MAPPING_INVALID')
        def verifier(requirement,state,paths=tuple(paths)):
            from cu40_next_runtime import digest
            observed=[route.run({'source_path':path,'source_revision':revision},{}) for path in paths]
            if any(o.kind!='OBSERVED' for o in observed): return Observation('FAILED',detail='FIXTURE_BLOB_ACCEPTANCE_FAILED')
            return Observation('OBSERVED',observed[0].evidence,revision,'FIXTURE_ONLY:'+digest([o.detail for o in observed]))
        result[key]=verifier
    return result


# Source-owned isolated mission profile. The original Goal explicitly says
# "isolated product contribution ... only". This is not FormalAudit and
# must never be registered as a production/legacy-12 criterion verifier.
_NATIVE_RECOVERY_GOAL = 'c7ecc3da0d86ed35b1552057959d550879934fe49cd93dd12eabde27993e3a02'
_NATIVE_RECOVERY_SCOPE = 'CU445 direct Host native caller: recover original mutation response loss using existing status without replay; isolated product contribution T19/T20 only'
_NATIVE_RECOVERY_REQUIREMENTS = ('T19','T20','D08','A06','V06')
_NATIVE_RECOVERY_ACTIONS = {
    'connect-native-mutation-response-recovery': ('next-dbbdbca976124e9aad097b4877137c4c','a804c1d8fd4d4a7a2dc8dcc05faa4c71276fe201e1f53dc8aab63ce67d04e16f','53d47d44161b377fe4366fac2c3a59c1edd66841'),
    'connect-initial-original-submit-response-recovery': ('next-01868e82395247c6b317b7f34c98445c','d6ae1449f64388157ea79df26c6a0e00e8f248412527719c25d83f6d93ab46d4','bd644ecff9e8cc055f0234f5995b68d24f807d79'),
    'connect-saved-reconcile-terminal-event-readback': ('next-6b5bf14eb4f34f4f9e52f4581b85e2e0','8f3595678636b16200078799d49a97a4f931e9200ceb6a3497ec20a701b6b6ad','a0573f32b70bf6908b0b2e945f73620e72181b4e'),
}
# Exact authenticated Host request originals, not self-reported pass flags.
_NATIVE_RECOVERY_ORIGINALS = {
    'lost_reply': (49255228531,'req_768a4b5147bb4b4b8fc64d20','45166cd1f4b957d116d0f068ca93d02e430e6655','2430756bdae451dacc25b22fb685131d7aa20b6ea9c5e3e5c6a7c0ddce602953'),
    'stale_reply': (49256573199,'req_f3e58d8c96144808bdfa9239','cd89f2238b88abe5784e023b4bf089abff7839f2','5818ddd064effcf4927f0116cdafc0fdefb05e8c111a6a2e565bd89eccfd4ff1'),
    'saved_reconcile': (49265107067,'req_dcec1f6013ae33bfb03d43e9','f99db4cd8707190ddccd184da7eec65b6136a466','3d8efbb8ef1b03a22256cd84118d6aac6b5f38aae742057daaacddf28e1009fe'),
}


def _read_isolated_host_original(locator):
    """Use the adopted observation reader and exact local Writer original.

    The Writer output is checked against independently authenticated workflow
    metadata, not against its own manifest. No dispatch or artifact publication.
    """
    import hashlib,json,time
    from pathlib import Path
    from scripts.chat_host_observation_gh_restore import restore, private_host_output
    from scripts.servercore_host_output_export import load_record
    import zipfile
    run_id,request_id,revision,stdout_sha=locator
    run=bounded_gh_runner(time.monotonic()+45)
    receipt=restore(REPO,run_id,request_id,run=run)
    streams=receipt.get('stream_metadata') or {}
    if (receipt.get('source_sha')!=revision or receipt.get('expected_sha')!=revision
            or receipt.get('command_id')!='host.command' or receipt.get('result_verified') is not True
            or receipt.get('exit_code')!=0 or receipt.get('source_truncated') is not False
            or streams.get('stdout',{}).get('sha256')!=stdout_sha
            or streams.get('stderr',{}).get('bytes')!=0):
        raise ValueError('ISOLATED_SEMANTIC_HOST_ORIGINAL_UNVERIFIED')
    # Use the existing Gserver ledger if available. The already-existing
    # private Artifact reader is a read-only fallback, never a new export.
    try:
        root=Path.home()/'.local/state/gserver-terminal/results'
        record=load_record(request_id,root)
        raw={key:record[key].encode('utf-8') for key in ('stdout','stderr')}
    except (OSError,ValueError,KeyError,TypeError):
        with private_host_output(None,request_id,streams,run=run) as (archive,_):
            with zipfile.ZipFile(archive) as z:
                raw={key:z.read(key+'.txt') for key in ('stdout','stderr')}
    for key,data in raw.items():
        meta=streams[key]
        if (len(data)!=meta.get('bytes') or len(data.decode('utf-8'))!=meta.get('chars')
                or hashlib.sha256(data).hexdigest()!=meta.get('sha256')):
            raise ValueError('ISOLATED_SEMANTIC_HOST_STREAM_MISMATCH')
    facts=json.loads(raw['stdout'])
    if not isinstance(facts,dict):raise ValueError('ISOLATED_SEMANTIC_HOST_FACTS_INVALID')
    return facts


def _scoped_native_recovery_profile(snapshot):
    expected_scope={'current':'https://github.com/G-ACE-inc/server-core/issues/445','intent':_NATIVE_RECOVERY_SCOPE}
    goal=snapshot.get('goal',{})
    return (snapshot.get('goal_identity')==_NATIVE_RECOVERY_GOAL and snapshot.get('owner_current')==expected_scope['current']
        and goal.get('scope')==expected_scope and goal.get('objective')==_NATIVE_RECOVERY_SCOPE
        and goal.get('requirements')=={k:{'status':'MISSING','description':'Isolated actual product contribution only, not formal acceptance'} for k in _NATIVE_RECOVERY_REQUIREMENTS})


def _native_recovery_facts(snapshot, verify, read_original):
    """Independently join actual reserved effects and behavioral originals.

    The argument functions are trusted Python composition/test seams, never
    supplied by a Goal, manifest, native envelope or candidate. Return
    per-criterion facts; no generic OBSERVED-count acceptance.
    """
    from copy import deepcopy
    import time
    if not _scoped_native_recovery_profile(snapshot):return {}
    actions=snapshot['goal']['actions'];completed=snapshot['turn'].get('completed_actions',[])
    if set(actions)!=set(_NATIVE_RECOVERY_ACTIONS) or set(completed)!=set(actions) or snapshot['turn'].get('pending_actions') or len(completed)!=len(actions):return {}
    observations=snapshot['observations'];expected=[]
    for name,(identifier,action_sha,revision) in _NATIVE_RECOVERY_ACTIONS.items():
        action=actions[name];intent=snapshot['intents'].get(name,{});candidate=snapshot['candidates'].get(name,{});obs=observations.get(name,{})
        if (digest(action)!=action_sha or intent.get('payload_digest')!=action_sha
                or intent.get('id')!=identifier or intent.get('state')!='OBSERVED'
                or candidate.get('goal_identity')!=_NATIVE_RECOVERY_GOAL or candidate.get('operation_id')!=identifier
                or candidate.get('action_digest')!=action_sha or candidate.get('result',{}).get('source_revision')!=revision
                or obs.get('id')!=identifier or obs.get('kind')!='OBSERVED' or obs.get('revision')!=revision):return {}
        proof=verify(deepcopy(action),{**deepcopy(intent),'io_deadline_monotonic':time.monotonic()+45},deepcopy(candidate['result']))
        if (proof.kind!='OBSERVED' or proof.revision!=revision or proof.evidence!=obs.get('evidence') or proof.detail!=obs.get('detail')):return {}
        expected.append((name,identifier,revision,proof.evidence))
    # All three were real source effects. Verify the actual final child CLI
    # response and the controlled lost-reply behavior independently.
    facts={}
    try:lost=read_original(_NATIVE_RECOVERY_ORIGINALS['lost_reply'])
    except (OSError,RuntimeError,ValueError,KeyError,TypeError):return facts
    rows=lost.get('full_observed',[])
    observed=[(r.get('action'),r.get('operation_id'),r.get('revision'),r.get('evidence')) for r in rows if isinstance(r,dict) and r.get('kind')=='OBSERVED']
    if (lost.get('actual_subprocess') is not True or lost.get('same_revision') is not True
            or lost.get('reconnected_revision')!=14 or lost.get('pending')!={}
            or lost.get('formal_verified_complete') is not False or len(observed)!=len(expected)
            or set(observed)!=set(expected)):return facts
    facts['T19']='actual-child-cli-three-bound-source-effects'
    terminal=lost.get('terminal_event') or {};last=expected[-1]
    if (lost.get('fault_injection')!='POST_SUBPROCESS_RESPONSE_DISCARD'
            or lost.get('calls')!=['resume-existing','status'] or lost.get('lost_revision')!=[14]
            or (terminal.get('action'),terminal.get('operation_id'),terminal.get('revision'),terminal.get('evidence'))!=last
            or terminal.get('kind')!='OBSERVED'):return facts
    facts['T20']='same-goal-lost-reply-recovered-without-replay'
    try:stale=read_original(_NATIVE_RECOVERY_ORIGINALS['stale_reply'])
    except (OSError,RuntimeError,ValueError,KeyError,TypeError):return facts
    if (stale.get('actual_stale_child_calls')!=['resume-existing','status']
            or stale.get('original_direct_revision')!=14 or stale.get('pause_refusal_calls')!=['resume-existing']
            or stale.get('original_stale_error')!={'original_error':'NATIVE_CONSUMER_COMMAND_STALE','original_operation':'resume-existing','replayed':False}
            or stale.get('protected_writer_activated') is not False or stale.get('formal_acceptance') is not False):return facts
    # The actual saved-candidate caller branch is a separate obligation. The
    # generic lost-reply test above cannot discharge it. Until a fixed,
    # independently verified Host original exists, leave the associated
    # continuation/state/negative-test requirements unaccepted.
    saved_locator=_NATIVE_RECOVERY_ORIGINALS.get('saved_reconcile')
    if saved_locator is None:return facts
    try:saved=read_original(saved_locator)
    except (OSError,RuntimeError,ValueError,KeyError,TypeError):return facts
    if (saved.get('actual_subprocess') is not True or saved.get('candidate_preexisting') is not True
            or saved.get('request_identity_matched') is not True or saved.get('reconciled') is not True
            or saved.get('submitted') is not False or saved.get('calls')!=['status','resume-existing']
            or saved.get('pending_cleared') is not True or saved.get('wrong_request_no_mutation') is not True
            or saved.get('operation_id_unchanged') is not True or saved.get('formal_acceptance') is not False
            or saved.get('operation_id')!='next-11a099b240d14e568212e761bfd83bbd'
            or saved.get('canary_goal')!='322c982fb61fd09e50f1077f449c720fe0e9f13e5b36a6c296b242736edb11c8'
            or saved.get('prior_negative_run')!=49264518377 or saved.get('original_private_artifact')!=16740161713
            or (saved.get('terminal') or {}).get('operation_id')!=saved['operation_id']
            or (saved.get('terminal') or {}).get('kind')!='OBSERVED'
            or (saved.get('audit') or {}).get('goal_identity')!=_NATIVE_RECOVERY_GOAL):return facts
    facts.update(D08='saved-original-terminal-event-and-pending-clearance',A06='exact-original-id-no-replay-stale-and-pause-rejection',V06='scoped-live-negative-and-response-loss-behavior')
    return facts


def live_isolated_acceptance_verifiers(store, routes, *, snapshot=None):
    """Source-owned isolated semantic evaluation, never a production grant.

    Other missions remain unaccepted until their own trusted criterion
    implementation exists. No manifest-selected callback or default pass.
    """
    from cu40_next_isolated_store import IsolatedStore
    from cu40_next_installed import candidate_revision
    if type(store) is not IsolatedStore:return {}
    state=store.load() if snapshot is None else snapshot
    if not _scoped_native_recovery_profile(state):return {}
    revision=candidate_revision()  # verify the actual committed evaluator/CLI tree
    cache={}
    verify=native_source_effect_verifier(routes)
    def evaluator(key):
        def evaluate(requirement,snapshot):
            if not _scoped_native_recovery_profile(snapshot) or requirement!=snapshot['goal']['requirements'][key]:
                return Observation('UNKNOWN',detail='ISOLATED_SEMANTIC_SCOPE_MISMATCH')
            binding=digest({k:snapshot[k] for k in ('goal_identity','goal_digest','mapping_digest','intents','candidates','observations')})
            if binding not in cache:
                cache.clear();cache[binding]=_native_recovery_facts(snapshot,verify,_read_isolated_host_original)
            fact=cache[binding].get(key)
            if not fact:return Observation('UNKNOWN',detail='ISOLATED_SEMANTIC_CONDITION_UNVERIFIED:'+key)
            locator=_NATIVE_RECOVERY_ORIGINALS['lost_reply' if key in ('T19','T20') else 'saved_reconcile']
            return Observation('OBSERVED',f'https://github.com/{REPO}/actions/runs/{locator[0]}',revision,
                'SCOPED_ISOLATED_CONTRIBUTION_ONLY:'+key+':'+fact+':'+binding)
        return evaluate
    return {key:evaluator(key) for key in _NATIVE_RECOVERY_REQUIREMENTS}


def bound_isolated_semantic_resolver(criterion_reader, binding_authorizer, semantic_verifiers):
    """Independent requirement inventory and semantics from trusted composition.

    Goal/candidate data never selects authority. A completed action alone is
    not a semantic pass; independently supplied evaluators check originals.
    """
    from copy import deepcopy
    from cu40_next_runtime import Runtime
    if (not callable(criterion_reader) or not callable(binding_authorizer)
            or not isinstance(semantic_verifiers,dict) or any(not callable(v) for v in semantic_verifiers.values())):
        raise ValueError('SEMANTIC_COMPOSITION_INVALID')
    evaluators=dict(semantic_verifiers)
    def resolve(snapshot):
        inventory=criterion_reader(deepcopy(snapshot))
        if not isinstance(inventory,dict):return {}
        result={}
        for key,definition in snapshot['goal']['requirements'].items():
            entry=inventory.get(key)
            if (not isinstance(entry,dict) or set(entry)!={'requirement_sha256','condition','verifier'}
                    or entry['requirement_sha256']!=digest(definition) or not isinstance(entry['verifier'],str)
                    or entry['verifier'] not in evaluators):continue
            entry=deepcopy(entry)
            def evaluate(requirement,state,key=key,entry=entry):
                linked,_=Runtime._requirement_applicability(state,key,requirement)
                if (requirement!=state['goal']['requirements'].get(key) or digest(requirement)!=entry['requirement_sha256']
                        or not linked or not linked<=set(state['turn'].get('completed_actions',[]))):
                    return Observation('UNKNOWN',detail='SEMANTIC_REQUIREMENT_OR_WORK_MISMATCH')
                if binding_authorizer(key,deepcopy(entry),deepcopy(state)) is not True:
                    return Observation('UNKNOWN',detail='SEMANTIC_BINDING_UNAUTHORIZED')
                observation=evaluators[entry['verifier']](deepcopy(entry['condition']),deepcopy(state))
                fresh=criterion_reader(deepcopy(state))
                if (not isinstance(fresh,dict) or fresh.get(key)!=entry
                        or binding_authorizer(key,deepcopy(entry),deepcopy(state)) is not True):
                    return Observation('UNKNOWN',detail='SEMANTIC_BINDING_CHANGED')
                if not isinstance(observation,Observation):return Observation('UNKNOWN',detail='SEMANTIC_RESULT_INVALID')
                return observation
            result[key]=evaluate
        return result
    return resolve



def committed_isolated_semantic_resolver(store, routes):
    """Use independently authored, committed task criteria; never candidate claims.

    The fixed runtime checkout, not Goal/candidate inputs, selects the criteria.
    This is isolated task acceptance only, not formal product authorization.
    A work result must match its pre-work source/CI mapping and the independently
    pinned acceptance test must really have executed in the required CI job.
    """
    import json, subprocess, time
    from pathlib import Path
    from cu40_next_installed import candidate_revision
    from cu40_next_runtime import Runtime, PRODUCT_CURRENT
    from scripts.chat_cu_continuation import api_read
    path_name='operations/cu40-next-isolated-criteria.json'
    root=Path(__file__).resolve().parent.parent
    verify=native_source_effect_verifier(routes)
    def inventory(snapshot):
        path=root/path_name
        if not path.is_file() or path.resolve()!=path:return {}
        revision=candidate_revision()
        raw=subprocess.run(['git','-C',str(root),'show',revision+':'+path_name],check=True,capture_output=True,timeout=5).stdout
        if raw!=path.read_bytes():return {}
        definitions=json.loads(raw)
        if not isinstance(definitions,list):return {}
        out={}
        for key,req in snapshot['goal']['requirements'].items():
            rows=[row for row in definitions if isinstance(row,dict) and row.get('requirement')==req]
            if len(rows)!=1:continue
            row=rows[0]
            if set(row)!={'requirement','condition'}:continue
            out[key]={'requirement_sha256':digest(req),'condition':{**row['condition'],'requirement_id':key},'verifier':'committed-source-ci-test'}
        return out
    def authorized(key,entry,s):
        c=entry['condition']
        if (set(c)!={'owner_current','intent','base_revision','work_paths','required_ci','test_path','test_blob','workflow_blob','step','test_name','requirement_id'}
                or s.get('owner_current')!=PRODUCT_CURRENT or c['owner_current']!=PRODUCT_CURRENT
                or s['goal']['scope']!={'current':PRODUCT_CURRENT,'intent':c['intent']}
                or key!=c['requirement_id']):return False
        linked,_=Runtime._requirement_applicability(s,key,s['goal']['requirements'][key])
        mutations=[s['goal']['actions'][n] for n in linked if s['goal']['actions'][n].get('effect')=='mutate']
        return (len(mutations)==1 and mutations[0].get('verification_route')=='native_effect_readback'
                and mutations[0].get('source_revision')==c['base_revision']
                and mutations[0].get('work_paths')==c['work_paths']
                and mutations[0].get('required_ci')==c['required_ci'])
    def semantic(c,s):
        key=c['requirement_id']; linked,_=Runtime._requirement_applicability(s,key,s['goal']['requirements'][key])
        names=[n for n in linked if s['goal']['actions'][n].get('effect')=='mutate']
        if len(names)!=1:return Observation('UNKNOWN',detail='COMMITTED_CRITERION_WORK_MISMATCH')
        name=names[0]; action=s['goal']['actions'][name]; intent=s['intents'].get(name,{}); candidate=s['candidates'].get(name,{})
        if (candidate.get('operation_id')!=intent.get('id') or candidate.get('action_digest')!=digest(action)
                or candidate.get('goal_identity')!=s['goal_identity'] or s['observations'].get(name,{}).get('kind')!='OBSERVED'):
            return Observation('UNKNOWN',detail='COMMITTED_CRITERION_ORIGINAL_MISSING')
        deadline=time.monotonic()+20
        read_intent={**intent,'io_deadline_monotonic':deadline}
        result=candidate.get('result',{})
        original=verify(action,read_intent,result)
        if original.kind!='OBSERVED' or original.revision!=s['observations'][name].get('revision'):
            return Observation('UNKNOWN',detail='COMMITTED_CRITERION_SOURCE_CI_UNVERIFIED')
        rev=original.revision
        if len(c['required_ci'])!=1:return Observation('UNKNOWN',detail='COMMITTED_CRITERION_CI_UNSUPPORTED')
        required=c['required_ci'][0]
        for path,blob in ((c['test_path'],c['test_blob']),(required['workflow_path'],c['workflow_blob'])):
            observed=routes['source_blob_read'].run({'source_revision':rev,'source_path':path,'source_blob':blob},read_intent)
            if observed.kind!='OBSERVED' or observed.revision!=rev:
                return Observation('UNKNOWN',detail='COMMITTED_CRITERION_TEST_SOURCE_CHANGED')
        check=result['required_ci'][0]
        runner=bounded_gh_runner(deadline)
        run_id=check['run_id']; attempt=check['run_attempt']
        jobs=api_read(f'repos/{REPO}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100',run=runner)
        if jobs.get('total_count',0)>100:return Observation('UNKNOWN',detail='COMMITTED_CRITERION_JOB_PAGE_UNVERIFIED')
        matches=[j for j in jobs.get('jobs',[]) if j.get('name') in required['required_jobs']]
        if len(matches)!=1 or len(required['required_jobs'])!=1:return Observation('UNKNOWN',detail='COMMITTED_CRITERION_JOB_UNVERIFIED')
        j=matches[0]
        if (j.get('head_sha')!=rev or j.get('run_id')!=run_id or j.get('run_attempt')!=attempt
                or j.get('status')!='completed' or j.get('conclusion')!='success'
                or len([step for step in j.get('steps',[]) if step.get('name')==c['step'] and step.get('conclusion')=='success'])!=1):
            return Observation('UNKNOWN',detail='COMMITTED_CRITERION_TEST_STEP_UNVERIFIED')
        log=runner(['gh','api',f'repos/{REPO}/actions/jobs/{j["id"]}/logs'],check=True,capture_output=True,text=True).stdout
        if len(log)>8000000 or not re.search(r'(?m)^.*\b'+re.escape(c['test_name'])+r'\s+\([^\n]*\) \.\.\. ok\s*
    """Reuse gh-backed adopted readback; bound each child by the same deadline."""
    import subprocess,time
    def run(argv, **kwargs):
        if (not isinstance(argv,list) or argv[:2]!=['gh','api'] or len(argv)!=3
                or not isinstance(argv[2],str) or not argv[2].startswith('repos/')):
            raise ValueError('READ_ONLY_GH_ROUTE_REQUIRED')
        remaining=deadline-time.monotonic()
        if remaining<=0: raise TimeoutError('READBACK_BUDGET_EXHAUSTED')
        kwargs['timeout']=min(remaining,kwargs.get('timeout',remaining))
        return subprocess.run(argv,**kwargs)
    return run


def verify_adopted_manifest_authority(manifest):
    from cu40_next_runtime import digest
    required={k:manifest[k] for k in ('owner_current','source_revision','blobs')}
    if digest(required)!='c635ddce858d95b22b3a70660d06377e13a82e2462babe3b8ad68f3358b30cd8':
        raise ValueError('ADOPTED_MANIFEST_AUTHORITY_MISMATCH')
    return required


def verify_adopted_source_tree(root,manifest):
    """Verify pinned import tree before invoking adopted code, not after import."""
    from pathlib import Path
    from hashlib import sha1
    base=Path(root).resolve(strict=True)
    required={'scripts/github_project_chat_turn_gate.py','scripts/work_routine_design_entry_gate.py',
              'scripts/chat_cu_continuation.py','scripts/chat_host_observation_gh_restore.py',
              'scripts/chat_host_observation_artifact_readback.py','scripts/servercore_host_output_artifact_assemble.py',
              'scripts/servercore_terminal_late_receipt.py','scripts/servercore_bounded_result_poll.py',
              'scripts/servercore_host_output_private_artifact_publish.py','scripts/servercore_host_output_cipher_inbox.py',
              'scripts/servercore_host_output_gateway_relay.py','scripts/servercore_host_output_export.py',
              'scripts/chat_host_command_prepare.py'}
    if not required<=set(manifest): raise ValueError('PINNED_IMPORT_MANIFEST_INCOMPLETE')
    if (base/'scripts/__init__.py').exists(): raise ValueError('UNEXPECTED_PACKAGE_INITIALIZER')
    for name,blob in manifest.items():
        path=base/name
        if not isinstance(name,str) or not isinstance(blob,str) or not SHA.fullmatch(blob) or not path.is_file() or path.resolve()!=path or not path.is_relative_to(base):
            raise ValueError('PINNED_SOURCE_PATH_INVALID')
        data=path.read_bytes()
        actual=sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
        if actual!=blob: raise ValueError('PINNED_SOURCE_DIGEST_MISMATCH')
    return base


def load_pinned_adopted_components(root, manifest):
    """Pin the adopted scripts namespace for the owner process, including late imports.

    Provider top-level modules remain independent. A different preloaded scripts
    namespace/module is rejected, never silently replaced. The manifest finder
    remains active because the adopted routines perform delayed imports.
    """
    import sys
    import _imp
    from pathlib import Path
    from hashlib import sha1
    from importlib.machinery import ModuleSpec, SourceFileLoader
    from importlib.util import module_from_spec, spec_from_file_location
    base=verify_adopted_source_tree(root,manifest)
    expected=base/'scripts'
    pins={name[:-3].replace('/','.'):(base/name,blob) for name,blob in manifest.items()
          if name.startswith('scripts/') and name.endswith('.py')}
    if any('.' in name[len('scripts.'):] for name in pins):
        raise ValueError('PINNED_IMPORT_NAMESPACE_MISMATCH')

    class PinnedLoader(SourceFileLoader):
        def get_code(self,fullname):
            path,blob=pins[fullname]
            if path.resolve()!=path or not path.is_file():raise ImportError('PINNED_SOURCE_PATH_INVALID')
            raw=path.read_bytes()
            if sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()!=blob:
                raise ImportError('PINNED_SOURCE_DIGEST_MISMATCH')
            # Compile verified bytes, not an unrelated or stale __pycache__ entry.
            return self.source_to_code(raw,str(path))

    class PinnedFinder:
        cu40_pinned_scripts=(str(expected),tuple(sorted((n,str(path),blob) for n,(path,blob) in pins.items())))
        def find_spec(self,fullname,path=None,target=None):
            if not fullname.startswith('scripts.'):return None
            if fullname not in pins:raise ImportError('PINNED_IMPORT_NOT_IN_MANIFEST:'+fullname)
            if list(path or ())!=[str(expected)]:raise ImportError('PINNED_IMPORT_NAMESPACE_MISMATCH')
            origin,_=pins[fullname]
            return spec_from_file_location(fullname,origin,loader=PinnedLoader(fullname,str(origin)))

    finder=PinnedFinder(); package=None; created=False; added=False; old_paths=None; old_locations=None
    _imp.acquire_lock()
    try:
        active=[x for x in sys.meta_path if hasattr(x,'cu40_pinned_scripts')]
        if any(x.cu40_pinned_scripts!=finder.cu40_pinned_scripts for x in active):
            raise ValueError('PINNED_IMPORT_NAMESPACE_MISMATCH')
        def check_loaded():
            for name,module in tuple(sys.modules.items()):
                if not name.startswith('scripts.'):continue
                if name not in pins or module is None or not getattr(module,'__file__',None) or Path(module.__file__).resolve()!=pins[name][0]:
                    raise ValueError('PINNED_IMPORT_ORIGIN_MISMATCH:'+name)
        check_loaded()
        package=sys.modules.get('scripts')
        if package is None:
            spec=ModuleSpec('scripts',None,is_package=True);spec.submodule_search_locations=[str(expected)]
            package=module_from_spec(spec);sys.modules['scripts']=package;created=True
        else:
            paths=list(getattr(package,'__path__',()))
            if getattr(package,'__file__',None) is not None or not paths or Path(paths[0]).resolve()!=expected:
                raise ValueError('PINNED_IMPORT_NAMESPACE_MISMATCH')
            old_paths=package.__path__;old_locations=package.__spec__.submodule_search_locations
            package.__path__=[str(expected)];package.__spec__.submodule_search_locations=package.__path__
        if not active:sys.meta_path.insert(0,finder);added=True
        result=adopted_components()
        check_loaded()
        return result
    except BaseException:
        # If import began, keep its verified namespace/finder bound; removing it
        # while surviving modules still reference it would enable mixed roots.
        if added and not any(n.startswith('scripts.') for n in sys.modules):
            sys.meta_path.remove(finder)
            if created:sys.modules.pop('scripts',None)
            elif old_paths is not None:
                package.__path__=old_paths;package.__spec__.submodule_search_locations=old_locations
        raise
    finally:
        _imp.release_lock()


def existing_host_receipt_route(api_read, restore_read, private_read, resume, *, contabo_writer_read=None, owner_semantics=False):
    """Observe an *existing* request through adopted artifact and continuation readers.

    Never executes or settles the original mutation. This action's result is
    only evidence that a correlated original receipt was read and verified.
    Caller binds exact request commit/blob/Run and owner intent in its mapping.
    """
    import base64,json
    from hashlib import sha1,sha256
    from cu40_next_runtime import digest
    from scripts.chat_host_observation_gh_restore import continuation_checkpoint
    def observe(action,intent):
        if owner_semantics and (action.get('require_host_success') is not True or owner_readback_spec(action) is None):
            return Observation('UNKNOWN',detail='OWNER_ORIGINAL_MAPPING_INVALID')
        rid=action.get('request_id'); rev=action.get('source_revision'); blob=action.get('request_blob'); run_id=action.get('run_id'); owner=action.get('owner_current')
        if (action.get('effect')!='observe' or not isinstance(rid,str) or not re.fullmatch(r'req_[a-f0-9]{24}',rid)
                or not isinstance(rev,str) or not SHA.fullmatch(rev) or not isinstance(blob,str) or not SHA.fullmatch(blob)
                or type(run_id) is not int or run_id<=0 or not isinstance(owner,str)):
            return Observation('FAILED',detail='ORIGINAL_RECEIPT_MAPPING_INVALID')
        path='.github/chat-host-requests/'+rid+'.json'
        commit=api_read(f'repos/{REPO}/commits/{rev}',intent)
        if commit.get('sha')!=rev or len([x for x in commit.get('files',[]) if x.get('filename')==path and x.get('sha')==blob and x.get('status')=='added'])!=1:
            return Observation('UNKNOWN',detail='ORIGINAL_REQUEST_COMMIT_UNCONFIRMED')
        if action.get('require_host_success') and len(commit.get('files',[]))!=1:
            return Observation('FAILED',detail='PREPARED_REQUEST_COMMIT_NOT_ISOLATED')
        record=api_read(f'repos/{REPO}/git/blobs/{blob}',intent)
        if record.get('sha')!=blob or record.get('encoding')!='base64': return Observation('UNKNOWN',detail='ORIGINAL_REQUEST_BLOB_UNCONFIRMED')
        raw=base64.b64decode(''.join(record['content'].split()),validate=True)
        if sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()!=blob: return Observation('FAILED',detail='ORIGINAL_REQUEST_BLOB_MISMATCH')
        if action.get('expected_request_sha256') and sha256(raw).hexdigest()!=action['expected_request_sha256']:
            return Observation('FAILED',detail='PREPARED_REQUEST_BYTES_MISMATCH')
        request=json.loads(raw)
        scope=request.get('chat_decision_checkpoint',{}).get('scope')
        if scope!={'current':owner,'intent':action.get('intent')}: return Observation('FAILED',detail='ORIGINAL_REQUEST_SCOPE_MISMATCH')
        recovered=restore_read(REPO,run_id,rid,intent)
        if recovered.get('source_sha')!=rev or recovered.get('request_id')!=rid or recovered.get('repository')!=REPO or recovered.get('run_id')!=run_id:
            return Observation('UNKNOWN',detail='ORIGINAL_OBSERVATION_MISMATCH')
        if action.get('require_host_success'):
            target=recovered.get('target_evidence');bounded=request['bounded_host_request']; streams=recovered.get('stream_metadata') or {}
            if bounded.get('host_target')=='gserver':
                if (not isinstance(target,dict) or target.get('host_target')!='gserver' or target.get('repository')!=bounded['repository']
                        or target.get('dispatcher_sha')!=rev or recovered.get('expected_sha')!=rev
                        or not SHA.fullmatch(str(target.get('repo_sha',''))) or target.get('repo_sha')!=recovered.get('host_sha')
                        or target.get('command_sha256')!=action.get('expected_command_sha256')
                        or any(target.get(k+'_sha256')!=streams.get(k,{}).get('sha256') for k in ('stdout','stderr'))):
                    return Observation('UNKNOWN',detail='PREPARED_TARGET_EVIDENCE_UNVERIFIED')
            elif bounded.get('host_target') is None:
                # Contabo's public receipt identifies the dispatcher, not the
                # target repo or command. Require original Writer ledger proof.
                if contabo_writer_read is None:return Observation('UNKNOWN',detail='CONTABO_WRITER_READBACK_REQUIRED')
                try: ledger=contabo_writer_read(rid,intent)
                except Exception:return Observation('UNKNOWN',detail='CONTABO_WRITER_READBACK_UNAVAILABLE')
                from scripts.chatgpt_isolated_request_select import prepare_data
                selected=prepare_data(request)['bounded_host_request']['command']
                if sha256(selected.encode()).hexdigest()!=action.get('expected_command_sha256'):
                    return Observation('UNKNOWN',detail='CONTABO_SELECTED_COMMAND_UNVERIFIED')
                if not verify_contabo_writer(ledger,bounded,recovered,{**action,'expected_selected_command_bytes':len(selected.encode())},rev,rid):
                    return Observation('UNKNOWN',detail='CONTABO_WRITER_EVIDENCE_UNVERIFIED')
            else:return Observation('UNKNOWN',detail='UNKNOWN_HOST_TARGET')
        checkpoint=continuation_checkpoint(recovered,owner)
        read=lambda path:api_read(path,intent)
        expected=recovered.get('stream_metadata')
        if recovered.get('result_verified') is not True:
            diagnostic=resume(checkpoint,api=read)
            late=diagnostic.get('late_host_receipt')
            if not late: return Observation('UNKNOWN',detail='ORIGINAL_RECEIPT_UNRESOLVED')
            expected=late.get('stream_metadata')
        if not expected: return Observation('UNKNOWN',detail='ORIGINAL_STREAM_METADATA_MISSING')
        owner_result=None
        with private_read(rid,expected,intent) as archive:
            observed=resume(checkpoint,api=read,host_output_zip=archive)
            if owner_semantics and observed.get('observation') in ('READY_FOR_ACCEPTANCE_VERIFICATION','CORRELATED_LATE_HOST_SUCCESS'):
                # This archive has been correlated with the original request and
                # independently verified streams by the adopted continuation.
                # Inspect only its structured result; never export plaintext.
                proof=observed.get('verified_host_output')
                if (not isinstance(proof,dict) or proof.get('output_complete') is not True
                        or proof.get('request_id')!=rid):
                    return Observation('UNKNOWN',detail='OWNER_ORIGINAL_OUTPUT_INCOMPLETE')
                owner_result=owner_original_output(action,archive,proof)
                if owner_result is None:
                    return Observation('UNKNOWN',observed.get('evidence_url',''),rev,'OWNER_ORIGINAL_FACTS_UNVERIFIED',progress={'request_id':rid,'streams_sha256':digest(proof['streams']),'original_output_verified':True})
        proof=observed.get('verified_host_output')
        if not isinstance(proof,dict) or proof.get('output_complete') is not True or proof.get('request_id')!=rid:
            return Observation('UNKNOWN',detail='ORIGINAL_OUTPUT_INCOMPLETE')
        if action.get('require_host_success') and observed['observation'] not in ('READY_FOR_ACCEPTANCE_VERIFICATION','CORRELATED_LATE_HOST_SUCCESS'):
            if observed['observation'] in ('CORRELATED_HOST_OPERATION_FAILED','CORRELATED_LATE_HOST_FAILURE'):
                return verified_failure(action,intent,observed['evidence_url'],rev,'HOST_OPERATION_NOT_SUCCESS:'+observed['observation'])
            return Observation('UNKNOWN',detail='HOST_TERMINAL_FAILURE_UNVERIFIED:'+observed['observation'])
        if owner_semantics:
            if owner_result is None:return Observation('UNKNOWN',detail='OWNER_ORIGINAL_FACTS_UNVERIFIED')
            return Observation('OBSERVED',observed['evidence_url'],rev,
                'OWNER_ORIGINAL_FACTS:'+owner_result['kind']+':'+owner_result['facts_sha256'],
                progress={'owner_original':owner_result,'request_id':rid,'streams_sha256':digest(proof['streams'])})
        return Observation('OBSERVED',observed['evidence_url'],rev,
            'RECEIPT_ONLY:'+observed['observation']+':'+digest(proof['streams']))
    return Route(observe,recover=observe)


def live_read_only_routes(*, include_recovery=False, contabo_writer_read=None, include_owner_readback=False):
    """Actual existing gh/Artifact/Continuation entry; no new token or send."""
    import time
    from contextlib import contextmanager
    from scripts.chat_cu_continuation import api_read,discover_common_host_run,resume
    from scripts.chat_host_observation_gh_restore import restore,private_host_output
    def runner(intent):return bounded_gh_runner(intent.get('io_deadline_monotonic',time.monotonic()+20))
    def read(path,intent):return api_read(path,run=runner(intent))
    def restore_read(repo,rid,request,intent):
        # Preserve only target identifiers from the exact archive independently
        # validated by adopted restore. Never expose raw output or free text.
        import json,zipfile
        from pathlib import Path
        target={}; run=runner(intent)
        def capture(argv,**kwargs):
            result=run(argv,**kwargs)
            output=kwargs.get('stdout')
            if output is not None and argv[2].startswith(f'repos/{repo}/actions/artifacts/') and argv[2].endswith('/zip'):
                output.flush()
                with zipfile.ZipFile(Path(output.name)) as z:
                    if z.namelist()==['gace-chat-host-observation.json'] and z.getinfo(z.namelist()[0]).file_size<=32768:
                        raw=json.loads(z.read(z.namelist()[0])); evidence=raw.get('target_evidence')
                        if isinstance(evidence,dict):
                            target.update({k:evidence[k] for k in ('host_target','repository','repo_sha','dispatcher_sha','command_sha256','stdout_sha256','stderr_sha256') if k in evidence})
            return result
        result=restore(repo,rid,request,run=capture)
        return {**result,'target_evidence':target}

    @contextmanager
    def private_read(request,expected,intent):
        with private_host_output(None,request,expected,run=runner(intent)) as (archive,_): yield archive
    def source_read(a,i):
        return observation_routes(lambda path:read(path,i),discover_common_host_run)['source_read'].run(a,i)
    def run_discovery(a,i):
        return observation_routes(lambda path:read(path,i),discover_common_host_run)['run_discovery'].run(a,i)
    receipt=existing_host_receipt_route(read,restore_read,private_read,resume,contabo_writer_read=contabo_writer_read)
    routes={'source_read':Route(source_read,recover=source_read),'run_discovery':Route(run_discovery,recover=run_discovery),
            'existing_host_receipt':receipt, **canonical_read_routes(read)}
    @contextmanager
    def download_zero(repo,artifact_id,intent):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from scripts.chat_host_observation_gh_restore import _download_artifact
        with TemporaryDirectory(prefix='cu40-next-zero-read-') as tmp:
            path=Path(tmp)/'evidence.zip'
            _download_artifact(repo,artifact_id,path,16*1024*1024,runner(intent))
            yield path
    routes['zero_search_read']=zero_search_route(read,download_zero)
    routes['ci_policy_read']=ci_policy_read_route(read)
    recoverers={'prepared_host_receipt':prepared_host_recovery(read,receipt)}
    if include_owner_readback:
        # Same authenticated observation/archive readers, distinct semantics.
        # This route is not directly dispatchable by a GPT runtime mapping.
        original=existing_host_receipt_route(read,restore_read,private_read,resume,
            contabo_writer_read=contabo_writer_read,owner_semantics=True)
        routes['_owner_original_receipt']=original
        for name in OWNER_READBACK_ROUTES:
            recoverers[name]=prepared_host_recovery(read,original)
    if include_recovery:return routes,recoverers
    return routes


def canonical_read_routes(api_read):
    """Exact revision/CI check readbacks through existing GitHub read API.

    Required check inventory comes from the owning mapping; no implication that
    repository protection or required checks have been independently configured.
    """
    import base64
    from hashlib import sha1
    from urllib.parse import quote
    from scripts.chat_host_observation_gh_restore import paginated_list
    def source_blob(action,intent):
        rev=action.get('source_revision');blob=action.get('source_blob');path=action.get('source_path')
        if (not isinstance(rev,str) or not SHA.fullmatch(rev) or not isinstance(blob,str) or not SHA.fullmatch(blob)
                or not isinstance(path,str) or not path or path.startswith('/') or any(x in ('','.','..') for x in path.split('/'))
                or not re.fullmatch(r'[A-Za-z0-9_.\-/]+',path)):
            return Observation('FAILED',detail='SOURCE_BLOB_MAPPING_INVALID')
        # Contents response binds the path at exact commit, blob read binds bytes.
        content=api_read(f'repos/{REPO}/contents/{quote(path,safe="/")}?ref={rev}',intent)
        if (content.get('type')!='file' or content.get('path')!=path or content.get('sha')!=blob):
            return Observation('FAILED',detail='SOURCE_PATH_OR_BLOB_MISMATCH')
        record=api_read(f'repos/{REPO}/git/blobs/{blob}',intent)
        if record.get('encoding')!='base64' or record.get('sha')!=blob:return Observation('UNKNOWN',detail='SOURCE_BLOB_UNVERIFIED')
        raw=base64.b64decode(''.join(record['content'].split()),validate=True)
        if sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()!=blob:return Observation('FAILED',detail='SOURCE_BLOB_BYTES_MISMATCH')
        return Observation('OBSERVED',f'https://github.com/{REPO}/blob/{rev}/{path}',rev,'BLOB:'+blob)

    def source_commit(action,intent):
        # Read the actual single commit produced by a mapped implementation.
        # The parent and exact work paths were fixed before the caller acted.
        base=action.get('base_revision');rev=action.get('source_revision');files=action.get('source_files')
        if (not isinstance(base,str) or not SHA.fullmatch(base)
                or not isinstance(rev,str) or not SHA.fullmatch(rev) or rev==base
                or not isinstance(files,dict) or not 1<=len(files)<=32):
            return Observation('UNKNOWN',detail='NATIVE_MUTATION_COMMIT_MAPPING_INVALID')
        record=api_read(f'repos/{REPO}/commits/{rev}?per_page=100',intent)
        changed=record.get('files')
        parents=record.get('parents')
        if (record.get('sha')!=rev or not isinstance(parents,list) or len(parents)!=1
                or parents[0].get('sha')!=base or not isinstance(changed,list)
                or len(changed)!=len(files)):
            return Observation('UNKNOWN',detail='NATIVE_MUTATION_COMMIT_OR_PARENT_UNVERIFIED')
        actual={}
        for row in changed:
            path=row.get('filename')
            if (path not in files or path in actual or row.get('status') not in ('added','modified')
                    or row.get('previous_filename') is not None or row.get('sha')!=files[path]):
                return Observation('UNKNOWN',detail='NATIVE_MUTATION_CHANGED_PATHS_UNVERIFIED')
            actual[path]=row['sha']
        if actual!=files:return Observation('UNKNOWN',detail='NATIVE_MUTATION_CHANGED_PATHS_UNVERIFIED')
        for path,blob in sorted(files.items()):
            original=source_blob({'source_revision':rev,'source_path':path,'source_blob':blob},intent)
            if original.kind!='OBSERVED' or original.revision!=rev:
                return Observation('UNKNOWN',original.evidence,original.revision,'NATIVE_MUTATION_SOURCE_BYTES_UNVERIFIED')
        return Observation('OBSERVED',f'https://github.com/{REPO}/commit/{rev}',rev,
                           'MAPPED_COMMIT_PARENT_AND_FILES',progress={'base_revision':base,'files':actual})

    def ci(action,intent):
        rev=action.get('source_revision');checks=action.get('required_ci')
        if not isinstance(rev,str) or not SHA.fullmatch(rev) or not isinstance(checks,list) or not checks:return Observation('FAILED',detail='CI_INVENTORY_INVALID')
        seen=set();pending=False;nonpass=[];urls=[]
        for check in checks:
            if (not isinstance(check,dict) or set(check)!={'run_id','workflow_path','event','run_attempt','required_jobs'}
                    or type(check['run_id']) is not int or check['run_id']<=0 or check['run_id'] in seen
                    or type(check['run_attempt']) is not int or check['run_attempt']<=0 or check['event'] not in ('push','pull_request')
                    or not isinstance(check['workflow_path'],str) or not re.fullmatch(r'\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml',check['workflow_path'])
                    or not isinstance(check['required_jobs'],list) or not check['required_jobs'] or len(set(check['required_jobs']))!=len(check['required_jobs'])
                    or any(not isinstance(x,str) or not x for x in check['required_jobs'])):
                return Observation('FAILED',detail='CI_CHECK_MAPPING_INVALID')
            rid=check['run_id'];seen.add(rid);url=f'https://github.com/{REPO}/actions/runs/{rid}';urls.append(url)
            run=api_read(f'repos/{REPO}/actions/runs/{rid}',intent)
            if (run.get('id')!=rid or run.get('head_sha')!=rev or run.get('event')!=check['event']
                    or run.get('run_attempt')!=check['run_attempt'] or not isinstance(run.get('path'),str)
                    or run['path'].split('@',1)[0]!=check['workflow_path']):return Observation('FAILED',url,rev,'CI_REVISION_OR_ATTEMPT_MISMATCH')
            if run.get('status')!='completed':pending=True;continue
            if run.get('conclusion')!='success':nonpass.append((url,'RUN:'+str(rid)+':attempt:'+str(check['run_attempt'])+':'+str(run.get('conclusion'))));continue
            # Read the exact run attempt rather than a moving latest job list.
            read=lambda path:api_read(path,intent)
            jobs=paginated_list(f'repos/{REPO}/actions/runs/{rid}/attempts/{check["run_attempt"]}/jobs?per_page=100','jobs',read)
            for name in check['required_jobs']:
                selected=[j for j in jobs if j.get('name')==name]
                if len(selected)!=1:return Observation('UNKNOWN',url,rev,'CI_REQUIRED_JOB_MISSING_OR_AMBIGUOUS')
                j=selected[0]
                if j.get('head_sha')!=rev or j.get('run_id')!=rid or j.get('run_attempt')!=check['run_attempt']:
                    return Observation('FAILED',url,rev,'CI_JOB_PROVENANCE_MISMATCH')
                if j.get('status')!='completed':pending=True
                elif j.get('conclusion')!='success':nonpass.append((url,'JOB:'+str(rid)+':attempt:'+str(check['run_attempt'])+':'+name+':'+str(j.get('conclusion'))))
        if nonpass:return verified_failure(action,intent,nonpass[0][0],rev,'CI_NONPASS:'+','.join(detail for _,detail in nonpass),category='VERIFIED_OBSERVATION_FAILED')
        if pending:return Observation('UNKNOWN',urls[0],rev,'CI_PENDING')
        return Observation('OBSERVED',urls[0],rev,'MAPPED_CI_ALL_PASS:'+','.join(str(x['run_id']) for x in checks))
    return {'source_blob_read':Route(source_blob,recover=source_blob),'ci_read':Route(ci,recover=ci),
            'source_commit_read':Route(source_commit,recover=source_commit)}


def prepared_host_recovery(api_read, receipt_route):
    """Discover a previously submitted exact packet by its unique path.

    Absence/ambiguity is UNKNOWN, never permission to re-send. Use the
    existing run discovery and receipt verifier; no new workflow/registry.
    """
    from scripts.chat_cu_continuation import discover_common_host_run
    from cu40_next_host_packet import prepared_host_verifier
    from urllib.parse import quote
    verify=prepared_host_verifier(receipt_route)
    def recover(action,intent):
        packet=intent['prepared_host'];path=packet['path']
        read=lambda p:api_read(p,intent)
        # List on the existing request spool branch, then bind the sole added
        # commit using actual commit metadata; never use a latest-run guess.
        # The adopted paginated_list handles object collections, not the
        # commits endpoint's array. Bound this unique-file history explicitly.
        rows=[]
        for page in range(1,11):
            batch=read(f'repos/{REPO}/commits?sha=main&path={quote(path,safe="")}&per_page=100&page={page}')
            if not isinstance(batch,list) or len(batch)>100:return Observation('UNKNOWN',detail='HOST_PATH_HISTORY_INVALID')
            rows+=batch
            if len(batch)<100:break
        else:return Observation('UNKNOWN',detail='HOST_PATH_HISTORY_INCOMPLETE')
        if len(rows)!=1:return Observation('UNKNOWN',detail='HOST_PATH_ABSENT_OR_AMBIGUOUS_NO_REPLAY')
        rev=rows[0].get('sha')
        if not isinstance(rev,str) or not SHA.fullmatch(rev):return Observation('UNKNOWN',detail='HOST_COMMIT_UNVERIFIED')
        commit=read(f'repos/{REPO}/commits/{rev}')
        files=commit.get('files',[])
        if commit.get('sha')!=rev or len(files)!=1 or files[0].get('filename')!=path or files[0].get('sha')!=packet['request_blob'] or files[0].get('status')!='added':
            return Observation('UNKNOWN',detail='HOST_COMMIT_NOT_BOUND_NO_REPLAY')
        run=discover_common_host_run(REPO,rev,api=read)
        progress={'request_id':packet['request_id'],'commit_sha':rev,'stage':'COMMIT_OBSERVED'}
        if run.get('observation')!='EXISTING_COMMON_HOST_RUN_FOUND':
            return Observation('UNKNOWN',detail='HOST_ORIGINAL_RUN_PENDING',progress=progress)
        progress.update(run_id=run['run_id'],stage='RUN_ACTIVE' if run.get('status')=='in_progress' else 'RUN_LOCATED')
        if run.get('status')!='completed':
            return Observation('UNKNOWN',detail='HOST_ORIGINAL_RUN_PENDING',progress=progress)
        progress['stage']='RUN_ENDED_RECEIPT_PENDING'
        try: result=verify(action,intent,{'commit_sha':rev,'run_id':run['run_id']})
        except Exception: return Observation('UNKNOWN',detail='HOST_RESULT_READBACK_UNAVAILABLE',progress=progress)
        if result.kind=='UNKNOWN' and result.detail=='ORIGINAL_OUTPUT_INCOMPLETE': progress['stage']='RECEIPT_VERIFIED_OUTPUT_PENDING'
        elif (result.kind=='UNKNOWN' and result.detail=='OWNER_ORIGINAL_FACTS_UNVERIFIED'
                and isinstance(result.progress,dict) and result.progress.get('request_id')==packet['request_id']
                and result.progress.get('original_output_verified') is True
                and re.fullmatch(r'[0-9a-f]{64}',str(result.progress.get('streams_sha256','')))):
            progress.update(stage='ORIGINAL_OUTPUT_VERIFIED',streams_sha256=result.progress['streams_sha256'])
        from dataclasses import replace
        return replace(result,progress=progress)
    return recover


def zero_search_route(api_read, download_archive):
    """Read the existing ZERO search bridge, never launch or mutate it.

    An index hit is an observation, not proof of canonical raw provenance.
    A healthy/complete query with no hit remains UNKNOWN.
    """
    import json,zipfile,stat
    from hashlib import sha256
    from pathlib import Path
    from cu40_next_current import _unique_pairs
    from scripts.chat_host_observation_gh_restore import paginated_list
    repo='seigo-gace/TGserver'
    def observe(a,i):
        issue,run_id,artifact_id=(a.get(k) for k in ('zero_issue','zero_run_id','zero_artifact_id'))
        rid=a.get('request_id'); rev=a.get('source_revision')
        event=a.get('zero_event')
        if event is not None:
            required={'event_id','event_sha256','commit_sha','workflow_run_id','session_id','telegram_message_id','task_issue'}
            if (rid is not None or not isinstance(event,dict) or set(event)!=required
                    or any(not re.fullmatch(r'[0-9a-f]{64}',str(event[k])) for k in ('event_id','event_sha256'))
                    or not SHA.fullmatch(str(event['commit_sha']))
                    or any(type(event[k]) is not int or event[k]<=0 for k in ('workflow_run_id','telegram_message_id'))
                    or not isinstance(event['session_id'],str) or not event['session_id']
                    or event['task_issue']!=a.get('owner_current')):
                return Observation('UNKNOWN',detail='ZERO_EVENT_MAPPING_INVALID')
            query=event['event_id']
        else:query=rid
        # Legacy submitted ZERO candidates carry the Host revision separately
        # from the ZERO workflow revision. Bind the saved artifact digest and
        # independently resolve the original search run, never a new search.
        archive_sha=a.get('zero_archive_sha256')
        if archive_sha is not None and not re.fullmatch(r'[0-9a-f]{64}',str(archive_sha)):
            return Observation('UNKNOWN',detail='ZERO_ORIGINAL_ARCHIVE_DIGEST_INVALID')
        if (any(type(x) is not int or x<=0 for x in (issue,run_id,artifact_id)) or (event is None and not re.fullmatch(r'req_[0-9a-f]{24}',str(rid))) or not SHA.fullmatch(str(rev))):
            return Observation('FAILED',detail='ZERO_MAPPING_INVALID')
        url=f'https://github.com/{repo}/actions/runs/{run_id}'
        read=lambda p:api_read(p,i)
        try:
            req=read(f'repos/{repo}/issues/{issue}');run=read(f'repos/{repo}/actions/runs/{run_id}')
            body=json.loads(req['body'],object_pairs_hook=_unique_pairs)
            if archive_sha is not None:
                # The old mapping's source_revision belongs to the Host.
                # Keep the mapped Host revision untouched; the actual ZERO
                # run supplies its own immutable source identity.
                actual_rev=run.get('head_sha')
                if not isinstance(actual_rev,str) or not SHA.fullmatch(actual_rev):
                    return Observation('UNKNOWN',url,rev,'ZERO_ORIGINAL_RUN_REVISION_UNVERIFIED')
                rev=actual_rev
            if (req.get('number')!=issue or req.get('user',{}).get('login')!='seigo-gace' or not req.get('title','').startswith('[TGZERO]')
                or body.get('kind')!='tgserver-zero-search' or body.get('repo')!=REPO or body.get('stream')!='default'
                or body.get('query')!=query or body.get('mode')!='search' or not body.get('purpose')
                or run.get('id')!=run_id or run.get('head_sha')!=rev or run.get('repository',{}).get('full_name')!=repo
                or run.get('path')!='.github/workflows/tgserver-zero-search.yml' or run.get('event')!='issues'
                or run.get('actor',{}).get('login')!='seigo-gace' or run.get('display_title')!=req['title']):
                return Observation('UNKNOWN',url,rev,'ZERO_REQUEST_RUN_CORRELATION_UNVERIFIED')
            if run.get('status')!='completed' or run.get('conclusion')!='success':return Observation('UNKNOWN',url,rev,'ZERO_SEARCH_NOT_SUCCESSFUL')
            # Require the bridge's own issue comment to bind the exact run.
            comments=read(f'repos/{repo}/issues/{issue}/comments?per_page=100')
            if not isinstance(comments,list) or len(comments)>=100 or len([c for c in comments if c.get('user',{}).get('login')=='github-actions[bot]' and f'- workflow run: {url}' in c.get('body','') and f'- artifact: tgserver-zero-search-{run_id}' in c.get('body','')])!=1:
                return Observation('UNKNOWN',url,rev,'ZERO_ISSUE_RECEIPT_UNVERIFIED')
            rows=paginated_list(f'repos/{repo}/actions/runs/{run_id}/artifacts?per_page=100','artifacts',read)
            matches=[x for x in rows if x.get('id')==artifact_id and x.get('name')==f'tgserver-zero-search-{run_id}' and x.get('expired') is False]
            if len(matches)!=1:return Observation('UNKNOWN',url,rev,'ZERO_ARTIFACT_UNVERIFIED')
            expected=matches[0].get('digest','')
            if not re.fullmatch(r'sha256:[0-9a-f]{64}',expected):return Observation('UNKNOWN',url,rev,'ZERO_ARTIFACT_DIGEST_MISSING')
            if archive_sha is not None and expected!='sha256:'+archive_sha:
                return Observation('UNKNOWN',url,rev,'ZERO_ORIGINAL_ARCHIVE_DIGEST_MISMATCH')
            with download_archive(repo,artifact_id,i) as path:
                p=Path(path)
                if p.is_symlink() or not p.is_file() or p.stat().st_size>16*1024*1024:raise ValueError('ZERO_ARCHIVE_INVALID')
                raw=p.read_bytes()
                if 'sha256:'+sha256(raw).hexdigest()!=expected:raise ValueError('ZERO_ARCHIVE_HASH_MISMATCH')
                with zipfile.ZipFile(p) as z:
                    names={'tgserver-zero-search-result.json','tgserver-zero-search-meta.json'}
                    if len(z.namelist())!=2 or set(z.namelist())!=names or any(x.file_size>16*1024*1024 or stat.S_ISLNK(x.external_attr>>16) for x in z.infolist()):raise ValueError('ZERO_ARCHIVE_MEMBERS_INVALID')
                    result=json.loads(z.read('tgserver-zero-search-result.json'),object_pairs_hook=_unique_pairs)
                    meta=json.loads(z.read('tgserver-zero-search-meta.json'),object_pairs_hook=_unique_pairs)
            if (result.get('schema_version')!='tgserver-zero-audit-evidence/v2' or result.get('generation')!='TGserver ZERO'
                or result.get('repository')!=REPO or meta.get('repo')!=REPO or result.get('stream')!='default' or meta.get('stream')!='default'
                or result.get('project_id')!='P008' or meta.get('project_id')!='P008' or result.get('mode')!='search' or meta.get('mode')!='search'
                or result.get('purpose')!=body['purpose'] or meta.get('purpose')!=body['purpose'] or not isinstance(result.get('hits'),list)
                or result.get('RETURNED_COUNT')!=len(result['hits'])):return Observation('UNKNOWN',url,rev,'ZERO_RESULT_CORRELATION_UNVERIFIED')
            if result.get('COMPLETE') is not True or result.get('SEARCH_COMPLETENESS')!='FULL_COMPLETE' or result.get('INDEX_SEARCH_VERIFIED') is not True:
                return Observation('UNKNOWN',url,rev,'ZERO_SEARCH_INCOMPLETE')
            if not result['hits']:
                return Observation('UNKNOWN',url,rev,'ZERO_NO_HITS:'+str(result.get('NEGATIVE_EVIDENCE_STATE','UNVERIFIED')))
            if event is not None:
                # Development event correlation is a different original kind
                # from a Host request. Read exact embedded event and Telegram
                # identity; do not infer canonical delivery from a search hit.
                if (result.get('TELEGRAM_RAW_CORRELATION')!='ALL_RETURNED_HITS_CORRELATED'
                        or result.get('TELEGRAM_CORRELATED_HITS')!=len(result['hits'])):
                    return Observation('UNKNOWN',url,rev,'ZERO_EVENT_TELEGRAM_CORRELATION_UNVERIFIED')
                exact=[]
                for hit in result['hits']:
                    if not isinstance(hit,dict) or not isinstance(hit.get('message'),str):continue
                    try:payload=json.loads(hit['message'],object_pairs_hook=_unique_pairs)
                    except (ValueError,TypeError):continue
                    original=payload.get('gace_development_event') if isinstance(payload,dict) else None
                    if not isinstance(original,dict) or original.get('event_id')!=event['event_id']:continue
                    exact.append((hit,original))
                if len(exact)!=1:return Observation('UNKNOWN',url,rev,'ZERO_EVENT_EXACT_ORIGINAL_UNVERIFIED')
                hit,original=exact[0]
                if (digest(original)!=event['event_sha256'] or original.get('schema')!='gace.development.event.v1'
                        or original.get('project')!={'repository':REPO,'stream':'default'}
                        or original.get('source_surface')!='chat' or hit.get('project_id')!='P008'
                        or any(original.get(k)!=event[k] for k in ('commit_sha','workflow_run_id','session_id','task_issue'))
                        or hit.get('telegram_message_id')!=event['telegram_message_id']
                        or event['telegram_message_id'] not in hit.get('telegram_message_ids',[])):
                    return Observation('UNKNOWN',url,rev,'ZERO_EVENT_ORIGINAL_IDENTITY_MISMATCH')
                return Observation('OBSERVED',url,rev,'ZERO_EVENT_INDEX_AND_TELEGRAM_CORRELATION_ONLY',
                    progress={'event_id':event['event_id'],'event_sha256':event['event_sha256'],'source_revision':event['commit_sha'],
                        'workflow_run_id':event['workflow_run_id'],'telegram_message_id':event['telegram_message_id'],
                        'archive_sha256':expected.removeprefix('sha256:'),'canonical_source_delivery_verified':False,
                        'formal_acceptance':False})
            # Only explicit exact request identifiers count, not substring matches.
            exact=[h for h in result['hits'] if isinstance(h,dict) and h.get('request_id')==rid]
            if not exact:return Observation('UNKNOWN',url,rev,'ZERO_EXACT_REQUEST_NOT_INDEXED')
            return Observation('OBSERVED',url,rev,'ZERO_INDEX_HIT_ONLY:'+expected)
        except Exception:
            return Observation('UNKNOWN',url,rev,'ZERO_READBACK_UNAVAILABLE_OR_INVALID')
    return Route(observe,recover=observe)


def contabo_writer_local_read(request_id, intent):
    """Existing fixed Writer ledger, only for authorized Contabo-local use.

    Never registered by the default CLI or remotely dispatched.
    """
    from scripts.servercore_host_output_export import load_record,RESULT_DIR
    return load_record(request_id,RESULT_DIR)


def verify_contabo_writer(ledger,bounded,receipt,action,revision,request_id):
    """Match original durable Writer evidence to the selected command and receipt."""
    from hashlib import sha256
    from scripts.servercore_terminal_parallel_scope import normalize_resources
    if not isinstance(ledger,dict):return False
    try:
        expected_resources=normalize_resources(bounded['parallel_resources'])
        selected_sha=action['expected_command_sha256']
        # Request creation commit and fixed admitted dispatcher pin are distinct.
        expected=bounded.get('expected_sha')
        if expected=='GITHUB_WORKFLOW_SHA':expected=revision
        if not isinstance(expected,str) or not SHA.fullmatch(expected):return False
        if (ledger.get('request_id')!=request_id or ledger.get('repository')!=bounded['repository']
            or ledger.get('source_sha')!=bounded['repo_sha'] or ledger.get('accepted_dispatcher_sha')!=expected
            or ledger.get('command_sha256')!=selected_sha or type(ledger.get('command_bytes')) is not int
            or ledger['command_bytes']<=0 or ledger.get('parallel_resources')!=expected_resources
            or ledger.get('source_preflight',False)!=(bounded.get('source_preflight') is True)
            or ledger.get('state') not in ('HOST_COMMAND_PASS','FAIL')
            or type(ledger.get('exit_code')) is not int or (ledger['state']=='HOST_COMMAND_PASS')!=(ledger['exit_code']==0)
            or receipt.get('result_verified') is not True or receipt.get('expected_sha')!=expected
            or receipt.get('host_sha')!=expected or receipt.get('exit_code')!=ledger['exit_code']):return False
        # Compare against the selected command (not original raw source).
        packet=action.get('expected_selected_command_bytes')
        if type(packet) is not int or ledger['command_bytes']!=packet:return False
        for stream in ('stdout','stderr'):
            v=ledger.get(stream);m=receipt['stream_metadata'][stream]
            if not isinstance(v,str) or sha256(v.encode()).hexdigest()!=m['sha256'] or len(v)!=m['chars'] or (m.get('bytes') is not None and m['bytes']!=len(v.encode())):return False
        return True
    except (ValueError,TypeError,KeyError):return False


def ci_policy_read_route(api_read):
    """Read repository-enforced CI policy, distinct from approved CU criteria.

    An empty repository policy does not establish the CU's formal CI inventory.
    Permission/coverage failure is UNKNOWN, never substitute mapped check names.
    """
    from urllib.parse import quote
    from cu40_next_runtime import digest
    def read_policy(a,i):
        branch=a.get('ci_branch'); rev=a.get('source_revision')
        if not isinstance(branch,str) or not re.fullmatch(r'[A-Za-z0-9_.\-/]{1,120}',branch) or '..' in branch or branch.startswith('/') or not SHA.fullmatch(str(rev)):
            return Observation('FAILED',detail='CI_POLICY_MAPPING_INVALID')
        esc=quote(branch,safe='');url=f'https://github.com/{REPO}/tree/{branch}'
        try:
            first=api_read(f'repos/{REPO}/branches/{esc}',i)
            if first.get('name')!=branch or first.get('commit',{}).get('sha')!=rev or type(first.get('protected')) is not bool:
                return Observation('UNKNOWN',url,rev,'CI_POLICY_BRANCH_REVISION_UNVERIFIED')
            rules=api_read(f'repos/{REPO}/rules/branches/{esc}',i)
            if not isinstance(rules,list) or any(not isinstance(r,dict) or not isinstance(r.get('type'),str) for r in rules):
                return Observation('UNKNOWN',url,rev,'CI_RULESET_READBACK_INVALID')
            # Existing branch-protection API is required when protection exists;
            # absence is not inferred from a permission exception.
            protected_checks=api_read(f'repos/{REPO}/branches/{esc}/protection/required_status_checks',i) if first['protected'] else None
            if first['protected'] and not isinstance(protected_checks,dict):return Observation('UNKNOWN',url,rev,'CI_PROTECTION_READBACK_INVALID')
            second=api_read(f'repos/{REPO}/branches/{esc}',i)
            if second!=first:return Observation('UNKNOWN',url,rev,'CI_POLICY_CHANGED_DURING_READBACK')
            contexts=[]
            for rule in rules:
                if rule['type']=='required_status_checks':
                    checks=rule.get('parameters',{}).get('required_status_checks')
                    if not isinstance(checks,list) or any(not isinstance(c,dict) or not isinstance(c.get('context'),str) or not c['context'] for c in checks):
                        return Observation('UNKNOWN',url,rev,'CI_RULESET_REQUIRED_CHECKS_INVALID')
                    contexts.extend(c['context'] for c in checks)
            if protected_checks is not None:
                names=protected_checks.get('contexts');checks=protected_checks.get('checks')
                if not isinstance(names,list) or any(not isinstance(n,str) or not n for n in names) or not isinstance(checks,list) or any(not isinstance(c,dict) or not isinstance(c.get('context'),str) for c in checks):
                    return Observation('UNKNOWN',url,rev,'CI_PROTECTION_REQUIRED_CHECKS_INVALID')
                contexts.extend(names);contexts.extend(c['context'] for c in checks)
            evidence={'branch':branch,'revision':rev,'rules':rules,'protection_checks':protected_checks,'contexts':sorted(set(contexts))}
            return Observation('OBSERVED',url,rev,'REPOSITORY_CI_POLICY_ONLY:'+digest(evidence)+':'+str(len(set(contexts))))
        except Exception:return Observation('UNKNOWN',url,rev,'CI_POLICY_AUTHORITY_UNAVAILABLE')
    return Route(read_policy,recover=read_policy)


def project_evidence_refresher(owner, mutation_owner, change_unit, *, read_current, read_placement, read_changed_condition):
    """Trusted owner read capabilities, not candidate-supplied JSON proof.

    Membership is distinct from placement and dispatch authority. A new
    authenticated observation may settle the original operation; old evidence
    remains history. Both callbacks are installed by the effect owner.
    """
    if not all(callable(x) for x in (read_current,read_placement,read_changed_condition)) or not all(isinstance(x,str) and x for x in (owner,mutation_owner,change_unit)):
        raise ValueError('PROJECT_REFRESH_CONFIGURATION_INVALID')
    def refresh(action,intent,old_candidate,basis):
        if action.get('owner_current')!=owner or action.get('effect')!='observe':return Observation('UNKNOWN',detail='PROJECT_REFRESH_SCOPE_MISMATCH')
        try:
            if read_changed_condition(owner,intent['id'],basis) is not True:
                return Observation('UNKNOWN',detail='PROJECT_CHANGED_CONDITION_NOT_VERIFIED')
            report=read_current(owner,mutation_owner,change_unit)
            from cu40_next_current import PROJECT
            from hashlib import sha256
            item=report['current'];fields=item['fields'];identifier=item['item_id'];body=item['current_body']
            if (report['project_id']!=PROJECT or item['issue_url']!=owner or item['state']!='OPEN'
                or item['recovery']!='READY_FOR_OWNER_CURRENT_RECHECK' or item['missing_fields']
                or fields.get('Mutation Owner')!=mutation_owner or fields.get('Change Unit')!=change_unit
                or fields.get('Project state mismatch')=='YES' or not identifier
                or sha256(body.encode()).hexdigest()!=item['current_body_sha256']):
                return Observation('UNKNOWN',detail='PROJECT_READBACK_IDENTITY_UNVERIFIED')
            placement=read_placement(owner,identifier,mutation_owner,change_unit)
            if not isinstance(placement,dict) or placement.get('owner_current')!=owner or placement.get('project_item_id')!=identifier or placement.get('mutation_owner')!=mutation_owner or placement.get('change_unit')!=change_unit:
                return Observation('UNKNOWN',detail='PROJECT_PLACEMENT_UNVERIFIED')
            # Actual placement reader must independently validate the owned Git
            # revision and canonical parent containment; require correlated proof.
            from pathlib import PurePosixPath
            parent=PurePosixPath(placement['canonical_parent_realpath']);target=PurePosixPath(placement['placement_realpath'])
            if (not parent.is_absolute() or not target.is_absolute() or '..' in parent.parts or '..' in target.parts
                or target==parent or not target.is_relative_to(parent) or not SHA.fullmatch(placement['head'])
                or not placement.get('branch') or not placement.get('authority_evidence','').startswith('https://')):
                return Observation('UNKNOWN',detail='PROJECT_PLACEMENT_UNVERIFIED')
            proof={'project_id':PROJECT,'item_id':identifier,'owner_current':owner,'mutation_owner':mutation_owner,'change_unit':change_unit,'current_body_sha256':item['current_body_sha256'],'placement_sha256':digest(placement),'operation_id':intent['id']}
            return Observation('OBSERVED',placement['authority_evidence'],placement['head'],'PROJECT_MEMBERSHIP_AND_PLACEMENT_READBACK_NOT_DISPATCH_AUTHORITY',proof)
        except (ValueError,RuntimeError,OSError,KeyError,TypeError):return Observation('UNKNOWN',detail='PROJECT_LATEST_READBACK_UNAVAILABLE')
    return refresh


def verified_skip_count(log):
    # A completed unittest run with explicit skips is a known negative
    # coverage result, not an unresolved operation or a product pass.
    summaries=re.findall(r'(?m)^OK \(skipped=([1-9][0-9]*)\)$',log)
    totals=re.findall(r'(?m)^Ran ([1-9][0-9]*) tests? in ',log)
    rows=re.findall(r'(?m)^test[^\n]* \.\.\. skipped [^\n]+$',log)
    if len(summaries)==len(totals)==1:
        count=int(summaries[0])
        if count==len(rows) and count<=int(totals[0]):return count
    return 0

def isolated_development_routes(root, evidence_root, read_snapshot, *, records, source_paths, allowed_tests, supplemental_tests=()):
    """Reuse Runtime read routes for real local development evidence and tests.

    Installed allowlists are not derived from GPT candidate payloads. No
    generic shell, remote mutation, or formal product acceptance is exposed.
    Historical dependency omissions remain unknown rather than a false pass.
    """
    from pathlib import Path
    import hashlib,json,sys,time,subprocess,os
    base=Path(root).resolve(strict=True); out=Path(evidence_root).resolve(strict=True)
    if not out.is_relative_to(base) or out==base or not callable(read_snapshot):raise ValueError('LOCAL_EVIDENCE_ROOT_INVALID')
    allowed=set(allowed_tests); extras=tuple(supplemental_tests); pins=tuple(source_paths)
    if not set(extras)<=allowed:raise ValueError('LOCAL_TEST_ALLOWLIST_INVALID')
    def safe(name):
        if not isinstance(name,str) or not name or Path(name).is_absolute():raise ValueError('LOCAL_PATH_INVALID')
        p=base/name
        if p.resolve(strict=True)!=p or not p.is_relative_to(base) or not p.is_file():raise ValueError('LOCAL_PATH_INVALID')
        return p
    def sha(name):return hashlib.sha256(safe(name).read_bytes()).hexdigest()
    def source():return {n:sha(n) for n in pins}
    def publish(intent,kind,raw):
        identifier=intent['id']
        if not re.fullmatch(r'next-[0-9a-f]{32}',identifier):raise ValueError('LOCAL_OPERATION_ID_INVALID')
        p=out/(identifier+'-'+kind)
        # Exclusive create; recovery never silently replaces an old receipt.
        with p.open('xb') as f:
            f.write(raw); f.flush(); os.fsync(f.fileno())
        fd=os.open(out,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)
        return 'isolated-sha256:'+hashlib.sha256(raw).hexdigest()
    def impact_projection(report,ref):
        # Detailed before/after maps remain in the immutable original receipt.
        # Keep the decision fields and source pins used by downstream validation.
        if len(json.dumps(report,allow_nan=False).encode())<=65536:return report
        return {**report,'rows':[{k:v for k,v in row.items() if k not in ('direct_changes','dependency_changes')} for row in report['rows']], 'detail_storage':'ORIGINAL_RECEIPT','original_evidence':ref}
    def impact(action,intent):
        snapshot=read_snapshot(); rows=[]; selected=set(); current=source()
        for name,loc in records.items():
            obs=snapshot['observations'].get(name,{})
            if obs.get('kind')!='OBSERVED':continue
            row={'action':name,'operation_id':obs.get('id'),'source_revision':obs.get('revision'),'classification':'UNKNOWN'}
            try:
                evidence=json.loads(safe(loc[0]).read_text()); log_sha=sha(loc[1]); original=evidence['source']
                if (evidence['operation_id']!=obs['id'] or evidence.get('log_sha256',str(evidence.get('log','')).removeprefix('isolated-sha256:'))!=log_sha or obs['evidence']!='isolated-sha256:'+log_sha or evidence['exit']!=0):raise ValueError('ORIGINAL_EVIDENCE_MISMATCH')
                candidate=snapshot.get('candidates',{}).get(name)
                if candidate is not None and candidate.get('result',{}).get('files')!=original:raise ValueError('HISTORICAL_CANDIDATE_DIGEST_MISMATCH')
                direct={p:{'evaluated':v,'current':sha(p)} for p,v in original.items() if sha(p)!=v}
                # Older reports lack complete dependency pins; unchanged direct
                # files alone cannot prove the test dependency closure unchanged.
                deps=evidence.get('dependency_source')
                dependency_changes={p:{'evaluated':v,'current':sha(p)} for p,v in (deps or {}).items() if sha(p)!=v}
                row.update(direct_changes=direct,dependency_changes=dependency_changes,original_log_sha256=log_sha,suite=evidence['suite'],
                    classification='REVIEW_REQUIRED' if direct or dependency_changes else ('REUSABLE' if set(pins)<=set(original)|set(deps or {}) else 'DEPENDENCY_APPLICABILITY_UNKNOWN'))
                if row['classification']!='REUSABLE':
                    tests=evidence['suite']
                    if not set(tests)<=allowed:raise ValueError('HISTORICAL_TEST_NOT_ADMITTED')
                    selected.update(tests)
            except (KeyError,ValueError,OSError,TypeError) as e:row.update(classification='UNKNOWN',reason=type(e).__name__)
            rows.append(row)
        combined=selected|set(extras);suite=sorted(t for t in combined if not any(t.startswith(parent+'.') for parent in combined if parent!=t))
        report={'operation_id':intent['id'],'action_digest':digest(action),'source':current,'rows':rows,'selected_tests':suite, 'scope':'LOCAL_IMPACT_ANALYSIS_NOT_FORMAL_ACCEPTANCE'}
        data=json.dumps(report,sort_keys=True,ensure_ascii=False).encode();ref=publish(intent,'impact.json',data)
        return Observation('OBSERVED',ref,digest(current),'ACTUAL_LOCAL_EVIDENCE_IMPACT_ANALYSIS',impact_projection(report,ref))
    def selected_suite(action,report):
        full=report.get('selected_tests',[])
        shard=action.get('test_shard',full)
        if (not isinstance(full,list) or not isinstance(shard,list) or not shard
                or any(not isinstance(n,str) for n in full+shard)
                or len(set(shard))!=len(shard) or not set(shard)<=set(full)<=allowed):
            raise ValueError('LOCAL_TARGETED_SHARD_UNADMITTED')
        return shard
    def targeted(action,intent):
        snap=read_snapshot(); observations=snap['observations']; parents=action.get('depends_on',[])
        impacts=[observations[n] for n in parents if observations.get(n,{}).get('detail','').removeprefix('READ_REOBSERVED:')=='ACTUAL_LOCAL_EVIDENCE_IMPACT_ANALYSIS']
        if len(impacts)!=1:return Observation('UNKNOWN',detail='LOCAL_IMPACT_PREREQUISITE_UNVERIFIED')
        report=impacts[0].get('progress',{});before=source()
        if report.get('source')!=before:return Observation('UNKNOWN',detail='LOCAL_IMPACT_SOURCE_CHANGED_REPLAN_REQUIRED')
        if any(r['classification']=='UNKNOWN' for r in report.get('rows',[])):return Observation('UNKNOWN',detail='LOCAL_HISTORICAL_EVIDENCE_UNRESOLVED')
        try:suite=selected_suite(action,report)
        except ValueError:return Observation('UNKNOWN',detail='LOCAL_TARGETED_SUITE_UNADMITTED')
        deadline=intent.get('io_deadline_monotonic',time.monotonic()+30); budget=deadline-time.monotonic()
        if budget<=0:return Observation('UNKNOWN',detail='LOCAL_TEST_BUDGET_EXHAUSTED')
        start=time.monotonic()
        from cu40_next_preflight import validate_test_argv
        argv=[sys.executable,'-m','unittest','-v',*suite]
        try:preflight=validate_test_argv(argv,base,suite,allowed)
        except (ValueError,RuntimeError,OSError) as exc:
            from cu40_next_preflight import classify_preflight
            category=classify_preflight(exc)
            report={'operation_id':intent['id'],'action_digest':digest(action),'source':before,'suite':suite,'diagnostic_category':category,'dispatch_attempted':False}
            ref=publish(intent,'preflight-rejected.json',json.dumps(report,sort_keys=True).encode())
            if category in ('SYNTAX_ERROR','CLI_SELECTOR_UNVERIFIED','PRE_SEND_INPUT_OR_EVIDENCE_INVALID'):
                return verified_failure(action,intent,ref,digest(before),'LOCAL_TARGETED_PREFLIGHT_REJECTED:'+category,category='INPUT_REJECTED')
            return Observation('UNKNOWN',ref,digest(before),'LOCAL_TARGETED_PREFLIGHT_UNVERIFIED:'+category)
        budget=min(35,deadline-time.monotonic())
        if budget<=0:return Observation('UNKNOWN',detail='LOCAL_TEST_BUDGET_EXHAUSTED')
        try:run=subprocess.run(argv,cwd=base,capture_output=True,timeout=budget)
        except subprocess.TimeoutExpired as exc:
            partial=(exc.stdout or b'')+(exc.stderr or b'')
            ref=publish(intent,'timeout.txt',partial)
            proof={'operation_id':intent['id'],'action_digest':digest(action),'impact_operation_id':report['operation_id'],'source':before,'suite':suite,'log':ref,'elapsed_seconds':round(time.monotonic()-start,6),'timed_out':True,'preflight':preflight}
            publish(intent,'timeout-proof.json',json.dumps(proof,sort_keys=True).encode())
            return Observation('UNKNOWN',ref,digest(before),'LOCAL_TARGETED_TEST_TIMEOUT',proof)
        ref=publish(intent,'tests.txt',run.stdout+run.stderr);after=source()
        if before!=after:return Observation('UNKNOWN',evidence=ref,revision=digest(before),detail='LOCAL_SOURCE_CHANGED_DURING_TEST')
        proof={'operation_id':intent['id'],'action_digest':digest(action),'impact_operation_id':report['operation_id'],'source':before,'suite':suite,'exit':run.returncode,'elapsed_seconds':round(time.monotonic()-start,6),'log':ref,'preflight':preflight}
        log=(run.stdout+run.stderr).decode('utf-8',errors='replace');match=re.search(r'Ran (\d+) tests? in ',log)
        proof['tests_run']=int(match.group(1)) if match else None
        publish(intent,'tests-proof.json',json.dumps(proof,sort_keys=True,ensure_ascii=False).encode())
        if run.returncode:return verified_failure(action,intent,ref,digest(before),'ACTUAL_LOCAL_TARGETED_REGRESSION_FAILED')
        skipped=verified_skip_count(log)
        if skipped:return verified_failure(action,intent,ref,digest(before),'LOCAL_TARGETED_TESTS_SKIPPED:'+str(skipped),category='VERIFIED_OBSERVATION_FAILED')
        if not match or int(match.group(1))<=0 or ' ... skipped ' in log or not re.search(r'(?m)^OK$',log):return Observation('UNKNOWN',ref,digest(before),'LOCAL_TARGETED_TEST_COVERAGE_UNVERIFIED')
        return Observation('OBSERVED',ref,digest(before),'ACTUAL_LOCAL_TARGETED_REGRESSION_PASS_NOT_FORMAL_ACCEPTANCE',proof)
    def shard_correlation(action,intent):
        snapshot=read_snapshot(); observations=snapshot['observations']; before=source()
        parents=action.get('depends_on',[])
        if not isinstance(parents,list) or len(parents)<2 or len(set(parents))!=len(parents):raise ValueError('SHARD_PARENT_MAPPING_INVALID')
        mapped=snapshot['goal']['actions']; intents=snapshot['intents']; tested=[]; coverage=set(); impact_id=None; total=0
        for name in parents:
            obs=observations[name]; a=mapped[name]; i=intents[name]
            if (a.get('runtime_route')!='local_targeted_tests' or 'test_shard' not in a or obs.get('kind')!='OBSERVED'
                    or obs.get('id')!=i.get('id') or i.get('payload_digest')!=digest(a)):
                raise ValueError('SHARD_PARENT_NOT_VERIFIED')
            recovered=recover_record(a,i,'tests-proof.json'); proof=obs.get('progress',{})
            if (recovered.kind!='OBSERVED' or recovered.evidence!=obs.get('evidence') or recovered.progress!=proof
                    or proof.get('source')!=before or proof.get('exit')!=0):raise ValueError('SHARD_ORIGINAL_MISMATCH')
            if impact_id is None:impact_id=proof['impact_operation_id']
            if impact_id!=proof['impact_operation_id'] or coverage.intersection(proof['suite']):raise ValueError('SHARD_OVERLAP_OR_IMPACT_MISMATCH')
            coverage.update(proof['suite']); total+=proof['tests_run']; tested.append({'operation_id':i['id'],'log':obs['evidence'],'suite':proof['suite'],'tests_run':proof['tests_run']})
        impacts=[(n,v) for n,v in observations.items() if v.get('id')==impact_id and v.get('kind')=='OBSERVED']
        if len(impacts)!=1:raise ValueError('SHARD_IMPACT_UNAVAILABLE')
        n,impact_record=impacts[0]; report=impact_record['progress']; recovered=recover_record(mapped[n],intents[n],'impact.json')
        if (recovered.kind!='OBSERVED' or recovered.evidence!=impact_record['evidence'] or recovered.progress!=report
                or report.get('source')!=before or coverage!=set(report['selected_tests'])):raise ValueError('SHARD_COVERAGE_OR_IMPACT_MISMATCH')
        rows=[];unresolved=[]
        for row in report['rows']:
            classification=row['classification']
            status='REUSED_UNCHANGED' if classification=='REUSABLE' else ('REVALIDATED_LOCAL' if classification in ('REVIEW_REQUIRED','DEPENDENCY_APPLICABILITY_UNKNOWN') and row.get('suite') and all(any(t==parent or t.startswith(parent+'.') for parent in coverage) for t in row['suite']) else 'UNRESOLVED')
            if status=='UNRESOLVED':unresolved.append(row['action'])
            rows.append({'action':row['action'],'original_operation_id':row['operation_id'],'original_classification':classification,'current_applicability':status})
        return {'scope':'LOCAL_REVALIDATION_NOT_FORMAL_ACCEPTANCE','source':before,'operation_id':intent['id'],'action_digest':digest(action),'impact_operation_id':impact_id,'test_shards':tested,'tests_run':total,'rows':rows,'unresolved_actions':unresolved}
    def correlate(action,intent):
        if action.get('sharded_revalidation') is True:
            try:final=shard_correlation(action,intent)
            except (OSError,ValueError,KeyError,TypeError):return Observation('UNKNOWN',detail='LOCAL_SHARD_CORRELATION_UNVERIFIED')
            ref=publish(intent,'revalidation.json',json.dumps(final,sort_keys=True,ensure_ascii=False).encode())
            return Observation('UNKNOWN' if final['unresolved_actions'] else 'OBSERVED',ref,digest(final['source']),'LOCAL_REVALIDATION_UNRESOLVED' if final['unresolved_actions'] else 'ACTUAL_LOCAL_EVIDENCE_REVALIDATION_CORRELATED',final)
        snapshot=read_snapshot();observations=snapshot['observations'];parents=action.get('depends_on',[])
        tests=[observations[n] for n in parents if observations.get(n,{}).get('detail','').removeprefix('READ_REOBSERVED:')=='ACTUAL_LOCAL_TARGETED_REGRESSION_PASS_NOT_FORMAL_ACCEPTANCE']
        if len(tests)!=1:return Observation('UNKNOWN',detail='LOCAL_REVALIDATION_TEST_RECEIPT_UNAVAILABLE')
        tested=tests[0];proof=tested.get('progress',{});before=source()
        impacts=[v for v in observations.values() if v.get('id')==proof.get('impact_operation_id') and v.get('detail','').removeprefix('READ_REOBSERVED:')=='ACTUAL_LOCAL_EVIDENCE_IMPACT_ANALYSIS']
        if len(impacts)!=1:return Observation('UNKNOWN',detail='LOCAL_REVALIDATION_IMPACT_UNAVAILABLE')
        impact_record=impacts[0];report=impact_record.get('progress',{})
        if proof.get('source')!=before or report.get('source')!=before or proof.get('exit')!=0 or set(proof.get('suite',[]))!=set(report.get('selected_tests',[])):
            return Observation('UNKNOWN',detail='LOCAL_REVALIDATION_SOURCE_OR_SUITE_MISMATCH')
        test_log=out/(tested['id']+'-tests.txt');impact_file=out/(impact_record['id']+'-impact.json')
        if (not test_log.is_file() or test_log.is_symlink() or not impact_file.is_file() or impact_file.is_symlink()):return Observation('UNKNOWN',detail='LOCAL_REVALIDATION_ORIGINALS_UNAVAILABLE')
        raw=test_log.read_bytes();raw_impact=impact_file.read_bytes()
        if ('isolated-sha256:'+hashlib.sha256(raw).hexdigest()!=tested['evidence'] or proof.get('log')!=tested['evidence']
                or 'isolated-sha256:'+hashlib.sha256(raw_impact).hexdigest()!=impact_record['evidence'] or (impact_projection(json.loads(raw_impact),impact_record['evidence']) if report.get('detail_storage')=='ORIGINAL_RECEIPT' else json.loads(raw_impact))!=report):
            return Observation('UNKNOWN',detail='LOCAL_REVALIDATION_ORIGINAL_DIGEST_MISMATCH')
        # unittest returns zero even for all-skipped/zero-test runs. Local
        # proof requires actual tests and no skipped cases in this selected suite.
        log=raw.decode('utf-8',errors='replace');match=re.search(r'Ran (\d+) tests? in ',log)
        if not match or int(match.group(1))<=0 or int(match.group(1))!=proof.get('tests_run') or re.search(r'(?m)^OK \(skipped=',log) or ' ... skipped ' in log:
            return Observation('UNKNOWN',detail='LOCAL_REVALIDATION_TEST_COVERAGE_UNVERIFIED')
        rows=[];unresolved=[];selected=set(proof['suite'])
        for row in report['rows']:
            classification=row['classification']
            status='REUSED_UNCHANGED' if classification=='REUSABLE' else ('REVALIDATED_LOCAL' if classification in ('REVIEW_REQUIRED','DEPENDENCY_APPLICABILITY_UNKNOWN') and row.get('suite') and all(any(t==parent or t.startswith(parent+'.') for parent in selected) for t in row['suite']) else 'UNRESOLVED')
            if status=='UNRESOLVED':unresolved.append(row['action'])
            rows.append({'action':row['action'],'original_operation_id':row['operation_id'],'original_classification':classification,'current_applicability':status})
        final={'scope':'LOCAL_REVALIDATION_NOT_FORMAL_ACCEPTANCE','source':before,'operation_id':intent['id'],'action_digest':digest(action),'impact_operation_id':impact_record['id'],'test_operation_id':tested['id'],'test_log':tested['evidence'],'tests_run':int(match.group(1)),'rows':rows,'unresolved_actions':unresolved}
        ref=publish(intent,'revalidation.json',json.dumps(final,sort_keys=True,ensure_ascii=False).encode())
        if unresolved:return Observation('UNKNOWN',ref,digest(before),'LOCAL_REVALIDATION_UNRESOLVED',final)
        return Observation('OBSERVED',ref,digest(before),'ACTUAL_LOCAL_EVIDENCE_REVALIDATION_CORRELATED',final)
    def recover_record(action,intent,kind):
        # Recovery is receipt read-only: a killed process must not rerun the
        # tests or publish an invented observation. Original action and source
        # must match, including source changes during an interrupted run.
        identifier=intent['id']
        if not re.fullmatch(r'next-[0-9a-f]{32}',identifier):return Observation('UNKNOWN',detail='LOCAL_OPERATION_ID_INVALID')
        try:
            path=out/(identifier+'-'+kind)
            if path.is_symlink() or not path.is_file():raise ValueError('RECEIPT_UNAVAILABLE')
            raw=path.read_bytes(); proof=json.loads(raw); before=source()
            if proof.get('operation_id')!=identifier or proof.get('action_digest')!=digest(action):raise ValueError('RECEIPT_BINDING_MISMATCH')
            historical=proof.get('source')!=before
            # Only a previously recorded UNKNOWN skip receipt can become a
            # historical negative on a changed source. Never reuse it as PASS.
            if historical and kind not in ('tests-proof.json','timeout-proof.json'):raise ValueError('RECEIPT_BINDING_MISMATCH')
            ref='isolated-sha256:'+hashlib.sha256(raw).hexdigest()
            if kind=='impact.json':
                if proof.get('scope')!='LOCAL_IMPACT_ANALYSIS_NOT_FORMAL_ACCEPTANCE' or not set(proof['selected_tests'])<=allowed:raise ValueError('IMPACT_RECEIPT_INVALID')
                detail='ACTUAL_LOCAL_EVIDENCE_IMPACT_ANALYSIS'
            elif kind=='preflight-rejected.json':
                parents=[read_snapshot()['observations'].get(n,{}) for n in action.get('depends_on',[])]
                impacts=[v for v in parents if v.get('kind')=='OBSERVED' and v.get('detail','').removeprefix('READ_REOBSERVED:')=='ACTUAL_LOCAL_EVIDENCE_IMPACT_ANALYSIS']
                if (len(impacts)!=1 or impacts[0].get('progress',{}).get('source')!=before
                        or selected_suite(action,impacts[0].get('progress',{}))!=proof.get('suite')
                        or proof.get('dispatch_attempted') is not False or not set(proof.get('suite',[]))<=allowed):raise ValueError('PREFLIGHT_RECEIPT_INVALID')
                category=proof.get('diagnostic_category')
                if category in ('SYNTAX_ERROR','CLI_SELECTOR_UNVERIFIED','PRE_SEND_INPUT_OR_EVIDENCE_INVALID'):
                    return verified_failure(action,intent,ref,digest(before),'LOCAL_TARGETED_PREFLIGHT_REJECTED:'+category,category='INPUT_REJECTED')
                if category not in ('DEPENDENCY_OR_VALIDATOR_UNAVAILABLE','UNKNOWN','TARGET_CONTRACT_UNVERIFIED'):raise ValueError('PREFLIGHT_RECEIPT_INVALID')
                return Observation('UNKNOWN',ref,digest(before),'LOCAL_TARGETED_PREFLIGHT_UNVERIFIED:'+category)
            elif kind=='timeout-proof.json':
                log=out/(identifier+'-timeout.txt')
                if log.is_symlink() or not log.is_file():raise ValueError('TIMEOUT_LOG_UNAVAILABLE')
                ref='isolated-sha256:'+hashlib.sha256(log.read_bytes()).hexdigest()
                parents=[read_snapshot()['observations'].get(n,{}) for n in action.get('depends_on',[])]
                impacts=[v for v in parents if v.get('id')==proof.get('impact_operation_id') and v.get('kind')=='OBSERVED']
                if (proof.get('timed_out') is not True or proof.get('log')!=ref or not proof.get('suite') or not set(proof['suite'])<=allowed
                        or len(impacts)!=1 or impacts[0].get('progress',{}).get('source')!=proof.get('source')
                        or selected_suite(action,impacts[0].get('progress',{}))!=proof['suite']):raise ValueError('TIMEOUT_RECEIPT_INVALID')
                return Observation('UNKNOWN',ref,digest(proof['source']),'LOCAL_TARGETED_TEST_TIMEOUT',proof)
            elif kind=='tests-proof.json':
                log=out/(identifier+'-tests.txt')
                if log.is_symlink() or not log.is_file():raise ValueError('TEST_LOG_UNAVAILABLE')
                rawlog=log.read_bytes();ref='isolated-sha256:'+hashlib.sha256(rawlog).hexdigest(); text=rawlog.decode('utf-8',errors='replace'); match=re.search(r'Ran (\d+) tests? in ',text)
                parents=[read_snapshot()['observations'].get(n,{}) for n in action.get('depends_on',[])]
                impacts=[v for v in parents if v.get('id')==proof.get('impact_operation_id') and v.get('kind')=='OBSERVED']
                if len(impacts)!=1 or impacts[0].get('progress',{}).get('source')!=proof.get('source') or selected_suite(action,impacts[0].get('progress',{}))!=proof.get('suite'):raise ValueError('TEST_IMPACT_BINDING_INVALID')
                if proof.get('log')!=ref or type(proof.get('exit')) is not int or not set(proof.get('suite',[]))<=allowed or (int(match.group(1)) if match else None)!=proof.get('tests_run'):raise ValueError('TEST_RECEIPT_INVALID')
                skipped=verified_skip_count(text) if proof['exit']==0 else 0
                if historical:
                    prior=read_snapshot()['observations'].get(intent['action'],{})
                    if (not skipped or prior.get('id')!=identifier or prior.get('kind')!='UNKNOWN'
                            or prior.get('detail')!='LOCAL_TARGETED_TEST_COVERAGE_UNVERIFIED'
                            or prior.get('evidence')!=ref or prior.get('revision')!=digest(proof['source'])):
                        raise ValueError('RECEIPT_BINDING_MISMATCH')
                if skipped:return verified_failure(action,intent,ref,digest(proof['source']),'LOCAL_TARGETED_TESTS_SKIPPED:'+str(skipped),category='VERIFIED_OBSERVATION_FAILED')
                if proof['exit']!=0:
                    # The original negative result is just as important as a
                    # positive receipt. Re-bind it, never launch another test.
                    if not re.search(r'(?m)^FAILED \(',text):raise ValueError('TEST_FAILURE_RECEIPT_UNVERIFIED')
                    return verified_failure(action,intent,ref,digest(before),'ACTUAL_LOCAL_TARGETED_REGRESSION_FAILED')
                if not match or int(match.group(1))<=0 or ' ... skipped ' in text or not re.search(r'(?m)^OK$',text):return Observation('UNKNOWN',ref,digest(before),'LOCAL_TARGETED_TEST_COVERAGE_UNVERIFIED')
                detail='ACTUAL_LOCAL_TARGETED_REGRESSION_PASS_NOT_FORMAL_ACCEPTANCE'
            else:
                if proof.get('scope')!='LOCAL_REVALIDATION_NOT_FORMAL_ACCEPTANCE' or proof.get('unresolved_actions'):raise ValueError('CORRELATION_RECEIPT_INVALID')
                if action.get('sharded_revalidation') is True:
                    if shard_correlation(action,intent)!=proof:raise ValueError('SHARD_CORRELATION_RECEIPT_INVALID')
                    return Observation('OBSERVED',ref,digest(before),'ACTUAL_LOCAL_EVIDENCE_REVALIDATION_CORRELATED',proof)
                snap=read_snapshot(); tests=[snap['observations'].get(n,{}) for n in action.get('depends_on',[])]
                tests=[v for v in tests if v.get('id')==proof.get('test_operation_id') and v.get('kind')=='OBSERVED']
                impacts=[v for v in snap['observations'].values() if v.get('id')==proof.get('impact_operation_id') and v.get('kind')=='OBSERVED']
                if len(tests)!=1 or len(impacts)!=1 or tests[0].get('evidence')!=proof.get('test_log') or tests[0].get('progress',{}).get('source')!=before or impacts[0].get('progress',{}).get('source')!=before:raise ValueError('CORRELATION_PARENT_BINDING_INVALID')
                for v,suffix in ((tests[0],'-tests.txt'),(impacts[0],'-impact.json')):
                    original=out/(v['id']+suffix)
                    if original.is_symlink() or not original.is_file() or 'isolated-sha256:'+hashlib.sha256(original.read_bytes()).hexdigest()!=v['evidence']:raise ValueError('CORRELATION_PARENT_ORIGINAL_INVALID')
                detail='ACTUAL_LOCAL_EVIDENCE_REVALIDATION_CORRELATED'
            return Observation('OBSERVED',ref,digest(before),detail,impact_projection(proof,ref) if kind=='impact.json' else proof)
        except (OSError,ValueError,KeyError,TypeError):return Observation('UNKNOWN',detail='LOCAL_ORIGINAL_RECEIPT_UNAVAILABLE_OR_CHANGED')
    return {'local_evidence_impact':Route(impact,recover=lambda a,i:recover_record(a,i,'impact.json')),
            'local_targeted_tests':Route(targeted,recover=lambda a,i:recover_record(a,i,'preflight-rejected.json' if (out/(i['id']+'-preflight-rejected.json')).is_file() else ('timeout-proof.json' if (out/(i['id']+'-timeout-proof.json')).is_file() else 'tests-proof.json'))),
            'local_revalidation_reconcile':Route(correlate,recover=lambda a,i:recover_record(a,i,'revalidation.json'))}


def isolated_test_candidate_verifier(root,evidence_root,*,allowed_tests,source_paths):
    """Generic independent local evaluator: exact candidate hash and trusted suite.

    Only for isolated development; the installed source/test allowlist owns
    execution, not the candidate. No arbitrary command or formal acceptance.
    """
    import hashlib,json,sys,time,subprocess,os
    from pathlib import Path
    base=Path(root).resolve(strict=True);out=Path(evidence_root).resolve(strict=True)
    if not out.is_relative_to(base) or out==base:raise ValueError('LOCAL_EVIDENCE_ROOT_INVALID')
    allowed=set(allowed_tests);paths=tuple(source_paths)
    module_roots=(base,base/'scripts') if (base/'scripts').is_dir() else (base,)
    def hashes():
        result={}
        for name in paths:
            p=base/name
            if p.resolve(strict=True)!=p or not p.is_relative_to(base) or not p.is_file():raise ValueError('LOCAL_SOURCE_PATH_INVALID')
            result[name]=hashlib.sha256(p.read_bytes()).hexdigest()
        return result
    def verify(action,intent,candidate):
        suite=action.get('expected_tests',[]);before=hashes()
        if not suite or not set(suite)<=allowed or candidate!={'files':before}:return Observation('UNKNOWN',detail='LOCAL_TEST_SUITE_OR_CANDIDATE_DIGEST_UNVERIFIED')
        identifier=intent['id']
        if not re.fullmatch(r'next-[0-9a-f]{32}',identifier):return Observation('UNKNOWN',detail='LOCAL_OPERATION_ID_INVALID')
        log=out/(identifier+'-candidate.txt');proof_file=out/(identifier+'-candidate.json')
        if log.exists() or proof_file.exists():
            # Re-observe a completed local receipt rather than blindly rerunning
            # a test after a settlement interruption. Incomplete receipt is unknown.
            try:
                info=json.loads(proof_file.read_text());raw=log.read_bytes();ref='isolated-sha256:'+hashlib.sha256(raw).hexdigest()
                if info['operation_id']!=identifier or info['source']!=before or info['suite']!=suite or info['log']!=ref or ('action_digest' in info and info['action_digest']!=digest(action)):return Observation('UNKNOWN',detail='LOCAL_CANDIDATE_RECEIPT_MISMATCH')
            except (ValueError,KeyError,OSError,TypeError):return Observation('UNKNOWN',detail='LOCAL_CANDIDATE_RECEIPT_INCOMPLETE')
        else:
            start=time.monotonic();budget=min(35,intent.get('io_deadline_monotonic',start+35)-start)
            if budget<=0:return Observation('UNKNOWN',detail='LOCAL_TEST_BUDGET_EXHAUSTED')
            from cu40_next_preflight import validate_test_argv
            argv=[sys.executable,'-m','unittest','-v',*suite]
            try:preflight=validate_test_argv(argv,base,suite,allowed,module_roots=module_roots)
            except (ValueError,RuntimeError,OSError) as exc:
                from cu40_next_preflight import classify_preflight
                category=classify_preflight(exc)
                report={'operation_id':identifier,'action_digest':digest(action),'source':before,'suite':suite,'diagnostic_category':category,'dispatch_attempted':False}
                raw=json.dumps(report,sort_keys=True).encode(); ref='isolated-sha256:'+hashlib.sha256(raw).hexdigest()
                rejected=out/(identifier+'-preflight-rejected.json')
                if rejected.exists():
                    if rejected.read_bytes()!=raw:return Observation('UNKNOWN',detail='LOCAL_PREFLIGHT_ORIGINAL_RECEIPT_MISMATCH')
                else:
                    with rejected.open('xb') as f:f.write(raw)
                if category in ('SYNTAX_ERROR','CLI_SELECTOR_UNVERIFIED','PRE_SEND_INPUT_OR_EVIDENCE_INVALID'):
                    return verified_failure(action,intent,ref,digest(before),'LOCAL_CANDIDATE_PREFLIGHT_REJECTED:'+category,category='INPUT_REJECTED')
                return Observation('UNKNOWN',ref,digest(before),'LOCAL_CANDIDATE_PREFLIGHT_UNVERIFIED:'+category)
            budget=min(35,intent.get('io_deadline_monotonic',start+35)-time.monotonic())
            if budget<=0:return Observation('UNKNOWN',detail='LOCAL_TEST_BUDGET_EXHAUSTED')
            # Match the statically verified import roots exactly; do not inherit
            # a caller-controlled PYTHONPATH or a different module location.
            env={**os.environ,'PYTHONPATH':os.pathsep.join(map(str,module_roots)),'PYTHONDONTWRITEBYTECODE':'1','PYTHONNOUSERSITE':'1'}
            try:run=subprocess.run(argv,cwd=base,capture_output=True,timeout=budget,env=env)
            except subprocess.TimeoutExpired as exc:
                raw=(exc.stdout or b'')+(exc.stderr or b'');ref='isolated-sha256:'+hashlib.sha256(raw).hexdigest()
                info={'operation_id':identifier,'action_digest':digest(action),'source':before,'suite':suite,'exit':None,'timed_out':True,'elapsed_seconds':round(time.monotonic()-start,6),'log':ref,'preflight':preflight}
                with log.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
                with proof_file.open('x') as f:json.dump(info,f,ensure_ascii=False,sort_keys=True);f.flush();os.fsync(f.fileno())
                return Observation('UNKNOWN',ref,digest(before),'LOCAL_CANDIDATE_TEST_TIMEOUT',info)
            raw=run.stdout+run.stderr;ref='isolated-sha256:'+hashlib.sha256(raw).hexdigest()
            if before!=hashes():return Observation('UNKNOWN',evidence=ref,revision=digest(before),detail='LOCAL_SOURCE_CHANGED_DURING_TEST')
            info={'operation_id':identifier,'source':before,'suite':suite,'exit':run.returncode,'elapsed_seconds':round(time.monotonic()-start,6),'log':ref,'preflight':preflight}
            with log.open('xb') as f:f.write(raw)
            with proof_file.open('x') as f:json.dump(info,f,ensure_ascii=False,sort_keys=True)
        if info.get('timed_out') is True:
            if info.get('exit') is not None or info.get('action_digest')!=digest(action):return Observation('UNKNOWN',detail='LOCAL_CANDIDATE_RECEIPT_MISMATCH')
            return Observation('UNKNOWN',ref,digest(before),'LOCAL_CANDIDATE_TEST_TIMEOUT',info)
        if type(info.get('exit')) is not int:return Observation('UNKNOWN',detail='LOCAL_CANDIDATE_RECEIPT_MISMATCH')
        if info['exit']!=0:return verified_failure(action,intent,ref,digest(before),'ACTUAL_LOCAL_CANDIDATE_REGRESSION_FAILED')
        text=raw.decode('utf-8',errors='replace');match=re.search(r'Ran (\d+) tests? in ',text)
        skipped=verified_skip_count(text)
        if skipped:return verified_failure(action,intent,ref,digest(before),'LOCAL_CANDIDATE_TESTS_SKIPPED:'+str(skipped),category='VERIFIED_OBSERVATION_FAILED')
        if not match or int(match.group(1))<=0 or ' ... skipped ' in text or not re.search(r'(?m)^OK$',text):
            return Observation('UNKNOWN',ref,digest(before),'LOCAL_CANDIDATE_TEST_COVERAGE_UNVERIFIED')
        return Observation('OBSERVED',ref,digest(before),'ACTUAL_LOCAL_CANDIDATE_REGRESSION_PASS_NOT_FORMAL_ACCEPTANCE',info)
    return verify,hashes


def reviewed_continuation_catalog(read_actions):
    """Connect an owner-reviewed plan delta to the existing replan/advance path.

    The supplied reader is a trusted composition capability, not an input flag
    or executable command from a GPT packet. The original Goal remains the sole
    state. Only new read-only operations whose prerequisites are observed are
    eligible for automatic addition. The Runtime still validates all mappings.
    Other changes (including writes and retirement) require explicit replan.
    """
    from copy import deepcopy
    if not callable(read_actions):raise ValueError('CONTINUATION_CATALOG_READER_REQUIRED')
    def select(snapshot,review):
        if (review.get('goal_identity')!=snapshot.get('goal_identity') or review.get('snapshot_revision')!=snapshot.get('revision')
                or snapshot.get('phase')!='ACTIVE'):raise ValueError('CONTINUATION_REVIEW_STALE')
        entries=read_actions(deepcopy(snapshot),deepcopy(review))
        if not isinstance(entries,dict):raise ValueError('CONTINUATION_CATALOG_INVALID')
        goal=snapshot['goal']; completed=set(snapshot['turn'].get('completed_actions',[])); existing=set(goal['actions']);
        missing=set(review.get('missing_requirements',[])); add={}; refs=[]
        for name,item in entries.items():
            if name in existing:continue  # Never rename/repeat a settled or pending operation.
            if not isinstance(item,dict) or set(item)!={'action','evidence'}:raise ValueError('CONTINUATION_CATALOG_ENTRY_INVALID')
            action=item['action']; evidence=item['evidence']; req=set(action.get('requirements',[])); deps=set(action.get('depends_on',[]))
            if (not req or not req<=set(goal['requirements']) or not isinstance(evidence,str) or not evidence.strip()
                    or action.get('owner_current')!=snapshot['owner_current'] or action.get('intent')!=goal['scope']['intent']
                    or action.get('effect')!='observe'):raise ValueError('CONTINUATION_CATALOG_SCOPE_INVALID')
            if not req&missing or not deps<=completed:continue
            if any(snapshot['observations'].get(d,{}).get('kind')!='OBSERVED' for d in deps):continue
            add[name]=deepcopy(action);refs.append(evidence)
        if not add:return None
        return {'add_actions':add,'retire_actions':[],'reason':'Formal plan review found independent unfinished evidence-bound work',
                'evidence':'; '.join(dict.fromkeys(refs))}
    return select


def replan_stale_local_evidence(snapshot,review,current_source):
    """Refresh an observed local evidence chain without replaying completed work.

    Reuses the existing mapped impact -> test -> correlation responsibilities.
    Only unstarted descendants are rebound. The original pending IDs, completed
    proof/history and owner scope are retained. No remote admission is inferred.
    """
    from copy import deepcopy
    if (review.get('snapshot_revision')!=snapshot.get('revision') or review.get('goal_identity')!=snapshot.get('goal_identity')
            or snapshot.get('phase')!='ACTIVE' or not isinstance(current_source,dict) or not current_source):return None
    actions=snapshot['goal']['actions'];obs=snapshot['observations'];intents=snapshot['intents']
    retired={name for e in snapshot['mapping_history'] for name in e['retired']};completed=set(snapshot['turn'].get('completed_actions',[]))
    by_id={o['id']:name for name,o in obs.items() if o.get('id')}
    for ref in dict.fromkeys(g.get('evidence_action') for g in review.get('current_evidence_gaps',[]) if g.get('reason')=='CURRENT_EVIDENCE_REVALIDATION_REQUIRED'):
        old=obs.get(ref,{});proof=old.get('progress',{})
        if (ref not in completed or old.get('kind')!='OBSERVED' or proof.get('scope')!='LOCAL_REVALIDATION_NOT_FORMAL_ACCEPTANCE' or not isinstance(proof.get('source'),dict) or proof['source']==current_source):continue
        impact=by_id.get(proof.get('impact_operation_id'));tested=by_id.get(proof.get('test_operation_id'))
        chain=(impact,tested,ref)
        if not all(n in completed and n in actions and actions[n].get('effect')=='observe' and obs[n].get('kind')=='OBSERVED' for n in chain):continue
        if tuple(actions[n].get('runtime_route') for n in chain)!=('local_evidence_impact','local_targeted_tests','local_revalidation_reconcile'):continue
        suffix=digest(current_source)[:16]
        fresh={n:n.split('-source-')[0]+'-source-'+suffix for n in chain}
        if set(fresh.values())&set(actions):continue  # same source condition is not a new method
        # All active unstarted users of the stale proof, and their transitive
        # consumers, must move together. Started/unknown descendants cannot be replayed.
        aliases={n:n.split('-source-')[0]+'-source-'+suffix for n,a in actions.items()
                 if n not in retired|completed and ref in a.get('current_evidence_dependencies',[])}
        if not aliases or set(aliases)&set(intents):continue
        while True:
            next_names={n:n.split('-source-')[0]+'-source-'+suffix for n,a in actions.items()
                        if n not in retired|completed|set(aliases) and set(a.get('depends_on',[]))&set(aliases)}
            if not next_names:break
            aliases.update(next_names)
        if set(aliases)&set(intents) or set(aliases.values())&set(actions):continue
        rename={**fresh,**aliases};add={}
        for n,new in rename.items():
            a=deepcopy(actions[n]);a['depends_on']=[rename.get(d,d) for d in a['depends_on']]
            if 'current_evidence_dependencies' in a:a['current_evidence_dependencies']=[rename.get(d,d) for d in a['current_evidence_dependencies']]
            if n in fresh:a['description']='Revalidate changed source using original mapped evidence responsibility: '+actions[n]['description']
            add[new]=a
        return {'add_actions':add,'retire_actions':list(aliases),'reason':'Observed current source differs from original local applicability proof; revalidate exact mapped chain and rebind only unstarted downstream work',
                'evidence':old['evidence']+' / current-source-sha256:'+digest(current_source)}
    # A failed targeted suite has no successful correlation to reopen. Use
    # the original observed impact and terminal failure, and only retry after
    # the exact source condition changes. Keep all old operation IDs/history.
    for ref in dict.fromkeys(g.get('evidence_action') for g in review.get('current_evidence_gaps',[]) if g.get('reason')=='CURRENT_EVIDENCE_REVALIDATION_REQUIRED'):
        if ref not in actions or ref in retired or ref in intents or actions[ref].get('runtime_route')!='local_revalidation_reconcile':continue
        recoverable=[n for n in actions[ref]['depends_on'] if n not in retired and (obs.get(n,{}).get('kind')=='FAILED' or n not in intents) and actions[n].get('runtime_route')=='local_targeted_tests']
        if len(recoverable)!=1:continue
        tested=recoverable[0]; impacts=[n for n in actions[tested]['depends_on'] if n in completed and obs.get(n,{}).get('kind')=='OBSERVED' and actions[n].get('runtime_route')=='local_evidence_impact']
        if len(impacts)!=1:continue
        impact=impacts[0];old_source=obs[impact].get('progress',{}).get('source')
        if not isinstance(old_source,dict) or old_source==current_source:continue
        suffix=digest(current_source)[:16]; chain=(impact,tested,ref)
        rename={n:n.split('-source-')[0]+'-source-'+suffix for n in chain}; retire={tested,ref}
        while True:
            more={n for n,a in actions.items() if n not in retired|retire|completed and (set(a.get('depends_on',[]))|set(a.get('current_evidence_dependencies',[])))&retire}
            if not more:break
            retire.update(more)
        if (retire-{tested})&set(intents):continue
        rename.update({n:n.split('-source-')[0]+'-source-'+suffix for n in retire-{tested,ref}})
        if set(rename.values())&set(actions) or len(set(rename.values()))!=len(rename):continue
        add={}
        for n,new in rename.items():
            a=deepcopy(actions[n]);a['depends_on']=[rename.get(d,d) for d in a['depends_on']]
            if 'current_evidence_dependencies' in a:a['current_evidence_dependencies']=[rename.get(d,d) for d in a['current_evidence_dependencies']]
            if n in chain:a['description']='Changed-source recovery after terminal targeted failure: '+actions[n]['description']
            add[new]=a
        return {'add_actions':add,'retire_actions':sorted(retire),'reason':'Targeted regression failed or is unstarted, exact impact source changed; recover via new mapped chain, preserve prior operation and pending IDs','evidence':obs.get(tested,obs[impact])['evidence']+' / current-source-sha256:'+digest(current_source)}
    return None


def host_contract_reader(api=None):
    """Read and verify current main's Host contract before new dispatch only.
    This cannot grant branch, Host, or effect authorization. Original receipt
    recovery continues to use the original request commit, never current main.
    """
    import base64,hashlib,json,time,subprocess
    from pathlib import Path
    from scripts.chat_cu_continuation import api_read
    from scripts.servercore_bounded_host_gateway_send import DEFAULT_CONTRACT
    from cu40_next_preflight import result_contract_compatibility
    owner='G-ACE-inc/server-core'; path='operations/github-project-bounded-host.json'
    def read(action,intent):
        call=api or (lambda p:api_read(p,run=bounded_gh_runner(intent.get('io_deadline_monotonic',time.monotonic()+20))))
        try:ref=call(f'repos/{owner}/git/ref/heads/main')
        except (subprocess.SubprocessError,OSError):raise ValueError('HOST_CURRENT_CONTRACT_READ_UNAVAILABLE') from None
        revision=ref['object']['sha']
        if not SHA.fullmatch(str(revision)) or ref.get('ref')!='refs/heads/main' or ref['object'].get('type')!='commit':raise ValueError('HOST_CURRENT_CONTRACT_REF_INVALID')
        try:response=call(f'repos/{owner}/contents/{path}?ref={revision}')
        except (subprocess.SubprocessError,OSError):raise ValueError('HOST_CURRENT_CONTRACT_READ_UNAVAILABLE') from None
        if response.get('path')!=path or response.get('encoding')!='base64' or response.get('type')!='file' or not SHA.fullmatch(str(response.get('sha',''))):raise ValueError('HOST_CURRENT_CONTRACT_RESPONSE_INVALID')
        raw=base64.b64decode(''.join(response['content'].split()),validate=True)
        blob=hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()
        if len(raw)>262144 or blob!=response['sha'] or response.get('size')!=len(raw):raise ValueError('HOST_CURRENT_CONTRACT_BLOB_MISMATCH')
        proof=result_contract_compatibility(json.loads(Path(DEFAULT_CONTRACT).read_bytes()),json.loads(raw))
        if not proof['append_only']:raise ValueError('HOST_CURRENT_CONTRACT_CHANGE_REVIEW_REQUIRED')
        return {**proof,'revision':revision,'blob':blob,'source_url':f'https://github.com/{owner}/blob/{revision}/{path}','request_id':intent['prepared_host']['request_id'],'request_sha256':intent['prepared_host']['request_sha256']}
    return read


def isolated_patch_work_reader(root, evidence_root, baseline_hashes):
    """Read independently recorded actual Git patch operations in local isolation.

    The evidence directory and immutable baseline inventory are selected by the
    owning harness, not from the GPT candidate. Never executes a patch or grants
    Host permission. Current files, original patch/log and mapped paths must agree.
    """
    import hashlib,json,subprocess
    from pathlib import Path
    from cu40_next_parallel import validate_receipt
    base=Path(root).resolve(strict=True); out=Path(evidence_root).resolve(strict=True)
    if not out.is_relative_to(base) or out==base:raise ValueError('LOCAL_WORK_EVIDENCE_ROOT_INVALID')
    pins=dict(baseline_hashes)
    def sha(raw):return hashlib.sha256(raw).hexdigest()
    def read(name):
        p=out/name
        if p.resolve(strict=True)!=p or not p.is_file() or not p.is_relative_to(out):raise ValueError('LOCAL_WORK_EVIDENCE_PATH_INVALID')
        return p.read_bytes()
    def verify(action,intent,result):
        ident=intent.get('id','')
        if result.kind!='OBSERVED' or not re.fullmatch(r'next-[0-9a-f]{32}',ident):return None
        try:
            raw=read(ident+'.json'); proof=json.loads(raw); patch=read(ident+'.patch');log=read(ident+'.log')
            if proof['command']!=['git','apply',ident+'.patch'] or proof['patch_sha256']!=sha(patch) or proof['log_sha256']!=sha(log):return None
            r={k:v for k,v in proof.items() if k not in ('patch_sha256','log_sha256','command')};r['receipt_id']=sha(raw)
            receipt=validate_receipt(r,action,intent,isolated=True)
            if receipt is None or receipt['kind'] not in ('IMPLEMENTATION_TOOL','DEBUG_TOOL'):return None
            paths=set(action['work_paths']);before={k:pins[k] for k in paths if k in pins}
            if receipt['before']!=before:return None
            for path,expected in receipt['after'].items():
                p=base/path
                if p.resolve(strict=True)!=p or not p.is_file() or not p.is_relative_to(base) or sha(p.read_bytes())!=expected:return None
            progress=result.progress or {}
            if any(progress.get('source',{}).get(k)!=v for k,v in receipt['after'].items()):return None
            patch_path=out/(ident+'.patch')
            numstat=subprocess.run(['git','apply','--numstat',str(patch_path)],cwd=base,capture_output=True,timeout=5)
            if numstat.returncode or {line.split('\t',2)[2] for line in numstat.stdout.decode().splitlines()}!=paths:return None
            check=subprocess.run(['git','apply','--reverse','--check',str(patch_path)],cwd=base,capture_output=True,timeout=5)
            return receipt if check.returncode==0 else None
        except (ValueError,KeyError,TypeError,OSError,IndexError,subprocess.SubprocessError):return None
    return verify


def native_source_effect_verifier(routes, owner_verifier=None):
    """Read back an explicitly mapped GitHub source effect, not candidate claims.

    Only mappings with an exact revision/path/blob AND required CI inventory
    use this existing read-only route. Other native effects require their own
    independently installed owner verifier; no positive generic fallback.
    """
    source=routes.get('source_blob_read'); ci=routes.get('ci_read'); zero=routes.get('zero_search_read')
    commit=routes.get('source_commit_read')
    if any(route is not None and route.effect!='observe' for route in (source,ci,zero,commit)):
        raise ValueError('NATIVE_SOURCE_READ_ONLY_REQUIRED')
    fields=('source_revision','source_path','source_blob','required_ci')
    def mutation(action,intent,candidate):
        # A mapped new source operation has a known parent and exact work
        # inventory, not a future commit SHA guessed at planning time.
        # This evaluator reads effects; it cannot authorize or execute a write.
        paths=action.get('work_paths'); expected=action.get('required_ci');base=action.get('source_revision')
        if (intent.get('payload_digest')!=digest(action) or not isinstance(base,str) or not SHA.fullmatch(base)
                or not isinstance(paths,list) or not 1<=len(paths)<=32
                or any(not isinstance(p,str) or not re.fullmatch(r'[A-Za-z0-9_./-]+',p)
                       or any(x in ('','.','..') for x in p.split('/')) for p in paths)
                or len(set(paths))!=len(paths) or not isinstance(expected,list) or not expected
                or not isinstance(candidate,dict) or set(candidate)!={'source_revision','source_files','required_ci'}):
            return Observation('UNKNOWN',detail='NATIVE_MUTATION_CANDIDATE_BINDING_MISMATCH')
        rev=candidate['source_revision'];files=candidate['source_files'];checks=candidate['required_ci']
        if (not isinstance(rev,str) or not SHA.fullmatch(rev) or rev==base
                or not isinstance(files,dict) or set(files)!=set(paths)
                or any(not isinstance(v,str) or not SHA.fullmatch(v) for v in files.values())
                or not isinstance(checks,list) or len(checks)!=len(expected)):
            return Observation('UNKNOWN',detail='NATIVE_MUTATION_CANDIDATE_BINDING_MISMATCH')
        # Run IDs and attempts are only available AFTER execution; the
        # workflow/event/job inventory is immutable in the reserved action.
        def ci_key(row,actual=False):
            required={'workflow_path','event','required_jobs'}
            if (not isinstance(row,dict) or set(row)!=(required|{'run_id','run_attempt'} if actual else required)
                    or not isinstance(row['workflow_path'],str) or not re.fullmatch(r'\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml',row['workflow_path'])
                    or row['event'] not in ('push','pull_request')
                    or not isinstance(row['required_jobs'],list) or not row['required_jobs']
                    or any(not isinstance(x,str) or not x for x in row['required_jobs'])
                    or len(set(row['required_jobs']))!=len(row['required_jobs'])):
                raise ValueError('CI inventory')
            return (row['workflow_path'],row['event'],tuple(sorted(row['required_jobs'])))
        try:
            a=[ci_key(row) for row in expected];b=[ci_key(row,True) for row in checks]
            if len(set(a))!=len(a) or sorted(a)!=sorted(b):raise ValueError('CI inventory')
        except (TypeError,ValueError,KeyError):
            return Observation('UNKNOWN',detail='NATIVE_MUTATION_CI_INVENTORY_MISMATCH')
        if commit is None or ci is None:return Observation('UNKNOWN',detail='NATIVE_MUTATION_READBACK_UNAVAILABLE')
        original=commit.run({'base_revision':base,'source_revision':rev,'source_files':files},intent)
        if original.kind!='OBSERVED' or original.revision!=rev:return original
        result=ci.run({'source_revision':rev,'required_ci':checks},intent)
        if result.kind=='FAILED':
            if result.revision==rev and result.evidence and result.detail.startswith('CI_NONPASS:'):
                return verified_failure(action,intent,result.evidence,rev,result.detail,category='VERIFIED_OBSERVATION_FAILED')
            return Observation('UNKNOWN',result.evidence,result.revision,'NATIVE_MUTATION_CI_ORIGINAL_UNVERIFIED')
        if result.kind!='OBSERVED' or result.revision!=rev:return Observation('UNKNOWN',result.evidence,result.revision,result.detail)
        return Observation('OBSERVED',original.evidence,rev,'NATIVE_PREMAPPED_MUTATION_AND_CI_READBACK',
            progress={'base_revision':base,'source_files':files,'ci_evidence':result.evidence,'ci_detail':result.detail})

    def verify(action,intent,candidate):
        if (action.get('effect')=='mutate' and action.get('verification_route')=='native_effect_readback'
                and action.get('runtime_route') is None and action.get('host_request') is None
                and action.get('owner_readback') is None
                and action.get('work_kind') in ('IMPLEMENTATION_TOOL','DEBUG_TOOL')
                and isinstance(action.get('required_ci'),list) and action.get('work_paths')):
            return mutation(action,intent,candidate)
        mapped=action.get('effect')=='observe' and all(action.get(k) for k in fields)
        if not mapped:
            # Compatibility for the already submitted T22 ZERO candidate:
            # its immutable request ID remains in the original action and
            # its original artifact locator/digest remains in the candidate.
            # No new mapping, operation, search, or authority is created.
            if (action.get('effect')=='observe' and action.get('verification_route')=='native_effect_readback'
                    and action.get('runtime_route') is None and 'T22' in action.get('requirements',[])
                    and any(isinstance(x,str) and x.startswith('zero:') for x in action.get('resources',[]))
                    and isinstance(candidate,dict) and set(candidate)=={'issue','run_id','artifact_id','sha256','request_id'}):
                if (intent.get('payload_digest')!=digest(action) or candidate['request_id']!=action.get('request_id')
                        or any(type(candidate[k]) is not int or candidate[k]<=0 for k in ('issue','run_id','artifact_id'))
                        or not re.fullmatch(r'[0-9a-f]{64}',str(candidate['sha256']))):
                    return Observation('UNKNOWN',detail='ZERO_ORIGINAL_CANDIDATE_BINDING_MISMATCH')
                if zero is None or zero.recover is None:return Observation('UNKNOWN',detail='ZERO_ORIGINAL_READBACK_UNAVAILABLE')
                query={**action,'zero_issue':candidate['issue'],'zero_run_id':candidate['run_id'],
                       'zero_artifact_id':candidate['artifact_id'],'zero_archive_sha256':candidate['sha256']}
                # The route is read-only; a failed input is not an original
                # execution failure. Preserve the original intent for recovery.
                observed=zero.recover(query,intent)
                if observed.kind=='FAILED':return Observation('UNKNOWN',observed.evidence,observed.revision,observed.detail)
                return observed
            if callable(owner_verifier):return owner_verifier(action,intent,candidate)
            return Observation('UNKNOWN',detail='NATIVE_EFFECT_OWNER_READBACK_REQUIRED')
        if action.get('runtime_route') not in (None,'source_blob_read','ci_read'):
            return Observation('UNKNOWN',detail='NATIVE_SOURCE_ROUTE_MISMATCH')
        if (intent.get('payload_digest')!=digest(action)
                or candidate!={k:action[k] for k in fields}):
            return Observation('UNKNOWN',detail='NATIVE_SOURCE_CANDIDATE_BINDING_MISMATCH')
        if source is None or ci is None:
            return Observation('UNKNOWN',detail='NATIVE_SOURCE_READBACK_UNAVAILABLE')
        original=source.run(action,intent)
        if original.kind!='OBSERVED' or original.revision!=action['source_revision']:
            # A source lookup mismatch is not proof of an executed effect failure.
            return Observation('UNKNOWN',original.evidence,original.revision,'NATIVE_SOURCE_ORIGINAL_UNVERIFIED')
        checks=ci.run(action,intent)
        if checks.kind!='OBSERVED':return checks
        if checks.revision!=original.revision:
            return Observation('UNKNOWN',detail='NATIVE_SOURCE_CI_REVISION_MISMATCH')
        return Observation('OBSERVED',original.evidence,original.revision,
            'NATIVE_MAPPED_SOURCE_AND_CI_READBACK',progress={'source':original.detail,'ci_evidence':checks.evidence,'ci_detail':checks.detail})
    return verify


# Exact historical roots of the original formal execution/readback pairs.
# This identifies an unbound mapping, not admission or completion.
OWNER_PRODUCT_PAIRS=(
    ('checkpoint','T06-T07-connect-protected-writer','T06-T07-protected-authority-active-v2-delivery-rev520','mutate','T06-T07-protected-authority','F02 F24 S04 S11 S12 S14 S15'),
    ('runner','T10-T11-connect-real-runner','T10-T11-real-runner-proof-active-v2-delivery-rev520','mutate','T10-T11-real-runner-proof','F07 F08 F09 F18 S02 S03 S08 S09 S10 S17 S22 S23'),
    ('both-hosts','T17-both-hosts-native-use','T17-both-hosts-verification-delivery-rev520','mutate','T17-both-hosts-verification','T17 T18 A01 A10 A15 V01 V10 V15'),
    ('consumer','T19-formal-gpt-freecode-use','T19-live-after-control-active-v2-delivery-rev520','mutate','host-placement','T10 T11 T14 T17 T19 T20 T22 D06 D07 D08 D11 A03 A04 A05 A10 A11 V03 V04 V05 V10 V11 V15'),
    ('cross-chat','T20-formal-protected-cross-chat-resume','T20-cross-chat-restore-delivery-rev520','mutate','T20-cross-chat-restore','T20 A06 A11 V06 V11'),
    ('comparison','T21-formal-authorized-matched-missions','T21-comparison-after-control-active-v2-delivery-rev520','mutate','comparison','T21 T23 A07 A12 A13 V07 V12 V13'),
    ('zero','T22-existing-zero-delivery','T22-zero-correlation-delivery-rev520','mutate','T22-zero-correlation','T22 A10 A12 A13 V10 V12 V13'),
    ('correction','T23-measured-delivery-corrections','T23-comparison-corrections-delivery-rev520','mutate','T23-comparison-corrections','T23 A07 A09 A13 V07 V09 V13'),
    ('acceptance-audit','T24-complete-real-acceptance','T24-acceptance-after-control-active-v2-delivery-rev520','mutate','formal-audit','T24 T26 A08 A09 A15 V08 V09 V15'),
    ('formal-gate','T24-independent-formal-audit','T24-formal-gate-active-v2-delivery-rev520','observe','T24-formal-gate','F11 F12 F22 S05 S06 S07 S24 S31 RULE-01 RULE-02 RULE-03 RULE-04 RULE-05 RULE-06 RULE-07 RULE-08 RULE-09'),
    ('canary','T25-real-canary-rollback','T25-canary-after-control-active-v2-delivery-rev520','mutate','host-placement','T25 A06 A14 V06 V14'),
    ('adoption','T26-owner-adoption-decision','T26-master-adoption-v2-delivery-rev520','observe','T26-master-adoption','T26 T27 A14 V14'),
    ('cutover','T27-approved-cutover','T27-cutover-after-control-active-v2-delivery-rev520','mutate','host-placement','T27 A14 V14')
)


def owner_product_pair_role(snapshot,name):
    """Match only an active, historically retained original unbound role."""
    actions=snapshot['goal']['actions'];history=snapshot.get('mapping_history',[])
    retired={n for e in history for n in e.get('retired',[])}
    if name in retired or name not in actions:return None
    owner='https://github.com/G-ACE-inc/server-core/issues/445'
    if snapshot.get('owner_current')!=owner or snapshot['goal']['scope'].get('current')!=owner:return None
    def lineage(base,expected_effect,resource,requirements):
        if name!=base and not re.fullmatch(re.escape(base)+r'(?:-replan-[a-f0-9]{12})+',name):return False
        if base not in actions:return False
        chain=[base];rest=name[len(base):]
        for suffix in re.findall(r'-replan-[a-f0-9]{12}',rest):chain.append(chain[-1]+suffix)
        for old,new in zip(chain,chain[1:]):
            if not any(old in e.get('retired',[]) and new in e.get('added',[]) for e in history):return False
        for member in chain:
            a=actions.get(member,{})
            if (a.get('owner_current')!=owner or a.get('intent')!=snapshot['goal']['scope']['intent']
                    or a.get('effect')!=expected_effect or a.get('resources')!=[resource]
                    or set(a.get('requirements',[]))!=set(requirements.split())
                    or a.get('runtime_route') is not None or a.get('host_request') is not None
                    or a.get('owner_readback') is not None or a.get('verification_route')!='owner_execution_readback'):return False
        return True
    for kind,producer,successor,effect,resource,requirements in OWNER_PRODUCT_PAIRS:
        if lineage(producer,effect,resource,requirements):return (kind,producer,'execution')
        if lineage(successor,'observe',resource,requirements):
            deps=actions[name].get('depends_on',[])
            if len(deps)!=1:return None
            parent=owner_product_pair_role(snapshot,deps[0]) if deps[0]!=name and (deps[0]==producer or deps[0].startswith(producer+'-replan-')) else None
            if parent==(kind,producer,'execution'):return (kind,producer,'independent-confirmation')
    return None


# The remaining product roles share the existing owner-only reservation and
# reconciliation mechanism. An original reader supplies actual retained
# originals, never a candidate's PASS flag. Effect execution/admission and
# readback are separate; this code cannot grant a Host or transfer effect.
DELIVERY_ROLES=frozenset(('both-hosts','consumer','cross-chat','correction','canary','cutover'))


def _delivery_work(snapshot,name):
    from cu40_next_parallel import validate_receipt
    a=snapshot['goal']['actions'].get(name,{})
    i=snapshot['intents'].get(name,{})
    o=snapshot['observations'].get(name,{})
    retired={n for e in snapshot.get('mapping_history',[]) for n in e.get('retired',[])}
    if (name in retired or name not in snapshot['turn'].get('completed_actions',[])
            or i.get('state')!='OBSERVED' or i.get('payload_digest')!=digest(a)
            or i.get('binding',{}).get('goal_identity')!=snapshot['goal_identity']
            or o.get('id')!=i.get('id') or o.get('kind')!='OBSERVED'):
        return None
    receipt=validate_receipt(o.get('work_execution'),a,i,isolated=False)
    return (a,i,o,receipt) if receipt is not None else None


def _delivery_checkpoint(snapshot,original):
    # Verify exact historical lineage, not a separately constructed Goal.
    return (isinstance(original,dict) and original.get('owner_current')==snapshot['owner_current']
            and original.get('goal_identity')==snapshot['goal_identity']
            and original.get('goal_digest')==snapshot['goal_digest']
            and type(original.get('revision')) is int
            and {'revision':original['revision'],'sha256':digest(original)} in snapshot.get('revision_lineage',[]))


def _delivery_pending_preserved(before,after):
    for name,identifier in before['turn'].get('pending_actions',{}).items():
        old=before['intents'][name];new=after['intents'].get(name,{})
        if new.get('id')!=identifier or new.get('payload_digest')!=old.get('payload_digest') or new.get('binding')!=old.get('binding'):return False
        if after['turn'].get('pending_actions',{}).get(name)!=identifier:
            o=after['observations'].get(name,{})
            if new.get('state') not in ('OBSERVED','FAILED') or o.get('id')!=identifier or o.get('kind')!=new['state']:return False
    return True


def _delivery_consumer_cycle(snapshot,cycle):
    # The owner independently authenticates actual caller event originals.
    # The runtime separately checks the work receipt and actual evaluated
    # operation, so a packet or a printed line alone cannot close a pair.
    if set(cycle)!={'surface','session','turn','packet','receipt_id','next_packet','advance_actions'}:return None
    if cycle['surface'] not in ('GPT_CHAT','FREECODE') or not all(isinstance(cycle[k],str) and cycle[k] for k in ('session','turn')):return None
    def packet(p):
        if not isinstance(p,dict) or set(p)!={'action','operation_id','goal_identity','action_digest','snapshot_revision'}:return None
        w=_delivery_work(snapshot,p['action'])
        if w is None:return None
        a,i,o,r=w
        if (p['goal_identity']!=snapshot['goal_identity'] or p['operation_id']!=i['id'] or p['action_digest']!=i['payload_digest']
                or type(p['snapshot_revision']) is not int or not 0<=p['snapshot_revision']<=snapshot['revision']):return None
        return w
    w=packet(cycle['packet']);n=packet(cycle['next_packet'])
    if w is None or n is None:return None
    if (w[3]['receipt_id']!=cycle['receipt_id'] or w[3]['kind'] not in ('IMPLEMENTATION_TOOL','DEBUG_TOOL')
            or w[1]['id']==n[1]['id'] or w[3]['receipt_id']==n[3]['receipt_id'] or cycle['next_packet']['snapshot_revision']<=cycle['packet']['snapshot_revision']
            or w[3]['clock_id']!=n[3]['clock_id'] or w[3]['ended_ns']>n[3]['started_ns']):return None
    names=cycle['advance_actions']
    if not isinstance(names,list) or len(set(names))!=len(names):return None
    for name in names:
        a=snapshot['goal']['actions'].get(name,{});i=snapshot['intents'].get(name,{});o=snapshot['observations'].get(name,{})
        if (not a.get('runtime_route') or name not in snapshot['turn']['completed_actions'] or i.get('state')!='OBSERVED'
                or o.get('id')!=i.get('id') or o.get('kind')!='OBSERVED' or i.get('payload_digest')!=digest(a)
                or not isinstance(o.get('dispatch_interval'),dict) or o['dispatch_interval'].get('elapsed_ns',0)<=0):return None
    return (w[1]['id'],n[1]['id'],tuple(names))


def _delivery_transfer(snapshot,proof,*,active_binding,canary=False):
    # Reuse the exact ProtectedStore transfer event format and source lineage.
    before=proof['source_snapshot'];after=proof['target_snapshot'];old=proof['source_binding'];new=proof['target_binding']
    if not isinstance(active_binding,dict):return None
    if canary:
        origin=proof['origin_snapshot']
        if (not _delivery_checkpoint(snapshot,origin) or not _delivery_checkpoint(before,origin)
                or not _delivery_pending_preserved(origin,before) or old.get('namespace')==active_binding.get('namespace')
                or old.get('root')==active_binding.get('root') or new.get('root')==active_binding.get('root')):return None
    elif not _delivery_checkpoint(snapshot,before) or not _delivery_checkpoint(snapshot,after) or new!=active_binding:return None
    if (before.get('phase')!='MASTER_PAUSED' or set(old)!=set(new)
            or set(old)!=set(active_binding)
            or any(old.get(k)!=new.get(k) for k in ('owner_current','project_item_id','mutation_owner','change_unit','namespace'))
            or old.get('owner_current')!=snapshot['owner_current'] or new.get('writer_epoch')!=old.get('writer_epoch',-1)+1):return None
    event={'from_epoch':old['writer_epoch'],'to_epoch':new['writer_epoch'],'from_binding_sha256':digest(old),'to_binding_sha256':digest(new),
           'source_revision':before['revision'],'source_sha256':digest(before),'pending_sha256':digest(before['turn']['pending_actions'])}
    from copy import deepcopy
    expected=deepcopy(before);expected['revision']+=1;expected['revision_lineage'].append({'revision':before['revision'],'sha256':digest(before)})
    expected.setdefault('writer_transfers',[]).append(event)
    if expected!=after or proof.get('old_writer_rejection')!='PROTECTED_SINGLE_WRITER_AUTHORITY_CHANGED':return None
    return event


def owner_delivery_original_observation(snapshot,action,intent,candidate,*,installed_revision,original_reader,original_authorizer,routes,source_api,active_binding):
    """Validate the exact six original product roles with role-specific originals.

    Only trusted installed readers/authorizers are accepted by the owner entry.
    No dispatch, generic PASS, new store, or formal criterion is inferred here.
    """
    import base64,json
    from copy import deepcopy
    from hashlib import sha1,sha256
    from cu40_next_runtime import Conflict
    def unknown(reason):return Observation('UNKNOWN',detail=reason)
    name=intent.get('action');role=owner_product_pair_role(snapshot,name)
    if (role is None or role[0] not in DELIVERY_ROLES or candidate!={} or snapshot.get('phase')!='ACTIVE'
            or snapshot['goal']['actions'].get(name)!=action or snapshot['intents'].get(name)!=intent
            or snapshot['turn']['pending_actions'].get(name)!=intent.get('id') or intent.get('payload_digest')!=digest(action)
            or intent.get('binding',{}).get('goal_identity')!=snapshot['goal_identity']
            or intent.get('owner_delivery_readback_only') is not True or intent.get('owner_delivery_kind')!=role[0]
            or intent.get('owner_delivery_source_revision')!=installed_revision or not SHA.fullmatch(str(installed_revision))
            or not all(callable(x) for x in (original_reader,original_authorizer,source_api))):return unknown('OWNER_DELIVERY_BINDING_INVALID')
    kind=role[0];producer=action['depends_on'][0] if role[2]=='independent-confirmation' else name
    try:
        pa=snapshot['goal']['actions'][producer];pi=snapshot['intents'][producer]
        if (pi.get('owner_delivery_readback_only') is not True or pi.get('owner_delivery_kind')!=kind
                or pi.get('owner_delivery_source_revision')!=installed_revision or pi.get('payload_digest')!=digest(pa)
                or pi.get('binding',{}).get('goal_identity')!=snapshot['goal_identity']):return unknown('OWNER_DELIVERY_PRODUCER_BINDING_INVALID')
        expected={'operation_id':pi['id'],'action_digest':pi['payload_digest'],'goal_identity':snapshot['goal_identity'],
                  'owner_current':snapshot['owner_current'],'source_revision':installed_revision,'kind':kind}
        record=original_reader(deepcopy(pa),deepcopy(pi),deepcopy(snapshot))
        if (not isinstance(record,dict) or set(record)!=set(expected)|{'evidence','original'}
                or any(record.get(k)!=v for k,v in expected.items()) or not isinstance(record['original'],dict)
                or not re.fullmatch(r'https://github\.com/[\w.-]+/[\w.-]+/(?:actions/runs/[1-9][0-9]*|issues/[1-9][0-9]*#issuecomment-[1-9][0-9]*)',str(record['evidence']))):return unknown('OWNER_DELIVERY_ORIGINAL_BINDING_INVALID')
        if original_authorizer(deepcopy(record),deepcopy(snapshot)) is not True:return unknown('OWNER_DELIVERY_ORIGINAL_UNAUTHORIZED')
        p=record['original'];proof={}
        if kind=='both-hosts':
            if set(p)!={'hosts','required_ci','legacy_before','legacy_after'} or set(p['hosts'])!={'gserver','contabo'} or p['legacy_before']!=p['legacy_after'] or not re.fullmatch(r'[a-f0-9]{64}',str(p['legacy_before'])):return unknown('OWNER_BOTH_HOSTS_ORIGINALS_MISSING')
            receipt=routes.get('existing_host_receipt');ci=routes.get('ci_read');seen=set()
            if not receipt or not callable(receipt.recover) or not ci or not callable(ci.recover):return unknown('OWNER_BOTH_HOSTS_READER_UNAVAILABLE')
            children=delivery_children(snapshot,producer)
            if children and {a['owner_delivery_parent'].get('target') for a in children.values()}!={'gserver','contabo'}:return unknown('OWNER_BOTH_HOSTS_CHILD_MAPPING_INVALID')
            for target,row in p['hosts'].items():
                if children:
                    matches=[n for n,a in children.items() if a['owner_delivery_parent'].get('target')==target]
                    if len(matches)!=1:return unknown('OWNER_HOST_CHILD_MAPPING_INVALID')
                    child=matches[0];ci_intent=snapshot['intents'].get(child,{});co=snapshot['observations'].get(child,{});packet=ci_intent.get('prepared_host',{})
                    if (child not in snapshot['turn']['completed_actions'] or ci_intent.get('state')!='OBSERVED' or co.get('kind')!='OBSERVED' or co.get('id')!=ci_intent.get('id')
                            or ci_intent.get('payload_digest')!=digest(children[child]) or any(packet.get(k)!=row.get(k) for k in ('request_id','request_blob','request_sha256'))
                            or packet.get('selected_command_sha256')!=row.get('command_sha256') or co.get('revision')!=row.get('commit_sha')):return unknown('OWNER_HOST_CHILD_ORIGINAL_UNVERIFIED')
                if set(row)!={'request_id','request_blob','commit_sha','run_id','request_sha256','command_sha256','repo_sha','run_attempt','job_id'} or not SHA.fullmatch(str(row['request_blob'])):return unknown('OWNER_HOST_ORIGINAL_INVALID')
                if row['request_id'] in seen or row['run_id'] in seen:return unknown('OWNER_HOST_ORIGINAL_REUSED')
                seen.update((row['request_id'],row['run_id']))
                run=source_api(f'repos/{REPO}/actions/runs/{row["run_id"]}')
                job=source_api(f'repos/{REPO}/actions/jobs/{row["job_id"]}')
                if (run.get('id')!=row['run_id'] or run.get('head_sha')!=row['commit_sha'] or run.get('run_attempt')!=row['run_attempt']
                        or run.get('status')!='completed' or run.get('conclusion')!='success'
                        or job.get('id')!=row['job_id'] or job.get('run_id')!=row['run_id'] or job.get('run_attempt')!=row['run_attempt']
                        or job.get('head_sha')!=row['commit_sha'] or job.get('status')!='completed' or job.get('conclusion')!='success'):
                    return unknown('OWNER_HOST_JOB_OR_ATTEMPT_UNVERIFIED')
                b=source_api(f'repos/{REPO}/git/blobs/{row["request_blob"]}')
                raw=base64.b64decode(''.join(b['content'].split()),validate=True)
                if b['encoding']!='base64' or b['sha']!=row['request_blob'] or sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()!=row['request_blob'] or sha256(raw).hexdigest()!=row['request_sha256']:return unknown('OWNER_HOST_ORIGINAL_BLOB_MISMATCH')
                draft=json.loads(raw);host=draft['bounded_host_request'];actual=host.get('host_target') or 'contabo'
                # Gserver wire identity is its registered routing repository,
                # not the CU445 checkout. The authenticated owner original
                # binds the separately observed candidate pin and command/output.
                if actual!=target or host.get('repository')!=('seigo-gace/G-ACEserver' if target=='gserver' else REPO) or host.get('repo_sha')!=row['repo_sha'] or not SHA.fullmatch(str(row['repo_sha'])):return unknown('OWNER_HOST_TARGET_MISMATCH')
                if target=='contabo' and (row['repo_sha']!=installed_revision or host.get('source_context')):
                    context=host.get('source_context',{})
                    if context.get('repository')!=REPO or context.get('source_sha')!=installed_revision:return unknown('OWNER_HOST_CANDIDATE_PIN_MISMATCH')
                mapped={**pa,'effect':'observe','source_revision':row['commit_sha'],'request_id':row['request_id'],'request_blob':row['request_blob'],'run_id':row['run_id'],'expected_request_sha256':row['request_sha256'],'expected_command_sha256':row['command_sha256'],'require_host_success':True}
                result=receipt.recover(mapped,deepcopy(pi))
                if result.kind!='OBSERVED' or result.revision!=row['commit_sha']:return unknown('OWNER_HOST_ORIGINAL_UNVERIFIED')
                proof[target]={'original_sha256':digest(row),'evidence':result.evidence,'streams':result.detail}
            result=ci.recover({**pa,'source_revision':installed_revision,'required_ci':p['required_ci']},deepcopy(pi))
            if result.kind!='OBSERVED' or result.revision!=installed_revision:return unknown('OWNER_HOST_REGRESSION_UNVERIFIED')
            proof['ci']=result.evidence;proof['legacy']=p['legacy_before']
        elif kind=='consumer':
            if set(p)!={'cycles'} or not isinstance(p['cycles'],list):return unknown('OWNER_CONSUMER_ORIGINALS_MISSING')
            cycles=p['cycles'];children=delivery_children(snapshot,producer)
            if children and any(c.get('packet',{}).get('action') not in children or c.get('next_packet',{}).get('action') not in children for c in cycles):return unknown('OWNER_CONSUMER_CHILD_ORIGINAL_MISMATCH')
            measured=[_delivery_consumer_cycle(snapshot,c) for c in cycles]
            if not all(measured) or len({v[0] for v in measured})!=len(measured) or len({n for v in measured for n in v[2]})!=sum(len(v[2]) for v in measured):return unknown('OWNER_CONSUMER_CYCLE_UNVERIFIED')
            gpt=[(c,v) for c,v in zip(cycles,measured) if c['surface']=='GPT_CHAT'];free=[v for c,v in zip(cycles,measured) if c['surface']=='FREECODE']
            if not free or not any(a['session']==b['session'] and a['turn']==b['turn'] and x[1]==y[0] for a,x in gpt for b,y in gpt) or not any(len(v[2])>=2 for _,v in gpt):return unknown('OWNER_CONSUMER_CONTINUATION_INCOMPLETE')
            proof={'cycles_sha256':digest(cycles),'gpt_cycles':len(gpt),'freecode_cycles':len(free)}
        elif kind=='cross-chat':
            from cu40_next_current import host_projection
            if set(p)!={'checkpoint','checkpoint_projection','source_session','resumed_cycle'} or not _delivery_checkpoint(snapshot,p['checkpoint']) or not _delivery_pending_preserved(p['checkpoint'],snapshot):return unknown('OWNER_CROSS_CHAT_CHECKPOINT_UNVERIFIED')
            projection=p['checkpoint_projection'];locator=projection.get('host_state',{})
            if locator.get('namespace')!=active_binding.get('namespace') or locator.get('writer_epoch')!=active_binding.get('writer_epoch') or locator.get('snapshot_sha256')!=digest(p['checkpoint']) or host_projection(p['checkpoint'],locator)!=projection:return unknown('OWNER_CROSS_CHAT_CURRENT_READBACK_MISMATCH')
            c=p['resumed_cycle'];children=delivery_children(snapshot,producer)
            if children and (c.get('packet',{}).get('action') not in children or c.get('next_packet',{}).get('action') not in children):return unknown('OWNER_CROSS_CHAT_CHILD_ORIGINAL_MISMATCH')
            v=_delivery_consumer_cycle(snapshot,c)
            if not v or c['surface']!='GPT_CHAT' or not p['source_session'] or p['source_session']==c['session'] or c['packet']['snapshot_revision']<=p['checkpoint']['revision']:return unknown('OWNER_CROSS_CHAT_NEXT_TOOL_UNVERIFIED')
            proof={'checkpoint_sha256':digest(p['checkpoint']),'projection_sha256':digest(projection),'next_cycle_sha256':digest(c)}
        elif kind=='correction':
            from cu40_next_comparison import compare_original_trials,trial
            if set(p)!={'before','after','correction_action'}:return unknown('OWNER_CORRECTION_ORIGINALS_MISSING')
            children=delivery_children(snapshot,producer)
            if children and p['correction_action'] not in children:return unknown('OWNER_CORRECTION_CHILD_ORIGINAL_MISMATCH')
            w=_delivery_work(snapshot,p['correction_action']) if p['correction_action'] is not None else None
            if p['correction_action'] is not None and (w is None or w[3]['kind'] not in ('IMPLEMENTATION_TOOL','DEBUG_TOOL') or 'T23' not in w[0].get('requirements',[]) or w[2].get('revision')!=installed_revision):return unknown('OWNER_CORRECTION_EFFECT_UNVERIFIED')
            def comparison(v):
                if set(v)!={'inventory','originals'}:raise ValueError('comparison')
                def raw(row,_):return v['originals'][row['run_identity']].encode('utf-8')
                result=compare_original_trials(snapshot,inventory_reader=lambda _:deepcopy(v['inventory']),original_reader=raw,inventory_authorizer=lambda *_:original_authorizer(deepcopy(record),deepcopy(snapshot)))
                conditions={(r['pair_id'],r['engine']):trial(json.loads(raw(r,None)))['condition'] for r in v['inventory']}
                return result,conditions,{r['run_identity'] for r in v['inventory']}
            before,bc,bi=comparison(p['before'])
            prior=[o.get('progress',{}).get('comparison',{}).get('comparison_sha256') for n,o in snapshot['observations'].items() if n in pa['depends_on'] and n in snapshot['turn']['completed_actions'] and o.get('kind')=='OBSERVED' and o.get('id')==snapshot['intents'].get(n,{}).get('id') and (owner_product_pair_role(snapshot,n) or ('','',''))[0]=='comparison' and (owner_product_pair_role(snapshot,n) or ('','',''))[2]=='independent-confirmation']
            if digest(before) not in prior or before['missing_originals']:return unknown('OWNER_CORRECTION_COMPARISON_UNVERIFIED')
            if w is None:
                if p['after'] is not None or not before['minimum_candidate'] or not all(before['targets'].values()):return unknown('OWNER_CORRECTION_EFFECT_REQUIRED')
                proof={'before_sha256':digest(before),'disposition':'MEASURED_TARGETS_ALREADY_MET_NO_EFFECT'}
            else:
                after,ac,ai=comparison(p['after'])
                if bc!=ac or bi&ai or after['missing_originals'] or not after['minimum_candidate'] or after['complete_equal_pairs']<3:return unknown('OWNER_CORRECTION_COMPARISON_UNVERIFIED')
                metrics=('elapsed_seconds','master_interventions');b=before['median_reduction'];a=after['median_reduction']
                if before['minimum_candidate'] and (any(b[k] is None or a[k] is None or a[k]<b[k] for k in metrics) or not any(a[k]>b[k] for k in metrics)):return unknown('OWNER_CORRECTION_IMPROVEMENT_UNVERIFIED')
                proof={'before_sha256':digest(before),'after_sha256':digest(after),'correction_receipt':w[3]['receipt_id']}
        elif kind=='canary':
            from cu40_next_current import audit_legacy_handoff
            from cu40_next_parallel import validate_receipt
            from scripts.github_project_chat_turn_gate import plan_goal_actions,pending_binding
            if set(p)!={'transfer','drained_snapshot','legacy_handoff','legacy_checkpoint','legacy_tool'}:return unknown('OWNER_CANARY_ORIGINALS_MISSING')
            event=_delivery_transfer(snapshot,p['transfer'],active_binding=active_binding,canary=True);drained=p['drained_snapshot'];h=p['legacy_handoff']
            checkpoint=p['legacy_checkpoint'];tool=p['legacy_tool']
            goal=deepcopy(drained['goal'])
            for k,v in drained.get('acceptance_evidence',{}).items():goal['requirements'][k].update(status='VERIFIED',evidence=v['evidence'],revision=v['revision'])
            if (not event or not _delivery_checkpoint(drained,p['transfer']['target_snapshot']) or drained.get('phase')!='MASTER_PAUSED' or drained['turn']['pending_actions']
                    or not _delivery_pending_preserved(p['transfer']['target_snapshot'],drained) or checkpoint!={'goal':goal,'turn':drained['turn']}
                    or h.get('owner_current')!=snapshot['owner_current'] or h.get('goal_identity')!=snapshot['goal_identity']
                    or h.get('source_revision')!=drained['revision'] or h.get('source_sha256')!=digest(drained) or h.get('pending_sha256')!=digest({}) or h.get('destination_checkpoint_sha256')!=digest(checkpoint)
                    or h.get('legacy_checkpoint_readback_verified') is not True or h.get('dispatch_authorized') is not False or h.get('new_writer_activated') is not False):return unknown('OWNER_CANARY_ROLLBACK_UNVERIFIED')
            audit=audit_legacy_handoff(goal,checkpoint['turn'],snapshot['owner_current'])
            plan=plan_goal_actions(checkpoint['turn'],goal)
            if audit['goal_identity']!=snapshot['goal_identity'] or set(tool)!={'action','intent','receipt'} or tool['action'] not in plan['ready_actions']:return unknown('OWNER_CANARY_LEGACY_NEXT_ACTION_UNVERIFIED')
            a=goal['actions'][tool['action']];i=tool['intent'];r=validate_receipt(tool['receipt'],a,i,isolated=False)
            if (not r or i.get('payload_digest')!=digest(a) or i.get('binding')!=pending_binding(goal,tool['action'],i.get('id'))
                    or i.get('binding',{}).get('goal_identity')!=snapshot['goal_identity']):return unknown('OWNER_CANARY_LEGACY_TOOL_UNVERIFIED')
            proof={'transfer_sha256':digest(event),'handoff_sha256':digest(h),'legacy_receipt':r['receipt_id']}
        else: # cutover: readback only, never use this to authorize a switch
            if set(p)!={'transfer','adoption_action','new_entry_cycle','runtime_snapshot'}:return unknown('OWNER_CUTOVER_ORIGINALS_MISSING')
            event=_delivery_transfer(snapshot,p['transfer'],active_binding=active_binding);ad=p['adoption_action'];a=snapshot['goal']['actions'].get(ad,{});i=snapshot['intents'].get(ad,{});o=snapshot['observations'].get(ad,{})
            decision=o.get('progress',{}).get('master_adoption',{});role_ad=owner_product_pair_role(snapshot,ad)
            v=_delivery_consumer_cycle(p['runtime_snapshot'],p['new_entry_cycle'])
            cutover_scope={n:digest(a) for n,a in snapshot['goal']['actions'].items() if (owner_product_pair_role(snapshot,n) or ('',))[0]=='cutover'}
            canary=[snapshot['observations'].get(n,{}) for n in pa['depends_on'] if (owner_product_pair_role(snapshot,n) or ('',))[0]=='canary' and n in snapshot['turn']['completed_actions']]
            if (not event or not role_ad or role_ad[0]!='adoption' or role_ad[2]!='independent-confirmation' or ad not in pa['depends_on']
                    or ad not in snapshot['turn']['completed_actions'] or i.get('state')!='OBSERVED' or o.get('id')!=i.get('id') or i.get('payload_digest')!=digest(a)
                    or decision.get('master_approval_verified') is not True or decision.get('candidate_sha')!=installed_revision
                    or len(cutover_scope)!=2 or decision.get('cutover_scope')!=cutover_scope or decision.get('mapping_digest')!=snapshot['mapping_digest']
                    or not any(c.get('kind')=='OBSERVED' and c.get('progress',{}).get('owner_delivery',{}).get('source_revision')==installed_revision for c in canary)
                    or not _delivery_checkpoint(snapshot,p['runtime_snapshot']) or p['runtime_snapshot'].get('phase')!='ACTIVE'
                    or not _delivery_pending_preserved(p['transfer']['target_snapshot'],p['runtime_snapshot']) or not v):return unknown('OWNER_CUTOVER_READBACK_UNVERIFIED')
            proof={'transfer_sha256':digest(event),'decision_sha256':decision['decision_sha256'],'runtime_sha256':digest(p['runtime_snapshot']),'new_entry_sha256':digest(p['new_entry_cycle'])}
        measured={**expected,'original_sha256':digest(record),'semantic_sha256':digest(proof),'formal_acceptance':False}
        if role[2]=='independent-confirmation':
            prior=snapshot['observations'].get(producer,{})
            if pi.get('state')!='OBSERVED' or prior.get('kind')!='OBSERVED' or prior.get('id')!=pi['id'] or prior.get('progress',{}).get('owner_delivery')!=measured:return unknown('OWNER_DELIVERY_PRODUCER_ORIGINAL_MISMATCH')
        if original_authorizer(deepcopy(record),deepcopy(snapshot)) is not True:return unknown('OWNER_DELIVERY_AUTHORITY_CHANGED')
        return Observation('OBSERVED',record['evidence'],installed_revision,'OWNER_DELIVERY_ORIGINAL_READBACK_NOT_FORMAL_ACCEPTANCE',progress={'owner_delivery':measured,'evaluated_snapshot_sha256':digest(snapshot),'operation_id':intent['id']})
    except (Conflict,ValueError,TypeError,KeyError,AttributeError,OSError,RuntimeError,StopIteration):
        return unknown('OWNER_DELIVERY_ORIGINAL_UNAVAILABLE')


def canonical_devlog_original_reader(locator_reader):
    """Bind the existing TGserver CHAT producer and exact retained originals.

    The admitted owner supplies only the locator of the original operation,
    not an event, Gateway verdict or acceptance flag. This reader performs
    no POST, new event, search, Host execution, credential or registry change.
    The existing T22 evaluator independently correlates the ZERO archive.
    """
    if not callable(locator_reader):raise ValueError('OWNER_ZERO_LOCATOR_READER_REQUIRED')
    def read(action,intent,snapshot):
        from copy import deepcopy
        from cu40_next_runtime import Conflict
        if (snapshot.get('owner_current')!='https://github.com/G-ACE-inc/server-core/issues/445'
                or intent.get('payload_digest')!=digest(action)
                or intent.get('binding',{}).get('goal_identity')!=snapshot.get('goal_identity')):
            raise Conflict('OWNER_ZERO_ORIGINAL_SCOPE_INVALID')
        locator=locator_reader(deepcopy(action),deepcopy(intent),deepcopy(snapshot))
        return read_canonical_devlog_original(locator,action,intent,snapshot)
    return read


def read_canonical_devlog_original(locator,action,intent,snapshot):
    """Resolve the exact existing [DEVLOG] comment, relay and Gateway readback.

    The comment projection follows the fixed producer's immutable event shape;
    the original event bytes must independently agree with ZERO in the existing
    zero_delivery_original_observation. No external code is executed on read.
    """
    import hashlib,json,zipfile,stat,time
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from cu40_next_runtime import Conflict
    from cu40_next_current import _unique_pairs
    from scripts.chat_cu_continuation import api_read
    from scripts.chat_host_observation_gh_restore import paginated_list,_download_artifact,restore,private_host_output
    tg='seigo-gace/TGserver';owner='https://github.com/G-ACE-inc/server-core/issues/445'
    required={'operation_id','goal_identity','payload_digest','source_action','source_operation_id',
        'source_action_digest','relay_issue','comment_id','relay_run_id','relay_artifact_id',
        'relay_archive_sha256','gateway_host','zero'}
    def invalid(code):raise Conflict(code)
    def positive(v):return type(v) is int and v>0
    def hex64(v):return isinstance(v,str) and re.fullmatch(r'[0-9a-f]{64}',v) is not None
    def parse(raw):
        def reject(_):raise ValueError('NONFINITE_DEVLOG_ORIGINAL')
        return json.loads(raw,object_pairs_hook=_unique_pairs,parse_constant=reject)
    if (not isinstance(locator,dict) or set(locator)!=required or snapshot.get('owner_current')!=owner
            or locator['operation_id']!=intent.get('id') or locator['goal_identity']!=snapshot.get('goal_identity')
            or locator['payload_digest']!=digest(action) or intent.get('payload_digest')!=digest(action)
            or any(not positive(locator[k]) for k in ('relay_issue','comment_id','relay_run_id','relay_artifact_id'))
            or not hex64(locator['relay_archive_sha256'])):
        invalid('OWNER_ZERO_LOCATOR_BINDING_INVALID')
    source=locator['source_action'];actions=snapshot['goal']['actions'];intents=snapshot['intents'];obs=snapshot['observations']
    if not isinstance(source,str):invalid('OWNER_ZERO_SOURCE_BINDING_INVALID')
    closure=set();todo=list(action.get('depends_on',[]))
    while todo:
        name=todo.pop()
        if name not in actions or name==intent.get('action'):invalid('OWNER_ZERO_SOURCE_BINDING_INVALID')
        if name in closure:continue
        closure.add(name);todo.extend(actions[name].get('depends_on',[]))
    si=intents.get(source,{});so=obs.get(source,{})
    if (source not in closure or source not in snapshot['turn'].get('completed_actions',[])
            or source in {n for e in snapshot.get('mapping_history',[]) for n in e.get('retired',[])}
            or si.get('id')!=locator['source_operation_id'] or si.get('state')!='OBSERVED'
            or si.get('payload_digest')!=locator['source_action_digest'] or digest(actions[source])!=si.get('payload_digest')
            or si.get('binding',{}).get('goal_identity')!=snapshot['goal_identity'] or so.get('id')!=si.get('id')
            or so.get('kind')!='OBSERVED' or not SHA.fullmatch(str(so.get('revision')))):
        invalid('OWNER_ZERO_SOURCE_BINDING_INVALID')
    gateway=locator['gateway_host'];zero=locator['zero']
    if (not isinstance(gateway,dict) or set(gateway)!={'request_id','source_run_id','source_commit','private_run_id','artifact_id','stdout_sha256'}
            or not re.fullmatch(r'req_[a-f0-9]{24}',str(gateway['request_id']))
            or not SHA.fullmatch(str(gateway['source_commit'])) or not hex64(gateway['stdout_sha256'])
            or any(not positive(gateway[k]) for k in ('source_run_id','private_run_id','artifact_id'))
            or not isinstance(zero,dict) or set(zero)!={'zero_issue','zero_run_id','zero_artifact_id','zero_archive_sha256','source_revision','telegram_message_id'}
            or any(not positive(zero[k]) for k in ('zero_issue','zero_run_id','zero_artifact_id','telegram_message_id'))
            or not hex64(zero['zero_archive_sha256']) or not SHA.fullmatch(str(zero['source_revision']))):
        invalid('OWNER_ZERO_ORIGINAL_LOCATOR_INVALID')
    run=bounded_gh_runner(time.monotonic()+20)
    def api(path):return api_read(path,run=run)
    iid=locator['relay_issue'];cid=locator['comment_id'];rid=locator['relay_run_id']
    source_ref=f'https://github.com/{tg}/issues/{iid}#issuecomment-{cid}'
    comment=api(f'repos/{tg}/issues/comments/{cid}')
    issue=api(f'repos/{tg}/issues/{iid}')
    if (comment.get('id')!=cid or comment.get('html_url')!=source_ref or comment.get('issue_url')!=f'https://api.github.com/repos/{tg}/issues/{iid}'
            or comment.get('user',{}).get('login') not in ('seigo-gace','chatgpt-codex-connector[bot]')
            or issue.get('number')!=iid or 'pull_request' in issue or not isinstance(comment.get('body'),str)
            or not comment['body'].startswith('[DEVLOG]') or len(comment['body'].encode())>65536):
        invalid('OWNER_ZERO_DEVLOG_COMMENT_UNVERIFIED')
    raw=parse(comment['body'][len('[DEVLOG]'):].strip())
    common=('occurred_at','session_id','sequence','event_type','severity','summary','outcome')
    optional=('source_instance','task_issue','branch','commit_sha','pr_number','workflow_run_id','artifact_id','environment','policy')
    if (not isinstance(raw,dict) or set(raw)-set(common+optional+('kind','repo','stream','privacy','evidence'))
            or any(k not in raw for k in common) or raw.get('kind')!='gace-chat-devlog'
            or raw.get('repo')!=REPO or raw.get('stream')!='default' or raw.get('task_issue')!=owner
            or raw.get('privacy')!={'redacted':True,'contains_internal_reasoning':False}
            or raw.get('commit_sha')!=so['revision'] or not positive(raw.get('workflow_run_id'))
            or not isinstance(raw.get('evidence'),list) or so.get('evidence') not in raw['evidence']
            or not isinstance(raw['session_id'],str) or not raw['session_id'] or '\n' in raw['session_id']
            or not positive(raw['sequence'])):
        invalid('OWNER_ZERO_DEVLOG_SOURCE_MISMATCH')
    # This is an immutable readback of the existing producer input, not a
    # second producer. The exact canonical downstream event is checked again
    # by the existing ZERO route against digest(event).
    event={**{k:raw[k] for k in common},'schema':'gace.development.event.v1','source_surface':'chat',
        'project':{'repository':REPO,'stream':'default'},'log_domain':'development','privacy':{'redacted':True}}
    event.update({k:raw[k] for k in optional if k in raw})
    if raw['evidence']:event['evidence']=raw['evidence']
    event['event_id']=hashlib.sha256('\n'.join((event['schema'],'chat',REPO,'default',event['session_id'],str(event['sequence']))).encode()).hexdigest()
    relay_run=api(f'repos/{tg}/actions/runs/{rid}')
    rev=relay_run.get('head_sha')
    if (relay_run.get('id')!=rid or relay_run.get('repository',{}).get('full_name')!=tg
            or relay_run.get('event')!='issue_comment' or relay_run.get('status')!='completed' or relay_run.get('conclusion')!='success'
            or relay_run.get('actor',{}).get('login')!=comment['user']['login'] or not SHA.fullmatch(str(rev))
            or str(relay_run.get('path','')).split('@',1)[0]!='.github/workflows/tgserver-zero-devlog-relay.yml'):
        invalid('OWNER_ZERO_RELAY_RUN_UNVERIFIED')
    # Exact approved producer version from the supervisor. Do not silently
    # substitute the encrypted Host-output relay or a moving main revision.
    for path,blob in (('.github/workflows/tgserver-zero-devlog-relay.yml','d7a7797ef92d3e40f9625455166c1f440960443f'),
                      ('scripts/tgserver-zero-devlog-relay.js','27089ac1fd2fecf308390412fdc3ed1360f7d1e3')):
        meta=api(f'repos/{tg}/contents/{path}?ref={rev}')
        if meta.get('path')!=path or meta.get('type')!='file' or meta.get('sha')!=blob:invalid('OWNER_ZERO_RELAY_SOURCE_UNVERIFIED')
    artifact_name=f'tgserver-chat-devlog-{rid}'
    rows=paginated_list(f'repos/{tg}/actions/runs/{rid}/artifacts?per_page=100','artifacts',api)
    matches=[a for a in rows if a.get('id')==locator['relay_artifact_id'] and a.get('name')==artifact_name and a.get('expired') is False]
    if len(matches)!=1:invalid('OWNER_ZERO_RELAY_ARTIFACT_UNAVAILABLE')
    art=matches[0]
    if (art.get('digest')!='sha256:'+locator['relay_archive_sha256'] or art.get('workflow_run',{}).get('id')!=rid
            or art.get('workflow_run',{}).get('head_sha')!=rev or not positive(art.get('size_in_bytes')) or art['size_in_bytes']>1048576):
        invalid('OWNER_ZERO_RELAY_ARTIFACT_UNVERIFIED')
    with TemporaryDirectory(prefix='cu445-devlog-original-') as tmp:
        path=Path(tmp)/'relay.zip';_download_artifact(tg,art['id'],path,1048576,run)
        if path.stat().st_size!=art['size_in_bytes'] or hashlib.sha256(path.read_bytes()).hexdigest()!=locator['relay_archive_sha256']:
            invalid('OWNER_ZERO_RELAY_ARCHIVE_MISMATCH')
        with zipfile.ZipFile(path) as z:
            name='chat-development-event-meta.json'
            if z.namelist()!=[name] or not 0<z.getinfo(name).file_size<=65536 or stat.S_ISLNK(z.getinfo(name).external_attr>>16):
                invalid('OWNER_ZERO_RELAY_ARCHIVE_INVALID')
            relay=parse(z.read(name))
    gr=relay.get('gateway_receipt',{}) if isinstance(relay,dict) else {}
    if (relay.get('event_id')!=event['event_id'] or gr.get('event_id')!=event['event_id']
            or not isinstance(gr.get('gateway_event_id'),str) or not gr['gateway_event_id']):
        invalid('OWNER_ZERO_RELAY_EVENT_MISMATCH')
    run_url=f'https://github.com/{tg}/actions/runs/{rid}'
    # GitHub issue comments use an array response, unlike Actions lists.
    # Adapt the issue's own count to the existing complete-list verifier;
    # re-read the issue after pagination to reject a changing collection.
    count=issue.get('comments')
    def comment_page(path):
        return {'total_count':count,'comments':api(path)}
    try:
        comments=paginated_list(f'repos/{tg}/issues/{iid}/comments?per_page=100','comments',comment_page)
    except ValueError:
        invalid('OWNER_ZERO_RELAY_RECEIPT_UNVERIFIED')
    latest=api(f'repos/{tg}/issues/{iid}')
    if (latest.get('number')!=iid or latest.get('comments')!=count
            or latest.get('updated_at')!=issue.get('updated_at') or 'pull_request' in latest):
        invalid('OWNER_ZERO_RELAY_RECEIPT_UNVERIFIED')
    exact={f'- event_id: {event["event_id"]}',f'- gateway_event_id: {gr["gateway_event_id"]}',
           f'- artifact: {artifact_name}',f'- workflow run: {run_url}'}
    if len([c for c in comments
            if c.get('user',{}).get('login')=='github-actions[bot]' and exact<=set(c.get('body','').splitlines())])!=1:
        invalid('OWNER_ZERO_RELAY_RECEIPT_UNVERIFIED')
    # Gateway readback is the separately retained actual Host original.
    # Reuse the deployed common receipt/private output path; no Host send.
    host=restore(REPO,gateway['source_run_id'],gateway['request_id'],run=run)
    streams=host.get('stream_metadata') or {}
    if (host.get('repository')!=REPO or host.get('run_id')!=gateway['source_run_id'] or host.get('request_id')!=gateway['request_id']
            or host.get('source_sha')!=gateway['source_commit'] or host.get('result_verified') is not True
            or host.get('exit_code')!=0 or host.get('command_id')!='host.command'
            or streams.get('stdout',{}).get('sha256')!=gateway['stdout_sha256']
            or not positive(streams['stdout'].get('bytes')) or streams['stdout']['bytes']>1048576):
        invalid('OWNER_ZERO_GATEWAY_HOST_ORIGINAL_UNVERIFIED')
    with private_host_output(gateway['private_run_id'],gateway['request_id'],streams,run=run) as (path,proof):
        if (proof.get('artifact_id')!=gateway['artifact_id'] or proof.get('run_id')!=gateway['private_run_id']
                or proof.get('repository')!=tg or proof.get('request_id')!=gateway['request_id']
                or proof.get('output_complete') is not True or proof.get('streams')!=streams):
            invalid('OWNER_ZERO_GATEWAY_PRIVATE_ORIGINAL_UNVERIFIED')
        with zipfile.ZipFile(path) as z:
            if z.getinfo('stdout.txt').file_size!=streams['stdout']['bytes']:invalid('OWNER_ZERO_GATEWAY_SIZE_MISMATCH')
            gateway_raw=z.read('stdout.txt')
    if hashlib.sha256(gateway_raw).hexdigest()!=gateway['stdout_sha256']:invalid('OWNER_ZERO_GATEWAY_DIGEST_MISMATCH')
    gw=parse(gateway_raw)
    if (not isinstance(gw,dict) or gw.get('event_id')!=event['event_id']
            or gw.get('expected_gateway_event_id')!=gr['gateway_event_id'] or gw.get('mutation_performed') is not False):
        invalid('OWNER_ZERO_GATEWAY_EVENT_MISMATCH')
    return {k:locator[k] for k in ('operation_id','goal_identity','payload_digest','source_action','source_operation_id','source_action_digest')}|dict(
        source_ref=source_ref,event=event,relay=relay,gateway=gw,zero=zero)


def zero_delivery_original_observation(snapshot,action,intent,candidate,*,installed_revision,
                                       original_reader,zero_route,source_api):
    """Read the exact T22 delivery originals; never emit/replay an event.

    The trusted reader supplies the retained source event, relay metadata,
    Gateway readback and original artifact locator, not an acceptance flag.
    The source operation must belong to this producer's dependency closure.
    Read the actual GitHub commit/CI and existing ZERO archive independently.
    """
    from copy import deepcopy
    name=intent.get('action','');role=owner_product_pair_role(snapshot,name)
    def unknown(detail):return Observation('UNKNOWN',detail=detail)
    if (role is None or role[0]!='zero' or candidate!={}
            or intent.get('owner_zero_readback_only') is not True
            or intent.get('owner_zero_source_revision')!=installed_revision
            or not SHA.fullmatch(str(installed_revision))
            or snapshot['goal']['actions'].get(name)!=action or snapshot['intents'].get(name)!=intent
            or snapshot['turn']['pending_actions'].get(name)!=intent.get('id')
            or intent.get('binding',{}).get('goal_identity')!=snapshot['goal_identity']
            or intent.get('payload_digest')!=digest(action)
            or not callable(original_reader) or not callable(source_api)
            or zero_route is None or zero_route.effect!='observe' or not callable(zero_route.recover)):
        return unknown('OWNER_ZERO_OPERATION_BINDING_INVALID')
    producer=action['depends_on'][0] if role[2]=='independent-confirmation' else name
    pa=snapshot['goal']['actions'][producer];pi=snapshot['intents'].get(producer,{})
    if (pi.get('owner_zero_readback_only') is not True or pi.get('payload_digest')!=digest(pa)
            or pi.get('binding',{}).get('goal_identity')!=snapshot['goal_identity']
            or pi.get('owner_zero_source_revision')!=installed_revision):
        return unknown('OWNER_ZERO_PRODUCER_BINDING_INVALID')
    try:
        record=original_reader(deepcopy(pa),deepcopy(pi),deepcopy(snapshot))
        if (not isinstance(record,dict) or set(record)!={'operation_id','goal_identity','payload_digest',
                'source_action','source_operation_id','source_action_digest','source_ref',
                'event','relay','gateway','zero'}
                or record['operation_id']!=pi['id'] or record['goal_identity']!=snapshot['goal_identity']
                or record['payload_digest']!=pi['payload_digest']):
            return unknown('OWNER_ZERO_CANONICAL_ORIGINAL_UNAVAILABLE')
        # Only the real mission preceding this T22 pair, not an unrelated
        # positive historical event or one of the original unresolved IDs.
        closure=set();todo=list(pa.get('depends_on',[]));actions=snapshot['goal']['actions']
        while todo:
            dep=todo.pop()
            if dep==producer or dep not in actions:return unknown('OWNER_ZERO_SOURCE_DEPENDENCY_INVALID')
            if dep in closure:continue
            closure.add(dep);todo.extend(actions[dep].get('depends_on',[]))
        source=record['source_action'];sa=actions.get(source,{});si=snapshot['intents'].get(source,{})
        so=snapshot['observations'].get(source,{})
        retired={n for entry in snapshot.get('mapping_history',[]) for n in entry.get('retired',[])}
        if (source not in closure or source in retired or not set(sa.get('requirements',[]))&{'T17','T19','T21'}
                or source not in snapshot['turn'].get('completed_actions',[])
                or si.get('state')!='OBSERVED' or si.get('binding',{}).get('goal_identity')!=snapshot['goal_identity']
                or si.get('id')!=record['source_operation_id'] or so.get('id')!=si.get('id')
                or si.get('payload_digest')!=digest(sa) or record['source_action_digest']!=si['payload_digest']
                or so.get('kind')!='OBSERVED' or not so.get('evidence')):
            return unknown('OWNER_ZERO_SOURCE_OPERATION_UNVERIFIED')
        e=record['event'];relay=record['relay'];gw=record['gateway'];z=record['zero']
        if (not isinstance(e,dict) or e.get('schema')!='gace.development.event.v1'
                or e.get('project')!={'repository':REPO,'stream':'default'}
                or e.get('source_surface')!='chat' or e.get('task_issue')!=snapshot['owner_current']
                or not re.fullmatch(r'[a-f0-9]{64}',str(e.get('event_id')))
                or not SHA.fullmatch(str(e.get('commit_sha'))) or e['commit_sha']!=so.get('revision')
                or type(e.get('workflow_run_id')) is not int or e['workflow_run_id']<=0
                or not isinstance(e.get('evidence'),list) or so['evidence'] not in e['evidence']
                or not isinstance(e.get('session_id'),str) or not e['session_id']
                or not isinstance(record['source_ref'],str) or not record['source_ref'].startswith('https://github.com/')):
            return unknown('OWNER_ZERO_SOURCE_EVENT_MISMATCH')
        run_url=f"https://github.com/{REPO}/actions/runs/{e['workflow_run_id']}"
        if run_url not in e['evidence']:return unknown('OWNER_ZERO_SOURCE_CI_LOCATOR_MISSING')
        commit=source_api(f"repos/{REPO}/commits/{e['commit_sha']}")
        run=source_api(f"repos/{REPO}/actions/runs/{e['workflow_run_id']}")
        if (commit.get('sha')!=e['commit_sha'] or run.get('id')!=e['workflow_run_id']
                or run.get('head_sha')!=e['commit_sha'] or run.get('repository',{}).get('full_name')!=REPO
                or run.get('status')!='completed' or run.get('conclusion')!='success'):
            return unknown('OWNER_ZERO_SOURCE_CI_UNVERIFIED')
        receipt=relay.get('gateway_receipt',{})
        if (relay.get('schema')!='gace-chat-devlog-relay-meta/v1' or relay.get('repository')!=REPO
                or relay.get('stream')!='default' or any(relay.get(k)!=e.get(k) for k in
                    ('event_id','event_type','outcome','sequence','session_id'))
                or receipt.get('event_id')!=e['event_id'] or receipt.get('source_id')!='gace-devlog-relay'
                or not receipt.get('gateway_event_id')):
            return unknown('OWNER_ZERO_RELAY_ORIGINAL_MISMATCH')
        readback=gw.get('readback',{})
        events=readback.get('events',[])
        if (gw.get('mutation_performed') is not False or gw.get('api_read_exit')!=0
                or gw.get('source_id')!='gace-devlog-relay' or gw.get('event_id')!=e['event_id']
                or readback.get('http_status')!=200 or not isinstance(events,list) or len(events)!=1):
            return unknown('OWNER_ZERO_GATEWAY_READBACK_UNVERIFIED')
        ge=events[0];deliveries=ge.get('deliveries',[])
        if (ge.get('id')!=receipt['gateway_event_id'] or gw.get('expected_gateway_event_id')!=ge.get('id')
                or ge.get('provider_event_id')!=e['event_id'] or ge.get('source_id')!='gace-devlog-relay'
                or ge.get('event_type')!=e['schema'] or ge.get('status')!='received'
                or not isinstance(deliveries,list) or len(deliveries)!=receipt.get('deliveries')):
            return unknown('OWNER_ZERO_GATEWAY_EVENT_MISMATCH')
        delivered=[d for d in deliveries if d.get('destination_id')=='tgserver-development-events'
                   and d.get('status')=='delivered' and d.get('last_status_code')==200
                   and d.get('delivered_at') and d.get('outbox',{}).get('status')=='published']
        if len(delivered)!=1:return unknown('OWNER_ZERO_DELIVERY_NOT_VERIFIED')
        if (not isinstance(z,dict) or set(z)!={'zero_issue','zero_run_id','zero_artifact_id',
                'zero_archive_sha256','source_revision','telegram_message_id'}
                or not re.fullmatch(r'[a-f0-9]{64}',str(z['zero_archive_sha256']))
                or not SHA.fullmatch(str(z['source_revision']))):
            return unknown('OWNER_ZERO_ARTIFACT_LOCATOR_INVALID')
        event={k:e[k] for k in ('event_id','commit_sha','workflow_run_id','session_id','task_issue')}
        event.update(event_sha256=digest(e),telegram_message_id=z['telegram_message_id'])
        query={k:v for k,v in z.items() if k!='telegram_message_id'}
        query.update(owner_current=snapshot['owner_current'],zero_event=event)
        observed=zero_route.recover(query,deepcopy(intent))
        progress=observed.progress or {}
        if (observed.kind!='OBSERVED' or not observed.evidence or observed.revision!=z['source_revision']
                or any(progress.get(k)!=event[k] for k in ('event_id','event_sha256','workflow_run_id','telegram_message_id'))
                or progress.get('source_revision')!=e['commit_sha']
                or progress.get('archive_sha256')!=z['zero_archive_sha256']):
            return unknown('OWNER_ZERO_INDEPENDENT_ARCHIVE_UNVERIFIED')
        measured={'producer_operation_id':pi['id'],'source_operation_id':si['id'],
                  'source_action_digest':si['payload_digest'],'source_ref':record['source_ref'],
                  'original_sha256':digest(record),'event_id':e['event_id'],'event_sha256':digest(e),
                  'gateway_event_id':ge['id'],'delivery_id':delivered[0]['id'],
                  'source_revision':e['commit_sha'],'workflow_run_id':e['workflow_run_id'],
                  'zero_run_id':z['zero_run_id'],'zero_artifact_id':z['zero_artifact_id'],
                  'zero_archive_sha256':z['zero_archive_sha256'],'telegram_message_id':z['telegram_message_id'],
                  'evaluation_source_revision':installed_revision,'canonical_source_delivery_verified':True,
                  'formal_acceptance':False}
        if role[2]=='independent-confirmation':
            prior=snapshot['observations'].get(producer,{})
            if (pi.get('state')!='OBSERVED' or prior.get('kind')!='OBSERVED' or prior.get('id')!=pi['id']
                    or prior.get('progress',{}).get('zero_delivery')!=measured):
                return unknown('OWNER_ZERO_PRODUCER_ORIGINAL_MISMATCH')
        return Observation('OBSERVED',observed.evidence,installed_revision,'OWNER_ZERO_CANONICAL_DELIVERY_READBACK',
                           progress={'zero_delivery':measured,'zero_role':role[2],'operation_id':intent['id'],
                                     'evaluated_snapshot_sha256':digest(snapshot)})
    except (ValueError,KeyError,TypeError,AttributeError,OSError,RuntimeError):
        return unknown('OWNER_ZERO_ORIGINAL_READBACK_UNAVAILABLE')


def _claimed_owner_product_pair(name):
    # Recognition is deliberately broader than permission: malformed
    # descendants of a reserved product role must not fall through to the
    # general owner binding path.
    return any(name==root or name.startswith(root+'-')
               for _,p,q,_,_,_ in OWNER_PRODUCT_PAIRS for root in (p,q))


def bound_runner_pair(snapshot,producer_name,successor_name):
    """Verify the original pair through its one approved Host binding replan.

    The immutable history must actually record the predecessor replacement
    and exact dependency rebind. A matching request ID or a suffix alone does
    not establish the original T10/T11 role.
    """
    actions=snapshot['goal']['actions'];history=snapshot.get('mapping_history',[])
    retired={n for e in history for n in e.get('retired',[])}
    producer=actions.get(producer_name,{});successor=actions.get(successor_name,{})
    if (producer_name in retired or successor_name in retired
            or producer.get('verification_route')!='prepared_host_receipt'
            or not isinstance(producer.get('host_request'),dict)
            or successor.get('depends_on')!=[producer_name]):return False
    from copy import deepcopy
    for index,event in enumerate(history):
        added=event.get('added',[]);removed=event.get('retired',[])
        if added!=[producer_name] or len(removed)!=1:continue
        original=removed[0];record=event.get('dependency_rebindings',{}).get(successor_name)
        if (not isinstance(record,dict) or set(record)!={'before','after'}
                or record['after']!=successor or original not in actions
                or not re.fullmatch(re.escape(original)+r'-host-[a-f0-9]{12}',producer_name)):return False
        prior=deepcopy(snapshot);prior['mapping_history']=history[:index]
        prior['goal']['actions'][successor_name]=deepcopy(record['before'])
        x=owner_product_pair_role(prior,original);y=owner_product_pair_role(prior,successor_name)
        if (x is None or x[0]!='runner' or x[2]!='execution'
                or y!=('runner',x[1],'independent-confirmation')):return False
        # Only the expected binding-specific fields may differ.
        old=actions[original]
        changed={k for k in set(old)|set(producer) if old.get(k)!=producer.get(k)}
        if changed-{'source_revision','verification_route','host_request','owner_host_source_ref'}:return False
        return True
    return False


# Owner operation evidence, not a new dispatch route or a formal verdict.
# Each supported kind has fixed required facts and checks actual original
# stdout. The installed owner must separately authorize the exact readback
# command and criterion; a successful receipt alone is never sufficient.
OWNER_READBACK_ROUTES=frozenset(('owner_execution_readback','owner_deploy_readback','owner_placement_readback'))
_OWNER_KINDS={
    'owner_execution_readback':frozenset(('dev_job','runtime_checkpoint')),
    'owner_deploy_readback':frozenset(('service_deploy',)),
    'owner_placement_readback':frozenset(('dev_job_admission','candidate_placement'))}
_OWNER_FACTS={
    'dev_job':('request_id','session','repository','project_item','base_sha','candidate_binding_sha256','workspace_head','stdout_sha256','changed'),
    'runtime_checkpoint':('owner_current','goal_identity','snapshot_revision','phase','pending_sha256','snapshot_sha256','protected_store_readback_verified'),
    'service_deploy':('request_id','repository','service','source_sha','compose_digest','compose_override_digests','container_id','created_image','http_health'),
    'dev_job_admission':('owner_current','project_item','mutation_owner','change_unit','repository','root','branch','expected_sha','session','candidate_binding_sha256','owner_revision','policy_sha256'),
    'candidate_placement':('owner_current','project_item_id','mutation_owner','change_unit','branch','head','placement_realpath','canonical_parent_realpath')}


def owner_readback_spec(action):
    """No caller-selected check names, arbitrary output paths, or PASS flags."""
    spec=action.get('owner_readback'); route=action.get('verification_route')
    if not isinstance(spec,dict) or set(spec)!={'kind','facts'} or spec['kind'] not in _OWNER_KINDS.get(route,()):return None
    kind=spec['kind'];facts=spec['facts']
    if not isinstance(facts,dict) or set(facts)!=set(_OWNER_FACTS[kind]):return None
    for k,v in facts.items():
        if k in ('snapshot_revision',):
            if type(v) is not int or v<0:return None
        elif k=='protected_store_readback_verified':
            if v is not True:return None
        elif k in ('changed','compose_override_digests'):
            if not isinstance(v,list) or len(v)>128 or any(not isinstance(x,str) or not x for x in v):return None
            if k=='compose_override_digests' and any(not re.fullmatch(r'[a-f0-9]{64}',x) for x in v):return None
        elif k in ('request_id','session'):
            if not isinstance(v,str) or not re.fullmatch(r'req_[a-f0-9]{24}',v):return None
        elif k in ('base_sha','workspace_head','source_sha','expected_sha','head','owner_revision'):
            if not isinstance(v,str) or not SHA.fullmatch(v):return None
        elif k.endswith('_sha256') or k in ('goal_identity','compose_digest'):
            if not isinstance(v,str) or not re.fullmatch(r'[a-f0-9]{64}',v):return None
        elif not isinstance(v,str) or not v.strip() or len(v)>1024:return None
    if facts.get('owner_current',action.get('owner_current'))!=action.get('owner_current'):return None
    if facts.get('repository',REPO)!=REPO:return None
    if kind=='runtime_checkpoint' and facts['phase'] not in ('ACTIVE','MASTER_PAUSED','VERIFIED_COMPLETE'):return None
    # The adopted service deploy writer returns Docker's actual Created|Image
    # identity, not Image alone; Compose can return a 12-64 digit container ID.
    if kind=='service_deploy' and (not re.fullmatch(r'[a-f0-9]{12,64}',facts['container_id'])
            or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]\d{2}:\d{2})\|sha256:[a-f0-9]{64}',facts['created_image'])):return None
    return spec


def owner_original_output(action,archive,proof):
    """Read semantic facts only from the adopted, correlated original ZIP.

    Successful comparison is operation evidence, not admission, completion or
    independent acceptance of any downstream requirement. Nothing in the output
    can authorize a write. The separate installed owner controls applicability.
    """
    import json,zipfile
    from hashlib import sha256
    spec=owner_readback_spec(action)
    if spec is None:return None
    def unique(rows):
        out={}
        for k,v in rows:
            if k in out:raise ValueError('DUPLICATE_OWNER_OUTPUT_KEY')
            out[k]=v
        return out
    try:
        meta=proof['streams']['stdout'];stderr=proof['streams']['stderr']
        if type(meta['bytes']) is not int or not 0<meta['bytes']<=256*1024 or stderr['bytes']!=0:return None
        with zipfile.ZipFile(archive) as z:
            if z.getinfo('stdout.txt').file_size!=meta['bytes']:return None
            raw=z.read('stdout.txt')
        if sha256(raw).hexdigest()!=meta['sha256'] or len(raw.decode('utf-8'))!=meta['chars']:return None
        def reject(_):raise ValueError('NONFINITE_OWNER_OUTPUT')
        out=json.loads(raw,object_pairs_hook=unique,parse_constant=reject)
        if not isinstance(out,dict):return None
        result=owner_original_record(action,out)
        return {**result,'stdout_sha256':meta['sha256']} if result is not None else None
    except (OSError,ValueError,KeyError,TypeError,RuntimeError,zipfile.BadZipFile):return None



def owner_original_record(action,out):
    """Shared semantic criteria for an authenticated archive or owner-local ledger.

    This validates facts only; the caller must independently establish the
    original's provenance and authority. No candidate chooses a ledger path.
    """
    from hashlib import sha256
    spec=owner_readback_spec(action)
    if spec is None or not isinstance(out,dict):return None
    try:
        kind=spec['kind']; facts=spec['facts']
        if kind=='dev_job':
            if (type(out.get('job_exit')) is not int or out['job_exit']!=0 or
                    any(out.get(k) is not False for k in ('timed_out','output_limit_exceeded','workspace_budget_exceeded','stdout_truncated','stderr_truncated')) or
                    not isinstance(out.get('stdout'),str)):return None
            actual={**out,'stdout_sha256':sha256(out['stdout'].encode()).hexdigest()}
        elif kind=='service_deploy':
            after=out.get('after')
            if out.get('state')!='SERVICE_DEPLOY_PASS' or not isinstance(after,dict) or after.get('container_id')!=out.get('container_id'):return None
            actual={**out,'created_image':after.get('created_image')}
        elif kind=='runtime_checkpoint':
            projection=out.get('projection')
            if not isinstance(projection,dict) or projection.get('schema')!='cu40-next.current-checkpoint.v2':return None
            from cu40_next_current import validate_projection
            validate_projection(projection)
            if out.get('revision')!=projection['revision'] or out.get('snapshot_sha256')!=projection['snapshot_sha256']:return None
            actual={**projection,'snapshot_revision':projection['revision'],'protected_store_readback_verified':out.get('protected_store_readback_verified')}
        elif kind=='dev_job_admission':
            if out.get('state')!='REGISTERED_DEV_JOB_READBACK' or out.get('dispatch_authorized') is not False or out.get('protected_writer_admitted') is not False:return None
            actual=out
        else:
            # Existing Current/placement reader explicitly distinguishes
            # placement from admission. Never promote it to dev.job admission.
            if out.get('state')!='CURRENT_AND_ISOLATED_PLACEMENT_VERIFIED' or out.get('candidate_source_verified') is not True or out.get('dispatch_authorized') is not False:return None
            actual=out.get('placement')
        if not isinstance(actual,dict) or any(k not in actual or type(actual[k]) is not type(v) or actual[k]!=v for k,v in facts.items()):return None
        return {'kind':kind,'facts_sha256':digest(facts),'formal_acceptance':False}
    except (ValueError,KeyError,TypeError,RuntimeError):return None


def owner_local_original_verifier(reader,authorize,*,fallback=None):
    """Read an explicitly mapped existing record, never dispatch a Host effect.

    The installed owner reader supplies the original record and actual source
    revision. The exact pending action is checked before and after reading.
    The candidate is deliberately empty: facts are in the persisted mapping.
    """
    if not callable(reader) or not callable(authorize):raise ValueError('OWNER_LOCAL_CAPABILITY_INVALID')
    def verify(action,intent,candidate):
        spec=owner_readback_spec(action)
        local=(spec is not None and spec['kind']!='candidate_placement'
            and action.get('effect')=='observe' and not action.get('host_request')
            and not intent.get('prepared_host')
            and action.get('runtime_route') in (None,action.get('verification_route')))
        if intent.get('payload_digest')!=digest(action):return Observation('UNKNOWN',detail='OWNER_LOCAL_ACTION_BINDING_MISMATCH')
        if authorize(action,intent) is not True:return Observation('UNKNOWN',detail='OWNER_READBACK_AUTHORITY_UNVERIFIED')
        if not local:
            if callable(fallback):return fallback(action,intent,candidate)
            return Observation('UNKNOWN',detail='OWNER_LOCAL_ORIGINAL_MAPPING_UNSUPPORTED')
        if candidate!={}:return Observation('UNKNOWN',detail='OWNER_LOCAL_CANDIDATE_MUST_BE_EMPTY')
        try:
            proof=reader(action,intent,authorize)
            if not isinstance(proof,dict) or set(proof)!={'record','source_revision'}:
                return Observation('UNKNOWN',detail='OWNER_LOCAL_ORIGINAL_UNAVAILABLE')
            revision=proof['source_revision']; record=proof['record']
            if not isinstance(revision,str) or not SHA.fullmatch(revision) or revision!=action.get('source_revision'):
                return Observation('UNKNOWN',detail='OWNER_LOCAL_SOURCE_REVISION_MISMATCH')
            kind=spec['kind']; revision_key={'dev_job':'base_sha','service_deploy':'source_sha','dev_job_admission':'expected_sha'}.get(kind)
            if revision_key is not None and (not isinstance(record,dict) or record.get(revision_key)!=revision):
                return Observation('UNKNOWN',detail='OWNER_LOCAL_SOURCE_REVISION_MISMATCH')
            semantic=owner_original_record(action,record)
            if semantic is None:return Observation('UNKNOWN',detail='OWNER_LOCAL_ORIGINAL_FACTS_UNVERIFIED')
            record_sha=digest(record)
            if authorize(action,intent) is not True:return Observation('UNKNOWN',detail='OWNER_READBACK_AUTHORITY_CHANGED')
            return Observation('OBSERVED','owner-ledger-sha256:'+record_sha,revision,'OWNER_LOCAL_ORIGINAL_READBACK',
                progress={**semantic,'record_sha256':record_sha,'operation_id':intent['id']})
        except (OSError,ValueError,KeyError,TypeError,RuntimeError):
            return Observation('UNKNOWN',detail='OWNER_LOCAL_ORIGINAL_UNAVAILABLE')
    return verify


def owner_readback_verifier(receipt_route, authorize, *, fallback=None):
    """Compose the existing exact Host packet verifier with owner semantics.

    The authorization is readback/criterion authority from the installed owner,
    not a candidate flag or an execution grant. Unknown effects retain their IDs.
    A legacy mapping may use a separately installed original verifier; never
    infer missing semantics from a generic successful Host receipt.
    """
    from cu40_next_host_packet import prepared_host_verifier
    if receipt_route.effect!='observe' or not callable(authorize):raise ValueError('OWNER_READBACK_CAPABILITY_INVALID')
    verify=prepared_host_verifier(receipt_route)
    def read(action,intent,candidate):
        if intent.get('payload_digest')!=digest(action):return Observation('UNKNOWN',detail='OWNER_READBACK_ACTION_BINDING_MISMATCH')
        if not intent.get('prepared_host'):
            if action.get('host_request') is not None:return Observation('UNKNOWN',detail='OWNER_ORIGINAL_PACKET_REQUIRED')
            if callable(fallback):
                if authorize(action,intent) is not True:return Observation('UNKNOWN',detail='OWNER_READBACK_AUTHORITY_UNVERIFIED')
                return fallback(action,intent,candidate)
            return Observation('UNKNOWN',detail='OWNER_ORIGINAL_MAPPING_OR_CAPABILITY_MISSING')
        if owner_readback_spec(action) is None:return Observation('UNKNOWN',detail='OWNER_ORIGINAL_MAPPING_INVALID')
        if authorize(action,intent) is not True:return Observation('UNKNOWN',detail='OWNER_READBACK_AUTHORITY_UNVERIFIED')
        return verify(action,intent,candidate)
    return read

def bind_owner_successor(runtime, expected_revision, *, action_name, producer_name, kind, facts, source_revision, original_reader, mapping_authorizer):
    """Bind only one not-yet-started observation to its actual predecessor.

    An owner-approved criterion is separate from the recovered original. Do not
    infer a registry/placement/execution result from a successful dispatch. The
    existing compact replan preserves old mappings and descendant identities.
    """
    from copy import deepcopy
    from cu40_next_runtime import Conflict
    if not callable(original_reader) or not callable(mapping_authorizer):raise Conflict('OWNER_SUCCESSOR_CAPABILITY_REQUIRED')
    saved=runtime._load()
    if saved['revision']!=expected_revision:raise Conflict('STALE_REVISION')
    old=saved['goal']['actions'].get(action_name);producer=saved['intents'].get(producer_name);observed=saved['observations'].get(producer_name)
    if (not old or old.get('effect')!='observe' or action_name in saved['intents'] or action_name in saved['turn']['blocked_actions']
            or old.get('host_request') or producer_name not in old.get('depends_on',[]) or not producer or producer.get('state')!='OBSERVED'
            or not observed or observed.get('kind')!='OBSERVED' or observed.get('id')!=producer.get('id')):
        raise Conflict('OWNER_SUCCESSOR_PREDECESSOR_UNVERIFIED')
    if saved.get('owner_current')=='https://github.com/G-ACE-inc/server-core/issues/445' and (_claimed_owner_product_pair(action_name) or _claimed_owner_product_pair(producer_name)):
        if kind!='dev_job' or not bound_runner_pair(saved,producer_name,action_name):
            raise Conflict('OWNER_PRODUCT_SUCCESSOR_ORIGINAL_ROLE_UNVERIFIED')
    route=next((r for r,kinds in _OWNER_KINDS.items() if kind in kinds),None)
    if route is None or kind=='candidate_placement' or route not in runtime.routes:raise Conflict('OWNER_SUCCESSOR_KIND_UNSUPPORTED')
    mapped=deepcopy(old);mapped.update(owner_readback={'kind':kind,'facts':deepcopy(facts)},source_revision=source_revision,
        verification_route=route,runtime_route=route)
    if owner_readback_spec(mapped) is None or not isinstance(source_revision,str) or not SHA.fullmatch(source_revision):raise Conflict('OWNER_SUCCESSOR_CRITERION_INVALID')
    revision_key={'dev_job':'base_sha','service_deploy':'source_sha','dev_job_admission':'expected_sha'}.get(kind)
    if revision_key is not None and facts.get(revision_key)!=source_revision:raise Conflict('OWNER_SUCCESSOR_SOURCE_MISMATCH')
    # For an actual request result, correlate its original request, not a new
    # candidate-selected ID. Other kinds still require independently approved
    # source identity and semantic comparison below.
    original_request=producer.get('prepared_host',{}).get('request_id')
    if kind in ('dev_job','service_deploy'):
        if not original_request:original_request=(observed.get('progress') or {}).get('request_id')
        if not original_request or facts.get('request_id')!=original_request:raise Conflict('OWNER_SUCCESSOR_REQUEST_MISMATCH')
    binding={'goal_identity':saved['goal_identity'],'producer_operation_id':producer['id'],'producer_observation_sha256':digest(observed),
        'previous_mapping_sha256':digest(old),'new_mapping_sha256':digest(mapped)}
    if mapping_authorizer(deepcopy(binding)) is not True:raise Conflict('OWNER_SUCCESSOR_MAPPING_UNAUTHORIZED')
    original=original_reader(deepcopy(mapped),deepcopy(binding))
    if (not isinstance(original,dict) or set(original)!={'record','source_revision'} or original['source_revision']!=source_revision
            or owner_original_record(mapped,original['record']) is None):raise Conflict('OWNER_SUCCESSOR_ORIGINAL_UNVERIFIED')
    if mapping_authorizer(deepcopy(binding)) is not True or runtime._load()['revision']!=expected_revision:raise Conflict('OWNER_SUCCESSOR_AUTHORITY_CHANGED')
    replacement=action_name+'-bound-'+digest(mapped)[:12]
    return runtime.replan_dependency(expected_revision,replaced_action=action_name,replacement_name=replacement,replacement=mapped,
        reason='Bind exact existing owner readback to original observed predecessor and approved criterion.',evidence=observed['evidence'])

def _delivery_parent(runtime, expected_revision, name, kinds):
    """Owner-only mapping entry; do not replace the original product action."""
    from cu40_next_runtime import Conflict
    from cu40_next_protected_store import ProtectedStore
    runtime._assert_write_authority();snapshot=runtime._load()
    if snapshot['revision']!=expected_revision:raise Conflict('STALE_REVISION')
    role=owner_product_pair_role(snapshot,name)
    if (not runtime.product_scope or runtime.isolated or not isinstance(runtime.store,ProtectedStore) or snapshot['phase']!='ACTIVE'
            or role is None or role[0] not in kinds or role[2]!='execution'
            or name in snapshot['intents'] or snapshot['turn'].get('mutation_scope')=='read_only'
            or not SHA.fullmatch(str(runtime.installed_revision))):
        raise Conflict('OWNER_DELIVERY_PRODUCER_NOT_BINDABLE')
    return snapshot,role,snapshot['goal']['actions'][name]


def _bind_delivery_children(runtime,snapshot,parent,children,mapping_authorizer,authority_evidence):
    from copy import deepcopy
    from cu40_next_runtime import Conflict
    if not callable(mapping_authorizer) or not isinstance(authority_evidence,str) or not authority_evidence.startswith('https://'):
        raise Conflict('OWNER_DELIVERY_MAPPING_AUTHORITY_REQUIRED')
    existing={n:a for n,a in snapshot['goal']['actions'].items() if a.get('owner_delivery_parent',{}).get('action')==parent}
    binding={'goal_identity':snapshot['goal_identity'],'parent_action':parent,
        'parent_digest':digest(snapshot['goal']['actions'][parent]),'source_revision':runtime.installed_revision,
        'children':{n:digest(a) for n,a in children.items()},'authority_evidence':authority_evidence}
    if mapping_authorizer(deepcopy(binding)) is not True:raise Conflict('OWNER_DELIVERY_MAPPING_UNAUTHORIZED')
    if existing:
        if existing!=children:raise Conflict('OWNER_DELIVERY_EXISTING_MAPPING_DIFFERS')
        return runtime.status()
    runtime._assert_write_authority()
    if runtime._load()!=snapshot or mapping_authorizer(deepcopy(binding)) is not True:raise Conflict('OWNER_DELIVERY_MAPPING_AUTHORITY_CHANGED')
    return runtime.replan(snapshot['revision'],add_actions=children,retire_actions=[],
        reason='Connect actual producer work to original owner delivery without retiring its requirements or prerequisites.',evidence=authority_evidence)


def bind_owner_delivery_hosts(runtime,expected_revision,*,action_name,host_specs,authority_evidence,mapping_authorizer):
    """T17: two exact existing Host packet routes; no aggregate send or new writer."""
    from copy import deepcopy
    from hashlib import sha256
    from cu40_next_runtime import Conflict
    from scripts.chat_host_command_prepare import validate_command,python_command
    snapshot,role,parent=_delivery_parent(runtime,expected_revision,action_name,{'both-hosts'})
    if not isinstance(host_specs,dict) or set(host_specs)!={'gserver','contabo'} or not callable(runtime.host_source_reader):
        raise Conflict('OWNER_BOTH_HOSTS_CAPABILITIES_REQUIRED')
    children={}
    for target in ('gserver','contabo'):
        spec=host_specs[target];name=action_name+'-actual-'+target
        try:
            if set(spec)!={'draft','language','source','source_ref'}:raise ValueError('shape')
            d=deepcopy(spec['draft']);c=d['chat_decision_checkpoint'];h=d['bounded_host_request'];src=spec['source']
            if (set(d)!={'chat_decision_checkpoint','bounded_host_request','gitops_request','source_reflect_request'}
                    or c.get('scope')!=snapshot['turn']['scope'] or c.get('profile')!='GPT_CHAT' or c.get('phase')!='START'
                    or c.get('remaining_actions')!=[action_name] or c.get('mutation_scope')!=snapshot['turn']['mutation_scope']
                    or h.get('enabled') is not True or h.get('command_id')!='host.command' or 'command' in h
                    or h.get('repository')!=('seigo-gace/G-ACEserver' if target=='gserver' else REPO) or (h.get('host_target') or 'contabo')!=target
                    or not SHA.fullmatch(str(h.get('repo_sha'))) or d['gitops_request']!={'enabled':False} or d['source_reflect_request']!={'enabled':False}
                    or not isinstance(h.get('parallel_resources'),list) or not h['parallel_resources'] or len(set(h['parallel_resources']))!=len(h['parallel_resources'])
                    or not all(isinstance(x,str) and x for x in h['parallel_resources'])
                    or spec['language'] not in ('bash','python') or not isinstance(src,str) or not src.strip() or len(src.encode())>180000
                    or not re.fullmatch(r'[a-f0-9]{64}',str(spec['source_ref']))):raise ValueError('contract')
            if target=='contabo' and (h['repo_sha']!=runtime.installed_revision or h.get('source_context')):
                context=h.get('source_context',{})
                if context.get('repository')!=REPO or context.get('source_sha')!=runtime.installed_revision:raise ValueError('candidate pin')
            normalized=src.replace('\r\n','\n');validate_command(python_command(normalized) if spec['language']=='python' else normalized)
            c['remaining_actions']=[name]
        except (ValueError,KeyError,TypeError,AttributeError):raise Conflict('OWNER_BOTH_HOSTS_PACKET_INVALID') from None
        a=deepcopy(parent);a.update(description='Execute approved '+target+' Host operation for '+action_name,
            source_revision=runtime.installed_revision,resources=deepcopy(h['parallel_resources']),runtime_route=None,
            verification_route='prepared_host_receipt',owner_host_source_ref=spec['source_ref'],
            host_request={'draft':d,'language':spec['language'],'source_sha256':sha256(src.encode()).hexdigest()},
            owner_delivery_parent={'action':action_name,'digest':digest(parent),'kind':role[0],'target':target})
        children[name]=a
    return _bind_delivery_children(runtime,snapshot,action_name,children,mapping_authorizer,authority_evidence)


def bind_owner_native_work(runtime,expected_revision,*,action_name,work,authority_evidence,mapping_authorizer):
    """Bind actual consumer/correction/trial work to its original producer.

    Use only the existing native verifier and packet path. Each owner-approved
    task has an exact scope, paths and independent verifier; binding creates no
    result, no external AI invocation and no permission for a new effect.
    """
    from copy import deepcopy
    from cu40_next_runtime import Conflict
    from cu40_next_comparison import IDENTITY
    snapshot,role,parent=_delivery_parent(runtime,expected_revision,action_name,{'consumer','cross-chat','comparison','correction'})
    if (not isinstance(work,list) or not 1<=len(work)<=24 or not callable(runtime.work_receipt_reader)
            or 'native_effect_readback' not in runtime.verifiers):raise Conflict('OWNER_NATIVE_WORK_CAPABILITIES_REQUIRED')
    children={};pairs={};seen_resources=set();kind=role[0]
    request_ids={a.get('request_id') for a in snapshot['goal']['actions'].values() if isinstance(a.get('request_id'),str)}
    for idx,spec in enumerate(work):
        name=action_name+'-actual-work-'+str(idx+1);extra={'trial'} if kind=='comparison' else set()
        required={'description','resources','work_paths','expected_tests','after'}|extra
        if not isinstance(spec,dict) or set(spec) not in (required,required|{'request_id','required_ci'}):raise Conflict('OWNER_NATIVE_WORK_SPEC_INVALID')
        if (not isinstance(spec['description'],str) or not spec['description'].strip()
                or any(not isinstance(spec[k],list) or not spec[k] or len(set(spec[k]))!=len(spec[k]) or not all(isinstance(x,str) and x for x in spec[k]) for k in ('resources','work_paths','expected_tests'))
                or not isinstance(spec['after'],list) or len(set(spec['after']))!=len(spec['after'])
                or any(type(i) is not int or not 1<=i<=idx for i in spec['after'])):raise Conflict('OWNER_NATIVE_WORK_SPEC_INVALID')
        if any(path.startswith('/') or '..' in path.split('/') for path in spec['work_paths']):raise Conflict('OWNER_NATIVE_WORK_PATH_INVALID')
        a=deepcopy(parent);a.update(description=spec['description'],resources=deepcopy(spec['resources']),work_paths=deepcopy(spec['work_paths']),expected_tests=deepcopy(spec['expected_tests']),
            work_kind='DEBUG_TOOL' if kind=='correction' else 'IMPLEMENTATION_TOOL',source_revision=runtime.installed_revision,
            runtime_route=None,verification_route='native_effect_readback',
            depends_on=list(dict.fromkeys(parent['depends_on']+[action_name+'-actual-work-'+str(i) for i in spec['after']])),
            owner_delivery_parent={'action':action_name,'digest':digest(parent),'kind':kind})
        if 'request_id' in spec:
            request_id=spec['request_id'];checks=spec['required_ci']
            if (not isinstance(request_id,str) or not re.fullmatch(r'req_[a-f0-9]{24}',request_id)
                    or request_id in request_ids or not isinstance(checks,list) or not checks
                    or len(checks)>16):raise Conflict('OWNER_NATIVE_DEV_JOB_BINDING_INVALID')
            inventory=set()
            for row in checks:
                if (not isinstance(row,dict) or set(row)!={'workflow_path','event','required_jobs'}
                        or not isinstance(row['workflow_path'],str) or not re.fullmatch(r'\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml',row['workflow_path'])
                        or row['event'] not in ('push','pull_request') or not isinstance(row['required_jobs'],list)
                        or not row['required_jobs'] or any(not isinstance(j,str) or not j for j in row['required_jobs'])
                        or len(set(row['required_jobs']))!=len(row['required_jobs'])):raise Conflict('OWNER_NATIVE_DEV_JOB_BINDING_INVALID')
                key=(row['workflow_path'],row['event'],tuple(sorted(row['required_jobs'])))
                if key in inventory:raise Conflict('OWNER_NATIVE_DEV_JOB_BINDING_INVALID')
                inventory.add(key)
            request_ids.add(request_id)
            a.update(request_id=request_id,required_ci=deepcopy(checks))
        if kind=='comparison':
            t=spec['trial'];condition=t.get('condition',{}) if isinstance(t,dict) else {}
            if (not isinstance(t,dict) or set(t)!={'pair_id','engine','condition','required_requirements'} or t['engine'] not in ('baseline','next')
                    or not isinstance(t['pair_id'],str) or not t['pair_id'] or set(condition)!=set(IDENTITY)
                    or not all(isinstance(v,str) and v for v in condition.values()) or not SHA.fullmatch(condition['start_sha'])
                    or any(not re.fullmatch(r'[a-f0-9]{64}',condition[k]) for k in ('requirements_digest','tools_digest','authority_digest','cost_policy_digest'))
                    or not isinstance(t['required_requirements'],list) or not t['required_requirements'] or len(set(t['required_requirements']))!=len(t['required_requirements'])
                    or not all(isinstance(x,str) and x for x in t['required_requirements'])
                    or set(spec['resources'])&seen_resources or spec['after']):raise Conflict('OWNER_MATCHED_TRIAL_SPEC_INVALID')
            pair=pairs.setdefault(t['pair_id'],{})
            if t['engine'] in pair:raise Conflict('OWNER_MATCHED_TRIAL_DUPLICATE')
            pair[t['engine']]=(condition,t['required_requirements']);seen_resources.update(spec['resources'])
            a['owner_trial']=deepcopy(t);a['description']+=' ['+t['engine']+' '+t['pair_id']+']'
        children[name]=a
    if kind=='comparison' and (len(pairs)<3 or any(set(p)!={'baseline','next'} or p['baseline']!=p['next'] for p in pairs.values())):
        raise Conflict('OWNER_MATCHED_TRIAL_CONDITIONS_DIFFER')
    return _bind_delivery_children(runtime,snapshot,action_name,children,mapping_authorizer,authority_evidence)


def delivery_children(snapshot,parent):
    """Return only the exact live child mappings of this producer."""
    action=snapshot['goal']['actions'].get(parent,{})
    retired={n for e in snapshot.get('mapping_history',[]) for n in e.get('retired',[])}
    from cu40_next_runtime import Conflict
    children={n:a for n,a in snapshot['goal']['actions'].items() if n not in retired
              and a.get('owner_delivery_parent',{}).get('action')==parent}
    if any(a['owner_delivery_parent'].get('digest')!=digest(action) for a in children.values()):
        raise Conflict('OWNER_DELIVERY_CHILD_PARENT_CHANGED')
    if not children and any(a.get('owner_delivery_parent',{}).get('action')==parent for a in snapshot['goal']['actions'].values()):
        raise Conflict('OWNER_DELIVERY_CHILDREN_RETIRED')
    return children


def bind_owner_host_effect(runtime, expected_revision, *, action_name, verification_name, source_revision, draft, language, source, authority_evidence, mapping_authorizer, source_ref=None):
    """Bind the approved concrete effect, before reserving a Host request.

    The execution receipt and downstream semantic observation are separate.
    Only the trusted owner entry supplies the command and approval. A mapping
    is not a dispatch grant; the existing send-time authorizer remains required.
    """
    from copy import deepcopy
    from hashlib import sha256
    from cu40_next_runtime import Conflict
    from scripts.chat_host_command_prepare import validate_command, python_command
    if not callable(mapping_authorizer):raise Conflict('OWNER_EFFECT_MAPPING_AUTHORITY_REQUIRED')
    saved=runtime._load()
    if saved['revision']!=expected_revision:raise Conflict('STALE_REVISION')
    old=saved['goal']['actions'].get(action_name);verify=saved['goal']['actions'].get(verification_name);turn=saved['turn']
    blocked=turn.get('blocked_actions',{});intents=saved['intents']
    if (saved['phase']!='ACTIVE' or not old or not verify or old.get('effect')!='mutate' or verify.get('effect')!='observe'
            or old.get('runtime_route') is not None or old.get('verification_route') not in OWNER_READBACK_ROUTES
            or old.get('host_request') is not None or old.get('owner_readback') is not None
            or verify.get('verification_route') not in OWNER_READBACK_ROUTES or verify.get('host_request') is not None
            or action_name not in verify.get('depends_on',[]) or action_name in intents or verification_name in intents
            or action_name in blocked or verification_name in blocked or turn.get('mutation_scope')=='read_only'):
        raise Conflict('OWNER_EFFECT_STAGE_NOT_BINDABLE')
    if saved.get('owner_current')=='https://github.com/G-ACE-inc/server-core/issues/445' and (_claimed_owner_product_pair(action_name) or _claimed_owner_product_pair(verification_name)):
        first=owner_product_pair_role(saved,action_name);second=owner_product_pair_role(saved,verification_name)
        if first is None or first[0]!='runner' or first[2]!='execution' or second!=('runner',first[1],'independent-confirmation'):
            raise Conflict('OWNER_PRODUCT_HOST_PAIR_ROLE_UNVERIFIED')
    if (not isinstance(source_revision,str) or not SHA.fullmatch(source_revision)
            or runtime.installed_revision not in (None,source_revision)
            or not isinstance(authority_evidence,str) or not authority_evidence.startswith('https://')
            or language not in ('bash','python') or not isinstance(source,str) or not source.strip() or len(source.encode())>180000):
        raise Conflict('OWNER_EFFECT_SOURCE_OR_APPROVAL_INVALID')
    d=deepcopy(draft)
    try:
        checkpoint=d['chat_decision_checkpoint'];request=d['bounded_host_request']
        if (set(d)!={'chat_decision_checkpoint','bounded_host_request','gitops_request','source_reflect_request'}
                or checkpoint.get('scope')!=turn.get('scope') or checkpoint.get('scope')!={'current':old['owner_current'],'intent':old['intent']}
                or checkpoint.get('profile')!='GPT_CHAT' or checkpoint.get('phase')!='START' or checkpoint.get('remaining_actions')!=[action_name]
                or checkpoint.get('mutation_scope')!=turn.get('mutation_scope') or request.get('enabled') is not True
                or request.get('command_id')!='host.command' or 'command' in request or request.get('repository')!=REPO
                or sorted(request['parallel_resources'])!=sorted(old['resources'])
                or d['gitops_request']!={'enabled':False} or d['source_reflect_request']!={'enabled':False}):
            raise ValueError('scope')
        normalized=source.replace('\r\n','\n');validate_command(python_command(normalized) if language=='python' else normalized)
    except (ValueError,KeyError,TypeError,AttributeError):raise Conflict('OWNER_EFFECT_HOST_CONTRACT_INVALID') from None
    mapped=deepcopy(old);mapped.update(source_revision=source_revision,runtime_route=None,verification_route='prepared_host_receipt',
        host_request={'draft':d,'language':language,'source_sha256':sha256(source.encode()).hexdigest()})
    # An opaque reference is supplied by the actual owner to its existing
    # protected source reader. Never save the raw source in the action mapping.
    if source_ref is not None:
        if not isinstance(source_ref,str) or not re.fullmatch(r'[a-f0-9]{64}',source_ref):
            raise Conflict('OWNER_HOST_SOURCE_REFERENCE_INVALID')
        if not callable(getattr(runtime,'host_source_reader',None)):
            raise Conflict('OWNER_HOST_SOURCE_READER_UNCONNECTED')
        mapped['owner_host_source_ref']=source_ref
    elif not getattr(runtime,'isolated',True):
        raise Conflict('OWNER_HOST_SOURCE_REFERENCE_REQUIRED')
    replacement=action_name+'-host-'+digest(mapped)[:12];checkpoint['remaining_actions']=[replacement]
    binding={'goal_identity':saved['goal_identity'],'previous_action':action_name,'replacement_action':replacement,
        'previous_mapping_sha256':digest(old),'new_mapping_sha256':digest(mapped),'semantic_action':verification_name,
        'semantic_mapping_sha256':digest(verify),'authority_evidence':authority_evidence}
    if mapping_authorizer(deepcopy(binding)) is not True:raise Conflict('OWNER_EFFECT_MAPPING_UNAUTHORIZED')
    if runtime._load()['revision']!=expected_revision or mapping_authorizer(deepcopy(binding)) is not True:raise Conflict('OWNER_EFFECT_MAPPING_AUTHORITY_CHANGED')
    return runtime.replan_dependency(expected_revision,replaced_action=action_name,replacement_name=replacement,replacement=mapped,
        reason='Bind exact approved Host effect; independent semantic observation remains required.',evidence=authority_evidence)
,log):
            return Observation('UNKNOWN',detail='COMMITTED_CRITERION_TEST_EXECUTION_UNVERIFIED')
        return Observation('OBSERVED',f'https://github.com/{REPO}/actions/runs/{run_id}/job/{j["id"]}',rev,
                           'INDEPENDENT_COMMITTED_TEST_AND_EFFECT:'+digest(c))
    general=bound_isolated_semantic_resolver(inventory,authorized,{'committed-source-ci-test':semantic})
    def resolve(snapshot):
        historical=live_isolated_acceptance_verifiers(store,routes,snapshot=snapshot)
        return historical if historical else general(snapshot)
    return resolve


def bounded_gh_runner(deadline):
    """Reuse gh-backed adopted readback; bound each child by the same deadline."""
    import subprocess,time
    def run(argv, **kwargs):
        if (not isinstance(argv,list) or argv[:2]!=['gh','api'] or len(argv)!=3
                or not isinstance(argv[2],str) or not argv[2].startswith('repos/')):
            raise ValueError('READ_ONLY_GH_ROUTE_REQUIRED')
        remaining=deadline-time.monotonic()
        if remaining<=0: raise TimeoutError('READBACK_BUDGET_EXHAUSTED')
        kwargs['timeout']=min(remaining,kwargs.get('timeout',remaining))
        return subprocess.run(argv,**kwargs)
    return run


def verify_adopted_manifest_authority(manifest):
    from cu40_next_runtime import digest
    required={k:manifest[k] for k in ('owner_current','source_revision','blobs')}
    if digest(required)!='c635ddce858d95b22b3a70660d06377e13a82e2462babe3b8ad68f3358b30cd8':
        raise ValueError('ADOPTED_MANIFEST_AUTHORITY_MISMATCH')
    return required


def verify_adopted_source_tree(root,manifest):
    """Verify pinned import tree before invoking adopted code, not after import."""
    from pathlib import Path
    from hashlib import sha1
    base=Path(root).resolve(strict=True)
    required={'scripts/github_project_chat_turn_gate.py','scripts/work_routine_design_entry_gate.py',
              'scripts/chat_cu_continuation.py','scripts/chat_host_observation_gh_restore.py',
              'scripts/chat_host_observation_artifact_readback.py','scripts/servercore_host_output_artifact_assemble.py',
              'scripts/servercore_terminal_late_receipt.py','scripts/servercore_bounded_result_poll.py',
              'scripts/servercore_host_output_private_artifact_publish.py','scripts/servercore_host_output_cipher_inbox.py',
              'scripts/servercore_host_output_gateway_relay.py','scripts/servercore_host_output_export.py',
              'scripts/chat_host_command_prepare.py'}
    if not required<=set(manifest): raise ValueError('PINNED_IMPORT_MANIFEST_INCOMPLETE')
    if (base/'scripts/__init__.py').exists(): raise ValueError('UNEXPECTED_PACKAGE_INITIALIZER')
    for name,blob in manifest.items():
        path=base/name
        if not isinstance(name,str) or not isinstance(blob,str) or not SHA.fullmatch(blob) or not path.is_file() or path.resolve()!=path or not path.is_relative_to(base):
            raise ValueError('PINNED_SOURCE_PATH_INVALID')
        data=path.read_bytes()
        actual=sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
        if actual!=blob: raise ValueError('PINNED_SOURCE_DIGEST_MISMATCH')
    return base


def load_pinned_adopted_components(root, manifest):
    """Pin the adopted scripts namespace for the owner process, including late imports.

    Provider top-level modules remain independent. A different preloaded scripts
    namespace/module is rejected, never silently replaced. The manifest finder
    remains active because the adopted routines perform delayed imports.
    """
    import sys
    import _imp
    from pathlib import Path
    from hashlib import sha1
    from importlib.machinery import ModuleSpec, SourceFileLoader
    from importlib.util import module_from_spec, spec_from_file_location
    base=verify_adopted_source_tree(root,manifest)
    expected=base/'scripts'
    pins={name[:-3].replace('/','.'):(base/name,blob) for name,blob in manifest.items()
          if name.startswith('scripts/') and name.endswith('.py')}
    if any('.' in name[len('scripts.'):] for name in pins):
        raise ValueError('PINNED_IMPORT_NAMESPACE_MISMATCH')

    class PinnedLoader(SourceFileLoader):
        def get_code(self,fullname):
            path,blob=pins[fullname]
            if path.resolve()!=path or not path.is_file():raise ImportError('PINNED_SOURCE_PATH_INVALID')
            raw=path.read_bytes()
            if sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()!=blob:
                raise ImportError('PINNED_SOURCE_DIGEST_MISMATCH')
            # Compile verified bytes, not an unrelated or stale __pycache__ entry.
            return self.source_to_code(raw,str(path))

    class PinnedFinder:
        cu40_pinned_scripts=(str(expected),tuple(sorted((n,str(path),blob) for n,(path,blob) in pins.items())))
        def find_spec(self,fullname,path=None,target=None):
            if not fullname.startswith('scripts.'):return None
            if fullname not in pins:raise ImportError('PINNED_IMPORT_NOT_IN_MANIFEST:'+fullname)
            if list(path or ())!=[str(expected)]:raise ImportError('PINNED_IMPORT_NAMESPACE_MISMATCH')
            origin,_=pins[fullname]
            return spec_from_file_location(fullname,origin,loader=PinnedLoader(fullname,str(origin)))

    finder=PinnedFinder(); package=None; created=False; added=False; old_paths=None; old_locations=None
    _imp.acquire_lock()
    try:
        active=[x for x in sys.meta_path if hasattr(x,'cu40_pinned_scripts')]
        if any(x.cu40_pinned_scripts!=finder.cu40_pinned_scripts for x in active):
            raise ValueError('PINNED_IMPORT_NAMESPACE_MISMATCH')
        def check_loaded():
            for name,module in tuple(sys.modules.items()):
                if not name.startswith('scripts.'):continue
                if name not in pins or module is None or not getattr(module,'__file__',None) or Path(module.__file__).resolve()!=pins[name][0]:
                    raise ValueError('PINNED_IMPORT_ORIGIN_MISMATCH:'+name)
        check_loaded()
        package=sys.modules.get('scripts')
        if package is None:
            spec=ModuleSpec('scripts',None,is_package=True);spec.submodule_search_locations=[str(expected)]
            package=module_from_spec(spec);sys.modules['scripts']=package;created=True
        else:
            paths=list(getattr(package,'__path__',()))
            if getattr(package,'__file__',None) is not None or not paths or Path(paths[0]).resolve()!=expected:
                raise ValueError('PINNED_IMPORT_NAMESPACE_MISMATCH')
            old_paths=package.__path__;old_locations=package.__spec__.submodule_search_locations
            package.__path__=[str(expected)];package.__spec__.submodule_search_locations=package.__path__
        if not active:sys.meta_path.insert(0,finder);added=True
        result=adopted_components()
        check_loaded()
        return result
    except BaseException:
        # If import began, keep its verified namespace/finder bound; removing it
        # while surviving modules still reference it would enable mixed roots.
        if added and not any(n.startswith('scripts.') for n in sys.modules):
            sys.meta_path.remove(finder)
            if created:sys.modules.pop('scripts',None)
            elif old_paths is not None:
                package.__path__=old_paths;package.__spec__.submodule_search_locations=old_locations
        raise
    finally:
        _imp.release_lock()


def existing_host_receipt_route(api_read, restore_read, private_read, resume, *, contabo_writer_read=None, owner_semantics=False):
    """Observe an *existing* request through adopted artifact and continuation readers.

    Never executes or settles the original mutation. This action's result is
    only evidence that a correlated original receipt was read and verified.
    Caller binds exact request commit/blob/Run and owner intent in its mapping.
    """
    import base64,json
    from hashlib import sha1,sha256
    from cu40_next_runtime import digest
    from scripts.chat_host_observation_gh_restore import continuation_checkpoint
    def observe(action,intent):
        if owner_semantics and (action.get('require_host_success') is not True or owner_readback_spec(action) is None):
            return Observation('UNKNOWN',detail='OWNER_ORIGINAL_MAPPING_INVALID')
        rid=action.get('request_id'); rev=action.get('source_revision'); blob=action.get('request_blob'); run_id=action.get('run_id'); owner=action.get('owner_current')
        if (action.get('effect')!='observe' or not isinstance(rid,str) or not re.fullmatch(r'req_[a-f0-9]{24}',rid)
                or not isinstance(rev,str) or not SHA.fullmatch(rev) or not isinstance(blob,str) or not SHA.fullmatch(blob)
                or type(run_id) is not int or run_id<=0 or not isinstance(owner,str)):
            return Observation('FAILED',detail='ORIGINAL_RECEIPT_MAPPING_INVALID')
        path='.github/chat-host-requests/'+rid+'.json'
        commit=api_read(f'repos/{REPO}/commits/{rev}',intent)
        if commit.get('sha')!=rev or len([x for x in commit.get('files',[]) if x.get('filename')==path and x.get('sha')==blob and x.get('status')=='added'])!=1:
            return Observation('UNKNOWN',detail='ORIGINAL_REQUEST_COMMIT_UNCONFIRMED')
        if action.get('require_host_success') and len(commit.get('files',[]))!=1:
            return Observation('FAILED',detail='PREPARED_REQUEST_COMMIT_NOT_ISOLATED')
        record=api_read(f'repos/{REPO}/git/blobs/{blob}',intent)
        if record.get('sha')!=blob or record.get('encoding')!='base64': return Observation('UNKNOWN',detail='ORIGINAL_REQUEST_BLOB_UNCONFIRMED')
        raw=base64.b64decode(''.join(record['content'].split()),validate=True)
        if sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()!=blob: return Observation('FAILED',detail='ORIGINAL_REQUEST_BLOB_MISMATCH')
        if action.get('expected_request_sha256') and sha256(raw).hexdigest()!=action['expected_request_sha256']:
            return Observation('FAILED',detail='PREPARED_REQUEST_BYTES_MISMATCH')
        request=json.loads(raw)
        scope=request.get('chat_decision_checkpoint',{}).get('scope')
        if scope!={'current':owner,'intent':action.get('intent')}: return Observation('FAILED',detail='ORIGINAL_REQUEST_SCOPE_MISMATCH')
        recovered=restore_read(REPO,run_id,rid,intent)
        if recovered.get('source_sha')!=rev or recovered.get('request_id')!=rid or recovered.get('repository')!=REPO or recovered.get('run_id')!=run_id:
            return Observation('UNKNOWN',detail='ORIGINAL_OBSERVATION_MISMATCH')
        if action.get('require_host_success'):
            target=recovered.get('target_evidence');bounded=request['bounded_host_request']; streams=recovered.get('stream_metadata') or {}
            if bounded.get('host_target')=='gserver':
                if (not isinstance(target,dict) or target.get('host_target')!='gserver' or target.get('repository')!=bounded['repository']
                        or target.get('dispatcher_sha')!=rev or recovered.get('expected_sha')!=rev
                        or not SHA.fullmatch(str(target.get('repo_sha',''))) or target.get('repo_sha')!=recovered.get('host_sha')
                        or target.get('command_sha256')!=action.get('expected_command_sha256')
                        or any(target.get(k+'_sha256')!=streams.get(k,{}).get('sha256') for k in ('stdout','stderr'))):
                    return Observation('UNKNOWN',detail='PREPARED_TARGET_EVIDENCE_UNVERIFIED')
            elif bounded.get('host_target') is None:
                # Contabo's public receipt identifies the dispatcher, not the
                # target repo or command. Require original Writer ledger proof.
                if contabo_writer_read is None:return Observation('UNKNOWN',detail='CONTABO_WRITER_READBACK_REQUIRED')
                try: ledger=contabo_writer_read(rid,intent)
                except Exception:return Observation('UNKNOWN',detail='CONTABO_WRITER_READBACK_UNAVAILABLE')
                from scripts.chatgpt_isolated_request_select import prepare_data
                selected=prepare_data(request)['bounded_host_request']['command']
                if sha256(selected.encode()).hexdigest()!=action.get('expected_command_sha256'):
                    return Observation('UNKNOWN',detail='CONTABO_SELECTED_COMMAND_UNVERIFIED')
                if not verify_contabo_writer(ledger,bounded,recovered,{**action,'expected_selected_command_bytes':len(selected.encode())},rev,rid):
                    return Observation('UNKNOWN',detail='CONTABO_WRITER_EVIDENCE_UNVERIFIED')
            else:return Observation('UNKNOWN',detail='UNKNOWN_HOST_TARGET')
        checkpoint=continuation_checkpoint(recovered,owner)
        read=lambda path:api_read(path,intent)
        expected=recovered.get('stream_metadata')
        if recovered.get('result_verified') is not True:
            diagnostic=resume(checkpoint,api=read)
            late=diagnostic.get('late_host_receipt')
            if not late: return Observation('UNKNOWN',detail='ORIGINAL_RECEIPT_UNRESOLVED')
            expected=late.get('stream_metadata')
        if not expected: return Observation('UNKNOWN',detail='ORIGINAL_STREAM_METADATA_MISSING')
        owner_result=None
        with private_read(rid,expected,intent) as archive:
            observed=resume(checkpoint,api=read,host_output_zip=archive)
            if owner_semantics and observed.get('observation') in ('READY_FOR_ACCEPTANCE_VERIFICATION','CORRELATED_LATE_HOST_SUCCESS'):
                # This archive has been correlated with the original request and
                # independently verified streams by the adopted continuation.
                # Inspect only its structured result; never export plaintext.
                proof=observed.get('verified_host_output')
                if (not isinstance(proof,dict) or proof.get('output_complete') is not True
                        or proof.get('request_id')!=rid):
                    return Observation('UNKNOWN',detail='OWNER_ORIGINAL_OUTPUT_INCOMPLETE')
                owner_result=owner_original_output(action,archive,proof)
                if owner_result is None:
                    return Observation('UNKNOWN',observed.get('evidence_url',''),rev,'OWNER_ORIGINAL_FACTS_UNVERIFIED',progress={'request_id':rid,'streams_sha256':digest(proof['streams']),'original_output_verified':True})
        proof=observed.get('verified_host_output')
        if not isinstance(proof,dict) or proof.get('output_complete') is not True or proof.get('request_id')!=rid:
            return Observation('UNKNOWN',detail='ORIGINAL_OUTPUT_INCOMPLETE')
        if action.get('require_host_success') and observed['observation'] not in ('READY_FOR_ACCEPTANCE_VERIFICATION','CORRELATED_LATE_HOST_SUCCESS'):
            if observed['observation'] in ('CORRELATED_HOST_OPERATION_FAILED','CORRELATED_LATE_HOST_FAILURE'):
                return verified_failure(action,intent,observed['evidence_url'],rev,'HOST_OPERATION_NOT_SUCCESS:'+observed['observation'])
            return Observation('UNKNOWN',detail='HOST_TERMINAL_FAILURE_UNVERIFIED:'+observed['observation'])
        if owner_semantics:
            if owner_result is None:return Observation('UNKNOWN',detail='OWNER_ORIGINAL_FACTS_UNVERIFIED')
            return Observation('OBSERVED',observed['evidence_url'],rev,
                'OWNER_ORIGINAL_FACTS:'+owner_result['kind']+':'+owner_result['facts_sha256'],
                progress={'owner_original':owner_result,'request_id':rid,'streams_sha256':digest(proof['streams'])})
        return Observation('OBSERVED',observed['evidence_url'],rev,
            'RECEIPT_ONLY:'+observed['observation']+':'+digest(proof['streams']))
    return Route(observe,recover=observe)


def live_read_only_routes(*, include_recovery=False, contabo_writer_read=None, include_owner_readback=False):
    """Actual existing gh/Artifact/Continuation entry; no new token or send."""
    import time
    from contextlib import contextmanager
    from scripts.chat_cu_continuation import api_read,discover_common_host_run,resume
    from scripts.chat_host_observation_gh_restore import restore,private_host_output
    def runner(intent):return bounded_gh_runner(intent.get('io_deadline_monotonic',time.monotonic()+20))
    def read(path,intent):return api_read(path,run=runner(intent))
    def restore_read(repo,rid,request,intent):
        # Preserve only target identifiers from the exact archive independently
        # validated by adopted restore. Never expose raw output or free text.
        import json,zipfile
        from pathlib import Path
        target={}; run=runner(intent)
        def capture(argv,**kwargs):
            result=run(argv,**kwargs)
            output=kwargs.get('stdout')
            if output is not None and argv[2].startswith(f'repos/{repo}/actions/artifacts/') and argv[2].endswith('/zip'):
                output.flush()
                with zipfile.ZipFile(Path(output.name)) as z:
                    if z.namelist()==['gace-chat-host-observation.json'] and z.getinfo(z.namelist()[0]).file_size<=32768:
                        raw=json.loads(z.read(z.namelist()[0])); evidence=raw.get('target_evidence')
                        if isinstance(evidence,dict):
                            target.update({k:evidence[k] for k in ('host_target','repository','repo_sha','dispatcher_sha','command_sha256','stdout_sha256','stderr_sha256') if k in evidence})
            return result
        result=restore(repo,rid,request,run=capture)
        return {**result,'target_evidence':target}

    @contextmanager
    def private_read(request,expected,intent):
        with private_host_output(None,request,expected,run=runner(intent)) as (archive,_): yield archive
    def source_read(a,i):
        return observation_routes(lambda path:read(path,i),discover_common_host_run)['source_read'].run(a,i)
    def run_discovery(a,i):
        return observation_routes(lambda path:read(path,i),discover_common_host_run)['run_discovery'].run(a,i)
    receipt=existing_host_receipt_route(read,restore_read,private_read,resume,contabo_writer_read=contabo_writer_read)
    routes={'source_read':Route(source_read,recover=source_read),'run_discovery':Route(run_discovery,recover=run_discovery),
            'existing_host_receipt':receipt, **canonical_read_routes(read)}
    @contextmanager
    def download_zero(repo,artifact_id,intent):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from scripts.chat_host_observation_gh_restore import _download_artifact
        with TemporaryDirectory(prefix='cu40-next-zero-read-') as tmp:
            path=Path(tmp)/'evidence.zip'
            _download_artifact(repo,artifact_id,path,16*1024*1024,runner(intent))
            yield path
    routes['zero_search_read']=zero_search_route(read,download_zero)
    routes['ci_policy_read']=ci_policy_read_route(read)
    recoverers={'prepared_host_receipt':prepared_host_recovery(read,receipt)}
    if include_owner_readback:
        # Same authenticated observation/archive readers, distinct semantics.
        # This route is not directly dispatchable by a GPT runtime mapping.
        original=existing_host_receipt_route(read,restore_read,private_read,resume,
            contabo_writer_read=contabo_writer_read,owner_semantics=True)
        routes['_owner_original_receipt']=original
        for name in OWNER_READBACK_ROUTES:
            recoverers[name]=prepared_host_recovery(read,original)
    if include_recovery:return routes,recoverers
    return routes


def canonical_read_routes(api_read):
    """Exact revision/CI check readbacks through existing GitHub read API.

    Required check inventory comes from the owning mapping; no implication that
    repository protection or required checks have been independently configured.
    """
    import base64
    from hashlib import sha1
    from urllib.parse import quote
    from scripts.chat_host_observation_gh_restore import paginated_list
    def source_blob(action,intent):
        rev=action.get('source_revision');blob=action.get('source_blob');path=action.get('source_path')
        if (not isinstance(rev,str) or not SHA.fullmatch(rev) or not isinstance(blob,str) or not SHA.fullmatch(blob)
                or not isinstance(path,str) or not path or path.startswith('/') or any(x in ('','.','..') for x in path.split('/'))
                or not re.fullmatch(r'[A-Za-z0-9_.\-/]+',path)):
            return Observation('FAILED',detail='SOURCE_BLOB_MAPPING_INVALID')
        # Contents response binds the path at exact commit, blob read binds bytes.
        content=api_read(f'repos/{REPO}/contents/{quote(path,safe="/")}?ref={rev}',intent)
        if (content.get('type')!='file' or content.get('path')!=path or content.get('sha')!=blob):
            return Observation('FAILED',detail='SOURCE_PATH_OR_BLOB_MISMATCH')
        record=api_read(f'repos/{REPO}/git/blobs/{blob}',intent)
        if record.get('encoding')!='base64' or record.get('sha')!=blob:return Observation('UNKNOWN',detail='SOURCE_BLOB_UNVERIFIED')
        raw=base64.b64decode(''.join(record['content'].split()),validate=True)
        if sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()!=blob:return Observation('FAILED',detail='SOURCE_BLOB_BYTES_MISMATCH')
        return Observation('OBSERVED',f'https://github.com/{REPO}/blob/{rev}/{path}',rev,'BLOB:'+blob)

    def source_commit(action,intent):
        # Read the actual single commit produced by a mapped implementation.
        # The parent and exact work paths were fixed before the caller acted.
        base=action.get('base_revision');rev=action.get('source_revision');files=action.get('source_files')
        if (not isinstance(base,str) or not SHA.fullmatch(base)
                or not isinstance(rev,str) or not SHA.fullmatch(rev) or rev==base
                or not isinstance(files,dict) or not 1<=len(files)<=32):
            return Observation('UNKNOWN',detail='NATIVE_MUTATION_COMMIT_MAPPING_INVALID')
        record=api_read(f'repos/{REPO}/commits/{rev}?per_page=100',intent)
        changed=record.get('files')
        parents=record.get('parents')
        if (record.get('sha')!=rev or not isinstance(parents,list) or len(parents)!=1
                or parents[0].get('sha')!=base or not isinstance(changed,list)
                or len(changed)!=len(files)):
            return Observation('UNKNOWN',detail='NATIVE_MUTATION_COMMIT_OR_PARENT_UNVERIFIED')
        actual={}
        for row in changed:
            path=row.get('filename')
            if (path not in files or path in actual or row.get('status') not in ('added','modified')
                    or row.get('previous_filename') is not None or row.get('sha')!=files[path]):
                return Observation('UNKNOWN',detail='NATIVE_MUTATION_CHANGED_PATHS_UNVERIFIED')
            actual[path]=row['sha']
        if actual!=files:return Observation('UNKNOWN',detail='NATIVE_MUTATION_CHANGED_PATHS_UNVERIFIED')
        for path,blob in sorted(files.items()):
            original=source_blob({'source_revision':rev,'source_path':path,'source_blob':blob},intent)
            if original.kind!='OBSERVED' or original.revision!=rev:
                return Observation('UNKNOWN',original.evidence,original.revision,'NATIVE_MUTATION_SOURCE_BYTES_UNVERIFIED')
        return Observation('OBSERVED',f'https://github.com/{REPO}/commit/{rev}',rev,
                           'MAPPED_COMMIT_PARENT_AND_FILES',progress={'base_revision':base,'files':actual})

    def ci(action,intent):
        rev=action.get('source_revision');checks=action.get('required_ci')
        if not isinstance(rev,str) or not SHA.fullmatch(rev) or not isinstance(checks,list) or not checks:return Observation('FAILED',detail='CI_INVENTORY_INVALID')
        seen=set();pending=False;nonpass=[];urls=[]
        for check in checks:
            if (not isinstance(check,dict) or set(check)!={'run_id','workflow_path','event','run_attempt','required_jobs'}
                    or type(check['run_id']) is not int or check['run_id']<=0 or check['run_id'] in seen
                    or type(check['run_attempt']) is not int or check['run_attempt']<=0 or check['event'] not in ('push','pull_request')
                    or not isinstance(check['workflow_path'],str) or not re.fullmatch(r'\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml',check['workflow_path'])
                    or not isinstance(check['required_jobs'],list) or not check['required_jobs'] or len(set(check['required_jobs']))!=len(check['required_jobs'])
                    or any(not isinstance(x,str) or not x for x in check['required_jobs'])):
                return Observation('FAILED',detail='CI_CHECK_MAPPING_INVALID')
            rid=check['run_id'];seen.add(rid);url=f'https://github.com/{REPO}/actions/runs/{rid}';urls.append(url)
            run=api_read(f'repos/{REPO}/actions/runs/{rid}',intent)
            if (run.get('id')!=rid or run.get('head_sha')!=rev or run.get('event')!=check['event']
                    or run.get('run_attempt')!=check['run_attempt'] or not isinstance(run.get('path'),str)
                    or run['path'].split('@',1)[0]!=check['workflow_path']):return Observation('FAILED',url,rev,'CI_REVISION_OR_ATTEMPT_MISMATCH')
            if run.get('status')!='completed':pending=True;continue
            if run.get('conclusion')!='success':nonpass.append((url,'RUN:'+str(rid)+':attempt:'+str(check['run_attempt'])+':'+str(run.get('conclusion'))));continue
            # Read the exact run attempt rather than a moving latest job list.
            read=lambda path:api_read(path,intent)
            jobs=paginated_list(f'repos/{REPO}/actions/runs/{rid}/attempts/{check["run_attempt"]}/jobs?per_page=100','jobs',read)
            for name in check['required_jobs']:
                selected=[j for j in jobs if j.get('name')==name]
                if len(selected)!=1:return Observation('UNKNOWN',url,rev,'CI_REQUIRED_JOB_MISSING_OR_AMBIGUOUS')
                j=selected[0]
                if j.get('head_sha')!=rev or j.get('run_id')!=rid or j.get('run_attempt')!=check['run_attempt']:
                    return Observation('FAILED',url,rev,'CI_JOB_PROVENANCE_MISMATCH')
                if j.get('status')!='completed':pending=True
                elif j.get('conclusion')!='success':nonpass.append((url,'JOB:'+str(rid)+':attempt:'+str(check['run_attempt'])+':'+name+':'+str(j.get('conclusion'))))
        if nonpass:return verified_failure(action,intent,nonpass[0][0],rev,'CI_NONPASS:'+','.join(detail for _,detail in nonpass),category='VERIFIED_OBSERVATION_FAILED')
        if pending:return Observation('UNKNOWN',urls[0],rev,'CI_PENDING')
        return Observation('OBSERVED',urls[0],rev,'MAPPED_CI_ALL_PASS:'+','.join(str(x['run_id']) for x in checks))
    return {'source_blob_read':Route(source_blob,recover=source_blob),'ci_read':Route(ci,recover=ci),
            'source_commit_read':Route(source_commit,recover=source_commit)}


def prepared_host_recovery(api_read, receipt_route):
    """Discover a previously submitted exact packet by its unique path.

    Absence/ambiguity is UNKNOWN, never permission to re-send. Use the
    existing run discovery and receipt verifier; no new workflow/registry.
    """
    from scripts.chat_cu_continuation import discover_common_host_run
    from cu40_next_host_packet import prepared_host_verifier
    from urllib.parse import quote
    verify=prepared_host_verifier(receipt_route)
    def recover(action,intent):
        packet=intent['prepared_host'];path=packet['path']
        read=lambda p:api_read(p,intent)
        # List on the existing request spool branch, then bind the sole added
        # commit using actual commit metadata; never use a latest-run guess.
        # The adopted paginated_list handles object collections, not the
        # commits endpoint's array. Bound this unique-file history explicitly.
        rows=[]
        for page in range(1,11):
            batch=read(f'repos/{REPO}/commits?sha=main&path={quote(path,safe="")}&per_page=100&page={page}')
            if not isinstance(batch,list) or len(batch)>100:return Observation('UNKNOWN',detail='HOST_PATH_HISTORY_INVALID')
            rows+=batch
            if len(batch)<100:break
        else:return Observation('UNKNOWN',detail='HOST_PATH_HISTORY_INCOMPLETE')
        if len(rows)!=1:return Observation('UNKNOWN',detail='HOST_PATH_ABSENT_OR_AMBIGUOUS_NO_REPLAY')
        rev=rows[0].get('sha')
        if not isinstance(rev,str) or not SHA.fullmatch(rev):return Observation('UNKNOWN',detail='HOST_COMMIT_UNVERIFIED')
        commit=read(f'repos/{REPO}/commits/{rev}')
        files=commit.get('files',[])
        if commit.get('sha')!=rev or len(files)!=1 or files[0].get('filename')!=path or files[0].get('sha')!=packet['request_blob'] or files[0].get('status')!='added':
            return Observation('UNKNOWN',detail='HOST_COMMIT_NOT_BOUND_NO_REPLAY')
        run=discover_common_host_run(REPO,rev,api=read)
        progress={'request_id':packet['request_id'],'commit_sha':rev,'stage':'COMMIT_OBSERVED'}
        if run.get('observation')!='EXISTING_COMMON_HOST_RUN_FOUND':
            return Observation('UNKNOWN',detail='HOST_ORIGINAL_RUN_PENDING',progress=progress)
        progress.update(run_id=run['run_id'],stage='RUN_ACTIVE' if run.get('status')=='in_progress' else 'RUN_LOCATED')
        if run.get('status')!='completed':
            return Observation('UNKNOWN',detail='HOST_ORIGINAL_RUN_PENDING',progress=progress)
        progress['stage']='RUN_ENDED_RECEIPT_PENDING'
        try: result=verify(action,intent,{'commit_sha':rev,'run_id':run['run_id']})
        except Exception: return Observation('UNKNOWN',detail='HOST_RESULT_READBACK_UNAVAILABLE',progress=progress)
        if result.kind=='UNKNOWN' and result.detail=='ORIGINAL_OUTPUT_INCOMPLETE': progress['stage']='RECEIPT_VERIFIED_OUTPUT_PENDING'
        elif (result.kind=='UNKNOWN' and result.detail=='OWNER_ORIGINAL_FACTS_UNVERIFIED'
                and isinstance(result.progress,dict) and result.progress.get('request_id')==packet['request_id']
                and result.progress.get('original_output_verified') is True
                and re.fullmatch(r'[0-9a-f]{64}',str(result.progress.get('streams_sha256','')))):
            progress.update(stage='ORIGINAL_OUTPUT_VERIFIED',streams_sha256=result.progress['streams_sha256'])
        from dataclasses import replace
        return replace(result,progress=progress)
    return recover


def zero_search_route(api_read, download_archive):
    """Read the existing ZERO search bridge, never launch or mutate it.

    An index hit is an observation, not proof of canonical raw provenance.
    A healthy/complete query with no hit remains UNKNOWN.
    """
    import json,zipfile,stat
    from hashlib import sha256
    from pathlib import Path
    from cu40_next_current import _unique_pairs
    from scripts.chat_host_observation_gh_restore import paginated_list
    repo='seigo-gace/TGserver'
    def observe(a,i):
        issue,run_id,artifact_id=(a.get(k) for k in ('zero_issue','zero_run_id','zero_artifact_id'))
        rid=a.get('request_id'); rev=a.get('source_revision')
        event=a.get('zero_event')
        if event is not None:
            required={'event_id','event_sha256','commit_sha','workflow_run_id','session_id','telegram_message_id','task_issue'}
            if (rid is not None or not isinstance(event,dict) or set(event)!=required
                    or any(not re.fullmatch(r'[0-9a-f]{64}',str(event[k])) for k in ('event_id','event_sha256'))
                    or not SHA.fullmatch(str(event['commit_sha']))
                    or any(type(event[k]) is not int or event[k]<=0 for k in ('workflow_run_id','telegram_message_id'))
                    or not isinstance(event['session_id'],str) or not event['session_id']
                    or event['task_issue']!=a.get('owner_current')):
                return Observation('UNKNOWN',detail='ZERO_EVENT_MAPPING_INVALID')
            query=event['event_id']
        else:query=rid
        # Legacy submitted ZERO candidates carry the Host revision separately
        # from the ZERO workflow revision. Bind the saved artifact digest and
        # independently resolve the original search run, never a new search.
        archive_sha=a.get('zero_archive_sha256')
        if archive_sha is not None and not re.fullmatch(r'[0-9a-f]{64}',str(archive_sha)):
            return Observation('UNKNOWN',detail='ZERO_ORIGINAL_ARCHIVE_DIGEST_INVALID')
        if (any(type(x) is not int or x<=0 for x in (issue,run_id,artifact_id)) or (event is None and not re.fullmatch(r'req_[0-9a-f]{24}',str(rid))) or not SHA.fullmatch(str(rev))):
            return Observation('FAILED',detail='ZERO_MAPPING_INVALID')
        url=f'https://github.com/{repo}/actions/runs/{run_id}'
        read=lambda p:api_read(p,i)
        try:
            req=read(f'repos/{repo}/issues/{issue}');run=read(f'repos/{repo}/actions/runs/{run_id}')
            body=json.loads(req['body'],object_pairs_hook=_unique_pairs)
            if archive_sha is not None:
                # The old mapping's source_revision belongs to the Host.
                # Keep the mapped Host revision untouched; the actual ZERO
                # run supplies its own immutable source identity.
                actual_rev=run.get('head_sha')
                if not isinstance(actual_rev,str) or not SHA.fullmatch(actual_rev):
                    return Observation('UNKNOWN',url,rev,'ZERO_ORIGINAL_RUN_REVISION_UNVERIFIED')
                rev=actual_rev
            if (req.get('number')!=issue or req.get('user',{}).get('login')!='seigo-gace' or not req.get('title','').startswith('[TGZERO]')
                or body.get('kind')!='tgserver-zero-search' or body.get('repo')!=REPO or body.get('stream')!='default'
                or body.get('query')!=query or body.get('mode')!='search' or not body.get('purpose')
                or run.get('id')!=run_id or run.get('head_sha')!=rev or run.get('repository',{}).get('full_name')!=repo
                or run.get('path')!='.github/workflows/tgserver-zero-search.yml' or run.get('event')!='issues'
                or run.get('actor',{}).get('login')!='seigo-gace' or run.get('display_title')!=req['title']):
                return Observation('UNKNOWN',url,rev,'ZERO_REQUEST_RUN_CORRELATION_UNVERIFIED')
            if run.get('status')!='completed' or run.get('conclusion')!='success':return Observation('UNKNOWN',url,rev,'ZERO_SEARCH_NOT_SUCCESSFUL')
            # Require the bridge's own issue comment to bind the exact run.
            comments=read(f'repos/{repo}/issues/{issue}/comments?per_page=100')
            if not isinstance(comments,list) or len(comments)>=100 or len([c for c in comments if c.get('user',{}).get('login')=='github-actions[bot]' and f'- workflow run: {url}' in c.get('body','') and f'- artifact: tgserver-zero-search-{run_id}' in c.get('body','')])!=1:
                return Observation('UNKNOWN',url,rev,'ZERO_ISSUE_RECEIPT_UNVERIFIED')
            rows=paginated_list(f'repos/{repo}/actions/runs/{run_id}/artifacts?per_page=100','artifacts',read)
            matches=[x for x in rows if x.get('id')==artifact_id and x.get('name')==f'tgserver-zero-search-{run_id}' and x.get('expired') is False]
            if len(matches)!=1:return Observation('UNKNOWN',url,rev,'ZERO_ARTIFACT_UNVERIFIED')
            expected=matches[0].get('digest','')
            if not re.fullmatch(r'sha256:[0-9a-f]{64}',expected):return Observation('UNKNOWN',url,rev,'ZERO_ARTIFACT_DIGEST_MISSING')
            if archive_sha is not None and expected!='sha256:'+archive_sha:
                return Observation('UNKNOWN',url,rev,'ZERO_ORIGINAL_ARCHIVE_DIGEST_MISMATCH')
            with download_archive(repo,artifact_id,i) as path:
                p=Path(path)
                if p.is_symlink() or not p.is_file() or p.stat().st_size>16*1024*1024:raise ValueError('ZERO_ARCHIVE_INVALID')
                raw=p.read_bytes()
                if 'sha256:'+sha256(raw).hexdigest()!=expected:raise ValueError('ZERO_ARCHIVE_HASH_MISMATCH')
                with zipfile.ZipFile(p) as z:
                    names={'tgserver-zero-search-result.json','tgserver-zero-search-meta.json'}
                    if len(z.namelist())!=2 or set(z.namelist())!=names or any(x.file_size>16*1024*1024 or stat.S_ISLNK(x.external_attr>>16) for x in z.infolist()):raise ValueError('ZERO_ARCHIVE_MEMBERS_INVALID')
                    result=json.loads(z.read('tgserver-zero-search-result.json'),object_pairs_hook=_unique_pairs)
                    meta=json.loads(z.read('tgserver-zero-search-meta.json'),object_pairs_hook=_unique_pairs)
            if (result.get('schema_version')!='tgserver-zero-audit-evidence/v2' or result.get('generation')!='TGserver ZERO'
                or result.get('repository')!=REPO or meta.get('repo')!=REPO or result.get('stream')!='default' or meta.get('stream')!='default'
                or result.get('project_id')!='P008' or meta.get('project_id')!='P008' or result.get('mode')!='search' or meta.get('mode')!='search'
                or result.get('purpose')!=body['purpose'] or meta.get('purpose')!=body['purpose'] or not isinstance(result.get('hits'),list)
                or result.get('RETURNED_COUNT')!=len(result['hits'])):return Observation('UNKNOWN',url,rev,'ZERO_RESULT_CORRELATION_UNVERIFIED')
            if result.get('COMPLETE') is not True or result.get('SEARCH_COMPLETENESS')!='FULL_COMPLETE' or result.get('INDEX_SEARCH_VERIFIED') is not True:
                return Observation('UNKNOWN',url,rev,'ZERO_SEARCH_INCOMPLETE')
            if not result['hits']:
                return Observation('UNKNOWN',url,rev,'ZERO_NO_HITS:'+str(result.get('NEGATIVE_EVIDENCE_STATE','UNVERIFIED')))
            if event is not None:
                # Development event correlation is a different original kind
                # from a Host request. Read exact embedded event and Telegram
                # identity; do not infer canonical delivery from a search hit.
                if (result.get('TELEGRAM_RAW_CORRELATION')!='ALL_RETURNED_HITS_CORRELATED'
                        or result.get('TELEGRAM_CORRELATED_HITS')!=len(result['hits'])):
                    return Observation('UNKNOWN',url,rev,'ZERO_EVENT_TELEGRAM_CORRELATION_UNVERIFIED')
                exact=[]
                for hit in result['hits']:
                    if not isinstance(hit,dict) or not isinstance(hit.get('message'),str):continue
                    try:payload=json.loads(hit['message'],object_pairs_hook=_unique_pairs)
                    except (ValueError,TypeError):continue
                    original=payload.get('gace_development_event') if isinstance(payload,dict) else None
                    if not isinstance(original,dict) or original.get('event_id')!=event['event_id']:continue
                    exact.append((hit,original))
                if len(exact)!=1:return Observation('UNKNOWN',url,rev,'ZERO_EVENT_EXACT_ORIGINAL_UNVERIFIED')
                hit,original=exact[0]
                if (digest(original)!=event['event_sha256'] or original.get('schema')!='gace.development.event.v1'
                        or original.get('project')!={'repository':REPO,'stream':'default'}
                        or original.get('source_surface')!='chat' or hit.get('project_id')!='P008'
                        or any(original.get(k)!=event[k] for k in ('commit_sha','workflow_run_id','session_id','task_issue'))
                        or hit.get('telegram_message_id')!=event['telegram_message_id']
                        or event['telegram_message_id'] not in hit.get('telegram_message_ids',[])):
                    return Observation('UNKNOWN',url,rev,'ZERO_EVENT_ORIGINAL_IDENTITY_MISMATCH')
                return Observation('OBSERVED',url,rev,'ZERO_EVENT_INDEX_AND_TELEGRAM_CORRELATION_ONLY',
                    progress={'event_id':event['event_id'],'event_sha256':event['event_sha256'],'source_revision':event['commit_sha'],
                        'workflow_run_id':event['workflow_run_id'],'telegram_message_id':event['telegram_message_id'],
                        'archive_sha256':expected.removeprefix('sha256:'),'canonical_source_delivery_verified':False,
                        'formal_acceptance':False})
            # Only explicit exact request identifiers count, not substring matches.
            exact=[h for h in result['hits'] if isinstance(h,dict) and h.get('request_id')==rid]
            if not exact:return Observation('UNKNOWN',url,rev,'ZERO_EXACT_REQUEST_NOT_INDEXED')
            return Observation('OBSERVED',url,rev,'ZERO_INDEX_HIT_ONLY:'+expected)
        except Exception:
            return Observation('UNKNOWN',url,rev,'ZERO_READBACK_UNAVAILABLE_OR_INVALID')
    return Route(observe,recover=observe)


def contabo_writer_local_read(request_id, intent):
    """Existing fixed Writer ledger, only for authorized Contabo-local use.

    Never registered by the default CLI or remotely dispatched.
    """
    from scripts.servercore_host_output_export import load_record,RESULT_DIR
    return load_record(request_id,RESULT_DIR)


def verify_contabo_writer(ledger,bounded,receipt,action,revision,request_id):
    """Match original durable Writer evidence to the selected command and receipt."""
    from hashlib import sha256
    from scripts.servercore_terminal_parallel_scope import normalize_resources
    if not isinstance(ledger,dict):return False
    try:
        expected_resources=normalize_resources(bounded['parallel_resources'])
        selected_sha=action['expected_command_sha256']
        # Request creation commit and fixed admitted dispatcher pin are distinct.
        expected=bounded.get('expected_sha')
        if expected=='GITHUB_WORKFLOW_SHA':expected=revision
        if not isinstance(expected,str) or not SHA.fullmatch(expected):return False
        if (ledger.get('request_id')!=request_id or ledger.get('repository')!=bounded['repository']
            or ledger.get('source_sha')!=bounded['repo_sha'] or ledger.get('accepted_dispatcher_sha')!=expected
            or ledger.get('command_sha256')!=selected_sha or type(ledger.get('command_bytes')) is not int
            or ledger['command_bytes']<=0 or ledger.get('parallel_resources')!=expected_resources
            or ledger.get('source_preflight',False)!=(bounded.get('source_preflight') is True)
            or ledger.get('state') not in ('HOST_COMMAND_PASS','FAIL')
            or type(ledger.get('exit_code')) is not int or (ledger['state']=='HOST_COMMAND_PASS')!=(ledger['exit_code']==0)
            or receipt.get('result_verified') is not True or receipt.get('expected_sha')!=expected
            or receipt.get('host_sha')!=expected or receipt.get('exit_code')!=ledger['exit_code']):return False
        # Compare against the selected command (not original raw source).
        packet=action.get('expected_selected_command_bytes')
        if type(packet) is not int or ledger['command_bytes']!=packet:return False
        for stream in ('stdout','stderr'):
            v=ledger.get(stream);m=receipt['stream_metadata'][stream]
            if not isinstance(v,str) or sha256(v.encode()).hexdigest()!=m['sha256'] or len(v)!=m['chars'] or (m.get('bytes') is not None and m['bytes']!=len(v.encode())):return False
        return True
    except (ValueError,TypeError,KeyError):return False


def ci_policy_read_route(api_read):
    """Read repository-enforced CI policy, distinct from approved CU criteria.

    An empty repository policy does not establish the CU's formal CI inventory.
    Permission/coverage failure is UNKNOWN, never substitute mapped check names.
    """
    from urllib.parse import quote
    from cu40_next_runtime import digest
    def read_policy(a,i):
        branch=a.get('ci_branch'); rev=a.get('source_revision')
        if not isinstance(branch,str) or not re.fullmatch(r'[A-Za-z0-9_.\-/]{1,120}',branch) or '..' in branch or branch.startswith('/') or not SHA.fullmatch(str(rev)):
            return Observation('FAILED',detail='CI_POLICY_MAPPING_INVALID')
        esc=quote(branch,safe='');url=f'https://github.com/{REPO}/tree/{branch}'
        try:
            first=api_read(f'repos/{REPO}/branches/{esc}',i)
            if first.get('name')!=branch or first.get('commit',{}).get('sha')!=rev or type(first.get('protected')) is not bool:
                return Observation('UNKNOWN',url,rev,'CI_POLICY_BRANCH_REVISION_UNVERIFIED')
            rules=api_read(f'repos/{REPO}/rules/branches/{esc}',i)
            if not isinstance(rules,list) or any(not isinstance(r,dict) or not isinstance(r.get('type'),str) for r in rules):
                return Observation('UNKNOWN',url,rev,'CI_RULESET_READBACK_INVALID')
            # Existing branch-protection API is required when protection exists;
            # absence is not inferred from a permission exception.
            protected_checks=api_read(f'repos/{REPO}/branches/{esc}/protection/required_status_checks',i) if first['protected'] else None
            if first['protected'] and not isinstance(protected_checks,dict):return Observation('UNKNOWN',url,rev,'CI_PROTECTION_READBACK_INVALID')
            second=api_read(f'repos/{REPO}/branches/{esc}',i)
            if second!=first:return Observation('UNKNOWN',url,rev,'CI_POLICY_CHANGED_DURING_READBACK')
            contexts=[]
            for rule in rules:
                if rule['type']=='required_status_checks':
                    checks=rule.get('parameters',{}).get('required_status_checks')
                    if not isinstance(checks,list) or any(not isinstance(c,dict) or not isinstance(c.get('context'),str) or not c['context'] for c in checks):
                        return Observation('UNKNOWN',url,rev,'CI_RULESET_REQUIRED_CHECKS_INVALID')
                    contexts.extend(c['context'] for c in checks)
            if protected_checks is not None:
                names=protected_checks.get('contexts');checks=protected_checks.get('checks')
                if not isinstance(names,list) or any(not isinstance(n,str) or not n for n in names) or not isinstance(checks,list) or any(not isinstance(c,dict) or not isinstance(c.get('context'),str) for c in checks):
                    return Observation('UNKNOWN',url,rev,'CI_PROTECTION_REQUIRED_CHECKS_INVALID')
                contexts.extend(names);contexts.extend(c['context'] for c in checks)
            evidence={'branch':branch,'revision':rev,'rules':rules,'protection_checks':protected_checks,'contexts':sorted(set(contexts))}
            return Observation('OBSERVED',url,rev,'REPOSITORY_CI_POLICY_ONLY:'+digest(evidence)+':'+str(len(set(contexts))))
        except Exception:return Observation('UNKNOWN',url,rev,'CI_POLICY_AUTHORITY_UNAVAILABLE')
    return Route(read_policy,recover=read_policy)


def project_evidence_refresher(owner, mutation_owner, change_unit, *, read_current, read_placement, read_changed_condition):
    """Trusted owner read capabilities, not candidate-supplied JSON proof.

    Membership is distinct from placement and dispatch authority. A new
    authenticated observation may settle the original operation; old evidence
    remains history. Both callbacks are installed by the effect owner.
    """
    if not all(callable(x) for x in (read_current,read_placement,read_changed_condition)) or not all(isinstance(x,str) and x for x in (owner,mutation_owner,change_unit)):
        raise ValueError('PROJECT_REFRESH_CONFIGURATION_INVALID')
    def refresh(action,intent,old_candidate,basis):
        if action.get('owner_current')!=owner or action.get('effect')!='observe':return Observation('UNKNOWN',detail='PROJECT_REFRESH_SCOPE_MISMATCH')
        try:
            if read_changed_condition(owner,intent['id'],basis) is not True:
                return Observation('UNKNOWN',detail='PROJECT_CHANGED_CONDITION_NOT_VERIFIED')
            report=read_current(owner,mutation_owner,change_unit)
            from cu40_next_current import PROJECT
            from hashlib import sha256
            item=report['current'];fields=item['fields'];identifier=item['item_id'];body=item['current_body']
            if (report['project_id']!=PROJECT or item['issue_url']!=owner or item['state']!='OPEN'
                or item['recovery']!='READY_FOR_OWNER_CURRENT_RECHECK' or item['missing_fields']
                or fields.get('Mutation Owner')!=mutation_owner or fields.get('Change Unit')!=change_unit
                or fields.get('Project state mismatch')=='YES' or not identifier
                or sha256(body.encode()).hexdigest()!=item['current_body_sha256']):
                return Observation('UNKNOWN',detail='PROJECT_READBACK_IDENTITY_UNVERIFIED')
            placement=read_placement(owner,identifier,mutation_owner,change_unit)
            if not isinstance(placement,dict) or placement.get('owner_current')!=owner or placement.get('project_item_id')!=identifier or placement.get('mutation_owner')!=mutation_owner or placement.get('change_unit')!=change_unit:
                return Observation('UNKNOWN',detail='PROJECT_PLACEMENT_UNVERIFIED')
            # Actual placement reader must independently validate the owned Git
            # revision and canonical parent containment; require correlated proof.
            from pathlib import PurePosixPath
            parent=PurePosixPath(placement['canonical_parent_realpath']);target=PurePosixPath(placement['placement_realpath'])
            if (not parent.is_absolute() or not target.is_absolute() or '..' in parent.parts or '..' in target.parts
                or target==parent or not target.is_relative_to(parent) or not SHA.fullmatch(placement['head'])
                or not placement.get('branch') or not placement.get('authority_evidence','').startswith('https://')):
                return Observation('UNKNOWN',detail='PROJECT_PLACEMENT_UNVERIFIED')
            proof={'project_id':PROJECT,'item_id':identifier,'owner_current':owner,'mutation_owner':mutation_owner,'change_unit':change_unit,'current_body_sha256':item['current_body_sha256'],'placement_sha256':digest(placement),'operation_id':intent['id']}
            return Observation('OBSERVED',placement['authority_evidence'],placement['head'],'PROJECT_MEMBERSHIP_AND_PLACEMENT_READBACK_NOT_DISPATCH_AUTHORITY',proof)
        except (ValueError,RuntimeError,OSError,KeyError,TypeError):return Observation('UNKNOWN',detail='PROJECT_LATEST_READBACK_UNAVAILABLE')
    return refresh


def verified_skip_count(log):
    # A completed unittest run with explicit skips is a known negative
    # coverage result, not an unresolved operation or a product pass.
    summaries=re.findall(r'(?m)^OK \(skipped=([1-9][0-9]*)\)$',log)
    totals=re.findall(r'(?m)^Ran ([1-9][0-9]*) tests? in ',log)
    rows=re.findall(r'(?m)^test[^\n]* \.\.\. skipped [^\n]+$',log)
    if len(summaries)==len(totals)==1:
        count=int(summaries[0])
        if count==len(rows) and count<=int(totals[0]):return count
    return 0

def isolated_development_routes(root, evidence_root, read_snapshot, *, records, source_paths, allowed_tests, supplemental_tests=()):
    """Reuse Runtime read routes for real local development evidence and tests.

    Installed allowlists are not derived from GPT candidate payloads. No
    generic shell, remote mutation, or formal product acceptance is exposed.
    Historical dependency omissions remain unknown rather than a false pass.
    """
    from pathlib import Path
    import hashlib,json,sys,time,subprocess,os
    base=Path(root).resolve(strict=True); out=Path(evidence_root).resolve(strict=True)
    if not out.is_relative_to(base) or out==base or not callable(read_snapshot):raise ValueError('LOCAL_EVIDENCE_ROOT_INVALID')
    allowed=set(allowed_tests); extras=tuple(supplemental_tests); pins=tuple(source_paths)
    if not set(extras)<=allowed:raise ValueError('LOCAL_TEST_ALLOWLIST_INVALID')
    def safe(name):
        if not isinstance(name,str) or not name or Path(name).is_absolute():raise ValueError('LOCAL_PATH_INVALID')
        p=base/name
        if p.resolve(strict=True)!=p or not p.is_relative_to(base) or not p.is_file():raise ValueError('LOCAL_PATH_INVALID')
        return p
    def sha(name):return hashlib.sha256(safe(name).read_bytes()).hexdigest()
    def source():return {n:sha(n) for n in pins}
    def publish(intent,kind,raw):
        identifier=intent['id']
        if not re.fullmatch(r'next-[0-9a-f]{32}',identifier):raise ValueError('LOCAL_OPERATION_ID_INVALID')
        p=out/(identifier+'-'+kind)
        # Exclusive create; recovery never silently replaces an old receipt.
        with p.open('xb') as f:
            f.write(raw); f.flush(); os.fsync(f.fileno())
        fd=os.open(out,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)
        return 'isolated-sha256:'+hashlib.sha256(raw).hexdigest()
    def impact_projection(report,ref):
        # Detailed before/after maps remain in the immutable original receipt.
        # Keep the decision fields and source pins used by downstream validation.
        if len(json.dumps(report,allow_nan=False).encode())<=65536:return report
        return {**report,'rows':[{k:v for k,v in row.items() if k not in ('direct_changes','dependency_changes')} for row in report['rows']], 'detail_storage':'ORIGINAL_RECEIPT','original_evidence':ref}
    def impact(action,intent):
        snapshot=read_snapshot(); rows=[]; selected=set(); current=source()
        for name,loc in records.items():
            obs=snapshot['observations'].get(name,{})
            if obs.get('kind')!='OBSERVED':continue
            row={'action':name,'operation_id':obs.get('id'),'source_revision':obs.get('revision'),'classification':'UNKNOWN'}
            try:
                evidence=json.loads(safe(loc[0]).read_text()); log_sha=sha(loc[1]); original=evidence['source']
                if (evidence['operation_id']!=obs['id'] or evidence.get('log_sha256',str(evidence.get('log','')).removeprefix('isolated-sha256:'))!=log_sha or obs['evidence']!='isolated-sha256:'+log_sha or evidence['exit']!=0):raise ValueError('ORIGINAL_EVIDENCE_MISMATCH')
                candidate=snapshot.get('candidates',{}).get(name)
                if candidate is not None and candidate.get('result',{}).get('files')!=original:raise ValueError('HISTORICAL_CANDIDATE_DIGEST_MISMATCH')
                direct={p:{'evaluated':v,'current':sha(p)} for p,v in original.items() if sha(p)!=v}
                # Older reports lack complete dependency pins; unchanged direct
                # files alone cannot prove the test dependency closure unchanged.
                deps=evidence.get('dependency_source')
                dependency_changes={p:{'evaluated':v,'current':sha(p)} for p,v in (deps or {}).items() if sha(p)!=v}
                row.update(direct_changes=direct,dependency_changes=dependency_changes,original_log_sha256=log_sha,suite=evidence['suite'],
                    classification='REVIEW_REQUIRED' if direct or dependency_changes else ('REUSABLE' if set(pins)<=set(original)|set(deps or {}) else 'DEPENDENCY_APPLICABILITY_UNKNOWN'))
                if row['classification']!='REUSABLE':
                    tests=evidence['suite']
                    if not set(tests)<=allowed:raise ValueError('HISTORICAL_TEST_NOT_ADMITTED')
                    selected.update(tests)
            except (KeyError,ValueError,OSError,TypeError) as e:row.update(classification='UNKNOWN',reason=type(e).__name__)
            rows.append(row)
        combined=selected|set(extras);suite=sorted(t for t in combined if not any(t.startswith(parent+'.') for parent in combined if parent!=t))
        report={'operation_id':intent['id'],'action_digest':digest(action),'source':current,'rows':rows,'selected_tests':suite, 'scope':'LOCAL_IMPACT_ANALYSIS_NOT_FORMAL_ACCEPTANCE'}
        data=json.dumps(report,sort_keys=True,ensure_ascii=False).encode();ref=publish(intent,'impact.json',data)
        return Observation('OBSERVED',ref,digest(current),'ACTUAL_LOCAL_EVIDENCE_IMPACT_ANALYSIS',impact_projection(report,ref))
    def selected_suite(action,report):
        full=report.get('selected_tests',[])
        shard=action.get('test_shard',full)
        if (not isinstance(full,list) or not isinstance(shard,list) or not shard
                or any(not isinstance(n,str) for n in full+shard)
                or len(set(shard))!=len(shard) or not set(shard)<=set(full)<=allowed):
            raise ValueError('LOCAL_TARGETED_SHARD_UNADMITTED')
        return shard
    def targeted(action,intent):
        snap=read_snapshot(); observations=snap['observations']; parents=action.get('depends_on',[])
        impacts=[observations[n] for n in parents if observations.get(n,{}).get('detail','').removeprefix('READ_REOBSERVED:')=='ACTUAL_LOCAL_EVIDENCE_IMPACT_ANALYSIS']
        if len(impacts)!=1:return Observation('UNKNOWN',detail='LOCAL_IMPACT_PREREQUISITE_UNVERIFIED')
        report=impacts[0].get('progress',{});before=source()
        if report.get('source')!=before:return Observation('UNKNOWN',detail='LOCAL_IMPACT_SOURCE_CHANGED_REPLAN_REQUIRED')
        if any(r['classification']=='UNKNOWN' for r in report.get('rows',[])):return Observation('UNKNOWN',detail='LOCAL_HISTORICAL_EVIDENCE_UNRESOLVED')
        try:suite=selected_suite(action,report)
        except ValueError:return Observation('UNKNOWN',detail='LOCAL_TARGETED_SUITE_UNADMITTED')
        deadline=intent.get('io_deadline_monotonic',time.monotonic()+30); budget=deadline-time.monotonic()
        if budget<=0:return Observation('UNKNOWN',detail='LOCAL_TEST_BUDGET_EXHAUSTED')
        start=time.monotonic()
        from cu40_next_preflight import validate_test_argv
        argv=[sys.executable,'-m','unittest','-v',*suite]
        try:preflight=validate_test_argv(argv,base,suite,allowed)
        except (ValueError,RuntimeError,OSError) as exc:
            from cu40_next_preflight import classify_preflight
            category=classify_preflight(exc)
            report={'operation_id':intent['id'],'action_digest':digest(action),'source':before,'suite':suite,'diagnostic_category':category,'dispatch_attempted':False}
            ref=publish(intent,'preflight-rejected.json',json.dumps(report,sort_keys=True).encode())
            if category in ('SYNTAX_ERROR','CLI_SELECTOR_UNVERIFIED','PRE_SEND_INPUT_OR_EVIDENCE_INVALID'):
                return verified_failure(action,intent,ref,digest(before),'LOCAL_TARGETED_PREFLIGHT_REJECTED:'+category,category='INPUT_REJECTED')
            return Observation('UNKNOWN',ref,digest(before),'LOCAL_TARGETED_PREFLIGHT_UNVERIFIED:'+category)
        budget=min(35,deadline-time.monotonic())
        if budget<=0:return Observation('UNKNOWN',detail='LOCAL_TEST_BUDGET_EXHAUSTED')
        try:run=subprocess.run(argv,cwd=base,capture_output=True,timeout=budget)
        except subprocess.TimeoutExpired as exc:
            partial=(exc.stdout or b'')+(exc.stderr or b'')
            ref=publish(intent,'timeout.txt',partial)
            proof={'operation_id':intent['id'],'action_digest':digest(action),'impact_operation_id':report['operation_id'],'source':before,'suite':suite,'log':ref,'elapsed_seconds':round(time.monotonic()-start,6),'timed_out':True,'preflight':preflight}
            publish(intent,'timeout-proof.json',json.dumps(proof,sort_keys=True).encode())
            return Observation('UNKNOWN',ref,digest(before),'LOCAL_TARGETED_TEST_TIMEOUT',proof)
        ref=publish(intent,'tests.txt',run.stdout+run.stderr);after=source()
        if before!=after:return Observation('UNKNOWN',evidence=ref,revision=digest(before),detail='LOCAL_SOURCE_CHANGED_DURING_TEST')
        proof={'operation_id':intent['id'],'action_digest':digest(action),'impact_operation_id':report['operation_id'],'source':before,'suite':suite,'exit':run.returncode,'elapsed_seconds':round(time.monotonic()-start,6),'log':ref,'preflight':preflight}
        log=(run.stdout+run.stderr).decode('utf-8',errors='replace');match=re.search(r'Ran (\d+) tests? in ',log)
        proof['tests_run']=int(match.group(1)) if match else None
        publish(intent,'tests-proof.json',json.dumps(proof,sort_keys=True,ensure_ascii=False).encode())
        if run.returncode:return verified_failure(action,intent,ref,digest(before),'ACTUAL_LOCAL_TARGETED_REGRESSION_FAILED')
        skipped=verified_skip_count(log)
        if skipped:return verified_failure(action,intent,ref,digest(before),'LOCAL_TARGETED_TESTS_SKIPPED:'+str(skipped),category='VERIFIED_OBSERVATION_FAILED')
        if not match or int(match.group(1))<=0 or ' ... skipped ' in log or not re.search(r'(?m)^OK$',log):return Observation('UNKNOWN',ref,digest(before),'LOCAL_TARGETED_TEST_COVERAGE_UNVERIFIED')
        return Observation('OBSERVED',ref,digest(before),'ACTUAL_LOCAL_TARGETED_REGRESSION_PASS_NOT_FORMAL_ACCEPTANCE',proof)
    def shard_correlation(action,intent):
        snapshot=read_snapshot(); observations=snapshot['observations']; before=source()
        parents=action.get('depends_on',[])
        if not isinstance(parents,list) or len(parents)<2 or len(set(parents))!=len(parents):raise ValueError('SHARD_PARENT_MAPPING_INVALID')
        mapped=snapshot['goal']['actions']; intents=snapshot['intents']; tested=[]; coverage=set(); impact_id=None; total=0
        for name in parents:
            obs=observations[name]; a=mapped[name]; i=intents[name]
            if (a.get('runtime_route')!='local_targeted_tests' or 'test_shard' not in a or obs.get('kind')!='OBSERVED'
                    or obs.get('id')!=i.get('id') or i.get('payload_digest')!=digest(a)):
                raise ValueError('SHARD_PARENT_NOT_VERIFIED')
            recovered=recover_record(a,i,'tests-proof.json'); proof=obs.get('progress',{})
            if (recovered.kind!='OBSERVED' or recovered.evidence!=obs.get('evidence') or recovered.progress!=proof
                    or proof.get('source')!=before or proof.get('exit')!=0):raise ValueError('SHARD_ORIGINAL_MISMATCH')
            if impact_id is None:impact_id=proof['impact_operation_id']
            if impact_id!=proof['impact_operation_id'] or coverage.intersection(proof['suite']):raise ValueError('SHARD_OVERLAP_OR_IMPACT_MISMATCH')
            coverage.update(proof['suite']); total+=proof['tests_run']; tested.append({'operation_id':i['id'],'log':obs['evidence'],'suite':proof['suite'],'tests_run':proof['tests_run']})
        impacts=[(n,v) for n,v in observations.items() if v.get('id')==impact_id and v.get('kind')=='OBSERVED']
        if len(impacts)!=1:raise ValueError('SHARD_IMPACT_UNAVAILABLE')
        n,impact_record=impacts[0]; report=impact_record['progress']; recovered=recover_record(mapped[n],intents[n],'impact.json')
        if (recovered.kind!='OBSERVED' or recovered.evidence!=impact_record['evidence'] or recovered.progress!=report
                or report.get('source')!=before or coverage!=set(report['selected_tests'])):raise ValueError('SHARD_COVERAGE_OR_IMPACT_MISMATCH')
        rows=[];unresolved=[]
        for row in report['rows']:
            classification=row['classification']
            status='REUSED_UNCHANGED' if classification=='REUSABLE' else ('REVALIDATED_LOCAL' if classification in ('REVIEW_REQUIRED','DEPENDENCY_APPLICABILITY_UNKNOWN') and row.get('suite') and all(any(t==parent or t.startswith(parent+'.') for parent in coverage) for t in row['suite']) else 'UNRESOLVED')
            if status=='UNRESOLVED':unresolved.append(row['action'])
            rows.append({'action':row['action'],'original_operation_id':row['operation_id'],'original_classification':classification,'current_applicability':status})
        return {'scope':'LOCAL_REVALIDATION_NOT_FORMAL_ACCEPTANCE','source':before,'operation_id':intent['id'],'action_digest':digest(action),'impact_operation_id':impact_id,'test_shards':tested,'tests_run':total,'rows':rows,'unresolved_actions':unresolved}
    def correlate(action,intent):
        if action.get('sharded_revalidation') is True:
            try:final=shard_correlation(action,intent)
            except (OSError,ValueError,KeyError,TypeError):return Observation('UNKNOWN',detail='LOCAL_SHARD_CORRELATION_UNVERIFIED')
            ref=publish(intent,'revalidation.json',json.dumps(final,sort_keys=True,ensure_ascii=False).encode())
            return Observation('UNKNOWN' if final['unresolved_actions'] else 'OBSERVED',ref,digest(final['source']),'LOCAL_REVALIDATION_UNRESOLVED' if final['unresolved_actions'] else 'ACTUAL_LOCAL_EVIDENCE_REVALIDATION_CORRELATED',final)
        snapshot=read_snapshot();observations=snapshot['observations'];parents=action.get('depends_on',[])
        tests=[observations[n] for n in parents if observations.get(n,{}).get('detail','').removeprefix('READ_REOBSERVED:')=='ACTUAL_LOCAL_TARGETED_REGRESSION_PASS_NOT_FORMAL_ACCEPTANCE']
        if len(tests)!=1:return Observation('UNKNOWN',detail='LOCAL_REVALIDATION_TEST_RECEIPT_UNAVAILABLE')
        tested=tests[0];proof=tested.get('progress',{});before=source()
        impacts=[v for v in observations.values() if v.get('id')==proof.get('impact_operation_id') and v.get('detail','').removeprefix('READ_REOBSERVED:')=='ACTUAL_LOCAL_EVIDENCE_IMPACT_ANALYSIS']
        if len(impacts)!=1:return Observation('UNKNOWN',detail='LOCAL_REVALIDATION_IMPACT_UNAVAILABLE')
        impact_record=impacts[0];report=impact_record.get('progress',{})
        if proof.get('source')!=before or report.get('source')!=before or proof.get('exit')!=0 or set(proof.get('suite',[]))!=set(report.get('selected_tests',[])):
            return Observation('UNKNOWN',detail='LOCAL_REVALIDATION_SOURCE_OR_SUITE_MISMATCH')
        test_log=out/(tested['id']+'-tests.txt');impact_file=out/(impact_record['id']+'-impact.json')
        if (not test_log.is_file() or test_log.is_symlink() or not impact_file.is_file() or impact_file.is_symlink()):return Observation('UNKNOWN',detail='LOCAL_REVALIDATION_ORIGINALS_UNAVAILABLE')
        raw=test_log.read_bytes();raw_impact=impact_file.read_bytes()
        if ('isolated-sha256:'+hashlib.sha256(raw).hexdigest()!=tested['evidence'] or proof.get('log')!=tested['evidence']
                or 'isolated-sha256:'+hashlib.sha256(raw_impact).hexdigest()!=impact_record['evidence'] or (impact_projection(json.loads(raw_impact),impact_record['evidence']) if report.get('detail_storage')=='ORIGINAL_RECEIPT' else json.loads(raw_impact))!=report):
            return Observation('UNKNOWN',detail='LOCAL_REVALIDATION_ORIGINAL_DIGEST_MISMATCH')
        # unittest returns zero even for all-skipped/zero-test runs. Local
        # proof requires actual tests and no skipped cases in this selected suite.
        log=raw.decode('utf-8',errors='replace');match=re.search(r'Ran (\d+) tests? in ',log)
        if not match or int(match.group(1))<=0 or int(match.group(1))!=proof.get('tests_run') or re.search(r'(?m)^OK \(skipped=',log) or ' ... skipped ' in log:
            return Observation('UNKNOWN',detail='LOCAL_REVALIDATION_TEST_COVERAGE_UNVERIFIED')
        rows=[];unresolved=[];selected=set(proof['suite'])
        for row in report['rows']:
            classification=row['classification']
            status='REUSED_UNCHANGED' if classification=='REUSABLE' else ('REVALIDATED_LOCAL' if classification in ('REVIEW_REQUIRED','DEPENDENCY_APPLICABILITY_UNKNOWN') and row.get('suite') and all(any(t==parent or t.startswith(parent+'.') for parent in selected) for t in row['suite']) else 'UNRESOLVED')
            if status=='UNRESOLVED':unresolved.append(row['action'])
            rows.append({'action':row['action'],'original_operation_id':row['operation_id'],'original_classification':classification,'current_applicability':status})
        final={'scope':'LOCAL_REVALIDATION_NOT_FORMAL_ACCEPTANCE','source':before,'operation_id':intent['id'],'action_digest':digest(action),'impact_operation_id':impact_record['id'],'test_operation_id':tested['id'],'test_log':tested['evidence'],'tests_run':int(match.group(1)),'rows':rows,'unresolved_actions':unresolved}
        ref=publish(intent,'revalidation.json',json.dumps(final,sort_keys=True,ensure_ascii=False).encode())
        if unresolved:return Observation('UNKNOWN',ref,digest(before),'LOCAL_REVALIDATION_UNRESOLVED',final)
        return Observation('OBSERVED',ref,digest(before),'ACTUAL_LOCAL_EVIDENCE_REVALIDATION_CORRELATED',final)
    def recover_record(action,intent,kind):
        # Recovery is receipt read-only: a killed process must not rerun the
        # tests or publish an invented observation. Original action and source
        # must match, including source changes during an interrupted run.
        identifier=intent['id']
        if not re.fullmatch(r'next-[0-9a-f]{32}',identifier):return Observation('UNKNOWN',detail='LOCAL_OPERATION_ID_INVALID')
        try:
            path=out/(identifier+'-'+kind)
            if path.is_symlink() or not path.is_file():raise ValueError('RECEIPT_UNAVAILABLE')
            raw=path.read_bytes(); proof=json.loads(raw); before=source()
            if proof.get('operation_id')!=identifier or proof.get('action_digest')!=digest(action):raise ValueError('RECEIPT_BINDING_MISMATCH')
            historical=proof.get('source')!=before
            # Only a previously recorded UNKNOWN skip receipt can become a
            # historical negative on a changed source. Never reuse it as PASS.
            if historical and kind not in ('tests-proof.json','timeout-proof.json'):raise ValueError('RECEIPT_BINDING_MISMATCH')
            ref='isolated-sha256:'+hashlib.sha256(raw).hexdigest()
            if kind=='impact.json':
                if proof.get('scope')!='LOCAL_IMPACT_ANALYSIS_NOT_FORMAL_ACCEPTANCE' or not set(proof['selected_tests'])<=allowed:raise ValueError('IMPACT_RECEIPT_INVALID')
                detail='ACTUAL_LOCAL_EVIDENCE_IMPACT_ANALYSIS'
            elif kind=='preflight-rejected.json':
                parents=[read_snapshot()['observations'].get(n,{}) for n in action.get('depends_on',[])]
                impacts=[v for v in parents if v.get('kind')=='OBSERVED' and v.get('detail','').removeprefix('READ_REOBSERVED:')=='ACTUAL_LOCAL_EVIDENCE_IMPACT_ANALYSIS']
                if (len(impacts)!=1 or impacts[0].get('progress',{}).get('source')!=before
                        or selected_suite(action,impacts[0].get('progress',{}))!=proof.get('suite')
                        or proof.get('dispatch_attempted') is not False or not set(proof.get('suite',[]))<=allowed):raise ValueError('PREFLIGHT_RECEIPT_INVALID')
                category=proof.get('diagnostic_category')
                if category in ('SYNTAX_ERROR','CLI_SELECTOR_UNVERIFIED','PRE_SEND_INPUT_OR_EVIDENCE_INVALID'):
                    return verified_failure(action,intent,ref,digest(before),'LOCAL_TARGETED_PREFLIGHT_REJECTED:'+category,category='INPUT_REJECTED')
                if category not in ('DEPENDENCY_OR_VALIDATOR_UNAVAILABLE','UNKNOWN','TARGET_CONTRACT_UNVERIFIED'):raise ValueError('PREFLIGHT_RECEIPT_INVALID')
                return Observation('UNKNOWN',ref,digest(before),'LOCAL_TARGETED_PREFLIGHT_UNVERIFIED:'+category)
            elif kind=='timeout-proof.json':
                log=out/(identifier+'-timeout.txt')
                if log.is_symlink() or not log.is_file():raise ValueError('TIMEOUT_LOG_UNAVAILABLE')
                ref='isolated-sha256:'+hashlib.sha256(log.read_bytes()).hexdigest()
                parents=[read_snapshot()['observations'].get(n,{}) for n in action.get('depends_on',[])]
                impacts=[v for v in parents if v.get('id')==proof.get('impact_operation_id') and v.get('kind')=='OBSERVED']
                if (proof.get('timed_out') is not True or proof.get('log')!=ref or not proof.get('suite') or not set(proof['suite'])<=allowed
                        or len(impacts)!=1 or impacts[0].get('progress',{}).get('source')!=proof.get('source')
                        or selected_suite(action,impacts[0].get('progress',{}))!=proof['suite']):raise ValueError('TIMEOUT_RECEIPT_INVALID')
                return Observation('UNKNOWN',ref,digest(proof['source']),'LOCAL_TARGETED_TEST_TIMEOUT',proof)
            elif kind=='tests-proof.json':
                log=out/(identifier+'-tests.txt')
                if log.is_symlink() or not log.is_file():raise ValueError('TEST_LOG_UNAVAILABLE')
                rawlog=log.read_bytes();ref='isolated-sha256:'+hashlib.sha256(rawlog).hexdigest(); text=rawlog.decode('utf-8',errors='replace'); match=re.search(r'Ran (\d+) tests? in ',text)
                parents=[read_snapshot()['observations'].get(n,{}) for n in action.get('depends_on',[])]
                impacts=[v for v in parents if v.get('id')==proof.get('impact_operation_id') and v.get('kind')=='OBSERVED']
                if len(impacts)!=1 or impacts[0].get('progress',{}).get('source')!=proof.get('source') or selected_suite(action,impacts[0].get('progress',{}))!=proof.get('suite'):raise ValueError('TEST_IMPACT_BINDING_INVALID')
                if proof.get('log')!=ref or type(proof.get('exit')) is not int or not set(proof.get('suite',[]))<=allowed or (int(match.group(1)) if match else None)!=proof.get('tests_run'):raise ValueError('TEST_RECEIPT_INVALID')
                skipped=verified_skip_count(text) if proof['exit']==0 else 0
                if historical:
                    prior=read_snapshot()['observations'].get(intent['action'],{})
                    if (not skipped or prior.get('id')!=identifier or prior.get('kind')!='UNKNOWN'
                            or prior.get('detail')!='LOCAL_TARGETED_TEST_COVERAGE_UNVERIFIED'
                            or prior.get('evidence')!=ref or prior.get('revision')!=digest(proof['source'])):
                        raise ValueError('RECEIPT_BINDING_MISMATCH')
                if skipped:return verified_failure(action,intent,ref,digest(proof['source']),'LOCAL_TARGETED_TESTS_SKIPPED:'+str(skipped),category='VERIFIED_OBSERVATION_FAILED')
                if proof['exit']!=0:
                    # The original negative result is just as important as a
                    # positive receipt. Re-bind it, never launch another test.
                    if not re.search(r'(?m)^FAILED \(',text):raise ValueError('TEST_FAILURE_RECEIPT_UNVERIFIED')
                    return verified_failure(action,intent,ref,digest(before),'ACTUAL_LOCAL_TARGETED_REGRESSION_FAILED')
                if not match or int(match.group(1))<=0 or ' ... skipped ' in text or not re.search(r'(?m)^OK$',text):return Observation('UNKNOWN',ref,digest(before),'LOCAL_TARGETED_TEST_COVERAGE_UNVERIFIED')
                detail='ACTUAL_LOCAL_TARGETED_REGRESSION_PASS_NOT_FORMAL_ACCEPTANCE'
            else:
                if proof.get('scope')!='LOCAL_REVALIDATION_NOT_FORMAL_ACCEPTANCE' or proof.get('unresolved_actions'):raise ValueError('CORRELATION_RECEIPT_INVALID')
                if action.get('sharded_revalidation') is True:
                    if shard_correlation(action,intent)!=proof:raise ValueError('SHARD_CORRELATION_RECEIPT_INVALID')
                    return Observation('OBSERVED',ref,digest(before),'ACTUAL_LOCAL_EVIDENCE_REVALIDATION_CORRELATED',proof)
                snap=read_snapshot(); tests=[snap['observations'].get(n,{}) for n in action.get('depends_on',[])]
                tests=[v for v in tests if v.get('id')==proof.get('test_operation_id') and v.get('kind')=='OBSERVED']
                impacts=[v for v in snap['observations'].values() if v.get('id')==proof.get('impact_operation_id') and v.get('kind')=='OBSERVED']
                if len(tests)!=1 or len(impacts)!=1 or tests[0].get('evidence')!=proof.get('test_log') or tests[0].get('progress',{}).get('source')!=before or impacts[0].get('progress',{}).get('source')!=before:raise ValueError('CORRELATION_PARENT_BINDING_INVALID')
                for v,suffix in ((tests[0],'-tests.txt'),(impacts[0],'-impact.json')):
                    original=out/(v['id']+suffix)
                    if original.is_symlink() or not original.is_file() or 'isolated-sha256:'+hashlib.sha256(original.read_bytes()).hexdigest()!=v['evidence']:raise ValueError('CORRELATION_PARENT_ORIGINAL_INVALID')
                detail='ACTUAL_LOCAL_EVIDENCE_REVALIDATION_CORRELATED'
            return Observation('OBSERVED',ref,digest(before),detail,impact_projection(proof,ref) if kind=='impact.json' else proof)
        except (OSError,ValueError,KeyError,TypeError):return Observation('UNKNOWN',detail='LOCAL_ORIGINAL_RECEIPT_UNAVAILABLE_OR_CHANGED')
    return {'local_evidence_impact':Route(impact,recover=lambda a,i:recover_record(a,i,'impact.json')),
            'local_targeted_tests':Route(targeted,recover=lambda a,i:recover_record(a,i,'preflight-rejected.json' if (out/(i['id']+'-preflight-rejected.json')).is_file() else ('timeout-proof.json' if (out/(i['id']+'-timeout-proof.json')).is_file() else 'tests-proof.json'))),
            'local_revalidation_reconcile':Route(correlate,recover=lambda a,i:recover_record(a,i,'revalidation.json'))}


def isolated_test_candidate_verifier(root,evidence_root,*,allowed_tests,source_paths):
    """Generic independent local evaluator: exact candidate hash and trusted suite.

    Only for isolated development; the installed source/test allowlist owns
    execution, not the candidate. No arbitrary command or formal acceptance.
    """
    import hashlib,json,sys,time,subprocess,os
    from pathlib import Path
    base=Path(root).resolve(strict=True);out=Path(evidence_root).resolve(strict=True)
    if not out.is_relative_to(base) or out==base:raise ValueError('LOCAL_EVIDENCE_ROOT_INVALID')
    allowed=set(allowed_tests);paths=tuple(source_paths)
    module_roots=(base,base/'scripts') if (base/'scripts').is_dir() else (base,)
    def hashes():
        result={}
        for name in paths:
            p=base/name
            if p.resolve(strict=True)!=p or not p.is_relative_to(base) or not p.is_file():raise ValueError('LOCAL_SOURCE_PATH_INVALID')
            result[name]=hashlib.sha256(p.read_bytes()).hexdigest()
        return result
    def verify(action,intent,candidate):
        suite=action.get('expected_tests',[]);before=hashes()
        if not suite or not set(suite)<=allowed or candidate!={'files':before}:return Observation('UNKNOWN',detail='LOCAL_TEST_SUITE_OR_CANDIDATE_DIGEST_UNVERIFIED')
        identifier=intent['id']
        if not re.fullmatch(r'next-[0-9a-f]{32}',identifier):return Observation('UNKNOWN',detail='LOCAL_OPERATION_ID_INVALID')
        log=out/(identifier+'-candidate.txt');proof_file=out/(identifier+'-candidate.json')
        if log.exists() or proof_file.exists():
            # Re-observe a completed local receipt rather than blindly rerunning
            # a test after a settlement interruption. Incomplete receipt is unknown.
            try:
                info=json.loads(proof_file.read_text());raw=log.read_bytes();ref='isolated-sha256:'+hashlib.sha256(raw).hexdigest()
                if info['operation_id']!=identifier or info['source']!=before or info['suite']!=suite or info['log']!=ref or ('action_digest' in info and info['action_digest']!=digest(action)):return Observation('UNKNOWN',detail='LOCAL_CANDIDATE_RECEIPT_MISMATCH')
            except (ValueError,KeyError,OSError,TypeError):return Observation('UNKNOWN',detail='LOCAL_CANDIDATE_RECEIPT_INCOMPLETE')
        else:
            start=time.monotonic();budget=min(35,intent.get('io_deadline_monotonic',start+35)-start)
            if budget<=0:return Observation('UNKNOWN',detail='LOCAL_TEST_BUDGET_EXHAUSTED')
            from cu40_next_preflight import validate_test_argv
            argv=[sys.executable,'-m','unittest','-v',*suite]
            try:preflight=validate_test_argv(argv,base,suite,allowed,module_roots=module_roots)
            except (ValueError,RuntimeError,OSError) as exc:
                from cu40_next_preflight import classify_preflight
                category=classify_preflight(exc)
                report={'operation_id':identifier,'action_digest':digest(action),'source':before,'suite':suite,'diagnostic_category':category,'dispatch_attempted':False}
                raw=json.dumps(report,sort_keys=True).encode(); ref='isolated-sha256:'+hashlib.sha256(raw).hexdigest()
                rejected=out/(identifier+'-preflight-rejected.json')
                if rejected.exists():
                    if rejected.read_bytes()!=raw:return Observation('UNKNOWN',detail='LOCAL_PREFLIGHT_ORIGINAL_RECEIPT_MISMATCH')
                else:
                    with rejected.open('xb') as f:f.write(raw)
                if category in ('SYNTAX_ERROR','CLI_SELECTOR_UNVERIFIED','PRE_SEND_INPUT_OR_EVIDENCE_INVALID'):
                    return verified_failure(action,intent,ref,digest(before),'LOCAL_CANDIDATE_PREFLIGHT_REJECTED:'+category,category='INPUT_REJECTED')
                return Observation('UNKNOWN',ref,digest(before),'LOCAL_CANDIDATE_PREFLIGHT_UNVERIFIED:'+category)
            budget=min(35,intent.get('io_deadline_monotonic',start+35)-time.monotonic())
            if budget<=0:return Observation('UNKNOWN',detail='LOCAL_TEST_BUDGET_EXHAUSTED')
            # Match the statically verified import roots exactly; do not inherit
            # a caller-controlled PYTHONPATH or a different module location.
            env={**os.environ,'PYTHONPATH':os.pathsep.join(map(str,module_roots)),'PYTHONDONTWRITEBYTECODE':'1','PYTHONNOUSERSITE':'1'}
            try:run=subprocess.run(argv,cwd=base,capture_output=True,timeout=budget,env=env)
            except subprocess.TimeoutExpired as exc:
                raw=(exc.stdout or b'')+(exc.stderr or b'');ref='isolated-sha256:'+hashlib.sha256(raw).hexdigest()
                info={'operation_id':identifier,'action_digest':digest(action),'source':before,'suite':suite,'exit':None,'timed_out':True,'elapsed_seconds':round(time.monotonic()-start,6),'log':ref,'preflight':preflight}
                with log.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
                with proof_file.open('x') as f:json.dump(info,f,ensure_ascii=False,sort_keys=True);f.flush();os.fsync(f.fileno())
                return Observation('UNKNOWN',ref,digest(before),'LOCAL_CANDIDATE_TEST_TIMEOUT',info)
            raw=run.stdout+run.stderr;ref='isolated-sha256:'+hashlib.sha256(raw).hexdigest()
            if before!=hashes():return Observation('UNKNOWN',evidence=ref,revision=digest(before),detail='LOCAL_SOURCE_CHANGED_DURING_TEST')
            info={'operation_id':identifier,'source':before,'suite':suite,'exit':run.returncode,'elapsed_seconds':round(time.monotonic()-start,6),'log':ref,'preflight':preflight}
            with log.open('xb') as f:f.write(raw)
            with proof_file.open('x') as f:json.dump(info,f,ensure_ascii=False,sort_keys=True)
        if info.get('timed_out') is True:
            if info.get('exit') is not None or info.get('action_digest')!=digest(action):return Observation('UNKNOWN',detail='LOCAL_CANDIDATE_RECEIPT_MISMATCH')
            return Observation('UNKNOWN',ref,digest(before),'LOCAL_CANDIDATE_TEST_TIMEOUT',info)
        if type(info.get('exit')) is not int:return Observation('UNKNOWN',detail='LOCAL_CANDIDATE_RECEIPT_MISMATCH')
        if info['exit']!=0:return verified_failure(action,intent,ref,digest(before),'ACTUAL_LOCAL_CANDIDATE_REGRESSION_FAILED')
        text=raw.decode('utf-8',errors='replace');match=re.search(r'Ran (\d+) tests? in ',text)
        skipped=verified_skip_count(text)
        if skipped:return verified_failure(action,intent,ref,digest(before),'LOCAL_CANDIDATE_TESTS_SKIPPED:'+str(skipped),category='VERIFIED_OBSERVATION_FAILED')
        if not match or int(match.group(1))<=0 or ' ... skipped ' in text or not re.search(r'(?m)^OK$',text):
            return Observation('UNKNOWN',ref,digest(before),'LOCAL_CANDIDATE_TEST_COVERAGE_UNVERIFIED')
        return Observation('OBSERVED',ref,digest(before),'ACTUAL_LOCAL_CANDIDATE_REGRESSION_PASS_NOT_FORMAL_ACCEPTANCE',info)
    return verify,hashes


def reviewed_continuation_catalog(read_actions):
    """Connect an owner-reviewed plan delta to the existing replan/advance path.

    The supplied reader is a trusted composition capability, not an input flag
    or executable command from a GPT packet. The original Goal remains the sole
    state. Only new read-only operations whose prerequisites are observed are
    eligible for automatic addition. The Runtime still validates all mappings.
    Other changes (including writes and retirement) require explicit replan.
    """
    from copy import deepcopy
    if not callable(read_actions):raise ValueError('CONTINUATION_CATALOG_READER_REQUIRED')
    def select(snapshot,review):
        if (review.get('goal_identity')!=snapshot.get('goal_identity') or review.get('snapshot_revision')!=snapshot.get('revision')
                or snapshot.get('phase')!='ACTIVE'):raise ValueError('CONTINUATION_REVIEW_STALE')
        entries=read_actions(deepcopy(snapshot),deepcopy(review))
        if not isinstance(entries,dict):raise ValueError('CONTINUATION_CATALOG_INVALID')
        goal=snapshot['goal']; completed=set(snapshot['turn'].get('completed_actions',[])); existing=set(goal['actions']);
        missing=set(review.get('missing_requirements',[])); add={}; refs=[]
        for name,item in entries.items():
            if name in existing:continue  # Never rename/repeat a settled or pending operation.
            if not isinstance(item,dict) or set(item)!={'action','evidence'}:raise ValueError('CONTINUATION_CATALOG_ENTRY_INVALID')
            action=item['action']; evidence=item['evidence']; req=set(action.get('requirements',[])); deps=set(action.get('depends_on',[]))
            if (not req or not req<=set(goal['requirements']) or not isinstance(evidence,str) or not evidence.strip()
                    or action.get('owner_current')!=snapshot['owner_current'] or action.get('intent')!=goal['scope']['intent']
                    or action.get('effect')!='observe'):raise ValueError('CONTINUATION_CATALOG_SCOPE_INVALID')
            if not req&missing or not deps<=completed:continue
            if any(snapshot['observations'].get(d,{}).get('kind')!='OBSERVED' for d in deps):continue
            add[name]=deepcopy(action);refs.append(evidence)
        if not add:return None
        return {'add_actions':add,'retire_actions':[],'reason':'Formal plan review found independent unfinished evidence-bound work',
                'evidence':'; '.join(dict.fromkeys(refs))}
    return select


def replan_stale_local_evidence(snapshot,review,current_source):
    """Refresh an observed local evidence chain without replaying completed work.

    Reuses the existing mapped impact -> test -> correlation responsibilities.
    Only unstarted descendants are rebound. The original pending IDs, completed
    proof/history and owner scope are retained. No remote admission is inferred.
    """
    from copy import deepcopy
    if (review.get('snapshot_revision')!=snapshot.get('revision') or review.get('goal_identity')!=snapshot.get('goal_identity')
            or snapshot.get('phase')!='ACTIVE' or not isinstance(current_source,dict) or not current_source):return None
    actions=snapshot['goal']['actions'];obs=snapshot['observations'];intents=snapshot['intents']
    retired={name for e in snapshot['mapping_history'] for name in e['retired']};completed=set(snapshot['turn'].get('completed_actions',[]))
    by_id={o['id']:name for name,o in obs.items() if o.get('id')}
    for ref in dict.fromkeys(g.get('evidence_action') for g in review.get('current_evidence_gaps',[]) if g.get('reason')=='CURRENT_EVIDENCE_REVALIDATION_REQUIRED'):
        old=obs.get(ref,{});proof=old.get('progress',{})
        if (ref not in completed or old.get('kind')!='OBSERVED' or proof.get('scope')!='LOCAL_REVALIDATION_NOT_FORMAL_ACCEPTANCE' or not isinstance(proof.get('source'),dict) or proof['source']==current_source):continue
        impact=by_id.get(proof.get('impact_operation_id'));tested=by_id.get(proof.get('test_operation_id'))
        chain=(impact,tested,ref)
        if not all(n in completed and n in actions and actions[n].get('effect')=='observe' and obs[n].get('kind')=='OBSERVED' for n in chain):continue
        if tuple(actions[n].get('runtime_route') for n in chain)!=('local_evidence_impact','local_targeted_tests','local_revalidation_reconcile'):continue
        suffix=digest(current_source)[:16]
        fresh={n:n.split('-source-')[0]+'-source-'+suffix for n in chain}
        if set(fresh.values())&set(actions):continue  # same source condition is not a new method
        # All active unstarted users of the stale proof, and their transitive
        # consumers, must move together. Started/unknown descendants cannot be replayed.
        aliases={n:n.split('-source-')[0]+'-source-'+suffix for n,a in actions.items()
                 if n not in retired|completed and ref in a.get('current_evidence_dependencies',[])}
        if not aliases or set(aliases)&set(intents):continue
        while True:
            next_names={n:n.split('-source-')[0]+'-source-'+suffix for n,a in actions.items()
                        if n not in retired|completed|set(aliases) and set(a.get('depends_on',[]))&set(aliases)}
            if not next_names:break
            aliases.update(next_names)
        if set(aliases)&set(intents) or set(aliases.values())&set(actions):continue
        rename={**fresh,**aliases};add={}
        for n,new in rename.items():
            a=deepcopy(actions[n]);a['depends_on']=[rename.get(d,d) for d in a['depends_on']]
            if 'current_evidence_dependencies' in a:a['current_evidence_dependencies']=[rename.get(d,d) for d in a['current_evidence_dependencies']]
            if n in fresh:a['description']='Revalidate changed source using original mapped evidence responsibility: '+actions[n]['description']
            add[new]=a
        return {'add_actions':add,'retire_actions':list(aliases),'reason':'Observed current source differs from original local applicability proof; revalidate exact mapped chain and rebind only unstarted downstream work',
                'evidence':old['evidence']+' / current-source-sha256:'+digest(current_source)}
    # A failed targeted suite has no successful correlation to reopen. Use
    # the original observed impact and terminal failure, and only retry after
    # the exact source condition changes. Keep all old operation IDs/history.
    for ref in dict.fromkeys(g.get('evidence_action') for g in review.get('current_evidence_gaps',[]) if g.get('reason')=='CURRENT_EVIDENCE_REVALIDATION_REQUIRED'):
        if ref not in actions or ref in retired or ref in intents or actions[ref].get('runtime_route')!='local_revalidation_reconcile':continue
        recoverable=[n for n in actions[ref]['depends_on'] if n not in retired and (obs.get(n,{}).get('kind')=='FAILED' or n not in intents) and actions[n].get('runtime_route')=='local_targeted_tests']
        if len(recoverable)!=1:continue
        tested=recoverable[0]; impacts=[n for n in actions[tested]['depends_on'] if n in completed and obs.get(n,{}).get('kind')=='OBSERVED' and actions[n].get('runtime_route')=='local_evidence_impact']
        if len(impacts)!=1:continue
        impact=impacts[0];old_source=obs[impact].get('progress',{}).get('source')
        if not isinstance(old_source,dict) or old_source==current_source:continue
        suffix=digest(current_source)[:16]; chain=(impact,tested,ref)
        rename={n:n.split('-source-')[0]+'-source-'+suffix for n in chain}; retire={tested,ref}
        while True:
            more={n for n,a in actions.items() if n not in retired|retire|completed and (set(a.get('depends_on',[]))|set(a.get('current_evidence_dependencies',[])))&retire}
            if not more:break
            retire.update(more)
        if (retire-{tested})&set(intents):continue
        rename.update({n:n.split('-source-')[0]+'-source-'+suffix for n in retire-{tested,ref}})
        if set(rename.values())&set(actions) or len(set(rename.values()))!=len(rename):continue
        add={}
        for n,new in rename.items():
            a=deepcopy(actions[n]);a['depends_on']=[rename.get(d,d) for d in a['depends_on']]
            if 'current_evidence_dependencies' in a:a['current_evidence_dependencies']=[rename.get(d,d) for d in a['current_evidence_dependencies']]
            if n in chain:a['description']='Changed-source recovery after terminal targeted failure: '+actions[n]['description']
            add[new]=a
        return {'add_actions':add,'retire_actions':sorted(retire),'reason':'Targeted regression failed or is unstarted, exact impact source changed; recover via new mapped chain, preserve prior operation and pending IDs','evidence':obs.get(tested,obs[impact])['evidence']+' / current-source-sha256:'+digest(current_source)}
    return None


def host_contract_reader(api=None):
    """Read and verify current main's Host contract before new dispatch only.
    This cannot grant branch, Host, or effect authorization. Original receipt
    recovery continues to use the original request commit, never current main.
    """
    import base64,hashlib,json,time,subprocess
    from pathlib import Path
    from scripts.chat_cu_continuation import api_read
    from scripts.servercore_bounded_host_gateway_send import DEFAULT_CONTRACT
    from cu40_next_preflight import result_contract_compatibility
    owner='G-ACE-inc/server-core'; path='operations/github-project-bounded-host.json'
    def read(action,intent):
        call=api or (lambda p:api_read(p,run=bounded_gh_runner(intent.get('io_deadline_monotonic',time.monotonic()+20))))
        try:ref=call(f'repos/{owner}/git/ref/heads/main')
        except (subprocess.SubprocessError,OSError):raise ValueError('HOST_CURRENT_CONTRACT_READ_UNAVAILABLE') from None
        revision=ref['object']['sha']
        if not SHA.fullmatch(str(revision)) or ref.get('ref')!='refs/heads/main' or ref['object'].get('type')!='commit':raise ValueError('HOST_CURRENT_CONTRACT_REF_INVALID')
        try:response=call(f'repos/{owner}/contents/{path}?ref={revision}')
        except (subprocess.SubprocessError,OSError):raise ValueError('HOST_CURRENT_CONTRACT_READ_UNAVAILABLE') from None
        if response.get('path')!=path or response.get('encoding')!='base64' or response.get('type')!='file' or not SHA.fullmatch(str(response.get('sha',''))):raise ValueError('HOST_CURRENT_CONTRACT_RESPONSE_INVALID')
        raw=base64.b64decode(''.join(response['content'].split()),validate=True)
        blob=hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()
        if len(raw)>262144 or blob!=response['sha'] or response.get('size')!=len(raw):raise ValueError('HOST_CURRENT_CONTRACT_BLOB_MISMATCH')
        proof=result_contract_compatibility(json.loads(Path(DEFAULT_CONTRACT).read_bytes()),json.loads(raw))
        if not proof['append_only']:raise ValueError('HOST_CURRENT_CONTRACT_CHANGE_REVIEW_REQUIRED')
        return {**proof,'revision':revision,'blob':blob,'source_url':f'https://github.com/{owner}/blob/{revision}/{path}','request_id':intent['prepared_host']['request_id'],'request_sha256':intent['prepared_host']['request_sha256']}
    return read


def isolated_patch_work_reader(root, evidence_root, baseline_hashes):
    """Read independently recorded actual Git patch operations in local isolation.

    The evidence directory and immutable baseline inventory are selected by the
    owning harness, not from the GPT candidate. Never executes a patch or grants
    Host permission. Current files, original patch/log and mapped paths must agree.
    """
    import hashlib,json,subprocess
    from pathlib import Path
    from cu40_next_parallel import validate_receipt
    base=Path(root).resolve(strict=True); out=Path(evidence_root).resolve(strict=True)
    if not out.is_relative_to(base) or out==base:raise ValueError('LOCAL_WORK_EVIDENCE_ROOT_INVALID')
    pins=dict(baseline_hashes)
    def sha(raw):return hashlib.sha256(raw).hexdigest()
    def read(name):
        p=out/name
        if p.resolve(strict=True)!=p or not p.is_file() or not p.is_relative_to(out):raise ValueError('LOCAL_WORK_EVIDENCE_PATH_INVALID')
        return p.read_bytes()
    def verify(action,intent,result):
        ident=intent.get('id','')
        if result.kind!='OBSERVED' or not re.fullmatch(r'next-[0-9a-f]{32}',ident):return None
        try:
            raw=read(ident+'.json'); proof=json.loads(raw); patch=read(ident+'.patch');log=read(ident+'.log')
            if proof['command']!=['git','apply',ident+'.patch'] or proof['patch_sha256']!=sha(patch) or proof['log_sha256']!=sha(log):return None
            r={k:v for k,v in proof.items() if k not in ('patch_sha256','log_sha256','command')};r['receipt_id']=sha(raw)
            receipt=validate_receipt(r,action,intent,isolated=True)
            if receipt is None or receipt['kind'] not in ('IMPLEMENTATION_TOOL','DEBUG_TOOL'):return None
            paths=set(action['work_paths']);before={k:pins[k] for k in paths if k in pins}
            if receipt['before']!=before:return None
            for path,expected in receipt['after'].items():
                p=base/path
                if p.resolve(strict=True)!=p or not p.is_file() or not p.is_relative_to(base) or sha(p.read_bytes())!=expected:return None
            progress=result.progress or {}
            if any(progress.get('source',{}).get(k)!=v for k,v in receipt['after'].items()):return None
            patch_path=out/(ident+'.patch')
            numstat=subprocess.run(['git','apply','--numstat',str(patch_path)],cwd=base,capture_output=True,timeout=5)
            if numstat.returncode or {line.split('\t',2)[2] for line in numstat.stdout.decode().splitlines()}!=paths:return None
            check=subprocess.run(['git','apply','--reverse','--check',str(patch_path)],cwd=base,capture_output=True,timeout=5)
            return receipt if check.returncode==0 else None
        except (ValueError,KeyError,TypeError,OSError,IndexError,subprocess.SubprocessError):return None
    return verify


def native_source_effect_verifier(routes, owner_verifier=None):
    """Read back an explicitly mapped GitHub source effect, not candidate claims.

    Only mappings with an exact revision/path/blob AND required CI inventory
    use this existing read-only route. Other native effects require their own
    independently installed owner verifier; no positive generic fallback.
    """
    source=routes.get('source_blob_read'); ci=routes.get('ci_read'); zero=routes.get('zero_search_read')
    commit=routes.get('source_commit_read')
    if any(route is not None and route.effect!='observe' for route in (source,ci,zero,commit)):
        raise ValueError('NATIVE_SOURCE_READ_ONLY_REQUIRED')
    fields=('source_revision','source_path','source_blob','required_ci')
    def mutation(action,intent,candidate):
        # A mapped new source operation has a known parent and exact work
        # inventory, not a future commit SHA guessed at planning time.
        # This evaluator reads effects; it cannot authorize or execute a write.
        paths=action.get('work_paths'); expected=action.get('required_ci');base=action.get('source_revision')
        if (intent.get('payload_digest')!=digest(action) or not isinstance(base,str) or not SHA.fullmatch(base)
                or not isinstance(paths,list) or not 1<=len(paths)<=32
                or any(not isinstance(p,str) or not re.fullmatch(r'[A-Za-z0-9_./-]+',p)
                       or any(x in ('','.','..') for x in p.split('/')) for p in paths)
                or len(set(paths))!=len(paths) or not isinstance(expected,list) or not expected
                or not isinstance(candidate,dict) or set(candidate)!={'source_revision','source_files','required_ci'}):
            return Observation('UNKNOWN',detail='NATIVE_MUTATION_CANDIDATE_BINDING_MISMATCH')
        rev=candidate['source_revision'];files=candidate['source_files'];checks=candidate['required_ci']
        if (not isinstance(rev,str) or not SHA.fullmatch(rev) or rev==base
                or not isinstance(files,dict) or set(files)!=set(paths)
                or any(not isinstance(v,str) or not SHA.fullmatch(v) for v in files.values())
                or not isinstance(checks,list) or len(checks)!=len(expected)):
            return Observation('UNKNOWN',detail='NATIVE_MUTATION_CANDIDATE_BINDING_MISMATCH')
        # Run IDs and attempts are only available AFTER execution; the
        # workflow/event/job inventory is immutable in the reserved action.
        def ci_key(row,actual=False):
            required={'workflow_path','event','required_jobs'}
            if (not isinstance(row,dict) or set(row)!=(required|{'run_id','run_attempt'} if actual else required)
                    or not isinstance(row['workflow_path'],str) or not re.fullmatch(r'\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml',row['workflow_path'])
                    or row['event'] not in ('push','pull_request')
                    or not isinstance(row['required_jobs'],list) or not row['required_jobs']
                    or any(not isinstance(x,str) or not x for x in row['required_jobs'])
                    or len(set(row['required_jobs']))!=len(row['required_jobs'])):
                raise ValueError('CI inventory')
            return (row['workflow_path'],row['event'],tuple(sorted(row['required_jobs'])))
        try:
            a=[ci_key(row) for row in expected];b=[ci_key(row,True) for row in checks]
            if len(set(a))!=len(a) or sorted(a)!=sorted(b):raise ValueError('CI inventory')
        except (TypeError,ValueError,KeyError):
            return Observation('UNKNOWN',detail='NATIVE_MUTATION_CI_INVENTORY_MISMATCH')
        if commit is None or ci is None:return Observation('UNKNOWN',detail='NATIVE_MUTATION_READBACK_UNAVAILABLE')
        original=commit.run({'base_revision':base,'source_revision':rev,'source_files':files},intent)
        if original.kind!='OBSERVED' or original.revision!=rev:return original
        result=ci.run({'source_revision':rev,'required_ci':checks},intent)
        if result.kind=='FAILED':
            if result.revision==rev and result.evidence and result.detail.startswith('CI_NONPASS:'):
                return verified_failure(action,intent,result.evidence,rev,result.detail,category='VERIFIED_OBSERVATION_FAILED')
            return Observation('UNKNOWN',result.evidence,result.revision,'NATIVE_MUTATION_CI_ORIGINAL_UNVERIFIED')
        if result.kind!='OBSERVED' or result.revision!=rev:return Observation('UNKNOWN',result.evidence,result.revision,result.detail)
        return Observation('OBSERVED',original.evidence,rev,'NATIVE_PREMAPPED_MUTATION_AND_CI_READBACK',
            progress={'base_revision':base,'source_files':files,'ci_evidence':result.evidence,'ci_detail':result.detail})

    def verify(action,intent,candidate):
        if (action.get('effect')=='mutate' and action.get('verification_route')=='native_effect_readback'
                and action.get('runtime_route') is None and action.get('host_request') is None
                and action.get('owner_readback') is None
                and action.get('work_kind') in ('IMPLEMENTATION_TOOL','DEBUG_TOOL')
                and isinstance(action.get('required_ci'),list) and action.get('work_paths')):
            return mutation(action,intent,candidate)
        mapped=action.get('effect')=='observe' and all(action.get(k) for k in fields)
        if not mapped:
            # Compatibility for the already submitted T22 ZERO candidate:
            # its immutable request ID remains in the original action and
            # its original artifact locator/digest remains in the candidate.
            # No new mapping, operation, search, or authority is created.
            if (action.get('effect')=='observe' and action.get('verification_route')=='native_effect_readback'
                    and action.get('runtime_route') is None and 'T22' in action.get('requirements',[])
                    and any(isinstance(x,str) and x.startswith('zero:') for x in action.get('resources',[]))
                    and isinstance(candidate,dict) and set(candidate)=={'issue','run_id','artifact_id','sha256','request_id'}):
                if (intent.get('payload_digest')!=digest(action) or candidate['request_id']!=action.get('request_id')
                        or any(type(candidate[k]) is not int or candidate[k]<=0 for k in ('issue','run_id','artifact_id'))
                        or not re.fullmatch(r'[0-9a-f]{64}',str(candidate['sha256']))):
                    return Observation('UNKNOWN',detail='ZERO_ORIGINAL_CANDIDATE_BINDING_MISMATCH')
                if zero is None or zero.recover is None:return Observation('UNKNOWN',detail='ZERO_ORIGINAL_READBACK_UNAVAILABLE')
                query={**action,'zero_issue':candidate['issue'],'zero_run_id':candidate['run_id'],
                       'zero_artifact_id':candidate['artifact_id'],'zero_archive_sha256':candidate['sha256']}
                # The route is read-only; a failed input is not an original
                # execution failure. Preserve the original intent for recovery.
                observed=zero.recover(query,intent)
                if observed.kind=='FAILED':return Observation('UNKNOWN',observed.evidence,observed.revision,observed.detail)
                return observed
            if callable(owner_verifier):return owner_verifier(action,intent,candidate)
            return Observation('UNKNOWN',detail='NATIVE_EFFECT_OWNER_READBACK_REQUIRED')
        if action.get('runtime_route') not in (None,'source_blob_read','ci_read'):
            return Observation('UNKNOWN',detail='NATIVE_SOURCE_ROUTE_MISMATCH')
        if (intent.get('payload_digest')!=digest(action)
                or candidate!={k:action[k] for k in fields}):
            return Observation('UNKNOWN',detail='NATIVE_SOURCE_CANDIDATE_BINDING_MISMATCH')
        if source is None or ci is None:
            return Observation('UNKNOWN',detail='NATIVE_SOURCE_READBACK_UNAVAILABLE')
        original=source.run(action,intent)
        if original.kind!='OBSERVED' or original.revision!=action['source_revision']:
            # A source lookup mismatch is not proof of an executed effect failure.
            return Observation('UNKNOWN',original.evidence,original.revision,'NATIVE_SOURCE_ORIGINAL_UNVERIFIED')
        checks=ci.run(action,intent)
        if checks.kind!='OBSERVED':return checks
        if checks.revision!=original.revision:
            return Observation('UNKNOWN',detail='NATIVE_SOURCE_CI_REVISION_MISMATCH')
        return Observation('OBSERVED',original.evidence,original.revision,
            'NATIVE_MAPPED_SOURCE_AND_CI_READBACK',progress={'source':original.detail,'ci_evidence':checks.evidence,'ci_detail':checks.detail})
    return verify


# Exact historical roots of the original formal execution/readback pairs.
# This identifies an unbound mapping, not admission or completion.
OWNER_PRODUCT_PAIRS=(
    ('checkpoint','T06-T07-connect-protected-writer','T06-T07-protected-authority-active-v2-delivery-rev520','mutate','T06-T07-protected-authority','F02 F24 S04 S11 S12 S14 S15'),
    ('runner','T10-T11-connect-real-runner','T10-T11-real-runner-proof-active-v2-delivery-rev520','mutate','T10-T11-real-runner-proof','F07 F08 F09 F18 S02 S03 S08 S09 S10 S17 S22 S23'),
    ('both-hosts','T17-both-hosts-native-use','T17-both-hosts-verification-delivery-rev520','mutate','T17-both-hosts-verification','T17 T18 A01 A10 A15 V01 V10 V15'),
    ('consumer','T19-formal-gpt-freecode-use','T19-live-after-control-active-v2-delivery-rev520','mutate','host-placement','T10 T11 T14 T17 T19 T20 T22 D06 D07 D08 D11 A03 A04 A05 A10 A11 V03 V04 V05 V10 V11 V15'),
    ('cross-chat','T20-formal-protected-cross-chat-resume','T20-cross-chat-restore-delivery-rev520','mutate','T20-cross-chat-restore','T20 A06 A11 V06 V11'),
    ('comparison','T21-formal-authorized-matched-missions','T21-comparison-after-control-active-v2-delivery-rev520','mutate','comparison','T21 T23 A07 A12 A13 V07 V12 V13'),
    ('zero','T22-existing-zero-delivery','T22-zero-correlation-delivery-rev520','mutate','T22-zero-correlation','T22 A10 A12 A13 V10 V12 V13'),
    ('correction','T23-measured-delivery-corrections','T23-comparison-corrections-delivery-rev520','mutate','T23-comparison-corrections','T23 A07 A09 A13 V07 V09 V13'),
    ('acceptance-audit','T24-complete-real-acceptance','T24-acceptance-after-control-active-v2-delivery-rev520','mutate','formal-audit','T24 T26 A08 A09 A15 V08 V09 V15'),
    ('formal-gate','T24-independent-formal-audit','T24-formal-gate-active-v2-delivery-rev520','observe','T24-formal-gate','F11 F12 F22 S05 S06 S07 S24 S31 RULE-01 RULE-02 RULE-03 RULE-04 RULE-05 RULE-06 RULE-07 RULE-08 RULE-09'),
    ('canary','T25-real-canary-rollback','T25-canary-after-control-active-v2-delivery-rev520','mutate','host-placement','T25 A06 A14 V06 V14'),
    ('adoption','T26-owner-adoption-decision','T26-master-adoption-v2-delivery-rev520','observe','T26-master-adoption','T26 T27 A14 V14'),
    ('cutover','T27-approved-cutover','T27-cutover-after-control-active-v2-delivery-rev520','mutate','host-placement','T27 A14 V14')
)


def owner_product_pair_role(snapshot,name):
    """Match only an active, historically retained original unbound role."""
    actions=snapshot['goal']['actions'];history=snapshot.get('mapping_history',[])
    retired={n for e in history for n in e.get('retired',[])}
    if name in retired or name not in actions:return None
    owner='https://github.com/G-ACE-inc/server-core/issues/445'
    if snapshot.get('owner_current')!=owner or snapshot['goal']['scope'].get('current')!=owner:return None
    def lineage(base,expected_effect,resource,requirements):
        if name!=base and not re.fullmatch(re.escape(base)+r'(?:-replan-[a-f0-9]{12})+',name):return False
        if base not in actions:return False
        chain=[base];rest=name[len(base):]
        for suffix in re.findall(r'-replan-[a-f0-9]{12}',rest):chain.append(chain[-1]+suffix)
        for old,new in zip(chain,chain[1:]):
            if not any(old in e.get('retired',[]) and new in e.get('added',[]) for e in history):return False
        for member in chain:
            a=actions.get(member,{})
            if (a.get('owner_current')!=owner or a.get('intent')!=snapshot['goal']['scope']['intent']
                    or a.get('effect')!=expected_effect or a.get('resources')!=[resource]
                    or set(a.get('requirements',[]))!=set(requirements.split())
                    or a.get('runtime_route') is not None or a.get('host_request') is not None
                    or a.get('owner_readback') is not None or a.get('verification_route')!='owner_execution_readback'):return False
        return True
    for kind,producer,successor,effect,resource,requirements in OWNER_PRODUCT_PAIRS:
        if lineage(producer,effect,resource,requirements):return (kind,producer,'execution')
        if lineage(successor,'observe',resource,requirements):
            deps=actions[name].get('depends_on',[])
            if len(deps)!=1:return None
            parent=owner_product_pair_role(snapshot,deps[0]) if deps[0]!=name and (deps[0]==producer or deps[0].startswith(producer+'-replan-')) else None
            if parent==(kind,producer,'execution'):return (kind,producer,'independent-confirmation')
    return None


# The remaining product roles share the existing owner-only reservation and
# reconciliation mechanism. An original reader supplies actual retained
# originals, never a candidate's PASS flag. Effect execution/admission and
# readback are separate; this code cannot grant a Host or transfer effect.
DELIVERY_ROLES=frozenset(('both-hosts','consumer','cross-chat','correction','canary','cutover'))


def _delivery_work(snapshot,name):
    from cu40_next_parallel import validate_receipt
    a=snapshot['goal']['actions'].get(name,{})
    i=snapshot['intents'].get(name,{})
    o=snapshot['observations'].get(name,{})
    retired={n for e in snapshot.get('mapping_history',[]) for n in e.get('retired',[])}
    if (name in retired or name not in snapshot['turn'].get('completed_actions',[])
            or i.get('state')!='OBSERVED' or i.get('payload_digest')!=digest(a)
            or i.get('binding',{}).get('goal_identity')!=snapshot['goal_identity']
            or o.get('id')!=i.get('id') or o.get('kind')!='OBSERVED'):
        return None
    receipt=validate_receipt(o.get('work_execution'),a,i,isolated=False)
    return (a,i,o,receipt) if receipt is not None else None


def _delivery_checkpoint(snapshot,original):
    # Verify exact historical lineage, not a separately constructed Goal.
    return (isinstance(original,dict) and original.get('owner_current')==snapshot['owner_current']
            and original.get('goal_identity')==snapshot['goal_identity']
            and original.get('goal_digest')==snapshot['goal_digest']
            and type(original.get('revision')) is int
            and {'revision':original['revision'],'sha256':digest(original)} in snapshot.get('revision_lineage',[]))


def _delivery_pending_preserved(before,after):
    for name,identifier in before['turn'].get('pending_actions',{}).items():
        old=before['intents'][name];new=after['intents'].get(name,{})
        if new.get('id')!=identifier or new.get('payload_digest')!=old.get('payload_digest') or new.get('binding')!=old.get('binding'):return False
        if after['turn'].get('pending_actions',{}).get(name)!=identifier:
            o=after['observations'].get(name,{})
            if new.get('state') not in ('OBSERVED','FAILED') or o.get('id')!=identifier or o.get('kind')!=new['state']:return False
    return True


def _delivery_consumer_cycle(snapshot,cycle):
    # The owner independently authenticates actual caller event originals.
    # The runtime separately checks the work receipt and actual evaluated
    # operation, so a packet or a printed line alone cannot close a pair.
    if set(cycle)!={'surface','session','turn','packet','receipt_id','next_packet','advance_actions'}:return None
    if cycle['surface'] not in ('GPT_CHAT','FREECODE') or not all(isinstance(cycle[k],str) and cycle[k] for k in ('session','turn')):return None
    def packet(p):
        if not isinstance(p,dict) or set(p)!={'action','operation_id','goal_identity','action_digest','snapshot_revision'}:return None
        w=_delivery_work(snapshot,p['action'])
        if w is None:return None
        a,i,o,r=w
        if (p['goal_identity']!=snapshot['goal_identity'] or p['operation_id']!=i['id'] or p['action_digest']!=i['payload_digest']
                or type(p['snapshot_revision']) is not int or not 0<=p['snapshot_revision']<=snapshot['revision']):return None
        return w
    w=packet(cycle['packet']);n=packet(cycle['next_packet'])
    if w is None or n is None:return None
    if (w[3]['receipt_id']!=cycle['receipt_id'] or w[3]['kind'] not in ('IMPLEMENTATION_TOOL','DEBUG_TOOL')
            or w[1]['id']==n[1]['id'] or w[3]['receipt_id']==n[3]['receipt_id'] or cycle['next_packet']['snapshot_revision']<=cycle['packet']['snapshot_revision']
            or w[3]['clock_id']!=n[3]['clock_id'] or w[3]['ended_ns']>n[3]['started_ns']):return None
    names=cycle['advance_actions']
    if not isinstance(names,list) or len(set(names))!=len(names):return None
    for name in names:
        a=snapshot['goal']['actions'].get(name,{});i=snapshot['intents'].get(name,{});o=snapshot['observations'].get(name,{})
        if (not a.get('runtime_route') or name not in snapshot['turn']['completed_actions'] or i.get('state')!='OBSERVED'
                or o.get('id')!=i.get('id') or o.get('kind')!='OBSERVED' or i.get('payload_digest')!=digest(a)
                or not isinstance(o.get('dispatch_interval'),dict) or o['dispatch_interval'].get('elapsed_ns',0)<=0):return None
    return (w[1]['id'],n[1]['id'],tuple(names))


def _delivery_transfer(snapshot,proof,*,active_binding,canary=False):
    # Reuse the exact ProtectedStore transfer event format and source lineage.
    before=proof['source_snapshot'];after=proof['target_snapshot'];old=proof['source_binding'];new=proof['target_binding']
    if not isinstance(active_binding,dict):return None
    if canary:
        origin=proof['origin_snapshot']
        if (not _delivery_checkpoint(snapshot,origin) or not _delivery_checkpoint(before,origin)
                or not _delivery_pending_preserved(origin,before) or old.get('namespace')==active_binding.get('namespace')
                or old.get('root')==active_binding.get('root') or new.get('root')==active_binding.get('root')):return None
    elif not _delivery_checkpoint(snapshot,before) or not _delivery_checkpoint(snapshot,after) or new!=active_binding:return None
    if (before.get('phase')!='MASTER_PAUSED' or set(old)!=set(new)
            or set(old)!=set(active_binding)
            or any(old.get(k)!=new.get(k) for k in ('owner_current','project_item_id','mutation_owner','change_unit','namespace'))
            or old.get('owner_current')!=snapshot['owner_current'] or new.get('writer_epoch')!=old.get('writer_epoch',-1)+1):return None
    event={'from_epoch':old['writer_epoch'],'to_epoch':new['writer_epoch'],'from_binding_sha256':digest(old),'to_binding_sha256':digest(new),
           'source_revision':before['revision'],'source_sha256':digest(before),'pending_sha256':digest(before['turn']['pending_actions'])}
    from copy import deepcopy
    expected=deepcopy(before);expected['revision']+=1;expected['revision_lineage'].append({'revision':before['revision'],'sha256':digest(before)})
    expected.setdefault('writer_transfers',[]).append(event)
    if expected!=after or proof.get('old_writer_rejection')!='PROTECTED_SINGLE_WRITER_AUTHORITY_CHANGED':return None
    return event


def owner_delivery_original_observation(snapshot,action,intent,candidate,*,installed_revision,original_reader,original_authorizer,routes,source_api,active_binding):
    """Validate the exact six original product roles with role-specific originals.

    Only trusted installed readers/authorizers are accepted by the owner entry.
    No dispatch, generic PASS, new store, or formal criterion is inferred here.
    """
    import base64,json
    from copy import deepcopy
    from hashlib import sha1,sha256
    from cu40_next_runtime import Conflict
    def unknown(reason):return Observation('UNKNOWN',detail=reason)
    name=intent.get('action');role=owner_product_pair_role(snapshot,name)
    if (role is None or role[0] not in DELIVERY_ROLES or candidate!={} or snapshot.get('phase')!='ACTIVE'
            or snapshot['goal']['actions'].get(name)!=action or snapshot['intents'].get(name)!=intent
            or snapshot['turn']['pending_actions'].get(name)!=intent.get('id') or intent.get('payload_digest')!=digest(action)
            or intent.get('binding',{}).get('goal_identity')!=snapshot['goal_identity']
            or intent.get('owner_delivery_readback_only') is not True or intent.get('owner_delivery_kind')!=role[0]
            or intent.get('owner_delivery_source_revision')!=installed_revision or not SHA.fullmatch(str(installed_revision))
            or not all(callable(x) for x in (original_reader,original_authorizer,source_api))):return unknown('OWNER_DELIVERY_BINDING_INVALID')
    kind=role[0];producer=action['depends_on'][0] if role[2]=='independent-confirmation' else name
    try:
        pa=snapshot['goal']['actions'][producer];pi=snapshot['intents'][producer]
        if (pi.get('owner_delivery_readback_only') is not True or pi.get('owner_delivery_kind')!=kind
                or pi.get('owner_delivery_source_revision')!=installed_revision or pi.get('payload_digest')!=digest(pa)
                or pi.get('binding',{}).get('goal_identity')!=snapshot['goal_identity']):return unknown('OWNER_DELIVERY_PRODUCER_BINDING_INVALID')
        expected={'operation_id':pi['id'],'action_digest':pi['payload_digest'],'goal_identity':snapshot['goal_identity'],
                  'owner_current':snapshot['owner_current'],'source_revision':installed_revision,'kind':kind}
        record=original_reader(deepcopy(pa),deepcopy(pi),deepcopy(snapshot))
        if (not isinstance(record,dict) or set(record)!=set(expected)|{'evidence','original'}
                or any(record.get(k)!=v for k,v in expected.items()) or not isinstance(record['original'],dict)
                or not re.fullmatch(r'https://github\.com/[\w.-]+/[\w.-]+/(?:actions/runs/[1-9][0-9]*|issues/[1-9][0-9]*#issuecomment-[1-9][0-9]*)',str(record['evidence']))):return unknown('OWNER_DELIVERY_ORIGINAL_BINDING_INVALID')
        if original_authorizer(deepcopy(record),deepcopy(snapshot)) is not True:return unknown('OWNER_DELIVERY_ORIGINAL_UNAUTHORIZED')
        p=record['original'];proof={}
        if kind=='both-hosts':
            if set(p)!={'hosts','required_ci','legacy_before','legacy_after'} or set(p['hosts'])!={'gserver','contabo'} or p['legacy_before']!=p['legacy_after'] or not re.fullmatch(r'[a-f0-9]{64}',str(p['legacy_before'])):return unknown('OWNER_BOTH_HOSTS_ORIGINALS_MISSING')
            receipt=routes.get('existing_host_receipt');ci=routes.get('ci_read');seen=set()
            if not receipt or not callable(receipt.recover) or not ci or not callable(ci.recover):return unknown('OWNER_BOTH_HOSTS_READER_UNAVAILABLE')
            children=delivery_children(snapshot,producer)
            if children and {a['owner_delivery_parent'].get('target') for a in children.values()}!={'gserver','contabo'}:return unknown('OWNER_BOTH_HOSTS_CHILD_MAPPING_INVALID')
            for target,row in p['hosts'].items():
                if children:
                    matches=[n for n,a in children.items() if a['owner_delivery_parent'].get('target')==target]
                    if len(matches)!=1:return unknown('OWNER_HOST_CHILD_MAPPING_INVALID')
                    child=matches[0];ci_intent=snapshot['intents'].get(child,{});co=snapshot['observations'].get(child,{});packet=ci_intent.get('prepared_host',{})
                    if (child not in snapshot['turn']['completed_actions'] or ci_intent.get('state')!='OBSERVED' or co.get('kind')!='OBSERVED' or co.get('id')!=ci_intent.get('id')
                            or ci_intent.get('payload_digest')!=digest(children[child]) or any(packet.get(k)!=row.get(k) for k in ('request_id','request_blob','request_sha256'))
                            or packet.get('selected_command_sha256')!=row.get('command_sha256') or co.get('revision')!=row.get('commit_sha')):return unknown('OWNER_HOST_CHILD_ORIGINAL_UNVERIFIED')
                if set(row)!={'request_id','request_blob','commit_sha','run_id','request_sha256','command_sha256','repo_sha','run_attempt','job_id'} or not SHA.fullmatch(str(row['request_blob'])):return unknown('OWNER_HOST_ORIGINAL_INVALID')
                if row['request_id'] in seen or row['run_id'] in seen:return unknown('OWNER_HOST_ORIGINAL_REUSED')
                seen.update((row['request_id'],row['run_id']))
                run=source_api(f'repos/{REPO}/actions/runs/{row["run_id"]}')
                job=source_api(f'repos/{REPO}/actions/jobs/{row["job_id"]}')
                if (run.get('id')!=row['run_id'] or run.get('head_sha')!=row['commit_sha'] or run.get('run_attempt')!=row['run_attempt']
                        or run.get('status')!='completed' or run.get('conclusion')!='success'
                        or job.get('id')!=row['job_id'] or job.get('run_id')!=row['run_id'] or job.get('run_attempt')!=row['run_attempt']
                        or job.get('head_sha')!=row['commit_sha'] or job.get('status')!='completed' or job.get('conclusion')!='success'):
                    return unknown('OWNER_HOST_JOB_OR_ATTEMPT_UNVERIFIED')
                b=source_api(f'repos/{REPO}/git/blobs/{row["request_blob"]}')
                raw=base64.b64decode(''.join(b['content'].split()),validate=True)
                if b['encoding']!='base64' or b['sha']!=row['request_blob'] or sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()!=row['request_blob'] or sha256(raw).hexdigest()!=row['request_sha256']:return unknown('OWNER_HOST_ORIGINAL_BLOB_MISMATCH')
                draft=json.loads(raw);host=draft['bounded_host_request'];actual=host.get('host_target') or 'contabo'
                # Gserver wire identity is its registered routing repository,
                # not the CU445 checkout. The authenticated owner original
                # binds the separately observed candidate pin and command/output.
                if actual!=target or host.get('repository')!=('seigo-gace/G-ACEserver' if target=='gserver' else REPO) or host.get('repo_sha')!=row['repo_sha'] or not SHA.fullmatch(str(row['repo_sha'])):return unknown('OWNER_HOST_TARGET_MISMATCH')
                if target=='contabo' and (row['repo_sha']!=installed_revision or host.get('source_context')):
                    context=host.get('source_context',{})
                    if context.get('repository')!=REPO or context.get('source_sha')!=installed_revision:return unknown('OWNER_HOST_CANDIDATE_PIN_MISMATCH')
                mapped={**pa,'effect':'observe','source_revision':row['commit_sha'],'request_id':row['request_id'],'request_blob':row['request_blob'],'run_id':row['run_id'],'expected_request_sha256':row['request_sha256'],'expected_command_sha256':row['command_sha256'],'require_host_success':True}
                result=receipt.recover(mapped,deepcopy(pi))
                if result.kind!='OBSERVED' or result.revision!=row['commit_sha']:return unknown('OWNER_HOST_ORIGINAL_UNVERIFIED')
                proof[target]={'original_sha256':digest(row),'evidence':result.evidence,'streams':result.detail}
            result=ci.recover({**pa,'source_revision':installed_revision,'required_ci':p['required_ci']},deepcopy(pi))
            if result.kind!='OBSERVED' or result.revision!=installed_revision:return unknown('OWNER_HOST_REGRESSION_UNVERIFIED')
            proof['ci']=result.evidence;proof['legacy']=p['legacy_before']
        elif kind=='consumer':
            if set(p)!={'cycles'} or not isinstance(p['cycles'],list):return unknown('OWNER_CONSUMER_ORIGINALS_MISSING')
            cycles=p['cycles'];children=delivery_children(snapshot,producer)
            if children and any(c.get('packet',{}).get('action') not in children or c.get('next_packet',{}).get('action') not in children for c in cycles):return unknown('OWNER_CONSUMER_CHILD_ORIGINAL_MISMATCH')
            measured=[_delivery_consumer_cycle(snapshot,c) for c in cycles]
            if not all(measured) or len({v[0] for v in measured})!=len(measured) or len({n for v in measured for n in v[2]})!=sum(len(v[2]) for v in measured):return unknown('OWNER_CONSUMER_CYCLE_UNVERIFIED')
            gpt=[(c,v) for c,v in zip(cycles,measured) if c['surface']=='GPT_CHAT'];free=[v for c,v in zip(cycles,measured) if c['surface']=='FREECODE']
            if not free or not any(a['session']==b['session'] and a['turn']==b['turn'] and x[1]==y[0] for a,x in gpt for b,y in gpt) or not any(len(v[2])>=2 for _,v in gpt):return unknown('OWNER_CONSUMER_CONTINUATION_INCOMPLETE')
            proof={'cycles_sha256':digest(cycles),'gpt_cycles':len(gpt),'freecode_cycles':len(free)}
        elif kind=='cross-chat':
            from cu40_next_current import host_projection
            if set(p)!={'checkpoint','checkpoint_projection','source_session','resumed_cycle'} or not _delivery_checkpoint(snapshot,p['checkpoint']) or not _delivery_pending_preserved(p['checkpoint'],snapshot):return unknown('OWNER_CROSS_CHAT_CHECKPOINT_UNVERIFIED')
            projection=p['checkpoint_projection'];locator=projection.get('host_state',{})
            if locator.get('namespace')!=active_binding.get('namespace') or locator.get('writer_epoch')!=active_binding.get('writer_epoch') or locator.get('snapshot_sha256')!=digest(p['checkpoint']) or host_projection(p['checkpoint'],locator)!=projection:return unknown('OWNER_CROSS_CHAT_CURRENT_READBACK_MISMATCH')
            c=p['resumed_cycle'];children=delivery_children(snapshot,producer)
            if children and (c.get('packet',{}).get('action') not in children or c.get('next_packet',{}).get('action') not in children):return unknown('OWNER_CROSS_CHAT_CHILD_ORIGINAL_MISMATCH')
            v=_delivery_consumer_cycle(snapshot,c)
            if not v or c['surface']!='GPT_CHAT' or not p['source_session'] or p['source_session']==c['session'] or c['packet']['snapshot_revision']<=p['checkpoint']['revision']:return unknown('OWNER_CROSS_CHAT_NEXT_TOOL_UNVERIFIED')
            proof={'checkpoint_sha256':digest(p['checkpoint']),'projection_sha256':digest(projection),'next_cycle_sha256':digest(c)}
        elif kind=='correction':
            from cu40_next_comparison import compare_original_trials,trial
            if set(p)!={'before','after','correction_action'}:return unknown('OWNER_CORRECTION_ORIGINALS_MISSING')
            children=delivery_children(snapshot,producer)
            if children and p['correction_action'] not in children:return unknown('OWNER_CORRECTION_CHILD_ORIGINAL_MISMATCH')
            w=_delivery_work(snapshot,p['correction_action']) if p['correction_action'] is not None else None
            if p['correction_action'] is not None and (w is None or w[3]['kind'] not in ('IMPLEMENTATION_TOOL','DEBUG_TOOL') or 'T23' not in w[0].get('requirements',[]) or w[2].get('revision')!=installed_revision):return unknown('OWNER_CORRECTION_EFFECT_UNVERIFIED')
            def comparison(v):
                if set(v)!={'inventory','originals'}:raise ValueError('comparison')
                def raw(row,_):return v['originals'][row['run_identity']].encode('utf-8')
                result=compare_original_trials(snapshot,inventory_reader=lambda _:deepcopy(v['inventory']),original_reader=raw,inventory_authorizer=lambda *_:original_authorizer(deepcopy(record),deepcopy(snapshot)))
                conditions={(r['pair_id'],r['engine']):trial(json.loads(raw(r,None)))['condition'] for r in v['inventory']}
                return result,conditions,{r['run_identity'] for r in v['inventory']}
            before,bc,bi=comparison(p['before'])
            prior=[o.get('progress',{}).get('comparison',{}).get('comparison_sha256') for n,o in snapshot['observations'].items() if n in pa['depends_on'] and n in snapshot['turn']['completed_actions'] and o.get('kind')=='OBSERVED' and o.get('id')==snapshot['intents'].get(n,{}).get('id') and (owner_product_pair_role(snapshot,n) or ('','',''))[0]=='comparison' and (owner_product_pair_role(snapshot,n) or ('','',''))[2]=='independent-confirmation']
            if digest(before) not in prior or before['missing_originals']:return unknown('OWNER_CORRECTION_COMPARISON_UNVERIFIED')
            if w is None:
                if p['after'] is not None or not before['minimum_candidate'] or not all(before['targets'].values()):return unknown('OWNER_CORRECTION_EFFECT_REQUIRED')
                proof={'before_sha256':digest(before),'disposition':'MEASURED_TARGETS_ALREADY_MET_NO_EFFECT'}
            else:
                after,ac,ai=comparison(p['after'])
                if bc!=ac or bi&ai or after['missing_originals'] or not after['minimum_candidate'] or after['complete_equal_pairs']<3:return unknown('OWNER_CORRECTION_COMPARISON_UNVERIFIED')
                metrics=('elapsed_seconds','master_interventions');b=before['median_reduction'];a=after['median_reduction']
                if before['minimum_candidate'] and (any(b[k] is None or a[k] is None or a[k]<b[k] for k in metrics) or not any(a[k]>b[k] for k in metrics)):return unknown('OWNER_CORRECTION_IMPROVEMENT_UNVERIFIED')
                proof={'before_sha256':digest(before),'after_sha256':digest(after),'correction_receipt':w[3]['receipt_id']}
        elif kind=='canary':
            from cu40_next_current import audit_legacy_handoff
            from cu40_next_parallel import validate_receipt
            from scripts.github_project_chat_turn_gate import plan_goal_actions,pending_binding
            if set(p)!={'transfer','drained_snapshot','legacy_handoff','legacy_checkpoint','legacy_tool'}:return unknown('OWNER_CANARY_ORIGINALS_MISSING')
            event=_delivery_transfer(snapshot,p['transfer'],active_binding=active_binding,canary=True);drained=p['drained_snapshot'];h=p['legacy_handoff']
            checkpoint=p['legacy_checkpoint'];tool=p['legacy_tool']
            goal=deepcopy(drained['goal'])
            for k,v in drained.get('acceptance_evidence',{}).items():goal['requirements'][k].update(status='VERIFIED',evidence=v['evidence'],revision=v['revision'])
            if (not event or not _delivery_checkpoint(drained,p['transfer']['target_snapshot']) or drained.get('phase')!='MASTER_PAUSED' or drained['turn']['pending_actions']
                    or not _delivery_pending_preserved(p['transfer']['target_snapshot'],drained) or checkpoint!={'goal':goal,'turn':drained['turn']}
                    or h.get('owner_current')!=snapshot['owner_current'] or h.get('goal_identity')!=snapshot['goal_identity']
                    or h.get('source_revision')!=drained['revision'] or h.get('source_sha256')!=digest(drained) or h.get('pending_sha256')!=digest({}) or h.get('destination_checkpoint_sha256')!=digest(checkpoint)
                    or h.get('legacy_checkpoint_readback_verified') is not True or h.get('dispatch_authorized') is not False or h.get('new_writer_activated') is not False):return unknown('OWNER_CANARY_ROLLBACK_UNVERIFIED')
            audit=audit_legacy_handoff(goal,checkpoint['turn'],snapshot['owner_current'])
            plan=plan_goal_actions(checkpoint['turn'],goal)
            if audit['goal_identity']!=snapshot['goal_identity'] or set(tool)!={'action','intent','receipt'} or tool['action'] not in plan['ready_actions']:return unknown('OWNER_CANARY_LEGACY_NEXT_ACTION_UNVERIFIED')
            a=goal['actions'][tool['action']];i=tool['intent'];r=validate_receipt(tool['receipt'],a,i,isolated=False)
            if (not r or i.get('payload_digest')!=digest(a) or i.get('binding')!=pending_binding(goal,tool['action'],i.get('id'))
                    or i.get('binding',{}).get('goal_identity')!=snapshot['goal_identity']):return unknown('OWNER_CANARY_LEGACY_TOOL_UNVERIFIED')
            proof={'transfer_sha256':digest(event),'handoff_sha256':digest(h),'legacy_receipt':r['receipt_id']}
        else: # cutover: readback only, never use this to authorize a switch
            if set(p)!={'transfer','adoption_action','new_entry_cycle','runtime_snapshot'}:return unknown('OWNER_CUTOVER_ORIGINALS_MISSING')
            event=_delivery_transfer(snapshot,p['transfer'],active_binding=active_binding);ad=p['adoption_action'];a=snapshot['goal']['actions'].get(ad,{});i=snapshot['intents'].get(ad,{});o=snapshot['observations'].get(ad,{})
            decision=o.get('progress',{}).get('master_adoption',{});role_ad=owner_product_pair_role(snapshot,ad)
            v=_delivery_consumer_cycle(p['runtime_snapshot'],p['new_entry_cycle'])
            cutover_scope={n:digest(a) for n,a in snapshot['goal']['actions'].items() if (owner_product_pair_role(snapshot,n) or ('',))[0]=='cutover'}
            canary=[snapshot['observations'].get(n,{}) for n in pa['depends_on'] if (owner_product_pair_role(snapshot,n) or ('',))[0]=='canary' and n in snapshot['turn']['completed_actions']]
            if (not event or not role_ad or role_ad[0]!='adoption' or role_ad[2]!='independent-confirmation' or ad not in pa['depends_on']
                    or ad not in snapshot['turn']['completed_actions'] or i.get('state')!='OBSERVED' or o.get('id')!=i.get('id') or i.get('payload_digest')!=digest(a)
                    or decision.get('master_approval_verified') is not True or decision.get('candidate_sha')!=installed_revision
                    or len(cutover_scope)!=2 or decision.get('cutover_scope')!=cutover_scope or decision.get('mapping_digest')!=snapshot['mapping_digest']
                    or not any(c.get('kind')=='OBSERVED' and c.get('progress',{}).get('owner_delivery',{}).get('source_revision')==installed_revision for c in canary)
                    or not _delivery_checkpoint(snapshot,p['runtime_snapshot']) or p['runtime_snapshot'].get('phase')!='ACTIVE'
                    or not _delivery_pending_preserved(p['transfer']['target_snapshot'],p['runtime_snapshot']) or not v):return unknown('OWNER_CUTOVER_READBACK_UNVERIFIED')
            proof={'transfer_sha256':digest(event),'decision_sha256':decision['decision_sha256'],'runtime_sha256':digest(p['runtime_snapshot']),'new_entry_sha256':digest(p['new_entry_cycle'])}
        measured={**expected,'original_sha256':digest(record),'semantic_sha256':digest(proof),'formal_acceptance':False}
        if role[2]=='independent-confirmation':
            prior=snapshot['observations'].get(producer,{})
            if pi.get('state')!='OBSERVED' or prior.get('kind')!='OBSERVED' or prior.get('id')!=pi['id'] or prior.get('progress',{}).get('owner_delivery')!=measured:return unknown('OWNER_DELIVERY_PRODUCER_ORIGINAL_MISMATCH')
        if original_authorizer(deepcopy(record),deepcopy(snapshot)) is not True:return unknown('OWNER_DELIVERY_AUTHORITY_CHANGED')
        return Observation('OBSERVED',record['evidence'],installed_revision,'OWNER_DELIVERY_ORIGINAL_READBACK_NOT_FORMAL_ACCEPTANCE',progress={'owner_delivery':measured,'evaluated_snapshot_sha256':digest(snapshot),'operation_id':intent['id']})
    except (Conflict,ValueError,TypeError,KeyError,AttributeError,OSError,RuntimeError,StopIteration):
        return unknown('OWNER_DELIVERY_ORIGINAL_UNAVAILABLE')


def canonical_devlog_original_reader(locator_reader):
    """Bind the existing TGserver CHAT producer and exact retained originals.

    The admitted owner supplies only the locator of the original operation,
    not an event, Gateway verdict or acceptance flag. This reader performs
    no POST, new event, search, Host execution, credential or registry change.
    The existing T22 evaluator independently correlates the ZERO archive.
    """
    if not callable(locator_reader):raise ValueError('OWNER_ZERO_LOCATOR_READER_REQUIRED')
    def read(action,intent,snapshot):
        from copy import deepcopy
        from cu40_next_runtime import Conflict
        if (snapshot.get('owner_current')!='https://github.com/G-ACE-inc/server-core/issues/445'
                or intent.get('payload_digest')!=digest(action)
                or intent.get('binding',{}).get('goal_identity')!=snapshot.get('goal_identity')):
            raise Conflict('OWNER_ZERO_ORIGINAL_SCOPE_INVALID')
        locator=locator_reader(deepcopy(action),deepcopy(intent),deepcopy(snapshot))
        return read_canonical_devlog_original(locator,action,intent,snapshot)
    return read


def read_canonical_devlog_original(locator,action,intent,snapshot):
    """Resolve the exact existing [DEVLOG] comment, relay and Gateway readback.

    The comment projection follows the fixed producer's immutable event shape;
    the original event bytes must independently agree with ZERO in the existing
    zero_delivery_original_observation. No external code is executed on read.
    """
    import hashlib,json,zipfile,stat,time
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from cu40_next_runtime import Conflict
    from cu40_next_current import _unique_pairs
    from scripts.chat_cu_continuation import api_read
    from scripts.chat_host_observation_gh_restore import paginated_list,_download_artifact,restore,private_host_output
    tg='seigo-gace/TGserver';owner='https://github.com/G-ACE-inc/server-core/issues/445'
    required={'operation_id','goal_identity','payload_digest','source_action','source_operation_id',
        'source_action_digest','relay_issue','comment_id','relay_run_id','relay_artifact_id',
        'relay_archive_sha256','gateway_host','zero'}
    def invalid(code):raise Conflict(code)
    def positive(v):return type(v) is int and v>0
    def hex64(v):return isinstance(v,str) and re.fullmatch(r'[0-9a-f]{64}',v) is not None
    def parse(raw):
        def reject(_):raise ValueError('NONFINITE_DEVLOG_ORIGINAL')
        return json.loads(raw,object_pairs_hook=_unique_pairs,parse_constant=reject)
    if (not isinstance(locator,dict) or set(locator)!=required or snapshot.get('owner_current')!=owner
            or locator['operation_id']!=intent.get('id') or locator['goal_identity']!=snapshot.get('goal_identity')
            or locator['payload_digest']!=digest(action) or intent.get('payload_digest')!=digest(action)
            or any(not positive(locator[k]) for k in ('relay_issue','comment_id','relay_run_id','relay_artifact_id'))
            or not hex64(locator['relay_archive_sha256'])):
        invalid('OWNER_ZERO_LOCATOR_BINDING_INVALID')
    source=locator['source_action'];actions=snapshot['goal']['actions'];intents=snapshot['intents'];obs=snapshot['observations']
    if not isinstance(source,str):invalid('OWNER_ZERO_SOURCE_BINDING_INVALID')
    closure=set();todo=list(action.get('depends_on',[]))
    while todo:
        name=todo.pop()
        if name not in actions or name==intent.get('action'):invalid('OWNER_ZERO_SOURCE_BINDING_INVALID')
        if name in closure:continue
        closure.add(name);todo.extend(actions[name].get('depends_on',[]))
    si=intents.get(source,{});so=obs.get(source,{})
    if (source not in closure or source not in snapshot['turn'].get('completed_actions',[])
            or source in {n for e in snapshot.get('mapping_history',[]) for n in e.get('retired',[])}
            or si.get('id')!=locator['source_operation_id'] or si.get('state')!='OBSERVED'
            or si.get('payload_digest')!=locator['source_action_digest'] or digest(actions[source])!=si.get('payload_digest')
            or si.get('binding',{}).get('goal_identity')!=snapshot['goal_identity'] or so.get('id')!=si.get('id')
            or so.get('kind')!='OBSERVED' or not SHA.fullmatch(str(so.get('revision')))):
        invalid('OWNER_ZERO_SOURCE_BINDING_INVALID')
    gateway=locator['gateway_host'];zero=locator['zero']
    if (not isinstance(gateway,dict) or set(gateway)!={'request_id','source_run_id','source_commit','private_run_id','artifact_id','stdout_sha256'}
            or not re.fullmatch(r'req_[a-f0-9]{24}',str(gateway['request_id']))
            or not SHA.fullmatch(str(gateway['source_commit'])) or not hex64(gateway['stdout_sha256'])
            or any(not positive(gateway[k]) for k in ('source_run_id','private_run_id','artifact_id'))
            or not isinstance(zero,dict) or set(zero)!={'zero_issue','zero_run_id','zero_artifact_id','zero_archive_sha256','source_revision','telegram_message_id'}
            or any(not positive(zero[k]) for k in ('zero_issue','zero_run_id','zero_artifact_id','telegram_message_id'))
            or not hex64(zero['zero_archive_sha256']) or not SHA.fullmatch(str(zero['source_revision']))):
        invalid('OWNER_ZERO_ORIGINAL_LOCATOR_INVALID')
    run=bounded_gh_runner(time.monotonic()+20)
    def api(path):return api_read(path,run=run)
    iid=locator['relay_issue'];cid=locator['comment_id'];rid=locator['relay_run_id']
    source_ref=f'https://github.com/{tg}/issues/{iid}#issuecomment-{cid}'
    comment=api(f'repos/{tg}/issues/comments/{cid}')
    issue=api(f'repos/{tg}/issues/{iid}')
    if (comment.get('id')!=cid or comment.get('html_url')!=source_ref or comment.get('issue_url')!=f'https://api.github.com/repos/{tg}/issues/{iid}'
            or comment.get('user',{}).get('login') not in ('seigo-gace','chatgpt-codex-connector[bot]')
            or issue.get('number')!=iid or 'pull_request' in issue or not isinstance(comment.get('body'),str)
            or not comment['body'].startswith('[DEVLOG]') or len(comment['body'].encode())>65536):
        invalid('OWNER_ZERO_DEVLOG_COMMENT_UNVERIFIED')
    raw=parse(comment['body'][len('[DEVLOG]'):].strip())
    common=('occurred_at','session_id','sequence','event_type','severity','summary','outcome')
    optional=('source_instance','task_issue','branch','commit_sha','pr_number','workflow_run_id','artifact_id','environment','policy')
    if (not isinstance(raw,dict) or set(raw)-set(common+optional+('kind','repo','stream','privacy','evidence'))
            or any(k not in raw for k in common) or raw.get('kind')!='gace-chat-devlog'
            or raw.get('repo')!=REPO or raw.get('stream')!='default' or raw.get('task_issue')!=owner
            or raw.get('privacy')!={'redacted':True,'contains_internal_reasoning':False}
            or raw.get('commit_sha')!=so['revision'] or not positive(raw.get('workflow_run_id'))
            or not isinstance(raw.get('evidence'),list) or so.get('evidence') not in raw['evidence']
            or not isinstance(raw['session_id'],str) or not raw['session_id'] or '\n' in raw['session_id']
            or not positive(raw['sequence'])):
        invalid('OWNER_ZERO_DEVLOG_SOURCE_MISMATCH')
    # This is an immutable readback of the existing producer input, not a
    # second producer. The exact canonical downstream event is checked again
    # by the existing ZERO route against digest(event).
    event={**{k:raw[k] for k in common},'schema':'gace.development.event.v1','source_surface':'chat',
        'project':{'repository':REPO,'stream':'default'},'log_domain':'development','privacy':{'redacted':True}}
    event.update({k:raw[k] for k in optional if k in raw})
    if raw['evidence']:event['evidence']=raw['evidence']
    event['event_id']=hashlib.sha256('\n'.join((event['schema'],'chat',REPO,'default',event['session_id'],str(event['sequence']))).encode()).hexdigest()
    relay_run=api(f'repos/{tg}/actions/runs/{rid}')
    rev=relay_run.get('head_sha')
    if (relay_run.get('id')!=rid or relay_run.get('repository',{}).get('full_name')!=tg
            or relay_run.get('event')!='issue_comment' or relay_run.get('status')!='completed' or relay_run.get('conclusion')!='success'
            or relay_run.get('actor',{}).get('login')!=comment['user']['login'] or not SHA.fullmatch(str(rev))
            or str(relay_run.get('path','')).split('@',1)[0]!='.github/workflows/tgserver-zero-devlog-relay.yml'):
        invalid('OWNER_ZERO_RELAY_RUN_UNVERIFIED')
    # Exact approved producer version from the supervisor. Do not silently
    # substitute the encrypted Host-output relay or a moving main revision.
    for path,blob in (('.github/workflows/tgserver-zero-devlog-relay.yml','d7a7797ef92d3e40f9625455166c1f440960443f'),
                      ('scripts/tgserver-zero-devlog-relay.js','27089ac1fd2fecf308390412fdc3ed1360f7d1e3')):
        meta=api(f'repos/{tg}/contents/{path}?ref={rev}')
        if meta.get('path')!=path or meta.get('type')!='file' or meta.get('sha')!=blob:invalid('OWNER_ZERO_RELAY_SOURCE_UNVERIFIED')
    artifact_name=f'tgserver-chat-devlog-{rid}'
    rows=paginated_list(f'repos/{tg}/actions/runs/{rid}/artifacts?per_page=100','artifacts',api)
    matches=[a for a in rows if a.get('id')==locator['relay_artifact_id'] and a.get('name')==artifact_name and a.get('expired') is False]
    if len(matches)!=1:invalid('OWNER_ZERO_RELAY_ARTIFACT_UNAVAILABLE')
    art=matches[0]
    if (art.get('digest')!='sha256:'+locator['relay_archive_sha256'] or art.get('workflow_run',{}).get('id')!=rid
            or art.get('workflow_run',{}).get('head_sha')!=rev or not positive(art.get('size_in_bytes')) or art['size_in_bytes']>1048576):
        invalid('OWNER_ZERO_RELAY_ARTIFACT_UNVERIFIED')
    with TemporaryDirectory(prefix='cu445-devlog-original-') as tmp:
        path=Path(tmp)/'relay.zip';_download_artifact(tg,art['id'],path,1048576,run)
        if path.stat().st_size!=art['size_in_bytes'] or hashlib.sha256(path.read_bytes()).hexdigest()!=locator['relay_archive_sha256']:
            invalid('OWNER_ZERO_RELAY_ARCHIVE_MISMATCH')
        with zipfile.ZipFile(path) as z:
            name='chat-development-event-meta.json'
            if z.namelist()!=[name] or not 0<z.getinfo(name).file_size<=65536 or stat.S_ISLNK(z.getinfo(name).external_attr>>16):
                invalid('OWNER_ZERO_RELAY_ARCHIVE_INVALID')
            relay=parse(z.read(name))
    gr=relay.get('gateway_receipt',{}) if isinstance(relay,dict) else {}
    if (relay.get('event_id')!=event['event_id'] or gr.get('event_id')!=event['event_id']
            or not isinstance(gr.get('gateway_event_id'),str) or not gr['gateway_event_id']):
        invalid('OWNER_ZERO_RELAY_EVENT_MISMATCH')
    run_url=f'https://github.com/{tg}/actions/runs/{rid}'
    # GitHub issue comments use an array response, unlike Actions lists.
    # Adapt the issue's own count to the existing complete-list verifier;
    # re-read the issue after pagination to reject a changing collection.
    count=issue.get('comments')
    def comment_page(path):
        return {'total_count':count,'comments':api(path)}
    try:
        comments=paginated_list(f'repos/{tg}/issues/{iid}/comments?per_page=100','comments',comment_page)
    except ValueError:
        invalid('OWNER_ZERO_RELAY_RECEIPT_UNVERIFIED')
    latest=api(f'repos/{tg}/issues/{iid}')
    if (latest.get('number')!=iid or latest.get('comments')!=count
            or latest.get('updated_at')!=issue.get('updated_at') or 'pull_request' in latest):
        invalid('OWNER_ZERO_RELAY_RECEIPT_UNVERIFIED')
    exact={f'- event_id: {event["event_id"]}',f'- gateway_event_id: {gr["gateway_event_id"]}',
           f'- artifact: {artifact_name}',f'- workflow run: {run_url}'}
    if len([c for c in comments
            if c.get('user',{}).get('login')=='github-actions[bot]' and exact<=set(c.get('body','').splitlines())])!=1:
        invalid('OWNER_ZERO_RELAY_RECEIPT_UNVERIFIED')
    # Gateway readback is the separately retained actual Host original.
    # Reuse the deployed common receipt/private output path; no Host send.
    host=restore(REPO,gateway['source_run_id'],gateway['request_id'],run=run)
    streams=host.get('stream_metadata') or {}
    if (host.get('repository')!=REPO or host.get('run_id')!=gateway['source_run_id'] or host.get('request_id')!=gateway['request_id']
            or host.get('source_sha')!=gateway['source_commit'] or host.get('result_verified') is not True
            or host.get('exit_code')!=0 or host.get('command_id')!='host.command'
            or streams.get('stdout',{}).get('sha256')!=gateway['stdout_sha256']
            or not positive(streams['stdout'].get('bytes')) or streams['stdout']['bytes']>1048576):
        invalid('OWNER_ZERO_GATEWAY_HOST_ORIGINAL_UNVERIFIED')
    with private_host_output(gateway['private_run_id'],gateway['request_id'],streams,run=run) as (path,proof):
        if (proof.get('artifact_id')!=gateway['artifact_id'] or proof.get('run_id')!=gateway['private_run_id']
                or proof.get('repository')!=tg or proof.get('request_id')!=gateway['request_id']
                or proof.get('output_complete') is not True or proof.get('streams')!=streams):
            invalid('OWNER_ZERO_GATEWAY_PRIVATE_ORIGINAL_UNVERIFIED')
        with zipfile.ZipFile(path) as z:
            if z.getinfo('stdout.txt').file_size!=streams['stdout']['bytes']:invalid('OWNER_ZERO_GATEWAY_SIZE_MISMATCH')
            gateway_raw=z.read('stdout.txt')
    if hashlib.sha256(gateway_raw).hexdigest()!=gateway['stdout_sha256']:invalid('OWNER_ZERO_GATEWAY_DIGEST_MISMATCH')
    gw=parse(gateway_raw)
    if (not isinstance(gw,dict) or gw.get('event_id')!=event['event_id']
            or gw.get('expected_gateway_event_id')!=gr['gateway_event_id'] or gw.get('mutation_performed') is not False):
        invalid('OWNER_ZERO_GATEWAY_EVENT_MISMATCH')
    return {k:locator[k] for k in ('operation_id','goal_identity','payload_digest','source_action','source_operation_id','source_action_digest')}|dict(
        source_ref=source_ref,event=event,relay=relay,gateway=gw,zero=zero)


def zero_delivery_original_observation(snapshot,action,intent,candidate,*,installed_revision,
                                       original_reader,zero_route,source_api):
    """Read the exact T22 delivery originals; never emit/replay an event.

    The trusted reader supplies the retained source event, relay metadata,
    Gateway readback and original artifact locator, not an acceptance flag.
    The source operation must belong to this producer's dependency closure.
    Read the actual GitHub commit/CI and existing ZERO archive independently.
    """
    from copy import deepcopy
    name=intent.get('action','');role=owner_product_pair_role(snapshot,name)
    def unknown(detail):return Observation('UNKNOWN',detail=detail)
    if (role is None or role[0]!='zero' or candidate!={}
            or intent.get('owner_zero_readback_only') is not True
            or intent.get('owner_zero_source_revision')!=installed_revision
            or not SHA.fullmatch(str(installed_revision))
            or snapshot['goal']['actions'].get(name)!=action or snapshot['intents'].get(name)!=intent
            or snapshot['turn']['pending_actions'].get(name)!=intent.get('id')
            or intent.get('binding',{}).get('goal_identity')!=snapshot['goal_identity']
            or intent.get('payload_digest')!=digest(action)
            or not callable(original_reader) or not callable(source_api)
            or zero_route is None or zero_route.effect!='observe' or not callable(zero_route.recover)):
        return unknown('OWNER_ZERO_OPERATION_BINDING_INVALID')
    producer=action['depends_on'][0] if role[2]=='independent-confirmation' else name
    pa=snapshot['goal']['actions'][producer];pi=snapshot['intents'].get(producer,{})
    if (pi.get('owner_zero_readback_only') is not True or pi.get('payload_digest')!=digest(pa)
            or pi.get('binding',{}).get('goal_identity')!=snapshot['goal_identity']
            or pi.get('owner_zero_source_revision')!=installed_revision):
        return unknown('OWNER_ZERO_PRODUCER_BINDING_INVALID')
    try:
        record=original_reader(deepcopy(pa),deepcopy(pi),deepcopy(snapshot))
        if (not isinstance(record,dict) or set(record)!={'operation_id','goal_identity','payload_digest',
                'source_action','source_operation_id','source_action_digest','source_ref',
                'event','relay','gateway','zero'}
                or record['operation_id']!=pi['id'] or record['goal_identity']!=snapshot['goal_identity']
                or record['payload_digest']!=pi['payload_digest']):
            return unknown('OWNER_ZERO_CANONICAL_ORIGINAL_UNAVAILABLE')
        # Only the real mission preceding this T22 pair, not an unrelated
        # positive historical event or one of the original unresolved IDs.
        closure=set();todo=list(pa.get('depends_on',[]));actions=snapshot['goal']['actions']
        while todo:
            dep=todo.pop()
            if dep==producer or dep not in actions:return unknown('OWNER_ZERO_SOURCE_DEPENDENCY_INVALID')
            if dep in closure:continue
            closure.add(dep);todo.extend(actions[dep].get('depends_on',[]))
        source=record['source_action'];sa=actions.get(source,{});si=snapshot['intents'].get(source,{})
        so=snapshot['observations'].get(source,{})
        retired={n for entry in snapshot.get('mapping_history',[]) for n in entry.get('retired',[])}
        if (source not in closure or source in retired or not set(sa.get('requirements',[]))&{'T17','T19','T21'}
                or source not in snapshot['turn'].get('completed_actions',[])
                or si.get('state')!='OBSERVED' or si.get('binding',{}).get('goal_identity')!=snapshot['goal_identity']
                or si.get('id')!=record['source_operation_id'] or so.get('id')!=si.get('id')
                or si.get('payload_digest')!=digest(sa) or record['source_action_digest']!=si['payload_digest']
                or so.get('kind')!='OBSERVED' or not so.get('evidence')):
            return unknown('OWNER_ZERO_SOURCE_OPERATION_UNVERIFIED')
        e=record['event'];relay=record['relay'];gw=record['gateway'];z=record['zero']
        if (not isinstance(e,dict) or e.get('schema')!='gace.development.event.v1'
                or e.get('project')!={'repository':REPO,'stream':'default'}
                or e.get('source_surface')!='chat' or e.get('task_issue')!=snapshot['owner_current']
                or not re.fullmatch(r'[a-f0-9]{64}',str(e.get('event_id')))
                or not SHA.fullmatch(str(e.get('commit_sha'))) or e['commit_sha']!=so.get('revision')
                or type(e.get('workflow_run_id')) is not int or e['workflow_run_id']<=0
                or not isinstance(e.get('evidence'),list) or so['evidence'] not in e['evidence']
                or not isinstance(e.get('session_id'),str) or not e['session_id']
                or not isinstance(record['source_ref'],str) or not record['source_ref'].startswith('https://github.com/')):
            return unknown('OWNER_ZERO_SOURCE_EVENT_MISMATCH')
        run_url=f"https://github.com/{REPO}/actions/runs/{e['workflow_run_id']}"
        if run_url not in e['evidence']:return unknown('OWNER_ZERO_SOURCE_CI_LOCATOR_MISSING')
        commit=source_api(f"repos/{REPO}/commits/{e['commit_sha']}")
        run=source_api(f"repos/{REPO}/actions/runs/{e['workflow_run_id']}")
        if (commit.get('sha')!=e['commit_sha'] or run.get('id')!=e['workflow_run_id']
                or run.get('head_sha')!=e['commit_sha'] or run.get('repository',{}).get('full_name')!=REPO
                or run.get('status')!='completed' or run.get('conclusion')!='success'):
            return unknown('OWNER_ZERO_SOURCE_CI_UNVERIFIED')
        receipt=relay.get('gateway_receipt',{})
        if (relay.get('schema')!='gace-chat-devlog-relay-meta/v1' or relay.get('repository')!=REPO
                or relay.get('stream')!='default' or any(relay.get(k)!=e.get(k) for k in
                    ('event_id','event_type','outcome','sequence','session_id'))
                or receipt.get('event_id')!=e['event_id'] or receipt.get('source_id')!='gace-devlog-relay'
                or not receipt.get('gateway_event_id')):
            return unknown('OWNER_ZERO_RELAY_ORIGINAL_MISMATCH')
        readback=gw.get('readback',{})
        events=readback.get('events',[])
        if (gw.get('mutation_performed') is not False or gw.get('api_read_exit')!=0
                or gw.get('source_id')!='gace-devlog-relay' or gw.get('event_id')!=e['event_id']
                or readback.get('http_status')!=200 or not isinstance(events,list) or len(events)!=1):
            return unknown('OWNER_ZERO_GATEWAY_READBACK_UNVERIFIED')
        ge=events[0];deliveries=ge.get('deliveries',[])
        if (ge.get('id')!=receipt['gateway_event_id'] or gw.get('expected_gateway_event_id')!=ge.get('id')
                or ge.get('provider_event_id')!=e['event_id'] or ge.get('source_id')!='gace-devlog-relay'
                or ge.get('event_type')!=e['schema'] or ge.get('status')!='received'
                or not isinstance(deliveries,list) or len(deliveries)!=receipt.get('deliveries')):
            return unknown('OWNER_ZERO_GATEWAY_EVENT_MISMATCH')
        delivered=[d for d in deliveries if d.get('destination_id')=='tgserver-development-events'
                   and d.get('status')=='delivered' and d.get('last_status_code')==200
                   and d.get('delivered_at') and d.get('outbox',{}).get('status')=='published']
        if len(delivered)!=1:return unknown('OWNER_ZERO_DELIVERY_NOT_VERIFIED')
        if (not isinstance(z,dict) or set(z)!={'zero_issue','zero_run_id','zero_artifact_id',
                'zero_archive_sha256','source_revision','telegram_message_id'}
                or not re.fullmatch(r'[a-f0-9]{64}',str(z['zero_archive_sha256']))
                or not SHA.fullmatch(str(z['source_revision']))):
            return unknown('OWNER_ZERO_ARTIFACT_LOCATOR_INVALID')
        event={k:e[k] for k in ('event_id','commit_sha','workflow_run_id','session_id','task_issue')}
        event.update(event_sha256=digest(e),telegram_message_id=z['telegram_message_id'])
        query={k:v for k,v in z.items() if k!='telegram_message_id'}
        query.update(owner_current=snapshot['owner_current'],zero_event=event)
        observed=zero_route.recover(query,deepcopy(intent))
        progress=observed.progress or {}
        if (observed.kind!='OBSERVED' or not observed.evidence or observed.revision!=z['source_revision']
                or any(progress.get(k)!=event[k] for k in ('event_id','event_sha256','workflow_run_id','telegram_message_id'))
                or progress.get('source_revision')!=e['commit_sha']
                or progress.get('archive_sha256')!=z['zero_archive_sha256']):
            return unknown('OWNER_ZERO_INDEPENDENT_ARCHIVE_UNVERIFIED')
        measured={'producer_operation_id':pi['id'],'source_operation_id':si['id'],
                  'source_action_digest':si['payload_digest'],'source_ref':record['source_ref'],
                  'original_sha256':digest(record),'event_id':e['event_id'],'event_sha256':digest(e),
                  'gateway_event_id':ge['id'],'delivery_id':delivered[0]['id'],
                  'source_revision':e['commit_sha'],'workflow_run_id':e['workflow_run_id'],
                  'zero_run_id':z['zero_run_id'],'zero_artifact_id':z['zero_artifact_id'],
                  'zero_archive_sha256':z['zero_archive_sha256'],'telegram_message_id':z['telegram_message_id'],
                  'evaluation_source_revision':installed_revision,'canonical_source_delivery_verified':True,
                  'formal_acceptance':False}
        if role[2]=='independent-confirmation':
            prior=snapshot['observations'].get(producer,{})
            if (pi.get('state')!='OBSERVED' or prior.get('kind')!='OBSERVED' or prior.get('id')!=pi['id']
                    or prior.get('progress',{}).get('zero_delivery')!=measured):
                return unknown('OWNER_ZERO_PRODUCER_ORIGINAL_MISMATCH')
        return Observation('OBSERVED',observed.evidence,installed_revision,'OWNER_ZERO_CANONICAL_DELIVERY_READBACK',
                           progress={'zero_delivery':measured,'zero_role':role[2],'operation_id':intent['id'],
                                     'evaluated_snapshot_sha256':digest(snapshot)})
    except (ValueError,KeyError,TypeError,AttributeError,OSError,RuntimeError):
        return unknown('OWNER_ZERO_ORIGINAL_READBACK_UNAVAILABLE')


def _claimed_owner_product_pair(name):
    # Recognition is deliberately broader than permission: malformed
    # descendants of a reserved product role must not fall through to the
    # general owner binding path.
    return any(name==root or name.startswith(root+'-')
               for _,p,q,_,_,_ in OWNER_PRODUCT_PAIRS for root in (p,q))


def bound_runner_pair(snapshot,producer_name,successor_name):
    """Verify the original pair through its one approved Host binding replan.

    The immutable history must actually record the predecessor replacement
    and exact dependency rebind. A matching request ID or a suffix alone does
    not establish the original T10/T11 role.
    """
    actions=snapshot['goal']['actions'];history=snapshot.get('mapping_history',[])
    retired={n for e in history for n in e.get('retired',[])}
    producer=actions.get(producer_name,{});successor=actions.get(successor_name,{})
    if (producer_name in retired or successor_name in retired
            or producer.get('verification_route')!='prepared_host_receipt'
            or not isinstance(producer.get('host_request'),dict)
            or successor.get('depends_on')!=[producer_name]):return False
    from copy import deepcopy
    for index,event in enumerate(history):
        added=event.get('added',[]);removed=event.get('retired',[])
        if added!=[producer_name] or len(removed)!=1:continue
        original=removed[0];record=event.get('dependency_rebindings',{}).get(successor_name)
        if (not isinstance(record,dict) or set(record)!={'before','after'}
                or record['after']!=successor or original not in actions
                or not re.fullmatch(re.escape(original)+r'-host-[a-f0-9]{12}',producer_name)):return False
        prior=deepcopy(snapshot);prior['mapping_history']=history[:index]
        prior['goal']['actions'][successor_name]=deepcopy(record['before'])
        x=owner_product_pair_role(prior,original);y=owner_product_pair_role(prior,successor_name)
        if (x is None or x[0]!='runner' or x[2]!='execution'
                or y!=('runner',x[1],'independent-confirmation')):return False
        # Only the expected binding-specific fields may differ.
        old=actions[original]
        changed={k for k in set(old)|set(producer) if old.get(k)!=producer.get(k)}
        if changed-{'source_revision','verification_route','host_request','owner_host_source_ref'}:return False
        return True
    return False


# Owner operation evidence, not a new dispatch route or a formal verdict.
# Each supported kind has fixed required facts and checks actual original
# stdout. The installed owner must separately authorize the exact readback
# command and criterion; a successful receipt alone is never sufficient.
OWNER_READBACK_ROUTES=frozenset(('owner_execution_readback','owner_deploy_readback','owner_placement_readback'))
_OWNER_KINDS={
    'owner_execution_readback':frozenset(('dev_job','runtime_checkpoint')),
    'owner_deploy_readback':frozenset(('service_deploy',)),
    'owner_placement_readback':frozenset(('dev_job_admission','candidate_placement'))}
_OWNER_FACTS={
    'dev_job':('request_id','session','repository','project_item','base_sha','candidate_binding_sha256','workspace_head','stdout_sha256','changed'),
    'runtime_checkpoint':('owner_current','goal_identity','snapshot_revision','phase','pending_sha256','snapshot_sha256','protected_store_readback_verified'),
    'service_deploy':('request_id','repository','service','source_sha','compose_digest','compose_override_digests','container_id','created_image','http_health'),
    'dev_job_admission':('owner_current','project_item','mutation_owner','change_unit','repository','root','branch','expected_sha','session','candidate_binding_sha256','owner_revision','policy_sha256'),
    'candidate_placement':('owner_current','project_item_id','mutation_owner','change_unit','branch','head','placement_realpath','canonical_parent_realpath')}


def owner_readback_spec(action):
    """No caller-selected check names, arbitrary output paths, or PASS flags."""
    spec=action.get('owner_readback'); route=action.get('verification_route')
    if not isinstance(spec,dict) or set(spec)!={'kind','facts'} or spec['kind'] not in _OWNER_KINDS.get(route,()):return None
    kind=spec['kind'];facts=spec['facts']
    if not isinstance(facts,dict) or set(facts)!=set(_OWNER_FACTS[kind]):return None
    for k,v in facts.items():
        if k in ('snapshot_revision',):
            if type(v) is not int or v<0:return None
        elif k=='protected_store_readback_verified':
            if v is not True:return None
        elif k in ('changed','compose_override_digests'):
            if not isinstance(v,list) or len(v)>128 or any(not isinstance(x,str) or not x for x in v):return None
            if k=='compose_override_digests' and any(not re.fullmatch(r'[a-f0-9]{64}',x) for x in v):return None
        elif k in ('request_id','session'):
            if not isinstance(v,str) or not re.fullmatch(r'req_[a-f0-9]{24}',v):return None
        elif k in ('base_sha','workspace_head','source_sha','expected_sha','head','owner_revision'):
            if not isinstance(v,str) or not SHA.fullmatch(v):return None
        elif k.endswith('_sha256') or k in ('goal_identity','compose_digest'):
            if not isinstance(v,str) or not re.fullmatch(r'[a-f0-9]{64}',v):return None
        elif not isinstance(v,str) or not v.strip() or len(v)>1024:return None
    if facts.get('owner_current',action.get('owner_current'))!=action.get('owner_current'):return None
    if facts.get('repository',REPO)!=REPO:return None
    if kind=='runtime_checkpoint' and facts['phase'] not in ('ACTIVE','MASTER_PAUSED','VERIFIED_COMPLETE'):return None
    # The adopted service deploy writer returns Docker's actual Created|Image
    # identity, not Image alone; Compose can return a 12-64 digit container ID.
    if kind=='service_deploy' and (not re.fullmatch(r'[a-f0-9]{12,64}',facts['container_id'])
            or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]\d{2}:\d{2})\|sha256:[a-f0-9]{64}',facts['created_image'])):return None
    return spec


def owner_original_output(action,archive,proof):
    """Read semantic facts only from the adopted, correlated original ZIP.

    Successful comparison is operation evidence, not admission, completion or
    independent acceptance of any downstream requirement. Nothing in the output
    can authorize a write. The separate installed owner controls applicability.
    """
    import json,zipfile
    from hashlib import sha256
    spec=owner_readback_spec(action)
    if spec is None:return None
    def unique(rows):
        out={}
        for k,v in rows:
            if k in out:raise ValueError('DUPLICATE_OWNER_OUTPUT_KEY')
            out[k]=v
        return out
    try:
        meta=proof['streams']['stdout'];stderr=proof['streams']['stderr']
        if type(meta['bytes']) is not int or not 0<meta['bytes']<=256*1024 or stderr['bytes']!=0:return None
        with zipfile.ZipFile(archive) as z:
            if z.getinfo('stdout.txt').file_size!=meta['bytes']:return None
            raw=z.read('stdout.txt')
        if sha256(raw).hexdigest()!=meta['sha256'] or len(raw.decode('utf-8'))!=meta['chars']:return None
        def reject(_):raise ValueError('NONFINITE_OWNER_OUTPUT')
        out=json.loads(raw,object_pairs_hook=unique,parse_constant=reject)
        if not isinstance(out,dict):return None
        result=owner_original_record(action,out)
        return {**result,'stdout_sha256':meta['sha256']} if result is not None else None
    except (OSError,ValueError,KeyError,TypeError,RuntimeError,zipfile.BadZipFile):return None



def owner_original_record(action,out):
    """Shared semantic criteria for an authenticated archive or owner-local ledger.

    This validates facts only; the caller must independently establish the
    original's provenance and authority. No candidate chooses a ledger path.
    """
    from hashlib import sha256
    spec=owner_readback_spec(action)
    if spec is None or not isinstance(out,dict):return None
    try:
        kind=spec['kind']; facts=spec['facts']
        if kind=='dev_job':
            if (type(out.get('job_exit')) is not int or out['job_exit']!=0 or
                    any(out.get(k) is not False for k in ('timed_out','output_limit_exceeded','workspace_budget_exceeded','stdout_truncated','stderr_truncated')) or
                    not isinstance(out.get('stdout'),str)):return None
            actual={**out,'stdout_sha256':sha256(out['stdout'].encode()).hexdigest()}
        elif kind=='service_deploy':
            after=out.get('after')
            if out.get('state')!='SERVICE_DEPLOY_PASS' or not isinstance(after,dict) or after.get('container_id')!=out.get('container_id'):return None
            actual={**out,'created_image':after.get('created_image')}
        elif kind=='runtime_checkpoint':
            projection=out.get('projection')
            if not isinstance(projection,dict) or projection.get('schema')!='cu40-next.current-checkpoint.v2':return None
            from cu40_next_current import validate_projection
            validate_projection(projection)
            if out.get('revision')!=projection['revision'] or out.get('snapshot_sha256')!=projection['snapshot_sha256']:return None
            actual={**projection,'snapshot_revision':projection['revision'],'protected_store_readback_verified':out.get('protected_store_readback_verified')}
        elif kind=='dev_job_admission':
            if out.get('state')!='REGISTERED_DEV_JOB_READBACK' or out.get('dispatch_authorized') is not False or out.get('protected_writer_admitted') is not False:return None
            actual=out
        else:
            # Existing Current/placement reader explicitly distinguishes
            # placement from admission. Never promote it to dev.job admission.
            if out.get('state')!='CURRENT_AND_ISOLATED_PLACEMENT_VERIFIED' or out.get('candidate_source_verified') is not True or out.get('dispatch_authorized') is not False:return None
            actual=out.get('placement')
        if not isinstance(actual,dict) or any(k not in actual or type(actual[k]) is not type(v) or actual[k]!=v for k,v in facts.items()):return None
        return {'kind':kind,'facts_sha256':digest(facts),'formal_acceptance':False}
    except (ValueError,KeyError,TypeError,RuntimeError):return None


def owner_local_original_verifier(reader,authorize,*,fallback=None):
    """Read an explicitly mapped existing record, never dispatch a Host effect.

    The installed owner reader supplies the original record and actual source
    revision. The exact pending action is checked before and after reading.
    The candidate is deliberately empty: facts are in the persisted mapping.
    """
    if not callable(reader) or not callable(authorize):raise ValueError('OWNER_LOCAL_CAPABILITY_INVALID')
    def verify(action,intent,candidate):
        spec=owner_readback_spec(action)
        local=(spec is not None and spec['kind']!='candidate_placement'
            and action.get('effect')=='observe' and not action.get('host_request')
            and not intent.get('prepared_host')
            and action.get('runtime_route') in (None,action.get('verification_route')))
        if intent.get('payload_digest')!=digest(action):return Observation('UNKNOWN',detail='OWNER_LOCAL_ACTION_BINDING_MISMATCH')
        if authorize(action,intent) is not True:return Observation('UNKNOWN',detail='OWNER_READBACK_AUTHORITY_UNVERIFIED')
        if not local:
            if callable(fallback):return fallback(action,intent,candidate)
            return Observation('UNKNOWN',detail='OWNER_LOCAL_ORIGINAL_MAPPING_UNSUPPORTED')
        if candidate!={}:return Observation('UNKNOWN',detail='OWNER_LOCAL_CANDIDATE_MUST_BE_EMPTY')
        try:
            proof=reader(action,intent,authorize)
            if not isinstance(proof,dict) or set(proof)!={'record','source_revision'}:
                return Observation('UNKNOWN',detail='OWNER_LOCAL_ORIGINAL_UNAVAILABLE')
            revision=proof['source_revision']; record=proof['record']
            if not isinstance(revision,str) or not SHA.fullmatch(revision) or revision!=action.get('source_revision'):
                return Observation('UNKNOWN',detail='OWNER_LOCAL_SOURCE_REVISION_MISMATCH')
            kind=spec['kind']; revision_key={'dev_job':'base_sha','service_deploy':'source_sha','dev_job_admission':'expected_sha'}.get(kind)
            if revision_key is not None and (not isinstance(record,dict) or record.get(revision_key)!=revision):
                return Observation('UNKNOWN',detail='OWNER_LOCAL_SOURCE_REVISION_MISMATCH')
            semantic=owner_original_record(action,record)
            if semantic is None:return Observation('UNKNOWN',detail='OWNER_LOCAL_ORIGINAL_FACTS_UNVERIFIED')
            record_sha=digest(record)
            if authorize(action,intent) is not True:return Observation('UNKNOWN',detail='OWNER_READBACK_AUTHORITY_CHANGED')
            return Observation('OBSERVED','owner-ledger-sha256:'+record_sha,revision,'OWNER_LOCAL_ORIGINAL_READBACK',
                progress={**semantic,'record_sha256':record_sha,'operation_id':intent['id']})
        except (OSError,ValueError,KeyError,TypeError,RuntimeError):
            return Observation('UNKNOWN',detail='OWNER_LOCAL_ORIGINAL_UNAVAILABLE')
    return verify


def owner_readback_verifier(receipt_route, authorize, *, fallback=None):
    """Compose the existing exact Host packet verifier with owner semantics.

    The authorization is readback/criterion authority from the installed owner,
    not a candidate flag or an execution grant. Unknown effects retain their IDs.
    A legacy mapping may use a separately installed original verifier; never
    infer missing semantics from a generic successful Host receipt.
    """
    from cu40_next_host_packet import prepared_host_verifier
    if receipt_route.effect!='observe' or not callable(authorize):raise ValueError('OWNER_READBACK_CAPABILITY_INVALID')
    verify=prepared_host_verifier(receipt_route)
    def read(action,intent,candidate):
        if intent.get('payload_digest')!=digest(action):return Observation('UNKNOWN',detail='OWNER_READBACK_ACTION_BINDING_MISMATCH')
        if not intent.get('prepared_host'):
            if action.get('host_request') is not None:return Observation('UNKNOWN',detail='OWNER_ORIGINAL_PACKET_REQUIRED')
            if callable(fallback):
                if authorize(action,intent) is not True:return Observation('UNKNOWN',detail='OWNER_READBACK_AUTHORITY_UNVERIFIED')
                return fallback(action,intent,candidate)
            return Observation('UNKNOWN',detail='OWNER_ORIGINAL_MAPPING_OR_CAPABILITY_MISSING')
        if owner_readback_spec(action) is None:return Observation('UNKNOWN',detail='OWNER_ORIGINAL_MAPPING_INVALID')
        if authorize(action,intent) is not True:return Observation('UNKNOWN',detail='OWNER_READBACK_AUTHORITY_UNVERIFIED')
        return verify(action,intent,candidate)
    return read

def bind_owner_successor(runtime, expected_revision, *, action_name, producer_name, kind, facts, source_revision, original_reader, mapping_authorizer):
    """Bind only one not-yet-started observation to its actual predecessor.

    An owner-approved criterion is separate from the recovered original. Do not
    infer a registry/placement/execution result from a successful dispatch. The
    existing compact replan preserves old mappings and descendant identities.
    """
    from copy import deepcopy
    from cu40_next_runtime import Conflict
    if not callable(original_reader) or not callable(mapping_authorizer):raise Conflict('OWNER_SUCCESSOR_CAPABILITY_REQUIRED')
    saved=runtime._load()
    if saved['revision']!=expected_revision:raise Conflict('STALE_REVISION')
    old=saved['goal']['actions'].get(action_name);producer=saved['intents'].get(producer_name);observed=saved['observations'].get(producer_name)
    if (not old or old.get('effect')!='observe' or action_name in saved['intents'] or action_name in saved['turn']['blocked_actions']
            or old.get('host_request') or producer_name not in old.get('depends_on',[]) or not producer or producer.get('state')!='OBSERVED'
            or not observed or observed.get('kind')!='OBSERVED' or observed.get('id')!=producer.get('id')):
        raise Conflict('OWNER_SUCCESSOR_PREDECESSOR_UNVERIFIED')
    if saved.get('owner_current')=='https://github.com/G-ACE-inc/server-core/issues/445' and (_claimed_owner_product_pair(action_name) or _claimed_owner_product_pair(producer_name)):
        if kind!='dev_job' or not bound_runner_pair(saved,producer_name,action_name):
            raise Conflict('OWNER_PRODUCT_SUCCESSOR_ORIGINAL_ROLE_UNVERIFIED')
    route=next((r for r,kinds in _OWNER_KINDS.items() if kind in kinds),None)
    if route is None or kind=='candidate_placement' or route not in runtime.routes:raise Conflict('OWNER_SUCCESSOR_KIND_UNSUPPORTED')
    mapped=deepcopy(old);mapped.update(owner_readback={'kind':kind,'facts':deepcopy(facts)},source_revision=source_revision,
        verification_route=route,runtime_route=route)
    if owner_readback_spec(mapped) is None or not isinstance(source_revision,str) or not SHA.fullmatch(source_revision):raise Conflict('OWNER_SUCCESSOR_CRITERION_INVALID')
    revision_key={'dev_job':'base_sha','service_deploy':'source_sha','dev_job_admission':'expected_sha'}.get(kind)
    if revision_key is not None and facts.get(revision_key)!=source_revision:raise Conflict('OWNER_SUCCESSOR_SOURCE_MISMATCH')
    # For an actual request result, correlate its original request, not a new
    # candidate-selected ID. Other kinds still require independently approved
    # source identity and semantic comparison below.
    original_request=producer.get('prepared_host',{}).get('request_id')
    if kind in ('dev_job','service_deploy'):
        if not original_request:original_request=(observed.get('progress') or {}).get('request_id')
        if not original_request or facts.get('request_id')!=original_request:raise Conflict('OWNER_SUCCESSOR_REQUEST_MISMATCH')
    binding={'goal_identity':saved['goal_identity'],'producer_operation_id':producer['id'],'producer_observation_sha256':digest(observed),
        'previous_mapping_sha256':digest(old),'new_mapping_sha256':digest(mapped)}
    if mapping_authorizer(deepcopy(binding)) is not True:raise Conflict('OWNER_SUCCESSOR_MAPPING_UNAUTHORIZED')
    original=original_reader(deepcopy(mapped),deepcopy(binding))
    if (not isinstance(original,dict) or set(original)!={'record','source_revision'} or original['source_revision']!=source_revision
            or owner_original_record(mapped,original['record']) is None):raise Conflict('OWNER_SUCCESSOR_ORIGINAL_UNVERIFIED')
    if mapping_authorizer(deepcopy(binding)) is not True or runtime._load()['revision']!=expected_revision:raise Conflict('OWNER_SUCCESSOR_AUTHORITY_CHANGED')
    replacement=action_name+'-bound-'+digest(mapped)[:12]
    return runtime.replan_dependency(expected_revision,replaced_action=action_name,replacement_name=replacement,replacement=mapped,
        reason='Bind exact existing owner readback to original observed predecessor and approved criterion.',evidence=observed['evidence'])

def _delivery_parent(runtime, expected_revision, name, kinds):
    """Owner-only mapping entry; do not replace the original product action."""
    from cu40_next_runtime import Conflict
    from cu40_next_protected_store import ProtectedStore
    runtime._assert_write_authority();snapshot=runtime._load()
    if snapshot['revision']!=expected_revision:raise Conflict('STALE_REVISION')
    role=owner_product_pair_role(snapshot,name)
    if (not runtime.product_scope or runtime.isolated or not isinstance(runtime.store,ProtectedStore) or snapshot['phase']!='ACTIVE'
            or role is None or role[0] not in kinds or role[2]!='execution'
            or name in snapshot['intents'] or snapshot['turn'].get('mutation_scope')=='read_only'
            or not SHA.fullmatch(str(runtime.installed_revision))):
        raise Conflict('OWNER_DELIVERY_PRODUCER_NOT_BINDABLE')
    return snapshot,role,snapshot['goal']['actions'][name]


def _bind_delivery_children(runtime,snapshot,parent,children,mapping_authorizer,authority_evidence):
    from copy import deepcopy
    from cu40_next_runtime import Conflict
    if not callable(mapping_authorizer) or not isinstance(authority_evidence,str) or not authority_evidence.startswith('https://'):
        raise Conflict('OWNER_DELIVERY_MAPPING_AUTHORITY_REQUIRED')
    existing={n:a for n,a in snapshot['goal']['actions'].items() if a.get('owner_delivery_parent',{}).get('action')==parent}
    binding={'goal_identity':snapshot['goal_identity'],'parent_action':parent,
        'parent_digest':digest(snapshot['goal']['actions'][parent]),'source_revision':runtime.installed_revision,
        'children':{n:digest(a) for n,a in children.items()},'authority_evidence':authority_evidence}
    if mapping_authorizer(deepcopy(binding)) is not True:raise Conflict('OWNER_DELIVERY_MAPPING_UNAUTHORIZED')
    if existing:
        if existing!=children:raise Conflict('OWNER_DELIVERY_EXISTING_MAPPING_DIFFERS')
        return runtime.status()
    runtime._assert_write_authority()
    if runtime._load()!=snapshot or mapping_authorizer(deepcopy(binding)) is not True:raise Conflict('OWNER_DELIVERY_MAPPING_AUTHORITY_CHANGED')
    return runtime.replan(snapshot['revision'],add_actions=children,retire_actions=[],
        reason='Connect actual producer work to original owner delivery without retiring its requirements or prerequisites.',evidence=authority_evidence)


def bind_owner_delivery_hosts(runtime,expected_revision,*,action_name,host_specs,authority_evidence,mapping_authorizer):
    """T17: two exact existing Host packet routes; no aggregate send or new writer."""
    from copy import deepcopy
    from hashlib import sha256
    from cu40_next_runtime import Conflict
    from scripts.chat_host_command_prepare import validate_command,python_command
    snapshot,role,parent=_delivery_parent(runtime,expected_revision,action_name,{'both-hosts'})
    if not isinstance(host_specs,dict) or set(host_specs)!={'gserver','contabo'} or not callable(runtime.host_source_reader):
        raise Conflict('OWNER_BOTH_HOSTS_CAPABILITIES_REQUIRED')
    children={}
    for target in ('gserver','contabo'):
        spec=host_specs[target];name=action_name+'-actual-'+target
        try:
            if set(spec)!={'draft','language','source','source_ref'}:raise ValueError('shape')
            d=deepcopy(spec['draft']);c=d['chat_decision_checkpoint'];h=d['bounded_host_request'];src=spec['source']
            if (set(d)!={'chat_decision_checkpoint','bounded_host_request','gitops_request','source_reflect_request'}
                    or c.get('scope')!=snapshot['turn']['scope'] or c.get('profile')!='GPT_CHAT' or c.get('phase')!='START'
                    or c.get('remaining_actions')!=[action_name] or c.get('mutation_scope')!=snapshot['turn']['mutation_scope']
                    or h.get('enabled') is not True or h.get('command_id')!='host.command' or 'command' in h
                    or h.get('repository')!=('seigo-gace/G-ACEserver' if target=='gserver' else REPO) or (h.get('host_target') or 'contabo')!=target
                    or not SHA.fullmatch(str(h.get('repo_sha'))) or d['gitops_request']!={'enabled':False} or d['source_reflect_request']!={'enabled':False}
                    or not isinstance(h.get('parallel_resources'),list) or not h['parallel_resources'] or len(set(h['parallel_resources']))!=len(h['parallel_resources'])
                    or not all(isinstance(x,str) and x for x in h['parallel_resources'])
                    or spec['language'] not in ('bash','python') or not isinstance(src,str) or not src.strip() or len(src.encode())>180000
                    or not re.fullmatch(r'[a-f0-9]{64}',str(spec['source_ref']))):raise ValueError('contract')
            if target=='contabo' and (h['repo_sha']!=runtime.installed_revision or h.get('source_context')):
                context=h.get('source_context',{})
                if context.get('repository')!=REPO or context.get('source_sha')!=runtime.installed_revision:raise ValueError('candidate pin')
            normalized=src.replace('\r\n','\n');validate_command(python_command(normalized) if spec['language']=='python' else normalized)
            c['remaining_actions']=[name]
        except (ValueError,KeyError,TypeError,AttributeError):raise Conflict('OWNER_BOTH_HOSTS_PACKET_INVALID') from None
        a=deepcopy(parent);a.update(description='Execute approved '+target+' Host operation for '+action_name,
            source_revision=runtime.installed_revision,resources=deepcopy(h['parallel_resources']),runtime_route=None,
            verification_route='prepared_host_receipt',owner_host_source_ref=spec['source_ref'],
            host_request={'draft':d,'language':spec['language'],'source_sha256':sha256(src.encode()).hexdigest()},
            owner_delivery_parent={'action':action_name,'digest':digest(parent),'kind':role[0],'target':target})
        children[name]=a
    return _bind_delivery_children(runtime,snapshot,action_name,children,mapping_authorizer,authority_evidence)


def bind_owner_native_work(runtime,expected_revision,*,action_name,work,authority_evidence,mapping_authorizer):
    """Bind actual consumer/correction/trial work to its original producer.

    Use only the existing native verifier and packet path. Each owner-approved
    task has an exact scope, paths and independent verifier; binding creates no
    result, no external AI invocation and no permission for a new effect.
    """
    from copy import deepcopy
    from cu40_next_runtime import Conflict
    from cu40_next_comparison import IDENTITY
    snapshot,role,parent=_delivery_parent(runtime,expected_revision,action_name,{'consumer','cross-chat','comparison','correction'})
    if (not isinstance(work,list) or not 1<=len(work)<=24 or not callable(runtime.work_receipt_reader)
            or 'native_effect_readback' not in runtime.verifiers):raise Conflict('OWNER_NATIVE_WORK_CAPABILITIES_REQUIRED')
    children={};pairs={};seen_resources=set();kind=role[0]
    request_ids={a.get('request_id') for a in snapshot['goal']['actions'].values() if isinstance(a.get('request_id'),str)}
    for idx,spec in enumerate(work):
        name=action_name+'-actual-work-'+str(idx+1);extra={'trial'} if kind=='comparison' else set()
        required={'description','resources','work_paths','expected_tests','after'}|extra
        if not isinstance(spec,dict) or set(spec) not in (required,required|{'request_id','required_ci'}):raise Conflict('OWNER_NATIVE_WORK_SPEC_INVALID')
        if (not isinstance(spec['description'],str) or not spec['description'].strip()
                or any(not isinstance(spec[k],list) or not spec[k] or len(set(spec[k]))!=len(spec[k]) or not all(isinstance(x,str) and x for x in spec[k]) for k in ('resources','work_paths','expected_tests'))
                or not isinstance(spec['after'],list) or len(set(spec['after']))!=len(spec['after'])
                or any(type(i) is not int or not 1<=i<=idx for i in spec['after'])):raise Conflict('OWNER_NATIVE_WORK_SPEC_INVALID')
        if any(path.startswith('/') or '..' in path.split('/') for path in spec['work_paths']):raise Conflict('OWNER_NATIVE_WORK_PATH_INVALID')
        a=deepcopy(parent);a.update(description=spec['description'],resources=deepcopy(spec['resources']),work_paths=deepcopy(spec['work_paths']),expected_tests=deepcopy(spec['expected_tests']),
            work_kind='DEBUG_TOOL' if kind=='correction' else 'IMPLEMENTATION_TOOL',source_revision=runtime.installed_revision,
            runtime_route=None,verification_route='native_effect_readback',
            depends_on=list(dict.fromkeys(parent['depends_on']+[action_name+'-actual-work-'+str(i) for i in spec['after']])),
            owner_delivery_parent={'action':action_name,'digest':digest(parent),'kind':kind})
        if 'request_id' in spec:
            request_id=spec['request_id'];checks=spec['required_ci']
            if (not isinstance(request_id,str) or not re.fullmatch(r'req_[a-f0-9]{24}',request_id)
                    or request_id in request_ids or not isinstance(checks,list) or not checks
                    or len(checks)>16):raise Conflict('OWNER_NATIVE_DEV_JOB_BINDING_INVALID')
            inventory=set()
            for row in checks:
                if (not isinstance(row,dict) or set(row)!={'workflow_path','event','required_jobs'}
                        or not isinstance(row['workflow_path'],str) or not re.fullmatch(r'\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml',row['workflow_path'])
                        or row['event'] not in ('push','pull_request') or not isinstance(row['required_jobs'],list)
                        or not row['required_jobs'] or any(not isinstance(j,str) or not j for j in row['required_jobs'])
                        or len(set(row['required_jobs']))!=len(row['required_jobs'])):raise Conflict('OWNER_NATIVE_DEV_JOB_BINDING_INVALID')
                key=(row['workflow_path'],row['event'],tuple(sorted(row['required_jobs'])))
                if key in inventory:raise Conflict('OWNER_NATIVE_DEV_JOB_BINDING_INVALID')
                inventory.add(key)
            request_ids.add(request_id)
            a.update(request_id=request_id,required_ci=deepcopy(checks))
        if kind=='comparison':
            t=spec['trial'];condition=t.get('condition',{}) if isinstance(t,dict) else {}
            if (not isinstance(t,dict) or set(t)!={'pair_id','engine','condition','required_requirements'} or t['engine'] not in ('baseline','next')
                    or not isinstance(t['pair_id'],str) or not t['pair_id'] or set(condition)!=set(IDENTITY)
                    or not all(isinstance(v,str) and v for v in condition.values()) or not SHA.fullmatch(condition['start_sha'])
                    or any(not re.fullmatch(r'[a-f0-9]{64}',condition[k]) for k in ('requirements_digest','tools_digest','authority_digest','cost_policy_digest'))
                    or not isinstance(t['required_requirements'],list) or not t['required_requirements'] or len(set(t['required_requirements']))!=len(t['required_requirements'])
                    or not all(isinstance(x,str) and x for x in t['required_requirements'])
                    or set(spec['resources'])&seen_resources or spec['after']):raise Conflict('OWNER_MATCHED_TRIAL_SPEC_INVALID')
            pair=pairs.setdefault(t['pair_id'],{})
            if t['engine'] in pair:raise Conflict('OWNER_MATCHED_TRIAL_DUPLICATE')
            pair[t['engine']]=(condition,t['required_requirements']);seen_resources.update(spec['resources'])
            a['owner_trial']=deepcopy(t);a['description']+=' ['+t['engine']+' '+t['pair_id']+']'
        children[name]=a
    if kind=='comparison' and (len(pairs)<3 or any(set(p)!={'baseline','next'} or p['baseline']!=p['next'] for p in pairs.values())):
        raise Conflict('OWNER_MATCHED_TRIAL_CONDITIONS_DIFFER')
    return _bind_delivery_children(runtime,snapshot,action_name,children,mapping_authorizer,authority_evidence)


def delivery_children(snapshot,parent):
    """Return only the exact live child mappings of this producer."""
    action=snapshot['goal']['actions'].get(parent,{})
    retired={n for e in snapshot.get('mapping_history',[]) for n in e.get('retired',[])}
    from cu40_next_runtime import Conflict
    children={n:a for n,a in snapshot['goal']['actions'].items() if n not in retired
              and a.get('owner_delivery_parent',{}).get('action')==parent}
    if any(a['owner_delivery_parent'].get('digest')!=digest(action) for a in children.values()):
        raise Conflict('OWNER_DELIVERY_CHILD_PARENT_CHANGED')
    if not children and any(a.get('owner_delivery_parent',{}).get('action')==parent for a in snapshot['goal']['actions'].values()):
        raise Conflict('OWNER_DELIVERY_CHILDREN_RETIRED')
    return children


def bind_owner_host_effect(runtime, expected_revision, *, action_name, verification_name, source_revision, draft, language, source, authority_evidence, mapping_authorizer, source_ref=None):
    """Bind the approved concrete effect, before reserving a Host request.

    The execution receipt and downstream semantic observation are separate.
    Only the trusted owner entry supplies the command and approval. A mapping
    is not a dispatch grant; the existing send-time authorizer remains required.
    """
    from copy import deepcopy
    from hashlib import sha256
    from cu40_next_runtime import Conflict
    from scripts.chat_host_command_prepare import validate_command, python_command
    if not callable(mapping_authorizer):raise Conflict('OWNER_EFFECT_MAPPING_AUTHORITY_REQUIRED')
    saved=runtime._load()
    if saved['revision']!=expected_revision:raise Conflict('STALE_REVISION')
    old=saved['goal']['actions'].get(action_name);verify=saved['goal']['actions'].get(verification_name);turn=saved['turn']
    blocked=turn.get('blocked_actions',{});intents=saved['intents']
    if (saved['phase']!='ACTIVE' or not old or not verify or old.get('effect')!='mutate' or verify.get('effect')!='observe'
            or old.get('runtime_route') is not None or old.get('verification_route') not in OWNER_READBACK_ROUTES
            or old.get('host_request') is not None or old.get('owner_readback') is not None
            or verify.get('verification_route') not in OWNER_READBACK_ROUTES or verify.get('host_request') is not None
            or action_name not in verify.get('depends_on',[]) or action_name in intents or verification_name in intents
            or action_name in blocked or verification_name in blocked or turn.get('mutation_scope')=='read_only'):
        raise Conflict('OWNER_EFFECT_STAGE_NOT_BINDABLE')
    if saved.get('owner_current')=='https://github.com/G-ACE-inc/server-core/issues/445' and (_claimed_owner_product_pair(action_name) or _claimed_owner_product_pair(verification_name)):
        first=owner_product_pair_role(saved,action_name);second=owner_product_pair_role(saved,verification_name)
        if first is None or first[0]!='runner' or first[2]!='execution' or second!=('runner',first[1],'independent-confirmation'):
            raise Conflict('OWNER_PRODUCT_HOST_PAIR_ROLE_UNVERIFIED')
    if (not isinstance(source_revision,str) or not SHA.fullmatch(source_revision)
            or runtime.installed_revision not in (None,source_revision)
            or not isinstance(authority_evidence,str) or not authority_evidence.startswith('https://')
            or language not in ('bash','python') or not isinstance(source,str) or not source.strip() or len(source.encode())>180000):
        raise Conflict('OWNER_EFFECT_SOURCE_OR_APPROVAL_INVALID')
    d=deepcopy(draft)
    try:
        checkpoint=d['chat_decision_checkpoint'];request=d['bounded_host_request']
        if (set(d)!={'chat_decision_checkpoint','bounded_host_request','gitops_request','source_reflect_request'}
                or checkpoint.get('scope')!=turn.get('scope') or checkpoint.get('scope')!={'current':old['owner_current'],'intent':old['intent']}
                or checkpoint.get('profile')!='GPT_CHAT' or checkpoint.get('phase')!='START' or checkpoint.get('remaining_actions')!=[action_name]
                or checkpoint.get('mutation_scope')!=turn.get('mutation_scope') or request.get('enabled') is not True
                or request.get('command_id')!='host.command' or 'command' in request or request.get('repository')!=REPO
                or sorted(request['parallel_resources'])!=sorted(old['resources'])
                or d['gitops_request']!={'enabled':False} or d['source_reflect_request']!={'enabled':False}):
            raise ValueError('scope')
        normalized=source.replace('\r\n','\n');validate_command(python_command(normalized) if language=='python' else normalized)
    except (ValueError,KeyError,TypeError,AttributeError):raise Conflict('OWNER_EFFECT_HOST_CONTRACT_INVALID') from None
    mapped=deepcopy(old);mapped.update(source_revision=source_revision,runtime_route=None,verification_route='prepared_host_receipt',
        host_request={'draft':d,'language':language,'source_sha256':sha256(source.encode()).hexdigest()})
    # An opaque reference is supplied by the actual owner to its existing
    # protected source reader. Never save the raw source in the action mapping.
    if source_ref is not None:
        if not isinstance(source_ref,str) or not re.fullmatch(r'[a-f0-9]{64}',source_ref):
            raise Conflict('OWNER_HOST_SOURCE_REFERENCE_INVALID')
        if not callable(getattr(runtime,'host_source_reader',None)):
            raise Conflict('OWNER_HOST_SOURCE_READER_UNCONNECTED')
        mapped['owner_host_source_ref']=source_ref
    elif not getattr(runtime,'isolated',True):
        raise Conflict('OWNER_HOST_SOURCE_REFERENCE_REQUIRED')
    replacement=action_name+'-host-'+digest(mapped)[:12];checkpoint['remaining_actions']=[replacement]
    binding={'goal_identity':saved['goal_identity'],'previous_action':action_name,'replacement_action':replacement,
        'previous_mapping_sha256':digest(old),'new_mapping_sha256':digest(mapped),'semantic_action':verification_name,
        'semantic_mapping_sha256':digest(verify),'authority_evidence':authority_evidence}
    if mapping_authorizer(deepcopy(binding)) is not True:raise Conflict('OWNER_EFFECT_MAPPING_UNAUTHORIZED')
    if runtime._load()['revision']!=expected_revision or mapping_authorizer(deepcopy(binding)) is not True:raise Conflict('OWNER_EFFECT_MAPPING_AUTHORITY_CHANGED')
    return runtime.replan_dependency(expected_revision,replaced_action=action_name,replacement_name=replacement,replacement=mapped,
        reason='Bind exact approved Host effect; independent semantic observation remains required.',evidence=authority_evidence)
