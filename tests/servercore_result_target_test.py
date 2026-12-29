import json
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import servercore_result_target as target  # noqa: E402

EXPECTED_REGISTERED = [376, 380, 446, 467, 485]


class ResultTargetTests(unittest.TestCase):
    def test_registered_issue_and_ceiling_are_valid(self):
        value = target.load_target()
        self.assertEqual(value["repository"], target.OWNER)
        self.assertEqual(value["issue_number"], 376)
        self.assertEqual(value["dispatch_comment_ceiling"], 2400)
        self.assertEqual([x["issue_number"] for x in target.candidate_targets(value)], EXPECTED_REGISTERED)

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
        # Test every registered standby, including later owner-approved additions.
        for index, expected in enumerate(EXPECTED_REGISTERED):
            calls.clear()
            def before_full(args, **_kwargs):
                issue = int(args[-1].rsplit("/", 1)[1])
                calls.append(issue)
                return SimpleNamespace(returncode=0, stdout=json.dumps({
                    "comments": 2400 if issue in EXPECTED_REGISTERED[:index] else 0,
                    "locked": False, "state": "open"}))
            self.assertEqual(target.select_available_target(value, runner=before_full)["issue_number"], expected)
            self.assertEqual(calls, EXPECTED_REGISTERED[:index+1])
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

    def test_capacity_warning_is_lazy_and_never_changes_selection(self):
        value = target.load_target()
        calls = []
        def runner(args, **_kwargs):
            issue = int(args[-1].rsplit("/", 1)[1])
            calls.append(issue)
            return SimpleNamespace(returncode=0, stdout=json.dumps({
                "comments": 2400 if issue != EXPECTED_REGISTERED[-1] else 2200,
                "locked": False, "state": "open"}))
        selected, count = target._select_available_target_with_count(value, runner)
        self.assertEqual(selected["issue_number"], EXPECTED_REGISTERED[-1])
        self.assertEqual(calls, EXPECTED_REGISTERED)
        self.assertEqual(target.dispatch_capacity_warning(value, selected, count, runner),
                         {"status": "LOW", "known_dispatch_slots": 200, "warning_reserve": 240})
        self.assertEqual(calls, EXPECTED_REGISTERED)
        self.assertIsNone(target.dispatch_capacity_warning(value, selected, 0,
                          runner=lambda *a, **kw: self.fail("unnecessary capacity read")))

    def test_capacity_warning_later_successor_and_unknown(self):
        value = target.load_target()
        selected = target.candidate_targets(value)[0]
        calls = []
        def later_open(args, **_kwargs):
            calls.append(int(args[-1].rsplit("/", 1)[1]))
            return SimpleNamespace(returncode=0, stdout=json.dumps({
                "comments": 0, "locked": False, "state": "open"}))
        self.assertIsNone(target.dispatch_capacity_warning(value, selected, 2300, later_open))
        self.assertEqual(calls, [380])
        def failed_runner(*_args, **_kwargs):
            return SimpleNamespace(returncode=1, stdout="")
        warning = target.dispatch_capacity_warning(value, selected, 2300, failed_runner)
        self.assertEqual(warning["status"], "UNKNOWN")
        self.assertEqual(warning["known_dispatch_slots"], 100)
        self.assertEqual(selected["issue_number"], 376)

    def test_pool_plan_idempotency_and_conflicts_read_only(self):
        value = target.load_target()
        calls = []
        existing = []
        def runner(args, **_kwargs):
            self.assertEqual(args[:2], ["gh", "api"])
            self.assertNotIn("POST", args)
            calls.append(args[-1])
            if "?state=all" in args[-1]:
                return SimpleNamespace(returncode=0, stdout=json.dumps([existing]))
            n = int(args[-1].rsplit("/", 1)[1])
            return SimpleNamespace(returncode=0, stdout=json.dumps({
                "comments": 2400 if n != 467 else 2350, "locked": False, "state": "open"}))
        plan = target.plan_successor(value, "a"*64, runner)
        self.assertEqual(plan["capacity"]["status"], "LOW")
        self.assertEqual(plan["capacity"]["known_dispatch_slots"], 50)
        self.assertEqual(plan["action"], "OWNER_CREATE_IF_STILL_ABSENT")
        self.assertFalse(plan["applied"])
        self.assertTrue(plan["owner_single_writer_required"])
        self.assertEqual(plan, target.plan_successor(value, "a"*64, runner))
        issue = {"number": 9999, "title": plan["issue_title"], "body": plan["issue_body"],
                 "state": "open", "locked": False, "comments": 0}
        existing[:] = [issue]
        reused = target.plan_successor(value, "a"*64, runner)
        self.assertEqual(reused["action"], "OWNER_REUSE_AND_PREPARE_PR")
        self.assertEqual(reused["successor_issue"], 9999)
        self.assertEqual(reused["proposed_successor_issue_numbers"], [*EXPECTED_REGISTERED[1:], 9999])
        self.assertEqual(reused["identity"], plan["identity"])
        self.assertEqual(reused, target.plan_successor(value, "a"*64, runner))
        for changed in ({"body": "unrelated"}, {"state": "closed"}, {"locked": True}, {"comments": 1}):
            existing[:] = [{**issue, **changed}]
            conflict = target.plan_successor(value, "a"*64, runner)
            self.assertEqual((conflict["action"], conflict["reason"]),
                             ("OWNER_REVIEW", "RESULT_SUCCESSOR_IDENTITY_CONFLICT"))
        existing[:] = [issue, {**issue, "number": 10000}]
        self.assertEqual(target.plan_successor(value, "a"*64, runner)["action"], "OWNER_REVIEW")

    def test_pool_plan_unknown_registration_limit_and_discovery_failure(self):
        value = target.load_target()
        def unavailable(*_args, **_kwargs):
            return SimpleNamespace(returncode=1, stdout="")
        self.assertEqual(target.plan_successor(value, "b"*64, unavailable)["action"],
                         "WAIT_FOR_CAPACITY_EVIDENCE")
        def full(args, **_kwargs):
            self.assertNotIn("?state=all", args[-1])
            return SimpleNamespace(returncode=0, stdout=json.dumps({
                "comments": 2400, "locked": False, "state": "open"}))
        maxed = {**value, "successor_issue_numbers": list(range(500, 508))}
        plan = target.plan_successor(maxed, "b"*64, full)
        self.assertEqual(plan["action"], "REGISTERED_POOL_LIMIT_REQUIRES_OWNER_REVIEW")
        self.assertEqual(plan["capacity"]["status"], "EXHAUSTED")
        def discovery_fails(args, **kwargs):
            if "?state=all" in args[-1]:
                return unavailable()
            return full(args, **kwargs)
        plan = target.plan_successor(value, "b"*64, discovery_fails)
        self.assertEqual((plan["action"], plan["reason"]),
                         ("OWNER_REVIEW", "RESULT_SUCCESSOR_DISCOVERY_UNAVAILABLE"))

    def test_negative_comment_count_cannot_create_false_headroom(self):
        value = target.load_target()
        with self.assertRaisesRegex(target.ResultTargetError, "RESPONSE_INVALID"):
            target.check_capacity(value, runner=lambda *a, **kw: SimpleNamespace(
                returncode=0, stdout=json.dumps({"comments": -1, "locked": False, "state": "open"})))

    def test_throttling_and_partial_response_never_become_hard_exhaustion(self):
        value = target.load_target()
        for error in ("HTTP 429", "HTTP 403: rate limit exceeded",
                      "HTTP 403\\nRetry-After: 60\\nx-ratelimit-reset: 1234567890"):
            calls = []
            def limited(args, **_kwargs):
                calls.append(args[-1])
                return SimpleNamespace(returncode=1, stdout="", stderr=error)
            with self.assertRaisesRegex(target.ResultTargetError, "API_THROTTLED"):
                target.select_available_target(value, runner=limited)
            self.assertEqual(len(calls), 1)
            calls.clear()
            plan = target.plan_successor(value, "a"*64, limited)
            self.assertEqual(plan["capacity"]["status"], "UNKNOWN")
            self.assertEqual(plan["action"], "WAIT_FOR_CAPACITY_EVIDENCE")
            self.assertTrue(all("?state=all" not in path for path in calls))
        def partial(*args, **kwargs):
            return SimpleNamespace(returncode=0, stdout=json.dumps({"comments": 2400}))
        with self.assertRaisesRegex(target.ResultTargetError, "RESPONSE_INVALID"):
            target.select_available_target(value, runner=partial)
        self.assertEqual(target.plan_successor(value, "a"*64, partial)["action"],
                         "WAIT_FOR_CAPACITY_EVIDENCE")
        def forbidden(*args, **kwargs):
            return SimpleNamespace(returncode=1, stdout="", stderr="HTTP 403: permission denied")
        with self.assertRaisesRegex(target.ResultTargetError, "API_UNAVAILABLE"):
            target.select_available_target(value, runner=forbidden)
        def discovery_throttled(args, **kwargs):
            if "?state=all" in args[-1]:
                return SimpleNamespace(returncode=1, stdout="", stderr="HTTP 429")
            return SimpleNamespace(returncode=0, stdout=json.dumps({
                "comments": 2400, "locked": False, "state": "open"}))
        plan = target.plan_successor(value, "a"*64, discovery_throttled)
        self.assertEqual((plan["action"], plan["reason"]),
                         ("OWNER_REVIEW", "RESULT_SUCCESSOR_DISCOVERY_THROTTLED"))

    def test_verified_reservations_reduce_effective_headroom_conservatively(self):
        value = target.load_target()
        def runner(args, **_kwargs):
            if "?state=all" in args[-1]:
                return SimpleNamespace(returncode=0, stdout=json.dumps([[]]))
            n = int(args[-1].rsplit("/", 1)[1])
            return SimpleNamespace(returncode=0, stdout=json.dumps({
                "comments": 2100 if n == EXPECTED_REGISTERED[-1] else 2400,
                "locked": False, "state": "open"}))
        self.assertEqual(target.plan_successor(value, "a"*64, runner)["action"], "NONE")
        plan = target.plan_successor(value, "a"*64, runner, reserved_slots=100)
        self.assertEqual(plan["capacity"]["raw_status"], "SUFFICIENT")
        self.assertEqual(plan["capacity"]["status"], "RESERVATION_LOW")
        self.assertEqual(plan["capacity"]["effective_known_dispatch_slots"], 200)
        self.assertEqual(plan["action"], "OWNER_CREATE_IF_STILL_ABSENT")
        exhausted = target.plan_successor(value, "a"*64, runner, reserved_slots=500)
        self.assertEqual(exhausted["capacity"]["status"], "RESERVATION_EXHAUSTED")
        self.assertEqual(exhausted["capacity"]["known_dispatch_slots"], 300)

    def test_monotonic_preparation_has_one_spare_policy_even_before_low_threshold(self):
        value = target.load_target()
        calls = []
        def runner(args, **_kwargs):
            calls.append(args[-1])
            if "?state=all" in args[-1]:
                return SimpleNamespace(returncode=0, stdout=json.dumps([[]]))
            n = int(args[-1].rsplit("/", 1)[1])
            return SimpleNamespace(returncode=0, stdout=json.dumps({
                "comments": 10 if n == EXPECTED_REGISTERED[-1] else 2400,
                "locked": False, "state": "open"}))
        plan = target.plan_monotonic_successor(value, "a"*64, runner)
        self.assertEqual(plan["capacity"]["status"], "SUFFICIENT")
        self.assertEqual(plan["action"], "OWNER_CREATE_IF_STILL_ABSENT")
        self.assertTrue(plan["source_prepare_claim_required"])
        self.assertIn(plan["identity"], plan["proposed_branch"])
        self.assertFalse(plan["applied"])
        self.assertEqual(sum("?state=all" in x for x in calls), 1)
        calls.clear()
        def with_spare(args, **_kwargs):
            self.assertNotIn("?state=all", args[-1])
            return SimpleNamespace(returncode=0, stdout=json.dumps({
                "comments": 10, "locked": False, "state": "open"}))
        self.assertEqual(target.plan_monotonic_successor(value, "a"*64, with_spare)["action"], "NONE")

    def test_workflow_checks_capacity_before_sender_and_polls_same_issue(self):
        workflow = (ROOT / ".github/workflows/chatgpt-live-api-verify.yml").read_text()
        dispatch = workflow.split("- name: Common bounded Host gateway dispatch", 1)[1]
        self.assertLess(dispatch.index("servercore_result_target.py --repository"),
                        dispatch.index("servercore_bounded_host_gateway_send.py"))
        self.assertIn('--issue "$BOUNDED_RESULT_ISSUE"', workflow)
        self.assertNotIn("--issue 10", workflow)


if __name__ == "__main__":
    unittest.main()
