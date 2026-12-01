"""Signed target delivery through the existing Host ledger and Result Sink."""
import base64
import copy
import hashlib
import hmac
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import servercore_gserver_target as target
import servercore_result_sink as sink
import servercore_bounded_result_poll as poll
from gace_internal_delivery_auth import DeliveryAuthError


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.contract = json.loads((ROOT / "operations/github-project-bounded-host.json").read_text())
        self.contract["host_targets"]["gserver"].update(
            status="HOST_ADMITTED", canonical_host_root=str(self.root))
        self.key = b"isolated-test-key"
        self.request = dict(schema=self.contract["request_schema"], id="req_" + "a" * 24,
                            command_id="host.command", expected_sha="b" * 40,
                            repository=target.REPOSITORY, repo_sha="c" * 40,
                            command="printf test", command_sha256=hashlib.sha256(b"printf test").hexdigest(),
                            host_target="gserver")
        self.executions = 0

    def execute(self, request, root):
        self.executions += 1
        return dict(request_id=request["id"], host_target="gserver", repository=target.REPOSITORY,
                    repo_sha=request["repo_sha"], host_sha=request["repo_sha"],
                    dispatcher_sha=request["expected_sha"], command_sha256=request["command_sha256"],
                    state="PASS", exit_code=0, stdout="private output", stderr="",
                    stdout_sha256=hashlib.sha256(b"private output").hexdigest(),
                    stderr_sha256=hashlib.sha256(b"").hexdigest())

    def report(self, record):
        sink.accept_record(record, result_dir=self.root / "sink")
        return True

    def _headers(self, request):
        body = json.dumps(request).encode()
        signature = hmac.new(self.key, b"delivery.1000." + body, hashlib.sha256).digest()
        return {"x-gace-destination": "gserver-bounded-host", "webhook-id": "delivery",
                "webhook-timestamp": "1000", "webhook-signature":
                "v1," + base64.b64encode(signature).decode()}

    def deliver(self, *, request=None, bad_signature=False, report=None, execute=None):
        body = json.dumps(request or self.request).encode()
        signature = hmac.new(self.key, b"delivery.1000." + body, hashlib.sha256).digest()
        headers = {"x-gace-destination": "gserver-bounded-host", "webhook-id": "delivery",
                   "webhook-timestamp": "1000", "webhook-signature": "v1," + base64.b64encode(signature).decode()}
        if bad_signature:
            body += b" "
        return target.receive_delivery(headers, body, contract=self.contract, delivery_key=self.key,
                                       root=self.root, result_dir=self.root / "writer",
                                       lock_path=self.root / "lock", execute=execute or self.execute,
                                       report=report or self.report, now=1000)

    def test_signed_delivery_persists_and_duplicate_does_not_execute(self):
        first = self.deliver()
        self.assertEqual(first, self.deliver())
        self.assertEqual(self.executions, 1)
        record = sink.read_record(self.request["id"], self.root / "sink")
        self.assertEqual(record["target_evidence"]["dispatcher_sha"], self.request["expected_sha"])
        public = sink.comment_body(record)
        self.assertNotIn("private output", public)
        self.assertIn(first["command_sha256"], public)
        view = json.loads(public.split("```json\n", 1)[1].split("\n```", 1)[0])
        pins = dict(host_target="gserver", repo_sha=self.request["repo_sha"],
                    command_sha256=self.request["command_sha256"])
        self.assertEqual(poll.evaluate(view, self.request["id"], "host.command",
                                       self.request["expected_sha"], **pins), (0, "OK"))
        view["target_evidence"]["command_sha256"] = "f" * 64
        self.assertEqual(poll.evaluate(view, self.request["id"], "host.command",
                                       self.request["expected_sha"], **pins)[0], 3)

    def test_invalid_signature_and_unadmitted_host_never_execute(self):
        with self.assertRaises(DeliveryAuthError):
            self.deliver(bad_signature=True)
        self.contract["host_targets"]["gserver"]["status"] = "SOURCE_CONTRACT_ONLY"
        with self.assertRaisesRegex(target.GserverTargetError, "HOST_NOT_ADMITTED"):
            self.deliver()
        self.assertEqual(self.executions, 0)
        self.assertFalse((self.root / "writer").exists())

    def test_sink_retry_reuses_durable_result(self):
        with self.assertRaisesRegex(target.GserverTargetError, "SINK_UNAVAILABLE"):
            self.deliver(report=lambda record: False)
        self.deliver()
        self.assertEqual(self.executions, 1)

    def test_same_id_changed_command_is_rejected(self):
        self.deliver()
        changed = dict(self.request, command="printf other",
                       command_sha256=hashlib.sha256(b"printf other").hexdigest())
        with self.assertRaisesRegex(target.GserverTargetError, "REPLAY_CONFLICT"):
            self.deliver(request=changed)
        self.assertEqual(self.executions, 1)

    def test_interrupted_execution_never_reexecutes(self):
        def crash(request, root):
            raise RuntimeError("simulated worker crash")
        with self.assertRaises(RuntimeError):
            self.deliver(execute=crash)
        with self.assertRaisesRegex(target.GserverTargetError, "OUTCOME_UNKNOWN"):
            self.deliver()
        self.assertEqual(self.executions, 0)

    def test_preflight_failure_does_not_leave_running_receipt(self):
        def preflight(request, root):
            raise target.GserverTargetError("GSERVER_REPO_SHA_MISMATCH")

        with self.assertRaisesRegex(target.GserverTargetError, "REPO_SHA_MISMATCH"):
            target.receive_delivery(
                self._headers(self.request), json.dumps(self.request).encode(),
                contract=self.contract, delivery_key=self.key, root=self.root,
                result_dir=self.root / "writer", lock_path=self.root / "lock",
                execute=self.execute, preflight=preflight, report=self.report,
                now=1000,
            )
        self.assertFalse((self.root / "writer").exists())
        self.assertEqual(self.executions, 0)

    def test_scoped_delivery_preserves_strict_executor_schema_and_replay_binding(self):
        scoped = dict(self.request, parallel_resources=["data:terminal-probe/a"])
        preflights = []
        def preflight(request, root):
            self.assertEqual(request, self.request)
            preflights.append(request)
        def strict_execute(request, root):
            self.assertEqual(request, self.request)
            return self.execute(request, root)
        kwargs = dict(contract=self.contract, delivery_key=self.key, root=self.root,
                      result_dir=self.root / "writer", lock_path=self.root / "lock",
                      execute=strict_execute, preflight=preflight, report=self.report, now=1000)
        def receive(value):
            return target.receive_delivery(self._headers(value), json.dumps(value).encode(), **kwargs)
        first = receive(scoped)
        self.assertEqual(receive(scoped), first)
        self.assertEqual(self.executions, 1)
        self.assertEqual(len(preflights), 1)
        with self.assertRaisesRegex(target.GserverTargetError, "REPLAY_CONFLICT"):
            receive(dict(scoped, parallel_resources=["data:terminal-probe/b"]))
        self.assertEqual(self.executions, 1)

    def test_durable_acceptance_and_restart_result_only_retry(self):
        from servercore_service_deploy_socket import read_result
        writer = self.root / "writer"
        acks, reports = [], []
        def report(payload):
            reports.append(payload)
            return len(reports) > 1
        runtime = target.AcceptedResultPublisher(writer, report)
        def accepted(value):
            current = read_result(self.request["id"], writer)
            self.assertEqual(current["state"], "RUNNING")
            self.assertEqual(self.executions, 0)
            acks.append(value)
        result = target.receive_delivery(
            self._headers(self.request), json.dumps(self.request).encode(),
            contract=self.contract, delivery_key=self.key, root=self.root,
            result_dir=writer, lock_path=self.root/"lock", execute=self.execute,
            report=self.report, now=1000, runtime=runtime, on_accepted=accepted)
        self.assertEqual(acks, [{"request_id": self.request["id"], "state": "RUNNING"}])
        self.assertEqual(result["state"], "PASS")
        self.assertEqual(reports, [])
        record = read_result(self.request["id"], writer)
        self.assertTrue(record["publication_pending"])
        self.assertNotIn("command", record["publication_request"])
        self.assertFalse(runtime.publish_one(self.request["id"]))
        restarted = target.AcceptedResultPublisher(writer, report)
        self.assertEqual(restarted.recover_pending(), [self.request["id"]])
        self.assertTrue(restarted.publish_one(self.request["id"]))
        self.assertFalse(read_result(self.request["id"], writer)["publication_pending"])
        self.assertEqual(self.executions, 1)
        self.assertEqual(len(reports), 2)

    def test_live_duplicate_is_accepted_without_replay_but_unknown_is_not(self):
        import concurrent.futures
        import threading
        writer = self.root/"writer"
        entered, release = threading.Event(), threading.Event()
        runtime = target.AcceptedResultPublisher(writer, self.report)
        acks = []
        def execute(req, root):
            entered.set()
            if not release.wait(5):
                raise RuntimeError("TEST_TIMEOUT")
            return self.execute(req, root)
        def receive(rt):
            return target.receive_delivery(
                self._headers(self.request), json.dumps(self.request).encode(),
                contract=self.contract, delivery_key=self.key, root=self.root,
                result_dir=writer, lock_path=self.root/"lock", execute=execute,
                report=self.report, now=1000, runtime=rt, on_accepted=acks.append)
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            first = pool.submit(receive, runtime)
            try:
                self.assertTrue(entered.wait(3))
                self.assertEqual(receive(runtime)["state"], "RUNNING")
                with self.assertRaisesRegex(target.GserverTargetError, "OUTCOME_UNKNOWN"):
                    receive(target.AcceptedResultPublisher(writer, self.report))
                self.assertEqual(len(acks), 2)
            finally:
                release.set()
            self.assertEqual(first.result(5)["state"], "PASS")
        self.assertEqual(self.executions, 1)

    def test_busy_accepted_delivery_has_no_claim_or_ack(self):
        from servercore_terminal_parallel_scope import execution_lock
        from servercore_service_deploy_socket import read_result
        writer = self.root/"writer"
        runtime = target.AcceptedResultPublisher(writer, self.report)
        acks = []
        with execution_lock(self.root/"lock", writer, "req_"+"b"*24):
            with self.assertRaisesRegex(target.GserverTargetError, "GSERVER_COMMAND_BUSY"):
                target.receive_delivery(
                    self._headers(self.request), json.dumps(self.request).encode(),
                    contract=self.contract, delivery_key=self.key, root=self.root,
                    result_dir=writer, lock_path=self.root/"lock", execute=self.execute,
                    report=self.report, now=1000, runtime=runtime, on_accepted=acks.append)
        self.assertIsNone(read_result(self.request["id"], writer))
        self.assertEqual(acks, [])
        self.assertEqual(self.executions, 0)

    def test_sink_rejects_tampered_evidence(self):
        record = target.sink_record(self.execute(self.request, self.root), self.request)
        for field in ("stdout_sha256", "dispatcher_sha"):
            bad = copy.deepcopy(record)
            bad["target_evidence"][field] = "f" * (64 if field.endswith("256") else 40)
            with self.subTest(field=field), self.assertRaises(sink.SinkError):
                sink.accept_record(bad, result_dir=self.root / "sink")
        bad = copy.deepcopy(record)
        bad["target_evidence"]["repo_sha"] = "invalid"
        with self.assertRaises(sink.SinkError):
            sink.accept_record(bad, result_dir=self.root / "sink")


if __name__ == "__main__":
    unittest.main()
