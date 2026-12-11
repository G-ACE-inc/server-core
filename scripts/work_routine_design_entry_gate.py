#!/usr/bin/env python3
"""Work Routine §6 design-first and per-turn rule-entry evidence evaluator.

Evaluates supplied JSON receipts only. It does not intercept ordinary ChatGPT/Cursor
turn submission. CI and bounded mutation entry points may call this mechanically.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

PROFILES = {"GPT_CHAT", "SERVER_AI"}
MUTATION_SCOPES = {"design_changing", "routine_fix", "read_only"}
DESIGN_STATUSES = {
    "DESIGN_VERIFIED",
    "DESIGN_NOT_FOUND",
    "DESIGN_NOT_VERIFIED",
    "DESIGN_DRIFT",
    "DESIGN_NOT_APPLICABLE",
}
ADOPTIONS = {"ADOPTED_MAIN", "PROPOSED_PR", "UNKNOWN"}
IMPLEMENTATION_CONTEXTS = {"proposed_pr_staging", "adopted_main_implementation", "not_applicable"}

DESIGN_BASELINE_CANONICAL_PATH = "docs/G_ACE_WORKSPACE.md"
DESIGN_BASELINE_SECTIONS = {
    "work_routine_section_6": (
        "<!-- CU40_DESIGN_BASELINE_BEGIN -->",
        "<!-- CU40_DESIGN_BASELINE_END -->",
    ),
}


def extract_marked_section(text: str, start_marker: str, end_marker: str) -> str:
    lines = text.splitlines(keepends=True)
    starts = [i for i, line in enumerate(lines) if line.strip() == start_marker]
    ends = [i for i, line in enumerate(lines) if line.strip() == end_marker]
    if len(starts) != 1:
        raise ValueError("section_start_missing_or_ambiguous")
    if len(ends) != 1 or ends[0] <= starts[0]:
        raise ValueError("section_end_missing_or_ambiguous")
    section = "".join(lines[starts[0] + 1:ends[0]]).strip()
    if not section:
        raise ValueError("section_empty")
    return section


def design_baseline_hash_required(state: dict) -> bool:
    if os.environ.get("GACE_WORK_ROUTINE_REQUIRE_CONTENT_HASH") != "1":
        return False
    if state.get("mutation_scope") == "read_only":
        return False
    if state.get("design_status") == "DESIGN_VERIFIED":
        return True
    if state.get("source_design_aligned") is True:
        return True
    return False


def verify_design_baseline_content_hashes(state: dict) -> str:
    if not design_baseline_hash_required(state):
        return "PASS"
    for key in (
        "design_baseline_path",
        "design_baseline_section_id",
        "design_baseline_section_sha256",
    ):
        if state.get(key) in (None, ""):
            return "DESIGN_BASELINE_EVIDENCE_HASH_REQUIRED"
    section_id = state.get("design_baseline_section_id")
    markers = DESIGN_BASELINE_SECTIONS.get(section_id)
    if not markers:
        return "DESIGN_BASELINE_SECTION_ID_INVALID"
    root_raw = os.environ.get("GACE_WORK_ROUTINE_REPO_ROOT", "").strip()
    if not root_raw:
        return "DESIGN_BASELINE_REPO_ROOT_REQUIRED"
    rel = state.get("design_baseline_path")
    if section_id == "work_routine_section_6" and rel != DESIGN_BASELINE_CANONICAL_PATH:
        return "DESIGN_BASELINE_PATH_NOT_CANONICAL"
    if not isinstance(rel, str) or ".." in rel or rel.startswith("/"):
        return "DESIGN_BASELINE_PATH_INVALID"
    design_path = Path(root_raw) / rel
    if not design_path.is_file():
        return "DESIGN_BASELINE_FILE_MISSING"
    try:
        doc = design_path.read_text(encoding="utf-8")
        section = extract_marked_section(doc, markers[0], markers[1])
    except (OSError, ValueError):
        return "DESIGN_BASELINE_SECTION_UNREADABLE"
    actual = sha256_text(section)
    if actual != state.get("design_baseline_section_sha256"):
        return "DESIGN_BASELINE_HASH_MISMATCH"
    return "PASS"


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def gh_issue_body(control_repo: str, issue_number: int) -> str:
    proc = subprocess.run(
        ["gh", "issue", "view", str(issue_number), "--repo", control_repo, "--json", "body", "-q", ".body"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        raise RuntimeError("GH_ISSUE_READ_FAILED")
    return proc.stdout


def manifest_development_entry(doc: dict, profile: str):
    """Read the adopted GPT_CHAT entry contract, not an execution grant.

    Historical manifests without this field and SERVER_AI remain compatible.
    A current GPT_CHAT receipt must carry the exact contract it actually read.
    """
    if profile != "GPT_CHAT":
        return None
    entry = (doc.get("rule_planes") or {}).get("gpt_chat", {}).get("development_entry")
    if entry is None:
        return None
    if not isinstance(entry, dict):
        raise ValueError("DEVELOPMENT_ENTRY_INVALID")
    controller, progress = entry.get("controller"), entry.get("progress")
    activation, load = entry.get("activation"), entry.get("load")
    if (not all(isinstance(x, dict) for x in (controller, progress, activation, load))
            or controller.get("primary_current") != "https://github.com/G-ACE-inc/server-core/issues/445"
            or controller.get("fallback_current") != "https://github.com/G-ACE-inc/server-core/issues/40"
            or controller.get("selection") != "CU445_PRIMARY_WHERE_ADMITTED_AND_AVAILABLE_CU40_FALLBACK_FOR_UNAVAILABLE_CAPABILITY"
            or controller.get("scope") != "SAME_GOAL_SINGLE_WRITER_NO_DUPLICATE_EFFECT"
            or controller.get("admission") != "EXISTING_OWNER_ADMISSION_AND_CU445_ADOPTION_OR_EXPLICITLY_PERMITTED_CANDIDATE_SCOPE_REQUIRED"
            or controller.get("supplement_policy") != "CAPABILITY_ONLY_NO_WHOLE_ENGINE_SWITCH_RETURN_TO_PRIMARY_AS_SOON_AS_AVAILABLE"
            or controller.get("consume") != "ACTUAL_NEXT_PACKET_EXECUTE_OBSERVE_EVALUATE_SUBMIT_ADVANCE_REFILL_WHILE_ELIGIBLE"
            or controller.get("primary_unavailable") != "USE_ADOPTED_CU40_WORK_ROUTINE_AND_NATIVE_PERMITTED_ACTIONS_FOR_MISSING_CAPABILITIES_KEEP_ORIGINAL_GOAL_AND_PENDING_IDS_NO_FALSE_PRIMARY_EXECUTION"
            or activation.get("required") is not True
            or activation.get("explicit_trigger") != "#開発モード"
            or activation.get("implicit") != "REGISTERED_GACE_DEVELOPMENT_OR_ACTIVE_CONTINUATION"
            or load.get("policy") != "MANDATORY_ENTRY_BEFORE_FIRST_AFFECTED_DISPATCH"
            or progress.get("required") is not True
            or progress.get("initial") not in ("FIRST_OBSERVED_DISPATCH_OR_RETURN",
                                               "DISPATCH_ELIGIBLE_THEN_COMBINED_EXPLANATION_AND_EVALUATED_WHOLE_SET")
            or progress.get("completion") != "EACH_STREAM_COMPLETION_RECOVERY_OR_FAILURE"
            or progress.get("chat_stream_limit") != 3
            or progress.get("machine_capacity") != "UNCHANGED"
            or progress.get("unobserved") != "UNKNOWN"
            or progress.get("format") != "PLAIN_UNICODE_STATUS_LINES"
            or progress.get("automatic_tool_summary_is_substitute") is not False
            or progress.get("sequence") != ["EVALUATED_WHOLE_SET", "CONCRETE_INTERMEDIATE_EXPLANATION",
                                             "ACTUAL_ELIGIBLE_REFILL", "EVALUATED_WHOLE_SET_AFTER_REFILL"]):
        raise ValueError("DEVELOPMENT_ENTRY_INVALID")
    return entry


def manifest_rule_issue(manifest_path: Path, profile: str) -> int:
    doc = json.loads(manifest_path.read_text(encoding="utf-8"))
    key = "server_ai" if profile == "SERVER_AI" else "gpt_chat"
    block = (doc.get("rule_planes") or {}).get(key) or {}
    manifest_development_entry(doc, profile)
    num = block.get("issue_number")
    if not isinstance(num, int):
        raise ValueError("invalid")
    return num


def verify_evidence_content_hashes(state: dict) -> str:
    if os.environ.get("GACE_WORK_ROUTINE_REQUIRE_CONTENT_HASH") != "1":
        return "PASS"
    for key in (
        "manifest_sha256",
        "rule_plane_body_sha256",
        "current_body_sha256",
        "current_issue",
        "rule_plane_issue",
    ):
        if state.get(key) in (None, ""):
            return "RULE_ENTRY_EVIDENCE_HASH_REQUIRED"
    root_raw = os.environ.get("GACE_WORK_ROUTINE_REPO_ROOT", "").strip()
    if not root_raw:
        return "RULE_ENTRY_REPO_ROOT_REQUIRED"
    manifest_rel = state.get("manifest_path") or "operations/github-project-rule-plane.json"
    manifest_path = Path(root_raw) / manifest_rel
    if not manifest_path.is_file():
        return "RULE_ENTRY_MANIFEST_FILE_MISSING"
    actual_manifest = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    if actual_manifest != state.get("manifest_sha256"):
        return "RULE_ENTRY_MANIFEST_HASH_MISMATCH"
    profile = state.get("rule_plane_profile")
    if profile not in PROFILES:
        return "RULE_ENTRY_PROFILE_INVALID"
    control_repo = os.environ.get("GACE_CONTROL_REPO", "G-ACE-inc/server-core").strip()
    try:
        rule_body = gh_issue_body(control_repo, int(state["rule_plane_issue"]))
        current_body = gh_issue_body(control_repo, int(state["current_issue"]))
        expected_rule = manifest_rule_issue(manifest_path, profile)
    except (RuntimeError, OSError, ValueError, TypeError, json.JSONDecodeError):
        return "RULE_ENTRY_EVIDENCE_READ_FAILED"
    try:
        entry = manifest_development_entry(json.loads(manifest_path.read_bytes()), profile)
    except (ValueError, TypeError, OSError):
        return "RULE_ENTRY_DEVELOPMENT_ENTRY_INVALID"
    if profile == "GPT_CHAT" and state.get("development_entry") != entry:
        return "RULE_ENTRY_DEVELOPMENT_ENTRY_MISMATCH"
    if expected_rule != int(state["rule_plane_issue"]):
        return "RULE_ENTRY_RULE_ISSUE_MISMATCH"
    if sha256_text(rule_body) != state.get("rule_plane_body_sha256"):
        return "RULE_ENTRY_RULE_PLANE_HASH_MISMATCH"
    if sha256_text(current_body) != state.get("current_body_sha256"):
        return "RULE_ENTRY_CURRENT_HASH_MISMATCH"
    return "PASS"


def evaluate_rule_entry(state: dict) -> str:
    for key in ("manifest_verified", "rule_plane_read", "current_verified"):
        if state.get(key) is not True:
            return "RULE_ENTRY_" + key.upper() + "_NOT_VERIFIED"
    profile = state.get("rule_plane_profile")
    if profile not in PROFILES:
        return "RULE_ENTRY_PROFILE_INVALID"
    if profile == "GPT_CHAT" and state.get("purpose_verified") is not True:
        return "RULE_ENTRY_PURPOSE_NOT_VERIFIED"
    if state.get("cu_verified") is not True:
        return "RULE_ENTRY_CU_NOT_VERIFIED"
    if state.get("purpose_cu_aligned") is not True:
        return "PURPOSE_CU_MISMATCH"
    if profile == "GPT_CHAT" and "development_entry" in state:
        try:
            manifest_development_entry({"rule_planes": {"gpt_chat": {"development_entry": state["development_entry"]}}}, profile)
        except (ValueError, TypeError):
            return "RULE_ENTRY_DEVELOPMENT_ENTRY_INVALID"
    content = verify_evidence_content_hashes(state)
    if content != "PASS":
        return content
    return "PASS"


def evaluate_design(state: dict) -> str:
    scope = state.get("mutation_scope")
    if scope not in MUTATION_SCOPES:
        return "MUTATION_SCOPE_INVALID"
    if scope == "read_only":
        return "PASS"

    baseline = verify_design_baseline_content_hashes(state)
    if baseline != "PASS":
        return baseline

    status = state.get("design_status")
    if status not in DESIGN_STATUSES:
        return "DESIGN_STATUS_INVALID"

    adoption = state.get("design_adoption")
    if adoption not in ADOPTIONS:
        return "DESIGN_ADOPTION_INVALID"

    ctx = state.get("implementation_context", "not_applicable")
    if ctx not in IMPLEMENTATION_CONTEXTS:
        return "IMPLEMENTATION_CONTEXT_INVALID"

    if state.get("claimed_adopted_without_merge") is True:
        return "DESIGN_ADOPTION_MISREPRESENTED"

    if scope == "design_changing":
        if status == "DESIGN_NOT_FOUND":
            return "DESIGN_NOT_FOUND_BLOCK"
        if status == "DESIGN_NOT_VERIFIED":
            return "DESIGN_NOT_VERIFIED_BLOCK"
        if status == "DESIGN_DRIFT":
            return "DESIGN_DRIFT_BLOCK"
        if status != "DESIGN_VERIFIED":
            return "DESIGN_STATUS_BLOCK"
        if adoption == "PROPOSED_PR" and ctx != "proposed_pr_staging":
            return "DESIGN_NOT_ADOPTED_BLOCK"
        if adoption == "UNKNOWN":
            return "DESIGN_NOT_VERIFIED_BLOCK"
        if state.get("source_design_aligned") is not True:
            return "SOURCE_DESIGN_MISMATCH"
        return "PASS"

    if status == "DESIGN_DRIFT" or state.get("source_design_aligned") is False:
        return "SOURCE_DESIGN_MISMATCH"
    if status in ("DESIGN_NOT_FOUND", "DESIGN_NOT_VERIFIED"):
        return "DESIGN_BASELINE_UNKNOWN_FOR_FIX"
    if status not in ("DESIGN_VERIFIED", "DESIGN_NOT_APPLICABLE"):
        return "DESIGN_STATUS_BLOCK"
    if adoption == "PROPOSED_PR" and ctx == "adopted_main_implementation":
        return "DESIGN_NOT_ADOPTED_BLOCK"
    return "PASS"


def evaluate_turn(state: dict) -> str:
    if not isinstance(state, dict):
        return "TURN_STATE_INVALID"
    rule = evaluate_rule_entry(state)
    if rule != "PASS":
        return rule
    return evaluate_design(state)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", required=True, help="JSON file with turn evidence")
    args = ap.parse_args()
    try:
        with open(args.state, encoding="utf-8") as handle:
            state = json.load(handle)
        outcome = evaluate_turn(state)
    except (OSError, ValueError, TypeError):
        outcome = "TURN_INPUT_UNREADABLE"
    print("WORK_ROUTINE_DESIGN_ENTRY_GATE=" + outcome)
    return 0 if outcome == "PASS" else 2


if __name__ == "__main__":
    sys.exit(main())
