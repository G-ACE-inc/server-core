#!/usr/bin/env python3
"""One-shot Contabo recovery for the existing common Terminal result publisher.

Run locally as the existing admin1 user. This is not a new Terminal transport,
a privileged daemon, or an authorization bypass. It reuses the installed
source-reflect guard and restarts ONLY the existing result-sink user service.
"""
import argparse
import json
import os
from pathlib import Path
import re
import secrets
import socket
import time
import stat
import subprocess
import sys

ROOT = Path("/home/admin1/server-core")
SOCKET = Path("/run/gace/servercore-result.sock")
SERVICE = "gace-servercore-result-sink.service"
ORIGINS = frozenset(("https://github.com/G-ACE-inc/server-core.git",
                     "git@github.com:G-ACE-inc/server-core.git"))
SHA = re.compile(r"^[0-9a-f]{40}$")


class RecoveryError(Exception):
    pass


def command(*argv, root=ROOT, timeout=60, env=None):
    try:
        result = subprocess.run(list(argv), cwd=root, capture_output=True, text=True,
                                timeout=timeout, check=False, env=env)
    except (OSError, subprocess.TimeoutExpired):
        raise RecoveryError("COMMAND_UNAVAILABLE") from None
    if result.returncode:
        # Never expose arbitrary stderr: it may contain tokens or local paths.
        raise RecoveryError("COMMAND_FAILED")
    return result.stdout.strip()


def checked_local_root(root):
    root = Path(root)
    if (root.is_symlink() or not root.is_dir() or not (root / ".git").is_dir()
            or (root / ".git").is_symlink()
            or root.resolve() != root or os.geteuid() == 0
            or os.geteuid() != root.stat().st_uid):
        raise RecoveryError("LOCAL_HOST_IDENTITY_DENIED")
    return root


def maintenance_preflight(*, root=ROOT):
    """Read-only diagnosis; never grant authority or execute a rollout.

    Distinguish the existing source-only delegation from the local Sink
    recovery script. A clean checkout does not authorize runtime deployment.
    No fetch, checkout, registry edit, restart, or Docker command is performed.
    """
    root = checked_local_root(root)
    git = lambda *args: command("git", "--no-optional-locks", "-C", str(root), *args, root=root)
    if git("remote", "get-url", "origin") not in ORIGINS:
        raise RecoveryError("REMOTE_ORIGIN_DENIED")
    if git("branch", "--show-current") != "main":
        raise RecoveryError("BRANCH_NOT_MAIN")
    before = git("rev-parse", "HEAD")
    if not SHA.fullmatch(before):
        raise RecoveryError("HOST_HEAD_INVALID")
    # Only aggregate information is returned. Do not expose dirty paths or
    # contents (including protected registry changes) via diagnostics.
    dirty = bool(git("status", "--porcelain", "--untracked-files=no"))
    blockers = []
    if dirty:
        blockers.append("TRACKED_WORKTREE_DIRTY")
    try:
        registry = json.loads((root / "operations/master-internal-repositories.json")
                              .read_text(encoding="utf-8"))
        entries = registry["repositories"]
        if not isinstance(entries, list):
            raise ValueError("registry")
        matches = [e for e in entries if isinstance(e, dict)
                   and e.get("repository") == "G-ACE-inc/server-core"]
        if len(matches) != 1:
            raise ValueError("registration")
        entry = matches[0]
        grants, runtime = entry["allowed_operations"], entry["runtime_target"]
        if not isinstance(grants, list) or not isinstance(runtime, dict):
            raise ValueError("registration")
        if (entry.get("enabled") is not True or entry.get("revoked") is not False
                or entry.get("delegation_mode") != "MASTER_INTERNAL_PERSISTENT"
                or entry.get("allow_production") is not True):
            source_scope = "DELEGATION_DENIED"
            blockers.append("DELEGATION_DENIED")
        elif "reflect" not in grants:
            source_scope = "REFLECT_NOT_REGISTERED"
            blockers.append("REFLECT_NOT_REGISTERED")
        else:
            source_scope = "REFLECT_REGISTERED_NOT_ADMITTED"
        if "deploy" not in grants or runtime.get("kind") == "source_only":
            deploy_scope = "RUNTIME_DEPLOY_NOT_REGISTERED"
        else:
            # Registration is not proof of authorized self-maintenance.
            deploy_scope = "RUNTIME_DEPLOY_REQUIRES_EXISTING_ADMISSION"
    except (OSError, ValueError, TypeError, KeyError):
        source_scope = "REGISTRY_UNVERIFIED"
        deploy_scope = "REGISTRY_UNVERIFIED"
        blockers.append("REGISTRY_UNVERIFIED")
    blockers.append(deploy_scope)
    return {"state": "FULL_TERMINAL_ROLLOUT_NOT_ADMITTED",
            "host_head": before, "tracked_worktree_dirty": dirty,
            "source_scope": source_scope, "runtime_deploy_scope": deploy_scope,
            "blockers": list(dict.fromkeys(blockers)),
            "source_reflect_admission": "NOT_VERIFIED",
            "remote_head": "NOT_VERIFIED",
            "untracked_collision": "NOT_VERIFIED",
            "active_runtime_parity": "NOT_VERIFIED",
            "local_recovery_scope": "RESULT_SINK_ONLY",
            "mutation_performed": False}


# Known emergency overrides identified in Control #10 / receipt #7324884256.
# No arbitrary path, unknown content, staged change or runtime grant is accepted.
RECONCILABLE = frozenset((
    "operations/github-project-bounded-host.json",
    "scripts/chat_cu_continuation.py",
    "scripts/servercore_bounded_result_poll.py",
    "scripts/servercore_result_target.py",
    "scripts/servercore_result_sink.py",
))
# Exact previously adopted Source blobs, not permission to accept any old version.
# Control #10 / #7324884256 verified the emergency overrides; ce823837
# was the adopted target at that observation. The poll source has advanced
# since then, so a legitimate old override must still be backed up and
# reconciled through the existing clean-source guard.
ADOPTED_EARLIER = {
    "scripts/servercore_result_sink.py": "5cdeaf6d7cee32097cc94b0ad49e6e97501a583d",
    "scripts/servercore_bounded_result_poll.py": "ac314333fba3510355490b03a43f4d075a148e43",
}


def reconcile_source(expected_before, target, *, root=ROOT):
    """Owner-local maintenance only; preserve a recoverable backup.

    The existing authenticated source-reflect owner may use the common
    Terminal while its exclusive writer lock is held. The original
    clean-source reflection guard remains authoritative. No runtime restart
    or separate deployment permission is implied.
    """
    root = checked_local_root(root)
    git = lambda *args: command("git", "-C", str(root), *args, root=root)
    if not SHA.fullmatch(expected_before) or not SHA.fullmatch(target):
        raise RecoveryError("SHA_INVALID")
    if git("remote", "get-url", "origin") not in ORIGINS:
        raise RecoveryError("REMOTE_ORIGIN_DENIED")
    if git("branch", "--show-current") != "main":
        raise RecoveryError("BRANCH_NOT_MAIN")
    if git("rev-parse", "HEAD") != expected_before:
        raise RecoveryError("BEFORE_SHA_MISMATCH")
    if git("diff", "--cached", "--name-only", "-z"):
        raise RecoveryError("STAGED_CHANGE_DENIED")
    def changed(*args):
        return set(filter(None, git("diff", "--no-renames", "--name-only", "-z", *args).split("\0")))
    dirty = changed()
    if not dirty or not dirty.issubset(RECONCILABLE):
        raise RecoveryError("UNRECOGNIZED_TRACKED_CHANGE")
    command("git", "-C", str(root), "fetch", "--no-tags", "origin",
            "refs/heads/main", root=root, timeout=70)
    if git("rev-parse", "FETCH_HEAD") != target:
        raise RecoveryError("REMOTE_BRANCH_SHA_MISMATCH")
    if git("merge-base", expected_before, target) != expected_before:
        raise RecoveryError("NON_FAST_FORWARD_DENIED")
    paths = changed(expected_before, target)
    for options in (("--exclude-standard",), ("--ignored", "--exclude-standard")):
        other = git("ls-files", "--others", "--directory", "--no-empty-directory",
                    "-z", *options).split("\0")
        for item in filter(None, other):
            item = item.rstrip("/")
            if any(item == p or item.startswith(p + "/") or p.startswith(item + "/")
                   for p in paths):
                raise RecoveryError("UNTRACKED_PATH_COLLISION_DENIED")
    observed = {}
    for path in sorted(dirty):
        local = root / path
        try:
            mode = local.lstat().st_mode
        except OSError:
            raise RecoveryError("LOCAL_FILE_UNVERIFIED") from None
        if not stat.S_ISREG(mode) or local.resolve() != local:
            raise RecoveryError("LOCAL_FILE_UNVERIFIED")
        entry = git("ls-files", "--stage", "--", path).split()
        incoming = git("ls-tree", target, "--", path).split()
        local_mode = "100755" if mode & stat.S_IXUSR else "100644"
        if (len(entry) != 4 or entry[2] != "0" or entry[3] != path
                or len(incoming) != 4 or incoming[1] != "blob" or incoming[3] != path
                or entry[0] != incoming[0] or local_mode != incoming[0]):
            raise RecoveryError("FILE_MODE_OR_INDEX_CHANGE_DENIED")
        blob = git("hash-object", "--no-filters", "--", path)
        if blob not in (incoming[2], ADOPTED_EARLIER.get(path)):
            raise RecoveryError("UNKNOWN_LOCAL_CONTENT_DENIED")
        observed[path] = blob
    # Create and verify a real Git backup before changing the worktree.
    backup = git("stash", "create", "Contabo approved-source reconciliation")
    if not SHA.fullmatch(backup) or changed(expected_before, backup) != dirty:
        raise RecoveryError("BACKUP_CONTENT_MISMATCH")
    for path, blob in observed.items():
        if git("rev-parse", backup + ":" + path) != blob:
            raise RecoveryError("BACKUP_CONTENT_MISMATCH")
    git("stash", "store", "-m", "Contabo approved-source reconciliation", backup)
    if git("rev-parse", "refs/stash") != backup:
        raise RecoveryError("BACKUP_NOT_PERSISTED")
    try:
        if (git("rev-parse", "HEAD") != expected_before or changed() != dirty
                or git("diff", "--cached", "--name-only", "-z")
                or any(git("hash-object", "--no-filters", "--", p) != b
                       for p, b in observed.items())):
            raise RecoveryError("CHECKOUT_CHANGED_DURING_BACKUP")
        git("restore", "--source=HEAD", "--worktree", "--", *sorted(dirty))
        if git("status", "--porcelain", "--untracked-files=no"):
            raise RecoveryError("DIRTY_CHECKOUT_DENIED")
        command(sys.executable, "-B", "scripts/servercore_source_reflect.py",
                "--expected-before", expected_before, "--target-sha", target,
                root=root, timeout=160)
        if (git("rev-parse", "HEAD") != target
                or git("status", "--porcelain", "--untracked-files=no")):
            raise RecoveryError("SOURCE_READBACK_MISMATCH")
    except RecoveryError as exc:
        rollback = "BACKUP_RETAINED"
        # Only restore the exact saved changes on an unchanged clean base.
        try:
            if (git("rev-parse", "HEAD") == expected_before
                    and not git("status", "--porcelain", "--untracked-files=no")):
                git("stash", "apply", backup)
                if all(git("hash-object", "--no-filters", "--", p) == b
                       for p, b in observed.items()):
                    rollback = "ORIGINAL_FILES_RESTORED_BACKUP_RETAINED"
        except RecoveryError:
            pass
        return {"state": "FAIL", "failure_class": str(exc),
                "backup_sha": backup, "rollback": rollback,
                "runtime_deploy": "NOT_EXECUTED"}
    return {"state": "SOURCE_RECONCILED", "before_head": expected_before,
            "after_head": target, "backup_sha": backup,
            "reconciled_count": len(dirty), "runtime_deploy": "NOT_EXECUTED"}


def result_sink_readiness(*, path=SOCKET, timeout=2):
    """Probe the existing read-only Sink query; never submit a result or command."""
    # Synthetic lookup only; no durable execution request. Never return record data.
    rid = "req_" + secrets.token_hex(12)
    request = (json.dumps({"schema": "gace.servercore-bounded-result.query/v1",
                           "request_id": rid}, separators=(",", ":")) + "\n").encode()
    deadline = time.monotonic() + timeout
    try:
        if path.is_symlink() or not path.is_socket():
            return False
        before = path.stat()
        if before.st_uid != os.geteuid():
            return False
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(timeout)
            conn.connect(str(path))
            conn.settimeout(max(0.001, deadline - time.monotonic()))
            conn.sendall(request)
            reply = bytearray()
            while len(reply) <= 256 and not reply.endswith(b"\n"):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                conn.settimeout(remaining)
                part = conn.recv(257 - len(reply))
                if not part:
                    return False
                reply.extend(part)
        after = path.stat()
        if (len(reply) > 256 or not reply.endswith(b"\n")
                or (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino)):
            return False
        value = json.loads(reply.decode("utf-8"))
        return (isinstance(value, dict) and set(value) == {"ok", "found", "record"}
                and value["ok"] is True and value["found"] is False
                and value["record"] is None)
    except (OSError, ValueError, UnicodeError):
        return False


def wait_for_result_sink(*, root=ROOT, env=None, timeout=20):
    """Bounded readiness wait; does not restart/replay any work."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            active = command("systemctl", "--user", "is-active", SERVICE,
                             root=root, timeout=min(2, deadline - time.monotonic()), env=env)
        except RecoveryError:
            active = None
        remaining = deadline - time.monotonic()
        if active == "active" and remaining > 0 and result_sink_readiness(timeout=min(2, remaining)):
            return True
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(1, remaining))
    return False


def recover(*, root=ROOT):
    root = checked_local_root(root)
    git = lambda *args: command("git", "-C", str(root), *args, root=root)
    if git("remote", "get-url", "origin") not in ORIGINS:
        raise RecoveryError("REMOTE_ORIGIN_DENIED")
    if git("branch", "--show-current") != "main":
        raise RecoveryError("BRANCH_NOT_MAIN")
    if git("status", "--porcelain", "--untracked-files=no"):
        raise RecoveryError("TRACKED_WORKTREE_DIRTY")
    before = git("rev-parse", "HEAD")
    if not SHA.fullmatch(before):
        raise RecoveryError("HOST_HEAD_INVALID")
    command("git", "-C", str(root), "fetch", "--no-tags", "origin",
            "refs/heads/main", root=root, timeout=70)
    target = git("rev-parse", "FETCH_HEAD")
    if not SHA.fullmatch(target):
        raise RecoveryError("REMOTE_HEAD_INVALID")
    if before != target:
        # This existing guard owns clean-checkout, fast-forward, origin and
        # untracked collision protection. Do not duplicate its git mutation.
        command(sys.executable, "-B", "scripts/servercore_source_reflect.py",
                "--expected-before", before, "--target-sha", target,
                root=root, timeout=160)
    after = git("rev-parse", "HEAD")
    if after != target:
        raise RecoveryError("SOURCE_READBACK_MISMATCH")
    try:
        issue = json.loads((root / "operations/github-project-bounded-host.json")
                           .read_text(encoding="utf-8"))["result_return"]["issue_number"]
    except (OSError, ValueError, TypeError, KeyError):
        raise RecoveryError("RESULT_TARGET_UNAVAILABLE") from None
    if type(issue) is not int or issue < 1:
        raise RecoveryError("RESULT_TARGET_INVALID")
    runtime = Path("/run/user") / str(os.geteuid())
    env = dict(os.environ)
    if runtime.is_dir():
        env["XDG_RUNTIME_DIR"] = str(runtime)
    command("systemctl", "--user", "restart", SERVICE, root=root, timeout=40, env=env)
    if not wait_for_result_sink(root=root, env=env):
        raise RecoveryError("RESULT_SINK_NOT_READY")
    return {"state": "SOURCE_AND_SINK_ACTIVE", "before_head": before,
            "target_head": target, "after_head": after, "result_issue": issue,
            "result_sink_service": "active", "result_sink_readiness": "LOCAL_QUERY_VERIFIED",
            "result_publication": "NOT_VERIFIED"}


def require_source_authority(target, *, root=ROOT):
    """Existing Host registry, not a new TTY/transport requirement."""
    from servercore_source_reflect_admission import require_reflect, AdmissionError
    try:
        registry = json.loads((root / "operations/master-internal-repositories.json")
                              .read_text(encoding="utf-8"))
        admission = require_reflect(registry, "G-ACE-inc/server-core", "main", target)
        if admission["root"] != root:
            raise RecoveryError("SOURCE_REFLECT_ROOT_MISMATCH")
    except (OSError, ValueError, TypeError, KeyError, AdmissionError):
        raise RecoveryError("SOURCE_REFLECT_AUTHORITY_DENIED") from None
    return admission


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preflight", action="store_true",
                        help="read-only full Terminal rollout blocker diagnosis; no deployment")
    parser.add_argument("--reconcile-source", action="store_true",
                        help="existing authorized exact approved-source reconciliation; no deployment")
    parser.add_argument("--expected-before")
    parser.add_argument("--target-sha")
    args = parser.parse_args()
    if args.reconcile_source and (args.preflight or not args.expected_before or not args.target_sha):
        parser.error("reconciliation requires both exact SHA pins and cannot run with preflight")
    if not args.reconcile_source and (args.expected_before or args.target_sha):
        parser.error("SHA pins are only used by owner-local reconciliation")
    try:
        if args.reconcile_source:
            checked_local_root(ROOT)
            require_source_authority(args.target_sha)
            outcome = reconcile_source(args.expected_before, args.target_sha)
        else:
            outcome = maintenance_preflight() if args.preflight else recover()
    except RecoveryError as exc:
        outcome = {"state": "FAIL", "failure_class": str(exc)}
    print(json.dumps(outcome, sort_keys=True))
    # A diagnostic report never returns deployment success. The owner still
    # needs the actual existing source and runtime admission.
    return 0 if outcome["state"] in ("SOURCE_AND_SINK_ACTIVE", "SOURCE_RECONCILED") else 1


if __name__ == "__main__":
    sys.exit(main())
