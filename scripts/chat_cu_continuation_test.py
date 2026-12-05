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
    def test_recovery_returns_parallel_work_without_notion_or_duplicate_dispatch(self):
        calls = []
        def api(path):
            calls.append(path)
            return {"head_sha": BASE["source_sha"], "status": "in_progress", "conclusion": None}
        cp = {**BASE, "parallel_limit": 3, "work_items": [
            dict(id="original", action="Recover original", status="RUNNING",
                 depends_on=[], resources=["repo:A"], evidence=BASE["next_tool_target"]),
            dict(id="dependent", action="Deploy A", status="PENDING",
                 depends_on=["original"], resources=["repo:A"]),
            dict(id="other", action="Implement B", status="PENDING", depends_on=[], resources=["repo:B"]),
            dict(id="third", action="Verify C", status="PENDING", depends_on=[], resources=["repo:C"])]}
        result = resume(cp, api=api)
        self.assertEqual(calls, ["repos/G-ACE-inc/server-core/actions/runs/123"])
        self.assertEqual(result["next_action"], "POLL_EXISTING_RUN")
        self.assertEqual([i["id"] for i in result["work_plan"]["dispatch"]], ["other", "third"])
        self.assertEqual(result["work_plan"]["observe"], [{"id": "original", "evidence": BASE["next_tool_target"]}])
        self.assertEqual(result["work_plan"]["waiting"], ["dependent"])
        self.assertNotIn("notion_context", result)
        with self.assertRaisesRegex(ValueError, "WORK_INVENTORY_AMBIGUOUS"):
            resume({**cp, "remaining_actions": []}, api=api)
        self.assertEqual(len(calls), 1)

    def test_resume_executes_admitted_independent_callbacks_and_successors(self):
        calls = []
        cp = {**BASE, "work_items": [
            dict(id="original", action="Recover original", status="RUNNING",
                 depends_on=[], resources=["A"], evidence=BASE["next_tool_target"]),
            dict(id="write", action="Write B", status="PENDING", depends_on=[], resources=["B"]),
            dict(id="test", action="Verify B", status="PENDING", depends_on=["write"], resources=["B"])]}
        def api(path):
            calls.append("read")
            return {"head_sha": BASE["source_sha"], "status": "in_progress", "conclusion": None}
        def execute(item):
            calls.append(item["id"])
            return {"status": "VERIFIED", "evidence": BASE["cu_issue_url"]}
        result = resume(cp, api=api, action_handlers={"write": execute, "test": execute})
        self.assertCountEqual(calls, ["read", "write", "test"])
        self.assertLess(calls.index("write"), calls.index("test"))
        self.assertEqual(result["work_execution"]["executed"], ["write", "test"])
        self.assertEqual(result["work_plan"]["unmet"], ["original"])
        self.assertEqual(result["restored_checkpoint"]["work_items"][1]["status"], "VERIFIED")
        self.assertEqual(result["next_action"], "POLL_EXISTING_RUN")
        self.assertNotIn("independent_next_action", result)

    def test_independent_execution_does_not_wait_for_primary(self):
        import threading
        executed = threading.Event()
        cp = {**BASE, "parallel_limit": 2, "work_items": [
            dict(id="primary", action="Observe A", status="RUNNING", depends_on=[], resources=["A"],
                 evidence=BASE["next_tool_target"]),
            dict(id="write", action="Write B", status="PENDING", depends_on=[], resources=["B"])]}
        def api(path):
            if not executed.wait(5):
                raise OSError("independent execution was serialized")
            return {"head_sha": BASE["source_sha"], "status": "in_progress", "conclusion": None}
        def write(item):
            executed.set()
            return {"status": "VERIFIED", "evidence": BASE["cu_issue_url"]}
        result = resume(cp, api=api, action_handlers={"write": write})
        self.assertEqual(result["observation"], "RUN_NOT_FINISHED")
        self.assertEqual(result["work_execution"]["executed"], ["write"])
        self.assertEqual(result["work_plan"]["unmet"], ["primary"])

    def test_parallel_readback_reuses_primary_and_isolates_failed_run(self):
        calls = []
        def api(path):
            calls.append(path)
            if path.endswith("/123"):
                return {"head_sha": BASE["source_sha"], "status": "in_progress", "conclusion": None}
            if path.endswith("/124"):
                return {"id": 124, "repository": {"full_name": "G-ACE-inc/server-core"},
                        "head_sha": "c"*40, "status": "completed", "conclusion": "success"}
            if path.endswith("/125"):
                raise OSError("unavailable")
            self.fail(path)
        cp = {**BASE, "parallel_limit": 5, "work_items": [
            dict(id="primary", action="Recover A", status="RUNNING", depends_on=[], resources=["A"],
                 evidence=BASE["next_tool_target"]),
            dict(id="secondary", action="Observe B", status="RUNNING", depends_on=[], resources=["B"],
                 evidence=BASE["next_tool_target"].replace("/123", "/124"), source_sha="c"*40),
            dict(id="unavailable", action="Observe C", status="RUNNING", depends_on=[], resources=["C"],
                 evidence=BASE["next_tool_target"].replace("/123", "/125"), source_sha="d"*40),
            dict(id="dependent", action="Deploy B", status="PENDING", depends_on=["secondary"], resources=["B"]),
            dict(id="independent", action="Implement D", status="PENDING", depends_on=[], resources=["D"])]}
        result = resume(cp, api=api)
        self.assertEqual(len(calls), 3)
        self.assertEqual(len(set(calls)), 3)
        self.assertEqual([i["status"] for i in result["run_observations"]], ["in_progress", "completed", "UNKNOWN"])
        self.assertEqual(result["run_observations"][1]["next_action"], "VERIFY_EXISTING_RUN_RESULT")
        self.assertEqual(result["work_plan"]["waiting"], ["dependent"])
        self.assertEqual([i["id"] for i in result["work_plan"]["dispatch"]], ["independent"])
        self.assertEqual(result["independent_next_action"], "Implement D")
        with self.assertRaisesRegex(ValueError, "ORIGINAL_RUN_MISSING"):
            resume({**cp, "work_items": cp["work_items"][1:]}, api=api)
        self.assertEqual(len(calls), 3)

    def test_resume_releases_observation_slots_without_replaying_original_run(self):
        calls = []
        cp = {**BASE, "parallel_limit": 1, "work_items": [
            dict(id="original", action="Observe A", status="RUNNING", depends_on=[],
                 resources=["A"], evidence=BASE["next_tool_target"]),
            dict(id="conflict", action="Write A", status="PENDING", depends_on=[], resources=["A"]),
            dict(id="independent", action="Write B", status="PENDING", depends_on=[], resources=["B"])]}
        def unavailable(path):
            calls.append(path)
            raise OSError("transport unavailable")
        result = resume(cp, api=unavailable)
        restored = result["restored_checkpoint"]
        self.assertEqual(restored["work_items"][0]["status"], "UNKNOWN")
        self.assertEqual(result["independent_next_action"], "Write B")
        self.assertEqual(result["work_plan"]["waiting"], ["conflict"])
        def recovered(path):
            calls.append(path)
            return {"head_sha": BASE["source_sha"], "status": "in_progress", "conclusion": None}
        resumed = resume(restored, api=recovered)
        self.assertEqual(resumed["restored_checkpoint"]["work_items"][0]["status"], "RUNNING")
        self.assertEqual(calls, ["repos/G-ACE-inc/server-core/actions/runs/123"] * 2)

    def test_resume_refills_released_slot_with_admitted_callback_and_chains_dependent(self):
        calls = []
        cp = {**BASE, "parallel_limit": 1, "work_items": [
            dict(id="original", action="Observe A", status="RUNNING", depends_on=[],
                 resources=["A"], evidence=BASE["next_tool_target"]),
            dict(id="conflict", action="Write A", status="PENDING", depends_on=[], resources=["A"]),
            dict(id="independent", action="Write B", status="PENDING", depends_on=[], resources=["B"]),
            dict(id="verify-b", action="Test B", status="PENDING", depends_on=["independent"], resources=["B"])]}
        def unavailable(path):
            calls.append(path)
            raise OSError("transport unavailable")
        def execute(item):
            calls.append(item["id"])
            return {"status": "VERIFIED", "evidence": BASE["next_tool_target"]}
        result = resume(cp, api=unavailable,
                        action_handlers={"conflict": execute, "independent": execute, "verify-b": execute})
        self.assertEqual(result["work_execution"]["executed"], ["independent", "verify-b"])
        self.assertEqual(result["work_plan"]["unmet"], ["original", "conflict"])
        self.assertEqual(result["loop_transition"]["next_state"], "RECOVER")
        self.assertFalse(result["loop_transition"]["stop_allowed"])
        self.assertEqual([i["id"] for i in result["loop_transition"]["reconcile_unknown"]], ["original"])
        self.assertEqual(calls, ["repos/G-ACE-inc/server-core/actions/runs/123", "independent", "verify-b"])

    def test_resume_parallel_limit_gt1_refills_slot_released_by_completed_primary(self):
        calls = []
        cp = {**BASE, "parallel_limit": 2, "work_items": [
            dict(id="original", action="Observe A", status="RUNNING", depends_on=[],
                 resources=["A"], evidence=BASE["next_tool_target"]),
            dict(id="first-indep", action="Run B", status="PENDING", depends_on=[], resources=["B"]),
            dict(id="second-indep", action="Write C", status="PENDING", depends_on=[], resources=["C"])]}
        def api(path):
            calls.append(path)
            return {"head_sha": BASE["source_sha"], "status": "completed", "conclusion": "success"}
        def run_b(item):
            calls.append(item["id"])
            # Stays RUNNING, consuming 1 slot during pass 1; original held slot 2 until observation completed.
            return {"status": "RUNNING", "evidence": "https://github.com/G-ACE-inc/server-core/actions/runs/456"}
        def write_c(item):
            calls.append(item["id"])
            return {"status": "VERIFIED", "evidence": BASE["next_tool_target"]}
        result = resume(cp, api=api, action_handlers={"first-indep": run_b, "second-indep": write_c})
        self.assertEqual(result["work_execution"]["executed"], ["first-indep", "second-indep"])
        self.assertEqual(result["work_plan"]["unmet"], ["original", "first-indep"])
        self.assertEqual(result["loop_transition"]["next_state"], "RECOVER")
        self.assertEqual([i["id"] for i in result["loop_transition"]["observe_pending"]], ["first-indep"])
        self.assertEqual([i["id"] for i in result["loop_transition"]["reconcile_unknown"]], ["original"])

    def test_secondary_read_starts_while_primary_is_waiting(self):
        import threading
        ready = threading.Event()
        calls = []
        def api(path):
            calls.append(path)
            if path.endswith("/123"):
                if not ready.wait(5):
                    raise OSError("secondary observation was serialized")
                return {"head_sha": BASE["source_sha"], "status": "in_progress", "conclusion": None}
            ready.set()
            return {"id": 124, "repository": {"full_name": BASE["repository"]},
                    "head_sha": "c"*40, "status": "completed", "conclusion": "success"}
        cp = {**BASE, "parallel_limit": 2, "work_items": [
            dict(id="primary", action="Recover A", status="RUNNING", depends_on=[], resources=["A"],
                 evidence=BASE["next_tool_target"]),
            dict(id="secondary", action="Observe B", status="RUNNING", depends_on=[], resources=["B"],
                 evidence=BASE["next_tool_target"].replace("/123", "/124"), source_sha="c"*40)]}
        result = resume(cp, api=api)
        self.assertEqual(result["observation"], "RUN_NOT_FINISHED")
        self.assertEqual([i["status"] for i in result["run_observations"]], ["in_progress", "completed"])
        self.assertEqual(len(calls), 2)

    def test_legacy_remaining_actions_survive_primary_observation_failure(self):
        def api(path):
            raise OSError("transport unavailable")
        result = resume({**BASE, "remaining_actions": ["Implement B"]}, api=api)
        self.assertEqual(result["observation"], "PRIMARY_OBSERVATION_UNAVAILABLE")
        self.assertEqual(result["independent_next_action"], "Implement B")
        self.assertIsNone(result["verified_host_output"])

    def test_primary_observation_failure_keeps_independent_work(self):
        for failure in (OSError("transport unavailable"), ValueError("invalid JSON"),
                        {"head_sha": "c"*40, "status": "completed", "conclusion": "success"}):
            with self.subTest(failure=type(failure).__name__):
                calls = []
                def api(path):
                    calls.append(path)
                    if path.endswith("/123"):
                        if isinstance(failure, Exception):
                            raise failure
                        return failure
                    return {"id": 124, "repository": {"full_name": "G-ACE-inc/server-core"},
                            "head_sha": "d"*40, "status": "completed", "conclusion": "success"}
                cp = {**BASE, "work_items": [
                    dict(id="original", action="Recover A", status="RUNNING", depends_on=[],
                         resources=["A"], evidence=BASE["next_tool_target"]),
                    dict(id="other-run", action="Observe B", status="RUNNING", depends_on=[],
                         resources=["B"], evidence=BASE["next_tool_target"].replace("/123", "/124"),
                         source_sha="d"*40),
                    dict(id="dependent", action="Deploy A", status="PENDING", depends_on=["original"], resources=["A"]),
                    dict(id="independent", action="Implement C", status="PENDING", depends_on=[], resources=["C"])]}
                result = resume(cp, api=api)
                self.assertEqual(result["observation"], "PRIMARY_OBSERVATION_UNAVAILABLE")
                self.assertEqual(result["run_observations"][0]["status"], "UNKNOWN")
                self.assertEqual(result["run_observations"][1]["status"], "completed")
                self.assertEqual(result["work_plan"]["waiting"], ["dependent"])
                self.assertEqual(result["independent_next_action"], "Implement C")
                self.assertIsNone(result["verified_host_output"])
                self.assertEqual(len(calls), 2)
                self.assertEqual(len(set(calls)), 2)

    def test_pending_artifact_checkpoint_executes_restore_then_replans(self):
        from scripts.chat_host_observation_gh_restore import continuation_checkpoint
        restored = dict(repository=BASE["repository"], run_id=BASE["run_id"], artifact_id=None,
                        source_sha=BASE["source_sha"], request_id=BASE["request_id"],
                        observation="RUN_NOT_FINISHED", result_verified=False,
                        output_complete=False, result_url=None)
        cp = {**continuation_checkpoint(restored, BASE["cu_issue_url"]),
              "remaining_actions": ["Implement independent feature"]}
        calls = []
        current = {"head_sha": BASE["source_sha"], "status": "completed", "conclusion": "success"}
        def api(path):
            calls.append(("read", path))
            return current
        def restore_existing(repo, run_id, request_id, *, run_info):
            calls.append(("restore", repo, run_id, request_id))
            self.assertIs(run_info, current)
            return {**restored, "artifact_id": 19, "observation": "HOST_LEDGER_RECOVERY_REQUIRED",
                    "result_verified": True, "exit_code": 0, "output_complete": False}
        result = resume(cp, api=api, restore_observation=restore_existing)
        self.assertEqual(calls, [("read", "repos/G-ACE-inc/server-core/actions/runs/123"),
                                 ("restore", BASE["repository"], 123, BASE["request_id"])])
        self.assertEqual(result["next_action"], "RECOVER_HOST_LEDGER_PAYLOAD")
        self.assertEqual(result["independent_next_action"], "Implement independent feature")
        self.assertEqual(result["restored_checkpoint"]["artifact_id"], 19)
        self.assertEqual(result["restored_checkpoint"]["remaining_actions"], cp["remaining_actions"])
        self.assertIsNone(result["verified_host_output"])
        resume(result["restored_checkpoint"], api=api, restore_observation=restore_existing)
        self.assertEqual(sum(call[0] == "restore" for call in calls), 1)

    def test_restore_failure_or_wrong_identity_preserves_independent_work(self):
        cp = {**BASE, "observation": "RUN_NOT_FINISHED", "artifact_id": None,
              "result_verified": False, "remaining_actions": ["Implement independent feature"]}
        calls = []
        def api(path):
            return {"head_sha": BASE["source_sha"], "status": "completed", "conclusion": "success"}
        def failed(*args, **kwargs):
            calls.append(args)
            raise ValueError("ARTIFACT_UNAVAILABLE_OR_AMBIGUOUS")
        def wrong(*args, **kwargs):
            calls.append(args)
            return {**cp, "request_id": "req_"+"c"*24, "artifact_id": 19}
        for handler, error in ((failed, "ARTIFACT_UNAVAILABLE_OR_AMBIGUOUS"),
                               (wrong, "RESTORED_OBSERVATION_IDENTITY_MISMATCH")):
            result = resume(cp, api=api, restore_observation=handler)
            self.assertEqual(result["next_action"], "RESTORE_CORRELATED_HOST_OBSERVATION")
            self.assertEqual(result["restore_error"], error)
            self.assertEqual(result["independent_next_action"], "Implement independent feature")
            self.assertNotIn("restored_checkpoint", result)
            self.assertIsNone(result["verified_host_output"])
        self.assertEqual(len(calls), 2)

    def test_pending_run_preserves_independent_runnable_work(self):
        calls = []
        def api(path):
            calls.append(path)
            return {"head_sha": BASE["source_sha"], "status": "in_progress", "conclusion": None}
        cp = {**BASE, "remaining_actions": ["Implement independent feature", "Verify other feature"]}
        result = resume(cp, api=api)
        self.assertEqual(calls, ["repos/G-ACE-inc/server-core/actions/runs/123"])
        self.assertEqual(result["next_action"], "POLL_EXISTING_RUN")
        self.assertEqual(result["independent_next_action"], "Implement independent feature")
        self.assertEqual(result["request_id"], BASE["request_id"])
        self.assertNotIn("independent_next_action", resume(BASE, api=api))
        before = len(calls)
        with self.assertRaisesRegex(ValueError, "REMAINING_ACTIONS_INVALID"):
            resume({**cp, "remaining_actions": ["Implement feature", None]}, api=api)
        self.assertEqual(len(calls), before)

    def private_checkpoint(self):
        expected = {name: {"bytes": 0, "chars": 0, "sha256": hashlib.sha256(b"").hexdigest()}
                    for name in ("stdout", "stderr")}
        return {**BASE, "observation": "HOST_LEDGER_RECOVERY_REQUIRED", "exit_code": 0,
                "command_id": "host.command", "stream_metadata": expected}

    def test_private_output_is_correlated_after_original_run_readback(self):
        cp = self.private_checkpoint()
        calls = []
        @contextmanager
        def recover(run_id, request_id, expected):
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
        def recovered(run_id, request_id, expected):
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
        def recover(run_id, request_id, expected):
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


if __name__ == "__main__":
    unittest.main()
