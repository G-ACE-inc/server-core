import json
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import servercore_result_target as target  # noqa: E402


class ResultTargetTests(unittest.TestCase):
    def test_registered_issue_and_ceiling_are_valid(self):
        value = target.load_target()
        self.assertEqual(value["repository"], target.OWNER)
        self.assertEqual(value["issue_number"], 376)
        self.assertEqual(value["dispatch_comment_ceiling"], 2400)
        self.assertEqual([x["issue_number"] for x in target.candidate_targets(value)], [376, 380, 446, 467])

    def test_invalid_target_denied(self):
        value = target.load_target().copy()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "contract.json"
            for change in ({"issue_number": 0}, {"issue_number": True},
                           {"dispatch_comment_ceiling": 2500}, {"repository": "other/repo"}):
                path.write_text(json.dumps({"result_return": {**value, **change}}))
                with self.assertRaisesRegex(target.ResultTargetError, "CONTRACT_INVALID"):
                    target.load_target(path)

    def test_capacity_guard_denies_before_dispatch(self):
        value = target.load_target()

        def response(comments, *, locked=False, state="open"):
            def runner(args, **_kwargs):
                self.assertEqual(args[-1], "repos/G-ACE-inc/server-core/issues/376")
                return SimpleNamespace(returncode=0, stdout=json.dumps({
                    "comments": comments, "locked": locked, "state": state}))
            return runner

        self.assertEqual(target.check_capacity(value, runner=response(2399)), 2399)
        with self.assertRaisesRegex(target.ResultTargetError, "CAPACITY_EXHAUSTED"):
            target.check_capacity(value, runner=response(2400))
        with self.assertRaisesRegex(target.ResultTargetError, "NOT_WRITABLE"):
            target.check_capacity(value, runner=response(0, locked=True))

    def test_api_failure_and_closed_issue_fail_closed(self):
        value = target.load_target()

        def failed_runner(_args, **_kwargs):
            return SimpleNamespace(returncode=1, stdout="", stderr="HTTP 403")

        with self.assertRaisesRegex(target.ResultTargetError, "RESULT_TARGET_API_UNAVAILABLE"):
            target.check_capacity(value, runner=failed_runner)

        def closed_runner(_args, **_kwargs):
            return SimpleNamespace(returncode=0, stdout=json.dumps({
                "comments": 0, "locked": False, "state": "closed"}))

        with self.assertRaisesRegex(target.ResultTargetError, "RESULT_TARGET_NOT_WRITABLE"):
            target.check_capacity(value, runner=closed_runner)

    def test_pool_rollover_and_unknown_api_fail_closed(self):
        value = target.load_target()
        calls = []
        def response(args, **_kwargs):
            issue = int(args[-1].rsplit("/", 1)[1])
            calls.append(issue)
            return SimpleNamespace(returncode=0, stdout=json.dumps({
                "comments": 2400 if issue == 376 else 0, "locked": False, "state": "open"}))
        self.assertEqual(target.select_available_target(value, runner=response)["issue_number"], 380)
        self.assertEqual(calls, [376, 380])
        calls.clear()
        def both_full(args, **_kwargs):
            issue = int(args[-1].rsplit("/", 1)[1])
            calls.append(issue)
            return SimpleNamespace(returncode=0, stdout=json.dumps({
                "comments": 2400 if issue in (376, 380) else 0,
                "locked": False, "state": "open"}))
        self.assertEqual(target.select_available_target(value, runner=both_full)["issue_number"], 446)
        self.assertEqual(calls, [376, 380, 446])
        calls.clear()
        def three_full(args, **_kwargs):
            issue = int(args[-1].rsplit("/", 1)[1])
            calls.append(issue)
            return SimpleNamespace(returncode=0, stdout=json.dumps({
                "comments": 2400 if issue in (376, 380, 446) else 0,
                "locked": False, "state": "open"}))
        self.assertEqual(target.select_available_target(value, runner=three_full)["issue_number"], 467)
        self.assertEqual(calls, [376, 380, 446, 467])
        def unavailable(args, **_kwargs):
            self.assertTrue(args[-1].endswith("/376"))
            return SimpleNamespace(returncode=1, stdout="")
        with self.assertRaisesRegex(target.ResultTargetError, "API_UNAVAILABLE"):
            target.select_available_target(value, runner=unavailable)
        def full(args, **_kwargs):
            return SimpleNamespace(returncode=0, stdout=json.dumps({
                "comments": 2400, "locked": False, "state": "open"}))
        with self.assertRaisesRegex(target.ResultTargetError, "POOL_EXHAUSTED"):
            target.select_available_target(value, runner=full)

    def test_workflow_checks_capacity_before_sender_and_polls_same_issue(self):
        workflow = (ROOT / ".github/workflows/chatgpt-live-api-verify.yml").read_text()
        dispatch = workflow.split("- name: Common bounded Host gateway dispatch", 1)[1]
        self.assertLess(dispatch.index("servercore_result_target.py --repository"),
                        dispatch.index("servercore_bounded_host_gateway_send.py"))
        self.assertIn('--issue "$BOUNDED_RESULT_ISSUE"', workflow)
        self.assertNotIn("--issue 10", workflow)


if __name__ == "__main__":
    unittest.main()
