"""Durable, non-dispatching Host request assembly for native GPT packets.

Use adopted author/selector/sender verbatim. Only the owning Runtime can reserve
and persist a packet; preparation never grants Host authority. No credentials,
network calls, or new dispatch mechanism are introduced by this module.
"""
import json
import re
from copy import deepcopy
from hashlib import sha1, sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from cu40_next_runtime import Conflict, Observation, digest

REQ = re.compile(r'req_[a-f0-9]{24}\Z')
SHA = re.compile(r'[a-f0-9]{40}\Z')
HEX64 = re.compile(r'[a-f0-9]{64}\Z')
PREFIX = '.github/chat-host-requests/'


def assemble_host_packet(action, intent, turn, source, *, assemble=None):
    """Prepare exact request bytes, bound to the original action and scope.

    The caller explicitly supplies a source already covered by the mapping's
    source digest. No caller flag can turn syntax checks into permission.
    The request is returned to GPT only after Runtime CAS/readback.
    """
    from scripts.chat_host_command_prepare import assemble_request
    assemble = assemble or assemble_request
    spec = action.get('host_request')
    if not isinstance(spec, dict) or set(spec) != {'draft','language','source_sha256'}:
        raise Conflict('HOST_REQUEST_MAPPING_INVALID')
    if (not isinstance(source,str) or not source or not HEX64.fullmatch(str(spec['source_sha256']))
            or sha256(source.encode('utf-8')).hexdigest()!=spec['source_sha256']):
        raise Conflict('HOST_SOURCE_DIGEST_MISMATCH')
    if len(source.encode('utf-8'))>180000: raise Conflict('HOST_SOURCE_TOO_LARGE')
    if intent.get('payload_digest')!=digest(action): raise Conflict('HOST_ACTION_DIGEST_MISMATCH')
    draft=deepcopy(spec['draft'])
    if not isinstance(draft,dict) or set(draft)!={'chat_decision_checkpoint','bounded_host_request','gitops_request','source_reflect_request'}:
        raise Conflict('HOST_REQUEST_DRAFT_INVALID')
    checkpoint=draft['chat_decision_checkpoint']; bounded=draft['bounded_host_request']
    if (not isinstance(checkpoint,dict) or checkpoint.get('scope')!=turn.get('scope')
            or checkpoint.get('scope')!={'current':action['owner_current'],'intent':action['intent']}
            or checkpoint.get('profile')!='GPT_CHAT' or checkpoint.get('phase')!='START'
            or checkpoint.get('remaining_actions')!=[intent.get('action')]
            or checkpoint.get('mutation_scope')!=turn.get('mutation_scope')
            or not isinstance(bounded,dict) or bounded.get('enabled') is not True
            or bounded.get('command_id')!='host.command' or 'command' in bounded
            or draft['gitops_request']!={'enabled':False} or draft['source_reflect_request']!={'enabled':False}):
        raise Conflict('HOST_REQUEST_SCOPE_OR_EFFECT_INVALID')
    if not isinstance(bounded.get('parallel_resources'),list) or sorted(bounded['parallel_resources'])!=sorted(action['resources']):
        raise Conflict('HOST_RESOURCE_BINDING_MISMATCH')
    if action.get('effect')=='mutate' and turn.get('mutation_scope')=='read_only':
        raise Conflict('HOST_EFFECT_NOT_ALLOWED')
    # Temporary author files are not a second persistence store. Their content
    # is returned exactly, then persisted atomically in the owning snapshot.
    with TemporaryDirectory(prefix='cu40-next-author-') as tmp:
        root=Path(tmp); directory=root/'.github/chat-host-requests';directory.mkdir(parents=True)
        draft_path=root/'draft.json';draft_path.write_text(json.dumps(draft,ensure_ascii=False,allow_nan=False),encoding='utf-8')
        source_path=root/'command';source_path.write_bytes(source.encode('utf-8'))
        proof=assemble(draft_path,source_path,directory,spec['language'])
        path=Path(proof['request_file']); raw=path.read_bytes()
        if path.parent!=directory or not REQ.fullmatch(path.stem): raise Conflict('HOST_REQUEST_PATH_INVALID')
    if (proof.get('dispatch_authorized') is not False or proof.get('wire_format_verified') is not True
            or proof.get('request_roundtrip_verified') is not True
            or proof.get('request_sha256')!=sha256(raw).hexdigest()
            or proof.get('request_bytes')!=len(raw)):
        raise Conflict('HOST_ASSEMBLY_EVIDENCE_INVALID')
    packet={'operation_id':intent['id'],'action_digest':intent['payload_digest'],
            'request_id':path.stem,'path':PREFIX+path.name,'request_sha256':proof['request_sha256'],
            'request_blob':sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest(),
            'command_sha256':proof['authored_command_sha256'], 'selected_command_sha256':proof['selected_command_sha256'],
            'request_text':raw.decode('utf-8'),'source_text':source,'request_bytes':len(raw),
            'syntax_checked':proof['shell_syntax_checked'], 'python_blocks_checked':proof['python_blocks_checked'],
            'dispatch_authorized':False,'state':'PREPARED_ONLY'}
    from cu40_next_preflight import bind_host_preflight
    packet['preflight']=bind_host_preflight(packet,action,proof)
    return packet


def validate_prepared(packet, action, intent, turn):
    """Validate persisted packet's full byte identity before reuse/readback."""
    if (not isinstance(packet,dict) or packet.get('operation_id')!=intent.get('id')
            or packet.get('action_digest')!=digest(action) or packet.get('dispatch_authorized') is not False
            or packet.get('state')!='PREPARED_ONLY' or not REQ.fullmatch(str(packet.get('request_id','')))
            or packet.get('path')!=PREFIX+packet['request_id']+'.json'):
        raise Conflict('HOST_PREPARED_BINDING_INVALID')
    from scripts.chatgpt_isolated_request_select import prepare_data
    from scripts.chat_host_command_prepare import python_command
    from scripts import servercore_bounded_host_gateway_send as sender
    raw=packet['request_text'].encode('utf-8'); data=json.loads(raw)
    spec=action['host_request']; command=data['bounded_host_request']['command']
    source=packet.get('source_text')
    if source is None:
        # Older packets can be verified only if their exact original source is
        # recoverable from the deterministic authored wrapper and its hash.
        candidates=[command] if spec['language']=='bash' else [''.join(command.splitlines(keepends=True)[1:-1])]
        candidates += [v.rstrip('\n') for v in candidates]
        candidates += [v.replace('\n','\r\n') for v in candidates]
        source=next((v for v in candidates if sha256(v.encode()).hexdigest()==spec['source_sha256']),None)
    if not isinstance(source,str) or sha256(source.encode()).hexdigest()!=spec['source_sha256']:
        raise Conflict('HOST_PREPARED_SOURCE_MISMATCH')
    normalized=source.replace('\r\n','\n')
    if command!=(python_command(normalized,validate=False) if spec['language']=='python' else normalized):
        raise Conflict('HOST_PREPARED_SOURCE_MISMATCH')
    if (len(raw)!=packet['request_bytes'] or sha256(raw).hexdigest()!=packet['request_sha256']
            or sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()!=packet['request_blob']
            or sha256(data['bounded_host_request']['command'].encode()).hexdigest()!=packet['command_sha256']
            or data['chat_decision_checkpoint']['scope']!=turn['scope']):
        raise Conflict('HOST_PREPARED_BYTES_CHANGED')
    draft=deepcopy(data);draft['bounded_host_request'].pop('command')
    if draft!=action['host_request']['draft']: raise Conflict('HOST_PREPARED_DRAFT_CHANGED')
    selected=prepare_data(deepcopy(data))['bounded_host_request']
    selected_command=selected['command']; expected=selected['expected_sha']
    wire=sender.validate_cli('host.command','0'*40 if expected=='GITHUB_WORKFLOW_SHA' else expected,
        sender.load_contract(sender.DEFAULT_CONTRACT),repository=selected.get('repository'),repo_sha=selected.get('repo_sha'),
        host_command=selected_command,host_target=selected.get('host_target') or None,
        source_preflight=selected.get('source_preflight') is True,parallel_resources=selected.get('parallel_resources'))
    if wire['command']!=selected_command or packet.get('selected_command_sha256')!=sha256(selected_command.encode()).hexdigest():
        raise Conflict('HOST_PREPARED_SELECTED_COMMAND_MISMATCH')
    if sorted(data['bounded_host_request'].get('parallel_resources',[]))!=sorted(action['resources']):
        raise Conflict('HOST_RESOURCE_BINDING_MISMATCH')
    return packet


def prepared_host_verifier(receipt_route):
    """Verify a candidate's actual original commit/run, not its success flag.

    The prepared packet is injected by Runtime from its persisted reservation;
    the submitting GPT cannot choose a new request ID or byte digest.
    """
    def verify(action,intent,candidate):
        packet=intent.get('prepared_host')
        if not isinstance(packet,dict) or set(candidate)!={'commit_sha','run_id'}:
            return Observation('FAILED',detail='HOST_CANDIDATE_INVALID')
        if not SHA.fullmatch(str(candidate['commit_sha'])) or type(candidate['run_id']) is not int or candidate['run_id']<=0:
            return Observation('FAILED',detail='HOST_CANDIDATE_PROVENANCE_INVALID')
        mapped={**action,'effect':'observe','source_revision':candidate['commit_sha'],'request_id':packet['request_id'],
                'request_blob':packet['request_blob'],'run_id':candidate['run_id'],
                'expected_request_sha256':packet['request_sha256'], 'expected_command_sha256':packet['selected_command_sha256'],
                'require_host_success':True}
        result=receipt_route.run(mapped,intent)
        # The trusted receipt reader verified the concrete commit/request/Run.
        # Rebind only its correlated terminal failure to the original action.
        if result.kind=='FAILED' and result.failure_binding is not None:
            from cu40_next_runtime import verified_failure
            expected=verified_failure(mapped,intent,result.evidence,result.revision,result.detail,category=result.failure_binding.get('category'))
            if expected.failure_binding==result.failure_binding:
                return verified_failure(action,intent,result.evidence,result.revision,result.detail,category=result.failure_binding['category'])
        return result
    return verify


def github_request_publish(action,intent,*,run=None):
    """Existing GitHub request spool create-only transport, never a retry.

    Must be installed by the authorized owning Runtime; not exposed to CLI
    input. Caller has persisted the send intent and checked authority. Uses
    existing gh auth, no new permissions. API response is NOT execution proof.
    """
    import base64,subprocess,time
    from urllib.parse import quote
    packet=intent.get('prepared_host',{})
    if intent.get('host_stage')!='SEND_INTENT_PERSISTED' or not intent.get('send_intent_at'):
        raise Conflict('HOST_SEND_INTENT_NOT_DURABLE')
    if (packet.get('operation_id')!=intent.get('id') or packet.get('action_digest')!=digest(action)
            or not REQ.fullmatch(str(packet.get('request_id',''))) or packet.get('path')!=PREFIX+packet['request_id']+'.json'):
        raise Conflict('HOST_SEND_PACKET_INVALID')
    raw=packet['request_text'].encode('utf-8')
    if (len(raw)!=packet['request_bytes'] or sha256(raw).hexdigest()!=packet['request_sha256']
            or sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()!=packet['request_blob']):raise Conflict('HOST_SEND_BYTES_CHANGED')
    from cu40_next_preflight import require_host_preflight
    require_host_preflight(packet,action)
    if run is None:
        proof=intent.get('current_host_contract',{})
        if (proof.get('append_only') is not True or proof.get('admission_granted') is not False
            or proof.get('request_id')!=packet['request_id'] or proof.get('request_sha256')!=packet['request_sha256']
            or not SHA.fullmatch(str(proof.get('revision',''))) or not SHA.fullmatch(str(proof.get('blob','')))):
            raise Conflict('HOST_CURRENT_CONTRACT_EVIDENCE_REQUIRED')
    deadline=intent.get('io_deadline_monotonic',time.monotonic()+15); remaining=deadline-time.monotonic()
    if remaining<=0:raise TimeoutError('HOST_SEND_BUDGET_EXHAUSTED')
    # Omitting sha deliberately makes this create-only, never overwrite.
    payload=json.dumps({'message':'CU40 next request '+packet['request_id'],'branch':'main','content':base64.b64encode(raw).decode('ascii')},separators=(',',':'))
    result=(run or subprocess.run)(['gh','api','--method','PUT','repos/G-ACE-inc/server-core/contents/'+quote(packet['path'],safe='/'),'--input','-'],input=payload,text=True,capture_output=True,check=True,timeout=min(remaining,15))
    response=json.loads(result.stdout)
    if (response.get('content',{}).get('sha')!=packet['request_blob'] or response.get('content',{}).get('path')!=packet['path']
            or not SHA.fullmatch(str(response.get('commit',{}).get('sha','')))):raise Conflict('HOST_SEND_RESPONSE_UNVERIFIED')
    return {'commit_sha':response['commit']['sha'],'request_id':packet['request_id']}
