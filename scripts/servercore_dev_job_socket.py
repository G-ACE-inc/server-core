#!/usr/bin/env python3
"""Trusted Host-side Docker provisioner for isolated development jobs (UNIX socket only).

Design authority: docs/SERVER_CORE_DESIGN.md section 16.11. Separate admin1 user-level Host
service so the low-privilege Receiver and the executed code never hold Docker authority.

One generic job = one disposable non-root container (no network, read-only rootfs, all caps
dropped, bounded CPU/memory/pids/time/output) whose ONLY mount is a per-session workspace that
is a git clone nested inside the registered canonical parent (`<root>/.worktrees/dev-jobs/<session>`).
Admission (all fail closed): committed contract `dev_job` registry, committed design digest,
registered repository/owner/branch, exact Host HEAD == expected_sha, strict ids, argv bounds,
replay record, per-session lock. The host never runs git inside a workspace after creation
(workspace content is untrusted); inspection of the workspace runs inside the sandbox too.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socketserver
import stat
import subprocess
import threading
import time

SOCKET_PATH = Path("/run/gace/servercore-dev-job.sock")
ROOT = Path("/home/admin1/server-core")
STATE_DIR = Path("/home/admin1/logs/servercore-dev-jobs")
CONTRACT_REL = "operations/github-project-bounded-host.json"
DESIGN_REL = "docs/SERVER_CORE_DESIGN.md"
DESIGN_HEADING = "### 16.11 "
SCHEMA = "gace.servercore-dev-job.request/v1"
KEYS = {"schema", "id", "repository", "expected_sha", "session", "argv", "timeout_s", "fresh"}
REQ_ID = re.compile(r"^req_[0-9a-f]{24}$")
SHA = re.compile(r"^[0-9a-f]{40}$")
REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*$")
EXECUTABLE = re.compile(r"^[a-z][a-z0-9_.-]{0,31}$")
MAX_REQUEST = 4096
MAX_ARGV = 8
MAX_ARG_CHARS = 1200
MAX_ARGV_TOTAL = 2400
MAX_TIMEOUT = 15
CAPTURE_CAP = 256 * 1024
RESULT_CHARS = 8000
MAX_SESSIONS = 8
SESSION_TTL_SECONDS = 24 * 3600
SESSION_EVICT_IDLE_SECONDS = 3600  # at the cap only sessions idle this long may be reclaimed (active work is protected)
WORKSPACE_BYTES = 200 * 1024 * 1024
DOCKER_CANDIDATES = ("/usr/bin/docker", "/usr/local/bin/docker")
CLEAN_ENV = {"PATH": "/usr/bin:/bin", "HOME": "/home/admin1"}
_SLOTS = threading.BoundedSemaphore(2)


class JobError(Exception):
    pass


def git(root, *args, runner=subprocess.run):
    cmd = ["git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
           "-c", "safe.directory=" + str(root), "-C", str(root), *args]
    try:
        return runner(cmd, capture_output=True, text=True, timeout=30, check=False, env=CLEAN_ENV)
    except (OSError, subprocess.TimeoutExpired):
        raise JobError("HOST_GIT_FAILED") from None


def committed_text(root, rel):
    result = git(root, "show", "HEAD:" + rel)
    if result.returncode:
        raise JobError("COMMITTED_FILE_MISSING")
    return result.stdout


def design_section_digest(text):
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.startswith(DESIGN_HEADING)), None)
    if start is None:
        raise JobError("DESIGN_NOT_VERIFIED")
    end = len(lines)
    for i in range(start + 1, len(lines)):
        if lines[i].startswith("## ") or lines[i].startswith("### "):
            end = i
            break
    return hashlib.sha256("\n".join(lines[start:end]).rstrip().encode("utf-8")).hexdigest()


def load_policy(root=ROOT):
    """Authority is the COMMITTED contract + COMMITTED design section at Host HEAD only."""
    try:
        contract = json.loads(committed_text(root, CONTRACT_REL))
        policy = contract["dev_job"]
    except (ValueError, KeyError, TypeError):
        raise JobError("CONTRACT_INVALID") from None
    if "dev.job" not in (contract.get("allowed_command_ids") or []) or contract.get("command_effects", {}).get("dev.job") != "dev_job":
        raise JobError("COMMAND_NOT_REGISTERED")
    for key in ("image", "design_section_sha256", "registered_repositories", "allowed_executables"):
        if key not in policy:
            raise JobError("CONTRACT_INVALID")
    if design_section_digest(committed_text(root, DESIGN_REL)) != policy["design_section_sha256"]:
        raise JobError("DESIGN_NOT_VERIFIED")
    return policy


def select_registered_checkout(repository, entry, request, policy):
    """An optional owner-committed exact pin and session, never caller-supplied paths.

    Existing single-root registrations retain their behavior. An independent
    checkout may only be selected by the exact SHA AND already admitted session.
    No grant is inferred from a Branch name, GitHub push permission or a request.
    """
    candidates = entry.get("isolated_checkouts", [])
    if not isinstance(candidates, list) or len(candidates) > MAX_SESSIONS:
        raise JobError("ISOLATED_CHECKOUT_REGISTRY_INVALID")
    if not candidates:
        return entry
    seen_shas, seen_sessions, roots = set(), set(), []
    primary = Path(entry["root"])
    other_primary_roots = [Path(x["root"]) for repo, x in policy["registered_repositories"].items()
                           if repo != repository and isinstance(x, dict) and isinstance(x.get("root"), str)]
    selected = None
    required = {"owner", "root", "branch", "expected_sha", "project_item",
                "owner_current", "change_unit", "mutation_owner", "sessions"}
    for item in candidates:
        if not isinstance(item, dict) or set(item) != required:
            raise JobError("ISOLATED_CHECKOUT_REGISTRY_INVALID")
        if not all(isinstance(item[k], str) and item[k] for k in required - {"sessions"}):
            raise JobError("ISOLATED_CHECKOUT_REGISTRY_INVALID")
        root = Path(item["root"])
        branch = item["branch"]
        sha = item["expected_sha"]
        current = re.fullmatch(r"https://github\.com/" + re.escape(repository) + r"/issues/([1-9][0-9]*)", item["owner_current"])
        sessions = item["sessions"]
        if (item["owner"] != entry["owner"] or not SHA.fullmatch(sha)
                or sha in seen_shas or not root.is_absolute() or ".." in root.parts
                or str(root) != item["root"] or not primary.is_absolute()
                or root != primary / ".worktrees" / item["change_unit"].lower()
                or any(root == r or root.is_relative_to(r) or r.is_relative_to(root)
                       for r in other_primary_roots + roots)
                or branch in entry.get("allowed_branches", [entry["branch"]])
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./-]{0,159}", branch)
                or ".." in branch or branch.endswith(("/", "."))
                or not re.fullmatch(r"PVTI_[A-Za-z0-9_-]+", item["project_item"])
                or current is None or item["change_unit"] != "CU" + current.group(1)
                or item["mutation_owner"] != "GPT_CHAT"
                or not isinstance(sessions, list) or not 1 <= len(sessions) <= MAX_SESSIONS
                or any(not isinstance(x, str) or not REQ_ID.fullmatch(x) for x in sessions)
                or len(set(sessions)) != len(sessions) or seen_sessions.intersection(sessions)):
            raise JobError("ISOLATED_CHECKOUT_REGISTRY_INVALID")
        seen_shas.add(sha)
        seen_sessions.update(sessions)
        roots.append(root)
        pin_match = sha == request["expected_sha"]
        session_match = request["session"] in sessions
        if pin_match != session_match:
            raise JobError("ISOLATED_CHECKOUT_SESSION_OR_SHA_DENIED")
        if pin_match:
            binding = hashlib.sha256(json.dumps(item, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            selected = {**item, "allowed_branches": [branch], "candidate_binding_sha256": binding,
                        "candidate_primary_root": str(primary)}
    return selected or entry


def propose_cu445_checkout(*, expected_sha, sessions, project_control, root=ROOT):
    """Prepare an exact registry entry for owner review, without granting it.

    Use the existing committed policy and actual Project item/owner readback.
    No session is invented, no registry is written, and no runtime is started.
    The returned proposal is not admission.
    """
    from copy import deepcopy
    root = Path(root)
    repository = "G-ACE-inc/server-core"
    owner = "https://github.com/G-ACE-inc/server-core/issues/445"
    if (root != Path(ROOT) or not SHA.fullmatch(str(expected_sha))
            or not isinstance(sessions, list) or not sessions
            or any(not isinstance(x, str) or not REQ_ID.fullmatch(x) for x in sessions)):
        raise JobError("OWNER_REGISTRATION_PROPOSAL_INVALID")
    path = root / "scripts/github_project_control.py"
    if (not getattr(project_control, "__file__", None) or path.resolve(strict=True) != path
            or Path(project_control.__file__).resolve(strict=True) != path
            or committed_text(root, "scripts/github_project_control.py") != path.read_text(encoding="utf-8")):
        raise JobError("OWNER_RUNTIME_PROVIDER_SOURCE_UNVERIFIED")
    policy = load_policy(root)
    primary = policy["registered_repositories"][repository]
    contract = json.loads(committed_text(root, "operations/github-project-control.json"))
    project_control.validate_contract(contract)
    project_control.verify_project_identity(contract)
    item = project_control.find_item_id(owner, contract)
    if any(x.get("change_unit") == "CU445" for x in primary.get("isolated_checkouts", [])):
        raise JobError("OWNER_REGISTRATION_ALREADY_EXISTS_REVIEW_REQUIRED")
    # Read the actual exact candidate checkout, rather than assuming that
    # the historical development branch is the current reviewed branch.
    # The canonical root, SHA, Project and session checks remain unchanged.
    # This proposal grants nothing and never moves or updates a checkout.
    candidate_root = Path(primary["root"]) / ".worktrees/cu445"
    if (not candidate_root.is_absolute() or candidate_root != Path(os.path.realpath(candidate_root))
            or candidate_root.is_symlink() or not (candidate_root / ".git").is_dir()
            or (candidate_root / ".git").is_symlink()):
        raise JobError("REGISTERED_ROOT_DENIED")
    branch = git(candidate_root, "symbolic-ref", "--short", "-q", "HEAD")
    if branch.returncode or branch.stdout.strip() not in (
            "feat/cu445-next-agent-loop", "feat/cu445-native-exchange-rev989-review"):
        raise JobError("OWNER_REGISTRATION_REVIEW_BRANCH_REQUIRED")
    dirty = git(candidate_root, "status", "--porcelain", "--untracked-files=all")
    if dirty.returncode or dirty.stdout.strip():
        raise JobError("OWNER_REGISTRATION_CANDIDATE_DIRTY")
    entry = {"owner": primary["owner"], "root": str(candidate_root),
             "branch": branch.stdout.strip(), "expected_sha": expected_sha,
             "project_item": item, "owner_current": owner, "change_unit": "CU445",
             "mutation_owner": "GPT_CHAT", "sessions": list(sessions)}
    # Validate the proposal with the actual existing registry selector, but
    # only against a private copy. The committed contract remains unchanged.
    proposed = deepcopy(policy)
    target = proposed["registered_repositories"][repository]
    target.setdefault("isolated_checkouts", []).append(entry)
    for session in sessions:
        selected = select_registered_checkout(repository, target,
            {"session": session, "expected_sha": expected_sha}, proposed)
        candidate = check_registered_root(selected, root)
        check_head(candidate, selected, expected_sha)
        verify_candidate_origin(candidate, repository, selected)
    if project_control.read_registered_owner_project(entry, contract)["item_id"] != item:
        raise JobError("OWNER_RUNTIME_PROJECT_ITEM_MISMATCH")
    return {"registry_entry": entry, "candidate_binding_sha256": selected["candidate_binding_sha256"],
            "proposal_only": True, "registry_written": False, "dispatch_authorized": False}


def verify_candidate_origin(root, repository, entry):
    if "candidate_binding_sha256" not in entry:
        return
    # Use a nested independent clone, like the existing dev-job checkout.
    # Do not accept a linked worktree or shared Git metadata as a new root.
    common = git(root, "rev-parse", "--git-common-dir")
    top = git(root, "rev-parse", "--show-toplevel")
    common_path = Path(common.stdout.strip())
    if not common_path.is_absolute():
        common_path = root / common_path
    if (common.returncode or top.returncode or not common.stdout.strip()
            or Path(top.stdout.strip()) != root or common_path.resolve() != root / ".git"):
        raise JobError("ISOLATED_CHECKOUT_GIT_IDENTITY_DENIED")
    remote = git(root, "config", "--get", "remote.origin.url")
    allowed = {f"https://github.com/{repository}", f"https://github.com/{repository}.git",
               f"git@github.com:{repository}", f"git@github.com:{repository}.git",
               f"ssh://git@github.com/{repository}.git"}
    if remote.returncode or remote.stdout.strip() not in allowed:
        raise JobError("ISOLATED_CHECKOUT_ORIGIN_DENIED")


def validate(value, policy):
    if not isinstance(value, dict) or set(value) != KEYS or value.get("schema") != SCHEMA:
        raise JobError("REQUEST_SHAPE_INVALID")
    for key in ("id", "session"):
        if not isinstance(value[key], str) or not REQ_ID.fullmatch(value[key]):
            raise JobError("REQUEST_ID_INVALID" if key == "id" else "SESSION_INVALID")
    if not isinstance(value["expected_sha"], str) or not SHA.fullmatch(value["expected_sha"]):
        raise JobError("EXPECTED_SHA_INVALID")
    repository = value["repository"]
    if not isinstance(repository, str) or not REPO.fullmatch(repository):
        raise JobError("REPOSITORY_INVALID")
    entry = (policy.get("registered_repositories") or {}).get(repository)
    if not isinstance(entry, dict) or repository.split("/")[0] != entry.get("owner"):
        raise JobError("REPOSITORY_NOT_REGISTERED")
    argv = value["argv"]
    if not isinstance(argv, list) or not 1 <= len(argv) <= MAX_ARGV \
            or any(not isinstance(a, str) or not 1 <= len(a) <= MAX_ARG_CHARS or "\x00" in a for a in argv) \
            or sum(len(a) for a in argv) > MAX_ARGV_TOTAL:
        raise JobError("ARGV_INVALID")
    if not EXECUTABLE.fullmatch(argv[0]) or argv[0] not in policy["allowed_executables"]:
        raise JobError("EXECUTABLE_NOT_ALLOWED")
    if type(value["timeout_s"]) is not int or not 1 <= value["timeout_s"] <= MAX_TIMEOUT:
        raise JobError("TIMEOUT_INVALID")
    if type(value["fresh"]) is not bool:
        raise JobError("FRESH_INVALID")
    return value, select_registered_checkout(repository, entry, value, policy)


def check_registered_root(entry, root=ROOT):
    path = Path(str(entry.get("root", "")))
    if not path.is_absolute() or path != Path(os.path.realpath(path)) or path.is_symlink() or not (path / ".git").is_dir():
        raise JobError("REGISTERED_ROOT_DENIED")
    if "candidate_binding_sha256" in entry:
        primary = Path(str(entry.get("candidate_primary_root", "")))
        if (not primary.is_absolute() or primary != Path(os.path.realpath(primary))
                or not (primary / ".git").is_dir() or (primary / ".git").is_symlink()
                or not re.fullmatch(r"CU[1-9][0-9]*", str(entry.get("change_unit", "")))
                or path != primary / ".worktrees" / entry["change_unit"].lower()
                or (path / ".git").is_symlink()):
            raise JobError("REGISTERED_ROOT_DENIED")
    elif path != Path(root) and not str(path).startswith("/home/admin1/projects/"):
        raise JobError("REGISTERED_ROOT_DENIED")
    return path


def check_head(root, entry, expected_sha):
    head = git(root, "rev-parse", "HEAD")
    branch = git(root, "symbolic-ref", "--short", "-q", "HEAD")
    if head.returncode or head.stdout.strip() != expected_sha:
        raise JobError("STALE_SHA")
    registered = entry.get("branch")
    branches = entry.get("allowed_branches", [registered])
    if (not isinstance(branches, list) or not branches or
            any(not isinstance(b, str) or not b or b.startswith("-") for b in branches) or
            registered not in branches):
        raise JobError("REGISTERED_BRANCHES_INVALID")
    if branch.returncode == 0:
        if branch.stdout.strip() not in branches:
            raise JobError("BRANCH_NOT_REGISTERED")
        return
    for registered_branch in branches:
        for ref in (registered_branch, "origin/" + registered_branch,
                    "refs/heads/" + registered_branch, "refs/remotes/origin/" + registered_branch):
            tip = git(root, "rev-parse", "-q", ref)
            if tip.returncode == 0 and tip.stdout.strip() == head.stdout.strip():
                return
    raise JobError("BRANCH_NOT_REGISTERED")


def _real_dir(path):
    info = os.lstat(path)
    return stat.S_ISDIR(info.st_mode)


def workspace_base(registered_root):
    """`<root>/.worktrees/dev-jobs`, created with no symlink component; always strictly inside root."""
    current = Path(registered_root)
    for part in (".worktrees", "dev-jobs"):
        current = current / part
        if current.is_symlink():
            raise JobError("WORKSPACE_PATH_SYMLINK_DENIED")
        if not current.exists():
            current.mkdir(mode=0o755)
            os.chmod(current, 0o755)
        elif not _real_dir(current):
            raise JobError("WORKSPACE_PATH_DENIED")
    if not str(os.path.realpath(current)).startswith(str(registered_root) + "/"):
        raise JobError("WORKSPACE_ESCAPE_DENIED")
    return current


def workspace_path(base, session):
    if not REQ_ID.fullmatch(session):
        raise JobError("SESSION_INVALID")
    path = Path(base) / session
    if path.is_symlink() or (path.exists() and not _real_dir(path)):
        raise JobError("WORKSPACE_PATH_SYMLINK_DENIED")
    if os.path.dirname(os.path.realpath(path)) != os.path.realpath(base):
        raise JobError("WORKSPACE_ESCAPE_DENIED")
    return path


def docker_binary(candidates=DOCKER_CANDIDATES):
    for candidate in candidates:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    raise JobError("DOCKER_BINARY_MISSING")


def sandbox_argv(binary, name, workspace, image, argv):
    """The ONLY docker invocation shape. No input field can add a mount, network, env or capability."""
    return [binary, "run", "--rm", "--name", name, "--pull", "never", "--network", "none",
            "--user", "1000:1000", "--read-only", "--tmpfs", "/tmp:rw,size=64m,mode=1777",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
            "--pids-limit", "128", "--memory", "512m", "--memory-swap", "512m", "--cpus", "1",
            "--label", "gace.dev-job=1",
            "--mount", "type=bind,src=%s,dst=/work" % workspace, "--workdir", "/work",
            "-e", "HOME=/tmp", "-e", "GIT_CONFIG_NOSYSTEM=1", "-e", "GIT_CONFIG_GLOBAL=/dev/null",
            "-e", "GIT_CONFIG_COUNT=1", "-e", "GIT_CONFIG_KEY_0=safe.directory", "-e", "GIT_CONFIG_VALUE_0=/work",
            "--entrypoint", argv[0], image, *argv[1:]]


def run_bounded(argv, timeout, kill_argv=None):
    """Run with wall-clock and output bounds. Returns (rc, stdout, stderr, timed_out, output_exceeded)."""
    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=CLEAN_ENV)
    buffers = {"out": bytearray(), "err": bytearray()}
    exceeded = threading.Event()

    def pump(stream, key):
        while True:
            chunk = stream.read(4096)
            if not chunk:
                return
            room = CAPTURE_CAP - len(buffers[key])
            buffers[key].extend(chunk[:max(room, 0)])
            if len(chunk) > room:
                exceeded.set()
                proc.kill()
                return

    threads = [threading.Thread(target=pump, args=(proc.stdout, "out"), daemon=True),
               threading.Thread(target=pump, args=(proc.stderr, "err"), daemon=True)]
    for thread in threads:
        thread.start()
    timed_out = False
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        proc.kill()
        proc.wait()
    for thread in threads:
        thread.join(timeout=5)
    proc.stdout.close()
    proc.stderr.close()
    if (timed_out or exceeded.is_set()) and kill_argv:
        subprocess.run(kill_argv, capture_output=True, timeout=15, check=False, env=CLEAN_ENV)
    return (124 if timed_out else proc.returncode), bytes(buffers["out"]), bytes(buffers["err"]), timed_out, exceeded.is_set()


def _text(data, limit=RESULT_CHARS):
    text = data.decode("utf-8", errors="replace")
    return text[-limit:] if len(text) > limit else text


def workspace_bytes(path):
    total = 0
    for current, dirs, files in os.walk(path, followlinks=False):
        for name in files + dirs:
            try:
                total += os.lstat(os.path.join(current, name)).st_size
            except OSError:
                pass
    return total


def _session_lock_free(state_dir, name):
    """True when no running job holds the session lock (a missing lock file means nothing is running)."""
    if state_dir is None:
        return True
    lock_path = Path(state_dir) / (name + ".lock")
    if not lock_path.is_file() or lock_path.is_symlink():
        return True
    try:
        fd = os.open(lock_path, os.O_RDWR | os.O_NOFOLLOW)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    finally:
        os.close(fd)
    return True


def prune_sessions(base, keep, now=None, state_dir=None):
    now = time.time() if now is None else now
    entries = [p for p in Path(base).iterdir() if REQ_ID.fullmatch(p.name) and not p.is_symlink() and p.is_dir()]
    for path in entries:
        if path.name != keep and now - path.stat().st_mtime > SESSION_TTL_SECONDS \
                and _session_lock_free(state_dir, path.name):
            shutil.rmtree(path, ignore_errors=True)
    live = sorted((p for p in Path(base).iterdir()
                   if REQ_ID.fullmatch(p.name) and not p.is_symlink() and p.is_dir() and p.name != keep),
                  key=lambda p: p.stat().st_mtime)
    # At the cap, reclaim the least recently used IDLE sessions (oldest first, never a running one, never recent work)
    # instead of blocking every new session until the 24 h TTL; the cap itself is unchanged.
    for path in list(live):
        if len(live) < MAX_SESSIONS:
            break
        if now - path.stat().st_mtime > SESSION_EVICT_IDLE_SECONDS and _session_lock_free(state_dir, path.name):
            shutil.rmtree(path, ignore_errors=True)
            live.remove(path)
    if len(live) >= MAX_SESSIONS:
        raise JobError("SESSION_LIMIT_REACHED")


def create_workspace(root, workspace, sha, runner=subprocess.run):
    """Clone from the TRUSTED canonical repo's commits only (dirty working-tree bytes never enter)."""
    steps = (
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "init.templateDir=/nonexistent", "-c", "safe.directory=" + str(root),
         "clone", "--quiet", "--no-hardlinks", "--no-checkout", str(root), str(workspace)],
        ["git", "-c", "core.hooksPath=/dev/null", "-C", str(workspace), "checkout", "--quiet", "--detach", sha],
        ["git", "-c", "core.hooksPath=/dev/null", "-C", str(workspace), "remote", "remove", "origin"],
    )
    for step in steps:
        try:
            # Only these fixed git children get a traversable umask (the process keeps 0117 for the socket and
            # private state); subprocess applies it in the child, so no process-wide umask swap in this threaded server.
            result = runner(step, capture_output=True, text=True, timeout=60, check=False, env=CLEAN_ENV,
                            umask=0o022)
        except (OSError, subprocess.TimeoutExpired):
            shutil.rmtree(workspace, ignore_errors=True)
            raise JobError("WORKSPACE_CREATE_FAILED") from None
        if result.returncode:
            shutil.rmtree(workspace, ignore_errors=True)
            raise JobError("WORKSPACE_CREATE_FAILED")
    os.chmod(workspace, 0o755)


def state_paths(state_dir, request_id, session):
    return (Path(state_dir) / (request_id + ".json"), Path(state_dir) / (session + ".meta.json"),
            Path(state_dir) / (session + ".lock"))


def _write_private(path, data):
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(data, sort_keys=True, separators=(",", ":")))
    os.replace(tmp, path)


# The real DevJob worker retains the original work interval and bytes-based
# hashes in its existing private ledger. Public results and admission stay
# unchanged. Only exact simple git apply operations qualify; unsupported or
# incomplete observations are not measurements.
_PATCH_PATH = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]{0,511}\Z")
_PATCH_HASH_PROGRAM = """import hashlib,json,os,stat,sys
from pathlib import Path
result={}
total=0
for name in sys.argv[1:]:
    p=Path(name)
    try:
        st=p.lstat()
    except FileNotFoundError:
        continue
    if p.resolve()!=Path.cwd()/p or not stat.S_ISREG(st.st_mode) or st.st_nlink!=1:
        raise ValueError("unsafe original")
    total+=st.st_size
    if total>200*1024*1024:
        raise ValueError("original too large")
    h=hashlib.sha256()
    with p.open('rb') as stream:
        for block in iter(lambda:stream.read(65536),b''):
            h.update(block)
    after=p.lstat()
    if (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns)!=(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns):
        raise ValueError("original changed")
    result[name]=h.hexdigest()
print(json.dumps(result,sort_keys=True,separators=(',',':')))
"""


def _patch_path(value):
    return (isinstance(value,str) and _PATCH_PATH.fullmatch(value) is not None
            and all(part not in ('.','..','.git','') for part in value.split('/')))


def _patch_hashes(sandbox, paths, name):
    try:
        rc,out,err,timed,exceeded=sandbox(["python3","-I","-S","-c",_PATCH_HASH_PROGRAM,*paths],name,10)
        if rc or timed or exceeded:return None
        result=json.loads(out)
        if (not isinstance(result,dict) or set(result)-set(paths)
                or any(not isinstance(v,str) or not re.fullmatch(r"[0-9a-f]{64}",v) for v in result.values())):
            return None
        return result
    except (ValueError,TypeError,OSError,subprocess.SubprocessError):
        return None


def _patch_original_before(sandbox,argv,tag):
    if len(argv)!=3 or argv[:2]!=["git","apply"] or not _patch_path(argv[2]):
        return None
    try:
        patch=argv[2]
        rc,out,err,timed,exceeded=sandbox(["git","apply","--numstat","-z","--",patch],tag+"-num",10)
        if rc or timed or exceeded or not out.endswith(b"\0"):return None
        paths=[]
        for row in out[:-1].split(b"\0"):
            added,deleted,path=row.decode("utf-8").split("\t",2)
            if (not added.isdigit() or not deleted.isdigit() or not _patch_path(path)
                    or path==patch or path in paths):return None
            paths.append(path)
        if not 1<=len(paths)<=32:return None
        before=_patch_hashes(sandbox,[patch,*paths],tag+"-before")
        if before is None or patch not in before:return None
        # The clock identifier is independent of the caller and remains
        # stable only within the same real Linux boot.
        boot=Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
        if not re.fullmatch(r"[0-9a-f-]{36}",boot):return None
        return {"paths":paths,"patch":patch,"patch_sha256":before.pop(patch),
                "before":before,"clock_id":"linux-boot-"+hashlib.sha256(boot.encode()).hexdigest()}
    except (ValueError,TypeError,OSError,subprocess.SubprocessError):
        return None


def _patch_original_after(sandbox,before,tag,started_ns,ended_ns):
    if before is None or not 0<=started_ns<ended_ns:return None
    paths=before["paths"];patch=before["patch"]
    after=_patch_hashes(sandbox,[patch,*paths],tag+"-after")
    if (after is None or set(after)!=set(paths)|{patch}
            or after.pop(patch)!=before["patch_sha256"] or after==before["before"]):
        return None
    return {**before,"after":after,"started_ns":started_ns,"ended_ns":ended_ns,
            "exit_code":0,"kind":"GIT_APPLY","scope":"DEV_JOB_SANDBOX"}


def execute(request, entry, policy, registered_root, *, state_dir=STATE_DIR, binary=None, runner=run_bounded,
            clone=create_workspace):
    state_dir = Path(state_dir)
    state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(state_dir, 0o700)
    record_path, meta_path, lock_path = state_paths(state_dir, request["id"], request["session"])
    candidate_binding = entry.get("candidate_binding_sha256")
    request_digest = hashlib.sha256(json.dumps(request, sort_keys=True, separators=(",", ":"),
                                               ensure_ascii=False).encode("utf-8")).hexdigest()
    # Request IDs identify the durable original across all sessions. The
    # existing session flock alone cannot exclude a concurrent duplicate in
    # another session, or a check-before-lock race. Hold the same request
    # lock through the existing private ledger write; replay uses no slot.
    request_lock = lock = None
    slot = False
    try:
        request_lock = os.open(record_path.with_suffix(".request.lock"),
                               os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(request_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise JobError("DEV_JOB_BUSY") from None
        if record_path.is_symlink() or (record_path.exists() and not record_path.is_file()):
            raise JobError("DEV_JOB_REPLAY_RECORD_INVALID")
        if record_path.is_file():  # replay: never re-execute
            prior = json.loads(record_path.read_text(encoding="utf-8"))
            if (prior.get("candidate_binding_sha256") != candidate_binding
                    or prior.get("repository") != request["repository"]
                    or prior.get("session") != request["session"]
                    or prior.get("base_sha") != request["expected_sha"]
                    or prior.get("project_item") != entry.get("project_item", "")):
                raise JobError("ISOLATED_CHECKOUT_REPLAY_BINDING_DENIED" if
                               candidate_binding is not None or prior.get("candidate_binding_sha256") is not None
                               else "DEV_JOB_REPLAY_BINDING_DENIED")
            if (prior.get("request_payload_sha256") is not None
                    and prior["request_payload_sha256"] != request_digest):
                raise JobError("DEV_JOB_REPLAY_PAYLOAD_MISMATCH")
            return {**{k:v for k,v in prior.items()
                       if k not in ("work_original", "request_payload_sha256")}, "replayed": True}
        if not _SLOTS.acquire(blocking=False):
            raise JobError("DEV_JOB_BUSY")
        slot = True
        lock = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise JobError("DEV_JOB_BUSY") from None
        started = time.monotonic()
        base = workspace_base(registered_root)
        workspace = workspace_path(base, request["session"])
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() and workspace.exists() else None
        if meta is not None:
            if (meta.get("candidate_binding_sha256") != candidate_binding
                    and (meta.get("candidate_binding_sha256") is not None or candidate_binding is not None)):
                raise JobError("ISOLATED_CHECKOUT_SESSION_BINDING_DENIED")
            os.utime(workspace)  # mark the session as recently used (idle clock for TTL and reclamation)
        if request["fresh"] or meta is None:
            if workspace.exists():
                shutil.rmtree(workspace)
            prune_sessions(base, request["session"], state_dir=state_dir)
            clone(registered_root, workspace, request["expected_sha"])
            binding = {"candidate_binding_sha256": candidate_binding} if candidate_binding is not None else {}
            _write_private(meta_path, {"base_sha": request["expected_sha"], "repository": request["repository"], **binding})
        elif meta.get("base_sha") != request["expected_sha"] or meta.get("repository") != request["repository"]:
            raise JobError("SESSION_BASE_MISMATCH")
        docker = binary or docker_binary()
        image = policy["image"]

        def sandbox(argv, name, timeout):
            cmd = sandbox_argv(docker, name, str(workspace), image, argv)
            return runner(cmd, timeout, [docker, "kill", name])

        tag="gace-devjob-work-"+request["id"][4:16]
        patch_before=_patch_original_before(sandbox,request["argv"],tag)
        work_started_wall=time.time_ns()
        work_started=time.monotonic_ns()
        rc, out, err, timed_out, exceeded = sandbox(request["argv"], "gace-devjob-" + request["id"][4:], request["timeout_s"])
        work_ended=time.monotonic_ns()
        work_ended_wall=time.time_ns()
        patch_original=(_patch_original_after(sandbox,patch_before,tag,work_started,work_ended)
                        if rc==0 and not timed_out and not exceeded else None)
        if patch_original is not None:
            if work_started_wall <= work_ended_wall:
                patch_original.update(started_unix_ns=work_started_wall,ended_unix_ns=work_ended_wall)
            else:
                patch_original=None
        info = {}
        for key, argv in (("head", ["git", "rev-parse", "HEAD"]),
                          ("status", ["git", "status", "--porcelain=v1"]),
                          ("diff", ["git", "diff", "--shortstat", "HEAD"])):
            r = sandbox(argv, "gace-devjob-%s-%s" % (key, request["id"][4:16]), 10)
            info[key] = _text(r[1], 4000).rstrip("\n") if r[0] == 0 else "UNKNOWN"
        removed = False
        if workspace_bytes(workspace) > WORKSPACE_BYTES:
            shutil.rmtree(workspace, ignore_errors=True)
            removed = True
        changed = [line[:100] for line in info["status"].splitlines()[:15]] if info["status"] != "UNKNOWN" else []
        result = {
            "request_id": request["id"], "session": request["session"], "repository": request["repository"],
            "project_item": entry.get("project_item", ""), "base_sha": request["expected_sha"],
            "workspace_head": info["head"][:40], "job_exit": rc, "timed_out": timed_out,
            "output_limit_exceeded": exceeded, "workspace_budget_exceeded": removed,
            "stdout_truncated": len(out.decode("utf-8", errors="replace")) > RESULT_CHARS,
            "stderr_truncated": len(err.decode("utf-8", errors="replace")) > RESULT_CHARS,
            "stdout": _text(out), "stderr": _text(err), "changed": changed, "diff_stat": info["diff"][:200],
            "duration_ms": int((time.monotonic() - started) * 1000), "replayed": False,
        }
        if candidate_binding is not None:
            result["candidate_binding_sha256"] = candidate_binding
        # The source original belongs to the existing protected result file,
        # not the public socket response or an extra ledger. No original
        # binding is inferred from a caller-selected request ID.
        persisted={**result, "request_payload_sha256":request_digest}
        if patch_original is not None and not removed and not result["stdout_truncated"] and not result["stderr_truncated"]:
            persisted["work_original"]=patch_original
        _write_private(record_path, persisted)
        return result
    finally:
        if lock is not None:
            os.close(lock)
        if slot:
            _SLOTS.release()
        if request_lock is not None:
            os.close(request_lock)


def handle_request(value, *, root=ROOT, **kwargs):
    policy = load_policy(root)
    request, entry = validate(value, policy)
    registered_root = check_registered_root(entry, root)
    check_head(registered_root, entry, request["expected_sha"])
    verify_candidate_origin(registered_root, request["repository"], entry)
    return execute(request, entry, policy, registered_root, **kwargs)


def read_owner_development_entry(root):
    """Consume the current committed provider entry, not a legacy pinned module.

    No grant is inferred from this contract. The exact owner admission below
    remains mandatory. The historical Planner/Gate stays separately pinned.
    """
    from types import ModuleType
    path = root / "scripts/work_routine_design_entry_gate.py"
    try:
        source = committed_text(root, "scripts/work_routine_design_entry_gate.py")
        if path.resolve(strict=True) != path or path.read_text(encoding="utf-8") != source:
            raise JobError("OWNER_RUNTIME_PROVIDER_SOURCE_UNVERIFIED")
        gate = ModuleType("cu445_owner_current_entry_gate")
        gate.__file__ = str(path)
        exec(compile(source, str(path), "exec"), gate.__dict__)
        doc = json.loads(committed_text(root, "operations/github-project-rule-plane.json"))
        entry = gate.manifest_development_entry(doc, "GPT_CHAT")
        if entry is None:
            raise JobError("OWNER_RUNTIME_DEVELOPMENT_ENTRY_REQUIRED")
        return entry
    except JobError:
        raise
    except (ValueError, OSError, KeyError, TypeError, AttributeError, SyntaxError):
        raise JobError("OWNER_RUNTIME_DEVELOPMENT_ENTRY_INVALID") from None


def run_owner_operation(*, session, expected_sha, owner_runtime, owner_job, project_control, root=ROOT):
    """Trusted owner-process entry; deliberately not connected to Handler or CLI.

    No candidate import, registry mutation, permission creation or Docker
    dispatch occurs here. The existing owner supplies a reviewed, preloaded
    entry and genuine capabilities from its own process. InstalledRuntime
    independently checks its admission, Writer and effect boundaries.
    """
    import sys
    from copy import deepcopy
    root = Path(root)
    if (root != Path(owner_job.ROOT) or not REQ_ID.fullmatch(str(session))
            or not SHA.fullmatch(str(expected_sha))):
        raise JobError("OWNER_RUNTIME_EXACT_SESSION_REQUIRED")
    if (not isinstance(owner_runtime, dict) or set(owner_runtime) != {
            "entry", "argv", "owner_admission", "capabilities", "owner_control", "current_reader"}):
        raise JobError("OWNER_RUNTIME_CAPABILITIES_REQUIRED")
    policy = load_policy(root)
    repository = "G-ACE-inc/server-core"
    owner = "https://github.com/G-ACE-inc/server-core/issues/445"
    entry = select_registered_checkout(repository, policy["registered_repositories"][repository],
                                      {"session": session, "expected_sha": expected_sha}, policy)
    if (not entry.get("candidate_binding_sha256") or entry.get("owner_current") != owner
            or entry.get("change_unit") != "CU445" or entry.get("mutation_owner") != "GPT_CHAT"
            or entry.get("expected_sha") != expected_sha or session not in entry.get("sessions", [])):
        raise JobError("OWNER_RUNTIME_EXACT_SESSION_REQUIRED")
    candidate = check_registered_root(entry, root)
    check_head(candidate, entry, expected_sha)
    verify_candidate_origin(candidate, repository, entry)
    run = owner_runtime["entry"]
    module = sys.modules.get(getattr(run, "__module__", ""))
    source = candidate / "scripts/cu40_next_installed.py"
    if (not callable(run) or module is None
            or getattr(module, "run_registered_owner_operation", None) is not run
            or not getattr(module, "__file__", None)
            or source.resolve(strict=True) != source
            or Path(module.__file__).resolve(strict=True) != source
            or committed_text(candidate, "scripts/cu40_next_installed.py") != source.read_text(encoding="utf-8")):
        raise JobError("OWNER_RUNTIME_SOURCE_UNVERIFIED")
    # Reject tracked and untracked candidate script changes before entry.
    dirty = git(candidate, "status", "--porcelain", "--untracked-files=all", "--", "scripts")
    if dirty.returncode or dirty.stdout.strip():
        raise JobError("OWNER_RUNTIME_SOURCE_DIRTY")
    for trusted, filename in ((owner_job, "servercore_dev_job_socket.py"),
                              (project_control, "github_project_control.py")):
        path = root / "scripts" / filename
        if (not getattr(trusted, "__file__", None) or path.resolve(strict=True) != path
                or Path(trusted.__file__).resolve(strict=True) != path
                or committed_text(root, "scripts/" + filename) != path.read_text(encoding="utf-8")):
            raise JobError("OWNER_RUNTIME_PROVIDER_SOURCE_UNVERIFIED")
    development = read_owner_development_entry(root)
    if development["controller"]["primary_current"] != entry["owner_current"]:
        raise JobError("OWNER_RUNTIME_DEVELOPMENT_ENTRY_INVALID")
    contract = json.loads(committed_text(root, "operations/github-project-control.json"))
    supplied = owner_runtime["capabilities"]
    support = getattr(getattr(module, "InstalledRuntime", None), "supports_registered_patch_work_receipts", None)
    if isinstance(supplied, dict) and supplied.get("work_receipt_reader") is None and callable(support) and support() is True:
        capabilities = project_control.bind_registered_owner_capabilities(entry, supplied, registered_patch_reader=True)
    else:
        capabilities = project_control.bind_registered_owner_capabilities(entry, supplied)
    # Supply the existing real Project/placement read capability directly
    # from the admitted provider. A changed-condition decision still belongs
    # to the effect owner, and the legacy recovery verifier requires both.
    if (callable(capabilities.get("project_changed_condition_reader"))
            and capabilities.get("project_placement_reader") is None):
        def read_placement(current, item_id, mutation_owner, change_unit):
            if (current != entry["owner_current"] or item_id != entry["project_item"]
                    or mutation_owner != entry["mutation_owner"] or change_unit != entry["change_unit"]):
                raise JobError("OWNER_RUNTIME_PROJECT_PLACEMENT_SCOPE_MISMATCH")
            latest = load_policy(root)
            selected = select_registered_checkout(repository, latest["registered_repositories"][repository],
                {"session": session, "expected_sha": expected_sha}, latest)
            if selected != entry:
                raise JobError("OWNER_RUNTIME_PROJECT_PLACEMENT_CHANGED")
            target = check_registered_root(selected, root)
            check_head(target, selected, expected_sha)
            verify_candidate_origin(target, repository, selected)
            actual = project_control.read_registered_owner_project(selected, contract)
            if actual["item_id"] != item_id:
                raise JobError("OWNER_RUNTIME_PROJECT_ITEM_MISMATCH")
            return {"owner_current": current, "project_item_id": item_id,
                "mutation_owner": mutation_owner, "change_unit": change_unit,
                "canonical_parent_realpath": str(root.resolve()), "placement_realpath": str(target.resolve()),
                "head": expected_sha, "branch": selected["branch"], "authority_evidence": current}
        capabilities["project_placement_reader"] = read_placement
    current_reader = owner_runtime["current_reader"]
    authorize = owner_runtime["owner_admission"]
    argv = owner_runtime["argv"]
    if (not callable(current_reader) or not callable(authorize)
            or not isinstance(argv, (tuple, list)) or any(not isinstance(x, str) for x in argv)):
        raise JobError("OWNER_RUNTIME_CAPABILITIES_REQUIRED")
    # Retain actual independent owner admission; the Project read is a
    # necessary identity check, not permission to operate.
    def admission(current, revision):
        if revision != expected_sha or not isinstance(current, dict):
            return False
        if not project_control.registered_owner_current_matches(entry, current):
            return False
        latest = load_policy(root)
        selected = select_registered_checkout(repository, latest["registered_repositories"][repository],
                                             {"session": session, "expected_sha": revision}, latest)
        if selected != entry:
            return False
        check_head(candidate, entry, revision)
        project_control.read_registered_owner_project(entry, contract)
        return authorize(deepcopy(current), revision) is True
    if not admission(current_reader(owner), expected_sha):
        raise JobError("OWNER_RUNTIME_ADMISSION_DENIED")
    return run(list(argv), owner_job=owner_job, session=session, owner_admission=admission,
               owner_control=owner_runtime["owner_control"], **capabilities)


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(60)
        try:
            raw = self.rfile.readline(MAX_REQUEST + 1)
            if not raw or len(raw) > MAX_REQUEST or not raw.endswith(b"\n"):
                raise JobError("REQUEST_SIZE_DENIED")
            reply = {"ok": True, **handle_request(json.loads(raw.decode("utf-8")))}
        except JobError as exc:
            reply = {"ok": False, "error": str(exc)[:80]}
        except (ValueError, UnicodeError, TypeError, KeyError):
            reply = {"ok": False, "error": "REQUEST_INVALID"}
        except Exception:
            reply = {"ok": False, "error": "INTERNAL_ERROR"}
        self.wfile.write((json.dumps(reply, separators=(",", ":")) + "\n").encode("utf-8"))


class Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True


def watch_socket(path, inode):
    while True:
        time.sleep(10)
        try:
            if path.stat().st_ino != inode:
                os._exit(75)
        except OSError:
            os._exit(75)


def serve(path=SOCKET_PATH):
    path = Path(path)
    if path != SOCKET_PATH:
        raise JobError("SOCKET_PATH_DENIED")
    if not path.parent.is_dir() or path.parent.is_symlink():
        raise JobError("SOCKET_PARENT_INVALID")
    if path.is_socket():
        path.unlink()
    elif path.exists() or path.is_symlink():
        raise JobError("SOCKET_ALREADY_EXISTS")
    old = os.umask(0o117)
    try:
        with Server(str(path), Handler) as server:
            info = path.stat()
            if stat.S_IMODE(info.st_mode) & 0o007:
                raise JobError("SOCKET_WORLD_ACCESS_DENIED")
            threading.Thread(target=watch_socket, args=(path, info.st_ino), daemon=True).start()
            server.serve_forever()
    finally:
        os.umask(old)
        if path.is_socket():
            path.unlink()


def main():
    argparse.ArgumentParser(description="Isolated development job provisioner").parse_args()
    serve()


if __name__ == "__main__":
    main()
