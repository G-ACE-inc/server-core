"""Compute the design's paired metrics without manufacturing live acceptance."""
from statistics import median
from math import isfinite
from cu40_next_runtime import Conflict
import re

IDENTITY=('start_sha','requirements_digest','model','tools_digest','authority_digest','load_band','cost_policy_digest')
COUNTS=('tool_roundtrips','master_interventions','master_commands','major_regressions')
TIMES=('elapsed_seconds','active_seconds','wait_seconds','ai_reconnect_seconds','parallel_seconds')
# Additional Master-requested measurements. Historical records keep their
# original schema. Missing/unknown or differing scopes are never zero.
SUPPLEMENTAL_COUNTS=('command_errors','resends','redundant_reads','redundant_validations','context_tokens','gpt_packets',
                     'preflight_required','preflight_executed','preflight_detected_errors','post_execution_command_errors')
SUPPLEMENTAL_TIMES=('recovery_seconds','preflight_seconds','debug_seconds','startup_seconds')
SUPPLEMENTAL=(*SUPPLEMENTAL_COUNTS,*SUPPLEMENTAL_TIMES)
REQUIRED={'pair_id','engine','run_identity','condition','result','evidence_refs','accepted_requirements','required_requirements','cost',*COUNTS,*TIMES}


def trial(value):
    if not isinstance(value,dict) or not REQUIRED<=set(value) or set(value)-REQUIRED-{'supplemental_metrics'}:raise Conflict('COMPARISON_TRIAL_FIELDS_INVALID')
    if (value['engine'] not in ('baseline','next') or value['result'] not in ('COMPLETE','FAILED','CENSORED','NOT_MEASURED')
            or not all(isinstance(value[k],str) and value[k] for k in ('pair_id','run_identity'))
            or not isinstance(value['condition'],dict) or set(value['condition'])!=set(IDENTITY)
            or any(not isinstance(value['condition'][k],str) or not value['condition'][k] for k in IDENTITY)):
        raise Conflict('COMPARISON_TRIAL_IDENTITY_INVALID')
    if not re.fullmatch(r'[a-f0-9]{40}',value['condition']['start_sha']) or any(not re.fullmatch(r'[a-f0-9]{64}',value['condition'][k]) for k in ('requirements_digest','tools_digest','authority_digest','cost_policy_digest')):
        raise Conflict('COMPARISON_CONDITION_DIGEST_INVALID')
    incomplete=value['result']!='COMPLETE'
    if any(not (incomplete and value[k] is None) and (type(value[k]) is not int or value[k]<0) for k in COUNTS):raise Conflict('COMPARISON_COUNTER_INVALID')
    for key in (*TIMES,'cost'):
        v=value[key]
        if incomplete and v is None:continue
        if type(v) not in (int,float) or not isfinite(v) or v<0:raise Conflict('COMPARISON_MEASUREMENT_INVALID')
    if value['elapsed_seconds'] is not None and any(value[k] is not None and value[k]>value['elapsed_seconds'] for k in TIMES[1:]):raise Conflict('COMPARISON_TIME_INVALID')
    extras=value.get('supplemental_metrics',{})
    if not isinstance(extras,dict) or set(extras)-set(SUPPLEMENTAL):raise Conflict('COMPARISON_SUPPLEMENTAL_FIELDS_INVALID')
    for key,record in extras.items():
        if (not isinstance(record,dict) or set(record)!={'value','basis'} or not isinstance(record['basis'],str)
                or not re.fullmatch(r'[a-f0-9]{64}',record['basis'])):raise Conflict('COMPARISON_SUPPLEMENTAL_BASIS_INVALID')
        v=record['value']
        if v is None:continue
        if key in SUPPLEMENTAL_COUNTS and (type(v) is not int or v<0):raise Conflict('COMPARISON_SUPPLEMENTAL_COUNT_INVALID')
        if key in SUPPLEMENTAL_TIMES and (type(v) not in (int,float) or not isfinite(v) or v<0 or (value['elapsed_seconds'] is not None and v>value['elapsed_seconds'])):raise Conflict('COMPARISON_SUPPLEMENTAL_TIME_INVALID')
    required=extras.get('preflight_required',{});executed=extras.get('preflight_executed',{})
    if required.get('basis')==executed.get('basis') and required.get('value') is not None and executed.get('value') is not None and executed['value']>required['value']:
        raise Conflict('COMPARISON_PREFLIGHT_COVERAGE_INVALID')
    req=value['required_requirements']; accepted=value['accepted_requirements'];refs=value['evidence_refs']
    if (not isinstance(req,list) or not req or len(req)!=len(set(req)) or any(not isinstance(k,str) or not k for k in req)
            or not isinstance(accepted,list) or len(accepted)!=len(set(accepted)) or set(accepted)-set(req)
            or not isinstance(refs,list) or any(not isinstance(k,str) or not k.startswith('https://github.com/') for k in refs)):
        raise Conflict('COMPARISON_ACCEPTANCE_INVALID')
    if value['result']=='COMPLETE' and (set(accepted)!=set(req) or not refs or value['elapsed_seconds']<=0):
        raise Conflict('COMPARISON_FALSE_COMPLETE')
    return value


def compare(trials):
    """Evaluate supplied measurements; never claim independent formal proof.

    All attempted pairs are retained. Median paired ratios use completed,
    same-condition pairs; censored/failed trials remain visible and prevent
    a comparison acceptance candidate. Zero baseline is never divided by zero.
    """
    pairs={};seen=set()
    for raw in trials:
        a=trial(raw)
        if a['run_identity'] in seen:raise Conflict('COMPARISON_RUN_REUSED')
        seen.add(a['run_identity']);p=pairs.setdefault(a['pair_id'],{})
        if a['engine'] in p:raise Conflict('COMPARISON_DUPLICATE_PAIR_ENGINE')
        p[a['engine']]=a
    table=[];ratios={k:[] for k in ('elapsed_seconds','tool_roundtrips','master_interventions')};complete=[]
    extra_pairs={k:[] for k in SUPPLEMENTAL}
    def extra(record,key):return record.get('supplemental_metrics',{}).get(key,{}) if record else {}
    def coverage(record):
        a=extra(record,'preflight_required');b=extra(record,'preflight_executed')
        if a.get('basis')!=b.get('basis') or a.get('value') in (None,0) or b.get('value') is None:return None
        return b['value']/a['value']
    for pid,p in pairs.items():
        old=p.get('baseline');new=p.get('next');row={'pair_id':pid,'baseline_result':old['result'] if old else 'MISSING','next_result':new['result'] if new else 'MISSING',
            'unknown_metrics':{engine:[k for k in (*COUNTS,*TIMES,'cost') if trial[k] is None] for engine,trial in p.items()}}
        if old is None or new is None: row['classification']='PAIR_MISSING'
        elif old['condition']!=new['condition'] or old['required_requirements']!=new['required_requirements']:row['classification']='CONDITIONS_DIFFER'
        elif any(old['condition'][k].strip().upper() in {'UNKNOWN','NOT_MEASURED','UNVERIFIED','MISSING','N/A','NONE','UNAVAILABLE','TBD',''} for k in ('model','load_band')):row['classification']='CONDITIONS_UNVERIFIED'
        elif old['result']!='COMPLETE' or new['result']!='COMPLETE':row['classification']='CENSORED_OR_FAILED'
        else:
            row['classification']='COMPLETE_PAIR';complete.append((old,new));row['reductions']={}
            for k in ratios:
                if old[k]>0:reduction=(old[k]-new[k])/old[k]
                elif new[k]==0:reduction=0.0
                else:reduction=None
                row['reductions'][k]=reduction
                if reduction is not None:ratios[k].append(reduction)
        row['supplemental_unknown']={engine:[k for k in SUPPLEMENTAL if extra(tr,k).get('value') is None] for engine,tr in p.items()}
        row['preflight_coverage']={engine:coverage(tr) for engine,tr in p.items()}
        row['supplemental']={}
        for key in SUPPLEMENTAL:
            a=extra(old,key);b=extra(new,key)
            reason='PAIR_NOT_COMPARABLE' if row['classification']!='COMPLETE_PAIR' else ('UNKNOWN' if a.get('value') is None or b.get('value') is None else ('BASIS_DIFFERS' if a.get('basis')!=b.get('basis') else 'COMPARABLE'))
            row['supplemental'][key]={'baseline':a.get('value'),'next':b.get('value'),'classification':reason}
            if reason=='COMPARABLE':extra_pairs[key].append((a['value'],b['value'],a['basis']))
        table.append(row)
    medians={k:median(v) if len(v)==len(complete) and v else None for k,v in ratios.items()}
    sufficient=len(complete)>=3 and len(complete)==len(pairs)
    quality=sufficient and all(not n['major_regressions'] and not n['master_commands'] and n['cost']<=o['cost'] for o,n in complete)
    nonregression=sufficient and all(medians[k] is not None and medians[k]>=0 for k in ('elapsed_seconds','master_interventions'))
    speed_or_intervention=nonregression and any(medians[k]>0 for k in ('elapsed_seconds','master_interventions'))
    supplemental_summary={}
    for key,values in extra_pairs.items():
        # No aggregation across different measurement contracts, incomplete
        # pairs or unknown counters. Keep original numeric targets separate.
        valid=sufficient and len(values)==len(complete) and len({v[2] for v in values})==1
        raw={'baseline':median(v[0] for v in values),'next':median(v[1] for v in values)} if valid else None
        ratios_extra=[(a-b)/a if a else (0.0 if b==0 else None) for a,b,_ in values]
        reduction=median(ratios_extra) if valid and key not in ('preflight_required','preflight_executed') and all(v is not None for v in ratios_extra) else None
        supplemental_summary[key]={'comparable_pairs':len(values),'raw_medians':raw,'median_reduction':reduction,'status':'COMPARABLE' if valid else 'UNKNOWN_OR_INCOMPARABLE'}
    return {'scope':'SUPPLIED_MEASUREMENTS_ONLY','formal_accepted':False,'pairs':table,'complete_equal_pairs':len(complete),
            'total_pairs':len(pairs),'median_reduction':medians,'supplemental_summary':supplemental_summary,'quality_and_cost_candidate':quality,
            'minimum_candidate':bool(quality and speed_or_intervention),'targets':{k:medians[k] is not None and medians[k]>=v for k,v in [('elapsed_seconds',0.3),('tool_roundtrips',0.3),('master_interventions',0.5)]},
            'raw_medians':{k:{'baseline':median([o[k] for o,n in complete]),'next':median([n[k] for o,n in complete])} for k in ratios} if complete else {},
            'status':'CANDIDATE_NUMERIC_RESULT' if sufficient else 'NOT_MEASURED_OR_INCOMPLETE'}

def _host_original_locator(row):
    """Optional exact locator into the already deployed private Host-output route."""
    locator=row.get('host_original')
    fields={'request_id','source_run_id','private_run_id','artifact_id'}
    if (not isinstance(locator,dict) or set(locator) not in (fields,fields|{'stdout_span'})
            or not re.fullmatch(r'req_[a-f0-9]{24}',str(locator['request_id']))
            or any(type(locator[k]) is not int or locator[k]<=0 for k in ('source_run_id','private_run_id','artifact_id'))):
        raise Conflict('COMPARISON_HOST_ORIGINAL_LOCATOR_INVALID')
    if 'stdout_span' in locator:
        # The independently approved inventory can select an exact original
        # JSON object inside retained multi-record stdout. Pin both the full
        # stream and the byte span; never reserialize a parsed trial.
        span=locator['stdout_span']
        if (not isinstance(span,dict) or set(span)!={'offset','length','stdout_sha256'}
                or type(span['offset']) is not int or type(span['length']) is not int
                or span['offset']<0 or not 0<span['length']<=1048576
                or span['offset']+span['length']>1048576
                or not isinstance(span['stdout_sha256'],str)
                or not re.fullmatch(r'[a-f0-9]{64}',span['stdout_sha256'])):
            raise Conflict('COMPARISON_HOST_ORIGINAL_SPAN_INVALID')
    return locator


def read_comparison_host_original(row,snapshot):
    """Read original trial bytes from the existing authenticated Host receipt.

    The independently approved comparison inventory selects the original. The
    existing Host observation and private artifact reader verify both streams;
    neither candidate text, an archive's own manifest, nor a new trial is proof.
    No Host send, new artifact store, or permission is created.
    """
    import hashlib,time,zipfile
    from scripts.chat_host_observation_gh_restore import restore,private_host_output
    from cu40_next_adapters import bounded_gh_runner
    if snapshot.get('owner_current')!='https://github.com/G-ACE-inc/server-core/issues/445':
        raise Conflict('COMPARISON_HOST_ORIGINAL_SCOPE_INVALID')
    loc=_host_original_locator(row)
    # The original producer is the existing server-core common Host workflow,
    # and its private original is the existing TGserver publisher's artifact.
    run=bounded_gh_runner(time.monotonic()+20)
    observed=restore('G-ACE-inc/server-core',loc['source_run_id'],loc['request_id'],run=run)
    if (observed.get('request_id')!=loc['request_id'] or observed.get('run_id')!=loc['source_run_id']
            or observed.get('repository')!='G-ACE-inc/server-core' or observed.get('result_verified') is not True):
        raise Conflict('COMPARISON_HOST_RECEIPT_UNVERIFIED')
    streams=observed.get('stream_metadata')
    span=loc.get('stdout_span')
    stream_sha=span['stdout_sha256'] if span is not None else row['sha256']
    if (not isinstance(streams,dict) or streams.get('stdout',{}).get('sha256')!=stream_sha
            or type(streams['stdout'].get('bytes')) is not int or not 0<streams['stdout']['bytes']<=1048576):
        raise Conflict('COMPARISON_HOST_TRIAL_DIGEST_UNVERIFIED')
    with private_host_output(loc['private_run_id'],loc['request_id'],streams,run=run) as (path,proof):
        if (proof.get('repository')!='seigo-gace/TGserver' or proof.get('run_id')!=loc['private_run_id']
                or proof.get('artifact_id')!=loc['artifact_id'] or proof.get('request_id')!=loc['request_id']
                or proof.get('output_complete') is not True or proof.get('streams')!=streams):
            raise Conflict('COMPARISON_HOST_ARTIFACT_UNVERIFIED')
        with zipfile.ZipFile(path) as z:
            if z.getinfo('stdout.txt').file_size!=streams['stdout']['bytes']:
                raise Conflict('COMPARISON_HOST_TRIAL_SIZE_MISMATCH')
            raw=z.read('stdout.txt')
    if hashlib.sha256(raw).hexdigest()!=stream_sha:
        raise Conflict('COMPARISON_HOST_TRIAL_DIGEST_UNVERIFIED')
    if span is not None:
        end=span['offset']+span['length']
        if end>len(raw):raise Conflict('COMPARISON_HOST_ORIGINAL_SPAN_INVALID')
        raw=raw[span['offset']:end]
        if hashlib.sha256(raw).hexdigest()!=row['sha256']:
            raise Conflict('COMPARISON_HOST_TRIAL_DIGEST_UNVERIFIED')
    return raw


def compare_original_trials(snapshot, *, inventory_reader, original_reader, inventory_authorizer, trial_validator=None):
    """Use the owner's exact approved inventory and immutable trial originals.

    The reader returns original JSON bytes, not caller measurements. Missing or
    conflicting originals remain in the denominator. This is evidence for the
    independent comparison criterion, never a formal acceptance or run grant.
    """
    import json,hashlib
    from copy import deepcopy
    from cu40_next_runtime import digest
    if (not all(callable(x) for x in (inventory_reader,original_reader,inventory_authorizer))
            or (trial_validator is not None and not callable(trial_validator))):
        raise Conflict('COMPARISON_ORIGINAL_CAPABILITIES_REQUIRED')
    inventory=inventory_reader(deepcopy(snapshot))
    if not isinstance(inventory,list) or not inventory or len(inventory)>200:raise Conflict('COMPARISON_ORIGINAL_INVENTORY_INVALID')
    pairs=set();keys=set();ids=set()
    for row in inventory:
        required={'pair_id','engine','run_identity','ref','sha256'}
        if (not isinstance(row,dict) or set(row) not in (required,required|{'host_original'})
                or row['engine'] not in ('baseline','next') or not all(isinstance(row[k],str) and row[k] for k in ('pair_id','run_identity'))
                or not isinstance(row['ref'],str) or not row['ref'].startswith('https://github.com/')
                or not isinstance(row['sha256'],str) or not re.fullmatch(r'[a-f0-9]{64}',row['sha256'])):
            raise Conflict('COMPARISON_ORIGINAL_INVENTORY_INVALID')
        if 'host_original' in row:_host_original_locator(row)
        key=(row['pair_id'],row['engine'])
        if key in keys or row['run_identity'] in ids:raise Conflict('COMPARISON_ORIGINAL_RUN_REUSED')
        keys.add(key);pairs.add(row['pair_id']);ids.add(row['run_identity'])
    if inventory_authorizer(deepcopy(inventory),deepcopy(snapshot)) is not True:raise Conflict('COMPARISON_ORIGINAL_INVENTORY_UNAUTHORIZED')
    def unique(rows):
        out={}
        for k,v in rows:
            if k in out:raise ValueError('duplicate')
            out[k]=v
        return out
    def invalid(_):raise ValueError('nonfinite')
    verified=[];missing=[]
    for row in inventory:
        try:
            # Exact Host-backed rows use the real original producer's reader,
            # not a supplied alternate callback. Legacy owner originals retain
            # their existing callback and exact approved digest contract.
            reader=read_comparison_host_original if 'host_original' in row else original_reader
            raw=reader(deepcopy(row),deepcopy(snapshot))
            if not isinstance(raw,bytes) or len(raw)>1048576 or hashlib.sha256(raw).hexdigest()!=row['sha256']:raise ValueError('original')
            value=trial(json.loads(raw,object_pairs_hook=unique,parse_constant=invalid))
            if any(value[k]!=row[k] for k in ('pair_id','engine','run_identity')) or row['ref'] not in value['evidence_refs']:raise ValueError('identity')
            # Apply the same mapped-work verification after either actual
            # original reader. Host artifact authenticity alone is not proof
            # that the original belongs to the mapped trial or accepted work.
            if trial_validator is not None:trial_validator(deepcopy(value))
            verified.append(value)
        except (ValueError,TypeError,KeyError,RuntimeError,OSError):missing.append({'pair_id':row['pair_id'],'engine':row['engine'],'run_identity':row['run_identity']})
    if inventory_authorizer(deepcopy(inventory),deepcopy(snapshot)) is not True:raise Conflict('COMPARISON_ORIGINAL_AUTHORITY_CHANGED')
    result=compare(verified);result.update(scope='OWNER_ORIGINAL_TRIALS_ONLY',inventory_sha256=digest(inventory),
        declared_pairs=len(pairs),missing_originals=missing,formal_accepted=False)
    # Keep missing engines/pairs visible even if all originals for a pair
    # were absent. A verified subset cannot be a full comparison candidate.
    existing={r['pair_id'] for r in result['pairs']}
    for pair in sorted(pairs-existing):result['pairs'].append({'pair_id':pair,'classification':'ORIGINALS_UNAVAILABLE','baseline_result':'MISSING','next_result':'MISSING'})
    result['total_pairs']=len(pairs)
    if missing or len(keys)!=2*len(pairs):
        result.update(minimum_candidate=False,quality_and_cost_candidate=False,status='NOT_MEASURED_OR_INCOMPLETE',targets={k:False for k in result['targets']})
    return result


def comparison_readback_role(action_name, action):
    """Only the existing T21 execution and independent-confirmation mappings.

    A comparison is not a Host job/checkpoint. No other formal action can be
    closed by this evaluator, and no caller-provided numeric result is trusted.
    """
    if (action.get('owner_current')!='https://github.com/G-ACE-inc/server-core/issues/445'
            or action.get('runtime_route') is not None or action.get('host_request') is not None
            or action.get('owner_readback') is not None or action.get('verification_route')!='owner_execution_readback'
            or set(action.get('requirements',[]))!={'T21','T23','A07','A12','A13','V07','V12','V13'}
            or action.get('resources')!=['comparison']):return None
    if action_name=='T21-formal-authorized-matched-missions' and action.get('effect')=='mutate':return 'execution'
    if (action_name.startswith('T21-comparison-after-control-') and action.get('effect')=='observe'
            and action.get('depends_on')==['T21-formal-authorized-matched-missions']):return 'independent-confirmation'
    return None


def comparison_original_observation(snapshot, action, intent, candidate, *, installed_revision,
                                    inventory_reader, original_reader, inventory_authorizer):
    """Apply actual comparison originals to the exact original T21 operation.

    Missing or different-condition trials remain unresolved. Real failed or
    censored comparable attempts are measured outcomes, not quality acceptance;
    retain them so T23 can correct real shortcomings. The later independent
    confirmation must read the same inventory and result again.
    """
    from cu40_next_runtime import Observation,digest
    from cu40_next_adapters import owner_product_pair_role
    name=intent.get('action','');active_role=owner_product_pair_role(snapshot,name)
    role=active_role[2] if active_role is not None and active_role[0]=='comparison' else None
    if (role is None or candidate!={} or intent.get('owner_comparison_readback_only') is not True
            or intent.get('payload_digest')!=digest(action) or snapshot.get('goal',{}).get('actions',{}).get(name)!=action
            or snapshot.get('intents',{}).get(name)!=intent or snapshot.get('turn',{}).get('pending_actions',{}).get(name)!=intent.get('id')
            or intent.get('binding',{}).get('goal_identity')!=snapshot.get('goal_identity')
            or not re.fullmatch(r'[a-f0-9]{40}',str(installed_revision))):
        return Observation('UNKNOWN',detail='OWNER_COMPARISON_OPERATION_BINDING_INVALID')
    try:
        from cu40_next_adapters import delivery_children,_delivery_work
        producer=action['depends_on'][0] if role=='independent-confirmation' else name
        children=delivery_children(snapshot,producer)
        trial_validator=None
        if children:
            # The approved inventory is the actual set of mapped trial runs,
            # not a new measurement supplied after the mission finished.
            expected={}
            for child,mapped in children.items():
                ci=snapshot['intents'].get(child,{});spec=mapped.get('owner_trial')
                if not spec or not ci.get('id') or ci.get('payload_digest')!=digest(mapped) or ci.get('binding',{}).get('goal_identity')!=snapshot['goal_identity']:
                    return Observation('UNKNOWN',detail='OWNER_MATCHED_TRIAL_CHILD_NOT_EXECUTED')
                expected[ci['id']]=(child,spec)
            actual_inventory=inventory_reader
            def inventory_reader(state):
                rows=actual_inventory(state)
                if not isinstance(rows,list) or len(rows)!=len(expected) or {r.get('run_identity') for r in rows}!=set(expected):
                    raise Conflict('OWNER_MATCHED_TRIAL_INVENTORY_MISMATCH')
                return rows
            def trial_validator(value):
                child,spec=expected[value['run_identity']]
                if any(value[k]!=spec[k] for k in ('pair_id','engine','condition','required_requirements')):
                    raise Conflict('OWNER_MATCHED_TRIAL_CONDITIONS_CHANGED')
                if value['result']=='COMPLETE' and _delivery_work(snapshot,child) is None:
                    raise Conflict('OWNER_MATCHED_TRIAL_EFFECT_UNVERIFIED')
        result=compare_original_trials(snapshot,inventory_reader=inventory_reader,original_reader=original_reader,
                                       inventory_authorizer=inventory_authorizer,trial_validator=trial_validator)
    except (Conflict,ValueError,TypeError,KeyError,OSError):
        return Observation('UNKNOWN',detail='OWNER_COMPARISON_ORIGINAL_UNAVAILABLE')
    rows=result['pairs']
    if (result['declared_pairs']<3 or result['total_pairs']!=result['declared_pairs'] or result['missing_originals']
            or len(rows)!=result['declared_pairs'] or any(row['classification'] not in ('COMPLETE_PAIR','CENSORED_OR_FAILED')
                or row['baseline_result']=='NOT_MEASURED' or row['next_result']=='NOT_MEASURED' for row in rows)):
        return Observation('UNKNOWN',detail='OWNER_COMPARISON_MATCHED_ORIGINALS_INCOMPLETE')
    measured={'inventory_sha256':result['inventory_sha256'],'comparison_sha256':digest(result),
              'declared_pairs':result['declared_pairs'],'complete_equal_pairs':result['complete_equal_pairs'],
              'quality_and_cost_candidate':result['quality_and_cost_candidate'],'targets':result['targets'],
              'status':result['status'],'median_reduction':result['median_reduction'],
              'failed_or_censored_pairs':[row['pair_id'] for row in rows if row['classification']=='CENSORED_OR_FAILED'],
              'formal_acceptance':False,'evaluation_source_revision':installed_revision}
    if role=='independent-confirmation':
        producer=action['depends_on'][0];prior=snapshot['observations'].get(producer,{})
        original=snapshot['intents'].get(producer,{})
        if (original.get('state')!='OBSERVED' or original.get('owner_comparison_readback_only') is not True
                or prior.get('kind')!='OBSERVED' or prior.get('id')!=original.get('id')
                or prior.get('progress',{}).get('comparison')!=measured):
            return Observation('UNKNOWN',detail='OWNER_COMPARISON_PRODUCER_ORIGINAL_MISMATCH')
    return Observation('OBSERVED','owner-comparison-sha256:'+digest(result),installed_revision,
                       'OWNER_MATCHED_TRIALS_MEASURED_NOT_FORMAL_ACCEPTANCE',
                       progress={'comparison':measured,'comparison_role':role,'operation_id':intent['id']})
