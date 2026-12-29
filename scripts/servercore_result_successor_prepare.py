#!/usr/bin/env python3
"""Prepare one successor through the existing authorized GitHub Owner route.

Default is read-only. Explicit Owner approval, exact Source pins and external
single-writer admission are required for any mutation. No main update, merge,
Host operation, credential management or retry of an uncertain mutation.
"""
import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import stat
from urllib.parse import quote

import servercore_result_target as target


PATHS = ("operations/github-project-bounded-host.json",
         "tests/servercore_result_target_test.py",
         "docs/GITHUB_PROJECT_CHAT_HOST_ROUTE.md", "docs/DESIGN_DELTA.md")


class PrepareError(ValueError):
    pass


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def replace_once(text, before, after):
    if text.count(before) != 1:
        raise PrepareError("SUCCESSOR_SOURCE_ANCHOR_CONFLICT")
    return text.replace(before, after, 1)


def successor_changes(sources, plan):
    """Exactly the four precedent paths; no selector/guard/authority change."""
    old = sources[PATHS[0]]
    if digest(old) != plan["source_contract_sha256"]:
        raise PrepareError("SUCCESSOR_CONTRACT_CHANGED")
    document = json.loads(old)
    contract = document["result_return"]
    registered = [contract["issue_number"], *contract.get("successor_issue_numbers", [])]
    issue = plan["successor_issue"]
    if (registered != plan["registered"] or type(issue) is not int or issue in registered
            or plan["proposed_successor_issue_numbers"] != [*registered[1:], issue]):
        raise PrepareError("SUCCESSOR_PLAN_CONFLICT")
    def json_list(values):
        return "    \"successor_issue_numbers\": [\n" + ",\n".join("      " + str(v) for v in values) + "\n    ]"
    new_contract = replace_once(old, json_list(registered[1:]), json_list([*registered[1:], issue]))
    expected = json.loads(old)
    expected["result_return"]["successor_issue_numbers"].append(issue)
    if json.loads(new_contract) != expected:
        raise PrepareError("SUCCESSOR_UNRELATED_CONTRACT_CHANGE")
    test = replace_once(sources[PATHS[1]], "EXPECTED_REGISTERED = " + str(registered),
                        "EXPECTED_REGISTERED = " + str([*registered, issue]))
    def doc_list(values):
        return "主 #" + str(values[0]) + "、予備 " + "・".join("#" + str(v) for v in values[1:]) + "。"
    route = replace_once(sources[PATHS[2]], doc_list(registered), doc_list([*registered, issue]))
    route += ("\n### Capacity successor #" + str(issue) + "\n"
              "Control #469 / adopted ordered result return: append the empty metadata-only standby "
              "under the existing Owner approval and preserve historical receipts, pin, limits and authority. "
              "Source/CI and actual running Sink parity remain separate gates; no replay.\n")
    delta = sources[PATHS[3]] + ("\n## Control #469 — prepared capacity successor #" + str(issue) +
        "\nExisting ordered registry: " + str(registered) + " → " + str([*registered, issue]) +
        ". Preserve dispatch/physical ceilings, durable pin, old receipts and authorization; no Host change "
        "or automatic main update. Owner review/CI/Source adoption and actual Sink parity remain required.\n")
    return dict(zip(PATHS, (new_contract, test, route, delta)))


class GitHubOwner:
    """Existing gh authentication only. Errors do not expose remote response bodies."""
    def __init__(self, runner=subprocess.run, reservation_observer=None):
        self.runner = runner
        self.reservation_observer = reservation_observer
        self.repo = target.OWNER
        self.prewrite_guard = None

    def api(self, path, *, method="GET", payload=None):
        if method != "GET":
            if self.prewrite_guard is None:
                raise PrepareError("OWNER_WRITE_GUARD_REQUIRED")
            self.prewrite_guard()
        args = ["gh", "api", path, "--method", method]
        kwargs = {"capture_output": True, "text": True, "timeout": 60, "check": False}
        if payload is not None:
            args += ["--input", "-"]
            kwargs["input"] = json.dumps(payload, ensure_ascii=False)
        try:
            response = self.runner(args, **kwargs)
            if response.returncode:
                if method == "GET" and target.api_error_is_throttled(response):
                    raise PrepareError("OWNER_READ_THROTTLED")
                raise ValueError()
            return json.loads(response.stdout)
        except PrepareError:
            raise
        except (OSError, ValueError, TypeError, subprocess.TimeoutExpired):
            raise PrepareError("OWNER_READ_UNAVAILABLE" if method == "GET" else
                               "OWNER_MUTATION_OUTCOME_UNKNOWN_RECHECK_ONLY") from None

    def repo_api(self, suffix, **kwargs):
        return self.api("repos/" + self.repo + "/" + suffix, **kwargs)

    def reservation_snapshot(self, expected_main, expected_contract):
        if self.reservation_observer is not None:
            return self.reservation_observer.reservation_snapshot(expected_main, expected_contract)
        # GitHub alone does not prove accepted, queued or unpublished Host receipts.
        # An existing authorized Owner adapter must provide a verified observation.
        return {"status": "UNKNOWN", "main": expected_main,
                "contract_sha256": expected_contract, "pending": None, "queued": None}

    def owner_lock_snapshot(self, expected_main, expected_contract):
        if self.reservation_observer is not None:
            return self.reservation_observer.owner_lock_snapshot(expected_main, expected_contract)
        # Real proof belongs to the existing external Owner single-writer lock.
        return {"status": "UNKNOWN", "main": expected_main,
                "contract_sha256": expected_contract, "lock_id": None}

    def main_sha(self):
        return self.repo_api("git/ref/heads/main")["object"]["sha"]

    def source_blob(self, sha, path):
        row = self.repo_api("contents/" + path + "?ref=" + sha)
        try:
            raw = base64.b64decode(row["content"], validate=False)
            if hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest() != row["sha"]:
                raise ValueError()
            return raw.decode("utf-8")
        except (ValueError, TypeError, KeyError, UnicodeError):
            raise PrepareError("OWNER_SOURCE_BLOB_MISMATCH") from None

    def source(self, sha):
        return {path: self.source_blob(sha, path) for path in PATHS}

    def read_registry_contract(self, sha):
        if self.repo_api("git/commits/" + sha).get("sha") != sha:
            raise PrepareError("REGISTRY_HISTORY_SOURCE_UNVERIFIED")
        value = json.loads(self.source_blob(sha, PATHS[0]))["result_return"]
        return {"source_sha": sha, "verified": True, "contract": value}

    def retirement_snapshot(self, expected_main, expected_contract, retired_issue):
        # GitHub-only API has no proof of both Hosts' old pin/queue state.
        return {"status": "UNKNOWN", "source_sha": expected_main,
                "contract_sha256": expected_contract, "retired_issue": retired_issue}

    def create_issue(self, plan):
        issue = self.repo_api("issues", method="POST", payload={
            "title": plan["issue_title"], "body": plan["issue_body"]})
        if type(issue.get("number")) is not int:
            raise PrepareError("OWNER_MUTATION_OUTCOME_UNKNOWN_RECHECK_ONLY")
        return issue["number"]

    def matching_head(self, branch):
        rows = self.repo_api("git/matching-refs/heads/" + quote(branch, safe="/-"))
        exact = [r["object"]["sha"] for r in rows if r["ref"] == "refs/heads/" + branch]
        if len(exact) > 1:
            raise PrepareError("OWNER_BRANCH_CONFLICT")
        return exact[0] if exact else None

    def assert_branch(self, base, head, changes):
        record = self.repo_api("git/commits/" + head)
        if [p["sha"] for p in record["parents"]] != [base]:
            raise PrepareError("OWNER_BRANCH_CONFLICT")
        comparison = self.repo_api("compare/" + base + "..." + head)
        if ({r["filename"] for r in comparison["files"]} != set(changes)
                or any(r["status"] != "modified" for r in comparison["files"])
                or self.source(head) != changes):
            raise PrepareError("OWNER_BRANCH_CONFLICT")

    def assert_regular_modes(self, base):
        root = self.repo_api("git/commits/" + base)["tree"]["sha"]
        cache = {}
        for path in PATHS:
            tree = root
            parts = path.split("/")
            for i, part in enumerate(parts):
                if tree not in cache:
                    rows = self.repo_api("git/trees/" + tree)
                    if rows.get("truncated") is not False:
                        raise PrepareError("OWNER_TREE_UNVERIFIED")
                    cache[tree] = rows["tree"]
                entries = [r for r in cache[tree] if r.get("path") == part]
                if len(entries) != 1:
                    raise PrepareError("OWNER_TREE_UNVERIFIED")
                entry = entries[0]
                if i == len(parts) - 1:
                    if entry.get("mode") != "100644" or entry.get("type") != "blob":
                        raise PrepareError("OWNER_SOURCE_MODE_CONFLICT")
                elif entry.get("type") == "tree":
                    tree = entry["sha"]
                else:
                    raise PrepareError("OWNER_TREE_UNVERIFIED")

    def recheck_pr(self, base, changes, plan):
        branch = plan["proposed_branch"]
        head = self.matching_head(branch)
        if head is None:
            return {"branch": branch, "head": None, "pr": None, "state": "BRANCH_NOT_OBSERVED"}
        self.assert_branch(base, head, changes)
        owner = self.repo.split("/", 1)[0]
        rows = self.repo_api("pulls?state=all&head=" + quote(owner + ":" + branch, safe="") + "&base=main&per_page=100")
        if not rows:
            return {"branch": branch, "head": head, "pr": None, "state": "PR_NOT_OBSERVED"}
        if len(rows) != 1 or rows[0]["state"] != "open" or rows[0]["head"]["sha"] != head or rows[0]["base"]["ref"] != "main":
            raise PrepareError("OWNER_PR_CONFLICT")
        return {"branch": branch, "head": head, "pr": rows[0]["number"], "state": "PR_OBSERVED"}

    def prepare_pr(self, base, changes, plan, *, claim_owned=False):
        branch = plan["proposed_branch"]
        issue = plan["successor_issue"]
        if self.main_sha() != base:
            raise PrepareError("OWNER_MAIN_CHANGED")
        self.assert_regular_modes(base)
        head = self.matching_head(branch)
        if claim_owned and head != base:
            raise PrepareError("OWNER_SOURCE_CLAIM_CHANGED")
        if head is None or claim_owned:
            tree = self.repo_api("git/commits/" + base)["tree"]["sha"]
            content = [{"path": p, "mode": "100644", "type": "blob", "content": c}
                       for p, c in changes.items()]
            tree = self.repo_api("git/trees", method="POST", payload={"base_tree": tree, "tree": content})["sha"]
            head = self.repo_api("git/commits", method="POST", payload={
                "message": f"Terminal: register successor result index #{issue}",
                "tree": tree, "parents": [base]})["sha"]
            if claim_owned:
                if self.matching_head(branch) != base:
                    raise PrepareError("OWNER_SOURCE_CLAIM_CHANGED")
                self.repo_api("git/refs/heads/" + quote(branch, safe="/-"), method="PATCH",
                              payload={"sha": head, "force": False})
                if self.matching_head(branch) != head:
                    raise PrepareError("OWNER_SOURCE_CLAIM_READBACK_MISMATCH")
                self.monotonic_claim_expected_head = head
            else:
                self.repo_api("git/refs", method="POST", payload={"ref": "refs/heads/" + branch, "sha": head})
        self.assert_branch(base, head, changes)
        if self.matching_head(branch) != head or self.main_sha() != base:
            raise PrepareError("OWNER_BRANCH_OR_MAIN_CHANGED")
        owner = self.repo.split("/", 1)[0]
        rows = self.repo_api("pulls?state=all&head=" + quote(owner + ":" + branch, safe="") + "&base=main&per_page=100")
        if len(rows) > 1:
            raise PrepareError("OWNER_PR_CONFLICT")
        if rows:
            pr = rows[0]
            if pr["state"] != "open" or pr["head"]["sha"] != head or pr["base"]["ref"] != "main":
                raise PrepareError("OWNER_PR_CONFLICT")
        else:
            pr = self.repo_api("pulls", method="POST", payload={
                "title": f"Terminal: register successor result index #{issue}",
                "head": branch, "base": "main", "draft": True,
                "body": ("Control #469 / Control #10; existing ordered registry successor, preserve old receipts, "
                         "limits, pin and authority. No main/Host mutation or replay. Source review and actual "
                         "Sink parity separate.\n\n"
                         "DESIGN_BASELINE_REF=docs/SERVER_CORE_DESIGN.md §16; Control #10/#469; PR #381/#447/#468\n"
                         "DESIGN_REQUIREMENT=Preserve authorized durable result return\n"
                         "DESIGN_ALIGNMENT_EVIDENCE=Existing ordered registry only\n"
                         "README_UPDATE_REQUIRED=NO\nPROJECT_TREE_UPDATE_REQUIRED=NO\n"
                         "DESIGN_DELTA_REQUIRED=YES\nSYSTEM_DOCUMENT_REQUIRED=UPDATE_EXISTING\n"
                         "SYSTEM_DOCUMENT_PATH=docs/GITHUB_PROJECT_CHAT_HOST_ROUTE.md")})
        exact = self.repo_api("pulls/" + str(pr["number"]))
        if exact["head"]["sha"] != head or exact["base"]["ref"] != "main" or exact["state"] != "open":
            raise PrepareError("OWNER_PR_READBACK_MISMATCH")
        return {"branch": branch, "head": head, "pr": exact["number"]}


def _reservation_observation(owner, main, contract_sha):
    value = owner.reservation_snapshot(main, contract_sha)
    verified = (isinstance(value, dict) and value.get("status") == "VERIFIED"
        and value.get("main") == main and value.get("contract_sha256") == contract_sha
        and type(value.get("pending")) is int and value["pending"] >= 0
        and type(value.get("queued")) is int and value["queued"] >= 0
        and isinstance(value.get("lock_id"), str) and bool(value["lock_id"]))
    return value if verified else None


def _lock_observation(owner, main, contract_sha):
    value = owner.owner_lock_snapshot(main, contract_sha)
    verified = (isinstance(value, dict) and value.get("status") == "VERIFIED"
        and value.get("main") == main and value.get("contract_sha256") == contract_sha
        and value.get("single_writer") is True and isinstance(value.get("lock_id"), str)
        and bool(value["lock_id"]))
    return value if verified else None


def prepare(owner, expected_main, expected_contract, *, approved_identity=None,
            apply=False, owner_single_writer=False, recheck_only=False):
    if owner.main_sha() != expected_main:
        raise PrepareError("OWNER_MAIN_CHANGED")
    sources = owner.source(expected_main)
    if digest(sources[PATHS[0]]) != expected_contract:
        raise PrepareError("SUCCESSOR_CONTRACT_CHANGED")
    contract = json.loads(sources[PATHS[0]])["result_return"]
    if contract != target.load_target():
        raise PrepareError("LOCAL_REMOTE_CONTRACT_MISMATCH")

    def observation():
        # A unique pending observation may overlap queued requests. Sum is a
        # conservative upper bound, not a claim of exact disjoint reservations.
        evidence = _reservation_observation(owner, expected_main, expected_contract)
        return evidence, (evidence["pending"] + evidence["queued"] if evidence is not None else None)

    reservation, bound = observation()
    plan = target.plan_successor(contract, expected_contract, owner.runner, reserved_slots=bound)
    lock = _lock_observation(owner, expected_main, expected_contract)
    plan["owner_lock_status"] = "VERIFIED" if lock is not None else "UNKNOWN"
    plan["reservation_status"] = "VERIFIED_UPPER_BOUND" if reservation is not None else "UNKNOWN"
    if reservation is not None:
        plan["observed_pending"] = reservation["pending"]
        plan["observed_queued"] = reservation["queued"]
    if recheck_only:
        if apply:
            raise PrepareError("OWNER_RECHECK_MUTATION_CONFLICT")
        observed = (owner.recheck_pr(expected_main, successor_changes(sources, plan), plan)
                    if plan["action"] == "OWNER_REUSE_AND_PREPARE_PR" else {"state": "ISSUE_NOT_OBSERVED"})
        return {**plan, **observed, "dry_run": True, "recheck_only": True,
                "unknown_outcome_not_authorized_for_retry": True}
    if not apply:
        return {**plan, "dry_run": True}
    if (not owner_single_writer or not approved_identity
            or plan.get("identity") != approved_identity):
        raise PrepareError("OWNER_APPROVAL_OR_SINGLE_WRITER_REQUIRED")
    if reservation is None:
        raise PrepareError("OWNER_RESERVATION_EVIDENCE_UNKNOWN")
    if lock is None:
        raise PrepareError("OWNER_LOCK_EVIDENCE_UNKNOWN")
    if reservation["lock_id"] != lock["lock_id"]:
        raise PrepareError("OWNER_RESERVATION_LOCK_MISMATCH")
    lock_id = lock["lock_id"]

    def live_evidence():
        if owner.main_sha() != expected_main:
            raise PrepareError("OWNER_MAIN_CHANGED")
        current_lock = _lock_observation(owner, expected_main, expected_contract)
        if current_lock is None or current_lock["lock_id"] != lock_id:
            raise PrepareError("OWNER_LOCK_EVIDENCE_CHANGED")
        current, upper_bound = observation()
        if current is None:
            raise PrepareError("OWNER_RESERVATION_EVIDENCE_UNKNOWN")
        if current["lock_id"] != lock_id:
            raise PrepareError("OWNER_RESERVATION_LOCK_MISMATCH")
        report = target.effective_capacity_report(contract, upper_bound, owner.runner)
        if report["status"] not in ("LOW", "EXHAUSTED", "RESERVATION_LOW", "RESERVATION_EXHAUSTED"):
            raise PrepareError("OWNER_CAPACITY_EVIDENCE_CHANGED")
        return current, upper_bound

    def replan():
        current, upper = live_evidence()
        fresh = target.plan_successor(contract, expected_contract, owner.runner, reserved_slots=upper)
        if fresh.get("identity") != approved_identity:
            raise PrepareError("OWNER_SUCCESSOR_PLAN_CHANGED")
        return fresh

    owner.prewrite_guard = live_evidence
    try:
        plan = replan()
        if plan["action"] == "OWNER_CREATE_IF_STILL_ABSENT":
            created = owner.create_issue(plan)
            plan = replan()
            if plan.get("successor_issue") != created:
                raise PrepareError("OWNER_ISSUE_READBACK_MISMATCH")
        if plan["action"] != "OWNER_REUSE_AND_PREPARE_PR":
            raise PrepareError("OWNER_SUCCESSOR_PLAN_NOT_ADMITTED")
        if owner.main_sha() != expected_main or owner.source(expected_main) != sources:
            raise PrepareError("OWNER_SOURCE_CHANGED")
        changes = successor_changes(sources, plan)
        result = owner.prepare_pr(expected_main, changes, plan)
        return {**plan, **result, "applied": True, "dry_run": False, "main_updated": False,
                "reservation_status": "VERIFIED_UPPER_BOUND", "owner_lock_status": "VERIFIED",
                "runtime_cutover_verified": False}
    finally:
        owner.prewrite_guard = None


def prepare_monotonic(owner, expected_main, expected_contract, *, approved_identity=None, apply=False,
                      recheck_only=False, storage_guard=None):
    """Prepare only a monotonic append draft, with an atomic Source branch claim.

    A fresh claim is the existing GitHub ref that will become the PR branch.
    Existing/uncertain claims are read-only; only the successful creator in
    this invocation can POST an Issue or fast-forward the claimed ref.
    No global Sender lock is implied, and no main/Sink/Host change is admitted.
    """
    if recheck_only and apply:
        raise PrepareError("OWNER_RECHECK_MUTATION_CONFLICT")
    current_main = owner.main_sha()
    if not recheck_only and current_main != expected_main:
        raise PrepareError("OWNER_MAIN_CHANGED")
    sources = owner.source(expected_main)
    if digest(sources[PATHS[0]]) != expected_contract:
        raise PrepareError("SUCCESSOR_CONTRACT_CHANGED")
    contract = json.loads(sources[PATHS[0]])["result_return"]
    if recheck_only:
        # Historical Source is immutable even when main subsequently advanced.
        # This path only recovers the previous claim marker and cannot authorize
        # a new write on absent/ambiguous observations.
        identity = target._successor_issue_identity(contract)
        branch = "fix/terminal-result-capacity-preallocate-" + identity["identity"]
        observed = {"identity": identity["identity"], "proposed_branch": branch,
                    "source_contract_sha256": expected_contract, "source_sha": expected_main,
                    "current_main": current_main, "dry_run": True, "source_prepare_only": True,
                    "mutation_retry_authorized": False, "applied": False}
        try:
            issue = target._find_existing_successor(contract, identity, owner.runner)
        except target.ResultTargetError as exc:
            return {**observed, "claim_state": "READBACK_UNKNOWN", "reason": str(exc)}
        head = owner.matching_head(branch)
        observed.update(successor_issue=issue, claim_head=head)
        if head is None:
            return {**observed, "claim_state": "ABSENT_NOT_PROOF_OF_TERMINAL"}
        if head == expected_main:
            return {**observed, "claim_state": "EXISTING_CLAIM_RECHECK_REQUIRED"}
        if issue is None:
            return {**observed, "claim_state": "OWNER_SOURCE_CLAIM_IDENTITY_UNVERIFIED"}
        observed.update(registered=identity["registered"], action="OWNER_REUSE_AND_PREPARE_PR",
                        proposed_successor_issue_numbers=[*contract.get("successor_issue_numbers", []), issue])
        changes = successor_changes(sources, observed)
        result = owner.recheck_pr(expected_main, changes, observed)
        return {**observed, **result, "claim_state": "EXISTING_CLAIM_READBACK_ONLY"}
    if contract != target.load_target():
        raise PrepareError("LOCAL_REMOTE_CONTRACT_MISMATCH")
    plan = target.plan_monotonic_successor(contract, expected_contract, owner.runner)
    if plan["action"] not in ("OWNER_CREATE_IF_STILL_ABSENT", "OWNER_REUSE_AND_PREPARE_PR"):
        return {**plan, "dry_run": not apply, "source_prepare_only": True}
    branch = plan["proposed_branch"]
    existing = owner.matching_head(branch)
    if existing is not None:
        # This invocation does not own the existing atomic claim, even if it
        # was created by the same account. Never repeat an uncertain POST.
        if existing == expected_main:
            return {**plan, "dry_run": True, "source_prepare_only": True,
                    "claim_state": "EXISTING_CLAIM_RECHECK_REQUIRED", "claim_head": existing}
        if plan["action"] != "OWNER_REUSE_AND_PREPARE_PR":
            raise PrepareError("OWNER_SOURCE_CLAIM_IDENTITY_UNVERIFIED")
        changes = successor_changes(sources, plan)
        observed = owner.recheck_pr(expected_main, changes, plan)
        return {**plan, **observed, "dry_run": True, "source_prepare_only": True,
                "claim_state": "EXISTING_CLAIM_READBACK_ONLY"}
    if not apply:
        return {**plan, "dry_run": True, "source_prepare_only": True, "claim_state": "ABSENT_OBSERVED"}
    if not approved_identity or approved_identity != plan.get("identity"):
        raise PrepareError("OWNER_APPROVAL_IDENTITY_REQUIRED")
    claimed = False
    owner.monotonic_claim_expected_head = expected_main

    def source_guard():
        if storage_guard is not None:
            storage_guard()
        if owner.main_sha() != expected_main:
            raise PrepareError("OWNER_MAIN_CHANGED")
        # Before the claim, atomically create the precise absent ref. After it,
        # never treat another ref as ours. The actual branch fast-forward
        # additionally has GitHub's non-forced ref update precondition.
        current = owner.matching_head(branch)
        if not claimed and current is not None:
            raise PrepareError("OWNER_SOURCE_CLAIM_CONFLICT")
        if claimed and current != owner.monotonic_claim_expected_head:
            raise PrepareError("OWNER_SOURCE_CLAIM_CHANGED")
        if storage_guard is not None:
            storage_guard()

    owner.prewrite_guard = source_guard
    try:
        owner.repo_api("git/refs", method="POST",
                       payload={"ref": "refs/heads/" + branch, "sha": expected_main})
        if owner.matching_head(branch) != expected_main:
            raise PrepareError("OWNER_SOURCE_CLAIM_READBACK_MISMATCH")
        claimed = True
        fresh = target.plan_monotonic_successor(contract, expected_contract, owner.runner)
        if fresh.get("identity") != approved_identity or fresh.get("proposed_branch") != branch:
            raise PrepareError("OWNER_SUCCESSOR_PLAN_CHANGED")
        if fresh["action"] == "OWNER_CREATE_IF_STILL_ABSENT":
            if owner.matching_head(branch) != expected_main:
                raise PrepareError("OWNER_SOURCE_CLAIM_CHANGED")
            created = owner.create_issue(fresh)
            fresh = target.plan_monotonic_successor(contract, expected_contract, owner.runner)
            if fresh.get("successor_issue") != created:
                raise PrepareError("OWNER_ISSUE_READBACK_MISMATCH")
        if (fresh["action"] != "OWNER_REUSE_AND_PREPARE_PR" or fresh.get("identity") != approved_identity
                or fresh.get("proposed_branch") != branch or owner.matching_head(branch) != expected_main
                or owner.main_sha() != expected_main or owner.source(expected_main) != sources):
            raise PrepareError("OWNER_SOURCE_PREPARATION_CHANGED")
        changes = successor_changes(sources, fresh)
        result = owner.prepare_pr(expected_main, changes, fresh, claim_owned=True)
        return {**fresh, **result, "applied": True, "dry_run": False, "source_prepare_only": True,
                "claim_state": "FRESH_CLAIM_PREPARED", "main_updated": False,
                "runtime_cutover_verified": False}
    finally:
        owner.prewrite_guard = None
        owner.monotonic_claim_expected_head = None


def _owner_attempt_chain(attempt_dir):
    """Open the entire canonical path by descriptor; no untrusted writable ancestor."""
    if (not isinstance(attempt_dir, str) or not attempt_dir.startswith("/")
            or attempt_dir == "/" or attempt_dir.startswith("//")
            or os.path.normpath(attempt_dir) != attempt_dir):
        raise PrepareError("OWNER_PROTECTED_ATTEMPT_DIR_REQUIRED")
    parts = attempt_dir[1:].split("/")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    chain = []
    try:
        chain.append(os.open("/", flags))
        for part in parts:
            chain.append(os.open(part, flags, dir_fd=chain[-1]))
        _verify_owner_attempt_chain(chain, parts)
        return chain, parts
    except (OSError, PrepareError):
        for fd in reversed(chain):
            os.close(fd)
        raise PrepareError("OWNER_PROTECTED_ATTEMPT_DIR_REQUIRED") from None


def _verify_owner_attempt_chain(chain, parts):
    """Prove each name still refers to the same protected directory as its fd."""
    uid = os.geteuid()
    for index, fd in enumerate(chain):
        st = os.fstat(fd)
        current = (os.stat("/", follow_symlinks=False) if index == 0 else
                   os.stat(parts[index - 1], dir_fd=chain[index - 1],
                           follow_symlinks=False))
        if (not stat.S_ISDIR(st.st_mode) or not stat.S_ISDIR(current.st_mode)
                or (st.st_dev, st.st_ino) != (current.st_dev, current.st_ino)
                or st.st_uid not in (0, uid) or stat.S_IMODE(st.st_mode) & 0o022):
            raise PrepareError("OWNER_PROTECTED_ATTEMPT_DIR_REQUIRED")
        if index == len(chain) - 1 and (st.st_uid != uid or stat.S_IMODE(st.st_mode) != 0o700):
            raise PrepareError("OWNER_PROTECTED_ATTEMPT_DIR_REQUIRED")


def prepare_monotonic_durable(owner, expected_main, expected_contract, *, approved_identity,
                              attempt_dir):
    """Reserve one Owner attempt durably before any remote mutation.

    The supplied directory must already exist, be private and belong to the
    executing Owner. Every ancestor must be protected against untrusted rename.
    An exclusive marker is never removed or overwritten by
    this operation, including on failure. It binds the plan across Source
    changes; a later invocation can only read back the original attempt.
    """
    if (not isinstance(expected_main, str) or not re.fullmatch(r"[0-9a-f]{40}", expected_main)
            or not isinstance(expected_contract, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_contract)):
        raise PrepareError("OWNER_SOURCE_PINS_REQUIRED")
    if not isinstance(approved_identity, str) or not re.fullmatch(r"[0-9a-f]{64}", approved_identity):
        raise PrepareError("OWNER_APPROVAL_IDENTITY_REQUIRED")
    chain, parts = _owner_attempt_chain(attempt_dir)
    directory = chain[-1]
    name = "successor-" + approved_identity + ".json"
    record = {"schema": "servercore.owner-successor-attempt/v1", "identity": approved_identity,
              "source_sha": expected_main, "contract_sha256": expected_contract}

    def existing():
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        except FileNotFoundError:
            return None
        except OSError:
            raise PrepareError("OWNER_ATTEMPT_READBACK_INVALID") from None
        with os.fdopen(fd, "rb") as stream:
            st = os.fstat(stream.fileno())
            if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid()
                    or stat.S_IMODE(st.st_mode) != 0o600 or st.st_nlink != 1 or st.st_size > 1024):
                raise PrepareError("OWNER_ATTEMPT_READBACK_INVALID")
            try:
                prior = json.loads(stream.read(1025))
            except (ValueError, UnicodeError):
                raise PrepareError("OWNER_ATTEMPT_READBACK_INVALID") from None
            if (not isinstance(prior, dict) or set(prior) != set(record)
                    or prior.get("schema") != record["schema"] or prior.get("identity") != approved_identity
                    or not isinstance(prior.get("source_sha"), str)
                    or not re.fullmatch(r"[0-9a-f]{40}", prior["source_sha"])
                    or not isinstance(prior.get("contract_sha256"), str)
                    or not re.fullmatch(r"[0-9a-f]{64}", prior["contract_sha256"])):
                raise PrepareError("OWNER_ATTEMPT_READBACK_INVALID")
            return prior

    def readback(prior):
        _verify_owner_attempt_chain(chain, parts)
        result = prepare_monotonic(owner, prior["source_sha"], prior["contract_sha256"], recheck_only=True)
        _verify_owner_attempt_chain(chain, parts)
        if result.get("identity") != approved_identity:
            raise PrepareError("OWNER_ATTEMPT_READBACK_INVALID")
        return {**result, "durable_attempt": "EXISTING_READBACK_ONLY", "mutation_retry_authorized": False}

    try:
        _verify_owner_attempt_chain(chain, parts)
        prior = existing()
        if prior is not None:
            return readback(prior)
        plan = prepare_monotonic(owner, expected_main, expected_contract)
        if plan.get("claim_state") != "ABSENT_OBSERVED":
            return plan
        if plan.get("identity") != approved_identity:
            raise PrepareError("OWNER_APPROVAL_IDENTITY_REQUIRED")
        _verify_owner_attempt_chain(chain, parts)
        try:
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         0o600, dir_fd=directory)
        except FileExistsError:
            # A simultaneous claimant won. Never dispatch, even if its record
            # has not yet finished writing; malformed/incomplete is fail closed.
            prior = existing()
            if prior is None:
                raise PrepareError("OWNER_ATTEMPT_READBACK_INVALID")
            return readback(prior)
        with os.fdopen(fd, "wb") as stream:
            marker_st = os.fstat(stream.fileno())
            marker_identity = (marker_st.st_dev, marker_st.st_ino)
            stream.write(json.dumps(record, sort_keys=True, separators=(",", ":")).encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        os.fsync(directory)
        def storage_guard():
            _verify_owner_attempt_chain(chain, parts)
            st = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if (st.st_dev, st.st_ino) != marker_identity or existing() != record:
                raise PrepareError("OWNER_ATTEMPT_READBACK_INVALID")

        storage_guard()
        result = prepare_monotonic(owner, expected_main, expected_contract, approved_identity=approved_identity,
                                   apply=True, storage_guard=storage_guard)
        storage_guard()
        return {**result, "durable_attempt": "RECORDED_BEFORE_WRITE", "mutation_retry_authorized": False}
    except OSError:
        raise PrepareError("OWNER_ATTEMPT_STORAGE_FAILED_RECHECK_ONLY") from None
    finally:
        for fd in reversed(chain):
            os.close(fd)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-main", required=True)
    parser.add_argument("--expected-contract-sha256", required=True)
    parser.add_argument("--approved-plan-identity")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply-owner-approved", action="store_true")
    mode.add_argument("--recheck-unknown-only", action="store_true")
    mode.add_argument("--plan-registry-rotation", action="store_true")
    mode.add_argument("--history-issue", type=int)
    mode.add_argument("--plan-monotonic-preparation", action="store_true")
    mode.add_argument("--apply-monotonic-owner-approved", action="store_true")
    mode.add_argument("--recheck-monotonic-unknown-only", action="store_true")
    parser.add_argument("--owner-single-writer-confirmed", action="store_true")
    parser.add_argument("--owner-attempt-dir", help="Existing private Owner directory; required for monotonic apply")
    args = parser.parse_args(argv)
    if (not re.fullmatch(r"[0-9a-f]{40}", args.expected_main)
            or not re.fullmatch(r"[0-9a-f]{64}", args.expected_contract_sha256)):
        parser.error("exact Source pins required")
    try:
        owner = GitHubOwner()
        if args.plan_monotonic_preparation or args.apply_monotonic_owner_approved or args.recheck_monotonic_unknown_only:
            if args.apply_monotonic_owner_approved:
                result = prepare_monotonic_durable(owner, args.expected_main, args.expected_contract_sha256,
                    approved_identity=args.approved_plan_identity, attempt_dir=args.owner_attempt_dir)
            else:
                result = prepare_monotonic(owner, args.expected_main, args.expected_contract_sha256,
                    recheck_only=args.recheck_monotonic_unknown_only)
            print(json.dumps(result, sort_keys=True))
            return 0
        if args.plan_registry_rotation or args.history_issue is not None:
            import servercore_result_registry_rotation as rotation
            if owner.main_sha() != args.expected_main:
                raise PrepareError("OWNER_MAIN_CHANGED")
            text = owner.source_blob(args.expected_main, PATHS[0])
            if digest(text) != args.expected_contract_sha256:
                raise PrepareError("SUCCESSOR_CONTRACT_CHANGED")
            contract = json.loads(text)["result_return"]
            if contract != target.load_target():
                raise PrepareError("LOCAL_REMOTE_CONTRACT_MISMATCH")
            if args.history_issue is not None:
                if args.history_issue < 1:
                    raise PrepareError("REGISTRY_HISTORY_ISSUE_INVALID")
                result = rotation.read_history_target(contract, args.history_issue, owner.read_registry_contract)
            else:
                proof = owner.retirement_snapshot(args.expected_main, args.expected_contract_sha256,
                                                  contract["issue_number"])
                result = rotation.plan_rotation(contract, args.expected_main, args.expected_contract_sha256,
                                                proof, owner.runner, owner.read_registry_contract)
            print(json.dumps(result, sort_keys=True))
            return 0
        result = prepare(owner, args.expected_main, args.expected_contract_sha256,
                         approved_identity=args.approved_plan_identity, apply=args.apply_owner_approved,
                         owner_single_writer=args.owner_single_writer_confirmed,
                         recheck_only=args.recheck_unknown_only)
    except (PrepareError, target.ResultTargetError) as exc:
        raise SystemExit(str(exc)) from None
    except (KeyError, TypeError, ValueError):
        # Never print remote payloads or automatically retry an uncertain write.
        raise SystemExit("OWNER_PREPARE_STOPPED_RECHECK_EXISTING_STATE") from None
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
