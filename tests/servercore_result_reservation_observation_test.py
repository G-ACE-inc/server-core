import copy
import hashlib
import json
import sys
import unittest
from unittest.mock import patch
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import servercore_result_reservation_observation as reservation
import servercore_result_successor_prepare as prepare

MAIN, CONTRACT, GATEWAY = "a"*40, "b"*64, "c"*40
LOCK = "existing-owner-admission-fixture"


def rid(i):
    return "req_" + str(i)*24


def workflow(i, host="contabo", state="SENDER_ACCEPTED"):
    return {"request_id": rid(i), "host": host, "state": state, "identity_verified": True,
            "expected_sha": MAIN, "command_id": "host.command", "run_id": i,
            "repo_sha": "d"*40, "command_sha256": "e"*64}


def lock(main, contract):
    return {"status": "VERIFIED", "main": main, "contract_sha256": contract,
            "single_writer": True, "all_dispatch_admission_held": True,
            "snapshot_consistency_verified": True, "lock_id": LOCK}


def snapshot(scope, rows):
    return {"status": "VERIFIED_COMPLETE", "main": MAIN, "contract_sha256": CONTRACT,
            "scope": scope, "lock_id": LOCK, "rows": rows, "source_identity_verified": True,
            "source_revision": MAIN, "evidence_sha256": "f"*64}


def gateway(i, state="queued", attempts=0, host="contabo"):
    return {"identity_verified": True, "gateway_source_sha": GATEWAY, "http_status": 200,
            "body": {"events": [{"id": "11111111-1111-1111-1111-111111111111",
                     "source_id": reservation.SOURCE_ID, "provider_event_id": rid(i),
                     "event_type": reservation.EVENT_TYPE, "status": "received",
                     "deliveries": [{"id": "22222222-2222-2222-2222-222222222222",
                         "destination_id": reservation.DESTINATIONS[host], "status": state,
                         "attempt_count": attempts,
                         "outbox": {"id": "33333333-3333-3333-3333-333333333333",
                                    "status": "pending", "attempt_count": 0}}]}]}}


class ReservationTests(unittest.TestCase):
    def setUp(self):
        self.current_authority = {"repository":"G-ACE-inc/server-core",
                                  "kind":"github_issue_comment","marker":"GACE_BOUNDED_HOST_RESULT",
                                  "issue_number":500,"successor_issue_numbers":[501],
                                  "publisher_user_ids":[123]}  # synthetic fixture
        authority = patch.object(reservation,"load_target",side_effect=lambda:dict(self.current_authority))
        authority.start()
        self.addCleanup(authority.stop)
        self.admission = [workflow(1), workflow(2), workflow(3, "gserver"), workflow(4),
                          {**workflow(5, state="NO_SEND_TERMINAL"), "no_send_verified": True}]
        self.contabo = [{"request_id": rid(2), "host": "contabo", "state": "RUNNING",
                         "identity_verified": True, "live_verified": True}]
        self.gserver = [{"request_id": rid(3), "host": "gserver", "state": "COMPLETED",
                         "identity_verified": True, "terminal_verified": True,
                         "publication_pending": False, "result_state": "PASS"}]
        self.sink = [{"request_id": rid(3), "host": "gserver", "state": "PASS",
                      "identity_verified": True, "published": False, "discarded": False,
                      "terminal_verified": True},
                     {"request_id": rid(4), "host": "contabo", "state": "PASS",
                      "identity_verified": True, "published": True,
                      "receipt_marker_verified": True, "registered_at_publication_verified": True,
                      "receipt_publisher_verified":True,"publisher_user_id":123,"publication_source_sha":MAIN,
                      "result_url": "https://github.com/G-ACE-inc/server-core/issues/467#issuecomment-123",
                      "record": {"request_id": rid(4), "command_id": "host.command",
                                 "expected_sha": MAIN, "state": "PASS", "exit_code": 0}}]
        self.calls = []
        self.gateway_reply = gateway(1)

    def observer(self, lock_reader=lock, bad_scope=None):
        def reader(scope, rows):
            def call(main, contract, lock_id):
                value = snapshot(scope, rows)
                if scope == bad_scope:
                    value["status"] = "PARTIAL"
                return value
            return call
        def read_gateway(path):
            self.calls.append(path)
            url = urlsplit(path)
            self.assertEqual(url.path, "/admin/events")
            self.assertEqual(parse_qs(url.query), {"sourceId": [reservation.SOURCE_ID], "eventId": [rid(1)]})
            return self.gateway_reply
        return reservation.ExistingOwnerReservationObserver(gateway_source_sha=GATEWAY,
            lock_read=lock_reader, admission_read=reader("ALL_SERVERCORE_SOURCE_REQUESTS", self.admission),
            contabo_writer_read=reader("CONTABO_WRITER_ALL", self.contabo),
            gserver_writer_read=reader("GSERVER_WRITER_ALL", self.gserver),
            sink_read=reader("SHARED_RESULT_SINK_ALL", self.sink), gateway_read=read_gateway)

    def test_complete_bound_census_deduplicates_and_only_queries_unresolved_gateway(self):
        self.admission.append(copy.deepcopy(self.admission[1]))
        self.contabo.append(copy.deepcopy(self.contabo[0]))
        observed = self.observer().reservation_snapshot(MAIN, CONTRACT)
        self.assertEqual((observed["status"], observed["pending"], observed["queued"], observed["unknown"]),
                         ("VERIFIED", 2, 1, 0))
        self.assertEqual(observed["request_count"], 5)
        self.assertEqual(observed["classification_counts"]["PUBLISHED"], 1)
        self.assertEqual(observed["classification_counts"]["NO_DISPATCH_TERMINAL"], 1)
        self.assertEqual(self.calls, [reservation.exact_gateway_path(rid(1))])
        self.assertEqual(observed["lock_id"], LOCK)
        owner = prepare.GitHubOwner(reservation_observer=self.observer())
        self.assertEqual(owner.reservation_snapshot(MAIN, CONTRACT)["pending"], 2)
        self.assertEqual(owner.owner_lock_snapshot(MAIN, CONTRACT)["lock_id"], LOCK)
        self.assertEqual(prepare.GitHubOwner().reservation_snapshot(MAIN, CONTRACT)["status"], "UNKNOWN")

    def test_gateway_empty_delivered_retrying_partial_and_throttled_never_zero_queue(self):
        invalid = [
            {**gateway(1), "body": {"events": []}},
            gateway(1, "delivered", 1),
            gateway(1, "retrying", 1),
            gateway(1, "delivering", 1),
            gateway(1, "dead", 2),
            gateway(1, "unknown", 1),
            gateway(1, host="gserver"),
            {**gateway(1), "http_status": 429},
            {**gateway(1), "http_status": 403},
            {**gateway(1), "gateway_source_sha": MAIN},
        ]
        incomplete = gateway(1)
        incomplete["body"]["events"][0]["deliveries"][0]["outbox"] = None
        invalid.append(incomplete)
        for response in invalid:
            self.gateway_reply = response
            observed = self.observer().reservation_snapshot(MAIN, CONTRACT)
            self.assertEqual((observed["status"], observed["pending"], observed["queued"], observed["unknown"]),
                             ("UNKNOWN", None, None, 1))
            self.assertEqual(observed["known_pending"], 2)

    def test_orphan_running_ack_without_sink_and_terminal_identity_conflict_unknown(self):
        self.contabo[0]["live_verified"] = False
        self.sink.pop(0)  # Gserver ACK without the shared Sink original.
        self.sink[0]["record"]["request_id"] = rid(9)
        observed = self.observer().reservation_snapshot(MAIN, CONTRACT)
        self.assertEqual((observed["status"], observed["unknown"]), ("UNKNOWN", 3))
        self.assertEqual(observed["known_queued"], 1)

    def test_duplicate_conflict_partial_census_and_lost_lock_fail_closed(self):
        incomplete = self.observer(bad_scope="GSERVER_WRITER_ALL").reservation_snapshot(MAIN, CONTRACT)
        self.assertEqual(incomplete["reason"], "INCOMPLETE_ADMISSION_OR_LEDGER_CENSUS")
        self.admission.append({**self.admission[0], "host": "gserver"})
        duplicate = self.observer().reservation_snapshot(MAIN, CONTRACT)
        self.assertEqual(duplicate["reason"], "REQUEST_DUPLICATE_CONFLICT")
        self.admission.pop()
        calls = []
        def unsafe_lock(main, contract):
            calls.append(1)
            return lock(main, contract) if len(calls) == 1 else {**lock(main, contract), "lock_id": "changed"}
        changed = self.observer(lock_reader=unsafe_lock).reservation_snapshot(MAIN, CONTRACT)
        self.assertEqual(changed["reason"], "GLOBAL_ADMISSION_LOCK_CHANGED")

    def test_project_actual_writer_and_sink_metadata_without_raw_streams(self):
        wf = {**workflow(1), "repository": "seigo-gace/debug-ai"}
        raw = {"request_id": rid(1), "repository": wf["repository"], "source_sha": wf["repo_sha"],
               "accepted_dispatcher_sha": MAIN, "command_sha256": wf["command_sha256"],
               "state": "HOST_COMMAND_PASS", "exit_code": 0, "stdout": "private-test-fixture",
               "stderr": ""}
        row = reservation.project_writer_record(wf, raw, file_request_id=rid(1), marker_present=True)
        self.assertTrue(row["terminal_verified"])
        self.assertNotIn("stdout", row)
        bad = reservation.project_writer_record(wf, {**raw, "accepted_dispatcher_sha": "f"*40},
                                                file_request_id=rid(1), marker_present=True)
        self.assertFalse(bad["identity_verified"])
        receipt = {"request_id": rid(1), "command_id": "host.command", "state": "PASS", "exit_code": 0,
                   "expected_sha": MAIN, "host_sha": MAIN}
        source = {**receipt, "stdout": "private-test-fixture", "stderr": "",
                  "published": {"url": "https://github.com/G-ACE-inc/server-core/issues/467#issuecomment-99",
                                "comment_id": 99}}
        # A legacy original Source registry may lack publisher IDs; exact
        # current explicit authorization still binds its historical receipt.
        original = {**self.current_authority,"issue_number":467,"successor_issue_numbers":[]}
        original.pop("publisher_user_ids")
        registry = {"verified":True,"source_sha":MAIN,"contract":original}
        public_receipt = {**receipt,"stdout":"","stderr":"",
                          "stdout_bytes":len(source["stdout"].encode()),
                          "stdout_chars":len(source["stdout"]),
                          "stdout_sha256":hashlib.sha256(source["stdout"].encode()).hexdigest(),
                          "stderr_bytes":0,"stderr_chars":0,
                          "stderr_sha256":hashlib.sha256(b"").hexdigest()}
        comment = {"id":99,"html_url":source["published"]["url"],"user":{"id":123},
                   "body":"<!-- GACE_BOUNDED_HOST_RESULT request_id=" + rid(1) + " -->\n" +
                          "```json\n" + json.dumps(public_receipt) + "\n```"}
        projected = reservation.project_sink_record(wf,source,comment=comment,registered_at_publication=True,
                                                    publication_registry=registry)
        self.assertTrue(projected["receipt_marker_verified"])
        self.assertNotIn("stdout", projected["record"])
        self.assertTrue(reservation._receipt_verified(wf, projected))
        self.assertTrue(projected["receipt_publisher_verified"])
        self.assertEqual(projected["publisher_user_id"],123)
        self.assertEqual(projected["publication_source_sha"],MAIN)
        wrong = reservation.project_sink_record(wf,source,comment={**comment,"id":98},
                                                registered_at_publication=True,publication_registry=registry)
        self.assertFalse(reservation._receipt_verified(wf,wrong))
        # No acceptance from old marker-only observation, forged foreign author,
        # current-active mismatch, invalid origin Source, or a changed body pin.
        for kwargs in (
            {"publication_registry":None},
            {"registered_at_publication":False},
            {"publication_registry":{**registry,"verified":False}},
            {"publication_registry":{**registry,"source_sha":"wrong"}},
            {"publication_registry":{**registry,"contract":{**original,"issue_number":468}}},
            {"publication_registry":{**registry,"contract":{**original,"publisher_user_ids":[999]}}},
            {"comment":{**comment,"user":{"id":999}}},
            {"comment":{**comment,"user":None}},
        ):
            args={"comment":comment,"registered_at_publication":True,"publication_registry":registry,**kwargs}
            self.assertFalse(reservation._receipt_verified(wf,reservation.project_sink_record(wf,source,**args)))
        for changed in ({**source,"publication_issue":468},
                        {**source,"publication_body_sha256":"f"*64}):
            self.assertFalse(reservation._receipt_verified(wf,reservation.project_sink_record(
                wf,changed,comment=comment,registered_at_publication=True,publication_registry=registry)))
        pinned={**source,"publication_issue":467,
                "publication_body_sha256":hashlib.sha256(comment["body"].encode()).hexdigest()}
        self.assertTrue(reservation._receipt_verified(wf,reservation.project_sink_record(
            wf,pinned,comment=comment,registered_at_publication=True,publication_registry=registry)))
        self.current_authority["publisher_user_ids"]=[999]
        self.assertFalse(reservation._receipt_verified(wf,reservation.project_sink_record(
            wf,source,comment=comment,registered_at_publication=True,publication_registry=registry)))

    def test_marker_only_census_is_unknown_not_zero_reservation(self):
        self.sink[1].pop("receipt_publisher_verified")
        result = self.observer().reservation_snapshot(MAIN,CONTRACT)
        self.assertEqual((result["status"],result["pending"],result["queued"],result["unknown"]),
                         ("UNKNOWN",None,None,1))
        self.assertEqual(result["classification_counts"]["PUBLISHED"],0)

    def test_gserver_running_fingerprint_and_completed_ack_projection(self):
        wf = {**workflow(3, "gserver"), "request_fingerprint": "a"*64}
        raw = {"state": "RUNNING", "request_fingerprint": wf["request_fingerprint"]}
        self.assertFalse(reservation.project_writer_record(wf, raw, file_request_id=rid(3),
                         marker_present=False)["live_verified"])
        self.assertTrue(reservation.project_writer_record(wf, raw, file_request_id=rid(3),
                        marker_present=False, live_verified=True)["live_verified"])
        h = hashlib.sha256(b"").hexdigest()
        result = {"request_id": rid(3), "host_target": "gserver", "repository": "seigo-gace/G-ACEserver",
                  "repo_sha": wf["repo_sha"], "host_sha": wf["repo_sha"], "dispatcher_sha": MAIN,
                  "command_sha256": wf["command_sha256"], "state": "PASS", "exit_code": 0,
                  "stdout": "", "stderr": "", "stdout_sha256": h, "stderr_sha256": h}
        done = {**raw, "state": "COMPLETED", "publication_pending": False, "result": result}
        projected = reservation.project_writer_record(wf, done, file_request_id=rid(3), marker_present=False)
        self.assertEqual((projected["terminal_verified"], projected["publication_pending"]), (True, False))
        self.assertFalse(reservation.project_writer_record(wf, {**done, "request_fingerprint": "b"*64},
                         file_request_id=rid(3), marker_present=False)["identity_verified"])

    def test_distinct_workflow_runs_of_same_verified_effect_count_once(self):
        self.admission.append({**self.admission[0], "run_id": 101, "state": "SENDER_UNKNOWN"})
        self.admission.append({**self.admission[0], "run_id": 102, "state": "NO_SEND_TERMINAL",
                               "no_send_verified": True})
        observed = self.observer().reservation_snapshot(MAIN, CONTRACT)
        self.assertEqual((observed["status"], observed["request_count"], observed["queued"]),
                         ("VERIFIED", 5, 1))
        self.assertEqual(self.calls, [reservation.exact_gateway_path(rid(1))])
        self.admission[-1]["command_sha256"] = "a"*64
        self.assertEqual(self.observer().reservation_snapshot(MAIN, CONTRACT)["reason"],
                         "REQUEST_DUPLICATE_CONFLICT")

    def test_unbound_sender_id_or_cross_host_writer_cannot_vanish(self):
        self.admission.append({**workflow(6), "request_id": None, "command_id": "dev.job"})
        unknown = self.observer().reservation_snapshot(MAIN, CONTRACT)
        self.assertEqual(unknown["reason"], "REQUEST_ID_UNVERIFIED")
        self.admission.pop()
        self.gserver.append({**self.contabo[0], "host": "gserver"})
        observed = self.observer().reservation_snapshot(MAIN, CONTRACT)
        self.assertEqual((observed["status"], observed["unknown"]), ("UNKNOWN", 1))


if __name__ == "__main__":
    unittest.main()
