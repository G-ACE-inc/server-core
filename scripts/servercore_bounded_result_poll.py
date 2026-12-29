#!/usr/bin/env python3
"""Read the Host-published result of ONE bounded Host request id from the control Issue.

Runs inside the existing GitHub Actions job (GITHUB_TOKEN, issues: read) so the
CHAT-visible job log carries exact result markers correlated by request id.
Exit codes: 0 PASS, 1 Host FAIL, 2 result not returned in time, 3 correlation mismatch.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

# Repository namespace imports cover the existing command-center loader
# (importlib filename module, no scripts path). Direct CLI execution from
# the scripts directory uses the existing same-directory module path.
try:
    from scripts.servercore_result_receipt import ResultReceiptError, registered_publishers, find_bound_receipt
    from scripts.servercore_result_target import load_target, candidate_targets
except ModuleNotFoundError as exc:
    if exc.name != "scripts":
        raise
    from servercore_result_receipt import ResultReceiptError, registered_publishers, find_bound_receipt
    from servercore_result_target import load_target, candidate_targets

MARKER = "GACE_BOUNDED_HOST_RESULT"
REQ_ID = re.compile(r"^req_[0-9a-f]{24}$")
SHA = re.compile(r"^[0-9a-f]{40}$")


def gh_api(path):
    """One filtered request for ordinary traffic; follow all matching pages.

    GitHub's since filter is on updated_at. The fixed window includes the
    complete lifetime of this newly dispatched request. The Issue's existing
    capacity guard bounds the total pages; no whole-Issue count preflight.
    A failed page must fail the lookup, never be treated as absence.
    """
    result = subprocess.run(["gh", "api", "--paginate", "--slurp", path],
                            capture_output=True, text=True, timeout=20, check=False)
    if result.returncode:
        raise RuntimeError("GH_API_FAILED")
    pages = json.loads(result.stdout)
    if not isinstance(pages, list) or not pages or any(
            not isinstance(page, list) or any(not isinstance(item, dict) for item in page)
            for page in pages):
        raise RuntimeError("GH_API_INVALID")
    return [item for page in pages for item in page]


def find_result(comments, request_id, *, repository, issue_number, publishers):
    return find_bound_receipt(comments, request_id=request_id, repository=repository,
                              issue_number=issue_number, publishers=publishers)


def evaluate(record, request_id, command_id, expected_sha, *, host_target=None,
             repo_sha=None, command_sha256=None):
    if record.get("request_id") != request_id:
        return 3, "REQUEST_ID_MISMATCH"
    if record.get("command_id") != command_id and record.get("command_id") != "invalid.request":
        return 3, "COMMAND_MISMATCH"
    if record.get("expected_sha") not in (expected_sha, ""):
        return 3, "EXPECTED_SHA_MISMATCH"
    if host_target is not None:
        evidence = record.get("target_evidence")
        if not isinstance(evidence, dict):
            return 3, "TARGET_EVIDENCE_MISSING"
        actual_repo_sha = evidence.get("repo_sha")
        actual_host_sha = record.get("host_sha")
        if (host_target != "gserver" or evidence.get("host_target") != host_target
                or evidence.get("repository") != "seigo-gace/G-ACEserver"
                or evidence.get("dispatcher_sha") != expected_sha
                or record.get("expected_sha") != expected_sha
                or not SHA.fullmatch(str(actual_repo_sha or ""))
                or not SHA.fullmatch(str(actual_host_sha or ""))
                or actual_repo_sha != actual_host_sha
                or evidence.get("command_sha256") != command_sha256):
            return 3, "TARGET_EVIDENCE_MISMATCH"
        for stream in ("stdout", "stderr"):
            if not re.fullmatch(r"[0-9a-f]{64}", str(evidence.get(stream + "_sha256", ""))):
                return 3, "TARGET_STREAM_EVIDENCE_INVALID"
    return (0 if record.get("state") == "PASS" and record.get("exit_code") == 0 else 1), "OK"



def continuation_observation(record, verdict):
    """Translate one verified Host result into a CHAT-visible observation.

    This is not automatic ChatGPT invocation, a permission grant, or a
    declaration that the user's development mission is finished.
    """
    if verdict != "OK":
        return "CORRELATION_FAILED", "INSPECT_RESULT_CORRELATION"
    # All public Issue records deliberately redact both streams to metadata.
    # Diagnose authenticated Host failure before checking partial previews:
    # otherwise every failed result with *_bytes is mislabelled "output partial".
    if record.get("state") == "RETRYABLE":
        return "HOST_OPERATION_RETRYABLE", "TRACE_EXISTING_HOST_DELIVERY_AND_RESULT_SINK"
    failed = record.get("state") == "FAIL" or (
        type(record.get("exit_code")) is int and record["exit_code"] != 0)
    if failed:
        hint = record.get("diagnostic_hint")
        if record.get("exit_code") == 74 and hint == "CHAT_SOURCE_SHA_MISMATCH":
            return "HOST_SOURCE_CONTEXT_STALE", "REFRESH_TARGET_PR_HEAD_AND_REPLAN"
        if hint in {
                "CHAT_SOURCE_WORKDIR_MISSING", "CHAT_SOURCE_GIT_UNAVAILABLE",
                "CHAT_SOURCE_ROOT_MISMATCH", "CHAT_SOURCE_SHA_UNAVAILABLE",
                "CHAT_SOURCE_REQUIRED_FILE_MISSING", "CHAT_SOURCE_DIRTY_WORKTREE"}:
            return "HOST_SOURCE_CONTEXT_INVALID", "CHECK_TARGET_WORKDIR_AND_SOURCE_FILES"
        host_sha = record.get("host_sha")
        expected_sha = record.get("expected_sha")
        evidence = record.get("target_evidence")
        # Target receipts identify Gserver in host_sha, but server-core in
        # expected_sha/dispatcher_sha. Their difference is not source drift.
        target_receipt = isinstance(evidence, dict) and evidence.get("host_target") == "gserver"
        if (not target_receipt and isinstance(host_sha, str) and isinstance(expected_sha, str)
                and re.fullmatch(r"[a-f0-9]{40}", host_sha)
                and re.fullmatch(r"[a-f0-9]{40}", expected_sha)
                and host_sha != expected_sha):
            return "HOST_SOURCE_SHA_MISMATCH", "READBACK_HOST_SHA_AND_REPLAN_AUTHORIZED_ACTION"
        # Legacy complete stderr may explicitly say SOURCE_SHA_MISMATCH while
        # its old receipt lacks the true Host SHA. Keep the diagnostic hint,
        # but never treat it as proved: artifact restore/continuation demands
        # independently different authenticated Host and expected SHAs.
        if (str(record.get("stderr") or "").strip() == "SOURCE_SHA_MISMATCH"
                and not any(k + "_bytes" in record for k in ("stdout", "stderr"))):
            return "HOST_SOURCE_SHA_MISMATCH", "READBACK_HOST_SHA_AND_REPLAN_AUTHORIZED_ACTION"
        return "HOST_OPERATION_FAILED", "INSPECT_FAILURE_EVIDENCE_AND_REPLAN"
    if any(record.get(stream + "_preview_truncated") or record.get(stream + "_truncated") for stream in ("stdout", "stderr")):
        return "HOST_OUTPUT_PARTIAL", "READ_STORED_HOST_OUTPUT_CHUNKS_AND_CONTINUE"
    if any(stream + "_bytes" in record for stream in ("stdout", "stderr")):
        return "HOST_LEDGER_RECOVERY_REQUIRED", "READ_STORED_HOST_OUTPUT_CHUNKS_AND_CONTINUE"
    if record.get("state") == "PASS" and record.get("exit_code") == 0:
        return "HOST_OPERATION_PASSED", "RECHECK_MISSION_ACCEPTANCE_AND_CONTINUE"
    return "HOST_RESULT_UNVERIFIED", "INSPECT_HOST_RESULT_AND_REPLAN"

def emit(record, comment, verdict):
    print(f"SERVERCORE_BOUNDED_HOST_RESULT={'RETURNED' if verdict == 'OK' else verdict}")
    print(f"SERVERCORE_BOUNDED_HOST_REQUEST_ID={record.get('request_id')}")
    print(f"SERVERCORE_BOUNDED_HOST_COMMAND={record.get('command_id')}")
    print(f"SERVERCORE_BOUNDED_HOST_STATE={record.get('state')}")
    print(f"SERVERCORE_BOUNDED_HOST_EXIT_CODE={record.get('exit_code')}")
    print(f"SERVERCORE_BOUNDED_HOST_SHA={record.get('host_sha') or 'NONE'}")
    print(f"SERVERCORE_BOUNDED_HOST_EXPECTED_SHA={record.get('expected_sha') or 'NONE'}")
    print(f"SERVERCORE_BOUNDED_HOST_RESULT_URL={comment.get('html_url')}")
    observation, next_action = continuation_observation(record, verdict)
    print(f"CHAT_HOST_OBSERVATION={observation}")
    print(f"CHAT_NEXT_ACTION={next_action}")
    for stream in ("stdout", "stderr"):
        partial = bool(record.get(stream + "_preview_truncated") or record.get(stream + "_truncated") or stream + "_bytes" in record)
        print(f"CHAT_HOST_{stream.upper()}_COMPLETE={str(not partial).upper()}")
        if stream + "_sha256" in record:
            print(f"CHAT_HOST_{stream.upper()}_SHA256={record[stream + '_sha256']}")
        if stream + "_chars" in record:
            print(f"CHAT_HOST_{stream.upper()}_CHARS={record[stream + '_chars']}")
    # A metadata-only Issue record is a pointer to the Host ledger, not an
    # empty stdout/stderr result. Never misrepresent it as the full payload.
    metadata_only = any(stream + "_bytes" in record for stream in ("stdout", "stderr"))
    if metadata_only:
        print("CHAT_HOST_OUTPUT_TRANSPORT=HOST_LEDGER_ONLY")
        print(f"CHAT_HOST_OUTPUT_RECORD_REQUEST_ID={record.get('request_id')}")
        for stream in ("stdout", "stderr"):
            print(f"CHAT_HOST_{stream.upper()}_BYTES={record.get(stream + '_bytes', 'UNKNOWN')}")
        return
    for stream in ("stdout", "stderr"):
        text = str(record.get(stream) or "")
        print(f"SERVERCORE_BOUNDED_HOST_{stream.upper()}_BEGIN")
        print(text)
        print(f"SERVERCORE_BOUNDED_HOST_{stream.upper()}_END")


def stream_receipt_metadata(record, stream):
    """Prefer Host-ledger digests, fall back ONLY to complete legacy previews."""
    raw = record.get(stream)
    digest = record.get(stream + "_sha256")
    chars = record.get(stream + "_chars")
    count = record.get(stream + "_bytes")
    # Older Host publishers supplied complete small text previews but no SHA.
    # Never hash an empty preview for a metadata-only ledger pointer or a
    # truncated preview: it would misrepresent the actual Host output.
    if (digest is None and chars is None and isinstance(raw, str)
            and stream + "_bytes" not in record
            and not record.get(stream + "_preview_truncated")
            and not record.get(stream + "_truncated")):
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        chars = len(raw)
        count = len(raw.encode("utf-8"))
    if type(count) is not int or count < 0:
        count = None
    return {"chars": chars, "bytes": count, "sha256": digest,
            "complete": not bool(
                record.get(stream + "_preview_truncated") or
                record.get(stream + "_truncated") or
                stream + "_bytes" in record)}


def write_observation(path, request_id, record=None, comment=None, verdict=None):
    """Durable, secret-free receipt; never include stdout/stderr or private command text."""
    if not path:
        return
    if record is None:
        receipt = {"request_id": request_id, "observation": "HOST_RESULT_NOT_RETURNED",
                   "next_action": "POLL_SAME_REQUEST_ID_NO_REEXECUTION", "result_verified": False}
    else:
        observation, next_action = continuation_observation(record, verdict)
        receipt = {"request_id": request_id, "command_id": record.get("command_id"),
                   "state": record.get("state"), "exit_code": record.get("exit_code"),
                   "expected_sha": record.get("expected_sha"), "host_sha": record.get("host_sha"),
                   "result_url": (comment or {}).get("html_url"), "observation": observation,
                   "next_action": next_action, "result_verified": verdict == "OK",
                   "diagnostic_hint": record.get("diagnostic_hint"),
                   "source_truncated": any(bool(record.get(k + "_truncated"))
                                           for k in ("stdout", "stderr")),
                   "streams": {stream: stream_receipt_metadata(record, stream)
                               for stream in ("stdout", "stderr")}}
        if "target_evidence" in record:
            receipt["target_evidence"] = record["target_evidence"]
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(receipt, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def main(argv=None, fetch=gh_api, sleep=time.sleep, clock=time.monotonic, target_loader=load_target):
    parser = argparse.ArgumentParser()
    parser.add_argument("--repository", required=True)
    parser.add_argument("--issue", type=int, required=True)
    parser.add_argument("--fallback-issue", type=int, action="append", default=[])
    parser.add_argument("--request-id", required=True)
    parser.add_argument("--command-id", required=True)
    parser.add_argument("--expected-sha", required=True)
    parser.add_argument("--host-target", choices=["gserver"])
    parser.add_argument("--repo-sha")
    parser.add_argument("--command-sha256")
    parser.add_argument("--observation-json", default=None)
    # Gateway acceptance remains durable across a WSL restart. The observed
    # delayed result needed about eight minutes; keep the same ID for ten.
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--interval", type=int, default=3)
    parser.add_argument("--late-grace", type=int, default=0)
    args = parser.parse_args(argv)
    if args.host_target and (not SHA.fullmatch(args.repo_sha or "") or
                            not re.fullmatch(r"[0-9a-f]{64}", args.command_sha256 or "")):
        parser.error("target result requires repository SHA and command digest")
    if (args.issue < 1 or len(args.fallback_issue) > 8 or any(n < 1 for n in args.fallback_issue)
            or len(set(args.fallback_issue)) != len(args.fallback_issue) or args.issue in args.fallback_issue):
        parser.error("result Issue candidates invalid")
    if not 0 <= args.late_grace <= 60:
        parser.error("--late-grace must be between 0 and 60 seconds")
    if not 1 <= args.interval <= 60:
        parser.error("--interval must be between 1 and 60 seconds")
    if not REQ_ID.fullmatch(args.request_id) or not SHA.fullmatch(args.expected_sha):
        print("SERVERCORE_BOUNDED_HOST_RESULT=INPUT_INVALID")
        return 3
    try:
        target = target_loader()
        publishers = registered_publishers(target)
        registered_issues = [row["issue_number"] for row in candidate_targets(target)]
        allowed = set(registered_issues)
        if (args.repository != target["repository"] or
                any(n not in allowed for n in [args.issue, *args.fallback_issue])):
            raise ResultReceiptError("RESULT_RECEIPT_TARGET_NOT_ADMITTED")
    except (ValueError, TypeError, KeyError) as exc:
        code = str(exc) if isinstance(exc, ResultReceiptError) else "RESULT_PUBLISHER_AUTHORITY_NOT_ADMITTED"
        print("SERVERCORE_BOUNDED_HOST_RESULT=" + code)
        return 3
    since = (datetime.now(timezone.utc) - timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    def issue_path(issue):
        return f"repos/{args.repository}/issues/{issue}/comments?per_page=100&since={since}"
    path = issue_path(args.issue)
    # A caller-supplied fallback subset cannot narrow the canonical active
    # receipt uniqueness check. Historic source-bound lookup remains with
    # the existing late-receipt recovery, not this new-request active poll.
    fallback_issues = [*args.fallback_issue, *(n for n in registered_issues
                       if n != args.issue and n not in args.fallback_issue)]
    fallback_paths = [(issue, issue_path(issue)) for issue in fallback_issues]
    started = clock()
    deadline = started + max(1, min(args.timeout, 600))
    grace_used = False
    next_fallback = started + 30
    delay = args.interval
    max_delay = max(12, delay)
    api_failures = 0
    successful_reads = 0

    def emit_lookup_stats():
        # These count logical lookups, not HTTP requests or CHAT tool calls.
        print(f"SERVERCORE_BOUNDED_HOST_RESULT_LOOKUPS={successful_reads + api_failures}")
        print(f"SERVERCORE_BOUNDED_HOST_FAILED_LOOKUPS={api_failures}")
        print(f"SERVERCORE_BOUNDED_HOST_WAIT_SECONDS={max(0, clock() - started):.3f}")

    def receipt_error(error):
        print("SERVERCORE_BOUNDED_HOST_RESULT=" + str(error))
        print(f"SERVERCORE_BOUNDED_HOST_REQUEST_ID={args.request_id}")
        print("SERVERCORE_BOUNDED_HOST_NEXT_ACTION=POLL_SAME_REQUEST_ID_NO_REEXECUTION")
        write_observation(args.observation_json, args.request_id)
        emit_lookup_stats()
        return 3

    while True:
        failed_before = api_failures
        checked_issues = set()
        found_issue = None
        try:
            comment, record = find_result(fetch(path), args.request_id,
                                          repository=args.repository, issue_number=args.issue,
                                          publishers=publishers)
            successful_reads += 1
            checked_issues.add(args.issue)
            if record:
                found_issue = args.issue
        except ResultReceiptError as exc:
            return receipt_error(exc)
        except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired):
            api_failures += 1
            comment = record = None
        # Prefer the original dispatch target; scan standbys during prolonged
        # waits as before. On actual receipt discovery, complete the bounded
        # candidate lookups before declaring it unique across this request pool.
        if not record and fallback_paths and (clock() >= next_fallback or clock() >= deadline):
            next_fallback = clock() + 30
            for issue, alternate in fallback_paths:
                try:
                    comment, record = find_result(fetch(alternate), args.request_id,
                                                  repository=args.repository, issue_number=issue,
                                                  publishers=publishers)
                    successful_reads += 1
                    checked_issues.add(issue)
                except ResultReceiptError as exc:
                    return receipt_error(exc)
                except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired):
                    api_failures += 1
                    comment = record = None
                if record:
                    found_issue = issue
                    break
        if record:
            for issue, alternate in [(args.issue, path), *fallback_paths]:
                if issue == found_issue or issue in checked_issues:
                    continue
                try:
                    _, other = find_result(fetch(alternate), args.request_id,
                                           repository=args.repository, issue_number=issue,
                                           publishers=publishers)
                    successful_reads += 1
                except ResultReceiptError as exc:
                    return receipt_error(exc)
                except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired):
                    api_failures += 1
                    comment = record = None
                    break
                if other is not None:
                    return receipt_error(ResultReceiptError("RESULT_PUBLICATION_AMBIGUOUS"))
        if record:
            code, verdict = evaluate(record, args.request_id, args.command_id, args.expected_sha,
                                     host_target=args.host_target, repo_sha=args.repo_sha,
                                     command_sha256=args.command_sha256)
            emit(record, comment, verdict)
            write_observation(args.observation_json, args.request_id, record, comment, verdict)
            emit_lookup_stats()
            return code
        if clock() >= deadline:
            # A healthy lookup ending just before publication is not a Host
            # error. Extend only once, and only if the final lookup was healthy.
            if not grace_used and args.late_grace and api_failures == failed_before:
                grace_used = True
                deadline = clock() + args.late_grace
                print("SERVERCORE_BOUNDED_HOST_LATE_GRACE=ENTERED")
                delay = args.interval
                sleep(min(delay, args.late_grace))
                continue
            print("SERVERCORE_BOUNDED_HOST_RESULT=NOT_RETURNED")
            print(f"SERVERCORE_BOUNDED_HOST_REQUEST_ID={args.request_id}")
            print("SERVERCORE_BOUNDED_HOST_NEXT_ACTION=POLL_SAME_REQUEST_ID_NO_REEXECUTION")
            print(f"SERVERCORE_BOUNDED_HOST_ISSUE_API_READS={successful_reads}")
            print(f"SERVERCORE_BOUNDED_HOST_ISSUE_API_FAILURES={api_failures}")
            if api_failures and not successful_reads:
                print("SERVERCORE_BOUNDED_HOST_FAILURE_CLASS=ISSUE_API_UNAVAILABLE")
            elif api_failures:
                print("SERVERCORE_BOUNDED_HOST_FAILURE_CLASS=ISSUE_API_INTERMITTENT")
            else:
                print("SERVERCORE_BOUNDED_HOST_FAILURE_CLASS=REQUEST_RESULT_NOT_FOUND")
            write_observation(args.observation_json, args.request_id)
            emit_lookup_stats()
            return 2
        # Read immediately, then back off while the same request is pending.
        # Bound the final sleep by the deadline; never resubmit the operation.
        sleep(min(delay, max(0, deadline - clock())))
        delay = min(delay * 2, max_delay)


if __name__ == "__main__":
    sys.exit(main())
