#!/usr/bin/env python3
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

MODULE = Path(__file__).with_name("gace_work_routine_turn_receipt.py")
GATE = Path(__file__).with_name("work_routine_design_entry_gate.py")


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TurnReceiptTests(unittest.TestCase):
    def test_gpt_chat_receipt_passes_design_entry_gate(self):
        receipt_mod = load("receipt", MODULE)
        gate_mod = load("gate", GATE)
        with patch.object(receipt_mod, "gh_issue_body", return_value="## Fixed Project purpose (verbatim)\nCanonical G-ACE purpose\n\n## CURRENT\n"):
            receipt = receipt_mod.build_receipt(
                repo_root=Path(__file__).resolve().parents[1],
                profile="GPT_CHAT",
                control_repo="G-ACE-inc/server-core",
                current_issue=40,
                mutation_scope="routine_fix",
                design_status="DESIGN_NOT_APPLICABLE",
                purpose_cu_aligned=True,
                cu_verified=True,
            )
        self.assertIs(receipt.get("purpose_verified"), True)
        entry = receipt["development_entry"]
        self.assertEqual(entry["controller"]["scope"], "SAME_GOAL_SINGLE_WRITER_NO_DUPLICATE_EFFECT")
        self.assertEqual(entry["progress"]["chat_stream_limit"], 3)
        self.assertEqual(gate_mod.evaluate_turn(receipt), "PASS")
        import copy
        # Current provider is prepared for the approved initial-display change
        # without rejecting still-adopted old contracts or granting authority.
        combined = copy.deepcopy(receipt)
        combined["development_entry"]["progress"]["initial"] = "DISPATCH_ELIGIBLE_THEN_COMBINED_EXPLANATION_AND_EVALUATED_WHOLE_SET"
        self.assertEqual(gate_mod.evaluate_turn(combined), "PASS")
        combined["development_entry"]["progress"]["initial"] = "REPORT_WITHOUT_DISPATCH"
        self.assertEqual(gate_mod.evaluate_turn(combined), "RULE_ENTRY_DEVELOPMENT_ENTRY_INVALID")
        bad = copy.deepcopy(receipt)
        bad["development_entry"]["controller"]["primary_current"] = entry["controller"]["fallback_current"]
        self.assertEqual(gate_mod.evaluate_turn(bad), "RULE_ENTRY_DEVELOPMENT_ENTRY_INVALID")
        import os
        root = Path(__file__).resolve().parents[1]
        with patch.dict(os.environ, {"GACE_WORK_ROUTINE_REQUIRE_CONTENT_HASH":"1", "GACE_WORK_ROUTINE_REPO_ROOT":str(root)}), patch.object(gate_mod,"gh_issue_body",return_value="## Fixed Project purpose (verbatim)\nCanonical G-ACE purpose\n\n## CURRENT\n"):
            self.assertEqual(gate_mod.evaluate_rule_entry(receipt), "PASS")
            missing = dict(receipt); missing.pop("development_entry")
            self.assertEqual(gate_mod.evaluate_rule_entry(missing), "RULE_ENTRY_DEVELOPMENT_ENTRY_MISMATCH")

    def test_control_issue_purpose_readback_does_not_infer_cu(self):
        receipt_mod = load("receipt_control_purpose", MODULE)
        gate_mod = load("gate_control_purpose", GATE)
        body = "## Purpose\nMigrate operating authority without losing client intent.\n\n## Scope\nBounded"
        with patch.object(receipt_mod, "gh_issue_body", return_value=body):
            receipt = receipt_mod.build_receipt(
                repo_root=Path(__file__).resolve().parents[1],
                profile="GPT_CHAT", control_repo="G-ACE-inc/server-core",
                current_issue=15, mutation_scope="routine_fix",
                design_status="DESIGN_NOT_APPLICABLE",
                purpose_cu_aligned=None,
            )
        self.assertTrue(receipt["purpose_verified"])
        self.assertFalse(receipt["cu_verified"])
        self.assertNotEqual(gate_mod.evaluate_turn(receipt), "PASS")

    def test_empty_control_purpose_is_not_verified(self):
        receipt_mod = load("receipt_empty_purpose", MODULE)
        with patch.object(receipt_mod, "gh_issue_body", return_value="## Purpose\n\n## Scope\nSomething"):
            receipt = receipt_mod.build_receipt(
                repo_root=Path(__file__).resolve().parents[1],
                profile="GPT_CHAT", control_repo="G-ACE-inc/server-core",
                current_issue=15, mutation_scope="routine_fix",
                design_status="DESIGN_NOT_APPLICABLE",
                purpose_cu_aligned=None,
            )
        self.assertFalse(receipt["purpose_verified"])

    def test_gpt_chat_receipt_rejects_current_without_canonical_purpose(self):
        receipt_mod = load("receipt_no_purpose", MODULE)
        gate_mod = load("gate_no_purpose", GATE)
        with patch.object(receipt_mod, "gh_issue_body", return_value="unrelated current"):
            receipt = receipt_mod.build_receipt(
                repo_root=Path(__file__).resolve().parents[1],
                profile="GPT_CHAT", control_repo="G-ACE-inc/server-core",
                current_issue=40, mutation_scope="routine_fix",
                design_status="DESIGN_NOT_APPLICABLE", purpose_cu_aligned=True, cu_verified=True,
            )
        self.assertIs(receipt["purpose_verified"], False)
        self.assertEqual(gate_mod.evaluate_turn(receipt), "RULE_ENTRY_PURPOSE_NOT_VERIFIED")

    def test_gpt_chat_receipt_rejects_false_purpose_cu_alignment(self):
        receipt_mod = load("receipt", MODULE)
        gate_mod = load("gate", GATE)
        with patch.object(receipt_mod, "gh_issue_body", return_value="## Fixed Project purpose (verbatim)\nCanonical G-ACE purpose\n"):
            receipt = receipt_mod.build_receipt(
                repo_root=Path(__file__).resolve().parents[1],
                profile="GPT_CHAT",
                control_repo="G-ACE-inc/server-core",
                current_issue=40,
                mutation_scope="routine_fix",
                design_status="DESIGN_NOT_APPLICABLE",
                purpose_cu_aligned=False, cu_verified=True,
            )
        self.assertEqual(gate_mod.evaluate_turn(receipt), "PURPOSE_CU_MISMATCH")


    def test_control_repo_mismatch_rejected_before_issue_fetch(self):
        receipt_mod = load("receipt_bad_repo", MODULE)
        with patch.object(receipt_mod, "gh_issue_body") as fetch:
            with self.assertRaisesRegex(RuntimeError, "CURRENT_CONTROL_REPOSITORY_MISMATCH"):
                receipt_mod.build_receipt(
                    repo_root=Path(__file__).resolve().parents[1],
                    profile="GPT_CHAT", control_repo="another-org/another-repo",
                    current_issue=40, mutation_scope="routine_fix",
                    design_status="DESIGN_NOT_APPLICABLE", purpose_cu_aligned=True,
                    cu_verified=True,
                )
            fetch.assert_not_called()

    def test_project_item_exact_issue_identity_and_pr_denial(self):
        mod = load("receipt_project_id", MODULE)
        node = "PVT_kwHODOQFoM4BEJII"
        target = "https://github.com/G-ACE-inc/server-core/issues/15"
        item = {"id":"PVTI_one","project":{"id":node},
                "content":{"__typename":"Issue","url":target}}
        class Result:
            returncode = 0
            stdout = json.dumps({"data":{"node":item}})
        with patch.object(mod.subprocess, "run", return_value=Result()) as run:
            self.assertTrue(mod.project_item_issue_identity(node, "PVTI_one", target))
            self.assertFalse(mod.project_item_issue_identity(node, "PVTI_one", target.replace("/15", "/10")))
            self.assertIn("id=PVTI_one", run.call_args.args[0])
        for bad in (
            {**item,"project":{"id":"PVT_other"}},
            {**item,"content":{"__typename":"PullRequest"}},
            {**item,"id":"PVTI_wrong"},
        ):
            result = type("Result", (), {"returncode":0,"stdout":json.dumps({"data":{"node":bad}})})()
            with patch.object(mod.subprocess, "run", return_value=result):
                self.assertFalse(mod.project_item_issue_identity(node, "PVTI_one", target))
        error_result = type("Result", (), {
            "returncode":0,"stdout":json.dumps({"errors":[{"message":"denied"}],"data":{"node":item}})
        })()
        with patch.object(mod.subprocess, "run", return_value=error_result):
            self.assertFalse(mod.project_item_issue_identity(node, "PVTI_one", target))

    def test_mismatched_project_item_rejected_before_issue_fetch(self):
        mod = load("receipt_project_fail", MODULE)
        with patch.object(mod, "project_item_issue_identity", return_value=False):
            with patch.object(mod, "gh_issue_body") as fetch:
                with self.assertRaisesRegex(RuntimeError, "PROJECT_ITEM_CURRENT_IDENTITY_MISMATCH"):
                    mod.build_receipt(
                        repo_root=Path(__file__).resolve().parents[1],
                        profile="GPT_CHAT", control_repo="G-ACE-inc/server-core",
                        current_issue=15, mutation_scope="routine_fix",
                        design_status="DESIGN_NOT_APPLICABLE", purpose_cu_aligned=True,
                        cu_verified=True, project_item_id="PVTI_wrong",
                    )
                fetch.assert_not_called()

    def test_invalid_current_issue_rejected_before_fetch(self):
        receipt_mod = load("receipt_bad_issue", MODULE)
        with patch.object(receipt_mod, "gh_issue_body") as fetch:
            with self.assertRaisesRegex(RuntimeError, "CURRENT_ISSUE_INVALID"):
                receipt_mod.build_receipt(
                    repo_root=Path(__file__).resolve().parents[1],
                    profile="GPT_CHAT", control_repo="G-ACE-inc/server-core",
                    current_issue=0, mutation_scope="routine_fix",
                    design_status="DESIGN_NOT_APPLICABLE", purpose_cu_aligned=True,
                    cu_verified=True,
                )
            fetch.assert_not_called()

    def test_cli_requires_explicit_current_owner(self):
        receipt_mod = load("receipt_cli", MODULE)
        import sys
        with patch.object(sys, "argv", ["receipt", "--output", "/tmp/unused-receipt.json"]):
            with self.assertRaises(SystemExit) as err:
                receipt_mod.main()
        self.assertEqual(err.exception.code, 2)

    def test_missing_cu_attestation_is_not_automatically_verified(self):
        receipt_mod = load("receipt_missing_cu", MODULE)
        gate_mod = load("gate_missing_cu", GATE)
        with patch.object(receipt_mod, "gh_issue_body", return_value="## Fixed Project purpose (verbatim)\nCanonical purpose\n"):
            receipt = receipt_mod.build_receipt(
                repo_root=Path(__file__).resolve().parents[1],
                profile="GPT_CHAT", control_repo="G-ACE-inc/server-core",
                current_issue=40, mutation_scope="routine_fix",
                design_status="DESIGN_NOT_APPLICABLE", purpose_cu_aligned=None,
            )
        self.assertIs(receipt["cu_verified"], False)
        self.assertIs(receipt["purpose_cu_aligned"], False)
        self.assertNotEqual(gate_mod.evaluate_turn(receipt), "PASS")

    def test_explicit_alignment_is_not_sufficient_without_cu_verification(self):
        receipt_mod = load("receipt_explicit_alignment", MODULE)
        gate_mod = load("gate_explicit_alignment", GATE)
        with patch.object(receipt_mod, "gh_issue_body", return_value="## Fixed Project purpose (verbatim)\nCanonical purpose\n"):
            receipt = receipt_mod.build_receipt(
                repo_root=Path(__file__).resolve().parents[1],
                profile="GPT_CHAT", control_repo="G-ACE-inc/server-core",
                current_issue=40, mutation_scope="routine_fix",
                design_status="DESIGN_NOT_APPLICABLE", purpose_cu_aligned=True,
            )
        self.assertIs(receipt["cu_verified"], False)
        self.assertNotEqual(gate_mod.evaluate_turn(receipt), "PASS")


if __name__ == "__main__":
    unittest.main()
