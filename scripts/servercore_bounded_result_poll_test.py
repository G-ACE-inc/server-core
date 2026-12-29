#!/usr/bin/env python3
"""Regression: terminal streams must not be silently clipped by the CHAT path."""
import contextlib
import io
import json
import tempfile
from pathlib import Path
import unittest
from scripts import servercore_bounded_result_poll as poll


class TerminalOutputTests(unittest.TestCase):
    def test_legacy_complete_preview_fills_missing_hash_without_text_leak(self):
        import hashlib
        rid = "req_" + "e" * 24
        text = "日本語Ω🙂\\n"
        record = {"request_id": rid, "command_id": "host.command",
                  "state": "PASS", "exit_code": 0, "expected_sha": "a" * 40,
                  "stdout": text, "stderr": "",
                  "stdout_truncated": False, "stderr_truncated": False}
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, "observation.json")
            poll.write_observation(str(path), rid, record, {"html_url": "https://github.com/G-ACE-inc/server-core/issues/10"}, "OK")
            output = path.read_text()
            receipt = json.loads(output)
            self.assertEqual(receipt["streams"]["stdout"]["sha256"], hashlib.sha256(text.encode()).hexdigest())
            self.assertEqual(receipt["streams"]["stdout"]["chars"], len(text))
            self.assertEqual(receipt["streams"]["stdout"]["bytes"], len(text.encode("utf-8")))
            self.assertEqual(receipt["streams"]["stderr"]["chars"], 0)
            self.assertFalse(receipt["source_truncated"])
            poll.write_observation(str(path), rid, {**record, "stdout_truncated": True},
                                   {"html_url": "https://github.com/G-ACE-inc/server-core/issues/10"}, "OK")
            self.assertTrue(json.loads(path.read_text())["source_truncated"])
            self.assertNotIn(text, output)
        # A metadata-only publisher must NEVER hash its empty preview.
        pointer = {**record, "stdout": "", "stdout_bytes": 1000,
                   "stdout_preview_truncated": True}
        self.assertIsNone(poll.stream_receipt_metadata(pointer, "stdout")["sha256"])
        # Full-ledger source hashes are preserved even if the preview is hidden.
        pointer["stdout_sha256"] = "b" * 64
        pointer["stdout_chars"] = 777
        self.assertEqual(poll.stream_receipt_metadata(pointer, "stdout")["sha256"], "b" * 64)
        self.assertEqual(poll.stream_receipt_metadata(pointer, "stdout")["bytes"], 1000)
        self.assertFalse(poll.stream_receipt_metadata(pointer, "stdout")["complete"])

    def test_failed_host_result_is_not_mislabeled_as_partial(self):
        record = {"request_id": "req_" + "d" * 24,
                  "state": "FAIL", "exit_code": 23,
                  "expected_sha": "a" * 40, "host_sha": "a" * 40,
                  "stdout": "", "stderr": "",
                  "stdout_bytes": 999999, "stderr_bytes": 200,
                  "stdout_preview_truncated": True}
        self.assertEqual(poll.continuation_observation(record, "OK"),
                         ("HOST_OPERATION_FAILED", "INSPECT_FAILURE_EVIDENCE_AND_REPLAN"))
        record["host_sha"] = "b" * 40
        self.assertEqual(poll.continuation_observation(record, "OK"),
                         ("HOST_SOURCE_SHA_MISMATCH",
                          "READBACK_HOST_SHA_AND_REPLAN_AUTHORIZED_ACTION"))
        record["state"] = "RETRYABLE"
        record["exit_code"] = -1
        self.assertEqual(poll.continuation_observation(record, "OK"),
                         ("HOST_OPERATION_RETRYABLE", "TRACE_EXISTING_HOST_DELIVERY_AND_RESULT_SINK"))

    def test_verified_source_context_hint_selects_pr_replan_not_generic_failure(self):
        rid = "req_" + "a" * 24
        record = {"request_id": rid, "command_id": "host.command",
                  "state": "FAIL", "exit_code": 74,
                  "expected_sha": "a" * 40, "host_sha": "a" * 40,
                  "diagnostic_hint": "CHAT_SOURCE_SHA_MISMATCH",
                  "stdout": "", "stderr": "", "stderr_bytes": 27}
        self.assertEqual(poll.continuation_observation(record, "OK"),
                         ("HOST_SOURCE_CONTEXT_STALE", "REFRESH_TARGET_PR_HEAD_AND_REPLAN"))
        with tempfile.TemporaryDirectory() as d:
            target = Path(d, "obs.json")
            poll.write_observation(target, rid, record, {"html_url": "https://github.com/x/y/issues/10"}, "OK")
            saved = json.loads(target.read_text())
            self.assertEqual(saved["diagnostic_hint"], "CHAT_SOURCE_SHA_MISMATCH")
            self.assertEqual(saved["observation"], "HOST_SOURCE_CONTEXT_STALE")
            self.assertNotIn("private", target.read_text())
        # Unverified or malformed hints must never be promoted to causal evidence.
        record["diagnostic_hint"] = None
        self.assertEqual(poll.continuation_observation(record, "OK")[0], "HOST_OPERATION_FAILED")
        record["diagnostic_hint"] = "CHAT_SOURCE_SHA_MISMATCH"
        self.assertEqual(poll.continuation_observation(record, "CORRELATION_FAILED")[0],
                         "CORRELATION_FAILED")

    def test_clipped_preview_requires_lossless_chunk_readback(self):
        import contextlib
        import io
        partial = dict(request_id="req_" + "b" * 24, command_id="host.command",
                       state="PASS", exit_code=0, stdout="start",
                       stdout_preview_truncated=True, stdout_chars=9000,
                       stdout_sha256="a" * 64, stderr="")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            poll.emit(partial, {"html_url": "https://github.com/G-ACE-inc/server-core/issues/10"}, "OK")
        out = buf.getvalue()
        self.assertIn("CHAT_HOST_OBSERVATION=HOST_OUTPUT_PARTIAL", out)
        self.assertIn("CHAT_NEXT_ACTION=READ_STORED_HOST_OUTPUT_CHUNKS_AND_CONTINUE", out)
        self.assertIn("CHAT_HOST_STDOUT_COMPLETE=FALSE", out)
        self.assertIn("CHAT_HOST_STDOUT_CHARS=9000", out)
        self.assertIn("CHAT_HOST_STDOUT_SHA256=" + "a" * 64, out)

    def test_persisted_observation_is_recoverable_without_output_leak(self):
        record = dict(request_id="req_" + "c" * 24, command_id="host.command",
                      state="FAIL", exit_code=1, expected_sha="a" * 40,
                      stdout="PRIVATE_OUTPUT", stderr="PRIVATE_ERROR",
                      stdout_chars=14, stdout_sha256="b" * 64,
                      stdout_preview_truncated=True)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "handoff.json"
            poll.write_observation(str(path), record["request_id"], record,
                                   {"html_url": "https://github.com/G-ACE-inc/server-core/issues/10"}, "OK")
            raw = path.read_text(encoding="utf-8")
            receipt = json.loads(raw)
            self.assertEqual(receipt["next_action"], "INSPECT_FAILURE_EVIDENCE_AND_REPLAN")
            self.assertEqual(receipt["observation"], "HOST_OPERATION_FAILED")
            self.assertFalse(receipt["streams"]["stdout"]["complete"])
            self.assertNotIn("PRIVATE_OUTPUT", raw)
            self.assertNotIn("PRIVATE_ERROR", raw)
            poll.write_observation(str(path), record["request_id"])
            self.assertFalse(json.loads(path.read_text())["result_verified"])
            self.assertEqual(json.loads(path.read_text())["observation"], "HOST_RESULT_NOT_RETURNED")
            self.assertEqual(json.loads(path.read_text())["next_action"],
                             "POLL_SAME_REQUEST_ID_NO_REEXECUTION")

    def test_ledger_pointer_requires_payload_recovery(self):
        record = dict(request_id="req_" + "d" * 24, command_id="host.command",
                      state="PASS", exit_code=0, expected_sha="a" * 40,
                      stdout_bytes=10000, stderr_bytes=0,
                      stdout_sha256="b" * 64)
        observation, next_action = poll.continuation_observation(record, "OK")
        self.assertEqual(observation, "HOST_LEDGER_RECOVERY_REQUIRED")
        self.assertEqual(next_action, "READ_STORED_HOST_OUTPUT_CHUNKS_AND_CONTINUE")
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "receipt.json"
            poll.write_observation(str(dest), record["request_id"], record,
                                   {"html_url": "https://github.com/G-ACE-inc/server-core/issues/10"}, "OK")
            receipt = json.loads(dest.read_text())
            self.assertFalse(receipt["streams"]["stdout"]["complete"])
            self.assertFalse(receipt["streams"]["stderr"]["complete"])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            poll.emit(record, {"html_url": "https://github.com/G-ACE-inc/server-core/issues/10"}, "OK")
        self.assertIn("CHAT_HOST_STDOUT_COMPLETE=FALSE", buf.getvalue())
        self.assertIn("CHAT_HOST_OUTPUT_TRANSPORT=HOST_LEDGER_ONLY", buf.getvalue())

    def test_host_observation_retains_long_streams(self):
        stdout = "START-" + "a" * 18000 + "-END"
        stderr = "ERR-" + "b" * 5000 + "-END"
        result = dict(request_id="req_" + "a" * 24, command_id="host.command",
                      state="FAIL", exit_code=1, stdout=stdout, stderr=stderr)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            poll.emit(result, {"html_url": "https://github.com/G-ACE-inc/server-core/issues/10"}, "OK")
        output = buf.getvalue()
        self.assertIn(stdout, output)
        self.assertIn(stderr, output)
        self.assertIn("CHAT_NEXT_ACTION=INSPECT_FAILURE_EVIDENCE_AND_REPLAN", output)


class GserverFreeTerminalCorrelationTests(unittest.TestCase):
    def record(self):
        actual = "c" * 40
        command_sha = "d" * 64
        return {
            "request_id": "req_" + "a" * 24,
            "command_id": "host.command",
            "expected_sha": "b" * 40,
            "host_sha": actual,
            "state": "PASS",
            "exit_code": 0,
            "target_evidence": {
                "host_target": "gserver",
                "repository": "seigo-gace/G-ACEserver",
                "repo_sha": actual,
                "dispatcher_sha": "b" * 40,
                "command_sha256": command_sha,
                "stdout_sha256": "e" * 64,
                "stderr_sha256": "f" * 64,
            },
        }

    def test_stale_request_repo_sha_does_not_reject_actual_gserver_result(self):
        code, verdict = poll.evaluate(
            self.record(), "req_" + "a" * 24, "host.command", "b" * 40,
            host_target="gserver", repo_sha="0" * 40,
            command_sha256="d" * 64,
        )
        self.assertEqual((code, verdict), (0, "OK"))

    def test_actual_result_sha_or_command_tampering_still_fails(self):
        for field, value in (("host_sha", "9" * 40),
                             ("repo_sha", "9" * 40),
                             ("command_sha256", "9" * 64)):
            record = self.record()
            if field == "host_sha":
                record[field] = value
            else:
                record["target_evidence"][field] = value
            with self.subTest(field=field):
                self.assertEqual(
                    poll.evaluate(
                        record, "req_" + "a" * 24, "host.command", "b" * 40,
                        host_target="gserver", repo_sha="0" * 40,
                        command_sha256="d" * 64,
                    )[1],
                    "TARGET_EVIDENCE_MISMATCH",
                )

    def test_gserver_command_failure_does_not_invent_source_drift(self):
        record = self.record()
        record.update(state="FAIL", exit_code=23, stdout="", stderr="actual command error")
        _, verdict = poll.evaluate(
            record, record["request_id"], "host.command", "b" * 40,
            host_target="gserver", repo_sha="0" * 40, command_sha256="d" * 64)
        self.assertEqual(verdict, "OK")
        expected = ("HOST_OPERATION_FAILED", "INSPECT_FAILURE_EVIDENCE_AND_REPLAN")
        self.assertEqual(poll.continuation_observation(record, verdict), expected)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            poll.emit(record, {"html_url": "https://github.com/G-ACE-inc/server-core/issues/351"}, verdict)
        self.assertIn("CHAT_NEXT_ACTION=" + expected[1], output.getvalue())
        self.assertNotIn("HOST_SOURCE_SHA_MISMATCH", output.getvalue())
        with tempfile.TemporaryDirectory() as tmp:
            receipt = Path(tmp) / "observation.json"
            poll.write_observation(receipt, record["request_id"], record, verdict=verdict)
            saved = json.loads(receipt.read_text())
            self.assertEqual((saved["observation"], saved["next_action"]), expected)
            self.assertTrue(saved["result_verified"])

    def test_gserver_explicit_failure_hint_is_preserved(self):
        record = self.record()
        record.update(state="FAIL", exit_code=74, diagnostic_hint="CHAT_SOURCE_SHA_MISMATCH")
        self.assertEqual(poll.continuation_observation(record, "OK")[0], "HOST_SOURCE_CONTEXT_STALE")
        self.assertEqual(poll.continuation_observation(record, "CORRELATION_FAILED")[0], "CORRELATION_FAILED")


class PendingRequestTests(unittest.TestCase):
    """Exercise the real CLI loop without network calls or wall-clock sleeps."""

    def run_pending(self, fetch_result, timeout=240, interval=6, fallback=None, grace=0):
        now = [0.0]
        calls, sleeps = [], []

        def fetch(path):
            calls.append((now[0], path))
            return fetch_result(len(calls))

        def sleep(seconds):
            self.assertGreater(seconds, 0)
            sleeps.append(seconds)
            now[0] += seconds

        output = io.StringIO()
        args = [
                "--repository", "G-ACE-inc/server-core", "--issue", "10",
                "--request-id", "req_" + "a" * 24,
                "--command-id", "host.command", "--expected-sha", "b" * 40,
                "--interval", str(interval),
            ]
        if timeout is not None:
            args.extend(["--timeout", str(timeout)])
        if fallback:
            args.extend(["--fallback-issue", str(fallback)])
        args.extend(["--late-grace", str(grace)])
        with contextlib.redirect_stdout(output):
            code = poll.main(args, fetch=fetch, sleep=sleep, clock=lambda: now[0],
                             target_loader=lambda: {"repository": "G-ACE-inc/server-core",
                                                    "issue_number": 10,
                                                    "successor_issue_numbers": [fallback] if fallback else [],
                                                    "publisher_user_ids": [123]})
        return code, output.getvalue(), calls, sleeps

    def result(self, *, issue=10, **overrides):
        record = dict(request_id="req_" + "a" * 24, command_id="host.command",
                      expected_sha="b" * 40, state="PASS", exit_code=0,
                      stdout="result", stderr="")
        record.update(overrides)
        return [{"body": "<!-- GACE_BOUNDED_HOST_RESULT request_id=req_" +
                 "a" * 24 + " -->\n```json\n" + json.dumps(record) + "\n```",
                 "id": 1, "user": {"id": 123},
                 "html_url": f"https://github.com/G-ACE-inc/server-core/issues/{issue}#issuecomment-1"}]

    def test_pending_wait_caps_latency_and_keeps_deadline(self):
        code, output, calls, sleeps = self.run_pending(lambda _: [])
        self.assertEqual(code, 2)
        self.assertEqual(len(calls), 22)
        self.assertEqual([t for t, _ in calls[:4]], [0, 6, 18, 30])
        self.assertEqual(calls[-1][0], 240)
        self.assertEqual(sum(sleeps), 240)
        self.assertLessEqual(max(sleeps), 12)
        self.assertEqual(len({p for _, p in calls}), 1)
        self.assertIn("RESULT_LOOKUPS=22", output)
        self.assertIn("RESULT=NOT_RETURNED", output)
        self.assertIn("NEXT_ACTION=POLL_SAME_REQUEST_ID_NO_REEXECUTION", output)

    def test_default_window_catches_eight_minute_result_without_resending(self):
        code, output, calls, sleeps = self.run_pending(
            lambda n: self.result() if n >= 44 else [], timeout=None)
        self.assertEqual(code, 0)
        self.assertGreater(calls[-1][0], 480)
        self.assertLess(calls[-1][0], 600)
        self.assertEqual(sum(sleeps), calls[-1][0])
        self.assertIn("RESULT=RETURNED", output)

    def test_immediate_result_never_sleeps(self):
        code, output, calls, sleeps = self.run_pending(lambda _: self.result())
        self.assertEqual((code, len(calls), sleeps), (0, 1, []))
        self.assertIn("RESULT=RETURNED", output)

    def test_delayed_result_and_host_failure_preserve_verdict(self):
        for record, expected in [({}, 0), ({"state": "FAIL", "exit_code": 17}, 1),
                                 ({"expected_sha": "c" * 40}, 3)]:
            with self.subTest(record=record):
                code, output, calls, sleeps = self.run_pending(
                    lambda n: self.result(**record) if n == 3 else [])
                self.assertEqual(code, expected)
                self.assertEqual(len(calls), 3)
                self.assertEqual(sleeps, [6, 12])
                self.assertIn("RESULT_LOOKUPS=3", output)

    def test_transient_api_timeout_recovers_without_reexecution(self):
        def transient(n):
            if n == 1:
                raise poll.subprocess.TimeoutExpired("gh", 20)
            return self.result()
        code, output, calls, sleeps = self.run_pending(transient)
        self.assertEqual(code, 0)
        self.assertEqual(sleeps, [6])
        self.assertIn("FAILED_LOOKUPS=1", output)

    def test_api_outage_and_short_timeout_remain_distinct_from_host_failure(self):
        def unavailable(_):
            raise RuntimeError("GH_API_FAILED")
        code, output, calls, sleeps = self.run_pending(unavailable, timeout=2)
        self.assertEqual(code, 2)
        self.assertEqual(sleeps, [2])
        self.assertIn("FAILURE_CLASS=ISSUE_API_UNAVAILABLE", output)
        self.assertIn("FAILED_LOOKUPS=2", output)

    def test_rollover_fallback_checks_at_deadline_without_early_extra_reads(self):
        code, output, calls, sleeps = self.run_pending(
            lambda n: self.result(issue=380) if n == 5 else [], timeout=30, fallback=380)
        self.assertEqual(code, 0)
        self.assertEqual([t for t, _ in calls], [0, 6, 18, 30, 30])
        self.assertIn("/issues/380/comments?", calls[-1][1])
        self.assertIn("RESULT=RETURNED", output)

    def test_late_result_is_read_after_normal_deadline(self):
        code, output, calls, sleeps = self.run_pending(
            lambda n: self.result() if n == 3 else [], timeout=6, grace=30)
        self.assertEqual(code, 0)
        self.assertEqual([t for t, _ in calls], [0, 6, 12])
        self.assertIn("LATE_GRACE=ENTERED", output)

    def test_grace_once_and_no_extension_for_final_api_failure(self):
        code, output, calls, sleeps = self.run_pending(lambda _: [], timeout=6, grace=12)
        self.assertEqual(code, 2)
        self.assertEqual(calls[-1][0], 18)
        self.assertEqual(output.count("LATE_GRACE=ENTERED"), 1)
        def offline(n):
            if n > 1: raise RuntimeError("API_OFFLINE")
            return []
        code, output, calls, sleeps = self.run_pending(offline, timeout=6, grace=30)
        self.assertEqual(code, 2)
        self.assertEqual(calls[-1][0], 6)
        self.assertNotIn("LATE_GRACE=ENTERED", output)

    def test_invalid_interval_cannot_create_busy_loop(self):
        for interval in (0, -1, 61):
            with self.subTest(interval=interval), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    self.run_pending(lambda _: self.fail("must not fetch"), interval=interval)
                self.assertEqual(error.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
