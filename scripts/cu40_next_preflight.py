"""Exact-byte preflight for admitted Runtime paths. Not an authorization grant."""
import ast, hashlib, json, re, shlex, sys, time
from copy import deepcopy
from pathlib import Path
from cu40_next_runtime import Conflict, digest


def _sha(raw):return hashlib.sha256(raw).hexdigest()


def _json(raw):
    def pairs(items):
        d={}
        for k,v in items:
            if k in d:raise Conflict('PREFLIGHT_DUPLICATE_JSON_KEY')
            d[k]=v
        return d
    def bad(_):raise Conflict('PREFLIGHT_NONFINITE_JSON')
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=bad)


def host_binding(packet,action):
    """Bind the real serialized request, pinned author and selector, not caller flags."""
    from scripts import chat_host_command_prepare as author, chatgpt_isolated_request_select as selector, servercore_bounded_host_gateway_send as sender
    raw=packet['request_text'].encode('utf-8'); data=_json(raw); bounded=data['bounded_host_request']
    selected=selector.prepare_data(deepcopy(data))['bounded_host_request']
    command=bounded['command']; selected_command=selected['command']
    if (_sha(raw)!=packet['request_sha256'] or _sha(command.encode())!=packet['command_sha256']
            or _sha(selected_command.encode())!=packet['selected_command_sha256'] or packet['action_digest']!=digest(action)):
        raise Conflict('PREFLIGHT_COMMAND_BINDING_CHANGED')
    pins={m.__name__:_sha(Path(m.__file__).read_bytes()) for m in (author,selector,sender)}
    pins['host_contract']=_sha(Path(sender.DEFAULT_CONTRACT).read_bytes())
    return {'schema':'cu40-next.host-preflight.v1','operation_id':packet['operation_id'],'request_id':packet['request_id'],
        'request_sha256':packet['request_sha256'],'command_sha256':packet['command_sha256'],'selected_command_sha256':packet['selected_command_sha256'],
        'action_digest':digest(action),'target':{k:bounded.get(k) for k in ('host_target','repository','repo_sha','expected_sha','source_context','parallel_resources')},
        'validator_pins':pins,'python_parser':sys.version.split()[0],'method':'ADOPTED_ASSEMBLY_SELECTOR_AND_WIRE_VALIDATION',
        'runtime_environment':'UNVERIFIED_UNTIL_AUTHORIZED_TARGET_READBACK','authorization_granted':False,
        'scope':'SYNTAX_FORMAT_AND_MAPPED_TARGET_ONLY'}


def bind_host_preflight(packet,action,assembly):
    if (assembly.get('shell_syntax_checked') is not True or assembly.get('wire_format_verified') is not True
        or assembly.get('request_roundtrip_verified') is not True or assembly.get('dispatch_authorized') is not False):
        raise Conflict('PREFLIGHT_ASSEMBLY_NOT_VERIFIED')
    return host_binding(packet,action)


def require_host_preflight(packet,action):
    if not isinstance(packet.get('preflight'),dict):raise Conflict('PREFLIGHT_EVIDENCE_REQUIRED')
    if packet['preflight']!=host_binding(packet,action):raise Conflict('PREFLIGHT_EVIDENCE_STALE')
    return True


def validate_test_argv(argv,root,suite,allowed,*,module_roots=None):
    """The only admitted local development execution here is existing unittest.
    No user-supplied shell or alternate execution; argv and actual files bound.
    """
    from scripts.chat_host_command_prepare import validate_command,check_python
    start=time.monotonic();root=Path(root).resolve(strict=True)
    if not suite or not set(suite)<=set(allowed) or argv!=[sys.executable,'-m','unittest','-v',*suite]:raise Conflict('PREFLIGHT_LOCAL_TEST_ARGV_INVALID')
    roots=tuple(Path(p) for p in (module_roots if module_roots is not None else (root,)))
    if not roots or roots[0]!=root or len(set(roots))!=len(roots) or any(p.resolve(strict=True)!=p or not p.is_relative_to(root) or not p.is_dir() for p in roots):
        raise Conflict('PREFLIGHT_LOCAL_TEST_MODULE_ROOT_INVALID')
    files={}; parsed={}; selectors={}
    for target in suite:
        # These are explicitly admitted local unittest selectors, not arbitrary
        # module paths, options or shell fragments. Never import code to inspect it.
        if not isinstance(target,str) or not re.fullmatch(r'[A-Za-z_]\w*(?:\.[A-Za-z_]\w*){0,2}',target):
            raise Conflict('PREFLIGHT_LOCAL_TEST_ARGV_INVALID')
        parts=target.split('.');module=parts[0]+'.py'
        candidates=[base/module for base in roots if (base/module).exists() or (base/module).is_symlink()]
        if len(candidates)!=1:raise Conflict('PREFLIGHT_LOCAL_TEST_SOURCE_MISSING' if not candidates else 'PREFLIGHT_LOCAL_TEST_MODULE_AMBIGUOUS')
        path=candidates[0];name=path.relative_to(root).as_posix()
        if path.resolve()!=path or not path.is_file():raise Conflict('PREFLIGHT_LOCAL_TEST_SOURCE_MISSING')
        if name not in parsed:
            raw=path.read_bytes();check_python(raw);files[name]=_sha(raw);parsed[name]=ast.parse(raw)
        tree=parsed[name]
        if len(parts)==1:
            selectors[target]='MODULE_DISCOVERY';continue
        declared={n.name:n for n in tree.body if isinstance(n,(ast.ClassDef,ast.FunctionDef,ast.AsyncFunctionDef))}
        node=declared.get(parts[1])
        if node is None:
            # Imported or dynamically generated names cannot be certified by
            # this static check. Ask for a verified supported selector instead
            # of importing/executing an unverified module during preflight.
            raise Conflict('PREFLIGHT_LOCAL_TEST_SELECTOR_NOT_STATICALLY_DECLARED')
        if len(parts)==3:
            if not isinstance(node,ast.ClassDef):raise Conflict('PREFLIGHT_LOCAL_TEST_SELECTOR_NOT_STATICALLY_DECLARED')
            methods={n.name for n in node.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))}
            if parts[2] not in methods:raise Conflict('PREFLIGHT_LOCAL_TEST_SELECTOR_NOT_STATICALLY_DECLARED')
        selectors[target]='STATIC_DECLARATION_PRESENT' 
    # The shell representation is checked, but the actual execution is argv without shell.
    validation=validate_command(shlex.join(argv))
    return {'method':'ADOPTED_BASH_PYTHON_SYNTAX_AND_EXACT_UNITTEST_ARGV','argv_sha256':digest(argv),'cwd':str(root),
        'source':files,'selectors':selectors,'module_roots':[str(p) for p in roots],'python':sys.version.split()[0],'syntax_sha256':validation['command_sha256'],
        'elapsed_seconds':time.monotonic()-start,'authorization_granted':False}


def classify_preflight(error):
    code=str(error).split(':',1)[0]
    if code in ('HOST_COMMAND_SHELL_SYNTAX_INVALID','HOST_COMMAND_PYTHON_SYNTAX_INVALID','HOST_COMMAND_TEXT_INVALID'):return 'SYNTAX_ERROR'
    if code=='PREFLIGHT_LOCAL_TEST_SELECTOR_NOT_STATICALLY_DECLARED':return 'CLI_SELECTOR_UNVERIFIED'
    if code in ('HOST_COMMAND_SYNTAX_CHECK_UNAVAILABLE','PREFLIGHT_LOCAL_TEST_SOURCE_MISSING'):return 'DEPENDENCY_OR_VALIDATOR_UNAVAILABLE'
    if code.startswith('HOST_CURRENT_CONTRACT_'):return 'TARGET_CONTRACT_UNVERIFIED'
    if code.startswith('PREFLIGHT_') or code.startswith('HOST_PREPARED_') or code.startswith('HOST_SOURCE_'):return 'PRE_SEND_INPUT_OR_EVIDENCE_INVALID'
    return 'UNKNOWN'


def result_contract_compatibility(original, current):
    """Compare actual contract data. Old receipts must read their own commit pin."""
    a=deepcopy(original);b=deepcopy(current)
    old=a.pop('result_return');new=b.pop('result_return')
    old_extra=old.pop('successor_issue_numbers',[]);new_extra=new.pop('successor_issue_numbers',[])
    old_targets=[old['issue_number'],*old_extra];new_targets=[new['issue_number'],*new_extra]
    if (any(type(n) is not int or n<=0 for n in old_targets+new_targets)
        or len(new_targets)>9 or len(new_targets)!=len(set(new_targets)) or len(old_targets)!=len(set(old_targets))):raise Conflict('RESULT_CONTRACT_TARGET_INVALID')
    return {'old_targets':old_targets,'new_targets':new_targets,'append_only':a==b and old==new and new_targets[:len(old_targets)]==old_targets,
            'old_contract_sha256':digest(original),'new_contract_sha256':digest(current),'admission_granted':False}


def git_patch_preflight(root, patch, *, expected_head, expected_paths):
    """Official Git check, for an already admitted local checkout, not a Host grant."""
    import os,re,subprocess,shutil
    base=Path(root).resolve(strict=True); git=shutil.which('git')
    if not git:raise Conflict('PREFLIGHT_GIT_UNAVAILABLE')
    if not isinstance(patch,bytes) or not patch or len(patch)>8*1024*1024:raise Conflict('PREFLIGHT_PATCH_INVALID')
    if not re.fullmatch(r'[0-9a-f]{40}',expected_head):raise Conflict('PREFLIGHT_GIT_HEAD_INVALID')
    env={k:v for k,v in os.environ.items() if not k.startswith('GIT_')};env.update(GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL='/dev/null',LC_ALL='C')
    start=time.monotonic()
    def call(*args,data=None):
        p=subprocess.run([git,'-C',str(base),*args],input=data,capture_output=True,timeout=10,env=env)
        if p.returncode:raise Conflict('PREFLIGHT_GIT_PATCH_CHECK_FAILED' if 'apply' in args else 'PREFLIGHT_GIT_CHECKOUT_UNVERIFIED')
        return p.stdout
    if Path(call('rev-parse','--show-toplevel').decode().strip()).resolve()!=base or call('rev-parse','HEAD').decode().strip()!=expected_head:raise Conflict('PREFLIGHT_GIT_HEAD_CHANGED')
    call('diff','--quiet');call('diff','--cached','--quiet')
    stats=call('apply','--numstat','-z','-',data=patch);names=[]
    for row in stats.rstrip(b'\0').split(b'\0'):
        parts=row.split(b'\t',2)
        if len(parts)!=3 or not parts[2]:raise Conflict('PREFLIGHT_PATCH_PATH_UNSUPPORTED')
        name=parts[2].decode('utf-8');p=base/name
        if not p.is_relative_to(base) or p.resolve()!=p or '..' in Path(name).parts:raise Conflict('PREFLIGHT_PATCH_PATH_INVALID')
        names.append(name)
    if len(names)!=len(set(names)) or set(names)!=set(expected_paths):raise Conflict('PREFLIGHT_PATCH_SCOPE_CHANGED')
    call('apply','--check','--index','-',data=patch)
    return {'method':'GIT_APPLY_CHECK_INDEX','head':expected_head,'patch_sha256':_sha(patch),'paths':sorted(names),'git_version':call('--version').decode().strip(),'elapsed_seconds':time.monotonic()-start,'authorization_granted':False}
