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

    def paused_publisher(self, writer, report):
        # Keep the actual owner thread alive while tests inspect pending and
        # call publish_one deterministically, without racing background delivery.
        import threading
        release = threading.Event()
        runtime = target.AcceptedResultPublisher(writer, report)
        runtime._loop = release.wait
        runtime.start()
        self.addCleanup(runtime.close)
        self.addCleanup(release.set)
        self.assertTrue(runtime.is_ready())
        return runtime, release

    def test_dead_owner_does_not_claim_and_only_idle_owner_can_seal(self):
        from servercore_service_deploy_socket import read_result
        writer = self.root / "writer"
        runtime, release = self.paused_publisher(writer, self.report)
        request_id = self.request["id"]
        runtime.mark_live(request_id, "fixture-owner")
        release.set()
        runtime._thread.join(3)
        self.assertFalse(runtime.is_ready())
        self.assertFalse(runtime.seal_for_recovery_if_idle())
        runtime.clear_live(request_id, "fixture-owner")
        self.assertTrue(runtime.seal_for_recovery_if_idle())
        self.assertFalse(runtime.seal_for_recovery_if_idle())
        acks = []
        with self.assertRaisesRegex(target.GserverTargetError, "GSERVER_RESULT_PUBLISHER_UNAVAILABLE"):
            target.receive_delivery(
                self._headers(self.request), json.dumps(self.request).encode(),
                contract=self.contract, delivery_key=self.key, root=self.root,
                result_dir=writer, lock_path=self.root / "lock", execute=self.execute,
                report=self.report, now=1000, runtime=runtime, on_accepted=acks.append)
        self.assertEqual(acks, [])
        self.assertEqual(self.executions, 0)
        self.assertIsNone(read_result(request_id, writer))

    def test_active_reservation_precedes_durable_running_claim(self):
        from unittest.mock import patch
        writer = self.root / "writer"
        runtime, _ = self.paused_publisher(writer, self.report)
        original = target.durable_result
        observations = []

        def persist(request_id, value, result_dir):
            observations.append((value["state"], request_id in runtime._active))
            return original(request_id, value, result_dir)

        with patch.object(target, "durable_result", side_effect=persist):
            target.receive_delivery(
                self._headers(self.request), json.dumps(self.request).encode(),
                contract=self.contract, delivery_key=self.key, root=self.root,
                result_dir=writer, lock_path=self.root / "lock", execute=self.execute,
                report=self.report, now=1000, runtime=runtime, on_accepted=lambda _: None)
        self.assertEqual(observations, [("RUNNING", True), ("COMPLETED", True)])
        self.assertEqual(runtime._active, {})

    def test_durable_acceptance_and_restart_result_only_retry(self):
        from servercore_service_deploy_socket import read_result
        writer = self.root / "writer"
        acks, reports = [], []
        def report(payload):
            reports.append(payload)
            return len(reports) > 1
        runtime, _ = self.paused_publisher(writer, report)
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
        runtime, _ = self.paused_publisher(writer, self.report)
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
                    other, _ = self.paused_publisher(writer, self.report)
                    receive(other)
                self.assertEqual(len(acks), 2)
            finally:
                release.set()
            self.assertEqual(first.result(5)["state"], "PASS")
        self.assertEqual(self.executions, 1)

    def test_busy_accepted_delivery_has_no_claim_or_ack(self):
        from servercore_terminal_parallel_scope import execution_lock
        from servercore_service_deploy_socket import read_result
        writer = self.root/"writer"
        runtime, _ = self.paused_publisher(writer, self.report)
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

    def test_full_writer_to_signed_metadata_and_private_zip(self):
        from servercore_host_output_export import export_output
        from servercore_host_output_private_artifact_publish import independently_expected
        import zipfile
        digests = {"stdout": "5d588bdd36d68d8d0f329c0da56b3ad3ba974cb8e4872a35089a7f7aaae507e5",
                   "stderr": "d37a78ee76c16a4cf4c40b3d3dd5d57e33dd09cc44616bafac2e9fef1325749f"}
        original = {name: "".join(f"CU40 {name} {i:06d} 日本語 漢字 🙂 あいうえお\n" for i in range(65536))
                    + f"CU40 {name} END\n" for name in digests}
        reports = []
        def execute(req, root):
            result = self.execute(req, root)
            result["output_capture"] = {}
            for name, value in original.items():
                raw = value.encode("utf-8")
                self.assertEqual(len(raw), 3735568)
                self.assertEqual(len(value), 2228240)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), digests[name])
                result[name] = value
                result[name+"_sha256"] = digests[name]
                result["output_capture"][name] = {"source_bytes": len(raw), "source_sha256": digests[name],
                                                   "source_truncated": False}
            return result
        def report(record):
            reports.append(record)
            self.assertLess(len(json.dumps(record).encode()), 1048576)
            self.assertEqual(record["stdout"], "")
            self.assertEqual(record["stderr"], "")
            return self.report(record)
        result = self.deliver(execute=execute, report=report)
        self.assertEqual(self.deliver(execute=execute, report=report), result)
        self.assertEqual(self.executions, 1)
        self.assertEqual(reports[0], reports[1])
        rid = self.request["id"]
        writer = self.root / "writer"
        expected = independently_expected(rid, writer_dir=writer)
        archive = self.root / "private.zip"
        export_output(rid, archive, result_dir=writer, zipped=True)
        with zipfile.ZipFile(archive) as z:
            self.assertEqual(json.loads(z.read("manifest.json"))["request_id"], rid)
            for name in digests:
                self.assertEqual(z.read(name + ".txt"), original[name].encode())
                self.assertEqual(expected[name]["sha256"], digests[name])
        receipt = sink.comment_body(sink.read_record(rid, self.root / "sink"))
        view = json.loads(receipt.split("```json\n", 1)[1].split("\n```", 1)[0])
        for name in digests:
            self.assertEqual(view[name+"_bytes"], 3735568)
            self.assertEqual(view[name+"_chars"], 2228240)
            self.assertEqual(view[name+"_sha256"], digests[name])
            self.assertFalse(view[name+"_truncated"])
            self.assertTrue(view[name+"_preview_truncated"])
            self.assertEqual(view[name], "")
        tampered = copy.deepcopy(reports[0])
        tampered["target_stream_metadata"]["stdout"]["source_sha256"] = "f" * 64
        with self.assertRaises(sink.SinkError):
            sink.accept_record(tampered, result_dir=self.root / "sink")
        tampered = copy.deepcopy(reports[0])
        tampered["target_stream_metadata"]["stdout"]["source_truncated"] = True
        with self.assertRaises(sink.SinkError):
            sink.accept_record(tampered, result_dir=self.root / "sink")
        tampered = copy.deepcopy(reports[0])
        tampered["stdout"] = "unexpected preview"
        with self.assertRaises(sink.SinkError):
            sink.accept_record(tampered, result_dir=self.root / "sink")

    def test_empty_result_cannot_downgrade_receipt_format(self):
        result = self.execute(self.request, self.root)
        for name in ("stdout", "stderr"):
            result[name] = ""
            result[name+"_sha256"] = hashlib.sha256(b"").hexdigest()
        legacy = target.sink_record(result, self.request)
        result["output_capture"] = {
            name: {"source_bytes": 0, "source_sha256": result[name+"_sha256"],
                   "source_truncated": False} for name in ("stdout", "stderr")}
        modern = target.sink_record(result, self.request)
        for first, second, folder in ((legacy, modern, "legacy"), (modern, legacy, "modern")):
            sink.accept_record(first, result_dir=self.root/folder)
            with self.assertRaisesRegex(sink.SinkError, "TARGET_RESULT_REPLAY_CONFLICT"):
                sink.accept_record(second, result_dir=self.root/folder)

    def test_partial_writer_kept_but_not_exported_as_complete(self):
        from servercore_host_output_export import export_output
        def execute(req, root):
            result = self.execute(req, root)
            result["output_capture"] = {
                name: {"source_bytes": len(result[name].encode()), "source_sha256": result[name+"_sha256"],
                       "source_truncated": name == "stdout"} for name in ("stdout", "stderr")}
            result.update(state="FAIL", exit_code=124)
            return result
        result = self.deliver(execute=execute)
        rid = self.request["id"]
        record = sink.read_record(rid, self.root / "sink")
        self.assertTrue(record["stdout_truncated"])
        self.assertFalse(record["stderr_truncated"])
        self.assertEqual(result["stdout"], "private output")
        with self.assertRaisesRegex(ValueError, "RESULT_SOURCE_INCOMPLETE"):
            export_output(rid, self.root/"partial.zip", result_dir=self.root/"writer", zipped=True)
        self.assertFalse((self.root/"partial.zip").exists())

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
