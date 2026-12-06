#!/usr/bin/env python3
"""Bounded START/FAILURE/STOP decision gate for workflow checkpoint receipts.

# STOP is fail-closed when continuation or protected handoff evidence is absent.
This checks supplied evidence. It cannot intercept a normal ChatGPT reply.
"""
import argparse
import importlib.util
import json
import re
import sys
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
    "runnable_actions_inventory_verified", "master_action_ready", "master_action_evidence",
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
    if phase == "FAILURE" and any(a not in independent for a in completed):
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


def next_agent_action(state):
    """Recommend the next in-scope action from existing evidence, without executing it.

    Action/observation separation follows the public OpenHands agent pattern.
    The owning CHAT or existing admitted tool route performs the actual action.
    """
    if not isinstance(state, dict):
        return "RECHECK_CURRENT"
    phase = state.get("phase")
    blocked = _blocked_actions(state)
    if blocked is None:
        return "RECHECK_CURRENT"
    in_flight = _pending_actions(state, blocked)
    if in_flight is None:
        return "RECHECK_CURRENT"
    if phase == "FAILURE":
        inventory_error, runnable = _action_inventory(state, blocked, in_flight)
        if inventory_error or set(state) - ALLOWED_KEYS:
            return "INSPECT_FAILURE_EVIDENCE"
        actions = state["independent_actions"]
        # Recovery advice may precede the recovery receipt, as before.
        recovery = [a for a in runnable if a in actions]
        if recovery:
            return recovery[0]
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
                return runnable[0]
            if in_flight:
                return "RECOVER_PENDING_RESULTS"
            if blocked:
                return "RECHECK_STOP_EVIDENCE"
            if actions or state.get("remaining_actions"):
                return "CONTINUE_OWNED_CU"
        return "INSPECT_FAILURE_EVIDENCE"
    if phase == "STOP":
        outcome = evaluate(state)
        if state.get("stop_reason") == "MASTER_INTERRUPT" and outcome == "PASS":
            return "AWAIT_MASTER"
        inventory_error, runnable = _action_inventory(state, blocked, in_flight)
        if inventory_error or outcome in ("GATE_STATE_INVALID", "STOP_REASON_UNVERIFIED"):
            return "RECHECK_STOP_EVIDENCE"
        if runnable:
            return runnable[0]
        if in_flight:
            return "RECOVER_PENDING_RESULTS"
        if outcome == "PASS":
            if state.get("stop_reason") == "VERIFIED_COMPLETE":
                return "MISSION_ACCEPTED"
            if state.get("stop_reason") == "MASTER_ONLY_ACTION":
                return "AWAIT_MASTER_DECISION"
            if state.get("stop_reason") == "ALL_ACTIONS_BLOCKED":
                return "REPORT_BLOCKER_WITH_EVIDENCE"
        return "RECHECK_STOP_EVIDENCE"
    if phase == "START":
        if evaluate(state) != "PASS":
            return "RECHECK_CURRENT_AND_DESIGN"
        _, runnable = _action_inventory(state, blocked, in_flight)
        if runnable:
            return runnable[0]
        if in_flight:
            return "RECOVER_PENDING_RESULTS"
        if blocked:
            return "RECHECK_STOP_EVIDENCE"
        return "CONTINUE_OWNED_CU"
    return "RECHECK_CURRENT"

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", required=True)
    args = ap.parse_args()
    state = None
    try:
        with open(args.state, encoding="utf-8") as f:
            state = json.load(f)
        outcome = evaluate(state)
    except (OSError, ValueError):
        outcome = "GATE_INPUT_UNREADABLE"
    print("CHAT_WORKFLOW_DECISION_GATE=" + outcome)
    print("CHAT_NEXT_ACTION=" + next_agent_action(state) if isinstance(state, dict) else "CHAT_NEXT_ACTION=RECHECK_CURRENT")
    return 0 if outcome == "PASS" else 2

if __name__ == "__main__":
    sys.exit(main())
