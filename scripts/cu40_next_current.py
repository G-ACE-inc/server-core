"""Existing Project/Current readback and versioned checkpoint projection.

No Issue PATCH or Project mutation: GitHub Issue REST writes do not provide a
verified compare-and-swap boundary here. The codec is for the existing owning
Current and private artifact locator, not a second live store or admission.
"""
import json
import re
from hashlib import sha256
from cu40_next_runtime import Conflict, digest

PROJECT='PVT_kwHODOQFoM4BEJII'
BEGIN='<!-- CU40_NEXT_CHECKPOINT_V1_BEGIN -->'
END='<!-- CU40_NEXT_CHECKPOINT_V1_END -->'
HEX64=re.compile(r'[a-f0-9]{64}\Z')
ISSUE=re.compile(r'https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/issues/[1-9][0-9]*\Z')


def recover_current(owner, mutation_owner, change_unit, *, fetch=None, fetch_issue=None):
    """Use adopted selected Project recovery. The readback is context only."""
    from scripts.gace_project_current_recovery import recover, gh_graphql, gh_issue
    if not isinstance(owner,str) or not ISSUE.fullmatch(owner) or not mutation_owner or not change_unit:
        raise Conflict('CURRENT_IDENTITY_INVALID')
    report=recover(PROJECT,fetch=fetch or gh_graphql,fetch_issue=fetch_issue or gh_issue,
                   issue_urls=[owner],include_body=True)
    items=report['issue_items']
    if len(items)!=1: raise Conflict('CURRENT_REGISTRATION_AMBIGUOUS')
    item=items[0];fields=item['fields']
    if (item['issue_url']!=owner or item['state']!='OPEN' or item['recovery']!='READY_FOR_OWNER_CURRENT_RECHECK'
            or fields.get('Mutation Owner')!=mutation_owner or fields.get('Change Unit')!=change_unit
            or fields.get('Project state mismatch')=='YES' or item['missing_fields']):
        raise Conflict('CURRENT_OWNER_OR_GATE_UNVERIFIED')
    if sha256(item['current_body'].encode()).hexdigest()!=item['current_body_sha256']:
        raise Conflict('CURRENT_BODY_DIGEST_MISMATCH')
    return {'current':item,'project_id':PROJECT,'dispatch_authorized':False,'atomic_writer_verified':False}


def _unique_pairs(pairs):
    d={}
    for k,v in pairs:
        if k in d: raise Conflict('CHECKPOINT_DUPLICATE_KEY')
        d[k]=v
    return d


def _valid_ref(value):
    if not isinstance(value,dict) or set(value)!={'repository','run_id','artifact_id','artifact_sha256'}:
        raise Conflict('PRIVATE_ARTIFACT_REF_INVALID')
    # Reuse existing protected TGserver output repository. This is a locator,
    # NOT proof that a generic snapshot publishing mechanism exists there.
    if (value['repository']!='seigo-gace/TGserver' or type(value['run_id']) is not int or value['run_id']<=0
            or type(value['artifact_id']) is not int or value['artifact_id']<=0
            or not HEX64.fullmatch(str(value['artifact_sha256']))):
        raise Conflict('PRIVATE_ARTIFACT_REF_INVALID')


def project_snapshot(snapshot, artifact):
    """Small public-safe projection. Raw command/payload/evidence are private."""
    _valid_ref(artifact)
    if (snapshot.get('snapshot_schema')!='cu40-next.snapshot.v2' or not ISSUE.fullmatch(str(snapshot.get('owner_current','')))
            or not HEX64.fullmatch(str(snapshot.get('goal_identity',''))) or type(snapshot.get('revision')) is not int
            or snapshot['revision']<0): raise Conflict('CHECKPOINT_STATE_INVALID')
    # Only deterministic hashes and canonical identifiers, never raw outputs,
    # command text, user text, access keys, or arbitrary evidence URLs.
    result={'schema':'cu40-next.current-checkpoint.v1','engine':snapshot['engine'],
            'owner_current':snapshot['owner_current'],'goal_identity':snapshot['goal_identity'],
            'revision':snapshot['revision'],'phase':snapshot['phase'],'snapshot_sha256':digest(snapshot),
            'goal_digest':snapshot['goal_digest'],'mapping_digest':snapshot['mapping_digest'],
            'pending_count':len(snapshot['turn'].get('pending_actions',{})),
            'pending_sha256':digest(snapshot['turn'].get('pending_actions',{})),
            'artifact':dict(artifact)}
    validate_projection(result)
    return result


def host_projection(snapshot,locator):
    """Projection of a committed protected Host snapshot, not a second state."""
    result={'schema':'cu40-next.current-checkpoint.v2','engine':snapshot['engine'],
            'owner_current':snapshot['owner_current'],'goal_identity':snapshot['goal_identity'],
            'revision':snapshot['revision'],'phase':snapshot['phase'],'snapshot_sha256':digest(snapshot),
            'goal_digest':snapshot['goal_digest'],'mapping_digest':snapshot['mapping_digest'],
            'pending_count':len(snapshot['turn'].get('pending_actions',{})),
            'pending_sha256':digest(snapshot['turn'].get('pending_actions',{})),
            'host_state':dict(locator)}
    validate_projection(result)
    return result


def validate_projection(p):
    common={'schema','engine','owner_current','goal_identity','revision','phase','snapshot_sha256','goal_digest','mapping_digest','pending_count','pending_sha256'}
    if not isinstance(p,dict):raise Conflict('CHECKPOINT_PROJECTION_INVALID')
    schema=p.get('schema')
    field={'cu40-next.current-checkpoint.v1':'artifact','cu40-next.current-checkpoint.v2':'host_state'}.get(schema)
    if (field is None or set(p)!=common|{field}
            or p['engine']!='cu40-next/v1' or not ISSUE.fullmatch(str(p['owner_current']))
            or p['phase'] not in ('ACTIVE','MASTER_PAUSED','ISOLATED_COMPLETE','VERIFIED_COMPLETE')
            or any(type(p[k]) is not int or p[k]<0 for k in ('revision','pending_count'))
            or any(not isinstance(p[k],str) or not HEX64.fullmatch(p[k]) for k in ('goal_identity','snapshot_sha256','goal_digest','mapping_digest','pending_sha256'))):
        raise Conflict('CHECKPOINT_PROJECTION_INVALID')
    if field=='artifact':_valid_ref(p['artifact'])
    else:
        loc=p['host_state']
        if (not isinstance(loc,dict) or set(loc)!={'namespace','writer_epoch','snapshot_sha256'}
                or not isinstance(loc['namespace'],str) or not HEX64.fullmatch(loc['namespace'])
                or type(loc['writer_epoch']) is not int or loc['writer_epoch']<0
                or loc['snapshot_sha256']!=p['snapshot_sha256']):raise Conflict('HOST_STATE_LOCATOR_INVALID')
    return p


def replace_host_projection(body,expected_body_sha,projection,snapshot,*,verified_transfer_binding=None):
    """Prepare a projection only, based on the actual committed state.

    The exclusive installed owner separately performs the remote write and
    readback. This function does not grant permission or promise REST CAS.
    """
    if sha256(body.encode()).hexdigest()!=expected_body_sha:raise Conflict('CURRENT_BODY_CHANGED')
    if projection.get('schema')!='cu40-next.current-checkpoint.v2' or host_projection(snapshot,projection['host_state'])!=projection:
        raise Conflict('CURRENT_SNAPSHOT_READBACK_MISMATCH')
    prior=read_projection(body)
    if prior is not None:
        if prior['schema']!=projection['schema']:raise Conflict('CURRENT_STORAGE_MIGRATION_REQUIRES_AUTHORITY')
        if (prior['owner_current']!=projection['owner_current'] or prior['goal_identity']!=projection['goal_identity']
                or prior['goal_digest']!=projection['goal_digest']
                or prior['host_state']['namespace']!=projection['host_state']['namespace']):
            raise Conflict('CURRENT_REVISION_OR_OWNER_CONFLICT')
        old_epoch=prior['host_state']['writer_epoch'];new_epoch=projection['host_state']['writer_epoch']
        if old_epoch!=new_epoch:
            events=snapshot.get('writer_transfers',[]);event=events[-1] if events else {}
            if (verified_transfer_binding is None or new_epoch!=old_epoch+1
                    or event.get('from_epoch')!=old_epoch or event.get('to_epoch')!=new_epoch
                    or event.get('to_binding_sha256')!=verified_transfer_binding
                    or {'revision':event.get('source_revision'),'sha256':event.get('source_sha256')} not in snapshot.get('revision_lineage',[])
                    or prior['revision']>event['source_revision']):
                raise Conflict('CURRENT_WRITER_TRANSFER_UNVERIFIED')
        if prior==projection:return {'proposed_body':body,'remote_write_performed':False,'atomic_writer_verified':False}
        if (prior['revision']>=projection['revision'] or
                {'revision':prior['revision'],'sha256':prior['snapshot_sha256']} not in snapshot.get('revision_lineage',[])):
            raise Conflict('CURRENT_REVISION_LINEAGE_UNVERIFIED')
    block=BEGIN+'\n'+json.dumps(projection,ensure_ascii=False,sort_keys=True,separators=(',',':'))+'\n'+END
    if prior is None:new=body+'\n\n'+block+'\n'
    else:new=body[:body.index(BEGIN)]+block+body[body.index(END)+len(END):]
    if len(new.encode())>60000 or read_projection(new)!=projection:raise Conflict('CURRENT_PROJECTION_READBACK_MISMATCH')
    return {'proposed_body':new,'remote_write_performed':False,'atomic_writer_verified':False}


def read_projection(body):
    if not isinstance(body,str): raise Conflict('CURRENT_BODY_INVALID')
    starts,ends=body.count(BEGIN),body.count(END)
    if starts==ends==0:return None
    if starts!=1 or ends!=1 or body.index(END)<body.index(BEGIN):raise Conflict('CURRENT_CHECKPOINT_MARKER_CONFLICT')
    raw=body.split(BEGIN,1)[1].split(END,1)[0].strip()
    if not raw or len(raw.encode())>8192:raise Conflict('CURRENT_CHECKPOINT_SIZE_INVALID')
    return validate_projection(json.loads(raw,object_pairs_hook=_unique_pairs))


def replace_projection(body, expected_body_sha, expected_revision, projection, *, snapshot_archive=None, artifact_ref=None):
    """Create proposed replacement, not a remote write/CAS authorization.

    Exact non-checkpoint body is preserved. A writer MUST separately verify
    atomic exclusion, send the body, and read it back. This function never PATCHes.
    """
    if sha256(body.encode()).hexdigest()!=expected_body_sha:raise Conflict('CURRENT_BODY_CHANGED')
    validate_projection(projection);previous=read_projection(body)
    if projection['schema']!='cu40-next.current-checkpoint.v1' or (previous and previous['schema']!=projection['schema']):raise Conflict('CURRENT_STORAGE_MIGRATION_REQUIRES_AUTHORITY')
    if type(expected_revision) is not int or projection['revision']<=expected_revision:
        raise Conflict('CURRENT_REVISION_INVALID')
    # Storage update version (body digest) is distinct from the internal
    # operation revision. A gap must be justified by independently recovered
    # snapshot bytes and lineage to the previous published checkpoint.
    if projection['revision']!=expected_revision+1:
        if snapshot_archive is None or artifact_ref is None:
            raise Conflict('CURRENT_REVISION_GAP_REQUIRES_READBACK')
        recovered_snapshot=read_private_snapshot(projection,snapshot_archive,artifact_ref)
        if previous is not None and {'revision':previous['revision'],'sha256':previous['snapshot_sha256']} not in recovered_snapshot.get('revision_lineage',[]):
            raise Conflict('CURRENT_REVISION_LINEAGE_UNVERIFIED')
    if previous is None:
        if expected_revision!=-1:raise Conflict('CURRENT_REVISION_CONFLICT')
    elif (previous['revision']!=expected_revision or previous['owner_current']!=projection['owner_current']
          or previous['goal_identity']!=projection['goal_identity'] or previous['goal_digest']!=projection['goal_digest']):
        raise Conflict('CURRENT_REVISION_OR_OWNER_CONFLICT')
    block=BEGIN+'\n'+json.dumps(projection,ensure_ascii=False,sort_keys=True,separators=(',',':'))+'\n'+END
    if previous is None:new=body+'\n\n'+block+'\n'
    else:
        start=body.index(BEGIN);end=body.index(END)+len(END);new=body[:start]+block+body[end:]
    if read_projection(new)!=projection:raise Conflict('CURRENT_PROJECTION_READBACK_MISMATCH')
    if len(new.encode())>60000:raise Conflict('CURRENT_BODY_SIZE_LIMIT')
    return {'proposed_body':new,'body_sha256':sha256(new.encode()).hexdigest(),'expected_body_sha256':expected_body_sha,
            'remote_write_performed':False,'atomic_writer_verified':False}


def read_private_snapshot(projection,archive_path,artifact_ref):
    """Read a previously recovered private archive, no new publishing route.

    Verify actual archive bytes against the pinned locator and strict JSON.
    This validates a transport artifact, not ownership or CAS admission.
    """
    from pathlib import Path
    import io,zipfile,stat
    _valid_ref(artifact_ref)
    if projection['artifact']!=artifact_ref: raise Conflict('PRIVATE_ARTIFACT_REF_MISMATCH')
    path=Path(archive_path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size>32*1024*1024:
        raise Conflict('PRIVATE_SNAPSHOT_ARCHIVE_INVALID')
    raw=path.read_bytes()
    if len(raw)>32*1024*1024 or sha256(raw).hexdigest()!=artifact_ref['artifact_sha256']:
        raise Conflict('PRIVATE_SNAPSHOT_ARCHIVE_DIGEST_MISMATCH')
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if z.namelist()!=['snapshot.json']: raise Conflict('PRIVATE_SNAPSHOT_ARCHIVE_MEMBERS_INVALID')
        item=z.getinfo('snapshot.json')
        if item.file_size>32*1024*1024 or stat.S_ISLNK(item.external_attr>>16):raise Conflict('PRIVATE_SNAPSHOT_SIZE_OR_TYPE_INVALID')
        def reject(_):raise Conflict('PRIVATE_SNAPSHOT_NONFINITE')
        snapshot=json.loads(z.read(item).decode('utf-8'),object_pairs_hook=_unique_pairs,parse_constant=reject)
    verify_snapshot_readback(projection,snapshot,artifact_ref)
    return snapshot


def verify_snapshot_readback(projection,snapshot,artifact_ref):
    """Verify independently recovered private snapshot matches Current locator."""
    if project_snapshot(snapshot,artifact_ref)!=validate_projection(projection):
        raise Conflict('CURRENT_SNAPSHOT_READBACK_MISMATCH')
    return {'snapshot_sha256':digest(snapshot),'revision':snapshot['revision'],'dispatch_authorized':False}


def audit_legacy_handoff(goal, turn, owner):
    """Read-only preflight of a legacy checkpoint; never imports or resends.

    Existing bindings are checked against the adopted planner. All original
    evidence and IDs remain in the old checkpoint. Pending effects must be
    settled by the original owning route before a new writer can be considered.
    """
    from scripts.github_project_chat_turn_gate import pending_binding,plan_goal_actions
    if not ISSUE.fullmatch(str(owner)) or goal.get('scope',{}).get('current')!=owner or turn.get('scope')!=goal['scope']:
        raise Conflict('HANDOFF_OWNER_SCOPE_MISMATCH')
    pending=turn.get('pending_actions',{});bindings=turn.get('pending_bindings',{})
    if not isinstance(pending,dict) or not isinstance(bindings,dict) or set(pending)!=set(bindings):
        raise Conflict('HANDOFF_PENDING_BINDING_MISSING')
    if any(not isinstance(v,str) or not v for v in pending.values()) or len(set(pending.values()))!=len(pending):
        raise Conflict('HANDOFF_PENDING_ID_INVALID')
    for name,identifier in pending.items():
        if name not in goal['actions'] or bindings[name]!=pending_binding(goal,name,identifier):
            raise Conflict('HANDOFF_PENDING_BINDING_MISMATCH')
    plan=plan_goal_actions(turn,goal)
    if plan['scope_reprojection_required'] or plan['goal_identity_changed']:
        raise Conflict('HANDOFF_GOAL_IDENTITY_CHANGED')
    if set(pending)!=set(plan['pending_actions']):raise Conflict('HANDOFF_PENDING_INVENTORY_MISMATCH')
    return {'owner_current':owner,'goal_identity':plan['goal_identity'],'goal_sha256':digest(goal),'turn_sha256':digest(turn),
            'pending':dict(pending),'pending_bindings_sha256':digest(bindings),'missing_requirements':plan['missing_requirements'],
            'completed_actions':list(turn.get('completed_actions',[])),
            'disposition':'DRAIN_ORIGINAL_PENDING' if pending else 'NEEDS_INDEPENDENT_AUTHORITY_AND_ACCEPTANCE',
            'legacy_checkpoint_modified':False,'new_writer_activated':False,'dispatch_authorized':False}


def paused_handoff_digest(snapshot):
    """Immutable transfer description for a paused isolated next snapshot."""
    if snapshot.get('phase')!='MASTER_PAUSED':raise Conflict('HANDOFF_PAUSE_REQUIRED')
    if snapshot.get('snapshot_schema')!='cu40-next.snapshot.v2':raise Conflict('HANDOFF_SCHEMA_INVALID')
    pending=snapshot['turn'].get('pending_actions',{})
    if set(pending)!=set(snapshot['turn'].get('pending_bindings',{})):raise Conflict('HANDOFF_PENDING_BINDING_MISSING')
    return {'owner_current':snapshot['owner_current'],'goal_identity':snapshot['goal_identity'],'revision':snapshot['revision'],
            'snapshot_sha256':digest(snapshot),'pending_sha256':digest(pending),'pending_count':len(pending),
            'can_activate_writer':False}


def recover_snapshot(owner, mutation_owner, change_unit, *, fetch=None, fetch_issue=None, api_read=None, download_archive=None):
    """Read-only restoration through the actual scoped Project and protected ZIP.

    No generic snapshot publisher or Current writer is assumed. The snapshot
    is returned internally for an admitted Store, not printed in public output.
    """
    from tempfile import TemporaryDirectory
    from pathlib import Path
    from contextlib import contextmanager
    from scripts.chat_cu_continuation import api_read as gh_api_read
    from scripts.chat_host_observation_gh_restore import _download_artifact,paginated_list
    from cu40_next_adapters import bounded_gh_runner
    import time
    runner=bounded_gh_runner(time.monotonic()+30)
    api=api_read or (lambda p:gh_api_read(p,run=runner))
    @contextmanager
    def default_download(repository,artifact_id):
        with TemporaryDirectory(prefix='cu40-next-private-restore-') as tmp:
            path=Path(tmp)/'snapshot.zip';_download_artifact(repository,artifact_id,path,32*1024*1024,runner);yield path
    download=download_archive or default_download
    verified=recover_current(owner,mutation_owner,change_unit,fetch=fetch,fetch_issue=fetch_issue)
    projection=read_projection(verified['current']['current_body'])
    if projection is None or projection['owner_current']!=owner:raise Conflict('CURRENT_SNAPSHOT_LOCATOR_MISSING_OR_SCOPE_MISMATCH')
    if projection['schema']!='cu40-next.current-checkpoint.v1':raise Conflict('PROTECTED_HOST_SNAPSHOT_REQUIRES_INSTALLED_STORE')
    ref=projection['artifact'];repo=ref['repository'];run_id=ref['run_id'];artifact_id=ref['artifact_id']
    repository=api(f'repos/{repo}')
    if repository.get('full_name')!=repo or repository.get('private') is not True:raise Conflict('PRIVATE_SNAPSHOT_REPOSITORY_UNVERIFIED')
    run=api(f'repos/{repo}/actions/runs/{run_id}')
    if run.get('id')!=run_id or run.get('repository',{}).get('full_name')!=repo or run.get('status')!='completed' or run.get('conclusion')!='success':raise Conflict('PRIVATE_SNAPSHOT_RUN_UNVERIFIED')
    rows=paginated_list(f'repos/{repo}/actions/runs/{run_id}/artifacts?per_page=100','artifacts',api)
    matches=[x for x in rows if x.get('id')==artifact_id and x.get('expired') is False and x.get('digest')=='sha256:'+ref['artifact_sha256']]
    if len(matches)!=1:raise Conflict('PRIVATE_SNAPSHOT_ARTIFACT_UNVERIFIED')
    with download(repo,artifact_id) as path:snapshot=read_private_snapshot(projection,path,ref)
    return {'snapshot':snapshot,'projection':projection,'snapshot_sha256':digest(snapshot),'revision':snapshot['revision'],
            'current_body_sha256':verified['current']['current_body_sha256'],'atomic_writer_verified':False,'dispatch_authorized':False}


def github_issue_projection_writer(current_reader, *, run=None):
    """Actual existing gh Issue transport for an already admitted projection.

    The protected Store has the only authoritative execution CAS. This is a
    bounded, exact-body projection and MUST be called under the installed
    exclusive projection owner. GitHub REST has no verified body CAS here.
    No raw snapshot, permission change, new token or retry is performed.
    """
    import subprocess
    def without_projection(body):
        p=read_projection(body)
        if p is None:return body
        return body[:body.index(BEGIN)]+body[body.index(END)+len(END):]
    def write(owner,item_id,expected_body_sha,body):
        if not ISSUE.fullmatch(str(owner)) or not isinstance(body,str):raise Conflict('CURRENT_PROJECTION_TARGET_INVALID')
        intended=read_projection(body)
        if intended is None or intended['schema']!='cu40-next.current-checkpoint.v2' or intended['owner_current']!=owner:
            raise Conflict('CURRENT_PROJECTION_TARGET_INVALID')
        # An independently verified exclusive writer is a prerequisite. Fresh
        # readback detects known stale remote bodies; it does not create CAS.
        current=current_reader(owner)
        if (current.get('issue_url')!=owner or current.get('item_id')!=item_id
                or current.get('current_body_sha256')!=expected_body_sha
                or sha256(current['current_body'].encode()).hexdigest()!=expected_body_sha):
            raise Conflict('CURRENT_BODY_CHANGED')
        original=current['current_body'];old=read_projection(original)
        if old is None:
            if without_projection(body)!=original+'\n\n\n':raise Conflict('CURRENT_UNRELATED_BODY_CHANGED')
        elif without_projection(body)!=without_projection(original):raise Conflict('CURRENT_UNRELATED_BODY_CHANGED')
        # The owner/current reader and the projection authorizer are not
        # user-provided JSON. No untrusted arbitrary endpoint is accepted.
        endpoint='repos/'+owner.removeprefix('https://github.com/')
        payload=json.dumps({'body':body},ensure_ascii=False,separators=(',',':'))
        result=(run or subprocess.run)(['gh','api','--method','PATCH',endpoint,'--input','-'],input=payload,text=True,capture_output=True,check=True,timeout=12)
        actual=json.loads(result.stdout)
        if actual.get('html_url')!=owner or actual.get('body')!=body:raise Conflict('CURRENT_PROJECTION_WRITE_RESPONSE_UNVERIFIED')
    return write


def next_rollback_handoff(runtime, expected_revision):
    """Read the existing paused writer and project its exact legacy turn.

    Compact dependency history is not readable by pre-compact Runtime binaries.
    Keep the original snapshot intact; use the adopted CU40 planner's existing
    goal/turn contract instead. Never activate a writer or drain by resending.
    """
    snapshot=runtime._load()
    if type(expected_revision) is not int or snapshot['revision']!=expected_revision:
        raise Conflict('STALE_REVISION')
    checkpoint=paused_handoff_digest(snapshot)
    goal=runtime._projection(snapshot)
    from copy import deepcopy
    turn=deepcopy(snapshot['turn'])
    legacy=audit_legacy_handoff(goal,turn,runtime.owner)
    current=runtime._plan(snapshot)
    if (legacy['goal_identity']!=snapshot['goal_identity']
            or legacy['pending']!=snapshot['turn'].get('pending_actions',{})
            or legacy['missing_requirements']!=current['missing_requirements']
            or legacy['completed_actions']!=snapshot['turn'].get('completed_actions',[])):
        raise Conflict('ROLLBACK_LEGACY_PROJECTION_DRIFT')
    # Do not let a stale readback be used as a new handoff after a settlement.
    if digest(runtime._load())!=checkpoint['snapshot_sha256']:
        raise Conflict('ROLLBACK_CHECKPOINT_CHANGED')
    compact=any('dependency_rebindings' in event for event in snapshot['mapping_history'])
    result={**checkpoint,'legacy_audit':legacy,'compact_history_present':compact,
            'precompact_mapping_incompatible':compact,
            'disposition':legacy['disposition'],'dispatch_authorized':False,
            'new_writer_activated':False}
    # Pending operations belong to the original writer. Do not supply an
    # executable transfer payload until every original operation is settled.
    if not legacy['pending']:
        result['legacy_checkpoint']={'goal':goal,'turn':turn}
    return result

def deliver_legacy_handoff(runtime,expected_revision,*,legacy_reader,legacy_writer,fence_authorizer):
    """Transfer an exact drained checkpoint through the existing legacy owner.

    A caller cannot grant itself a writer; owner capability must independently
    attest the source is fenced and destination is exclusive and inactive.
    The reader returns the original durable checkpoint, not a success flag.
    Unknown writes are recovered by readback; never replay an effect.
    """
    from copy import deepcopy
    if not all(callable(x) for x in (legacy_reader,legacy_writer,fence_authorizer)):raise Conflict('LEGACY_TRANSFER_CAPABILITY_REQUIRED')
    handoff=next_rollback_handoff(runtime,expected_revision)
    checkpoint=handoff.get('legacy_checkpoint')
    if checkpoint is None:raise Conflict('LEGACY_TRANSFER_PENDING_DRAIN_REQUIRED')
    original=legacy_reader(runtime.owner)
    proposal={'owner_current':runtime.owner,'goal_identity':handoff['goal_identity'],'source_revision':expected_revision,
        'source_sha256':handoff['snapshot_sha256'],'pending_sha256':handoff['pending_sha256'],
        'destination_checkpoint_sha256':digest(checkpoint),'prior_destination_sha256':digest(original) if original is not None else None}
    if fence_authorizer(deepcopy(proposal)) is not True:raise Conflict('LEGACY_TRANSFER_FENCE_UNVERIFIED')
    if original!=checkpoint:
        # A concurrent destination change must not be overwritten by this call.
        if legacy_reader(runtime.owner)!=original or next_rollback_handoff(runtime,expected_revision)['snapshot_sha256']!=handoff['snapshot_sha256']:
            raise Conflict('LEGACY_TRANSFER_SOURCE_OR_DESTINATION_CHANGED')
        # Revalidate ownership after both original-state reads, immediately
        # before the write. A revoked fence cannot authorize delivery.
        if fence_authorizer(deepcopy(proposal)) is not True:raise Conflict('LEGACY_TRANSFER_FENCE_CHANGED')
        try:legacy_writer(runtime.owner,deepcopy(checkpoint),deepcopy(proposal))
        except (OSError,RuntimeError,ValueError):
            # Unknown delivery is distinguished from verified delivery below.
            pass
    if legacy_reader(runtime.owner)!=checkpoint:raise Conflict('LEGACY_TRANSFER_READBACK_UNVERIFIED')
    if fence_authorizer(deepcopy(proposal)) is not True or next_rollback_handoff(runtime,expected_revision)['snapshot_sha256']!=handoff['snapshot_sha256']:
        raise Conflict('LEGACY_TRANSFER_FENCE_CHANGED')
    return {**proposal,'legacy_checkpoint_readback_verified':True,'new_writer_activated':False,'dispatch_authorized':False}
