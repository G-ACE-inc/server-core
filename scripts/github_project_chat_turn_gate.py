#!/usr/bin/env python3
"""Bounded START/FAILURE/STOP decision gate for workflow checkpoint receipts.

# STOP is fail-closed when continuation or protected handoff evidence is absent.
This checks supplied evidence. It cannot intercept a normal ChatGPT reply.
"""
import argparse
import hashlib
import importlib.util
import json
import re
import sys
from copy import deepcopy
from pathlib import Path

PHASES = {"START", "FAILURE", "STOP"}
STOP_REASONS = {"MASTER_INTERRUPT", "MASTER_ONLY_ACTION", "VERIFIED_COMPLETE", "ALL_ACTIONS_BLOCKED"}

# A locator is only a syntax check: no network readback or provenance claim.
EVIDENCE_LOCATOR = re.compile(
    r"^https://github\.com/[^/\s]+/[^/\s]+/(?:issues/[1-9][0-9]*(?:#issuecomment-[1-9][0-9]*)?|actions/runs/[1-9][0-9]*|commit/[0-9a-f]{40}|pull/[1-9][0-9]*)$"
)


def evidence_locator(value):
    return isinstance(value, str) and bool(EVIDENCE_LOCATOR.fullmatch(value))

ALLOWED_KEYS = {
    "phase", "profile", "manifest_verified", "rule_full_read", "rule_plane_read",
    "rule_plane_profile", "current_verified", "purpose_verified", "cu_verified",
    "purpose_cu_aligned", "mutation_scope", "design_status", "design_adoption",
    "implementation_context", "source_design_aligned", "claimed_adopted_without_merge",
    "source_evidence", "failed_step", "failure_evidence", "next_action",
    "independent_actions", "completed_actions", "blocked_actions", "pending_actions", "next_action_evidence", "stop_reason",
    "stop_evidence", "remaining_actions", "completion_verified",
    "mission_acceptance_verified", "same_cu_actions_reviewed", "next_action_decision",
    "runnable_actions_inventory_verified", "master_action_ready", "master_action_evidence", "scope", "pending_bindings",
}


def _blocked_actions(state):
    """Return evidence-backed blocked actions, or None for an invalid receipt."""
    blocked = state.get("blocked_actions", {})
    if not isinstance(blocked, dict):
        return None
    if not blocked:
        return blocked
    remaining = state.get("remaining_actions", [])
    independent = state.get("independent_actions", [])
    completed = state.get("completed_actions", [])
    if any(not isinstance(items, list) or any(not isinstance(a, str) or not a.strip()
               for a in items) for items in (remaining, independent, completed)):
        return None
    if any(not isinstance(a, str) or not a.strip() or a not in remaining + independent
           or a in completed or not isinstance(reason, str) or not reason.strip()
           for a, reason in blocked.items()):
        return None
    return blocked


def _pending_actions(state, blocked):
    """Read the caller's existing action-to-Pending-ID bindings; never dispatch."""
    pending = state.get("pending_actions", {})
    if not isinstance(pending, dict):
        return None
    bindings = state.get("pending_bindings", {})
    if not isinstance(bindings, dict) or set(bindings) - set(pending):
        return None
    for name, binding in bindings.items():
        if (not isinstance(binding, dict) or type(binding.get("id")) is not type(pending[name])
                or binding["id"] != pending[name]
                or not all(isinstance(binding.get(k), str) and binding[k].strip()
                           for k in ("goal_identity", "action_identity", "method", "condition"))
                or not isinstance(binding.get("resources"), list)
                or not all(isinstance(x, str) and x.strip() for x in binding["resources"])):
            return None
    if not pending:
        return pending
    remaining = state.get("remaining_actions", [])
    independent = state.get("independent_actions", [])
    completed = state.get("completed_actions", [])
    if any(not isinstance(items, list) or any(not isinstance(a, str) or not a.strip()
               for a in items) for items in (remaining, independent, completed)):
        return None
    if any(a not in remaining + independent or a in completed or a in blocked
           or not ((isinstance(identifier, str) and identifier.strip())
                   or (type(identifier) is int and identifier > 0))
           for a, identifier in pending.items()):
        return None
    return pending


def _design_gate():
    module_path = Path(__file__).with_name("work_routine_design_entry_gate.py")
    spec = importlib.util.spec_from_file_location("work_routine_design_entry_gate", module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def evaluate_design_turn(state: dict) -> str:
    module = _design_gate()
    mapped = {
        "manifest_verified": state.get("manifest_verified"),
        "rule_plane_profile": state.get("rule_plane_profile") or state.get("profile"),
        "rule_plane_read": state.get("rule_plane_read", state.get("rule_full_read")),
        "current_verified": state.get("current_verified"),
        "purpose_verified": state.get("purpose_verified"),
        "cu_verified": state.get("cu_verified"),
        "purpose_cu_aligned": state.get("purpose_cu_aligned", True),
        "mutation_scope": state.get("mutation_scope", "routine_fix"),
        "design_status": state.get("design_status", "DESIGN_NOT_APPLICABLE"),
        "design_adoption": state.get("design_adoption", "ADOPTED_MAIN"),
        "implementation_context": state.get("implementation_context", "not_applicable"),
        "source_design_aligned": state.get("source_design_aligned"),
        "claimed_adopted_without_merge": state.get("claimed_adopted_without_merge", False),
    }
    return module.evaluate_turn(mapped)


def _action_inventory(state, blocked, pending):
    """Classify the existing work inventory once for admission and advice.

    Keep original acceptance and independent work in the same ordered view.
    Completed recovery is not Mission acceptance; the explicit STOP evidence
    and acceptance checks still apply. Never alter the caller's backlog.
    """
    phase = state["phase"]
    remaining = state.get("remaining_actions", None if phase == "STOP" else [])
    independent = state.get("independent_actions", None if phase == "FAILURE" else [])
    completed = state.get("completed_actions", [])
    errors = {
        "STOP": ("STOP_REMAINING_ACTIONS_UNVERIFIED",
                 "STOP_INDEPENDENT_ACTIONS_INVALID", "STOP_COMPLETED_ACTIONS_INVALID"),
        "START": ("START_REMAINING_ACTIONS_INVALID",
                  "START_INDEPENDENT_ACTIONS_INVALID", "START_COMPLETED_ACTIONS_INVALID"),
        "FAILURE": ("FAILURE_REMAINING_ACTIONS_INVALID",
                    "FAILURE_ACTIONS_INVALID", "FAILURE_COMPLETED_ACTIONS_INVALID"),
    }
    for items, error in zip((remaining, independent, completed), errors[phase]):
        if not isinstance(items, list) or any(
                not isinstance(a, str) or not a.strip() for a in items):
            return error, []
    # Scoped continuation retains the original operation inventory alongside
    # independent recovery. A verified original effect may now settle there;
    # the FAILURE receipt's separate next_action/recovery checks are unchanged.
    # Historical unscoped callers retain the independent-only contract.
    scope = state.get("scope")
    scoped = (isinstance(scope, dict) and isinstance(scope.get("current"), str)
              and re.fullmatch(r"https://github\.com/[^/\s]+/[^/\s]+/issues/[1-9][0-9]*",
                               scope["current"]) is not None
              and isinstance(scope.get("intent"), str) and bool(scope["intent"].strip()))
    available_completed = independent + remaining if scoped else independent
    if phase == "FAILURE" and any(a not in available_completed for a in completed):
        return "FAILURE_COMPLETED_NOT_IN_AVAILABLE_ACTIONS", []
    actions = list(dict.fromkeys(
        independent + remaining if phase == "FAILURE" else remaining + independent))
    runnable = [a for a in actions if a not in completed
                and a not in blocked and a not in pending]
    return None, runnable


def evaluate(state):
    if not isinstance(state, dict) or set(state) - ALLOWED_KEYS:
        return "GATE_STATE_INVALID"
    phase = state.get("phase")
    if not isinstance(phase, str) or phase not in PHASES:
        return "GATE_PHASE_INVALID"
    blocked = _blocked_actions(state)
    if blocked is None:
        return "GATE_BLOCKED_ACTIONS_INVALID"
    pending = _pending_actions(state, blocked)
    if pending is None:
        return "GATE_PENDING_ACTIONS_INVALID"
    if phase == "START":
        for k in ("manifest_verified", "current_verified",
                  "purpose_verified", "cu_verified"):
            if state.get(k) is not True:
                return "START_" + k.upper() + "_NOT_VERIFIED"
        # Current receipts use rule_plane_read. Retain the old spelling only
        # as a fallback; an explicit current-field denial must never be hidden.
        if state.get("rule_plane_read", state.get("rule_full_read")) is not True:
            return "START_RULE_PLANE_READ_NOT_VERIFIED"
        if state.get("profile") != "GPT_CHAT":
            return "START_PROFILE_MISMATCH"
        if state.get("purpose_cu_aligned") is not True:
            return "START_PURPOSE_CU_ALIGNMENT_NOT_VERIFIED"
        if not isinstance(state.get("source_evidence"), str) or not state["source_evidence"].strip():
            return "START_EVIDENCE_MISSING"
        inventory_error, _ = _action_inventory(state, blocked, pending)
        if inventory_error:
            return inventory_error
        design_out = evaluate_design_turn(state)
        if design_out != "PASS":
            return "START_" + design_out
        return "PASS"
    if phase == "FAILURE":
        inventory_error, _ = _action_inventory(state, blocked, pending)
        if inventory_error:
            return inventory_error
        if not all(isinstance(state.get(k), str) and state[k].strip()
                   for k in ("failed_step", "failure_evidence")):
            return "FAILURE_EVIDENCE_MISSING"
        independent = state["independent_actions"]
        eligible = [a for a in independent if a not in blocked and a not in pending]
        next_action = state.get("next_action")
        if eligible and (not isinstance(next_action, str) or not next_action.strip()):
            return "FAILURE_REPLAN_REQUIRED"
        if next_action and next_action not in eligible:
            return "FAILURE_NEXT_NOT_IN_AVAILABLE_ACTIONS"
        completed = state.get("completed_actions")
        if "completed_actions" not in state:
            return "FAILURE_COMPLETED_ACTIONS_INVALID"
        if eligible and next_action not in completed:
            return "FAILURE_NEXT_ACTION_NOT_COMPLETED"
        if eligible and not evidence_locator(state.get("next_action_evidence")):
            return "FAILURE_NEXT_ACTION_NOT_EXECUTED"
        return "PASS"
    reason = state.get("stop_reason")
    if not isinstance(reason, str) or reason not in STOP_REASONS:
        return "STOP_REASON_UNVERIFIED"
    if not isinstance(state.get("stop_evidence"), str) or not state["stop_evidence"].strip():
        return "STOP_EVIDENCE_MISSING"
    inventory_error, runnable = _action_inventory(state, blocked, pending)
    if inventory_error:
        return inventory_error
    if reason != "MASTER_INTERRUPT" and runnable:
        return "STOP_RUNNABLE_ACTIONS_REMAIN"
    if reason != "MASTER_INTERRUPT" and pending:
        return "STOP_PENDING_RESULTS_REMAIN"
    if reason == "VERIFIED_COMPLETE" and blocked:
        return "STOP_MISSION_ACCEPTANCE_UNVERIFIED"
    if reason != "MASTER_INTERRUPT":
        if state.get("same_cu_actions_reviewed") is not True:
            return "STOP_SAME_CU_ACTIONS_NOT_REVIEWED"
        decisions = {
            "VERIFIED_COMPLETE": "MISSION_ACCEPTED",
            "ALL_ACTIONS_BLOCKED": "NO_RUNNABLE_ACTIONS",
            "MASTER_ONLY_ACTION": "MASTER_ONLY_ACTION_REQUIRED",
        }
        if state.get("next_action_decision") != decisions.get(reason):
            return "STOP_MISSION_DECISION_MISMATCH"
        # A caller cannot turn a small completed subtask into a Mission stop by
        # submitting an empty action list. The complete same-CU inventory must
        # be verified before ALL_ACTIONS_BLOCKED is accepted.
        if reason == "ALL_ACTIONS_BLOCKED":
            if state.get("runnable_actions_inventory_verified") is not True:
                return "STOP_RUNNABLE_ACTIONS_INVENTORY_NOT_VERIFIED"
            if not evidence_locator(state.get("stop_evidence")):
                return "STOP_EVIDENCE_NOT_VERIFIED"
        # Prepare an evidence-backed Master decision, not technical debugging
        # or command selection pushed onto a nontechnical user.
        if reason == "MASTER_ONLY_ACTION":
            if state.get("master_action_ready") is not True:
                return "STOP_MASTER_ACTION_NOT_READY"
            if not evidence_locator(state.get("master_action_evidence")):
                return "STOP_MASTER_ACTION_EVIDENCE_NOT_VERIFIED"
        if reason == "VERIFIED_COMPLETE" and not evidence_locator(state.get("stop_evidence")):
            return "STOP_EVIDENCE_NOT_VERIFIED"
    if reason == "VERIFIED_COMPLETE":
        if state.get("completion_verified") is not True or state.get("mission_acceptance_verified") is not True:
            return "STOP_MISSION_ACCEPTANCE_UNVERIFIED"
    elif state.get("mission_acceptance_verified") is True:
        return "STOP_MISSION_ACCEPTANCE_CONTRADICTORY"
    return "PASS"


def _receipt_decision(state):
    """Classify existing receipt boundaries and the entire eligible inventory.

    No priority/goal selection is performed here. Admission and explicit
    interruption semantics are identical to the existing receipt contract.
    """
    if not isinstance(state, dict):
        return "RECHECK_CURRENT", []
    phase = state.get("phase")
    blocked = _blocked_actions(state)
    if blocked is None:
        return "RECHECK_CURRENT", []
    in_flight = _pending_actions(state, blocked)
    if in_flight is None:
        return "RECHECK_CURRENT", []
    if phase == "FAILURE":
        inventory_error, runnable = _action_inventory(state, blocked, in_flight)
        if inventory_error or set(state) - ALLOWED_KEYS:
            return "INSPECT_FAILURE_EVIDENCE", []
        actions = state["independent_actions"]
        # Recovery advice may precede the recovery receipt, as before.
        recovery = [a for a in runnable if a in actions]
        if recovery:
            return "RUNNABLE_ACTIONS", runnable
        outcome = evaluate(state)
        # A submitted or blocked recovery is not a completed recovery receipt.
        # Its Pending ID remains actionable, and a scoped blocker must not
        # prevent other already-admitted independent work.
        scoped_recovery_unsettled = (
            outcome == "FAILURE_NEXT_NOT_IN_AVAILABLE_ACTIONS"
            and isinstance(state.get("next_action"), str)
            and (state["next_action"] in in_flight
                 or state["next_action"] in blocked)
        )
        if outcome == "PASS" or scoped_recovery_unsettled:
            if runnable:
                return "RUNNABLE_ACTIONS", runnable
            if in_flight:
                return "RECOVER_PENDING_RESULTS", []
            if blocked:
                return "RECHECK_STOP_EVIDENCE", []
            if actions or state.get("remaining_actions"):
                return "CONTINUE_OWNED_CU", []
        return "INSPECT_FAILURE_EVIDENCE", []
    if phase == "STOP":
        outcome = evaluate(state)
        if state.get("stop_reason") == "MASTER_INTERRUPT" and outcome == "PASS":
            return "AWAIT_MASTER", []
        inventory_error, runnable = _action_inventory(state, blocked, in_flight)
        if inventory_error or outcome in ("GATE_STATE_INVALID", "STOP_REASON_UNVERIFIED"):
            return "RECHECK_STOP_EVIDENCE", []
        if runnable:
            return "RUNNABLE_ACTIONS", runnable
        if in_flight:
            return "RECOVER_PENDING_RESULTS", []
        if outcome == "PASS":
            if state.get("stop_reason") == "VERIFIED_COMPLETE":
                return "MISSION_ACCEPTED", []
            if state.get("stop_reason") == "MASTER_ONLY_ACTION":
                return "AWAIT_MASTER_DECISION", []
            if state.get("stop_reason") == "ALL_ACTIONS_BLOCKED":
                return "REPORT_BLOCKER_WITH_EVIDENCE", []
        return "RECHECK_STOP_EVIDENCE", []
    if phase == "START":
        if evaluate(state) != "PASS":
            return "RECHECK_CURRENT_AND_DESIGN", []
        _, runnable = _action_inventory(state, blocked, in_flight)
        if runnable:
            return "RUNNABLE_ACTIONS", runnable
        if in_flight:
            return "RECOVER_PENDING_RESULTS", []
        if blocked:
            return "RECHECK_STOP_EVIDENCE", []
        return "CONTINUE_OWNED_CU", []
    return "RECHECK_CURRENT", []


def next_agent_action(state):
    """Legacy compatibility only; not the scoped operational selection path."""
    status, candidates = _receipt_decision(state)
    return candidates[0] if candidates else status


def goal_progress(previous, current, pending, live):
    """Classify semantic outcomes, not changes to logs, IDs or wording.

    Structured positive observations carry a stable semantic fingerprint
    and caller-read evidence/revision. These are advisory inputs, not proof
    of acceptance. Older string observations remain diagnostic only.
    """
    old = previous or {}
    before = set(old.get("verified", []))
    after = set(current["verified"])
    if previous is not None and before - after:
        return "REGRESSION"
    changed = []
    for name, item in current["outcomes"].items():
        if not isinstance(item, dict):
            continue
        prior = old.get("outcomes", {}).get(name)
        identity = (item.get("kind"), item.get("fingerprint"))
        if isinstance(prior, dict) and identity == (prior.get("kind"), prior.get("fingerprint")):
            continue
        changed.append(item["kind"])
    if "REGRESSION" in changed:
        return "REGRESSION"
    if previous is not None and after - before:
        return "ACCEPTANCE_ACHIEVED"
    for kind in ("BLOCKER_RESOLVED", "EVIDENCE_VERIFIED", "FAILURE"):
        if kind in changed:
            return kind
    if any(type(live.get(action)) is type(identifier)
           and live.get(action) == identifier for action, identifier in pending.items()):
        return "VERIFIED_WAIT"
    if "NO_PROGRESS" in changed:
        return "NO_PROGRESS"
    return "NO_PROGRESS" if previous is not None else "UNKNOWN"


def receipt_only_action(state):
    """Legacy callers retain receipt status, not raw backlog dispatch."""
    status, candidates = _receipt_decision(state)
    if candidates or status in ("CONTINUE_OWNED_CU", "MISSION_ACCEPTED"):
        return "REPLAN_GOAL_ACTIONS"
    return status


def _goal_identity(goal):
    scope = goal["scope"]
    parts = [goal["objective"], list(goal["requirements"]), [scope["current"], scope["intent"]]]
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode("utf-8")).hexdigest()


def _condition(item):
    """Stable changed-condition identity, not a new attempt ID."""
    context = item.get("retry_context")
    if context is None:
        return "unchanged"
    if (not isinstance(context, dict) or not all(
            isinstance(context.get(k), str) and context[k].strip()
            for k in ("fingerprint", "evidence", "revision"))):
        raise ValueError("GOAL_RETRY_CONTEXT_INVALID")
    return context["fingerprint"]


# Compare only caller-verified, explicitly substitutable methods. These are
# development choices, not new admission rules or proof of asset suitability.
_METHOD_ROUTES = ("REUSE", "CONFIGURE", "PUBLIC_ASSET", "TOOL", "IMPLEMENT")


def _method_choice(item):
    choice = item.get("method_choice")
    if choice is None:
        return None
    if (not isinstance(choice, dict) or choice.get("route") not in _METHOD_ROUTES
            or not all(isinstance(choice.get(k), str) and choice[k].strip()
                       for k in ("unit", "basis", "evidence", "revision"))
            or not item["requirements"]):
        raise ValueError("GOAL_METHOD_CHOICE_INVALID")
    return choice


def _method_group(item):
    choice = _method_choice(item)
    if choice is None:
        return None
    return (choice["unit"], tuple(sorted(set(item["requirements"]))),
            item.get("owner_current"), item.get("intent"), item.get("effect"))


def _method_key(item):
    group = _method_group(item)
    if group is None:
        return None
    choice = item["method_choice"]
    # JSON-compatible key persists in the existing failed-method snapshot.
    return [group[0], list(group[1]), *group[2:], choice["route"], choice["basis"]]


def pending_binding(goal, action, identifier):
    """Capture alongside pending_actions at dispatch; never rebuild at resume."""
    item = goal["actions"][action]
    return {"id": identifier, "goal_identity": _goal_identity(goal),
            "action_identity": hashlib.sha256(json.dumps(
                item, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest(),
            "method": item.get("method", action), "condition": _condition(item),
            "resources": list(item["resources"])}


def _mapping_path(value, *, directory=False):
    """Caller-projected repository-relative path; a trailing slash is a directory."""
    if not isinstance(value, str) or not value or "\\" in value:
        return False
    path = value[:-1] if directory and value.endswith("/") else value
    return all(part not in ("", ".", "..") for part in path.split("/"))


def _evidence_review(item, changes):
    """Use actual caller-read diff mappings; never infer proof from a locator.

    No comparison supplied for this evidence revision retains the existing
    caller-verification contract. A supplied comparison is not silently ignored.
    Dependency paths come from the existing design/Tree/tests, not a new registry.
    """
    revision = item["revision"]
    expected = item.get("target_revision", revision)
    result = {"evidence_revision": revision, "target_revision": expected}
    # Both conditions are independently established by the native evaluator.
    # A source-identical run is not applicable when its inputs/settings changed.
    if "evidence_condition" in item or "target_condition" in item:
        before, after = item.get("evidence_condition"), item.get("target_condition")
        if not all(isinstance(v, str) and v.strip() for v in (before, after)):
            return {**result, "reason": "EVIDENCE_CONDITION_UNVERIFIED"}
        if before != after:
            return {**result, "reason": "EVIDENCE_CONDITION_CHANGED"}
    if not isinstance(expected, str) or not expected.strip():
        return {**result, "reason": "REVISION_TARGET_UNVERIFIED"}
    if revision not in changes:
        if expected != revision:
            return {**result, "reason": "REVISION_COMPARISON_UNVERIFIED"}
        return None
    change = changes[revision]
    target = change.get("target_revision") if isinstance(change, dict) else None
    paths = change.get("paths") if isinstance(change, dict) else None
    result = {"evidence_revision": revision, "target_revision": target}
    if "target_revision" in item and target != expected:
        return {**result, "target_revision": expected, "compared_revision": target,
                "reason": "REVISION_TARGET_MISMATCH"}
    if (not isinstance(target, str) or not target.strip()
            or not isinstance(change.get("evidence"), str) or not change["evidence"].strip()
            or not isinstance(paths, list) or not all(_mapping_path(p) for p in paths)
            or (target == revision and paths)):
        return {**result, "reason": "REVISION_COMPARISON_UNVERIFIED"}
    if not paths:
        return None
    dependencies = item.get("dependency_paths")
    if (not isinstance(dependencies, list) or not dependencies
            or not all(_mapping_path(p, directory=True) for p in dependencies)):
        return {**result, "reason": "DEPENDENCY_MAPPING_MISSING"}
    affected = list(dict.fromkeys(
        path for path in paths if any(
            path == dep or (dep.endswith("/") and path.startswith(dep))
            for dep in dependencies)))
    if affected:
        return {**result, "reason": "AFFECTED_DEPENDENCY", "paths": affected}
    return None


def plan_goal_actions(state, goal, *, live=None):
    """Advisory goal projection for CHAT, not an execution or admission gate.

    Current supplies the full requirement map (ordered by Master priority) and
    operation mappings. Existing turn state owns pending/completed/blocked
    identities. CHAT independently verifies evidence and resource declarations;
    this function does not mark acceptance or send any commands.
    """
    if not isinstance(goal, dict) or not isinstance(goal.get("objective"), str) or not goal["objective"].strip():
        raise ValueError("GOAL_OBJECTIVE_MISSING")
    requirements = goal.get("requirements")
    mapping = goal.get("actions")
    if not isinstance(requirements, dict) or not requirements or not isinstance(mapping, dict):
        raise ValueError("GOAL_PROJECTION_INCOMPLETE")
    if any(not isinstance(key, str) or not key.strip() or not isinstance(value, dict)
           for key, value in requirements.items()):
        raise ValueError("GOAL_REQUIREMENTS_INVALID")
    changes = goal.get("revision_changes", {})
    if not isinstance(changes, dict):
        raise ValueError("GOAL_REVISION_CHANGES_INVALID")
    verified, evidence_review = [], {}
    for key, item in requirements.items():
        if (item.get("status") == "VERIFIED"
                and isinstance(item.get("evidence"), str) and item["evidence"].strip()
                and isinstance(item.get("revision"), str) and item["revision"].strip()):
            review = _evidence_review(item, changes)
            if review is None:
                verified.append(key)
            else:
                evidence_review[key] = review
    missing = [key for key in requirements if key not in verified]
    if (not isinstance(state, dict) or not isinstance(state.get("phase"), str)
            or state["phase"] not in PHASES):
        raise ValueError("GOAL_TURN_INVALID")
    blocked = _blocked_actions(state)
    pending = _pending_actions(state, blocked) if blocked is not None else None
    if pending is None:
        raise ValueError("GOAL_TURN_INVALID")
    error, runnable = _action_inventory(state, blocked, pending)
    if error:
        raise ValueError(error)
    inventory = list(dict.fromkeys(state.get("remaining_actions", []) +
                                   state.get("independent_actions", [])))
    completed = set(state.get("completed_actions", []))
    if set(mapping) - set(inventory):
        raise ValueError("GOAL_ACTION_OUTSIDE_INVENTORY")
    def strings(value):
        return isinstance(value, list) and all(isinstance(x, str) and x.strip() for x in value)
    for name, item in mapping.items():
        if (not isinstance(item, dict)
                or not all(strings(item.get(k)) for k in ("requirements", "depends_on", "resources"))
                or set(item["requirements"]) - set(requirements)
                or not isinstance(item.get("method", name), str)
                or not item.get("method", name).strip()):
            raise ValueError("GOAL_ACTION_MAPPING_INVALID")
        _condition(item)
        _method_choice(item)
    scope = goal.get("scope")
    current_pattern = r"https://github\.com/[^/\s]+/[^/\s]+/issues/[1-9][0-9]*"
    def current_ref(value):
        return isinstance(value, str) and bool(re.fullmatch(current_pattern, value))
    if (not isinstance(scope, dict) or not current_ref(scope.get("current"))
            or not isinstance(scope.get("intent"), str) or not scope["intent"].strip()):
        raise ValueError("GOAL_SCOPE_INVALID")
    # The existing inventory must be rebuilt for this intent, not just have
    # its old plan projected under a new goal. Legacy states are receipt-only.
    state_scope_changed = state.get("scope") != scope
    excluded = set()
    for name, item in mapping.items():
        if (not current_ref(item.get("owner_current"))
                or item.get("effect") not in ("observe", "mutate")
                or item.get("intent") != scope["intent"]
                or (item["effect"] == "mutate" and item["owner_current"] != scope["current"])):
            excluded.add(name)
    outcomes = goal.get("outcomes", {})
    previous = goal.get("previous")
    kinds = {"BLOCKER_RESOLVED", "EVIDENCE_VERIFIED", "FAILURE", "REGRESSION",
             "NO_PROGRESS", "UNKNOWN"}
    def valid_observation(item):
        if isinstance(item, str):
            return bool(item.strip())  # historical diagnostic text only
        if (not isinstance(item, dict) or not isinstance(item.get("kind"), str)
                or item["kind"] not in kinds
                or not isinstance(item.get("fingerprint"), str) or not item["fingerprint"].strip()
                or not isinstance(item.get("method"), str) or not item["method"].strip()
                or not isinstance(item.get("condition", "unchanged"), str)
                or not item.get("condition", "unchanged").strip()):
            return False
        return (item["kind"] not in ("BLOCKER_RESOLVED", "EVIDENCE_VERIFIED")
                or all(isinstance(item.get(k), str) and item[k].strip()
                       for k in ("evidence", "revision")))
    if (not isinstance(outcomes, dict) or not all(valid_observation(x) for x in outcomes.values())
            or (previous is not None and (not isinstance(previous, dict)
                or not strings(previous.get("verified"))
                or not isinstance(previous.get("outcomes"), dict)
                or not all(valid_observation(x) for x in previous["outcomes"].values())))):
        raise ValueError("GOAL_OBSERVATION_INVALID")
    if set(outcomes) - (set(inventory) | set(requirements) | completed):
        raise ValueError("GOAL_OBSERVATION_OUTSIDE_INVENTORY")
    identity = _goal_identity(goal)
    identity_changed = (previous is not None and previous.get("goal_identity") not in (None, identity))
    # Preserve observed stalled methods across partial projections. An omitted
    # observation or an UNKNOWN/string replacement cannot erase a known failure.
    # Never carry the old goal's operations into a corrected scope.
    prior_outcomes = (previous["outcomes"] if previous is not None
                      and previous.get("goal_identity") == identity
                      and not state_scope_changed else {})
    # A mismatched goal/inventory must be reprojected, not promoted to
    # the next snapshot with old outcomes labeled as current.
    outcomes = {} if identity_changed or state_scope_changed else deepcopy(outcomes)
    for name, old in prior_outcomes.items():
        if name not in inventory and name not in requirements and name not in completed:
            continue
        fresh = outcomes.get(name)
        if (name not in outcomes or
                (isinstance(old, dict) and old["kind"] in ("FAILURE", "REGRESSION", "NO_PROGRESS")
                 and (not isinstance(fresh, dict) or fresh["kind"] == "UNKNOWN"))):
            outcomes[name] = deepcopy(old)
    # Preserve all observed failed method/condition pairs in the existing
    # snapshot. Changing A to B must not erase A. The caller independently
    # verifies retry_context evidence before using a changed condition.
    failed_kinds = {"FAILURE", "REGRESSION", "NO_PROGRESS"}
    prior_failures = previous.get("failed_methods", {}) if previous is not None else {}
    if (not isinstance(prior_failures, dict) or any(
            not isinstance(name, str) or not isinstance(items, list)
            or any(not isinstance(item, dict) or not valid_observation(item)
                   or item["kind"] not in failed_kinds for item in items)
            for name, items in prior_failures.items())):
        raise ValueError("GOAL_FAILED_METHODS_INVALID")
    same_goal = (previous is not None and previous.get("goal_identity") == identity
                 and not state_scope_changed)
    failed = deepcopy(prior_failures) if same_goal else {}
    for source in (prior_outcomes, outcomes):
        for name, item in source.items():
            if not isinstance(item, dict) or item["kind"] not in failed_kinds:
                continue
            pair = (item["method"], item.get("condition", "unchanged"))
            records = failed.setdefault(name, [])
            # Only a genuinely fresh observation may acquire the current
            # strategy key. A retained failure (including UNKNOWN replacement)
            # is historical, and must not be relabelled as a different basis.
            mapped = mapping.get(name)
            key = None
            if (source is outcomes and goal.get("outcomes", {}).get(name) == item
                    and prior_outcomes.get(name) != item
                    and mapped is not None and pair ==
                    (mapped.get("method", name), _condition(mapped))):
                key = _method_key(mapped)
            # Distinct verified strategies can share a local operation name
            # and method/condition. Keep their keys separately. Historical
            # keyless observations already represented by a record need no
            # duplicate; legacy records without a key remain conservative.
            matching = [old for old in records
                        if (old["method"], old.get("condition", "unchanged")) == pair]
            if not any(key is None or old.get("method_key") == key for old in matching):
                record = deepcopy(item)
                if key is not None:
                    record["method_key"] = key
                records.append(record)
    # A local retry fingerprint or renamed action is not a different
    # development approach. A caller-verified changed strategy key is:
    # do not let the historical local pair override that comparison.
    failed_keys = [old["method_key"] for records in failed.values() for old in records
                   if "method_key" in old]
    stalled = set()
    for name, item in mapping.items():
        key = _method_key(item)
        if (key is not None and key in failed_keys) or any(
                (key is None or "method_key" not in old)
                and (old["method"], old.get("condition", "unchanged")) ==
                (item.get("method", name), _condition(item))
                for old in failed.get(name, [])):
            stalled.add(name)
    # A completed operation is historical fact, not necessarily a reusable
    # effect now. Do not ignore contrary outcomes or changed conditions.
    stale_completed = set()
    for name in completed:
        observed = outcomes.get(name)
        item = mapping.get(name)
        if isinstance(observed, dict) and observed["kind"] in failed_kinds:
            stale_completed.add(name)
        if item is not None:
            if (item.get("retry_context") is not None or isinstance(observed, dict)) and (
                    not isinstance(observed, dict)
                    or observed["kind"] not in ("EVIDENCE_VERIFIED", "BLOCKER_RESOLVED")
                    or observed.get("method") != item.get("method", name)
                    or observed.get("condition", "unchanged") != _condition(item)):
                stale_completed.add(name)
            if item["effect"] == "observe" and set(item["requirements"]) & evidence_review.keys():
                stale_completed.add(name)
    # Only an explicitly mapped observation can re-enter the same inventory.
    # A stale mutating effect needs scoped repair mapping, not automatic replay.
    # Keep caller state immutable and return active completion removals.
    reopened = []
    if not identity_changed and not state_scope_changed and state.get("stop_reason") != "MASTER_INTERRUPT":
        reopened = [name for name in inventory if name in stale_completed and name in mapping
                    and name not in excluded and name not in stalled
                    and mapping[name]["effect"] == "observe"]
    if reopened:
        candidate_state = deepcopy(state)
        candidate_state["completed_actions"] = [name for name in state["completed_actions"]
                                                 if name not in reopened]
        status, _ = _receipt_decision(candidate_state)
        if status in ("RUNNABLE_ACTIONS", "RECOVER_PENDING_RESULTS", "CONTINUE_OWNED_CU"):
            state = candidate_state
            completed -= set(reopened)
            _, runnable = _action_inventory(state, blocked, pending)
        else:
            reopened = []
    # Method selection and final dependency admission must use the same
    # applicable completion set. An explicitly excluded or blocked mapped
    # prerequisite cannot make a preferred alternative appear ready.
    dependency_completed = completed - stale_completed - excluded - set(blocked)
    # Only explicitly equivalent endpoints with identical requirement coverage,
    # scope and effect are alternative routes. An operation required by
    # another action is NOT a dispensable alternative. Select a viable ready
    # route before expanding prerequisites of a redundant implementation.
    occupied = set()
    unknown_pending = False
    for name in pending:
        binding = state.get("pending_bindings", {}).get(name)
        resources = (binding["resources"] if binding is not None
                     else mapping.get(name, {}).get("resources", []))
        if not resources:
            unknown_pending = True
        occupied.update(resources)
    def resource_admitted(name, occupied, selected):
        resources = set(mapping[name]["resources"])
        # Preserve dispatch-time resource declarations and the existing
        # conservative behavior for unknown pending or unscoped work.
        if unknown_pending and mapping[name]["effect"] != "observe":
            return False
        if not resources:
            return not pending and not selected
        return occupied.isdisjoint(resources)

    groups = {}
    for name, item in mapping.items():
        group = _method_group(item)
        if group is not None and name not in excluded and set(item["requirements"]) & set(missing):
            groups.setdefault(group, []).append(name)
    referenced = {dep for item in mapping.values() for dep in item["depends_on"]}
    deferred, shared_preparation = set(), set()
    ready_routes = {}
    method_dependency_issues = {}
    method_replan_needed = False

    def unresolved_route_dependencies(name):
        # A runnable endpoint is not a viable route if any unresolved
        # prerequisite is unavailable. Inspect the full mapped dependency
        # path, not only the endpoint or its direct prerequisites.
        closure, visiting = set(), set()
        stack = [(name, False)]
        while stack:
            dep, leaving = stack.pop()
            if leaving:
                visiting.remove(dep)
                closure.add(dep)
                continue
            if dep in dependency_completed or dep in closure:
                continue
            if dep in visiting:
                return None, "DEPENDENCY_CYCLE"
            if dep in completed and dep in stale_completed:
                return None, "STALE_COMPLETED_DEPENDENCY:" + dep
            if dep in excluded:
                return None, "OUT_OF_SCOPE_DEPENDENCY:" + dep
            if dep in blocked:
                return None, "BLOCKED_DEPENDENCY:" + dep
            if dep in stalled:
                return None, "STALLED_DEPENDENCY:" + dep
            if dep not in mapping or (dep not in runnable and dep not in pending):
                return None, "UNMAPPED_DEPENDENCY:" + dep
            visiting.add(dep)
            stack.append((dep, True))
            stack.extend((child, False) for child in mapping[dep]["depends_on"])
        return closure - {name}, None
    if not identity_changed and not state_scope_changed:
        for names in groups.values():
            if len(names) < 2 or referenced.intersection(names):
                continue
            active = [name for name in names if name in pending
                      and state.get("pending_bindings", {}).get(name) ==
                      pending_binding(goal, name, pending[name])]
            if active:
                deferred.update(set(names) - set(active))
                continue
            viable = [name for name in names if name in runnable and name not in stalled
                      and name not in completed
                      and set(mapping[name]["depends_on"]) <= dependency_completed]
            if viable:
                # Do not suppress a free equivalent route merely because
                # a more preferred route's resource is already occupied.
                available = [name for name in viable if resource_admitted(name, occupied, [])]
                ranked = sorted(viable, key=lambda name: (
                    _METHOD_ROUTES.index(mapping[name]["method_choice"]["route"]),
                    inventory.index(name)))
                winner = next((name for name in ranked if name in available), ranked[0])
                # Keep dependency-ready alternatives until the actual batch
                # has allocated higher-priority operations' resources.
                ready_routes[winner] = ranked
                deferred.update(set(names) - {winner})
            else:
                # No equivalent endpoint is ready. Do not fan out competing
                # private setup paths merely because their resources differ.
                possible, unavailable = {}, {}
                for name in names:
                    if name not in runnable or name in stalled or name in completed:
                        continue
                    closure, issue = unresolved_route_dependencies(name)
                    if issue is None:
                        possible[name] = closure
                    else:
                        unavailable[name] = [issue]
                if len(possible) == 1:
                    deferred.update(set(names) - set(possible))
                else:
                    deferred.update(names)
                    method_replan_needed = True
                    if possible:
                        shared_preparation.update(set.intersection(*possible.values()))
                    else:
                        method_dependency_issues.update(unavailable)
    # Backward closure from unmet acceptance, including reusable prerequisites.
    # Do not silently remove unmapped requirements or necessary actions.
    targets = {name for name, item in mapping.items()
               if set(item["requirements"]) & set(missing) and name not in completed
               and name not in excluded and name not in deferred}
    targets.update(shared_preparation - dependency_completed - excluded)
    relevant = set(targets)
    frontier = list(targets)
    while frontier:
        name = frontier.pop()
        for dep in mapping.get(name, {}).get("depends_on", []):
            if dep not in relevant and dep not in dependency_completed:
                relevant.add(dep)
                frontier.append(dep)
    # Identify impossible prerequisites without letting an unrelated cycle
    # suppress independent work. Completed names from stale scope are not proof.
    dependency_issues = dict(method_dependency_issues)
    for name in inventory:
        if name not in relevant or name not in mapping:
            continue
        deps = mapping[name]["depends_on"]
        issues = []
        for dep in deps:
            # A caller-verified completed prerequisite in the same scope can
            # be omitted from an incremental mapping. Explicit exclusions
            # still win, and changed scope suppresses all ready advice below.
            if dep in completed and dep in stale_completed:
                issues.append("STALE_COMPLETED_DEPENDENCY:" + dep)
            elif dep not in mapping and dep not in dependency_completed:
                issues.append("UNMAPPED_DEPENDENCY:" + dep)
            elif dep in excluded:
                issues.append("OUT_OF_SCOPE_DEPENDENCY:" + dep)
            elif dep in blocked:
                issues.append("BLOCKED_DEPENDENCY:" + dep)
        visited, todo = set(), list(deps)
        while todo:
            dep = todo.pop()
            if dep == name:
                issues.append("DEPENDENCY_CYCLE")
                break
            if dep not in visited and dep not in dependency_completed:
                visited.add(dep)
                todo.extend(mapping.get(dep, {}).get("depends_on", []))
        if issues:
            dependency_issues[name] = issues
    def ready(name):
        return (name in relevant and name in mapping and name not in excluded
                and name not in stalled and name not in dependency_issues
                and set(mapping[name]["depends_on"]) <= dependency_completed)
    # Existing receipt boundary remains unchanged. The goal advice cannot
    # override explicit interruption or a required receipt/admission review.
    receipt_status, candidates = _receipt_decision(state)
    # §6 limits a missing or drifting design baseline to the affected
    # mutation. Only scoped advisory observations may use the independently
    # revalidated read-only entry; the original START admission stays denied.
    # Never waive an invalid entry, false adoption, scope or identity mismatch.
    design_limited = (
        state["phase"] == "START"
        and receipt_status == "RECHECK_CURRENT_AND_DESIGN"
        and not identity_changed and not state_scope_changed
        and state.get("mutation_scope") in ("design_changing", "routine_fix")
        and evaluate(state) in (
            "START_DESIGN_NOT_FOUND_BLOCK", "START_DESIGN_NOT_VERIFIED_BLOCK",
            "START_DESIGN_DRIFT_BLOCK", "START_DESIGN_STATUS_BLOCK",
            "START_DESIGN_NOT_ADOPTED_BLOCK", "START_SOURCE_DESIGN_MISMATCH",
            "START_DESIGN_BASELINE_UNKNOWN_FOR_FIX")
        and evaluate({**state, "mutation_scope": "read_only"}) == "PASS")
    if design_limited:
        candidates = [name for name in runnable if name in mapping
                      and mapping[name]["effect"] == "observe"]
    eligible = [name for name in candidates if ready(name)]
    # Prefer work that unblocks another needed operation; then reusable
    # assets; then Master requirement ordering. No numeric quality score.
    def priority(name):
        downstream = [x for x in relevant if name in mapping.get(x, {}).get("depends_on", [])]
        linked = set(mapping[name]["requirements"])
        seen = {name}
        frontier = list(downstream)
        while frontier:
            x = frontier.pop()
            if x in seen:
                continue
            seen.add(x)
            linked.update(mapping.get(x, {}).get("requirements", []))
            frontier.extend(y for y in relevant if x in mapping.get(y, {}).get("depends_on", []))
        return (not bool(downstream), mapping[name].get("reuse") is not True,
                next((i for i, k in enumerate(missing) if k in linked), len(missing)),
                inventory.index(name))
    selected = []
    for representative in sorted(eligible, key=priority):
        name = next((route for route in ready_routes.get(representative, [representative])
                     if route in candidates and resource_admitted(route, occupied, selected)), None)
        if name is None:
            continue
        if name != representative:
            deferred.add(representative)
            deferred.discard(name)
        resources = set(mapping[name]["resources"])
        selected.append(name)
        if not resources:
            break
        occupied.update(resources)
        if len(selected) >= 5:
            break
    # Freeze nested structured observations: a caller may update its current
    # observation in place after planning. The previous snapshot must not move.
    snapshot = {"goal_identity": identity,
                "verified": [] if identity_changed or state_scope_changed else list(verified),
                "outcomes": deepcopy(outcomes), "failed_methods": deepcopy(failed)}
    progress = ("UNKNOWN" if identity_changed or state_scope_changed else
                goal_progress(previous, snapshot, pending, live or {}))
    if identity_changed or state_scope_changed:
        selected = []
    uncovered = [key for key in missing if not any(
        key in item["requirements"] and name not in completed and name not in excluded
        for name, item in mapping.items())]
    # One operational choice for CLI and continuation. Receipt-only status
    # never falls back to a raw inventory operation or certifies acceptance.
    legacy_status = receipt_status if design_limited or not candidates else None
    if legacy_status == "AWAIT_MASTER":
        advice = legacy_status
    elif identity_changed or state_scope_changed:
        advice = "REPLAN_GOAL_ACTIONS"
    elif selected:
        advice = selected[0]
    elif design_limited and pending:
        # Design denial applies to new mutation, not observation of a
        # previously dispatched result. Keep the original ID for readback.
        advice = "RECOVER_PENDING_RESULTS"
    elif legacy_status == "REPORT_BLOCKER_WITH_EVIDENCE" and uncovered:
        # A valid legacy STOP receipt covers only its supplied inventory.
        # An uncovered acceptance obligation is not evidence of a blocker.
        # Reproject the missing work before advising an all-blocked report.
        advice = "REPLAN_GOAL_ACTIONS"
    elif legacy_status in ("RECHECK_CURRENT", "RECHECK_CURRENT_AND_DESIGN",
                           "INSPECT_FAILURE_EVIDENCE", "RECHECK_STOP_EVIDENCE",
                           "AWAIT_MASTER_DECISION", "REPORT_BLOCKER_WITH_EVIDENCE"):
        advice = legacy_status
    elif pending:
        advice = "RECOVER_PENDING_RESULTS"
    elif missing:
        advice = "REPLAN_GOAL_ACTIONS"
    else:
        advice = "VERIFY_CU_ACCEPTANCE"
    return {"goal_identity": identity, "missing_requirements": missing,
            "caller_verified_requirements": verified, "unmapped_requirements": uncovered,
            "evidence_review_required": evidence_review,
            "reopen_completed_actions": reopened,
            "stale_completed_actions": sorted(stale_completed),
            "unmapped_actions": [x for x in runnable if x not in mapping],
            "ready_actions": selected,
            # Capture metadata at selection; attach the actual returned ID at
            # dispatch. No additional planner/Host call or retrospective bind.
            "dispatch_bindings": {name: {k: v for k, v in pending_binding(goal, name, None).items()
                                         if k != "id"} for name in selected},
            "pending_actions": dict(pending),
            "blocked_actions": dict(blocked), "progress": progress,
            "snapshot": snapshot, "receipt_status": receipt_status,
            "legacy_next_action": legacy_status,
            "next_action": advice,
            "replan_needed": bool(design_limited or identity_changed or state_scope_changed or uncovered or (excluded & relevant)
                                  or dependency_issues or stalled or method_replan_needed
                                  or (missing and not selected and not pending)
                                  or (missing and progress in ("NO_PROGRESS", "FAILURE", "REGRESSION"))),
            "goal_identity_changed": identity_changed,
            "scope_reprojection_required": state_scope_changed,
            "out_of_scope_actions": [name for name in inventory if name in excluded],
            "stalled_actions": [name for name in inventory if name in stalled],
            "deferred_method_alternatives": [name for name in inventory if name in deferred],
            "dependency_issues": dependency_issues,
            "unknown_pending_resources": unknown_pending,
            "completion_claim": "REQUIRES_ACTUAL_ACCEPTANCE_AUDIT"}


def _native_turn(argv, *, owner_context=None, owner_expected_head=None, progress_sink=None):
    # Reuse the existing native caller. It owns admission, identity, revision,
    # actual execution and the next work packet; this gate is not a controller.
    # Resolve the exact candidate sibling, not the adopted legacy package
    # that may intentionally precede it on PYTHONPATH.
    source = Path(__file__).resolve().with_name("chat_cu_continuation.py")
    spec = importlib.util.spec_from_file_location("cu445_work_routine_native_caller", source)
    if spec is None or spec.loader is None:
        raise RuntimeError("Native caller source unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    native_main = module.main
    kwargs = {"progress_sink": progress_sink} if progress_sink is not None else {}
    if owner_context is not None:
        return native_main(argv, owner_context=owner_context, owner_expected_head=owner_expected_head, **kwargs)
    return native_main(argv, **kwargs)


def main(argv=None, *, owner_context=None, owner_expected_head=None, progress_sink=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--state")
    ap.add_argument("--goal-plan", type=Path, help="Legacy operational advice; receipt-only without it")
    ap.add_argument("--cu445-native-context", type=Path)
    ap.add_argument("--cu445-native-envelope", type=Path)
    ap.add_argument("--cu445-native-operation", choices=("status", "resume-existing"))
    args = ap.parse_args(argv)
    native = (args.cu445_native_context, args.cu445_native_envelope, args.cu445_native_operation)
    if (owner_context is None) != (owner_expected_head is None):
        ap.error("CU445 owner context and expected HEAD must be supplied in-process together")
    if owner_context is not None or any(value is not None for value in native):
        if (native[1] is None or native[2] is None
                or (owner_context is None and native[0] is None)
                or (owner_context is not None and native[0] is not None)):
            ap.error("CU445 native envelope and operation require exactly one context source")
        # The old state and goal files may remain present during migration.
        # Do not read either or emit legacy advice under the native controller.
        forwarded = ["--cu445-native-envelope", str(native[1]), "--cu445-native-operation", native[2]]
        kwargs = {"progress_sink": progress_sink} if progress_sink is not None else {}
        if owner_context is not None:
            return _native_turn(forwarded, owner_context=owner_context, owner_expected_head=owner_expected_head, **kwargs)
        return _native_turn(["--cu445-native-context", str(native[0]), *forwarded], **kwargs)
    if args.state is None:
        ap.error("--state is required for legacy receipt or plan evaluation")
    state = None
    try:
        with open(args.state, encoding="utf-8") as f:
            state = json.load(f)
        outcome = evaluate(state)
    except (OSError, ValueError):
        outcome = "GATE_INPUT_UNREADABLE"
    print("CHAT_WORKFLOW_DECISION_GATE=" + outcome)
    if args.goal_plan is None:
        print("CHAT_NEXT_ACTION=" + receipt_only_action(state))
    else:
        try:
            goal = json.loads(args.goal_plan.read_text(encoding="utf-8"))
            plan = plan_goal_actions(state, goal)
            print("CHAT_GOAL_PLAN=" + json.dumps(plan, sort_keys=True))
            print("CHAT_NEXT_ACTION=" + plan["next_action"])
        except (OSError, ValueError, TypeError) as exc:
            print("CHAT_GOAL_PLAN_UNAVAILABLE=" + type(exc).__name__)
            print("CHAT_NEXT_ACTION=REPLAN_GOAL_ACTIONS")
    return 0 if outcome == "PASS" else 2

if __name__ == "__main__":
    sys.exit(main())
