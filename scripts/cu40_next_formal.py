"""Formal acceptance evaluator, separate from isolated mission completion.

Canonical inventory and proof readers are installed by the authorized owning
runtime. Neither GPT input nor a snapshot's self-reported verdict is authority.
No canonical inventory is bundled: the approved original twelve remain missing.
"""
from copy import deepcopy
from datetime import datetime,timezone
import re,time
from cu40_next_runtime import Conflict,Observation,digest

GROUP_COUNTS={'additional_acceptance':15,'formal_verification':15,'prior_rules':9,'prior_acceptance':12,'residual_requirements':8,'cumulative_requirements':None}
HEX64=re.compile(r'[a-f0-9]{64}\Z')

def _active_phase_role(snapshot,name):
    from cu40_next_adapters import owner_product_pair_role
    role=owner_product_pair_role(snapshot,name)
    if role is None:return None
    stage={'acceptance-audit':'AUDIT_OBSERVATION','formal-gate':'AUDIT_OBSERVATION',
           'adoption':'MASTER_ADOPTION','cutover':'POST_CUTOVER'}.get(role[0])
    return (stage,role[1],role[2]) if stage is not None else None


def pre_adoption_requirement_scope(snapshot,action_name,requirement_id):
    """Return the full linked set and explicit stage exclusions, never a pass.

    All actual linked work remains required, including independent branches and
    T25 canary evidence. A new scope must be independently approved by the
    existing criterion binding authorizer before its semantic verifier runs.
    """
    role=_active_phase_role(snapshot,action_name)
    if role is None or role[0] not in ('AUDIT_OBSERVATION','MASTER_ADOPTION') or snapshot.get('phase')!='ACTIVE':
        raise Conflict('PRE_ADOPTION_AUDIT_SCOPE_INVALID')
    goal=snapshot['goal'];actions=goal['actions']
    definition=goal['requirements'].get(requirement_id)
    if definition is None:raise Conflict('FORMAL_REQUIREMENT_VERIFIER_UNAVAILABLE')
    linked,full_digest=__import__('cu40_next_runtime').Runtime._requirement_applicability(snapshot,requirement_id,definition)
    closure=set();pending=list(actions[action_name].get('depends_on',[]))
    while pending:
        n=pending.pop()
        if n in closure:continue
        if n==action_name or n not in actions:raise Conflict('PRE_ADOPTION_DEPENDENCY_INVALID')
        closure.add(n);pending.extend(actions[n].get('depends_on',[]))
    retired={n for e in snapshot.get('mapping_history',[]) for n in e.get('retired',[])}
    if closure & retired:raise Conflict('PRE_ADOPTION_DEPENDENCY_RETIRED')
    deferred_roles={'MASTER_ADOPTION','POST_CUTOVER'}
    if role[0]=='AUDIT_OBSERVATION':deferred_roles.add('AUDIT_OBSERVATION')
    deferred={n:_active_phase_role(snapshot,n)[0] for n in sorted(linked)
              if _active_phase_role(snapshot,n) is not None and _active_phase_role(snapshot,n)[0] in deferred_roles}
    required=sorted(linked-set(deferred))
    observations=snapshot.get('observations',{});intents=snapshot.get('intents',{})
    complete=set(snapshot.get('turn',{}).get('completed_actions',[]))
    missing=[n for n in required if n not in complete or observations.get(n,{}).get('kind')!='OBSERVED'
             or not intents.get(n,{}).get('id') or intents[n].get('state')!='OBSERVED'
             or observations[n].get('id')!=intents[n]['id'] or intents[n].get('payload_digest')!=digest(actions[n])]
    return {'requirement_id':requirement_id,'audit_action':action_name,'goal_identity':snapshot['goal_identity'],
        'mapping_digest':snapshot['mapping_digest'],'full_applicability_sha256':full_digest,
        'linked_actions':sorted(linked),'required_actions':required,'deferred_actions':deferred,
        'outside_dependency_closure':sorted(set(required)-closure),'missing_actual_actions':missing,
        'actual_evidence_sha256':digest({n:{'mapping':actions[n],'observation':observations.get(n)} for n in required})}


class FormalAudit:
    def __init__(self,inventory_reader,inventory_authorizer,verifiers,*,pre_adoption_verifiers=None,expected_inventory_reader=None,canonical_api_read=None):
        self.inventory_reader=inventory_reader
        self.inventory_authorizer=inventory_authorizer
        self.verifiers=dict(verifiers)
        self._pre_adoption_verifiers=dict(pre_adoption_verifiers or {})
        self.expected_inventory_reader=expected_inventory_reader
        self._canonical_api_read=canonical_api_read

    def _read_inventory(self,raw,snapshot,*,partial=False,original_cache=None):
        if not isinstance(raw,dict) or set(raw)!={'owner_current','groups'} or raw['owner_current']!=snapshot['owner_current'] or not isinstance(raw['groups'],dict) or set(raw['groups'])!=set(GROUP_COUNTS):raise Conflict('FORMAL_CANONICAL_INVENTORY_MISSING')
        result={}
        for group,n in GROUP_COUNTS.items():
            rows=raw['groups'][group]
            partial_legacy=partial and group in ('prior_acceptance','residual_requirements','cumulative_requirements')
            if (not isinstance(rows,list) or (partial_legacy and n is not None and len(rows)>n)
                    or (not partial_legacy and (not rows or (n is not None and len(rows)!=n)))):
                raise Conflict('FORMAL_CANONICAL_COUNT_MISMATCH:'+group)
            identifiers=set()
            for r in rows:
                if (not isinstance(r,dict) or set(r)!={'id','source','approved_text_sha256'} or not isinstance(r['id'],str) or not r['id'] or ':' in r['id']
                    or r['id'] in identifiers or not isinstance(r['source'],str) or not r['source'].startswith('https://') or not HEX64.fullmatch(str(r['approved_text_sha256']))):raise Conflict('FORMAL_CANONICAL_ITEM_INVALID:'+group)
                identifiers.add(r['id']);result[group+':'+r['id']]=deepcopy(r)
            if group=='additional_acceptance' and identifiers!={f'A{i:02}' for i in range(1,16)}:raise Conflict('FORMAL_ACCEPTANCE_IDS_INVALID')
            if group=='formal_verification' and identifiers!={f'V{i:02}' for i in range(1,16)}:raise Conflict('FORMAL_VERIFICATION_IDS_INVALID')
        if self.inventory_authorizer(deepcopy(raw),deepcopy(snapshot)) is not True:raise Conflict('FORMAL_CANONICAL_AUTHORITY_UNVERIFIED')
        if self._canonical_api_read is not None:
            import hashlib
            try:
                for row in result.values():
                    actual=canonical_condition_text(row['source'],self._canonical_api_read,original_cache)
                    if hashlib.sha256(actual).hexdigest()!=row['approved_text_sha256']:
                        raise Conflict('FORMAL_CANONICAL_AUTHORITY_UNVERIFIED')
            except (OSError,RuntimeError,ValueError,KeyError,TypeError):
                raise Conflict('FORMAL_CANONICAL_AUTHORITY_UNVERIFIED') from None
        return result

    def inventory(self,snapshot,*,partial=False,with_missing=False):
        original_cache={}
        inventory=self._read_inventory(self.inventory_reader(deepcopy(snapshot)),snapshot,partial=partial,original_cache=original_cache)
        expected=None
        # The available rows cannot prove their own completeness. The owner
        # supplies a separately sourced complete inventory under the existing
        # authority and original-text checks.
        if self.expected_inventory_reader is not None:
            expected_raw=self.expected_inventory_reader(deepcopy(snapshot))
            if expected_raw is not None:
                expected=self._read_inventory(expected_raw,snapshot,original_cache=original_cache)
                if any(expected.get(key)!=row for key,row in inventory.items()):
                    raise Conflict('FORMAL_CANONICAL_EXPECTED_INVENTORY_MISMATCH')
        missing=self.missing_inventory(inventory,expected)
        if not partial:
            if expected is None:
                raise Conflict('FORMAL_CANONICAL_EXPECTED_INVENTORY_UNAVAILABLE')
            if set(inventory)!=set(expected):
                raise Conflict('FORMAL_CANONICAL_EXPECTED_INVENTORY_INCOMPLETE')
        return (inventory,missing) if with_missing else inventory

    @staticmethod
    def missing_inventory(inventory,expected=None):
        if expected is not None:
            return {g:sum(k.startswith(g+':') for k in set(expected)-set(inventory)) for g in GROUP_COUNTS}
        counts={g:sum(k.startswith(g+':') for k in inventory) for g in GROUP_COUNTS}
        return {g:(n-counts[g] if n is not None else None) for g,n in GROUP_COUNTS.items()}

    @staticmethod
    def binding(snapshot):
        return digest({k:snapshot[k] for k in ('owner_current','goal_identity','goal_digest','mapping_digest','acceptance_evidence','observations')})

    def audit(self,snapshot,deadline=None):
        inventory=self.inventory(snapshot)
        if set(self.verifiers)!=set(inventory):raise Conflict('FORMAL_INDEPENDENT_VERIFIER_INVENTORY_INCOMPLETE')
        proofs={};missing=[]
        for key,requirement in inventory.items():
            if deadline is not None and time.monotonic()>=deadline:raise Conflict('FORMAL_AUDIT_BUDGET_EXHAUSTED')
            try:out=self.verifiers[key](deepcopy(requirement),deepcopy(snapshot),deadline)
            except Exception:out=None
            if not isinstance(out,Observation) or out.kind!='OBSERVED' or not isinstance(out.evidence,str) or not out.evidence or not isinstance(out.revision,str) or not out.revision:
                missing.append(key);continue
            proofs[key]={'condition_sha256':digest(requirement),'evidence':out.evidence,'revision':out.revision}
        if missing:raise Conflict('FORMAL_CONDITIONS_UNVERIFIED:'+','.join(missing))
        return {'inventory_sha256':digest(inventory),'binding_sha256':self.binding(snapshot),'evaluated_revision':snapshot.get('revision'),'proofs':proofs,'verified_at':datetime.now(timezone.utc).isoformat()}

    def audit_progress(self,snapshot,deadline=None):
        """Evaluate approved available originals without granting adoption.

        Missing legacy originals remain explicit; full audit still requires all.
        Every available condition still needs canonical approval and independent
        semantic evidence. The strict full audit and final proof are unchanged.
        """
        inventory,missing_inventory=self.inventory(snapshot,partial=True,with_missing=True);proofs={};unverified={}
        for key,condition in inventory.items():
            if deadline is not None and time.monotonic()>=deadline:
                unverified[key]='BUDGET_EXHAUSTED';continue
            verify=self.verifiers.get(key)
            if not callable(verify):unverified[key]='VERIFIER_UNAVAILABLE';continue
            try:out=verify(deepcopy(condition),deepcopy(snapshot),deadline)
            except Exception:out=None
            if (not isinstance(out,Observation) or out.kind!='OBSERVED' or not isinstance(out.evidence,str)
                    or not out.evidence or not isinstance(out.revision,str) or not out.revision):
                unverified[key]='INDEPENDENT_CONDITION_UNVERIFIED';continue
            proofs[key]={'condition_sha256':digest(condition),'evidence':out.evidence,'revision':out.revision}
        missing=GROUP_COUNTS['prior_acceptance']-sum(k.startswith('prior_acceptance:') for k in inventory)
        return {'kind':'FORMAL_INDEPENDENT_PROGRESS_ONLY','inventory_sha256':digest(inventory),
            'binding_sha256':self.binding(snapshot),'evaluated_revision':snapshot['revision'],
            'verified_conditions':proofs,'unverified_conditions':unverified,'missing_prior_acceptance_count':missing,
            'missing_inventory_counts':missing_inventory,
            'formal_accepted':False,'adoption_authorized':False}

    def audit_pre_adoption(self,snapshot,action_name,deadline=None):
        """Scoped evidence progress; never write acceptance status or adopt."""
        role=_active_phase_role(snapshot,action_name)
        if role is None or role[0] not in ('AUDIT_OBSERVATION','MASTER_ADOPTION') or snapshot.get('phase')!='ACTIVE':
            raise Conflict('PRE_ADOPTION_AUDIT_SCOPE_INVALID')
        inventory,missing_inventory=self.inventory(snapshot,partial=True,with_missing=True);proofs={};unverified={};scopes={}
        for key,condition in inventory.items():
            if deadline is not None and time.monotonic()>=deadline:
                unverified[key]='BUDGET_EXHAUSTED';continue
            verify=self._pre_adoption_verifiers.get(key)
            if not callable(verify):unverified[key]='VERIFIER_UNAVAILABLE';continue
            try:out,scope=verify(deepcopy(condition),deepcopy(snapshot),deadline,action_name)
            except Exception:out,scope=None,None
            if scope is not None:scopes[key]=scope
            if (not isinstance(out,Observation) or out.kind!='OBSERVED' or not out.evidence or not out.revision):
                unverified[key]=out.detail if isinstance(out,Observation) else 'INDEPENDENT_CONDITION_UNVERIFIED';continue
            proofs[key]={'condition_sha256':digest(condition),'evidence':out.evidence,'revision':out.revision,
                         'scope_sha256':digest(scope)}
        return {'kind':'PRE_ADOPTION_EVIDENCE_PROGRESS_ONLY','audit_action':action_name,'inventory_sha256':digest(inventory),
            'binding_sha256':self.binding(snapshot),'evaluated_revision':snapshot['revision'],'verified_conditions':proofs,
            'unverified_conditions':unverified,'criterion_scopes':scopes,
            'missing_prior_acceptance_count':GROUP_COUNTS['prior_acceptance']-sum(k.startswith('prior_acceptance:') for k in inventory),
            'missing_inventory_counts':missing_inventory,
            'formal_accepted':False,'adoption_authorized':False}

    def adoption_readiness(self,snapshot,action_name,deadline=None):
        """T26 prerequisites, not an adoption decision or execution authority.

        Read complete canonical inventory and independent semantic verifiers;
        only actual adoption/cutover work may remain. Missing historical
        acceptance, trial or canary evidence cannot be hidden by phase deferral.
        """
        from cu40_next_adapters import owner_product_pair_role
        role=_active_phase_role(snapshot,action_name)
        if role is None or role[0]!='MASTER_ADOPTION' or role[2]!='execution':
            raise Conflict('ADOPTION_READINESS_SCOPE_INVALID')
        inventory=self.inventory(snapshot)
        report=self.audit_pre_adoption(snapshot,action_name,deadline)
        scopes=report['criterion_scopes'];proofs=report['verified_conditions'];unverified=report['unverified_conditions']
        if (report['inventory_sha256']!=digest(inventory) or report['missing_prior_acceptance_count']
                or set(scopes)!=set(inventory) or set(proofs)&set(unverified)
                or set(proofs)|set(unverified)!=set(inventory)):
            raise Conflict('ADOPTION_READINESS_INVENTORY_INCOMPLETE')
        for key,scope in scopes.items():
            if scope['missing_actual_actions']:
                raise Conflict('ADOPTION_READINESS_WORK_INCOMPLETE')
            if key in unverified:
                if (unverified[key]!='DEFERRED_FINAL_STAGE_ONLY' or scope['required_actions']
                        or not scope['deferred_actions'] or set(scope['deferred_actions'].values())-{'MASTER_ADOPTION','POST_CUTOVER'}):
                    raise Conflict('ADOPTION_READINESS_CRITERION_UNVERIFIED')
            elif not scope['required_actions'] or proofs[key]['scope_sha256']!=digest(scope):
                raise Conflict('ADOPTION_READINESS_CRITERION_UNVERIFIED')
        actions=snapshot['goal']['actions'];retired={n for e in snapshot.get('mapping_history',[]) for n in e['retired']}
        completed=set(snapshot['turn'].get('completed_actions',[]));observations=snapshot['observations'];intents=snapshot['intents']
        required={n for n in actions if n not in retired and (_active_phase_role(snapshot,n) or ('',))[0] not in ('MASTER_ADOPTION','POST_CUTOVER')}
        pairs={}
        for n in required:
            i=intents.get(n,{});o=observations.get(n,{})
            if (n not in completed or i.get('state')!='OBSERVED' or not i.get('id')
                    or i.get('payload_digest')!=digest(actions[n]) or o.get('kind')!='OBSERVED'
                    or o.get('id')!=i['id'] or not o.get('evidence') or not o.get('revision')):
                raise Conflict('ADOPTION_READINESS_WORK_INCOMPLETE')
            pair=owner_product_pair_role(snapshot,n)
            if pair and pair[0] in ('acceptance-audit','formal-gate','canary','comparison'):
                by_role=pairs.setdefault(pair[0],{})
                if pair[2] in by_role:raise Conflict('ADOPTION_READINESS_PAIR_AMBIGUOUS')
                by_role[pair[2]]=n
        for kind in ('acceptance-audit','formal-gate','canary','comparison'):
            pair=pairs.get(kind,{})
            if set(pair)!={'execution','independent-confirmation'}:
                raise Conflict('ADOPTION_READINESS_PAIR_MISSING:'+kind)
            if actions[pair['independent-confirmation']]['depends_on']!=[pair['execution']]:
                raise Conflict('ADOPTION_READINESS_PAIR_MISMATCH:'+kind)
        for kind in ('acceptance-audit','formal-gate','comparison'):
            pair=pairs[kind];key='comparison' if kind=='comparison' else 'pre_adoption_audit'
            a,b=(observations[pair[r]].get('progress',{}).get(key) for r in ('execution','independent-confirmation'))
            if not isinstance(a,dict) or a!=b:raise Conflict('ADOPTION_READINESS_PAIR_ORIGINAL_MISSING:'+kind)
        comparison=observations[pairs['comparison']['independent-confirmation']]['progress']['comparison']
        medians=comparison.get('median_reduction',{});elapsed=medians.get('elapsed_seconds');intervention=medians.get('master_interventions')
        if (comparison.get('status')!='CANDIDATE_NUMERIC_RESULT' or comparison.get('quality_and_cost_candidate') is not True
                or type(comparison.get('declared_pairs')) is not int or comparison['declared_pairs']<3
                or comparison.get('complete_equal_pairs')!=comparison['declared_pairs'] or comparison.get('failed_or_censored_pairs')!=[]
                or any(type(v) not in (int,float) or not 0<=v<=1 for v in (elapsed,intervention)) or not (elapsed>0 or intervention>0)):
            raise Conflict('ADOPTION_READINESS_COMPARISON_NOT_MET')
        canary=pairs['canary'];canary_names=set(canary.values())
        if not any(canary_names<=set(scopes[k]['required_actions']) for k in proofs):
            raise Conflict('ADOPTION_READINESS_CANARY_NOT_INDEPENDENTLY_VERIFIED')
        stable_scopes={k:{f:v for f,v in scope.items() if f!='full_applicability_sha256'} for k,scope in scopes.items()}
        stable_proofs={k:{f:v for f,v in p.items() if f!='scope_sha256'} for k,p in proofs.items()}
        return {'kind':'ADOPTION_PRECONDITIONS_VERIFIED_NOT_AUTHORIZED','goal_identity':snapshot['goal_identity'],
                'mapping_digest':snapshot['mapping_digest'],'inventory_sha256':digest(inventory),
                'preconditions_sha256':digest({'scopes':stable_scopes,'proofs':stable_proofs,'deferred':unverified,
                    'actual_evidence':{n:observations[n] for n in sorted(required)}}),
                'formal_accepted':False,'adoption_authorized':False}

    def validate_proof(self,snapshot,proof,deadline=None):
        """Never authenticate a proof merely by checking its internal shape.

        Re-read the independently authorized inventory and run its registered
        verifiers against the original goal and actual evidence again. The
        supplied evidence/ref/revision must exactly match the verified results.
        No verifier, unavailable original, changed revision or changed result
        means the proof is not valid. This is not a cryptographic signature.
        """
        try:
            if deadline is None: deadline=time.monotonic()+20
            inventory=self.inventory(snapshot)
            if (not isinstance(proof,dict) or set(proof)!={'inventory_sha256','binding_sha256','evaluated_revision','proofs','verified_at'}
                or proof['inventory_sha256']!=digest(inventory) or proof['binding_sha256']!=self.binding(snapshot)
                or type(proof['evaluated_revision']) is not int or proof['evaluated_revision']<0
                or snapshot.get('revision')!=proof['evaluated_revision']+(1 if snapshot.get('phase')=='VERIFIED_COMPLETE' else 0)
                or not isinstance(proof['proofs'],dict) or set(proof['proofs'])!=set(inventory)
                or set(self.verifiers)!=set(inventory)):
                return False
            stamp=datetime.fromisoformat(proof['verified_at'])
            if stamp.tzinfo is None or stamp>datetime.now(timezone.utc):return False
            # Evaluate against the pre-completion revision. Only the completion
            # save itself may advance it by one; no stale mission reuse.
            evaluated=deepcopy(snapshot)
            if evaluated.get('phase')=='VERIFIED_COMPLETE':
                if evaluated.get('formal_proof')!=proof:return False
                evaluated['phase']='ACTIVE';evaluated['revision']=proof['evaluated_revision'];evaluated.pop('formal_proof',None)
            for key,requirement in inventory.items():
                if time.monotonic()>=deadline:return False
                original=proof['proofs'][key]
                if not isinstance(original,dict) or set(original)!={'condition_sha256','evidence','revision'}:return False
                out=self.verifiers[key](deepcopy(requirement),deepcopy(evaluated),deadline)
                if (not isinstance(out,Observation) or out.kind!='OBSERVED' or not isinstance(out.evidence,str) or not out.evidence or not isinstance(out.revision,str) or not out.revision
                    or original!={'condition_sha256':digest(requirement),'evidence':out.evidence,'revision':out.revision}):return False
            return time.monotonic()<=deadline
        except Exception:return False


# Exact original-source readback for the existing approved inventory. It is
# intentionally not a replacement inventory, approval, or semantic verdict.
def canonical_condition_text(source,api_read,cache=None):
    """Return original bytes from a pinned GitHub blob or exact issue record.

    The authoritative inventory must supply the precise URL and approved-text
    digest. No moving branch ref, search snippet, or reconstructed wording.
    A per-audit cache shares actual source reads across requirements.
    """
    import base64,hashlib
    from urllib.parse import quote
    cache={} if cache is None else cache
    root='https://github.com/G-ACE-inc/server-core/'
    if not isinstance(source,str) or not source.startswith(root):raise Conflict('FORMAL_ORIGINAL_SOURCE_UNSUPPORTED')
    ref=source[len(root):]
    m=re.fullmatch(r'blob/([a-f0-9]{40})/([A-Za-z0-9_./-]+)(?:#L([1-9][0-9]*)(?:-L([1-9][0-9]*))?)?',ref)
    if m:
        rev,path,first,last=m.groups()
        if any(x in ('','.','..') for x in path.split('/')):raise Conflict('FORMAL_ORIGINAL_PATH_INVALID')
        key=('blob',rev,path)
        if key not in cache:
            meta=api_read('repos/G-ACE-inc/server-core/contents/'+quote(path,safe='/')+'?ref='+rev)
            blob=meta.get('sha')
            if (meta.get('type')!='file' or meta.get('path')!=path or not isinstance(blob,str) or not re.fullmatch(r'[a-f0-9]{40}',blob)):
                raise Conflict('FORMAL_ORIGINAL_PATH_UNVERIFIED')
            record=api_read('repos/G-ACE-inc/server-core/git/blobs/'+blob)
            if record.get('sha')!=blob or record.get('encoding')!='base64':raise Conflict('FORMAL_ORIGINAL_BLOB_UNVERIFIED')
            raw=base64.b64decode(''.join(record['content'].split()),validate=True)
            if hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()!=blob:raise Conflict('FORMAL_ORIGINAL_BLOB_MISMATCH')
            raw.decode('utf-8');cache[key]=raw
        raw=cache[key]
        if first is None:return raw
        lines=raw.splitlines(keepends=True);a=int(first);b=int(last or first)
        if not 1<=a<=b<=len(lines):raise Conflict('FORMAL_ORIGINAL_LINE_RANGE_INVALID')
        return b''.join(lines[a-1:b])
    m=re.fullmatch(r'issues/([1-9][0-9]*)(?:#issuecomment-([1-9][0-9]*))?',ref)
    if not m:raise Conflict('FORMAL_ORIGINAL_SOURCE_UNSUPPORTED')
    issue,comment=m.groups();key=('issue',issue,comment)
    if key not in cache:
        path='repos/G-ACE-inc/server-core/issues/'+('comments/'+comment if comment else issue)
        record=api_read(path)
        if comment:
            if record.get('id')!=int(comment) or record.get('issue_url')!='https://api.github.com/repos/G-ACE-inc/server-core/issues/'+issue or record.get('html_url')!=source:
                raise Conflict('FORMAL_ORIGINAL_COMMENT_UNVERIFIED')
        elif record.get('number')!=int(issue) or record.get('html_url')!=source or record.get('pull_request'):
            raise Conflict('FORMAL_ORIGINAL_ISSUE_UNVERIFIED')
        if not isinstance(record.get('body'),str):raise Conflict('FORMAL_ORIGINAL_BODY_MISSING')
        cache[key]=record['body'].encode('utf-8')
    return cache[key]


def with_canonical_origins(audit,api_read):
    """Reuse FormalAudit's real owner inventory and criterion verifiers.

    Approval and original text are independent prerequisites. This wraps only
    the existing authority check, does not add conditions, infer prior approval,
    or accept a source/CI hash as proof of product behavior.
    """
    if type(audit) is not FormalAudit or not callable(api_read):raise Conflict('FORMAL_ORIGINAL_READER_REQUIRED')
    # A per-inventory cache is shared by both independently authorized
    # sets. It is never retained across audits or revisions.
    return FormalAudit(audit.inventory_reader,audit.inventory_authorizer,audit.verifiers,
        pre_adoption_verifiers=audit._pre_adoption_verifiers,expected_inventory_reader=audit.expected_inventory_reader,
        canonical_api_read=api_read)

# Adopted main, not a candidate or the old Notion draft. The source owner
# can change this pin only through the existing approved design change path.
ADOPTED_FORMAL_REV='47cb4c4092c5ec48039da8a64b4347ded502c5ac'
ADOPTED_FORMAL_FILES={
    'additional_acceptance':('docs/CU445_AGENT_LOOP_DESIGN.md','3212c0d51fcb2d7aa7e123179c72ba17e1657e1a','A'),
    'formal_verification':('docs/CU445_AGENT_LOOP_DEVELOPMENT_PLAN.md','8b6432c80f452441202658b4574e08978402eb21','V'),
}


ADOPTED_RESIDUAL_SOURCE='https://github.com/G-ACE-inc/server-core/issues/40#issuecomment-7570937324'
ADOPTED_RESIDUAL_SHA256='41b12f1f97f17b4f4afe3ce4b407dcdae7f91bfb49f9396f527fdc8cc43bcded'
ADOPTED_RESIDUAL_IDS=('original-twelve-source','chat-attribution','product-delivery',
    'native-parallel','continuation','comparable-time','master-interventions','canonical-downstream')


def adopted_residual_originals(api_read,cache=None):
    """Read the adopted CU40 residual original, not a replacement for its old 12."""
    import hashlib
    raw=canonical_condition_text(ADOPTED_RESIDUAL_SOURCE,api_read,cache)
    if hashlib.sha256(raw).hexdigest()!=ADOPTED_RESIDUAL_SHA256:
        raise Conflict('FORMAL_RESIDUAL_ORIGINAL_CHANGED')
    body=raw.decode('utf-8')
    heading='### Full residuals and next admissible conditions'
    if body.count(heading)!=1:raise Conflict('FORMAL_RESIDUAL_ORIGINAL_INVENTORY_INVALID')
    section=body.split(heading,1)[1].split('\n### ',1)[0]
    found=re.findall(r'^([1-9][0-9]*) ([a-z][a-z-]*): \S.*
    """Supply the real adopted A/V and Rule #17 originals to FormalAudit.

    Reuse the owner's existing inventory and semantic-binding authorizers.
    The known original texts are not an approval of the implementation, an
    authorization to cut over, or a replacement for the missing old twelve.
    The recovered CU40 residual original supplies text only; legacy acceptance,
    cumulative inventory and individual residual bindings remain independently supplied.
    """
    import hashlib
    if (snapshot.get('owner_current')!='https://github.com/G-ACE-inc/server-core/issues/445'
            or not isinstance(approved,dict) or set(approved)-{'expected_inventory_reader'}!={'inventory_reader','inventory_authorizer','criterion_bindings','binding_authorizer'}
            or ('expected_inventory_reader' in approved and not callable(approved['expected_inventory_reader']))
            or not all(callable(approved[k]) for k in ('inventory_reader','inventory_authorizer','binding_authorizer'))
            or not callable(api_read) or not isinstance(approved['criterion_bindings'],dict)):
        raise Conflict('FORMAL_ADOPTED_BINDING_SCOPE_INVALID')
    root='https://github.com/G-ACE-inc/server-core/'
    fixed={};cache={}
    for group,(path,blob,prefix) in ADOPTED_FORMAL_FILES.items():
        source=root+'blob/'+ADOPTED_FORMAL_REV+'/'+path
        raw=canonical_condition_text(source,api_read,cache)
        if hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()!=blob:
            raise Conflict('FORMAL_ADOPTED_DOCUMENT_BLOB_MISMATCH')
        rows=[]
        for idx,line in enumerate(raw.splitlines(keepends=True),1):
            match=re.match(rb'\| ('+prefix.encode()+rb'[0-9]{2}) \| ',line)
            if match:
                rows.append({'id':match.group(1).decode('ascii'),'source':source+'#L'+str(idx),
                             'approved_text_sha256':hashlib.sha256(line).hexdigest()})
        if len(rows)!=15 or {r['id'] for r in rows}!={f'{prefix}{i:02}' for i in range(1,16)}:
            raise Conflict('FORMAL_ADOPTED_CONDITION_INVENTORY_INVALID:'+group)
        fixed[group]=rows
    # GitHub Issues expose the entire original body, not immutable per-line
    # anchors. Bind each individual rule ID to the exact whole-body digest;
    # the original numbered lines are checked here, never reconstructed from
    # the design's summary or substituted with an inferred rule.
    rule_source=root+'issues/17'
    raw=canonical_condition_text(rule_source,api_read,cache)
    body=raw.decode('utf-8')
    heading='## 絶対遵守の開発実行ルール（GPT CHAT）'
    if body.count(heading)!=1:raise Conflict('FORMAL_RULE17_ORIGINAL_UNAVAILABLE')
    section=body.split(heading,1)[1].split('\n## ',1)[0]
    numbers=re.findall(r'^([1-9])\. \S.*$',section,re.MULTILINE)
    if numbers!=[str(n) for n in range(1,10)]:raise Conflict('FORMAL_RULE17_ORIGINAL_INVENTORY_INVALID')
    fixed['prior_rules']=[{'id':f'RULE-{n:02}','source':rule_source,
        'approved_text_sha256':hashlib.sha256(raw).hexdigest()} for n in range(1,10)]
    bindings=deepcopy(approved['criterion_bindings'])
    definitions=snapshot.get('goal',{}).get('requirements',{})
    if 'OLD-8-RESIDUAL' in definitions:
        try:
            fixed['residual_requirements']=adopted_residual_originals(api_read,cache)
        except (Conflict,ValueError,TypeError,KeyError,OSError):
            # Unavailable old original is not authority to invent conditions,
            # nor a reason to stop the independent A/V and Rule 17 audit.
            pass
    for group,rows in fixed.items():
        # The Goal preserves the aggregate OLD-8-RESIDUAL. Do not turn
        # its single verdict into eight independently certified conditions.
        if group=='residual_requirements':continue
        for row in rows:
            req=row['id'];key=group+':'+req
            if req not in definitions:raise Conflict('FORMAL_ADOPTED_GOAL_REQUIREMENT_MISSING:'+req)
            expected={'requirement_id':req,'condition_sha256':digest(row),'requirement_sha256':digest(definitions[req])}
            if key in bindings and bindings[key]!=expected:raise Conflict('FORMAL_ADOPTED_CRITERION_BINDING_CONFLICT:'+key)
            bindings[key]=expected
    original_reader=approved['inventory_reader']
    goal=snapshot.get('goal_identity')
    def merge_inventory(reader,current,*,allow_unavailable=False):
        if current.get('goal_identity')!=goal or current.get('owner_current')!=snapshot['owner_current']:
            raise Conflict('FORMAL_ADOPTED_GOAL_CHANGED')
        prior=reader(deepcopy(current))
        if prior is None and allow_unavailable:return None
        if (not isinstance(prior,dict) or set(prior)!={'owner_current','groups'}
                or prior['owner_current']!=snapshot['owner_current'] or not isinstance(prior['groups'],dict)
                or set(prior['groups'])-set(GROUP_COUNTS)):
            raise Conflict('FORMAL_ADOPTED_LEGACY_INVENTORY_INVALID')
        groups={}
        for group in GROUP_COUNTS:
            rows=prior['groups'].get(group,[])
            if group in fixed:
                if rows and rows!=fixed[group]:raise Conflict('FORMAL_ADOPTED_ORIGINAL_CONFLICT:'+group)
                rows=fixed[group]
            groups[group]=deepcopy(rows)
        return {'owner_current':snapshot['owner_current'],'groups':groups}
    def inventory_reader(current):
        return merge_inventory(original_reader,current)
    result={'inventory_reader':inventory_reader,'inventory_authorizer':approved['inventory_authorizer'],
            'criterion_bindings':bindings,'binding_authorizer':approved['binding_authorizer']}
    if 'expected_inventory_reader' in approved:
        expected_reader=approved['expected_inventory_reader']
        def expected_inventory_reader(current):
            return merge_inventory(expected_reader,current,allow_unavailable=True)
        result['expected_inventory_reader']=expected_inventory_reader
    return result


def bind_formal_semantic_verifiers(inventory_reader,inventory_authorizer,criterion_bindings,acceptance_verifiers,*,binding_authorizer,expected_inventory_reader=None):
    """Use independently installed requirement verifiers for exact approved criteria.

    Each binding is owner-approved for the full criterion digest and requirement
    definition digest. A similarly named criterion is not sufficient. A missing
    criterion is deliberately left unverified; prior VERIFIED is not proof.
    """
    if not all(callable(v) for v in (inventory_reader,inventory_authorizer,binding_authorizer)) or not isinstance(criterion_bindings,dict):raise Conflict('FORMAL_BINDING_AUTHORITY_REQUIRED')
    bindings=deepcopy(criterion_bindings);verifiers={};pre_adoption={}
    def build(key,entry):
        def verify(criterion,snapshot,deadline):
            if (not isinstance(entry,dict) or set(entry)!={'requirement_id','condition_sha256','requirement_sha256'}
                    or digest(criterion)!=entry['condition_sha256']):return Observation('UNKNOWN',detail='FORMAL_CRITERION_BINDING_MISMATCH')
            req=entry['requirement_id'];goal=snapshot.get('goal',{});definition=goal.get('requirements',{}).get(req)
            if definition is None or digest(definition)!=entry['requirement_sha256'] or not callable(acceptance_verifiers.get(req)):
                return Observation('UNKNOWN',detail='FORMAL_REQUIREMENT_VERIFIER_UNAVAILABLE')
            retired={n for event in snapshot.get('mapping_history',[]) for n in event.get('retired',[])}
            linked={n for n,a in goal.get('actions',{}).items() if n not in retired and req in a.get('requirements',[])}
            if not linked or not linked<=set(snapshot.get('turn',{}).get('completed_actions',[])):
                return Observation('UNKNOWN',detail='FORMAL_REQUIREMENT_WORK_INCOMPLETE')
            if binding_authorizer(key,deepcopy(entry),deepcopy(snapshot)) is not True:return Observation('UNKNOWN',detail='FORMAL_BINDING_UNAUTHORIZED')
            if deadline is not None and time.monotonic()>=deadline:return Observation('UNKNOWN',detail='FORMAL_AUDIT_BUDGET_EXHAUSTED')
            result=acceptance_verifiers[req](deepcopy(definition),deepcopy(snapshot))
            if binding_authorizer(key,deepcopy(entry),deepcopy(snapshot)) is not True:return Observation('UNKNOWN',detail='FORMAL_BINDING_AUTHORITY_CHANGED')
            if not isinstance(result,Observation):return Observation('UNKNOWN',detail='FORMAL_SEMANTIC_RESULT_INVALID')
            return result
        return verify
    def build_pre_adoption(key,entry):
        def verify(criterion,snapshot,deadline,action_name):
            if (not isinstance(entry,dict) or set(entry)!={'requirement_id','condition_sha256','requirement_sha256'}
                    or digest(criterion)!=entry['condition_sha256']):
                return Observation('UNKNOWN',detail='FORMAL_CRITERION_BINDING_MISMATCH'),None
            req=entry['requirement_id'];definition=snapshot.get('goal',{}).get('requirements',{}).get(req)
            if definition is None or digest(definition)!=entry['requirement_sha256'] or not callable(acceptance_verifiers.get(req)):
                return Observation('UNKNOWN',detail='FORMAL_REQUIREMENT_VERIFIER_UNAVAILABLE'),None
            scope=pre_adoption_requirement_scope(snapshot,action_name,req)
            if not scope['required_actions']:
                if not scope['deferred_actions']:
                    return Observation('UNKNOWN',detail='FORMAL_REQUIREMENT_MAPPING_EMPTY'),scope
                binding={**entry,'pre_adoption_scope':deepcopy(scope)}
                if binding_authorizer(key,deepcopy(binding),deepcopy(snapshot)) is not True:
                    return Observation('UNKNOWN',detail='PRE_ADOPTION_BINDING_UNAUTHORIZED'),scope
                return Observation('UNKNOWN',detail='DEFERRED_FINAL_STAGE_ONLY'),scope
            if scope['missing_actual_actions']:
                return Observation('UNKNOWN',detail='FORMAL_REQUIREMENT_WORK_INCOMPLETE'),scope
            # Exact phase scope is independently authorized; no older broad
            # criterion approval is silently extended to these exclusions.
            binding={**entry,'pre_adoption_scope':deepcopy(scope)}
            if binding_authorizer(key,deepcopy(binding),deepcopy(snapshot)) is not True:
                return Observation('UNKNOWN',detail='PRE_ADOPTION_BINDING_UNAUTHORIZED'),scope
            if deadline is not None and time.monotonic()>=deadline:
                return Observation('UNKNOWN',detail='FORMAL_AUDIT_BUDGET_EXHAUSTED'),scope
            result=acceptance_verifiers[req](deepcopy(definition),deepcopy(snapshot))
            if binding_authorizer(key,deepcopy(binding),deepcopy(snapshot)) is not True:
                return Observation('UNKNOWN',detail='FORMAL_BINDING_AUTHORITY_CHANGED'),scope
            if not isinstance(result,Observation):
                return Observation('UNKNOWN',detail='FORMAL_SEMANTIC_RESULT_INVALID'),scope
            return result,scope
        return verify
    for key,entry in bindings.items():
        verifiers[key]=build(key,entry)
        pre_adoption[key]=build_pre_adoption(key,entry)
    return FormalAudit(inventory_reader,inventory_authorizer,verifiers,pre_adoption_verifiers=pre_adoption,expected_inventory_reader=expected_inventory_reader)


def pre_adoption_audit_observation(snapshot,action,intent,candidate,audit,*,installed_revision,deadline=None):
    """Apply a real independent audit invocation to the exact T24 intent.

    Hashes are correlation with the registered inventory/verifiers, never
    substitutes for those verifiers. A completed audit can report unresolved
    criteria. The independent successor repeats the same semantic evaluation,
    without using the producer's own observation as a condition input.
    """
    name=intent.get('action','');role=_active_phase_role(snapshot,name)
    if (role is None or role[0]!='AUDIT_OBSERVATION' or candidate!={}
            or intent.get('owner_formal_readback_only') is not True or intent.get('owner_formal_source_revision')!=installed_revision
            or snapshot['goal']['actions'].get(name)!=action or snapshot['intents'].get(name)!=intent
            or snapshot['turn'].get('pending_actions',{}).get(name)!=intent.get('id')
            or intent.get('binding',{}).get('goal_identity')!=snapshot['goal_identity']
            or intent.get('payload_digest')!=digest(action) or type(audit) is not FormalAudit
            or not re.fullmatch(r'[a-f0-9]{40}',str(installed_revision))):
        return Observation('UNKNOWN',detail='OWNER_FORMAL_AUDIT_OPERATION_BINDING_INVALID'),None
    producer=action['depends_on'][0] if role[2]=='independent-confirmation' else name
    try:report=audit.audit_pre_adoption(snapshot,producer,deadline)
    except (Conflict,ValueError,TypeError,KeyError,OSError):
        return Observation('UNKNOWN',detail='OWNER_FORMAL_AUDIT_ORIGINAL_UNAVAILABLE'),None
    # A timeout or an entirely unavailable verifier set is not a performed
    # audit. Retain partial diagnostic output, without settling the intent.
    if ('BUDGET_EXHAUSTED' in report['unverified_conditions'].values() or not report['verified_conditions']):
        return Observation('UNKNOWN',detail='OWNER_FORMAL_AUDIT_INCOMPLETE'),report
    # Full applicability is preserved in the report. For the second read,
    # compare only the fixed actual evidence input plus the explicit stage
    # deferral scope: the audit's own later observation is not recursive input.
    scopes={k:{field:value for field,value in v.items() if field!='full_applicability_sha256'}
            for k,v in report['criterion_scopes'].items()}
    proofs={k:{field:value for field,value in v.items() if field!='scope_sha256'}
            for k,v in report['verified_conditions'].items()}
    measured={'producer_action':producer,'goal_identity':snapshot['goal_identity'],'mapping_digest':snapshot['mapping_digest'],
        'inventory_sha256':report['inventory_sha256'],'actual_scope_sha256':digest(scopes),'proofs_sha256':digest(proofs),
        'unverified_sha256':digest(report['unverified_conditions']),
        'verified_count':len(proofs),'unverified_count':len(report['unverified_conditions']),
        'missing_prior_acceptance_count':report['missing_prior_acceptance_count'],
        'evaluation_source_revision':installed_revision,'formal_acceptance':False,'adoption_authorized':False}
    if role[2]=='independent-confirmation':
        original=snapshot['intents'].get(producer,{});prior=snapshot['observations'].get(producer,{})
        if (original.get('state')!='OBSERVED' or original.get('owner_formal_readback_only') is not True
                or prior.get('kind')!='OBSERVED' or prior.get('id')!=original.get('id')
                or prior.get('progress',{}).get('pre_adoption_audit')!=measured):
            return Observation('UNKNOWN',detail='OWNER_FORMAL_AUDIT_PRODUCER_ORIGINAL_MISMATCH'),report
    return Observation('OBSERVED','owner-formal-audit-sha256:'+digest(report),installed_revision,
        'OWNER_PRE_ADOPTION_AUDIT_PERFORMED_NOT_FORMAL_ACCEPTANCE',
        progress={'pre_adoption_audit':measured,'report_sha256':digest(report),'evaluated_revision':snapshot['revision'],
                  'evaluated_snapshot_sha256':digest(snapshot),'audit_role':role[2],'operation_id':intent['id']}),report

def master_adoption_observation(snapshot,action,intent,candidate,audit,*,installed_revision,
                                decision_reader,decision_authorizer,source_api,deadline=None):
    """Read the genuine owner's adoption decision, never create one or cut over."""
    import hashlib
    from cu40_next_runtime import verified_failure
    name=intent.get('action','');role=_active_phase_role(snapshot,name)
    def unknown(detail):return Observation('UNKNOWN',detail=detail)
    if (role is None or role[0]!='MASTER_ADOPTION' or candidate!={}
            or intent.get('owner_formal_readback_only') is not True or intent.get('owner_formal_adoption_only') is not True
            or intent.get('owner_formal_source_revision')!=installed_revision
            or snapshot['goal']['actions'].get(name)!=action or snapshot['intents'].get(name)!=intent
            or snapshot['turn']['pending_actions'].get(name)!=intent.get('id')
            or intent.get('binding',{}).get('goal_identity')!=snapshot['goal_identity']
            or intent.get('payload_digest')!=digest(action) or type(audit) is not FormalAudit
            or not re.fullmatch(r'[a-f0-9]{40}',str(installed_revision))
            or not all(callable(x) for x in (decision_reader,decision_authorizer,source_api))):
        return unknown('MASTER_ADOPTION_OPERATION_BINDING_INVALID')
    producer=action['depends_on'][0] if role[2]=='independent-confirmation' else name
    try:
        pa=snapshot['goal']['actions'][producer];pi=snapshot['intents'][producer]
        if (pi.get('owner_formal_adoption_only') is not True or pi.get('owner_formal_readback_only') is not True
                or pi.get('owner_formal_source_revision')!=installed_revision or pi.get('payload_digest')!=digest(pa)
                or pi.get('binding',{}).get('goal_identity')!=snapshot['goal_identity']):
            return unknown('MASTER_ADOPTION_PRODUCER_BINDING_INVALID')
        readiness=audit.adoption_readiness(snapshot,producer,deadline)
        cutover={n:digest(a) for n,a in snapshot['goal']['actions'].items() if (_active_phase_role(snapshot,n) or ('',))[0]=='POST_CUTOVER'}
        if len(cutover)!=2:return unknown('MASTER_ADOPTION_CUTOVER_SCOPE_INVALID')
        expected={'operation_id':pi['id'],'payload_digest':pi['payload_digest'],'goal_identity':snapshot['goal_identity'],
                  'mapping_digest':snapshot['mapping_digest'],'candidate_sha':installed_revision,
                  'preconditions_sha256':readiness['preconditions_sha256'],'cutover_scope':cutover}
        record=decision_reader(deepcopy(pa),deepcopy(pi),deepcopy(snapshot),deepcopy(readiness))
        if (not isinstance(record,dict) or set(record)!=set(expected)|{'source','approved_text_sha256','decision'}
                or any(record.get(k)!=v for k,v in expected.items()) or record['decision'] not in ('APPROVE','DENY')
                or not HEX64.fullmatch(str(record['approved_text_sha256']))
                or not re.fullmatch(re.escape(snapshot['owner_current'])+r'#issuecomment-[1-9][0-9]*',str(record['source']))):
            return unknown('MASTER_ADOPTION_CANONICAL_DECISION_UNAVAILABLE')
        raw=canonical_condition_text(record['source'],source_api)
        if (hashlib.sha256(raw).hexdigest()!=record['approved_text_sha256']
                or decision_authorizer(deepcopy(record),raw,deepcopy(snapshot)) is not True):
            return unknown('MASTER_ADOPTION_DECISION_UNVERIFIED')
        if deadline is not None and time.monotonic()>=deadline:return unknown('MASTER_ADOPTION_READBACK_BUDGET_EXHAUSTED')
        if record['decision']=='DENY':
            from dataclasses import replace
            return replace(verified_failure(action,intent,record['source'],installed_revision,'MASTER_ADOPTION_EXPLICITLY_DENIED',category='VERIFIED_OBSERVATION_FAILED'),progress={'evaluated_snapshot_sha256':digest(snapshot),'decision_sha256':digest(record)})
        measured={**expected,'decision_source':record['source'],'decision_sha256':digest(record),'master_approval_verified':True,
                  'formal_acceptance':False,'cutover_authorized':False}
        if role[2]=='independent-confirmation':
            prior=snapshot['observations'].get(producer,{})
            if (pi.get('state')!='OBSERVED' or prior.get('kind')!='OBSERVED' or prior.get('id')!=pi['id']
                    or prior.get('progress',{}).get('master_adoption')!=measured):
                return unknown('MASTER_ADOPTION_PRODUCER_ORIGINAL_MISMATCH')
        return Observation('OBSERVED',record['source'],installed_revision,'MASTER_ADOPTION_DECISION_READBACK_NOT_CUTOVER',
                           progress={'master_adoption':measured,'evaluated_snapshot_sha256':digest(snapshot),'operation_id':intent['id']})
    except (Conflict,ValueError,KeyError,TypeError,AttributeError,OSError,RuntimeError):
        return unknown('MASTER_ADOPTION_PRECONDITIONS_OR_ORIGINAL_UNVERIFIED')
,section,re.MULTILINE)
    if found!=[(str(i),key) for i,key in enumerate(ADOPTED_RESIDUAL_IDS,1)]:
        raise Conflict('FORMAL_RESIDUAL_ORIGINAL_INVENTORY_INVALID')
    return [{'id':key,'source':ADOPTED_RESIDUAL_SOURCE,
             'approved_text_sha256':ADOPTED_RESIDUAL_SHA256} for key in ADOPTED_RESIDUAL_IDS]


def adopted_formal_binding(snapshot,approved,api_read):
    """Supply the real adopted A/V and Rule #17 originals to FormalAudit.

    Reuse the owner's existing inventory and semantic-binding authorizers.
    The known original texts are not an approval of the implementation, an
    authorization to cut over, or a replacement for the missing old twelve.
    Legacy residual/cumulative inventory remains independently supplied.
    """
    import hashlib
    if (snapshot.get('owner_current')!='https://github.com/G-ACE-inc/server-core/issues/445'
            or not isinstance(approved,dict) or set(approved)-{'expected_inventory_reader'}!={'inventory_reader','inventory_authorizer','criterion_bindings','binding_authorizer'}
            or ('expected_inventory_reader' in approved and not callable(approved['expected_inventory_reader']))
            or not all(callable(approved[k]) for k in ('inventory_reader','inventory_authorizer','binding_authorizer'))
            or not callable(api_read) or not isinstance(approved['criterion_bindings'],dict)):
        raise Conflict('FORMAL_ADOPTED_BINDING_SCOPE_INVALID')
    root='https://github.com/G-ACE-inc/server-core/'
    fixed={};cache={}
    for group,(path,blob,prefix) in ADOPTED_FORMAL_FILES.items():
        source=root+'blob/'+ADOPTED_FORMAL_REV+'/'+path
        raw=canonical_condition_text(source,api_read,cache)
        if hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()!=blob:
            raise Conflict('FORMAL_ADOPTED_DOCUMENT_BLOB_MISMATCH')
        rows=[]
        for idx,line in enumerate(raw.splitlines(keepends=True),1):
            match=re.match(rb'\| ('+prefix.encode()+rb'[0-9]{2}) \| ',line)
            if match:
                rows.append({'id':match.group(1).decode('ascii'),'source':source+'#L'+str(idx),
                             'approved_text_sha256':hashlib.sha256(line).hexdigest()})
        if len(rows)!=15 or {r['id'] for r in rows}!={f'{prefix}{i:02}' for i in range(1,16)}:
            raise Conflict('FORMAL_ADOPTED_CONDITION_INVENTORY_INVALID:'+group)
        fixed[group]=rows
    # GitHub Issues expose the entire original body, not immutable per-line
    # anchors. Bind each individual rule ID to the exact whole-body digest;
    # the original numbered lines are checked here, never reconstructed from
    # the design's summary or substituted with an inferred rule.
    rule_source=root+'issues/17'
    raw=canonical_condition_text(rule_source,api_read,cache)
    body=raw.decode('utf-8')
    heading='## 絶対遵守の開発実行ルール（GPT CHAT）'
    if body.count(heading)!=1:raise Conflict('FORMAL_RULE17_ORIGINAL_UNAVAILABLE')
    section=body.split(heading,1)[1].split('\n## ',1)[0]
    numbers=re.findall(r'^([1-9])\. \S.*$',section,re.MULTILINE)
    if numbers!=[str(n) for n in range(1,10)]:raise Conflict('FORMAL_RULE17_ORIGINAL_INVENTORY_INVALID')
    fixed['prior_rules']=[{'id':f'RULE-{n:02}','source':rule_source,
        'approved_text_sha256':hashlib.sha256(raw).hexdigest()} for n in range(1,10)]
    bindings=deepcopy(approved['criterion_bindings'])
    definitions=snapshot.get('goal',{}).get('requirements',{})
    for group,rows in fixed.items():
        for row in rows:
            req=row['id'];key=group+':'+req
            if req not in definitions:raise Conflict('FORMAL_ADOPTED_GOAL_REQUIREMENT_MISSING:'+req)
            expected={'requirement_id':req,'condition_sha256':digest(row),'requirement_sha256':digest(definitions[req])}
            if key in bindings and bindings[key]!=expected:raise Conflict('FORMAL_ADOPTED_CRITERION_BINDING_CONFLICT:'+key)
            bindings[key]=expected
    original_reader=approved['inventory_reader']
    goal=snapshot.get('goal_identity')
    def merge_inventory(reader,current,*,allow_unavailable=False):
        if current.get('goal_identity')!=goal or current.get('owner_current')!=snapshot['owner_current']:
            raise Conflict('FORMAL_ADOPTED_GOAL_CHANGED')
        prior=reader(deepcopy(current))
        if prior is None and allow_unavailable:return None
        if (not isinstance(prior,dict) or set(prior)!={'owner_current','groups'}
                or prior['owner_current']!=snapshot['owner_current'] or not isinstance(prior['groups'],dict)
                or set(prior['groups'])-set(GROUP_COUNTS)):
            raise Conflict('FORMAL_ADOPTED_LEGACY_INVENTORY_INVALID')
        groups={}
        for group in GROUP_COUNTS:
            rows=prior['groups'].get(group,[])
            if group in fixed:
                if rows and rows!=fixed[group]:raise Conflict('FORMAL_ADOPTED_ORIGINAL_CONFLICT:'+group)
                rows=fixed[group]
            groups[group]=deepcopy(rows)
        return {'owner_current':snapshot['owner_current'],'groups':groups}
    def inventory_reader(current):
        return merge_inventory(original_reader,current)
    result={'inventory_reader':inventory_reader,'inventory_authorizer':approved['inventory_authorizer'],
            'criterion_bindings':bindings,'binding_authorizer':approved['binding_authorizer']}
    if 'expected_inventory_reader' in approved:
        expected_reader=approved['expected_inventory_reader']
        def expected_inventory_reader(current):
            return merge_inventory(expected_reader,current,allow_unavailable=True)
        result['expected_inventory_reader']=expected_inventory_reader
    return result


def bind_formal_semantic_verifiers(inventory_reader,inventory_authorizer,criterion_bindings,acceptance_verifiers,*,binding_authorizer,expected_inventory_reader=None):
    """Use independently installed requirement verifiers for exact approved criteria.

    Each binding is owner-approved for the full criterion digest and requirement
    definition digest. A similarly named criterion is not sufficient. A missing
    criterion is deliberately left unverified; prior VERIFIED is not proof.
    """
    if not all(callable(v) for v in (inventory_reader,inventory_authorizer,binding_authorizer)) or not isinstance(criterion_bindings,dict):raise Conflict('FORMAL_BINDING_AUTHORITY_REQUIRED')
    bindings=deepcopy(criterion_bindings);verifiers={};pre_adoption={}
    def build(key,entry):
        def verify(criterion,snapshot,deadline):
            if (not isinstance(entry,dict) or set(entry)!={'requirement_id','condition_sha256','requirement_sha256'}
                    or digest(criterion)!=entry['condition_sha256']):return Observation('UNKNOWN',detail='FORMAL_CRITERION_BINDING_MISMATCH')
            req=entry['requirement_id'];goal=snapshot.get('goal',{});definition=goal.get('requirements',{}).get(req)
            if definition is None or digest(definition)!=entry['requirement_sha256'] or not callable(acceptance_verifiers.get(req)):
                return Observation('UNKNOWN',detail='FORMAL_REQUIREMENT_VERIFIER_UNAVAILABLE')
            retired={n for event in snapshot.get('mapping_history',[]) for n in event.get('retired',[])}
            linked={n for n,a in goal.get('actions',{}).items() if n not in retired and req in a.get('requirements',[])}
            if not linked or not linked<=set(snapshot.get('turn',{}).get('completed_actions',[])):
                return Observation('UNKNOWN',detail='FORMAL_REQUIREMENT_WORK_INCOMPLETE')
            if binding_authorizer(key,deepcopy(entry),deepcopy(snapshot)) is not True:return Observation('UNKNOWN',detail='FORMAL_BINDING_UNAUTHORIZED')
            if deadline is not None and time.monotonic()>=deadline:return Observation('UNKNOWN',detail='FORMAL_AUDIT_BUDGET_EXHAUSTED')
            result=acceptance_verifiers[req](deepcopy(definition),deepcopy(snapshot))
            if binding_authorizer(key,deepcopy(entry),deepcopy(snapshot)) is not True:return Observation('UNKNOWN',detail='FORMAL_BINDING_AUTHORITY_CHANGED')
            if not isinstance(result,Observation):return Observation('UNKNOWN',detail='FORMAL_SEMANTIC_RESULT_INVALID')
            return result
        return verify
    def build_pre_adoption(key,entry):
        def verify(criterion,snapshot,deadline,action_name):
            if (not isinstance(entry,dict) or set(entry)!={'requirement_id','condition_sha256','requirement_sha256'}
                    or digest(criterion)!=entry['condition_sha256']):
                return Observation('UNKNOWN',detail='FORMAL_CRITERION_BINDING_MISMATCH'),None
            req=entry['requirement_id'];definition=snapshot.get('goal',{}).get('requirements',{}).get(req)
            if definition is None or digest(definition)!=entry['requirement_sha256'] or not callable(acceptance_verifiers.get(req)):
                return Observation('UNKNOWN',detail='FORMAL_REQUIREMENT_VERIFIER_UNAVAILABLE'),None
            scope=pre_adoption_requirement_scope(snapshot,action_name,req)
            if not scope['required_actions']:
                if not scope['deferred_actions']:
                    return Observation('UNKNOWN',detail='FORMAL_REQUIREMENT_MAPPING_EMPTY'),scope
                binding={**entry,'pre_adoption_scope':deepcopy(scope)}
                if binding_authorizer(key,deepcopy(binding),deepcopy(snapshot)) is not True:
                    return Observation('UNKNOWN',detail='PRE_ADOPTION_BINDING_UNAUTHORIZED'),scope
                return Observation('UNKNOWN',detail='DEFERRED_FINAL_STAGE_ONLY'),scope
            if scope['missing_actual_actions']:
                return Observation('UNKNOWN',detail='FORMAL_REQUIREMENT_WORK_INCOMPLETE'),scope
            # Exact phase scope is independently authorized; no older broad
            # criterion approval is silently extended to these exclusions.
            binding={**entry,'pre_adoption_scope':deepcopy(scope)}
            if binding_authorizer(key,deepcopy(binding),deepcopy(snapshot)) is not True:
                return Observation('UNKNOWN',detail='PRE_ADOPTION_BINDING_UNAUTHORIZED'),scope
            if deadline is not None and time.monotonic()>=deadline:
                return Observation('UNKNOWN',detail='FORMAL_AUDIT_BUDGET_EXHAUSTED'),scope
            result=acceptance_verifiers[req](deepcopy(definition),deepcopy(snapshot))
            if binding_authorizer(key,deepcopy(binding),deepcopy(snapshot)) is not True:
                return Observation('UNKNOWN',detail='FORMAL_BINDING_AUTHORITY_CHANGED'),scope
            if not isinstance(result,Observation):
                return Observation('UNKNOWN',detail='FORMAL_SEMANTIC_RESULT_INVALID'),scope
            return result,scope
        return verify
    for key,entry in bindings.items():
        verifiers[key]=build(key,entry)
        pre_adoption[key]=build_pre_adoption(key,entry)
    return FormalAudit(inventory_reader,inventory_authorizer,verifiers,pre_adoption_verifiers=pre_adoption,expected_inventory_reader=expected_inventory_reader)


def pre_adoption_audit_observation(snapshot,action,intent,candidate,audit,*,installed_revision,deadline=None):
    """Apply a real independent audit invocation to the exact T24 intent.

    Hashes are correlation with the registered inventory/verifiers, never
    substitutes for those verifiers. A completed audit can report unresolved
    criteria. The independent successor repeats the same semantic evaluation,
    without using the producer's own observation as a condition input.
    """
    name=intent.get('action','');role=_active_phase_role(snapshot,name)
    if (role is None or role[0]!='AUDIT_OBSERVATION' or candidate!={}
            or intent.get('owner_formal_readback_only') is not True or intent.get('owner_formal_source_revision')!=installed_revision
            or snapshot['goal']['actions'].get(name)!=action or snapshot['intents'].get(name)!=intent
            or snapshot['turn'].get('pending_actions',{}).get(name)!=intent.get('id')
            or intent.get('binding',{}).get('goal_identity')!=snapshot['goal_identity']
            or intent.get('payload_digest')!=digest(action) or type(audit) is not FormalAudit
            or not re.fullmatch(r'[a-f0-9]{40}',str(installed_revision))):
        return Observation('UNKNOWN',detail='OWNER_FORMAL_AUDIT_OPERATION_BINDING_INVALID'),None
    producer=action['depends_on'][0] if role[2]=='independent-confirmation' else name
    try:report=audit.audit_pre_adoption(snapshot,producer,deadline)
    except (Conflict,ValueError,TypeError,KeyError,OSError):
        return Observation('UNKNOWN',detail='OWNER_FORMAL_AUDIT_ORIGINAL_UNAVAILABLE'),None
    # A timeout or an entirely unavailable verifier set is not a performed
    # audit. Retain partial diagnostic output, without settling the intent.
    if ('BUDGET_EXHAUSTED' in report['unverified_conditions'].values() or not report['verified_conditions']):
        return Observation('UNKNOWN',detail='OWNER_FORMAL_AUDIT_INCOMPLETE'),report
    # Full applicability is preserved in the report. For the second read,
    # compare only the fixed actual evidence input plus the explicit stage
    # deferral scope: the audit's own later observation is not recursive input.
    scopes={k:{field:value for field,value in v.items() if field!='full_applicability_sha256'}
            for k,v in report['criterion_scopes'].items()}
    proofs={k:{field:value for field,value in v.items() if field!='scope_sha256'}
            for k,v in report['verified_conditions'].items()}
    measured={'producer_action':producer,'goal_identity':snapshot['goal_identity'],'mapping_digest':snapshot['mapping_digest'],
        'inventory_sha256':report['inventory_sha256'],'actual_scope_sha256':digest(scopes),'proofs_sha256':digest(proofs),
        'unverified_sha256':digest(report['unverified_conditions']),
        'verified_count':len(proofs),'unverified_count':len(report['unverified_conditions']),
        'missing_prior_acceptance_count':report['missing_prior_acceptance_count'],
        'evaluation_source_revision':installed_revision,'formal_acceptance':False,'adoption_authorized':False}
    if role[2]=='independent-confirmation':
        original=snapshot['intents'].get(producer,{});prior=snapshot['observations'].get(producer,{})
        if (original.get('state')!='OBSERVED' or original.get('owner_formal_readback_only') is not True
                or prior.get('kind')!='OBSERVED' or prior.get('id')!=original.get('id')
                or prior.get('progress',{}).get('pre_adoption_audit')!=measured):
            return Observation('UNKNOWN',detail='OWNER_FORMAL_AUDIT_PRODUCER_ORIGINAL_MISMATCH'),report
    return Observation('OBSERVED','owner-formal-audit-sha256:'+digest(report),installed_revision,
        'OWNER_PRE_ADOPTION_AUDIT_PERFORMED_NOT_FORMAL_ACCEPTANCE',
        progress={'pre_adoption_audit':measured,'report_sha256':digest(report),'evaluated_revision':snapshot['revision'],
                  'evaluated_snapshot_sha256':digest(snapshot),'audit_role':role[2],'operation_id':intent['id']}),report

def master_adoption_observation(snapshot,action,intent,candidate,audit,*,installed_revision,
                                decision_reader,decision_authorizer,source_api,deadline=None):
    """Read the genuine owner's adoption decision, never create one or cut over."""
    import hashlib
    from cu40_next_runtime import verified_failure
    name=intent.get('action','');role=_active_phase_role(snapshot,name)
    def unknown(detail):return Observation('UNKNOWN',detail=detail)
    if (role is None or role[0]!='MASTER_ADOPTION' or candidate!={}
            or intent.get('owner_formal_readback_only') is not True or intent.get('owner_formal_adoption_only') is not True
            or intent.get('owner_formal_source_revision')!=installed_revision
            or snapshot['goal']['actions'].get(name)!=action or snapshot['intents'].get(name)!=intent
            or snapshot['turn']['pending_actions'].get(name)!=intent.get('id')
            or intent.get('binding',{}).get('goal_identity')!=snapshot['goal_identity']
            or intent.get('payload_digest')!=digest(action) or type(audit) is not FormalAudit
            or not re.fullmatch(r'[a-f0-9]{40}',str(installed_revision))
            or not all(callable(x) for x in (decision_reader,decision_authorizer,source_api))):
        return unknown('MASTER_ADOPTION_OPERATION_BINDING_INVALID')
    producer=action['depends_on'][0] if role[2]=='independent-confirmation' else name
    try:
        pa=snapshot['goal']['actions'][producer];pi=snapshot['intents'][producer]
        if (pi.get('owner_formal_adoption_only') is not True or pi.get('owner_formal_readback_only') is not True
                or pi.get('owner_formal_source_revision')!=installed_revision or pi.get('payload_digest')!=digest(pa)
                or pi.get('binding',{}).get('goal_identity')!=snapshot['goal_identity']):
            return unknown('MASTER_ADOPTION_PRODUCER_BINDING_INVALID')
        readiness=audit.adoption_readiness(snapshot,producer,deadline)
        cutover={n:digest(a) for n,a in snapshot['goal']['actions'].items() if (_active_phase_role(snapshot,n) or ('',))[0]=='POST_CUTOVER'}
        if len(cutover)!=2:return unknown('MASTER_ADOPTION_CUTOVER_SCOPE_INVALID')
        expected={'operation_id':pi['id'],'payload_digest':pi['payload_digest'],'goal_identity':snapshot['goal_identity'],
                  'mapping_digest':snapshot['mapping_digest'],'candidate_sha':installed_revision,
                  'preconditions_sha256':readiness['preconditions_sha256'],'cutover_scope':cutover}
        record=decision_reader(deepcopy(pa),deepcopy(pi),deepcopy(snapshot),deepcopy(readiness))
        if (not isinstance(record,dict) or set(record)!=set(expected)|{'source','approved_text_sha256','decision'}
                or any(record.get(k)!=v for k,v in expected.items()) or record['decision'] not in ('APPROVE','DENY')
                or not HEX64.fullmatch(str(record['approved_text_sha256']))
                or not re.fullmatch(re.escape(snapshot['owner_current'])+r'#issuecomment-[1-9][0-9]*',str(record['source']))):
            return unknown('MASTER_ADOPTION_CANONICAL_DECISION_UNAVAILABLE')
        raw=canonical_condition_text(record['source'],source_api)
        if (hashlib.sha256(raw).hexdigest()!=record['approved_text_sha256']
                or decision_authorizer(deepcopy(record),raw,deepcopy(snapshot)) is not True):
            return unknown('MASTER_ADOPTION_DECISION_UNVERIFIED')
        if deadline is not None and time.monotonic()>=deadline:return unknown('MASTER_ADOPTION_READBACK_BUDGET_EXHAUSTED')
        if record['decision']=='DENY':
            from dataclasses import replace
            return replace(verified_failure(action,intent,record['source'],installed_revision,'MASTER_ADOPTION_EXPLICITLY_DENIED',category='VERIFIED_OBSERVATION_FAILED'),progress={'evaluated_snapshot_sha256':digest(snapshot),'decision_sha256':digest(record)})
        measured={**expected,'decision_source':record['source'],'decision_sha256':digest(record),'master_approval_verified':True,
                  'formal_acceptance':False,'cutover_authorized':False}
        if role[2]=='independent-confirmation':
            prior=snapshot['observations'].get(producer,{})
            if (pi.get('state')!='OBSERVED' or prior.get('kind')!='OBSERVED' or prior.get('id')!=pi['id']
                    or prior.get('progress',{}).get('master_adoption')!=measured):
                return unknown('MASTER_ADOPTION_PRODUCER_ORIGINAL_MISMATCH')
        return Observation('OBSERVED',record['source'],installed_revision,'MASTER_ADOPTION_DECISION_READBACK_NOT_CUTOVER',
                           progress={'master_adoption':measured,'evaluated_snapshot_sha256':digest(snapshot),'operation_id':intent['id']})
    except (Conflict,ValueError,KeyError,TypeError,AttributeError,OSError,RuntimeError):
        return unknown('MASTER_ADOPTION_PRECONDITIONS_OR_ORIGINAL_UNVERIFIED')
