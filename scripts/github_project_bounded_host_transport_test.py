#!/usr/bin/env python3
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import tempfile
import unittest
from unittest.mock import patch

import servercore_bounded_host_gateway_send as sender
import servercore_bounded_host_receiver as receiver
from gace_internal_delivery_auth import verify_delivery

CONTRACT = {
    "request_schema": "gace.servercore-bounded-host.request/v1",
    "allowed_command_ids": ["project.git_head", "project.git_status"],
    "transport": {
        "event_type": "gace.servercore-bounded-host.requested",
        "destination_id": "server-core-bounded-host",
        "source_id": "server-core-github",
        "gateway_url_env": "GACE_EVENT_GATEWAY_URL",
        "gateway_token_env": "GACE_EVENT_GATEWAY_TOKEN",
    },
}


class GatewaySendTests(unittest.TestCase):
    def test_long_unicode_command_is_bound_before_transport(self):
        contract = {**CONTRACT, "allowed_command_ids": ["host.command"]}
        command = "# 自由コマンド\n" + "x" * 6000 + "\nprintf '%s' '保持'\n"
        request = sender.validate_cli("host.command", "a" * 40, contract,
                                      repository="G-ACE-inc/server-core", repo_sha="a" * 40,
                                      host_command=command)
        admitted = receiver.validate_request(request, contract)
        self.assertEqual(admitted["command"], command)
        for changed in (command[:4000], command.replace("保持", "置換")):
            with self.subTest(change=len(changed)):
                with self.assertRaisesRegex(receiver.ReceiverError, "HOST_COMMAND_TRANSPORT_CHANGED"):
                    receiver.validate_request({**request, "command": changed}, contract)

    def test_invalid_command_digest_is_rejected(self):
        contract = {**CONTRACT, "allowed_command_ids": ["host.command"]}
        request = sender.validate_cli("host.command", "a" * 40, contract,
                                      repository="G-ACE-inc/server-core", repo_sha="a" * 40,
                                      host_command="printf ok")
        for digest in (None, [], "private error text", "a" * 63):
            with self.subTest(digest=digest):
                with self.assertRaisesRegex(receiver.ReceiverError, "HOST_COMMAND_DIGEST_INVALID"):
                    receiver.validate_request({**request, "command_sha256": digest}, contract)

    # Regression: CLI parameter order must never change the selected Host command.
    def test_cli_host_command_does_not_shift_into_dev_job_arguments(self):
        from unittest.mock import patch
        import sys
        contract = {**CONTRACT, "allowed_command_ids": ["host.command"]}
        argv = ["sender", "--command-id", "host.command", "--expected-sha", "a"*40,
                "--repository", "seigo-gace/astera_v8", "--repo-sha", "b"*40,
                "--host-command", "git status --short"]
        with patch.object(sys, "argv", argv), patch.object(sender, "load_contract", return_value=contract), \
             patch.object(sender, "send", return_value={"ok": True}) as send:
            self.assertEqual(sender.main(), 0)
        request = send.call_args.args[0]
        self.assertEqual(request["command_id"], "host.command")
        self.assertEqual(request["repository"], "seigo-gace/astera_v8")
        self.assertEqual(request["command"], "git status --short")

    def test_cli_host_request_id_correlates_with_committed_file(self):
        import sys
        contract = {**CONTRACT, "allowed_command_ids": ["host.command"]}
        file_id = "req_" + "a" * 24
        argv = ["sender", "--command-id", "host.command", "--expected-sha", "a" * 40,
                "--repository", "G-ACE-inc/server-core", "--repo-sha", "a" * 40,
                "--host-command", "pwd", "--request-id", file_id]
        with patch.object(sys, "argv", argv), patch.object(sender, "load_contract", return_value=contract), \
             patch.object(sender, "send", return_value={"ok": True}) as send:
            self.assertEqual(sender.main(), 0)
        self.assertEqual(send.call_args.args[0]["id"], file_id)
        legacy = sender.validate_cli("host.command", "a" * 40, contract,
                                     repository="G-ACE-inc/server-core", repo_sha="a" * 40,
                                     host_command="pwd")
        self.assertRegex(legacy["id"], r"^req_[a-f0-9]{24}$")
        self.assertNotEqual(legacy["id"], file_id)
        for bad in ("req_short", "req_" + "A" * 24, "req_" + "b" * 25):
            with self.subTest(bad=bad), self.assertRaisesRegex(sender.SendError, "HOST_REQUEST_ID_INVALID"):
                sender.validate_cli("host.command", "a" * 40, contract,
                                    repository="G-ACE-inc/server-core", repo_sha="a" * 40,
                                    host_command="pwd", request_id=bad)
        with self.assertRaisesRegex(sender.SendError, "HOST_REQUEST_ID_INVALID"):
            sender.validate_cli("project.git_head", "a" * 40, CONTRACT, request_id=file_id)

    def test_cli_parallel_scope_reaches_actual_event_for_both_hosts(self):
        import sys
        contract = {**CONTRACT, "allowed_command_ids": ["host.command"],
                    "host_targets": {"gserver": {
                        "target_id": "gserver", "repository": "seigo-gace/G-ACEserver",
                        "common_command_id": "host.command", "fixed_command_terminal": False,
                        "status": "HOST_ADMITTED", "transport": {
                            "destination_id": "gserver-bounded-host",
                            "receiver_endpoint": "/internal/gserver-bounded-host"}}}}
        resources = ["data:terminal-probe/b", "data:terminal-probe/a"]
        for host in (None, "gserver"):
            with self.subTest(host=host):
                repo = "seigo-gace/G-ACEserver" if host else "G-ACE-inc/server-core"
                argv = ["sender", "--command-id", "host.command", "--expected-sha", "a"*40,
                        "--repository", repo, "--repo-sha", "a"*40, "--host-command", "printf ok",
                        "--parallel-resources-json", json.dumps(resources)]
                if host:
                    argv += ["--host-target", host]
                with patch.object(sys, "argv", argv), patch.object(sender, "load_contract", return_value=contract), \
                     patch.object(sender, "send", return_value={"ok": True}) as send:
                    self.assertEqual(sender.main(), 0)
                req = send.call_args.args[0]
                event = sender.build_event(req, contract)
                self.assertEqual(event["data"]["parallel_resources"], sorted(resources))
                if host:
                    sender.servercore_gserver_target.validate_request(event["data"], contract)
                    self.assertEqual(event["destinationId"], "gserver-bounded-host")
                else:
                    self.assertEqual(receiver.validate_request(event["data"], contract)["parallel_resources"],
                                     sorted(resources))

    def test_cli_invalid_parallel_scope_never_dispatches(self):
        import sys
        contract = {**CONTRACT, "allowed_command_ids": ["host.command"]}
        for raw in ("null", "[]", "not-json", '["data:x","data:x"]'):
            argv = ["sender", "--command-id", "host.command", "--expected-sha", "a"*40,
                    "--repository", "G-ACE-inc/server-core", "--repo-sha", "a"*40,
                    "--host-command", "printf ok", "--parallel-resources-json", raw]
            with self.subTest(raw=raw), patch.object(sys, "argv", argv), \
                 patch.object(sender, "load_contract", return_value=contract), \
                 patch.object(sender, "send") as send, self.assertRaises(SystemExit):
                sender.main()
            send.assert_not_called()

    def test_cli_source_reflect_passes_repository_and_branch(self):
        from unittest.mock import patch
        import sys
        contract = {**CONTRACT, "allowed_command_ids": ["project.source_reflect"]}
        argv = ["sender", "--command-id", "project.source_reflect", "--expected-sha", "b"*40,
                "--expected-before", "a"*40, "--reflect-repository", "seigo-gace/TGserver",
                "--reflect-branch", "main"]
        with patch.object(sys, "argv", argv), patch.object(sender, "load_contract", return_value=contract), \
             patch.object(sender, "send", return_value={"ok": True}) as send:
            self.assertEqual(sender.main(), 0)
        request = send.call_args.args[0]
        self.assertEqual(request["repository"], "seigo-gace/TGserver")
        self.assertEqual(request["branch"], "main")

    def test_build_event(self):
        req = {
            "schema": "gace.servercore-bounded-host.request/v1",
            "id": "req_" + "a" * 24,
            "command_id": "project.git_head",
            "expected_sha": "b" * 40,
        }
        event = sender.build_event(req, CONTRACT)
        self.assertEqual(event["destinationId"], "server-core-bounded-host")
        self.assertEqual(event["eventType"], "gace.servercore-bounded-host.requested")
        self.assertEqual(event["data"], req)

    def test_rejects_unregistered_command(self):
        with self.assertRaises(sender.SendError):
            sender.validate_cli("system.shell", "a" * 40, CONTRACT)

    def test_remote_registered_tests_denied(self):
        from pathlib import Path
        contract = json.loads((Path(__file__).resolve().parents[1] / "operations" / "github-project-bounded-host.json").read_text())
        self.assertNotIn("project.registered_tests", contract["allowed_command_ids"])
        with self.assertRaisesRegex(sender.SendError, "COMMAND_NOT_REGISTERED"):
            sender.validate_cli("project.registered_tests", "a" * 40, contract)

    def test_reflect_requires_before_sha_and_rejects_extra_fields(self):
        contract = {**CONTRACT, "allowed_command_ids": [*CONTRACT["allowed_command_ids"], "project.source_reflect"]}
        with self.assertRaisesRegex(sender.SendError, "REFLECT_BEFORE_INVALID"):
            sender.validate_cli("project.source_reflect", "b" * 40, contract)
        request = sender.validate_cli("project.source_reflect", "b" * 40, contract,
                                      expected_before="a" * 40)
        self.assertEqual(request["expected_before"], "a" * 40)
        self.assertEqual(receiver.validate_request(request, contract)["expected_sha"], "b" * 40)
        with self.assertRaisesRegex(receiver.ReceiverError, "REFLECT_KEYS_INVALID"):
            receiver.validate_request({**request, "shell": "echo nope"}, contract)
        with self.assertRaisesRegex(sender.SendError, "UNEXPECTED_BEFORE_SHA"):
            sender.validate_cli("project.git_head", "b" * 40, contract,
                                expected_before="a" * 40)

    def test_reflect_rejected_without_admitted_socket(self):
        contract = {**CONTRACT, "allowed_command_ids": [*CONTRACT["allowed_command_ids"], "project.source_reflect"]}
        request = sender.validate_cli("project.source_reflect", "b" * 40, contract,
                                      expected_before="a" * 40)
        with self.assertRaisesRegex(receiver.ReceiverError, "REFLECT_EXECUTOR_UNAVAILABLE"):
            receiver.dispatch_reflect(request, "/tmp/no-such-gace-approved-socket")

    def test_terminal_host_preflight_denials_do_not_retry_as_infrastructure(self):
        import io
        class Socket:
            def __init__(self, code): self.code = code
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def settimeout(self, _): pass
            def connect(self, _): pass
            def sendall(self, _): pass
            def makefile(self, _):
                return io.BytesIO(json.dumps({"ok": False, "error": self.code}).encode() + bytes([10]))
        request = {"id": "req_" + "a"*24, "command_id": "project.source_reflect",
                   "expected_sha": "b"*40, "expected_before": "a"*40}
        for code in ("DIRTY_CHECKOUT_DENIED", "REMOTE_BRANCH_SHA_MISMATCH", "BEFORE_SHA_MISMATCH"):
            with self.subTest(code=code), patch.object(receiver.socket, "socket", return_value=Socket(code)):
                with self.assertRaises(receiver.ReceiverError) as error:
                    receiver.dispatch_reflect(request)
                self.assertEqual(error.exception.status, 422)
                self.assertEqual(error.exception.code, "REFLECT_PREFLIGHT_" + code)
        with patch.object(receiver.socket, "socket", return_value=Socket("GIT_EXECUTION_FAILED")):
            with self.assertRaises(receiver.ReceiverError) as error:
                receiver.dispatch_reflect(request)
            self.assertEqual(error.exception.status, 503)

    def test_gateway_send_accepts_202(self):
        req = sender.validate_cli("project.git_head", "c" * 40, CONTRACT)

        class FakeResponse:
            status = 202

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, _n):
                return b'{"ok":true}'

        class FakeOpener:
            def open(self, request, timeout=0):
                self.request = request
                return FakeResponse()

        opener = FakeOpener()
        env = {
            "GACE_EVENT_GATEWAY_URL": "https://gateway.test",
            "GACE_EVENT_GATEWAY_TOKEN": "token",
        }
        payload = sender.send(req, CONTRACT, env=env, opener=opener)
        self.assertEqual(payload["ok"], True)
        self.assertIn(b"servercore-bounded-host", opener.request.data)

    def test_gateway_send_supports_host_files_for_bidirectional_repo_use(self):
        req = sender.validate_cli("project.git_head", "c" * 40, CONTRACT)

        class FakeResponse:
            status = 202
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, _n): return b'{"ok":true}'

        class FakeOpener:
            def open(self, request, timeout=0):
                self.request = request
                return FakeResponse()

        with tempfile.TemporaryDirectory() as tmp:
            url = Path(tmp) / "gateway-url"
            token = Path(tmp) / "gateway-token"
            url.write_text("https://gateway.test/internal/events\n", encoding="utf-8")
            token.write_text("host-machine-token\n", encoding="utf-8")
            os.chmod(token, 0o600)
            opener = FakeOpener()
            payload = sender.send(req, CONTRACT, env={
                "GACE_EVENT_GATEWAY_URL_FILE": str(url),
                "GACE_EVENT_GATEWAY_TOKEN_FILE": str(token),
            }, opener=opener)
            self.assertTrue(payload["ok"])
            scheme, supplied = opener.request.get_header("Authorization").split(" ", 1)
            self.assertEqual(scheme.lower(), "bearer")
            self.assertEqual(supplied, "host-machine-token")

    def test_host_token_file_fails_closed_on_ambiguity_or_open_permissions(self):
        req = sender.validate_cli("project.git_head", "c" * 40, CONTRACT)
        with tempfile.TemporaryDirectory() as tmp:
            token = Path(tmp) / "gateway-token"
            token.write_text("host-machine-token\n", encoding="utf-8")
            os.chmod(token, 0o644)
            base = {"GACE_EVENT_GATEWAY_URL": "https://gateway.test",
                    "GACE_EVENT_GATEWAY_TOKEN_FILE": str(token)}
            with self.assertRaisesRegex(sender.SendError, "TOKEN_FILE_PERMISSIONS_INVALID"):
                sender.send(req, CONTRACT, env=base)
            os.chmod(token, 0o600)
            with self.assertRaisesRegex(sender.SendError, "CONFIG_SOURCE_AMBIGUOUS"):
                sender.send(req, CONTRACT, env={**base, "GACE_EVENT_GATEWAY_TOKEN": "duplicate"})


class DeliveryAuthTests(unittest.TestCase):
    def test_signature_roundtrip(self):
        secret = b"test-secret"
        body = b'{"schema":"gace.servercore-bounded-host.request/v1"}'
        message_id = "msg_" + secrets.token_hex(8)
        timestamp = "1700000000"
        digest = hmac.new(
            secret,
            message_id.encode() + b"." + timestamp.encode() + b"." + body,
            hashlib.sha256,
        ).digest()
        headers = {
            "x-gace-destination": "server-core-bounded-host",
            "webhook-id": message_id,
            "webhook-timestamp": timestamp,
            "webhook-signature": "v1," + base64.b64encode(digest).decode(),
        }
        verify_delivery(
            headers,
            body,
            expected_destination="server-core-bounded-host",
            delivery_key=secret,
            now=1700000000,
            tolerance_seconds=300,
        )


class ServiceDeployTransportTests(unittest.TestCase):
    CONTRACT = {**CONTRACT, "allowed_command_ids": [*CONTRACT["allowed_command_ids"],
                                                    "service.deploy", "service.deploy_status"]}
    SHA = "c" * 40

    def deploy_request(self):
        return sender.validate_cli("service.deploy", self.SHA, self.CONTRACT,
                                   repository="seigo-gace/webhook-gateway", service="api")

    def test_sender_requires_exact_target_and_rejects_wildcards(self):
        request = self.deploy_request()
        self.assertEqual((request["repository"], request["service"]), ("seigo-gace/webhook-gateway", "api"))
        for service in ("*", "api;x", "../api", None):
            with self.assertRaisesRegex(sender.SendError, "SERVICE_DEPLOY_TARGET_INVALID"):
                sender.validate_cli("service.deploy", self.SHA, self.CONTRACT,
                                    repository="seigo-gace/webhook-gateway", service=service)
        with self.assertRaisesRegex(sender.SendError, "UNEXPECTED_DEPLOY_TARGET"):
            sender.validate_cli("project.git_head", self.SHA, self.CONTRACT, repository="a/b", service="api")
        with self.assertRaisesRegex(sender.SendError, "DEPLOY_REQUEST_ID_INVALID"):
            sender.validate_cli("service.deploy_status", self.SHA, self.CONTRACT, deploy_request_id="latest")

    def test_receiver_validation_keys(self):
        request = self.deploy_request()
        self.assertEqual(receiver.validate_request(request, self.CONTRACT)["service"], "api")
        with self.assertRaisesRegex(receiver.ReceiverError, "DEPLOY_KEYS_INVALID"):
            receiver.validate_request({**request, "compose_file": "/tmp/x.yml"}, self.CONTRACT)
        with self.assertRaisesRegex(receiver.ReceiverError, "DEPLOY_TARGET_INVALID"):
            receiver.validate_request({**request, "service": "api;whoami"}, self.CONTRACT)
        status = sender.validate_cli("service.deploy_status", self.SHA, self.CONTRACT,
                                     deploy_request_id="req_" + "1" * 24)
        self.assertEqual(receiver.validate_request(status, self.CONTRACT)["deploy_request_id"], "req_" + "1" * 24)

    def test_receiver_unavailable_socket_fails_closed(self):
        with self.assertRaisesRegex(receiver.ReceiverError, "DEPLOY_EXECUTOR_UNAVAILABLE"):
            receiver.dispatch_deploy(receiver.validate_request(self.deploy_request(), self.CONTRACT),
                                     "/tmp/no-such-gace-deploy-socket")

    def test_receiver_maps_writer_replies(self):
        request = receiver.validate_request(self.deploy_request(), self.CONTRACT)
        ok = {"ok": True, "request_id": request["id"], "state": "SERVICE_DEPLOY_ACCEPTED"}
        with patch.object(receiver, "deploy_socket_call", return_value=ok):
            self.assertEqual(receiver.dispatch_deploy(request)["deploy_state"], "SERVICE_DEPLOY_ACCEPTED")
        for reply, status in (({"ok": False, "error": "DEPLOY_LOCK_BUSY"}, 503),
                              ({"ok": False, "error": "SERVICE_NOT_REGISTERED"}, 422)):
            with patch.object(receiver, "deploy_socket_call", return_value=reply):
                with self.assertRaises(receiver.ReceiverError) as raised:
                    receiver.dispatch_deploy(request)
                self.assertEqual(raised.exception.status, status)
        with patch.object(receiver, "deploy_socket_call", return_value={**ok, "request_id": "req_" + "9" * 24}):
            with self.assertRaisesRegex(receiver.ReceiverError, "DEPLOY_RESULT_MISMATCH"):
                receiver.dispatch_deploy(request)

    def test_status_requires_terminal_pass_and_exact_sha(self):
        status = receiver.validate_request(sender.validate_cli(
            "service.deploy_status", self.SHA, self.CONTRACT, deploy_request_id="req_" + "1" * 24), self.CONTRACT)
        identity = {"ok": True, "request_id": status["deploy_request_id"], "source_sha": self.SHA}
        passed = {**identity, "state": "SERVICE_DEPLOY_PASS", "service": "api",
                  "repository": "seigo-gace/webhook-gateway", "recreated": False, "http_health": "HTTP_200"}
        with patch.object(receiver, "deploy_socket_call", return_value=passed):
            self.assertEqual(receiver.dispatch_deploy_status(status)["state"], "SERVICE_DEPLOY_PASS")
        for reply, code, http in (
                ({**identity, "state": "RUNNING"}, "DEPLOY_IN_PROGRESS", 503),
                ({**identity, "state": "FAIL"}, "DEPLOY_FAILED_OR_SHA_MISMATCH", 422),
                ({**passed, "source_sha": "d" * 40}, "DEPLOY_RESULT_MISMATCH", 422),
                ({**passed, "request_id": "req_" + "2" * 24}, "DEPLOY_RESULT_MISMATCH", 422),
                ({"ok": True, "state": "RUNNING"}, "DEPLOY_RESULT_MISMATCH", 422),
                ({"ok": False, "error": "DEPLOY_REQUEST_UNKNOWN"}, "DEPLOY_REQUEST_UNKNOWN", 422)):
            with patch.object(receiver, "deploy_socket_call", return_value=reply):
                with self.assertRaises(receiver.ReceiverError) as raised:
                    receiver.dispatch_deploy_status(status)
                self.assertEqual((raised.exception.code, raised.exception.status), (code, http))

    def test_committed_contract_registers_effects(self):
        from pathlib import Path
        contract = json.loads((Path(__file__).resolve().parents[1] / "operations" / "github-project-bounded-host.json").read_text())
        self.assertEqual(contract["command_effects"]["service.deploy"], "service_deploy")
        self.assertEqual(contract["command_effects"]["service.deploy_status"], "read_only")


if __name__ == "__main__":
    unittest.main()
