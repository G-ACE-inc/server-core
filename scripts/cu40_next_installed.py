"""Composition for the existing owner-installed runtime, not a new transport.

The real Project/current, protected location and effect admission must come from
an authorized installation. No goal/CLI flag selects the authority or creates
an installation. This module has no default production credentials/paths.
"""
from pathlib import Path
from copy import deepcopy
import subprocess
import sys
from cu40_next_runtime import Runtime, Conflict, PRODUCT_CURRENT
from cu40_next_protected_store import ProtectedStore
from cu40_next_adapters import (verify_adopted_manifest_authority,
    load_pinned_adopted_components, live_read_only_routes, host_contract_reader)
from cu40_next_host_packet import github_request_publish, prepared_host_verifier
from cu40_next_current import recover_current, github_issue_projection_writer

# CU445 owns its formal Runtime on the existing Contabo server-core root.
# This is a placement condition only; it never grants owner or Writer authority.
CONTABO_OWNER_ROOT=Path('/home/admin1/server-core')

# All candidate source modules are pinned to the actually installed Git revision.
MODULES=('cu40_next_runtime','cu40_next_protected_store','cu40_next_isolated_store',
         'cu40_next_installed','cu40_next_cli','cu40_next_adapters','cu40_next_current',
         'cu40_next_formal','cu40_next_host_packet','cu40_next_comparison','cu40_next_bootstrap','cu40_next_preflight','cu40_next_parallel')


def candidate_revision():
    base=Path(__file__).resolve().parent
    def git(*args):
        return subprocess.run(['git','-C',str(base),*args],check=True,capture_output=True,timeout=10).stdout
    root=Path(git('rev-parse','--show-toplevel').decode().strip()).resolve(strict=True)
    head=git('rev-parse','HEAD').decode().strip()
    for name in MODULES:
        path=base/(name+'.py')
        if path.resolve(strict=True)!=path or not path.is_relative_to(root):raise Conflict('INSTALLED_CANDIDATE_PATH_INVALID')
        loaded=sys.modules.get(name)
        if loaded is not None and Path(loaded.__file__).resolve()!=path:raise Conflict('INSTALLED_CANDIDATE_IMPORT_MISMATCH')
        if git('show',head+':'+path.relative_to(root).as_posix())!=path.read_bytes():raise Conflict('INSTALLED_CANDIDATE_SOURCE_CHANGED')
    return head


def registered_dev_job_readback(owner_job,session,candidate_root):
    """Bind the owner process to the committed PR450 checkout admission.

    This is only checkout/session authority, never protected-store, dispatch,
    projection or acceptance authority. The trusted owner must still supply
    those existing independent capabilities to InstalledRuntime.
    """
    candidate_root=Path(candidate_root)
    def read(current,revision):
        try:
            parent=Path(owner_job.ROOT)
            if current.get('issue_url')==PRODUCT_CURRENT and (parent!=CONTABO_OWNER_ROOT or candidate_root!=CONTABO_OWNER_ROOT/'.worktrees/cu445'):
                return None
            source=parent/'scripts/servercore_dev_job_socket.py'
            if (parent.resolve(strict=True)!=parent or source.resolve(strict=True)!=source
                    or Path(owner_job.__file__).resolve(strict=True)!=source):return None
            def git(*args):
                return subprocess.run(['git','-C',str(parent),*args],check=True,capture_output=True,timeout=10).stdout
            if (Path(git('rev-parse','--show-toplevel').decode().strip())!=parent
                    or git('symbolic-ref','--short','HEAD').strip()!=b'main'
                    or git('config','--get','remote.origin.url').decode().strip() not in
                    ('https://github.com/G-ACE-inc/server-core','https://github.com/G-ACE-inc/server-core.git','git@github.com:G-ACE-inc/server-core.git')
                    or git('show','HEAD:scripts/servercore_dev_job_socket.py')!=source.read_bytes()):return None
            repository='G-ACE-inc/server-core'
            policy=owner_job.load_policy(parent)
            entry=policy['registered_repositories'][repository]
            selected=owner_job.select_registered_checkout(repository,entry,{'expected_sha':revision,'session':session},policy)
            fields=current['fields']
            if (not selected.get('candidate_binding_sha256') or selected.get('candidate_primary_root')!=str(parent)
                    or selected['expected_sha']!=revision or session not in selected['sessions']
                    or selected['owner_current']!=current['issue_url'] or selected['project_item']!=current['item_id']
                    or selected['mutation_owner']!=fields['Mutation Owner'] or selected['change_unit']!=fields['Change Unit']):return None
            root=owner_job.check_registered_root(selected,parent)
            if root!=candidate_root or root.resolve(strict=True)!=root:return None
            owner_job.verify_candidate_origin(root,repository,selected)
            owner_job.check_head(root,selected,revision)
            from cu40_next_runtime import digest
            return {'state':'REGISTERED_DEV_JOB_READBACK','owner_current':current['issue_url'],
                'project_item':current['item_id'],'mutation_owner':fields['Mutation Owner'],
                'change_unit':fields['Change Unit'],'repository':repository,'root':str(root),
                'branch':selected.get('branch'),'expected_sha':revision,'session':session,
                'candidate_binding_sha256':selected['candidate_binding_sha256'],
                'owner_revision':git('rev-parse','HEAD').decode().strip(),
                'policy_sha256':digest(policy),'dispatch_authorized':False,'protected_writer_admitted':False}
        except Exception:
            return None
    return read


def registered_dev_job_admission(owner_job,session,candidate_root):
    reader=registered_dev_job_readback(owner_job,session,candidate_root)
    return lambda current,revision:reader(current,revision) is not None


def registered_patch_work_receipt(action,intent,result,record,binding,api_read):
    """Independent join of the existing DevJob ledger and observed Git/CI effect.

    No candidate supplies an interval, a ledger path, an original hash, or
    authority. Unsupported old records return unknown, never inferred work.
    """
    import re
    from datetime import datetime,timezone
    from hashlib import sha256,sha1
    from cu40_next_runtime import digest
    from cu40_next_parallel import validate_receipt
    from cu40_next_formal import canonical_condition_text
    try:
        request=action.get('request_id');base=action.get('source_revision')
        if (action.get('effect')!='mutate' or action.get('verification_route')!='native_effect_readback'
                or not action.get('required_ci') or action.get('work_kind') not in ('IMPLEMENTATION_TOOL','DEBUG_TOOL')
                or not isinstance(request,str) or not re.fullmatch(r'req_[a-f0-9]{24}',request)
                or intent.get('payload_digest')!=digest(action) or not re.fullmatch(r'next-[a-f0-9]{32}',intent.get('id',''))
                or result.kind!='OBSERVED' or result.detail!='NATIVE_PREMAPPED_MUTATION_AND_CI_READBACK'
                or not re.fullmatch(r'[a-f0-9]{40}',result.revision) or result.revision==base
                or not isinstance(result.progress,dict) or result.progress.get('base_revision')!=base):return None
        if (not isinstance(binding,dict) or binding.get('owner_current')!=action.get('owner_current')
                or binding.get('expected_sha')!=base or not isinstance(binding.get('candidate_binding_sha256'),str)
                or not isinstance(record,dict) or record.get('request_id')!=request
                or record.get('base_sha')!=base or record.get('workspace_head')!=base
                or any(record.get(k)!=binding.get(k) or not record.get(k) for k in ('session','repository','project_item','candidate_binding_sha256'))
                or type(record.get('job_exit')) is not int or record['job_exit']!=0
                or any(record.get(k) is not False for k in ('timed_out','output_limit_exceeded','workspace_budget_exceeded','stdout_truncated','stderr_truncated'))):return None
        original=record['work_original'];paths=action['work_paths'];files=result.progress['source_files']
        if (not isinstance(original,dict) or set(original)!={'paths','patch','patch_sha256','before','clock_id','after','started_ns','ended_ns','exit_code','kind','scope','started_unix_ns','ended_unix_ns'}
                or original['kind']!='GIT_APPLY' or original['scope']!='DEV_JOB_SANDBOX'
                or len(original['paths'])!=len(paths) or set(original['paths'])!=set(paths)
                or set(files)!=set(paths) or original['patch'] in paths
                or not re.fullmatch(r'[a-f0-9]{64}',original['patch_sha256'])
                or not re.fullmatch(r'linux-boot-[a-f0-9]{64}',original['clock_id'])):return None
        claimed=datetime.fromisoformat(intent['created_at'].replace('Z','+00:00'))
        if claimed.tzinfo is None:return None
        delta=claimed.astimezone(timezone.utc)-datetime(1970,1,1,tzinfo=timezone.utc)
        claim_ns=(delta.days*86400+delta.seconds)*1000000000+delta.microseconds*1000
        start=original['started_unix_ns'];end=original['ended_unix_ns']
        if type(start) is not int or type(end) is not int or not claim_ns<=start<=end:return None
        receipt={'operation_id':intent['id'],'action_digest':intent['payload_digest'],'kind':action['work_kind'],
            'clock_id':original['clock_id'],'started_ns':original['started_ns'],'ended_ns':original['ended_ns'],
            'receipt_id':digest(record),'resources':action['resources'],'before':original['before'],'after':original['after'],
            'scope':'ADMITTED_TOOL','exit_code':original['exit_code']}
        if validate_receipt(receipt,action,intent,isolated=False) is None:return None
        repo='G-ACE-inc/server-core'
        if binding['repository']!=repo:return None
        commit=api_read('repos/'+repo+'/commits/'+result.revision)
        if commit.get('sha')!=result.revision or [p.get('sha') for p in commit.get('parents',[])]!=[base]:return None
        changes=commit.get('files',[])
        if len(changes)!=len(paths) or {f.get('filename') for f in changes}!=set(paths):return None
        cache={};prefix='https://github.com/'+repo+'/blob/'
        for file in changes:
            path=file['filename'];status=file.get('status')
            if file.get('sha')!=files[path] or status not in ('added','modified'):return None
            after=canonical_condition_text(prefix+result.revision+'/'+path,api_read,cache)
            if (sha1(b'blob '+str(len(after)).encode()+b'\0'+after).hexdigest()!=files[path]
                    or sha256(after).hexdigest()!=original['after'][path]):return None
            if status=='added':
                if path in original['before']:return None
            else:
                before=canonical_condition_text(prefix+base+'/'+path,api_read,cache)
                if sha256(before).hexdigest()!=original['before'].get(path):return None
        return receipt
    except (ValueError,KeyError,TypeError,RuntimeError,OSError,subprocess.SubprocessError):
        return None


def registered_admission_original_reader(decision_reader, registration_reader):
    """Join an independently authenticated decision with live registration.

    The existing owner decision reader must attest the exact historical
    operation and non-dispatch at the decision boundary. A registration read
    proves only registered facts. Neither source alone proves the successor.
    Old supersession is a historical decision, never a lookup of today's pin.
    """
    from cu40_next_runtime import digest
    from cu40_next_adapters import owner_readback_spec, owner_original_record
    if not callable(decision_reader) or not callable(registration_reader):
        raise Conflict('OWNER_ADMISSION_ORIGINAL_CAPABILITY_INVALID')
    def read(action,intent,candidate):
        spec=owner_readback_spec(action)
        legacy=(intent.get('action')=='T02-contabo-formal-devjob-admission'
                and action.get('owner_readback') is None)
        if (action.get('owner_current')!=PRODUCT_CURRENT or action.get('effect')!='mutate'
                or action.get('verification_route')!='owner_placement_readback'
                or action.get('runtime_route') is not None or action.get('host_request') is not None
                or intent.get('prepared_host') or intent.get('payload_digest')!=digest(action)
                or not (legacy or (spec and spec['kind']=='dev_job_admission'))):
            return None
        try:
            revision=action['source_revision']
            proof=decision_reader(deepcopy(action),deepcopy(intent),deepcopy(candidate))
            if (not isinstance(proof,dict) or set(proof)!={'record','source_revision'}
                    or proof['source_revision']!=revision or not isinstance(proof['record'],dict)):
                return None
            decision=deepcopy(proof['record'])
            facts=candidate if legacy else spec['facts']
            expected={'owner_current':PRODUCT_CURRENT,'project_item':facts['project_item'],
                'session':facts['proposed_session'] if legacy else facts['session'],
                'expected_sha':revision,'operation_id':intent['id'],
                'goal_identity':intent['binding']['goal_identity'],
                'payload_digest':intent['payload_digest'],'candidate_digest':digest(candidate)}
            if (any(decision.get(k)!=v for k,v in expected.items())
                    or not isinstance(decision.get('decision_evidence'),str)
                    or not decision['decision_evidence'].startswith('https://')
                    or any(decision.get(k) is not False for k in
                        ('dispatch_authorized','protected_writer_admitted','dispatch_performed'))):
                return None
            if decision.get('state')=='OWNER_ADMISSION_SUPERSEDED_NO_DISPATCH':
                if decision.get('terminal_decision') is not True or decision.get('registration_present') is not False:
                    return None
                return deepcopy(proof)
            if (legacy or decision.get('state')!='REGISTERED_DEV_JOB_READBACK'
                    or decision.get('registration_present') is not True
                    or spec['facts']['expected_sha']!=revision):
                return None
            registration=registration_reader(deepcopy(action),deepcopy(intent))
            if owner_original_record(action,registration) is None:
                return None
            # No conflicting registration facts may be hidden by merging.
            if any(decision[k]!=v for k,v in registration.items() if k in decision):
                return None
            # Re-read the independent decision after the actual registration.
            # Revocation or replacement never falls back to a previous record.
            if decision_reader(deepcopy(action),deepcopy(intent),deepcopy(candidate))!=proof:
                return None
            return {'record':{**registration,**decision},'source_revision':revision}
        except (OSError,RuntimeError,ValueError,TypeError,KeyError):
            return None
    return read


def registered_admission_terminal_verifier(reader, authorize, *, fallback=None):
    """Recover the original admission decision; never infer it from today's pin.

    The trusted owner reader authenticates the decision original and returns
    record/source_revision, like the existing owner-local receipt contract.
    A terminal supersession of an undispatched request is a verified failure,
    not success: the existing replan can then preserve the old ID and bind a
    separately approved successor. No registry or Host effect is performed.
    """
    from cu40_next_runtime import Observation, digest, verified_failure
    from cu40_next_adapters import owner_readback_spec, owner_original_record, SHA
    if not callable(reader) or not callable(authorize):
        raise Conflict('OWNER_ADMISSION_ORIGINAL_CAPABILITY_INVALID')
    def verify(action, intent, candidate):
        spec=owner_readback_spec(action)
        legacy=(intent.get('action')=='T02-contabo-formal-devjob-admission' and action.get('owner_readback') is None)
        if (action.get('owner_current')!=PRODUCT_CURRENT or action.get('effect')!='mutate'
                or action.get('verification_route')!='owner_placement_readback'
                or action.get('runtime_route') is not None or action.get('host_request') is not None
                or intent.get('prepared_host') or not (legacy or (spec and spec['kind']=='dev_job_admission'))):
            return fallback(action,intent,candidate) if callable(fallback) else Observation('UNKNOWN',detail='OWNER_ADMISSION_ORIGINAL_MAPPING_UNSUPPORTED')
        if intent.get('payload_digest')!=digest(action) or authorize(action,intent) is not True:
            return Observation('UNKNOWN',detail='OWNER_ADMISSION_ORIGINAL_AUTHORITY_UNVERIFIED')
        try:
            revision=action['source_revision']
            if not SHA.fullmatch(revision):raise ValueError('invalid pin')
            if legacy:
                if (candidate.get('candidate_sha')!=revision or candidate.get('registration_present') is not False
                        or candidate.get('authority_granted') is not False or candidate.get('dispatch_performed') is not False):
                    return Observation('UNKNOWN',detail='OWNER_ADMISSION_ORIGINAL_CANDIDATE_MISMATCH')
                item=candidate['project_item'];session=candidate['proposed_session']
            else:
                item=spec['facts']['project_item'];session=spec['facts']['session']
                if spec['facts']['expected_sha']!=revision:raise ValueError('invalid mapped pin')
            proof=reader(deepcopy(action),deepcopy(intent),deepcopy(candidate))
            if not isinstance(proof,dict) or set(proof)!={'record','source_revision'} or proof['source_revision']!=revision:
                return Observation('UNKNOWN',detail='OWNER_ADMISSION_ORIGINAL_PIN_UNVERIFIED')
            record=proof['record']
            expected={'owner_current':PRODUCT_CURRENT,'project_item':item,'session':session,'expected_sha':revision,
                      'operation_id':intent['id'],'goal_identity':intent['binding']['goal_identity'],
                      'payload_digest':intent['payload_digest'],'candidate_digest':digest(candidate)}
            if (not isinstance(record,dict) or any(record.get(k)!=v for k,v in expected.items())
                    or record.get('dispatch_authorized') is not False or record.get('protected_writer_admitted') is not False
                    or record.get('dispatch_performed') is not False):
                return Observation('UNKNOWN',detail='OWNER_ADMISSION_ORIGINAL_BINDING_UNVERIFIED')
            evidence=record.get('decision_evidence')
            if not isinstance(evidence,str) or not evidence.startswith('https://') or authorize(action,intent) is not True:
                return Observation('UNKNOWN',detail='OWNER_ADMISSION_ORIGINAL_AUTHORITY_CHANGED')
            if record.get('state')=='OWNER_ADMISSION_SUPERSEDED_NO_DISPATCH':
                if record.get('terminal_decision') is not True or record.get('registration_present') is not False:
                    return Observation('UNKNOWN',detail='OWNER_ADMISSION_ORIGINAL_NOT_TERMINAL')
                return verified_failure(action,intent,evidence,revision,'OWNER_ADMISSION_SUPERSEDED_NO_DISPATCH',category='VERIFIED_OBSERVATION_FAILED')
            if record.get('state')=='REGISTERED_DEV_JOB_READBACK' and record.get('registration_present') is True:
                # Legacy observations do not have the full typed criterion.
                # Do not accept a new (or incomplete historical) registration
                # as fulfillment of that old operation.
                if not legacy and owner_original_record(action,record) is not None:
                    return Observation('OBSERVED',evidence,revision,'OWNER_ADMISSION_ORIGINAL_READBACK_NOT_DISPATCH_AUTHORITY',
                                       progress={'operation_id':intent['id'],'record_sha256':digest(record),'formal_acceptance':False})
            return Observation('UNKNOWN',detail='OWNER_ADMISSION_ORIGINAL_DECISION_UNVERIFIED')
        except (OSError,ValueError,KeyError,TypeError,RuntimeError):
            return Observation('UNKNOWN',detail='OWNER_ADMISSION_ORIGINAL_UNAVAILABLE')
    return verify


class InstalledRuntime:
    """Actual adapter composition; callbacks are deployment-owner capabilities.

    Authority is rechecked through the adopted Current reader and the existing
    effect admission, independent of caller-supplied goal/turn booleans. The
    owner must provide real exclusive projection authority before enabling it.
    """
    def __init__(self,*,owner_current,mutation_owner,change_unit,manifest,source_root,
                 store_authority_reader,owner_admission,route_authorizer,
                 projection_authorizer,projection_writer=None,
                 acceptance_verifiers,verifiers=None,formal_audit=None,
                 trial_verifier=None,release_verifier=None,resume_authorizer=None,
                 contabo_writer_read=None,transfer_authorizer=None,evidence_refreshers=None,continuation_planner=None,continuation_catalog_reader=None,source_hashes_reader=None,project_changed_condition_reader=None,project_placement_reader=None,work_receipt_reader=None,owner_original_reader=None,admission_original_reader=None,owner_host_source_reader=None,formal_binding=None,workers=4,budget_seconds=20):
        self.owner=owner_current
        if owner_original_reader is not None and not callable(owner_original_reader):raise Conflict('OWNER_LOCAL_ORIGINAL_READER_INVALID')
        if admission_original_reader is not None and not callable(admission_original_reader):raise Conflict('OWNER_ADMISSION_ORIGINAL_READER_INVALID')
        self._transfer_authorizer=transfer_authorizer
        self.manifest=deepcopy(manifest)
        if not all(callable(x) for x in (store_authority_reader,owner_admission,route_authorizer,projection_authorizer)):
            raise Conflict('INSTALLED_EFFECT_OWNER_CAPABILITIES_REQUIRED')
        verified=verify_adopted_manifest_authority(self.manifest)
        revision=candidate_revision()
        planner,gate,*_=load_pinned_adopted_components(source_root,verified['blobs'])
        def current_reader(owner):
            return recover_current(owner,mutation_owner,change_unit)['current']
        current=current_reader(owner_current)
        if owner_admission(current,revision) is not True:raise Conflict('INSTALLED_OWNER_ADMISSION_UNVERIFIED')
        store=ProtectedStore(owner_current,store_authority_reader)
        if (store.binding['project_item_id']!=current['item_id'] or store.binding['mutation_owner']!=mutation_owner
                or store.binding['change_unit']!=change_unit):raise Conflict('INSTALLED_STORE_CURRENT_OWNER_MISMATCH')
        def admission(actual_store,owner):
            if actual_store is not store or owner!=owner_current:return False
            store.assert_authority()
            # Existing effect owner verifies current item, revision and placement.
            # Its own recheck policy may reuse unchanged canonical evidence.
            return owner_admission(deepcopy(current),revision) is True
        writer=projection_writer or github_issue_projection_writer(current_reader)
        def project():
            # Fresh Current at the operation boundary, not a full Project read
            # for every local CAS. Actual effect authorization remains separate.
            nonlocal current
            def read_and_verify(owner):
                nonlocal current
                latest=current_reader(owner)
                if owner_admission(latest,revision) is not True:raise Conflict('INSTALLED_OWNER_ADMISSION_UNVERIFIED')
                current=latest
                return latest
            return store.reconcile_current(read_and_verify,writer,projection_authorizer)
        self._project=project
        def read_current_snapshot():
            from cu40_next_current import host_projection, read_projection
            from cu40_next_runtime import digest
            latest=current_reader(owner_current)
            if owner_admission(latest,revision) is not True or latest['item_id']!=store.binding['project_item_id']:
                raise Conflict('INSTALLED_OWNER_ADMISSION_UNVERIFIED')
            store.assert_authority();saved=store.load()
            if not saved:raise Conflict('STATE_NOT_INITIALIZED')
            actual=read_projection(latest['current_body'])
            expected=host_projection(saved,store.locator(saved))
            if actual!=expected:raise Conflict('CURRENT_SNAPSHOT_READBACK_MISMATCH')
            return {'projection':actual,'snapshot_sha256':digest(saved),'revision':saved['revision'],
                    'current_body_sha256':latest['current_body_sha256'],'protected_store_readback_verified':True,'atomic_writer_verified':False,
                    'dispatch_authorized':False}
        self._read_current_snapshot=read_current_snapshot
        def projection_continuation(saved):
            latest=current_reader(owner_current)
            if owner_admission(latest,revision) is not True:raise Conflict('INSTALLED_OWNER_ADMISSION_UNVERIFIED')
            return store.active_projection_ancestor(saved,latest,projection_authorizer)
        routes,recoverers=live_read_only_routes(include_recovery=True,contabo_writer_read=contabo_writer_read,include_owner_readback=True)
        all_verifiers=dict(verifiers or {})
        from cu40_next_adapters import native_source_effect_verifier
        all_verifiers['native_effect_readback']=native_source_effect_verifier(routes,all_verifiers.get('native_effect_readback'))
        refreshers=dict(evidence_refreshers or {})
        if project_changed_condition_reader is not None or project_placement_reader is not None:
            from cu40_next_adapters import project_evidence_refresher
            if 'project_current' in refreshers:raise Conflict('INSTALLED_PROJECT_REFRESH_OVERRIDE_DENIED')
            refreshers['project_current']=project_evidence_refresher(owner_current,mutation_owner,change_unit,
                read_current=recover_current,read_placement=project_placement_reader,read_changed_condition=project_changed_condition_reader)
            # Preserve the original CU445 operation digest, whose legacy mapping
            # did not name a verification route. Only its trusted owner alias.
            if owner_current==PRODUCT_CURRENT:
                if 'T02-project-admission' in refreshers:raise Conflict('INSTALLED_PROJECT_REFRESH_OVERRIDE_DENIED')
                refreshers['T02-project-admission']=refreshers['project_current']
        if 'prepared_host_receipt' in all_verifiers:raise Conflict('INSTALLED_HOST_VERIFIER_OVERRIDE_DENIED')
        all_verifiers['prepared_host_receipt']=prepared_host_verifier(routes['existing_host_receipt'])
        # Only the actual installed owner may authorize semantic use of the
        # exact original readback. Never put this private route in the Runner's
        # caller-selectable route table. Recovery never authorizes redispatch.
        original=routes.pop('_owner_original_receipt',None)
        if original is not None:
            from cu40_next_adapters import OWNER_READBACK_ROUTES,owner_readback_verifier,owner_local_original_verifier
            from cu40_next_runtime import digest,Observation
            def authorize_readback(action,intent):
                store.assert_authority()
                saved=store.load(); name=intent.get('action')
                if (not saved or saved['goal']['actions'].get(name)!=action or
                        saved['turn']['pending_actions'].get(name)!=intent.get('id') or
                        saved['intents'].get(name,{}).get('payload_digest')!=digest(action)):
                    return False
                # Existing effect owner decides applicability of the original
                # command and criterion, separately from host-dispatch.
                return route_authorizer('owner-readback',deepcopy(action),deepcopy(intent),deepcopy(saved['turn'])) is True
            for name in OWNER_READBACK_ROUTES:
                fallback=all_verifiers.get(name)
                if owner_original_reader is not None:
                    local=owner_local_original_verifier(owner_original_reader,authorize_readback,fallback=fallback)
                    # Only the exact mapped read-only action is eligible for
                    # automatic ledger observation. Never route a mutate action
                    # or a prepared Host request through the local reader.
                    from cu40_next_runtime import Route
                    def local_route(action,intent,local=local,name=name):
                        if (action.get('effect')!='observe' or action.get('runtime_route')!=name
                                or action.get('verification_route')!=name or action.get('host_request')):
                            return Observation('UNKNOWN',detail='OWNER_LOCAL_ROUTE_MAPPING_INVALID')
                        return local(action,intent,{})
                    if name in routes:raise Conflict('INSTALLED_OWNER_LOCAL_ROUTE_OVERRIDE_DENIED')
                    routes[name]=Route(local_route,recover=local_route)
                    fallback=local
                if name=='owner_placement_readback' and admission_original_reader is not None:
                    fallback=registered_admission_terminal_verifier(admission_original_reader,authorize_readback,fallback=fallback)
                all_verifiers[name]=owner_readback_verifier(original,authorize_readback,fallback=fallback)
                recover=recoverers.get(name)
                if recover is not None:
                    def read_original(action,intent,recover=recover):
                        if not authorize_readback(action,intent):return Observation('UNKNOWN',detail='OWNER_READBACK_AUTHORITY_UNVERIFIED')
                        return recover(action,intent)
                    recoverers[name]=read_original
        if continuation_catalog_reader is not None:
            if continuation_planner is not None:raise Conflict('CONTINUATION_PLANNER_CONFLICT')
            from cu40_next_adapters import reviewed_continuation_catalog
            continuation_planner=reviewed_continuation_catalog(continuation_catalog_reader)
        if formal_binding is not None:
            from cu40_next_formal import bind_formal_semantic_verifiers
            if (formal_audit is not None or not isinstance(formal_binding,dict) or set(formal_binding)-{'expected_inventory_reader'}!={'inventory_reader','inventory_authorizer','criterion_bindings','binding_authorizer'}
                    or ('expected_inventory_reader' in formal_binding and not callable(formal_binding['expected_inventory_reader']))):
                raise Conflict('FORMAL_BINDING_COMPOSITION_INVALID')
            if owner_current==PRODUCT_CURRENT:
                import time
                from cu40_next_formal import adopted_formal_binding
                from cu40_next_adapters import bounded_gh_runner
                from scripts.chat_cu_continuation import api_read
                saved=store.load()
                if saved:
                    deadline=time.monotonic()+min(budget_seconds,20)
                    formal_binding=adopted_formal_binding(saved,formal_binding,
                        lambda path:api_read(path,run=bounded_gh_runner(deadline)))
            formal_audit=bind_formal_semantic_verifiers(formal_binding['inventory_reader'],formal_binding['inventory_authorizer'],
                formal_binding['criterion_bindings'],acceptance_verifiers,binding_authorizer=formal_binding['binding_authorizer'],
                expected_inventory_reader=formal_binding.get('expected_inventory_reader'))
        if formal_audit is not None and owner_current==PRODUCT_CURRENT:
            import time
            from cu40_next_formal import with_canonical_origins
            from cu40_next_adapters import bounded_gh_runner
            from scripts.chat_cu_continuation import api_read
            # No independent inventory is synthesized. Its real owner retains
            # approval and semantic criterion verifiers; original source bytes
            # are additionally checked through the existing GitHub read route.
            def read_original(path):
                return api_read(path,run=bounded_gh_runner(time.monotonic()+min(budget_seconds,20)))
            formal_audit=with_canonical_origins(formal_audit,read_original)
        self.runtime=Runtime(store,owner_current,planner,routes,gate=gate,
                    verifiers=all_verifiers,acceptance_verifiers=acceptance_verifiers,
                    host_recoverers=recoverers,host_sender=github_request_publish,host_source_reader=owner_host_source_reader,current_host_contract_reader=host_contract_reader(),
                    route_authorizer=route_authorizer,resume_authorizer=resume_authorizer,
                    production_admission=admission,formal_audit=formal_audit,
                    trial_verifier=trial_verifier,release_verifier=release_verifier,
                    installed_revision=revision,evidence_refreshers=refreshers,continuation_planner=continuation_planner,source_hashes_reader=source_hashes_reader,work_receipt_reader=work_receipt_reader,dependency_projection=project,projection_continuation=projection_continuation,workers=workers,budget_seconds=budget_seconds)

    @staticmethod
    def supports_registered_patch_work_receipts():
        """Built-in read-only registered ledger route; not an authority grant."""
        return True

    @classmethod
    def from_registered_dev_job(cls,*,owner_job,session,owner_admission,deploy_owner=None,checkpoint_original_reader=None,**capabilities):
        """Owner-process entry; never invoke this from the untrusted sandbox.

        The existing PR450 registry is an additional condition, not a grant of
        the independent writer or effect authority supplied by the owner.
        """
        if not callable(owner_admission):raise Conflict('INSTALLED_EFFECT_OWNER_CAPABILITIES_REQUIRED')
        if checkpoint_original_reader is not None and not callable(checkpoint_original_reader):raise Conflict('OWNER_CHECKPOINT_ORIGINAL_READER_INVALID')
        check=registered_dev_job_admission(owner_job,session,Path(__file__).resolve().parent.parent)
        def admission(current,revision):
            return check(current,revision) and owner_admission(current,revision) is True
        if 'contabo_writer_read' not in capabilities:
            from cu40_next_adapters import contabo_writer_local_read
            capabilities['contabo_writer_read']=contabo_writer_local_read
        if 'owner_original_reader' in capabilities:raise Conflict('REGISTERED_OWNER_LOCAL_READER_OVERRIDE_DENIED')
        candidate_root=Path(__file__).resolve().parent.parent
        # This closure is supplied by the actual owner process and connected
        # to the exact registered session. It is never selected by CLI JSON.
        def read_original(action,intent,authorize):
            from cu40_next_adapters import owner_readback_spec
            spec=owner_readback_spec(action)
            if spec is None:raise Conflict('OWNER_ORIGINAL_MAPPING_INVALID')
            if authorize(action,intent) is not True:raise Conflict('OWNER_ORIGINAL_READBACK_AUTHORITY_UNVERIFIED')
            revision=candidate_revision()
            if revision!=installed.runtime.installed_revision:raise Conflict('INSTALLED_CANDIDATE_SOURCE_CHANGED')
            current=recover_current(capabilities['owner_current'],capabilities['mutation_owner'],capabilities['change_unit'])['current']
            record=read_registered_owner_original(action,owner_job=owner_job,session=session,current=current,
                revision=revision,candidate_root=candidate_root,owner_admission=owner_admission,
                readback_authorizer=lambda a,b: a==action and authorize(a,intent) is True,
                deploy_owner=deploy_owner,installed=installed,checkpoint_original_reader=checkpoint_original_reader)
            kind=spec['kind']; key={'dev_job':'base_sha','service_deploy':'source_sha','dev_job_admission':'expected_sha'}.get(kind)
            return {'record':record,'source_revision':record.get(key) if key is not None else revision}
        existing_work_reader=capabilities.get('work_receipt_reader')
        if capabilities.get('owner_current')==PRODUCT_CURRENT:
            if existing_work_reader is not None and not callable(existing_work_reader):raise Conflict('OWNER_WORK_RECEIPT_READER_INVALID')
            def read_work(action,intent,result):
                if not (action.get('request_id') and action.get('required_ci') and action.get('work_kind') in ('IMPLEMENTATION_TOOL','DEBUG_TOOL')):
                    return existing_work_reader(action,intent,result) if callable(existing_work_reader) else None
                # The exact request was mapped before the claim. Only the
                # registered owner can resolve its protected original ledger.
                from cu40_next_adapters import bounded_gh_runner
                from scripts.chat_cu_continuation import api_read
                import time
                runtime=installed.runtime
                def authority():
                    runtime._assert_write_authority()
                    saved=runtime._load()
                    if (saved['intents'].get(intent['action'])!=intent or saved['goal']['actions'].get(intent['action'])!=action
                            or not callable(runtime.route_authorizer) or runtime.route_authorizer('owner-readback',deepcopy(action),deepcopy(intent),deepcopy(saved['turn'])) is not True):return None
                    revision=candidate_revision()
                    if revision!=runtime.installed_revision:return None
                    current=recover_current(capabilities['owner_current'],capabilities['mutation_owner'],capabilities['change_unit'])['current']
                    if not admission(current,revision):return None
                    return registered_dev_job_readback(owner_job,session,candidate_root)(current,revision)
                binding=authority()
                if binding is None:return None
                root=Path(owner_job.STATE_DIR)
                path,_,_=owner_job.state_paths(root,action['request_id'],session)
                record=_read_owner_private_record(root,path)
                runner=bounded_gh_runner(time.monotonic()+min(runtime.budget_seconds,20))
                receipt=registered_patch_work_receipt(action,intent,result,record,binding,lambda p:api_read(p,run=runner))
                return receipt if receipt is not None and authority()==binding and _read_owner_private_record(root,path)==record else None
            capabilities['work_receipt_reader']=read_work
        decision_reader=capabilities.get('admission_original_reader')
        if decision_reader is not None and capabilities.get('owner_current')==PRODUCT_CURRENT:
            # The actual registered session and fresh Current select the
            # live registration. The independent owner decision is never
            # constructed from the registry, caller payload or candidate.
            def read_registration(action,intent):
                revision=candidate_revision()
                if revision!=installed.runtime.installed_revision or action.get('source_revision')!=revision:
                    return None
                current=recover_current(capabilities['owner_current'],capabilities['mutation_owner'],capabilities['change_unit'])['current']
                if not admission(current,revision):return None
                return registered_dev_job_readback(owner_job,session,candidate_root)(current,revision)
            capabilities['admission_original_reader']=registered_admission_original_reader(decision_reader,read_registration)
        installed=cls(owner_admission=admission,owner_original_reader=read_original,**capabilities)
        return installed

    @classmethod
    def pause_disconnected(cls, *, owner_current, mutation_owner, change_unit, manifest,
                           source_root, store_authority_reader, offline_pause_authorizer,
                           expected_revision, release_verifier=None, trial_verifier=None):
        """Cold-start safety-only entry for an already fenced owner writer.

        No Current lookup, new mission, dispatch, resume, or projection happens
        here. The existing authority and an independently installed local
        Master-stop authorization must both be available; an outage is not a
        permission grant. The normal entry repairs projection after recovery.
        """
        if not callable(offline_pause_authorizer):raise Conflict('OFFLINE_MASTER_STOP_AUTHORITY_REQUIRED')
        verified=verify_adopted_manifest_authority(manifest)
        if owner_current==PRODUCT_CURRENT and owner_current!=verified['owner_current']:
            raise Conflict('INSTALLED_OWNER_MISMATCH')
        revision=candidate_revision()
        planner,gate,*_=load_pinned_adopted_components(source_root,verified['blobs'])
        store=ProtectedStore(owner_current,store_authority_reader)
        if store.binding['mutation_owner']!=mutation_owner or store.binding['change_unit']!=change_unit:
            raise Conflict('INSTALLED_STORE_CURRENT_OWNER_MISMATCH')
        def admit(actual_store,owner):
            if actual_store is not store or owner!=owner_current:return False
            store.assert_authority(); saved=store.load()
            if not saved or saved.get('revision')!=expected_revision or saved.get('phase') not in ('ACTIVE','MASTER_PAUSED'):return False
            return offline_pause_authorizer(deepcopy(store.binding),deepcopy(saved),revision,'MASTER_PAUSE') is True
        runtime=Runtime(store,owner_current,planner,{},gate=gate,production_admission=admit,
                        installed_revision=revision,release_verifier=release_verifier,trial_verifier=trial_verifier)
        saved=runtime._load()
        result=runtime.pause(expected_revision) if saved['phase']=='ACTIVE' else runtime.status()
        return {'owner_current':owner_current,'goal_identity':result['goal_identity'],
                'snapshot_revision':result['snapshot_revision'],'phase':result['phase'],
                'pending_actions':result['pending_actions'],'current_projection':'PENDING_RECONNECT',
                'new_effects_authorized':False,'verified_complete':False}

    def restore_initial_checkpoint(self,source_snapshot):
        """Use the existing admitted writer and transfer capability; no CLI grant."""
        self.runtime._assert_write_authority()
        saved=self.runtime.store.restore_initial_checkpoint(source_snapshot,
                    authorize=self._transfer_authorizer,validate_snapshot=self.runtime._validate_snapshot)
        # If publication fails, keep the exact paused checkpoint. The existing
        # CLI projection recovery can repair the locator without re-import/send.
        return {'snapshot_revision':saved['revision'],'phase':saved['phase'],'projection':self._project()}

    def restore_fenced_checkpoint(self,source_binding,source_snapshot):
        """Trusted installation entry; never a caller-controlled CLI approval."""
        self.runtime._assert_write_authority()
        saved=self.runtime.store.restore_fenced_checkpoint(source_binding,source_snapshot,
                    authorize=self._transfer_authorizer,validate_snapshot=self.runtime._validate_snapshot)
        # Projection failure must not undo the durable paused checkpoint.
        return {'snapshot_revision':saved['revision'],'phase':saved['phase'],'projection':self._project()}

    def main(self,argv=None):
        from cu40_next_cli import main
        return main(argv,installed_runtime=self.runtime,installed_manifest=self.manifest,
                    installed_projection=self._project,installed_readback=self._read_current_snapshot)


    def native_result(self,argv):
        """Execute the existing CLI once and return its actual result to Owner.

        No second advance, automatic retry, stdout interception or receipt
        inference. An unresolved projection retains the same error/revision.
        """
        from cu40_next_cli import main
        results=[]
        try:
            code=main(argv,installed_runtime=self.runtime,installed_manifest=self.manifest,
                      installed_projection=self._project,installed_readback=self._read_current_snapshot,
                      result_sink=results.append)
        except SystemExit as exc:
            raise Conflict('REGISTERED_NATIVE_CLI_ARGUMENT_INVALID') from exc
        if len(results)!=1 or not isinstance(results[0],dict):
            raise Conflict('REGISTERED_NATIVE_CLI_RESULT_UNAVAILABLE')
        return {'exit_code':code,'result':results[0]}


    def native_consumer_exchange(self, *, goal_identity, cursor=None, candidates=None, work_command=None,
                                 delivery_original_reader=None, delivery_original_authorizer=None, comparison_capabilities=None):
        """Trusted native caller consumes one real CLI cycle of the same Goal.

        Accept actual candidate envelopes from the caller; never execute an
        external AI or infer delivery from the returned cursor. On reconnect,
        recover the existing durable state instead of starting a new Goal.
        """
        from cu40_next_runtime import digest
        runtime=self.runtime;runtime._assert_write_authority();saved=runtime._load()
        if saved['goal_identity']!=goal_identity:raise Conflict('NATIVE_CONSUMER_GOAL_MISMATCH')
        if candidates is not None and work_command is not None:raise Conflict('NATIVE_CONSUMER_COMMAND_CONFLICT')
        if saved['phase']=='MASTER_PAUSED' and (candidates is not None or work_command is not None):raise Conflict('MASTER_PAUSED')
        projection_pending=False
        if saved['phase']!='MASTER_PAUSED':
            try:
                if self._project() is None:raise Conflict('CURRENT_PROJECTION_UNRESOLVED')
                if self._read_current_snapshot().get('snapshot_sha256')!=digest(saved):raise Conflict('CURRENT_SNAPSHOT_READBACK_MISMATCH')
            except (Conflict,OSError) as exc:
                current=runtime._load()
                if current['goal_identity']!=goal_identity:raise Conflict('NATIVE_CONSUMER_GOAL_MISMATCH')
                if runtime._projection_continuation_admitted(current,exc) is True:
                    # Translate only eligible independent work or original
                    # recovery. CLI repeats admission at the operation boundary.
                    projection_pending=True;saved=current
                else:
                    if not isinstance(exc,Conflict) or str(exc) not in ('CURRENT_PROJECTION_UNRESOLVED','CURRENT_SNAPSHOT_READBACK_MISMATCH','CURRENT_PROJECTION_READBACK_MISMATCH','CURRENT_PROJECTION_IN_PROGRESS'):
                        raise
                    return {'exit_code':1,'result':{'operation':'resume-existing','error':'CURRENT_PROJECTION_UNRESOLVED',
                        'owner_current':self.owner,'snapshot_revision':current['revision'],
                        'pending_actions':current['turn']['pending_actions'],'phase':current['phase'],
                        'local_operation_applied':False,'verified_complete':False,'refresh_before_retry':True}}
        from cu40_next_cli import native_operation_args
        if ((delivery_original_reader is not None or delivery_original_authorizer is not None)
                and not all(callable(x) for x in (delivery_original_reader,delivery_original_authorizer))):
            raise Conflict('OWNER_DELIVERY_ORIGINAL_CAPABILITY_REQUIRED')
        if comparison_capabilities is not None and (not isinstance(comparison_capabilities,dict)
                or set(comparison_capabilities)!={'inventory_reader','original_reader','inventory_authorizer'}
                or not all(callable(v) for v in comparison_capabilities.values())):
            raise Conflict('OWNER_COMPARISON_ORIGINAL_CAPABILITY_REQUIRED')
        from contextlib import ExitStack
        with ExitStack() as stack:
            try:
                options={'projection_pending':True} if projection_pending else {}
                args=stack.enter_context(native_operation_args(runtime,saved,goal_identity=goal_identity,cursor=cursor,
                                         candidates=candidates,work_command=work_command,**options))
            except Conflict as exc:
                # Translation precedes the existing CLI result sink. Preserve
                # the same bounded stale rejection as the isolated CLI so an
                # admitted caller can read the current Goal without replay.
                # Do not convert a different Goal or any admission, projection,
                # malformed-packet or identity error into a recovery signal.
                if (str(exc)!='NATIVE_CONSUMER_COMMAND_STALE'
                        or not isinstance(work_command,dict)
                        or work_command.get('goal_identity',goal_identity)!=goal_identity):
                    raise
                return {'exit_code':1,'result':{'operation':'resume-existing',
                    'error':'NATIVE_CONSUMER_COMMAND_STALE','verified_complete':False}}
            returned=self.native_result(args)
        # Keep explicit prepared packets and all failed or unprojected results
        # intact. Only a successful full native status can trigger readback.
        if (delivery_original_reader is None and comparison_capabilities is None) or returned.get('exit_code')!=0:return returned
        status=returned.get('result',{})
        if status.get('schema_version')!='cu40-next.status.v1':return returned
        projection=status.get('current_projection',{})
        if (projection.get('readback_verified') is not True or projection.get('refresh_required') is not False
                or projection.get('revision')!=status.get('snapshot_revision')):return returned
        snapshot=runtime._load()
        if snapshot.get('goal_identity')!=goal_identity:return returned
        parent=_ready_both_hosts_parent(runtime,snapshot,status) if delivery_original_reader is not None else None
        delivery_kind='both-hosts'
        if parent is None:
            kinds=set()
            if comparison_capabilities is not None:kinds.add('comparison')
            if delivery_original_reader is not None:kinds.update(('consumer','correction','cross-chat'))
            selected=_ready_native_product_parent(snapshot,status,kinds)
            if selected is None:return returned
            parent,delivery_kind=selected
        # Read the independently retained originals through the existing
        # owner operation and return its real native next-work projection.
        if delivery_kind=='comparison':
            result=_registered_owner_comparison(self,{'operation':'reconcile-owner-comparison',
                'expected_revision':snapshot['revision'],'action_name':parent,**comparison_capabilities})
        else:
            result=_registered_owner_delivery(self,{'operation':'reconcile-owner-delivery',
                'expected_revision':snapshot['revision'],'action_name':parent,'delivery_kind':delivery_kind,
                'original_reader':delivery_original_reader,'original_authorizer':delivery_original_authorizer})
        next_status=result['status']; projected=result.get('projection')
        if projected is None:
            return {'exit_code':1,'result':result}
        p=projected['projection']
        next_status['current_projection']={'revision':p['revision'],'snapshot_sha256':p['snapshot_sha256'],
            'readback_verified':projected['readback_verified'],
            'refresh_required':p['revision']!=next_status['snapshot_revision']}
        return {'exit_code':0,'result':next_status}


def restore_delivery_checkpoint(installed,action_name,delivery_kind,reader):
    """Actual typed owner transfer through existing ProtectedStore fencing.

    Canary transfer must stay outside the active namespace and never publish
    to the live Current. Cutover needs the independently verified exact T26
    decision and the ordinary destination transfer/projection authorizers.
    Neither path resumes or activates a service.
    """
    from cu40_next_adapters import owner_product_pair_role,_delivery_checkpoint,_delivery_pending_preserved
    from cu40_next_runtime import digest
    from cu40_next_protected_store import ProtectedStore
    runtime=installed.runtime;runtime._assert_write_authority()
    if not runtime.product_scope or runtime.isolated or not isinstance(runtime.store,ProtectedStore):raise Conflict('OWNER_DELIVERY_TRANSFER_SCOPE_INVALID')
    if delivery_kind not in ('canary','cutover') or not callable(reader) or not callable(installed._transfer_authorizer):raise Conflict('OWNER_DELIVERY_TRANSFER_CAPABILITY_REQUIRED')
    record=reader(installed.owner,runtime.installed_revision,delivery_kind)
    keys={'binding','snapshot'}|({'active_binding','origin_snapshot','active_snapshot'} if delivery_kind=='canary' else set())
    if not isinstance(record,dict) or set(record)!=keys:raise Conflict('OWNER_DELIVERY_TRANSFER_ORIGINAL_UNAVAILABLE')
    source=record['snapshot'];old=record['binding'];new=runtime.store.binding
    runtime._validate_snapshot(source)
    # A canary is copied before the active original readback reservation; that
    # reservation must not itself prevent the copied writer from draining.
    original=record['active_snapshot'] if delivery_kind=='canary' else source
    runtime._validate_snapshot(original)
    role=owner_product_pair_role(original,action_name);action=original['goal']['actions'].get(action_name,{});intent=original['intents'].get(action_name,{})
    if (role is None or role[0]!=delivery_kind or role[2]!='execution' or source['phase']!='MASTER_PAUSED'
            or intent.get('owner_delivery_readback_only') is not True or intent.get('owner_delivery_kind')!=delivery_kind
            or intent.get('owner_delivery_source_revision')!=runtime.installed_revision or intent.get('payload_digest')!=digest(action)
            or intent.get('binding',{}).get('goal_identity')!=original['goal_identity']
            or original['turn']['pending_actions'].get(action_name)!=intent.get('id')
            or not set(action['depends_on'])<=set(original['turn']['completed_actions'])):
        raise Conflict('OWNER_DELIVERY_TRANSFER_PRODUCER_UNVERIFIED')
    if delivery_kind=='canary':
        active=record['active_binding'];origin=record['origin_snapshot'];active_snapshot=record['active_snapshot']
        runtime._validate_snapshot(active_snapshot);runtime._validate_snapshot(origin)
        if (set(active)!=set(new) or not _delivery_checkpoint(active_snapshot,origin) or not _delivery_checkpoint(source,origin)
                or source['goal_identity']!=original['goal_identity'] or source['goal_digest']!=original['goal_digest']
                or source['mapping_digest']!=original['mapping_digest'] or action_name in source['turn'].get('pending_actions',{})
                or not _delivery_pending_preserved(origin,source) or old.get('namespace')==active.get('namespace')
                or new.get('namespace')==active.get('namespace') or old.get('root')==active.get('root') or new.get('root')==active.get('root')):
            raise Conflict('OWNER_CANARY_ACTIVE_WRITER_SEPARATION_UNVERIFIED')
        # Preserve the existing transfer authority and exact paused state. Do
        # not publish a canary checkpoint into the active Current.
        saved=runtime.store.restore_fenced_checkpoint(old,source,authorize=installed._transfer_authorizer,validate_snapshot=runtime._validate_snapshot)
        return {'snapshot_revision':saved['revision'],'snapshot_sha256':digest(saved),'phase':saved['phase'],'projection':None,'dispatch_authorized':False,'new_writer_activated':False}
    scope={n:digest(a) for n,a in source['goal']['actions'].items() if (owner_product_pair_role(source,n) or ('',))[0]=='cutover'}
    approvals=[];canaries=[]
    for n in action['depends_on']:
        r=owner_product_pair_role(source,n);o=source['observations'].get(n,{});i=source['intents'].get(n,{})
        if r is None or r[2]!='independent-confirmation' or o.get('kind')!='OBSERVED' or o.get('id')!=i.get('id'):continue
        if r[0]=='adoption':approvals.append(o.get('progress',{}).get('master_adoption',{}))
        if r[0]=='canary':canaries.append(o.get('progress',{}).get('owner_delivery',{}))
    if (len(scope)!=2 or not any(v.get('master_approval_verified') is True and v.get('candidate_sha')==runtime.installed_revision and v.get('mapping_digest')==source['mapping_digest'] and v.get('cutover_scope')==scope for v in approvals)
            or not any(v.get('source_revision')==runtime.installed_revision for v in canaries)):
        raise Conflict('OWNER_CUTOVER_ADOPTION_OR_CANARY_UNVERIFIED')
    return apply_registered_owner_checkpoint(installed,{'binding':old,'snapshot':source},'fenced')


def checkpoint_readback_role(action_name,action):
    """The original T06/T07 writer connection and its independent check only."""
    import re
    if (action.get('owner_current')!=PRODUCT_CURRENT or action.get('runtime_route') is not None
            or action.get('verification_route')!='owner_execution_readback' or action.get('host_request') is not None
            or action.get('owner_readback') is not None or action.get('resources')!=['T06-T07-protected-authority']
            or set(action.get('requirements',[]))!={'F02','F24','S04','S11','S12','S14','S15'}):return None
    producer=r'T06-T07-connect-protected-writer(?:-replan-[a-f0-9]{12})*'
    successor=r'T06-T07-protected-authority-active-v2-delivery-rev520(?:-replan-[a-f0-9]{12})*'
    if re.fullmatch(producer,action_name) and action.get('effect')=='mutate':return 'connection'
    deps=action.get('depends_on',[])
    if re.fullmatch(successor,action_name) and action.get('effect')=='observe' and len(deps)==1 and re.fullmatch(producer,deps[0]):return 'independent-confirmation'
    return None


def checkpoint_connection_observation(installed,action,intent,candidate,reader):
    """Read the retained, independently supplied protected checkpoint.

    This confirms the real installed Writer/Current connection. It does not
    perform transfer, grant authority, resume, or accept T20/T25 or the product.
    """
    from cu40_next_adapters import owner_readback_spec,owner_original_record,owner_product_pair_role
    from cu40_next_runtime import Observation,digest
    runtime=installed.runtime;store=runtime.store
    name=intent.get('action','');role=checkpoint_readback_role(name,action)
    facts=intent.get('owner_checkpoint_facts');typed={**action,'owner_readback':{'kind':'runtime_checkpoint','facts':facts}}
    if (role is None or candidate!={} or intent.get('owner_checkpoint_readback_only') is not True
            or not owner_readback_spec(typed) or facts['phase']!='MASTER_PAUSED'
            or not callable(reader) or runtime.isolated or not isinstance(store,ProtectedStore)
            or intent.get('payload_digest')!=digest(action) or intent.get('owner_checkpoint_source_revision')!=runtime.installed_revision):
        return Observation('UNKNOWN',detail='OWNER_CHECKPOINT_CONNECTION_BINDING_INVALID')
    try:
        runtime._assert_write_authority();store.assert_authority();snapshot=runtime._load();binding=deepcopy(store.binding)
        active_role=owner_product_pair_role(snapshot,name)
        if (active_role is None or active_role[0]!='checkpoint' or snapshot['phase']!='ACTIVE' or snapshot['goal']['actions'].get(name)!=action or snapshot['intents'].get(name)!=intent
                or snapshot['turn']['pending_actions'].get(name)!=intent['id'] or facts['goal_identity']!=snapshot['goal_identity']
                or intent['binding']['goal_identity']!=snapshot['goal_identity'] or facts['snapshot_revision']>=snapshot['revision']
                or not callable(runtime.route_authorizer) or runtime.route_authorizer('owner-readback',deepcopy(action),deepcopy(intent),deepcopy(snapshot['turn'])) is not True):
            return Observation('UNKNOWN',detail='OWNER_CHECKPOINT_CONNECTION_SCOPE_UNVERIFIED')
        current=installed._read_current_snapshot()
        if current.get('snapshot_sha256')!=digest(snapshot):return Observation('UNKNOWN',detail='CURRENT_SNAPSHOT_READBACK_MISMATCH')
        original=read_registered_checkpoint_original(installed,facts,reader)
        semantic=owner_original_record(typed,original)
        if semantic is None or original['projection']['host_state']!={'namespace':binding['namespace'],'writer_epoch':binding['writer_epoch'],'snapshot_sha256':facts['snapshot_sha256']}:
            return Observation('UNKNOWN',detail='OWNER_CHECKPOINT_CONNECTION_WRITER_MISMATCH')
        measured={'checkpoint_facts_sha256':digest(facts),'checkpoint_original_sha256':digest(original),
                  'writer_authority_sha256':digest(binding),'evaluation_source_revision':runtime.installed_revision,'formal_acceptance':False}
        if role=='independent-confirmation':
            producer=action['depends_on'][0];prior=snapshot['observations'].get(producer,{});origin=snapshot['intents'].get(producer,{})
            if (origin.get('state')!='OBSERVED' or origin.get('owner_checkpoint_readback_only') is not True or prior.get('kind')!='OBSERVED'
                    or prior.get('id')!=origin.get('id') or prior.get('progress',{}).get('checkpoint_connection')!=measured):
                return Observation('UNKNOWN',detail='OWNER_CHECKPOINT_CONNECTION_PRODUCER_MISMATCH')
        runtime._assert_write_authority();store.assert_authority()
        if (store.binding!=binding or runtime._load()!=snapshot or installed._read_current_snapshot()!=current
                or runtime.route_authorizer('owner-readback',deepcopy(action),deepcopy(intent),deepcopy(snapshot['turn'])) is not True):
            return Observation('UNKNOWN',detail='OWNER_CHECKPOINT_CONNECTION_AUTHORITY_OR_STATE_CHANGED')
    except (Conflict,ValueError,TypeError,KeyError,OSError):
        return Observation('UNKNOWN',detail='OWNER_CHECKPOINT_CONNECTION_ORIGINAL_UNAVAILABLE')
    return Observation('OBSERVED','owner-checkpoint-sha256:'+digest(original),runtime.installed_revision,
                       'OWNER_PROTECTED_WRITER_AND_ORIGINAL_CHECKPOINT_READBACK_NOT_FORMAL_ACCEPTANCE',
                       progress={'checkpoint_connection':measured,'checkpoint_role':role,'operation_id':intent['id']})


def _reconcile_registered_original(installed,expected_revision,name,reserve,*,slot=None,verify=None,advance_after=False):
    """One trusted owner readback boundary; fixed internal callers only.

    Preserve original reserve/reconcile semantics and Current projection.
    Neither a callable supplied by argv nor a new dispatch route is allowed.
    """
    from cu40_next_cli import native_work_view
    runtime=installed.runtime;runtime._assert_write_authority()
    previous=None  # no consumer acknowledgement supplied
    if slot not in (None,'_owner_checkpoint_verifier','_owner_comparison_verifier','_owner_formal_verifier','_owner_zero_verifier','_owner_delivery_verifier'):
        raise Conflict('OWNER_READBACK_KIND_INVALID')
    if slot is not None and not callable(verify):raise Conflict('NO_INDEPENDENT_VERIFIER')
    old=getattr(runtime,slot) if slot else None
    if slot:setattr(runtime,slot,verify)
    try:
        if installed._project() is None:raise Conflict('CURRENT_PROJECTION_UNRESOLVED')
        previously_observed=runtime._load()['intents'].get(name,{}).get('state')=='OBSERVED'
        status=reserve(expected_revision,name)
        if installed._project() is None:raise Conflict('CURRENT_PROJECTION_UNRESOLVED')
        status=runtime.reconcile(status['snapshot_revision'],name)
        projection=installed._project()
    finally:
        # This reader belongs to one original operation. Do not leave it
        # installed during the next general advance, which may recover other
        # pending operations through their own independent readers.
        if slot:setattr(runtime,slot,old)
    if advance_after and not previously_observed and projection is not None:
        saved=runtime._load()
        if saved['phase']=='ACTIVE' and saved['intents'].get(name,{}).get('state')=='OBSERVED':
            status=runtime.advance(status['snapshot_revision'])
            projection=installed._project()
    return native_work_view({'status':status,'projection':projection},previous)



def produce_registered_both_hosts_original(action,intent,snapshot,*,original_reader,source_api):
    """Complete the existing T17 producer from its actual settled child operations.

    The owning original supplies the separately retained legacy before/after
    and approved CI inventory. The Host rows come from the existing Runtime
    child receipts and exact GitHub Run/Job metadata, not caller PASS text.
    The existing independent original_authorizer and semantic evaluator still
    decide whether the assembled original is admissible. No send or new grant.
    """
    import json,re
    from cu40_next_runtime import digest
    from cu40_next_adapters import delivery_children,SHA,REPO
    from scripts.chat_host_observation_gh_restore import paginated_list
    record=original_reader(deepcopy(action),deepcopy(intent),deepcopy(snapshot))
    if not isinstance(record,dict) or not isinstance(record.get('original'),dict):
        return record
    original=record['original']
    # Previously retained complete owner originals keep their exact bytes.
    if original.get('hosts'):
        return record
    if (set(original) not in ({'legacy_before','legacy_after','required_ci'},
                             {'legacy_before','legacy_after','required_ci','hosts'})
            or record.get('kind')!='both-hosts'
            or record.get('operation_id')!=intent.get('id')
            or record.get('action_digest')!=intent.get('payload_digest')
            or record.get('goal_identity')!=snapshot.get('goal_identity')):
        return None
    try:
        parent=intent['action']
        children=delivery_children(snapshot,parent)
        if len(children)!=2 or {a['owner_delivery_parent'].get('target') for a in children.values()}!={'contabo','gserver'}:
            return None
        rows={}
        for name,mapped in children.items():
            i=snapshot['intents'][name];o=snapshot['observations'][name];packet=i['prepared_host']
            target=mapped['owner_delivery_parent']['target']
            if (name not in snapshot['turn']['completed_actions'] or i.get('state')!='OBSERVED'
                    or i.get('host_stage')!='EVALUATED' or o.get('kind')!='OBSERVED' or o.get('id')!=i.get('id')
                    or i.get('payload_digest')!=digest(mapped) or i.get('binding',{}).get('goal_identity')!=snapshot['goal_identity']
                    or packet.get('operation_id')!=i.get('id') or packet.get('action_digest')!=i['payload_digest']):
                return None
            rid=packet['request_id'];rev=o['revision']
            if (not re.fullmatch(r'req_[a-f0-9]{24}',rid) or not SHA.fullmatch(rev)
                    or not SHA.fullmatch(packet['request_blob'])
                    or any(not re.fullmatch(r'[a-f0-9]{64}',packet[k]) for k in ('request_sha256','selected_command_sha256'))):
                return None
            progress=i.get('host_progress') or {}
            candidate=snapshot.get('candidates',{}).get(name,{}).get('result') or {}
            locations=[]
            if progress.get('run_id') is not None:
                if progress.get('request_id')!=rid or progress.get('commit_sha')!=rev:return None
                locations.append(progress['run_id'])
            if candidate.get('run_id') is not None:
                if candidate.get('commit_sha')!=rev:return None
                locations.append(candidate['run_id'])
            if (not locations or any(type(x) is not int or x<=0 for x in locations)
                    or len(set(locations))!=1):return None
            run_id=locations[0];run=source_api(f'repos/{REPO}/actions/runs/{run_id}')
            attempt=run.get('run_attempt')
            if (run.get('id')!=run_id or run.get('head_sha')!=rev or run.get('status')!='completed'
                    or run.get('conclusion')!='success' or run.get('event')!='push'
                    or str(run.get('path','')).split('@',1)[0]!='.github/workflows/chatgpt-live-api-verify.yml'
                    or type(attempt) is not int or attempt<=0):return None
            jobs=paginated_list(f'repos/{REPO}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100','jobs',source_api)
            matches=[j for j in jobs if j.get('name')=='live-dogfood']
            if len(matches)!=1:return None
            job=matches[0]
            if (job.get('run_id')!=run_id or job.get('head_sha')!=rev or job.get('run_attempt')!=attempt
                    or job.get('status')!='completed' or job.get('conclusion')!='success'):return None
            bounded=json.loads(packet['request_text'])['bounded_host_request']
            if ((bounded.get('host_target') or 'contabo')!=target
                    or bounded.get('repository')!=('seigo-gace/G-ACEserver' if target=='gserver' else REPO)
                    or not SHA.fullmatch(bounded['repo_sha'])):return None
            rows[target]={'request_id':rid,'request_blob':packet['request_blob'],'commit_sha':rev,
                'run_id':run_id,'request_sha256':packet['request_sha256'],
                'command_sha256':packet['selected_command_sha256'],'repo_sha':bounded['repo_sha'],
                'run_attempt':attempt,'job_id':job['id']}
        if len({row['request_id'] for row in rows.values()})!=2 or len({row['run_id'] for row in rows.values()})!=2:
            return None
        return {**deepcopy(record),'original':{**deepcopy(original),'hosts':rows}}
    except (Conflict,ValueError,TypeError,KeyError,AttributeError,OSError,RuntimeError):
        return None



def _registered_owner_delivery(installed, owner_control):
    kind=owner_control['operation']
    from cu40_next_adapters import owner_delivery_original_observation,DELIVERY_ROLES,bounded_gh_runner
    from cu40_next_runtime import digest,Observation
    from scripts.chat_cu_continuation import api_read
    import time
    required={'operation','expected_revision','action_name','delivery_kind','original_reader','original_authorizer'}
    if (set(owner_control)!=required or owner_control['delivery_kind'] not in DELIVERY_ROLES
            or not all(callable(owner_control[k]) for k in ('original_reader','original_authorizer'))):
        raise Conflict('OWNER_DELIVERY_ORIGINAL_CAPABILITY_REQUIRED')
    runtime=installed.runtime;name=owner_control['action_name'];delivery_kind=owner_control['delivery_kind']
    def verify(action,intent,candidate):
        runtime._assert_write_authority();runtime.store.assert_authority();snapshot=runtime._load();binding=deepcopy(runtime.store.binding)
        if (intent.get('action')!=name or not callable(runtime.route_authorizer)
                or runtime.route_authorizer('owner-readback',deepcopy(action),deepcopy(intent),deepcopy(snapshot['turn'])) is not True):
            return Observation('UNKNOWN',detail='OWNER_DELIVERY_READBACK_UNAUTHORIZED')
        original=installed._read_current_snapshot()
        if original.get('snapshot_sha256')!=digest(snapshot):return Observation('UNKNOWN',detail='CURRENT_SNAPSHOT_READBACK_MISMATCH')
        runner=bounded_gh_runner(time.monotonic()+runtime.budget_seconds)
        source_api=lambda path:api_read(path,run=runner)
        reader=owner_control['original_reader']
        if delivery_kind=='both-hosts':
            # The real parent producer consumes the settled child receipts.
            # Legacy/CI originals and final authority remain owner-supplied.
            def reader(a,i,s):
                return produce_registered_both_hosts_original(a,i,s,
                    original_reader=owner_control['original_reader'],source_api=source_api)
        result=owner_delivery_original_observation(snapshot,action,intent,candidate,
            installed_revision=runtime.installed_revision,original_reader=reader,
            original_authorizer=owner_control['original_authorizer'],routes=runtime.routes,
            source_api=source_api,active_binding=binding)
        runtime._assert_write_authority();runtime.store.assert_authority()
        if (runtime.store.binding!=binding or runtime._load()!=snapshot or installed._read_current_snapshot()!=original
                or runtime.route_authorizer('owner-readback',deepcopy(action),deepcopy(intent),deepcopy(snapshot['turn'])) is not True):
            return Observation('UNKNOWN',detail='OWNER_DELIVERY_AUTHORITY_OR_STATE_CHANGED')
        return result
    reserve=lambda revision,action:runtime.reserve_owner_delivery_readback(revision,action,delivery_kind)
    if kind=='reserve-owner-delivery':
        # Allocate only the exact original readback identity. The trusted
        # owner executes the existing separately authorized effect; a
        # reservation is neither a dispatch nor a grant.
        old=runtime._owner_delivery_verifier;runtime._owner_delivery_verifier=verify
        try:
            if installed._project() is None:raise Conflict('CURRENT_PROJECTION_UNRESOLVED')
            status=reserve(owner_control['expected_revision'],name)
            projection=installed._project()
            if projection is None:raise Conflict('CURRENT_PROJECTION_UNRESOLVED')
            intent=runtime._load()['intents'][name]
            return {'status':status,'projection':projection,'operation_id':intent['id'],
                'goal_identity':intent['binding']['goal_identity'],'action_digest':intent['payload_digest'],
                'source_revision':runtime.installed_revision,'dispatch_authorized':False}
        finally:runtime._owner_delivery_verifier=old
    return _reconcile_registered_original(installed,owner_control['expected_revision'],name,
        reserve,slot='_owner_delivery_verifier',verify=verify,advance_after=True)


def _ready_both_hosts_parent(runtime, snapshot, status):
    """Resume the existing parent readback as well as a newly ready parent.

    An UNKNOWN readback is retained as AWAIT_ACCEPTANCE. Only an exact, newly
    settled child original can trigger an automatic retry; a missing original
    after both children settled still requires an explicit owner reconciliation.
    Never manufacture a new parent operation or replay a child effect.
    """
    from datetime import datetime
    from cu40_next_adapters import delivery_children, owner_product_pair_role
    from cu40_next_runtime import digest
    if (snapshot.get('phase')!='ACTIVE' or status.get('phase')!='ACTIVE'
            or status.get('goal_identity')!=snapshot.get('goal_identity')
            or status.get('snapshot_revision')!=snapshot.get('revision')):
        return None
    pending=snapshot['turn'].get('pending_actions',{})
    ready=status.get('ready_actions', [])
    # Existing readback intents are deliberately excluded from ordinary
    # mechanical advance. Recover only the exact persisted parent ID here.
    for name in dict.fromkeys([*pending,*ready]):
        role=owner_product_pair_role(snapshot,name)
        if role is None or role[0]!='both-hosts' or role[2]!='execution':
            continue
        parent=snapshot['intents'].get(name)
        prior=snapshot['observations'].get(name)
        if parent is not None:
            mapping=snapshot['goal']['actions'][name]
            binding=parent.get('binding',{})
            candidate=snapshot.get('candidates',{}).get(name)
            if (runtime is None or parent.get('state')!='AWAIT_ACCEPTANCE'
                    or parent.get('owner_delivery_readback_only') is not True
                    or parent.get('owner_delivery_kind')!='both-hosts'
                    or parent.get('owner_delivery_source_revision')!=runtime.installed_revision
                    or not parent.get('id') or pending.get(name)!=parent['id']
                    or snapshot['turn'].get('pending_bindings',{}).get(name)!=binding
                    or parent.get('payload_digest')!=digest(mapping)
                    or binding.get('goal_identity')!=snapshot['goal_identity']
                    or candidate!={'operation_id':parent['id'],'goal_identity':snapshot['goal_identity'],
                                   'action_digest':parent['payload_digest'],'result':{}}
                    or (prior is not None and (prior.get('kind')!='UNKNOWN' or prior.get('id')!=parent['id']))
                    or not runtime._packet_allowed(snapshot,name)):
                continue
        elif name not in ready or name in pending:
            continue
        children=delivery_children(snapshot,name)
        if len(children)!=2 or {a['owner_delivery_parent'].get('target') for a in children.values()}!={'contabo','gserver'}:
            continue
        originals=[]
        for child,mapped in children.items():
            i=snapshot['intents'].get(child,{})
            o=snapshot['observations'].get(child,{})
            packet=i.get('prepared_host',{})
            if (child not in snapshot['turn']['completed_actions'] or i.get('state')!='OBSERVED'
                    or i.get('host_stage')!='EVALUATED' or o.get('kind')!='OBSERVED'
                    or not i.get('id') or o.get('id')!=i['id'] or i.get('payload_digest')!=digest(mapped)
                    or i.get('binding',{}).get('goal_identity')!=snapshot['goal_identity']
                    or packet.get('operation_id')!=i['id'] or packet.get('action_digest')!=i['payload_digest']):
                break
            originals.append(o)
        else:
            if parent is not None and prior is not None:
                # The Runtime records immutable observed_at timestamps for
                # each settlement. Fail closed if older state cannot prove a
                # changed condition; explicit owner readback stays available.
                try:
                    previous=datetime.fromisoformat(prior['observed_at'])
                    settled=[datetime.fromisoformat(o['observed_at']) for o in originals]
                    if (previous.utcoffset() is None or any(t.utcoffset() is None for t in settled)
                            or not any(t>previous for t in settled)):
                        continue
                except (KeyError,TypeError,ValueError):
                    continue
            return name
    return None

def _ready_native_product_parent(snapshot,status,kinds):
    """Use settled actual work to select the existing next owner readback.

    A retained UNKNOWN still needs explicit original recovery; never retry
    a child effect or infer a complete original from a candidate.
    """
    from cu40_next_adapters import delivery_children,owner_product_pair_role,_delivery_work
    if (snapshot.get('phase')!='ACTIVE' or status.get('phase')!='ACTIVE'
            or status.get('goal_identity')!=snapshot.get('goal_identity')
            or status.get('snapshot_revision')!=snapshot.get('revision')):
        return None
    for name in status.get('ready_actions',[]):
        if name in snapshot.get('intents',{}):continue
        role=owner_product_pair_role(snapshot,name)
        if role is None or role[0] not in kinds:continue
        if role[2]=='execution':
            children=delivery_children(snapshot,name)
            if not children or any(_delivery_work(snapshot,n) is None for n in children):
                continue
        else:
            deps=snapshot['goal']['actions'][name].get('depends_on',[])
            if len(deps)!=1:continue
            producer=deps[0];intent=snapshot['intents'].get(producer,{})
            observation=snapshot['observations'].get(producer,{})
            if (producer not in snapshot['turn']['completed_actions']
                    or intent.get('state')!='OBSERVED' or not intent.get('id')
                    or observation.get('kind')!='OBSERVED' or observation.get('id')!=intent['id']):
                continue
        return name,role[0]
    return None


def _registered_owner_comparison(installed,owner_control):
    """Existing independent comparison evaluator shared by native/owner paths."""
    from cu40_next_comparison import comparison_original_observation
    from cu40_next_runtime import digest,Observation
    required={'operation','expected_revision','action_name','inventory_reader','original_reader','inventory_authorizer'}
    if set(owner_control)!=required or not all(callable(owner_control[k]) for k in ('inventory_reader','original_reader','inventory_authorizer')):
        raise Conflict('REGISTERED_OWNER_CONTROL_INVALID')
    runtime=installed.runtime
    name=owner_control['action_name']
    def verify(action,intent,candidate):
        if intent.get('action')!=name or intent.get('owner_comparison_readback_only') is not True:
            return Observation('UNKNOWN',detail='OWNER_COMPARISON_OPERATION_BINDING_INVALID')
        runtime._assert_write_authority();snapshot=runtime._load()
        if not callable(runtime.route_authorizer) or runtime.route_authorizer('owner-readback',deepcopy(action),deepcopy(intent),deepcopy(snapshot['turn'])) is not True:
            return Observation('UNKNOWN',detail='OWNER_COMPARISON_READBACK_UNAUTHORIZED')
        original=installed._read_current_snapshot()
        if original.get('snapshot_sha256')!=digest(snapshot):return Observation('UNKNOWN',detail='CURRENT_SNAPSHOT_READBACK_MISMATCH')
        result=comparison_original_observation(snapshot,action,intent,candidate,installed_revision=runtime.installed_revision,
            **{k:owner_control[k] for k in ('inventory_reader','original_reader','inventory_authorizer')})
        runtime._assert_write_authority()
        if (runtime._load()!=snapshot or installed._read_current_snapshot()!=original
                or runtime.route_authorizer('owner-readback',deepcopy(action),deepcopy(intent),deepcopy(snapshot['turn'])) is not True):
            return Observation('UNKNOWN',detail='OWNER_COMPARISON_AUTHORITY_OR_STATE_CHANGED')
        return result
    # The evaluator is scoped to this trusted owner invocation. The normal
    # runtime never dispatches a T21 readback as a new Host/AI effect.
    return _reconcile_registered_original(installed,owner_control['expected_revision'],name,
        runtime.reserve_owner_comparison_readback,slot='_owner_comparison_verifier',verify=verify,advance_after=True)


def run_registered_owner_operation(argv,*,owner_job,session,owner_admission,owner_control=None,**capabilities):
    """Trusted owner-side execution entry for one existing Runtime operation.

    The existing owner launcher supplies real capabilities and its admitted
    session. The candidate cannot select a provider, token, registry, root or
    authorizer through argv. The separate ProtectedStore and effect admission
    checks in InstalledRuntime remain mandatory on every invocation.
    """
    delivery_reader=capabilities.pop('delivery_original_reader',None)
    delivery_authorizer=capabilities.pop('delivery_original_authorizer',None)
    comparison={k:capabilities.pop('comparison_'+k,None) for k in ('inventory_reader','original_reader','inventory_authorizer')}
    comparison=comparison if any(v is not None for v in comparison.values()) else None
    installed=InstalledRuntime.from_registered_dev_job(owner_job=owner_job,session=session,
                    owner_admission=owner_admission,**capabilities)
    if owner_control is None:return installed.main(argv)
    # Owner-only controls. This parameter is never populated from request JSON.
    if argv or not isinstance(owner_control,dict):raise Conflict('REGISTERED_OWNER_CONTROL_INVALID')
    kind=owner_control.get('operation')
    if kind=='native-cli':
        if (set(owner_control)!={'operation','args'} or not isinstance(owner_control['args'],(list,tuple))
                or any(not isinstance(x,str) for x in owner_control['args'])):
            raise Conflict('REGISTERED_OWNER_CONTROL_INVALID')
        return installed.native_result(list(owner_control['args']))
    if kind=='native-consumer-exchange':
        required={'operation','goal_identity','cursor','candidates'}
        if set(owner_control) not in (required,required|{'work_command'}):raise Conflict('REGISTERED_OWNER_CONTROL_INVALID')
        return installed.native_consumer_exchange(**{k:v for k,v in owner_control.items() if k!='operation'},
            **({'delivery_original_reader':delivery_reader,'delivery_original_authorizer':delivery_authorizer}
               if delivery_reader is not None or delivery_authorizer is not None else {}),
            **({'comparison_capabilities':comparison} if comparison is not None else {}))
    if kind in ('bind-owner-delivery-hosts','bind-owner-native-work'):
        from cu40_next_adapters import bind_owner_delivery_hosts,bind_owner_native_work
        from cu40_next_cli import native_work_view
        required={'operation','expected_revision','action_name','authority_evidence','mapping_authorizer', 'host_specs' if kind=='bind-owner-delivery-hosts' else 'work'}
        if set(owner_control)!=required:raise Conflict('REGISTERED_OWNER_CONTROL_INVALID')
        runtime=installed.runtime;runtime._assert_write_authority()
        if installed._project() is None:raise Conflict('CURRENT_PROJECTION_UNRESOLVED')
        method=bind_owner_delivery_hosts if kind=='bind-owner-delivery-hosts' else bind_owner_native_work
        result=method(runtime,**{k:v for k,v in owner_control.items() if k!='operation'})
        projection=installed._project()
        if projection is None:raise Conflict('CURRENT_PROJECTION_UNRESOLVED')
        # Actual execution/claim is the existing advance path, not the mapping.
        if result['phase']=='ACTIVE':
            result=runtime.advance(result['snapshot_revision']);projection=installed._project()
            if projection is None:raise Conflict('CURRENT_PROJECTION_UNRESOLVED')
        return native_work_view({'status':result,'projection':projection})
    if kind=='restore-delivery-checkpoint':
        if set(owner_control)!={'operation','action_name','delivery_kind','checkpoint_reader'}:raise Conflict('REGISTERED_OWNER_CONTROL_INVALID')
        return restore_delivery_checkpoint(installed,owner_control['action_name'],owner_control['delivery_kind'],owner_control['checkpoint_reader'])
    if kind in ('restore-initial','restore-fenced'):
        if set(owner_control)!={'operation','checkpoint_reader'}:raise Conflict('REGISTERED_OWNER_CONTROL_INVALID')
        reader=owner_control['checkpoint_reader'];transfer_kind='initial' if kind=='restore-initial' else 'fenced'
        if not callable(reader) or not callable(capabilities.get('transfer_authorizer')):raise Conflict('REGISTERED_TRANSFER_CAPABILITIES_REQUIRED')
        checkpoint=reader(installed.owner,installed.runtime.installed_revision,transfer_kind)
        return apply_registered_owner_checkpoint(installed,checkpoint,transfer_kind)
    if kind=='reconcile-owner-admission':
        if set(owner_control)!={'operation','expected_revision','action_name'} or not callable(capabilities.get('admission_original_reader')):
            raise Conflict('OWNER_ADMISSION_READBACK_CAPABILITY_REQUIRED')
        return _reconcile_registered_original(installed,owner_control['expected_revision'],owner_control['action_name'],
            installed.runtime.reserve_owner_admission_readback,advance_after=True)
    if kind=='bind-owner-successor':
        from cu40_next_adapters import bind_owner_successor
        if set(owner_control)!={'operation','expected_revision','action_name','producer_name','kind','facts','source_revision','original_reader','mapping_authorizer'}:raise Conflict('REGISTERED_OWNER_CONTROL_INVALID')
        installed.runtime._assert_write_authority()
        from cu40_next_cli import native_work_view
        previous=None  # no consumer acknowledgement supplied
        if installed._project() is None:raise Conflict('CURRENT_PROJECTION_UNRESOLVED')
        result=bind_owner_successor(installed.runtime,**{k:v for k,v in owner_control.items() if k!='operation'})
        projection=installed._project()
        if projection is None:raise Conflict('CURRENT_PROJECTION_UNRESOLVED')
        # The approved read-only successor is now mapped and persisted.
        # Consume the existing advance route; it rechecks admission and
        # independently verifies the original. A mapping is not a grant.
        if result['phase']=='ACTIVE':
            result=installed.runtime.advance(result['snapshot_revision'])
            projection=installed._project()
            if projection is None:raise Conflict('CURRENT_PROJECTION_UNRESOLVED')
        return native_work_view({'status':result,'projection':projection},previous)
    if kind=='bind-owner-host-effect':
        from cu40_next_adapters import bind_owner_host_effect
        required={'operation','expected_revision','action_name','verification_name','source_revision','draft','language','source','authority_evidence','mapping_authorizer'}
        if set(owner_control) not in (required,required|{'source_ref'}):raise Conflict('REGISTERED_OWNER_CONTROL_INVALID')
        installed.runtime._assert_write_authority()
        from cu40_next_cli import native_work_view
        previous=None  # no consumer acknowledgement supplied
        if installed._project() is None:raise Conflict('CURRENT_PROJECTION_UNRESOLVED')
        result=bind_owner_host_effect(installed.runtime,**{k:v for k,v in owner_control.items() if k!='operation'})
        projection=installed._project()
        if projection is None:raise Conflict('CURRENT_PROJECTION_UNRESOLVED')
        # The existing Runtime performs prepare, send and recovery with
        # independent route admission, durable intent and original IDs.
        # Mapping authorization alone never dispatches a Host effect.
        if result['phase']=='ACTIVE':
            result=installed.runtime.advance(result['snapshot_revision'])
            projection=installed._project()
            if projection is None:raise Conflict('CURRENT_PROJECTION_UNRESOLVED')
        return native_work_view({'status':result,'projection':projection},previous)
    if kind=='reconcile-owner-checkpoint':
        from cu40_next_runtime import Observation
        required={'operation','expected_revision','action_name','facts'}
        reader=capabilities.get('checkpoint_original_reader')
        if set(owner_control)!=required or not callable(reader):raise Conflict('OWNER_CHECKPOINT_CONNECTION_CAPABILITY_REQUIRED')
        runtime=installed.runtime
        name=owner_control['action_name']
        def verify(action,intent,candidate):
            if intent.get('action')!=name:return Observation('UNKNOWN',detail='OWNER_CHECKPOINT_CONNECTION_BINDING_INVALID')
            return checkpoint_connection_observation(installed,action,intent,candidate,reader)
        return _reconcile_registered_original(installed,owner_control['expected_revision'],name,
            lambda revision,action:runtime.reserve_owner_checkpoint_readback(revision,action,owner_control['facts']),
            slot='_owner_checkpoint_verifier',verify=verify,advance_after=True)
    if kind=='reconcile-owner-comparison':
        return _registered_owner_comparison(installed,owner_control)
    if kind in ('reserve-owner-delivery','reconcile-owner-delivery'):
        return _registered_owner_delivery(installed,owner_control)
    if kind=='reconcile-owner-zero':
        from cu40_next_adapters import zero_delivery_original_observation,bounded_gh_runner,canonical_devlog_original_reader
        from cu40_next_runtime import digest,Observation
        from scripts.chat_cu_continuation import api_read
        import time
        required={'operation','expected_revision','action_name'}
        if set(owner_control)==required|{'original_locator_reader'} and callable(owner_control['original_locator_reader']):
            original_reader=canonical_devlog_original_reader(owner_control['original_locator_reader'])
        elif set(owner_control)==required|{'original_reader'} and callable(owner_control['original_reader']):
            original_reader=owner_control['original_reader']
        else:raise Conflict('OWNER_ZERO_ORIGINAL_CAPABILITY_REQUIRED')
        runtime=installed.runtime;name=owner_control['action_name']
        def verify(action,intent,candidate):
            runtime._assert_write_authority();runtime.store.assert_authority();snapshot=runtime._load()
            if (intent.get('action')!=name or not callable(runtime.route_authorizer)
                    or runtime.route_authorizer('owner-readback',deepcopy(action),deepcopy(intent),deepcopy(snapshot['turn'])) is not True):
                return Observation('UNKNOWN',detail='OWNER_ZERO_READBACK_UNAUTHORIZED')
            original=installed._read_current_snapshot()
            if original.get('snapshot_sha256')!=digest(snapshot):return Observation('UNKNOWN',detail='CURRENT_SNAPSHOT_READBACK_MISMATCH')
            binding=deepcopy(runtime.store.binding)
            runner=bounded_gh_runner(time.monotonic()+runtime.budget_seconds)
            result=zero_delivery_original_observation(snapshot,action,intent,candidate,
                installed_revision=runtime.installed_revision,original_reader=original_reader,
                zero_route=runtime.routes.get('zero_search_read'),source_api=lambda path:api_read(path,run=runner))
            runtime._assert_write_authority();runtime.store.assert_authority()
            if (runtime.store.binding!=binding or runtime._load()!=snapshot or installed._read_current_snapshot()!=original
                    or runtime.route_authorizer('owner-readback',deepcopy(action),deepcopy(intent),deepcopy(snapshot['turn'])) is not True):
                return Observation('UNKNOWN',detail='OWNER_ZERO_AUTHORITY_OR_STATE_CHANGED')
            return result
        return _reconcile_registered_original(installed,owner_control['expected_revision'],name,
            runtime.reserve_owner_zero_readback,slot='_owner_zero_verifier',verify=verify,advance_after=True)
    if kind=='reconcile-owner-adoption':
        from cu40_next_formal import master_adoption_observation
        from cu40_next_runtime import digest,Observation
        from cu40_next_adapters import bounded_gh_runner
        from scripts.chat_cu_continuation import api_read
        import time
        if (set(owner_control)!={'operation','expected_revision','action_name','decision_reader','decision_authorizer'}
                or not all(callable(owner_control[k]) for k in ('decision_reader','decision_authorizer'))):
            raise Conflict('OWNER_ADOPTION_ORIGINAL_CAPABILITY_REQUIRED')
        runtime=installed.runtime;name=owner_control['action_name']
        def verify(action,intent,candidate):
            runtime._assert_write_authority();runtime.store.assert_authority();snapshot=runtime._load();binding=deepcopy(runtime.store.binding)
            if (intent.get('action')!=name or not callable(runtime.route_authorizer)
                    or runtime.route_authorizer('owner-readback',deepcopy(action),deepcopy(intent),deepcopy(snapshot['turn'])) is not True):
                return Observation('UNKNOWN',detail='OWNER_ADOPTION_READBACK_UNAUTHORIZED')
            original=installed._read_current_snapshot()
            if original.get('snapshot_sha256')!=digest(snapshot):return Observation('UNKNOWN',detail='CURRENT_SNAPSHOT_READBACK_MISMATCH')
            deadline=time.monotonic()+runtime.budget_seconds;runner=bounded_gh_runner(deadline)
            result=master_adoption_observation(snapshot,action,intent,candidate,runtime.formal_audit,
                installed_revision=runtime.installed_revision,decision_reader=owner_control['decision_reader'],
                decision_authorizer=owner_control['decision_authorizer'],source_api=lambda path:api_read(path,run=runner),deadline=deadline)
            runtime._assert_write_authority();runtime.store.assert_authority()
            if (runtime.store.binding!=binding or runtime._load()!=snapshot or installed._read_current_snapshot()!=original
                    or runtime.route_authorizer('owner-readback',deepcopy(action),deepcopy(intent),deepcopy(snapshot['turn'])) is not True):
                return Observation('UNKNOWN',detail='OWNER_ADOPTION_AUTHORITY_OR_STATE_CHANGED')
            return result
        return _reconcile_registered_original(installed,owner_control['expected_revision'],name,
            runtime.reserve_owner_adoption_readback,slot='_owner_formal_verifier',verify=verify)
    if kind=='reconcile-owner-formal-audit':
        from cu40_next_formal import pre_adoption_audit_observation
        from cu40_next_runtime import digest,Observation
        import time
        if set(owner_control)!={'operation','expected_revision','action_name'}:raise Conflict('REGISTERED_OWNER_CONTROL_INVALID')
        runtime=installed.runtime;name=owner_control['action_name'];reports=[]
        def verify(action,intent,candidate):
            runtime._assert_write_authority();runtime.store.assert_authority();snapshot=runtime._load();binding=deepcopy(runtime.store.binding)
            if (intent.get('action')!=name or not callable(runtime.route_authorizer)
                    or runtime.route_authorizer('owner-readback',deepcopy(action),deepcopy(intent),deepcopy(snapshot['turn'])) is not True):
                return Observation('UNKNOWN',detail='OWNER_FORMAL_AUDIT_READBACK_UNAUTHORIZED')
            original=installed._read_current_snapshot()
            if original.get('snapshot_sha256')!=digest(snapshot):return Observation('UNKNOWN',detail='CURRENT_SNAPSHOT_READBACK_MISMATCH')
            result,report=pre_adoption_audit_observation(snapshot,action,intent,candidate,runtime.formal_audit,
                    installed_revision=runtime.installed_revision,deadline=time.monotonic()+runtime.budget_seconds)
            runtime._assert_write_authority();runtime.store.assert_authority()
            if (runtime.store.binding!=binding or runtime._load()!=snapshot or installed._read_current_snapshot()!=original
                    or runtime.route_authorizer('owner-readback',deepcopy(action),deepcopy(intent),deepcopy(snapshot['turn'])) is not True):
                return Observation('UNKNOWN',detail='OWNER_FORMAL_AUDIT_AUTHORITY_OR_STATE_CHANGED')
            if report is not None:reports.append(report)
            return result
        result=_reconcile_registered_original(installed,owner_control['expected_revision'],name,
            runtime.reserve_owner_formal_readback,slot='_owner_formal_verifier',verify=verify,advance_after=True)
        # Retain the full actual audit output for the existing owner original
        # delivery. Only its compact digest/summary belongs in the observation.
        return {**result,'audit_result':reports[-1] if reports else None}
    if kind in ('formal-audit-progress','compare-original-trials'):
        from cu40_next_runtime import digest
        required={'operation','expected_revision'} if kind=='formal-audit-progress' else {'operation','expected_revision','inventory_reader','original_reader','inventory_authorizer'}
        if set(owner_control)!=required and not (kind=='formal-audit-progress' and set(owner_control)==required|{'action_name'}):
            raise Conflict('REGISTERED_OWNER_CONTROL_INVALID')
        installed.runtime._assert_write_authority();snapshot=installed.runtime._load()
        if snapshot['revision']!=owner_control['expected_revision']:raise Conflict('STALE_REVISION')
        original=installed._read_current_snapshot()
        if original.get('snapshot_sha256')!=digest(snapshot):raise Conflict('CURRENT_SNAPSHOT_READBACK_MISMATCH')
        if kind=='formal-audit-progress':
            from cu40_next_formal import FormalAudit
            import time
            audit=installed.runtime.formal_audit
            if not isinstance(audit,FormalAudit):raise Conflict('FORMAL_ACCEPTANCE_AND_PRODUCTION_AUTHORITY_UNVERIFIED')
            deadline=time.monotonic()+installed.runtime.budget_seconds
            result=(audit.audit_pre_adoption(snapshot,owner_control['action_name'],deadline=deadline)
                    if 'action_name' in owner_control else audit.audit_progress(snapshot,deadline=deadline))
        else:
            from cu40_next_comparison import compare_original_trials
            result=compare_original_trials(snapshot,**{k:owner_control[k] for k in ('inventory_reader','original_reader','inventory_authorizer')})
        installed.runtime._assert_write_authority()
        if installed.runtime._load()!=snapshot or installed._read_current_snapshot()!=original:raise Conflict('OWNER_EVALUATION_STATE_CHANGED')
        return result
    if kind=='rollback-delivery-canary':
        # The old operation handed control to CU40. Keep historical evidence
        # and the standalone compatibility helper, but no new T25 handoff.
        # Same-CU return uses restore-delivery-checkpoint with the original
        # canary binding and the next writer epoch, then normal resume.
        raise Conflict('OWNER_CANARY_SAME_CU_RESTORE_REQUIRED')
    if kind=='legacy-handoff':
        from cu40_next_current import deliver_legacy_handoff
        if set(owner_control)!={'operation','expected_revision','legacy_reader','legacy_writer','fence_authorizer'}:raise Conflict('REGISTERED_OWNER_CONTROL_INVALID')
        installed.runtime._assert_write_authority()
        return deliver_legacy_handoff(installed.runtime,**{k:v for k,v in owner_control.items() if k!='operation'})
    raise Conflict('REGISTERED_OWNER_CONTROL_INVALID')


def _owner_committed_module(owner_job,module,filename):
    """The owner process, not the candidate sandbox, selects this module."""
    try:
        parent=Path(owner_job.ROOT);source=parent/'scripts'/filename
        if parent.resolve(strict=True)!=parent or source.resolve(strict=True)!=source or Path(module.__file__).resolve(strict=True)!=source:return False
        def git(*args):return subprocess.run(['git','-C',str(parent),*args],check=True,capture_output=True,timeout=10).stdout
        return (Path(git('rev-parse','--show-toplevel').decode().strip())==parent
            and git('symbolic-ref','--short','HEAD').strip()==b'main'
            and git('config','--get','remote.origin.url').decode().strip() in ('https://github.com/G-ACE-inc/server-core','https://github.com/G-ACE-inc/server-core.git','git@github.com:G-ACE-inc/server-core.git')
            and git('show','HEAD:scripts/'+filename)==source.read_bytes())
    except Exception:return False


def _read_owner_private_record(root,path):
    """Read an existing private Writer record, never create or recover by replay."""
    import os,stat,json
    root=Path(root);path=Path(path)
    if root.resolve(strict=True)!=root or path.parent!=root or not root.is_dir():raise Conflict('OWNER_ORIGINAL_LEDGER_PATH_INVALID')
    ds=root.stat()
    if ds.st_uid!=os.geteuid() or ds.st_mode&0o077:raise Conflict('OWNER_ORIGINAL_LEDGER_AUTHORITY_REQUIRED')
    dfd=os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        if (os.fstat(dfd).st_dev,os.fstat(dfd).st_ino)!=(ds.st_dev,ds.st_ino):raise Conflict('OWNER_ORIGINAL_LEDGER_PLACEMENT_CHANGED')
        fd=os.open(path.name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=dfd)
        with os.fdopen(fd,'rb') as handle:
            before=os.fstat(handle.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_uid!=os.geteuid() or before.st_mode&0o077 or not 0<before.st_size<=256*1024:raise Conflict('OWNER_ORIGINAL_LEDGER_RECORD_INVALID')
            raw=handle.read(256*1024+1);after=os.fstat(handle.fileno())
            if len(raw)!=before.st_size or (before.st_size,before.st_mtime_ns,before.st_ctime_ns)!=(after.st_size,after.st_mtime_ns,after.st_ctime_ns):raise Conflict('OWNER_ORIGINAL_LEDGER_CHANGED')
            current=os.stat(path.name,dir_fd=dfd,follow_symlinks=False)
            if (current.st_dev,current.st_ino)!=(before.st_dev,before.st_ino):raise Conflict('OWNER_ORIGINAL_LEDGER_CHANGED')
    finally:os.close(dfd)
    def unique(pairs):
        result={}
        for key,value in pairs:
            if key in result:raise ValueError('OWNER_LEDGER_DUPLICATE_KEY')
            result[key]=value
        return result
    def reject(_):raise ValueError('OWNER_LEDGER_NONFINITE')
    result=json.loads(raw.decode('utf-8'),object_pairs_hook=unique,parse_constant=reject)
    if not isinstance(result,dict):raise Conflict('OWNER_ORIGINAL_LEDGER_RECORD_INVALID')
    return result


def read_registered_checkpoint_original(installed,facts,reader=None):
    """Resolve the fixed checkpoint, not whatever revision the read operation creates.

    The original reader is an existing owner capability, never a CLI field.
    It returns the retained original protected snapshot and its independently
    read projection record. No new archive or reconstructed projection is proof.
    """
    from cu40_next_runtime import digest
    from cu40_next_current import host_projection,validate_projection
    import re
    store=installed.runtime.store
    store.assert_authority()
    saved=store.load()
    pin={'revision':facts['snapshot_revision'],'sha256':facts['snapshot_sha256']}
    if (saved.get('owner_current')!=facts['owner_current'] or saved.get('goal_identity')!=facts['goal_identity']):
        raise Conflict('OWNER_CHECKPOINT_ORIGINAL_SCOPE_MISMATCH')
    if pin=={'revision':saved['revision'],'sha256':digest(saved)}:
        return installed._read_current_snapshot()
    if pin not in saved.get('revision_lineage',[]):raise Conflict('OWNER_CHECKPOINT_ORIGINAL_NOT_ANCESTOR')
    if not callable(reader):raise Conflict('OWNER_CHECKPOINT_ORIGINAL_READER_UNAVAILABLE')
    original=reader(deepcopy(facts))
    if not isinstance(original,dict) or set(original)!={'snapshot','record'}:raise Conflict('OWNER_CHECKPOINT_ORIGINAL_UNAVAILABLE')
    snapshot=original['snapshot'];record=original['record']
    if (not isinstance(snapshot,dict) or not isinstance(record,dict)
            or snapshot.get('revision')!=pin['revision'] or digest(snapshot)!=pin['sha256']
            or snapshot.get('owner_current')!=facts['owner_current'] or snapshot.get('goal_identity')!=facts['goal_identity']):
        raise Conflict('OWNER_CHECKPOINT_ORIGINAL_DIGEST_MISMATCH')
    installed.runtime._validate_snapshot(snapshot)
    projection=validate_projection(record.get('projection'))
    if projection.get('schema')!='cu40-next.current-checkpoint.v2':raise Conflict('OWNER_CHECKPOINT_ORIGINAL_PROJECTION_INVALID')
    # A prior fenced writer is valid only in the same protected namespace and
    # in the epoch proved by the current writer's immutable transfer history.
    epoch=store.binding['writer_epoch']
    for event in saved.get('writer_transfers',[]):
        if pin['revision']<=event['source_revision']:
            epoch=event['from_epoch'];break
    locator={'namespace':store.binding['namespace'],'writer_epoch':epoch,'snapshot_sha256':pin['sha256']}
    if (projection!=host_projection(snapshot,locator) or record.get('revision')!=pin['revision']
            or record.get('snapshot_sha256')!=pin['sha256'] or record.get('protected_store_readback_verified') is not True
            or record.get('dispatch_authorized') is not False or record.get('atomic_writer_verified') is not False
            or not isinstance(record.get('current_body_sha256'),str)
            or not re.fullmatch(r'[a-f0-9]{64}',record['current_body_sha256'])):
        raise Conflict('OWNER_CHECKPOINT_ORIGINAL_PROJECTION_MISMATCH')
    store.assert_authority();latest=store.load()
    if (latest.get('goal_identity')!=saved['goal_identity'] or pin not in latest.get('revision_lineage',[])):
        raise Conflict('OWNER_CHECKPOINT_ORIGINAL_LINEAGE_CHANGED')
    return {'projection':deepcopy(projection),'revision':pin['revision'],'snapshot_sha256':pin['sha256'],
            'current_body_sha256':record['current_body_sha256'],'protected_store_readback_verified':True,
            'atomic_writer_verified':False,'dispatch_authorized':False}


def read_registered_owner_original(action,*,owner_job,session,current,revision,candidate_root,
                                   owner_admission,readback_authorizer,deploy_owner=None,installed=None,checkpoint_original_reader=None):
    """Owner-local, read-only entry to the adopted exact receipt ledgers.

    Supply the already admitted session and independent owner authorization in
    the existing owner process. No external caller supplies a filesystem path,
    a registry entry, a writer epoch, an arbitrary command or a new permission.
    The result is original operation data; it must still traverse the existing
    authenticated private output/readback verifier and independent audit.
    """
    from cu40_next_adapters import owner_readback_spec
    spec=owner_readback_spec(action)
    if spec is None or not callable(owner_admission) or not callable(readback_authorizer):raise Conflict('OWNER_ORIGINAL_READBACK_AUTHORITY_REQUIRED')
    if current.get('issue_url')!=action.get('owner_current'):raise Conflict('OWNER_ORIGINAL_READBACK_SCOPE_MISMATCH')
    read=registered_dev_job_readback(owner_job,session,candidate_root)
    binding=read(current,revision)
    if binding is None or owner_admission(deepcopy(current),revision) is not True or readback_authorizer(deepcopy(action),deepcopy(binding)) is not True:raise Conflict('OWNER_ORIGINAL_READBACK_AUTHORITY_UNVERIFIED')
    facts=spec['facts'];kind=spec['kind']
    if kind=='dev_job_admission':
        result=binding
    elif kind=='dev_job':
        if (facts['session']!=session or facts['base_sha']!=revision or facts['project_item']!=binding['project_item']
                or facts['candidate_binding_sha256']!=binding['candidate_binding_sha256']):raise Conflict('OWNER_ORIGINAL_READBACK_SCOPE_MISMATCH')
        root=Path(owner_job.STATE_DIR);record,_,_=owner_job.state_paths(root,facts['request_id'],session)
        result=_read_owner_private_record(root,record)
        fields=('request_id','session','repository','project_item','base_sha','candidate_binding_sha256')
        if any(result.get(k)!=facts[k] for k in fields):raise Conflict('OWNER_ORIGINAL_RECEIPT_IDENTITY_MISMATCH')
    elif kind=='service_deploy':
        if deploy_owner is None or not _owner_committed_module(owner_job,deploy_owner,'servercore_service_deploy_socket.py'):raise Conflict('OWNER_DEPLOY_MODULE_UNVERIFIED')
        root=Path(deploy_owner.RESULT_DIR);record=deploy_owner.result_path(facts['request_id'])
        result=_read_owner_private_record(root,record)
        if any(result.get(k)!=facts[k] for k in ('request_id','repository','service','source_sha')):raise Conflict('OWNER_ORIGINAL_RECEIPT_IDENTITY_MISMATCH')
    elif kind=='runtime_checkpoint':
        if not isinstance(installed,InstalledRuntime) or installed.owner!=current['issue_url'] or installed.runtime.installed_revision!=revision:raise Conflict('OWNER_INSTALLED_RUNTIME_UNVERIFIED')
        result=read_registered_checkpoint_original(installed,facts,checkpoint_original_reader)
    else:
        # Existing Project placement operation can predate admission. It uses
        # its own verified original; never synthesize it from a registry.
        raise Conflict('OWNER_PLACEMENT_ORIGINAL_REQUIRED')
    if read(current,revision)!=binding or owner_admission(deepcopy(current),revision) is not True or readback_authorizer(deepcopy(action),deepcopy(binding)) is not True:raise Conflict('OWNER_ORIGINAL_READBACK_AUTHORITY_CHANGED')
    return deepcopy(result)

def run_registered_owner_transfer(*,owner_job,session,owner_admission,checkpoint_reader,transfer_kind,**capabilities):
    """Owner-only transfer invocation of the existing InstalledRuntime.

    The transport request must never supply a path, checkpoint bytes or grant.
    The owning launcher supplies its independently established checkpoint reader
    and the already existing transfer_authorizer. This does not resume work.
    """
    if transfer_kind not in ('initial','fenced') or not callable(checkpoint_reader) or not callable(capabilities.get('transfer_authorizer')):
        raise Conflict('REGISTERED_TRANSFER_CAPABILITIES_REQUIRED')
    return run_registered_owner_operation([],owner_job=owner_job,session=session,owner_admission=owner_admission,
        owner_control={'operation':'restore-'+transfer_kind,'checkpoint_reader':checkpoint_reader},**capabilities)


def apply_registered_owner_checkpoint(installed,checkpoint,transfer_kind):
    if not isinstance(checkpoint,dict) or set(checkpoint)!=({'snapshot'} if transfer_kind=='initial' else {'binding','snapshot'}):
        raise Conflict('REGISTERED_TRANSFER_ORIGINAL_UNAVAILABLE')
    if not isinstance(checkpoint['snapshot'],dict) or checkpoint['snapshot'].get('owner_current')!=installed.owner:
        raise Conflict('REGISTERED_TRANSFER_ORIGINAL_SCOPE_MISMATCH')
    if transfer_kind=='initial':return installed.restore_initial_checkpoint(checkpoint['snapshot'])
    return installed.restore_fenced_checkpoint(checkpoint['binding'],checkpoint['snapshot'])
