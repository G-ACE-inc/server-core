#!/usr/bin/env python3
"""Thin Gserver target adapter for the shared server-core host.command route.

This module selects and validates an already-registered target contract. It does
not implement a command dispatcher, fixed command menu, network listener or
credential store.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import threading
import time
try:
    from scripts.servercore_terminal_parallel_scope import ExecutionBusy, execution_lock, normalize_resources
except ModuleNotFoundError:
    from servercore_terminal_parallel_scope import ExecutionBusy, execution_lock, normalize_resources

EVIDENCE_KEYS = {"host_target", "repository", "repo_sha", "dispatcher_sha",
                 "command_sha256", "stdout_sha256", "stderr_sha256"}

SHA = re.compile(r"^[0-9a-f]{40}$")
DIGEST = re.compile(r"^[0-9a-f]{64}$")
REQUEST_ID = re.compile(r"^req_[0-9a-f]{24}$")
TARGET_ID = "gserver"
REPOSITORY = "seigo-gace/G-ACEserver"


class GserverTargetError(ValueError):
    pass


def target_config(contract):
    targets = contract.get("host_targets")
    target = targets.get(TARGET_ID) if isinstance(targets, dict) else None
    if not isinstance(target, dict):
        raise GserverTargetError("GSERVER_TARGET_NOT_REGISTERED")
    if target.get("target_id") != TARGET_ID or target.get("repository") != REPOSITORY:
        raise GserverTargetError("GSERVER_TARGET_CONTRACT_INVALID")
    if target.get("common_command_id") != "host.command":
        raise GserverTargetError("GSERVER_TARGET_COMMAND_INVALID")
    if target.get("fixed_command_terminal") is not False:
        raise GserverTargetError("GSERVER_FIXED_TERMINAL_FORBIDDEN")
    transport = target.get("transport")
    if not isinstance(transport, dict) or not transport.get("destination_id") or not transport.get("receiver_endpoint"):
        raise GserverTargetError("GSERVER_TARGET_TRANSPORT_INVALID")
    if target.get("status") not in {"SOURCE_CONTRACT_ONLY", "HOST_ADMITTED"}:
        raise GserverTargetError("GSERVER_TARGET_STATUS_INVALID")
    return target


def validate_request(request, contract):
    target = target_config(contract)
    if not isinstance(request, dict):
        raise GserverTargetError("GSERVER_REQUEST_INVALID")
    required = {"schema", "id", "command_id", "expected_sha", "repository", "repo_sha",
                "command", "command_sha256", "host_target"}
    if not required <= set(request) or set(request) - required - {"parallel_resources"}:
        raise GserverTargetError("GSERVER_REQUEST_KEYS_INVALID")
    if "parallel_resources" in request:
        try:
            normalize_resources(request["parallel_resources"])
        except ValueError as exc:
            raise GserverTargetError(str(exc)) from None
    if request["schema"] != contract.get("request_schema"):
        raise GserverTargetError("GSERVER_REQUEST_SCHEMA_INVALID")
    if not isinstance(request["id"], str) or not REQUEST_ID.fullmatch(request["id"]):
        raise GserverTargetError("GSERVER_REQUEST_ID_INVALID")
    if request["host_target"] != TARGET_ID or request["repository"] != target["repository"]:
        raise GserverTargetError("GSERVER_TARGET_MISMATCH")
    if request["command_id"] != target["common_command_id"]:
        raise GserverTargetError("GSERVER_COMMAND_MISMATCH")
    if not SHA.fullmatch(request["expected_sha"]) or not SHA.fullmatch(request["repo_sha"]):
        raise GserverTargetError("GSERVER_SHA_INVALID")
    command = request["command"]
    if not isinstance(command, str) or not command or "\x00" in command:
        raise GserverTargetError("GSERVER_COMMAND_INVALID")
    digest = request["command_sha256"]
    if not isinstance(digest, str) or not DIGEST.fullmatch(digest):
        raise GserverTargetError("GSERVER_COMMAND_DIGEST_INVALID")
    if hashlib.sha256(command.encode("utf-8")).hexdigest() != digest:
        raise GserverTargetError("GSERVER_COMMAND_TRANSPORT_CHANGED")
    return target


def event_destination(request, contract):
    target = validate_request(request, contract)
    return target["transport"]["destination_id"]


def validate_stream_metadata(metadata, result):
    """Validate authenticated Writer attestations without accepting raw preview as proof."""
    if not isinstance(metadata, dict) or set(metadata) != {"stdout", "stderr"}:
        raise GserverTargetError("GSERVER_STREAM_METADATA_INVALID")
    for stream, item in metadata.items():
        keys = {"chars", "bytes", "sha256", "source_bytes", "source_sha256", "source_truncated"}
        if not isinstance(item, dict) or set(item) != keys:
            raise GserverTargetError("GSERVER_STREAM_METADATA_INVALID")
        if (any(type(item[k]) is not int or item[k] < 0 for k in ("chars", "bytes", "source_bytes"))
                or not item["chars"] <= item["bytes"] <= 4 * item["chars"]
                or not DIGEST.fullmatch(str(item["sha256"]))
                or not DIGEST.fullmatch(str(item["source_sha256"]))
                or item["sha256"] != result.get(stream + "_sha256")
                or type(item["source_truncated"]) is not bool):
            raise GserverTargetError("GSERVER_STREAM_METADATA_INVALID")
        if item["bytes"] == 0 and item["sha256"] != hashlib.sha256(b"").hexdigest():
            raise GserverTargetError("GSERVER_STREAM_METADATA_INVALID")
        if not item["source_truncated"] and (item["source_bytes"] != item["bytes"] or item["source_sha256"] != item["sha256"]):
            raise GserverTargetError("GSERVER_STREAM_METADATA_INVALID")
    return metadata


def writer_stream_metadata(result):
    capture = result.get("output_capture")
    if not isinstance(capture, dict) or set(capture) != {"stdout", "stderr"}:
        raise GserverTargetError("GSERVER_STREAM_METADATA_INVALID")
    metadata = {}
    for stream in ("stdout", "stderr"):
        item = capture[stream]
        if not isinstance(item, dict):
            raise GserverTargetError("GSERVER_STREAM_METADATA_INVALID")
        value = result.get(stream)
        if not isinstance(value, str):
            raise GserverTargetError("GSERVER_STREAM_METADATA_INVALID")
        raw = value.encode("utf-8")
        metadata[stream] = {"chars": len(value), "bytes": len(raw),
                            "sha256": hashlib.sha256(raw).hexdigest(),
                            **{k: item.get(k) for k in ("source_bytes", "source_sha256", "source_truncated")}}
    return validate_stream_metadata(metadata, result)


def validate_result(result, request, *, metadata_only=False):
    if not isinstance(result, dict):
        raise GserverTargetError("GSERVER_RESULT_INVALID")
    if result.get("request_id") != request.get("id"):
        raise GserverTargetError("GSERVER_RESULT_REQUEST_MISMATCH")
    if result.get("host_target") != TARGET_ID or result.get("repository") != REPOSITORY:
        raise GserverTargetError("GSERVER_RESULT_TARGET_MISMATCH")
    if not SHA.fullmatch(str(result.get("repo_sha", ""))):
        raise GserverTargetError("GSERVER_RESULT_REPO_SHA_INVALID")
    if not SHA.fullmatch(str(result.get("host_sha", ""))):
        raise GserverTargetError("GSERVER_RESULT_HOST_SHA_INVALID")
    if result["host_sha"] != result["repo_sha"]:
        raise GserverTargetError("GSERVER_RESULT_HOST_SHA_MISMATCH")
    if not SHA.fullmatch(str(result.get("dispatcher_sha", ""))) or result.get("dispatcher_sha") != request.get("expected_sha"):
        raise GserverTargetError("GSERVER_RESULT_DISPATCHER_SHA_MISMATCH")
    if not DIGEST.fullmatch(str(result.get("command_sha256", ""))) or result.get("command_sha256") != request.get("command_sha256"):
        raise GserverTargetError("GSERVER_RESULT_COMMAND_SHA_MISMATCH")
    if result.get("state") not in {"PASS", "FAIL"} or type(result.get("exit_code")) is not int:
        raise GserverTargetError("GSERVER_RESULT_STATE_INVALID")
    if not 0 <= result["exit_code"] <= 255 or (result["state"] == "PASS") != (result["exit_code"] == 0):
        raise GserverTargetError("GSERVER_RESULT_EXIT_STATE_MISMATCH")
    for key in ("stdout_sha256", "stderr_sha256"):
        if not DIGEST.fullmatch(str(result.get(key, ""))):
            raise GserverTargetError("GSERVER_RESULT_STREAM_HASH_INVALID")
        stream = result.get(key.removesuffix("_sha256"))
        if not isinstance(stream, str) or (not metadata_only and hashlib.sha256(stream.encode()).hexdigest() != result[key]):
            raise GserverTargetError("GSERVER_RESULT_STREAM_HASH_MISMATCH")
        if metadata_only and stream != "":
            raise GserverTargetError("GSERVER_RESULT_PREVIEW_NOT_EMPTY")
    if metadata_only:
        validate_stream_metadata(result.get("target_stream_metadata"), result)
    elif "output_capture" in result:
        writer_stream_metadata(result)
    return result


def sink_record(result, request):
    """Adapt verified target output to the existing shared Result Sink."""
    validate_result(result, request)
    record = {
        "schema": "gace.servercore-bounded-result.record/v1",
        "request_id": request["id"], "command_id": "host.command",
        "expected_sha": request["expected_sha"], "host_sha": result["host_sha"],
        "state": result["state"], "exit_code": result["exit_code"],
        "stdout": result["stdout"], "stderr": result["stderr"], "duration_ms": 0,
        "target_evidence": {k: result[k] for k in EVIDENCE_KEYS},
    }
    if "output_capture" in result:
        # The authenticated sender derives metadata from the full protected ledger.
        # Keep the existing HTTP body limit and private raw recovery contract.
        record["target_stream_metadata"] = writer_stream_metadata(result)
        record["stdout"] = record["stderr"] = ""
    return record


def durable_result(request_id, value, result_dir):
    """Keep the existing owner-private ledger and its crash ordering."""
    from servercore_service_deploy_socket import write_result
    write_result(request_id, value, result_dir)
    with (Path(result_dir) / (request_id + ".json")).open("rb") as stream:
        os.fsync(stream.fileno())
    directory = os.open(result_dir, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def publication_context(request):
    # Only correlation metadata is needed after a completed command. Never
    # add a persistent queue of arbitrary command text or signed credentials.
    return {key: request[key] for key in ("id", "expected_sha", "command_sha256")}


class AcceptedResultPublisher:
    """Result-only retry owner inside the existing Gserver Terminal process.

    The authenticated execution path owns RUNNING/COMPLETED. This publisher
    never runs commands; only explicitly pending, verified completed results
    survive a process restart. Its active set is intentionally NOT restored.
    """
    def __init__(self, result_dir, report):
        self.result_dir = Path(result_dir).resolve()
        self.report = report
        self._cv = threading.Condition(threading.RLock())
        self._active = {}
        self._pending = {}
        self._stopping = False
        self._thread = None

    def is_ready(self):
        """Report local result-owner readiness, not remote sink availability."""
        with self._cv:
            return (not self._stopping and self._thread is not None
                    and self._thread.is_alive())

    def seal_for_recovery_if_idle(self):
        """Atomically stop new accepted claims before existing service recovery."""
        with self._cv:
            if self._stopping or self.is_ready() or self._active:
                return False
            self._stopping = True
            self._cv.notify_all()
            return True

    def mark_live(self, rid, fingerprint):
        with self._cv:
            if not self.is_ready():
                raise GserverTargetError("GSERVER_RESULT_PUBLISHER_UNAVAILABLE")
            if rid in self._active:
                raise GserverTargetError("GSERVER_REQUEST_ALREADY_ACTIVE")
            self._active[rid] = fingerprint

    def is_live(self, rid, fingerprint):
        with self._cv:
            return self._active.get(rid) == fingerprint

    def clear_live(self, rid, fingerprint):
        with self._cv:
            if self._active.get(rid) == fingerprint:
                self._active.pop(rid)

    def notify(self, rid):
        if not REQUEST_ID.fullmatch(rid):
            raise GserverTargetError("GSERVER_REQUEST_ID_INVALID")
        with self._cv:
            self._pending.setdefault(rid, (time.monotonic(), 0))
            self._cv.notify_all()

    def adopt_completed(self, request, fingerprint):
        """A signed duplicate may recover a legacy completed receipt too."""
        from servercore_service_deploy_socket import read_result
        rid = request["id"]
        context = publication_context(request)
        with self._cv:
            record = read_result(rid, self.result_dir)
            if (not record or record.get("state") != "COMPLETED"
                    or record.get("request_fingerprint") != fingerprint):
                raise GserverTargetError("GSERVER_REQUEST_REPLAY_CONFLICT")
            result = record["result"]
            sink_record(result, request)
            pending = record.get("publication_pending")
            if pending is not None and type(pending) is not bool:
                raise GserverTargetError("GSERVER_PUBLICATION_RECORD_INVALID")
            if pending is None:
                record.update(publication_pending=True, publication_request=context)
                durable_result(rid, record, self.result_dir)
                pending = True
            if record.get("publication_request") != context:
                raise GserverTargetError("GSERVER_PUBLICATION_CONTEXT_MISMATCH")
            if pending:
                self.notify(rid)
            return result

    def recover_pending(self):
        from servercore_service_deploy_socket import read_result
        recovered = []
        for path in self.result_dir.glob("req_*.json"):
            rid = path.stem
            if not REQUEST_ID.fullmatch(rid) or path.is_symlink():
                continue
            try:
                record = read_result(rid, self.result_dir)
            except (OSError, ValueError):
                print("GSERVER_RESULT_LEDGER_UNREADABLE " + rid, flush=True)
                continue
            if (isinstance(record, dict) and record.get("state") == "COMPLETED"
                    and record.get("publication_pending") is True):
                self.notify(rid)
                recovered.append(rid)
        return recovered

    def publish_one(self, rid):
        from servercore_service_deploy_socket import read_result
        with self._cv:
            record = read_result(rid, self.result_dir)
            if not isinstance(record, dict) or record.get("state") != "COMPLETED":
                raise GserverTargetError("GSERVER_PUBLICATION_RECORD_INVALID")
            if record.get("publication_pending") is False:
                return True
            context = record.get("publication_request")
            if (record.get("publication_pending") is not True
                    or not isinstance(context, dict)
                    or set(context) != {"id", "expected_sha", "command_sha256"}
                    or context.get("id") != rid):
                raise GserverTargetError("GSERVER_PUBLICATION_CONTEXT_INVALID")
            payload = sink_record(record["result"], context)
        if self.report(payload) is not True:
            return False
        with self._cv:
            current = read_result(rid, self.result_dir)
            if current != record:
                if current == {**record, "publication_pending": False}:
                    return True
                raise GserverTargetError("GSERVER_PUBLICATION_RECORD_CHANGED")
            durable_result(rid, {**record, "publication_pending": False}, self.result_dir)
        return True

    def _loop(self):
        while True:
            with self._cv:
                while not self._stopping:
                    if not self._pending:
                        self._cv.wait()
                        continue
                    rid, (due, attempt) = min(self._pending.items(), key=lambda item: item[1][0])
                    delay = due - time.monotonic()
                    if delay > 0:
                        self._cv.wait(delay)
                        continue
                    self._pending.pop(rid)
                    break
                if self._stopping:
                    return
            try:
                done = self.publish_one(rid)
            except (ValueError, KeyError, TypeError):
                # Preserve the durable evidence; do not flood the endpoint
                # with a permanently invalid result or re-execute anything.
                print("GSERVER_RESULT_PUBLICATION_INVALID " + rid, flush=True)
                continue
            except Exception:
                done = False
            if not done:
                with self._cv:
                    if not self._stopping:
                        delay = min(60, 5 * 2 ** min(attempt, 4))
                        self._pending[rid] = (time.monotonic() + delay, attempt + 1)

    def start(self):
        with self._cv:
            if self._thread is not None:
                raise GserverTargetError("GSERVER_RESULT_PUBLISHER_ALREADY_STARTED")
            self.recover_pending()
            self._thread = threading.Thread(target=self._loop, name="gserver-result-publisher", daemon=True)
            self._thread.start()

    def close(self):
        with self._cv:
            self._stopping = True
            self._cv.notify_all()
        if self._thread is not None:
            self._thread.join(timeout=20)


def receive_delivery(headers, body, *, contract, delivery_key, root, result_dir,
                     lock_path, execute, report, now=None, preflight=None,
                     runtime=None, on_accepted=None):
    """Existing signed delivery; optionally acknowledge the durable live claim.

    Legacy synchronous callers keep their behavior. An accepted-mode caller
    MUST have the existing process's durable result-only publication owner.
    """
    from gace_internal_delivery_auth import verify_delivery
    from servercore_service_deploy_socket import read_result

    if (runtime is None) != (on_accepted is None):
        raise GserverTargetError("GSERVER_ACCEPTED_MODE_INVALID")
    if runtime is not None and runtime.result_dir != Path(result_dir).resolve():
        raise GserverTargetError("GSERVER_ACCEPTED_LEDGER_MISMATCH")
    if not isinstance(body, bytes) or not 1 <= len(body) <= 1048576:
        raise GserverTargetError("GSERVER_DELIVERY_SIZE_INVALID")
    target = target_config(contract)
    verify_delivery(headers, body, expected_destination=target["transport"]["destination_id"],
                    delivery_key=delivery_key, now=now)
    request = json.loads(body.decode("utf-8"))
    validate_request(request, contract)
    if target["status"] != "HOST_ADMITTED":
        raise GserverTargetError("GSERVER_HOST_NOT_ADMITTED")
    # Authenticate and validate before exposing readiness or claiming a command.
    if runtime is not None and not runtime.is_ready():
        raise GserverTargetError("GSERVER_RESULT_PUBLISHER_UNAVAILABLE")
    root = Path(root)
    if root.is_symlink() or str(root.resolve(strict=True)) != target["canonical_host_root"]:
        raise GserverTargetError("GSERVER_HOST_ROOT_MISMATCH")
    rid = request["id"]
    fingerprint = hashlib.sha256(json.dumps(request, sort_keys=True,
                                           separators=(",", ":")).encode()).hexdigest()
    execution_request = {k: v for k, v in request.items() if k != "parallel_resources"}

    def persist(value):
        durable_result(rid, value, result_dir)

    def acknowledge(state):
        if on_accepted is not None:
            try:
                on_accepted({"request_id": rid, "state": state})
            except OSError:
                # Client disconnected after the durable claim; preserve the
                # original work, rather than leave a false unstarted claim.
                pass

    def existing(previous):
        if previous.get("request_fingerprint") != fingerprint:
            raise GserverTargetError("GSERVER_REQUEST_REPLAY_CONFLICT")
        if previous.get("state") == "COMPLETED":
            if runtime is not None:
                result = runtime.adopt_completed(request, fingerprint)
                acknowledge("COMPLETED")
                return result
            return previous["result"]
        if (runtime is not None and previous.get("state") == "RUNNING"
                and runtime.is_live(rid, fingerprint)):
            acknowledge("RUNNING")
            return {"request_id": rid, "state": "RUNNING"}
        raise GserverTargetError("GSERVER_EXECUTION_OUTCOME_UNKNOWN")

    # A duplicate live/complete accepted delivery need not wait for a
    # conflicting resource lock. Authentication and replay binding precede it.
    if runtime is not None:
        previous = read_result(rid, result_dir)
        if previous is not None:
            return existing(previous)
    try:
        with execution_lock(lock_path, result_dir, rid, request.get("parallel_resources"),
                            wait=runtime is None):
            previous = read_result(rid, result_dir)
            if previous is not None:
                result = existing(previous)
                if runtime is not None:
                    return result
            else:
                if preflight is not None:
                    preflight(execution_request, root)
                if runtime is not None:
                    runtime.mark_live(rid, fingerprint)
                try:
                    # Active reservation precedes durable claim so recovery cannot
                    # exit between the RUNNING receipt and live-owner tracking.
                    persist({"state": "RUNNING", "request_fingerprint": fingerprint})
                    acknowledge("RUNNING")
                    result = execute(execution_request, root)
                    validate_result(result, request)
                    completed = {"state": "COMPLETED", "request_fingerprint": fingerprint, "result": result}
                    if runtime is not None:
                        completed.update(publication_pending=True,
                                         publication_request=publication_context(request))
                    persist(completed)
                    if runtime is not None:
                        runtime.notify(rid)
                finally:
                    if runtime is not None:
                        runtime.clear_live(rid, fingerprint)
    except ExecutionBusy:
        # No claim/execution on a new conflicting delivery; Gateway keeps
        # ownership of its retry queue instead of treating this as a timeout.
        raise GserverTargetError("GSERVER_COMMAND_BUSY") from None
    if runtime is None and report(sink_record(result, request)) is not True:
        raise GserverTargetError("GSERVER_RESULT_SINK_UNAVAILABLE")
    return result
