import unittest
import hashlib
import tempfile
from pathlib import Path
from unittest.mock import patch
from contextlib import contextmanager
import json
import io
from contextlib import redirect_stdout, redirect_stderr
from scripts import chat_cu_continuation as continuation
from scripts.chat_cu_continuation import resume, assess_diagnostic_context, discover_common_host_run, verified_output_evidence
from scripts.servercore_host_output_artifact_assemble import assemble

BASE = {
    "schema": "gace.chat.cu.handoff.v1",
    "cu_issue_url": "https://github.com/G-ACE-inc/server-core/issues/40",
    "repository": "G-ACE-inc/server-core", "run_id": 123, "request_id": "req_" + "a" * 24,
    "source_sha": "b" * 40, "next_action": "RECOVER_HOST_LEDGER_PAYLOAD",
    "next_tool_target": "https://github.com/G-ACE-inc/server-core/actions/runs/123",
    "result_verified": True, "output_complete": False,
}


class LateReceiptTests(unittest.TestCase):
    def test_late_result_read_from_original_dispatch_and_source(self):
        import base64
        from scripts import servercore_terminal_late_receipt as late
        rid, sha = BASE["request_id"], BASE["source_sha"]
        cp = {**BASE, "observation":"HOST_RESULT_NOT_RETURNED", "result_verified":False,
              "next_action":"RECHECK_EXISTING_RUN_AND_HOST_RESULT"}
        run = {"id":123, "head_sha":sha, "status":"completed", "conclusion":"failure",
               "path":late.WORKFLOW, "repository":{"full_name":late.OWNER},
               "created_at":"2026-12-01T18:45:00Z"}
        job = {"id":9, "name":"live-dogfood", "conclusion":"failure",
               "steps":[{"name":late.DISPATCH,"conclusion":"success"},
                        {"name":late.RESULT,"conclusion":"failure"}]}
        request={"bounded_host_request":{"enabled":True,"command_id":"host.command",
            "expected_sha":"c"*40,"repository":"seigo-gace/G-ACEserver",
            "host_target":"gserver","repo_sha":"d"*40,"command":"echo probe\n"}}
        contract={"result_return":{"repository":late.OWNER,"kind":"github_issue_comment",
            "marker":"GACE_BOUNDED_HOST_RESULT","issue_number":376,"successor_issue_numbers":[380]}}
        digest=hashlib.sha256(b"").hexdigest()
        record={"request_id":rid,"command_id":"host.command","expected_sha":"c"*40,
            "host_sha":"d"*40,"state":"PASS","exit_code":0,
            "stdout_bytes":0,"stderr_bytes":0,"stdout_chars":0,"stderr_chars":0,
            "stdout_sha256":digest,"stderr_sha256":digest,
            "target_evidence":{"host_target":"gserver","repository":"seigo-gace/G-ACEserver",
                "dispatcher_sha":"c"*40,"repo_sha":"d"*40,
                "command_sha256":hashlib.sha256(b"echo probe").hexdigest(),
                "stdout_sha256":digest,"stderr_sha256":digest}}
        def comment():
            return {"id":55,"created_at":"2026-12-01T18:50:15Z",
                "html_url":"https://github.com/"+late.OWNER+"/issues/376#issuecomment-55",
                "body":"<!-- GACE_BOUNDED_HOST_RESULT request_id="+rid+" -->\n```json\n"+json.dumps(record)+"\n```"}
        def blob(path,value):
            data=json.dumps(value).encode()
            return {"path":path,"encoding":"base64","content":base64.b64encode(data).decode(),
                "sha":hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()}
        duplicate=False
        def api(path):
            if "/actions/runs/123/jobs?" in path: return {"total_count":1,"jobs":[job]}
            if path.endswith("/actions/runs/123"): return run
            if "/contents/" in path:
                rel=path.split("/contents/",1)[1].split("?",1)[0]
                self.assertTrue(path.endswith("?ref="+sha))
                return blob(rel, request if rel.endswith(rid+".json") else contract)
            if "/issues/376/comments?" in path: return [comment(),comment()] if duplicate else [comment()]
            if "/issues/380/comments?" in path: return []
            self.fail(path)
        result=resume(cp,api=api)
        self.assertEqual(result["readback_conclusion"],"failure")
        self.assertEqual(result["observation"],"CORRELATED_LATE_HOST_SUCCESS")
        self.assertEqual(result["next_action"],"RECOVER_HOST_LEDGER_PAYLOAD")
        self.assertTrue(result["late_host_receipt"]["result_verified"])
        self.assertFalse(result["late_host_receipt"]["output_complete"])
        record["target_evidence"]["command_sha256"]="e"*64
        with self.assertRaisesRegex(ValueError,"CORRELATION_FAILED"): resume(cp,api=api)
        record["target_evidence"]["command_sha256"]=hashlib.sha256(b"echo probe").hexdigest()
        duplicate=True
        with self.assertRaisesRegex(ValueError,"AMBIGUOUS"): resume(cp,api=api)
        duplicate=False
        job["steps"].append({"name":"unrelated step","conclusion":"failure"})
        self.assertIsNone(resume(cp,api=api)["late_host_receipt"])


class ContinuationTests(unittest.TestCase):
    def private_checkpoint(self):
        expected = {name: {"bytes": 0, "chars": 0, "sha256": hashlib.sha256(b"").hexdigest()}
                    for name in ("stdout", "stderr")}
        return {**BASE, "observation": "HOST_LEDGER_RECOVERY_REQUIRED", "exit_code": 0,
                "command_id": "host.command", "stream_metadata": expected}

    def test_private_output_is_correlated_after_original_run_readback(self):
        cp = self.private_checkpoint()
        calls = []
        @contextmanager
        def recover(run_id, request_id, expected, *, run=None):
            self.assertEqual(calls, ["original-run"])
            self.assertEqual((run_id, request_id, expected), (456, cp["request_id"], cp["stream_metadata"]))
            calls.append("private-output")
            try:
                yield Path("not-returned-in-receipt"), {
                    "request_id": request_id, "streams": expected, "output_complete": True,
                    "repository": "seigo-gace/TGserver", "run_id": 456,
                    "artifact_id": 789, "source_sha": "d" * 40}
            finally:
                calls.append("cleanup")
        def api(path):
            calls.append("original-run")
            self.assertEqual(path, "repos/G-ACE-inc/server-core/actions/runs/123")
            return {"head_sha": cp["source_sha"], "status": "completed", "conclusion": "success"}
        with patch.object(continuation, "private_host_output", recover):
            result = resume(cp, api=api, private_output_run_id=456)
        self.assertEqual(result["next_action"], "VERIFY_CU_ACCEPTANCE")
        self.assertEqual(result["private_output_artifact"]["artifact_id"], 789)
        self.assertEqual(calls, ["original-run", "private-output", "cleanup"])
        self.assertNotIn("not-returned", json.dumps(result))
        self.assertFalse(cp["output_complete"])

    def test_private_readback_counts_actual_gh_api_invocations_separately(self):
        cp = self.private_checkpoint()
        @contextmanager
        def recover(run_id, request_id, expected, *, run):
            run(["gh", "api", "repos/seigo-gace/TGserver"], check=True)
            run(["gh", "api", "repos/seigo-gace/TGserver/actions/artifacts/789/zip"], check=True)
            yield Path("temporary"), {"request_id": request_id, "streams": expected,
                "output_complete": True, "repository": "seigo-gace/TGserver",
                "run_id": 456, "artifact_id": 789, "source_sha": "d" * 40}
        with patch.object(continuation, "private_host_output", recover), patch.object(continuation.subprocess, "run") as actual:
            result = resume(cp, api=lambda path: {"head_sha": cp["source_sha"],
                            "status": "completed", "conclusion": "success"}, private_output_run_id=456)
        self.assertEqual(actual.call_count, 2)
        m = result["receipt_measurement"]
        self.assertEqual(m["github_api_calls"], 1)
        self.assertEqual(m["private_artifact_api_calls"], 2)
        self.assertIsNone(m["mission_tool_roundtrips"])
        self.assertEqual(result["next_action"], "VERIFY_CU_ACCEPTANCE")

    def test_private_download_never_precedes_success_and_output_admission(self):
        cp = self.private_checkpoint()
        with patch.object(continuation, "private_host_output") as recover:
            for patch_cp, conclusion, error in (({}, "failure", "HOST_OUTPUT_RUN_NOT_SUCCESS"),
                    ({"source_truncated": True}, "success", "OUTPUT_VERIFICATION_STATE_INVALID"),
                    ({"exit_code": 1}, "success", "OUTPUT_VERIFICATION_STATE_INVALID"),
                    ({"result_verified": False}, "success", "OUTPUT_VERIFICATION_STATE_INVALID")):
                with self.subTest(patch_cp=patch_cp), self.assertRaisesRegex(ValueError, error):
                    resume({**cp, **patch_cp}, api=lambda path: {
                        "head_sha": cp["source_sha"], "status": "completed", "conclusion": conclusion},
                        private_output_run_id=456)
            recover.assert_not_called()

    def test_private_source_selection_invalid_before_any_api(self):
        cp = self.private_checkpoint()
        for rid in (True, 0, -1, "456"):
            with self.subTest(rid=rid), self.assertRaisesRegex(ValueError, "PRIVATE_RUN_ID_INVALID"):
                resume(cp, api=lambda path: self.fail("NO_API"), private_output_run_id=rid)
        with self.assertRaisesRegex(ValueError, "HOST_OUTPUT_INPUTS_MUTUALLY_EXCLUSIVE"):
            resume(cp, api=lambda path: self.fail("NO_API"), host_output_zip="local.zip", private_output_run_id=456)
        for kwargs, error in (({"recover_private_output": True, "private_output_run_id": 456},
                               "HOST_OUTPUT_INPUTS_MUTUALLY_EXCLUSIVE"),
                              ({"recover_private_output": True, "host_output_zip": "local.zip"},
                               "HOST_OUTPUT_INPUTS_MUTUALLY_EXCLUSIVE"),
                              ({"recover_private_output": "yes"}, "PRIVATE_RECOVERY_FLAG_INVALID")):
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(ValueError, error):
                resume(cp, api=lambda path: self.fail("NO_API"), **kwargs)

    def test_private_auto_lookup_uses_the_original_request_only(self):
        cp = self.private_checkpoint()
        @contextmanager
        def recovered(run_id, request_id, expected, *, run=None):
            self.assertIsNone(run_id)
            self.assertEqual(request_id, cp["request_id"])
            self.assertEqual(expected, cp["stream_metadata"])
            yield Path("temporary"), {"request_id": request_id, "streams": expected,
                "output_complete": True, "repository": "seigo-gace/TGserver", "run_id": 456,
                "artifact_id": 789, "source_sha": "d" * 40}
        with patch.object(continuation, "private_host_output", recovered):
            result = resume(cp, api=lambda path: {"head_sha": cp["source_sha"],
                            "status": "completed", "conclusion": "success"}, recover_private_output=True)
        self.assertEqual(result["next_action"], "VERIFY_CU_ACCEPTANCE")
        self.assertEqual(result["private_output_artifact"]["run_id"], 456)

    def test_private_payload_error_is_not_reinterpreted_as_acceptance(self):
        cp = self.private_checkpoint()
        with patch.object(continuation, "private_host_output", side_effect=ValueError("ARTIFACT_EXPIRED")):
            with self.assertRaisesRegex(ValueError, "ARTIFACT_EXPIRED"):
                resume(cp, api=lambda path: {"head_sha": cp["source_sha"],
                    "status": "completed", "conclusion": "success"}, private_output_run_id=456)

    def test_cli_forwards_private_run_and_refuses_two_payload_inputs(self):
        with tempfile.TemporaryDirectory() as d:
            checkpoint = Path(d, "checkpoint.json")
            checkpoint.write_text(json.dumps(self.private_checkpoint()))
            argv = ["continuation", "--checkpoint-json", str(checkpoint), "--private-output-run-id", "456"]
            with patch("sys.argv", argv), patch.object(continuation, "resume", return_value={
                    "verified_host_output": None}) as mocked, redirect_stdout(io.StringIO()):
                continuation.main()
                self.assertEqual(mocked.call_args.kwargs["private_output_run_id"], 456)
            with patch("sys.argv", argv + ["--host-output-zip", "local.zip"]), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    continuation.main()

    def test_verified_large_unicode_host_output_enables_next_acceptance_step(self):
        stdout = "日本語Ω🙂\n" * 22000
        stderr = "stderr 日本語\n" * 7500
        rid = BASE["request_id"]
        def pages(name, data):
            sha = hashlib.sha256(data.encode("utf-8")).hexdigest()
            for offset in range(0, max(len(data), 1), 8192):
                part = data[offset:offset + 8192]
                yield {"request_id": rid, "stream": name, "offset": offset,
                       "next_offset": offset + len(part), "total_chars": len(data),
                       "complete": offset + len(part) == len(data),
                       "sha256": sha, "data": part}
        with tempfile.TemporaryDirectory() as d:
            target = Path(d, "artifact")
            manifest = assemble([*pages("stdout", stdout), *pages("stderr", stderr)], target)
            cp = {**BASE, "observation": "HOST_OPERATION_PASSED", "exit_code": 0, "stream_metadata": {
                name: {"sha256": manifest["streams"][name + ".txt"]["sha256"],
                       "chars": len(data), "bytes": len(data.encode("utf-8"))}
                for name, data in (("stdout", stdout), ("stderr", stderr))}}
            api = lambda path: {"head_sha": BASE["source_sha"], "status": "completed",
                                "conclusion": "success"}
            self.assertEqual(resume(cp, api=api)["next_action"], "RECOVER_HOST_LEDGER_PAYLOAD")
            evidence = verified_output_evidence(cp, target / "output.zip")
            self.assertTrue(evidence["output_complete"])
            self.assertEqual(evidence["streams"]["stdout"]["bytes"], len(stdout.encode("utf-8")))
            self.assertEqual(resume(cp, api=api, host_output_zip=target / "output.zip")["next_action"],
                             "VERIFY_CU_ACCEPTANCE")
            with self.assertRaises(TypeError):
                resume(cp, api=api, output_verified=True)  # old bypass parameter removed
            with self.assertRaisesRegex(ValueError, "HOST_OUTPUT_MANIFEST_MISMATCH"):
                resume({**cp, "stream_metadata": {**cp["stream_metadata"],
                         "stdout": {**cp["stream_metadata"]["stdout"], "sha256": "f" * 64}}},
                       api=api, host_output_zip=target / "output.zip")
            with self.assertRaisesRegex(ValueError, "HOST_OUTPUT_RUN_NOT_SUCCESS"):
                resume(cp, api=lambda p: {"head_sha": BASE["source_sha"],
                       "status": "completed", "conclusion": "failure"},
                       host_output_zip=target / "output.zip")
            self.assertEqual(cp["output_complete"], False)
            with self.assertRaisesRegex(ValueError, "HOST_OUTPUT_MANIFEST_MISMATCH"):
                verified_output_evidence(
                    {**cp, "stream_metadata": {**cp["stream_metadata"],
                     "stdout": {**cp["stream_metadata"]["stdout"], "sha256": "0"*64}}},
                    target / "output.zip")
            with self.assertRaisesRegex(ValueError, "OUTPUT_VERIFICATION_STATE_INVALID"):
                verified_output_evidence({**cp, "result_verified": False}, target / "output.zip")
            with self.assertRaisesRegex(ValueError, "OUTPUT_VERIFICATION_STATE_INVALID"):
                verified_output_evidence({**cp, "source_truncated": True}, target / "output.zip")
            with self.assertRaisesRegex(ValueError, "OUTPUT_VERIFICATION_STATE_INVALID"):
                verified_output_evidence({**cp, "command_id": "dev.job"}, target / "output.zip")

    def test_failed_ledger_pointer_must_not_promote_even_with_matching_zip(self):
        cp = {**BASE, "observation": "HOST_LEDGER_RECOVERY_REQUIRED",
              "exit_code": 1, "stream_metadata": {
                 "stdout": {"sha256": "0" * 64, "chars": 0},
                 "stderr": {"sha256": "0" * 64, "chars": 0}}}
        with self.assertRaisesRegex(ValueError, "OUTPUT_VERIFICATION_STATE_INVALID"):
            verified_output_evidence(cp, Path("irrelevant.zip"))

    def test_forged_cached_complete_flag_does_not_skip_actual_zip_verification(self):
        cp = {**BASE, "output_complete": True,
              "next_action": "RECHECK_ACCEPTANCE_AND_EXECUTE_NEXT_TOOL"}
        result = resume(cp, api=lambda path: {"head_sha": BASE["source_sha"],
                      "status": "completed", "conclusion": "success"})
        self.assertEqual(result["next_action"], "RECOVER_HOST_LEDGER_PAYLOAD")

    def test_actual_readback_selects_next_step(self):
        called = []
        def api(path):
            called.append(path)
            return {"head_sha": "b" * 40, "status": "completed", "conclusion": "success"}
        result = resume(BASE, api=api)
        self.assertEqual(called, ["repos/G-ACE-inc/server-core/actions/runs/123"])
        self.assertEqual(result["next_action"], "RECOVER_HOST_LEDGER_PAYLOAD")

    def test_unverified_result_does_not_complete(self):
        cp = {**BASE, "result_verified": False, "next_action": "RECHECK_EXISTING_RUN_AND_HOST_RESULT"}
        result = resume(cp, api=lambda path: {"head_sha": "b" * 40, "status": "completed", "conclusion": "success"})
        self.assertEqual(result["observation"], "HOST_RESULT_UNVERIFIED")

    def test_stale_sha_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "STALE_OR_WRONG_SOURCE_SHA"):
            resume(BASE, api=lambda path: {"head_sha": "c" * 40, "status": "completed"})

    def test_wrong_run_target_rejected_before_call(self):
        cp = {**BASE, "next_tool_target": "https://github.com/G-ACE-inc/server-core/actions/runs/124"}
        with self.assertRaisesRegex(ValueError, "RUN_TARGET_MISMATCH"):
            resume(cp, api=lambda path: self.fail("MUST_NOT_CALL_API"))

    def test_failed_action_readback_not_false_pass(self):
        result = resume(BASE, api=lambda path: {"head_sha": "b" * 40, "status": "completed", "conclusion": "failure"})
        self.assertEqual(result["next_action"], "READ_RUN_FAILURE_LOGS")



    def test_five_runs_including_push_prevent_false_missing_run(self):
        sha = "b" * 40
        calls = []
        def api(path):
            calls.append(path)
            return {"total_count": 5, "workflow_runs": [
                {"id": 42, "head_sha": sha, "event": "push",
                 "path": ".github/workflows/chatgpt-live-api-verify.yml@main",
                 "status": "completed", "conclusion": "failure"},
                *[{"id": i, "head_sha": sha, "event": "push",
                   "path": ".github/workflows/other.yml"} for i in range(43, 47)]]}
        result = discover_common_host_run("G-ACE-inc/server-core", sha, api=api)
        self.assertEqual(result["run_id"], 42)
        self.assertTrue(result["actions_trigger_verified"])
        self.assertEqual(result["other_run_count"], 4)
        self.assertEqual(calls, [f"repos/G-ACE-inc/server-core/actions/runs?head_sha={sha}&per_page=100"])

    def test_empty_complete_run_list_not_claimed_to_be_trigger_failure(self):
        result = discover_common_host_run("G-ACE-inc/server-core", "b" * 40,
                 api=lambda path: {"total_count": 0, "workflow_runs": []})
        self.assertEqual(result["observation"], "NO_MATCHING_COMMON_HOST_RUN_IN_COMPLETE_LIST")
        self.assertFalse(result["actions_trigger_verified"])

    def test_incomplete_run_page_does_not_invent_absence(self):
        with self.assertRaisesRegex(ValueError, "GITHUB_LIST_INCOMPLETE"):
            discover_common_host_run("G-ACE-inc/server-core", "b" * 40,
                api=lambda path: {"total_count": 101, "workflow_runs": []})

    def test_complete_paginated_run_discovery(self):
        calls = []
        def api(path):
            calls.append(path)
            runs = [{"id": i, "head_sha": "b" * 40, "event": "push",
                     "path": ".github/workflows/other.yml"} for i in range(1, 101)]
            if "&page=2" in path:
                runs = [{"id": 101, "head_sha": "b" * 40, "event": "push",
                         "path": ".github/workflows/chatgpt-live-api-verify.yml"}]
            return {"total_count": 101, "workflow_runs": runs}
        self.assertEqual(discover_common_host_run("G-ACE-inc/server-core", "b" * 40, api=api)["run_id"], 101)
        self.assertEqual(len(calls), 2)

    def test_discovered_sha_must_match_restored_sha_before_resume(self):
        argv = ["continuation", "--repository", BASE["repository"],
                "--discover-head-sha", BASE["source_sha"],
                "--request-id", BASE["request_id"], "--cu-issue-url", BASE["cu_issue_url"]]
        with patch("sys.argv", argv), patch.object(continuation, "discover_common_host_run", return_value={
                "run_id": 123, "source_sha": BASE["source_sha"]}), patch.object(
                continuation, "restore", return_value={"source_sha": "c" * 40}), patch.object(
                continuation, "resume") as resume_mock:
            with self.assertRaisesRegex(ValueError, "DISCOVERY_RESTORE_SHA_MISMATCH"):
                continuation.main()
            resume_mock.assert_not_called()

    def test_paginated_ambiguity_is_rejected(self):
        def api(path):
            return {"total_count": 2, "workflow_runs": [{
                "id": 2 if "&page=2" in path else 1, "head_sha": "b" * 40,
                "event": "push", "path": ".github/workflows/chatgpt-live-api-verify.yml"}]}
        with self.assertRaisesRegex(ValueError, "MULTIPLE_COMMON_HOST_RUNS"):
            discover_common_host_run("G-ACE-inc/server-core", "b" * 40, api=api)

    def test_incomplete_unstable_or_duplicate_pages_rejected(self):
        first = {"total_count": 2, "workflow_runs": [{"id": 1}]}
        for second, error in [
                ({"total_count": 2, "workflow_runs": []}, "GITHUB_LIST_INCOMPLETE"),
                ({"total_count": 3, "workflow_runs": [{"id": 2}]}, "GITHUB_LIST_CHANGED"),
                (first, "GITHUB_LIST_ID_INVALID_OR_DUPLICATE")]:
            with self.subTest(second=second), self.assertRaisesRegex(ValueError, error):
                discover_common_host_run("G-ACE-inc/server-core", "b" * 40,
                    api=lambda path: second if "&page=2" in path else first)

    def test_repository_dot_segments_rejected_without_api(self):
        for repository in ("../other", "owner/..", "./repo", "owner/."):
            with self.subTest(repository=repository), self.assertRaisesRegex(ValueError, "DISCOVERY_REPOSITORY_INVALID"):
                discover_common_host_run(repository, "b" * 40, api=lambda path: self.fail("MUST_NOT_CALL_API"))

    def test_verified_host_mismatch_triggers_second_tool_read_and_replan(self):
        checkpoint = {**BASE, "observation": "HOST_SOURCE_SHA_MISMATCH",
            "expected_sha": "a" * 40, "host_sha": "c" * 40,
            "exit_code": 1, "result_verified": True}
        calls = []
        def api(path):
            calls.append(path)
            if path.endswith("/jobs?per_page=100"):
                return {"total_count": 1, "jobs": [{"id": 400, "name": "live-dogfood", "steps": [
                    {"name": "Bounded Host result return (request id correlated)", "conclusion": "failure"}]}]}
            return {"head_sha": "b" * 40, "status": "completed", "conclusion": "failure"}
        result = resume(checkpoint, api=api)
        self.assertEqual(result["observation"], "CORRELATED_HOST_SHA_MISMATCH")
        self.assertEqual(result["next_action"], "RECHECK_REGISTERED_TARGET_REPO_SHA_AND_REPLAN_HOST_REQUEST")
        self.assertEqual(result["observed_host_sha"], "c" * 40)
        self.assertEqual(len(calls), 2)
        self.assertIn("jobs?per_page=100", calls[1])

    def test_host_exit_failure_preserves_correlated_non_sha_diagnosis(self):
        checkpoint = {**BASE, "observation": "HOST_OPERATION_FAILED",
                      "exit_code": 42, "result_verified": True}
        calls = []
        def api(path):
            calls.append(path)
            if path.endswith("/jobs?per_page=100"):
                return {"total_count": 1, "jobs": [{"id": 400, "name": "live-dogfood", "steps": [
                    {"name": "Bounded Host result return (request id correlated)",
                     "conclusion": "failure"}]}]}
            return {"head_sha": BASE["source_sha"], "status": "completed",
                    "conclusion": "failure"}
        result = resume(checkpoint, api=api)
        self.assertEqual(result["observation"], "CORRELATED_HOST_OPERATION_FAILED")
        self.assertEqual(result["next_action"], "INSPECT_CORRELATED_HOST_FAILURE_AND_REPLAN")
        self.assertEqual(len(calls), 2)

    def test_failed_host_original_zip_is_recovered_without_acceptance(self):
        rid = BASE["request_id"]
        texts = {"stdout": "startup log", "stderr": "ImportError: dependency"}
        meta = {name: {"bytes": len(data.encode()), "chars": len(data),
                       "sha256": hashlib.sha256(data.encode()).hexdigest()}
                for name, data in texts.items()}
        cp = {**BASE, "observation": "HOST_OPERATION_FAILED", "exit_code": 1,
              "command_id": "host.command", "stream_metadata": meta}
        calls = []
        def api(path):
            calls.append(path)
            if "/jobs?" in path:
                return {"total_count": 1, "jobs": [{"id": 400, "name": "live-dogfood",
                    "steps": [{"name": "Bounded Host result return (request id correlated)",
                               "conclusion": "failure"}]}]}
            return {"head_sha": cp["source_sha"], "status": "completed", "conclusion": "failure"}
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory, "artifact")
            assemble([{"request_id": rid, "stream": name, "offset": 0,
                       "next_offset": len(data), "total_chars": len(data),
                       "complete": True, "sha256": meta[name]["sha256"], "data": data}
                      for name, data in texts.items()], target)
            pending = resume(cp, api=api)
            self.assertEqual(pending["observation"], "CORRELATED_HOST_OPERATION_FAILED")
            self.assertEqual(pending["next_action"], "RECOVER_HOST_LEDGER_PAYLOAD")
            calls.clear()
            result = resume(cp, api=api, host_output_zip=target / "output.zip")
            self.assertEqual(len(calls), 2)
            self.assertIn("/jobs?", calls[1])
            self.assertEqual(result["readback_conclusion"], "failure")
            self.assertEqual(result["observation"], "CORRELATED_HOST_OPERATION_FAILED")
            self.assertEqual(result["next_action"], "INSPECT_CORRELATED_HOST_FAILURE_AND_REPLAN")
            self.assertTrue(result["verified_host_output"]["output_complete"])
            self.assertEqual(result["verified_host_output"]["streams"]["stderr"]["sha256"],
                             meta["stderr"]["sha256"])
            with self.assertRaisesRegex(ValueError, "HOST_OUTPUT_MANIFEST_MISMATCH"):
                resume({**cp, "stream_metadata": {**meta, "stderr": {
                    **meta["stderr"], "sha256": "0" * 64}}},
                    api=api, host_output_zip=target / "output.zip")

    def test_failed_private_output_requires_exact_failed_host_job_before_recovery(self):
        cp = {**self.private_checkpoint(), "observation": "HOST_OPERATION_FAILED", "exit_code": 1}
        calls = []
        @contextmanager
        def recover(run_id, request_id, expected, *, run=None):
            self.assertEqual(calls, ["run", "jobs"])
            self.assertEqual((run_id, request_id, expected), (None, cp["request_id"], cp["stream_metadata"]))
            calls.append("private-output")
            yield Path("private"), {"request_id": request_id, "streams": expected,
                    "output_complete": True, "repository": "seigo-gace/TGserver",
                    "run_id": 456, "artifact_id": 789, "source_sha": "d" * 40}
        def api(path, step="Bounded Host result return (request id correlated)"):
            if "/jobs?" in path:
                calls.append("jobs")
                return {"total_count": 1, "jobs": [{"id": 400, "name": "live-dogfood",
                    "steps": [{"name": step, "conclusion": "failure"}]}]}
            calls.append("run")
            return {"head_sha": cp["source_sha"], "status": "completed", "conclusion": "failure"}
        with patch.object(continuation, "private_host_output", recover):
            result = resume(cp, api=api, recover_private_output=True)
        self.assertEqual(calls, ["run", "jobs", "private-output"])
        self.assertEqual(result["next_action"], "INSPECT_CORRELATED_HOST_FAILURE_AND_REPLAN")
        self.assertEqual(result["observation"], "CORRELATED_HOST_OPERATION_FAILED")
        self.assertEqual(result["private_output_artifact"]["artifact_id"], 789)
        with patch.object(continuation, "private_host_output") as blocked:
            for bad, step, error in (
                ({}, "Unrelated CI test", "HOST_OUTPUT_RUN_NOT_SUCCESS"),
                ({"result_verified": False}, "Bounded Host result return (request id correlated)",
                 "HOST_OUTPUT_RUN_NOT_SUCCESS"),
                ({"source_truncated": True}, "Bounded Host result return (request id correlated)",
                 "OUTPUT_VERIFICATION_STATE_INVALID"),
                ({"command_id": "dev.job"}, "Bounded Host result return (request id correlated)",
                 "OUTPUT_VERIFICATION_STATE_INVALID"),
            ):
                with self.subTest(bad=bad, step=step), self.assertRaisesRegex(ValueError, error):
                    resume({**cp, **bad}, api=lambda p: api(p, step),
                           recover_private_output=True)
            blocked.assert_not_called()

    def test_real_context_mismatch_rechecks_fresh_run_and_targets_pr_replan(self):
        checkpoint = {**BASE, "observation": "HOST_SOURCE_CONTEXT_STALE",
                      "exit_code": 74, "result_verified": True,
                      "diagnostic_hint": "CHAT_SOURCE_SHA_MISMATCH"}
        calls = []
        def api(path):
            calls.append(path)
            if "/jobs?" in path:
                return {"total_count": 1, "jobs": [{"id": 400, "name": "live-dogfood", "steps": [
                    {"name": "Bounded Host result return (request id correlated)",
                     "conclusion": "failure"}]}]}
            return {"head_sha": BASE["source_sha"], "status": "completed",
                    "conclusion": "failure"}
        result = resume(checkpoint, api=api)
        self.assertEqual(result["observation"], "CORRELATED_SOURCE_CONTEXT_STALE")
        self.assertEqual(result["next_action"], "REFRESH_TARGET_PR_HEAD_AND_REPLAN_EXISTING_WORKTREE")
        self.assertEqual(len(calls), 2)
        # A generic unrelated Actions failure cannot be a source-context root cause.
        result2 = resume(checkpoint, api=lambda p: (
            {"total_count": 1, "jobs": [{"id": 400, "name": "live-dogfood", "steps": [
                {"name": "Unrelated CI test", "conclusion": "failure"}]}]}
            if "/jobs?" in p else {"head_sha": BASE["source_sha"], "status": "completed",
                                     "conclusion": "failure"}))
        self.assertEqual(result2["observation"], "RUN_FAILED_OR_INCOMPLETE")


    def test_checkpoint_mismatched_source_hint_and_exit_never_replans_pr(self):
        def api(path):
            if "/jobs?" in path:
                return {"total_count": 1, "jobs": [{"id": 400, "name": "live-dogfood", "steps": [
                    {"name": "Bounded Host result return (request id correlated)",
                     "conclusion": "failure"}]}]}
            return {"head_sha": BASE["source_sha"], "status": "completed",
                    "conclusion": "failure"}
        cases = [
            ("HOST_SOURCE_CONTEXT_STALE", 70, "CHAT_SOURCE_WORKDIR_MISSING"),
            ("HOST_SOURCE_CONTEXT_STALE", 74, "CHAT_SOURCE_WORKDIR_MISSING"),
            ("HOST_SOURCE_CONTEXT_INVALID", 74, "CHAT_SOURCE_SHA_MISMATCH"),
            ("HOST_SOURCE_CONTEXT_INVALID", 76, "CHAT_SOURCE_SHA_MISMATCH"),
        ]
        for observation, exit_code, hint in cases:
            with self.subTest(observation=observation, exit_code=exit_code):
                cp = {**BASE, "observation": observation, "exit_code": exit_code,
                      "diagnostic_hint": hint}
                result = resume(cp, api=api)
                self.assertEqual(result["observation"], "RUN_FAILED_OR_INCOMPLETE")
                self.assertEqual(result["next_action"], "READ_RUN_FAILURE_LOGS")
        valid = {**BASE, "observation": "HOST_SOURCE_CONTEXT_INVALID",
                 "exit_code": 76, "diagnostic_hint": "CHAT_SOURCE_DIRTY_WORKTREE"}
        actual = resume(valid, api=api)
        self.assertEqual(actual["observation"], "CORRELATED_SOURCE_CONTEXT_INVALID")
        self.assertEqual(actual["next_action"], "CHECK_TARGET_WORKTREE_AND_REQUIRED_FILES")

    def test_correlated_absent_host_receipt_points_at_existing_delivery(self):
        checkpoint = {**BASE, "observation": "HOST_RESULT_NOT_RETURNED",
                      "result_verified": False, "exit_code": None}
        def api(path):
            if "/jobs?" in path:
                return {"total_count": 1, "jobs": [{"id": 99, "name": "live-dogfood", "steps": [
                    {"name": "Bounded Host result return (request id correlated)",
                     "conclusion": "failure"}]}]}
            return {"head_sha": BASE["source_sha"], "status": "completed",
                    "conclusion": "failure"}
        result = resume(checkpoint, api=api)
        self.assertEqual(result["observation"], "CORRELATED_HOST_RESULT_MISSING")
        self.assertEqual(result["next_action"], "TRACE_ORIGINAL_REQUEST_AND_RESULT_SINK")

    def test_other_failing_step_must_not_be_called_host_failure(self):
        checkpoint = {**BASE, "observation": "HOST_OPERATION_FAILED",
                      "exit_code": 42, "result_verified": True}
        def api(path):
            if "/jobs?" in path:
                return {"total_count": 1, "jobs": [{"id": 99, "name": "live-dogfood", "steps": [
                    {"name": "Unrelated PR CI", "conclusion": "failure"}]}]}
            return {"head_sha": BASE["source_sha"], "status": "completed",
                    "conclusion": "failure"}
        self.assertEqual(resume(checkpoint, api=api)["observation"],
                         "RUN_FAILED_OR_INCOMPLETE")

    def test_incomplete_failed_job_collection_does_not_claim_correlated_cause(self):
        checkpoint = {**BASE, "observation": "HOST_OPERATION_FAILED",
                      "exit_code": 42, "result_verified": True}
        def api(path):
            if "/jobs?" in path:
                return {"total_count": 2, "jobs": [] if "&page=2" in path else [
                    {"id": 1, "name": "live-dogfood", "steps": []}]}
            return {"head_sha": BASE["source_sha"], "status": "completed",
                    "conclusion": "failure"}
        with self.assertRaisesRegex(ValueError, "GITHUB_LIST_INCOMPLETE"):
            resume(checkpoint, api=api)

    def test_failed_run_recovers_correlated_host_step_from_second_job_page(self):
        cp = {**BASE, "observation": "HOST_OPERATION_FAILED", "exit_code": 43}
        calls = []
        def api(path):
            calls.append(path)
            if "/jobs?" in path:
                jobs = ([{"id": 101, "name": "live-dogfood", "steps": [
                    {"name": "Bounded Host result return (request id correlated)",
                     "conclusion": "failure"}]}] if "&page=2" in path else [
                    {"id": i, "name": "matrix-" + str(i), "steps": []}
                    for i in range(1, 101)])
                return {"total_count": 101, "jobs": jobs}
            return {"head_sha": BASE["source_sha"],
                    "status": "completed", "conclusion": "failure"}
        result = resume(cp, api=api)
        self.assertEqual(result["observation"], "CORRELATED_HOST_OPERATION_FAILED")
        self.assertEqual(result["next_action"], "INSPECT_CORRELATED_HOST_FAILURE_AND_REPLAN")
        self.assertEqual(len(calls), 3)
        self.assertTrue(calls[2].endswith("/jobs?per_page=100&page=2"))

    def test_unrelated_job_cannot_spoof_host_failure_step(self):
        cp = {**BASE, "observation": "HOST_OPERATION_FAILED", "exit_code": 43}
        def api(path):
            if "/jobs?" in path:
                return {"total_count": 2, "jobs": [
                    {"id": 1, "name": "unrelated-matrix", "steps": [
                        {"name": "Bounded Host result return (request id correlated)",
                         "conclusion": "failure"}]},
                    {"id": 2, "name": "live-dogfood", "steps": [
                        {"name": "Bounded Host result return (request id correlated)",
                         "conclusion": "success"}]}]}
            return {"head_sha": BASE["source_sha"],
                    "status": "completed", "conclusion": "failure"}
        self.assertEqual(resume(cp, api=api)["observation"], "RUN_FAILED_OR_INCOMPLETE")

    def test_ambiguous_duplicate_live_host_job_cannot_classify_failure(self):
        cp = {**BASE, "observation": "HOST_OPERATION_FAILED", "exit_code": 43}
        def api(path):
            if "/jobs?" in path:
                return {"total_count": 2, "jobs": [
                    {"id": i, "name": "live-dogfood", "steps": [
                        {"name": "Bounded Host result return (request id correlated)",
                         "conclusion": "failure"}]}
                    for i in (1, 2)]}
            return {"head_sha": BASE["source_sha"],
                    "status": "completed", "conclusion": "failure"}
        self.assertEqual(resume(cp, api=api)["observation"], "RUN_FAILED_OR_INCOMPLETE")

    def test_repeated_failed_job_id_between_pages_denied(self):
        cp = {**BASE, "observation": "HOST_OPERATION_FAILED", "exit_code": 43}
        def api(path):
            if "/jobs?" in path:
                return {"total_count": 101, "jobs": [
                    {"id": 100 if "&page=2" in path else i, "name": "live-dogfood",
                     "steps": []} for i in ([101] if "&page=2" in path
                                            else range(1, 101))]}
            return {"head_sha": BASE["source_sha"],
                    "status": "completed", "conclusion": "failure"}
        with self.assertRaisesRegex(ValueError, "GITHUB_LIST_ID_INVALID_OR_DUPLICATE"):
            resume(cp, api=api)

    def test_unverified_host_mismatch_cannot_override_actions_failure(self):
        checkpoint = {**BASE, "observation": "HOST_SOURCE_SHA_MISMATCH",
            "expected_sha": "a" * 40, "host_sha": "c" * 40,
            "exit_code": 1, "result_verified": False}
        result = resume(checkpoint, api=lambda path: {
            "head_sha": "b" * 40, "status": "completed", "conclusion": "failure"})
        self.assertEqual(result["next_action"], "READ_RUN_FAILURE_LOGS")

class OptionalNotionFailureTests(unittest.TestCase):
    PAGE = "https://app.notion.com/p/example"

    def invoke(self, payload, page_url=None, reader=None):
        observed = {"verified_host_output": None, "next_action": "READ_RUN_FAILURE_LOGS",
                    "readback_status": "VERIFIED", "completion_verified": False}
        with tempfile.TemporaryDirectory() as directory:
            cp, notes = Path(directory) / "checkpoint.json", Path(directory) / "notion.json"
            cp.write_text(json.dumps(BASE))
            notes.write_text(json.dumps(payload))
            argv = ["continuation", "--checkpoint-json", str(cp), "--notion-context-json", str(notes)]
            if page_url:
                argv.extend(["--notion-page-url", page_url])
            output = io.StringIO()
            with patch("sys.argv", argv), patch.object(continuation, "resume", return_value=observed), \
                    patch("scripts.chat_notion_cu_context.readback_issue") as current, redirect_stdout(output):
                if isinstance(reader, Exception):
                    current.side_effect = reader
                else:
                    current.return_value = reader or {"url": BASE["cu_issue_url"], "state": "open"}
                continuation.main()
            result = json.loads(output.getvalue())
            self.assertEqual(result["continuation"], observed)
            return result, current.call_count

    def test_rejected_notion_keeps_verified_next_action_without_retry(self):
        result, calls = self.invoke({"isError": True, "error": "private-error-body"})
        context = result["notion_context"]
        self.assertEqual(context["failure_class"], "NOTION_TOOL_REJECTED")
        self.assertEqual(context["records"], [])
        self.assertFalse(context["automatic_retry"])
        self.assertEqual(calls, 0)
        self.assertNotIn("private-error-body", json.dumps(result))

    def test_wrong_page_cannot_block_or_become_decision(self):
        result, _ = self.invoke({"text": '<page url="https://app.notion.com/p/other"><content>'+BASE["cu_issue_url"]+'</content>'}, self.PAGE)
        self.assertEqual(result["notion_context"]["failure_class"], "PAGE_SOURCE_MISMATCH")
        self.assertEqual(result["notion_context"]["count"], 0)

    def test_readback_failure_is_not_printed_as_success_or_raw_error(self):
        result, calls = self.invoke([], reader=OSError("private-error-body"))
        self.assertEqual(result["notion_context"]["state"], "UNAVAILABLE")
        self.assertEqual(calls, 1)
        self.assertNotIn("private-error-body", json.dumps(result))

    def test_actual_wrapped_page_augments_without_overriding_continuation(self):
        raw = '<page url="'+self.PAGE+'"><content>'+BASE["cu_issue_url"]+'</content></page>'
        result, calls = self.invoke({"content": [{"type": "text", "text": json.dumps({"text": raw})}]}, self.PAGE)
        self.assertEqual(result["notion_context"]["count"], 1)
        self.assertEqual(result["notion_context"]["records"][0]["state"], "UNKNOWN")
        self.assertEqual(calls, 1)


class DiagnosticReasoningTests(unittest.TestCase):
    def test_repeated_hypothesis_is_not_proven_cause(self):
        context = {"symptom": "Actions run missing", "hypotheses": [
            {"id": "token_recursion", "previous_attempt_failed": True,
             "evidence_url": "https://github.com/G-ACE-inc/server-core/issues/40"}]}
        result = assess_diagnostic_context(context, {"next_action": "READ_RUN_FAILURE_LOGS"})
        self.assertEqual(result["hypotheses"][0]["status"], "REVIEW_BEFORE_REPEAT")
        self.assertFalse(result["causal_claim_verified"])
        self.assertEqual(result["observed_action"], "READ_RUN_FAILURE_LOGS")

    def test_unsubstantiated_theory_stays_hypothesis(self):
        result = assess_diagnostic_context(
            {"symptom": "missing", "hypotheses": [{"id": "suspected_token"}]}, {})
        self.assertEqual(result["hypotheses"][0]["status"], "HYPOTHESIS_ONLY")

    def test_invalid_evidence_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "DIAGNOSTIC_EVIDENCE_URL_INVALID"):
            assess_diagnostic_context({"symptom": "missing", "hypotheses": [
                {"id": "guess", "evidence_url": "https://example.com/fake"}]}, {})


class PendingResumeTests(unittest.TestCase):
    scope = {"current":BASE["cu_issue_url"], "intent":"CU40 current approved scope"}

    def state(self, action="collect result", identifier=123, original=False):
        return {
            "scope": dict(self.scope), "phase": "FAILURE", "failed_step": "previous dependency",
            "failure_evidence": "observed dependency failure",
            "independent_actions": [action, "verify other"],
            "completed_actions": [],
            "remaining_actions": ([action] if original else []) + ["original acceptance"],
            "pending_actions": {action: identifier},
        }

    def legacy_state(self, *args, **kwargs):
        state = self.state(*args, **kwargs)
        del state["scope"]
        return state

    def bind(self, state, goal):
        from scripts.github_project_chat_turn_gate import pending_binding
        state["pending_bindings"] = {name: pending_binding(goal, name, identifier)
                                     for name, identifier in state["pending_actions"].items()}
        return state

    def readback(self, status="completed", conclusion="success"):
        calls = []
        def api(path):
            calls.append(path)
            self.assertEqual(path, "repos/G-ACE-inc/server-core/actions/runs/123")
            return {"head_sha": BASE["source_sha"], "status": status, "conclusion": conclusion}
        return api, calls

    def verified_result(self, state, goal=None):
        expected = {name: {"bytes": 0, "chars": 0, "sha256": hashlib.sha256(b"").hexdigest()}
                    for name in ("stdout", "stderr")}
        cp = {**BASE, "observation": "HOST_LEDGER_RECOVERY_REQUIRED",
              "exit_code": 0, "command_id": "host.command", "stream_metadata": expected}
        api, calls = self.readback()
        @contextmanager
        def recover(run_id, request_id, metadata, *, run=None):
            self.assertEqual((run_id, request_id, metadata), (456, BASE["request_id"], expected))
            self.assertEqual(len(calls), 1)
            yield Path("test-only"), {"request_id": request_id, "streams": metadata,
                "output_complete": True, "repository": "seigo-gace/TGserver",
                "run_id": 456, "artifact_id": 789, "source_sha": "d" * 40}
        with patch.object(continuation, "private_host_output", recover):
            return resume(cp, api=api, private_output_run_id=456, turn_state=state, goal=goal)

    def goal(self):
        def op(requirements, deps, resources):
            return dict(requirements=requirements, depends_on=deps, resources=resources,
                        owner_current=self.scope["current"], intent=self.scope["intent"], effect="observe")
        return {"scope":dict(self.scope), "objective":"Complete actual product acceptance",
                "requirements":{"runtime":{"status":"MISSING"},
                                "independent":{"status":"MISSING"}},
                "actions":{
                    "collect result":op([], [], ["host"]),
                    "original acceptance":op(["runtime"], ["collect result"], ["runtime"]),
                    "verify other":op(["independent"], [], ["source"])}}

    def test_goal_resume_polls_existing_id_and_refills_ready_work(self):
        state = self.bind(self.state(), self.goal())
        api, calls = self.readback("in_progress", None)
        result = resume(BASE, api=api, turn_state=state, goal=self.goal())
        integrated = result["pending_reconciliation"]
        self.assertEqual(integrated["next_tool_action"], "verify other")
        self.assertEqual(integrated["goal_plan"]["ready_actions"], ["verify other"])
        self.assertEqual(integrated["goal_plan"]["progress"], "VERIFIED_WAIT")
        self.assertEqual(integrated["goal_plan"]["missing_requirements"], ["runtime","independent"])
        self.assertEqual(integrated["turn_state"], state)
        self.assertEqual(len(calls), 1)

    def test_goal_resume_reuses_verified_recovery_and_preserves_full_acceptance(self):
        state = self.bind(self.state(identifier=BASE["request_id"]), self.goal())
        integrated = self.verified_result(state, goal=self.goal())["pending_reconciliation"]
        self.assertEqual(integrated["settlement"], "RECOVERY_COMPLETED")
        self.assertEqual(integrated["goal_plan"]["ready_actions"], ["original acceptance","verify other"])
        self.assertEqual(integrated["next_tool_action"], "original acceptance")
        self.assertEqual(integrated["goal_plan"]["missing_requirements"], ["runtime","independent"])
        self.assertNotIn("mission_acceptance_verified", integrated["turn_state"])

    def test_resume_reopens_only_affected_completed_observation(self):
        state, goal = self.state(identifier=BASE["request_id"]), self.goal()
        state["completed_actions"] = ["verify other"]
        goal["requirements"]["independent"] = dict(status="VERIFIED", evidence="old test",
            revision="a", target_revision="b", dependency_paths=["tests/other/"])
        goal["revision_changes"] = {"a": dict(target_revision="b", evidence="actual diff",
                                                paths=["tests/other/check.py"])}
        self.bind(state, goal)
        integrated = self.verified_result(state, goal=goal)["pending_reconciliation"]
        plan = integrated["goal_plan"]
        self.assertEqual(integrated["settlement"], "RECOVERY_COMPLETED")
        self.assertEqual(plan["reopen_completed_actions"], ["verify other"])
        self.assertIn("verify other", plan["ready_actions"])
        self.assertIn("verify other", plan["dispatch_bindings"])
        self.assertEqual(integrated["turn_state"]["completed_actions"], ["collect result"])
        self.assertIn("verify other", state["completed_actions"])
        self.assertIn("independent", plan["missing_requirements"])
        self.assertEqual(integrated["next_tool_action"], plan["ready_actions"][0])

    def test_goal_progress_uses_correlated_recovery_not_request_identity(self):
        state = self.state(identifier=BASE["request_id"])
        goal = self.goal()
        goal["previous"] = {"verified":[], "outcomes":{}}
        self.bind(state, goal)
        result = self.verified_result(state, goal=goal)["pending_reconciliation"]
        plan = result["goal_plan"]
        self.assertEqual(plan["progress"], "BLOCKER_RESOLVED")
        self.assertIn("RECOVERY_COMPLETED", plan["snapshot"]["outcomes"]["collect result"]["fingerprint"])
        self.assertNotIn("outcomes", goal)
        goal["previous"] = plan["snapshot"]
        result = self.verified_result(state, goal=goal)["pending_reconciliation"]
        self.assertEqual(result["goal_plan"]["progress"], "NO_PROGRESS")
        self.assertTrue(result["goal_plan"]["replan_needed"])

    def test_goal_projection_error_does_not_erase_readback(self):
        state = self.state()
        api, calls = self.readback("in_progress", None)
        integrated = resume(BASE, api=api, turn_state=state, goal={})["pending_reconciliation"]
        self.assertEqual(integrated["goal_plan_error"], "GOAL_OBJECTIVE_MISSING")
        self.assertEqual(integrated["next_tool_action"], "REPLAN_GOAL_ACTIONS")
        self.assertIsNone(integrated["next_independent_action"])
        self.assertEqual(integrated["receipt_next_action"], "POLL_EXISTING_RUN")
        self.assertEqual(len(calls), 1)

    def test_goal_does_not_replace_original_result_acceptance(self):
        state = self.bind(self.state(identifier=BASE["request_id"], original=True), self.goal())
        integrated = self.verified_result(state, goal=self.goal())["pending_reconciliation"]
        self.assertEqual(integrated["settlement"], "AWAIT_ACCEPTANCE")
        self.assertEqual(integrated["receipt_next_action"], "VERIFY_CU_ACCEPTANCE")
        self.assertEqual(integrated["next_tool_action"], "verify other")
        self.assertEqual(integrated["goal_plan"]["missing_requirements"], ["runtime","independent"])


    def test_verified_original_effect_releases_slot_and_refills_dependents(self):
        state, goal = self.state(identifier=BASE["request_id"], original=True), self.goal()
        # This is an original operation, not a recovery task.
        state["independent_actions"] = ["verify other"]
        self.bind(state, goal)
        verdict = {"kind":"EVIDENCE_VERIFIED", "fingerprint":"independently verified operation effect",
                   "method":"collect result", "condition":"unchanged",
                   "evidence":BASE["next_tool_target"], "revision":BASE["source_sha"]}
        goal["outcomes"] = {"collect result":verdict}
        result = self.verified_result(state, goal=goal)["pending_reconciliation"]
        self.assertEqual(result["settlement"], "EFFECT_VERIFIED")
        self.assertEqual(result["turn_state"]["pending_actions"], {})
        self.assertEqual(result["turn_state"]["pending_bindings"], {})
        self.assertEqual(result["turn_state"]["completed_actions"], ["collect result"])
        self.assertEqual(result["turn_state"]["remaining_actions"], state["remaining_actions"])
        self.assertEqual(result["goal_plan"]["ready_actions"], ["original acceptance", "verify other"])
        self.assertEqual(set(result["goal_plan"]["dispatch_bindings"]), {"original acceptance", "verify other"})
        self.assertEqual(result["goal_plan"]["snapshot"]["outcomes"]["collect result"], verdict)
        self.assertEqual(result["goal_plan"]["missing_requirements"], ["runtime","independent"])
        self.assertEqual(result["next_tool_action"], "original acceptance")
        self.assertNotIn("mission_acceptance_verified", result["turn_state"])

    def test_verified_effect_refill_preserves_other_inflight_binding(self):
        state, goal = self.state(identifier=BASE["request_id"], original=True), self.goal()
        state["pending_actions"]["verify other"] = 456
        state["independent_actions"].append("next independent")
        goal["actions"]["next independent"] = {
            **goal["actions"]["verify other"], "resources":["other-source"]}
        self.bind(state, goal)
        goal["outcomes"] = {"collect result":{
            "kind":"EVIDENCE_VERIFIED", "fingerprint":"verified actual effect",
            "method":"collect result", "condition":"unchanged",
            "evidence":BASE["next_tool_target"], "revision":BASE["source_sha"]}}
        result = self.verified_result(state, goal=goal)["pending_reconciliation"]
        self.assertEqual(result["settlement"], "EFFECT_VERIFIED")
        self.assertEqual(result["turn_state"]["pending_actions"], {"verify other":456})
        self.assertEqual(result["turn_state"]["pending_bindings"],
                         {"verify other":state["pending_bindings"]["verify other"]})
        self.assertEqual(result["goal_plan"]["ready_actions"],
                         ["original acceptance","next independent"])
        self.assertEqual(result["goal_plan"]["missing_requirements"], ["runtime","independent"])

    def test_unassessed_original_receipt_refills_without_claiming_effect(self):
        state, goal = self.state(identifier=BASE["request_id"], original=True), self.goal()
        self.bind(state, goal)
        result = self.verified_result(state, goal=goal)["pending_reconciliation"]
        self.assertEqual(result["settlement"], "AWAIT_ACCEPTANCE")
        self.assertEqual(result["receipt_next_action"], "VERIFY_CU_ACCEPTANCE")
        self.assertEqual(result["next_tool_action"], "verify other")
        self.assertEqual(result["goal_plan"]["ready_actions"], ["verify other"])
        self.assertEqual(result["turn_state"]["pending_actions"], state["pending_actions"])
        self.assertNotIn("collect result", result["goal_plan"]["snapshot"]["outcomes"])

    def test_positive_evaluation_requires_matching_current_effect_not_transport(self):
        for change in ({"revision":"e"*40}, {"method":"old method"},
                       {"condition":"old condition"}, {"evidence":"unverified string"},
                       {"fingerprint":"AWAIT_ACCEPTANCE:READY_FOR_ACCEPTANCE_VERIFICATION"}):
            with self.subTest(change=change):
                state, goal = self.state(identifier=BASE["request_id"], original=True), self.goal()
                self.bind(state, goal)
                verdict = {"kind":"EVIDENCE_VERIFIED", "fingerprint":"verified effect",
                           "method":"collect result", "condition":"unchanged",
                           "evidence":BASE["next_tool_target"], "revision":BASE["source_sha"]}
                verdict.update(change)
                goal["outcomes"] = {"collect result":verdict}
                result = self.verified_result(state, goal=goal)["pending_reconciliation"]
                self.assertEqual(result["settlement"], "AWAIT_ACCEPTANCE")
                self.assertEqual(result["turn_state"]["completed_actions"], [])
                self.assertEqual(result["turn_state"]["pending_actions"], state["pending_actions"])
                self.assertNotIn("collect result", result["goal_plan"]["snapshot"]["outcomes"])
                self.assertNotEqual(result["goal_plan"]["progress"], "EVIDENCE_VERIFIED")

    def test_verified_transport_does_not_override_current_failed_evaluation(self):
        for kind in ("FAILURE", "REGRESSION", "NO_PROGRESS"):
            for original in (True, False):
                with self.subTest(kind=kind, original=original):
                    state, goal = self.state(identifier=BASE["request_id"], original=original), self.goal()
                    self.bind(state, goal)
                    verdict = {"kind":kind, "fingerprint":"actual UI result missing",
                               "method":"collect result", "condition":"unchanged",
                               "evidence":BASE["next_tool_target"], "revision":BASE["source_sha"]}
                    goal["outcomes"] = {"collect result":verdict}
                    result = self.verified_result(state, goal=goal)["pending_reconciliation"]
                    self.assertEqual(result["settlement"], "REPAIR_REQUIRED")
                    self.assertEqual(result["turn_state"]["pending_actions"], {})
                    self.assertEqual(result["turn_state"]["completed_actions"], [])
                    self.assertEqual(result["turn_state"]["remaining_actions"], state["remaining_actions"])
                    self.assertEqual(result["goal_plan"]["snapshot"]["outcomes"]["collect result"], verdict)
                    self.assertIn("collect result", result["goal_plan"]["stalled_actions"])
                    self.assertEqual(result["goal_plan"]["missing_requirements"], ["runtime","independent"])
                    self.assertEqual(result["next_tool_action"], "verify other")
                    self.assertEqual(result["receipt_next_action"], "VERIFY_CU_ACCEPTANCE")
                    # Planner can select an actual changed repair method without replaying
                    # the old request or claiming the original requirement was accepted.
                    goal["previous"] = result["goal_plan"]["snapshot"]
                    goal["actions"]["collect result"]["method"] = "repair missing internal connection"
                    from scripts.github_project_chat_turn_gate import plan_goal_actions
                    repair = plan_goal_actions(result["turn_state"], goal)
                    self.assertIn("collect result", repair["ready_actions"])

    def test_changed_verified_strategy_refills_original_operation_after_failed_effect(self):
        state, goal = self.state(identifier=BASE["request_id"], original=True), self.goal()
        # The mapped operation is a concrete runtime-delivery strategy.
        item = goal["actions"]["collect result"]
        item["requirements"] = ["runtime"]
        item["method_choice"] = dict(unit="runtime connection", route="REUSE",
            basis="old adapter", evidence=BASE["next_tool_target"], revision=BASE["source_sha"])
        self.bind(state, goal)
        goal["outcomes"] = {"collect result": {
            "kind":"NO_PROGRESS", "fingerprint":"old adapter did not deliver",
            "method":"collect result", "condition":"unchanged",
            "evidence":BASE["next_tool_target"], "revision":BASE["source_sha"]}}
        result = self.verified_result(state, goal=goal)["pending_reconciliation"]
        self.assertEqual(result["settlement"], "REPAIR_REQUIRED")
        self.assertEqual(result["turn_state"]["pending_actions"], {})
        self.assertIn("collect result", result["goal_plan"]["stalled_actions"])
        self.assertEqual(result["next_tool_action"], "verify other")
        self.assertEqual(result["goal_plan"]["missing_requirements"], ["runtime", "independent"])
        goal["previous"] = result["goal_plan"]["snapshot"]
        del goal["outcomes"]
        item["method_choice"].update(basis="different verified adapter",
            evidence="new adapter readback", revision="new-source")
        from scripts.github_project_chat_turn_gate import plan_goal_actions
        repair = plan_goal_actions(result["turn_state"], goal)
        self.assertIn("collect result", repair["ready_actions"])
        self.assertIn("verify other", repair["ready_actions"])
        self.assertIn("collect result", repair["dispatch_bindings"])
        self.assertEqual(repair["missing_requirements"], ["runtime", "independent"])

    def test_uncorrelated_negative_receipt_verdict_never_poison_current_strategy(self):
        for kind in ("FAILURE", "REGRESSION", "NO_PROGRESS"):
            for mismatch in ({"revision":"e"*40}, {"method":"old method"},
                             {"condition":"old condition"}, {"evidence":""}):
                with self.subTest(kind=kind, mismatch=mismatch):
                    state, goal = self.state(identifier=BASE["request_id"], original=True), self.goal()
                    goal["actions"]["collect result"]["requirements"] = ["runtime"]
                    goal["actions"]["collect result"]["method_choice"] = dict(
                        unit="runtime connection", route="REUSE", basis="active adapter",
                        evidence=BASE["next_tool_target"], revision=BASE["source_sha"])
                    self.bind(state, goal)
                    verdict = {"kind":kind, "fingerprint":"uncorrelated negative result",
                               "method":"collect result", "condition":"unchanged",
                               "evidence":BASE["next_tool_target"], "revision":BASE["source_sha"]}
                    verdict.update(mismatch)
                    goal["outcomes"] = {"collect result":verdict}
                    result = self.verified_result(state, goal=goal)["pending_reconciliation"]
                    self.assertEqual(result["settlement"], "AWAIT_ACCEPTANCE")
                    self.assertEqual(result["turn_state"]["pending_actions"], state["pending_actions"])
                    self.assertEqual(result["next_tool_action"], "verify other")
                    snapshot = result["goal_plan"]["snapshot"]
                    self.assertNotIn("collect result", snapshot["outcomes"])
                    self.assertNotIn("collect result", snapshot["failed_methods"])
                    self.assertNotIn("collect result", result["goal_plan"]["stalled_actions"])
                    self.assertEqual(result["goal_plan"]["missing_requirements"], ["runtime", "independent"])

    def test_unsettled_receipt_does_not_import_effect_verdict(self):
        # A live Run or an incomplete output is not a terminal effect verdict.
        # Keep its exact pending binding and refill independent work, without
        # poisoning the method history before the original receipt is complete.
        for status, conclusion, settlement in (
                ("in_progress", None, "IN_FLIGHT"),
                ("completed", "success", "RESULT_UNRESOLVED")):
            for kind in ("EVIDENCE_VERIFIED", "FAILURE", "REGRESSION", "NO_PROGRESS"):
                for revision in (BASE["source_sha"], "e" * 40):
                    with self.subTest(status=status, kind=kind, revision=revision):
                        state = self.state(identifier=BASE["request_id"], original=True)
                        goal = self.goal()
                        goal["actions"]["collect result"]["requirements"] = ["runtime"]
                        self.bind(state, goal)
                        goal["outcomes"] = {"collect result": {
                            "kind":kind, "fingerprint":"unsettled effect verdict",
                            "method":"collect result", "condition":"unchanged",
                            "evidence":BASE["next_tool_target"], "revision":revision}}
                        api, calls = self.readback(status, conclusion)
                        result = resume(BASE, api=api, turn_state=state, goal=goal)["pending_reconciliation"]
                        self.assertEqual(result["settlement"], settlement)
                        self.assertEqual(result["turn_state"], state)
                        self.assertEqual(result["next_tool_action"], "verify other")
                        self.assertEqual(len(calls), 1)
                        plan = result["goal_plan"]
                        self.assertEqual(plan["missing_requirements"], ["runtime", "independent"])
                        self.assertNotIn("collect result", plan["snapshot"]["outcomes"])
                        self.assertNotIn("collect result", plan["snapshot"]["failed_methods"])
                        self.assertNotIn("collect result", plan["stalled_actions"])

    def test_old_or_unbound_evaluation_cannot_retire_current_receipt(self):
        for change in ({"revision":"e" * 40}, {"revision":"d" * 40}, {"method":"old method"},
                       {"condition":"old condition"}, {"evidence":""}):
            with self.subTest(change=change):
                state, goal = self.state(identifier=BASE["request_id"], original=True), self.goal()
                self.bind(state, goal)
                verdict = {"kind":"FAILURE", "fingerprint":"old or unsupported failure",
                           "method":"collect result", "condition":"unchanged",
                           "evidence":BASE["next_tool_target"], "revision":BASE["source_sha"]}
                verdict.update(change)
                goal["outcomes"] = {"collect result":verdict}
                result = self.verified_result(state, goal=goal)["pending_reconciliation"]
                self.assertEqual(result["settlement"], "AWAIT_ACCEPTANCE")
                self.assertEqual(result["turn_state"]["pending_actions"], state["pending_actions"])
                self.assertEqual(result["receipt_next_action"], "VERIFY_CU_ACCEPTANCE")
                self.assertEqual(result["next_tool_action"], "verify other")

    def test_running_run_keeps_id_and_refills_independent_work(self):
        state = self.state(original=True)
        before = json.dumps(state, sort_keys=True)
        api, calls = self.readback("in_progress", None)
        result = resume(BASE, api=api, turn_state=state)
        integrated = result["pending_reconciliation"]
        self.assertEqual(result["next_action"], "POLL_EXISTING_RUN")
        self.assertEqual(integrated["settlement"], "IN_FLIGHT")
        self.assertEqual(integrated["next_tool_action"], "REPLAN_GOAL_ACTIONS")
        self.assertIsNone(integrated["next_independent_action"])
        self.assertEqual(integrated["turn_state"], state)
        self.assertEqual(len(calls), 1)
        self.assertEqual(json.dumps(state, sort_keys=True), before)

    def test_running_run_without_independent_work_polls_same_id(self):
        state = self.legacy_state(original=True)
        state["independent_actions"] = ["collect result"]
        state["remaining_actions"] = ["collect result"]
        api, _ = self.readback("queued", None)
        integrated = resume(BASE, api=api, turn_state=state)["pending_reconciliation"]
        self.assertEqual(integrated["next_tool_action"], "POLL_EXISTING_RUN")
        self.assertIsNone(integrated["next_independent_action"])
        self.assertEqual(integrated["pending_id"], 123)

    def test_completed_run_alone_does_not_complete_host_or_backlog(self):
        state = self.legacy_state(identifier=BASE["request_id"], original=True)
        api, _ = self.readback()
        result = resume(BASE, api=api, turn_state=state)
        integrated = result["pending_reconciliation"]
        self.assertEqual(integrated["settlement"], "RESULT_UNRESOLVED")
        self.assertEqual(integrated["next_tool_action"], "RECOVER_HOST_LEDGER_PAYLOAD")
        self.assertIsNone(integrated["next_independent_action"])
        self.assertEqual(integrated["turn_state"], state)

    def test_verified_recovery_releases_binding_and_preserves_mission(self):
        state = self.legacy_state(identifier=BASE["request_id"])
        result = self.verified_result(state)
        integrated = result["pending_reconciliation"]
        updated = integrated["turn_state"]
        self.assertEqual(integrated["settlement"], "RECOVERY_COMPLETED")
        self.assertEqual(updated["pending_actions"], {})
        self.assertEqual(updated["completed_actions"], ["collect result"])
        self.assertEqual(updated["next_action_evidence"], BASE["next_tool_target"])
        self.assertEqual(updated["remaining_actions"], state["remaining_actions"])
        self.assertIsNone(integrated["next_independent_action"])
        self.assertEqual(integrated["next_tool_action"], "REPLAN_GOAL_ACTIONS")
        self.assertEqual(result["next_action"], "VERIFY_CU_ACCEPTANCE")
        self.assertNotIn("mission_acceptance_verified", updated)
        self.assertEqual(state["pending_actions"], {"collect result": BASE["request_id"]})

    def test_verified_recovery_refills_original_work(self):
        state = self.legacy_state()
        state["independent_actions"] = ["collect result"]
        integrated = self.verified_result(state)["pending_reconciliation"]
        self.assertEqual(integrated["settlement"], "RECOVERY_COMPLETED")
        self.assertEqual(integrated["next_tool_action"], "REPLAN_GOAL_ACTIONS")
        self.assertEqual(integrated["turn_state"]["remaining_actions"],
                         state["remaining_actions"])

    def test_verified_recovery_preserves_other_pending_result(self):
        state = self.legacy_state()
        state["pending_actions"].update({"verify other": 456,
                                         "original acceptance": 789})
        integrated = self.verified_result(state)["pending_reconciliation"]
        self.assertEqual(integrated["settlement"], "RECOVERY_COMPLETED")
        self.assertEqual(integrated["next_tool_action"], "RECOVER_PENDING_RESULTS")
        self.assertEqual(integrated["turn_state"]["pending_actions"],
                         {"verify other": 456, "original acceptance": 789})
        self.assertEqual(integrated["turn_state"]["remaining_actions"],
                         state["remaining_actions"])

    def test_verified_original_result_requires_actual_acceptance(self):
        state = self.legacy_state(original=True)
        integrated = self.verified_result(state)["pending_reconciliation"]
        self.assertEqual(integrated["settlement"], "AWAIT_ACCEPTANCE")
        self.assertEqual(integrated["turn_state"], state)
        self.assertEqual(integrated["next_tool_action"], "VERIFY_CU_ACCEPTANCE")

    def test_confirmed_failure_moves_to_scoped_block_and_keeps_repair(self):
        state = self.legacy_state(original=True)
        cp = {**BASE, "observation": "HOST_SOURCE_CONTEXT_STALE", "exit_code": 74,
              "diagnostic_hint": "CHAT_SOURCE_SHA_MISMATCH"}
        api, _ = self.readback(conclusion="failure")
        jobs = [{"name": "live-dogfood", "steps": [{
            "name": "Bounded Host result return (request id correlated)", "conclusion": "failure"}]}]
        with patch.object(continuation, "paginated_list", return_value=jobs):
            result = resume(cp, api=api, turn_state=state)
        integrated = result["pending_reconciliation"]
        updated = integrated["turn_state"]
        self.assertEqual(integrated["settlement"], "REPAIR_REQUIRED")
        self.assertEqual(updated["pending_actions"], {})
        self.assertIn(BASE["next_tool_target"], updated["blocked_actions"]["collect result"])
        self.assertIn(BASE["request_id"], updated["blocked_actions"]["collect result"])
        self.assertEqual(updated["remaining_actions"], state["remaining_actions"])
        self.assertIsNone(integrated["next_independent_action"])
        self.assertEqual(integrated["next_tool_action"], "REFRESH_TARGET_PR_HEAD_AND_REPLAN_EXISTING_WORKTREE")

    def test_scoped_receipt_failure_keeps_next_operational_action(self):
        # A receipt-specific investigation must remain actionable, but not
        # overwrite already selected independent work from the scoped Planner.
        for case in ("confirmed_stale", "unrelated_ci", "missing_payload"):
            with self.subTest(case=case):
                goal = self.goal()
                state = self.bind(self.state(original=True), goal)
                cp = dict(BASE)
                if case == "confirmed_stale":
                    cp.update(observation="HOST_SOURCE_CONTEXT_STALE", exit_code=74,
                              diagnostic_hint="CHAT_SOURCE_SHA_MISMATCH")
                elif case == "missing_payload":
                    cp.update(observation="HOST_LEDGER_RECOVERY_REQUIRED", exit_code=0)
                api, _ = self.readback(conclusion="success" if case == "missing_payload" else "failure")
                jobs = [{"name": "live-dogfood", "steps": [{
                    "name": "Bounded Host result return (request id correlated)",
                    "conclusion": "failure"}]}]
                with patch.object(continuation, "paginated_list", return_value=jobs):
                    result = resume(cp, api=api, turn_state=state, goal=goal)
                integrated = result["pending_reconciliation"]
                self.assertEqual(integrated["goal_plan"]["missing_requirements"],
                                 ["runtime", "independent"])
                self.assertEqual(integrated["next_independent_action"], "verify other")
                self.assertEqual(integrated["goal_plan"]["next_action"], "verify other")
                self.assertEqual(integrated["receipt_next_action"], {
                    "confirmed_stale": "REFRESH_TARGET_PR_HEAD_AND_REPLAN_EXISTING_WORKTREE",
                    "unrelated_ci": "READ_RUN_FAILURE_LOGS",
                    "missing_payload": "RECOVER_HOST_LEDGER_PAYLOAD"}[case])
                updated = integrated["turn_state"]
                self.assertEqual(updated["remaining_actions"], state["remaining_actions"])
                if case == "confirmed_stale":
                    self.assertEqual(integrated["settlement"], "REPAIR_REQUIRED")
                    self.assertEqual(updated["pending_actions"], {})
                    self.assertIn("collect result", updated["blocked_actions"])
                else:
                    self.assertEqual(integrated["settlement"], "RESULT_UNRESOLVED")
                    self.assertEqual(updated["pending_actions"], state["pending_actions"])
                    self.assertEqual(updated["pending_bindings"], state["pending_bindings"])
                self.assertEqual(integrated["next_tool_action"], "verify other")
                # With no independent ready operation, the original receipt
                # investigation is still the primary actionable advice.
                goal["actions"]["verify other"]["depends_on"] = ["original acceptance"]
                with patch.object(continuation, "paginated_list", return_value=jobs):
                    fallback = resume(cp, api=api, turn_state=state, goal=goal)["pending_reconciliation"]
                self.assertIsNone(fallback["next_independent_action"])
                self.assertEqual(fallback["next_tool_action"], integrated["receipt_next_action"])
                self.assertEqual(fallback["turn_state"], updated)

    def test_unrelated_failed_ci_does_not_release_unresolved_host(self):
        state = self.legacy_state(original=True)
        api, _ = self.readback(conclusion="failure")
        integrated = resume(BASE, api=api, turn_state=state)["pending_reconciliation"]
        self.assertEqual(integrated["settlement"], "RESULT_UNRESOLVED")
        self.assertEqual(integrated["turn_state"], state)
        self.assertEqual(integrated["next_tool_action"], "READ_RUN_FAILURE_LOGS")

    def test_wrong_or_ambiguous_pending_id_rejected_before_readback(self):
        for pending in ({"collect result": 999},
                        {"collect result": 123, "verify other": BASE["request_id"]},
                        {"collect result": True}):
            state = self.state()
            state["pending_actions"] = pending
            api, calls = self.readback()
            with self.assertRaisesRegex(ValueError, "PENDING_TURN_"):
                resume(BASE, api=api, turn_state=state)
            self.assertEqual(calls, [])

    def test_explicit_master_interrupt_is_not_overridden(self):
        state = self.state(original=True)
        state.update(phase="STOP", stop_reason="MASTER_INTERRUPT")
        api, calls = self.readback()
        with self.assertRaisesRegex(ValueError, "PENDING_TURN_MASTER_INTERRUPT"):
            resume(BASE, api=api, turn_state=state)
        self.assertEqual(calls, [])

    def test_stop_gate_cannot_replace_result_acceptance(self):
        state = self.legacy_state(original=True)
        state.update(phase="STOP", stop_reason="ALL_ACTIONS_BLOCKED",
                     stop_evidence=BASE["cu_issue_url"], same_cu_actions_reviewed=True,
                     runnable_actions_inventory_verified=True,
                     next_action_decision="NO_RUNNABLE_ACTIONS")
        state["independent_actions"] = ["collect result"]
        state["remaining_actions"] = ["collect result"]
        integrated = self.verified_result(state)["pending_reconciliation"]
        self.assertEqual(integrated["settlement"], "AWAIT_ACCEPTANCE")
        self.assertEqual(integrated["next_tool_action"], "VERIFY_CU_ACCEPTANCE")
        self.assertEqual(integrated["turn_state"], state)

    def test_legacy_resume_output_is_unchanged(self):
        api, calls = self.readback("in_progress", None)
        result = resume(BASE, api=api)
        self.assertNotIn("pending_reconciliation", result)
        self.assertEqual(result["next_action"], "POLL_EXISTING_RUN")
        self.assertEqual(len(calls), 1)

    def test_explicit_invalid_goal_cli_fails_and_preserves_actual_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            cp, st, gp, out = (Path(tmp) / name for name in ("cp.json", "state.json", "goal.json", "receipt.json"))
            cp.write_text(json.dumps(BASE), encoding="utf-8")
            state = self.state()
            st.write_text(json.dumps(state), encoding="utf-8")
            gp.write_text("{}", encoding="utf-8")
            api, calls = self.readback("in_progress", None)
            actual_resume = resume
            def invoke(*args, **kwargs):
                return actual_resume(*args, api=api, **kwargs)
            for discovery in (False, True):
                argv = (["--repository", BASE["repository"], "--discover-head-sha", BASE["source_sha"],
                         "--request-id", BASE["request_id"], "--cu-issue-url", BASE["cu_issue_url"]]
                        if discovery else ["--checkpoint-json", str(cp)])
                stdout = io.StringIO()
                with patch.object(continuation, "resume", side_effect=invoke), patch.object(
                        continuation, "discover_common_host_run", return_value={"run_id": BASE["run_id"], "source_sha": BASE["source_sha"]}), patch.object(
                        continuation, "restore", return_value={"source_sha": BASE["source_sha"]}), patch.object(
                        continuation, "continuation_checkpoint", return_value=BASE), redirect_stdout(stdout):
                    code = continuation.main(argv + ["--turn-state-json", str(st), "--goal-plan-json", str(gp), "--receipt-json", str(out)])
                self.assertEqual(code, 2)
                result = json.loads(stdout.getvalue())
                self.assertEqual(json.loads(out.read_text()), result)
                recovered = result["continuation"]
                self.assertEqual(recovered["pending_reconciliation"]["goal_plan_error"], "GOAL_OBJECTIVE_MISSING")
                self.assertEqual(recovered["pending_reconciliation"]["turn_state"], state)
                self.assertEqual(recovered["pending_reconciliation"]["next_tool_action"], "REPLAN_GOAL_ACTIONS")
                measured = recovered["receipt_measurement"]
                self.assertEqual(measured["github_api_calls"], 1)
                self.assertGreaterEqual(measured["elapsed_seconds"], 0)
                self.assertEqual(measured["scope"], "CORRELATED_RESUME_CALL_ONLY")
                for name in ("mission_elapsed_seconds", "mission_tool_roundtrips", "master_interventions", "model", "load_band", "cost"):
                    self.assertIsNone(measured[name])
            self.assertEqual(len(calls), 2)

    def test_cli_uses_existing_turn_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            checkpoint = Path(tmp) / "checkpoint.json"
            turn_state = Path(tmp) / "state.json"
            checkpoint.write_text(json.dumps(BASE), encoding="utf-8")
            turn_state.write_text(json.dumps(self.state(original=True)), encoding="utf-8")
            actual_resume = resume
            api, calls = self.readback("in_progress", None)
            def invoke(*args, **kwargs):
                return actual_resume(*args, api=api, **kwargs)
            output = io.StringIO()
            with patch.object(continuation, "resume", side_effect=invoke), patch(
                    "sys.argv", ["chat_cu_continuation.py", "--checkpoint-json", str(checkpoint),
                                 "--turn-state-json", str(turn_state)]), redirect_stdout(output):
                continuation.main()
            result = json.loads(output.getvalue())["continuation"]["pending_reconciliation"]
            self.assertEqual(result["next_tool_action"], "REPLAN_GOAL_ACTIONS")
            self.assertIsNone(result["next_independent_action"])
            self.assertEqual(len(calls), 1)

    def test_corrected_scope_preserves_old_pending_id_without_dispatch(self):
        state, goal = self.state(), self.goal()
        goal["scope"]["intent"] = "Master corrected scope"
        api, calls = self.readback("in_progress", None)
        result = resume(BASE, api=api, turn_state=state, goal=goal)["pending_reconciliation"]
        self.assertEqual(result["next_tool_action"], "REPLAN_GOAL_ACTIONS")
        self.assertEqual(result["goal_plan"]["ready_actions"], [])
        self.assertIsNone(result["next_independent_action"])
        self.assertEqual(result["turn_state"]["pending_actions"], state["pending_actions"])
        self.assertEqual(len(calls), 1)

    def test_other_cu_receipt_is_not_new_dispatch_target(self):
        state, goal = self.state(), self.goal()
        goal["scope"]["current"] = "https://github.com/seigo-gace/ai-core/issues/1"
        state["scope"] = dict(goal["scope"])
        for item in goal["actions"].values():
            item["owner_current"] = goal["scope"]["current"]
        api, calls = self.readback("in_progress", None)
        result = resume(BASE, api=api, turn_state=state, goal=goal)["pending_reconciliation"]
        self.assertEqual(result["next_tool_action"], "REPLAN_GOAL_ACTIONS")
        self.assertEqual(result["goal_plan"]["ready_actions"], [])
        self.assertEqual(result["receipt_next_action"], "POLL_EXISTING_RUN")
        self.assertEqual(len(calls), 1)

    def test_recovered_old_scope_is_evidence_only(self):
        state, goal = self.state(identifier=BASE["request_id"]), self.goal()
        self.bind(state, goal)
        goal["scope"]["intent"] = "corrected"
        state["scope"] = dict(goal["scope"])
        for item in goal["actions"].values():
            item["intent"] = goal["scope"]["intent"]
        result = self.verified_result(state, goal=goal)["pending_reconciliation"]
        self.assertTrue(result["receipt_only"])
        self.assertEqual(result["settlement"], "AWAIT_ACCEPTANCE")
        self.assertEqual(result["next_tool_action"], "REPLAN_GOAL_ACTIONS")
        self.assertIsNone(result["next_independent_action"])
        self.assertEqual(result["goal_plan"]["ready_actions"], [])
        self.assertEqual(result["goal_plan"]["progress"], "UNKNOWN")
        self.assertEqual(result["goal_plan"]["dispatch_bindings"], {})
        self.assertEqual(result["goal_plan"]["snapshot"]["outcomes"], {})
        self.assertEqual(result["turn_state"]["completed_actions"], [])
        self.assertEqual(result["turn_state"]["pending_actions"], {})
        self.assertEqual(result["turn_state"]["pending_bindings"], {})
        self.assertEqual(result["receipt_evidence"]["binding"], state["pending_bindings"]["collect result"])
        self.assertEqual(result["turn_state"]["remaining_actions"], state["remaining_actions"])

    def test_old_method_failure_does_not_poison_reused_action(self):
        state, goal = self.state(original=True), self.goal()
        self.bind(state, goal)
        goal["actions"]["collect result"]["method"] = "new method"
        cp = {**BASE, "observation":"HOST_SOURCE_CONTEXT_STALE", "exit_code":74,
              "diagnostic_hint":"CHAT_SOURCE_SHA_MISMATCH"}
        api, _ = self.readback(conclusion="failure")
        jobs = [{"name":"live-dogfood","steps":[{
            "name":"Bounded Host result return (request id correlated)","conclusion":"failure"}]}]
        with patch.object(continuation, "paginated_list", return_value=jobs):
            result = resume(cp, api=api, turn_state=state, goal=goal)["pending_reconciliation"]
        self.assertTrue(result["receipt_only"])
        self.assertEqual(result["settlement"], "REPAIR_REQUIRED")
        self.assertEqual(result["turn_state"].get("blocked_actions", {}), {})
        self.assertEqual(result["goal_plan"]["snapshot"]["failed_methods"], {})
        self.assertEqual(result["goal_plan"]["snapshot"]["outcomes"], {})
        self.assertEqual(result["turn_state"]["pending_actions"], {})
        self.assertEqual(result["next_tool_action"], "REPLAN_GOAL_ACTIONS")

    def test_unbound_legacy_result_is_not_current_goal_completion(self):
        state = self.state(identifier=BASE["request_id"])
        result = self.verified_result(state, goal=self.goal())["pending_reconciliation"]
        self.assertTrue(result["receipt_only"])
        self.assertEqual(result["turn_state"]["completed_actions"], [])
        self.assertEqual(result["goal_plan"]["snapshot"]["outcomes"], {})
        self.assertEqual(result["next_tool_action"], "REPLAN_GOAL_ACTIONS")

    def test_scoped_resume_without_goal_is_historical_only(self):
        for state in (self.state(identifier=BASE["request_id"]),
                      self.bind(self.state(identifier=BASE["request_id"]), self.goal())):
            result = self.verified_result(state)["pending_reconciliation"]
            self.assertTrue(result["receipt_only"])
            self.assertEqual(result["turn_state"]["completed_actions"], [])
            self.assertEqual(result["next_tool_action"], "REPLAN_GOAL_ACTIONS")
            self.assertEqual(result["turn_state"]["pending_actions"], {})

    def test_invalid_projection_cannot_settle_latest_completion(self):
        state = self.bind(self.state(identifier=BASE["request_id"]), self.goal())
        result = self.verified_result(state, goal={})["pending_reconciliation"]
        self.assertTrue(result["receipt_only"])
        self.assertEqual(result["turn_state"]["completed_actions"], [])
        self.assertEqual(result["next_tool_action"], "REPLAN_GOAL_ACTIONS")
        self.assertEqual(result["receipt_next_action"], "VERIFY_CU_ACCEPTANCE")

    def test_old_goal_receipt_must_not_complete_current_action(self):
        state, goal = self.state(identifier=BASE["request_id"]), self.goal()
        goal["scope"]["intent"] = "corrected goal"
        result = self.verified_result(state, goal=goal)["pending_reconciliation"]
        self.assertNotIn("collect result", result["turn_state"]["completed_actions"])
        self.assertNotIn("collect result", result["goal_plan"]["snapshot"]["outcomes"])
        self.assertNotEqual(result["goal_plan"]["progress"], "BLOCKER_RESOLVED")
        self.assertEqual(result["next_tool_action"], "REPLAN_GOAL_ACTIONS")



class OrdinaryCiArtifactRecoveryTests(unittest.TestCase):
    """A CI failure is diagnostic evidence, not a common Host receipt."""
    def setUp(self):
        import zipfile
        self.reader = __import__("scripts.chat_host_observation_gh_restore", fromlist=["verify_ci_failure_artifact"])
        self.repo, self.run_id, self.job_id, self.sha = "example/product", 123, 456, "a" * 40
        self.info = {"id":123, "head_sha":self.sha, "repository":{"id":9,"full_name":self.repo},
                     "status":"completed","conclusion":"failure","run_attempt":2}
        self.job = {"id":456,"run_id":123,"head_sha":self.sha,"run_attempt":2,
                    "status":"completed","conclusion":"failure",
                    "started_at":"2026-12-09T15:17:01Z","completed_at":"2026-12-09T15:18:26Z"}
        self.raw = ("test 日本語🙂\n" * 14000 + "AssertionError: false !== true\n").encode()
        self.buffer = io.BytesIO()
        with zipfile.ZipFile(self.buffer, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("verify.log", self.raw)
        self.zip_bytes = self.buffer.getvalue()
        self.artifact = {"id":789,"name":"verify-log-123","expired":False,
                         "created_at":"2026-12-09T15:18:22Z","updated_at":"2026-12-09T15:18:22Z",
                         "size_in_bytes":len(self.zip_bytes),
                         "digest":"sha256:"+hashlib.sha256(self.zip_bytes).hexdigest(),
                         "workflow_run":{"id":123,"head_sha":self.sha,"repository_id":9}}

    def verify(self, path, *, output=None, info=None, job=None, artifact=None):
        return self.reader.verify_ci_failure_artifact(
            self.repo, self.run_id, self.sha, self.job_id, "verify-log-123", "verify.log",
            self.info if info is None else info, self.job if job is None else job,
            self.artifact if artifact is None else artifact, path, output=output)

    def test_complete_failure_log_private_output_and_actual_digests(self):
        with tempfile.TemporaryDirectory() as d:
            archive, out = Path(d,"artifact.zip"), Path(d,"verify.log")
            archive.write_bytes(self.zip_bytes)
            proof = self.verify(archive, output=out)
            self.assertEqual(out.read_bytes(), self.raw)
            self.assertEqual(out.stat().st_mode & 0o777, 0o600)
            self.assertEqual(proof["log_sha256"], hashlib.sha256(self.raw).hexdigest())
            self.assertEqual(proof["log_chars"], len(self.raw.decode()))
            self.assertEqual(proof["log_bytes"], len(self.raw))
            self.assertTrue(proof["diagnostic_log_verified"])
            self.assertNotIn("mission_acceptance_verified", proof)
            with self.assertRaises(FileExistsError):
                self.verify(archive, output=out)
            self.assertEqual(out.read_bytes(), self.raw)

    def test_reject_wrong_attempt_old_artifact_expired_or_corrupt_without_output(self):
        with tempfile.TemporaryDirectory() as d:
            archive, out = Path(d,"artifact.zip"), Path(d,"verify.log")
            archive.write_bytes(self.zip_bytes)
            cases = [
                ({"info":{**self.info,"run_attempt":3}}, "CI_FAILURE_JOB_PROVENANCE_MISMATCH"),
                ({"artifact":{**self.artifact,"created_at":"2026-12-09T14:00:00Z"}},
                 "CI_ARTIFACT_OUTSIDE_FAILED_JOB"),
                ({"artifact":{**self.artifact,"expired":True}}, "CI_FAILURE_ARTIFACT_PROVENANCE_MISMATCH"),
                ({"artifact":{**self.artifact,"digest":"sha256:"+"0"*64}}, "CI_ARTIFACT_DIGEST_MISMATCH"),
                ({"job":{**self.job,"run_id":999}}, "CI_FAILURE_JOB_PROVENANCE_MISMATCH"),
                ({"artifact":{**self.artifact,"workflow_run":{**self.artifact["workflow_run"],"repository_id":8}}},
                 "CI_FAILURE_ARTIFACT_PROVENANCE_MISMATCH"),
            ]
            for kwargs, code in cases:
                with self.subTest(code=code), self.assertRaisesRegex(ValueError, code):
                    self.verify(archive, output=out, **kwargs)
                self.assertFalse(out.exists())

    def test_existing_gh_route_reads_only_correlated_failure_artifact(self):
        import subprocess
        calls = []
        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            path = cmd[2]
            if path.endswith("/zip"):
                kwargs["stdout"].write(self.zip_bytes)
                return subprocess.CompletedProcess(cmd, 0)
            if "/artifacts?" in path:
                value = {"total_count":1,"artifacts":[self.artifact]}
            elif path.endswith("/jobs/456"):
                value = self.job
            elif path.endswith("/runs/123"):
                value = self.info
            else:
                self.fail(path)
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(value))
        with tempfile.TemporaryDirectory() as d:
            out = Path(d,"verify.log")
            proof = self.reader.recover_ci_failure_artifact(
                self.repo, self.run_id, self.sha, self.job_id, self.artifact["name"],
                "verify.log", out, run=fake_run)
            self.assertEqual(out.read_bytes(), self.raw)
            self.assertEqual(proof["artifact_id"], 789)
            self.assertEqual([call[2] for call in calls], [
                "repos/example/product/actions/runs/123", "repos/example/product/actions/jobs/456",
                "repos/example/product/actions/runs/123/artifacts?per_page=100",
                "repos/example/product/actions/artifacts/789/zip"])
            self.assertTrue(all(call[:2]==["gh","api"] for call in calls))

    def test_reject_duplicate_artifact_before_download(self):
        import subprocess
        def fake_run(cmd, **kwargs):
            path = cmd[2]
            if "/artifacts?" in path:
                value = {"total_count":2,"artifacts":[self.artifact,{**self.artifact,"id":790}]}
            elif path.endswith("/jobs/456"):
                value = self.job
            elif path.endswith("/runs/123"):
                value = self.info
            else:
                self.fail("unexpected download")
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(value))
        with tempfile.TemporaryDirectory() as d:
            out = Path(d,"verify.log")
            with self.assertRaisesRegex(ValueError,"CI_ARTIFACT_UNAVAILABLE_OR_AMBIGUOUS"):
                self.reader.recover_ci_failure_artifact(
                    self.repo,self.run_id,self.sha,self.job_id,self.artifact["name"],"verify.log",
                    out,run=fake_run)
            self.assertFalse(out.exists())



class CU445NativeOriginalCallerTests(unittest.TestCase):
    def test_native_delivery_excludes_legacy_plan_and_measures_exchange(self):
        import subprocess
        goal = "g"
        identity = {"goal_identity": goal, "operation_id": "op", "action_digest": "d"}
        packet = {"action": "actual", "operation_id": "op", "candidate_identity": identity,
                  "stage": "RECOVER_ORIGINAL_HOST_RESULT", "host_request_id": BASE["request_id"]}
        cp = {**BASE, "cu_issue_url": continuation.CU445_CURRENT}
        proof = {"request_id": BASE["request_id"], "output_complete": True}
        calls = []
        def exchange(envelope, operation):
            calls.append(operation)
            if len(calls) == 1:
                return {"goal_identity": goal, "native_work": {"work": [packet], "progress_cursor": {}}}
            if len(calls) == 2:
                raise subprocess.TimeoutExpired(["cli"], 90)
            return {"goal_identity": goal, "snapshot_revision": 9,
                    "native_work": {"work": [{"action": "next"}], "returned_events": [
                        {"result": {"action": "actual", "operation_id": "op", "kind": "OBSERVED"}}]}}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            checkpoint = root / "checkpoint.json"
            checkpoint.write_text(json.dumps(cp))
            context = root / "context.json"
            context.write_text(json.dumps({"goal_identity": goal}))
            receipt = root / "receipt.json"
            turn, plan = root / "turn.json", root / "plan.json"
            turn.write_text("legacy state must not be loaded")
            plan.write_text("legacy plan must not be loaded")
            with patch.object(continuation, "resume", return_value={"cu_issue_url": continuation.CU445_CURRENT,
                    "request_id": BASE["request_id"], "source_sha": BASE["source_sha"],
                    "run_id": BASE["run_id"], "verified_host_output": proof,
                    "next_action": "VERIFY_CU_ACCEPTANCE"}) as recover, \
                 patch.object(continuation, "cu445_native_exchange", return_value=exchange), \
                 patch.object(continuation, "cu445_host_delivery_original", return_value=None), \
                 redirect_stdout(io.StringIO()) as printed:
                code = continuation.main(["--checkpoint-json", str(checkpoint), "--cu445-native-context", str(context),
                    "--receipt-json", str(receipt), "--turn-state-json", str(turn), "--goal-plan-json", str(plan)])
            self.assertEqual(code, 0)
            self.assertIsNone(recover.call_args.kwargs["turn_state"])
            self.assertIsNone(recover.call_args.kwargs["goal"])
            saved = json.loads(receipt.read_text())
            self.assertEqual(saved["continuation"]["work_authority"], "CU445_NATIVE_RUNTIME")
            self.assertTrue(saved["continuation"]["legacy_plan_not_used"])
            self.assertEqual(saved["continuation"]["next_action_scope"], "HOST_RECEIPT_ONLY")
            self.assertNotIn("pending_reconciliation", saved["continuation"])
            m = saved["cu445_native_delivery"]["receipt_measurement"]
            self.assertEqual(m["scope"], "NATIVE_ORIGINAL_DELIVERY_ONLY")
            self.assertEqual((m["native_status_calls"], m["native_resume_calls"]), (2, 1))
            self.assertGreaterEqual(m["elapsed_seconds"], 0)
            self.assertIsNone(m["mission_tool_roundtrips"])
            self.assertIsNone(m["master_interventions"])
            self.assertTrue(saved["cu445_native_delivery"]["submitted"])
            self.assertEqual(json.loads(printed.getvalue())["cu445_native_delivery"]["native_result"]["native_work"]["work"],
                             [{"action": "next"}])
            self.assertEqual(calls, ["status", "resume-existing", "status"])
            self.assertEqual(turn.read_text(), "legacy state must not be loaded")
            self.assertEqual(plan.read_text(), "legacy plan must not be loaded")

    def test_native_original_progress_sink_preserves_receipt_on_failure(self):
        goal = "g"
        cp = {**BASE, "cu_issue_url": continuation.CU445_CURRENT}
        native = {"goal_identity": goal, "snapshot_revision": 9,
                  "native_work": {"goal_identity": goal, "snapshot_revision": 9,
                                  "work": [{"action": "next"}], "returned_events": []}}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            checkpoint, context, receipt = (root / n for n in ("checkpoint.json", "context.json", "receipt.json"))
            checkpoint.write_text(json.dumps(cp))
            context.write_text(json.dumps({"goal_identity": goal}))
            args = ["--checkpoint-json", str(checkpoint), "--cu445-native-context", str(context),
                    "--receipt-json", str(receipt)]
            displayed = []
            def sink(work):
                self.assertTrue(json.loads(receipt.read_text())["cu445_native_delivery"]["submitted"])
                displayed.append(work["snapshot_revision"])
                work["work"].clear()
                raise TimeoutError("display unavailable")
            with patch.object(continuation, "resume", return_value={"cu_issue_url": continuation.CU445_CURRENT,
                    "verified_host_output": None, "next_action": "RECOVER_HOST_LEDGER_PAYLOAD"}), \
                 patch.object(continuation, "run_cu445_native_original",
                              return_value={"submitted": True, "native_result": native}) as execute, \
                 patch.object(continuation, "cu445_host_delivery_original", return_value=None), \
                 redirect_stdout(io.StringIO()) as printed:
                self.assertEqual(continuation.main(args, progress_sink=sink), 0)
                execute.assert_called_once()
            self.assertEqual(displayed, [9])
            returned = json.loads(printed.getvalue())["cu445_native_delivery"]["native_result"]
            self.assertEqual(returned["native_work"]["work"], [{"action": "next"}])
            self.assertEqual(returned["native_progress_delivery"],
                             {"state": "FAILED", "replayed": False, "snapshot_revision": 9})
            self.assertEqual(native["native_work"]["work"], [{"action": "next"}])

    def test_native_delivery_failure_keeps_original_without_legacy_plan(self):
        cp = {**BASE, "cu_issue_url": continuation.CU445_CURRENT}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            checkpoint, context, receipt = (root / n for n in ("checkpoint.json", "context.json", "receipt.json"))
            checkpoint.write_text(json.dumps(cp))
            context.write_text(json.dumps({"goal_identity": "g"}))
            args = ["--checkpoint-json", str(checkpoint), "--cu445-native-context", str(context),
                    "--receipt-json", str(receipt), "--goal-plan-json", str(root / "unread-legacy.json")]
            with patch.object(continuation, "resume", return_value={"cu_issue_url": continuation.CU445_CURRENT,
                    "verified_host_output": None, "next_action": "RECOVER_HOST_LEDGER_PAYLOAD"}) as recover, \
                 patch.object(continuation, "run_cu445_native_original", side_effect=ValueError("ADMISSION_DENIED")):
                with self.assertRaisesRegex(ValueError, "ADMISSION_DENIED"):
                    continuation.main(args)
                self.assertIsNone(recover.call_args.kwargs["goal"])
            saved = json.loads(receipt.read_text())
            self.assertTrue(saved["continuation"]["legacy_plan_not_used"])
            self.assertNotIn("cu445_native_delivery", saved)
            self.assertNotIn("pending_reconciliation", saved["continuation"])
            checkpoint.write_text(json.dumps(BASE))
            with patch.object(continuation, "resume") as recover:
                with self.assertRaisesRegex(ValueError, "CU445_CONTINUATION_SCOPE_MISMATCH"):
                    continuation.main(args)
                recover.assert_not_called()

    def test_original_delivery_uses_exact_existing_operation_and_no_replay(self):
        from scripts import chat_cu_continuation as continuation
        goal = "g"
        identity = {"goal_identity": goal, "operation_id": "op", "action_digest": "d"}
        packet = {"action": "actual", "operation_id": "op", "candidate_identity": identity,
                  "stage": "RECOVER_ORIGINAL_HOST_RESULT", "host_request_id": "req"}
        original = {"cu_issue_url": continuation.CU445_CURRENT, "request_id": "req",
                    "source_sha": "commit", "run_id": 12,
                    "verified_host_output": {"request_id": "req", "output_complete": True}}
        calls = []
        def exchange(envelope, operation):
            calls.append((operation, envelope))
            return {"goal_identity": goal, "snapshot_revision": len(calls),
                    "native_work": {"work": [packet] if len(calls)==1 else [], "progress_cursor": {},
                                    "returned_events": [] if len(calls)==1 else [{"result":{"action":"actual","operation_id":"op","kind":"OBSERVED"}}]}}
        out = continuation.deliver_cu445_native_original(original, goal, exchange)
        self.assertTrue(out["submitted"])
        self.assertEqual(calls[1], ("resume-existing", {"goal_identity": goal, "cursor": {},
            "candidates": {"actual": {**identity, "result": {"commit_sha": "commit", "run_id": 12}}}}))
        self.assertFalse(continuation.deliver_cu445_native_original(original, goal, exchange)["submitted"])
        self.assertEqual(len(calls), 3)

    def test_normal_original_reply_requires_exact_submission_evidence(self):
        goal="g"
        identity={"goal_identity":goal,"operation_id":"op","action_digest":"d"}
        packet={"action":"actual","operation_id":"op","candidate_identity":identity,
                "stage":"RECOVER_ORIGINAL_HOST_RESULT","host_request_id":"req"}
        original={"cu_issue_url":continuation.CU445_CURRENT,"request_id":"req",
                  "source_sha":"commit","run_id":12,
                  "verified_host_output":{"request_id":"req","output_complete":True}}
        initial={"goal_identity":goal,"native_work":{"work":[packet],"progress_cursor":{}}}
        terminal={"action":"actual","operation_id":"op","kind":"OBSERVED"}
        saved={"action":"actual","stage":"RECONCILE_EXISTING_CANDIDATE","candidate_identity":identity}
        for result,expected in (
            ({"native_work":{"work":[packet]}},False),
            ({"native_work":{"returned_events":[None,{"result":terminal}]}},True),
            ({"native_work":{"reconcile_candidates":[saved]}},True),
            ({"evidence_refs":[{**terminal,"operation_id":"other"}]},False),
        ):
            calls=[]
            def exchange(envelope,operation):
                calls.append(operation)
                return initial if len(calls)==1 else {"goal_identity":goal,**result}
            out=continuation.deliver_cu445_native_original(original,goal,exchange)
            self.assertEqual(out["submitted"],expected)
            self.assertEqual(calls,["status","resume-existing"])

    def test_original_timeout_ignores_unrelated_nonrecord_progress_rows(self):
        goal="g"
        identity={"goal_identity":goal,"operation_id":"op","action_digest":"d"}
        packet={"action":"actual","operation_id":"op","candidate_identity":identity,
                "stage":"RECOVER_ORIGINAL_HOST_RESULT","host_request_id":"req"}
        original={"cu_issue_url":continuation.CU445_CURRENT,"request_id":"req",
                  "source_sha":"commit","run_id":12,
                  "verified_host_output":{"request_id":"req","output_complete":True}}
        calls=[]
        def exchange(envelope,operation):
            calls.append(operation)
            if len(calls)==1:return {"goal_identity":goal,"native_work":{"work":[packet],"progress_cursor":{}}}
            if len(calls)==2:raise TimeoutError("lost")
            return {"goal_identity":goal,"native_work":{"returned_events":[None,{"result":{"action":"other","operation_id":"other","kind":"OBSERVED"}}],
                    "reconcile_candidates":[None,{"action":"actual","stage":"RECONCILE_EXISTING_CANDIDATE","candidate_identity":identity}]}}
        out=continuation.deliver_cu445_native_original(original,goal,exchange)
        self.assertTrue(out["submitted"])
        self.assertEqual(calls,["status","resume-existing","status"])

    def test_original_recovery_never_submits_without_request_identity(self):
        goal="g"
        identity={"goal_identity":goal,"operation_id":"op","action_digest":"d"}
        packet={"action":"actual","operation_id":"op","candidate_identity":identity,
                "stage":"RECOVER_ORIGINAL_HOST_RESULT"}
        original={"cu_issue_url":continuation.CU445_CURRENT,"source_sha":"commit","run_id":12,
                  "verified_host_output":{"output_complete":True}}
        for bad_id in (None,"",123):
            record={**original,"request_id":bad_id}
            calls=[]
            def exchange(envelope,operation):
                calls.append(operation)
                if operation!="status":self.fail("unbound original was submitted")
                return {"goal_identity":goal,"native_work":{"work":[packet],"progress_cursor":{}}}
            with self.assertRaisesRegex(ValueError,"CU445_ORIGINAL_IDENTITY_MISMATCH"):
                continuation.deliver_cu445_native_original(record,goal,exchange)
            self.assertNotIn("resume-existing",calls)

    def test_original_recovery_ignores_unrelated_initial_progress_rows(self):
        goal="g"
        identity={"goal_identity":goal,"operation_id":"op","action_digest":"d"}
        packet={"action":"actual","operation_id":"op","candidate_identity":identity,
                "stage":"RECOVER_ORIGINAL_HOST_RESULT","host_request_id":"req"}
        original={"cu_issue_url":continuation.CU445_CURRENT,"request_id":"req",
                  "source_sha":"commit","run_id":12,
                  "verified_host_output":{"request_id":"req","output_complete":True}}
        calls=[]
        def exchange(envelope,operation):
            calls.append(operation)
            if operation=="status":
                return {"goal_identity":goal,"native_work":{"work":[None,packet],"reconcile_candidates":[None],"progress_cursor":{}}}
            return {"goal_identity":goal,"evidence_refs":[{"action":"actual","operation_id":"op","kind":"OBSERVED"}]}
        self.assertTrue(continuation.deliver_cu445_native_original(original,goal,exchange)["submitted"])
        self.assertEqual(calls,["status","resume-existing"])

    def test_initial_original_submission_timeout_reads_exact_candidate_without_replay(self):
        import subprocess
        goal = "g"
        identity = {"goal_identity": goal, "operation_id": "op", "action_digest": "d"}
        packet = {"action": "actual", "operation_id": "op", "candidate_identity": identity,
                  "stage": "RECOVER_ORIGINAL_HOST_RESULT", "host_request_id": "req"}
        original = {"cu_issue_url": continuation.CU445_CURRENT, "request_id": "req",
                    "source_sha": "commit", "run_id": 12,
                    "verified_host_output": {"request_id": "req", "output_complete": True}}
        cursor = {"snapshot_revision": 3}
        initial = {"goal_identity": goal, "native_work": {"work": [packet], "progress_cursor": cursor}}
        terminal = {"action": "actual", "operation_id": "op", "kind": "OBSERVED"}
        saved = {"action": "actual", "stage": "RECONCILE_EXISTING_CANDIDATE", "candidate_identity": identity}
        next_work = [{"action": "next"}]
        for native, refs, submitted in (
            ({"work": next_work, "returned_events": [{"result": terminal}]}, [], True),
            ({"work": next_work}, [terminal], True),
            ({"work": [], "reconcile_candidates": [saved]}, [], True),
            ({"work": [packet], "returned_events": [{"result": None}]}, [], False),
            ({"work": [], "reconcile_candidates": [{**saved, "candidate_identity": {**identity, "operation_id": "different"}}]}, [], False),
        ):
            calls = []
            result = {"goal_identity": goal, "native_work": native, "evidence_refs": refs}
            def exchange(envelope, operation):
                calls.append((envelope, operation))
                if len(calls) == 1:
                    return initial
                if len(calls) == 2:
                    raise subprocess.TimeoutExpired(["cli"], 90)
                return result
            out = continuation.deliver_cu445_native_original(original, goal, exchange)
            self.assertEqual(out["submitted"], submitted)
            self.assertTrue(out["submission_response_lost"])
            self.assertIs(out["native_result"], result)
            self.assertEqual(calls[-1], ({"goal_identity": goal, "cursor": cursor}, "status"))
            self.assertEqual([op for _, op in calls], ["status", "resume-existing", "status"])

    def test_saved_original_reconnect_reconciles_exact_request_and_returns_next(self):
        from scripts import chat_cu_continuation as continuation
        from copy import deepcopy
        goal = "g"
        identity = {"goal_identity": goal, "operation_id": "op", "action_digest": "d"}
        packet = {"action": "actual", "stage": "RECONCILE_EXISTING_CANDIDATE",
                  "snapshot_revision": 7, "candidate_identity": identity}
        other = {**packet, "action": "other", "candidate_identity": {**identity, "operation_id": "other-op"}}
        original = {"cu_issue_url": continuation.CU445_CURRENT, "request_id": "req",
                    "source_sha": "commit", "run_id": 12,
                    "verified_host_output": {"request_id": "req", "output_complete": True}}
        initial = {"goal_identity": goal, "snapshot_revision": 7,
                   "pending_actions": {"actual": "op", "other": "other-op"},
                   "host_progress": {"actual": {"request_id": "req"}, "other": {"request_id": "other-req"}},
                   "native_work": {"snapshot_revision": 7, "work": [], "progress_cursor": {"rev": 7},
                                   "reconcile_candidates": [other, packet]}}
        next_work = {"action": "next", "operation_id": "next-op"}
        result = {"goal_identity": goal, "snapshot_revision": 8,
                  "pending_actions": {"other": "other-op", "next": "next-op"},
                  "evidence_refs": [{"action": "actual", "operation_id": "op", "kind": "OBSERVED"}],
                  "native_work": {"work": [next_work]}}
        for lose_response in (False, True):
            calls = []
            def exchange(envelope, operation):
                calls.append((operation, deepcopy(envelope)))
                if len(calls) == 1: return initial
                if len(calls) == 2 and lose_response: raise TimeoutError("response lost")
                return result
            out = continuation.deliver_cu445_native_original(original, goal, exchange)
            self.assertFalse(out["submitted"])
            self.assertTrue(out["reconciled"])
            self.assertEqual(out["native_result"]["native_work"]["work"], [next_work])
            self.assertEqual(calls[1], ("resume-existing", {"goal_identity": goal,
                "cursor": {"rev": 7}, "work_command": packet}))
            self.assertEqual(len(calls), 3 if lose_response else 2)
            if lose_response: self.assertEqual(calls[2], ("status", {"goal_identity": goal, "cursor": {"rev": 7}}))
        # Actual active-only replies can omit completed evidence_refs.
        # The same cursor's returned_events retains the terminal observation.
        terminal = result["evidence_refs"][0]
        for row, still_pending, reconciled in (
            (terminal, False, True),
            ({**terminal, "kind": "FAILED"}, False, True),
            ({**terminal, "operation_id": "other-op"}, False, False),
            ({**terminal, "kind": "UNKNOWN"}, False, False),
            (None, False, False),
            (terminal, True, False),
        ):
            projected = deepcopy(result)
            projected["evidence_refs"] = []
            projected["native_work"]["returned_events"] = [{"result": row}]
            if still_pending:
                projected["pending_actions"]["actual"] = "op"
            for lose_response in (False, True):
                calls = []
                def exchange(envelope, operation):
                    calls.append(operation)
                    if len(calls) == 1: return initial
                    if len(calls) == 2 and lose_response: raise TimeoutError("response lost")
                    return projected
                out = continuation.deliver_cu445_native_original(original, goal, exchange)
                self.assertFalse(out["submitted"])
                self.assertEqual(out["reconciled"], reconciled)
                self.assertEqual(out["native_result"]["native_work"]["work"], [next_work])
                self.assertEqual(calls, ["status", "resume-existing", "status"] if lose_response
                                 else ["status", "resume-existing"])
        bad = deepcopy(initial)
        bad["pending_actions"]["actual"] = "different-op"
        with self.assertRaisesRegex(ValueError, "CU445_ORIGINAL_IDENTITY_MISMATCH"):
            continuation.deliver_cu445_native_original(original, goal, lambda *_: bad)
        # An incomplete original or a different request must never reconcile.
        for incomplete in ({**original, "verified_host_output": {}}, {**original, "request_id": "missing"}):
            calls = []
            def read(envelope, operation):
                calls.append(operation); return initial
            out = continuation.deliver_cu445_native_original(incomplete, goal, read)
            self.assertFalse(out["submitted"])
            self.assertEqual(calls, ["status"])

    def test_original_delivery_stale_race_recovers_same_goal_without_replay(self):
        import subprocess
        goal = "g"
        identity = {"goal_identity": goal, "operation_id": "op", "action_digest": "d"}
        original = {"cu_issue_url": continuation.CU445_CURRENT, "request_id": "req",
                    "source_sha": "commit", "run_id": 12,
                    "verified_host_output": {"request_id": "req", "output_complete": True}}
        cursor = {"snapshot_revision": 7}
        packet = {"action": "actual", "stage": "RECOVER_ORIGINAL_HOST_RESULT",
                  "host_request_id": "req", "operation_id": "op", "candidate_identity": identity}
        saved = {"action": "actual", "stage": "RECONCILE_EXISTING_CANDIDATE",
                 "snapshot_revision": 7, "candidate_identity": identity}
        for is_saved in (False, True):
            initial = {"goal_identity": goal, "snapshot_revision": 7,
                       "pending_actions": {"actual": "op"},
                       "host_progress": {"actual": {"request_id": "req"}},
                       "native_work": {"snapshot_revision": 7, "progress_cursor": cursor,
                                       "work": [] if is_saved else [packet],
                                       "reconcile_candidates": [saved] if is_saved else []}}
            expected = "reconcile" if is_saved else "submit-current"
            for error, translated, recover in (
                ("STALE_REVISION", expected, True),
                ("CAS_CONFLICT", "resume-existing", True),
                ("OWNER_RUNTIME_ADMISSION_DENIED", expected, False),
                ("STALE_REVISION", "prepare-host", False),
            ):
                for observed in (False, True):
                    with self.subTest(saved=is_saved, error=error, translated=translated, observed=observed):
                        calls = []
                        result = {"goal_identity": goal, "snapshot_revision": 8,
                                  "pending_actions": {} if observed else {"actual": "op"},
                                  "native_work": {"work": [{"action": "next"}] if observed else [],
                                    "returned_events": [{"result": {"action": "actual",
                                        "operation_id": "op", "kind": "OBSERVED"}}] if observed else []}}
                        failure = subprocess.CalledProcessError(1, ["cli"], output=json.dumps(
                            {"operation": translated, "error": error, "verified_complete": False}))
                        def exchange(envelope, operation):
                            calls.append((envelope, operation))
                            if len(calls) == 1: return initial
                            if operation == "resume-existing": raise failure
                            return result
                        if recover:
                            out = continuation.deliver_cu445_native_original(original, goal, exchange)
                            self.assertEqual(out["reconciled" if is_saved else "submitted"], observed)
                            self.assertEqual(out["native_result"]["native_recovery"]["original_error"], error)
                            self.assertEqual(calls[-1], ({"goal_identity": goal, "cursor": cursor}, "status"))
                            self.assertEqual([op for _, op in calls], ["status", "resume-existing", "status"])
                        else:
                            with self.assertRaises(subprocess.CalledProcessError):
                                continuation.deliver_cu445_native_original(original, goal, exchange)
                            self.assertEqual([op for _, op in calls], ["status", "resume-existing"])

    def test_no_original_does_not_submit(self):
        from scripts import chat_cu_continuation as continuation
        def exchange(envelope, operation):
            self.assertEqual(operation, "status")
            return {"goal_identity": "g", "native_work": {"work": []}}
        self.assertFalse(continuation.deliver_cu445_native_original(
            {"cu_issue_url": continuation.CU445_CURRENT, "request_id": "req"}, "g", exchange)["submitted"])



    def test_delivery_producer_does_not_infer_original_without_verified_result(self):
        from scripts import chat_cu_continuation as continuation
        self.assertIsNone(continuation.cu445_host_delivery_original(
            {"continuation": {"cu_issue_url": continuation.CU445_CURRENT}, "checkpoint": {}},
            api=lambda path: self.fail("unverified original must not be read")))


    def test_native_caller_returns_actual_review_claim_and_submission_results(self):
        from scripts import chat_cu_continuation as continuation
        goal = "c" * 64
        context = {"goal_identity": goal}
        identity = {"goal_identity": goal, "operation_id": "op", "action_digest": "digest"}
        calls = []
        results = [
            {"goal_identity": goal, "native_work": {"continuation_review": {"gpt_review_packet": {"operation": "replan"}}}},
            {"goal_identity": goal, "native_work": {"work": [{"action": "real", "stage": "CLAIM_BEFORE_WORK"}]}},
            {"goal_identity": goal, "native_work": {"work": [{"action": "real", "stage": "EXECUTE_MAPPED_WORK", "candidate_identity": identity}]}},
            {"goal_identity": goal, "native_work": {"returned_events": [{"result": {"kind": "OBSERVED"}}], "work": [{"action": "next"}]}}
        ]
        def exchange(envelope, operation):
            calls.append((envelope, operation))
            return results[len(calls)-1]
        def connect(value):
            self.assertEqual(value, context)
            return exchange
        envelopes = [
            {"goal_identity": goal},
            {"goal_identity": goal, "work_command": {"operation": "replan", "proposal": {}}},
            {"goal_identity": goal, "work_command": {"action": "real", "stage": "CLAIM_BEFORE_WORK"}},
            {"goal_identity": goal, "candidates": {"real": {**identity, "result": {"source_revision": "actual"}}}}
        ]
        for index, envelope in enumerate(envelopes):
            result = continuation.execute_cu445_native_caller(context, envelope,
                "status" if index == 0 else "resume-existing", connect=connect)
            self.assertIs(result, results[index])
        self.assertEqual([operation for _, operation in calls],
                         ["status", "resume-existing", "resume-existing", "resume-existing"])
        self.assertEqual(result["native_work"]["work"], [{"action": "next"}])

    def test_native_caller_progress_sink_preserves_verified_native_return(self):
        from scripts import chat_cu_continuation as continuation
        goal = "c" * 64
        ctx = {"goal_identity": goal}
        native = {"goal_identity": goal, "snapshot_revision": 12,
                  "dispatch_start_events": [{"operation_id": "op", "event": "DISPATCH_STARTED"}],
                  "returned_events": [{"result": {"kind": "OBSERVED"}}],
                  "work": [{"action": "next"}]}
        returned = {"status": {**ctx, "snapshot_revision": 12, "native_work": native}}
        seen = []
        def sink(packet):
            seen.append(packet)
            packet["work"].clear()
        result = continuation.execute_cu445_native_caller(ctx, ctx, "status",
            connect=lambda _: lambda *args: returned, progress_sink=sink)
        self.assertIs(result, returned)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]["dispatch_start_events"], native["dispatch_start_events"])
        self.assertEqual(native["work"], [{"action": "next"}])
        with self.assertRaisesRegex(ValueError, "CU445_NATIVE_RETURN_SCOPE_INVALID"):
            continuation.execute_cu445_native_caller(ctx, ctx, "status",
                connect=lambda _: lambda *args: {**ctx, "snapshot_revision": 12,
                    "native_work": {**native, "goal_identity": "other"}}, progress_sink=seen.append)
        self.assertEqual(len(seen), 1)

    def test_native_caller_progress_sink_recovery_does_not_replay(self):
        from scripts import chat_cu_continuation as continuation
        goal = "d" * 64
        ctx = {"goal_identity": goal}
        calls, seen = [], []
        native = {**ctx, "snapshot_revision": 8, "dispatch_start_events": [],
                  "returned_events": [{"result": {"kind": "OBSERVED"}}]}
        status = {**ctx, "snapshot_revision": 8, "native_work": native}
        def exchange(envelope, operation):
            calls.append(operation)
            if operation == "resume-existing":
                raise TimeoutError("reply lost")
            return status
        def sink(packet):
            seen.append(packet)
            raise TimeoutError("display failed")
        returned = continuation.execute_cu445_native_caller(ctx, {**ctx, "candidates": {}},
            "resume-existing", connect=lambda _: exchange, progress_sink=sink)
        self.assertEqual(returned["native_work"], native)
        self.assertEqual(returned["native_progress_delivery"], {
            "state": "FAILED", "replayed": False, "snapshot_revision": 8})
        self.assertEqual(calls, ["resume-existing", "status"])
        self.assertEqual(seen, [native])

    def test_native_caller_rejects_other_goal_or_status_mutation_before_connection(self):
        from scripts import chat_cu_continuation as continuation
        ctx = {"goal_identity": "g"}
        def connect(_):
            self.fail("invalid envelope reached existing Runtime")
        for envelope, operation in (
            ({"goal_identity": "other"}, "resume-existing"),
            ({"goal_identity": "g", "candidates": {}}, "status"),
            ({"goal_identity": "g", "argv": ["start"]}, "resume-existing"),
            ({"goal_identity": "g"}, "start"),
        ):
            with self.assertRaisesRegex(ValueError, "CU445_NATIVE_ENVELOPE_INVALID"):
                continuation.execute_cu445_native_caller(ctx, envelope, operation, connect=connect)

    def test_native_caller_does_not_replay_lost_tool_response(self):
        from scripts import chat_cu_continuation as continuation
        calls = []
        def exchange(envelope, operation):
            calls.append((envelope, operation))
            raise TimeoutError("original response unavailable")
        with self.assertRaises(TimeoutError):
            continuation.execute_cu445_native_caller({"goal_identity": "g"},
                {"goal_identity": "g", "candidates": {"real": {"result": {}}}},
                "resume-existing", connect=lambda _: exchange)
        self.assertEqual(calls, [({"goal_identity": "g", "candidates": {"real": {"result": {}}}},
                                  "resume-existing"), ({"goal_identity": "g"}, "status")])

    def test_native_caller_recovers_lost_mutation_response_from_same_goal_status(self):
        import subprocess
        goal = "a" * 64
        cursor = {"revision": 4}
        context = {"goal_identity": goal}
        submission = {**context, "cursor": cursor, "candidates": {"actual": {"result": {}}}}
        for error in (TimeoutError("reply lost"), subprocess.TimeoutExpired(["python3"], 90)):
            for observed in (True, False):
                calls = []
                status = {"goal_identity": goal, "snapshot_revision": 5 if observed else 4,
                          "native_work": {"work": [{"action": "next" if observed else "actual"}]},
                          "pending_actions": {} if observed else {"actual": "op"}}
                def exchange(envelope, operation):
                    calls.append((envelope, operation))
                    if operation == "resume-existing":
                        raise error
                    return status
                result = continuation.execute_cu445_native_caller(context, submission,
                    "resume-existing", connect=lambda _: exchange)
                self.assertIs(result, status)
                self.assertEqual(calls, [(submission, "resume-existing"),
                                         ({**context, "cursor": cursor}, "status")])
        calls = []
        def read_timeout(envelope, operation):
            calls.append(operation)
            raise TimeoutError("read lost")
        with self.assertRaises(TimeoutError):
            continuation.execute_cu445_native_caller(context, context, "status", connect=lambda _: read_timeout)
        self.assertEqual(calls, ["status"])

    def test_native_caller_recovers_only_exact_stale_child_error_without_replay(self):
        import subprocess
        from scripts import chat_cu_continuation as continuation
        ctx = {"goal_identity": "g"}
        env = {**ctx, "cursor": {"snapshot_revision": 4}, "work_command": {"operation": "replan"}}
        status = {**ctx, "snapshot_revision": 5, "native_work": {"work": [{"action": "next"}]}}
        for code in ("NATIVE_CONSUMER_COMMAND_STALE", "STALE_REVISION", "CAS_CONFLICT",
                     "MASTER_PAUSED", "OWNER_RUNTIME_ADMISSION_DENIED", "NATIVE_CONSUMER_IDENTITY_MISMATCH"):
            calls = []
            failure = subprocess.CalledProcessError(1, ["cli"], output=json.dumps({"operation": "resume-existing", "error": code, "verified_complete": False}))
            def exchange(value, op):
                calls.append((value, op))
                if op == "resume-existing": raise failure
                return status
            if code in ("NATIVE_CONSUMER_COMMAND_STALE", "STALE_REVISION", "CAS_CONFLICT"):
                result = continuation.execute_cu445_native_caller(ctx, env, "resume-existing", connect=lambda _: exchange)
                self.assertEqual(result["native_recovery"], {"original_error": code, "original_operation": "resume-existing", "replayed": False})
                self.assertEqual(result["native_work"], status["native_work"])
                self.assertEqual(calls, [(env, "resume-existing"), ({**ctx, "cursor": env["cursor"]}, "status")])
            else:
                with self.assertRaises(subprocess.CalledProcessError) as raised:
                    continuation.execute_cu445_native_caller(ctx, env, "resume-existing", connect=lambda _: exchange)
                self.assertIs(raised.exception, failure)
                self.assertEqual(calls, [(env, "resume-existing")])
        for output in ("not JSON", json.dumps({"operation": "status", "error": "STALE_REVISION", "verified_complete": False}), json.dumps({"operation": "resume-existing", "error": "STALE_REVISION", "verified_complete": True})):
            failure = subprocess.CalledProcessError(1, ["cli"], output=output)
            def exchange(value, op):
                self.assertEqual(op, "resume-existing")
                raise failure
            with self.assertRaises(subprocess.CalledProcessError):
                continuation.execute_cu445_native_caller(ctx, env, "resume-existing", connect=lambda _: exchange)

    def test_native_caller_recovers_projection_without_replaying_submission(self):
        import subprocess
        from scripts import chat_cu_continuation as continuation
        ctx = {"goal_identity": "g"}
        cursor = {"snapshot_revision": 4}
        env = {**ctx, "cursor": cursor, "candidates": {"actual": {"result": {}}}}
        reconnect = {**ctx, "cursor": cursor}
        failure = {"operation": "submit-current", "error": "CURRENT_PROJECTION_UNRESOLVED",
                   "owner_current": continuation.CU445_CURRENT, "snapshot_revision": 5,
                   "pending_actions": {"actual": "op"}, "phase": "ACTIVE",
                   "local_operation_applied": True, "verified_complete": False,
                   "refresh_before_retry": True}
        status = {**ctx, "owner_current": continuation.CU445_CURRENT,
                  "snapshot_revision": 5, "pending_actions": {"actual": "op"}, "phase": "ACTIVE",
                  "native_work": {**ctx, "snapshot_revision": 5, "work": []}}
        advanced = {**status, "snapshot_revision": 6, "pending_actions": {},
                    "native_work": {**ctx, "snapshot_revision": 6, "work": [{"action": "next"}]}}
        for change, expected, accepted in (
                ({}, [("status"), ("resume-existing")], True),
                ({"owner_current": "other"}, ["status"], False),
                ({"snapshot_revision": 4, "native_work": {**ctx, "snapshot_revision": 4}}, ["status"], False),
                ({"pending_actions": {}}, ["status"], False),
                ({"phase": "MASTER_PAUSED", "snapshot_revision": 6,
                  "native_work": {**ctx, "snapshot_revision": 6}}, ["status"], True)):
            with self.subTest(change=change):
                calls = []
                err = subprocess.CalledProcessError(1, ["cli"], output=json.dumps(failure))
                def exchange(value, op):
                    calls.append((value, op))
                    if len(calls) == 1:
                        raise err
                    return {**status, **change} if op == "status" else advanced
                if accepted:
                    result = continuation.execute_cu445_native_caller(ctx, env, "resume-existing", connect=lambda _: exchange)
                    self.assertEqual(result["native_recovery"], {"original_error": failure["error"],
                                     "original_operation": "submit-current", "replayed": False})
                else:
                    with self.assertRaises(subprocess.CalledProcessError):
                        continuation.execute_cu445_native_caller(ctx, env, "resume-existing", connect=lambda _: exchange)
                self.assertEqual(calls, [(env, "resume-existing")] + [(reconnect, op) for op in expected])
        calls = []
        err = subprocess.CalledProcessError(1, ["cli"], output=json.dumps(failure))
        def second_failure(value, op):
            calls.append((value, op))
            if op == "status":
                return status
            raise err
        with self.assertRaises(subprocess.CalledProcessError):
            continuation.execute_cu445_native_caller(ctx, env, "resume-existing", connect=lambda _: second_failure)
        self.assertEqual(calls, [(env, "resume-existing"), (reconnect, "status"), (reconnect, "resume-existing")])

    def test_native_projection_recovery_accepts_bounded_full_pending_map(self):
        import subprocess
        from scripts import chat_cu_continuation as c
        pending={'action-'+str(i)+'x'*50:'next-'+str(i).zfill(32) for i in range(139)}
        ctx={'goal_identity':'g'}
        env={**ctx,'candidates':{'actual':{'result':{}}}}
        failure={'operation':'submit-current','error':'CURRENT_PROJECTION_UNRESOLVED',
                 'owner_current':c.CU445_CURRENT,'snapshot_revision':5,'pending_actions':pending,
                 'phase':'ACTIVE','local_operation_applied':True,'verified_complete':False,'refresh_before_retry':True}
        raw=json.dumps(failure)
        self.assertGreater(len(raw),4096);self.assertLess(len(raw),65536)
        state={**ctx,'owner_current':c.CU445_CURRENT,'snapshot_revision':5,'pending_actions':pending,
               'phase':'ACTIVE','native_work':{**ctx,'snapshot_revision':5,'work':[]}}
        calls=[]
        def exchange(value,op):
            calls.append((value,op))
            if len(calls)==1:raise subprocess.CalledProcessError(1,['cli'],output=raw)
            return state
        result=c.execute_cu445_native_caller(ctx,env,'resume-existing',connect=lambda _:exchange)
        self.assertFalse(result['native_recovery']['replayed'])
        self.assertEqual(calls,[(env,'resume-existing'),(ctx,'status'),(ctx,'resume-existing')])
        for invalid in (raw+' '*65536,json.dumps({**failure,'error':'OWNER_ADMISSION_DENIED'})):
            calls.clear()
            def denied(value,op):
                calls.append((value,op));raise subprocess.CalledProcessError(1,['cli'],output=invalid)
            with self.assertRaises(subprocess.CalledProcessError):
                c.execute_cu445_native_caller(ctx,env,'resume-existing',connect=lambda _:denied)
            self.assertEqual(calls,[(env,'resume-existing')])

    def test_native_caller_stale_reply_matches_requested_operation(self):
        import subprocess
        ctx={"goal_identity":"g"}
        cases=[
            ({**ctx,"candidates":{"work":{"result":{}}}},"submit-current","reconcile"),
            ({**ctx,"work_command":{"action":"work","stage":"CLAIM_BEFORE_WORK","snapshot_revision":4}},"claim-gpt","prepare-host"),
            ({**ctx,"work_command":{"action":"work","stage":"RECONCILE_EXISTING_CANDIDATE","snapshot_revision":4}},"reconcile","submit-current"),
            ({**ctx,"work_command":{"operation":"replan","proposal":{"add_actions":{},"retire_actions":[],"reason":"why","evidence":"original"}}},"replan","advance"),
            (ctx,"resume-existing","claim-gpt"),
        ]
        for env,expected,other in cases:
            for received,allowed in ((expected,True),("resume-existing",True),(other,False)):
                with self.subTest(expected=expected,received=received):
                    calls=[]
                    failure=subprocess.CalledProcessError(1,["cli"],output=json.dumps(
                        {"operation":received,"error":"STALE_REVISION","verified_complete":False}))
                    def exchange(value,operation):
                        calls.append(operation)
                        if operation=="resume-existing":raise failure
                        return {**ctx,"snapshot_revision":5}
                    if allowed:
                        result=continuation.execute_cu445_native_caller(ctx,env,"resume-existing",connect=lambda _:exchange)
                        self.assertEqual(result["native_recovery"]["original_operation"],received)
                        self.assertEqual(calls,["resume-existing","status"])
                    else:
                        with self.assertRaises(subprocess.CalledProcessError):
                            continuation.execute_cu445_native_caller(ctx,env,"resume-existing",connect=lambda _:exchange)
                        self.assertEqual(calls,["resume-existing"])

    def test_reused_native_exchange_revalidates_candidate_and_adopted_source(self):
        """Real child processes must not run after a reused checkout loses its pin."""
        import subprocess
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);provider=root/"provider";provider.mkdir()
            def git(p,*args):
                return subprocess.check_output(["git","-C",str(p),*args],text=True,stderr=subprocess.PIPE,timeout=15).strip()
            def commit(p,message):
                git(p,"-c","user.name=CU445 test","-c","user.email=cu445-test@example.invalid","commit","-qm",message)
            git(provider,"init","-q")
            (provider/"adopted.txt").write_text("pinned source\n")
            git(provider,"add",".");commit(provider,"adopted")
            adopted_sha=git(provider,"rev-parse","HEAD")
            (provider/"scripts").mkdir();(provider/"operations").mkdir()
            script=provider/"scripts/cu40_next_cli.py"
            script.write_text(
                "import json,sys\nfrom pathlib import Path\n"
                "state=Path(sys.argv[sys.argv.index('--isolated-dir')+1]); p=state/'calls'\n"
                "p.write_text(str(int(p.read_text())+1 if p.exists() else 1))\n"
                "goal=json.load(sys.stdin)['goal_identity']; print(json.dumps(dict(goal_identity=goal,snapshot_revision=1,native_work=dict(goal_identity=goal,snapshot_revision=1))))\n")
            (provider/"operations/cu40-next-adopted-source-manifest.json").write_text(json.dumps({"source_revision":adopted_sha}))
            git(provider,"add",".");commit(provider,"candidate")
            candidate_sha=git(provider,"rev-parse","HEAD")
            worktrees=provider/".worktrees";worktrees.mkdir()
            candidate=worktrees/"candidate";adopted=worktrees/"adopted"
            git(provider,"worktree","add","--detach",str(candidate),candidate_sha)
            git(provider,"worktree","add","--detach",str(adopted),adopted_sha)
            home=root/"home";state=home/".local/state/isolated";state.mkdir(parents=True,mode=0o700)
            (state/".cu40-next-test-only").write_text("TEST ONLY\n")
            goal="a"*64
            context=dict(candidate_root=str(candidate),candidate_sha=candidate_sha,adopted_source_root=str(adopted),isolated_dir=str(state),goal_identity=goal)
            with patch.object(continuation,"__file__",str(provider/"scripts/chat_cu_continuation.py")),patch.object(Path,"home",return_value=home):
                exchange=continuation.cu445_native_exchange(context)
                self.assertEqual(exchange({"goal_identity":goal},"status")["snapshot_revision"],1)
                self.assertEqual((state/"calls").read_text(),"1")
                target=candidate/"scripts/cu40_next_cli.py";original=target.read_bytes()
                target.write_bytes(original+b"\n# changed after connection\n")
                try:
                    with self.subTest(drift="candidate-dirty"):
                        with self.assertRaisesRegex(ValueError,"CU445_CANDIDATE_NOT_EXACT_CLEAN_WORKTREE"):
                            exchange({"goal_identity":goal},"resume-existing")
                        self.assertEqual((state/"calls").read_text(),"1")
                finally:target.write_bytes(original)
                dirty=adopted/"untracked.txt";dirty.write_text("changed adopted source")
                try:
                    with self.subTest(drift="adopted-dirty"):
                        with self.assertRaisesRegex(ValueError,"CU445_ADOPTED_SOURCE_NOT_EXACT_CLEAN_WORKTREE"):
                            exchange({"goal_identity":goal},"resume-existing")
                        self.assertEqual((state/"calls").read_text(),"1")
                finally:dirty.unlink()
                with self.subTest(drift="unchanged"):
                    self.assertEqual(exchange({"goal_identity":goal},"status")["snapshot_revision"],1)
                    self.assertEqual((state/"calls").read_text(),"2")
                git(candidate,"-c","user.name=CU445 test","-c","user.email=cu445-test@example.invalid","commit","--allow-empty","-qm","changed candidate HEAD")
                with self.subTest(drift="candidate-clean-head"):
                    with self.assertRaisesRegex(ValueError,"CU445_CANDIDATE_NOT_EXACT_CLEAN_WORKTREE"):
                        exchange({"goal_identity":goal},"resume-existing")
                    self.assertEqual((state/"calls").read_text(),"2")

    def test_existing_native_caller_routes_owner_envelope_through_maintenance_main(self):
        import sys
        from types import SimpleNamespace
        from unittest.mock import Mock
        goal="a"*64; head="b"*40
        root=Path(continuation.__file__).resolve().parent.parent
        source=root/"scripts/servercore_dev_job_host_bootstrap.py"
        owner=SimpleNamespace(goal_identity=goal, session="req_"+"1"*24, owner_admission=Mock())
        status={"goal_identity":goal,"snapshot_revision":7,
                "native_work":{"goal_identity":goal,"snapshot_revision":7,"work":[]}}
        delivery={"exit_code":0,"result":status}
        def main(argv, *, owner_context, result_sink):
            self.assertEqual(argv,["--expected-head",head,"--owner-run"])
            self.assertIs(owner_context.owner_admission,owner.owner_admission)
            self.assertEqual(owner_context.session,owner.session)
            self.assertEqual(owner_context.goal_identity,goal)
            self.assertEqual(owner_context.cursor,{"rev":7})
            self.assertEqual(owner_context.candidates,{"actual":{"result":{}}})
            self.assertIsNone(owner_context.work_command)
            self.assertIsNone(owner_context.owner_control)
            self.assertIsNone(owner_context.consume_work)
            result_sink(delivery)
            return 0
        maintenance=SimpleNamespace(ROOT=root,__file__=str(source),preflight=Mock(),
            git=lambda *a,**k:(root/a[1].split(":",1)[1]).read_text(encoding="utf-8"),
            compose_registered_owner=Mock(return_value={"session":owner.session}),
            launch_registered_owner=Mock(return_value=delivery), main=Mock(side_effect=main))
        ctx={"goal_identity":goal}
        with patch.dict(sys.modules,{"servercore_dev_job_host_bootstrap":maintenance}):
            result=continuation.execute_cu445_native_caller(ctx,ctx,"status",
                owner_context=owner,owner_expected_head=head)
            self.assertEqual(result,status)
            maintenance.launch_registered_owner.assert_called_once_with(head,session=owner.session,argv=["status"])
            maintenance.main.assert_not_called()
            env={**ctx,"cursor":{"rev":7},"candidates":{"actual":{"result":{}}}}
            result=continuation.execute_cu445_native_caller(ctx,env,"resume-existing",
                owner_context=owner,owner_expected_head=head)
            self.assertEqual(result,status)
            maintenance.main.assert_called_once()
            with self.assertRaisesRegex(ValueError,"CONNECT_OVERRIDE"):
                continuation.execute_cu445_native_caller(ctx,ctx,"status",connect=Mock(),
                    owner_context=owner,owner_expected_head=head)
            with self.assertRaisesRegex(ValueError,"CONTEXT_INVALID"):
                continuation.execute_cu445_native_caller({**ctx,"candidate_root":"/tmp"},
                    ctx,"status",owner_context=owner,owner_expected_head=head)
            with self.assertRaisesRegex(ValueError,"ENVELOPE_INVALID"):
                continuation.execute_cu445_native_caller(ctx,env,"status",
                    owner_context=owner,owner_expected_head=head)
            maintenance.main.side_effect=lambda *a,**k:1
            with self.assertRaisesRegex(ValueError,"EXCHANGE_UNRESOLVED"):
                continuation.execute_cu445_native_caller(ctx,env,"resume-existing",
                    owner_context=owner,owner_expected_head=head)
        # Ordinary caller JSON cannot activate the owner path.
        with self.assertRaisesRegex(ValueError,"NATIVE_CONTEXT_INVALID"):
            continuation.cu445_native_exchange(ctx)


    def test_owner_native_caller_recovers_structured_rejection_without_replay(self):
        import sys
        from types import SimpleNamespace
        from unittest.mock import Mock
        goal="a"*64; head="b"*40
        root=Path(continuation.__file__).resolve().parent.parent
        source=root/"scripts/servercore_dev_job_host_bootstrap.py"
        owner=SimpleNamespace(goal_identity=goal, session="req_"+"1"*24, owner_admission=Mock())
        status={"goal_identity":goal,"snapshot_revision":8,
                "native_work":{"goal_identity":goal,"snapshot_revision":8,"work":[{"action":"next"}]}}
        ctx={"goal_identity":goal}
        cursor={"rev":7}
        env={**ctx,"cursor":cursor,"work_command":{"action":"actual","stage":"CLAIM_BEFORE_WORK","snapshot_revision":7}}
        for op,error,recover,exit_code in (
            ("claim-gpt","STALE_REVISION",True,1),
            ("resume-existing","CAS_CONFLICT",True,1),
            ("claim-gpt","OWNER_RUNTIME_ADMISSION_DENIED",False,1),
            ("submit-current","STALE_REVISION",False,1),
            ("claim-gpt","STALE_REVISION",False,2),
        ):
            with self.subTest(op=op,error=error,exit_code=exit_code):
                def main(argv, *, owner_context, result_sink):
                    self.assertEqual(owner_context.work_command,env["work_command"])
                    result_sink({"exit_code":1,"result":{"operation":op,"error":error,"verified_complete":False}})
                    return exit_code
                maintenance=SimpleNamespace(ROOT=root,__file__=str(source),preflight=Mock(),
                    git=lambda *a,**k:(root/a[1].split(":",1)[1]).read_text(encoding="utf-8"),
                    compose_registered_owner=Mock(return_value={"session":owner.session}),
                    launch_registered_owner=Mock(return_value={"exit_code":0,"result":status}),
                    main=Mock(side_effect=main))
                with patch.dict(sys.modules,{"servercore_dev_job_host_bootstrap":maintenance}):
                    if recover:
                        out=continuation.execute_cu445_native_caller(ctx,env,"resume-existing",
                            owner_context=owner,owner_expected_head=head)
                        self.assertEqual(out["snapshot_revision"],8)
                        self.assertEqual(out["native_recovery"],{"original_error":error,"original_operation":op,"replayed":False})
                        maintenance.launch_registered_owner.assert_called_once_with(head,session=owner.session,
                            argv=["--progress-cursor",json.dumps(cursor,allow_nan=False),"status"])
                    else:
                        with self.assertRaisesRegex(ValueError,"EXCHANGE_UNRESOLVED"):
                            continuation.execute_cu445_native_caller(ctx,env,"resume-existing",
                                owner_context=owner,owner_expected_head=head)
                        maintenance.launch_registered_owner.assert_not_called()
                    maintenance.main.assert_called_once()

if __name__ == "__main__":
    unittest.main()
