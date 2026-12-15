"""Protected, single-authority snapshot adapter for owner-installed deployments.

Reuses the candidate's actual flock/replace/fsync CAS. No directory, writer
lease, cross-host fencing, remote Issue permission or backup is provisioned by
this module. The installed authority must independently establish those at the
existing effect boundary. A local lock never establishes cross-host authority.
"""
from copy import deepcopy
import hashlib
import fcntl
import os
from pathlib import Path
import re
from cu40_next_isolated_store import _AtomicFileStore
from cu40_next_runtime import Conflict, digest

HEX64=re.compile(r'[a-f0-9]{64}\Z')
ISSUE=re.compile(r'https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/issues/[1-9][0-9]*\Z')


def local_host_identity():
    # The hash is only an identity comparison, not an authorization credential.
    raw=Path('/etc/machine-id').read_bytes().strip()
    if not re.fullmatch(rb'[a-f0-9]{32}',raw):raise Conflict('LOCAL_HOST_IDENTITY_UNVERIFIED')
    return hashlib.sha256(raw).hexdigest()


class ProtectedStore(_AtomicFileStore):
    isolated_only=False

    def __init__(self,owner_current,authority_reader):
        """Only the trusted installation calls this, never goal/CLI JSON.

        authority_reader obtains the verified *existing* owner's fencing and
        placement record. It returns no credentials. Absence/revocation is
        fatal to new writes; no automated takeover is attempted.
        """
        if not isinstance(owner_current,str) or not ISSUE.fullmatch(owner_current) or not callable(authority_reader):
            raise Conflict('PROTECTED_STORE_AUTHORITY_REQUIRED')
        self.owner_current=owner_current
        self.authority_reader=authority_reader
        self.binding=self._read_authority()
        super().__init__(self.binding['root'])
        self._check_root()
        if self.identity!=(self.binding['root_device'],self.binding['root_inode']):
            raise Conflict('PROTECTED_STORE_PLACEMENT_CHANGED')
        if (self.root/'.cu40-next-test-only').exists():raise Conflict('FIXTURE_ROOT_NOT_PRODUCTION')

    @classmethod
    def read_frozen_original(cls, binding, *, snapshot_sha256, snapshot_revision, goal_identity):
        """Read the actual existing old Writer snapshot without acquiring a new Writer.

        Only the trusted owner selects the original binding and immutable pin.
        This read never creates a lock, grants fencing, or authorizes transfer.
        The destination still uses its existing transfer_authorizer and Current.
        """
        keys={'owner_current','project_item_id','mutation_owner','change_unit','root','root_device','root_inode','host_identity','namespace','writer_epoch','authority_evidence'}
        if (not isinstance(binding,dict) or set(binding)!=keys or not ISSUE.fullmatch(str(binding.get('owner_current','')))
                or not all(isinstance(binding[k],str) and binding[k].strip() for k in ('project_item_id','mutation_owner','change_unit'))
                or not isinstance(binding['root'],str) or not Path(binding['root']).is_absolute()
                or binding['host_identity']!=local_host_identity()
                or not isinstance(binding['namespace'],str) or not HEX64.fullmatch(binding['namespace'])
                or not isinstance(binding['authority_evidence'],str) or not binding['authority_evidence'].startswith('https://')
                or any(type(binding[k]) is not int or binding[k]<0 for k in ('root_device','root_inode','writer_epoch'))
                or not isinstance(snapshot_sha256,str) or not HEX64.fullmatch(snapshot_sha256)
                or not isinstance(goal_identity,str) or not HEX64.fullmatch(goal_identity)
                or type(snapshot_revision) is not int or snapshot_revision<0):
            raise Conflict('FROZEN_ORIGINAL_LOCATOR_INVALID')
        source=_AtomicFileStore(binding['root'])
        source._check_root()
        if (source.identity!=(binding['root_device'],binding['root_inode']) or (source.root/'.cu40-next-test-only').exists()):
            raise Conflict('FROZEN_ORIGINAL_PLACEMENT_UNVERIFIED')
        data=source._read_envelope()
        if (not isinstance(data,dict) or set(data)!={'schema','authority_sha256','snapshot_sha256','snapshot'}
                or data['schema']!='cu40-next.protected-store.v1' or data['authority_sha256']!=digest(binding)
                or data['snapshot_sha256']!=snapshot_sha256 or not isinstance(data['snapshot'],dict)
                or digest(data['snapshot'])!=snapshot_sha256):
            raise Conflict('FROZEN_ORIGINAL_DIGEST_UNVERIFIED')
        saved=data['snapshot']
        if (saved.get('snapshot_schema')!='cu40-next.snapshot.v2' or saved.get('owner_current')!=binding['owner_current']
                or saved.get('phase')!='MASTER_PAUSED' or saved.get('goal_identity')!=goal_identity
                or saved.get('revision')!=snapshot_revision or source._read_envelope()!=data):
            raise Conflict('FROZEN_ORIGINAL_SCOPE_OR_STATE_UNVERIFIED')
        return {'binding':deepcopy(binding),'snapshot':deepcopy(saved)}

    def _read_authority(self):
        record=self.authority_reader(self.owner_current)
        keys={'owner_current','project_item_id','mutation_owner','change_unit','root','root_device','root_inode','host_identity','namespace','writer_epoch','authority_evidence'}
        if (not isinstance(record,dict) or set(record)!=keys or record['owner_current']!=self.owner_current
                or not all(isinstance(record[k],str) and record[k].strip() for k in ('project_item_id','mutation_owner','change_unit'))
                or not isinstance(record['root'],str) or not Path(record['root']).is_absolute()
                or any(type(record[k]) is not int or record[k]<0 for k in ('root_device','root_inode','writer_epoch'))
                or not isinstance(record['namespace'],str) or not HEX64.fullmatch(record['namespace'])
                or record['host_identity']!=local_host_identity()
                or not isinstance(record['authority_evidence'],str) or not record['authority_evidence'].startswith('https://')):
            raise Conflict('PROTECTED_SINGLE_WRITER_AUTHORITY_UNVERIFIED')
        return deepcopy(record)

    def assert_authority(self):
        self._check_root()
        if self._read_authority()!=self.binding:
            raise Conflict('PROTECTED_SINGLE_WRITER_AUTHORITY_CHANGED')

    def _encode(self,value):
        return {'schema':'cu40-next.protected-store.v1','authority_sha256':digest(self.binding),
                'snapshot_sha256':digest(value),'snapshot':value}

    def _decode(self,data):
        if (set(data)!={'schema','authority_sha256','snapshot_sha256','snapshot'}
                or data['schema']!='cu40-next.protected-store.v1'
                or data['authority_sha256']!=digest(self.binding)
                or not isinstance(data['snapshot'],dict)
                or data['snapshot_sha256']!=digest(data['snapshot'])):
            raise Conflict('PROTECTED_STATE_AUTHORITY_OR_DIGEST_MISMATCH')
        snapshot=data['snapshot']
        if snapshot.get('owner_current')!=self.owner_current:
            raise Conflict('PROTECTED_STATE_OWNER_MISMATCH')
        return snapshot

    def _validate_update(self,previous,value):
        self.assert_authority()
        if value.get('owner_current')!=self.owner_current or value.get('snapshot_schema')!='cu40-next.snapshot.v2':
            raise Conflict('PROTECTED_STATE_SCOPE_INVALID')
        for k in ('goal_identity','goal_digest'):
            if not isinstance(value.get(k),str) or not HEX64.fullmatch(value[k]):raise Conflict('PROTECTED_STATE_GOAL_INVALID')
            if previous and previous[k]!=value[k]:raise Conflict('PROTECTED_STATE_GOAL_CHANGED')
        if previous and value.get('revision_lineage')!=[*previous.get('revision_lineage',[]),{'revision':previous['revision'],'sha256':digest(previous)}]:
            raise Conflict('PROTECTED_STATE_LINEAGE_INVALID')
        if not previous and value.get('revision_lineage')!=[]:raise Conflict('PROTECTED_STATE_INITIAL_LINEAGE_INVALID')
        if value.get('writer_transfers',[])!=previous.get('writer_transfers',[]):raise Conflict('PROTECTED_TRANSFER_HISTORY_IMMUTABLE')
        # The release floor is part of the durable fence, not caller metadata.
        # Legacy states without a floor cannot use degraded continuation.
        key='projection_release_floor'
        floor=value.get(key)
        if key in value and (type(floor) is not int or not 0<=floor<=value['revision']):
            raise Conflict('PROTECTED_PROJECTION_RELEASE_FLOOR_INVALID')
        if not previous:
            if key in value and (floor!=0 or value.get('phase')!='ACTIVE'):
                raise Conflict('PROTECTED_PROJECTION_RELEASE_FLOOR_INVALID')
        elif key in previous or key in value:
            if value.get('phase')=='ACTIVE' and previous.get('phase')!='ACTIVE':
                if floor!=value['revision']:
                    raise Conflict('PROTECTED_PROJECTION_RELEASE_FLOOR_INVALID')
            elif key not in value or floor!=previous.get(key):
                raise Conflict('PROTECTED_PROJECTION_RELEASE_FLOOR_INVALID')


    def _before_replace(self):
        self.assert_authority()

    def restore_initial_checkpoint(self,source_snapshot,*,authorize,validate_snapshot):
        """Admit an original isolated checkpoint into an empty protected writer.

        The same installation transfer authority verifies the original paused
        checkpoint, drained/fenced source, destination and exact digest. This
        does not manufacture an earlier protected binding for an isolated store.
        No dispatch or resume occurs; the existing Current projection and
        normal resume authority remain mandatory at the installed entry.
        """
        if not callable(authorize) or not callable(validate_snapshot):
            raise Conflict('TRANSFER_AUTHORITY_REQUIRED')
        source=deepcopy(source_snapshot)
        validate_snapshot(deepcopy(source))
        if source.get('phase')!='MASTER_PAUSED':raise Conflict('TRANSFER_REQUIRES_PAUSED_SOURCE')
        if source.get('owner_current')!=self.owner_current or source.get('writer_transfers'):
            raise Conflict('INITIAL_CHECKPOINT_SCOPE_INVALID')
        lineage=source.get('revision_lineage')
        if (not isinstance(lineage,list) or any(not isinstance(x,dict) or set(x)!={'revision','sha256'} or type(x['revision']) is not int or not HEX64.fullmatch(str(x['sha256'])) for x in lineage)
                or [x['revision'] for x in lineage]!=list(range(source['revision']))):
            raise Conflict('TRANSFER_SOURCE_LINEAGE_INVALID')
        proposal={'old_binding':None,'new_binding':deepcopy(self.binding),
                  'source_sha256':digest(source),'source_revision':source['revision'],
                  'goal_identity':source['goal_identity'],'pending_sha256':digest(source['turn'].get('pending_actions',{})),
                  'destination_envelope_sha256':None,'result_sha256':digest(source)}
        with self._locked() as handle:
            fcntl.flock(handle,fcntl.LOCK_EX);self.assert_authority()
            raw=self._read_envelope()
            if raw is not None:
                if raw==self._encode(source):return deepcopy(source)
                raise Conflict('INITIAL_CHECKPOINT_DESTINATION_NOT_EMPTY')
            if authorize(deepcopy(proposal)) is not True:
                raise Conflict('TRANSFER_FENCE_OR_ORIGINAL_UNVERIFIED')
            self.assert_authority();self._write_locked(source)
            if self._read()!=source:raise Conflict('TRANSFER_READBACK_MISMATCH')
        return deepcopy(source)

    def restore_fenced_checkpoint(self,source_binding,source_snapshot,*,authorize,validate_snapshot):
        """Owner-only transfer/rollback. No auto takeover or CLI-supplied grant.

        authorize independently reads the frozen original, global fencing,
        drained old writer (including workers), target admission and exact
        destination checkpoint. It must attest the entire proposal, not just
        an epoch. Both host roots and any old pending operation IDs remain intact.
        """
        if not callable(authorize) or not callable(validate_snapshot):raise Conflict('TRANSFER_AUTHORITY_REQUIRED')
        old=deepcopy(source_binding);source=deepcopy(source_snapshot)
        keys=('owner_current','project_item_id','mutation_owner','change_unit','namespace')
        if (not isinstance(old,dict) or set(old)!=set(self.binding) or any(old[k]!=self.binding[k] for k in keys)
                or type(old['writer_epoch']) is not int or old['writer_epoch']<0
                or self.binding['writer_epoch']!=old['writer_epoch']+1):
            raise Conflict('TRANSFER_OWNER_OR_EPOCH_INVALID')
        validate_snapshot(deepcopy(source))
        if source.get('phase')!='MASTER_PAUSED':raise Conflict('TRANSFER_REQUIRES_PAUSED_SOURCE')
        if source.get('owner_current')!=self.owner_current:raise Conflict('TRANSFER_SOURCE_OWNER_INVALID')
        lineage=source.get('revision_lineage')
        if (not isinstance(lineage,list) or any(not isinstance(x,dict) or set(x)!={'revision','sha256'} or type(x['revision']) is not int or not HEX64.fullmatch(str(x['sha256'])) for x in lineage)
                or [x['revision'] for x in lineage]!=list(range(source['revision']))):raise Conflict('TRANSFER_SOURCE_LINEAGE_INVALID')
        transfers=source.get('writer_transfers',[])
        if transfers and (transfers[-1]['to_epoch']!=old['writer_epoch'] or transfers[-1]['to_binding_sha256']!=digest(old)):
            raise Conflict('TRANSFER_SOURCE_BINDING_HISTORY_INVALID')
        event={'from_epoch':old['writer_epoch'],'to_epoch':self.binding['writer_epoch'],
               'from_binding_sha256':digest(old),'to_binding_sha256':digest(self.binding),
               'source_revision':source['revision'],'source_sha256':digest(source),
               'pending_sha256':digest(source['turn'].get('pending_actions',{}))}
        value=deepcopy(source);value['revision']+=1
        value['revision_lineage'].append({'revision':source['revision'],'sha256':digest(source)})
        value.setdefault('writer_transfers',[]).append(event)
        validate_snapshot(deepcopy(value))
        with self._locked() as handle:
            fcntl.flock(handle,fcntl.LOCK_EX);self.assert_authority()
            raw=self._read_envelope()
            if raw==self._encode(value):return deepcopy(value)
            if raw is not None:
                # Rollback may replace only the original, provable ancestor.
                prior=raw.get('snapshot')
                if (set(raw)!={'schema','authority_sha256','snapshot_sha256','snapshot'} or raw['schema']!='cu40-next.protected-store.v1'
                        or not isinstance(prior,dict) or raw['snapshot_sha256']!=digest(prior)
                        or prior.get('owner_current')!=self.owner_current or prior.get('goal_identity')!=source['goal_identity']
                        or prior.get('goal_digest')!=source['goal_digest']
                        or {'revision':prior.get('revision'),'sha256':digest(prior)} not in value['revision_lineage']):
                    raise Conflict('TRANSFER_DESTINATION_NOT_ANCESTOR')
                validate_snapshot(deepcopy(prior))
            proposal={'old_binding':old,'new_binding':deepcopy(self.binding),'source_sha256':digest(source),
                      'source_revision':source['revision'],'goal_identity':source['goal_identity'],
                      'pending_sha256':event['pending_sha256'],'destination_envelope_sha256':digest(raw) if raw is not None else None,
                      'result_sha256':digest(value)}
            # The owner must prove external fencing and source authenticity.
            # A boolean in a request or a local lock cannot prove either.
            if authorize(deepcopy(proposal)) is not True:raise Conflict('TRANSFER_FENCE_OR_ORIGINAL_UNVERIFIED')
            self.assert_authority();self._write_locked(value)
            if self._read()!=value:raise Conflict('TRANSFER_READBACK_MISMATCH')
        return deepcopy(value)

    def locator(self,snapshot):
        """Public-safe opaque locator; never a path or raw state."""
        if snapshot.get('owner_current')!=self.owner_current:raise Conflict('PROTECTED_STATE_OWNER_MISMATCH')
        return {'namespace':self.binding['namespace'],'writer_epoch':self.binding['writer_epoch'],
                'snapshot_sha256':digest(snapshot)}

    def active_projection_ancestor(self,snapshot,current,projection_authorizer):
        """Read-only evidence of an already published active Goal under this fence."""
        from cu40_next_current import host_projection,read_projection
        self.assert_authority()
        if (self.load()!=snapshot or snapshot.get('phase')!='ACTIVE'
                or type(snapshot.get('projection_release_floor')) is not int
                or not 0<=snapshot['projection_release_floor']<=snapshot['revision']
                or not isinstance(current,dict) or current.get('issue_url')!=self.owner_current
                or current.get('item_id')!=self.binding['project_item_id']
                or not isinstance(current.get('current_body'),str)
                or hashlib.sha256(current['current_body'].encode()).hexdigest()!=current.get('current_body_sha256')):
            return False
        prior=read_projection(current['current_body'])
        proposed=host_projection(snapshot,self.locator(snapshot))
        if (not prior or prior.get('schema')!=proposed['schema'] or prior.get('phase')!='ACTIVE'
                or any(prior.get(k)!=proposed[k] for k in ('owner_current','goal_identity','goal_digest','mapping_digest'))
                or any(prior['host_state'][k]!=proposed['host_state'][k] for k in ('namespace','writer_epoch'))
                or not snapshot['projection_release_floor']<=prior['revision']<=snapshot['revision']
                or (prior!=proposed and {'revision':prior['revision'],'sha256':prior['snapshot_sha256']} not in snapshot.get('revision_lineage',[]))):
            return False
        return (projection_authorizer(deepcopy(self.binding),deepcopy(current),deepcopy(proposed)) is True
                and self.load()==snapshot)

    def reconcile_current(self,read_current,write_projection,projection_authorizer):
        """Serialize snapshot/projection, verify lineage and read back first.

        write_projection is the admitted sole writer of this Current projection
        field. It must preserve unrelated body text and reject changed expected
        body hash. This is NOT a remote Issue REST CAS and may not be enabled
        without separately verified exclusive projection ownership.
        """
        from cu40_next_current import host_projection, read_projection, replace_host_projection
        # Serialize only projection writers. The committed snapshot is immutable
        # for this publication; other independent workers can advance state.
        key='next-'+digest(['current-projection',self.owner_current,self.binding['namespace']])[:32]
        with self.operation_lock(key) as held:
            if not held:raise Conflict('CURRENT_PROJECTION_IN_PROGRESS')
            self.assert_authority();snapshot=self.load()
            if not snapshot:raise Conflict('STATE_NOT_INITIALIZED')
            projection=host_projection(snapshot,self.locator(snapshot))
            def read():
                current=read_current(self.owner_current)
                if (not isinstance(current,dict) or current.get('issue_url')!=self.owner_current
                        or not isinstance(current.get('current_body'),str)
                        or hashlib.sha256(current['current_body'].encode()).hexdigest()!=current.get('current_body_sha256')
                        or current.get('item_id')!=self.binding['project_item_id']):
                    raise Conflict('CURRENT_READBACK_UNVERIFIED')
                return current
            current=read()
            prior=read_projection(current['current_body'])
            if prior==projection:return {'projection':projection,'published':False,'readback_verified':True}
            if projection_authorizer(deepcopy(self.binding),deepcopy(current),deepcopy(projection)) is not True:
                raise Conflict('CURRENT_PROJECTION_EXCLUSIVE_WRITER_UNVERIFIED')
            proposal=replace_host_projection(current['current_body'],current['current_body_sha256'],projection,snapshot,verified_transfer_binding=digest(self.binding))
            self.assert_authority()
            # A lost response is not a reason to resend here. Recovery calls
            # this method again and first reads the exact existing projection.
            write_projection(self.owner_current,current['item_id'],current['current_body_sha256'],proposal['proposed_body'])
            final=read()
            if final['item_id']!=current['item_id'] or final['current_body']!=proposal['proposed_body']:
                raise Conflict('CURRENT_PROJECTION_READBACK_MISMATCH')
            return {'projection':projection,'published':True,'readback_verified':True}
