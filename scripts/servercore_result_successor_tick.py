#!/usr/bin/env python3
"""Owner-local, monotonic metadata-only standby preparation; disabled by default."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from urllib.parse import quote

import servercore_result_successor_prepare as prepare
import servercore_result_target as target

ROOT = Path("/home/admin1/server-core")
ATTEMPTS = "/home/admin1/.servercore-terminal-owner-attempts"
OWNER_UID = 1000
OWNER_GH = Path("/home/admin1/bin/gh")
OWNER_ACTOR = 216270240
SOURCE_PATHS = (
    "scripts/servercore_result_successor_tick.py",
    "scripts/servercore_result_successor_prepare.py",
    "scripts/servercore_result_target.py",
    "scripts/servercore_result_receipt.py",
    "operations/systemd/user/gace-servercore-owner-successor.service",
    "operations/systemd/user/gace-servercore-owner-successor.timer",
    prepare.PATHS[0],
)
MAX_ATTEMPTS = 64
SHA1 = re.compile(r"[0-9a-f]{40}")
SHA256 = re.compile(r"[0-9a-f]{64}")
ATTEMPT_NAME = re.compile(r"successor-([0-9a-f]{64})\.json")


class TickError(ValueError):
    pass


class Owner(prepare.GitHubOwner):
    def require_actor(self):
        user = super().api("user")
        repo = super().api("repos/" + self.repo)
        if (user.get("id") != OWNER_ACTOR or repo.get("full_name") != self.repo
                or repo.get("permissions", {}).get("push") is not True):
            raise TickError("OWNER_ACTOR_OR_EXISTING_PERMISSION_UNVERIFIED")

    def api(self, path, *, method="GET", payload=None):
        if method != "GET":
            self.require_actor()
        return super().api(path, method=method, payload=payload)


def protected_gh_runner(args, **kwargs):
    """Use the existing Owner binary independently of the manager PATH."""
    if (not isinstance(args, list) or len(args) < 3 or args[:2] != ["gh", "api"]
            or any(k in kwargs for k in ("executable", "shell", "pass_fds"))):
        raise TickError("OWNER_GH_COMMAND_INVALID")
    path = OWNER_GH
    parts = path.parts
    chain = [os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)]
    try:
        for part in parts[1:-1]:
            chain.append(os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                 dir_fd=chain[-1]))
        for i, fd in enumerate(chain):
            s = os.fstat(fd)
            n = (os.stat("/", follow_symlinks=False) if not i else
                 os.stat(parts[i], dir_fd=chain[i-1], follow_symlinks=False))
            if (s.st_uid not in (0, os.geteuid()) or stat.S_IMODE(s.st_mode) & 0o022
                    or (s.st_dev, s.st_ino) != (n.st_dev, n.st_ino)):
                raise TickError("OWNER_GH_ANCESTOR_UNPROTECTED")
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                     dir_fd=chain[-1])
        try:
            s = os.fstat(fd)
            n = os.stat(parts[-1], dir_fd=chain[-1], follow_symlinks=False)
            if (not stat.S_ISREG(s.st_mode) or s.st_uid not in (0, os.geteuid())
                    or stat.S_IMODE(s.st_mode) & 0o022 or not s.st_mode & stat.S_IXUSR
                    or s.st_nlink != 1 or (s.st_dev, s.st_ino) != (n.st_dev, n.st_ino)):
                raise TickError("OWNER_GH_EXECUTABLE_UNPROTECTED")
            # Execute the checked descriptor, not a second PATH or pathname lookup.
            return subprocess.run([str(path), *args[1:]], executable=f"/proc/self/fd/{fd}",
                                  pass_fds=(fd,), **kwargs)
        finally:
            os.close(fd)
    finally:
        for fd in reversed(chain):
            os.close(fd)


def local_bytes(path):
    """Check every source ancestor, and read a regular no-follow file."""
    parts = Path(path).parts
    if not parts or parts[0] != "/":
        raise TickError("OWNER_SOURCE_PATH_INVALID")
    chain = [os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)]
    try:
        for part in parts[1:-1]:
            chain.append(os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                 dir_fd=chain[-1]))
        for i, fd in enumerate(chain):
            s = os.fstat(fd)
            n = (os.stat("/", follow_symlinks=False) if not i else
                 os.stat(parts[i], dir_fd=chain[i-1], follow_symlinks=False))
            if (s.st_uid not in (0, os.geteuid()) or stat.S_IMODE(s.st_mode) & 0o022
                    or (s.st_dev, s.st_ino) != (n.st_dev, n.st_ino)):
                raise TickError("OWNER_SOURCE_ANCESTOR_UNPROTECTED")
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=chain[-1])
        with os.fdopen(fd, "rb") as stream:
            first = os.fstat(stream.fileno())
            if (not stat.S_ISREG(first.st_mode) or first.st_uid not in (0, os.geteuid())
                    or stat.S_IMODE(first.st_mode) & 0o022 or first.st_nlink != 1
                    or not 0 < first.st_size <= 1024 * 1024):
                raise TickError("OWNER_SOURCE_FILE_UNPROTECTED")
            raw = stream.read(1024 * 1024 + 1)
            last = os.fstat(stream.fileno())
            named = os.stat(parts[-1], dir_fd=chain[-1], follow_symlinks=False)
            def sig(s):
                return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
            if len(raw) != first.st_size or sig(first) != sig(last) or sig(first) != sig(named):
                raise TickError("OWNER_SOURCE_CHANGED")
            return raw
    finally:
        for fd in reversed(chain):
            os.close(fd)


def verify_source(owner, root, reader=local_bytes):
    main = owner.main_sha()
    if not isinstance(main, str) or not SHA1.fullmatch(main):
        raise TickError("OWNER_MAIN_UNVERIFIED")
    for rel in SOURCE_PATHS:
        local = reader(root / rel)
        remote = owner.source_blob(main, rel).encode("utf-8")
        if local != remote:
            raise TickError("OWNER_LOCAL_APPROVED_SOURCE_MISMATCH")
        if rel == prepare.PATHS[0]:
            contract = hashlib.sha256(local).hexdigest()
    if owner.main_sha() != main:
        raise TickError("OWNER_MAIN_CHANGED")
    return main, contract


def records(directory):
    names = os.listdir(directory)
    if len(names) > MAX_ATTEMPTS:
        raise TickError("OWNER_ATTEMPT_REVIEW_BOUND")
    for name in sorted(names):
        match = ATTEMPT_NAME.fullmatch(name)
        if not match:
            raise TickError("OWNER_ATTEMPT_DIRECTORY_UNKNOWN_ENTRY")
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            s = os.fstat(stream.fileno())
            if (not stat.S_ISREG(s.st_mode) or s.st_uid != os.geteuid()
                    or stat.S_IMODE(s.st_mode) != 0o600 or s.st_nlink != 1 or not 0 < s.st_size <= 1024):
                raise TickError("OWNER_ATTEMPT_READBACK_INVALID")
            value = json.loads(stream.read(1025))
        if (not isinstance(value, dict) or set(value) != {"schema", "identity", "source_sha", "contract_sha256"}
                or value["schema"] != "servercore.owner-successor-attempt/v1"
                or value["identity"] != match.group(1)
                or not isinstance(value["source_sha"], str) or not SHA1.fullmatch(value["source_sha"])
                or not isinstance(value["contract_sha256"], str) or not SHA256.fullmatch(value["contract_sha256"])):
            raise TickError("OWNER_ATTEMPT_READBACK_INVALID")
        yield value


def previous_adopted(owner, record, current):
    """Never move on from an unknown predecessor merely because main advanced."""
    old = owner.source(record["source_sha"])
    if prepare.digest(old[prepare.PATHS[0]]) != record["contract_sha256"]:
        raise TickError("OWNER_PREVIOUS_ATTEMPT_UNVERIFIED")
    old_contract = json.loads(old[prepare.PATHS[0]])["result_return"]
    ident = target._successor_issue_identity(old_contract)
    if ident["identity"] != record["identity"]:
        raise TickError("OWNER_PREVIOUS_ATTEMPT_UNVERIFIED")
    branch = "fix/terminal-result-capacity-preallocate-" + record["identity"]
    org = owner.repo.split("/", 1)[0]
    rows = owner.repo_api("pulls?state=all&head=" + quote(org + ":" + branch, safe="")
                          + "&base=main&per_page=100")
    if not isinstance(rows, list) or len(rows) != 1 or type(rows[0].get("number")) is not int:
        raise TickError("OWNER_PREVIOUS_ATTEMPT_RECHECK_REQUIRED")
    pr = owner.repo_api("pulls/" + str(rows[0]["number"]))
    if (pr.get("state") != "closed" or pr.get("merged") is not True
            or pr.get("base", {}).get("ref") != "main"
            or pr.get("head", {}).get("ref") != branch
            or pr.get("head", {}).get("repo", {}).get("full_name") != owner.repo):
        raise TickError("OWNER_PREVIOUS_ATTEMPT_RECHECK_REQUIRED")
    head = pr["head"]["sha"]
    if not isinstance(head, str) or not SHA1.fullmatch(head):
        raise TickError("OWNER_PREVIOUS_ATTEMPT_UNVERIFIED")
    successor_contract = json.loads(owner.source_blob(head, prepare.PATHS[0]))["result_return"]
    registered = ident["registered"]
    new = [successor_contract["issue_number"], *successor_contract.get("successor_issue_numbers", [])]
    if new[:-1] != registered or len(new) != len(registered) + 1 or type(new[-1]) is not int:
        raise TickError("OWNER_PREVIOUS_ATTEMPT_UNVERIFIED")
    issue = new[-1]
    plan = {"source_contract_sha256": record["contract_sha256"], "registered": registered,
            "successor_issue": issue, "proposed_successor_issue_numbers": new[1:]}
    owner.assert_branch(record["source_sha"], head, prepare.successor_changes(old, plan))
    # Retirement is a distinct protected operation. Stop for Owner review if
    # the adopted predecessor is no longer named in this current registry.
    current_ids = [current["issue_number"], *current.get("successor_issue_numbers", [])]
    if issue not in current_ids:
        raise TickError("OWNER_PREVIOUS_ADOPTION_HISTORY_REVIEW_REQUIRED")


def tick(owner, root=ROOT, attempt_dir=ATTEMPTS, reader=local_bytes):
    if os.geteuid() != OWNER_UID:
        raise TickError("OWNER_UID_MISMATCH")
    chain, parts = prepare._owner_attempt_chain(attempt_dir)
    try:
        directory = chain[-1]
        try:
            fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"state": "OWNER_TICK_ALREADY_RUNNING", "mutation_retry_authorized": False}
        prepare._verify_owner_attempt_chain(chain, parts)
        owner.require_actor()
        main, digest = verify_source(owner, root, reader)
        plan = prepare.prepare_monotonic(owner, main, digest)
        action = plan.get("action")
        if action not in ("OWNER_CREATE_IF_STILL_ABSENT", "OWNER_REUSE_AND_PREPARE_PR"):
            return {"state": action, "source_sha": main, "metadata_draft_only": True}
        identity = plan.get("identity")
        if not isinstance(identity, str) or not SHA256.fullmatch(identity):
            raise TickError("OWNER_PLAN_IDENTITY_UNVERIFIED")
        if plan.get("claim_state") != "ABSENT_OBSERVED":
            return {"state": plan.get("claim_state", "OWNER_RECHECK_REQUIRED"),
                    "source_sha": main, "identity": identity, "metadata_draft_only": True}
        previous = list(records(directory))
        if not any(record["identity"] == identity for record in previous):
            current = json.loads(owner.source_blob(main, prepare.PATHS[0]))["result_return"]
            for record in previous:
                previous_adopted(owner, record, current)
        prepare._verify_owner_attempt_chain(chain, parts)
        if verify_source(owner, root, reader) != (main, digest):
            raise TickError("OWNER_MAIN_CHANGED")
        result = prepare.prepare_monotonic_durable(owner, main, digest,
                            approved_identity=identity, attempt_dir=attempt_dir)
        # Only allowlisted metadata, never issue text, API output or credentials.
        return {"state": result.get("claim_state", result.get("action", "OWNER_RECHECK_REQUIRED")),
                "source_sha": main, "identity": identity,
                "durable_attempt": result.get("durable_attempt"),
                "metadata_draft_only": True,
                "mutation_retry_authorized": False}
    finally:
        for fd in reversed(chain):
            os.close(fd)


def main():
    # No arbitrary paths, repository, credentials or command arguments.
    if len(sys.argv) != 1:
        print("OWNER_TICK_ARGUMENTS_FORBIDDEN", file=sys.stderr)
        return 1
    try:
        print(json.dumps(tick(Owner(runner=protected_gh_runner)), sort_keys=True))
        return 0
    except (TickError, prepare.PrepareError, target.ResultTargetError, OSError, ValueError,
            TypeError, KeyError, AttributeError):
        # Exception text can contain external payloads. Do not emit it.
        print("OWNER_TICK_STOPPED_REVIEW_LOCAL_OWNER_EVIDENCE", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
