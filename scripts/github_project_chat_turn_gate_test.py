#!/usr/bin/env python3
import importlib.util
import unittest
from pathlib import Path

module_path = Path(__file__).with_name("github_project_chat_turn_gate.py")
spec = importlib.util.spec_from_file_location("gate", module_path)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)

class DecisionTests(unittest.TestCase):
    def test_native_turn_delegates_without_legacy_plan(self):
        from unittest.mock import patch
        import contextlib
        import io
        for operation in ("status", "resume-existing"):
            with self.subTest(operation=operation), patch.object(gate, "_native_turn", return_value=0) as native, \
                    patch.object(gate, "evaluate", side_effect=AssertionError("legacy receipt")), \
                    patch.object(gate, "plan_goal_actions", side_effect=AssertionError("legacy plan")), \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                args = ["--cu445-native-context", "context.json", "--cu445-native-envelope",
                        "envelope.json", "--cu445-native-operation", operation]
                self.assertEqual(gate.main(["--state", "absent-state.json", "--goal-plan", "absent-plan.json", *args]), 0)
                native.assert_called_once_with(args)
                self.assertEqual(output.getvalue(), "")

    def test_owner_native_turn_keeps_context_in_process(self):
        from unittest.mock import patch
        import contextlib
        import io
        owner = object()
        args = ["--cu445-native-envelope", "envelope.json", "--cu445-native-operation", "status"]
        with patch.object(gate, "_native_turn", return_value=0) as native:
            self.assertEqual(gate.main(["--state", "absent-state.json", *args], owner_context=owner,
                                       owner_expected_head="a"*40), 0)
            native.assert_called_once_with(args, owner_context=owner, owner_expected_head="a"*40)
        with patch.object(gate, "_native_turn") as native, contextlib.redirect_stderr(io.StringIO()):
            for bad_args, context, head in [(args, owner, None), (args + ["--cu445-native-context", "untrusted.json"], owner, "a"*40)]:
                with self.assertRaises(SystemExit) as caught:
                    gate.main(bad_args, owner_context=context, owner_expected_head=head)
                self.assertEqual(caught.exception.code, 2)
            native.assert_not_called()

    def test_native_turn_forwards_actual_progress_consumer(self):
        from unittest.mock import patch
        sink = lambda packet: None
        args = ["--cu445-native-context", "context.json", "--cu445-native-envelope",
                "envelope.json", "--cu445-native-operation", "status"]
        with patch.object(gate, "_native_turn", return_value=0) as native:
            self.assertEqual(gate.main(args, progress_sink=sink), 0)
            native.assert_called_once_with(args, progress_sink=sink)

    def test_incomplete_native_turn_rejected(self):
        from unittest.mock import patch
        import contextlib
        import io
        with patch.object(gate, "_native_turn") as native, \
                patch.object(gate, "evaluate", side_effect=AssertionError("legacy fallback")), \
                contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as caught:
                gate.main(["--state", "absent-state.json", "--cu445-native-context", "context.json"])
            self.assertEqual(caught.exception.code, 2)
            native.assert_not_called()

    def test_malformed_decision_types_do_not_crash_or_dispatch(self):
        self.assertEqual(gate.evaluate({"phase": []}), "GATE_PHASE_INVALID")
        self.assertEqual(gate.evaluate({"phase": "STOP", "stop_reason": {}}),
                         "STOP_REASON_UNVERIFIED")
        for actions, completed in [
            (["repair", None], []), (["repair"], "repair"),
            (["repair"], ["unrelated"]), (["repair"], [None]),
        ]:
            state = dict(phase="FAILURE", independent_actions=actions,
                         completed_actions=completed)
            self.assertEqual(gate.next_agent_action(state), "INSPECT_FAILURE_EVIDENCE")

    def test_completed_recovery_overlap_does_not_repeat_original_action(self):
        state = dict(phase="FAILURE", failed_step="CI failure",
                     failure_evidence="correlated test failure",
                     independent_actions=["Repair source"], completed_actions=["Repair source"],
                     next_action="Repair source",
                     next_action_evidence="https://github.com/G-ACE-inc/server-core/issues/40",
                     remaining_actions=["Repair source", "Run regression"])
        self.assertEqual(gate.evaluate(state), "PASS")
        self.assertEqual(gate.next_agent_action(state), "Run regression")
        self.assertEqual(gate.next_agent_action({**state, "remaining_actions": ["Repair source"]}),
                         "CONTINUE_OWNED_CU")
        self.assertEqual(gate.next_agent_action({**state, "next_action_evidence": ""}),
                         "INSPECT_FAILURE_EVIDENCE")

    def test_invalid_stop_backlog_never_becomes_a_tool_action(self):
        for backlog in ([None], [False], [""], ["Valid action", None], "Action"):
            state = dict(phase="STOP", stop_reason="ALL_ACTIONS_BLOCKED", remaining_actions=backlog)
            with self.subTest(backlog=backlog):
                self.assertEqual(gate.next_agent_action(state), "RECHECK_STOP_EVIDENCE")

    def test_unrepairable_dependency_does_not_block_available_original_work(self):
        state = dict(phase="FAILURE", failed_step="Protected provider change",
                     failure_evidence="actual provider change requires owner decision",
                     independent_actions=[], completed_actions=[],
                     remaining_actions=["Implement independent original feature"])
        self.assertEqual(gate.evaluate(state), "PASS")
        self.assertEqual(gate.next_agent_action(state), "Implement independent original feature")
        self.assertEqual(gate.next_agent_action({**state, "remaining_actions": []}),
                         "INSPECT_FAILURE_EVIDENCE")
        self.assertEqual(gate.next_agent_action({**state, "remaining_actions": [None]}),
                         "INSPECT_FAILURE_EVIDENCE")

    def test_ready_master_decision_and_actual_blocker_do_not_recheck_forever(self):
        base = dict(phase="STOP", stop_evidence="https://github.com/G-ACE-inc/server-core/issues/40",
                    remaining_actions=[], same_cu_actions_reviewed=True,
                    mission_acceptance_verified=False)
        decision = dict(base, stop_reason="MASTER_ONLY_ACTION",
                        next_action_decision="MASTER_ONLY_ACTION_REQUIRED", master_action_ready=True,
                        master_action_evidence="https://github.com/G-ACE-inc/server-core/pull/373")
        self.assertEqual(gate.evaluate(decision), "PASS")
        self.assertEqual(gate.next_agent_action(decision), "AWAIT_MASTER_DECISION")
        self.assertEqual(gate.next_agent_action({**decision, "master_action_ready": False}),
                         "RECHECK_STOP_EVIDENCE")
        self.assertEqual(gate.next_agent_action({**decision, "remaining_actions": ["Implement independent feature"]}),
                         "Implement independent feature")
        blocked = dict(base, stop_reason="ALL_ACTIONS_BLOCKED", next_action_decision="NO_RUNNABLE_ACTIONS",
                       runnable_actions_inventory_verified=True)
        self.assertEqual(gate.evaluate(blocked), "PASS")
        self.assertEqual(gate.next_agent_action(blocked), "REPORT_BLOCKER_WITH_EVIDENCE")
        self.assertEqual(gate.next_agent_action({**blocked, "runnable_actions_inventory_verified": False}),
                         "RECHECK_STOP_EVIDENCE")

    def test_recovered_dependency_resumes_original_implementation(self):
        state = dict(phase="FAILURE", failed_step="Read Manifest",
                     failure_evidence="transport error",
                     independent_actions=["Read known Manifest path"],
                     completed_actions=["Read known Manifest path"],
                     next_action="Read known Manifest path",
                     next_action_evidence="https://github.com/G-ACE-inc/server-core/issues/40",
                     remaining_actions=["Implement original Library operation", "Verify original Library acceptance"],
                     mission_acceptance_verified=False)
        self.assertEqual(gate.evaluate(state), "PASS")
        self.assertEqual(gate.next_agent_action(state), "Implement original Library operation")
        self.assertEqual(gate.next_agent_action({**state, "completed_actions": []}),
                         "Read known Manifest path")
        self.assertEqual(gate.next_agent_action({**state, "next_action_evidence": ""}),
                         "INSPECT_FAILURE_EVIDENCE")
        for invalid in (None, "Implement feature", [""], [False]):
            with self.subTest(invalid=invalid):
                self.assertEqual(gate.evaluate({**state, "remaining_actions": invalid}),
                                 "FAILURE_REMAINING_ACTIONS_INVALID")
                self.assertEqual(gate.next_agent_action({**state, "remaining_actions": invalid}),
                                 "INSPECT_FAILURE_EVIDENCE")

    def test_dependency_pass_does_not_complete_original_mission(self):
        state = dict(phase="STOP", stop_reason="VERIFIED_COMPLETE",
                     stop_evidence="https://github.com/G-ACE-inc/server-core/pull/372",
                     remaining_actions=["Implement original Library operation"],
                     same_cu_actions_reviewed=True, next_action_decision="MISSION_ACCEPTED",
                     completion_verified=True, mission_acceptance_verified=False)
        self.assertEqual(gate.evaluate(state), "STOP_RUNNABLE_ACTIONS_REMAIN")
        self.assertEqual(gate.next_agent_action(state), "Implement original Library operation")
        self.assertEqual(gate.evaluate({**state, "remaining_actions": []}),
                         "STOP_MISSION_ACCEPTANCE_UNVERIFIED")

    def test_start(self):
        good = dict(phase="START", profile="GPT_CHAT",
                    manifest_verified=True, rule_full_read=True,
                    current_verified=True, purpose_verified=True,
                    cu_verified=True, purpose_cu_aligned=True, source_evidence="github://run/1")
        self.assertEqual(gate.evaluate(good), "PASS")
        for key in ("manifest_verified", "rule_full_read", "current_verified", "purpose_verified", "cu_verified"):
            self.assertNotEqual(gate.evaluate({**good, key: False}), "PASS")
        self.assertEqual(gate.evaluate({**good, "profile": "SERVER_AI"}), "START_PROFILE_MISMATCH")
        self.assertEqual(gate.evaluate({k: v for k, v in good.items() if k != "purpose_cu_aligned"}), "START_PURPOSE_CU_ALIGNMENT_NOT_VERIFIED")
        self.assertEqual(gate.evaluate({**good, "purpose_cu_aligned": False}), "START_PURPOSE_CU_ALIGNMENT_NOT_VERIFIED")
        self.assertEqual(gate.evaluate({**good, "purpose_cu_aligned": None}), "START_PURPOSE_CU_ALIGNMENT_NOT_VERIFIED")
        self.assertEqual(gate.evaluate({**good, "purpose_cu_aligned": "true"}), "START_PURPOSE_CU_ALIGNMENT_NOT_VERIFIED")

    def test_failure_replan(self):
        good = dict(phase="FAILURE", failed_step="Host read", failure_evidence="run/42",
                    independent_actions=["Inspect registry"], next_action="Inspect registry",
                    completed_actions=["Inspect registry"],
                    next_action_evidence="https://github.com/G-ACE-inc/server-core/issues/40#issuecomment-6107486587")
        self.assertEqual(gate.evaluate(good), "PASS")
        self.assertEqual(gate.evaluate({**good, "next_action": ""}), "FAILURE_REPLAN_REQUIRED")
        self.assertEqual(gate.evaluate({**good, "next_action": "deploy"}), "FAILURE_NEXT_NOT_IN_AVAILABLE_ACTIONS")
        self.assertEqual(gate.evaluate({**good, "completed_actions": []}), "FAILURE_NEXT_ACTION_NOT_COMPLETED")
        self.assertEqual(gate.evaluate({**good, "completed_actions": ["Deploy"]}), "FAILURE_COMPLETED_NOT_IN_AVAILABLE_ACTIONS")
        self.assertEqual(gate.evaluate({**good, "completed_actions": None}), "FAILURE_COMPLETED_ACTIONS_INVALID")
        self.assertEqual(gate.evaluate({**good, "next_action_evidence": ""}), "FAILURE_NEXT_ACTION_NOT_EXECUTED")
        self.assertEqual(gate.evaluate({**good, "next_action_evidence": None}), "FAILURE_NEXT_ACTION_NOT_EXECUTED")
        self.assertEqual(gate.evaluate({**good, "next_action_evidence": "readback obtained"}), "FAILURE_NEXT_ACTION_NOT_EXECUTED")
        self.assertEqual(gate.evaluate({**good, "next_action_evidence": "https://github.com/G-ACE-inc/server-core/issues/40#issuecomment-6107486587"}), "PASS")
        self.assertEqual(gate.evaluate({**good, "next_action_evidence": "https://github.com/attacker/other/anything"}), "FAILURE_NEXT_ACTION_NOT_EXECUTED")

    def test_scoped_failure_preserves_original_completed_operation_without_waiving_recovery(self):
        scope = {"current":"https://github.com/G-ACE-inc/server-core/issues/40",
                 "intent":"original Mission"}
        state = dict(phase="FAILURE", failed_step="unrelated CI", failure_evidence="actual failure",
                     scope=scope, remaining_actions=["implementation","next original"],
                     independent_actions=["recover CI"], completed_actions=["implementation"])
        self.assertEqual(gate.evaluate(state), "FAILURE_REPLAN_REQUIRED")
        self.assertEqual(gate.next_agent_action(state), "recover CI")
        self.assertEqual(gate.evaluate({**state,"completed_actions":["foreign"]}),
                         "FAILURE_COMPLETED_NOT_IN_AVAILABLE_ACTIONS")
        self.assertEqual(gate.evaluate({**state,"scope":{}}),
                         "FAILURE_COMPLETED_NOT_IN_AVAILABLE_ACTIONS")
        receipt = {**state,"completed_actions":["implementation","recover CI"],
                   "next_action":"recover CI",
                   "next_action_evidence":"https://github.com/G-ACE-inc/server-core/actions/runs/123"}
        self.assertEqual(gate.evaluate(receipt), "PASS")
        self.assertEqual(gate.next_agent_action(receipt), "next original")

    def test_next_action_on_failure_does_not_stop_at_report(self):
        state = dict(phase="FAILURE", failed_step="test failure",
                     independent_actions=["Inspect traceback", "Repair source", "Retest"],
                     completed_actions=["Inspect traceback"])
        self.assertEqual(gate.next_agent_action(state), "Repair source")
        self.assertEqual(gate.next_agent_action({**state, "completed_actions": [
            "Inspect traceback", "Repair source", "Retest"]}), "INSPECT_FAILURE_EVIDENCE")

    def test_start_reuses_canonical_rule_read_without_legacy_full_read_flag(self):
        state = dict(phase="START", profile="GPT_CHAT", manifest_verified=True,
                     rule_plane_read=True, current_verified=True, purpose_verified=True,
                     cu_verified=True, purpose_cu_aligned=True, source_evidence="github://run/1")
        self.assertEqual(gate.evaluate(state), "PASS")
        self.assertEqual(gate.evaluate({**state, "rule_full_read": False}), "PASS")
        for invalid in (False, None, "true"):
            self.assertEqual(gate.evaluate({**state, "rule_plane_read": invalid, "rule_full_read": True}),
                             "START_RULE_PLANE_READ_NOT_VERIFIED")

    def test_verified_recovery_returns_to_owned_work_without_design_reload(self):
        state = dict(phase="FAILURE", failed_step="Manifest search internal error",
                     failure_evidence="tool transport error",
                     independent_actions=["Read known manifest path"],
                     completed_actions=["Read known manifest path"],
                     next_action="Read known manifest path",
                     next_action_evidence="https://github.com/G-ACE-inc/server-core/issues/40")
        self.assertEqual(gate.evaluate(state), "PASS")
        self.assertEqual(gate.next_agent_action(state), "CONTINUE_OWNED_CU")
        self.assertEqual(gate.next_agent_action({**state, "next_action_evidence": ""}),
                         "INSPECT_FAILURE_EVIDENCE")
        self.assertEqual(gate.next_agent_action({**state, "completed_actions": []}),
                         "Read known manifest path")

    def test_master_interrupt_overrides_runnable_actions(self):
        state = dict(phase="STOP", stop_reason="MASTER_INTERRUPT",
                     stop_evidence="Master explicitly said stop", remaining_actions=["Edit source"])
        self.assertEqual(gate.evaluate(state), "PASS")
        self.assertEqual(gate.next_agent_action(state), "AWAIT_MASTER")

    def test_next_action_keeps_unfinished_mission_moving(self):
        self.assertEqual(gate.next_agent_action(dict(
            phase="STOP", stop_reason="ALL_ACTIONS_BLOCKED",
            remaining_actions=["Inspect existing logs"])), "Inspect existing logs")
        valid_complete = dict(
            phase="STOP", stop_reason="VERIFIED_COMPLETE",
            stop_evidence="https://github.com/G-ACE-inc/server-core/issues/40#issuecomment-6615846478", remaining_actions=[],
            same_cu_actions_reviewed=True, next_action_decision="MISSION_ACCEPTED",
            completion_verified=True, mission_acceptance_verified=True)
        self.assertEqual(gate.next_agent_action(valid_complete), "MISSION_ACCEPTED")
        self.assertEqual(gate.next_agent_action({
            **valid_complete, "completion_verified": False}), "RECHECK_STOP_EVIDENCE")

    def test_host_result_observation_continues_after_failure_or_pass(self):
        import importlib.util
        poll_path = module_path.with_name("servercore_bounded_result_poll.py")
        poll_spec = importlib.util.spec_from_file_location("host_result_poll", poll_path)
        poll = importlib.util.module_from_spec(poll_spec)
        poll_spec.loader.exec_module(poll)
        self.assertEqual(poll.continuation_observation(
            {"state": "FAIL", "exit_code": 1, "stderr": "SOURCE_SHA_MISMATCH"}, "OK"),
            ("HOST_SOURCE_SHA_MISMATCH", "READBACK_HOST_SHA_AND_REPLAN_AUTHORIZED_ACTION"))
        self.assertEqual(poll.continuation_observation(
            {"state": "FAIL", "exit_code": 1, "stderr": "TEST_FAILURE"}, "OK"),
            ("HOST_OPERATION_FAILED", "INSPECT_FAILURE_EVIDENCE_AND_REPLAN"))
        self.assertEqual(poll.continuation_observation(
            {"state": "PASS", "exit_code": 0}, "OK"),
            ("HOST_OPERATION_PASSED", "RECHECK_MISSION_ACCEPTANCE_AND_CONTINUE"))
        self.assertEqual(poll.continuation_observation(
            {"state": "PASS", "exit_code": 0}, "REQUEST_ID_MISMATCH"),
            ("CORRELATION_FAILED", "INSPECT_RESULT_CORRELATION"))

    def test_host_result_poll_emits_machine_readable_continuation(self):
        import contextlib
        import importlib.util
        import io
        poll_path = module_path.with_name("servercore_bounded_result_poll.py")
        poll_spec = importlib.util.spec_from_file_location("host_result_poll_emission", poll_path)
        poll = importlib.util.module_from_spec(poll_spec)
        poll_spec.loader.exec_module(poll)
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            poll.emit({"request_id": "req_example", "state": "FAIL", "exit_code": 1,
                       "stderr": "SOURCE_SHA_MISMATCH", "stdout": ""},
                      {"html_url": "https://github.com/G-ACE-inc/server-core/issues/10"}, "OK")
        rendered = stdout.getvalue()
        self.assertIn("CHAT_HOST_OBSERVATION=HOST_SOURCE_SHA_MISMATCH", rendered)
        self.assertIn("CHAT_NEXT_ACTION=READBACK_HOST_SHA_AND_REPLAN_AUTHORIZED_ACTION", rendered)
        self.assertNotIn("MISSION_ACCEPTED", rendered)

    def test_host_result_emits_chat_observation_and_next_action(self):
        import contextlib
        import importlib.util
        import io
        poll_path = module_path.with_name("servercore_bounded_result_poll.py")
        spec = importlib.util.spec_from_file_location("host_result_poll", poll_path)
        poll = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(poll)
        record = {"request_id": "req_" + "a" * 24,
                  "command_id": "host.command", "state": "FAIL", "exit_code": 1,
                  "host_sha": "b" * 40, "expected_sha": "b" * 40,
                  "stderr": "SOURCE_SHA_MISMATCH", "stdout": ""}
        captured = io.StringIO()
        with contextlib.redirect_stdout(captured):
            poll.emit(record, {"html_url": "https://github.com/G-ACE-inc/server-core/issues/10"}, "OK")
        output = captured.getvalue()
        self.assertIn("CHAT_HOST_OBSERVATION=HOST_SOURCE_SHA_MISMATCH", output)
        self.assertIn("CHAT_NEXT_ACTION=READBACK_HOST_SHA_AND_REPLAN_AUTHORIZED_ACTION", output)
        self.assertNotIn("MISSION_ACCEPTED", output)

    def test_live_workflow_has_request_gate_before_host_access(self):
        workflow = (module_path.parents[1] / ".github/workflows/chatgpt-live-api-verify.yml").read_text(encoding="utf-8")
        assert "CHAT_START_GATE_RECEIPT_MISSING" in workflow
        assert "CHAT_START_GATE_PHASE_DENIED" in workflow
        assert '.chat_decision_checkpoint.phase == "START"' in workflow
        assert "python3 scripts/github_project_chat_turn_gate.py --state" in workflow
        assert workflow.index("START Gate for explicit CHAT Host requests") < workflow.index("Common bounded Host gateway dispatch")
        assert "CHAT_START_GATE=IDLE" in workflow
        assert "DEBUGAI_CF_ACCESS_CLIENT_ID" not in workflow

    def test_existing_guard_requires_design_preflight_for_cu40(self):
        guard = (module_path.parents[1] / ".github/workflows/server-core-guard.yml").read_text(encoding="utf-8")
        self.assertIn("CU40 design-before-source preflight", guard)
        self.assertIn("DESIGN_BASELINE_REF=", guard)
        self.assertIn("DESIGN_ALIGNMENT_EVIDENCE=", guard)
        self.assertIn("README_UPDATE_REQUIRED=", guard)
        self.assertIn("PROJECT_TREE_UPDATE_REQUIRED=", guard)
        self.assertIn("DESIGN_DELTA_REQUIRED=", guard)
        self.assertIn("SYSTEM_DOCUMENT_REQUIRED=", guard)

    def test_stop_rejects_unfinished(self):
        base = dict(
            phase="STOP", stop_reason="ALL_ACTIONS_BLOCKED",
            stop_evidence="https://github.com/G-ACE-inc/server-core/issues/40#issuecomment-6615846478", remaining_actions=[],
            mission_acceptance_verified=False,
            same_cu_actions_reviewed=True,
            runnable_actions_inventory_verified=True,
            next_action_decision="NO_RUNNABLE_ACTIONS",
        )
        self.assertEqual(gate.evaluate(base), "PASS")
        self.assertEqual(
            gate.evaluate({**base, "remaining_actions": ["Inspect logs"]}),
            "STOP_RUNNABLE_ACTIONS_REMAIN",
        )
        self.assertEqual(
            gate.evaluate({**base, "same_cu_actions_reviewed": False}),
            "STOP_SAME_CU_ACTIONS_NOT_REVIEWED",
        )
        self.assertEqual(
            gate.evaluate({**base, "next_action_decision": "REPORT_AFTER_CI"}),
            "STOP_MISSION_DECISION_MISMATCH",
        )
        self.assertEqual(
            gate.evaluate({**base, "mission_acceptance_verified": True}),
            "STOP_MISSION_ACCEPTANCE_CONTRADICTORY",
        )
        self.assertEqual(
            gate.evaluate({**base, "stop_reason": "VERIFIED_COMPLETE"}),
            "STOP_MISSION_DECISION_MISMATCH",
        )
        complete = {**base, "stop_reason": "VERIFIED_COMPLETE",
                    "next_action_decision": "MISSION_ACCEPTED",
                    "completion_verified": True}
        self.assertEqual(gate.evaluate(complete), "STOP_MISSION_ACCEPTANCE_UNVERIFIED")
        self.assertEqual(
            gate.evaluate({**complete, "mission_acceptance_verified": True}), "PASS"
        )
        master_only = {
            **base, "stop_reason": "MASTER_ONLY_ACTION",
            "next_action_decision": "MASTER_ONLY_ACTION_REQUIRED",
        }
        self.assertEqual(gate.evaluate(master_only), "STOP_MASTER_ACTION_NOT_READY")
        ready_master_only = {
            **master_only,
            "master_action_ready": True,
            "master_action_evidence": "https://github.com/G-ACE-inc/server-core/issues/40#issuecomment-6615846478",
        }
        self.assertEqual(gate.evaluate(ready_master_only), "PASS")
        self.assertEqual(
            gate.evaluate({**base, "stop_reason": "MASTER_INTERRUPT",
                           "remaining_actions": ["Inspect logs"],
                           "same_cu_actions_reviewed": False,
                           "next_action_decision": None}),
            "PASS",
        )
        self.assertEqual(gate.evaluate({**base, "stop_reason": "NO_RESPONSE"}), "STOP_REASON_UNVERIFIED")
        self.assertEqual(gate.evaluate({**base, "runnable_actions_inventory_verified": False}), "STOP_RUNNABLE_ACTIONS_INVENTORY_NOT_VERIFIED")
        self.assertEqual(gate.evaluate({**base, "stop_evidence": "run/42"}), "STOP_EVIDENCE_NOT_VERIFIED")
        self.assertEqual(gate.evaluate({**base, "remaining_actions": None}), "STOP_REMAINING_ACTIONS_UNVERIFIED")

    def test_start_design_gate_blocks_missing_design(self):
        good = dict(
            phase="START", profile="GPT_CHAT",
            manifest_verified=True, rule_full_read=True,
            current_verified=True, purpose_verified=True,
            cu_verified=True, purpose_cu_aligned=True, source_evidence="github://run/1",
            mutation_scope="design_changing",
            design_status="DESIGN_NOT_FOUND",
            design_adoption="ADOPTED_MAIN",
            implementation_context="adopted_main_implementation",
            source_design_aligned=True,
        )
        self.assertEqual(gate.evaluate(good), "START_DESIGN_NOT_FOUND_BLOCK")

    def test_start_design_changing_requires_explicit_alignment(self):
        good = dict(
            phase="START", profile="GPT_CHAT",
            manifest_verified=True, rule_full_read=True,
            current_verified=True, purpose_verified=True,
            cu_verified=True, purpose_cu_aligned=True,
            source_evidence="github://run/1",
            mutation_scope="design_changing",
            design_status="DESIGN_VERIFIED",
            design_adoption="ADOPTED_MAIN",
            implementation_context="adopted_main_implementation",
        )
        self.assertEqual(gate.evaluate(good), "START_SOURCE_DESIGN_MISMATCH")
        self.assertEqual(gate.evaluate({**good, "source_design_aligned": None}), "START_SOURCE_DESIGN_MISMATCH")
        self.assertEqual(gate.evaluate({**good, "source_design_aligned": False}), "START_SOURCE_DESIGN_MISMATCH")
        self.assertEqual(gate.evaluate({**good, "source_design_aligned": "true"}), "START_SOURCE_DESIGN_MISMATCH")
        self.assertEqual(gate.evaluate({**good, "source_design_aligned": True}), "PASS")

    def test_start_design_gate_pass_routine_fix(self):
        good = dict(
            phase="START", profile="GPT_CHAT",
            manifest_verified=True, rule_full_read=True,
            current_verified=True, purpose_verified=True,
            cu_verified=True, purpose_cu_aligned=True, source_evidence="github://run/1",
            mutation_scope="routine_fix",
            design_status="DESIGN_VERIFIED",
            design_adoption="ADOPTED_MAIN",
            implementation_context="adopted_main_implementation",
            source_design_aligned=True,
        )
        self.assertEqual(gate.evaluate(good), "PASS")


class BlockedActionsTests(unittest.TestCase):
    def base(self):
        return dict(phase="FAILURE", failed_step="review settings", failure_evidence="HTTP 403",
                    independent_actions=["inspect", "verify native"], completed_actions=["inspect"],
                    next_action="inspect", next_action_evidence="https://github.com/G-ACE-inc/server-core/issues/40",
                    remaining_actions=["inspect", "review", "verify native"],
                    blocked_actions={"review":"HTTP 403"})
    def test_legacy_and_resume(self):
        s=self.base()
        self.assertEqual(gate.next_agent_action(s),"verify native")
        s["completed_actions"].append("verify native")
        self.assertEqual(gate.next_agent_action(s),"RECHECK_STOP_EVIDENCE")
        del s["blocked_actions"]
        self.assertEqual(gate.next_agent_action(s),"review")
    def test_preservation(self):
        import copy
        s=self.base()
        before=copy.deepcopy(s)
        gate.next_agent_action(s)
        self.assertEqual(s,before)
    def test_all_blocked(self):
        s=self.base()
        s["blocked_actions"]["verify native"]="unavailable"
        self.assertEqual(gate.next_agent_action(s),"RECHECK_STOP_EVIDENCE")
    def test_invalid(self):
        for b in (None, [], {"unknown":"403"}, {"inspect":"403"}, {"review":""}):
            s=dict(self.base(),blocked_actions=b)
            self.assertEqual(gate.evaluate(s),"GATE_BLOCKED_ACTIONS_INVALID")
            self.assertEqual(gate.next_agent_action(s),"RECHECK_CURRENT")
    def test_stop_boundaries(self):
        s=dict(phase="STOP", stop_reason="VERIFIED_COMPLETE",stop_evidence="https://github.com/G-ACE-inc/server-core/issues/40",
               remaining_actions=["review"],blocked_actions={"review":"403"},same_cu_actions_reviewed=True,
               next_action_decision="MISSION_ACCEPTED",completion_verified=True,mission_acceptance_verified=True)
        self.assertEqual(gate.evaluate(s),"STOP_MISSION_ACCEPTANCE_UNVERIFIED")
        self.assertNotEqual(gate.next_agent_action(s),"MISSION_ACCEPTED")
        s.update(stop_reason="MASTER_INTERRUPT",stop_evidence="Master explicitly said stop",mission_acceptance_verified=False)
        self.assertEqual(gate.next_agent_action(s),"AWAIT_MASTER")
        s.update(stop_reason="ALL_ACTIONS_BLOCKED",stop_evidence="https://github.com/G-ACE-inc/server-core/issues/40",
                 next_action_decision="NO_RUNNABLE_ACTIONS",mission_acceptance_verified=False,runnable_actions_inventory_verified=True)
        self.assertEqual(gate.next_agent_action(s),"REPORT_BLOCKER_WITH_EVIDENCE")
        s["runnable_actions_inventory_verified"]=False
        self.assertEqual(gate.next_agent_action(s),"RECHECK_STOP_EVIDENCE")



class PendingActionsTests(unittest.TestCase):
    def base(self):
        return dict(phase="FAILURE", failed_step="review settings", failure_evidence="HTTP 403",
                    independent_actions=["inspect", "CI", "verify"], completed_actions=["inspect"],
                    next_action="inspect", next_action_evidence="https://github.com/G-ACE-inc/server-core/issues/40",
                    remaining_actions=["inspect", "review", "CI", "verify"],
                    blocked_actions={"review":"HTTP 403"}, pending_actions={"CI":47576649243})
    def test_independent_and_preservation(self):
        import copy
        s=self.base(); before=copy.deepcopy(s)
        self.assertEqual(gate.next_agent_action(s),"verify")
        self.assertEqual(s,before)
        s["independent_actions"].remove("CI")
        s["independent_actions"].remove("verify")
        self.assertEqual(gate.next_agent_action(s),"verify")
    def test_wait_and_result(self):
        s=self.base(); s["completed_actions"].append("verify")
        self.assertEqual(gate.next_agent_action(s),"RECOVER_PENDING_RESULTS")
        del s["pending_actions"]["CI"]
        s["completed_actions"].append("CI")
        self.assertEqual(gate.next_agent_action(s),"RECHECK_STOP_EVIDENCE")
        del s["blocked_actions"]
        self.assertEqual(gate.next_agent_action(s),"review")
    def test_failure_recovery(self):
        s=self.base(); del s["pending_actions"]["CI"]
        s["blocked_actions"]["CI"]="Run failed; recovery required"
        s["independent_actions"].append("repair CI")
        self.assertEqual(gate.next_agent_action(s),"verify")
        s["completed_actions"].append("verify")
        self.assertEqual(gate.next_agent_action(s),"repair CI")
    def test_invalid(self):
        for value in (None, [], {"unknown":1}, {"review":1}, {"inspect":1}, {"CI":True}, {"CI":""}):
            s=dict(self.base(),pending_actions=value)
            self.assertEqual(gate.evaluate(s),"GATE_PENDING_ACTIONS_INVALID")
            self.assertEqual(gate.next_agent_action(s),"RECHECK_CURRENT")
    def test_stop(self):
        s=dict(phase="STOP",stop_reason="ALL_ACTIONS_BLOCKED",remaining_actions=["CI","review"],
               blocked_actions={"review":"403"},pending_actions={"CI":47576649243},
               stop_evidence="https://github.com/G-ACE-inc/server-core/issues/40",
               same_cu_actions_reviewed=True,next_action_decision="NO_RUNNABLE_ACTIONS",runnable_actions_inventory_verified=True)
        self.assertEqual(gate.evaluate(s),"STOP_PENDING_RESULTS_REMAIN")
        self.assertEqual(gate.next_agent_action(s),"RECOVER_PENDING_RESULTS")
        s["remaining_actions"].append("verify")
        self.assertEqual(gate.next_agent_action(s),"verify")
        s.update(stop_reason="MASTER_INTERRUPT",stop_evidence="Master explicitly said stop")
        self.assertEqual(gate.next_agent_action(s),"AWAIT_MASTER")
        s.update(stop_reason="VERIFIED_COMPLETE",completion_verified=True,mission_acceptance_verified=True)
        self.assertNotEqual(gate.next_agent_action(s),"MISSION_ACCEPTED")
    def test_legacy(self):
        s=self.base(); del s["pending_actions"]
        self.assertEqual(gate.next_agent_action(s),"CI")

    def test_stop_never_reselects_completed_recovery(self):
        s = dict(phase="STOP", stop_reason="ALL_ACTIONS_BLOCKED",
                 stop_evidence="https://github.com/G-ACE-inc/server-core/issues/40",
                 same_cu_actions_reviewed=True, runnable_actions_inventory_verified=True,
                 next_action_decision="NO_RUNNABLE_ACTIONS",
                 independent_actions=["record", "verify"], completed_actions=["record"],
                 remaining_actions=["record", "adopt", "verify"],
                 blocked_actions={"adopt": "HTTP 403"})
        self.assertEqual(gate.evaluate(s), "STOP_RUNNABLE_ACTIONS_REMAIN")
        self.assertEqual(gate.next_agent_action(s), "verify")
        s["pending_actions"] = {"verify": 123}
        self.assertEqual(gate.next_agent_action(s), "RECOVER_PENDING_RESULTS")
        del s["pending_actions"]
        s["remaining_actions"].remove("verify")
        self.assertEqual(gate.evaluate(s), "STOP_RUNNABLE_ACTIONS_REMAIN")
        self.assertEqual(gate.next_agent_action(s), "verify")
        s["completed_actions"].append("verify")
        self.assertEqual(gate.evaluate(s), "PASS")
        self.assertEqual(gate.next_agent_action(s), "REPORT_BLOCKER_WITH_EVIDENCE")
        s["completed_actions"] = None
        self.assertEqual(gate.next_agent_action(s), "RECHECK_CURRENT")

    def test_stop_shared_inventory_matrix(self):
        from itertools import product
        from copy import deepcopy
        names = ["record", "verify", "adopt"]
        base = dict(phase="STOP", stop_reason="ALL_ACTIONS_BLOCKED",
                    stop_evidence="https://github.com/G-ACE-inc/server-core/issues/40",
                    same_cu_actions_reviewed=True, runnable_actions_inventory_verified=True,
                    next_action_decision="NO_RUNNABLE_ACTIONS", mission_acceptance_verified=False)
        for states in product(("completed", "pending", "blocked", "runnable"), repeat=3):
            for mode in range(3):
                s = dict(base,
                    remaining_actions=[a for i,a in enumerate(names) if (i+mode)%3!=1],
                    independent_actions=[a for i,a in enumerate(names) if (i+mode)%3!=0],
                    completed_actions=[a for a,z in zip(names,states) if z=="completed"],
                    pending_actions={a:i+100 for i,(a,z) in enumerate(zip(names,states)) if z=="pending"},
                    blocked_actions={a:"observed failure" for a,z in zip(names,states) if z=="blocked"})
                expected = [a for a in dict.fromkeys(s["remaining_actions"]+s["independent_actions"])
                            if states[names.index(a)]=="runnable"]
                pair = (("STOP_RUNNABLE_ACTIONS_REMAIN", expected[0]) if expected else
                        ("STOP_PENDING_RESULTS_REMAIN", "RECOVER_PENDING_RESULTS") if s["pending_actions"] else
                        ("PASS", "REPORT_BLOCKER_WITH_EVIDENCE"))
                before = deepcopy(s)
                with self.subTest(states=states, mode=mode):
                    self.assertEqual((gate.evaluate(s), gate.next_agent_action(s)), pair)
                    self.assertEqual(s, before)

    def test_stop_shared_inventory_preserves_acceptance_boundaries(self):
        s = dict(phase="STOP", stop_reason="VERIFIED_COMPLETE",
                 stop_evidence="https://github.com/G-ACE-inc/server-core/issues/40",
                 same_cu_actions_reviewed=True, next_action_decision="MISSION_ACCEPTED",
                 remaining_actions=["record"], independent_actions=["record"],
                 completed_actions=["record"], completion_verified=True,
                 mission_acceptance_verified=True)
        self.assertEqual((gate.evaluate(s), gate.next_agent_action(s)), ("PASS", "MISSION_ACCEPTED"))
        for patch in ({"completion_verified":False}, {"mission_acceptance_verified":False},
                      {"stop_evidence":""}, {"same_cu_actions_reviewed":False},
                      {"independent_actions":["record","verify"]},
                      {"independent_actions":["record","CI"],"pending_actions":{"CI":1}},
                      {"independent_actions":["record","adopt"],"blocked_actions":{"adopt":"403"}}):
            x = dict(s, **patch)
            self.assertNotEqual(gate.evaluate(x), "PASS")
            self.assertNotEqual(gate.next_agent_action(x), "MISSION_ACCEPTED")
        for key in ("remaining_actions","independent_actions","completed_actions"):
            for value in (None, "bad", [False], [""]):
                x = dict(s, **{key:value})
                self.assertNotEqual(gate.evaluate(x), "PASS")
                self.assertNotEqual(gate.next_agent_action(x), "MISSION_ACCEPTED")
        s.update(stop_reason="MASTER_INTERRUPT", stop_evidence="Master explicitly said stop",
                 mission_acceptance_verified=False, independent_actions=["record","CI"],
                 pending_actions={"CI":1})
        self.assertEqual((gate.evaluate(s), gate.next_agent_action(s)), ("PASS", "AWAIT_MASTER"))

    def test_start_and_failure_share_inventory_without_weakening_receipts(self):
        base = dict(phase="START", profile="GPT_CHAT", manifest_verified=True,
                    rule_plane_read=True, current_verified=True, purpose_verified=True,
                    cu_verified=True, purpose_cu_aligned=True,
                    source_evidence="https://github.com/G-ACE-inc/server-core/issues/40",
                    remaining_actions=["record", "adopt", "review"],
                    independent_actions=["CI"], completed_actions=["record"],
                    blocked_actions={"adopt":"HTTP 403"}, pending_actions={"CI":47582394367})
        self.assertEqual((gate.evaluate(base), gate.next_agent_action(base)), ("PASS", "review"))
        self.assertEqual(gate.next_agent_action(dict(base, remaining_actions=["record", "adopt"])),
                         "RECOVER_PENDING_RESULTS")
        self.assertEqual(gate.next_agent_action(dict(base, manifest_verified=False)),
                         "RECHECK_CURRENT_AND_DESIGN")
        self.assertEqual(gate.next_agent_action(dict(base, design_status="DESIGN_DRIFT")),
                         "RECHECK_CURRENT_AND_DESIGN")
        self.assertEqual(gate.next_agent_action(dict(base, pending_actions={}, remaining_actions=["record","adopt"],
                                                     independent_actions=[])), "RECHECK_STOP_EVIDENCE")
        for patch in ({"remaining_actions":[None]}, {"independent_actions":"CI"},
                      {"completed_actions":[False]}):
            bad = dict(base, blocked_actions={}, pending_actions={}, **patch)
            self.assertNotEqual(gate.evaluate(bad), "PASS")
            self.assertEqual(gate.next_agent_action(bad), "RECHECK_CURRENT_AND_DESIGN")

        failed = dict(phase="FAILURE", failed_step="adoption", failure_evidence="HTTP 403",
                      independent_actions=["CI"], completed_actions=[],
                      remaining_actions=["adopt","review"], blocked_actions={"adopt":"HTTP 403"},
                      pending_actions={"CI":47582394367}, next_action="CI")
        self.assertEqual(gate.evaluate(failed), "FAILURE_NEXT_NOT_IN_AVAILABLE_ACTIONS")
        self.assertEqual(gate.next_agent_action(failed), "review")
        self.assertEqual(gate.next_agent_action(dict(failed, remaining_actions=["adopt"])),
                         "RECOVER_PENDING_RESULTS")
        self.assertEqual(gate.next_agent_action(dict(failed, next_action="unregistered")),
                         "INSPECT_FAILURE_EVIDENCE")
        self.assertEqual(gate.next_agent_action(dict(failed, failure_evidence="")),
                         "INSPECT_FAILURE_EVIDENCE")
        blocked = dict(failed, pending_actions={}, blocked_actions={"adopt":"HTTP 403","CI":"confirmed failure"})
        self.assertEqual(gate.next_agent_action(blocked), "review")
        self.assertEqual(gate.next_agent_action(dict(blocked, remaining_actions=["adopt"])),
                         "RECHECK_STOP_EVIDENCE")
        prior = dict(failed, independent_actions=["record","CI"], completed_actions=["record"])
        self.assertEqual(gate.next_agent_action(prior), "review")
        self.assertNotEqual(gate.evaluate(prior), "PASS")
        receipt = dict(failed, pending_actions={}, completed_actions=["CI"],
                       next_action_evidence="https://github.com/G-ACE-inc/server-core/issues/40")
        self.assertEqual((gate.evaluate(receipt),gate.next_agent_action(receipt)), ("PASS","review"))
        self.assertEqual(gate.next_agent_action(dict(receipt,next_action_evidence="")),
                         "INSPECT_FAILURE_EVIDENCE")
        invalid = dict(failed, independent_actions=["CI","repair"], remaining_actions=[None],
                       pending_actions={}, blocked_actions={})
        self.assertEqual(gate.next_agent_action(invalid), "INSPECT_FAILURE_EVIDENCE")

    def test_start_stop_inventory_matrix(self):
        from itertools import product
        from copy import deepcopy
        names = ["record", "verify", "adopt"]
        start = dict(phase="START", profile="GPT_CHAT", manifest_verified=True,
                     rule_plane_read=True, current_verified=True, purpose_verified=True,
                     cu_verified=True, purpose_cu_aligned=True,
                     source_evidence="https://github.com/G-ACE-inc/server-core/issues/40")
        stop = dict(phase="STOP", stop_reason="ALL_ACTIONS_BLOCKED",
                    stop_evidence=start["source_evidence"], same_cu_actions_reviewed=True,
                    runnable_actions_inventory_verified=True, next_action_decision="NO_RUNNABLE_ACTIONS")
        for states in product(("completed","pending","blocked","runnable"), repeat=3):
            for mode in range(3):
                inventory = dict(
                    remaining_actions=[a for i,a in enumerate(names) if (i+mode)%3!=1],
                    independent_actions=[a for i,a in enumerate(names) if (i+mode)%3!=0],
                    completed_actions=[a for a,z in zip(names,states) if z=="completed"],
                    pending_actions={a:i+100 for i,(a,z) in enumerate(zip(names,states)) if z=="pending"},
                    blocked_actions={a:"observed failure" for a,z in zip(names,states) if z=="blocked"})
                runnable = [a for a in dict.fromkeys(inventory["remaining_actions"]+inventory["independent_actions"])
                            if states[names.index(a)]=="runnable"]
                a,b = dict(start,**inventory),dict(stop,**inventory)
                before = deepcopy((a,b))
                expected_start = (runnable[0] if runnable else "RECOVER_PENDING_RESULTS" if inventory["pending_actions"]
                                  else "RECHECK_STOP_EVIDENCE" if inventory["blocked_actions"] else "CONTINUE_OWNED_CU")
                expected_stop = (runnable[0] if runnable else "RECOVER_PENDING_RESULTS" if inventory["pending_actions"]
                                 else "REPORT_BLOCKER_WITH_EVIDENCE")
                with self.subTest(states=states,mode=mode):
                    self.assertEqual(gate.evaluate(a),"PASS")
                    self.assertEqual(gate.next_agent_action(a),expected_start)
                    self.assertEqual(gate.next_agent_action(b),expected_stop)
                    self.assertEqual((a,b),before)



class GoalPlanningTests(unittest.TestCase):
    scope = {"current":"https://github.com/G-ACE-inc/server-core/issues/40",
             "intent":"CU40 current approved scope"}

    def state(self):
        return dict(scope=dict(self.scope), phase="START", profile="GPT_CHAT", manifest_verified=True,
                    rule_plane_read=True, current_verified=True, purpose_verified=True,
                    cu_verified=True, purpose_cu_aligned=True,
                    source_evidence="https://github.com/G-ACE-inc/server-core/issues/40",
                    remaining_actions=["repeat green test", "deploy", "implement",
                                       "reuse fixture", "verify UI", "verify API", "unmapped"],
                    independent_actions=[], completed_actions=[])

    def goal(self):
        def op(requirements, deps, resources, reuse=False):
            return dict(requirements=requirements, depends_on=deps, resources=resources, reuse=reuse,
                        owner_current=self.scope["current"], intent=self.scope["intent"], effect="mutate")
        return dict(scope=dict(self.scope), objective="Deliver full product",
                    requirements={"existing": {"status":"VERIFIED","evidence":"test run readback","revision":"a"},
                                  "runtime": {"status":"MISSING"},
                                  "ui": {"status":"MISSING"}, "api":{"status":"MISSING"},
                                  "other":{"status":"UNKNOWN"}},
                    actions={"repeat green test":op(["existing"], [], ["test"]),
                             "deploy":op(["runtime"], ["implement"], ["service"]),
                             "implement":op([], ["reuse fixture"], ["repo"]),
                             "reuse fixture":op([], [], ["fixture"], True),
                             "verify UI":op(["ui"], [], ["browser"]),
                             "verify API":op(["api"], [], ["api"])})

    def method_routes(self):
        state, goal = self.state(), self.goal()
        state["remaining_actions"] = ["build prerequisite", "build", "configure",
                                      "reuse", "verify UI"]
        goal["requirements"] = {"runtime":{"status":"MISSING"}, "ui":{"status":"MISSING"}}
        template = goal["actions"]["verify UI"]
        def op(reqs, deps, resource, route=None, basis=None):
            item = dict(template, requirements=reqs, depends_on=deps, resources=[resource])
            if route:
                item["method_choice"] = dict(unit="runtime feature", route=route, basis=basis,
                                             evidence="verified existing design and asset", revision="rev")
            return item
        goal["actions"] = {
            "build prerequisite":op([], [], "setup"),
            "build":op(["runtime"], ["build prerequisite"], "build", "IMPLEMENT", "custom generator"),
            "configure":op(["runtime"], [], "config", "CONFIGURE", "existing connection"),
            "reuse":op(["runtime"], [], "reuse", "REUSE", "existing module"),
            "verify UI":op(["ui"], [], "browser")}
        return state, goal

    def test_method_choice_reuses_complete_asset_without_redundant_build(self):
        state, goal = self.method_routes()
        plan = gate.plan_goal_actions(state, goal)
        self.assertIn("reuse", plan["ready_actions"])
        self.assertIn("verify UI", plan["ready_actions"])
        self.assertNotIn("configure", plan["ready_actions"])
        self.assertNotIn("build prerequisite", plan["ready_actions"])
        self.assertEqual(plan["missing_requirements"], ["runtime", "ui"])

    def test_method_choice_does_not_defer_free_route_for_occupied_resource(self):
        state, goal = self.method_routes()
        # An independently dispatched operation holds the preferred reuse
        # resource, but a caller-verified equivalent configuration is free.
        name = "existing observation"
        state["independent_actions"].append(name)
        goal["actions"][name] = dict(goal["actions"]["verify UI"],
                                     requirements=[], resources=["reuse"], effect="observe")
        state["pending_actions"] = {name: 123}
        state["pending_bindings"] = {name: gate.pending_binding(goal, name, 123)}
        plan = gate.plan_goal_actions(state, goal, live={name: 123})
        self.assertCountEqual(plan["ready_actions"], ["configure", "verify UI"])
        self.assertEqual(plan["pending_actions"], {name: 123})
        self.assertEqual(plan["missing_requirements"], ["runtime", "ui"])
        self.assertNotIn("build prerequisite", plan["ready_actions"])
        # Preserve dispatch-time resources even if a later projection changes.
        goal["actions"][name]["resources"] = ["different"]
        self.assertCountEqual(gate.plan_goal_actions(state, goal)["ready_actions"],
                              ["configure", "verify UI"])
        # When the independent operation settles, prefer reuse as before.
        state["pending_actions"] = {}
        state["pending_bindings"] = {}
        state["completed_actions"] = [name]
        self.assertCountEqual(gate.plan_goal_actions(state, goal)["ready_actions"],
                              ["reuse", "verify UI"])

    def test_method_choice_uses_free_alternative_after_independent_selection(self):
        state, goal = self.method_routes()
        goal["requirements"] = {"ui":{"status":"MISSING"}, "runtime":{"status":"MISSING"}}
        goal["actions"]["verify UI"]["resources"] = ["reuse"]
        plan = gate.plan_goal_actions(state, goal)
        self.assertEqual(plan["ready_actions"], ["verify UI", "configure"])
        self.assertIn("reuse", plan["deferred_method_alternatives"])
        self.assertNotIn("configure", plan["deferred_method_alternatives"])
        self.assertNotIn("build prerequisite", plan["ready_actions"])
        self.assertEqual(plan["missing_requirements"], ["ui", "runtime"])
        self.assertEqual(set(plan["dispatch_bindings"]), {"verify UI", "configure"})

    def test_method_choice_uses_free_alternative_across_equivalent_groups(self):
        state, goal = self.method_routes()
        goal["requirements"] = {"ui":{"status":"MISSING"}, "runtime":{"status":"MISSING"}}
        goal["actions"]["verify UI"]["resources"] = ["reuse"]
        goal["actions"]["verify UI"]["method_choice"] = dict(
            unit="ui feature", route="REUSE", basis="existing browser", evidence="verified design", revision="rev")
        goal["actions"]["configure UI"] = dict(goal["actions"]["verify UI"],
            resources=["browser"], method_choice=dict(unit="ui feature", route="CONFIGURE",
            basis="existing UI connection", evidence="verified design", revision="rev"))
        state["remaining_actions"].append("configure UI")
        plan = gate.plan_goal_actions(state, goal)
        self.assertEqual(plan["ready_actions"], ["verify UI", "configure"])
        self.assertIn("configure UI", plan["deferred_method_alternatives"])
        self.assertIn("reuse", plan["deferred_method_alternatives"])
        self.assertNotIn("configure", plan["deferred_method_alternatives"])
        self.assertEqual(set(plan["dispatch_bindings"]), {"verify UI", "configure"})

    def test_method_choice_retains_failure_across_local_retry_and_renamed_action(self):
        state, goal = self.method_routes()
        goal["outcomes"] = {"reuse":dict(kind="NO_PROGRESS", fingerprint="no functional effect",
            method="reuse", condition="unchanged", evidence="functional test", revision="rev")}
        first = gate.plan_goal_actions(state, goal)
        self.assertIn("configure", first["ready_actions"])
        self.assertNotIn("build prerequisite", first["ready_actions"])
        goal["previous"] = first["snapshot"]
        del goal["outcomes"]
        state["remaining_actions"][3] = "another local patch"
        item = goal["actions"].pop("reuse")
        item["retry_context"] = dict(fingerprint="new patch", evidence="new commit", revision="rev2")
        goal["actions"]["another local patch"] = item
        plan = gate.plan_goal_actions(state, goal)
        self.assertIn("another local patch", plan["stalled_actions"])
        self.assertIn("configure", plan["ready_actions"])

    def test_verified_changed_strategy_basis_releases_same_named_operation(self):
        state, goal = self.method_routes()
        goal["outcomes"] = {"reuse": dict(kind="NO_PROGRESS", fingerprint="old asset failed",
            method="reuse", condition="unchanged", evidence="original result", revision="rev")}
        first = gate.plan_goal_actions(state, goal)
        self.assertIn("reuse", first["stalled_actions"])
        goal["previous"] = first["snapshot"]
        del goal["outcomes"]
        goal["actions"]["reuse"]["method_choice"].update(
            basis="different verified module", evidence="new module inspection", revision="rev2")
        plan = gate.plan_goal_actions(state, goal)
        self.assertNotIn("reuse", plan["stalled_actions"])
        self.assertIn("reuse", plan["ready_actions"])
        self.assertIn("verify UI", plan["ready_actions"])
        self.assertEqual(len(plan["snapshot"]["failed_methods"]["reuse"]), 1)

    def test_distinct_strategy_failures_survive_same_operation_and_local_retry(self):
        state, goal = self.method_routes()
        goal["outcomes"] = {"reuse": dict(kind="NO_PROGRESS", fingerprint="old asset failed",
            method="reuse", condition="unchanged", evidence="original result", revision="rev")}
        first = gate.plan_goal_actions(state, goal)
        goal["previous"] = first["snapshot"]
        goal["actions"]["reuse"]["method_choice"].update(
            basis="different verified module", evidence="new module inspection", revision="rev2")
        goal["outcomes"]["reuse"].update(fingerprint="new asset failed",
                                        evidence="new functional result", revision="rev2")
        second = gate.plan_goal_actions(state, goal)
        failures = second["snapshot"]["failed_methods"]["reuse"]
        self.assertEqual({f["method_key"][-1] for f in failures},
                         {"existing module", "different verified module"})
        goal["previous"] = second["snapshot"]
        del goal["outcomes"]
        state["remaining_actions"][3] = "renamed operation"
        item = goal["actions"].pop("reuse")
        item["retry_context"] = dict(fingerprint="local retry", evidence="local patch", revision="rev3")
        goal["actions"]["renamed operation"] = item
        third = gate.plan_goal_actions(state, goal)
        self.assertIn("renamed operation", third["stalled_actions"])
        self.assertIn("configure", third["ready_actions"])
        item["method_choice"]["basis"] = "existing module"
        fourth = gate.plan_goal_actions(state, goal)
        self.assertIn("renamed operation", fourth["stalled_actions"])
        self.assertIn("verify UI", fourth["ready_actions"])

    def test_unknown_replacement_does_not_attribute_old_failure_to_new_strategy(self):
        state, goal = self.method_routes()
        goal["outcomes"] = {"reuse": dict(kind="NO_PROGRESS", fingerprint="old asset failed",
            method="reuse", condition="unchanged", evidence="original result", revision="rev")}
        first = gate.plan_goal_actions(state, goal)
        goal["previous"] = first["snapshot"]
        goal["actions"]["reuse"]["method_choice"].update(
            basis="different verified module", evidence="new module inspection", revision="rev2")
        goal["outcomes"]["reuse"] = dict(kind="UNKNOWN", fingerprint="not run yet", method="reuse")
        second = gate.plan_goal_actions(state, goal)
        self.assertIn("reuse", second["ready_actions"])
        self.assertEqual([f["method_key"][-1] for f in
                          second["snapshot"]["failed_methods"]["reuse"]], ["existing module"])

    def test_method_choice_does_not_prefer_excluded_completed_dependency(self):
        # PR426: an explicitly excluded completed prerequisite is not reusable.
        # PR427: choose a verified equivalent route only when it is viable.
        state, goal = self.method_routes()
        state["completed_actions"] = ["build prerequisite"]
        goal["actions"]["build prerequisite"]["intent"] = "superseded scope"
        goal["actions"]["reuse"]["depends_on"] = ["build prerequisite"]
        plan = gate.plan_goal_actions(state, goal)
        self.assertIn("configure", plan["ready_actions"])
        self.assertIn("verify UI", plan["ready_actions"])
        self.assertNotIn("reuse", plan["ready_actions"])
        self.assertNotIn("build prerequisite", plan["ready_actions"])

    def test_method_choice_unready_alternatives_do_not_start_competing_preparation(self):
        state, goal = self.method_routes()
        for route in ("reuse", "configure"):
            prep = route + " preparation"
            state["remaining_actions"].append(prep)
            goal["actions"][prep] = dict(goal["actions"]["build prerequisite"], resources=[prep])
            goal["actions"][route]["depends_on"] = [prep]
        plan = gate.plan_goal_actions(state, goal)
        self.assertEqual(plan["ready_actions"], ["verify UI"])
        self.assertTrue(plan["replan_needed"])
        self.assertEqual(plan["missing_requirements"], ["runtime", "ui"])
        # Caller verifies the shorter complete route and updates only its mapping.
        for route in ("reuse", "build"):
            del goal["actions"][route]
        revised = gate.plan_goal_actions(state, goal)
        self.assertIn("configure preparation", revised["ready_actions"])
        self.assertIn("verify UI", revised["ready_actions"])
        self.assertNotIn("reuse preparation", revised["ready_actions"])
        self.assertNotIn("build prerequisite", revised["ready_actions"])

    def test_method_choice_unready_alternatives_keep_shared_prerequisite(self):
        state, goal = self.method_routes()
        for route in ("reuse", "configure"):
            goal["actions"][route]["depends_on"] = ["build prerequisite"]
        plan = gate.plan_goal_actions(state, goal)
        self.assertCountEqual(plan["ready_actions"], ["build prerequisite", "verify UI"])
        self.assertTrue(plan["replan_needed"])
        state["completed_actions"] = ["build prerequisite"]
        next_plan = gate.plan_goal_actions(state, goal)
        self.assertIn("reuse", next_plan["ready_actions"])
        self.assertNotIn("configure", next_plan["ready_actions"])

    def test_method_choice_only_remaining_unready_route_keeps_its_preparation(self):
        state, goal = self.method_routes()
        state["blocked_actions"] = {"configure": "verified unavailable",
                                    "reuse": "verified unavailable"}
        plan = gate.plan_goal_actions(state, goal)
        self.assertIn("build prerequisite", plan["ready_actions"])
        self.assertIn("verify UI", plan["ready_actions"])

    def test_method_choice_unready_route_excludes_impossible_dependency_paths(self):
        for defect in ("unmapped", "blocked", "excluded", "cycle", "stalled"):
            with self.subTest(defect=defect):
                state, goal = self.method_routes()
                goal["actions"]["configure"]["depends_on"] = ["missing setup"]
                goal["actions"]["reuse"]["depends_on"] = ["bad setup"]
                state["remaining_actions"].extend(["bad setup", "nested setup"])
                template = goal["actions"]["build prerequisite"]
                goal["actions"]["bad setup"] = dict(template, depends_on=["nested setup"])
                goal["actions"]["nested setup"] = dict(template, resources=["nested"])
                if defect == "unmapped":
                    del goal["actions"]["nested setup"]
                elif defect == "blocked":
                    state["blocked_actions"] = {"nested setup": "verified unavailable"}
                elif defect == "excluded":
                    goal["actions"]["nested setup"]["intent"] = "old scope"
                elif defect == "cycle":
                    goal["actions"]["nested setup"]["depends_on"] = ["bad setup"]
                else:
                    goal["outcomes"] = {"nested setup": dict(kind="FAILURE",
                        fingerprint="same failure", method="nested setup", evidence="verified result",
                        revision="rev")}
                plan = gate.plan_goal_actions(state, goal)
                self.assertCountEqual(plan["ready_actions"], ["build prerequisite", "verify UI"])
                self.assertEqual(plan["missing_requirements"], ["runtime", "ui"])

    def test_method_choice_keeps_transitive_shared_preparation_without_private_setup(self):
        state, goal = self.method_routes()
        template = goal["actions"]["build prerequisite"]
        state["remaining_actions"].extend(["reuse preparation", "configure preparation", "shared root"])
        for route, prep in (("reuse", "reuse preparation"), ("configure", "configure preparation")):
            goal["actions"][route]["depends_on"] = [prep]
            goal["actions"][prep] = dict(template, depends_on=["shared root"], resources=[prep])
        goal["actions"]["build prerequisite"]["depends_on"] = ["shared root"]
        goal["actions"]["shared root"] = dict(template, depends_on=[], resources=["common"])
        plan = gate.plan_goal_actions(state, goal)
        self.assertCountEqual(plan["ready_actions"], ["shared root", "verify UI"])
        self.assertTrue(plan["replan_needed"])
        self.assertCountEqual(plan["deferred_method_alternatives"], ["reuse", "configure", "build"])

    def test_method_choice_keeps_feasible_reopened_observation(self):
        state, goal = self.method_routes()
        state["completed_actions"] = ["build prerequisite"]
        item = goal["actions"]["build prerequisite"]
        item["effect"] = "observe"
        item["retry_context"] = dict(fingerprint="changed input", evidence="actual diff", revision="rev2")
        for route in ("reuse", "configure"):
            goal["actions"][route]["depends_on"] = ["unmapped setup"]
        plan = gate.plan_goal_actions(state, goal)
        self.assertEqual(plan["reopen_completed_actions"], ["build prerequisite"])
        self.assertCountEqual(plan["ready_actions"], ["build prerequisite", "verify UI"])
        self.assertEqual(state["completed_actions"], ["build prerequisite"])

    def test_method_choice_preserves_independent_required_work(self):
        state, goal = self.method_routes()
        goal["actions"]["configure"]["method_choice"]["unit"] = "different necessary effect"
        goal["actions"]["verify UI"]["depends_on"] = ["build"]
        plan = gate.plan_goal_actions(state, goal)
        self.assertIn("configure", plan["ready_actions"])
        self.assertIn("build prerequisite", plan["ready_actions"])
        self.assertIn("reuse", plan["ready_actions"])

    def test_method_choice_does_not_duplicate_bound_pending_route(self):
        state, goal = self.method_routes()
        state["pending_actions"] = {"configure":123}
        state["pending_bindings"] = {"configure":gate.pending_binding(goal,"configure",123)}
        plan = gate.plan_goal_actions(state, goal, live={"configure":123})
        self.assertEqual(plan["ready_actions"], ["verify UI"])
        self.assertEqual(plan["pending_actions"], {"configure":123})

    def test_scoped_start_design_denial_keeps_independent_observations(self):
        state, goal = self.state(), self.goal()
        state.update(mutation_scope="design_changing", design_status="DESIGN_NOT_VERIFIED",
                     design_adoption="UNKNOWN", implementation_context="adopted_main_implementation")
        for name in ("verify UI", "verify API"):
            goal["actions"][name]["effect"] = "observe"
        # Design admission for the original mutation stays denied.
        self.assertEqual(gate.evaluate(state), "START_DESIGN_NOT_VERIFIED_BLOCK")
        plan = gate.plan_goal_actions(state, goal)
        self.assertEqual(plan["ready_actions"], ["verify UI", "verify API"])
        self.assertEqual(set(plan["dispatch_bindings"]), {"verify UI", "verify API"})
        self.assertEqual(plan["missing_requirements"], ["runtime", "ui", "api", "other"])
        self.assertTrue(plan["replan_needed"])
        self.assertEqual(gate.next_agent_action(state), "RECHECK_CURRENT_AND_DESIGN")
        # Only the read-only operation whose own dependencies are satisfied
        # may proceed. A dependency on the denied mutation is not satisfied.
        goal["actions"]["verify API"]["depends_on"] = ["implement"]
        self.assertEqual(gate.plan_goal_actions(state, goal)["ready_actions"], ["verify UI"])

    def test_scoped_design_denial_never_bypasses_rule_or_scope_admission(self):
        state, goal = self.state(), self.goal()
        state.update(mutation_scope="design_changing", design_status="DESIGN_DRIFT",
                     design_adoption="ADOPTED_MAIN", implementation_context="adopted_main_implementation")
        goal["actions"]["verify UI"]["effect"] = "observe"
        for key, value in (("rule_plane_read", False), ("current_verified", False),
                           ("purpose_cu_aligned", False), ("claimed_adopted_without_merge", True)):
            with self.subTest(key=key):
                self.assertEqual(gate.plan_goal_actions({**state, key:value}, goal)["ready_actions"], [])
        self.assertEqual(gate.plan_goal_actions({**state, "scope":{"current":self.scope["current"], "intent":"other"}}, goal)["ready_actions"], [])
        # Pending resources still prevent conflicting observations.
        state["pending_actions"] = {"verify API":123}
        goal["actions"]["verify API"]["resources"] = ["browser"]
        state["pending_bindings"] = {"verify API":gate.pending_binding(goal, "verify API", 123)}
        self.assertEqual(gate.plan_goal_actions(state, goal)["ready_actions"], [])
        self.assertEqual(gate.plan_goal_actions(state, goal)["pending_actions"], {"verify API":123})

    def test_scoped_start_design_denial_recovers_pending_when_no_observation_ready(self):
        state, goal = self.state(), self.goal()
        state.update(mutation_scope="design_changing", design_status="DESIGN_NOT_VERIFIED",
                     design_adoption="UNKNOWN", implementation_context="adopted_main_implementation")
        goal["actions"]["verify UI"]["effect"] = "observe"
        goal["actions"]["verify API"]["resources"] = ["browser"]
        state["pending_actions"] = {"verify API":123}
        state["pending_bindings"] = {"verify API":gate.pending_binding(goal, "verify API", 123)}
        # A previously dispatched operation can be observed without admitting
        # any new design-changing mutation, even when the only other read
        # conflicts with its bound resource.
        self.assertEqual(gate.evaluate(state), "START_DESIGN_NOT_VERIFIED_BLOCK")
        plan = gate.plan_goal_actions(state, goal)
        self.assertEqual(plan["ready_actions"], [])
        self.assertEqual(plan["dispatch_bindings"], {})
        self.assertEqual(plan["pending_actions"], {"verify API":123})
        self.assertTrue(plan["replan_needed"])
        self.assertEqual(plan["next_action"], "RECOVER_PENDING_RESULTS")
        self.assertEqual(gate.next_agent_action(state), "RECHECK_CURRENT_AND_DESIGN")
        # Invalid entry and stale scope still get no scoped recovery advice.
        for key, value in (("rule_plane_read", False), ("current_verified", False),
                           ("purpose_cu_aligned", False), ("claimed_adopted_without_merge", True)):
            with self.subTest(key=key):
                denied = gate.plan_goal_actions({**state, key:value}, goal)
                self.assertEqual(denied["next_action"], "RECHECK_CURRENT_AND_DESIGN")
                self.assertEqual(denied["ready_actions"], [])
        stale = gate.plan_goal_actions({**state, "scope":dict(self.scope, intent="other")}, goal)
        self.assertEqual(stale["next_action"], "REPLAN_GOAL_ACTIONS")
        self.assertEqual(stale["ready_actions"], [])

    def test_backward_goal_batch_preserves_inventory_and_omissions(self):
        from copy import deepcopy
        state, goal = self.state(), self.goal()
        before = deepcopy((state, goal))
        self.assertEqual(gate.next_agent_action(state), "repeat green test")
        result = gate.plan_goal_actions(state, goal)
        self.assertEqual(result["ready_actions"], ["reuse fixture","verify UI","verify API"])
        self.assertEqual(result["unmapped_requirements"], ["other"])
        self.assertEqual(result["unmapped_actions"], ["unmapped"])
        self.assertEqual(result["missing_requirements"], ["runtime","ui","api","other"])
        self.assertEqual(result["completion_claim"], "REQUIRES_ACTUAL_ACCEPTANCE_AUDIT")
        self.assertEqual((state, goal), before)

    def test_refill_and_resources_after_actual_outcome(self):
        state, goal = self.state(), self.goal()
        state["completed_actions"] = ["reuse fixture"]
        state["pending_actions"] = {"verify UI":123}
        goal["actions"]["verify API"]["resources"] = ["browser"]
        result = gate.plan_goal_actions(state, goal, live={"verify UI":123})
        self.assertEqual(result["ready_actions"], ["implement"])
        self.assertEqual(result["progress"], "VERIFIED_WAIT")
        self.assertEqual(result["pending_actions"], {"verify UI":123})
        state["completed_actions"].append("implement")
        result = gate.plan_goal_actions(state, goal)
        self.assertEqual(result["ready_actions"], ["deploy"])

    def test_no_progress_replans_without_stopping(self):
        state, goal = self.state(), self.goal()
        goal["outcomes"] = {"implement":"same failure"}
        goal["previous"] = {"verified":["existing"], "outcomes":{"implement":"same failure"}}
        result = gate.plan_goal_actions(state, goal)
        self.assertEqual(result["progress"], "NO_PROGRESS")
        self.assertTrue(result["replan_needed"])
        self.assertIn("reuse fixture", result["ready_actions"])
        goal["outcomes"]["implement"] = "different observed result"
        self.assertEqual(gate.plan_goal_actions(state, goal)["progress"], "NO_PROGRESS")
        goal["outcomes"]["implement"] = "same failure"
        state["pending_actions"] = {"verify UI":123}
        self.assertEqual(gate.plan_goal_actions(state, goal)["progress"], "NO_PROGRESS")
        self.assertEqual(gate.plan_goal_actions(state, goal, live={"verify UI":"123"})["progress"], "NO_PROGRESS")
        self.assertEqual(gate.plan_goal_actions(state, goal, live={"verify UI":123})["progress"], "VERIFIED_WAIT")

    def test_unmapped_acceptance_requires_replan_before_all_blocked_advice(self):
        state, goal = self.state(), self.goal()
        state.update(phase="STOP", stop_reason="ALL_ACTIONS_BLOCKED",
                     stop_evidence=self.scope["current"],
                     same_cu_actions_reviewed=True,
                     runnable_actions_inventory_verified=True,
                     next_action_decision="NO_RUNNABLE_ACTIONS",
                     remaining_actions=["verify API"], independent_actions=[],
                     blocked_actions={"verify API":"observed provider outage"})
        goal["requirements"] = {"api":{"status":"MISSING"}, "ui":{"status":"MISSING"}}
        goal["actions"] = {"verify API":goal["actions"]["verify API"]}
        # A legacy receipt checks its supplied inventory, not the full goal.
        self.assertEqual(gate.evaluate(state), "PASS")
        plan = gate.plan_goal_actions(state, goal)
        self.assertEqual(plan["unmapped_requirements"], ["ui"])
        self.assertTrue(plan["replan_needed"])
        self.assertEqual(plan["next_action"], "REPLAN_GOAL_ACTIONS")
        # An explicitly mapped, genuinely blocked obligation can still be
        # handed back with evidence. No dispatch or authority is invented.
        state["remaining_actions"].append("verify UI")
        state["blocked_actions"]["verify UI"] = "observed browser outage"
        goal["actions"]["verify UI"] = self.goal()["actions"]["verify UI"]
        self.assertEqual(gate.plan_goal_actions(state, goal)["next_action"],
                         "REPORT_BLOCKER_WITH_EVIDENCE")
        state.update(stop_reason="MASTER_INTERRUPT", stop_evidence="Master said stop")
        self.assertEqual(gate.plan_goal_actions(state, goal)["next_action"], "AWAIT_MASTER")

    def test_missing_evidence_and_master_interrupt(self):
        state, goal = self.state(), self.goal()
        goal["requirements"]["existing"].pop("revision")
        self.assertIn("existing", gate.plan_goal_actions(state, goal)["missing_requirements"])
        state.update(phase="STOP", stop_reason="MASTER_INTERRUPT", stop_evidence="Master explicitly said stop")
        result = gate.plan_goal_actions(state, goal)
        self.assertEqual(result["ready_actions"], [])
        self.assertEqual(result["legacy_next_action"], "AWAIT_MASTER")
        self.assertEqual(gate.evaluate(state), "PASS")

    def test_blocked_dependencies_and_cycle_do_not_claim_completion(self):
        state, goal = self.state(), self.goal()
        state["blocked_actions"] = {"reuse fixture":"observed failure"}
        self.assertEqual(gate.plan_goal_actions(state, goal)["ready_actions"], ["verify UI","verify API"])
        goal["actions"]["reuse fixture"]["depends_on"] = ["deploy"]
        result = gate.plan_goal_actions(state, goal)
        self.assertIn("runtime", result["missing_requirements"])
        self.assertNotIn("deploy", result["ready_actions"])

    def test_pending_remote_jobs_do_not_exhaust_native_batch(self):
        state, goal = self.state(), self.goal()
        for i in range(5):
            name = "remote CI " + str(i)
            state["independent_actions"].append(name)
            state.setdefault("pending_actions", {})[name] = 100 + i
            goal["actions"][name] = dict(requirements=[], depends_on=[],
                                         resources=["remote" + str(i)], effect="observe",
                                         owner_current=self.scope["current"], intent=self.scope["intent"])
        result = gate.plan_goal_actions(state, goal)
        self.assertEqual(result["ready_actions"], ["reuse fixture","verify UI","verify API"])
        self.assertEqual(len(result["pending_actions"]), 5)

    def test_goal_identity_change_is_not_progress_or_completion(self):
        state, goal = self.state(), self.goal()
        goal["previous"] = gate.plan_goal_actions(state, goal)["snapshot"]
        goal["objective"] = "Changed objective"
        result = gate.plan_goal_actions(state, goal)
        self.assertEqual(result["progress"], "UNKNOWN")
        self.assertTrue(result["goal_identity_changed"])
        self.assertTrue(result["replan_needed"])

    def test_new_run_identifier_is_not_a_semantic_observation(self):
        state, goal = self.state(), self.goal()
        goal["outcomes"] = {"new-run-123":"same failure"}
        with self.assertRaisesRegex(ValueError, "GOAL_OBSERVATION_OUTSIDE_INVENTORY"):
            gate.plan_goal_actions(state, goal)

    def test_unknown_resource_scope_is_not_parallelized(self):
        state, goal = self.state(), self.goal()
        state["pending_actions"] = {"verify UI":123}
        goal["actions"]["verify UI"]["resources"] = []
        self.assertEqual(gate.plan_goal_actions(state, goal)["ready_actions"], [])
        self.assertEqual(gate.plan_goal_actions(state, goal)["pending_actions"], {"verify UI":123})

    def test_planner_does_not_call_legacy_priority_selector(self):
        from unittest.mock import patch
        state, goal = self.state(), self.goal()
        with patch.object(gate, "next_agent_action", side_effect=AssertionError("legacy selector")):
            self.assertEqual(gate.plan_goal_actions(state, goal)["ready_actions"],
                             ["reuse fixture", "verify UI", "verify API"])
            self.assertEqual(gate.receipt_only_action(state), "REPLAN_GOAL_ACTIONS")

    def test_scope_required_and_legacy_receipt_not_dispatch(self):
        state, goal = self.state(), self.goal()
        del goal["scope"]
        with self.assertRaisesRegex(ValueError, "GOAL_SCOPE_INVALID"):
            gate.plan_goal_actions(state, goal)
        self.assertEqual(gate.receipt_only_action(state), "REPLAN_GOAL_ACTIONS")
        goal = self.goal()
        del state["scope"]
        plan = gate.plan_goal_actions(state, goal)
        self.assertTrue(plan["scope_reprojection_required"])
        self.assertEqual(plan["ready_actions"], [])
        self.assertEqual(plan["next_action"], "REPLAN_GOAL_ACTIONS")

    def test_cross_cu_mutation_and_stale_intent_are_excluded(self):
        state, goal = self.state(), self.goal()
        other = "https://github.com/seigo-gace/ai-core/issues/1"
        goal["actions"]["verify UI"]["owner_current"] = other
        goal["actions"]["verify API"]["intent"] = "superseded intent"
        plan = gate.plan_goal_actions(state, goal)
        self.assertEqual(plan["out_of_scope_actions"], ["verify UI", "verify API"])
        self.assertEqual(plan["ready_actions"], ["reuse fixture"])
        self.assertEqual(plan["next_action"], "reuse fixture")
        self.assertIsNone(plan["legacy_next_action"])
        goal["actions"]["verify UI"]["effect"] = "observe"
        self.assertIn("verify UI", gate.plan_goal_actions(state, goal)["ready_actions"])

    def test_scope_change_does_not_replay_old_inventory_after_new_snapshot(self):
        state, goal = self.state(), self.goal()
        goal["previous"] = gate.plan_goal_actions(state, goal)["snapshot"]
        goal["scope"]["intent"] = "Master corrected scope"
        first = gate.plan_goal_actions(state, goal)
        self.assertTrue(first["goal_identity_changed"])
        self.assertEqual(first["next_action"], "REPLAN_GOAL_ACTIONS")
        goal["previous"] = first["snapshot"]
        for item in goal["actions"].values():
            item["intent"] = goal["scope"]["intent"]
        second = gate.plan_goal_actions(state, goal)
        self.assertTrue(second["scope_reprojection_required"])
        self.assertEqual(second["ready_actions"], [])
        self.assertEqual(second["next_action"], "REPLAN_GOAL_ACTIONS")

    def test_failure_not_progress_and_changed_method_unlocks_repair(self):
        state, goal = self.state(), self.goal()
        goal["previous"] = gate.plan_goal_actions(state, goal)["snapshot"]
        goal["outcomes"] = {"reuse fixture":{"kind":"FAILURE", "fingerprint":"fixture mismatch",
                                             "method":"reuse fixture"}}
        plan = gate.plan_goal_actions(state, goal)
        self.assertEqual(plan["progress"], "FAILURE")
        self.assertEqual(plan["stalled_actions"], ["reuse fixture"])
        self.assertEqual(plan["ready_actions"], ["verify UI", "verify API"])
        goal["previous"] = plan["snapshot"]
        goal["outcomes"]["reuse fixture"]["fingerprint"] = "another failure"
        self.assertEqual(gate.plan_goal_actions(state, goal)["progress"], "FAILURE")
        goal["previous"] = gate.plan_goal_actions(state, goal)["snapshot"]
        self.assertEqual(gate.plan_goal_actions(state, goal)["progress"], "NO_PROGRESS")
        goal["actions"]["reuse fixture"]["method"] = "use verified existing fixture instead"
        self.assertIn("reuse fixture", gate.plan_goal_actions(state, goal)["ready_actions"])

    def test_partial_projection_cannot_erase_observed_stall(self):
        state, goal = self.state(), self.goal()
        goal["outcomes"] = {"reuse fixture":{"kind":"FAILURE", "fingerprint":"fixture mismatch",
                                             "method":"reuse fixture"}}
        goal["previous"] = gate.plan_goal_actions(state, goal)["snapshot"]
        del goal["outcomes"]
        result = gate.plan_goal_actions(state, goal)
        self.assertEqual(result["stalled_actions"], ["reuse fixture"])
        self.assertNotIn("reuse fixture", result["ready_actions"])
        goal["outcomes"] = {"reuse fixture":{"kind":"UNKNOWN", "fingerprint":"not observed",
                                             "method":"reuse fixture"}}
        self.assertEqual(gate.plan_goal_actions(state, goal)["stalled_actions"], ["reuse fixture"])
        goal["actions"]["reuse fixture"]["method"] = "verified alternative"
        self.assertIn("reuse fixture", gate.plan_goal_actions(state, goal)["ready_actions"])

    def test_evidence_progress_is_semantic_and_regression_is_distinct(self):
        state, goal = self.state(), self.goal()
        goal["previous"] = gate.plan_goal_actions(state, goal)["snapshot"]
        goal["outcomes"] = {"verify UI":{"kind":"EVIDENCE_VERIFIED", "fingerprint":"UI path checked",
                                         "method":"verify UI", "evidence":"run 1", "revision":"rev"}}
        plan = gate.plan_goal_actions(state, goal)
        self.assertEqual(plan["progress"], "EVIDENCE_VERIFIED")
        goal["previous"] = plan["snapshot"]
        goal["outcomes"]["verify UI"]["evidence"] = "run 2"
        self.assertEqual(gate.plan_goal_actions(state, goal)["progress"], "NO_PROGRESS")
        goal["requirements"]["existing"]["status"] = "MISSING"
        self.assertEqual(gate.plan_goal_actions(state, goal)["progress"], "REGRESSION")

    def test_cycle_and_unmapped_prerequisite_leave_independent_work(self):
        state, goal = self.state(), self.goal()
        goal["actions"]["reuse fixture"]["depends_on"] = ["deploy"]
        goal["actions"]["verify API"]["depends_on"] = ["unassigned prerequisite"]
        plan = gate.plan_goal_actions(state, goal)
        self.assertIn("DEPENDENCY_CYCLE", plan["dependency_issues"]["deploy"])
        self.assertIn("UNMAPPED_DEPENDENCY:unassigned prerequisite", plan["dependency_issues"]["verify API"])
        self.assertEqual(plan["ready_actions"], ["verify UI"])
        self.assertTrue(plan["replan_needed"])

    def test_stuck_then_changed_method_continues_to_acceptance_audit(self):
        # Partial port of OpenHands software-agent-sdk PR4381
        # test_goal_loop_continues_past_stuck_run (MIT): STUCK is not a
        # terminal completion decision; replan and audit after the next result.
        # Here the existing pure CHAT planner replaces the SDK judge/runner.
        import hashlib
        import tempfile
        from pathlib import Path
        state, goal = self.state(), self.goal()
        state["remaining_actions"] = ["implement"]
        goal["requirements"] = {"runtime":{"status":"MISSING"}}
        goal["actions"] = {"implement":dict(requirements=["runtime"], depends_on=[],
                            resources=["fixture"], owner_current=self.scope["current"],
                            intent=self.scope["intent"], effect="mutate", method="first approach")}
        first = gate.plan_goal_actions(state, goal)
        self.assertEqual(first["next_action"], "implement")
        goal["previous"] = first["snapshot"]
        goal["outcomes"] = {"implement":{"kind":"NO_PROGRESS", "fingerprint":"stuck",
                                         "method":"first approach"}}
        stuck = gate.plan_goal_actions(state, goal)
        self.assertEqual(stuck["progress"], "NO_PROGRESS")
        self.assertEqual(stuck["next_action"], "REPLAN_GOAL_ACTIONS")
        self.assertEqual(stuck["missing_requirements"], ["runtime"])
        goal["previous"] = stuck["snapshot"]
        goal["actions"]["implement"]["method"] = "alternate fixture write"
        second = gate.plan_goal_actions(state, goal)
        self.assertEqual(second["next_action"], "implement")
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "actual-test-result.txt"
            output.write_text("expected output", encoding="utf-8")
            self.assertEqual(output.read_text(encoding="utf-8"), "expected output")
            digest = hashlib.sha256(output.read_bytes()).hexdigest()
            goal["requirements"]["runtime"] = {"status":"VERIFIED",
                                                "evidence":"fixture readback", "revision":digest}
        goal["previous"] = second["snapshot"]
        state["completed_actions"] = ["implement"]
        final = gate.plan_goal_actions(state, goal)
        self.assertEqual(final["progress"], "ACCEPTANCE_ACHIEVED")
        self.assertEqual(final["missing_requirements"], [])
        self.assertEqual(final["next_action"], "VERIFY_CU_ACCEPTANCE")
        self.assertEqual(final["completion_claim"], "REQUIRES_ACTUAL_ACCEPTANCE_AUDIT")

    def test_unknown_pending_does_not_prevent_bounded_observation(self):
        state, goal = self.state(), self.goal()
        state["pending_actions"] = {"verify UI":123}
        goal["actions"]["verify UI"]["resources"] = []
        goal["actions"]["verify API"]["effect"] = "observe"
        self.assertEqual(gate.plan_goal_actions(state, goal)["ready_actions"], ["verify API"])

    def test_cli_uses_only_plan_choice(self):
        import io
        import json
        import tempfile
        from pathlib import Path
        from contextlib import redirect_stdout
        from unittest.mock import patch
        state, goal = self.state(), self.goal()
        with tempfile.TemporaryDirectory() as tmp:
            sp, gp = Path(tmp) / "state.json", Path(tmp) / "goal.json"
            sp.write_text(json.dumps(state), encoding="utf-8")
            gp.write_text(json.dumps(goal), encoding="utf-8")
            out = io.StringIO()
            with patch("sys.argv", ["gate", "--state", str(sp), "--goal-plan", str(gp)]), redirect_stdout(out):
                self.assertEqual(gate.main(), 0)
            self.assertIn("CHAT_NEXT_ACTION=reuse fixture", out.getvalue())
            self.assertNotIn("CHAT_NEXT_ACTION=repeat green test", out.getvalue())
            out = io.StringIO()
            with patch("sys.argv", ["gate", "--state", str(sp)]), redirect_stdout(out):
                self.assertEqual(gate.main(), 0)
            self.assertIn("CHAT_NEXT_ACTION=REPLAN_GOAL_ACTIONS", out.getvalue())

    def test_failed_methods_a_b_a_same_conditions(self):
        state, goal = self.state(), self.goal()
        action = "reuse fixture"
        item = goal["actions"][action]
        item["method"] = "A"
        goal["outcomes"] = {action:{"kind":"FAILURE","method":"A","fingerprint":"same cause A"}}
        goal["previous"] = gate.plan_goal_actions(state, goal)["snapshot"]
        item["method"] = "B"
        self.assertIn(action, gate.plan_goal_actions(state, goal)["ready_actions"])
        goal["outcomes"] = {action:{"kind":"FAILURE","method":"B","fingerprint":"same cause B"}}
        goal["previous"] = gate.plan_goal_actions(state, goal)["snapshot"]
        item["method"] = "A"
        plan = gate.plan_goal_actions(state, goal)
        self.assertNotIn(action, plan["ready_actions"])
        self.assertIn(action, plan["stalled_actions"])
        self.assertIn("verify UI", plan["ready_actions"])

    def test_failed_method_retry_after_evidenced_condition_change(self):
        state, goal = self.state(), self.goal()
        name = "reuse fixture"
        goal["actions"][name]["method"] = "A"
        goal["outcomes"] = {name:{"kind":"FAILURE","fingerprint":"same failure","method":"A"}}
        goal["previous"] = gate.plan_goal_actions(state, goal)["snapshot"]
        del goal["outcomes"]
        goal["actions"][name]["retry_context"] = {"fingerprint":"fixed fixture"}
        with self.assertRaisesRegex(ValueError, "GOAL_RETRY_CONTEXT_INVALID"):
            gate.plan_goal_actions(state, goal)
        goal["actions"][name]["retry_context"].update(evidence="verified fixed fixture", revision="new source")
        self.assertIn(name, gate.plan_goal_actions(state, goal)["ready_actions"])
        del goal["actions"][name]["retry_context"]
        self.assertIn(name, gate.plan_goal_actions(state, goal)["stalled_actions"])

    def test_dispatch_binding_can_be_captured_without_replanning(self):
        state, goal = self.state(), self.goal()
        plan = gate.plan_goal_actions(state, goal)
        name = plan["ready_actions"][0]
        metadata = plan["dispatch_bindings"][name]
        state["pending_actions"] = {name:123}
        state["pending_bindings"] = {name:dict(metadata, id=123)}
        self.assertEqual(state["pending_bindings"][name], gate.pending_binding(goal,name,123))
        self.assertNotIn(name, gate.plan_goal_actions(state, goal)["ready_actions"])
        goal["scope"]["intent"] = "corrected"
        self.assertEqual(gate.plan_goal_actions(state, goal)["dispatch_bindings"], {})

    def test_pending_binding_preserves_original_resource_scope(self):
        state, goal = self.state(), self.goal()
        state["pending_actions"] = {"verify UI":123}
        state["pending_bindings"] = {"verify UI":gate.pending_binding(goal,"verify UI",123)}
        goal["actions"]["verify UI"]["resources"] = ["new-resource"]
        goal["actions"]["verify API"]["resources"] = ["browser"]
        plan = gate.plan_goal_actions(state, goal)
        self.assertNotIn("verify API", plan["ready_actions"])
        self.assertIn("reuse fixture", plan["ready_actions"])

    def test_scope_mismatch_snapshot_does_not_promote_old_outcome(self):
        state, goal = self.state(), self.goal()
        goal["previous"] = gate.plan_goal_actions(state, goal)["snapshot"]
        goal["scope"]["intent"] = "new scope"
        goal["outcomes"] = {"verify UI":{"kind":"EVIDENCE_VERIFIED","method":"verify UI",
                             "fingerprint":"old result","evidence":"old run","revision":"old revision"}}
        plan = gate.plan_goal_actions(state, goal)
        self.assertEqual(plan["progress"], "UNKNOWN")
        self.assertNotIn("verify UI", plan["snapshot"]["outcomes"])


    def test_incremental_projection_reuses_completed_prerequisite(self):
        state, goal = self.state(), self.goal()
        state["completed_actions"] = ["reuse fixture"]
        state["remaining_actions"].remove("reuse fixture")
        del goal["actions"]["reuse fixture"]
        plan = gate.plan_goal_actions(state, goal)
        self.assertEqual(plan["ready_actions"], ["implement", "verify UI", "verify API"])
        self.assertNotIn("implement", plan["dependency_issues"])
        state["completed_actions"] = []
        plan = gate.plan_goal_actions(state, goal)
        self.assertIn("UNMAPPED_DEPENDENCY:reuse fixture", plan["dependency_issues"]["implement"])
        self.assertEqual(plan["ready_actions"], ["verify UI", "verify API"])

    def test_incremental_mapping_does_not_reuse_completed_after_scope_change(self):
        state, goal = self.state(), self.goal()
        state["completed_actions"] = ["reuse fixture"]
        state["remaining_actions"].remove("reuse fixture")
        del goal["actions"]["reuse fixture"]
        goal["scope"]["intent"] = "changed scope"
        plan = gate.plan_goal_actions(state, goal)
        self.assertTrue(plan["scope_reprojection_required"])
        self.assertEqual(plan["ready_actions"], [])
        self.assertEqual(plan["dispatch_bindings"], {})

    def test_completed_but_explicitly_out_of_scope_prerequisite_is_not_reused(self):
        state, goal = self.state(), self.goal()
        state["completed_actions"] = ["reuse fixture"]
        goal["actions"]["reuse fixture"]["intent"] = "old intent"
        plan = gate.plan_goal_actions(state, goal)
        self.assertIn("OUT_OF_SCOPE_DEPENDENCY:reuse fixture", plan["dependency_issues"]["implement"])
        self.assertNotIn("implement", plan["ready_actions"])

    def test_mapped_diff_invalidates_only_affected_evidence(self):
        state, goal = self.state(), self.goal()
        goal["requirements"]["existing"]["dependency_paths"] = ["src/reviewer.py", "tests/reviewer/"]
        goal["requirements"]["ui"] = dict(status="VERIFIED", evidence="UI receipt", revision="a",
                                             dependency_paths=["src/ui.py", "tests/ui/"])
        goal["previous"] = gate.plan_goal_actions(state, goal)["snapshot"]
        goal["revision_changes"] = {"a": dict(target_revision="b", evidence="actual compare",
                                                paths=["tests/reviewer/test_trace.py", "src/ui.py.bak"])}
        plan = gate.plan_goal_actions(state, goal)
        self.assertEqual(plan["caller_verified_requirements"], ["ui"])
        self.assertIn("existing", plan["missing_requirements"])
        self.assertIn("repeat green test", plan["ready_actions"])
        self.assertNotIn("verify UI", plan["ready_actions"])
        self.assertEqual(plan["progress"], "REGRESSION")
        self.assertEqual(plan["evidence_review_required"]["existing"]["paths"],
                         ["tests/reviewer/test_trace.py"])
        self.assertNotIn("ui", plan["evidence_review_required"])

    def test_changed_revision_with_missing_dependency_mapping_is_not_pass(self):
        state, goal = self.state(), self.goal()
        goal["revision_changes"] = {"a": dict(target_revision="b", evidence="actual compare",
                                                paths=["src/changed.py"])}
        plan = gate.plan_goal_actions(state, goal)
        self.assertIn("existing", plan["missing_requirements"])
        self.assertEqual(plan["evidence_review_required"]["existing"]["reason"],
                         "DEPENDENCY_MAPPING_MISSING")
        self.assertIn("verify API", plan["ready_actions"])
        goal["revision_changes"]["a"]["paths"] = []
        plan = gate.plan_goal_actions(state, goal)
        self.assertIn("existing", plan["caller_verified_requirements"])
        self.assertNotIn("repeat green test", plan["ready_actions"])

    def test_invalid_comparison_does_not_invalidate_other_revision(self):
        state, goal = self.state(), self.goal()
        goal["requirements"]["existing"]["dependency_paths"] = ["src/reviewer.py"]
        goal["requirements"]["ui"] = dict(status="VERIFIED", evidence="UI receipt", revision="c")
        goal["revision_changes"] = {"a": dict(target_revision="b", paths=["src/reviewer.py"])}
        plan = gate.plan_goal_actions(state, goal)
        self.assertEqual(plan["evidence_review_required"]["existing"]["reason"],
                         "REVISION_COMPARISON_UNVERIFIED")
        self.assertIn("ui", plan["caller_verified_requirements"])
        self.assertNotIn("verify UI", plan["ready_actions"])


    def test_evidence_comparison_must_reach_declared_target_revision(self):
        state, goal = self.state(), self.goal()
        item = goal["requirements"]["existing"]
        item.update(target_revision="c", dependency_paths=["src/reviewer.py"])
        goal["revision_changes"] = {"a": dict(target_revision="b", evidence="actual compare a-b",
                                                paths=["src/unrelated.py"])}
        plan = gate.plan_goal_actions(state, goal)
        self.assertIn("existing", plan["missing_requirements"])
        self.assertEqual(plan["evidence_review_required"]["existing"]["reason"],
                         "REVISION_TARGET_MISMATCH")
        self.assertIn("verify API", plan["ready_actions"])
        goal["revision_changes"]["a"]["target_revision"] = "c"
        self.assertIn("existing", gate.plan_goal_actions(state, goal)["caller_verified_requirements"])
        del goal["revision_changes"]
        self.assertIn("existing", gate.plan_goal_actions(state, goal)["missing_requirements"])

    def test_changed_execution_condition_invalidates_even_same_source(self):
        state, goal = self.state(), self.goal()
        item = goal["requirements"]["existing"]
        item.update(target_revision="a", evidence_condition="settings-v1", target_condition="settings-v2")
        plan = gate.plan_goal_actions(state, goal)
        self.assertIn("existing", plan["missing_requirements"])
        self.assertEqual(plan["evidence_review_required"]["existing"]["reason"],
                         "EVIDENCE_CONDITION_CHANGED")
        item["target_condition"] = "settings-v1"
        self.assertIn("existing", gate.plan_goal_actions(state, goal)["caller_verified_requirements"])
        del item["evidence_condition"]
        self.assertIn("existing", gate.plan_goal_actions(state, goal)["missing_requirements"])

    def test_affected_completed_observation_returns_to_ready_inventory(self):
        from copy import deepcopy
        state, goal = self.state(), self.goal()
        state["completed_actions"] = ["repeat green test", "reuse fixture"]
        goal["actions"]["repeat green test"]["effect"] = "observe"
        goal["requirements"]["existing"].update(target_revision="b", dependency_paths=["tests/reviewer/"])
        goal["revision_changes"] = {"a": dict(target_revision="b", evidence="actual diff",
                                                paths=["tests/reviewer/check.py"])}
        before = deepcopy(state)
        plan = gate.plan_goal_actions(state, goal)
        self.assertIn("repeat green test", plan["ready_actions"])
        self.assertEqual(plan["reopen_completed_actions"], ["repeat green test"])
        self.assertNotIn("reuse fixture", plan["ready_actions"])
        self.assertEqual(state, before)
        self.assertIn("repeat green test", plan["dispatch_bindings"])
        goal["revision_changes"]["a"]["paths"] = ["src/unrelated.py"]
        plan = gate.plan_goal_actions(state, goal)
        self.assertNotIn("repeat green test", plan["ready_actions"])
        self.assertEqual(plan["reopen_completed_actions"], [])
        goal["revision_changes"]["a"]["paths"] = ["tests/reviewer/check.py"]
        goal["actions"]["repeat green test"]["effect"] = "mutate"
        plan = gate.plan_goal_actions(state, goal)
        self.assertNotIn("repeat green test", plan["ready_actions"])
        self.assertIn("existing", plan["unmapped_requirements"])

    def test_completed_prerequisite_with_changed_condition_is_not_reused(self):
        state, goal = self.state(), self.goal()
        state["completed_actions"] = ["reuse fixture"]
        goal["outcomes"] = {"reuse fixture": dict(kind="EVIDENCE_VERIFIED", fingerprint="fixture",
            method="reuse fixture", condition="unchanged", evidence="old result", revision="a")}
        goal["actions"]["reuse fixture"]["retry_context"] = dict(fingerprint="new-input",
            evidence="observed changed fixture", revision="b")
        plan = gate.plan_goal_actions(state, goal)
        self.assertNotIn("implement", plan["ready_actions"])
        self.assertIn("STALE_COMPLETED_DEPENDENCY:reuse fixture", plan["dependency_issues"]["implement"])
        self.assertIn("verify API", plan["ready_actions"])
        goal["outcomes"]["reuse fixture"].update(condition="new-input", revision="b")
        self.assertIn("implement", gate.plan_goal_actions(state, goal)["ready_actions"])

    def test_omitted_completed_prerequisite_with_negative_evidence_is_not_reused(self):
        state, goal = self.state(), self.goal()
        state["completed_actions"] = ["reuse fixture"]
        goal["outcomes"] = {"reuse fixture": dict(kind="REGRESSION", fingerprint="invalid fixture",
            method="reuse fixture", evidence="actual failure", revision="b")}
        goal["previous"] = gate.plan_goal_actions(state, goal)["snapshot"]
        del goal["outcomes"]
        state["remaining_actions"].remove("reuse fixture")
        del goal["actions"]["reuse fixture"]
        plan = gate.plan_goal_actions(state, goal)
        self.assertNotIn("implement", plan["ready_actions"])
        self.assertIn("STALE_COMPLETED_DEPENDENCY:reuse fixture", plan["dependency_issues"]["implement"])
        self.assertIn("verify API", plan["ready_actions"])

    def test_completed_observation_reopen_respects_scope_and_master_interrupt(self):
        state, goal = self.state(), self.goal()
        state["completed_actions"] = ["repeat green test"]
        goal["actions"]["repeat green test"]["effect"] = "observe"
        goal["requirements"]["existing"].update(target_revision="b", dependency_paths=["tests/reviewer/"])
        goal["revision_changes"] = {"a": dict(target_revision="b", evidence="actual diff",
                                                paths=["tests/reviewer/check.py"])}
        state.update(phase="STOP", stop_reason="MASTER_INTERRUPT", stop_evidence="Master explicitly said stop")
        plan = gate.plan_goal_actions(state, goal)
        self.assertEqual(plan["ready_actions"], [])
        self.assertEqual(plan["legacy_next_action"], "AWAIT_MASTER")
        state["phase"] = "START"
        goal["scope"]["intent"] = "changed"
        plan = gate.plan_goal_actions(state, goal)
        self.assertEqual(plan["ready_actions"], [])
        self.assertEqual(plan["dispatch_bindings"], {})


if __name__ == "__main__":
    unittest.main()
