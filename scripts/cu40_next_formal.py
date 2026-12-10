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

    def inventory(self,snapshot):
        raw=self.inventory_reader(deepcopy(snapshot))
        if not isinstance(raw,dict) or set(raw)!={'owner_current','groups'} or raw['owner_current']!=snapshot['owner_current'] or not isinstance(raw['groups'],dict) or set(raw['groups'])!=set(GROUP_COUNTS):raise Conflict('FORMAL_CANONICAL_INVENTORY_MISSING')
        result={}
        for group,n in GROUP_COUNTS.items():
            rows=raw['groups'][group]
            if not isinstance(rows,list) or not rows or (n is not None and len(rows)!=n):raise Conflict('FORMAL_CANONICAL_COUNT_MISMATCH:'+group)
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
