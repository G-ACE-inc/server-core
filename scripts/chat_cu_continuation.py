#!/usr/bin/env python3
"""Resume an existing CU handoff with a real read-only next Tool action.

Uses existing GitHub CLI credentials; only a verified late-result case reads the\noriginal registered Issue window; never redispatches
Host work, or invents a new workflow. A step is complete only after API readback.
"""
import argparse
from copy import deepcopy
import json
import re
import subprocess
import tempfile
import time
from pathlib import Path

try:
    from scripts.chat_host_observation_gh_restore import continuation_checkpoint, restore, paginated_list, valid_repository, private_host_output
except ModuleNotFoundError:
    from chat_host_observation_gh_restore import continuation_checkpoint, restore, paginated_list, valid_repository, private_host_output

try:
    from scripts.servercore_host_output_artifact_assemble import verify_artifact_zip, validate_expected_streams
except ModuleNotFoundError:
    from servercore_host_output_artifact_assemble import verify_artifact_zip, validate_expected_streams

try:
    from scripts.servercore_terminal_late_receipt import recover as recover_late_receipt
except ModuleNotFoundError:
    from servercore_terminal_late_receipt import recover as recover_late_receipt

RUN_URL = re.compile(r"https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/actions/runs/([1-9][0-9]*)\Z")


def api_read(path, run=subprocess.run):
    p = run(["gh", "api", path], capture_output=True, text=True, timeout=30, check=True)
    return json.loads(p.stdout)



def discover_common_host_run(repository, head_sha, api=api_read):
    """Find existing common Host workflow across ALL GitHub event types."""
    if not valid_repository(repository):
        raise ValueError("DISCOVERY_REPOSITORY_INVALID")
    if not re.fullmatch(r"[a-f0-9]{40}", head_sha or ""):
        raise ValueError("DISCOVERY_SHA_INVALID")
    runs = paginated_list(
        f"repos/{repository}/actions/runs?head_sha={head_sha}&per_page=100", "workflow_runs", api)
    matches = [run for run in runs
               if isinstance(run, dict)
               and run.get("head_sha") == head_sha
               and isinstance(run.get("path"), str)
               and run["path"].split("@", 1)[0] == ".github/workflows/chatgpt-live-api-verify.yml"
               and run.get("event") == "push"]
    if len(matches) > 1:
        raise ValueError("MULTIPLE_COMMON_HOST_RUNS_REQUIRE_EXACT_SELECTION")
    if not matches:
        return {"repository": repository, "source_sha": head_sha,
                "observation": "NO_MATCHING_COMMON_HOST_RUN_IN_COMPLETE_LIST",
                "actions_trigger_verified": False,
                "next_action": "INSPECT_WORKFLOW_TRIGGER_AND_COMMIT_PROVENANCE",
                "other_run_count": len(runs)}
    run = matches[0]
    if type(run.get("id")) is not int or run["id"] <= 0:
        raise ValueError("RUN_ID_INVALID")
    return {"repository": repository, "source_sha": head_sha,
            "run_id": run["id"], "status": run.get("status"),
            "conclusion": run.get("conclusion"), "actions_trigger_verified": True,
            "observation": "EXISTING_COMMON_HOST_RUN_FOUND",
            "next_action": "RESTORE_CORRELATED_HOST_OBSERVATION",
            "evidence_url": f"https://github.com/{repository}/actions/runs/{run['id']}",
            "other_run_count": len(runs) - 1}

def _validate_output_state(checkpoint, *, correlated_failure=False):
    if not isinstance(checkpoint, dict):
        raise ValueError("OUTPUT_VERIFICATION_STATE_INVALID")
    if correlated_failure:
        # Only resume() supplies this after fresh Run and exact failed Host Job
        # correlation. A failed operation's payload is diagnostic evidence only.
        valid_outcome = (
            checkpoint.get("observation") == "HOST_OPERATION_FAILED"
            and type(checkpoint.get("exit_code")) is int
            and checkpoint["exit_code"] != 0
            and checkpoint.get("command_id") == "host.command"
            and checkpoint.get("output_complete") is False
        )
    else:
        valid_outcome = (
            checkpoint.get("observation") in (
                "HOST_OPERATION_PASSED", "HOST_OUTPUT_PARTIAL",
                "HOST_LEDGER_RECOVERY_REQUIRED")
            and type(checkpoint.get("exit_code")) is int
            and checkpoint["exit_code"] == 0
        )
    if (checkpoint.get("result_verified") is not True or not valid_outcome or
            checkpoint.get("source_truncated") is True or
            checkpoint.get("command_id") not in (None, "host.command") or
            checkpoint.get("output_complete") is True):
        raise ValueError("OUTPUT_VERIFICATION_STATE_INVALID")


def verified_output_evidence(checkpoint, archive, *, correlated_failure=False):
    """Read every byte; payload verification never changes the Host outcome."""
    _validate_output_state(checkpoint, correlated_failure=correlated_failure)
    path = Path(archive)
    if path.is_symlink() or not path.is_file():
        raise ValueError("HOST_OUTPUT_ZIP_UNAVAILABLE")
    return verify_artifact_zip(
        path, checkpoint.get("request_id"), checkpoint.get("stream_metadata"))


def _pending_turn_context(checkpoint, turn_state):
    """Bind the existing caller state to exactly one original Run/request ID."""
    from copy import deepcopy
    try:
        from scripts import github_project_chat_turn_gate as gate
    except ModuleNotFoundError:
        import github_project_chat_turn_gate as gate
    if not isinstance(turn_state, dict) or set(turn_state) - gate.ALLOWED_KEYS:
        raise ValueError("PENDING_TURN_STATE_INVALID")
    if turn_state.get("phase") not in ("START", "FAILURE", "STOP"):
        raise ValueError("PENDING_TURN_STATE_INVALID")
    if turn_state.get("phase") == "STOP" and turn_state.get("stop_reason") == "MASTER_INTERRUPT":
        raise ValueError("PENDING_TURN_MASTER_INTERRUPT")
    state = deepcopy(turn_state)
    blocked = gate._blocked_actions(state)
    pending = gate._pending_actions(state, blocked) if blocked is not None else None
    if pending is None:
        raise ValueError("PENDING_TURN_STATE_INVALID")
    run_id = checkpoint["run_id"]
    request_id = checkpoint.get("request_id")
    matches = [action for action, identifier in pending.items()
               if (type(identifier) is int and identifier == run_id)
               or (isinstance(identifier, str) and
                   (identifier == str(run_id) or identifier == request_id))]
    if len(matches) != 1:
        raise ValueError("PENDING_TURN_ID_MISMATCH_OR_AMBIGUOUS")
    return gate, state, matches[0]


def _reconcile_pending_turn(context, continuation, goal=None):
    """Settle only observed recovery work; retain the original Mission backlog."""
    gate, state, action = context
    identifier = state["pending_actions"][action]
    next_result = continuation["next_action"]
    observation = continuation["observation"]
    proof = continuation["verified_host_output"]
    # Validate the current projection against the dispatch-time binding
    # BEFORE changing completed/blocked actions or synthesizing an outcome.
    from copy import deepcopy
    original = deepcopy(state)
    binding = original.get("pending_bindings", {}).get(action)
    plan_before, plan_error = None, None
    # Only genuinely unscoped historical state can use the old settlement API.
    # A scoped state without its projection/provenance must never inherit it.
    applicable = goal is None and binding is None and "scope" not in original
    if goal is not None:
        try:
            plan_before = gate.plan_goal_actions(original, goal)
            applicable = (binding is not None
                          and goal["scope"]["current"] == continuation["cu_issue_url"]
                          and not plan_before["goal_identity_changed"]
                          and not plan_before["scope_reprojection_required"]
                          and action in goal["actions"]
                          and action not in plan_before["out_of_scope_actions"]
                          and binding == gate.pending_binding(goal, action, identifier))
        except (ValueError, TypeError, KeyError) as exc:
            plan_error = str(exc)
    def retire_pending():
        del state["pending_actions"][action]
        if "pending_bindings" in state:
            state["pending_bindings"].pop(action, None)
    # A successful Host transport is not a successful functional evaluation.
    # Only the existing current action's evidence-backed evaluator verdict,
    # tied to the actual dispatched method/condition and original Run revision,
    # can reject this terminal receipt or establish no functional progress.
    # Do not infer rejection from old scope,
    # an unverified observation or an unrelated Run revision. The caller still
    # verifies the product's actual revision/effect independently.
    verdict = goal.get("outcomes", {}).get(action) if applicable and goal is not None else None
    evaluation_matches = (isinstance(verdict, dict)
                         and verdict.get("method") == binding["method"]
                         and verdict.get("condition", "unchanged") == binding["condition"]
                         and isinstance(continuation.get("source_sha"), str)
                         and re.fullmatch(r"[a-f0-9]{40}", continuation["source_sha"]) is not None
                         and verdict.get("revision") == continuation["source_sha"]
                         and isinstance(verdict.get("evidence"), str)
                         and bool(verdict["evidence"].strip()))
    evaluation_failed = (evaluation_matches
                         and verdict.get("kind") in ("FAILURE", "REGRESSION", "NO_PROGRESS"))
    # A caller-verified operation effect is not the helper's old synthetic
    # AWAIT_ACCEPTANCE transport observation. Never promote that old snapshot
    # (or an uncorrelated verdict) to a completed original operation.
    evaluation_verified = (evaluation_matches
                           and verdict.get("kind") == "EVIDENCE_VERIFIED"
                           and isinstance(verdict.get("fingerprint"), str)
                           and not verdict["fingerprint"].startswith("AWAIT_ACCEPTANCE:")
                           and gate.evidence_locator(verdict.get("evidence")))
    functional_repair = False
    settlement = "RESULT_UNRESOLVED"
    if observation == "RUN_NOT_FINISHED":
        settlement = "IN_FLIGHT"
    elif next_result == "VERIFY_CU_ACCEPTANCE" and isinstance(proof, dict) and (
            proof.get("output_complete") is True and
            proof.get("request_id") == continuation["request_id"]):
        settlement = "AWAIT_ACCEPTANCE"
        if evaluation_failed:
            # The receipt has settled but its effect did not satisfy the
            # evaluator. Keep the original acceptance and failed method,
            # release only this terminal identity and allow a changed repair.
            retire_pending()
            functional_repair = True
            settlement = "REPAIR_REQUIRED"
        elif evaluation_verified:
            # The exact original operation has been independently evaluated.
            # Free its own slot, not the Mission: requirements are separately
            # audited and dependent work remains subject to the current plan.
            retire_pending()
            state.setdefault("completed_actions", []).append(action)
            if state["phase"] == "FAILURE" and action in state.get("independent_actions", []):
                state["next_action"] = action
                state["next_action_evidence"] = verdict["evidence"]
            settlement = "EFFECT_VERIFIED"
        # Only an independent recovery operation, not an original acceptance,
        # can be completed by collecting verified output alone.
        if (settlement == "AWAIT_ACCEPTANCE" and applicable and state["phase"] == "FAILURE" and action in state.get("independent_actions", [])
                and action not in state.get("remaining_actions", [])):
            retire_pending()
            state.setdefault("completed_actions", []).append(action)
            state["next_action"] = action
            state["next_action_evidence"] = continuation["evidence_url"]
            settlement = "RECOVERY_COMPLETED"
    elif observation in {
            "CORRELATED_HOST_SHA_MISMATCH", "CORRELATED_SOURCE_CONTEXT_STALE",
            "CORRELATED_SOURCE_CONTEXT_INVALID", "CORRELATED_HOST_OPERATION_FAILED",
            "CORRELATED_LATE_HOST_FAILURE"} and next_result != "RECOVER_HOST_LEDGER_PAYLOAD":
        # A confirmed failure is not an unknown or active Run. Preserve its
        # correlation and prevent dispatch until the existing repair is done.
        if applicable:
            retire_pending()
            state.setdefault("blocked_actions", {})[action] = (
                f"{observation}: {continuation['evidence_url']}; "
                f"request_id={continuation['request_id']}; next={next_result}")
        settlement = "REPAIR_REQUIRED"
    if not applicable:
        # Historical evidence only. Retire the exact terminal ID, not a
        # same-named current action. Running/unknown IDs stay pending.
        if settlement in ("AWAIT_ACCEPTANCE", "REPAIR_REQUIRED"):
            retire_pending()
        result = {"action": action, "pending_id": identifier,
                  "settlement": settlement, "receipt_only": True,
                  "turn_state": state, "next_independent_action": None,
                  "receipt_next_action": next_result,
                  "next_tool_action": "REPLAN_GOAL_ACTIONS",
                  "receipt_evidence": {"url": continuation["evidence_url"],
                                       "source_sha": continuation["source_sha"],
                                       "observation": observation, "binding": deepcopy(binding)}}
        if plan_error is not None:
            result["goal_plan_error"] = plan_error
        elif plan_before is not None:
            result["goal_plan"] = {**plan_before, "ready_actions": [], "dispatch_bindings": {},
                                   "reopen_completed_actions": [],
                                   "pending_actions": dict(state["pending_actions"]),
                                   "progress": "UNKNOWN", "next_action": "REPLAN_GOAL_ACTIONS",
                                   "replan_needed": True}
        return result
    # Receipt readback and new dispatch are separate. Without current scope,
    # preserve the old receipt but do not expose a legacy backlog item.
    receipt_advice = gate.receipt_only_action(state)
    next_tool = (receipt_advice if settlement == "RECOVERY_COMPLETED" else next_result)
    if next_result == "POLL_EXISTING_RUN" and receipt_advice == "REPLAN_GOAL_ACTIONS":
        next_tool = "REPLAN_GOAL_ACTIONS"
    result = {
        "action": action, "pending_id": identifier, "settlement": settlement,
        "turn_state": state, "next_independent_action": None,
        "receipt_next_action": next_result, "next_tool_action": next_tool,
        "receipt_only": goal is None,
    }
    if goal is not None:
        live = ({action: identifier} if settlement == "IN_FLIGHT" and
                continuation["readback_status"] in ("queued", "in_progress", "waiting", "requested", "pending")
                else {})
        # Clear legacy action advice before attempting the planner, including
        # exceptions. A verified receipt is retained, never re-dispatched.
        result["next_tool_action"] = "REPLAN_GOAL_ACTIONS"
        try:
            from copy import deepcopy
            projection = deepcopy(goal)
            # Until the exact receipt has settled with verified output, a
            # fresh effect verdict cannot establish progress or poison the
            # current strategy. Preserve prior independently observed history
            # and the original pending binding while refilling other work.
            if (settlement in ("AWAIT_ACCEPTANCE", "IN_FLIGHT", "RESULT_UNRESOLVED")
                    and isinstance(verdict, dict)
                    and verdict.get("kind") in (
                        "EVIDENCE_VERIFIED", "FAILURE", "REGRESSION", "NO_PROGRESS")):
                projection["outcomes"].pop(action, None)
            if (isinstance(projection, dict)
                    and isinstance(projection.get("outcomes", {}), dict)
                    and isinstance(projection.get("actions"), dict)
                    and isinstance(projection["actions"].get(action), dict)
                    and not functional_repair
                    and settlement in ("RECOVERY_COMPLETED", "REPAIR_REQUIRED")):
                kind = {"RECOVERY_COMPLETED": "BLOCKER_RESOLVED",
                        "REPAIR_REQUIRED": "FAILURE"}[settlement]
                projection.setdefault("outcomes", {})[action] = {
                    "kind": kind, "fingerprint": settlement + ":" + observation,
                    "method": binding["method"], "condition": binding["condition"],
                    "evidence": continuation["evidence_url"], "revision": continuation["source_sha"],
                }
            plan = gate.plan_goal_actions(state, projection, live=live)
        except (ValueError, TypeError, KeyError) as exc:
            # Invalid projection cannot commit a partial current reconciliation.
            result["goal_plan_error"] = str(exc)
            result["turn_state"] = original
            result["receipt_only"] = True
        else:
            result["goal_plan"] = plan
            # Reopen only scoped observations; original evidence is retained.
            if plan["reopen_completed_actions"]:
                state["completed_actions"] = [name for name in state.get("completed_actions", [])
                                              if name not in plan["reopen_completed_actions"]]
            ready = plan["ready_actions"]
            result["next_independent_action"] = ready[0] if ready else None
            if functional_repair:
                # The original receipt remains available separately. Refill
                # independent work or replan the failed functional operation;
                # never re-poll this already verified terminal receipt.
                result["next_tool_action"] = (ready[0] if ready else "REPLAN_GOAL_ACTIONS")
            elif settlement in ("IN_FLIGHT", "RECOVERY_COMPLETED", "EFFECT_VERIFIED"):
                advice = plan["next_action"]
                if (settlement == "IN_FLIGHT" and advice == "RECOVER_PENDING_RESULTS"
                        and not ready):
                    advice = "POLL_EXISTING_RUN"
                result["next_tool_action"] = advice
            elif ready and settlement in ("REPAIR_REQUIRED", "RESULT_UNRESOLVED", "AWAIT_ACCEPTANCE"):
                # Receipt investigation stays separately actionable under
                # receipt_next_action. Do not let it overwrite the scoped
                # Planner's independent, resource-admitted next operation.
                # Preserve pending/blocked identities and original acceptance.
                result["next_tool_action"] = plan["next_action"]
            else:
                result["next_tool_action"] = next_result

    return result


def resume(checkpoint, api=api_read, host_output_zip=None, private_output_run_id=None,
           recover_private_output=False, *, turn_state=None, goal=None):
    """Measure the actual bounded receipt recovery, not the entire GPT mission."""
    started = time.monotonic()
    api_calls = 0
    private_calls = 0
    def observed_api(path):
        nonlocal api_calls
        api_calls += 1
        return api(path)
    def observed_private_run(argv, *args, **kwargs):
        nonlocal private_calls
        if isinstance(argv, (list, tuple)) and list(argv[:2]) == ["gh", "api"]:
            private_calls += 1
        return subprocess.run(argv, *args, **kwargs)
    def observed_private_output(*args):
        return private_host_output(*args, run=observed_private_run)
    result = _resume_original(checkpoint, observed_api, host_output_zip,
        private_output_run_id, recover_private_output, turn_state=turn_state, goal=goal,
        private_output=observed_private_output)
    result["receipt_measurement"] = {
        "scope": "CORRELATED_RESUME_CALL_ONLY",
        "github_api_calls": api_calls,
        "elapsed_seconds": time.monotonic() - started,
        "private_artifact_api_calls": private_calls,
        "mission_elapsed_seconds": None,
        "mission_tool_roundtrips": None,
        "master_interventions": None,
        "model": None, "load_band": None, "cost": None,
    }
    return result


def _resume_original(checkpoint, api, host_output_zip, private_output_run_id,
                     recover_private_output, *, turn_state, goal, private_output):
    if type(recover_private_output) is not bool:
        raise ValueError("PRIVATE_RECOVERY_FLAG_INVALID")
    if sum((host_output_zip is not None, private_output_run_id is not None,
            recover_private_output)) > 1:
        raise ValueError("HOST_OUTPUT_INPUTS_MUTUALLY_EXCLUSIVE")
    if private_output_run_id is not None:
        if type(private_output_run_id) is not int or private_output_run_id <= 0:
            raise ValueError("PRIVATE_RUN_ID_INVALID")
    if not isinstance(checkpoint, dict) or checkpoint.get("schema") != "gace.chat.cu.handoff.v1":
        raise ValueError("INVALID_CHECKPOINT_SCHEMA")
    run_id = checkpoint.get("run_id")
    source_sha = checkpoint.get("source_sha")
    request_id = checkpoint.get("request_id")
    url = checkpoint.get("next_tool_target")
    matched = RUN_URL.fullmatch(url) if isinstance(url, str) else None
    if not matched or type(run_id) is not int or int(matched.group(2)) != run_id:
        raise ValueError("RUN_TARGET_MISMATCH")
    repository = matched.group(1)
    if repository != checkpoint.get("repository"):
        raise ValueError("REPOSITORY_MISMATCH")
    if goal is not None and turn_state is None:
        raise ValueError("GOAL_PLAN_REQUIRES_TURN_STATE")
    pending_context = (_pending_turn_context(checkpoint, turn_state)
                       if turn_state is not None else None)
    # The next Tool action is an actual fresh call, never simply a string recommendation.
    current = api(f"repos/{repository}/actions/runs/{run_id}")
    if current.get("head_sha") != source_sha or not isinstance(source_sha, str):
        raise ValueError("STALE_OR_WRONG_SOURCE_SHA")
    if checkpoint.get("next_action") not in (
        "RECHECK_EXISTING_RUN_AND_HOST_RESULT", "RECOVER_HOST_LEDGER_PAYLOAD",
        "RECHECK_ACCEPTANCE_AND_EXECUTE_NEXT_TOOL",
    ):
        raise ValueError("UNSUPPORTED_ACTION")
    status = current.get("status")
    conclusion = current.get("conclusion")
    # Distinguish an actual correlated Host-stage failure from an unrelated
    # Workflow failure. Result artifact is already matched by Run and request,
    # and the exact failing Job step must also corroborate that classification.
    host_failure_step = None
    host_observation = checkpoint.get("observation")
    inspect_host_step = (
        status == "completed" and conclusion == "failure"
        and host_observation in {
            "HOST_SOURCE_SHA_MISMATCH", "HOST_OPERATION_FAILED",
            "HOST_OPERATION_RETRYABLE", "HOST_RESULT_NOT_RETURNED",
            "HOST_SOURCE_CONTEXT_STALE", "HOST_SOURCE_CONTEXT_INVALID"}
        and (checkpoint.get("result_verified") is True
             or host_observation == "HOST_RESULT_NOT_RETURNED")
    )
    if inspect_host_step:
        # GitHub may return more than 100 Jobs (including unrelated matrix Jobs).
        # Read every stable page and refuse duplicate/partial ID collections before
        # attributing an Actions failure to the Host.
        jobs = paginated_list(
            f"repos/{repository}/actions/runs/{run_id}/jobs?per_page=100",
            "jobs", api)
        # Only the original common Host execution Job may classify a correlated
        # Host error. An identically named step in unrelated Jobs is not evidence.
        host_jobs = [job for job in jobs
                     if job.get("name") == "live-dogfood"]
        if len(host_jobs) == 1:
            for step in host_jobs[0].get("steps") or []:
                if (isinstance(step, dict) and step.get("conclusion") == "failure"
                        and step.get("name") == "Bounded Host result return (request id correlated)"):
                    host_failure_step = step["name"]
                    break
    sha_mismatch = (
        host_failure_step is not None and host_observation == "HOST_SOURCE_SHA_MISMATCH"
        and checkpoint.get("result_verified") is True
        and isinstance(checkpoint.get("host_sha"), str)
        and re.fullmatch(r"[a-f0-9]{40}", checkpoint["host_sha"])
        and isinstance(checkpoint.get("expected_sha"), str)
        and re.fullmatch(r"[a-f0-9]{40}", checkpoint["expected_sha"])
        and checkpoint["host_sha"] != checkpoint["expected_sha"]
        and type(checkpoint.get("exit_code")) is int
        and checkpoint["exit_code"] != 0
    )
    correlated_failure = (
        host_failure_step is not None and host_observation == "HOST_OPERATION_FAILED"
        and checkpoint.get("result_verified") is True
        and type(checkpoint.get("exit_code")) is int and checkpoint["exit_code"] != 0
    )
    correlated_retry = (
        host_failure_step is not None and host_observation == "HOST_OPERATION_RETRYABLE"
        and checkpoint.get("result_verified") is True
    )
    correlated_source_context = (
        host_failure_step is not None
        and host_observation in ("HOST_SOURCE_CONTEXT_STALE", "HOST_SOURCE_CONTEXT_INVALID")
        and checkpoint.get("result_verified") is True
        and checkpoint.get("diagnostic_hint") in {
            "CHAT_SOURCE_SHA_MISMATCH", "CHAT_SOURCE_ROOT_MISMATCH",
            "CHAT_SOURCE_WORKDIR_MISSING", "CHAT_SOURCE_GIT_UNAVAILABLE",
            "CHAT_SOURCE_SHA_UNAVAILABLE", "CHAT_SOURCE_REQUIRED_FILE_MISSING",
            "CHAT_SOURCE_DIRTY_WORKTREE"}
        and type(checkpoint.get("exit_code")) is int
        and checkpoint["exit_code"] in range(70, 77)
        and checkpoint["diagnostic_hint"] == {
            70: "CHAT_SOURCE_WORKDIR_MISSING",
            71: "CHAT_SOURCE_GIT_UNAVAILABLE",
            72: "CHAT_SOURCE_ROOT_MISMATCH",
            73: "CHAT_SOURCE_SHA_UNAVAILABLE",
            74: "CHAT_SOURCE_SHA_MISMATCH",
            75: "CHAT_SOURCE_REQUIRED_FILE_MISSING",
            76: "CHAT_SOURCE_DIRTY_WORKTREE",
        }.get(checkpoint["exit_code"])
        and (host_observation == "HOST_SOURCE_CONTEXT_STALE") == (checkpoint["exit_code"] == 74)
    )
    correlated_missing = (
        host_failure_step is not None and host_observation == "HOST_RESULT_NOT_RETURNED"
        and checkpoint.get("result_verified") is False
    )
    late_receipt = None
    if correlated_missing:
        late_receipt = recover_late_receipt(checkpoint, current, jobs, api)
        if late_receipt:
            # Keep the original immutable Actions failure visible. Only the
            # independent Host outcome and stream metadata are recovered.
            checkpoint = {**checkpoint, **late_receipt}
    late_success = late_receipt is not None and late_receipt["exit_code"] == 0
    late_failure = (late_receipt is not None and late_receipt["observation"] == "HOST_OPERATION_FAILED"
                    and late_receipt["exit_code"] != 0)
    # Recover the original payload only after its operation provenance is
    # established. An unrelated CI failure, missing result or invalid source
    # remains ineligible. Never re-execute the original Host request.
    proof = None
    private_artifact = None
    if host_output_zip is not None or private_output_run_id is not None or recover_private_output:
        if status != "completed" or (conclusion != "success" and not (correlated_failure or late_success or late_failure)):
            raise ValueError("HOST_OUTPUT_RUN_NOT_SUCCESS")
        if host_output_zip is not None:
            proof = verified_output_evidence(
                checkpoint, host_output_zip, correlated_failure=correlated_failure or late_failure)
        else:
            _validate_output_state(checkpoint, correlated_failure=correlated_failure or late_failure)
            with private_output(private_output_run_id, request_id,
                                checkpoint.get("stream_metadata")) as (_, recovered):
                proof = {key: recovered[key] for key in ("request_id", "streams", "output_complete")}
                private_artifact = {key: recovered[key] for key in (
                    "repository", "run_id", "artifact_id", "source_sha")}
    recover_failed_payload = False
    if correlated_failure and proof is None:
        try:
            _validate_output_state(checkpoint, correlated_failure=True)
            validate_expected_streams(checkpoint.get("stream_metadata"))
            recover_failed_payload = True
        except ValueError:
            # Preserve the actual failure classification when the original
            # stream metadata is incomplete or source output was truncated.
            pass
    if status != "completed":
        observed = "RUN_NOT_FINISHED"
    elif sha_mismatch:
        observed = "CORRELATED_HOST_SHA_MISMATCH"
    elif correlated_source_context:
        observed = ("CORRELATED_SOURCE_CONTEXT_STALE"
                    if host_observation == "HOST_SOURCE_CONTEXT_STALE"
                    else "CORRELATED_SOURCE_CONTEXT_INVALID")
    elif correlated_failure:
        observed = "CORRELATED_HOST_OPERATION_FAILED"
    elif correlated_retry:
        observed = "CORRELATED_HOST_RETRYABLE"
    elif late_success:
        observed = "CORRELATED_LATE_HOST_SUCCESS"
    elif late_receipt is not None:
        observed = "CORRELATED_LATE_HOST_FAILURE"
    elif correlated_missing:
        observed = "CORRELATED_HOST_RESULT_MISSING"
    elif conclusion != "success":
        observed = "RUN_FAILED_OR_INCOMPLETE"
    elif checkpoint.get("result_verified") is not True:
        observed = "HOST_RESULT_UNVERIFIED"
    elif proof is None:
        observed = "HOST_LEDGER_RECOVERY_REQUIRED"
    else:
        observed = "READY_FOR_ACCEPTANCE_VERIFICATION"
    continuation = {
        "schema": "gace.chat.cu.continuation.v1",
        "cu_issue_url": checkpoint.get("cu_issue_url"),
        "repository": repository, "run_id": run_id, "request_id": request_id,
        "source_sha": source_sha, "readback_status": status,
        "readback_conclusion": conclusion, "observation": observed,
        "next_action": {
            "RUN_NOT_FINISHED": "POLL_EXISTING_RUN",
            "RUN_FAILED_OR_INCOMPLETE": "READ_RUN_FAILURE_LOGS",
            "CORRELATED_HOST_SHA_MISMATCH": "RECHECK_REGISTERED_TARGET_REPO_SHA_AND_REPLAN_HOST_REQUEST",
            "CORRELATED_SOURCE_CONTEXT_STALE": "REFRESH_TARGET_PR_HEAD_AND_REPLAN_EXISTING_WORKTREE",
            "CORRELATED_SOURCE_CONTEXT_INVALID": "CHECK_TARGET_WORKTREE_AND_REQUIRED_FILES",
            "CORRELATED_HOST_OPERATION_FAILED": (
                "RECOVER_HOST_LEDGER_PAYLOAD" if recover_failed_payload else
                "INSPECT_CORRELATED_HOST_FAILURE_AND_REPLAN"),
            "CORRELATED_HOST_RETRYABLE": "TRACE_EXISTING_DELIVERY_AND_RESULT_SINK",
            "CORRELATED_HOST_RESULT_MISSING": "TRACE_ORIGINAL_REQUEST_AND_RESULT_SINK",
            "CORRELATED_LATE_HOST_SUCCESS": "VERIFY_CU_ACCEPTANCE" if proof else "RECOVER_HOST_LEDGER_PAYLOAD",
            "CORRELATED_LATE_HOST_FAILURE": "INSPECT_CORRELATED_HOST_FAILURE_AND_REPLAN",
            "HOST_RESULT_UNVERIFIED": "RECHECK_HOST_OBSERVATION",
            "HOST_LEDGER_RECOVERY_REQUIRED": "RECOVER_HOST_LEDGER_PAYLOAD",
            "READY_FOR_ACCEPTANCE_VERIFICATION": "VERIFY_CU_ACCEPTANCE",
        }[observed],
        "evidence_url": url,
        "verified_host_output": proof,
        "private_output_artifact": private_artifact,
        "host_failure_step": host_failure_step,
        "late_host_receipt": late_receipt,
        "observed_host_sha": checkpoint.get("host_sha") if sha_mismatch else None,
        "stale_expected_host_sha": checkpoint.get("expected_sha") if sha_mismatch else None,
    }
    if pending_context is not None:
        continuation["pending_reconciliation"] = _reconcile_pending_turn(
            pending_context, continuation, goal)
    return continuation


def persist_receipt(path, payload):
    """Write small safe continuation evidence atomically for existing Artifact upload."""
    destination = Path(path)
    if destination.is_symlink():
        raise ValueError("RECEIPT_SYMLINK_DENIED")
    if not isinstance(payload, dict) or "continuation" not in payload:
        raise ValueError("RECEIPT_INVALID")
    destination.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    if len(encoded.encode("utf-8")) > 32768:
        raise ValueError("RECEIPT_TOO_LARGE")
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=destination.parent, delete=False) as tmp:
        tmp.write(encoded)
        staged = Path(tmp.name)
    staged.replace(destination)


def assess_diagnostic_context(context, continuation):
    """Distinguish evidence from hypotheses without overriding Host observations."""
    if not isinstance(context, dict) or not isinstance(continuation, dict):
        raise ValueError("DIAGNOSTIC_CONTEXT_INVALID")
    symptom = context.get("symptom")
    hypotheses = context.get("hypotheses", [])
    if not isinstance(symptom, str) or not symptom.strip() or not isinstance(hypotheses, list):
        raise ValueError("DIAGNOSTIC_CONTEXT_INVALID")
    if len(hypotheses) > 16:
        raise ValueError("DIAGNOSTIC_CONTEXT_TOO_LARGE")
    checked = []
    for item in hypotheses:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"].strip():
            raise ValueError("DIAGNOSTIC_HYPOTHESIS_INVALID")
        proof = item.get("evidence_url")
        refutation = item.get("refutation_url")
        for url in (proof, refutation):
            if url is not None and (not isinstance(url, str) or not re.fullmatch(
                r"https://github[.]com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/(?:issues/[1-9][0-9]*(?:#issuecomment-[1-9][0-9]*)?|actions/runs/[1-9][0-9]*|commit/[a-f0-9]{40}|pull/[1-9][0-9]*)", url
            )):
                raise ValueError("DIAGNOSTIC_EVIDENCE_URL_INVALID")
        repeated = item.get("previous_attempt_failed") is True
        status = ("REFUTED" if refutation else
                  "REVIEW_BEFORE_REPEAT" if repeated else
                  "EVIDENCE_REFERENCED_NOT_CAUSE_PROVEN" if proof else "HYPOTHESIS_ONLY")
        checked.append({"id": item["id"], "status": status,
                        "evidence_url": proof, "refutation_url": refutation})
    return {"symptom": symptom, "hypotheses": checked,
            "observed_action": continuation.get("next_action"),
            "action_authority": "FRESH_GITHUB_HOST_EVIDENCE_NOT_DIAGNOSTIC_TEXT",
            "causal_claim_verified": False}



CU445_CURRENT = "https://github.com/G-ACE-inc/server-core/issues/445"


def deliver_cu445_native_original(continuation, goal_identity, exchange):
    """Connect the existing recovery caller to the same native operation."""
    if continuation.get("cu_issue_url") != CU445_CURRENT:
        raise ValueError("CU445_CONTINUATION_SCOPE_MISMATCH")
    rid = continuation.get("request_id")
    if not isinstance(rid, str) or not rid.strip():
        raise ValueError("CU445_ORIGINAL_IDENTITY_MISMATCH")
    status = exchange({"goal_identity": goal_identity}, "status")
    if status.get("goal_identity") != goal_identity:
        raise ValueError("CU445_NATIVE_GOAL_MISMATCH")
    native = status["native_work"]
    matches = [p for p in native["work"] if isinstance(p, dict)
               and p.get("host_request_id") == rid
               and p.get("stage") == "RECOVER_ORIGINAL_HOST_RESULT"]
    saved = [p for p in native.get("reconcile_candidates", []) if isinstance(p, dict)
             and p.get("stage") == "RECONCILE_EXISTING_CANDIDATE"
             and status.get("host_progress", {}).get(p.get("action"), {}).get("request_id") == rid]
    if len(matches) + len(saved) > 1:
        raise ValueError("CU445_AMBIGUOUS_ORIGINAL_OPERATION")
    proof = continuation.get("verified_host_output") or {}
    if (not (matches or saved) or not proof.get("output_complete")
            or proof.get("request_id") != rid):
        return {"submitted": False, "native_result": status}
    if saved:
        packet = saved[0]
        identity = packet.get("candidate_identity", {})
        action = packet.get("action")
        if (set(packet) != {"action", "stage", "snapshot_revision", "candidate_identity"}
                or set(identity) != {"goal_identity", "operation_id", "action_digest"}
                or identity.get("goal_identity") != goal_identity
                or not isinstance(identity.get("operation_id"), str) or not identity["operation_id"]
                or not isinstance(identity.get("action_digest"), str) or not identity["action_digest"]
                or status.get("pending_actions", {}).get(action) != identity["operation_id"]
                or type(packet.get("snapshot_revision")) is not int
                or packet["snapshot_revision"] != status.get("snapshot_revision")
                or native.get("snapshot_revision") != packet["snapshot_revision"]):
            raise ValueError("CU445_ORIGINAL_IDENTITY_MISMATCH")
        cursor = native["progress_cursor"]
        result, _ = _exchange_cu445_with_recovery(
            exchange, {"goal_identity": goal_identity, "cursor": cursor,
                       "work_command": packet}, "resume-existing")
        if result.get("goal_identity") != goal_identity:
            raise ValueError("CU445_NATIVE_RESULT_GOAL_MISMATCH")
        # The active-only CLI may omit a just-completed operation from
        # evidence_refs while returning its exact terminal event for this
        # cursor. Both projections use the same durable Runtime observation.
        originals = [*result.get("evidence_refs", []),
                     *(row.get("result") for row in result.get("native_work", {}).get("returned_events", [])
                       if isinstance(row, dict))]
        terminal = any(isinstance(row, dict) and row.get("action") == action
                       and row.get("operation_id") == identity["operation_id"]
                       and row.get("kind") in ("OBSERVED", "FAILED") for row in originals)
        return {"submitted": False, "reconciled": terminal and
                result.get("pending_actions", {}).get(action) != identity["operation_id"], "native_result": result}
    packet = matches[0]
    identity = packet["candidate_identity"]
    if identity.get("goal_identity") != goal_identity or identity.get("operation_id") != packet.get("operation_id"):
        raise ValueError("CU445_ORIGINAL_IDENTITY_MISMATCH")
    candidate = {**identity, "result": {"commit_sha": continuation["source_sha"],
                                       "run_id": continuation["run_id"]}}
    cursor = native["progress_cursor"]
    result, lost = _exchange_cu445_with_recovery(
        exchange, {"goal_identity": goal_identity, "cursor": cursor,
                   "candidates": {packet["action"]: candidate}}, "resume-existing")
    if result.get("goal_identity") != goal_identity:
        raise ValueError("CU445_NATIVE_RESULT_GOAL_MISMATCH")
    native = result.get("native_work", {})
    action = packet["action"]
    records = [r for r in result.get("evidence_refs", []) if isinstance(r, dict)]
    records.extend(event.get("result") for event in native.get("returned_events", [])
                   if isinstance(event, dict))
    verified = any(isinstance(r, dict) and (r.get("action"), r.get("operation_id")) ==
                   (action, identity["operation_id"]) and r.get("kind") in ("OBSERVED", "FAILED")
                   for r in records)
    pending = any(isinstance(r, dict) and r.get("action") == action and
                  r.get("stage") == "RECONCILE_EXISTING_CANDIDATE" and r.get("candidate_identity") == identity
                  for r in native.get("reconcile_candidates", []))
    answer = {"submitted": bool(verified or pending), "native_result": result}
    return dict(answer, submission_response_lost=True) if lost else answer



def _cu445_native_return(returned, goal_identity):
    status = returned.get("status", returned) if isinstance(returned, dict) else {}
    native = status.get("native_work")
    if (status.get("goal_identity") != goal_identity
            or not isinstance(native, dict) or native.get("goal_identity") != goal_identity
            or type(status.get("snapshot_revision")) is not int
            or native.get("snapshot_revision") != status["snapshot_revision"]):
        raise ValueError("CU445_NATIVE_RETURN_SCOPE_INVALID")
    return returned


class _OwnerNativeRejection(ValueError):
    """Actual structured owner CLI result, not a guessed admission outcome."""
    def __init__(self, result):
        super().__init__("CU445_OWNER_NATIVE_EXCHANGE_UNRESOLVED")
        self.result = result


def cu445_native_exchange(context, *, owner_context=None, owner_expected_head=None):
    """Reuse the existing isolated CLI or the authenticated owner maintenance.

    Owner authority comes only from the in-process existing maintenance
    caller, never from the context JSON, envelope, CLI flag or candidate.
    Both paths preserve the original Runtime and its independent checks.
    """
    import os
    import sys
    if owner_context is not None:
        goal = getattr(owner_context, "goal_identity", None)
        if (not isinstance(goal, str) or not re.fullmatch(r"[a-f0-9]{64}", goal)
                or context != {"goal_identity": goal}
                or not isinstance(owner_expected_head, str)
                or not re.fullmatch(r"[a-f0-9]{40}", owner_expected_head)):
            raise ValueError("CU445_OWNER_NATIVE_CONTEXT_INVALID")
        # The existing trusted owner maintenance is already loaded by its
        # actual caller. Never import an envelope-selected module or start
        # the owner from an ordinary CHAT subprocess.
        maintenance = sys.modules.get("servercore_dev_job_host_bootstrap")
        provider = Path(__file__).resolve().parent.parent
        source = provider / "scripts/servercore_dev_job_host_bootstrap.py"
        caller = provider / "scripts/chat_cu_continuation.py"
        if (maintenance is None or getattr(maintenance, "ROOT", None) != provider
                or not getattr(maintenance, "__file__", None)
                or Path(maintenance.__file__).resolve() != source
                or source.resolve(strict=True) != source or caller.resolve(strict=True) != caller):
            raise ValueError("CU445_OWNER_MAINTENANCE_UNAVAILABLE")
        maintenance.preflight(owner_expected_head)
        for path in (source, caller):
            if maintenance.git("show", "HEAD:" + str(path.relative_to(provider)), raw=True) != path.read_text(encoding="utf-8"):
                raise ValueError("CU445_OWNER_NATIVE_SOURCE_UNVERIFIED")

        def owner_exchange(envelope, operation):
            if (not isinstance(envelope, dict) or envelope.get("goal_identity") != goal
                    or set(envelope) - {"goal_identity", "cursor", "candidates", "work_command"}
                    or operation not in ("status", "resume-existing")
                    or (operation == "status" and set(envelope) & {"candidates", "work_command"})):
                raise ValueError("CU445_NATIVE_ENVELOPE_INVALID")
            if operation == "status":
                composed = maintenance.compose_registered_owner(owner_expected_head, owner_context)
                args = ["status"]
                if envelope.get("cursor") is not None:
                    args = ["--progress-cursor", json.dumps(envelope["cursor"], allow_nan=False), *args]
                delivery = maintenance.launch_registered_owner(owner_expected_head, **composed, argv=args)
            else:
                # The existing owner-run main rechecks the actual admission,
                # supplies the original capabilities and invokes run_owner_operation.
                # Only the one native work envelope is substituted; no authority
                # is copied out to the JSON caller or constructed here.
                class ExistingSession:
                    def __getattr__(self, name):
                        return getattr(owner_context, name)
                    goal_identity = goal
                    cursor = envelope.get("cursor")
                    candidates = envelope.get("candidates")
                    work_command = envelope.get("work_command")
                    owner_control = None
                    consume_work = None
                results = []
                code = maintenance.main(["--expected-head", owner_expected_head, "--owner-run"],
                                        owner_context=ExistingSession(), result_sink=results.append)
                if len(results) != 1:
                    raise ValueError("CU445_OWNER_NATIVE_EXCHANGE_UNRESOLVED")
                delivery = results[0]
                # Owner main returns the exact result sink and its exit code.
                # Preserve only a correlated structured rejection, never turn
                # an admission error without a result into a retryable error.
                if (code == 1 and isinstance(delivery, dict)
                        and set(delivery) == {"exit_code", "result"}
                        and type(delivery["exit_code"]) is int and delivery["exit_code"] == 1
                        and isinstance(delivery["result"], dict)):
                    raise _OwnerNativeRejection(delivery["result"])
                if code != 0:
                    raise ValueError("CU445_OWNER_NATIVE_EXCHANGE_UNRESOLVED")
            if not isinstance(delivery, dict) or delivery.get("exit_code") != 0:
                raise ValueError("CU445_OWNER_NATIVE_EXCHANGE_UNRESOLVED")
            return _cu445_native_return(delivery.get("result"), goal)
        return owner_exchange
    if owner_expected_head is not None:
        raise ValueError("CU445_OWNER_NATIVE_CONTEXT_INVALID")
    if (not isinstance(context, dict)
            or set(context) not in ({"candidate_root", "candidate_sha", "isolated_dir", "goal_identity"},
                                    {"candidate_root", "candidate_sha", "isolated_dir", "goal_identity", "adopted_source_root"})
            or not all(isinstance(v, str) and v for v in context.values())
            or not re.fullmatch(r"[a-f0-9]{40}", context["candidate_sha"])
            or not re.fullmatch(r"[a-f0-9]{64}", context["goal_identity"])):
        raise ValueError("CU445_NATIVE_CONTEXT_INVALID")
    context = dict(context)
    root = Path(context["candidate_root"])
    state = Path(context["isolated_dir"])
    if (not root.is_absolute() or root.resolve(strict=True) != root
            or not state.is_absolute() or state.resolve(strict=True) != state):
        raise ValueError("CU445_NATIVE_CONTEXT_PATH_INVALID")
    def git(directory, *args):
        return subprocess.check_output(["git", "-C", str(directory), *args], text=True, timeout=15).strip()
    provider = Path(__file__).resolve().parent.parent
    common = Path(git(provider, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
    def exact_checkout(path, sha):
        try:
            return (path.resolve(strict=True) == path and common.parent in path.parents
                    and Path(git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve() == common
                    and Path(git(path, "rev-parse", "--show-toplevel")).resolve() == path
                    and git(path, "rev-parse", "HEAD") == sha
                    and not git(path, "status", "--porcelain", "--untracked-files=all"))
        except (OSError, subprocess.SubprocessError):
            return False

    if not exact_checkout(root, context["candidate_sha"]):
        raise ValueError("CU445_CANDIDATE_NOT_EXACT_CLEAN_WORKTREE")
    marker = state/".cu40-next-test-only"
    if ((Path.home()/".local/state").resolve() not in state.parents or
            state.stat().st_uid != os.getuid() or state.stat().st_mode & 0o077
            or not marker.is_file() or marker.is_symlink()):
        raise ValueError("CU445_ISOLATED_STATE_REQUIRED")
    script = root/"scripts/cu40_next_cli.py"
    manifest = root/"operations/cu40-next-adopted-source-manifest.json"
    for path in (script, manifest):
        if path.is_symlink() or not path.is_file():
            raise ValueError("CU445_NATIVE_SOURCE_MISSING")
        git(root, "ls-files", "--error-unmatch", str(path.relative_to(root)))
    adopted = root
    pin = None
    if "adopted_source_root" in context:
        adopted = Path(context["adopted_source_root"])
        pin = json.loads(manifest.read_text(encoding="utf-8"))["source_revision"]
        if not adopted.is_absolute() or not exact_checkout(adopted, pin):
            raise ValueError("CU445_ADOPTED_SOURCE_NOT_EXACT_CLEAN_WORKTREE")
    def exchange(envelope, operation):
        if (not isinstance(envelope, dict) or envelope.get("goal_identity") != context["goal_identity"]
                or set(envelope) - {"goal_identity", "cursor", "candidates", "work_command"}
                or operation not in ("status", "resume-existing")
                or (operation == "status" and set(envelope) & {"candidates", "work_command"})):
            raise ValueError("CU445_NATIVE_ENVELOPE_INVALID")
        # Validate the captured revisions at the actual child invocation boundary,
        # including reuse by original-result delivery and status recovery.
        if not exact_checkout(root, context["candidate_sha"]):
            raise ValueError("CU445_CANDIDATE_NOT_EXACT_CLEAN_WORKTREE")
        if pin is not None and not exact_checkout(adopted, pin):
            raise ValueError("CU445_ADOPTED_SOURCE_NOT_EXACT_CLEAN_WORKTREE")
        result = subprocess.run([sys.executable, "-B", str(script), "--isolated-dir", str(state),
                                 "--source-root", str(adopted), "--manifest", str(manifest),
                                 "--live-read-only", "--active-only", "--native-exchange", "-", operation],
                                input=json.dumps(envelope, allow_nan=False), text=True, capture_output=True,
                                check=True, timeout=90, cwd=root)
        returned = json.loads(result.stdout)
        return _cu445_native_return(returned, context["goal_identity"])
    return exchange


def run_cu445_native_original(context, continuation, *, owner_context=None, owner_expected_head=None):
    exchange = cu445_native_exchange(context, owner_context=owner_context, owner_expected_head=owner_expected_head)
    started = time.monotonic()
    calls = {"status": 0, "resume-existing": 0}
    def observed(envelope, operation):
        calls[operation] += 1
        return exchange(envelope, operation)
    result = deliver_cu445_native_original(continuation, context["goal_identity"], observed)
    result["receipt_measurement"] = {
        "scope": "NATIVE_ORIGINAL_DELIVERY_ONLY",
        "elapsed_seconds": time.monotonic() - started,
        "native_status_calls": calls["status"],
        "native_resume_calls": calls["resume-existing"],
        "mission_elapsed_seconds": None,
        "mission_tool_roundtrips": None,
        "master_interventions": None,
        "model": None, "load_band": None, "cost": None,
    }
    return result


def _cu445_translated_operation(envelope):
    """Correlate the translated CLI rejection to the exact requested envelope."""
    candidates = envelope.get("candidates")
    command = envelope.get("work_command")
    if candidates is not None:
        return "submit-current" if command is None else None
    if command is None:
        return "resume-existing"
    if not isinstance(command, dict):
        return None
    if command.get("operation") == "replan":
        proposal = command.get("proposal")
        keys = set(proposal) if isinstance(proposal, dict) else set()
        if keys == {"replaced_action", "replacement_name", "replacement", "reason", "evidence"}:
            return "replan-dependency"
        if {"add_actions", "retire_actions", "reason", "evidence"} <= keys:
            return "replan"
        return None
    stage = command.get("stage")
    if stage == "CLAIM_BEFORE_WORK":
        return "claim-gpt"
    if stage == "RECONCILE_EXISTING_CANDIDATE":
        return "reconcile"
    if stage == "ADVANCE_AUTHORIZED_HOST":
        return "advance"
    if stage in ("PREPARE_HOST_BEFORE_SEND", "REPREPARE_HOST_BEFORE_SEND", "INSPECT_HOST_CONTRACT_BEFORE_REPREPARE"):
        return "prepare-host"
    return None


def execute_cu445_native_caller(context, envelope, operation, connect=cu445_native_exchange, *,
                                owner_context=None, owner_expected_head=None, progress_sink=None):
    """The actual GPT caller supplies one returned packet or real Tool result.

    No automatic submission of a guessed result; the same Runtime returns
    the independently observed outcome and next eligible work. Reconnecting
    with status never replays a previously submitted operation.
    """
    if progress_sink is not None and not callable(progress_sink):
        raise ValueError("CU445_NATIVE_PROGRESS_SINK_INVALID")
    if not isinstance(context, dict) or not isinstance(envelope, dict):
        raise ValueError("CU445_NATIVE_ENVELOPE_INVALID")
    if (envelope.get("goal_identity") != context.get("goal_identity")
            or set(envelope) - {"goal_identity", "cursor", "candidates", "work_command"}
            or operation not in ("status", "resume-existing")
            or (operation == "status" and set(envelope) & {"candidates", "work_command"})):
        raise ValueError("CU445_NATIVE_ENVELOPE_INVALID")
    if owner_context is not None or owner_expected_head is not None:
        if connect is not cu445_native_exchange:
            raise ValueError("CU445_OWNER_NATIVE_CONNECT_OVERRIDE_DENIED")
        exchange = cu445_native_exchange(context, owner_context=owner_context,
                                         owner_expected_head=owner_expected_head)
    else:
        exchange = connect(context)
    returned = _exchange_cu445_with_recovery(exchange, envelope, operation)[0]
    return _deliver_cu445_native_progress(returned, context["goal_identity"], progress_sink)


def _deliver_cu445_native_progress(returned, goal_identity, progress_sink):
    """Deliver the verified existing native work without replaying its effect."""
    if progress_sink is None:
        return returned
    _cu445_native_return(returned, goal_identity)
    status = returned.get("status", returned)
    try:
        progress_sink(deepcopy(status["native_work"]))
    except Exception:
        # A presentation failure must not erase a durable operation or cursor.
        return {**returned, "native_progress_delivery": {
            "state": "FAILED", "replayed": False,
            "snapshot_revision": status["native_work"]["snapshot_revision"]}}
    return returned


def _projection_rejection(rejection, operation, owner_current):
    """Recognize only the existing CLI's bounded durable-projection result."""
    return (isinstance(rejection, dict)
            and set(rejection) == {"operation", "error", "owner_current", "snapshot_revision",
                                   "pending_actions", "phase", "local_operation_applied",
                                   "verified_complete", "refresh_before_retry"}
            and operation is not None and rejection["operation"] in ("resume-existing", operation)
            and rejection["error"] == "CURRENT_PROJECTION_UNRESOLVED"
            and rejection["owner_current"] == owner_current
            and type(rejection["snapshot_revision"]) is int and rejection["snapshot_revision"] >= 0
            and isinstance(rejection["pending_actions"], dict)
            and rejection["phase"] in ("ACTIVE", "MASTER_PAUSED", "VERIFIED_COMPLETE", "ISOLATED_COMPLETE")
            and type(rejection["local_operation_applied"]) is bool
            and rejection["verified_complete"] is False and rejection["refresh_before_retry"] is True)


def _projection_readback_matches(status, rejection, goal):
    """Do not use an unrelated or older readback as recovery authority."""
    return (isinstance(status, dict) and status.get("goal_identity") == goal
            and status.get("owner_current") == rejection["owner_current"]
            and type(status.get("snapshot_revision")) is int
            and status["snapshot_revision"] >= rejection["snapshot_revision"]
            and (status["snapshot_revision"] != rejection["snapshot_revision"]
                 or (status.get("pending_actions") == rejection["pending_actions"]
                     and status.get("phase") == rejection["phase"])))


def _exchange_cu445_with_recovery(exchange, envelope, operation):
    """Share the existing no-replay recovery across caller and original delivery.

    A stale original-delivery packet can race with independent Runtime work.
    Recover the same Goal/cursor once and let the caller inspect exact evidence.
    """
    try:
        return exchange(envelope, operation), False
    except (TimeoutError, subprocess.TimeoutExpired, subprocess.CalledProcessError, _OwnerNativeRejection) as error:
        if operation == "status":
            raise
        rejection = None
        if isinstance(error, _OwnerNativeRejection):
            rejection = error.result
        elif isinstance(error, subprocess.CalledProcessError):
            # The real child emits a bounded JSON error on stale/CAS rejection.
            # Read current state once; never treat a failure as submission or
            # retry a write. All other safety/admission failures propagate.
            # The existing full pending-action map can legitimately exceed
            # the old 4KiB stale-error limit. Only the exact projection-loss
            # contract may use the larger bounded response.
            if error.returncode != 1 or not isinstance(error.stdout, str) or len(error.stdout.encode("utf-8")) > 65536:
                raise
            try:
                rejection = json.loads(error.stdout)
            except (ValueError, TypeError):
                rejection = None
        projection_pending = _projection_rejection(rejection, _cu445_translated_operation(envelope), CU445_CURRENT)
        if isinstance(error, subprocess.CalledProcessError) and len(error.stdout.encode("utf-8")) > 4096 and not projection_pending:
            raise
        if isinstance(error, (subprocess.CalledProcessError, _OwnerNativeRejection)) and not projection_pending:
            if (not isinstance(rejection, dict)
                    or set(rejection) != {"operation", "error", "verified_complete"}
                    or not isinstance(rejection["operation"], str)
                    or rejection["operation"] not in ("resume-existing", _cu445_translated_operation(envelope))
                    or rejection["error"] not in ("NATIVE_CONSUMER_COMMAND_STALE", "STALE_REVISION", "CAS_CONFLICT")
                    or rejection["verified_complete"] is not False):
                raise
        # A write may have committed before the reply was lost. Read the
        # existing Goal with the original display cursor. Do not replay any
        # candidate, claim, replan or advance.
        reconnect = {"goal_identity": envelope["goal_identity"]}
        if envelope.get("cursor") is not None:
            reconnect["cursor"] = envelope["cursor"]
        current = exchange(reconnect, "status")
        if projection_pending:
            _cu445_native_return(current, envelope["goal_identity"])
            if not _projection_readback_matches(current, rejection, envelope["goal_identity"]):
                raise error
            # Repair using the existing admitted resume entry, never replay
            # the failed claim, submitted candidate or original Tool effect.
            # A stopped Goal is not automatically resumed.
            if current.get("phase") == "ACTIVE":
                current = exchange(reconnect, "resume-existing")
                _cu445_native_return(current, envelope["goal_identity"])
                if not _projection_readback_matches(current, rejection, envelope["goal_identity"]):
                    raise error
            return {**current, "native_recovery": {"original_error": rejection["error"],
                    "original_operation": rejection["operation"], "replayed": False}}, False
        if rejection is not None:
            return {**current, "native_recovery": {"original_error": rejection["error"],
                    "original_operation": rejection["operation"], "replayed": False}}, False
        return current, True



def cu445_host_delivery_original(result, api=api_read):
    """Emit the existing T17 per-Host input from a real continuation receipt.

    This is a producer output, not a T17 acceptance or authorization. The
    existing owner evaluator must still independently verify both Host rows,
    exact candidate CI, and the unchanged legacy originals.
    """
    import base64
    from hashlib import sha1, sha256
    c = result["continuation"]
    cp = result["checkpoint"]
    proof = c.get("verified_host_output") or {}
    if (c.get("cu_issue_url") != CU445_CURRENT or c.get("repository") != "G-ACE-inc/server-core"
            or c.get("observation") != "READY_FOR_ACCEPTANCE_VERIFICATION"
            or cp.get("result_verified") is not True or cp.get("exit_code") != 0
            or proof.get("output_complete") is not True
            or proof.get("request_id") != c.get("request_id")):
        return None
    repo = c["repository"]
    rid, rev, run_id = c["request_id"], c["source_sha"], c["run_id"]
    if (not re.fullmatch(r"req_[a-f0-9]{24}", rid) or not re.fullmatch(r"[a-f0-9]{40}", rev)
            or type(run_id) is not int or run_id <= 0):
        raise ValueError("CU445_HOST_ORIGINAL_IDENTITY_INVALID")
    path = ".github/chat-host-requests/" + rid + ".json"
    commit = api(f"repos/{repo}/commits/{rev}")
    files = commit.get("files", [])
    if (commit.get("sha") != rev or len(files) != 1 or files[0].get("filename") != path
            or files[0].get("status") != "added"):
        raise ValueError("CU445_HOST_ORIGINAL_REQUEST_COMMIT_MISMATCH")
    blob = files[0]["sha"]
    record = api(f"repos/{repo}/git/blobs/{blob}")
    raw = base64.b64decode("".join(record["content"].split()), validate=True)
    if (record.get("sha") != blob or record.get("encoding") != "base64"
            or sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest() != blob):
        raise ValueError("CU445_HOST_ORIGINAL_REQUEST_BLOB_MISMATCH")
    draft = json.loads(raw)
    if draft["chat_decision_checkpoint"]["scope"]["current"] != CU445_CURRENT:
        raise ValueError("CU445_HOST_ORIGINAL_SCOPE_MISMATCH")
    bounded = draft["bounded_host_request"]
    target = bounded.get("host_target") or "contabo"
    if (target not in ("contabo", "gserver") or bounded.get("command_id") != "host.command"
            or bounded.get("repository") != ("seigo-gace/G-ACEserver" if target == "gserver" else repo)
            or not re.fullmatch(r"[a-f0-9]{40}", bounded.get("repo_sha", ""))):
        raise ValueError("CU445_HOST_ORIGINAL_TARGET_MISMATCH")
    try:
        from scripts.chatgpt_isolated_request_select import prepare_data
    except ModuleNotFoundError:
        from chatgpt_isolated_request_select import prepare_data
    command = prepare_data(draft)["bounded_host_request"]["command"]
    run = api(f"repos/{repo}/actions/runs/{run_id}")
    attempt = run.get("run_attempt")
    if (run.get("id") != run_id or run.get("head_sha") != rev or run.get("status") != "completed"
            or run.get("conclusion") != "success" or type(attempt) is not int or attempt <= 0
            or str(run.get("path", "")).split("@", 1)[0] != ".github/workflows/chatgpt-live-api-verify.yml"):
        raise ValueError("CU445_HOST_ORIGINAL_RUN_MISMATCH")
    jobs = paginated_list(f"repos/{repo}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100", "jobs", api)
    matches = [j for j in jobs if j.get("name") == "live-dogfood"]
    if len(matches) != 1:
        raise ValueError("CU445_HOST_ORIGINAL_JOB_AMBIGUOUS")
    job = matches[0]
    if (job.get("run_id") != run_id or job.get("head_sha") != rev or job.get("run_attempt") != attempt
            or job.get("status") != "completed" or job.get("conclusion") != "success"
            or type(job.get("id")) is not int or job["id"] <= 0):
        raise ValueError("CU445_HOST_ORIGINAL_JOB_MISMATCH")
    return {"target": target, "row": {"request_id": rid, "request_blob": blob, "commit_sha": rev,
            "run_id": run_id, "request_sha256": sha256(raw).hexdigest(),
            "command_sha256": sha256(command.encode()).hexdigest(), "repo_sha": bounded["repo_sha"],
            "run_attempt": attempt, "job_id": job["id"]}}


def return_cu445_native(args, result, *, owner_context=None, owner_expected_head=None, progress_sink=None):
    if args.cu445_native_context is None and owner_context is None:
        return
    if progress_sink is not None and not callable(progress_sink):
        raise ValueError("CU445_NATIVE_PROGRESS_SINK_INVALID")
    if "pending_reconciliation" in result["continuation"]:
        raise ValueError("CU445_COMPETING_LEGACY_PLAN")
    if owner_context is not None:
        if args.cu445_native_context is not None:
            raise ValueError("CU445_OWNER_NATIVE_CONTEXT_INVALID")
        context = {"goal_identity": getattr(owner_context, "goal_identity", None)}
        delivery = run_cu445_native_original(context, result["continuation"], owner_context=owner_context,
                                              owner_expected_head=owner_expected_head)
    else:
        context = json.loads(args.cu445_native_context.read_text(encoding="utf-8"))
        delivery = run_cu445_native_original(context, result["continuation"])
    native = delivery["native_result"]
    try:
        original = cu445_host_delivery_original(result)
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
        original = None
        result["cu445_host_delivery_original_status"] = "ORIGINAL_PRODUCER_UNVERIFIED"
    if original is not None:
        result["cu445_host_delivery_original"] = original
    result["cu445_native_delivery"] = {
        "submitted": delivery["submitted"], "goal_identity": native["goal_identity"],
        "snapshot_revision": native["snapshot_revision"]}
    if "receipt_measurement" in delivery:
        result["cu445_native_delivery"]["receipt_measurement"] = delivery["receipt_measurement"]
    if "reconciled" in delivery:
        result["cu445_native_delivery"]["reconciled"] = delivery["reconciled"]
    if "submission_response_lost" in delivery:
        result["cu445_native_delivery"]["submission_response_lost"] = delivery["submission_response_lost"]
    persist_receipt(args.receipt_json, result)
    # Preserve the correlated Host receipt before invoking presentation code.
    result["cu445_native_delivery"]["native_result"] = _deliver_cu445_native_progress(
        native, context["goal_identity"], progress_sink)


def _continuation_exit(result, *, explicit_goal):
    """A recoverable receipt is not a valid plan; preserve it but fail the CLI."""
    if not explicit_goal:
        return 0
    reconciliation = result.get("continuation", {}).get("pending_reconciliation")
    if not isinstance(reconciliation, dict) or "goal_plan_error" in reconciliation:
        return 2
    return 0


def main(argv=None, *, owner_context=None, owner_expected_head=None, progress_sink=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--checkpoint-json", type=Path, default=None)
    parser.add_argument("--repository")
    parser.add_argument("--discover-head-sha")
    parser.add_argument("--run-id", type=int)
    parser.add_argument("--request-id")
    parser.add_argument("--cu-issue-url")
    parser.add_argument("--receipt-json", type=Path)
    parser.add_argument("--cu445-native-context", type=Path, help="Exact existing isolated native caller context")
    parser.add_argument("--cu445-native-envelope", type=Path, help="Consume the existing native Goal/cursor/work command or actual Tool result")
    parser.add_argument("--cu445-native-operation", choices=("status", "resume-existing"),
                        help="Use the existing native CLI contract, never an arbitrary command")
    output_input = parser.add_mutually_exclusive_group()
    output_input.add_argument("--host-output-zip", type=Path, default=None,
                        help="Locally downloaded existing verified Host output ZIP")
    output_input.add_argument("--private-output-run-id", type=int, default=None,
                        help="Exact existing private TGserver CI run holding the original request output")
    output_input.add_argument("--recover-private-output", action="store_true",
                        help="Find the unique private Artifact by the original request ID")
    parser.add_argument("--diagnostic-context-json", type=Path)
    parser.add_argument("--notion-context-json", type=Path)
    parser.add_argument("--notion-page-url")
    parser.add_argument("--development-evidence-json", type=Path)
    parser.add_argument("--turn-state-json", type=Path,
                        help="Existing CHAT turn state with correlated pending_actions")
    parser.add_argument("--goal-plan-json", type=Path,
                        help="Optional projection of owning Current for goal advice")
    args = parser.parse_args(argv)
    sink = progress_sink if progress_sink is not None else getattr(owner_context, "progress_sink", None)
    if sink is not None and not callable(sink):
        raise ValueError("CU445_NATIVE_PROGRESS_SINK_INVALID")
    if ((owner_context is None) != (owner_expected_head is None)
            or (owner_context is not None and args.cu445_native_context is not None)):
        parser.error("owner maintenance context is in-process only, never native context JSON")
    if args.cu445_native_envelope is not None or args.cu445_native_operation is not None:
        if ((not args.cu445_native_context and owner_context is None) or not args.cu445_native_envelope or not args.cu445_native_operation
                or any((args.repository, args.run_id, args.request_id, args.cu_issue_url,
                        args.discover_head_sha, args.checkpoint_json, args.receipt_json,
                        args.host_output_zip, args.private_output_run_id, args.recover_private_output,
                        args.diagnostic_context_json, args.notion_context_json, args.notion_page_url,
                        args.development_evidence_json, args.turn_state_json, args.goal_plan_json))):
            parser.error("native exchange requires only exact context, envelope and operation")
        context = ({"goal_identity": getattr(owner_context, "goal_identity", None)} if owner_context is not None
                   else json.loads(args.cu445_native_context.read_text(encoding="utf-8")))
        envelope = json.loads(args.cu445_native_envelope.read_text(encoding="utf-8"))
        # The in-process caller may supply the existing progress consumer.
        # The CLI still emits the complete result on stdout, including on sink failure.
        kwargs = {"progress_sink": sink} if sink is not None else {}
        if owner_context is None:
            result = execute_cu445_native_caller(context, envelope, args.cu445_native_operation, **kwargs)
        else:
            result = execute_cu445_native_caller(context, envelope, args.cu445_native_operation,
                owner_context=owner_context, owner_expected_head=owner_expected_head, **kwargs)
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return
    if (args.cu445_native_context or owner_context is not None) and (not args.receipt_json or (args.discover_head_sha and not args.request_id)):
        parser.error("native original delivery requires correlated recovery and receipt")
    native_control = args.cu445_native_context is not None or owner_context is not None
    # Retain compatibility with the old caller's optional file arguments, but
    # never read or execute its independent plan under a native controller.
    # The files remain untouched and the native Runtime owns all dispatch.
    turn_state = goal = None
    if not native_control:
        turn_state = (json.loads(args.turn_state_json.read_text(encoding="utf-8"))
                      if args.turn_state_json is not None else None)
        if args.turn_state_json is not None and turn_state is None:
            parser.error("turn-state JSON must contain a state object")
        goal = (json.loads(args.goal_plan_json.read_text(encoding="utf-8"))
                if args.goal_plan_json is not None else None)
        if args.goal_plan_json is not None and (goal is None or turn_state is None):
            parser.error("goal-plan requires goal object and existing turn-state")

    def recover_original(checkpoint):
        if native_control and checkpoint.get("cu_issue_url") != CU445_CURRENT:
            raise ValueError("CU445_CONTINUATION_SCOPE_MISMATCH")
        record = resume(checkpoint, host_output_zip=args.host_output_zip,
                        private_output_run_id=args.private_output_run_id,
                        recover_private_output=args.recover_private_output,
                        turn_state=turn_state, goal=goal)
        if native_control:
            record["work_authority"] = "CU445_NATIVE_RUNTIME"
            record["legacy_plan_not_used"] = True
            record["next_action_scope"] = "HOST_RECEIPT_ONLY"
        return record
    if args.discover_head_sha:
        if args.checkpoint_json or args.run_id or not args.repository:
            parser.error("discovery requires repository and no checkpoint/run-id")
        discovery = discover_common_host_run(args.repository, args.discover_head_sha)
        if args.request_id or args.cu_issue_url:
            if not args.request_id or not args.cu_issue_url or "run_id" not in discovery:
                parser.error("correlated recovery requires discovered run, request id and CU issue")
            restored = restore(args.repository, discovery["run_id"], args.request_id)
            if restored["source_sha"] != discovery["source_sha"]:
                raise ValueError("DISCOVERY_RESTORE_SHA_MISMATCH")
            checkpoint = continuation_checkpoint(restored, args.cu_issue_url)
            continuation = recover_original(checkpoint)
            result = {"discovery": discovery, "checkpoint": checkpoint,
                      "continuation": continuation}
            if continuation["verified_host_output"] is not None:
                result["verified_host_output"] = continuation["verified_host_output"]
        else:
            if args.host_output_zip or args.private_output_run_id is not None or args.recover_private_output:
                parser.error("host output ZIP requires correlated request recovery")
            if turn_state is not None:
                parser.error("turn-state requires correlated request recovery")
            result = {"discovery": discovery}
        if args.receipt_json and "continuation" in result:
            persist_receipt(args.receipt_json, result)
        elif args.receipt_json:
            parser.error("receipt requires correlated recovery")
        return_cu445_native(args, result, owner_context=owner_context, owner_expected_head=owner_expected_head, progress_sink=sink)
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return _continuation_exit(result, explicit_goal=not native_control and args.goal_plan_json is not None)
    if args.checkpoint_json:
        if any([args.repository, args.run_id, args.request_id, args.cu_issue_url]):
            parser.error("--checkpoint-json cannot be combined with discovery flags")
        checkpoint = json.loads(args.checkpoint_json.read_text(encoding="utf-8"))
    else:
        if not all([args.repository, args.run_id, args.request_id, args.cu_issue_url]):
            parser.error("supply checkpoint file or all exact identifiers")
        checkpoint = continuation_checkpoint(
            restore(args.repository, args.run_id, args.request_id), args.cu_issue_url)
    continuation = recover_original(checkpoint)
    result = {"checkpoint": checkpoint, "continuation": continuation}
    if continuation["verified_host_output"] is not None:
        result["verified_host_output"] = continuation["verified_host_output"]
    if args.diagnostic_context_json:
        diagnostic = json.loads(args.diagnostic_context_json.read_text(encoding="utf-8"))
        result["diagnostic_assessment"] = assess_diagnostic_context(diagnostic, result["continuation"])
    if args.notion_context_json:
        try:
            try:
                from scripts.chat_notion_cu_context import build, readback_issue
            except ModuleNotFoundError:
                from chat_notion_cu_context import build, readback_issue
            source = json.loads(args.notion_context_json.read_text(encoding="utf-8"))
            try:
                from scripts.chat_notion_context_ingest import ingest
            except ModuleNotFoundError:
                from chat_notion_context_ingest import ingest
            records = ingest(source, checkpoint["cu_issue_url"], args.notion_page_url)
            context = build(checkpoint["cu_issue_url"], records, checkpoint["cu_issue_url"])
            context["fresh_github_issue"] = readback_issue(checkpoint["cu_issue_url"])
            context["pilot_measure"] = {
                "source_count": len(source.get("sources", [])) if isinstance(source, dict) else 1,
                "matched_records": context["count"],
                "fetched_records": len(records),
                "unselected_records": max(0, len(records) - context["count"]),
                "baseline_read_calls": None,
                "efficiency_improvement": "NOT_MEASURED",
            }
            context["pilot_measure"]["github_issue_readback_verified"] = True
            context["pilot_measure"]["run_readback_status"] = result["continuation"]["readback_status"]
            context["pilot_measure"]["continuation_action"] = result["continuation"]["next_action"]
            result["notion_context"] = context
            # Context augments rationale; only fresh GitHub run verification
            # determines the executable next action.
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            # Optional decision history must not erase a verified Host/Run result.
            # Do not print connector error bodies, infer write success or retry.
            code = str(exc)
            result["notion_context"] = {
                "state": "UNAVAILABLE", "records": [], "count": 0,
                "coverage": "NOT_VERIFIED",
                "failure_class": code if re.fullmatch(r"[A-Z][A-Z0-9_]{1,99}", code)
                else "NOTION_CONTEXT_UNAVAILABLE",
                "automatic_retry": False, "continuation_preserved": True,
            }
    if args.development_evidence_json:
        try:
            from scripts.chat_notion_development_evidence import audit_evidence
        except ModuleNotFoundError:
            from chat_notion_development_evidence import audit_evidence
        development = audit_evidence(json.loads(
            args.development_evidence_json.read_text(encoding="utf-8")))
        if development["cu_url"] != checkpoint["cu_issue_url"]:
            raise ValueError("DEVELOPMENT_CU_MISMATCH")
        result["development_evidence"] = development
        result["development_evidence"]["acceptance"] = "SOURCE_ONLY_NOT_LIVE"
    if args.receipt_json:
        persist_receipt(args.receipt_json, result)
    return_cu445_native(args, result, owner_context=owner_context, owner_expected_head=owner_expected_head, progress_sink=sink)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return _continuation_exit(result, explicit_goal=not native_control and args.goal_plan_json is not None)


if __name__ == "__main__":
    raise SystemExit(main())
