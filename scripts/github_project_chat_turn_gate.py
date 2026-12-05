#!/usr/bin/env python3
"""Bounded START/OBSERVE/FAILURE/STOP decision gate for workflow checkpoint receipts.

# STOP is fail-closed when continuation or protected handoff evidence is absent.
This checks supplied evidence. It cannot intercept a normal ChatGPT reply.
"""
import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED

PHASES = {"START", "OBSERVE", "FAILURE", "STOP"}
STOP_REASONS = {"MASTER_INTERRUPT", "MASTER_ONLY_ACTION", "VERIFIED_COMPLETE", "ALL_ACTIONS_BLOCKED", "EXECUTION_LIMIT"}
TURN_ACTION_KINDS = {"READ", "WRITE", "TEST", "OBSERVE", "RECOVER"}
PHASE_TO_LOOP_STATE = {"START": "RESTORE", "OBSERVE": "OBSERVE", "FAILURE": "RECOVER", "STOP": "ACCEPT"}
UNSUBSTANTIATED_LIMIT_PATTERNS = (
    re.compile(r"\b(?:thinking\s+time|elapsed\s+time|mission\s+size|self[- ]imposed|spent\s+(?:the\s+)?turn\s+reading|read[- ]?only|next\s+turn)\b", re.I),
    re.compile(r"(?:今回はここまで|次に続ける|次ターン|読込のみ|読み込みのみ|思考時間|作業規模)"),
)

# A locator is only a syntax check: no network readback or provenance claim.
EVIDENCE_LOCATOR = re.compile(
    r"^https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/(?:(?:issues|pull)/[1-9][0-9]*(?:#issuecomment-[1-9][0-9]*)?|actions/runs/[1-9][0-9]*|commit/[0-9a-f]{40})$"
)


def evidence_locator(value):
    return (isinstance(value, str) and bool(EVIDENCE_LOCATOR.fullmatch(value))
            and all(part not in {'.', '..'} for part in value.split('/')[3:5]))

ENTRY_EVIDENCE_KEYS = {
    "manifest_path", "manifest_sha256", "rule_plane_body_sha256",
    "current_body_sha256", "current_issue", "rule_plane_issue",
    "design_baseline_path", "design_baseline_section_id",
    "design_baseline_section_sha256",
}

ALLOWED_KEYS = {
    "phase", "profile", "manifest_verified", "rule_full_read", "rule_plane_read",
    "rule_plane_profile", "current_verified", "purpose_verified", "cu_verified",
    "purpose_cu_aligned", "mutation_scope", "design_status", "design_adoption",
    "implementation_context", "source_design_aligned", "claimed_adopted_without_merge",
    "source_evidence", "failed_step", "failure_evidence", "next_action",
    "independent_actions", "completed_actions", "next_action_evidence", "stop_reason",
    "stop_evidence", "remaining_actions", "completion_verified",
    "mission_acceptance_verified", "same_cu_actions_reviewed", "next_action_decision",
    "runnable_actions_inventory_verified", "master_action_ready", "master_action_evidence",
    "work_items", "parallel_limit",
    "observed_artifacts", "planned_reads", "refresh_reason",
    "turn_actions", "consecutive_no_progress_turns",
} | ENTRY_EVIDENCE_KEYS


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
        "rule_plane_profile": state.get("rule_plane_profile", state.get("profile")),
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
    # Forward the existing strict evidence contract; do not drop hashes and
    # force an otherwise valid caller to repeat its readback.
    mapped.update({key: state[key] for key in ENTRY_EVIDENCE_KEYS if key in state})
    return module.evaluate_turn(mapped)


def valid_actions(actions):
    return isinstance(actions, list) and all(isinstance(a, str) and a.strip() for a in actions)


def _unsubstantiated_limit_excuse(evidence):
    if not isinstance(evidence, str) or evidence_locator(evidence):
        return False
    return any(pattern.search(evidence) for pattern in UNSUBSTANTIATED_LIMIT_PATTERNS)


def _validate_telemetry(state):
    for key in ("observed_artifacts", "planned_reads"):
        if key in state and not valid_actions(state[key]):
            return False
    if "refresh_reason" in state:
        reason = state["refresh_reason"]
        if not isinstance(reason, str) or not reason.strip():
            return False
    if "turn_actions" in state:
        actions = state["turn_actions"]
        if not isinstance(actions, list) or any(a not in TURN_ACTION_KINDS for a in actions):
            return False
    if "consecutive_no_progress_turns" in state:
        turns = state["consecutive_no_progress_turns"]
        if type(turns) is not int or turns < 0:
            return False
    return True


def plan_work(items, parallel_limit=5, *, eligible_ids=None):
    """Select independent authorized Current actions without dispatching or granting access."""
    if type(parallel_limit) is not int or parallel_limit < 1:
        raise ValueError("PARALLEL_LIMIT_INVALID")
    if not isinstance(items, list):
        raise ValueError("WORK_INVENTORY_INVALID")
    by_id = {}
    for item in items:
        if (not isinstance(item, dict)
                or set(item) - {"id", "action", "status", "depends_on", "resources", "evidence", "source_sha"}
                or any(not isinstance(item.get(k), str) or not item[k].strip()
                       for k in ("id", "action", "status"))
                or item["id"] in by_id
                or item["status"] not in {"PENDING", "RUNNING", "VERIFIED", "BLOCKED", "UNKNOWN"}
                or not valid_actions(item.get("depends_on"))
                or not valid_actions(item.get("resources"))
                or len(set(item["depends_on"])) != len(item["depends_on"])
                or len(set(item["resources"])) != len(item["resources"])
                or ("source_sha" in item and (not isinstance(item["source_sha"], str)
                    or not re.fullmatch(r"[0-9a-f]{40}", item["source_sha"])))
                or (item["status"] in {"RUNNING", "VERIFIED", "BLOCKED"} and not evidence_locator(item.get("evidence")))
                or (item["status"] == "UNKNOWN" and "evidence" in item and not evidence_locator(item["evidence"]))):
            raise ValueError("WORK_ITEM_INVALID")
        by_id[item["id"]] = item
    for item in items:
        if any(dep not in by_id for dep in item["depends_on"]):
            raise ValueError("WORK_DEPENDENCY_UNKNOWN")
    checked = set()
    while len(checked) < len(items):
        ready = {i["id"] for i in items if i["id"] not in checked
                 and set(i["depends_on"]) <= checked}
        if not ready:
            raise ValueError("WORK_DEPENDENCY_CYCLE")
        checked.update(ready)
    verified = {i["id"] for i in items if i["status"] == "VERIFIED"}
    blocked = {i["id"] for i in items if i["status"] == "BLOCKED"}
    running = [i for i in items if i["status"] in {"RUNNING", "UNKNOWN"}]
    occupied = set()
    for item in items:
        if item["status"] in {"RUNNING", "VERIFIED", "UNKNOWN"} and not set(item["depends_on"]) <= verified:
            raise ValueError("WORK_DEPENDENCY_NOT_VERIFIED")
        if item["status"] in {"RUNNING", "UNKNOWN"}:
            keys = set(item["resources"])
            if occupied & keys:
                raise ValueError("WORK_RUNNING_RESOURCE_CONFLICT")
            occupied.update(keys)
    while True:
        inherited = {i["id"] for i in items if i["status"] == "PENDING"
                     and set(i["depends_on"]) & blocked} - blocked
        if not inherited:
            break
        blocked.update(inherited)
    dispatch = []
    # UNKNOWN reserves affected resources, not an active worker slot.
    slots = max(0, parallel_limit - sum(i["status"] == "RUNNING" for i in running))
    for item in items:
        if (slots and item["status"] == "PENDING" and item["id"] not in blocked
                and (eligible_ids is None or item["id"] in eligible_ids)
                and set(item["depends_on"]) <= verified
                and not occupied.intersection(item["resources"])):
            dispatch.append({"id": item["id"], "action": item["action"]})
            occupied.update(item["resources"])
            slots -= 1
    selected = {i["id"] for i in dispatch}
    return {
        "dispatch": dispatch,
        "observe": [{"id": i["id"], "evidence": i["evidence"]} if i["status"] == "RUNNING"
                    else {"id": i["id"], "status": "UNKNOWN", "evidence": i.get("evidence")}
                    for i in running],
        "blocked": [i["id"] for i in items if i["id"] in blocked],
        "waiting": [i["id"] for i in items if i["status"] == "PENDING"
                    and i["id"] not in blocked | selected],
        "unmet": [i["id"] for i in items if i["status"] != "VERIFIED"],
    }


def run_ready_work(state, handlers):
    """Execute already admitted Python callbacks, not action text or shell commands.

    The caller owns scope, authorization and evidence verification. Each callback
    returns the outcome of its actual operation (VERIFIED, RUNNING, BLOCKED) and
    an existing evidence locator. Uncertain effects remain UNKNOWN and reserve
    their resource until reconciled; never replay them. No callback is loaded
    from checkpoint data, and CLI decisions do not implicitly execute mutations.
    """
    if (not isinstance(state, dict) or state.get("phase") not in {"START", "OBSERVE", "FAILURE"}
            or "work_items" not in state or evaluate(state) != "PASS"):
        raise ValueError("WORK_EXECUTION_STATE_INVALID")
    items = [{**item, "depends_on": list(item["depends_on"]),
              "resources": list(item["resources"])} for item in state["work_items"]]
    by_id = {item["id"]: item for item in items}
    if (not isinstance(handlers, dict) or any(key not in by_id or not callable(fn)
                                               for key, fn in handlers.items())):
        raise ValueError("WORK_HANDLER_INVALID")
    limit = state.get("parallel_limit", 5)
    effective_limit = min(5, limit)
    executed, errors = [], {}
    inflight = {}
    with ThreadPoolExecutor(max_workers=effective_limit) as pool:
        while True:
            running_count = sum(i["status"] == "RUNNING" for i in items)
            available = effective_limit - (len(inflight) + running_count)
            if available > 0:
                plan = plan_work(items, available + running_count, eligible_ids=set(handlers))
                for action in plan["dispatch"][:available]:
                    item = by_id[action["id"]]
                    snapshot = {**item, "depends_on": list(item["depends_on"]),
                                "resources": list(item["resources"])}
                    # Reserve before invoking. UNKNOWN is deliberately not runnable.
                    item["status"] = "UNKNOWN"
                    item.pop("evidence", None)
                    future = pool.submit(handlers[item["id"]], snapshot)
                    inflight[future] = item
                    executed.append(item["id"])
            if not inflight:
                break
            completed, _ = wait(inflight, return_when=FIRST_COMPLETED)
            for future in completed:
                item = inflight.pop(future)
                try:
                    outcome = future.result()
                    if (not isinstance(outcome, dict)
                            or set(outcome) - {"status", "evidence", "source_sha"}
                            or outcome.get("status") not in {"VERIFIED", "RUNNING", "BLOCKED"}
                            or not evidence_locator(outcome.get("evidence"))):
                        raise ValueError("WORK_OUTCOME_INVALID")
                    candidate = {**item, **outcome}
                    proposed = [candidate if x is item else x for x in items]
                    plan_work(proposed, limit)
                    item.update(outcome)
                except Exception as exc:
                    # A failed/ambiguous transport can have applied a write.
                    # Preserve the reservation and prohibit blind replay.
                    errors[item["id"]] = type(exc).__name__
    return {"work_items": items, "work_plan": plan_work(items, limit),
            "executed": executed, "errors": errors}


def _structured_state(state):
    if "work_items" not in state:
        if "parallel_limit" in state:
            raise ValueError("WORK_INVENTORY_REQUIRED")
        return None, state
    if {"remaining_actions", "independent_actions", "completed_actions", "next_action", "next_action_evidence"} & state.keys():
        raise ValueError("WORK_INVENTORY_AMBIGUOUS")
    plan = plan_work(state["work_items"], state.get("parallel_limit", 5))
    normalized = {k: v for k, v in state.items() if k not in {"work_items", "parallel_limit"}}
    normalized["remaining_actions"] = [i["action"] for i in plan["dispatch"]]
    return plan, normalized


def evaluate(state):
    if not isinstance(state, dict) or set(state) - ALLOWED_KEYS:
        return "GATE_STATE_INVALID"
    if not _validate_telemetry(state):
        return "GATE_TELEMETRY_INVALID"
    phase = state.get("phase")
    if phase not in PHASES:
        return "GATE_PHASE_INVALID"
    if phase == "STOP" and state.get("stop_reason") == "MASTER_INTERRUPT":
        if not isinstance(state.get("stop_evidence"), str) or not state["stop_evidence"].strip():
            return "STOP_EVIDENCE_MISSING"
        return "PASS"
    try:
        plan, state = _structured_state(state)
    except ValueError as exc:
        return str(exc)
    if plan is not None:
        if state.get("mission_acceptance_verified") is True and plan["unmet"]:
            return "WORK_MISSION_ACCEPTANCE_CONTRADICTORY"
        if phase == "STOP":
            if plan["dispatch"]:
                return "STOP_RUNNABLE_ACTIONS_REMAIN"
            if plan["observe"] and state.get("stop_reason") != "EXECUTION_LIMIT":
                return "STOP_PENDING_RESULTS_REMAIN"
            if plan["waiting"] and state.get("stop_reason") != "EXECUTION_LIMIT":
                return "STOP_UNRESOLVED_ACTIONS_REMAIN"
            if state.get("stop_reason") in {"ALL_ACTIONS_BLOCKED", "MASTER_ONLY_ACTION"} and not plan["blocked"]:
                return "STOP_BLOCKER_INVENTORY_EMPTY"
    if phase in {"START", "OBSERVE"} and "remaining_actions" in state:
        if not valid_actions(state["remaining_actions"]):
            return "GATE_REMAINING_ACTIONS_INVALID"
    if phase == "OBSERVE":
        # A successful intermediate result is not a STOP decision. The caller
        # supplies the existing, currently runnable Mission actions, not all pending work.
        if not evidence_locator(state.get("source_evidence")):
            return "OBSERVE_EVIDENCE_MISSING"
        if "remaining_actions" not in state:
            return "OBSERVE_REMAINING_ACTIONS_UNVERIFIED"
        if state.get("mission_acceptance_verified") is True and state["remaining_actions"]:
            return "OBSERVE_MISSION_ACCEPTANCE_CONTRADICTORY"
        return "PASS"
    if phase == "START":
        for k in ("manifest_verified", "current_verified",
                  "purpose_verified", "cu_verified"):
            if state.get(k) is not True:
                return "START_" + k.upper() + "_NOT_VERIFIED"
        # Current receipts use rule_plane_read. Retain the old spelling only
        # as a fallback; an explicit current-field denial must never be hidden.
        if state.get("rule_plane_read", state.get("rule_full_read")) is not True:
            return "START_RULE_PLANE_READ_NOT_VERIFIED"
        if (state.get("profile") != "GPT_CHAT"
                or state.get("rule_plane_profile", "GPT_CHAT") != "GPT_CHAT"):
            return "START_PROFILE_MISMATCH"
        if state.get("manifest_path", "operations/github-project-rule-plane.json") != "operations/github-project-rule-plane.json":
            return "START_MANIFEST_PATH_NOT_CANONICAL"
        if state.get("purpose_cu_aligned") is not True:
            return "START_PURPOSE_CU_ALIGNMENT_NOT_VERIFIED"
        if not isinstance(state.get("source_evidence"), str) or not state["source_evidence"].strip():
            return "START_EVIDENCE_MISSING"
        design_out = evaluate_design_turn(state)
        if design_out != "PASS":
            return "START_" + design_out
        return "PASS"
    if phase == "FAILURE":
        if plan is not None:
            if not all(isinstance(state.get(k), str) and state[k].strip()
                       for k in ("failed_step", "failure_evidence")):
                return "FAILURE_EVIDENCE_MISSING"
            # The structured inventory already owns repair and independent work.
            # Do not require an already-completed repair before dispatching it.
            return "PASS"
        if "remaining_actions" in state:
            remaining = state["remaining_actions"]
            if not isinstance(remaining, list) or any(not isinstance(a, str) or not a.strip() for a in remaining):
                return "FAILURE_REMAINING_ACTIONS_INVALID"
        if not all(isinstance(state.get(k), str) and state[k].strip()
                   for k in ("failed_step", "failure_evidence")):
            return "FAILURE_EVIDENCE_MISSING"
        independent = state.get("independent_actions")
        if not isinstance(independent, list) or any(not isinstance(a, str) or not a.strip() for a in independent):
            return "FAILURE_ACTIONS_INVALID"
        next_action = state.get("next_action")
        if independent and (not isinstance(next_action, str) or not next_action.strip()):
            return "FAILURE_REPLAN_REQUIRED"
        if next_action and next_action not in independent:
            return "FAILURE_NEXT_NOT_IN_AVAILABLE_ACTIONS"
        completed = state.get("completed_actions")
        if not isinstance(completed, list) or any(not isinstance(a, str) or not a.strip() for a in completed):
            return "FAILURE_COMPLETED_ACTIONS_INVALID"
        if any(a not in independent for a in completed):
            return "FAILURE_COMPLETED_NOT_IN_AVAILABLE_ACTIONS"
        if independent and next_action not in completed:
            return "FAILURE_NEXT_ACTION_NOT_COMPLETED"
        if independent and not evidence_locator(state.get("next_action_evidence")):
            return "FAILURE_NEXT_ACTION_NOT_EXECUTED"
        return "PASS"
    reason = state.get("stop_reason")
    if reason not in STOP_REASONS:
        return "STOP_REASON_UNVERIFIED"
    if not isinstance(state.get("stop_evidence"), str) or not state["stop_evidence"].strip():
        return "STOP_EVIDENCE_MISSING"
    remaining = state.get("remaining_actions")
    if not isinstance(remaining, list) or any(not isinstance(a, str) or not a.strip() for a in remaining):
        return "STOP_REMAINING_ACTIONS_UNVERIFIED"
    if remaining and reason != "MASTER_INTERRUPT":
        return "STOP_RUNNABLE_ACTIONS_REMAIN"
    if reason != "MASTER_INTERRUPT":
        if state.get("same_cu_actions_reviewed") is not True:
            return "STOP_SAME_CU_ACTIONS_NOT_REVIEWED"
        decisions = {
            "VERIFIED_COMPLETE": "MISSION_ACCEPTED",
            "ALL_ACTIONS_BLOCKED": "NO_RUNNABLE_ACTIONS",
            "MASTER_ONLY_ACTION": "MASTER_ONLY_ACTION_REQUIRED",
            "EXECUTION_LIMIT": "EXECUTION_LIMIT_REACHED",
        }
        if state.get("next_action_decision") != decisions.get(reason):
            return "STOP_MISSION_DECISION_MISMATCH"
        # A caller cannot turn a small completed subtask into a Mission stop by
        # submitting an empty action list. The complete same-CU inventory must
        # be verified before ALL_ACTIONS_BLOCKED is accepted.
        if reason in {"ALL_ACTIONS_BLOCKED", "EXECUTION_LIMIT"}:
            if state.get("runnable_actions_inventory_verified") is not True:
                return "STOP_RUNNABLE_ACTIONS_INVENTORY_NOT_VERIFIED"
            if reason == "ALL_ACTIONS_BLOCKED" and not evidence_locator(state.get("stop_evidence")):
                return "STOP_EVIDENCE_NOT_VERIFIED"
            if reason == "EXECUTION_LIMIT" and _unsubstantiated_limit_excuse(state.get("stop_evidence")):
                return "STOP_LIMIT_EVIDENCE_UNSUBSTANTIATED"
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
    if not isinstance(state, dict) or set(state) - ALLOWED_KEYS:
        return "RECHECK_CURRENT"
    phase = state.get("phase")
    if phase == "STOP" and state.get("stop_reason") not in STOP_REASONS:
        return "RECHECK_STOP_EVIDENCE"
    if phase == "STOP" and state.get("stop_reason") == "MASTER_INTERRUPT":
        return "AWAIT_MASTER" if evaluate(state) == "PASS" else "RECHECK_STOP_EVIDENCE"
    if "parallel_limit" in state and "work_items" not in state:
        return "RECHECK_WORK_INVENTORY"
    if "work_items" in state:
        try:
            plan, normalized = _structured_state(state)
        except ValueError:
            return "RECHECK_WORK_INVENTORY"
        outcome = evaluate(state)
        if phase == "START" and outcome != "PASS":
            return "RECHECK_CURRENT_AND_DESIGN"
        if phase == "OBSERVE" and outcome != "PASS":
            return "RECHECK_RESULT_AND_CURRENT"
        if phase == "FAILURE" and outcome != "PASS":
            return "INSPECT_FAILURE_EVIDENCE"
        if phase == "STOP" and outcome == "PASS":
            return next_agent_action(normalized)
        if phase not in PHASES or outcome == "WORK_MISSION_ACCEPTANCE_CONTRADICTORY":
            return "RECHECK_WORK_INVENTORY"
        if plan["dispatch"]:
            return plan["dispatch"][0]["action"]
        if plan["observe"]:
            return ("RECONCILE_UNKNOWN_ACTION" if any(i.get("status") == "UNKNOWN" for i in plan["observe"])
                    else "RECOVER_PENDING_RESULTS")
        if plan["waiting"]:
            return "REPLAN_UNRESOLVED_ACTIONS"
        if plan["blocked"]:
            return "RECHECK_SCOPED_BLOCKERS"
        return "RECHECK_MISSION_ACCEPTANCE"
    if phase == "OBSERVE":
        if evaluate(state) != "PASS":
            return "RECHECK_RESULT_AND_CURRENT"
        remaining = state["remaining_actions"]
        return remaining[0] if remaining else "RECHECK_MISSION_ACCEPTANCE"
    if phase == "FAILURE":
        actions = state.get("independent_actions")
        if not valid_actions(actions):
            return "INSPECT_FAILURE_EVIDENCE"
        completed = state.get("completed_actions", [])
        if not valid_actions(completed) or any(a not in actions for a in completed):
            return "INSPECT_FAILURE_EVIDENCE"
        if "remaining_actions" in state and not valid_actions(state["remaining_actions"]):
            return "INSPECT_FAILURE_EVIDENCE"
        # An unfinished recovery may be selected without a completion receipt,
        # but contradictory or malformed inputs never select an action.
        if state.get("next_action") and state["next_action"] not in actions:
            return "INSPECT_FAILURE_EVIDENCE"
        if state.get("mission_acceptance_verified") is True:
            return "RECHECK_MISSION_ACCEPTANCE"
        remaining = [a for a in actions if a not in completed]
        if remaining:
            return remaining[0]
        if evaluate(state) == "PASS":
            # Dependency recovery is not the original outcome. Preserve the
            # caller's existing ordered Mission backlog rather than choosing
            # another recovery task or treating this receipt as completion.
            original_remaining = state.get("remaining_actions", [])
            if original_remaining:
                return original_remaining[0]
            if actions:
                return "CONTINUE_OWNED_CU"
        return "INSPECT_FAILURE_EVIDENCE"
    if phase == "STOP":
        if state.get("stop_reason") not in STOP_REASONS:
            return "RECHECK_STOP_EVIDENCE"
        if state.get("stop_reason") == "MASTER_INTERRUPT" and evaluate(state) == "PASS":
            return "AWAIT_MASTER"
        remaining = state.get("remaining_actions")
        if (isinstance(remaining, list) and remaining
                and all(isinstance(a, str) and a.strip() for a in remaining)):
            return remaining[0]
        if state.get("stop_reason") == "VERIFIED_COMPLETE" and evaluate(state) == "PASS":
            return "MISSION_ACCEPTED"
        if evaluate(state) == "PASS":
            if state.get("stop_reason") == "MASTER_ONLY_ACTION":
                return "AWAIT_MASTER_DECISION"
            if state.get("stop_reason") == "ALL_ACTIONS_BLOCKED":
                return "REPORT_BLOCKER_WITH_EVIDENCE"
            if state.get("stop_reason") == "EXECUTION_LIMIT":
                return "HANDOFF_WITH_LIMIT_EVIDENCE"
        return "RECHECK_STOP_EVIDENCE"
    if phase == "START":
        if evaluate(state) != "PASS":
            return "RECHECK_CURRENT_AND_DESIGN"
        remaining = state.get("remaining_actions", [])
        return remaining[0] if remaining else "CONTINUE_OWNED_CU"
    return "RECHECK_CURRENT"

def evaluate_transition(state):
    """Return a deterministic 5-state Agent Loop transition and loop-health summary."""
    if not isinstance(state, dict):
        return {
            "gate_outcome": "GATE_STATE_INVALID",
            "current_state": "RESTORE",
            "next_state": "RESTORE",
            "next_action": "RECHECK_CURRENT",
            "stop_allowed": False,
            "stop_denial_reason": None,
            "dispatch_batch": [],
            "observe_pending": [],
            "reconcile_unknown": [],
            "blocked": [],
            "waiting": [],
            "unmet": [],
            "loop_health": {
                "progress_required": True,
                "read_only_stop_rejected": False,
                "duplicate_read_detected": False,
                "redundant_reads": [],
                "stall_detected": False,
                "warnings": ["GATE_STATE_INVALID"],
            },
        }
    outcome = evaluate(state)
    action = next_agent_action(state)
    phase = state.get("phase")
    current_state = PHASE_TO_LOOP_STATE.get(phase, "RESTORE")
    plan = None
    if "work_items" in state and outcome != "GATE_STATE_INVALID":
        try:
            plan, _ = _structured_state(state)
        except ValueError:
            plan = None
    dispatch_batch = plan["dispatch"] if plan is not None else []
    observe_all = plan["observe"] if plan is not None else []
    reconcile_unknown = [i for i in observe_all if i.get("status") == "UNKNOWN"]
    observe_pending = [i for i in observe_all if i.get("status") != "UNKNOWN"]
    blocked = plan["blocked"] if plan is not None else []
    waiting = plan["waiting"] if plan is not None else []
    unmet = plan["unmet"] if plan is not None else []

    stop_allowed = (phase == "STOP" and outcome == "PASS")
    stop_denial_reason = outcome if (phase == "STOP" and not stop_allowed) else None

    if stop_allowed:
        next_state = "STOP"
    elif phase not in PHASES or outcome == "GATE_TELEMETRY_INVALID":
        next_state = "RESTORE"
    elif plan is not None:
        if phase == "START" and outcome != "PASS":
            next_state = "RESTORE"
        elif phase == "OBSERVE" and outcome != "PASS":
            next_state = "RESTORE"
        elif phase == "FAILURE" and outcome != "PASS":
            next_state = "RECOVER"
        elif dispatch_batch:
            next_state = "READY"
        elif reconcile_unknown:
            next_state = "RECOVER"
        elif observe_pending:
            next_state = "OBSERVE"
        elif waiting or blocked:
            next_state = "RECOVER"
        else:
            next_state = "ACCEPT"
    else:
        if phase == "START":
            next_state = "READY" if outcome == "PASS" else "RESTORE"
        elif phase == "OBSERVE":
            if outcome != "PASS":
                next_state = "RESTORE"
            elif state.get("remaining_actions"):
                next_state = "READY"
            else:
                next_state = "ACCEPT"
        elif phase == "FAILURE":
            if action in {"INSPECT_FAILURE_EVIDENCE", "RECHECK_MISSION_ACCEPTANCE"}:
                next_state = "RECOVER"
            else:
                next_state = "READY"
        else:  # STOP rejected without structured work_items
            remaining = state.get("remaining_actions")
            if isinstance(remaining, list) and remaining and valid_actions(remaining):
                next_state = "READY"
            else:
                next_state = "ACCEPT"

    warnings = []
    redundant_reads = []
    if _validate_telemetry(state):
        observed_set = set(state.get("observed_artifacts") or [])
        planned_reads = state.get("planned_reads") or []
        if planned_reads and observed_set and not state.get("refresh_reason"):
            redundant_reads = [item for item in planned_reads if item in observed_set]
        turn_actions = state.get("turn_actions") or []
        no_progress = state.get("consecutive_no_progress_turns", 0)
    else:
        turn_actions = []
        no_progress = 0
        warnings.append("GATE_TELEMETRY_INVALID")

    duplicate_read_detected = bool(redundant_reads)
    read_only_stop_rejected = bool(
        phase == "STOP" and not stop_allowed and turn_actions and set(turn_actions) == {"READ"}
    )
    stall_detected = bool(no_progress >= 2 and not stop_allowed)
    if duplicate_read_detected:
        warnings.append("DUPLICATE_READ_AVOIDABLE")
    if read_only_stop_rejected:
        warnings.append("READ_ONLY_STOP_REJECTED")
    if stall_detected:
        warnings.append("STALL_DETECTED_FORCE_READY_ACTION")

    return {
        "gate_outcome": outcome,
        "current_state": current_state,
        "next_state": next_state,
        "next_action": action,
        "stop_allowed": stop_allowed,
        "stop_denial_reason": stop_denial_reason,
        "dispatch_batch": dispatch_batch,
        "observe_pending": observe_pending,
        "reconcile_unknown": reconcile_unknown,
        "blocked": blocked,
        "waiting": waiting,
        "unmet": unmet,
        "loop_health": {
            "progress_required": not stop_allowed,
            "read_only_stop_rejected": read_only_stop_rejected,
            "duplicate_read_detected": duplicate_read_detected,
            "redundant_reads": redundant_reads,
            "stall_detected": stall_detected,
            "warnings": warnings,
        },
    }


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
    if isinstance(state, dict):
        print("CHAT_LOOP_TRANSITION=" + json.dumps(evaluate_transition(state), ensure_ascii=False, sort_keys=True))
    if (isinstance(state, dict) and "work_items" in state
            and ((outcome == "PASS" and state.get("phase") in {"START", "OBSERVE", "FAILURE"})
                 or (state.get("phase") == "STOP" and outcome in {
                     "STOP_RUNNABLE_ACTIONS_REMAIN", "STOP_PENDING_RESULTS_REMAIN",
                     "STOP_UNRESOLVED_ACTIONS_REMAIN"}))):
        plan, _ = _structured_state(state)
        print("CHAT_WORK_PLAN=" + json.dumps(plan, ensure_ascii=False, sort_keys=True))
    return 0 if outcome == "PASS" else 2

if __name__ == "__main__":
    sys.exit(main())
