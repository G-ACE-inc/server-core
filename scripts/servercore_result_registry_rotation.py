#!/usr/bin/env python3
"""Read-only Owner plan for finite active result registry rollover.

Uses the immutable existing Git Source chain, not a new database or an
unbounded active candidate list. This module cannot POST or modify Source.
"""
import hashlib
import json
import re

import servercore_result_target as target


ACTIVE_LIMIT = target.MAX_SUCCESSORS + 1
HISTORY_STEPS_PER_LOOKUP = 16


class RotationError(ValueError):
    pass


def active_numbers(contract):
    return [x["issue_number"] for x in target.candidate_targets(contract)]


def _same_contract_boundary(left, right):
    return all(left.get(k) == right.get(k) for k in
               ("repository", "kind", "marker", "dispatch_comment_ceiling"))


def read_history_target(contract, issue_number, read_contract_at_sha, *,
                        max_steps=HISTORY_STEPS_PER_LOOKUP):
    """Owner's bounded read-only history lookup. Never admits publication.

    The adapter must return independently verified exact Source commit/blob.
    An unreadable, cyclic, ambiguous or truncated history is UNKNOWN.
    """
    if type(max_steps) is not int or not 1 <= max_steps <= HISTORY_STEPS_PER_LOOKUP:
        return {"status": "UNKNOWN", "issue": issue_number, "reason": "REGISTRY_HISTORY_LOOKUP_BOUND",
                "publish_authorized": False}
    current = contract
    seen = set()
    for _ in range(max_steps):
        if "previous_registry" not in current:
            return {"status": "NOT_FOUND", "issue": issue_number, "publish_authorized": False}
        link = current["previous_registry"]
        try:
            target.validate_registry_link(current, link)
            sha = link["source_sha"]
            if sha in seen:
                raise RotationError("REGISTRY_HISTORY_CYCLE")
            seen.add(sha)
            row = read_contract_at_sha(sha)
            if not isinstance(row, dict) or row.get("source_sha") != sha or row.get("verified") is not True:
                raise RotationError("REGISTRY_HISTORY_SOURCE_UNVERIFIED")
            previous = row["contract"]
            old = active_numbers(previous)
            now = active_numbers(current)
            retired = link["retired_issue_number"]
            if (not _same_contract_boundary(previous, current) or len(old) != ACTIVE_LIMIT or len(now) != ACTIVE_LIMIT
                    or len(set(old)) != len(old) or len(set(now)) != len(now)
                    or any(type(v) is not int or v < 1 for v in [*old, *now])
                    or old[0] != retired or now[-1] in old
                    or now[:len(old)-1] != old[1:]):
                raise RotationError("REGISTRY_HISTORY_TRANSITION_INVALID")
            older_link = previous.get("previous_registry")
            if older_link is not None:
                target.validate_registry_link(previous, older_link)
                if link["historical_max_issue_number"] != max(retired, older_link["historical_max_issue_number"]):
                    raise RotationError("REGISTRY_HISTORY_HIGH_WATERMARK_CONFLICT")
            if retired == issue_number:
                return {"status": "HISTORICAL", "issue": issue_number, "source_sha": sha,
                        "evidence_sha256": link["evidence_sha256"], "publish_authorized": False}
            current = previous
        except (target.ResultTargetError, RotationError, KeyError, TypeError, ValueError, OSError):
            return {"status": "UNKNOWN", "issue": issue_number, "publish_authorized": False}
    return {"status": "UNKNOWN", "issue": issue_number, "reason": "REGISTRY_HISTORY_LOOKUP_BOUND",
            "next_source_sha": sha if seen else None, "publish_authorized": False}


def _proof_digest(proof):
    return hashlib.sha256(json.dumps(proof, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def _valid_retirement_proof(proof, source_sha, contract_sha, retired, earlier_max):
    """Only consume an already authenticated Owner observation; no CLI flag proof."""
    if (not isinstance(proof, dict) or proof.get("status") != "VERIFIED"
            or proof.get("source_sha") != source_sha or proof.get("contract_sha256") != contract_sha
            or proof.get("retired_issue") != retired or proof.get("owner_lock_status") != "VERIFIED"
            or proof.get("source_history_verified") is not True
            or proof.get("historical_receipts_verified") is not True
            or type(proof.get("historical_max_issue_number")) is not int
            or proof["historical_max_issue_number"] < 0
            or (earlier_max is not None and proof["historical_max_issue_number"] != earlier_max)
            or type(proof.get("gateway_queued")) is not int or proof["gateway_queued"] != 0):
        return False
    hosts = proof.get("hosts")
    if not isinstance(hosts, dict) or set(hosts) != {"contabo", "gserver"}:
        return False
    for host in hosts.values():
        if (not isinstance(host, dict) or host.get("status") != "VERIFIED"
                or any(type(host.get(k)) is not int or host[k] != 0 for k in
                       ("unresolved_retiring_pins", "unknown_records", "pending_writer",
                        "active_or_queued"))
                or not isinstance(host.get("receipt_inventory_sha256"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", host["receipt_inventory_sha256"])):
            return False
    return True


def plan_rotation(contract, source_sha, contract_sha, proof, runner, read_contract_at_sha, *,
                  new_issue=None):
    """Plan one generation only after actual hard-full and no old unresolved pin.

    The existing Owner must revalidate the proof immediately before Source
    review/apply. Source acceptance, Sink parity, and live readback are separate.
    """
    active = active_numbers(contract)
    base = {"status": "BLOCKED", "applied": False, "publish_authorized": False,
            "active": active, "source_sha": source_sha, "source_contract_sha256": contract_sha,
            "owner_approval_required": True, "runtime_cutover_verified": False}
    if (not isinstance(source_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", source_sha)
            or not isinstance(contract_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", contract_sha)
            or len(active) != ACTIVE_LIMIT or len(set(active)) != ACTIVE_LIMIT):
        return {**base, "reason": "REGISTRY_ROTATION_NOT_ADMITTED"}
    report = target.pool_capacity_report(contract, runner)
    if report["status"] not in ("LOW", "EXHAUSTED"):
        return {**base, "reason": "REGISTRY_CAPACITY_NOT_PROVEN_LOW"}
    retired = active[0]
    try:
        target.check_capacity(target.candidate_targets(contract)[0], runner)
    except target.ResultTargetError as exc:
        if str(exc) != "RESULT_TARGET_CAPACITY_EXHAUSTED":
            return {**base, "reason": "REGISTRY_OLDEST_NOT_CONFIRMED_HARD_FULL"}
    else:
        return {**base, "reason": "REGISTRY_OLDEST_NOT_CONFIRMED_HARD_FULL"}
    previous_link = contract.get("previous_registry")
    if previous_link is not None:
        try:
            target.validate_registry_link(contract, previous_link)
        except target.ResultTargetError:
            return {**base, "reason": "REGISTRY_HISTORY_SOURCE_UNVERIFIED"}
    earlier_max = previous_link["historical_max_issue_number"] if previous_link else None
    if not _valid_retirement_proof(proof, source_sha, contract_sha, retired, earlier_max):
        return {**base, "reason": "REGISTRY_RETIREMENT_EVIDENCE_UNKNOWN_OR_UNRESOLVED"}
    link = {"source_sha": source_sha, "retired_issue_number": retired,
            "evidence_sha256": _proof_digest(proof),
            "historical_max_issue_number": max(retired, proof["historical_max_issue_number"])}
    identity = target._successor_issue_identity(contract)
    planned = {**base, "status": "OWNER_PREPARE_SUCCESSOR", "retired_issue": retired,
               "previous_registry": link, "issue_identity": identity["identity"],
               "issue_title": identity["title"], "issue_body": identity["body"]}
    try:
        existing = target._find_existing_successor(contract, identity, runner)
    except target.ResultTargetError:
        return {**base, "reason": "REGISTRY_SUCCESSOR_DISCOVERY_UNKNOWN_OR_CONFLICT"}
    if new_issue is None:
        if existing is None:
            return planned
        new_issue = {"number": existing, "title": identity["title"], "body": identity["body"],
                     "state": "open", "locked": False, "comments": 0}
    if (not isinstance(new_issue, dict) or new_issue.get("number") != existing or type(new_issue.get("number")) is not int
            or new_issue["number"] < 1 or new_issue["number"] in active
            or new_issue.get("title") != identity["title"] or new_issue.get("body") != identity["body"]
            or new_issue.get("state") != "open" or new_issue.get("locked") is not False
            or type(new_issue.get("comments")) is not int or new_issue["comments"] != 0):
        return {**base, "reason": "REGISTRY_SUCCESSOR_IDENTITY_CONFLICT"}
    # GitHub issues are uniquely numbered. The verified predecessor watermark
    # and current active maximum prove non-reuse without scanning every generation.
    # Lower or equal numbers are never admitted, regardless of lookup visibility.
    if new_issue["number"] <= max(*active, link["historical_max_issue_number"]):
        return {**base, "reason": "REGISTRY_SUCCESSOR_HISTORY_CONFLICT_OR_UNKNOWN"}
    if previous_link is not None:
        # Validate the immediate predecessor Source and transition; the Owner
        # proof attests the historical watermark chain, not a guessed number.
        probe = read_history_target(contract, previous_link["retired_issue_number"],
                                    read_contract_at_sha, max_steps=1)
        if probe["status"] != "HISTORICAL":
            return {**base, "reason": "REGISTRY_SUCCESSOR_HISTORY_CONFLICT_OR_UNKNOWN"}
    next_contract = {**contract, "issue_number": active[1],
                     "successor_issue_numbers": [*active[2:], new_issue["number"]],
                     "previous_registry": link}
    target.validate_registry_link(next_contract, link)
    return {**planned, "status": "OWNER_REVIEW_SOURCE_GENERATION",
            "proposed_result_return": next_contract, "new_active": active_numbers(next_contract)}
