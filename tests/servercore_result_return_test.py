import base64
import hashlib
import hmac
import http.client
import importlib.util
import json
import secrets
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import servercore_bounded_host_receiver as receiver  # noqa: E402

spec = importlib.util.spec_from_file_location("servercore_result_sink", ROOT / "scripts" / "servercore_result_sink.py")
sink = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sink)

SHA = "a" * 40
RID = "req_" + "0123456789abcdef01234567"
FIXTURE_PUBLISHER_ID = 123  # synthetic; never register as real owner


def authenticated_fixture_target(target):
    return {**target, "publisher_user_ids": [FIXTURE_PUBLISHER_ID]}


def fixture_receipt(issue, cid, body):
    return {"id": cid, "html_url": f"https://github.com/{sink.RESULT_REPOSITORY}/issues/{issue}#issuecomment-{cid}",
            "body": body, "user": {"id": FIXTURE_PUBLISHER_ID}}


def fixture_post_receipt(args, stdin, cid):
    issue = int(args[3].split("/issues/")[1].split("/")[0])
    return fixture_receipt(issue, cid, json.loads(stdin)["body"])


def rec(**kw):
    base = {"schema": sink.RECORD_SCHEMA, "request_id": RID, "command_id": "project.git_head", "state": "PASS",
            "exit_code": 0, "host_sha": SHA, "expected_sha": SHA, "stdout": "{}", "stderr": "", "duration_ms": 5}
    base.update(kw)
    return base


class RedactionTests(unittest.TestCase):
    def test_secrets_redacted_and_bounded(self):
        raw = ("token=abc123 Authorization: Bearer abcdefghijkl ghp_" + "A" * 30 + " github_pat_" + "B" * 30 +
               " HMAC_KEY=zzzz -----BEGIN PRIVATE KEY-----\nMIIE\n-----END PRIVATE KEY----- " + "C" * 60 + " " + SHA)
        text, cut = sink.bound(raw)
        for leaked in ("abc123", "abcdefghijkl", "ghp_" + "A" * 30, "B" * 30, "zzzz", "MIIE", "C" * 60):
            self.assertNotIn(leaked, text)
        self.assertIn(SHA, text)
        self.assertFalse(cut)
        text, cut = sink.bound("line 1\n" * 1000)
        self.assertEqual((len(text), cut), (sink.STREAM_LIMIT, True))

    def test_json_escaped_keyed_values_are_redacted_without_eating_next_line(self):
        text, _ = sink.bound(json.dumps({"content": 'password = "hunter2"\nAPI_KEY: abcdef\nname: ok', "password": "p4ss"}))
        for leaked in ("hunter2", "abcdef", "p4ss"):
            self.assertNotIn(leaked, text)
        self.assertIn("name: ok", text)

    def test_digest_and_control_characters(self):
        digest = "d" * 64
        text, _ = sink.bound("\x1b[31m" + digest + "\x00")
        self.assertEqual(text, digest)


class SinkTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name) / "r"
        authority = patch.object(sink, "load_target", return_value=authenticated_fixture_target(sink.load_target()))
        authority.start()
        self.addCleanup(authority.stop)

    def test_pending_capacity_snapshot_deduplicates_markers_without_mutation(self):
        writer = Path(self.tmp.name) / "writer"
        writer.mkdir()
        ids = ["req_" + str(i)*24 for i in range(1, 6)]
        sink.accept_record(rec(request_id=ids[0]), result_dir=self.dir)
        sink.accept_record(rec(request_id=ids[1]), result_dir=self.dir)
        settled = sink.read_record(ids[1], self.dir)
        settled["published"] = {"id": 17}
        sink._write(sink.record_path(ids[1], self.dir), settled)
        sink.accept_record(rec(request_id=ids[2], state="RETRYABLE"), result_dir=self.dir)
        for rid in (ids[0], ids[1], ids[3]):
            (writer / (rid + ".publish-pending")).write_text("", encoding="utf-8")
        originals = {str(p): p.read_bytes() for root in (self.dir, writer)
                     for p in root.iterdir()}
        result = sink.pending_capacity_snapshot(self.dir, writer)
        self.assertEqual(result, {"status": "OBSERVED", "sink_records_scanned": 3,
                         "unpublished_terminal": 1, "retryable_records": 1,
                         "writer_pending_markers": 3, "writer_markers_already_settled": 1,
                         "known_unsettled_receipt_ids": 2, "invalid_or_unavailable": 0,
                         "dispatch_reservation": False})
        self.assertEqual(originals, {str(p): p.read_bytes() for root in (self.dir, writer)
                                     for p in root.iterdir()})

    def test_pending_capacity_snapshot_reports_unknown_instead_of_false_zero(self):
        writer = Path(self.tmp.name) / "writer"
        writer.mkdir()
        self.dir.mkdir()
        malformed = self.dir / (RID + ".json")
        malformed.write_text("{", encoding="utf-8")
        result = sink.pending_capacity_snapshot(self.dir, writer)
        self.assertEqual((result["status"], result["invalid_or_unavailable"]), ("UNKNOWN", 1))
        self.assertFalse(result["dispatch_reservation"])
        self.assertEqual(malformed.read_text(encoding="utf-8"), "{")
        missing = sink.pending_capacity_snapshot(self.dir, writer / "missing")
        self.assertEqual((missing["status"], missing["invalid_or_unavailable"]), ("UNKNOWN", 2))

    def test_saturated_issue_error_is_named(self):
        response = SimpleNamespace(returncode=1, stdout="", stderr="Commenting is disabled on issues with more than 2500 comments")
        with patch.object(sink, "gh_binary", return_value="/usr/bin/gh"), patch.object(sink.subprocess, "run", return_value=response):
            with self.assertRaisesRegex(sink.SinkError, "RESULT_TARGET_CAPACITY_EXHAUSTED"):
                sink._gh(["api", "repos/G-ACE-inc/server-core/issues/351"])

    def test_validation_fail_closed(self):
        for bad in (rec(request_id="req_x"), rec(state="MAYBE"), rec(exit_code=1000), rec(host_sha="zz"),
                    rec(command_id="Bad Cmd"), {**rec(), "extra": 1}, rec(schema="x")):
            with self.assertRaises(sink.SinkError):
                sink.accept_record(bad, result_dir=self.dir)

    def test_gserver_public_metadata_matches_original_without_exposing_output(self):
        raw = "password=秘密\n確認済み"
        evidence = {"host_target": "gserver", "repository": "seigo-gace/G-ACEserver",
                    "repo_sha": SHA, "dispatcher_sha": SHA,
                    "command_sha256": "b" * 64,
                    "stdout_sha256": hashlib.sha256(raw.encode()).hexdigest(),
                    "stderr_sha256": hashlib.sha256(b"").hexdigest()}
        result = rec(command_id="host.command", stdout=raw, target_evidence=evidence)
        sink.accept_record(result, result_dir=self.dir)
        stored = sink.read_record(RID, self.dir)
        self.assertNotIn(raw, json.dumps(stored, ensure_ascii=False))
        body = sink.comment_body(stored)
        self.assertNotIn(raw, body)
        view = json.loads(body.split("```json\n", 1)[1].split("\n```", 1)[0])
        self.assertEqual(view["stdout_bytes"], len(raw.encode()))
        self.assertEqual(view["stdout_chars"], len(raw))
        self.assertEqual(view["stdout_sha256"], evidence["stdout_sha256"])
        self.assertEqual(view["stdout_origin"], "GSERVER_VALIDATED_TARGET_RAW")
        self.assertEqual(view["stdout"], "")

    def test_target_result_duplicate_ack_requires_exact_identity_and_raw_digests(self):
        raw = "password=first"
        evidence = {"host_target": "gserver", "repository": "seigo-gace/G-ACEserver",
                    "repo_sha": SHA, "dispatcher_sha": SHA,
                    "command_sha256": "b" * 64,
                    "stdout_sha256": hashlib.sha256(raw.encode()).hexdigest(),
                    "stderr_sha256": hashlib.sha256(b"").hexdigest()}
        result = rec(command_id="host.command", stdout=raw, target_evidence=evidence)
        sink.accept_record(result, result_dir=self.dir)
        before = sink.read_record(RID, self.dir)
        self.assertEqual(sink.accept_record(result, result_dir=self.dir)["state"], "DUPLICATE")
        changed_raw = "password=second"
        variants = [
            {**result, "stdout": changed_raw, "target_evidence": {
                **evidence, "stdout_sha256": hashlib.sha256(changed_raw.encode()).hexdigest()}},
            {**result, "target_evidence": {**evidence, "command_sha256": "c" * 64}},
            {**result, "state": "FAIL", "exit_code": 1},
            rec(command_id="host.command", stdout=raw),
        ]
        for changed in variants:
            with self.subTest(keys=list(changed)), self.assertRaisesRegex(
                    sink.SinkError, "TARGET_RESULT_REPLAY_CONFLICT"):
                sink.accept_record(changed, result_dir=self.dir)
            self.assertEqual(sink.read_record(RID, self.dir), before)

    def test_target_result_cannot_ack_against_an_unbound_terminal_receipt(self):
        sink.accept_record(rec(command_id="host.command"), result_dir=self.dir)
        before = sink.read_record(RID, self.dir)
        evidence = {"host_target": "gserver", "repository": "seigo-gace/G-ACEserver",
                    "repo_sha": SHA, "dispatcher_sha": SHA,
                    "command_sha256": "b" * 64,
                    "stdout_sha256": hashlib.sha256(b"{}").hexdigest(),
                    "stderr_sha256": hashlib.sha256(b"").hexdigest()}
        with self.assertRaisesRegex(sink.SinkError, "TARGET_RESULT_REPLAY_CONFLICT"):
            sink.accept_record(rec(command_id="host.command", target_evidence=evidence),
                               result_dir=self.dir)
        self.assertEqual(sink.read_record(RID, self.dir), before)

    def test_first_terminal_wins_and_retryable_is_replaced(self):
        self.assertEqual(sink.accept_record(rec(state="RETRYABLE", exit_code=1), result_dir=self.dir)["state"], "RECORDED")
        self.assertEqual(sink.accept_record(rec(), result_dir=self.dir)["recorded_state"], "PASS")
        dup = sink.accept_record(rec(state="FAIL", exit_code=1, stderr="late"), result_dir=self.dir)
        self.assertEqual(dup["state"], "DUPLICATE")
        saved = sink.read_record(RID, self.dir)
        self.assertEqual((saved["state"], saved["stderr"], saved["attempts"]), ("PASS", "", 2))
        self.assertEqual(oct(sink.record_path(RID, self.dir).stat().st_mode & 0o777), "0o600")

    def test_publish_once_with_existing_marker_reuse(self):
        sink.accept_record(rec(stdout="token=secretvalue"), result_dir=self.dir)
        calls = []

        def runner(args, stdin=None, timeout=40):
            calls.append((args, stdin))
            if args == ["api", "user"]:
                return json.dumps({"id": FIXTURE_PUBLISHER_ID})
            if args[:2] == ["api", "-X"]:
                return json.dumps(fixture_post_receipt(args, stdin, 77))
            if "/comments?" in args[-1]:
                return "[[]]"
            return json.dumps({"comments": 0, "state": "open", "locked": False})

        found = sink.publish_record(RID, result_dir=self.dir, runner=runner)
        self.assertEqual(found["comment_id"], 77)
        body = json.loads(calls[-1][1])["body"]
        self.assertIn(f"<!-- GACE_BOUNDED_HOST_RESULT request_id={RID} -->", body)
        for marker in ("SERVERCORE_BOUNDED_HOST_STATE=PASS", "SERVERCORE_BOUNDED_HOST_EXIT_CODE=0",
                       f"SERVERCORE_BOUNDED_HOST_SHA={SHA}", f"SERVERCORE_BOUNDED_HOST_REQUEST_ID={RID}"):
            self.assertIn(marker, body)
        self.assertNotIn("secretvalue", body)
        self.assertIsNone(sink.publish_record(RID, result_dir=self.dir, runner=runner))  # already published
        self.assertEqual(len([c for c in calls if c[0][:3] == ["api", "-X", "POST"]]), 1)
        self.assertEqual(sink.pending_ids(self.dir), [])

    def test_host_writer_ledger_metadata_overrides_locator_without_leaking_payload(self):
        # Real large-output Host writer persists both streams; Receiver and
        # Result Sink carry a short locator. The public Issue must refer to
        # the original Writer stream SHA/Unicode chars, not locator bytes.
        stdout = "日本語Ω🙂\\n" * 16000
        stderr = "警告⚠\\n" * 12000
        ledger = self.dir / "writer"
        ledger.mkdir(parents=True)
        evidence = {"request_id": RID, "repository": sink.RESULT_REPOSITORY,
                    "state": "HOST_COMMAND_PASS",
                    "source_sha": SHA, "exit_code": 0,
                    "stdout": stdout, "stderr": stderr}
        (ledger / (RID + ".json")).write_text(
            json.dumps(evidence, ensure_ascii=False), encoding="utf-8")
        sink.accept_record(rec(command_id="host.command",
                               stdout="GACE_HOST_OUTPUT_STORED request_id=" + RID,
                               stderr=""), result_dir=self.dir)
        actual = sink.read_record(RID, self.dir)
        body = sink.comment_body(actual, writer_dir=ledger)
        info = json.loads(body.split("```json\n", 1)[1].split("\n```", 1)[0])
        for name, source in (("stdout", stdout), ("stderr", stderr)):
            self.assertEqual(info[name + "_chars"], len(source))
            self.assertEqual(info[name + "_bytes"], len(source.encode("utf-8")))
            self.assertEqual(info[name + "_sha256"],
                             hashlib.sha256(source.encode("utf-8")).hexdigest())
            self.assertEqual(info[name + "_origin"], "HOST_WRITER_LEDGER_RAW")
            self.assertEqual(info[name], "")
            self.assertTrue(info[name + "_preview_truncated"])
            self.assertNotIn(source[:15], body)
        evidence["source_sha"] = "f" * 40
        (ledger / (RID + ".json")).write_text(
            json.dumps(evidence, ensure_ascii=False), encoding="utf-8")
        with self.assertRaisesRegex(sink.SinkError, "WRITER_LEDGER_CORRELATION_MISMATCH"):
            sink.comment_body(actual, writer_dir=ledger)
        (ledger / (RID + ".json")).unlink()
        # Missing Writer ledger after a large-output locator is a recoverable
        # publication error, not evidence for the locator's own digest.
        with self.assertRaisesRegex(sink.SinkError, "WRITER_LEDGER_REQUIRED_FOR_STORED_OUTPUT"):
            sink.comment_body(actual, writer_dir=ledger)
        # Genuine admission denial (no stored-output locator) still falls back.
        direct = {**actual, "stdout": "", "stderr": ""}
        fallback = sink.comment_body(direct, writer_dir=ledger)
        self.assertNotIn("HOST_WRITER_LEDGER_RAW", fallback)

    def test_cross_repository_target_sha_is_not_dispatcher_sha_and_publishes(self):
        # Actual failure mode of AI Core: Host Writer source_sha is the
        # registered TARGET repo SHA, while Sink host_sha is Dispatcher SHA.
        target = "seigo-gace/ai-core"
        target_sha = "b" * 40
        stdout = "日本語Ω🙂\\n" * 12000
        stderr = "warning⚠\\n" * 3500
        ledger = self.dir / "writer"
        ledger.mkdir(parents=True)
        writer = {"request_id": RID, "repository": target, "source_sha": target_sha,
                  "state": "HOST_COMMAND_PASS", "exit_code": 0,
                  "stdout": stdout, "stderr": stderr}
        (ledger / (RID + ".json")).write_text(json.dumps(writer, ensure_ascii=False),
                                              encoding="utf-8")
        sink.accept_record(rec(command_id="host.command", host_sha=SHA,
                               expected_sha=SHA,
                               stdout="GACE_HOST_OUTPUT_STORED request_id=" + RID,
                               stderr=""), result_dir=self.dir)
        calls = []
        def runner(args, stdin=None, timeout=40):
            calls.append((args, stdin))
            if args == ["api", "user"]:
                return json.dumps({"id": FIXTURE_PUBLISHER_ID})
            if args[:2] == ["api", "-X"]:
                return json.dumps(fixture_post_receipt(args, stdin, 88))
            if "/comments?" in args[-1]:
                return "[[]]"
            return json.dumps({"comments": 100, "state": "open", "locked": False})
        found = sink.publish_record(RID, result_dir=self.dir, runner=runner,
                                    writer_dir=ledger)
        self.assertEqual(found["comment_id"], 88)
        self.assertEqual(sink.pending_ids(self.dir), [])
        body = json.loads(calls[-1][1])["body"]
        info = json.loads(body.split("```json\n", 1)[1].split("\n```", 1)[0])
        for key, raw in (("stdout", stdout), ("stderr", stderr)):
            self.assertEqual(info[key + "_sha256"], hashlib.sha256(raw.encode("utf-8")).hexdigest())
            self.assertEqual(info[key + "_bytes"], len(raw.encode("utf-8")))
            self.assertEqual(info[key + "_chars"], len(raw))
            self.assertEqual(info[key], "")
            self.assertNotIn(raw[:25], body)
        self.assertEqual(info["host_sha"], SHA)
        self.assertNotEqual(target_sha, SHA)

        # Neither incomplete/corrupt provenance nor same-repo fake SHA may
        # be promoted to an authentic writer/dispatcher correlation.
        with self.assertRaisesRegex(sink.SinkError, "WRITER_LEDGER_CORRELATION_MISMATCH"):
            self._invalid_writer_probe(ledger, writer)

    def _invalid_writer_probe(self, ledger, writer):
        # For a server-core-local request the two SHA pins must still match.
        writer = {**writer, "repository": sink.RESULT_REPOSITORY}
        (ledger / (RID + ".json")).write_text(json.dumps(writer), encoding="utf-8")
        return sink.trusted_writer_metadata(
            sink.read_record(RID, self.dir), writer_dir=ledger)

    def test_host_writer_execution_failure_keeps_unknown_stream_digests(self):
        ledger = self.dir / "writer"
        ledger.mkdir(parents=True)
        writer = {"request_id": RID, "repository": sink.RESULT_REPOSITORY,
                  "source_sha": SHA, "state": "FAIL",
                  "failure_class": "HOST_COMMAND_EXECUTION_FAILED"}
        (ledger / (RID + ".json")).write_text(json.dumps(writer), encoding="utf-8")
        sink.accept_record(rec(command_id="host.command", state="FAIL", exit_code=1,
                               stdout="", stderr=""), result_dir=self.dir)
        stored = sink.read_record(RID, self.dir)
        body = sink.comment_body(stored, writer_dir=ledger)
        data = json.loads(body.split("```json\n", 1)[1].split("\n```", 1)[0])
        for stream in ("stdout", "stderr"):
            self.assertIsNone(data[stream + "_sha256"])
            self.assertIsNone(data[stream + "_bytes"])
            self.assertTrue(data[stream + "_preview_truncated"])
        self.assertNotIn(hashlib.sha256(b"").hexdigest(), body)

    def test_source_context_mismatch_publishes_only_verified_safe_hint(self):
        ledger = self.dir / "writer"
        ledger.mkdir(parents=True)
        writer = {"request_id": RID, "repository": "seigo-gace/ai-core",
                  "source_sha": "b" * 40, "state": "FAIL", "exit_code": 74,
                  "source_preflight": True, "source_preflight_failure": True,
                  "stdout": "", "stderr": "CHAT_SOURCE_SHA_MISMATCH\n"}
        p = ledger / (RID + ".json")
        p.write_text(json.dumps(writer), encoding="utf-8")
        sink.accept_record(rec(command_id="host.command", state="FAIL", exit_code=74,
                               stdout="", stderr="GACE_HOST_OUTPUT_STORED"),
                           result_dir=self.dir)
        record = sink.read_record(RID, self.dir)
        comment = sink.comment_body(record, writer_dir=ledger)
        data = json.loads(comment.split("```json\n", 1)[1].split("\n```", 1)[0])
        self.assertEqual(data["diagnostic_hint"], "CHAT_SOURCE_SHA_MISMATCH")
        self.assertEqual(data["stderr"], "")
        self.assertNotIn("CHAT_SOURCE_SHA_MISMATCH\n", comment)
        # A matching exit alone is not evidence of the specific preflight.
        writer["stderr"] = "private stderr details"
        p.write_text(json.dumps(writer), encoding="utf-8")
        without = sink.comment_body(record, writer_dir=ledger)
        self.assertNotIn("diagnostic_hint", without)
        self.assertNotIn("private stderr details", without)
        writer["stderr"] = "CHAT_SOURCE_SHA_MISMATCH\\n"
        writer["source_preflight"] = False
        p.write_text(json.dumps(writer), encoding="utf-8")
        generic = sink.comment_body(record, writer_dir=ledger)
        self.assertNotIn("diagnostic_hint", generic)
        # An authenticated source-context wrapper may succeed, then its
        # original command may coincidentally emit a reserved marker.
        writer["source_preflight"] = True
        writer["source_preflight_failure"] = False
        writer["stderr"] = "CHAT_SOURCE_SHA_MISMATCH\\n"
        p.write_text(json.dumps(writer), encoding="utf-8")
        self.assertNotIn("diagnostic_hint",
                         sink.comment_body(record, writer_dir=ledger))

    def test_issue_comment_contains_metadata_not_output(self):
        output = "日本語の長文" * 10000
        sink.accept_record(rec(stdout=output, stderr="private failure details"), result_dir=self.dir)
        saved = sink.read_record(RID, self.dir)
        self.assertEqual(saved["stdout"], output)
        body = sink.comment_body(saved)
        self.assertNotIn("日本語の長文", body)
        self.assertNotIn("private failure details", body)
        self.assertIn(hashlib.sha256(output.encode("utf-8")).hexdigest(), body)
        self.assertIn('"stdout_chars": ' + str(len(output)), body)
        self.assertIn('"stdout": ""', body)

    def test_crash_between_post_and_save_does_not_duplicate_comment(self):
        sink.accept_record(rec(), result_dir=self.dir)

        body = sink.comment_body(sink.read_record(RID, self.dir))
        def runner(args, stdin=None, timeout=40):
            if "/comments?" in args[-1]:
                return json.dumps([[fixture_receipt(sink.RESULT_ISSUE, 55, body)]
                                   if f"/{sink.RESULT_ISSUE}/" in args[-1] else []])
            raise AssertionError("must not post twice")

        self.assertEqual(sink.publish_record(RID, result_dir=self.dir, runner=runner)["comment_id"], 55)

    def test_gh_binary_uses_fixed_absolute_candidates_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "gh"
            fake.write_text("#!/bin/sh\n")
            fake.chmod(0o755)
            self.assertEqual(sink.gh_binary((str(Path(tmp) / "missing"), str(fake))), str(fake))
            with self.assertRaises(sink.SinkError):
                sink.gh_binary((str(Path(tmp) / "missing"),))
        self.assertTrue(all(c.startswith("/") for c in sink.GH_CANDIDATES))

    def test_record_dir_is_traversable_under_service_umask(self):
        import os
        old = os.umask(0o117)
        try:
            sink.accept_record(rec(), result_dir=self.dir)
        finally:
            os.umask(old)
        self.assertEqual(oct(self.dir.stat().st_mode & 0o777), "0o700")
        self.assertEqual(sink.read_record(RID, self.dir)["state"], "PASS")

    def test_retryable_never_published(self):
        sink.accept_record(rec(state="RETRYABLE", exit_code=1, host_sha=""), result_dir=self.dir)
        self.assertEqual(sink.pending_ids(self.dir), [])

    def test_discard_unpublished_failure_keeps_evidence_and_prevents_publish(self):
        sink.accept_record(rec(state="FAIL", exit_code=75), result_dir=self.dir)
        self.assertIn(RID, sink.pending_ids(self.dir))
        disposition = sink.discard_failed_record(RID, result_dir=self.dir)
        self.assertEqual(disposition["reason"], "OWNER_DISCARD_FAILED_RESULT")
        self.assertEqual(sink.pending_ids(self.dir), [])
        self.assertEqual(sink.read_record(RID, self.dir)["exit_code"], 75)
        self.assertIsNone(sink.publish_record(RID, result_dir=self.dir,
                                              runner=lambda *_args, **_kwargs: self.fail("network called")))
        self.assertEqual(sink.discard_failed_record(RID, result_dir=self.dir), disposition)

    def test_discard_rejects_success_and_published_records(self):
        sink.accept_record(rec(), result_dir=self.dir)
        with self.assertRaisesRegex(sink.SinkError, "DISCARD_NOT_UNPUBLISHED_FAILURE"):
            sink.discard_failed_record(RID, result_dir=self.dir)

    def test_durable_publish_retry_backoff_never_abandons_result(self):
        self.assertEqual([sink.publisher_retry_seconds(n) for n in (1, 2, 3, 40, 41, 500)],
                         [15, 30, 60, 300, 300, 300])
        sink.accept_record(rec(), result_dir=self.dir)

        def offline(args, stdin=None, timeout=40):
            raise sink.SinkError("GH_COMMAND_FAILED")

        with self.assertRaises(sink.SinkError):
            sink.publish_record(RID, result_dir=self.dir, runner=offline)
        self.assertIn(RID, sink.pending_ids(self.dir))

        def online(args, stdin=None, timeout=40):
            if args == ["api", "user"]:
                return json.dumps({"id": FIXTURE_PUBLISHER_ID})
            if args[:2] == ["api", "-X"]:
                return json.dumps(fixture_post_receipt(args, stdin, 77))
            if "/comments?" in args[-1]:
                return "[[]]"
            return json.dumps({"comments": 0, "state": "open", "locked": False})

        self.assertEqual(sink.publish_record(RID, result_dir=self.dir, runner=online)["comment_id"], 77)
        self.assertNotIn(RID, sink.pending_ids(self.dir))

    def test_rollover_pins_before_post_and_recovers_unknown_response(self):
        sink.accept_record(rec(), result_dir=self.dir)
        posts = []
        stored = []
        def runner(args, stdin=None, timeout=40):
            if args == ["api", "user"]:
                return json.dumps({"id": FIXTURE_PUBLISHER_ID})
            if args[:3] == ["api", "-X", "POST"]:
                self.assertIn("/380/comments", args[3])
                self.assertEqual(sink.read_record(RID, self.dir)["publication_issue"], 380)
                posts.append(args[3])
                stored.append(fixture_post_receipt(args, stdin, 42))
                self.assertEqual(sink.read_record(RID, self.dir)["publication_body_sha256"],
                                 sink.body_sha256(stored[-1]["body"]))
                raise sink.SinkError("UNKNOWN_POST_RESPONSE")
            if "/comments?" in args[-1]:
                return json.dumps([stored if "/380/" in args[-1] else []])
            issue = int(args[-1].rsplit("/", 1)[1])
            return json.dumps({"comments": 2400 if issue == 376 else 0,
                               "state": "open", "locked": False})
        with self.assertRaisesRegex(sink.SinkError, "UNKNOWN_POST_RESPONSE"):
            sink.publish_record(RID, result_dir=self.dir, runner=runner)
        self.assertEqual(sink.publish_record(RID, result_dir=self.dir, runner=runner)["comment_id"], 42)
        self.assertEqual(len(posts), 1)

    def test_each_receipt_uses_one_fresh_target_without_restarting_sink(self):
        second_id = "req_" + "2" * 24
        sink.accept_record(rec(), result_dir=self.dir)
        sink.accept_record(rec(request_id=second_id), result_dir=self.dir)
        paths = []

        def runner(args, stdin=None, timeout=40):
            if args == ["api", "user"]:
                return json.dumps({"id": FIXTURE_PUBLISHER_ID})
            if args[:3] == ["api", "-X", "POST"]:
                paths.append(args[3])
                return json.dumps(fixture_post_receipt(args, stdin, len(paths)))
            if "/comments?" in args[-1]:
                return "[[]]"
            return json.dumps({"comments": 0, "state": "open", "locked": False})

        original = sink.load_target()
        with patch.object(sink, "load_target", side_effect=[
            {**original, "issue_number": 351},
            {**original, "issue_number": 352},
        ]):
            sink.publish_record(RID, result_dir=self.dir, runner=runner)
            sink.publish_record(second_id, result_dir=self.dir, runner=runner)

        self.assertEqual(paths, [
            "repos/G-ACE-inc/server-core/issues/351/comments",
            "repos/G-ACE-inc/server-core/issues/352/comments",
        ])
        self.assertIsNone(sink.publish_record(RID, result_dir=self.dir, runner=runner))
        self.assertEqual(len(paths), 2)  # Never repost already-published records.

    def test_unavailable_target_preserves_unpublished_receipt(self):
        sink.accept_record(rec(), result_dir=self.dir)
        with patch.object(sink, "load_target", side_effect=sink.ResultTargetError("CONTRACT_UNAVAILABLE")):
            with self.assertRaisesRegex(sink.SinkError, "RESULT_TARGET_CONTRACT_UNAVAILABLE"):
                sink.publish_record(RID, result_dir=self.dir)
        self.assertIn(RID, sink.pending_ids(self.dir))

    def test_fixed_publish_target_matches_contract(self):
        contract = json.loads((ROOT / "operations" / "github-project-bounded-host.json").read_text())
        target = contract["result_return"]
        self.assertEqual((target["repository"], target["issue_number"]), (sink.RESULT_REPOSITORY, sink.RESULT_ISSUE))
        self.assertEqual(target["marker"], sink.MARKER)


class ReceiverResultTests(unittest.TestCase):
    def serve(self, now=1700000000, secret=b"k", root="/nonexistent", gserver_result_key=None):
        contract = {"request_schema": "gace.servercore-bounded-host.request/v1",
                    "allowed_command_ids": ["project.git_head", "project.git_status", "service.deploy", "host.command"],
                    "canonical_host_root": root}
        handler = receiver.make_handler(contract, delivery_key=secret,
                                        gserver_result_key=gserver_result_key,
                                        now_fn=lambda: now)
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        return server.server_address[1]

    def post(self, port, payload, secret=b"k"):
        body = json.dumps(payload).encode()
        mid, ts = "msg_" + secrets.token_hex(6), "1700000000"
        digest = hmac.new(secret, mid.encode() + b"." + ts.encode() + b"." + body, hashlib.sha256).digest()
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("POST", receiver.RECEIVER_PATH, body, {
            "content-type": "application/json", "x-gace-destination": "server-core-bounded-host",
            "webhook-id": mid, "webhook-timestamp": ts,
            "webhook-signature": "v1," + base64.b64encode(digest).decode()})
        resp = conn.getresponse()
        return resp.status, json.loads(resp.read())

    def post_gserver_result(self, port, payload, secret=b"result-k", destination=None):
        body = json.dumps(payload).encode()
        mid, ts = "msg_" + secrets.token_hex(6), "1700000000"
        digest = hmac.new(secret, mid.encode() + b"." + ts.encode() + b"." + body,
                          hashlib.sha256).digest()
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("POST", receiver.GSERVER_RESULT_PATH, body, {
            "content-type": "application/json",
            "x-gace-destination": destination or receiver.GSERVER_RESULT_DESTINATION,
            "webhook-id": mid, "webhook-timestamp": ts,
            "webhook-signature": "v1," + base64.b64encode(digest).decode()})
        response = conn.getresponse()
        return response.status, json.loads(response.read())

    def request(self, **kw):
        base = {"schema": "gace.servercore-bounded-host.request/v1", "id": RID,
                "command_id": "project.git_head", "expected_sha": SHA}
        base.update(kw)
        return base

    def test_contabo_accepted_transport_parallel_contention_and_result_recovery(self):
        """Real signed HTTP, UNIX Writer, child processes, ledger and Sink.
        Only the registered-root mapping and socket paths point at a test fixture.
        The result endpoint is absent during execution; no real GitHub POST.
        """
        import contextlib
        import subprocess
        import time
        import servercore_service_deploy_socket as writer

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            roots = {}
            for repo, name in (("G-ACE-inc/server-core", "a"), ("example/second", "b")):
                checkout = root / name
                checkout.mkdir()
                subprocess.run(["git", "init", "-q", str(checkout)], check=True)
                subprocess.run(["git", "-C", str(checkout), "-c", "user.name=CI",
                                "-c", "user.email=ci@example.invalid", "commit",
                                "--allow-empty", "-qm", "fixture"], check=True)
                roots[repo] = checkout
            heads = {repo: subprocess.check_output(
                ["git", "-C", str(checkout), "rev-parse", "HEAD"], text=True).strip()
                     for repo, checkout in roots.items()}
            dispatcher = heads["G-ACE-inc/server-core"]
            writer_dir, sink_dir = root / "writer", root / "sink"
            writer_socket, sink_socket = root / "writer.sock", root / "sink.sock"
            ids = ["req_" + c * 24 for c in "abcd"]
            command = ("printf x >> executions; "
                       "while [ ! -f release ]; do sleep 0.02; done; printf completed")
            original_run = writer.run_host_command
            original_socket_call = receiver.deploy_socket_call
            finished = {rid: threading.Event() for rid in ids}

            def local_run(value, **kwargs):
                try:
                    return original_run(value, result_dir=writer_dir,
                                        lock_path=root / "lock", **kwargs)
                finally:
                    finished[value["id"]].set()

            def local_socket_call(payload, _socket, timeout=60):
                return original_socket_call(payload, str(writer_socket), timeout=timeout)

            def payload(i, repo, resource):
                return self.request(id=ids[i], command_id="host.command",
                                    expected_sha=dispatcher, repository=repo,
                                    repo_sha=heads[repo], command=command,
                                    parallel_resources=[resource])

            first = payload(0, "G-ACE-inc/server-core", "data:fixture/a")
            second = payload(1, "example/second", "data:fixture/b")
            conflict = payload(2, "G-ACE-inc/server-core", "data:fixture/c")
            def await_started():
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    if all((p / "executions").is_file() for p in roots.values()):
                        return
                    time.sleep(.02)
                self.fail("independent child processes did not overlap")

            with contextlib.ExitStack() as stack:
                stack.enter_context(patch.object(writer, "host_command_root", side_effect=roots.__getitem__))
                stack.enter_context(patch.object(writer, "run_host_command", side_effect=local_run))
                stack.enter_context(patch.object(writer, "RESULT_DIR", writer_dir))
                stack.enter_context(patch.object(writer, "HOST_COMMAND_MAX_SECONDS", 12))
                stack.enter_context(patch.object(receiver, "deploy_socket_call", side_effect=local_socket_call))
                stack.enter_context(patch.object(receiver, "RESULT_SOCKET", str(sink_socket)))
                stack.enter_context(patch.object(sink, "RESULT_DIR", sink_dir))
                local_writer = writer.Server(str(writer_socket), writer.Handler)
                thread = threading.Thread(target=local_writer.serve_forever, daemon=True)
                thread.start()
                stack.callback(local_writer.server_close)
                stack.callback(local_writer.shutdown)
                contract = {"request_schema": first["schema"],
                            "allowed_command_ids": ["host.command"],
                            "canonical_host_root": str(roots["G-ACE-inc/server-core"])}
                handler = receiver.make_handler(contract, delivery_key=b"k", now_fn=lambda: 1700000000)
                http = ThreadingHTTPServer(("127.0.0.1", 0), handler)
                threading.Thread(target=http.serve_forever, daemon=True).start()
                stack.callback(http.server_close)
                stack.callback(http.shutdown)
                port = http.server_address[1]
                try:
                    for request in (first, second):
                        status, body = self.post(port, request)
                        self.assertEqual((status, body.get("state"), body.get("result_recorded")),
                                         (202, "RUNNING", False), body)
                    await_started()
                    self.assertEqual(self.post(port, first)[0], 202)
                    status, body = self.post(port, conflict)
                    self.assertEqual((status, body["error"]), (429, "HOST_COMMAND_BUSY"))
                    self.assertIsNone(writer.read_result(ids[2], writer_dir))
                    for rid in ids[:2]:
                        self.assertEqual(writer.read_result(rid, writer_dir)["state"], "RUNNING")
                        self.assertTrue(writer.publication_marker(rid, writer_dir).is_file())
                        self.assertIsNone(sink.read_record(rid, sink_dir))
                finally:
                    for checkout in roots.values():
                        (checkout / "release").touch()
                # A duplicate request can set the event early; wait for the durable
                # terminal records instead of equating socket completion with result.
                deadline = time.monotonic() + 8
                while time.monotonic() < deadline:
                    if all(writer.read_result(rid, writer_dir)["state"] == "HOST_COMMAND_PASS"
                           for rid in ids[:2]):
                        break
                    time.sleep(.02)
                for rid in ids[:2]:
                    self.assertEqual(writer.read_result(rid, writer_dir)["state"], "HOST_COMMAND_PASS")
                    self.assertIsNone(sink.read_record(rid, sink_dir))
                    self.assertTrue(writer.publication_marker(rid, writer_dir).exists())
                # Existing Sink's startup/periodic recovery adopts completed
                # writer rows while leaving the original execution untouched.
                sink.recover_accepted_host_results(sink_dir, writer_dir)
                posts = []
                def fake_gh(args, stdin=None):
                    if args == ["api", "user"]:
                        return json.dumps({"id": FIXTURE_PUBLISHER_ID})
                    if args[:3] == ["api", "-X", "POST"]:
                        posts.append(json.loads(stdin)["body"])
                        return json.dumps(fixture_post_receipt(args, stdin, len(posts)))
                    if "/comments?" in args[-1]:
                        return "[[]]"
                    return json.dumps({"comments": 0, "state": "open", "locked": False})
                for rid in ids[:2]:
                    self.assertFalse(writer.publication_marker(rid, writer_dir).exists())
                    self.assertEqual(sink.read_record(rid, sink_dir)["state"], "PASS")
                    self.assertEqual(sink.read_record(rid, sink_dir)["stdout"], "completed")
                    with patch.object(sink, "load_target", return_value=authenticated_fixture_target(sink.load_target())):
                        self.assertIsNotNone(sink.publish_record(rid, result_dir=sink_dir,
                                                 writer_dir=writer_dir, runner=fake_gh))
                        self.assertIsNone(sink.publish_record(rid, result_dir=sink_dir,
                                               writer_dir=writer_dir, runner=fake_gh))
                sink.recover_accepted_host_results(sink_dir, writer_dir)
                self.assertEqual(len(posts), 2)
                self.assertEqual(sink.pending_ids(sink_dir), [])
                self.assertTrue(all((p / "executions").read_text() == "x" for p in roots.values()))

    def test_gserver_result_uses_separate_auth_and_existing_sink(self):
        forwarded = []
        result = rec(command_id="host.command", target_evidence={
            "host_target": "gserver", "repository": "seigo-gace/G-ACEserver",
            "repo_sha": SHA, "dispatcher_sha": SHA, "command_sha256": "b" * 64,
            "stdout_sha256": hashlib.sha256(b"{}").hexdigest(),
            "stderr_sha256": hashlib.sha256(b"").hexdigest(),
        })
        with patch.object(receiver, "forward_gserver_result",
                          side_effect=lambda record, p=None: forwarded.append(record) or
                          {"ok": True, "state": "RECORDED"}):
            status, body = self.post_gserver_result(
                self.serve(gserver_result_key=b"result-k"), result)
        self.assertEqual((status, body), (200, {"ok": True, "state": "RECORDED"}))
        self.assertEqual(forwarded, [result])

    def test_gserver_result_rejects_wrong_key_before_sink(self):
        with patch.object(receiver, "forward_gserver_result") as forward:
            status, body = self.post_gserver_result(
                self.serve(gserver_result_key=b"result-k"), rec(), secret=b"wrong")
        self.assertEqual((status, body["error"]), (401, "DELIVERY_SIGNATURE_INVALID"))
        forward.assert_not_called()

    def test_gserver_result_is_disabled_without_independent_key(self):
        with patch.object(receiver, "forward_gserver_result") as forward:
            status, body = self.post_gserver_result(self.serve(), rec())
        self.assertEqual((status, body["error"]), (503, "GSERVER_RESULT_NOT_CONFIGURED"))
        forward.assert_not_called()

    def test_gserver_result_sink_failure_is_retryable(self):
        with patch.object(receiver, "forward_gserver_result", return_value=None):
            status, body = self.post_gserver_result(
                self.serve(gserver_result_key=b"result-k"), rec())
        self.assertEqual((status, body["error"]), (503, "RESULT_SINK_UNAVAILABLE"))

    def test_receiver_denial_has_redacted_diagnostic_log(self):
        log = __import__("io").StringIO()
        with patch.object(receiver.sys, "stderr", log):
            status, body = self.post(self.serve(), self.request(command_id="not.registered"))
        self.assertEqual((status, body["error"]), (422, "COMMAND_NOT_REGISTERED"))
        value = log.getvalue()
        self.assertIn("GACE_RECEIVER_RESULT status=422", value)
        self.assertIn("request_id=" + RID, value)
        self.assertIn("error=COMMAND_NOT_REGISTERED", value)
        self.assertNotIn("webhook-signature", value)
        self.assertNotIn("secret", value)

    def test_success_is_reported_with_exit_code_sha_and_stdout(self):
        reports = []
        fake = {"command_id": "project.git_head", "source_sha": SHA, "read_only": True}
        with patch.object(receiver.bounded_host, "execute", return_value=fake), \
                patch.object(receiver, "report_result", side_effect=lambda r, p=None: reports.append(r) or True):
            status, body = self.post(self.serve(), self.request())
        self.assertEqual((status, body["state"], body["result_recorded"]), (200, "PASS", True))
        r = reports[0]
        self.assertEqual((r["request_id"], r["state"], r["exit_code"], r["host_sha"], r["expected_sha"]),
                         (RID, "PASS", 0, SHA, SHA))
        self.assertEqual(json.loads(r["stdout"]), fake)
        self.assertEqual(r["stderr"], "")

    def test_read_only_command_retries_when_sink_down(self):
        fake = {"command_id": "project.git_head", "source_sha": SHA, "read_only": True}
        with patch.object(receiver.bounded_host, "execute", return_value=fake), \
                patch.object(receiver, "report_result", return_value=False):
            status, body = self.post(self.serve(), self.request())
        self.assertEqual((status, body["error"]), (503, "RESULT_SINK_UNAVAILABLE"))

    def test_host_command_sink_failure_returns_retryable_503_not_false_success(self):
        request = self.request(command_id="host.command",
                               repository="G-ACE-inc/server-core", repo_sha=SHA,
                               command="printf safe")
        # The Host writer already completed this durable request, but the
        # result sink did not record it: Gateway must not be told 200.
        writer = {"command_id": "host.command", "source_sha": SHA,
                  "state": "HOST_COMMAND_PASS", "exit_code": 0, "stdout": "safe",
                  "stderr": ""}
        reports = []
        with patch.object(receiver, "dispatch_host_command", return_value=writer), \
                patch.object(receiver, "report_result",
                             side_effect=lambda record, p=None: reports.append(record) or False):
            status, body = self.post(self.serve(), request)
        self.assertEqual(status, 503)
        self.assertEqual(body["error"], "RESULT_SINK_UNAVAILABLE")
        self.assertEqual(len(reports), 1)
        self.assertEqual(reports[0]["request_id"], RID)
        self.assertEqual(reports[0]["state"], "PASS")
        self.assertNotIn("result_recorded", body)

    def test_boundary_failure_reports_fail_exit_one(self):
        reports = []
        with patch.object(receiver.bounded_host, "execute", side_effect=receiver.bounded_host.BoundaryError("SOURCE_SHA_MISMATCH")), \
                patch.object(receiver, "report_result", side_effect=lambda r, p=None: reports.append(r) or True):
            status, body = self.post(self.serve(), self.request())
        self.assertEqual(status, 422)
        self.assertEqual((reports[0]["state"], reports[0]["exit_code"], reports[0]["stderr"]),
                         ("FAIL", 1, "SOURCE_SHA_MISMATCH"))

    def real_repo(self):
        import subprocess
        tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(__import__("shutil").rmtree, tmp, ignore_errors=True)
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(tmp)]
        subprocess.run([*git, "init", "-q", "-b", "main"], check=True, capture_output=True)
        (tmp / "a").write_text("x")
        subprocess.run([*git, "add", "a"], check=True, capture_output=True)
        subprocess.run([*git, "commit", "-q", "-m", "c"], check=True, capture_output=True)
        head = subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
        return tmp, head

    def test_sha_mismatch_reports_the_real_host_head_so_one_denial_is_enough_to_repin(self):
        root, head = self.real_repo()
        reports = []
        with patch.object(receiver, "report_result", side_effect=lambda r, p=None: reports.append(r) or True):
            status, body = self.post(self.serve(root=str(root)), self.request())
        self.assertEqual((status, body["error"], body["host_sha"]), (422, "SOURCE_SHA_MISMATCH", head))
        self.assertEqual((reports[0]["state"], reports[0]["host_sha"], reports[0]["expected_sha"], reports[0]["stderr"]),
                         ("FAIL", head, SHA, "SOURCE_SHA_MISMATCH"))
        self.assertEqual(sink.validate_record({**reports[0], "schema": sink.RECORD_SCHEMA})["host_sha"], head)
        self.assertEqual(reports[0]["stdout"], "")

    def test_matching_sha_still_passes_and_other_denials_never_disclose_head(self):
        root, head = self.real_repo()
        reports = []
        with patch.object(receiver, "report_result", side_effect=lambda r, p=None: reports.append(r) or True):
            status, body = self.post(self.serve(root=str(root)), self.request(expected_sha=head))
            self.assertEqual((status, body["state"], reports[-1]["host_sha"]), (200, "PASS", head))
            with patch.object(receiver.bounded_host, "execute",
                              side_effect=receiver.bounded_host.BoundaryError("COMMAND_NOT_REGISTERED")):
                status, body = self.post(self.serve(root=str(root)), self.request())
        self.assertEqual(status, 422)
        self.assertNotIn("host_sha", body)
        self.assertEqual(reports[-1]["host_sha"], "")

    def test_unauthenticated_mismatch_discloses_nothing(self):
        root, _ = self.real_repo()
        reports = []
        with patch.object(receiver, "report_result", side_effect=lambda r, p=None: reports.append(r) or True):
            status, body = self.post(self.serve(root=str(root)), self.request(), secret=b"wrong")
        self.assertGreaterEqual(status, 400)
        self.assertNotIn("host_sha", body)
        self.assertEqual(reports, [])

    def test_validation_failure_with_valid_id_is_reported(self):
        reports = []
        with patch.object(receiver, "report_result", side_effect=lambda r, p=None: reports.append(r) or True):
            status, _ = self.post(self.serve(), self.request(command_id="project.nope"))
        self.assertEqual(status, 422)
        self.assertEqual((reports[0]["request_id"], reports[0]["state"], reports[0]["command_id"]),
                         (RID, "FAIL", "project.nope"))

    def test_unauthenticated_delivery_is_never_reported(self):
        reports = []
        with patch.object(receiver, "report_result", side_effect=lambda r, p=None: reports.append(r) or True):
            status, _ = self.post(self.serve(), self.request(), secret=b"wrong")
        self.assertGreaterEqual(status, 400)
        self.assertEqual(reports, [])

    def test_transient_error_is_retryable_not_terminal(self):
        reports = []
        with patch.object(receiver.bounded_host, "execute", side_effect=RuntimeError("boom")), \
                patch.object(receiver, "report_result", side_effect=lambda r, p=None: reports.append(r) or True):
            status, _ = self.post(self.serve(), self.request())
        self.assertEqual(status, 500)
        self.assertEqual(reports[0]["state"], "RETRYABLE")


spec_poll = importlib.util.spec_from_file_location("servercore_bounded_result_poll", ROOT / "scripts" / "servercore_bounded_result_poll.py")
poll = importlib.util.module_from_spec(spec_poll)
spec_poll.loader.exec_module(poll)


class PollTests(unittest.TestCase):
    def comment(self, **kw):
        record = {"request_id": RID, "command_id": "project.git_head", "state": "PASS", "exit_code": 0,
                  "host_sha": SHA, "expected_sha": SHA, "stdout": "{}", "stderr": ""}
        record.update(kw)
        body = f"<!-- GACE_BOUNDED_HOST_RESULT request_id={record['request_id']} -->\n```json\n" + json.dumps(record) + "\n```"
        return fixture_receipt(10, 1, body)

    def run_poll(self, comments, **extra):
        args = ["--repository", sink.RESULT_REPOSITORY, "--issue", "10", "--request-id", RID, "--command-id", "project.git_head",
                "--expected-sha", SHA, "--timeout", "3", "--interval", "1"]
        ticks = iter(range(0, 100))
        import io, contextlib
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            target = authenticated_fixture_target({"repository": sink.RESULT_REPOSITORY, "issue_number": 10,
                                                   "successor_issue_numbers": [], "dispatch_comment_ceiling": 2400})
            code = poll.main(args, fetch=lambda path: comments, sleep=lambda s: None, clock=lambda: next(ticks),
                             target_loader=lambda: target)
        return code, out.getvalue()

    def test_pass_prints_correlated_markers(self):
        code, out = self.run_poll([{"body": "unrelated"}, self.comment()])
        self.assertEqual(code, 0)
        for line in ("SERVERCORE_BOUNDED_HOST_RESULT=RETURNED", f"SERVERCORE_BOUNDED_HOST_REQUEST_ID={RID}",
                     "SERVERCORE_BOUNDED_HOST_EXIT_CODE=0", f"SERVERCORE_BOUNDED_HOST_SHA={SHA}"):
            self.assertIn(line, out)

    def test_fail_state_exits_one(self):
        code, out = self.run_poll([self.comment(state="FAIL", exit_code=1, stderr="SOURCE_SHA_MISMATCH")])
        self.assertEqual(code, 1)
        self.assertIn("SOURCE_SHA_MISMATCH", out)

    def test_timeout_is_not_a_pass(self):
        code, out = self.run_poll([])
        self.assertEqual(code, 2)
        self.assertIn("SERVERCORE_BOUNDED_HOST_RESULT=NOT_RETURNED", out)

    def test_other_request_id_is_ignored_and_mismatch_detected(self):
        other = self.comment(request_id="req_" + "f" * 24)
        self.assertEqual(self.run_poll([other])[0], 2)
        self.assertEqual(self.run_poll([self.comment(command_id="project.git_status")])[0], 3)
        self.assertEqual(self.run_poll([self.comment(expected_sha="b" * 40)])[0], 3)


if __name__ == "__main__":
    unittest.main()
