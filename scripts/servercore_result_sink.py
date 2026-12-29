#!/usr/bin/env python3
"""Host-local bounded Host command result sink and GitHub result publisher.

The low-privilege Receiver reports the terminal result of each registered
command by request id over a fixed UNIX socket. This service redacts and
bounds stdout/stderr, persists one durable record per request id (first
terminal result wins), and publishes it once as a marker comment on the fixed
control Issue using the Host's existing GitHub CLI connection. No new token,
MCP, workflow or network listener.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import socketserver
import stat
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone

from servercore_result_target import (load_target, ResultTargetError, candidate_targets,
                                      select_available_target, check_capacity, GITHUB_COMMENT_LIMIT)
from types import SimpleNamespace
from servercore_result_receipt import (ResultReceiptError, registered_publishers,
                                       parse_result_body, find_bound_receipt, body_sha256, SHA256)

SOCKET_PATH = Path("/run/gace/servercore-result.sock")
RESULT_DIR = Path("/home/admin1/logs/servercore-bounded-results")
HOST_WRITER_RESULT_DIR = Path("/home/admin1/logs/servercore-service-deploy")
RESULT_TARGET = load_target()
RESULT_REPOSITORY = RESULT_TARGET["repository"]
RESULT_ISSUE = RESULT_TARGET["issue_number"]
MARKER = "GACE_BOUNDED_HOST_RESULT"
RECORD_SCHEMA = "gace.servercore-bounded-result.record/v1"
QUERY_SCHEMA = "gace.servercore-bounded-result.query/v1"
MAX_REQUEST = 16777216
STREAM_LIMIT = 4000  # GitHub comment preview only; durable sanitized record uses RECORD_LIMIT
RECORD_LIMIT = 20000
REQ_ID = re.compile(r"^req_[0-9a-f]{24}$")
SHA = re.compile(r"^[0-9a-f]{40}$")
COMMAND = re.compile(r"^[a-z][a-z0-9_.]{2,63}$")
STATES = {"PASS", "FAIL", "RETRYABLE"}
RECORD_KEYS = {"schema", "request_id", "command_id", "state", "exit_code", "host_sha",
               "expected_sha", "stdout", "stderr", "duration_ms"}
TERMINAL = {"PASS", "FAIL"}
_LOCK = threading.Lock()
_WAKE = threading.Event()

_SECRET_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{16,}\b"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"),
)
_KEYED = re.compile(r"(?i)\b([A-Za-z0-9_.-]*(?:secret|token|password|passwd|api[_-]?key|authorization|hmac|private[_-]?key)[A-Za-z0-9_.-]*)(\\?[\"']?\s*[:=]\s*)(\\?\"[^\"]*\"|'[^']*'|(?:(?!\\n)\S)+)")
_LONG = re.compile(r"[A-Za-z0-9+/=_-]{48,}")
_CTRL = re.compile(r"\x1b\[[0-9;]*[A-Za-z]|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class SinkError(Exception):
    pass


def redact(text):
    value = _CTRL.sub("", str(text))
    for pattern in _SECRET_PATTERNS:
        value = pattern.sub("<redacted>", value)
    value = _KEYED.sub(lambda m: m.group(1) + m.group(2) + "<redacted>", value)

    def long_token(match):
        token = match.group(0)
        if re.fullmatch(r"[0-9a-f]{64}", token):  # sha256 digests are evidence, not secrets
            return token
        return "<redacted>"
    return _LONG.sub(long_token, value)


def bound(text, limit=STREAM_LIMIT):
    value = redact(text)
    if len(value) <= limit:
        return value, False
    return value[:limit], True


def validate_record(value):
    if not isinstance(value, dict) or set(value) not in (RECORD_KEYS, RECORD_KEYS | {"target_evidence"}, RECORD_KEYS | {"target_evidence", "target_stream_metadata"}) or value.get("schema") != RECORD_SCHEMA:
        raise SinkError("RECORD_SHAPE_INVALID")
    if not isinstance(value["request_id"], str) or not REQ_ID.fullmatch(value["request_id"]):
        raise SinkError("REQUEST_ID_INVALID")
    if not isinstance(value["command_id"], str) or not COMMAND.fullmatch(value["command_id"]):
        raise SinkError("COMMAND_ID_INVALID")
    if value["state"] not in STATES:
        raise SinkError("STATE_INVALID")
    if type(value["exit_code"]) is not int or not -1 <= value["exit_code"] <= 255:
        raise SinkError("EXIT_CODE_INVALID")
    for key in ("host_sha", "expected_sha"):
        if not isinstance(value[key], str) or (value[key] and not SHA.fullmatch(value[key])):
            raise SinkError("SHA_INVALID")
    for key in ("stdout", "stderr"):
        if not isinstance(value[key], str):
            raise SinkError("STREAM_INVALID")
    if type(value["duration_ms"]) is not int or not 0 <= value["duration_ms"] <= 3_600_000:
        raise SinkError("DURATION_INVALID")
    if "target_evidence" in value:
        from servercore_gserver_target import EVIDENCE_KEYS, validate_result, GserverTargetError
        evidence = value["target_evidence"]
        if not isinstance(evidence, dict) or set(evidence) != EVIDENCE_KEYS or value["command_id"] != "host.command":
            raise SinkError("TARGET_EVIDENCE_INVALID")
        request = {"id": value["request_id"], "repo_sha": evidence.get("repo_sha"),
                   "expected_sha": value["expected_sha"], "command_sha256": evidence.get("command_sha256")}
        if not re.fullmatch(r"[0-9a-f]{64}", str(evidence.get("command_sha256", ""))):
            raise SinkError("TARGET_EVIDENCE_INVALID")
        try:
            validate_result({**value, **evidence}, request, metadata_only="target_stream_metadata" in value)
        except (GserverTargetError, TypeError, ValueError):
            raise SinkError("TARGET_EVIDENCE_INVALID") from None
    return value


def record_path(request_id, result_dir=None):
    if not REQ_ID.fullmatch(request_id or ""):
        raise SinkError("REQUEST_ID_INVALID")
    return Path(result_dir or RESULT_DIR) / (request_id + ".json")


def _write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path.parent, 0o700)  # mkdir mode is masked by the service UMask=0117 (no x bit)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(payload, stream, sort_keys=True, separators=(",", ":"))
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, path)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def read_record(request_id, result_dir=None):
    path = record_path(request_id, result_dir)
    if path.is_symlink() or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise SinkError("RECORD_UNREADABLE") from None
    return data if isinstance(data, dict) else None


def public_view(record):
    keep = ("request_id", "command_id", "state", "exit_code", "host_sha", "expected_sha",
            "stdout", "stderr", "stdout_truncated", "stderr_truncated", "duration_ms",
            "recorded_at", "attempts", "published", "target_evidence")
    return {k: record[k] for k in keep if k in record}


def accept_record(value, *, result_dir=None, now=None):
    validate_record(value)
    stdout, out_cut = redact(value["stdout"]), False
    stderr, err_cut = redact(value["stderr"]), False
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with _LOCK:
        existing = read_record(value["request_id"], result_dir)
        attempts = int(existing.get("attempts", 0)) + 1 if existing else 1
        if existing and existing.get("state") in TERMINAL:
            # First terminal result wins. A separately authenticated Gserver
            # result ACK retires its durable publication marker, so only an
            # exact target-bound replay may receive a successful duplicate ACK.
            if "target_evidence" in value or "target_evidence" in existing:
                identity = ("request_id", "command_id", "state", "exit_code",
                            "host_sha", "expected_sha", "target_evidence")
                if (any(existing.get(key) != value.get(key) for key in identity)
                        or existing.get("stdout") != stdout
                        or existing.get("stderr") != stderr
                        or (("target_stream_metadata" in value) != ("source_truncated" in existing.get("target_stream_metadata", {}).get("stdout", {})))
                        or ("target_stream_metadata" in value and existing.get("target_stream_metadata") != value["target_stream_metadata"])):
                    raise SinkError("TARGET_RESULT_REPLAY_CONFLICT")
            # Legacy unbound receipts retain first-terminal-wins semantics.
            return {"state": "DUPLICATE", "recorded_state": existing["state"], "attempts": attempts}
        record = {"request_id": value["request_id"], "command_id": value["command_id"],
                  "state": value["state"], "exit_code": value["exit_code"],
                  "host_sha": value["host_sha"], "expected_sha": value["expected_sha"],
                  "stdout": stdout, "stderr": stderr, "stdout_truncated": out_cut,
                  "stderr_truncated": err_cut, "duration_ms": value["duration_ms"],
                  "recorded_at": stamp, "attempts": attempts, "published": None}
        if "target_evidence" in value:
            record["target_evidence"] = dict(value["target_evidence"])
            # Preserve validated raw stream metadata without storing raw output.
            record["target_stream_metadata"] = value.get("target_stream_metadata") or {
                stream: {"chars": len(value[stream]),
                         "bytes": len(value[stream].encode("utf-8")),
                         "sha256": hashlib.sha256(value[stream].encode("utf-8")).hexdigest()}
                for stream in ("stdout", "stderr")
            }
            if "target_stream_metadata" in value:
                for stream in ("stdout", "stderr"):
                    record[stream + "_truncated"] = record["target_stream_metadata"][stream]["source_truncated"]
        _write(record_path(value["request_id"], result_dir), record)
    if record["state"] in TERMINAL:
        _WAKE.set()
    return {"state": "RECORDED", "recorded_state": record["state"], "attempts": attempts}


def trusted_writer_metadata(record, *, writer_dir=HOST_WRITER_RESULT_DIR):
    """Read exact Host writer ledger for stream hashes, never public raw text.

    The Receiver replaces multi-MB data with a *locator string*, so hashing
    the Result Sink's stdout produces a hash of the locator, not the output.
    Only the separately persisted same-request Writer ledger is authoritative.
    """
    if record.get("command_id") != "host.command":
        return None
    rid = record.get("request_id")
    if not isinstance(rid, str) or not REQ_ID.fullmatch(rid):
        raise SinkError("WRITER_REQUEST_INVALID")
    path = Path(writer_dir) / (rid + ".json")
    if path.is_symlink():
        raise SinkError("WRITER_LEDGER_SYMLINK")
    if not path.is_file():
        # A stored-output locator proves that the Receiver did not carry the
        # original bytes; publishing its digest would forge output evidence.
        if any("GACE_HOST_OUTPUT_STORED" in str(record.get(stream) or "")
               for stream in ("stdout", "stderr")):
            raise SinkError("WRITER_LEDGER_REQUIRED_FOR_STORED_OUTPUT")
        return None  # Pre-execution admission rejection has no Writer ledger.
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise SinkError("WRITER_LEDGER_UNREADABLE") from None
    # The Writer executes the *target repository*, so raw.source_sha is
    # request.repo_sha. The Result Sink receipt's record.host_sha instead
    # identifies the shared server-core Dispatcher checkout. Equating these
    # two SHAs worked only when the target was server-core itself; for every
    # other registered repository it permanently blocked result publication.
    # Receiver already verifies the immutable writer request id, repository
    # and target SHA against the original admitted request before Sink write.
    target_repo = raw.get("repository") if isinstance(raw, dict) else None
    target_sha = raw.get("source_sha") if isinstance(raw, dict) else None
    writer_execution_failed = bool(
        isinstance(raw, dict) and raw.get("state") == "FAIL"
        and raw.get("failure_class") == "HOST_COMMAND_EXECUTION_FAILED"
        and raw.get("exit_code") is None
        and "stdout" not in raw and "stderr" not in raw
        and record.get("state") == "FAIL" and record.get("exit_code") == 1)
    if (not isinstance(raw, dict) or raw.get("request_id") != rid
            or not isinstance(target_repo, str)
            or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", target_repo)
            or not isinstance(target_sha, str) or not SHA.fullmatch(target_sha)
            or (target_repo == RESULT_REPOSITORY and target_sha != record.get("host_sha"))
            or (not writer_execution_failed and raw.get("exit_code") != record.get("exit_code"))
            or (raw.get("state") == "HOST_COMMAND_PASS") != (record.get("state") == "PASS")):
        raise SinkError("WRITER_LEDGER_CORRELATION_MISMATCH")
    if writer_execution_failed:
        return {"unavailable": True}  # timeout/OS error: original streams unknown
    meta = {}
    for name in ("stdout", "stderr"):
        value = raw.get(name)
        if not isinstance(value, str):
            raise SinkError("WRITER_LEDGER_STREAM_INVALID")
        data = value.encode("utf-8")
        meta[name] = {"bytes": len(data), "chars": len(value),
                      "sha256": hashlib.sha256(data).hexdigest()}
    # Preserve ONLY a recognized source-bound preflight error marker (never
    # the private stderr). It is a diagnostic hint, not causal proof by itself.
    source_errors = {
        70: "CHAT_SOURCE_WORKDIR_MISSING",
        71: "CHAT_SOURCE_GIT_UNAVAILABLE",
        72: "CHAT_SOURCE_ROOT_MISMATCH",
        73: "CHAT_SOURCE_SHA_UNAVAILABLE",
        74: "CHAT_SOURCE_SHA_MISMATCH",
        75: "CHAT_SOURCE_REQUIRED_FILE_MISSING",
        76: "CHAT_SOURCE_DIRTY_WORKTREE",
    }
    marker = source_errors.get(raw.get("exit_code"))
    if (raw.get("source_preflight") is True
            and raw.get("source_preflight_failure") is True
            and raw.get("state") == "FAIL"
            and marker and str(raw.get("stderr") or "").strip() == marker):
        meta["diagnostic_hint"] = marker
    return meta


def comment_body(record, *, writer_dir=HOST_WRITER_RESULT_DIR):
    view = public_view(record)
    view.pop("published", None)
    # The authorized Host Writer ledger is the source of full Host stream
    # digest/length, not the Receiver's GACE_HOST_OUTPUT_STORED locator.
    # A remote target must never inherit the Contabo-local Writer's evidence.
    writer = None if "target_evidence" in record else trusted_writer_metadata(record, writer_dir=writer_dir)
    if writer and writer.get("diagnostic_hint"):
        view["diagnostic_hint"] = writer["diagnostic_hint"]
    # Issue is an index/status surface; never include any Host output text.
    for stream in ("stdout", "stderr"):
        full = str(record.get(stream) or "")
        if writer and writer.get("unavailable") is True:
            # Never invent a zero-byte stdout/stderr digest for a Writer crash
            # or timeout where original output is unavailable.
            view[stream + "_chars"] = None
            view[stream + "_bytes"] = None
            view[stream + "_sha256"] = None
            view[stream + "_preview_truncated"] = True
            view[stream] = ""
            continue
        evidence = (writer or record.get("target_stream_metadata") or {}).get(stream)
        if evidence is not None:
            view[stream + "_chars"] = evidence["chars"]
            view[stream + "_bytes"] = evidence["bytes"]
            view[stream + "_sha256"] = evidence["sha256"]
            view[stream + "_origin"] = (
                "GSERVER_WRITER_ATTESTED_RAW" if "source_truncated" in evidence
                else "GSERVER_VALIDATED_TARGET_RAW" if "target_evidence" in record
                else "HOST_WRITER_LEDGER_RAW")
            view[stream + "_preview_truncated"] = evidence["bytes"] != 0
            if "source_truncated" in evidence:
                view[stream + "_source_bytes"] = evidence["source_bytes"]
                view[stream + "_source_sha256"] = evidence["source_sha256"]
        else:
            view[stream + "_chars"] = len(full)
            view[stream + "_bytes"] = len(full.encode("utf-8"))
            view[stream + "_sha256"] = hashlib.sha256(full.encode("utf-8")).hexdigest()
            view[stream + "_preview_truncated"] = bool(full)
        view[stream] = ""
    lines = [
        f"<!-- {MARKER} request_id={record['request_id']} -->",
        f"[{MARKER}] request_id={record['request_id']}",
        f"SERVERCORE_BOUNDED_HOST_REQUEST_ID={record['request_id']}",
        f"SERVERCORE_BOUNDED_HOST_COMMAND={record['command_id']}",
        f"SERVERCORE_BOUNDED_HOST_STATE={record['state']}",
        f"SERVERCORE_BOUNDED_HOST_EXIT_CODE={record['exit_code']}",
        f"SERVERCORE_BOUNDED_HOST_SHA={record['host_sha'] or 'NONE'}",
        f"SERVERCORE_BOUNDED_HOST_EXPECTED_SHA={record['expected_sha'] or 'NONE'}",
        "",
        "```json",
        json.dumps(view, sort_keys=True, ensure_ascii=False, indent=1),
        "```",
    ]
    return "\n".join(lines)


GH_CANDIDATES = ("/home/admin1/bin/gh", "/usr/local/bin/gh", "/usr/bin/gh")


def gh_binary(candidates=GH_CANDIDATES):
    """The user systemd PATH does not include ~/bin; use only fixed absolute candidates."""
    for candidate in candidates:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    raise SinkError("GH_BINARY_MISSING")


def _gh(args, stdin=None, timeout=40):
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": os.environ.get("HOME", "/home/admin1"),
           "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1"}
    try:
        result = subprocess.run([gh_binary(), *args], input=stdin, capture_output=True, text=True,
                                timeout=timeout, check=False, env=env)
    except (OSError, subprocess.TimeoutExpired):
        raise SinkError("GH_EXECUTION_FAILED") from None
    if result.returncode:
        if "Commenting is disabled on issues with more than 2500 comments" in result.stderr:
            raise SinkError("RESULT_TARGET_CAPACITY_EXHAUSTED")
        raise SinkError("GH_COMMAND_FAILED")
    return result.stdout


def find_published(request_id, since, runner=_gh, *, target=None,
                   expected_body=None, expected_body_sha256=None):
    """Look for the exact marker over the receipt's entire publication window.

    One filtered request in normal traffic. All matching pages are required
    before concluding that a retry may safely publish; otherwise a previously
    accepted POST could be duplicated during a busy period.
    """
    target = target or current_publish_target()
    issue_path = f"repos/{target['repository']}/issues/{target['issue_number']}"
    path = f"{issue_path}/comments?per_page=100&since={since}"
    pages = json.loads(runner(["api", "--paginate", "--slurp", path]))
    if not isinstance(pages, list) or not pages or any(
            not isinstance(page, list) or any(not isinstance(item, dict) for item in page)
            for page in pages):
        raise SinkError("GH_COMMENT_PAGES_INVALID")
    try:
        publishers = registered_publishers(target)
        expected = parse_result_body(expected_body, request_id)
        item, _ = find_bound_receipt(
            [comment for page in pages for comment in page], request_id=request_id,
            repository=target["repository"], issue_number=target["issue_number"],
            publishers=publishers, expected=expected if expected_body_sha256 is None else None,
            expected_body_sha256=expected_body_sha256)
    except ResultReceiptError as exc:
        raise SinkError(str(exc)) from None
    return {"comment_id": item["id"], "url": item["html_url"]} if item else None


def current_publish_target():
    """Re-read the checked-in target for each unpublished result, without a Sink restart.

    Never switch targets midway through one receipt; the caller snapshots it.
    Existing published receipts retain their original URL and are not replayed.
    """
    try:
        return load_target()
    except (ResultTargetError, OSError, ValueError) as exc:
        raise SinkError("RESULT_TARGET_CONTRACT_UNAVAILABLE") from None


def publish_record(request_id, *, result_dir=None, runner=_gh, now=None, writer_dir=HOST_WRITER_RESULT_DIR):
    record = read_record(request_id, result_dir)
    if not record or record.get("state") not in TERMINAL or record.get("published") or record.get("discarded"):
        return None
    # The canonical source controls the candidate set. A receipt pin is
    # written BEFORE any POST, so a crash/unknown response cannot silently
    # move that request to a new Issue and create duplicate receipts.
    contract = current_publish_target()
    try:
        publishers = registered_publishers(contract)
    except ResultReceiptError as exc:
        raise SinkError(str(exc)) from None
    # Active placement is not historical receipt lookup authority. Deny an
    # inactive/retired pin before rendering content, touching old writer
    # evidence, reading comment APIs or attempting any publication.
    targets = {t["issue_number"]: t for t in candidate_targets(contract)}
    pinned = record.get("publication_issue")
    if pinned is not None and (type(pinned) is not int or pinned not in targets):
        raise SinkError("RESULT_PUBLICATION_PIN_NOT_REGISTERED")
    try:
        expected_body = comment_body(record, writer_dir=writer_dir)
        expected_digest = body_sha256(expected_body)
    except ResultReceiptError as exc:
        raise SinkError(str(exc)) from None
    previous_digest = record.get("publication_body_sha256")
    if previous_digest is not None and (not isinstance(previous_digest, str) or not SHA256.fullmatch(previous_digest)):
        raise SinkError("RESULT_PUBLICATION_BODY_PIN_INVALID")
    recorded = datetime.strptime(record["recorded_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    since = (recorded - timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
    target = targets[pinned] if pinned is not None else contract
    found = None
    # The durable pin identifies the intended POST destination. Because
    # historical results may predate the pin protocol, every registered
    # receipt target must be checked before certifying uniqueness or a new
    # POST. A known pin cannot authorize a receipt from another Issue.
    scan_order = ([target] + [c for c in targets.values() if c["issue_number"] != pinned]
                  if pinned is not None else list(targets.values()))
    for candidate in scan_order:
        observed = find_published(request_id, since, runner, target=candidate,
                                   expected_body=expected_body, expected_body_sha256=previous_digest)
        if observed:
            if found is not None:
                raise SinkError("RESULT_PUBLICATION_AMBIGUOUS")
            if pinned is not None and candidate["issue_number"] != pinned:
                raise SinkError("RESULT_PUBLICATION_PIN_CONFLICT")
            target, found = candidate, observed
    if not found and len(targets) > 1:
        def capacity_runner(args, **_kwargs):
            return SimpleNamespace(returncode=0, stdout=runner(args[1:]))
        try:
            if pinned is None:
                chosen = select_available_target(contract, runner=capacity_runner)
            else:
                # Already admitted receipts can consume the reserve above the
                # dispatch ceiling. Repin only after verified absence and
                # confirmed physical exhaustion or closure, not API failure.
                try:
                    check_capacity({**target, "dispatch_comment_ceiling": GITHUB_COMMENT_LIMIT},
                                   runner=capacity_runner)
                    chosen = target
                except ResultTargetError as exc:
                    if str(exc) not in ("RESULT_TARGET_CAPACITY_EXHAUSTED", "RESULT_TARGET_NOT_WRITABLE"):
                        raise
                    chosen = select_available_target(contract, runner=capacity_runner, excluded=(pinned,))
        except ResultTargetError as exc:
            raise SinkError(str(exc)) from None
        if chosen["issue_number"] != target["issue_number"]:
            target = chosen
            found = find_published(request_id, since, runner, target=target,
                               expected_body=expected_body, expected_body_sha256=previous_digest)
    if not found:
        if previous_digest is not None and expected_digest != previous_digest:
            raise SinkError("RESULT_PUBLICATION_BODY_CHANGED")
        # Verify the existing GH CLI owner identity before a new POST. No
        # credential is read, printed, changed, or selected by the caller.
        user = json.loads(runner(["api", "user"]))
        publisher = user.get("id") if isinstance(user, dict) else None
        if type(publisher) is not int or publisher not in publishers:
            raise SinkError("RESULT_PUBLISHER_AUTHORITY_MISMATCH")
        with _LOCK:
            current = read_record(request_id, result_dir)
            if current.get("published"):
                return current["published"]
            if (current.get("publication_issue") != pinned or
                    current.get("publication_body_sha256") != previous_digest or
                    body_sha256(comment_body(current, writer_dir=writer_dir)) != expected_digest):
                raise SinkError("RESULT_PUBLICATION_PIN_CONFLICT")
            current["publication_issue"] = target["issue_number"]
            current["publication_body_sha256"] = expected_digest
            _write(record_path(request_id, result_dir), current)
        payload = json.dumps({"body": expected_body})
        out = runner(["api", "-X", "POST", f"repos/{target['repository']}/issues/{target['issue_number']}/comments",
                      "--input", "-"], stdin=payload)
        data = json.loads(out)
        try:
            item, _ = find_bound_receipt(
                [data], request_id=request_id, repository=target["repository"],
                issue_number=target["issue_number"], publishers=publishers,
                expected_body_sha256=expected_digest)
        except ResultReceiptError as exc:
            raise SinkError(str(exc)) from None
        if item is None:
            raise SinkError("RESULT_PUBLICATION_POST_RECEIPT_UNVERIFIED")
        found = {"comment_id": item["id"], "url": item["html_url"]}
    with _LOCK:
        current = read_record(request_id, result_dir)
        existing = current.get("published")
        if existing:
            if any(existing.get(key) != found[key] for key in ("comment_id", "url")):
                raise SinkError("RESULT_PUBLICATION_RECEIPT_CONFLICT")
            return existing
        if current.get("publication_issue") not in (pinned, target["issue_number"]):
            raise SinkError("RESULT_PUBLICATION_PIN_CONFLICT")
        # Legacy unpinned or verified rollover readback now records its exact
        # result destination, without executing the original Host command.
        current["publication_issue"] = target["issue_number"]
        current["published"] = {**found, "at": (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")}
        _write(record_path(request_id, result_dir), current)
    return found


def pending_ids(result_dir=None, *, settled=None):
    """Scan the ledger, re-reading changed or unfinished receipts only.

    The optional process-local cache is not authority: atomic replacement or
    any file metadata change invalidates it, and restart scans all records.
    Never cache pending, retryable, or unreadable records.
    """
    base = Path(result_dir or RESULT_DIR)
    ids = []
    seen = set()
    if base.is_dir():
        for path in sorted(base.glob("req_*.json")):
            if not REQ_ID.fullmatch(path.stem):
                continue
            try:
                info = path.lstat()
                if not stat.S_ISREG(info.st_mode):
                    continue
                stamp = (info.st_dev, info.st_ino, info.st_size,
                         info.st_mtime_ns, info.st_ctime_ns)
                key = str(path)
                seen.add(key)
                if settled is not None and settled.get(key) == stamp:
                    continue
                if settled is not None:
                    settled.pop(key, None)
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(data, dict) or data.get("request_id") != path.stem:
                continue
            if data.get("state") in TERMINAL:
                if not data.get("published") and not data.get("discarded"):
                    ids.append(path.stem)
                elif settled is not None and len(settled) < 20000:
                    settled[key] = stamp
    if settled is not None:
        for key in set(settled) - seen:
            settled.pop(key, None)
    return ids


def pending_capacity_snapshot(result_dir=None, writer_dir=None):
    """Count observable pending receipts/Writer markers without mutating ledgers.

    This is a read-only instantaneous observation, not a dispatch reservation.
    An unreadable or non-regular record makes completeness UNKNOWN, not zero.
    """
    base = Path(result_dir or RESULT_DIR)
    writer = Path(writer_dir or HOST_WRITER_RESULT_DIR)
    pending = set()
    settled = set()
    markers = set()
    retryable = 0
    invalid = 0
    scanned = 0

    def listing(directory, pattern):
        if directory.is_symlink() or not directory.is_dir():
            raise OSError("ledger unavailable")
        return sorted(directory.glob(pattern))

    try:
        paths = listing(base, "req_*.json")
    except OSError:
        paths = []
        invalid += 1
    for path in paths:
        if not REQ_ID.fullmatch(path.stem):
            invalid += 1
            continue
        scanned += 1
        try:
            before = path.lstat()
            if not stat.S_ISREG(before.st_mode):
                raise ValueError()
            record = json.loads(path.read_text(encoding="utf-8"))
            after = path.lstat()
            stamp = lambda st: (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
            if stamp(before) != stamp(after):
                raise ValueError()
            if (not isinstance(record, dict) or record.get("request_id") != path.stem
                    or record.get("schema", RECORD_SCHEMA) != RECORD_SCHEMA
                    or record.get("state") not in STATES):
                raise ValueError()
            if record.get("state") in TERMINAL:
                if record.get("published") or record.get("discarded"):
                    settled.add(path.stem)
                else:
                    pending.add(path.stem)
            elif record.get("state") == "RETRYABLE":
                retryable += 1
        except (OSError, ValueError, TypeError):
            invalid += 1
    try:
        writer_paths = listing(writer, "req_*.publish-pending")
    except OSError:
        writer_paths = []
        invalid += 1
    for marker in writer_paths:
        try:
            if not REQ_ID.fullmatch(marker.stem) or not stat.S_ISREG(marker.lstat().st_mode):
                raise ValueError()
            markers.add(marker.stem)
        except (OSError, ValueError):
            invalid += 1
    return {"status": "UNKNOWN" if invalid else "OBSERVED",
            "sink_records_scanned": scanned, "unpublished_terminal": len(pending),
            "retryable_records": retryable, "writer_pending_markers": len(markers),
            "writer_markers_already_settled": len(markers & settled),
            "known_unsettled_receipt_ids": len(pending | (markers - settled)),
            "invalid_or_unavailable": invalid, "dispatch_reservation": False}


def discard_failed_record(request_id, *, result_dir=None, now=None):
    """Retire one unpublished failed receipt without erasing its evidence.

    The publisher service must be stopped before an operator invokes this from
    another process; the in-process lock alone cannot serialize a live POST.
    """
    with _LOCK:
        record = read_record(request_id, result_dir)
        if not record or record.get("request_id") != request_id:
            raise SinkError("DISCARD_RECORD_NOT_FOUND")
        if record.get("state") != "FAIL" or record.get("published"):
            raise SinkError("DISCARD_NOT_UNPUBLISHED_FAILURE")
        if record.get("discarded"):
            return record["discarded"]
        disposition = {"reason": "OWNER_DISCARD_FAILED_RESULT",
                       "at": (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")}
        record["discarded"] = disposition
        _write(record_path(request_id, result_dir), record)
        return disposition


def publisher_retry_seconds(failure_count, interval=15):
    """Bound retries without ever abandoning a durable terminal result."""
    return min(300, max(interval, 1) * (2 ** min(max(failure_count - 1, 0), 8)))


def recover_accepted_host_results(result_dir=None, writer_dir=HOST_WRITER_RESULT_DIR):
    """Recover result-only pending markers, never execute or replay commands."""
    markers = list(Path(writer_dir).glob("req_*.publish-pending"))
    if not markers:
        return
    try:
        from servercore_service_deploy_socket import (
            accepted_host_result_record, read_result, sync_result_directory)
    except ImportError:
        # During a partial rollback retain the pending markers and keep
        # ordinary Sink publication running; do not attempt command recovery.
        print("ACCEPTED_HOST_RESULT_READER_UNAVAILABLE", flush=True)
        return
    for marker in markers:
        rid = marker.stem
        if not REQ_ID.fullmatch(rid) or marker.is_symlink() or not marker.is_file():
            continue
        try:
            raw_path = Path(writer_dir) / (rid + ".json")
            if raw_path.is_symlink():
                raise SinkError("WRITER_LEDGER_SYMLINK")
            raw = read_result(rid, writer_dir)
            if not raw or raw.get("state") == "RUNNING":
                continue
            if raw.get("request_id") != rid:
                raise SinkError("WRITER_LEDGER_CORRELATION_MISMATCH")
            value = accepted_host_result_record(raw)
            accept_record({"schema": RECORD_SCHEMA, **value}, result_dir=result_dir)
            saved = read_record(rid, result_dir)
            keys = ("request_id", "command_id", "state", "exit_code", "host_sha", "expected_sha")
            if (not saved or any(saved.get(k) != value[k] for k in keys)
                    or any(saved.get(k) != redact(value[k]) for k in ("stdout", "stderr"))):
                raise SinkError("ACCEPTED_RESULT_CORRELATION_MISMATCH")
            # Do not retire the recovery marker until the Sink's own
            # durable receipt survives a process/Host restart.
            saved_path = record_path(rid, result_dir)
            with saved_path.open("rb") as stream:
                os.fsync(stream.fileno())
            sync_result_directory(saved_path.parent)
            marker.unlink(missing_ok=True)
            sync_result_directory(marker.parent)
        except Exception:
            # Preserve all raw evidence; a corrupt or conflicting row is not
            # a successful return. Never print raw streams or command content.
            print("ACCEPTED_HOST_RESULT_RECOVERY_PENDING request_id=" + rid, flush=True)


def publisher_loop(result_dir=None, runner=_gh, interval=15):
    failures = {}
    retry_at = {}
    settled = {}
    while True:
        _WAKE.wait(interval)
        _WAKE.clear()
        recover_accepted_host_results(result_dir)
        for request_id in pending_ids(result_dir, settled=settled):
            if time.monotonic() < retry_at.get(request_id, 0):
                continue
            try:
                publish_record(request_id, result_dir=result_dir, runner=runner)
                failures.pop(request_id, None)
                retry_at.pop(request_id, None)
            except (SinkError, ValueError, KeyError, OSError) as exc:
                failures[request_id] = failures.get(request_id, 0) + 1
                retry_at[request_id] = time.monotonic() + publisher_retry_seconds(failures[request_id], interval)
                print(f"RESULT_PUBLISH_FAILED request_id={request_id} class={type(exc).__name__}:{str(exc)[:60]}",
                      flush=True)


from servercore_host_output_cipher_inbox import InboxError, SCHEMA as CIPHER_SCHEMA, store as store_cipher_chunk


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(30)
        try:
            raw = self.rfile.readline(MAX_REQUEST + 1)
            if not raw or len(raw) > MAX_REQUEST or not raw.endswith(b"\n"):
                raise SinkError("REQUEST_SIZE_DENIED")
            value = json.loads(raw.decode("utf-8"))
            if isinstance(value, dict) and value.get("schema") == CIPHER_SCHEMA:
                reply = {"ok": True, **store_cipher_chunk(value)}
            elif isinstance(value, dict) and value.get("schema") == QUERY_SCHEMA and set(value) == {"schema", "request_id"}:
                record = read_record(value["request_id"])
                reply = {"ok": True, "found": bool(record), "record": public_view(record) if record else None}
            else:
                reply = {"ok": True, **accept_record(value)}
        except InboxError as exc:
            reply = {"ok": False, "error": str(exc)[:80]}
        except SinkError as exc:
            reply = {"ok": False, "error": str(exc)[:80]}
        except (ValueError, UnicodeError, TypeError, KeyError):
            reply = {"ok": False, "error": "REQUEST_INVALID"}
        except Exception:
            reply = {"ok": False, "error": "INTERNAL_ERROR"}
        self.wfile.write((json.dumps(reply, separators=(",", ":")) + "\n").encode("utf-8"))


def run_publisher(*args, **kwargs):
    """A dead publisher must be observed without exposing exception contents."""
    try:
        publisher_loop(*args, **kwargs)
    except Exception:
        # The existing publication path retains its durable pin/unknown state.
        # Never log an unexpected exception carrying remote response material.
        print("RESULT_PUBLISHER_LOOP_TERMINATED", flush=True)


# Each accepted connection already has a 30-second I/O timeout. Allow an
# admitted handler to finish a durable write/ACK, but do not keep a falsely
# healthy Sink alive indefinitely if a handler is stuck. The Writer retains
# its pending marker until a verified durable ACK; restart never runs commands.
PUBLISHER_RECOVERY_DRAIN_SECONDS = 35


class Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def __init__(self, *args, **kwargs):
        self.publisher_thread = None
        self._handler_lock = threading.Lock()
        self._active_handlers = 0
        self._publisher_recovery_deadline = None
        super().__init__(*args, **kwargs)

    def bind_publisher(self, thread):
        if self.publisher_thread is not None:
            raise SinkError("RESULT_PUBLISHER_ALREADY_BOUND")
        self.publisher_thread = thread

    def _publisher_stopped(self):
        return self.publisher_thread is None or not self.publisher_thread.is_alive()

    def verify_request(self, request, client_address):
        # A successful local query must not mask a dead result publisher.
        return not self._publisher_stopped() and super().verify_request(request, client_address)

    def process_request(self, request, client_address):
        with self._handler_lock:
            # Recheck at the handler admission boundary. Requests admitted
            # before the worker is observed dead may finish; no new ones do.
            if self._publisher_stopped():
                self.shutdown_request(request)
                return
            self._active_handlers += 1
        try:
            super().process_request(request, client_address)
        except BaseException:
            with self._handler_lock:
                self._active_handlers -= 1
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            with self._handler_lock:
                self._active_handlers -= 1

    def service_actions(self):
        super().service_actions()
        if not self._publisher_stopped():
            return
        with self._handler_lock:
            if self._active_handlers == 0:
                raise SinkError("RESULT_PUBLISHER_THREAD_STOPPED")
            now = time.monotonic()
            if self._publisher_recovery_deadline is None:
                self._publisher_recovery_deadline = now + PUBLISHER_RECOVERY_DRAIN_SECONDS
            elif now >= self._publisher_recovery_deadline:
                # No handler is an execution owner. A lost ACK is recovered
                # by the existing same-ID result-only retry/atomic ledger.
                raise SinkError("RESULT_PUBLISHER_RECOVERY_DRAIN_DEADLINE")


def watch_socket(path, inode):
    while True:
        time.sleep(10)
        try:
            if path.stat().st_ino != inode:
                os._exit(75)
        except OSError:
            os._exit(75)


def serve(path=SOCKET_PATH):
    path = Path(path)
    if path != SOCKET_PATH:
        raise SinkError("SOCKET_PATH_DENIED")
    if not path.parent.is_dir() or path.parent.is_symlink():
        raise SinkError("SOCKET_PARENT_INVALID")
    if path.is_socket():
        path.unlink()
    elif path.exists() or path.is_symlink():
        raise SinkError("SOCKET_ALREADY_EXISTS")
    old = os.umask(0o117)
    try:
        with Server(str(path), Handler) as server:
            info = path.stat()
            if stat.S_IMODE(info.st_mode) & 0o007:
                raise SinkError("SOCKET_WORLD_ACCESS_DENIED")
            threading.Thread(target=watch_socket, args=(path, info.st_ino), daemon=True).start()
            publisher = threading.Thread(target=run_publisher, daemon=True)
            server.bind_publisher(publisher)
            publisher.start()
            _WAKE.set()  # publish anything left unpublished before a restart
            server.serve_forever()
    finally:
        os.umask(old)
        if path.is_socket():
            path.unlink()


def main():
    parser = argparse.ArgumentParser(description="Bounded Host result sink and publisher")
    parser.add_argument("--pending-capacity", action="store_true",
                        help="Read-only pending receipt/Writer marker count; no publication or command")
    args = parser.parse_args()
    if args.pending_capacity:
        print(json.dumps(pending_capacity_snapshot(), sort_keys=True))
        return
    serve()


if __name__ == "__main__":
    main()
