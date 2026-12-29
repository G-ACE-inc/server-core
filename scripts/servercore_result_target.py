#!/usr/bin/env python3
"""Resolve the common Terminal's single registered GitHub result target."""

import argparse
import hashlib
import json
import re
from pathlib import Path
import subprocess
import sys

try:
    from .servercore_result_receipt import ResultReceiptError, registered_publishers
except ImportError:
    from servercore_result_receipt import ResultReceiptError, registered_publishers


CONTRACT = Path(__file__).resolve().parents[1] / "operations" / "github-project-bounded-host.json"
OWNER = "G-ACE-inc/server-core"
GITHUB_COMMENT_LIMIT = 2500
MAX_SUCCESSORS = 8
# Advisory reserve only: never changes the admission or physical limit.
CAPACITY_WARNING_DIVISOR = 10


class ResultTargetError(ValueError):
    pass


def load_target(path=CONTRACT):
    try:
        target = json.loads(Path(path).read_text(encoding="utf-8"))["result_return"]
    except (OSError, ValueError, KeyError, TypeError):
        raise ResultTargetError("RESULT_TARGET_CONTRACT_UNAVAILABLE") from None
    if not isinstance(target, dict):
        raise ResultTargetError("RESULT_TARGET_CONTRACT_INVALID")
    issue = target.get("issue_number")
    ceiling = target.get("dispatch_comment_ceiling")
    if (target.get("kind") != "github_issue_comment" or target.get("repository") != OWNER
            or type(issue) is not int or issue < 1
            or target.get("marker") != "GACE_BOUNDED_HOST_RESULT"
            or type(ceiling) is not int or not 1 <= ceiling < GITHUB_COMMENT_LIMIT):
        raise ResultTargetError("RESULT_TARGET_CONTRACT_INVALID")
    successors = target.get("successor_issue_numbers", [])
    if (not isinstance(successors, list) or len(successors) > MAX_SUCCESSORS
            or any(type(n) is not int or n < 1 for n in successors)
            or len(set([issue, *successors])) != 1 + len(successors)):
        raise ResultTargetError("RESULT_TARGET_CONTRACT_INVALID")
    if "previous_registry" in target:
        validate_registry_link(target, target["previous_registry"])
    return target


def validate_registry_link(target, link):
    active = [target["issue_number"], *target.get("successor_issue_numbers", [])]
    if (not isinstance(link, dict) or set(link) != {"source_sha", "retired_issue_number", "evidence_sha256", "historical_max_issue_number"}
            or not isinstance(link.get("source_sha"), str) or not re.fullmatch(r"[0-9a-f]{40}", link["source_sha"])
            or not isinstance(link.get("evidence_sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", link["evidence_sha256"])
            or type(link.get("retired_issue_number")) is not int or link["retired_issue_number"] < 1
            or link["retired_issue_number"] in active
            or type(link.get("historical_max_issue_number")) is not int
            or link["historical_max_issue_number"] < link["retired_issue_number"]):
        raise ResultTargetError("RESULT_REGISTRY_HISTORY_INVALID")
    return link


def candidate_targets(target):
    return [{**target, "issue_number": n} for n in
            [target["issue_number"], *target.get("successor_issue_numbers", [])]]


def select_available_target(target, runner=subprocess.run, *, excluded=()):
    return _select_available_target_with_count(target, runner, excluded=excluded)[0]


def _select_available_target_with_count(target, runner=subprocess.run, *, excluded=()):
    for candidate in candidate_targets(target):
        if candidate["issue_number"] in excluded:
            continue
        try:
            count = check_capacity(candidate, runner=runner)
            return candidate, count
        except ResultTargetError as exc:
            if str(exc) not in ("RESULT_TARGET_CAPACITY_EXHAUSTED", "RESULT_TARGET_NOT_WRITABLE"):
                raise
    raise ResultTargetError("RESULT_TARGET_POOL_EXHAUSTED")


def api_error_is_throttled(result):
    """Only explicit throttling evidence, never a generic 403 or capacity count."""
    evidence = str(getattr(result, "stderr", "") or "") + "\n" + str(getattr(result, "stdout", "") or "")
    return bool(re.search(r"(?i)(?:\bHTTP[ /]+429\b|rate limit (?:exceeded|reached)|secondary rate limit|"
                          r"retry-after:\s*\d+|x-ratelimit-remaining:\s*0\b)", evidence))


def check_capacity(target, runner=subprocess.run):
    path = f"repos/{target['repository']}/issues/{target['issue_number']}"
    try:
        result = runner(["gh", "api", path], capture_output=True, text=True,
                        timeout=20, check=False)
    except (OSError, subprocess.TimeoutExpired, ValueError, TypeError):
        raise ResultTargetError("RESULT_TARGET_API_UNAVAILABLE") from None
    if result.returncode:
        raise ResultTargetError("RESULT_TARGET_API_THROTTLED" if api_error_is_throttled(result)
                                else "RESULT_TARGET_API_UNAVAILABLE")
    try:
        issue = json.loads(result.stdout)
    except (ValueError, TypeError):
        raise ResultTargetError("RESULT_TARGET_RESPONSE_INVALID") from None
    if (not isinstance(issue, dict) or type(issue.get("comments")) is not int
            or issue["comments"] < 0 or type(issue.get("locked")) is not bool
            or issue.get("state") not in ("open", "closed")):
        raise ResultTargetError("RESULT_TARGET_RESPONSE_INVALID")
    if issue.get("locked") is True or issue.get("state") != "open":
        raise ResultTargetError("RESULT_TARGET_NOT_WRITABLE")
    if issue["comments"] >= target["dispatch_comment_ceiling"]:
        raise ResultTargetError("RESULT_TARGET_CAPACITY_EXHAUSTED")
    return issue["comments"]



def warning_reserve(target):
    return max(1, target["dispatch_comment_ceiling"] // CAPACITY_WARNING_DIVISOR)


def _capacity_observation(candidate, runner):
    try:
        count = check_capacity(candidate, runner=runner)
    except ResultTargetError as exc:
        code = str(exc)
        return {"issue": candidate["issue_number"], "state": code, "available": 0}
    return {"issue": candidate["issue_number"], "state": "WRITABLE",
            "available": candidate["dispatch_comment_ceiling"] - count}


def pool_capacity_report(target, runner=subprocess.run):
    """Read-only management snapshot. Unknown is never treated as empty."""
    observations = [_capacity_observation(c, runner) for c in candidate_targets(target)]
    known = sum(x["available"] for x in observations)
    unknown = any(x["state"] not in ("WRITABLE", "RESULT_TARGET_CAPACITY_EXHAUSTED",
                                    "RESULT_TARGET_NOT_WRITABLE") for x in observations)
    reserve = warning_reserve(target)
    status = ("UNKNOWN" if unknown else "EXHAUSTED" if known == 0 else
              "LOW" if known <= reserve else "SUFFICIENT")
    return {"status": status, "known_dispatch_slots": known, "warning_reserve": reserve,
            "successor_registration_slots": MAX_SUCCESSORS - len(target.get("successor_issue_numbers", [])),
            "observations": observations}


def dispatch_capacity_warning(target, selected, count, runner=subprocess.run):
    """Avoid extra reads while the selected Issue alone has headroom.

    Once it is low, inspect only later registered targets. Advisory observation
    cannot change the already verified admission, selection, or receipt pin.
    """
    reserve = warning_reserve(target)
    remaining = selected["dispatch_comment_ceiling"] - count
    if remaining > reserve:
        return None
    seen_selected = False
    unknown = False
    for candidate in candidate_targets(target):
        if not seen_selected:
            seen_selected = candidate["issue_number"] == selected["issue_number"]
            continue
        observation = _capacity_observation(candidate, runner)
        remaining += observation["available"]
        if remaining > reserve:
            return None
        unknown |= observation["state"] not in ("WRITABLE", "RESULT_TARGET_CAPACITY_EXHAUSTED",
                                               "RESULT_TARGET_NOT_WRITABLE")
    return {"status": "UNKNOWN" if unknown else "LOW", "known_dispatch_slots": remaining,
            "warning_reserve": reserve}


def _successor_issue_identity(target):
    registered = [c["issue_number"] for c in candidate_targets(target)]
    identity = {"repository": target["repository"], "marker": target["marker"],
                "dispatch_comment_ceiling": target["dispatch_comment_ceiling"],
                "registered": registered}
    key = hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    marker = "GACE_TERMINAL_SUCCESSOR_ID=" + key
    title = "[TERMINAL RESULT SINK] Standby result receipt index — successor to #" + str(registered[-1])
    body = (
        marker + "\nControl #10 / adopted ordered rollover contract (PR #381). Metadata-only result receipt index. "
        "No stdout/stderr, credentials, command bodies, new execution authority, or replay. "
        "Maintain historical receipts and preserve per-Issue dispatch and physical limits. "
        "Standby until the approved Source contract and actual running Sink are synchronized."
    )
    return {"registered": registered, "identity": key, "marker": marker, "title": title, "body": body}


def _find_existing_successor(target, identity, runner):
    """Rare management-only read: all issue pages, not search-index absence."""
    try:
        result = runner(["gh", "api", "--paginate", "--slurp",
                         f"repos/{target['repository']}/issues?state=all&per_page=100"],
                        capture_output=True, text=True, timeout=60, check=False)
        if result.returncode:
            raise ResultTargetError("RESULT_SUCCESSOR_DISCOVERY_THROTTLED" if api_error_is_throttled(result)
                                    else "RESULT_SUCCESSOR_DISCOVERY_UNAVAILABLE")
        pages = json.loads(result.stdout)
        if not isinstance(pages, list) or not pages or any(not isinstance(p, list) for p in pages):
            raise ValueError()
    except ResultTargetError:
        raise
    except (OSError, subprocess.TimeoutExpired, ValueError, TypeError):
        raise ResultTargetError("RESULT_SUCCESSOR_DISCOVERY_UNAVAILABLE") from None
    matches = []
    for page in pages:
        for issue in page:
            if not isinstance(issue, dict) or type(issue.get("number")) is not int:
                raise ResultTargetError("RESULT_SUCCESSOR_DISCOVERY_INVALID")
            if "pull_request" in issue:
                continue
            body, title = issue.get("body"), issue.get("title")
            marker_match = isinstance(body, str) and identity["marker"] in body.splitlines()
            title_match = title == identity["title"]
            if marker_match or title_match:
                matches.append(issue)
    if not matches:
        return None
    if len(matches) != 1:
        raise ResultTargetError("RESULT_SUCCESSOR_IDENTITY_CONFLICT")
    issue = matches[0]
    if (issue.get("title") != identity["title"] or issue.get("body") != identity["body"]
            or issue.get("state") != "open" or issue.get("locked") is not False
            or type(issue.get("comments")) is not int or issue["comments"] != 0
            or issue["number"] in identity["registered"]):
        raise ResultTargetError("RESULT_SUCCESSOR_IDENTITY_CONFLICT")
    return issue["number"]


def effective_capacity_report(target, reserved_slots, runner=subprocess.run):
    """Known headroom minus a conservative pending+queued upper bound.

    Reservation exhaustion is distinct from actual GitHub comment exhaustion.
    The caller must derive the bound from authenticated owner observation.
    """
    report = pool_capacity_report(target, runner)
    if reserved_slots is None:
        return {**report, "reservation_status": "UNKNOWN"}
    if type(reserved_slots) is not int or reserved_slots < 0:
        raise ResultTargetError("RESULT_RESERVATION_BOUND_INVALID")
    report["reservation_status"] = "VERIFIED_UPPER_BOUND"
    report["reservation_upper_bound"] = reserved_slots
    report["raw_status"] = report["status"]
    effective = max(0, report["known_dispatch_slots"] - reserved_slots)
    report["effective_known_dispatch_slots"] = effective
    if report["status"] not in ("UNKNOWN", "EXHAUSTED"):
        if effective == 0:
            report["status"] = "RESERVATION_EXHAUSTED"
        elif effective <= report["warning_reserve"] and report["status"] != "LOW":
            report["status"] = "RESERVATION_LOW"
    return report


def plan_successor(target, source_sha256, runner=subprocess.run, *, reserved_slots=None):
    """Prepare an idempotent owner plan; this function cannot POST or mutate Source."""
    report = effective_capacity_report(target, reserved_slots, runner)
    plan = {"capacity": report, "source_contract_sha256": source_sha256,
            "owner_single_writer_required": True, "owner_approval_required": True,
            "owner_reservation_verification_required": True,
            "applied": False, "runtime_cutover_verified": False}
    if report["status"] not in ("LOW", "EXHAUSTED", "RESERVATION_LOW", "RESERVATION_EXHAUSTED"):
        return {**plan, "action": "WAIT_FOR_CAPACITY_EVIDENCE" if report["status"] == "UNKNOWN" else "NONE"}
    if report["successor_registration_slots"] <= 0:
        return {**plan, "action": "REGISTERED_POOL_LIMIT_REQUIRES_OWNER_REVIEW"}
    identity = _successor_issue_identity(target)
    try:
        issue = _find_existing_successor(target, identity, runner)
    except ResultTargetError as exc:
        return {**plan, "action": "OWNER_REVIEW", "reason": str(exc), "identity": identity["identity"]}
    plan.update({"identity": identity["identity"], "issue_title": identity["title"],
                 "issue_body": identity["body"], "registered": identity["registered"]})
    if issue is None:
        return {**plan, "action": "OWNER_CREATE_IF_STILL_ABSENT", "successor_issue": None}
    return {**plan, "action": "OWNER_REUSE_AND_PREPARE_PR", "successor_issue": issue,
            "proposed_successor_issue_numbers": [*target.get("successor_issue_numbers", []), issue],
            "proposed_branch": f"fix/terminal-result-capacity-successor-{issue}",
            "required_paths": ["operations/github-project-bounded-host.json",
                               "tests/servercore_result_target_test.py",
                               "docs/GITHUB_PROJECT_CHAT_HOST_ROUTE.md", "docs/DESIGN_DELTA.md"]}


def plan_monotonic_successor(target, source_sha256, runner=subprocess.run):
    """Prepare one empty standby ahead of need, without retiring any target.

    Unlike effective reservation admission this read-only decision does not
    require global queue census: it can create only an unmerged append plan.
    A partial/unknown API snapshot cannot authorize preparation.
    """
    report = pool_capacity_report(target, runner)
    plan = {"capacity": report, "source_contract_sha256": source_sha256,
            "owner_approval_required": True, "source_prepare_claim_required": True,
            "global_admission_lock_required_for_runtime_cutover": True,
            "applied": False, "runtime_cutover_verified": False}
    if report["status"] == "UNKNOWN":
        return {**plan, "action": "WAIT_FOR_CAPACITY_EVIDENCE"}
    writable = [i for i, row in enumerate(report["observations"]) if row["state"] == "WRITABLE"]
    selected_index = writable[0] if writable else -1
    spare = any(row["state"] == "WRITABLE" and row["available"] > 0
                for row in report["observations"][selected_index+1:])
    if spare and report["status"] == "SUFFICIENT":
        return {**plan, "action": "NONE", "writable_standby_verified": True}
    if report["successor_registration_slots"] <= 0:
        return {**plan, "action": "REGISTERED_POOL_LIMIT_REQUIRES_OWNER_REVIEW"}
    identity = _successor_issue_identity(target)
    try:
        issue = _find_existing_successor(target, identity, runner)
    except ResultTargetError as exc:
        return {**plan, "action": "OWNER_REVIEW", "reason": str(exc), "identity": identity["identity"]}
    plan.update({"identity": identity["identity"], "issue_title": identity["title"],
                 "issue_body": identity["body"], "registered": identity["registered"],
                 "proposed_branch": "fix/terminal-result-capacity-preallocate-" + identity["identity"]})
    if issue is None:
        return {**plan, "action": "OWNER_CREATE_IF_STILL_ABSENT", "successor_issue": None}
    return {**plan, "action": "OWNER_REUSE_AND_PREPARE_PR", "successor_issue": issue,
            "proposed_successor_issue_numbers": [*target.get("successor_issue_numbers", []), issue],
            "required_paths": ["operations/github-project-bounded-host.json",
                               "tests/servercore_result_target_test.py",
                               "docs/GITHUB_PROJECT_CHAT_HOST_ROUTE.md", "docs/DESIGN_DELTA.md"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--candidate-issues", action="store_true")
    modes.add_argument("--pool-health", action="store_true")
    modes.add_argument("--plan-successor", action="store_true")
    args = parser.parse_args(argv)
    try:
        target = load_target()
        if args.repository != target["repository"]:
            raise ResultTargetError("RESULT_TARGET_REPOSITORY_MISMATCH")
        if args.candidate_issues:
            print(" ".join(str(t["issue_number"]) for t in candidate_targets(target)))
            return 0
        if args.pool_health:
            print(json.dumps(pool_capacity_report(target), sort_keys=True))
            return 0
        if args.plan_successor:
            try:
                raw = CONTRACT.read_bytes()
                if json.loads(raw)["result_return"] != target:
                    raise ResultTargetError("RESULT_TARGET_CONTRACT_CHANGED")
            except (OSError, KeyError, TypeError, json.JSONDecodeError):
                raise ResultTargetError("RESULT_TARGET_CONTRACT_UNAVAILABLE") from None
            print(json.dumps(plan_successor(target, hashlib.sha256(raw).hexdigest()), sort_keys=True))
            return 0
        # A new dispatch must have a return-authority contract. Read-only
        # inspection and Owner preparation remain possible even if it is absent.
        try:
            registered_publishers(target)
        except ResultReceiptError as exc:
            raise ResultTargetError(str(exc)) from None
        selected, count = _select_available_target_with_count(target)
        warning = dispatch_capacity_warning(target, selected, count)
        if warning:
            print("RESULT_TARGET_POOL_WARNING=" + json.dumps(warning, sort_keys=True), file=sys.stderr)
            print("::warning title=Terminal result capacity::Prepare an approved successor before exhaustion; see --plan-successor.", file=sys.stderr)
        target = selected
    except ResultTargetError as exc:
        print("RESULT_SINK_CAPACITY=" + str(exc), file=sys.stderr)
        return 48
    print(target["issue_number"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
