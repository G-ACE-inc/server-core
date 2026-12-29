import hashlib
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import servercore_result_successor_prepare as prepare
import servercore_result_target as target


BASE = "a" * 40
HEAD = "b" * 40
ISSUE = 9999


class FakeOwner(prepare.GitHubOwner):
    def __init__(self, sources, contract):
        super().__init__(runner=self.run)
        self.sources = sources
        self.contract = contract
        self.issues = []
        self.writes = []
        self.head = None
        self.pr = None
        self.files = None
        self.unknown_create = False

    def run(self, args, **kw):
        assert args[0:2] == ["gh", "api"]
        if "?state=all" in args[-1]:
            return SimpleNamespace(returncode=0, stdout=json.dumps([self.issues]))
        n = int(args[-1].rsplit("/", 1)[1])
        registered = [x["issue_number"] for x in target.candidate_targets(self.contract)]
        return SimpleNamespace(returncode=0, stdout=json.dumps({
            "comments": 2390 if n == registered[-1] else 2400, "state": "open", "locked": False}))

    def reservation_snapshot(self, expected_main, expected_contract):
        return {"status": "VERIFIED", "main": expected_main, "contract_sha256": expected_contract,
                "pending": 2, "queued": 1, "lock_id": "existing-fixture-owner-lock"}

    def owner_lock_snapshot(self, expected_main, expected_contract):
        return {"status": "VERIFIED", "main": expected_main, "contract_sha256": expected_contract,
                "single_writer": True, "lock_id": "existing-fixture-owner-lock"}

    def main_sha(self):
        return BASE

    def source(self, sha):
        return self.sources.copy() if sha == BASE else self.files.copy()

    def matching_head(self, branch):
        return self.head

    def assert_regular_modes(self, base):
        assert base == BASE

    def repo_api(self, suffix, **kwargs):
        method = kwargs.get("method", "GET")
        payload = kwargs.get("payload", {})
        if method != "GET":
            if self.prewrite_guard is None:
                raise prepare.PrepareError("OWNER_WRITE_GUARD_REQUIRED")
            self.prewrite_guard()
            self.writes.append((suffix, method))
        if suffix == "issues" and method == "POST":
            self.issues.append({"number": ISSUE, **payload, "state": "open", "locked": False, "comments": 0})
            if self.unknown_create:
                self.unknown_create = False
                raise prepare.PrepareError("OWNER_MUTATION_OUTCOME_UNKNOWN_RECHECK_ONLY")
            return {"number": ISSUE}
        if suffix == "git/commits/" + BASE:
            return {"tree": {"sha": "c"*40}, "parents": []}
        if suffix == "git/trees" and method == "POST":
            self.files = {x["path"]: x["content"] for x in payload["tree"]}
            return {"sha": "d"*40}
        if suffix == "git/commits" and method == "POST":
            assert payload["parents"] == [BASE]
            return {"sha": HEAD}
        if suffix == "git/refs" and method == "POST":
            assert payload["ref"] == f"refs/heads/fix/terminal-result-capacity-successor-{ISSUE}"
            self.head = payload["sha"]
            return {"ref": payload["ref"]}
        if suffix == "git/commits/" + HEAD:
            return {"parents": [{"sha": BASE}]}
        if suffix == "compare/" + BASE + "..." + HEAD:
            return {"files": [{"filename": p, "status": "modified"} for p in self.files]}
        if suffix.startswith("pulls?"):
            return [self.pr] if self.pr else []
        if suffix == "pulls" and method == "POST":
            assert payload["base"] == "main" and payload["draft"]
            self.pr = {"number": 17, "state": "open", "head": {"sha": HEAD}, "base": {"ref": "main"}}
            return self.pr
        if suffix == "pulls/17":
            return self.pr
        raise AssertionError("Unexpected API boundary: " + suffix)


class OwnerPrepareTests(unittest.TestCase):
    def setUp(self):
        self.sources = {p: (ROOT / p).read_text(encoding="utf-8") for p in prepare.PATHS}
        self.contract = json.loads(self.sources[prepare.PATHS[0]])["result_return"]
        self.pin = prepare.digest(self.sources[prepare.PATHS[0]])
        self.owner = FakeOwner(self.sources, self.contract)

    def test_dry_run_and_owner_apply_are_idempotent_on_existing_api_protocol(self):
        plan = prepare.prepare(self.owner, BASE, self.pin)
        self.assertEqual(plan["action"], "OWNER_CREATE_IF_STILL_ABSENT")
        self.assertTrue(plan["dry_run"])
        self.assertEqual(self.owner.writes, [])
        with self.assertRaisesRegex(prepare.PrepareError, "APPROVAL_OR_SINGLE_WRITER"):
            prepare.prepare(self.owner, BASE, self.pin, apply=True,
                            approved_identity=plan["identity"], owner_single_writer=False)
        self.assertEqual(self.owner.writes, [])
        first = prepare.prepare(self.owner, BASE, self.pin, apply=True,
                              approved_identity=plan["identity"], owner_single_writer=True)
        self.assertEqual((first["successor_issue"], first["head"], first["pr"]), (ISSUE, HEAD, 17))
        self.assertFalse(first["main_updated"])
        self.assertFalse(first["runtime_cutover_verified"])
        self.assertEqual(set(self.owner.files), set(prepare.PATHS))
        changed = json.loads(self.owner.files[prepare.PATHS[0]])
        old = json.loads(self.sources[prepare.PATHS[0]])
        self.assertEqual(changed["result_return"]["successor_issue_numbers"].pop(), ISSUE)
        self.assertEqual(changed, old)
        self.assertEqual(self.owner.writes, [("issues", "POST"), ("git/trees", "POST"),
                         ("git/commits", "POST"), ("git/refs", "POST"), ("pulls", "POST")])
        writes = self.owner.writes.copy()
        again = prepare.prepare(self.owner, BASE, self.pin, apply=True,
                              approved_identity=plan["identity"], owner_single_writer=True)
        self.assertEqual((again["successor_issue"], again["head"], again["pr"]), (ISSUE, HEAD, 17))
        self.assertEqual(self.owner.writes, writes)
        observed = prepare.prepare(self.owner, BASE, self.pin, recheck_only=True)
        self.assertEqual(observed["state"], "PR_OBSERVED")
        self.assertEqual(self.owner.writes, writes)

    def test_unknown_create_is_never_retried_and_next_explicit_run_reuses(self):
        plan = prepare.prepare(self.owner, BASE, self.pin)
        self.owner.unknown_create = True
        with self.assertRaisesRegex(prepare.PrepareError, "OUTCOME_UNKNOWN_RECHECK_ONLY"):
            prepare.prepare(self.owner, BASE, self.pin, apply=True,
                            approved_identity=plan["identity"], owner_single_writer=True)
        self.assertEqual(self.owner.writes, [("issues", "POST")])
        observed = prepare.prepare(self.owner, BASE, self.pin, recheck_only=True)
        self.assertEqual((observed["successor_issue"], observed["state"]), (ISSUE, "BRANCH_NOT_OBSERVED"))
        self.assertEqual(self.owner.writes, [("issues", "POST")])
        result = prepare.prepare(self.owner, BASE, self.pin, apply=True,
                                 approved_identity=plan["identity"], owner_single_writer=True)
        self.assertEqual(result["successor_issue"], ISSUE)
        self.assertEqual(self.owner.writes.count(("issues", "POST")), 1)

    def test_unknown_reservation_or_partial_pin_stops_before_any_mutation(self):
        p = prepare.prepare(self.owner, BASE, self.pin)
        self.assertEqual(p["reservation_status"], "VERIFIED_UPPER_BOUND")
        for snapshot in ({"status": "UNKNOWN"},
                         {"status": "VERIFIED", "main": BASE, "contract_sha256": self.pin, "pending": 0},
                         {"status": "VERIFIED", "main": "f"*40, "contract_sha256": self.pin,
                          "pending": 0, "queued": 0}):
            with patch.object(self.owner, "reservation_snapshot", return_value=snapshot):
                dry = prepare.prepare(self.owner, BASE, self.pin)
                self.assertEqual(dry["reservation_status"], "UNKNOWN")
                with self.assertRaisesRegex(prepare.PrepareError, "RESERVATION_EVIDENCE_UNKNOWN"):
                    prepare.prepare(self.owner, BASE, self.pin, apply=True,
                                    approved_identity=p["identity"], owner_single_writer=True)
            self.assertEqual(self.owner.writes, [])

    def test_cli_confirmation_cannot_substitute_for_live_lock_and_changed_evidence_stops(self):
        plan = prepare.prepare(self.owner, BASE, self.pin)
        own = {"status": "VERIFIED", "main": BASE, "contract_sha256": self.pin,
               "single_writer": True, "lock_id": "existing-fixture-owner-lock"}
        with patch.object(self.owner, "owner_lock_snapshot", return_value={"status": "UNKNOWN"}):
            with self.assertRaisesRegex(prepare.PrepareError, "LOCK_EVIDENCE_UNKNOWN"):
                prepare.prepare(self.owner, BASE, self.pin, apply=True,
                                approved_identity=plan["identity"], owner_single_writer=True)
        self.assertEqual(self.owner.writes, [])
        with patch.object(self.owner, "owner_lock_snapshot", side_effect=[own, own, {**own, "lock_id": "changed"}]):
            with self.assertRaisesRegex(prepare.PrepareError, "LOCK_EVIDENCE_CHANGED"):
                prepare.prepare(self.owner, BASE, self.pin, apply=True,
                                approved_identity=plan["identity"], owner_single_writer=True)
        self.assertEqual(self.owner.writes, [])

    def test_wrong_source_pins_and_existing_branch_conflict_fail_closed(self):
        with self.assertRaisesRegex(prepare.PrepareError, "MAIN_CHANGED"):
            prepare.prepare(self.owner, "f"*40, self.pin)
        with self.assertRaisesRegex(prepare.PrepareError, "CONTRACT_CHANGED"):
            prepare.prepare(self.owner, BASE, "f"*64)
        self.assertEqual(self.owner.writes, [])
        plan = prepare.prepare(self.owner, BASE, self.pin)
        first = prepare.prepare(self.owner, BASE, self.pin, apply=True,
                              approved_identity=plan["identity"], owner_single_writer=True)
        self.owner.files[prepare.PATHS[2]] += "foreign content"
        writes = self.owner.writes.copy()
        with self.assertRaisesRegex(prepare.PrepareError, "BRANCH_CONFLICT"):
            prepare.prepare(self.owner, BASE, self.pin, apply=True,
                            approved_identity=plan["identity"], owner_single_writer=True)
        self.assertEqual(self.owner.writes, writes)


if __name__ == "__main__":
    unittest.main()
