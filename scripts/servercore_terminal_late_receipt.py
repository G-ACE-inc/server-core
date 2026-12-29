"""Read a delayed original Host receipt without dispatching or rewriting a Run."""
import base64
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone

try:
    from scripts import servercore_bounded_result_poll as poll
    from scripts import servercore_result_target as result_target
    from scripts.servercore_result_receipt import registered_publishers, ResultReceiptError
    from scripts.chat_host_observation_artifact_readback import validate
except ModuleNotFoundError:
    import servercore_bounded_result_poll as poll
    import servercore_result_target as result_target
    from servercore_result_receipt import registered_publishers, ResultReceiptError
    from chat_host_observation_artifact_readback import validate

OWNER = "G-ACE-inc/server-core"
WORKFLOW = ".github/workflows/chatgpt-live-api-verify.yml"
DISPATCH = "Common bounded Host gateway dispatch"
RESULT = "Bounded Host result return (request id correlated)"


def _blob_json(api, path, sha):
    blob = api(f"repos/{OWNER}/contents/{path}?ref={sha}")
    if (not isinstance(blob, dict) or blob.get("path") != path
            or blob.get("encoding") != "base64"):
        raise ValueError("LATE_REQUEST_SOURCE_UNVERIFIED")
    data = base64.b64decode("".join(blob["content"].split()), validate=True)
    if len(data) > 1048576:
        raise ValueError("LATE_SOURCE_OVERSIZED")
    digest = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
    if digest != blob.get("sha"):
        raise ValueError("LATE_SOURCE_BLOB_MISMATCH")
    value = json.loads(data)
    if not isinstance(value, dict):
        raise ValueError("LATE_SOURCE_INVALID")
    return value


def recover(checkpoint, current, jobs, api):
    """Return metadata only, using the original successful dispatch and exact source."""
    rid, sha, run_id = (checkpoint.get(k) for k in ("request_id", "source_sha", "run_id"))
    if (checkpoint.get("repository") != OWNER
            or checkpoint.get("observation") != "HOST_RESULT_NOT_RETURNED"
            or checkpoint.get("result_verified") is not False
            or not isinstance(rid, str) or not poll.REQ_ID.fullmatch(rid)
            or not isinstance(sha, str) or not poll.SHA.fullmatch(sha)
            or current.get("id") != run_id or current.get("head_sha") != sha
            or current.get("status") != "completed" or current.get("conclusion") != "failure"
            or str(current.get("path", "")).split("@", 1)[0] != WORKFLOW
            or (current.get("repository") or {}).get("full_name") != OWNER):
        return None
    failed = [j for j in jobs if j.get("conclusion") not in ("success", "skipped")]
    if len(failed) != 1 or failed[0].get("name") != "live-dogfood" or failed[0].get("conclusion") != "failure":
        return None
    steps = failed[0].get("steps") or []
    if ([s.get("name") for s in steps if s.get("conclusion") == "failure"] != [RESULT]
            or sum(s.get("name") == DISPATCH and s.get("conclusion") == "success" for s in steps) != 1):
        return None
    created = datetime.fromisoformat(current["created_at"].replace("Z", "+00:00"))
    if created.tzinfo is None:
        raise ValueError("LATE_RUN_TIME_INVALID")
    since = (created.astimezone(timezone.utc) - timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    request = _blob_json(api, f".github/chat-host-requests/{rid}.json", sha).get("bounded_host_request")
    if not isinstance(request, dict) or request.get("enabled") is not True or request.get("command_id") != "host.command":
        return None
    expected = request.get("expected_sha")
    if expected == "GITHUB_WORKFLOW_SHA":
        expected = sha
    if not isinstance(expected, str) or not poll.SHA.fullmatch(expected):
        raise ValueError("LATE_EXPECTED_SHA_INVALID")
    target = request.get("host_target")
    repo_sha = request.get("repo_sha")
    command_digest = None
    if target is not None:
        cmd = request.get("command")
        if (target != "gserver" or request.get("repository") != "seigo-gace/G-ACEserver"
                or not isinstance(cmd, str) or not isinstance(repo_sha, str) or not poll.SHA.fullmatch(repo_sha)):
            raise ValueError("LATE_TARGET_INVALID")
        # The original workflow uses shell command substitution, removing
        # trailing newlines from the command passed to the signed Sender.
        command_digest = hashlib.sha256(cmd.rstrip("\n").encode()).hexdigest()
    contract = _blob_json(api, "operations/github-project-bounded-host.json", sha).get("result_return")
    if (not isinstance(contract, dict) or contract.get("repository") != OWNER
            or contract.get("kind") != "github_issue_comment" or contract.get("marker") != poll.MARKER):
        raise ValueError("LATE_RESULT_TARGET_INVALID")
    extra = contract.get("successor_issue_numbers", [])
    if not isinstance(extra, list):
        raise ValueError("LATE_RESULT_TARGET_INVALID")
    issues = [contract.get("issue_number"), *extra]
    if len(issues) > 9 or any(type(n) is not int or n < 1 for n in issues) or len(set(issues)) != len(issues):
        raise ValueError("LATE_RESULT_TARGET_INVALID")
    # Original dispatch Source defines the bounded issue scope and identity.
    # Current explicitly admitted Publisher authority also applies to pre-field
    # legacy receipts. If the original Source had an authority registry, both
    # contracts must agree; old Source alone cannot reinstate revoked identity.
    try:
        publishers = registered_publishers(result_target.load_target())
        if "publisher_user_ids" in contract:
            publishers &= registered_publishers(contract)
            if not publishers:
                raise ResultReceiptError("RESULT_PUBLISHER_AUTHORITY_MISMATCH")
    except (ResultReceiptError, result_target.ResultTargetError) as exc:
        raise ValueError(str(exc)) from None
    matches = []
    needle = f"<!-- {poll.MARKER} request_id={rid} -->"
    for issue in issues:
        for page in range(1, 27):
            items = api(f"repos/{OWNER}/issues/{issue}/comments?per_page=100&since={since}&page={page}")
            if not isinstance(items, list) or len(items) > 100 or any(not isinstance(i, dict) for i in items):
                raise ValueError("LATE_COMMENT_PAGE_INVALID")
            for item in items:
                if needle not in str(item.get("body") or ""):
                    continue
                comment, record = poll.find_result([item], rid, repository=OWNER,
                                                   issue_number=issue, publishers=publishers)
                if comment is None and record is None:
                    # Known foreign author: its public locator is not a result.
                    continue
                if not isinstance(record, dict) or not comment:
                    raise ValueError("LATE_RECEIPT_INVALID")
                url = item.get("html_url")
                cid = item.get("id")
                if (type(cid) is not int or cid < 1
                        or url != f"https://github.com/{OWNER}/issues/{issue}#issuecomment-{cid}"
                        or datetime.fromisoformat(item["created_at"].replace("Z", "+00:00")) < created):
                    raise ValueError("LATE_RECEIPT_PROVENANCE_INVALID")
                matches.append((comment, record))
            if len(items) < 100:
                break
        else:
            raise ValueError("LATE_COMMENT_PAGINATION_INCOMPLETE")
    if not matches:
        return None
    if len(matches) != 1:
        raise ValueError("LATE_RECEIPT_AMBIGUOUS")
    comment, record = matches[0]
    _, verdict = poll.evaluate(record, rid, "host.command", expected,
        host_target=target, repo_sha=repo_sha, command_sha256=command_digest)
    state, code = record.get("state"), record.get("exit_code")
    if (verdict != "OK" or record.get("command_id") != "host.command"
            or record.get("expected_sha") != expected
            or state not in ("PASS", "FAIL") or type(code) is not int
            or not 0 <= code <= 255 or (state == "PASS") != (code == 0)):
        raise ValueError("LATE_RECEIPT_CORRELATION_FAILED")
    obs, action = poll.continuation_observation(record, verdict)
    return validate({
        "request_id": rid, "command_id": "host.command", "state": state, "exit_code": code,
        "expected_sha": expected, "host_sha": record.get("host_sha"),
        "result_url": comment["html_url"], "observation": obs, "next_action": action,
        "result_verified": True, "diagnostic_hint": record.get("diagnostic_hint"),
        "source_truncated": any(bool(record.get(k+"_truncated")) for k in ("stdout","stderr")),
        "streams": {k: poll.stream_receipt_metadata(record,k) for k in ("stdout","stderr")},
    }, rid)
