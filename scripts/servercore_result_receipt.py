#!/usr/bin/env python3
"""Authenticate existing public result comments; never creates a transport or authority."""
import hashlib
import json
import re

MARKER = "GACE_BOUNDED_HOST_RESULT"
REQ_ID = re.compile(r"^req_[0-9a-f]{24}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
SHA = re.compile(r"^[0-9a-f]{40}$")
COMMAND = re.compile(r"^[a-z][a-z0-9_.]{2,63}$")


class ResultReceiptError(ValueError):
    """Finite error; never contains arbitrary comment body or identity text."""


def registered_publishers(target):
    ids = target.get("publisher_user_ids") if isinstance(target, dict) else None
    if (not isinstance(ids, list) or not 1 <= len(ids) <= 8 or
            any(type(x) is not int or x < 1 for x in ids) or len(set(ids)) != len(ids)):
        raise ResultReceiptError("RESULT_PUBLISHER_AUTHORITY_NOT_ADMITTED")
    return frozenset(ids)


def _object_pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ResultReceiptError("RESULT_RECEIPT_JSON_DUPLICATE_KEY")
        obj[key] = value
    return obj


def _reject_constant(_value):
    raise ResultReceiptError("RESULT_RECEIPT_JSON_NONFINITE")


def parse_result_body(body, request_id):
    if not isinstance(request_id, str) or not REQ_ID.fullmatch(request_id):
        raise ResultReceiptError("RESULT_RECEIPT_REQUEST_INVALID")
    marker = f"<!-- {MARKER} request_id={request_id} -->"
    if not isinstance(body, str) or len(body.encode("utf-8")) > 256 * 1024:
        raise ResultReceiptError("RESULT_RECEIPT_BODY_INVALID")
    lines = body.replace("\r\n", "\n").split("\n")
    if (not lines or lines[0] != marker or body.count(marker) != 1 or
            lines.count("```json") != 1 or lines.count("```") != 1 or
            lines[-1] != "```"):
        raise ResultReceiptError("RESULT_RECEIPT_MARKER_INVALID")
    try:
        record = json.loads("\n".join(lines[lines.index("```json") + 1:-1]),
                            object_pairs_hook=_object_pairs, parse_constant=_reject_constant)
    except (ValueError, TypeError):
        raise ResultReceiptError("RESULT_RECEIPT_JSON_INVALID") from None
    if (not isinstance(record, dict) or record.get("request_id") != request_id or
            not isinstance(record.get("command_id"), str) or
            not COMMAND.fullmatch(record["command_id"]) or
            record.get("state") not in ("PASS", "FAIL") or
            type(record.get("exit_code")) is not int or not -1 <= record["exit_code"] <= 255):
        raise ResultReceiptError("RESULT_RECEIPT_IDENTITY_INVALID")
    for key in ("expected_sha", "host_sha"):
        if key in record and (not isinstance(record[key], str) or
                              record[key] and not SHA.fullmatch(record[key])):
            raise ResultReceiptError("RESULT_RECEIPT_SHA_INVALID")
    if not isinstance(record.get("expected_sha"), str):
        raise ResultReceiptError("RESULT_RECEIPT_SHA_INVALID")
    metadata_only = any(stream + "_bytes" in record for stream in ("stdout", "stderr"))
    if metadata_only and any(stream + "_bytes" not in record for stream in ("stdout", "stderr")):
        raise ResultReceiptError("RESULT_RECEIPT_STREAM_METADATA_INVALID")
    for stream in ("stdout", "stderr"):
        if not isinstance(record.get(stream), str):
            raise ResultReceiptError("RESULT_RECEIPT_STREAM_INVALID")
        if stream + "_bytes" in record:
            # Modern public comments are metadata-only. Legacy pre-metadata
            # previews remain readable under the same registered publisher.
            if record[stream]:
                raise ResultReceiptError("RESULT_RECEIPT_PRIVATE_PREVIEW_DENIED")
            _stream_evidence(record, stream)
    return record


def _stream_evidence(record, stream):
    keys = tuple(stream + suffix for suffix in ("_bytes", "_chars", "_sha256"))
    if any(k in record for k in keys) and keys[0] in record:
        if not all(k in record for k in keys):
            raise ResultReceiptError("RESULT_RECEIPT_STREAM_METADATA_INVALID")
        n, chars, digest = (record[k] for k in keys)
        if (n, chars, digest) == (None, None, None) and record.get(stream + "_preview_truncated") is True:
            return (None, None, None)
        if (type(n) is not int or n < 0 or type(chars) is not int or chars < 0 or
                not isinstance(digest, str) or not SHA256.fullmatch(digest)):
            raise ResultReceiptError("RESULT_RECEIPT_STREAM_METADATA_INVALID")
        return n, chars, digest
    # Only a complete legacy preview can attest the full stream digest.
    if (record.get(stream + "_truncated") or record.get(stream + "_preview_truncated") or
            not isinstance(record.get(stream), str)):
        raise ResultReceiptError("RESULT_RECEIPT_LEGACY_STREAM_UNVERIFIED")
    text = record[stream]
    blob = text.encode("utf-8")
    return len(blob), len(text), hashlib.sha256(blob).hexdigest()


def body_sha256(body):
    if not isinstance(body, str):
        raise ResultReceiptError("RESULT_RECEIPT_BODY_INVALID")
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def assert_known_result(record, expected):
    """Legacy comment recovery: compare the actual result, not presentation."""
    for key in ("request_id", "command_id", "state", "exit_code", "host_sha",
                "expected_sha", "duration_ms", "recorded_at", "target_evidence",
                "diagnostic_hint"):
        if record.get(key) != expected.get(key):
            raise ResultReceiptError("RESULT_RECEIPT_DURABLE_MISMATCH")
    for stream in ("stdout", "stderr"):
        if _stream_evidence(record, stream) != _stream_evidence(expected, stream):
            raise ResultReceiptError("RESULT_RECEIPT_DURABLE_MISMATCH")
        for suffix in ("_truncated", "_source_bytes", "_source_sha256"):
            key = stream + suffix
            if record.get(key) != expected.get(key):
                raise ResultReceiptError("RESULT_RECEIPT_DURABLE_MISMATCH")


def find_bound_receipt(comments, *, request_id, repository, issue_number,
                       publishers, expected=None, expected_body_sha256=None):
    """Only an existing registered author plus exact receipt identity counts.

    Foreign positive GitHub user IDs never become receipts; they also cannot
    deny service merely by copying a marker. Missing author identity is
    ambiguous, not proof of absence. A malformed registered receipt blocks.
    """
    if not isinstance(comments, list) or any(not isinstance(item, dict) for item in comments):
        raise ResultReceiptError("RESULT_RECEIPT_COMMENTS_INVALID")
    if not publishers:
        raise ResultReceiptError("RESULT_PUBLISHER_AUTHORITY_NOT_ADMITTED")
    marker = f"<!-- {MARKER} request_id={request_id} -->"
    matches = []
    for comment in comments:
        body = comment.get("body")
        if not isinstance(body, str) or marker not in body:
            continue
        user = comment.get("user")
        author = user.get("id") if isinstance(user, dict) else None
        if type(author) is not int or author < 1:
            raise ResultReceiptError("RESULT_RECEIPT_AUTHOR_UNVERIFIED")
        if author not in publishers:
            continue
        cid = comment.get("id")
        if (type(cid) is not int or cid < 1 or
                comment.get("html_url") != f"https://github.com/{repository}/issues/{issue_number}#issuecomment-{cid}"):
            raise ResultReceiptError("RESULT_RECEIPT_LOCATION_INVALID")
        record = parse_result_body(body, request_id)
        if expected_body_sha256 is not None:
            if (not isinstance(expected_body_sha256, str) or not SHA256.fullmatch(expected_body_sha256) or
                    body_sha256(body) != expected_body_sha256):
                raise ResultReceiptError("RESULT_RECEIPT_BODY_HASH_MISMATCH")
        if expected is not None:
            assert_known_result(record, expected)
        matches.append((comment, record))
    if len(matches) > 1:
        raise ResultReceiptError("RESULT_PUBLICATION_AMBIGUOUS")
    return matches[0] if matches else (None, None)
