#!/usr/bin/env python3
"""Resume an existing CU handoff with a real read-only next Tool action.

Uses existing GitHub CLI credentials; only a verified late-result case reads the\noriginal registered Issue window; never redispatches
Host work, or invents a new workflow. A step is complete only after API readback.
"""
import argparse
import json
import re
import subprocess
import tempfile
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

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

try:
    from scripts.github_project_chat_turn_gate import (
        valid_actions, next_agent_action, plan_work, run_ready_work, evaluate_transition,
    )
except ModuleNotFoundError:
    from github_project_chat_turn_gate import (
        valid_actions, next_agent_action, plan_work, run_ready_work, evaluate_transition,
    )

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


def observe_parallel_runs(items, primary_url, primary_run, api, parallel_limit, *, secondary_only=False):
    """Read exact independent Run identities once; never dispatch or verify acceptance."""
    running = [item for item in items if item["status"] in {"RUNNING", "UNKNOWN"}]
    targets = {}
    for item in running:
        url = item.get("evidence")
        match = RUN_URL.fullmatch(url) if isinstance(url, str) else None
        if not match:
            continue
        if url in targets:
            raise ValueError("DUPLICATE_RUNNING_RUN")
        targets[url] = item
    if primary_url not in targets:
        raise ValueError("ORIGINAL_RUN_MISSING_FROM_INVENTORY")

    def observe(pair):
        url, item = pair
        expected = item.get("source_sha")
        result = {"id": item["id"], "evidence": url}
        if url == primary_url:
            if primary_run is None:
                return {**result, "status": "UNKNOWN", "next_action": "RECOVER_EXISTING_RUN"}
            current = primary_run
        elif not expected:
            return {**result, "status": "UNKNOWN", "next_action": "RESOLVE_EXPECTED_RUN_SHA"}
        else:
            match = RUN_URL.fullmatch(url)
            repository, run_id = match.group(1), int(match.group(2))
            if not valid_repository(repository):
                return {**result, "status": "UNKNOWN", "next_action": "RECHECK_RUN_IDENTITY"}
            try:
                current = api(f"repos/{repository}/actions/runs/{run_id}")
                if (not isinstance(current, dict) or current.get("id") != run_id
                        or not isinstance(current.get("repository"), dict)
                        or current["repository"].get("full_name", "").lower() != repository.lower()):
                    return {**result, "status": "UNKNOWN", "next_action": "RECHECK_RUN_IDENTITY"}
            except (OSError, ValueError, subprocess.SubprocessError):
                return {**result, "status": "UNKNOWN", "next_action": "RECOVER_EXISTING_RUN"}
        if not isinstance(current, dict) or (expected and current.get("head_sha") != expected):
            return {**result, "status": "UNKNOWN", "next_action": "RECHECK_RUN_IDENTITY"}
        status = current.get("status")
        if status not in {"queued", "in_progress", "waiting", "requested", "pending", "completed"}:
            return {**result, "status": "UNKNOWN", "next_action": "RECHECK_EXISTING_RUN_EVIDENCE"}
        return {**result, "status": status, "conclusion": current.get("conclusion"),
                "source_sha": current.get("head_sha"),
                "next_action": "VERIFY_EXISTING_RUN_RESULT" if status == "completed" else "POLL_EXISTING_RUN"}

    # Keep primary in the original inventory, but allow the owning resume to
    # read secondaries concurrently with its primary operation.
    if secondary_only:
        targets.pop(primary_url)
    if not targets:
        return []
    with ThreadPoolExecutor(max_workers=min(5, parallel_limit, len(targets))) as pool:
        return list(pool.map(observe, targets.items()))


def resume(checkpoint, api=api_read, host_output_zip=None, private_output_run_id=None,
           recover_private_output=False, *, restore_observation=None, action_handlers=None):
    if restore_observation is None:
        restore_observation = restore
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
    remaining = checkpoint.get("remaining_actions", [])
    if not valid_actions(remaining):
        raise ValueError("REMAINING_ACTIONS_INVALID")
    work_plan = None
    if "work_items" in checkpoint:
        if "remaining_actions" in checkpoint:
            raise ValueError("WORK_INVENTORY_AMBIGUOUS")
        work_plan = plan_work(checkpoint["work_items"], checkpoint.get("parallel_limit", 5))
    elif "parallel_limit" in checkpoint:
        raise ValueError("WORK_INVENTORY_REQUIRED")
    if action_handlers is not None and work_plan is None:
        raise ValueError("WORK_INVENTORY_REQUIRED_FOR_HANDLERS")
    run_id = checkpoint.get("run_id")
    source_sha = checkpoint.get("source_sha")
    request_id = checkpoint.get("request_id")
    url = checkpoint.get("next_tool_target")
    matched = RUN_URL.fullmatch(url) if isinstance(url, str) else None
    if not matched or type(run_id) is not int or int(matched.group(2)) != run_id:
        raise ValueError("RUN_TARGET_MISMATCH")
    repository = matched.group(1)
    if repository != checkpoint.get("repository") or not valid_repository(repository):
        raise ValueError("REPOSITORY_MISMATCH")
    if work_plan is not None:
        running_runs = [i for i in checkpoint["work_items"] if i["status"] in {"RUNNING", "UNKNOWN"}
                        and RUN_URL.fullmatch(i.get("evidence") or "")]
        urls = [i["evidence"] for i in running_runs]
        if len(set(urls)) != len(urls):
            raise ValueError("DUPLICATE_RUNNING_RUN")
        if url not in urls:
            raise ValueError("ORIGINAL_RUN_MISSING_FROM_INVENTORY")
        primary_item = next(i for i in running_runs if i["evidence"] == url)
        if primary_item.get("source_sha", source_sha) != source_sha:
            raise ValueError("ORIGINAL_RUN_SHA_MISMATCH")
    if checkpoint.get("next_action") not in (
        "RECHECK_EXISTING_RUN_AND_HOST_RESULT", "RECOVER_HOST_LEDGER_PAYLOAD",
        "RECHECK_ACCEPTANCE_AND_EXECUTE_NEXT_TOOL",
    ):
        raise ValueError("UNSUPPORTED_ACTION")
    if not isinstance(source_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", source_sha):
        raise ValueError("STALE_OR_WRONG_SOURCE_SHA")
    def observe_primary(checkpoint):
        current = None
        restored_checkpoint = None
        restore_error = None
        try:
            # Read the original Run exactly once before inspecting its result.
            candidate = api(f"repos/{repository}/actions/runs/{run_id}")
            if not isinstance(candidate, dict) or candidate.get("head_sha") != source_sha:
                raise ValueError("STALE_OR_WRONG_SOURCE_SHA")
            current = candidate
            # Execute the known read-only transition, then continue from its result.
            if (checkpoint.get("observation") == "RUN_NOT_FINISHED"
                    and checkpoint.get("artifact_id") is None
                    and current.get("status") == "completed"):
                try:
                    restored = restore_observation(repository, run_id, request_id, run_info=current)
                    if (not isinstance(restored, dict) or restored.get("repository") != repository
                            or restored.get("run_id") != run_id or restored.get("request_id") != request_id
                            or restored.get("source_sha") != source_sha
                            or type(restored.get("artifact_id")) is not int or restored["artifact_id"] <= 0):
                        raise ValueError("RESTORED_OBSERVATION_IDENTITY_MISMATCH")
                    restored_checkpoint = continuation_checkpoint(restored, checkpoint["cu_issue_url"])
                    for key in ("remaining_actions", "work_items", "parallel_limit"):
                        if key in checkpoint:
                            restored_checkpoint[key] = checkpoint[key]
                    checkpoint = restored_checkpoint
                except (OSError, ValueError, subprocess.SubprocessError) as exc:
                    code = str(exc) if isinstance(exc, ValueError) else ""
                    restore_error = code if re.fullmatch(r"[A-Z][A-Z0-9_]{1,99}", code) else type(exc).__name__
            result = _primary_result(checkpoint, current, api, host_output_zip,
                                     private_output_run_id, recover_private_output)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            if work_plan is None and not remaining:
                raise
            # The primary observation failed; it is not evidence of operation
            # failure or success. Preserve the original identity and independent
            # work, without retrying the request or exposing exception text.
            code = str(exc) if isinstance(exc, ValueError) else ""
            if not re.fullmatch(r"[A-Z][A-Z0-9_]{1,99}", code):
                code = type(exc).__name__
            result = {
                "schema": "gace.chat.cu.continuation.v1",
                "cu_issue_url": checkpoint.get("cu_issue_url"),
                "repository": repository, "run_id": run_id, "request_id": request_id,
                "source_sha": source_sha, "readback_status": current.get("status") if current else "UNKNOWN",
                "readback_conclusion": current.get("conclusion") if current else None,
                "observation": "PRIMARY_OBSERVATION_UNAVAILABLE",
                "observation_error": code,
                "next_action": "RECHECK_RUN_IDENTITY" if code == "STALE_OR_WRONG_SOURCE_SHA" else "RECOVER_EXISTING_RUN",
                "evidence_url": url, "verified_host_output": None,
                "private_output_artifact": None, "host_failure_step": None,
                "late_host_receipt": None, "observed_host_sha": None,
                "stale_expected_host_sha": None,
            }
        return current, checkpoint, restored_checkpoint, restore_error, result

    secondary_results = None
    execution = None
    def execute_independent():
        return run_ready_work({"phase": "OBSERVE", "source_evidence": url,
                               "work_items": checkpoint["work_items"],
                               "parallel_limit": checkpoint.get("parallel_limit", 5)}, action_handlers)

    if work_plan is not None and checkpoint.get("parallel_limit", 5) > 1:
        with ThreadPoolExecutor(max_workers=2 if action_handlers is not None else 1) as pool:
            secondary = pool.submit(observe_parallel_runs, checkpoint["work_items"], url,
                                    None, api, min(4, checkpoint.get("parallel_limit", 5)-1),
                                    secondary_only=True)
            # The scheduler already reserves RUNNING/UNKNOWN resources and slots.
            # Independent admitted operations do not wait on the original Run.
            independent = pool.submit(execute_independent) if action_handlers is not None else None
            current, checkpoint, restored_checkpoint, restore_error, result = observe_primary(checkpoint)
            secondary_results = secondary.result()
            if independent is not None:
                execution = independent.result()
    else:
        current, checkpoint, restored_checkpoint, restore_error, result = observe_primary(checkpoint)
    if restored_checkpoint is not None:
        result["restored_checkpoint"] = restored_checkpoint
    if restore_error is not None:
        result["restore_error"] = restore_error
    # The owning CHAT supplies currently runnable, independent work from Current.
    # Preserve the exact original Run recovery action; never redispatch or infer
    # that the Host observation authorizes a mutation or completes the Mission.
    if work_plan is not None:
        result["work_plan"] = work_plan
        if secondary_results is None:
            result["run_observations"] = observe_parallel_runs(
                checkpoint["work_items"], url, current, api, checkpoint.get("parallel_limit", 5))
        else:
            primary_items = [i for i in checkpoint["work_items"] if i.get("evidence") == url and i["status"] in {"RUNNING", "UNKNOWN"}]
            primary_result = observe_parallel_runs(primary_items, url, current, api, 1)
            indexed = {i["id"]: i for i in primary_result + secondary_results}
            result["run_observations"] = [indexed[i["id"]] for i in checkpoint["work_items"] if i["id"] in indexed]
        if result["observation"] == "PRIMARY_OBSERVATION_UNAVAILABLE":
            for observation in result["run_observations"]:
                if observation["evidence"] == url:
                    observation.pop("conclusion", None)
                    observation.pop("source_sha", None)
                    observation.update(status="UNKNOWN", next_action=result["next_action"])
        # Preserve observation state in the actual resumable inventory, not
        # only the display receipt. Completed Runs still require acceptance
        # verification; UNKNOWN retains the exact Run locator and resource lock.
        items = [dict(i) for i in (execution["work_items"] if execution is not None
                                  else checkpoint["work_items"])]
        observed = {o["id"]: o for o in result["run_observations"]}
        for item in items:
            observation = observed.get(item["id"])
            if observation is not None:
                item["status"] = ("UNKNOWN" if observation["status"] in {"UNKNOWN", "completed"}
                                  else "RUNNING")
        # Observation may release a worker slot (including parallel_limit=1) while
        # retaining UNKNOWN resource locks and original Run IDs. Refill released
        # capacity immediately using only the caller's admitted handlers.
        if action_handlers is not None:
            followup = run_ready_work(
                {"phase": "OBSERVE", "source_evidence": url,
                 "work_items": items,
                 "parallel_limit": checkpoint.get("parallel_limit", 5)},
                action_handlers,
            )
            items = followup["work_items"]
            execution = {
                **followup,
                "executed": (execution["executed"] if execution else []) + followup["executed"],
                "errors": {**(execution["errors"] if execution else {}), **followup["errors"]},
            }
        result["work_plan"] = work_plan = plan_work(items, checkpoint.get("parallel_limit", 5))
        result["loop_transition"] = evaluate_transition(
            {"phase": "OBSERVE", "source_evidence": url,
             "work_items": items,
             "parallel_limit": checkpoint.get("parallel_limit", 5)}
        )
        if execution is not None:
            result["work_execution"] = execution
        result["restored_checkpoint"] = {**checkpoint, "work_items": items}
        if work_plan["dispatch"]:
            result["independent_next_action"] = work_plan["dispatch"][0]["action"]
    elif remaining:
        result["independent_next_action"] = next_agent_action({
            "phase": "OBSERVE", "source_evidence": url, "remaining_actions": remaining,
        })
    return result



def _primary_result(checkpoint, current, api, host_output_zip, private_output_run_id,
                    recover_private_output):
    repository = checkpoint["repository"]
    run_id = checkpoint["run_id"]
    request_id = checkpoint["request_id"]
    source_sha = checkpoint["source_sha"]
    url = checkpoint["next_tool_target"]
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
            with private_host_output(private_output_run_id, request_id,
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
    elif checkpoint.get("observation") == "RUN_NOT_FINISHED" and checkpoint.get("artifact_id") is None:
        observed = "HOST_OBSERVATION_ARTIFACT_PENDING_RESTORE"
    elif conclusion != "success":
        observed = "RUN_FAILED_OR_INCOMPLETE"
    elif checkpoint.get("result_verified") is not True:
        observed = "HOST_RESULT_UNVERIFIED"
    elif proof is None:
        observed = "HOST_LEDGER_RECOVERY_REQUIRED"
    else:
        observed = "READY_FOR_ACCEPTANCE_VERIFICATION"
    result = {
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
            "HOST_OBSERVATION_ARTIFACT_PENDING_RESTORE": "RESTORE_CORRELATED_HOST_OBSERVATION",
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
    return result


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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--checkpoint-json", type=Path, default=None)
    parser.add_argument("--repository")
    parser.add_argument("--discover-head-sha")
    parser.add_argument("--run-id", type=int)
    parser.add_argument("--request-id")
    parser.add_argument("--cu-issue-url")
    parser.add_argument("--receipt-json", type=Path)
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
    args = parser.parse_args()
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
            continuation = resume(checkpoint, host_output_zip=args.host_output_zip,
                                  private_output_run_id=args.private_output_run_id,
                                  recover_private_output=args.recover_private_output)
            checkpoint = continuation.get("restored_checkpoint", checkpoint)
            result = {"discovery": discovery, "checkpoint": checkpoint,
                      "continuation": continuation}
            if continuation["verified_host_output"] is not None:
                result["verified_host_output"] = continuation["verified_host_output"]
        else:
            if args.host_output_zip or args.private_output_run_id is not None or args.recover_private_output:
                parser.error("host output ZIP requires correlated request recovery")
            result = {"discovery": discovery}
        if args.receipt_json and "continuation" in result:
            persist_receipt(args.receipt_json, result)
        elif args.receipt_json:
            parser.error("receipt requires correlated recovery")
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return
    if args.checkpoint_json:
        if any([args.repository, args.run_id, args.request_id, args.cu_issue_url]):
            parser.error("--checkpoint-json cannot be combined with discovery flags")
        checkpoint = json.loads(args.checkpoint_json.read_text(encoding="utf-8"))
    else:
        if not all([args.repository, args.run_id, args.request_id, args.cu_issue_url]):
            parser.error("supply checkpoint file or all exact identifiers")
        checkpoint = continuation_checkpoint(
            restore(args.repository, args.run_id, args.request_id), args.cu_issue_url)
    continuation = resume(checkpoint, host_output_zip=args.host_output_zip,
                          private_output_run_id=args.private_output_run_id,
                          recover_private_output=args.recover_private_output)
    checkpoint = continuation.get("restored_checkpoint", checkpoint)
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
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
