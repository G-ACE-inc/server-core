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

class FormalAudit:
    def __init__(self,inventory_reader,inventory_authorizer,verifiers):
        self.inventory_reader=inventory_reader
        self.inventory_authorizer=inventory_authorizer
        self.verifiers=dict(verifiers)

    def inventory(self,snapshot,*,partial=False):
        raw=self.inventory_reader(deepcopy(snapshot))
        if not isinstance(raw,dict) or set(raw)!={'owner_current','groups'} or raw['owner_current']!=snapshot['owner_current'] or not isinstance(raw['groups'],dict) or set(raw['groups'])!=set(GROUP_COUNTS):raise Conflict('FORMAL_CANONICAL_INVENTORY_MISSING')
        result={}
        for group,n in GROUP_COUNTS.items():
            rows=raw['groups'][group]
            if not isinstance(rows,list) or (partial and group=='prior_acceptance' and len(rows)>n) or (not (partial and group=='prior_acceptance') and (not rows or (n is not None and len(rows)!=n))):raise Conflict('FORMAL_CANONICAL_COUNT_MISMATCH:'+group)
            identifiers=set()
            for r in rows:
                if (not isinstance(r,dict) or set(r)!={'id','source','approved_text_sha256'} or not isinstance(r['id'],str) or not r['id'] or ':' in r['id']
                    or r['id'] in identifiers or not isinstance(r['source'],str) or not r['source'].startswith('https://') or not HEX64.fullmatch(str(r['approved_text_sha256']))):raise Conflict('FORMAL_CANONICAL_ITEM_INVALID:'+group)
                identifiers.add(r['id']);result[group+':'+r['id']]=deepcopy(r)
            if group=='additional_acceptance' and identifiers!={f'A{i:02}' for i in range(1,16)}:raise Conflict('FORMAL_ACCEPTANCE_IDS_INVALID')
            if group=='formal_verification' and identifiers!={f'V{i:02}' for i in range(1,16)}:raise Conflict('FORMAL_VERIFICATION_IDS_INVALID')
        if self.inventory_authorizer(deepcopy(raw),deepcopy(snapshot)) is not True:raise Conflict('FORMAL_CANONICAL_AUTHORITY_UNVERIFIED')
        return result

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

        Only the missing prior-acceptance inventory can be incomplete here.
        Every available condition still needs canonical approval and independent
        semantic evidence. The strict full audit and final proof are unchanged.
        """
        inventory=self.inventory(snapshot,partial=True);proofs={};unverified={}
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
    import hashlib
    if type(audit) is not FormalAudit or not callable(api_read):raise Conflict('FORMAL_ORIGINAL_READER_REQUIRED')
    def authorize(raw,snapshot):
        if audit.inventory_authorizer(deepcopy(raw),deepcopy(snapshot)) is not True:return False
        cache={}
        try:
            for rows in raw['groups'].values():
                for row in rows:
                    actual=canonical_condition_text(row['source'],api_read,cache)
                    if hashlib.sha256(actual).hexdigest()!=row['approved_text_sha256']:return False
        except (OSError,RuntimeError,ValueError,KeyError,TypeError):return False
        return True
    return FormalAudit(audit.inventory_reader,authorize,audit.verifiers)

def bind_formal_semantic_verifiers(inventory_reader,inventory_authorizer,criterion_bindings,acceptance_verifiers,*,binding_authorizer):
    """Use independently installed requirement verifiers for exact approved criteria.

    Each binding is owner-approved for the full criterion digest and requirement
    definition digest. A similarly named criterion is not sufficient. A missing
    criterion is deliberately left unverified; prior VERIFIED is not proof.
    """
    if not all(callable(v) for v in (inventory_reader,inventory_authorizer,binding_authorizer)) or not isinstance(criterion_bindings,dict):raise Conflict('FORMAL_BINDING_AUTHORITY_REQUIRED')
    bindings=deepcopy(criterion_bindings);verifiers={}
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
    for key,entry in bindings.items():verifiers[key]=build(key,entry)
    return FormalAudit(inventory_reader,inventory_authorizer,verifiers)
