#!/usr/bin/env python3
"""Reconcile existing Common Terminal admission and receipt observations.

No credentials, HTTP client, POST, replay, new ledger or transport. Only an
existing authenticated Owner adapter can supply the bound read observations.
The Gateway exact lookup is used exclusively for unresolved known request IDs.
"""
import hashlib
import json
import re
from collections import Counter
from urllib.parse import urlencode

from servercore_bounded_result_poll import evaluate as evaluate_result, find_result
from servercore_result_target import load_target, candidate_targets
from servercore_result_receipt import registered_publishers, body_sha256
from servercore_gserver_target import validate_result as validate_gserver_result

REQ = re.compile(r"req_[0-9a-f]{24}\Z")
SHA = re.compile(r"[0-9a-f]{40}\Z")
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
UUID = re.compile(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}\Z")
RESULT_URL = re.compile(r"https://github\.com/G-ACE-inc/server-core/issues/([1-9][0-9]*)#issuecomment-([1-9][0-9]*)\Z")
SOURCE_ID = "server-core-github"
EVENT_TYPE = "gace.servercore-bounded-host.requested"
DESTINATIONS = {"contabo": "server-core-bounded-host", "gserver": "gserver-bounded-host"}
CLASSIFICATIONS = ("QUEUED", "ACCEPTED_RUNNING", "PENDING_TERMINAL", "PUBLISHED",
                   "NO_DISPATCH_TERMINAL", "DISCARDED_TERMINAL", "UNKNOWN")


class ObservationError(ValueError):
    pass


def exact_gateway_path(request_id):
    if not isinstance(request_id, str) or not REQ.fullmatch(request_id):
        raise ObservationError("REQUEST_ID_INVALID")
    return "/admin/events?" + urlencode({"sourceId": SOURCE_ID, "eventId": request_id})


def _bound(snapshot, main, contract, lock_id, scope):
    return (isinstance(snapshot, dict) and snapshot.get("status") == "VERIFIED_COMPLETE"
            and snapshot.get("main") == main and snapshot.get("contract_sha256") == contract
            and snapshot.get("lock_id") == lock_id and snapshot.get("scope") == scope
            and snapshot.get("source_identity_verified") is True
            and isinstance(snapshot.get("source_revision"), str) and SHA.fullmatch(snapshot["source_revision"])
            and isinstance(snapshot.get("evidence_sha256"), str) and SHA256.fullmatch(snapshot["evidence_sha256"])
            and isinstance(snapshot.get("rows"), list))


def _lock(snapshot, main, contract):
    return (isinstance(snapshot, dict) and snapshot.get("status") == "VERIFIED"
            and snapshot.get("main") == main and snapshot.get("contract_sha256") == contract
            and snapshot.get("single_writer") is True
            and snapshot.get("all_dispatch_admission_held") is True
            and snapshot.get("snapshot_consistency_verified") is True
            and isinstance(snapshot.get("lock_id"), str) and bool(snapshot["lock_id"]))


def _index(rows, *, require_request=True):
    output = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ObservationError("INVENTORY_ROW_INVALID")
        rid = row.get("request_id")
        if not isinstance(rid, str) or not REQ.fullmatch(rid):
            # A dev.job ID is generated only at sender time. It cannot silently
            # disappear from census. Verified no-send is its one terminal exception.
            if (not require_request and row.get("state") == "NO_SEND_TERMINAL"
                    and row.get("no_send_verified") is True
                    and type(row.get("run_id")) is int and row["run_id"] > 0
                    and row.get("identity_verified") is True):
                rid = "workflow:" + str(row["run_id"])
            else:
                raise ObservationError("REQUEST_ID_UNVERIFIED")
        if rid in output:
            if output[rid] != row:
                raise ObservationError("REQUEST_DUPLICATE_CONFLICT")
            continue
        output[rid] = row
    return output


def _admission_index(rows):
    """Merge repeated Workflow observations of one exact effect, never retry it."""
    groups = {}
    for row in rows:
        indexed = _index([row], require_request=False)
        rid, value = next(iter(indexed.items()))
        groups.setdefault(rid, []).append(value)
    result = {}
    priority = {"NO_SEND_TERMINAL": 0, "ACTIVE_PRE_SEND": 1, "SENDER_UNKNOWN": 2,
                "SENDER_ACCEPTED": 3, "TERMINAL_RETURNED": 4}
    fields = ("host", "command_id", "expected_sha", "repo_sha", "command_sha256", "request_fingerprint")
    for rid, values in groups.items():
        first = values[0]
        if all(v == first for v in values):
            result[rid] = first
            continue
        if (not REQ.fullmatch(rid) or not all(v.get("identity_verified") is True
                    and type(v.get("run_id")) is int and v["run_id"] > 0
                    and v.get("state") in priority
                    and all(v.get(k) == first.get(k) for k in fields) for v in values)
                or len({v["run_id"] for v in values}) != len(values)
                or (first.get("command_id") == "host.command" and
                    (not isinstance(first.get("command_sha256"), str) or
                     not SHA256.fullmatch(first["command_sha256"])))
                or (first.get("command_id") == "dev.job" and
                    (not isinstance(first.get("request_fingerprint"), str) or
                     not SHA256.fullmatch(first["request_fingerprint"])))):
            raise ObservationError("REQUEST_DUPLICATE_CONFLICT")
        selected = max(values, key=lambda v: priority[v["state"]])
        result[rid] = {**selected, "observed_run_count": len(values)}
        if selected["state"] == "NO_SEND_TERMINAL":
            result[rid]["no_send_verified"] = all(v.get("no_send_verified") is True for v in values)
    return result



def _gateway_state(request_id, host, observation, gateway_sha):
    """Return transport classification, not Host acceptance or publication."""
    if not isinstance(observation, dict):
        return "UNKNOWN"
    if (observation.get("identity_verified") is not True
            or observation.get("gateway_source_sha") != gateway_sha):
        return "UNKNOWN"
    status = observation.get("http_status")
    if type(status) is not int or status != 200:
        # 429/403/timeout/partial read is never empty or zero queue.
        return "UNKNOWN"
    body = observation.get("body")
    if not isinstance(body, dict) or set(body) != {"events"} or not isinstance(body["events"], list):
        return "UNKNOWN"
    if len(body["events"]) != 1:
        return "UNKNOWN"  # No event is not proof of no Host effect.
    event = body["events"][0]
    if (not isinstance(event, dict) or event.get("source_id") != SOURCE_ID
            or event.get("provider_event_id") != request_id or event.get("event_type") != EVENT_TYPE
            or not isinstance(event.get("id"), str) or not UUID.fullmatch(event["id"])
            or not isinstance(event.get("status"), str) or not event["status"]):
        return "UNKNOWN"
    deliveries = event.get("deliveries")
    if not isinstance(deliveries, list) or len(deliveries) != 1:
        return "UNKNOWN"
    d = deliveries[0]
    if (not isinstance(d, dict) or d.get("destination_id") != DESTINATIONS[host]
            or not isinstance(d.get("id"), str) or not UUID.fullmatch(d["id"])
            or type(d.get("attempt_count")) is not int or d["attempt_count"] < 0):
        return "UNKNOWN"
    outbox = d.get("outbox")
    if (not isinstance(outbox, dict) or not isinstance(outbox.get("id"), str)
            or not UUID.fullmatch(outbox["id"]) or type(outbox.get("attempt_count")) is not int
            or outbox["attempt_count"] < 0 or outbox.get("status") not in
            ("pending", "publishing", "published", "failed")):
        return "UNKNOWN"
    if d.get("status") == "queued" and d["attempt_count"] == 0:
        return "QUEUED"
    # A delivering/retrying/unknown/dead/skipped/202-delivered event is not a
    # proven unaccepted queued request. Writer/receipt observation is required.
    return "UNKNOWN"


def _receipt_verified(workflow, sink):
    record = sink.get("record")
    if (not isinstance(record, dict) or sink.get("receipt_marker_verified") is not True
            or not isinstance(sink.get("result_url"), str) or not RESULT_URL.fullmatch(sink["result_url"])
            or sink.get("registered_at_publication_verified") is not True
            or sink.get("receipt_publisher_verified") is not True
            or type(sink.get("publisher_user_id")) is not int or sink["publisher_user_id"] < 1
            or not isinstance(sink.get("publication_source_sha"), str)
            or not SHA.fullmatch(sink["publication_source_sha"])
            or record.get("state") not in ("PASS", "FAIL") or type(record.get("exit_code")) is not int):
        return False
    try:
        if workflow["host"] == "gserver":
            if (not isinstance(workflow.get("command_sha256"), str)
                    or not SHA256.fullmatch(workflow["command_sha256"])):
                return False
            _, verdict = evaluate_result(record, workflow["request_id"], workflow["command_id"],
                                         workflow["expected_sha"], host_target="gserver",
                                         repo_sha=workflow.get("repo_sha"),
                                         command_sha256=workflow["command_sha256"])
        else:
            _, verdict = evaluate_result(record, workflow["request_id"], workflow["command_id"],
                                         workflow["expected_sha"])
        return verdict == "OK"
    except (KeyError, TypeError, ValueError):
        return False


def _classify(rid, workflow, writers, sink, gateway_read, gateway_sha):
    if (not isinstance(workflow, dict) or workflow.get("identity_verified") is not True
            or workflow.get("host") not in DESTINATIONS
            or not isinstance(workflow.get("expected_sha"), str) or not SHA.fullmatch(workflow["expected_sha"])
            or workflow.get("command_id") not in ("host.command", "dev.job")
            or workflow.get("state") not in ("NO_SEND_TERMINAL", "ACTIVE_PRE_SEND",
                                              "SENDER_ACCEPTED", "SENDER_UNKNOWN", "TERMINAL_RETURNED")):
        return "UNKNOWN"
    host = workflow["host"]
    state = workflow["state"]
    other = [w for w in writers if w.get("host") != host]
    if other or len(writers) > 1:
        return "UNKNOWN"
    writer = writers[0] if writers else None
    if writer is not None and (writer.get("identity_verified") is not True
            or writer.get("request_id") != rid):
        return "UNKNOWN"
    if sink is not None and (sink.get("identity_verified") is not True or sink.get("host") != host
            or sink.get("request_id") != rid):
        return "UNKNOWN"
    if state == "NO_SEND_TERMINAL":
        # The authenticated workflow's pre-sender terminal proof, not absence
        # of a Gateway row, is the basis for this classification.
        return "NO_DISPATCH_TERMINAL" if (workflow.get("no_send_verified") is True
                    and not writer and not sink) else "UNKNOWN"
    if sink and sink.get("published") is True:
        if writer:
            ws = writer.get("state")
            outcome = ("PASS" if ws == "HOST_COMMAND_PASS" else "FAIL") if host == "contabo" else writer.get("result_state")
            if (ws == "RUNNING" or writer.get("terminal_verified") is not True
                    or outcome != sink.get("state")):
                return "UNKNOWN"
        return "PUBLISHED" if _receipt_verified(workflow, sink) else "UNKNOWN"
    if sink and sink.get("discarded") is True:
        return "DISCARDED_TERMINAL" if (sink.get("disposition_verified") is True
                       and sink.get("state") == "FAIL") else "UNKNOWN"
    if writer:
        ws = writer.get("state")
        if ws == "RUNNING":
            return "ACCEPTED_RUNNING" if writer.get("live_verified") is True and not sink else "UNKNOWN"
        terminal = (host == "contabo" and ws in ("HOST_COMMAND_PASS", "FAIL")
                    or host == "gserver" and ws == "COMPLETED")
        if terminal:
            if writer.get("terminal_verified") is not True:
                return "UNKNOWN"
            # Gserver publication_pending=false is Sink durable ACK, not GitHub
            # receipt. Missing sink in this case is inconsistent evidence.
            if sink is None and writer.get("publication_pending") is not True:
                return "UNKNOWN"
            outcome = ("PASS" if ws == "HOST_COMMAND_PASS" else "FAIL") if host == "contabo" else writer.get("result_state")
            if outcome not in ("PASS", "FAIL"):
                return "UNKNOWN"
            if sink and sink.get("state") not in (outcome, "RETRYABLE"):
                return "UNKNOWN"
            return "PENDING_TERMINAL"
        return "UNKNOWN"
    if sink:
        # Receiver validation failure can yield a genuine terminal Sink record
        # without executing Host. It still consumes one publication reservation.
        if (sink.get("state") in ("PASS", "FAIL") and sink.get("terminal_verified") is True
                and sink.get("published") is False and sink.get("discarded") is False):
            return "PENDING_TERMINAL"
        return "UNKNOWN"
    if state == "ACTIVE_PRE_SEND" and workflow.get("no_send_verified") is True:
        return "QUEUED"
    if state == "TERMINAL_RETURNED":
        return "UNKNOWN"  # A claimed returned result needs exact receipt proof.
    if not REQ.fullmatch(rid):
        return "UNKNOWN"
    return _gateway_state(rid, host, gateway_read(exact_gateway_path(rid)), gateway_sha)


def project_writer_record(workflow, raw, *, file_request_id, marker_present, live_verified=False):
    """Project actual owner-private Writer schemas without returning command/output."""
    rid, host = workflow.get("request_id"), workflow.get("host")
    row = {"request_id": rid, "host": host, "state": "UNKNOWN", "identity_verified": False}
    if (not isinstance(raw, dict) or rid != file_request_id or not isinstance(rid, str)
            or not REQ.fullmatch(rid) or type(marker_present) is not bool
            or not isinstance(workflow.get("command_sha256"), str)
            or not SHA256.fullmatch(workflow["command_sha256"])):
        return row
    state = raw.get("state")
    if host == "contabo":
        if (raw.get("request_id") != rid or raw.get("repository") != workflow.get("repository")
                or raw.get("source_sha") != workflow.get("repo_sha")
                or raw.get("accepted_dispatcher_sha") != workflow.get("expected_sha")
                or raw.get("command_sha256") != workflow["command_sha256"]
                or state not in ("RUNNING", "HOST_COMMAND_PASS", "FAIL")):
            return row
        code = raw.get("exit_code")
        terminal = (state in ("HOST_COMMAND_PASS", "FAIL") and type(code) is int
                    and (state == "HOST_COMMAND_PASS") == (code == 0))
        return {**row, "state": state, "identity_verified": True, "terminal_verified": terminal,
                "publication_pending": marker_present, "live_verified": live_verified is True}
    if host != "gserver" or (not isinstance(workflow.get("request_fingerprint"), str)
            or not SHA256.fullmatch(workflow["request_fingerprint"])
            or raw.get("request_fingerprint") != workflow["request_fingerprint"]):
        return row
    if state == "RUNNING":
        return {**row, "state": state, "identity_verified": True,
                "live_verified": live_verified is True}
    if state != "COMPLETED" or type(raw.get("publication_pending")) is not bool:
        return row
    value = raw.get("result")
    try:
        validate_gserver_result(value, {"id": rid, "repo_sha": workflow.get("repo_sha"),
            "expected_sha": workflow["expected_sha"], "command_sha256": workflow["command_sha256"]})
    except (ValueError, TypeError, KeyError):
        return row
    return {**row, "state": "COMPLETED", "identity_verified": True,
            "terminal_verified": True, "result_state": value["state"],
            "publication_pending": raw["publication_pending"]}


def project_sink_record(workflow, raw, *, comment=None, registered_at_publication=False,
                        publication_registry=None, disposition_verified=False):
    """Use the existing receipt marker/evaluation contract; return metadata only."""
    rid, host = workflow.get("request_id"), workflow.get("host")
    row = {"request_id": rid, "host": host, "state": "UNKNOWN", "identity_verified": False}
    if (not isinstance(raw, dict) or raw.get("request_id") != rid
            or raw.get("command_id") not in (workflow.get("command_id"), "invalid.request")
            or raw.get("expected_sha") not in (workflow.get("expected_sha"), "")
            or raw.get("state") not in ("PASS", "FAIL", "RETRYABLE")):
        return row
    if host == "gserver":
        evidence = raw.get("target_evidence")
        if (not isinstance(evidence, dict) or evidence.get("host_target") != "gserver"
                or evidence.get("dispatcher_sha") != workflow.get("expected_sha")
                or evidence.get("command_sha256") != workflow.get("command_sha256")
                or raw.get("expected_sha") != workflow.get("expected_sha")):
            return row
    elif host != "contabo" or raw.get("target_evidence") is not None:
        return row
    terminal = raw.get("state") in ("PASS", "FAIL") and type(raw.get("exit_code")) is int
    row.update(state=raw["state"], identity_verified=True, terminal_verified=terminal,
               published=bool(raw.get("published")), discarded=bool(raw.get("discarded")),
               disposition_verified=disposition_verified is True)
    if not row["published"]:
        return row
    published = raw.get("published")
    if not isinstance(published, dict) or not isinstance(comment, dict):
        return row
    # A marker or current active Issue alone is not original publication
    # authority. Reuse the existing Owner exact Source registry readback
    # (including retired historical Issues), and require current explicit
    # publisher admission in addition to original registration evidence.
    if (registered_at_publication is not True or not isinstance(publication_registry, dict)
            or publication_registry.get("verified") is not True
            or not isinstance(publication_registry.get("source_sha"), str)
            or not SHA.fullmatch(publication_registry["source_sha"])):
        return row
    original = publication_registry.get("contract")
    location = RESULT_URL.fullmatch(published.get("url") or "") if isinstance(published.get("url"), str) else None
    if not location or not isinstance(original, dict):
        return row
    issue = int(location.group(1))
    if (type(published.get("comment_id")) is not int or
            published["comment_id"] != int(location.group(2)) or
            ("publication_issue" in raw and
             (type(raw["publication_issue"]) is not int or raw["publication_issue"] != issue))):
        return row
    try:
        current = load_target()
        if any(original.get(k) != current.get(k) for k in ("repository", "kind", "marker")):
            return row
        historical_ids = [candidate["issue_number"] for candidate in candidate_targets(original)]
        if (not 1 <= len(historical_ids) <= 9 or any(type(n) is not int or n < 1 for n in historical_ids)
                or len(set(historical_ids)) != len(historical_ids) or issue not in historical_ids):
            return row
        publishers = registered_publishers(current)
        if "publisher_user_ids" in original:
            publishers &= registered_publishers(original)
        if not publishers:
            return row
        found, record = find_result([comment], rid, repository=current["repository"],
                                    issue_number=issue, publishers=publishers)
        previous_body_digest = raw.get("publication_body_sha256")
        if previous_body_digest is not None and (not isinstance(previous_body_digest, str)
                or not SHA256.fullmatch(previous_body_digest)
                or previous_body_digest != body_sha256(comment.get("body"))):
            return row
    except (KeyError, TypeError, ValueError):
        return row
    if (not found or not isinstance(record, dict) or found.get("id") != published.get("comment_id")
            or found.get("html_url") != published.get("url")):
        return row
    fields = ("request_id", "command_id", "state", "exit_code", "expected_sha", "host_sha", "target_evidence")
    if any(record.get(k) != raw.get(k) for k in fields):
        return row
    row.update(result_url=published.get("url"), receipt_marker_verified=True,
               registered_at_publication_verified=True, receipt_publisher_verified=True,
               publisher_user_id=found["user"]["id"],
               publication_source_sha=publication_registry["source_sha"],
               record={k: record[k] for k in fields if k in record})
    return row


class ExistingOwnerReservationObserver:
    """Dependency-injected existing authenticated Owner read surfaces only.

    The adapters must establish actual complete scope and lock ownership; no
    source file or confirmation flag can manufacture those observations.
    """
    def __init__(self, *, gateway_source_sha, lock_read, admission_read,
                 contabo_writer_read, gserver_writer_read, sink_read, gateway_read):
        self.gateway_sha = gateway_source_sha
        self.lock_read = lock_read
        self.admission_read = admission_read
        self.contabo_writer_read = contabo_writer_read
        self.gserver_writer_read = gserver_writer_read
        self.sink_read = sink_read
        self.gateway_read = gateway_read

    def owner_lock_snapshot(self, main, contract):
        try:
            snap = self.lock_read(main, contract)
            if _lock(snap, main, contract):
                return snap
        except Exception:
            pass
        return {"status": "UNKNOWN", "main": main, "contract_sha256": contract, "lock_id": None}

    def reservation_snapshot(self, main, contract):
        result = {"status": "UNKNOWN", "main": main, "contract_sha256": contract,
                  "pending": None, "queued": None, "unknown": None}
        if not isinstance(self.gateway_sha, str) or not SHA.fullmatch(self.gateway_sha):
            return {**result, "reason": "GATEWAY_SOURCE_UNVERIFIED"}
        lock = self.owner_lock_snapshot(main, contract)
        if lock.get("status") != "VERIFIED":
            return {**result, "reason": "GLOBAL_ADMISSION_LOCK_UNVERIFIED"}
        lock_id = lock["lock_id"]
        try:
            snapshots = (
                ("ALL_SERVERCORE_SOURCE_REQUESTS", self.admission_read(main, contract, lock_id)),
                ("CONTABO_WRITER_ALL", self.contabo_writer_read(main, contract, lock_id)),
                ("GSERVER_WRITER_ALL", self.gserver_writer_read(main, contract, lock_id)),
                ("SHARED_RESULT_SINK_ALL", self.sink_read(main, contract, lock_id)))
            for scope, snap in snapshots:
                if not _bound(snap, main, contract, lock_id, scope):
                    raise ObservationError("INCOMPLETE_ADMISSION_OR_LEDGER_CENSUS")
            admission = _admission_index(snapshots[0][1]["rows"])
            contabo = _index(snapshots[1][1]["rows"])
            gserver = _index(snapshots[2][1]["rows"])
            sink = _index(snapshots[3][1]["rows"])
            census = set(admission) | set(contabo) | set(gserver) | set(sink)
            classes = {}
            for rid in sorted(census):
                ws = [row for row in (contabo.get(rid), gserver.get(rid)) if row is not None]
                # The complete per-host census is part of identity of each observation.
                if ((rid in contabo and contabo[rid].get("host") != "contabo")
                        or (rid in gserver and gserver[rid].get("host") != "gserver")):
                    classes[rid] = "UNKNOWN"
                    continue
                try:
                    classes[rid] = _classify(rid, admission.get(rid), ws, sink.get(rid),
                                             self.gateway_read, self.gateway_sha)
                except Exception:
                    classes[rid] = "UNKNOWN"
            checked_lock = self.owner_lock_snapshot(main, contract)
            if checked_lock.get("status") != "VERIFIED" or checked_lock["lock_id"] != lock_id:
                raise ObservationError("GLOBAL_ADMISSION_LOCK_CHANGED")
            counts = Counter(classes.values())
            unknown = counts["UNKNOWN"]
            return {"status": "UNKNOWN" if unknown else "VERIFIED",
                    "main": main, "contract_sha256": contract, "lock_id": lock_id,
                    "pending": None if unknown else counts["ACCEPTED_RUNNING"] + counts["PENDING_TERMINAL"],
                    "queued": None if unknown else counts["QUEUED"], "unknown": unknown,
                    "known_pending": counts["ACCEPTED_RUNNING"] + counts["PENDING_TERMINAL"],
                    "known_queued": counts["QUEUED"], "request_count": len(census),
                    "classification_counts": {k: counts[k] for k in CLASSIFICATIONS},
                    "classification_sha256": hashlib.sha256(json.dumps(
                        classes, sort_keys=True, separators=(",", ":")).encode()).hexdigest()}
        except Exception as exc:
            return {**result, "reason": str(exc) if isinstance(exc, ObservationError) else "OWNER_READ_UNVERIFIED"}
