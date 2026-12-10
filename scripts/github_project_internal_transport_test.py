#!/usr/bin/env python3
import base64
import hashlib
import hmac
import json
import os
import tempfile
from unittest.mock import patch
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import github_project_internal_receiver as receiver
import github_project_internal_send as sender

CONTRACT = {
    "schema_version": "1.0",
    "name": "gace-github-project-control",
    "request_schema": "gace.github-project-control/v1",
    "request_actor": "seigo-gace",
    "project": {
        "owner": "seigo-gace",
        "number": 1,
        "node_id": "PVT_kwHODOQFoM4BEJII",
        "title": "G-ACE Development Platform",
    },
    "allowed_repository_owners": ["seigo-gace", "G-ACE-inc"],
    "allowed_fields": {
        "Wave": {"max_length": 16, "pattern": "Wave [0-9]{1,2}"},
        "Gate": {"max_length": 64, "pattern": "[A-Z][A-Z0-9_]{0,63}"},
        "Change Unit": {"max_length": 160},
        "Mutation Owner": {"max_length": 120},
    },
    "timeouts": {"command_seconds": 30},
    "internal_event_transport": {
        "result_sink": {
            "repository": "G-ACE-inc/server-core",
            "issue_number": 10,
            "dedupe_window_comments": 100,
            "successor_issue_numbers": [448],
            "dispatch_comment_ceiling": 2400,
        }
    },
}


def request_payload():
    return {
        "schema": "gace.github-project-control/v1",
        "id": "gpc_0123456789abcdef01234567",
        "actor": "seigo-gace",
        "operation": "set_field",
        "item_url": "https://github.com/G-ACE-inc/server-core/issues/10",
        "field": "Gate",
        "value": "CI_PASS",
    }


def signed_headers(body, secret=b"delivery-secret", now=1700000000):
    message_id = "delivery-123"
    timestamp = str(now)
    digest = hmac.new(
        secret,
        message_id.encode() + b"." + timestamp.encode() + b"." + body,
        hashlib.sha256,
    ).digest()
    return {
        "Content-Type": "application/json",
        "x-gace-destination": receiver.EXPECTED_DESTINATION,
        "webhook-id": message_id,
        "webhook-timestamp": timestamp,
        "webhook-signature": "v1," + base64.b64encode(digest).decode(),
    }


class FakeResponse:
    def __init__(self, payload, status=202):
        self.status = status
        self.payload = json.dumps(payload).encode()

    def read(self, _limit=-1):
        return self.payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class FakeOpener:
    def __init__(self, response):
        self.response = response
        self.request = None
        self.timeout = None

    def open(self, request, timeout=None):
        self.request = request
        self.timeout = timeout
        return self.response


class InternalTransportTests(unittest.TestCase):
    def test_sender_uses_internal_api_and_fixed_destination(self):
        opener = FakeOpener(FakeResponse({"ok": True, "duplicate": False, "deliveries": 1}))
        result = sender.send(
            request_payload(),
            env={
                "GACE_EVENT_GATEWAY_URL": "https://gateway.example.test",
                "GACE_EVENT_GATEWAY_TOKEN": "test-token",
            },
            opener=opener,
        )
        self.assertEqual(result, {"duplicate": False, "deliveries": 1})
        self.assertEqual(opener.request.full_url, "https://gateway.example.test/internal/events")
        body = json.loads(opener.request.data)
        self.assertEqual(body["destinationId"], "server-core-project-control")
        self.assertEqual(body["data"], request_payload())
        self.assertNotIn("test-token", opener.request.data.decode())

    def test_receiver_verifies_standard_webhook_signature(self):
        body = json.dumps(request_payload(), separators=(",", ":")).encode()
        headers = {key.lower(): value for key, value in signed_headers(body).items()}
        receiver.verify_delivery(headers, body, secret=b"delivery-secret", now=1700000000)
        headers["webhook-signature"] = "v1," + base64.b64encode(b"x" * 32).decode()
        with self.assertRaisesRegex(receiver.ReceiverError, "DELIVERY_SIGNATURE_INVALID"):
            receiver.verify_delivery(headers, body, secret=b"delivery-secret", now=1700000000)

    def test_receiver_rejects_stale_delivery(self):
        body = json.dumps(request_payload(), separators=(",", ":")).encode()
        headers = {key.lower(): value for key, value in signed_headers(body).items()}
        with self.assertRaisesRegex(receiver.ReceiverError, "DELIVERY_TIMESTAMP_OUT_OF_RANGE"):
            receiver.verify_delivery(headers, body, secret=b"delivery-secret", now=1700001000)

    def test_receiver_executes_only_valid_project_control_request(self):
        calls = []
        def fake_execute(request, _contract):
            calls.append(request)
            return {"REQUEST_ID":request["id"],"READBACK":request["value"],"MUTATION_PERFORMED":"YES"}
        server = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            receiver.make_handler(
                CONTRACT, secret=b"delivery-secret", execute_fn=fake_execute,
                publish_fn=lambda _request, _result, _contract: "PUBLISHED",
                now_fn=lambda:1700000000,
            ),
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            body=json.dumps(request_payload(),separators=(",",":")).encode()
            request=urllib.request.Request(
                f"http://127.0.0.1:{server.server_port}{receiver.RECEIVER_PATH}",
                data=body,method="POST",headers=signed_headers(body),
            )
            with urllib.request.urlopen(request) as response:
                payload=json.loads(response.read())
                self.assertEqual(response.status,200)
                self.assertEqual(response.headers["x-gace-accepted"],"true")
            self.assertEqual(payload["result_evidence"],"PUBLISHED")
            self.assertEqual(len(calls),1)

            bad=request_payload()
            bad["field"]="Forbidden"
            bad_body=json.dumps(bad,separators=(",",":")).encode()
            bad_request=urllib.request.Request(
                f"http://127.0.0.1:{server.server_port}{receiver.RECEIVER_PATH}",
                data=bad_body,method="POST",headers=signed_headers(bad_body),
            )
            with self.assertRaises(urllib.error.HTTPError) as context:
                urllib.request.urlopen(bad_request)
            self.assertEqual(context.exception.code,422)
            self.assertEqual(len(calls),1)
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=2)

    def test_result_comment_is_bounded_and_deduplicated(self):
        calls = []
        posted = []
        def fake_gh(args, _contract):
            calls.append(args)
            if args == ["api", "user"]:
                return json.dumps({"login": "seigo-gace"})
            if "-f" in args:
                body = next(v[5:] for v in args if v.startswith("body="))
                self.assertIn("/issues/448/comments", args[1])
                posted.append(body)
                return json.dumps({"id": 1, "body": body, "user": {"login": "seigo-gace"}})
            if "/comments?" in args[1]:
                return json.dumps([])
            return json.dumps({"comments": 2500 if args[1].endswith("/10") else 0,
                               "state": "open", "locked": False})
        request = request_payload()
        result = {"REQUEST_ID": request["id"], "READBACK": "CI_PASS", "MUTATION_PERFORMED": "YES"}
        self.assertEqual(receiver.publish_result_comment(request, result, CONTRACT, gh_fn=fake_gh),
                         "PUBLISHED")
        self.assertEqual(len(posted), 1)
        self.assertIn("PROJECT_CONTROL_EXECUTION: PASS", posted[0])
        self.assertIn(request["id"], posted[0])
        self.assertNotIn("delivery-secret", posted[0])

        # Receipt beyond the old 100-comment window in the original Issue.
        calls.clear()
        def already_gh(args, _contract):
            calls.append(args)
            if args == ["api", "user"]:
                return json.dumps({"login": "seigo-gace"})
            if "/issues/10/comments?" in args[1] and args[1].endswith("page=1"):
                return json.dumps([{"body": "unrelated"}] * 100)
            if "/issues/10/comments?" in args[1] and args[1].endswith("page=2"):
                return json.dumps([{"body": posted[0], "user": {"login": "seigo-gace"}}])
            if "/issues/448/comments?" in args[1]:
                return json.dumps([])
            self.fail("unexpected effect or capacity lookup")
        self.assertEqual(receiver.publish_result_comment(request, result, CONTRACT, gh_fn=already_gh),
                         "ALREADY_PUBLISHED")
        self.assertEqual(len(calls), 4)

    def test_full_pool_fails_closed(self):
        def fake_gh(args, _contract):
            self.assertNotIn("-f", args)
            if "/comments?" in args[1]:
                return json.dumps([])
            return json.dumps({"comments": 2500, "state": "open", "locked": False})
        with self.assertRaisesRegex(receiver.ReceiverError, "RESULT_TARGET_POOL_EXHAUSTED"):
            receiver.select_result_target(CONTRACT, gh_fn=fake_gh)

    def test_incomplete_history_fails_closed(self):
        def fake_gh(args, _contract):
            return json.dumps([{"body": "unrelated"}] * 100)
        with self.assertRaisesRegex(receiver.ReceiverError, "RESULT_SINK_READBACK_INCOMPLETE"):
            receiver.find_result_comment(request_payload(), CONTRACT, gh_fn=fake_gh)

    def test_conflicting_original_receipt_fails_closed(self):
        marker = receiver.result_marker(request_payload())
        def fake_gh(args, _contract):
            return json.dumps([{"body": marker, "user": {"login": "seigo-gace"}}] if "/issues/10/" in args[1] else [])
        with self.assertRaisesRegex(receiver.ReceiverError, "RESULT_SINK_ORIGINAL_RECEIPT_MISMATCH"):
            receiver.find_result_comment(request_payload(), CONTRACT, gh_fn=fake_gh)

    def test_untrusted_result_author_fails_closed(self):
        marker = receiver.result_marker(request_payload())
        def fake_gh(args, _contract):
            return json.dumps([{"body": marker, "user": {"login": "other"}}]
                              if "/issues/10/" in args[1] else [])
        with self.assertRaisesRegex(receiver.ReceiverError, "RESULT_SINK_ORIGINAL_PUBLISHER_UNVERIFIED"):
            receiver.find_result_comment(request_payload(), CONTRACT, gh_fn=fake_gh)

    def test_wrong_publisher_identity_fails_closed(self):
        with self.assertRaisesRegex(receiver.ReceiverError, "RESULT_SINK_PUBLISHER_UNVERIFIED"):
            receiver.verify_result_publisher(CONTRACT, gh_fn=lambda *_: '{"login":"other"}')

    def test_preflight_prevents_new_effect_on_full_pool_or_prior_receipt(self):
        request = request_payload()
        original = {"REQUEST_ID": request["id"], "READBACK": request["value"],
                    "MUTATION_PERFORMED": "YES"}
        def must_not_execute(*_args):
            self.fail("new Project mutation was attempted")
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
                "GACE_PROJECT_CONTROL_LOCK": tmp + "/control.lock"}), \
                patch.object(receiver, "verify_result_publisher"):
            with patch.object(receiver, "find_result_comment", return_value=original):
                result, status = receiver.execute_and_publish(request, CONTRACT, must_not_execute)
                self.assertEqual((result, status), (original, "ALREADY_PUBLISHED"))
            with patch.object(receiver, "find_result_comment", return_value=None), \
                    patch.object(receiver, "select_result_target",
                                 side_effect=receiver.ReceiverError("RESULT_TARGET_POOL_EXHAUSTED", 503)):
                with self.assertRaisesRegex(receiver.ReceiverError, "RESULT_TARGET_POOL_EXHAUSTED"):
                    receiver.execute_and_publish(request, CONTRACT, must_not_execute)

    def test_result_reservation_recovery_never_replays_effect(self):
        request = request_payload()
        result = {"REQUEST_ID": request["id"], "READBACK": request["value"], "MUTATION_PERFORMED": "YES"}
        for fault in ("post_after", "wrong_target", "patch_after", "patch_before_twice"):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"GACE_PROJECT_CONTROL_LOCK": tmp + "/control.lock"}):
                comments, edits, attempts = [], [], []
                def effect(*_args):
                    edits.append(request["value"])
                    return result
                def gh(args, _contract):
                    if args == ["api", "user"]:
                        return json.dumps({"login": CONTRACT["request_actor"]})
                    if args[1] == "--method":
                        self.assertEqual(args[2], "PATCH")
                        attempts.append(args[3]);self.assertEqual(args[3], "repos/G-ACE-inc/server-core/issues/comments/1")
                        if fault == "patch_before_twice":
                            raise receiver.ControlError("GH_COMMAND_TIMEOUT")
                        comments[0]["body"] = args[-1].removeprefix("body=")
                        if fault == "patch_after":
                            raise receiver.ControlError("GH_COMMAND_TIMEOUT")
                        return json.dumps(comments[0])
                    path = args[1]
                    if "/issues/comments/" in path:
                        return json.dumps(comments[0])
                    if "/comments?" in path:
                        return json.dumps(comments if "/issues/448/" in path else [])
                    if "-f" in args:
                        self.assertIn("/issues/448/comments", path)
                        self.assertEqual(comments, [])
                        row = {"id": 1, "body": args[-1].removeprefix("body="), "user": {"login": CONTRACT["request_actor"]}, "issue_url": "https://api.github.com/repos/G-ACE-inc/server-core/issues/448"}
                        comments.append(row)
                        if fault == "post_after":
                            raise receiver.ControlError("GH_COMMAND_TIMEOUT")
                        if fault == "wrong_target":
                            return json.dumps({**row, "issue_url": row["issue_url"].replace("448", "10")})
                        return json.dumps(row)
                    return json.dumps({"comments": 2500 if path.endswith("/10") else 0, "state": "open", "locked": False})
                if fault == "patch_after":
                    self.assertEqual(receiver.execute_and_publish(request, CONTRACT, effect, gh_fn=gh), (result, "PUBLISHED"))
                    self.assertEqual(receiver.execute_and_publish(request, CONTRACT, effect, gh_fn=gh), (result, "ALREADY_PUBLISHED"))
                    self.assertEqual(edits, [request["value"]]);self.assertEqual(len(attempts), 1)
                else:
                    with self.assertRaises((receiver.ControlError, receiver.ReceiverError)):
                        receiver.execute_and_publish(request, CONTRACT, effect, gh_fn=gh)
                    expected = [request["value"]] if fault == "patch_before_twice" else []
                    self.assertEqual(edits, expected)
                    self.assertEqual(len(comments), 1);self.assertIn("PROJECT_CONTROL_EXECUTION: PENDING", comments[0]["body"])
                    with self.assertRaisesRegex(receiver.ReceiverError, "ORIGINAL_OPERATION_UNRESOLVED"):
                        receiver.execute_and_publish(request, CONTRACT, effect, gh_fn=gh)
                    self.assertEqual(edits, expected)

    def test_receiver_maps_operational_failure_to_retryable_status(self):
        def fake_execute(_request,_contract):
            from github_project_control import ControlError
            raise ControlError("GH_COMMAND_TIMEOUT")
        server=ThreadingHTTPServer(
            ("127.0.0.1",0),
            receiver.make_handler(
                CONTRACT,secret=b"delivery-secret",execute_fn=fake_execute,
                publish_fn=lambda _request,_result,_contract:"PUBLISHED",
                now_fn=lambda:1700000000,
            ),
        )
        thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
        try:
            body=json.dumps(request_payload(),separators=(",",":")).encode()
            request=urllib.request.Request(
                f"http://127.0.0.1:{server.server_port}{receiver.RECEIVER_PATH}",
                data=body,method="POST",headers=signed_headers(body),
            )
            with self.assertRaises(urllib.error.HTTPError) as context:
                urllib.request.urlopen(request)
            self.assertEqual(context.exception.code,503)
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=2)


if __name__=="__main__":
    unittest.main()
