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
    verify_adopted_source_tree, adopted_components, live_read_only_routes, host_contract_reader)
from cu40_next_host_packet import github_request_publish, prepared_host_verifier
from cu40_next_current import recover_current, github_issue_projection_writer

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


def registered_dev_job_admission(owner_job,session,candidate_root):
    """Bind the owner process to the committed PR450 checkout admission.

    This is only checkout/session authority, never protected-store, dispatch,
    projection or acceptance authority. The trusted owner must still supply
    those existing independent capabilities to InstalledRuntime.
    """
    candidate_root=Path(candidate_root)
    def admitted(current,revision):
        try:
            parent=Path(owner_job.ROOT)
            source=parent/'scripts/servercore_dev_job_socket.py'
            if (parent.resolve(strict=True)!=parent or source.resolve(strict=True)!=source
                    or Path(owner_job.__file__).resolve(strict=True)!=source):return False
            def git(*args):
                return subprocess.run(['git','-C',str(parent),*args],check=True,capture_output=True,timeout=10).stdout
            if (Path(git('rev-parse','--show-toplevel').decode().strip())!=parent
                    or git('symbolic-ref','--short','HEAD').strip()!=b'main'
                    or git('config','--get','remote.origin.url').decode().strip() not in
                    ('https://github.com/G-ACE-inc/server-core','https://github.com/G-ACE-inc/server-core.git','git@github.com:G-ACE-inc/server-core.git')
                    or git('show','HEAD:scripts/servercore_dev_job_socket.py')!=source.read_bytes()):return False
            repository='G-ACE-inc/server-core'
            policy=owner_job.load_policy(parent)
            entry=policy['registered_repositories'][repository]
            selected=owner_job.select_registered_checkout(repository,entry,{'expected_sha':revision,'session':session},policy)
            fields=current['fields']
            if (not selected.get('candidate_binding_sha256') or selected.get('candidate_primary_root')!=str(parent)
                    or selected['expected_sha']!=revision or session not in selected['sessions']
                    or selected['owner_current']!=current['issue_url'] or selected['project_item']!=current['item_id']
                    or selected['mutation_owner']!=fields['Mutation Owner'] or selected['change_unit']!=fields['Change Unit']):return False
            root=owner_job.check_registered_root(selected,parent)
            if root!=candidate_root or root.resolve(strict=True)!=root:return False
            owner_job.verify_candidate_origin(root,repository,selected)
            owner_job.check_head(root,selected,revision)
            return True
        except Exception:
            return False
    return admitted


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
                 contabo_writer_read=None,transfer_authorizer=None,evidence_refreshers=None,continuation_planner=None,continuation_catalog_reader=None,source_hashes_reader=None,project_changed_condition_reader=None,project_placement_reader=None,work_receipt_reader=None,workers=4,budget_seconds=20):
        self.owner=owner_current
        self._transfer_authorizer=transfer_authorizer
        self.manifest=deepcopy(manifest)
        if not all(callable(x) for x in (store_authority_reader,owner_admission,route_authorizer,projection_authorizer)):
            raise Conflict('INSTALLED_EFFECT_OWNER_CAPABILITIES_REQUIRED')
        verified=verify_adopted_manifest_authority(self.manifest)
        root=verify_adopted_source_tree(source_root,verified['blobs'])
        revision=candidate_revision()
        sys.path.insert(0,str(root))
        planner,gate,*_=adopted_components()
        for name in ('scripts.github_project_chat_turn_gate','scripts.chat_cu_continuation'):
            if Path(sys.modules[name].__file__).resolve()!=root/(name.replace('.','/')+'.py'):
                raise Conflict('PINNED_IMPORT_ORIGIN_MISMATCH')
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
        routes,recoverers=live_read_only_routes(include_recovery=True,contabo_writer_read=contabo_writer_read)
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
        if continuation_catalog_reader is not None:
            if continuation_planner is not None:raise Conflict('CONTINUATION_PLANNER_CONFLICT')
            from cu40_next_adapters import reviewed_continuation_catalog
            continuation_planner=reviewed_continuation_catalog(continuation_catalog_reader)
        self.runtime=Runtime(store,owner_current,planner,routes,gate=gate,
                    verifiers=all_verifiers,acceptance_verifiers=acceptance_verifiers,
                    host_recoverers=recoverers,host_sender=github_request_publish,current_host_contract_reader=host_contract_reader(),
                    route_authorizer=route_authorizer,resume_authorizer=resume_authorizer,
                    production_admission=admission,formal_audit=formal_audit,
                    trial_verifier=trial_verifier,release_verifier=release_verifier,
                    installed_revision=revision,evidence_refreshers=refreshers,continuation_planner=continuation_planner,source_hashes_reader=source_hashes_reader,work_receipt_reader=work_receipt_reader,workers=workers,budget_seconds=budget_seconds)

    @classmethod
    def from_registered_dev_job(cls,*,owner_job,session,owner_admission,**capabilities):
        """Owner-process entry; never invoke this from the untrusted sandbox.

        The existing PR450 registry is an additional condition, not a grant of
        the independent writer or effect authority supplied by the owner.
        """
        if not callable(owner_admission):raise Conflict('INSTALLED_EFFECT_OWNER_CAPABILITIES_REQUIRED')
        check=registered_dev_job_admission(owner_job,session,Path(__file__).resolve().parent.parent)
        def admission(current,revision):
            return check(current,revision) and owner_admission(current,revision) is True
        return cls(owner_admission=admission,**capabilities)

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
        root=verify_adopted_source_tree(source_root,verified['blobs']); revision=candidate_revision()
        sys.path.insert(0,str(root)); planner,gate,*_=adopted_components()
        for name in ('scripts.github_project_chat_turn_gate','scripts.chat_cu_continuation'):
            if Path(sys.modules[name].__file__).resolve()!=root/(name.replace('.','/')+'.py'):
                raise Conflict('PINNED_IMPORT_ORIGIN_MISMATCH')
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
