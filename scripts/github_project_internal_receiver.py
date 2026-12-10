#!/usr/bin/env python3
import argparse
import base64
import binascii
import hashlib
import fcntl
import hmac
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

from servercore_result_target import (candidate_targets, select_available_target,
                                      ResultTargetError, GITHUB_COMMENT_LIMIT)

from github_project_control import (
    ControlError,
    DEFAULT_CONTRACT,
    execute,
    gh_run,
    load_json,
    parse_json,
    validate_contract,
    validate_request,
)

RECEIVER_PATH = "/internal/github-project-control"
HEALTH_PATH = "/healthz"
EXPECTED_DESTINATION = "server-core-project-control"
MAX_BODY_BYTES = 16_384
DEFAULT_TOLERANCE_SECONDS = 300
# Use the existing Terminal target selector, but retain the separate Project
# Control result marker and the owner-adopted target pool.


class ReceiverError(RuntimeError):
    def __init__(self, code, status):
        super().__init__(code)
        self.code = code
        self.status = status


def fail(code, status):
    raise ReceiverError(code, status)


def decode_secret(value):
    if not isinstance(value, str) or not value:
        fail("DELIVERY_SECRET_MISSING", 503)
    if value.startswith("base64:"):
        try:
            decoded = base64.b64decode(value[len("base64:"):], validate=True)
        except (binascii.Error, ValueError):
            fail("DELIVERY_SECRET_INVALID", 503)
        if not decoded:
            fail("DELIVERY_SECRET_INVALID", 503)
        return decoded
    return value.encode("utf-8")


def read_secret():
    value = os.environ.get("GACE_PROJECT_CONTROL_DELIVERY_SECRET")
    file_path = os.environ.get("GACE_PROJECT_CONTROL_DELIVERY_SECRET_FILE")
    if value and file_path:
        fail("DELIVERY_SECRET_SOURCE_AMBIGUOUS", 503)
    if file_path:
        try:
            value = Path(file_path).read_text(encoding="utf-8").strip()
        except Exception:
            fail("DELIVERY_SECRET_FILE_UNREADABLE", 503)
    return decode_secret(value)


def verify_delivery(headers, body, *, secret=None, now=None, tolerance_seconds=None):
    if headers.get("x-gace-destination") != EXPECTED_DESTINATION:
        fail("DELIVERY_DESTINATION_INVALID", 401)
    message_id = headers.get("webhook-id")
    timestamp = headers.get("webhook-timestamp")
    signature = headers.get("webhook-signature")
    if not message_id or not timestamp or not signature:
        fail("DELIVERY_SIGNATURE_HEADERS_MISSING", 401)
    try:
        timestamp_int = int(timestamp)
    except ValueError:
        fail("DELIVERY_TIMESTAMP_INVALID", 401)
    current = int(time.time() if now is None else now)
    tolerance = DEFAULT_TOLERANCE_SECONDS if tolerance_seconds is None else int(tolerance_seconds)
    if tolerance < 1 or tolerance > 900:
        fail("DELIVERY_TOLERANCE_INVALID", 503)
    if abs(current - timestamp_int) > tolerance:
        fail("DELIVERY_TIMESTAMP_OUT_OF_RANGE", 401)
    if not signature.startswith("v1,"):
        fail("DELIVERY_SIGNATURE_INVALID", 401)
    try:
        supplied = base64.b64decode(signature[3:], validate=True)
    except (binascii.Error, ValueError):
        fail("DELIVERY_SIGNATURE_INVALID", 401)
    key = read_secret() if secret is None else secret
    expected = hmac.new(
        key,
        message_id.encode() + b"." + timestamp.encode() + b"." + body,
        hashlib.sha256,
    ).digest()
    if not hmac.compare_digest(supplied, expected):
        fail("DELIVERY_SIGNATURE_INVALID", 401)


def parse_request_body(body, contract):
    try:
        value = json.loads(body.decode("utf-8"))
    except Exception:
        fail("DELIVERY_JSON_INVALID", 422)
    try:
        return validate_request(value, contract)
    except ControlError as exc:
        fail(str(exc), 422)


def execution_status(code):
    if code in {"PROJECT_CONTROL_BUSY", "GH_COMMAND_TIMEOUT", "GH_COMMAND_FAILED", "GH_DEPENDENCY_MISSING"}:
        return 503
    if code.startswith("PROJECT_") or code.startswith("GH_"):
        return 503
    return 500


def result_marker(request):
    return f"<!-- gace-project-control-result:{request['id']} -->"


def pending_result_body(request):
    return "\n".join([
        result_marker(request),
        "G-ACE Project control execution pending; no success asserted.",
        f"- REQUEST_ID: {request['id']}",
        "- PROJECT_CONTROL_EXECUTION: PENDING",
        f"- ITEM_URL: {request['item_url']}",
        f"- FIELD: {request['field']}",
        f"- VALUE: {request['value']}",
    ])


def find_result_comment(request, contract, *, gh_fn=gh_run):
    """Read every page of the registered result pool before absence is inferred."""
    sink = contract["internal_event_transport"]["result_sink"]
    marker = result_marker(request)
    matches = []
    size = sink["dedupe_window_comments"]
    for target in candidate_targets(sink):
        path = f"repos/{target['repository']}/issues/{target['issue_number']}/comments"
        for page in range(1, GITHUB_COMMENT_LIMIT // size + 2):
            raw = gh_fn(["api", f"{path}?per_page={size}&page={page}"], contract)
            rows = parse_json(raw, "RESULT_SINK_READBACK_JSON_INVALID")
            if not isinstance(rows, list) or len(rows) > size:
                fail("RESULT_SINK_READBACK_INVALID", 503)
            for row in rows:
                if not isinstance(row, dict) or not isinstance(row.get("body"), str):
                    fail("RESULT_SINK_READBACK_INVALID", 503)
                body = row["body"]
                if marker in body.splitlines():
                    if (row.get("user") or {}).get("login") != contract["request_actor"]:
                        fail("RESULT_SINK_ORIGINAL_PUBLISHER_UNVERIFIED", 503)
                    matches.append(body)
            if len(rows) < size:
                break
        else:
            fail("RESULT_SINK_READBACK_INCOMPLETE", 503)
    if len(matches) > 1:
        fail("RESULT_SINK_DUPLICATE_MARKER", 503)
    if not matches:
        return None
    # An existing pre-effect receipt is an unresolved original intent. A
    # retry must not infer either success or permission to repeat the effect.
    if matches[0] == pending_result_body(request):
        fail("RESULT_SINK_ORIGINAL_OPERATION_UNRESOLVED", 503)
    lines = matches[0].splitlines()
    expected = [
        "- PROJECT_CONTROL_EXECUTION: PASS",
        f"- REQUEST_ID: {request['id']}",
        f"- ITEM_URL: {request['item_url']}",
        f"- FIELD: {request['field']}",
        f"- VALUE: {request['value']}",
        f"- READBACK: {request['value']}",
    ]
    mutation = [v for v in ("YES", "NO") if f"- MUTATION_PERFORMED: {v}" in lines]
    if not all(line in lines for line in expected) or len(mutation) != 1:
        fail("RESULT_SINK_ORIGINAL_RECEIPT_MISMATCH", 503)
    return {"REQUEST_ID": request["id"], "READBACK": request["value"],
            "MUTATION_PERFORMED": mutation[0]}


def verify_result_publisher(contract, *, gh_fn=gh_run):
    actor = parse_json(gh_fn(["api", "user"], contract), "RESULT_SINK_PUBLISHER_JSON_INVALID")
    if not isinstance(actor, dict) or actor.get("login") != contract["request_actor"]:
        fail("RESULT_SINK_PUBLISHER_UNVERIFIED", 503)


def select_result_target(contract, *, gh_fn=gh_run):
    """Reuse Terminal capacity and writable-target checks with the existing gh identity."""
    def runner(args, **_kwargs):
        if args[0] != "gh":
            fail("RESULT_SINK_COMMAND_INVALID", 503)
        return SimpleNamespace(returncode=0, stdout=gh_fn(args[1:], contract))
    try:
        return select_available_target(
            contract["internal_event_transport"]["result_sink"], runner=runner)
    except ResultTargetError as exc:
        fail(str(exc), 503)


def reserve_result_comment(request, contract, target, *, gh_fn=gh_run):
    if target not in candidate_targets(contract["internal_event_transport"]["result_sink"]):
        fail("RESULT_SINK_TARGET_INVALID", 503)
    body = pending_result_body(request)
    raw = gh_fn(["api", f"repos/{target['repository']}/issues/{target['issue_number']}/comments",
                 "-f", "body=" + body], contract)
    posted = parse_json(raw, "RESULT_SINK_RESERVATION_READBACK_INVALID")
    if (not isinstance(posted, dict) or type(posted.get("id")) is not int
            or posted["id"] <= 0 or posted.get("body") != body
            or posted.get("issue_url") != f"https://api.github.com/repos/{target['repository']}/issues/{target['issue_number']}"
            or (posted.get("user") or {}).get("login") != contract["request_actor"]):
        fail("RESULT_SINK_RESERVATION_READBACK_INVALID", 503)
    return posted["id"]


def publish_result_comment(request, result, contract, *, gh_fn=gh_run, prepared_target=None, reserved_id=None):
    if prepared_target is None:
        verify_result_publisher(contract, gh_fn=gh_fn)
        if find_result_comment(request, contract, gh_fn=gh_fn):
            return "ALREADY_PUBLISHED"
        prepared_target = select_result_target(contract, gh_fn=gh_fn)
    if prepared_target not in candidate_targets(contract["internal_event_transport"]["result_sink"]):
        fail("RESULT_SINK_TARGET_INVALID", 503)
    repository = prepared_target["repository"]
    issue_number = prepared_target["issue_number"]
    if result.get("REQUEST_ID") != request["id"] or result.get("READBACK") != request["value"]:
        fail("RESULT_SINK_RESULT_MISMATCH", 503)
    body = "\n".join([
        result_marker(request),
        "G-ACE Project control execution completed.",
        "",
        f"- REQUEST_ID: {request['id']}",
        "- PROJECT_CONTROL_EXECUTION: PASS",
        f"- ITEM_URL: {request['item_url']}",
        f"- FIELD: {request['field']}",
        f"- VALUE: {request['value']}",
        f"- READBACK: {result.get('READBACK')}",
        f"- MUTATION_PERFORMED: {result.get('MUTATION_PERFORMED')}",
        "- RUNTIME_EVIDENCE: receiver execution + exact Project field readback",
    ])
    if reserved_id is None:
        raw = gh_fn(["api", f"repos/{repository}/issues/{issue_number}/comments", "-f", "body=" + body], contract)
        posted = parse_json(raw, "RESULT_SINK_POST_READBACK_INVALID")
    else:
        if type(reserved_id) is not int or reserved_id <= 0:
            fail("RESULT_SINK_RESERVATION_READBACK_INVALID", 503)
        path = f"repos/{repository}/issues/comments/{reserved_id}"
        def read_exact():
            value = parse_json(gh_fn(["api", path], contract), "RESULT_SINK_POST_READBACK_INVALID")
            if (not isinstance(value, dict) or value.get("id") != reserved_id
                    or value.get("issue_url") != f"https://api.github.com/repos/{repository}/issues/{issue_number}"
                    or (value.get("user") or {}).get("login") != contract["request_actor"]
                    or value.get("body") not in (body, pending_result_body(request))):
                fail("RESULT_SINK_RESERVATION_READBACK_INVALID", 503)
            return value
        prior = read_exact()
        if prior["body"] == body:
            return "PUBLISHED"
        try:
            posted = parse_json(gh_fn(["api", "--method", "PATCH", path, "-f", "body=" + body], contract),
                                "RESULT_SINK_POST_READBACK_INVALID")
        except Exception:
            # Retry publication only, with the same comment and in-memory
            # original result. Never call the effect again. Unknown readback
            # or process death leaves PENDING for owner reconciliation.
            posted = read_exact()
            if posted["body"] != body:
                posted = parse_json(gh_fn(["api", "--method", "PATCH", path, "-f", "body=" + body], contract),
                                    "RESULT_SINK_POST_READBACK_INVALID")
        if (not isinstance(posted, dict) or posted.get("id") != reserved_id
                or posted.get("issue_url") != f"https://api.github.com/repos/{repository}/issues/{issue_number}"):
            fail("RESULT_SINK_POST_READBACK_INVALID", 503)
    if (not isinstance(posted, dict) or type(posted.get("id")) is not int
            or posted.get("body") != body
            or (posted.get("user") or {}).get("login") != contract["request_actor"]):
        fail("RESULT_SINK_POST_READBACK_INVALID", 503)
    return "PUBLISHED"


def execute_and_publish(request, contract, execute_fn, *, gh_fn=gh_run):
    """Use the existing owner-local lock for preflight, effect, and result publication."""
    lock_path = Path(os.environ.get(
        "GACE_PROJECT_CONTROL_LOCK",
        str(Path.home() / ".cache" / "gace" / "github-project-control.lock"),
    ))
    lock_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with lock_path.open("a+", encoding="utf-8") as lock_file:
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            fail("PROJECT_CONTROL_BUSY", 503)
        verify_result_publisher(contract, gh_fn=gh_fn)
        previous = find_result_comment(request, contract, gh_fn=gh_fn)
        if previous is not None:
            return previous, "ALREADY_PUBLISHED"
        # A full/unknown pool must not cause an effect with no result target.
        target = select_result_target(contract, gh_fn=gh_fn)
        # Persist the exact same operation marker in the existing result
        # comment BEFORE effect. Final publication updates this one comment.
        reserved_id = reserve_result_comment(request, contract, target, gh_fn=gh_fn)
        result = execute_fn(request, contract)
        return result, publish_result_comment(request, result, contract, prepared_target=target, reserved_id=reserved_id, gh_fn=gh_fn)


def make_handler(
    contract,
    *,
    secret=None,
    execute_fn=execute,
    publish_fn=publish_result_comment,
    now_fn=time.time,
):
    class Handler(BaseHTTPRequestHandler):
        server_version = "gace-project-control/1"

        def log_message(self, _format, *_args):
            return

        def send_json(self, status, payload, *, accepted=False):
            data = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            if accepted:
                self.send_header("x-gace-accepted", "true")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path != HEALTH_PATH:
                self.send_json(404, {"ok": False, "error": "NOT_FOUND"})
                return
            self.send_json(200, {"ok": True, "service": "github-project-control"})

        def do_POST(self):
            if self.path != RECEIVER_PATH:
                self.send_json(404, {"ok": False, "error": "NOT_FOUND"})
                return
            raw_length = self.headers.get("content-length")
            try:
                length = int(raw_length or "")
            except ValueError:
                self.send_json(411, {"ok": False, "error": "CONTENT_LENGTH_REQUIRED"})
                return
            if length < 1 or length > MAX_BODY_BYTES:
                self.send_json(413, {"ok": False, "error": "BODY_SIZE_INVALID"})
                return
            body = self.rfile.read(length)
            headers = {key.lower(): value for key, value in self.headers.items()}
            try:
                tolerance = int(os.environ.get(
                    "GACE_PROJECT_CONTROL_SIGNATURE_TOLERANCE_SECONDS",
                    str(DEFAULT_TOLERANCE_SECONDS),
                ))
                verify_delivery(headers, body, secret=secret, now=now_fn(), tolerance_seconds=tolerance)
                request = parse_request_body(body, contract)
                if publish_fn is publish_result_comment:
                    result, evidence = execute_and_publish(request, contract, execute_fn)
                else:
                    result = execute_fn(request, contract)
                    evidence = publish_fn(request, result, contract)
                self.send_json(
                    200,
                    {
                        "ok": True,
                        "request_id": result.get("REQUEST_ID"),
                        "readback": result.get("READBACK"),
                        "mutation_performed": result.get("MUTATION_PERFORMED"),
                        "result_evidence": evidence,
                    },
                    accepted=True,
                )
            except ReceiverError as exc:
                self.send_json(exc.status, {"ok": False, "error": exc.code})
            except ControlError as exc:
                code = str(exc)[:120]
                self.send_json(execution_status(code), {"ok": False, "error": code})
            except Exception:
                self.send_json(500, {"ok": False, "error": "INTERNAL_ERROR"})

    return Handler


def main():
    parser = argparse.ArgumentParser(
        description="Bounded internal HTTP receiver for GitHub Project #1 control"
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8788)
    parser.add_argument("--contract", default=str(DEFAULT_CONTRACT))
    args = parser.parse_args()

    if args.port < 1 or args.port > 65535:
        raise SystemExit("PORT_INVALID")
    contract = validate_contract(load_json(args.contract, "CONTRACT_JSON_INVALID"))
    secret = read_secret()
    server = ThreadingHTTPServer((args.host, args.port), make_handler(contract, secret=secret))
    server.serve_forever()


if __name__ == "__main__":
    raise SystemExit(main())
