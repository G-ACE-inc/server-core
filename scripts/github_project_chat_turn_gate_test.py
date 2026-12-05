#!/usr/bin/env python3
import importlib.util
import unittest
from pathlib import Path

module_path = Path(__file__).with_name("github_project_chat_turn_gate.py")
spec = importlib.util.spec_from_file_location("gate", module_path)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)

def work(id, status="PENDING", deps=(), resources=()):
    item = dict(id=id, action=id, status=status, depends_on=list(deps), resources=list(resources))
    if status != "PENDING":
        item["evidence"] = "https://github.com/G-ACE-inc/server-core/actions/runs/123"
    return item


class RollingWorkTests(unittest.TestCase):
    def test_parallel_selection_refills_after_individual_result(self):
        items = [work("source-A", resources=["repo:A"]), work("test-A", deps=["source-A"], resources=["repo:A"]),
                 work("source-B", resources=["repo:B"]), work("source-C", resources=["repo:A"]),
                 work("source-D", resources=["repo:D"])]
        plan = gate.plan_work(items, 3)
        self.assertEqual([i["id"] for i in plan["dispatch"]], ["source-A", "source-B", "source-D"])
        items[0] = work("source-A", "VERIFIED", resources=["repo:A"])
        items[2] = work("source-B", "RUNNING", resources=["repo:B"])
        items[4] = work("source-D", "RUNNING", resources=["repo:D"])
        plan = gate.plan_work(items, 3)
        self.assertEqual([i["id"] for i in plan["dispatch"]], ["test-A"])
        self.assertEqual([i["id"] for i in plan["observe"]], ["source-B", "source-D"])
        self.assertIn("source-C", plan["waiting"])

    def test_blocked_dependency_does_not_stop_unrelated_work(self):
        items = [work("protected", "BLOCKED"), work("dependent", deps=["protected"]), work("independent")]
        state = dict(phase="OBSERVE", source_evidence="https://github.com/G-ACE-inc/server-core/issues/40",
                     work_items=items)
        self.assertEqual(gate.evaluate(state), "PASS")
        self.assertEqual(gate.next_agent_action(state), "independent")
        self.assertEqual(gate.plan_work(items)["blocked"], ["protected", "dependent"])
        self.assertEqual(gate.evaluate({**state, "mission_acceptance_verified": True}), "WORK_MISSION_ACCEPTANCE_CONTRADICTORY")

    def test_pending_observation_rejects_stop_even_with_no_dispatch(self):
        state = dict(phase="STOP", stop_reason="ALL_ACTIONS_BLOCKED",
                     stop_evidence="https://github.com/G-ACE-inc/server-core/issues/40",
                     same_cu_actions_reviewed=True, next_action_decision="NO_RUNNABLE_ACTIONS",
                     runnable_actions_inventory_verified=True, work_items=[work("ci", "RUNNING")])
        self.assertEqual(gate.evaluate(state), "STOP_PENDING_RESULTS_REMAIN")
        self.assertEqual(gate.next_agent_action(state), "RECOVER_PENDING_RESULTS")
        self.assertEqual(gate.evaluate({**state, "stop_reason": "MASTER_INTERRUPT"}), "PASS")
        self.assertEqual(gate.next_agent_action({**state, "stop_reason": "MASTER_INTERRUPT"}), "AWAIT_MASTER")
        blocked = {**state, "work_items": [work("protected", "BLOCKED")]}
        self.assertEqual(gate.evaluate(blocked), "PASS")
        self.assertEqual(gate.next_agent_action(blocked), "REPORT_BLOCKER_WITH_EVIDENCE")
        limit = {**state, "stop_reason": "EXECUTION_LIMIT", "next_action_decision": "EXECUTION_LIMIT_REACHED"}
        self.assertEqual(gate.evaluate(limit), "PASS")
        self.assertEqual(gate.next_agent_action(limit), "HANDOFF_WITH_LIMIT_EVIDENCE")

    def test_failure_selects_repair_and_independent_work_without_legacy_receipt(self):
        state = dict(phase="FAILURE", failed_step="build", failure_evidence="CI failure",
                     work_items=[work("repair", resources=["repo:A"]), work("independent", resources=["repo:B"])])
        self.assertEqual(gate.evaluate(state), "PASS")
        self.assertEqual(gate.next_agent_action(state), "repair")
        self.assertEqual([i["id"] for i in gate.plan_work(state["work_items"])["dispatch"]], ["repair", "independent"])
        self.assertEqual(gate.evaluate({**state, "independent_actions": []}), "WORK_INVENTORY_AMBIGUOUS")
        self.assertEqual(gate.next_agent_action({"phase": "FAILURE", "parallel_limit": 3, "independent_actions": ["repair"]}), "RECHECK_WORK_INVENTORY")

    def test_actual_execution_limit_preserves_pending_dependencies_but_not_ready_work(self):
        state = dict(phase="STOP", stop_reason="EXECUTION_LIMIT", stop_evidence="Observed platform limit",
                     same_cu_actions_reviewed=True, next_action_decision="EXECUTION_LIMIT_REACHED",
                     runnable_actions_inventory_verified=True,
                     work_items=[work("ci", "RUNNING"), work("deploy", deps=["ci"])])
        self.assertEqual(gate.evaluate(state), "PASS")
        self.assertEqual(gate.next_agent_action(state), "HANDOFF_WITH_LIMIT_EVIDENCE")
        self.assertEqual(gate.evaluate({**state, "work_items": state["work_items"] + [work("independent")]}), "STOP_RUNNABLE_ACTIONS_REMAIN")

    def test_readback_does_not_end_execution_with_ready_changes(self):
        items = [work("read-owned-source", "VERIFIED"),
                 work("implement-A", deps=["read-owned-source"], resources=["file:A"]),
                 work("implement-B", deps=["read-owned-source"], resources=["file:B"]),
                 work("test-A", deps=["implement-A"], resources=["file:A"])]
        state = dict(phase="STOP", stop_reason="ALL_ACTIONS_BLOCKED",
                     stop_evidence="https://github.com/G-ACE-inc/server-core/issues/40",
                     same_cu_actions_reviewed=True,
                     next_action_decision="NO_RUNNABLE_ACTIONS",
                     runnable_actions_inventory_verified=True, work_items=items)
        self.assertEqual(gate.evaluate(state), "STOP_RUNNABLE_ACTIONS_REMAIN")
        self.assertEqual(gate.next_agent_action(state), "implement-A")
        self.assertEqual([i["id"] for i in gate.plan_work(items)["dispatch"]],
                         ["implement-A", "implement-B"])
        self.assertEqual(gate.evaluate({**state, "stop_reason": "VERIFIED_COMPLETE",
                                       "mission_acceptance_verified": True}),
                         "WORK_MISSION_ACCEPTANCE_CONTRADICTORY")

    def test_execute_refills_on_individual_result_before_other_finishes(self):
        import tempfile
        import threading
        from pathlib import Path
        evidence = "https://github.com/G-ACE-inc/server-core/issues/40"
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "source.txt"
            verified = threading.Event()
            def write_source(item):
                path.write_text("changed", encoding="utf-8")
                return {"status": "VERIFIED", "evidence": evidence}
            def verify_source(item):
                self.assertEqual(path.read_text(encoding="utf-8"), "changed")
                verified.set()
                return {"status": "VERIFIED", "evidence": evidence}
            def independent(item):
                if not verified.wait(5):
                    raise RuntimeError("successor was not dispatched while independent work ran")
                return {"status": "VERIFIED", "evidence": evidence}
            state = dict(phase="OBSERVE", source_evidence=evidence, parallel_limit=2,
                         work_items=[work("write", resources=["A"]),
                                     work("verify", deps=["write"], resources=["A"]),
                                     work("other", resources=["B"])])
            result = gate.run_ready_work(state, {"write": write_source, "verify": verify_source,
                                                 "other": independent})
            self.assertEqual(set(result["executed"]), {"write", "verify", "other"})
            self.assertEqual(result["errors"], {})
            self.assertEqual(result["work_plan"]["unmet"], [])
            self.assertEqual(state["work_items"][0]["status"], "PENDING")

    def test_execute_unknown_effect_not_replayed_or_unblocks_dependents(self):
        evidence = "https://github.com/G-ACE-inc/server-core/issues/40"
        calls = []
        def uncertain(item):
            calls.append(item["id"])
            raise OSError("transport failed after possible write")
        def succeed(item):
            calls.append(item["id"])
            return {"status": "VERIFIED", "evidence": evidence}
        items = [work("unknown", resources=["A"]), work("dependent", deps=["unknown"]),
                 work("conflict", resources=["A"]), work("unmapped"),
                 work("independent", resources=["B"])]
        state = dict(phase="OBSERVE", source_evidence=evidence, work_items=items)
        handlers = {"unknown": uncertain, "dependent": succeed, "conflict": succeed,
                    "independent": succeed}
        result = gate.run_ready_work(state, handlers)
        self.assertEqual(set(calls), {"unknown", "independent"})
        self.assertEqual(result["errors"], {"unknown": "OSError"})
        self.assertEqual(result["work_items"][0]["status"], "UNKNOWN")
        self.assertEqual(result["work_plan"]["observe"][0]["status"], "UNKNOWN")
        result2 = gate.run_ready_work({**state, "work_items": result["work_items"]}, handlers)
        self.assertEqual(result2["executed"], [])
        self.assertEqual(set(calls), {"unknown", "independent"})
        stopped = dict(phase="STOP", stop_reason="ALL_ACTIONS_BLOCKED", stop_evidence=evidence,
                       work_items=result["work_items"])
        self.assertNotEqual(gate.evaluate(stopped), "PASS")
        with self.assertRaisesRegex(ValueError, "WORK_EXECUTION_STATE_INVALID"):
            gate.run_ready_work(stopped, handlers)

    def test_unknown_resources_do_not_exhaust_independent_execution_slots(self):
        items = [work("unknown-a", "UNKNOWN", resources=["A"]),
                 work("unknown-b", "UNKNOWN", resources=["B"]),
                 work("conflict", resources=["A"]), work("independent", resources=["C"])]
        state = dict(phase="OBSERVE", source_evidence="https://github.com/G-ACE-inc/server-core/issues/40",
                     parallel_limit=2, work_items=items)
        self.assertEqual([i["id"] for i in gate.plan_work(items, 2)["dispatch"]], ["independent"])
        result = gate.run_ready_work(state, {"independent": lambda item: {
            "status": "VERIFIED", "evidence": state["source_evidence"]}})
        self.assertEqual(result["executed"], ["independent"])
        self.assertEqual(result["work_plan"]["unmet"], ["unknown-a", "unknown-b", "conflict"])

    def test_invalid_inventory_fails_closed(self):
        for items in ([work("x"), work("x")], [work("x", deps=["missing"])],
                      [work("x", deps=["y"]), work("y", deps=["x"])],
                      [work("x", "RUNNING", resources=["r"]), work("y", "RUNNING", resources=["r"])],
                      [work("x"), work("y", "VERIFIED", deps=["x"])],
                      [{**work("x", "RUNNING"), "evidence": ""}]):
            with self.subTest(items=items), self.assertRaises(ValueError):
                gate.plan_work(items)
        with self.assertRaises(ValueError):
            gate.plan_work([], True)
        state = dict(phase="OBSERVE", source_evidence="https://github.com/G-ACE-inc/server-core/issues/40",
                     work_items=[work("x")], remaining_actions=[])
        self.assertEqual(gate.evaluate(state), "WORK_INVENTORY_AMBIGUOUS")


class DecisionTests(unittest.TestCase):
    def test_start_dispatches_concrete_owned_work(self):
        state = dict(phase="START", profile="GPT_CHAT", manifest_verified=True,
                     rule_plane_read=True, current_verified=True, purpose_verified=True,
                     cu_verified=True, purpose_cu_aligned=True, source_evidence="github://run/1",
                     remaining_actions=["Modify owned source", "Run focused tests"])
        self.assertEqual(gate.next_agent_action(state), "Modify owned source")
        self.assertEqual(gate.next_agent_action({**state, "current_verified": False}),
                         "RECHECK_CURRENT_AND_DESIGN")
        self.assertEqual(gate.next_agent_action({**state, "remaining_actions": [None]}),
                         "RECHECK_CURRENT_AND_DESIGN")

    def test_observe_refills_after_success_without_stopping(self):
        state = dict(phase="OBSERVE", source_evidence="https://github.com/G-ACE-inc/server-core/pull/1",
                     remaining_actions=["Run focused tests", "Implement independent feature"])
        self.assertEqual(gate.evaluate(state), "PASS")
        self.assertEqual(gate.next_agent_action(state), "Run focused tests")
        self.assertEqual(gate.next_agent_action({**state, "remaining_actions": ["Implement independent feature"]}),
                         "Implement independent feature")
        self.assertEqual(gate.next_agent_action({**state, "remaining_actions": []}),
                         "RECHECK_MISSION_ACCEPTANCE")
        for delta in ({"remaining_actions": [None]}, {"remaining_actions": "Run tests"},
                      {"source_evidence": ""}, {"mission_acceptance_verified": True}):
            self.assertNotEqual(gate.evaluate({**state, **delta}), "PASS")
            self.assertEqual(gate.next_agent_action({**state, **delta}), "RECHECK_RESULT_AND_CURRENT")
        self.assertEqual(gate.next_agent_action({k:v for k,v in state.items() if k != "remaining_actions"}),
                         "RECHECK_RESULT_AND_CURRENT")

    def test_invalid_failure_inventory_is_not_selected(self):
        state = dict(phase="FAILURE", independent_actions=["Repair"], completed_actions=[])
        for delta in ({"independent_actions": ["Repair", None]}, {"completed_actions": "Repair"},
                      {"completed_actions": ["Other"]}, {"remaining_actions": [None]}):
            self.assertEqual(gate.next_agent_action({**state, **delta}), "INSPECT_FAILURE_EVIDENCE")

    def test_pr_checkpoint_is_a_valid_locator_but_not_proof(self):
        self.assertTrue(gate.evidence_locator("https://github.com/owner/repo/pull/47#issuecomment-123"))
        self.assertFalse(gate.evidence_locator("https://github.com/../repo/pull/47#issuecomment-123"))

    def test_invalid_stop_reason_and_contradictory_failure_do_not_select_action(self):
        self.assertEqual(gate.next_agent_action(dict(phase="STOP", stop_reason="NO_RESPONSE",
                         remaining_actions=["Edit source"])), "RECHECK_STOP_EVIDENCE")
        state = dict(phase="FAILURE", independent_actions=["Repair"], completed_actions=[])
        self.assertEqual(gate.next_agent_action({**state, "next_action": "unrelated"}),
                         "INSPECT_FAILURE_EVIDENCE")
        self.assertEqual(gate.next_agent_action({**state, "mission_acceptance_verified": True}),
                         "RECHECK_MISSION_ACCEPTANCE")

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

    def test_start_rejects_conflicting_explicit_profile(self):
        state = dict(phase="START", profile="GPT_CHAT", manifest_verified=True,
                     rule_plane_read=True, current_verified=True, purpose_verified=True,
                     cu_verified=True, purpose_cu_aligned=True, source_evidence="github://run/1")
        for conflicting in ("SERVER_AI", None, "", False):
            with self.subTest(conflicting=conflicting):
                self.assertEqual(gate.evaluate({**state, "rule_plane_profile": conflicting}),
                                 "START_PROFILE_MISMATCH")
        self.assertEqual(gate.evaluate({**state, "rule_plane_profile": "GPT_CHAT"}), "PASS")
        for invalid_path in ("../other.json", "/tmp/manifest.json", None):
            with self.subTest(invalid_path=invalid_path):
                self.assertEqual(gate.evaluate({**state, "manifest_path": invalid_path}),
                                 "START_MANIFEST_PATH_NOT_CANONICAL")

    def test_start_forwards_existing_strict_entry_and_design_hashes(self):
        import hashlib
        from unittest.mock import patch
        root = Path(__file__).resolve().parents[1]
        module = gate._design_gate()
        path = module.DESIGN_BASELINE_CANONICAL_PATH
        markers = module.DESIGN_BASELINE_SECTIONS["work_routine_section_6"]
        section = module.extract_marked_section((root / path).read_text(encoding="utf-8"), *markers)
        state = dict(phase="START", profile="GPT_CHAT", rule_plane_profile="GPT_CHAT",
                     manifest_verified=True, rule_plane_read=True, current_verified=True,
                     purpose_verified=True, cu_verified=True, purpose_cu_aligned=True,
                     source_evidence="https://github.com/G-ACE-inc/server-core/issues/40",
                     manifest_sha256=hashlib.sha256((root / "operations/github-project-rule-plane.json").read_bytes()).hexdigest(),
                     rule_plane_issue=17, current_issue=40,
                     rule_plane_body_sha256=hashlib.sha256(b"body-17").hexdigest(),
                     current_body_sha256=hashlib.sha256(b"body-40").hexdigest(),
                     mutation_scope="routine_fix", design_status="DESIGN_VERIFIED",
                     source_design_aligned=True, design_baseline_path=path,
                     design_baseline_section_id="work_routine_section_6",
                     design_baseline_section_sha256=hashlib.sha256(section.encode()).hexdigest())
        with patch.dict("os.environ", {"GACE_WORK_ROUTINE_REQUIRE_CONTENT_HASH": "1",
                                       "GACE_WORK_ROUTINE_REPO_ROOT": str(root)}):
            with patch.object(gate, "_design_gate", return_value=module):
                with patch.object(module, "gh_issue_body", side_effect=lambda repo, n: f"body-{n}"):
                    self.assertEqual(gate.evaluate(state), "PASS")
                    self.assertEqual(gate.evaluate({**state, "current_body_sha256": "0"*64}),
                                     "START_RULE_ENTRY_CURRENT_HASH_MISMATCH")
                    self.assertEqual(gate.evaluate({**state, "design_baseline_section_sha256": "0"*64}),
                                     "START_DESIGN_BASELINE_HASH_MISMATCH")
                    missing = {k: v for k, v in state.items() if k != "manifest_sha256"}
                    self.assertEqual(gate.evaluate(missing), "START_RULE_ENTRY_EVIDENCE_HASH_REQUIRED")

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

class TransitionAndLoopHealthTests(unittest.TestCase):
    EVIDENCE = "https://github.com/G-ACE-inc/server-core/issues/40"

    def test_evaluate_transition_rejects_read_only_stop_and_surfaces_parallel_batch(self):
        items = [
            work("read-rules", "VERIFIED"),
            work("edit-a", deps=["read-rules"], resources=["file:a"]),
            work("edit-b", deps=["read-rules"], resources=["file:b"]),
        ]
        state = dict(
            phase="STOP",
            stop_reason="ALL_ACTIONS_BLOCKED",
            stop_evidence=self.EVIDENCE,
            same_cu_actions_reviewed=True,
            next_action_decision="NO_RUNNABLE_ACTIONS",
            runnable_actions_inventory_verified=True,
            work_items=items,
            turn_actions=["READ"],
            consecutive_no_progress_turns=2,
        )
        tr = gate.evaluate_transition(state)
        self.assertEqual(tr["gate_outcome"], "STOP_RUNNABLE_ACTIONS_REMAIN")
        self.assertEqual(tr["current_state"], "ACCEPT")
        self.assertEqual(tr["next_state"], "READY")
        self.assertFalse(tr["stop_allowed"])
        self.assertEqual(tr["stop_denial_reason"], "STOP_RUNNABLE_ACTIONS_REMAIN")
        self.assertEqual([i["id"] for i in tr["dispatch_batch"]], ["edit-a", "edit-b"])
        self.assertTrue(tr["loop_health"]["read_only_stop_rejected"])
        self.assertTrue(tr["loop_health"]["stall_detected"])
        self.assertIn("READ_ONLY_STOP_REJECTED", tr["loop_health"]["warnings"])
        self.assertIn("STALL_DETECTED_FORCE_READY_ACTION", tr["loop_health"]["warnings"])

    def test_evaluate_transition_detects_avoidable_duplicate_reads_unless_refresh_reason(self):
        state = dict(
            phase="OBSERVE",
            source_evidence=self.EVIDENCE,
            work_items=[work("edit-a", resources=["file:a"])],
            observed_artifacts=["manifest:sha1", "rule:17:sha2"],
            planned_reads=["rule:17:sha2", "src/app.py"],
        )
        tr = gate.evaluate_transition(state)
        self.assertEqual(tr["gate_outcome"], "PASS")
        self.assertEqual(tr["next_state"], "READY")
        self.assertTrue(tr["loop_health"]["duplicate_read_detected"])
        self.assertEqual(tr["loop_health"]["redundant_reads"], ["rule:17:sha2"])
        self.assertIn("DUPLICATE_READ_AVOIDABLE", tr["loop_health"]["warnings"])

        refreshed = gate.evaluate_transition({**state, "refresh_reason": "Rule #17 updated"})
        self.assertFalse(refreshed["loop_health"]["duplicate_read_detected"])
        self.assertEqual(refreshed["loop_health"]["redundant_reads"], [])

    def test_evaluate_transition_routes_unknown_to_recover_and_running_to_observe(self):
        unknown_state = dict(
            phase="OBSERVE",
            source_evidence=self.EVIDENCE,
            work_items=[work("ambiguous", "UNKNOWN", resources=["A"])],
        )
        tr_unknown = gate.evaluate_transition(unknown_state)
        self.assertEqual(tr_unknown["next_state"], "RECOVER")
        self.assertEqual([i["id"] for i in tr_unknown["reconcile_unknown"]], ["ambiguous"])
        self.assertEqual(tr_unknown["observe_pending"], [])

        running_state = dict(
            phase="OBSERVE",
            source_evidence=self.EVIDENCE,
            work_items=[work("ci-run", "RUNNING", resources=["A"])],
        )
        tr_running = gate.evaluate_transition(running_state)
        self.assertEqual(tr_running["next_state"], "OBSERVE")
        self.assertEqual([i["id"] for i in tr_running["observe_pending"]], ["ci-run"])
        self.assertEqual(tr_running["reconcile_unknown"], [])

    def test_execution_limit_rejects_unsubstantiated_self_excuses(self):
        base = dict(
            phase="STOP",
            stop_reason="EXECUTION_LIMIT",
            same_cu_actions_reviewed=True,
            next_action_decision="EXECUTION_LIMIT_REACHED",
            runnable_actions_inventory_verified=True,
            work_items=[work("ci", "RUNNING")],
        )
        for excuse in (
            "spent the turn reading rules",
            "elapsed thinking time",
            "mission size too big",
            "今回はここまで",
            "次に続ける",
        ):
            with self.subTest(excuse=excuse):
                self.assertEqual(
                    gate.evaluate({**base, "stop_evidence": excuse}),
                    "STOP_LIMIT_EVIDENCE_UNSUBSTANTIATED",
                )
        self.assertEqual(gate.evaluate({**base, "stop_evidence": "Observed platform HTTP 429 rate limit"}), "PASS")
        self.assertEqual(gate.evaluate({**base, "stop_evidence": self.EVIDENCE}), "PASS")

    def test_invalid_telemetry_fails_closed(self):
        base = dict(phase="OBSERVE", source_evidence=self.EVIDENCE, remaining_actions=["Edit file"])
        for bad in (
            {"turn_actions": ["INVALID_KIND"]},
            {"consecutive_no_progress_turns": -1},
            {"consecutive_no_progress_turns": True},
            {"observed_artifacts": [""]},
            {"refresh_reason": "   "},
        ):
            with self.subTest(bad=bad):
                self.assertEqual(gate.evaluate({**base, **bad}), "GATE_TELEMETRY_INVALID")

    def test_run_ready_work_respects_active_limit_with_running_and_unknown_items(self):
        import threading
        active = 0
        peak = 0
        lock = threading.Lock()
        started = threading.Event()
        release = threading.Event()

        def handler(item):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            started.set()
            release.wait(2)
            with lock:
                active -= 1
            return {"status": "VERIFIED", "evidence": self.EVIDENCE}

        items = [
            work("existing-run", "RUNNING", resources=["R0"]),
            work("unknown-lock", "UNKNOWN", resources=["R1"]),
            work("conflict-r1", "PENDING", resources=["R1"]),
            work("job-1", "PENDING", resources=["R2"]),
            work("job-2", "PENDING", resources=["R3"]),
            work("job-3", "PENDING", resources=["R4"]),
        ]
        # limit=3, existing-run takes 1 RUNNING slot -> at most 2 callbacks concurrently!
        state = dict(phase="OBSERVE", source_evidence=self.EVIDENCE, parallel_limit=3, work_items=items)
        def releaser():
            started.wait(2)
            release.set()
        t = threading.Thread(target=releaser)
        t.start()
        result = gate.run_ready_work(state, {"conflict-r1": handler, "job-1": handler, "job-2": handler, "job-3": handler})
        t.join(2)
        self.assertLessEqual(peak, 2)
        self.assertEqual(set(result["executed"]), {"job-1", "job-2", "job-3"})
        self.assertEqual(result["work_plan"]["unmet"], ["existing-run", "unknown-lock", "conflict-r1"])

    def test_cli_emits_chat_loop_transition_json(self):
        import contextlib
        import io
        import json
        import tempfile
        from unittest.mock import patch

        state = dict(
            phase="OBSERVE",
            source_evidence=self.EVIDENCE,
            work_items=[work("write-code", resources=["src/a.py"])],
            turn_actions=["READ"],
        )
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "state.json"
            p.write_text(json.dumps(state), encoding="utf-8")
            out = io.StringIO()
            with patch("sys.argv", ["gate", "--state", str(p)]), contextlib.redirect_stdout(out):
                rc = gate.main()
        self.assertEqual(rc, 0)
        lines = dict(line.split("=", 1) for line in out.getvalue().strip().splitlines())
        self.assertEqual(lines["CHAT_WORKFLOW_DECISION_GATE"], "PASS")
        self.assertIn("CHAT_LOOP_TRANSITION", lines)
        tr = json.loads(lines["CHAT_LOOP_TRANSITION"])
        self.assertEqual(tr["next_state"], "READY")
        self.assertFalse(tr["stop_allowed"])


if __name__ == "__main__":
    unittest.main()
