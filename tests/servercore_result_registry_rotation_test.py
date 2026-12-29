import copy
import base64
import hashlib
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import servercore_result_target as target
import servercore_result_registry_rotation as rotation
import servercore_result_successor_prepare as owner_prepare
import servercore_result_sink as sink


def proof(sha, contract_sha, oldest, historical_max=0):
    host = {"status": "VERIFIED", "unresolved_retiring_pins": 0,
            "unknown_records": 0, "pending_writer": 0, "active_or_queued": 0,
            "receipt_inventory_sha256": "d"*64}
    return {"status": "VERIFIED", "source_sha": sha, "contract_sha256": contract_sha,
            "retired_issue": oldest, "owner_lock_status": "VERIFIED",
            "source_history_verified": True, "historical_receipts_verified": True,
            "historical_max_issue_number": historical_max, "gateway_queued": 0, "hosts": {"contabo": host.copy(), "gserver": host.copy()}}


class RegistryRotationTests(unittest.TestCase):
    def setUp(self):
        self.contract = target.load_target()
        self.contract["issue_number"] = 100
        self.contract["successor_issue_numbers"] = list(range(101, 109))
        self.history = {}
        self.calls = []
        self.issues = []
        self.low = True
        self.throttled = False

    def reader(self, sha):
        return self.history.get(sha)

    def runner(self, args, **_kwargs):
        self.assertEqual(args[:2], ["gh", "api"])
        self.assertNotIn("POST", args)
        self.calls.append(args[-1])
        if "?state=all" in args[-1]:
            return SimpleNamespace(returncode=0, stdout=json.dumps([self.issues]))
        if self.throttled:
            return SimpleNamespace(returncode=1, stdout="", stderr="HTTP 429")
        return SimpleNamespace(returncode=0, stdout=json.dumps({
            "comments": 2400 if self.low else 0, "state": "open", "locked": False}))

    def rotate(self, index, number):
        active = rotation.active_numbers(self.contract)
        sha = f"{index:040x}"
        digest = f"{index:064x}"
        snapshot = proof(sha, digest, active[0], self.contract.get("previous_registry", {}).get("historical_max_issue_number", 0))
        self.issues = []
        pre = rotation.plan_rotation(self.contract, sha, digest, snapshot, self.runner, self.reader)
        self.assertEqual(pre["status"], "OWNER_PREPARE_SUCCESSOR")
        self.assertFalse(pre["applied"])
        issue = {"number": number, "title": pre["issue_title"], "body": pre["issue_body"],
                 "state": "open", "locked": False, "comments": 0}
        self.issues.append(issue)
        plan = rotation.plan_rotation(self.contract, sha, digest, snapshot, self.runner, self.reader)
        self.assertEqual(plan["status"], "OWNER_REVIEW_SOURCE_GENERATION")
        self.assertFalse(plan["publish_authorized"])
        self.history[sha] = {"source_sha": sha, "verified": True, "contract": copy.deepcopy(self.contract)}
        self.contract = plan["proposed_result_return"]
        self.assertEqual(rotation.active_numbers(self.contract), [*active[1:], number])
        self.assertEqual(len(rotation.active_numbers(self.contract)), rotation.ACTIVE_LIMIT)
        return active[0]

    def test_multiple_generations_use_constant_active_registry_and_read_only_history(self):
        retired = [self.rotate(i,108+i) for i in (1,2,3,4)]
        self.assertEqual(retired, [100,101,102,103])
        self.assertEqual(set(self.contract["previous_registry"]), {"source_sha", "retired_issue_number", "evidence_sha256", "historical_max_issue_number"})
        for issue in retired:
            history = rotation.read_history_target(self.contract, issue, self.reader)
            self.assertEqual(history["status"], "HISTORICAL")
            self.assertFalse(history["publish_authorized"])
            self.assertNotIn(issue, [c["issue_number"] for c in target.candidate_targets(self.contract)])
        self.assertEqual(rotation.read_history_target(self.contract, 999, self.reader)["status"], "NOT_FOUND")
        self.assertEqual(rotation.read_history_target(self.contract, retired[0], self.reader, max_steps=1)["status"], "UNKNOWN")
        # Selector uses only active numbers, never historical targets.
        with self.assertRaisesRegex(target.ResultTargetError, "POOL_EXHAUSTED"):
            target.select_available_target(self.contract, runner=self.runner)
        self.assertNotIn("repos/G-ACE-inc/server-core/issues/100", self.calls[-rotation.ACTIVE_LIMIT:])

    def test_twenty_generations_remain_bounded_and_old_lookup_can_continue(self):
        retired = [self.rotate(i, 108+i) for i in range(1, 21)]
        self.assertEqual(len(rotation.active_numbers(self.contract)), rotation.ACTIVE_LIMIT)
        self.assertEqual(self.contract["previous_registry"]["historical_max_issue_number"], retired[-1])
        old = rotation.read_history_target(self.contract, retired[0], self.reader)
        self.assertEqual((old["status"], old["reason"]), ("UNKNOWN", "REGISTRY_HISTORY_LOOKUP_BOUND"))
        cursor = self.reader(old["next_source_sha"])
        continued = rotation.read_history_target(cursor["contract"], retired[0], self.reader)
        self.assertEqual(continued["status"], "HISTORICAL")
        self.assertFalse(continued["publish_authorized"])
        self.assertEqual(rotation.read_history_target(self.contract, retired[0], self.reader,
                         max_steps=1000)["status"], "UNKNOWN")

    def test_unknown_or_unresolved_owner_pin_and_nonfull_or_throttle_never_retire(self):
        sha = "a"*40
        digest = "b"*64
        snapshot = proof(sha, digest, 100)
        for mutate in (lambda p: p["hosts"]["contabo"].update(unresolved_retiring_pins=1),
                       lambda p: p["hosts"]["gserver"].update(unknown_records=1),
                       lambda p: p.update(gateway_queued=1),
                       lambda p: p.update(source_history_verified=False),
                       lambda p: p.update(owner_lock_status="UNKNOWN")):
            bad = copy.deepcopy(snapshot)
            mutate(bad)
            plan = rotation.plan_rotation(self.contract, sha, digest, bad, self.runner, self.reader)
            self.assertEqual(plan["reason"], "REGISTRY_RETIREMENT_EVIDENCE_UNKNOWN_OR_UNRESOLVED")
            self.assertFalse(plan["applied"])
        self.low = False
        self.assertEqual(rotation.plan_rotation(self.contract, sha, digest, snapshot, self.runner,
                         self.reader)["reason"], "REGISTRY_CAPACITY_NOT_PROVEN_LOW")
        self.low = True
        self.throttled = True
        self.assertEqual(rotation.plan_rotation(self.contract, sha, digest, snapshot, self.runner,
                         self.reader)["reason"], "REGISTRY_CAPACITY_NOT_PROVEN_LOW")

    def test_historical_reuse_or_corrupt_source_proof_stops_new_registry(self):
        self.rotate(1,109)
        sha = "2"*40
        digest = "2"*64
        p = proof(sha, digest, 101, 100)
        self.issues = []
        plan = rotation.plan_rotation(self.contract, sha, digest, p, self.runner, self.reader)
        self.issues.append({"number": 100, "title": plan["issue_title"], "body": plan["issue_body"],
                            "state": "open", "locked": False, "comments": 0})
        blocked = rotation.plan_rotation(self.contract, sha, digest, p, self.runner, self.reader)
        self.assertEqual(blocked["reason"], "REGISTRY_SUCCESSOR_HISTORY_CONFLICT_OR_UNKNOWN")
        self.history[f"{1:040x}"]["verified"] = False
        self.assertEqual(rotation.read_history_target(self.contract, 100, self.reader)["status"], "UNKNOWN")
        self.issues[0]["number"] = 110
        blocked = rotation.plan_rotation(self.contract, sha, digest, p, self.runner, self.reader)
        self.assertEqual(blocked["reason"], "REGISTRY_SUCCESSOR_HISTORY_CONFLICT_OR_UNKNOWN")

    def test_old_pin_cannot_publish_or_repin_after_rotation(self):
        retired = self.rotate(1, 109)
        rid = "req_" + "a"*24
        record = {"request_id": rid, "state": "PASS", "recorded_at": "2026-12-29T00:00:00Z",
                  "publication_issue": retired, "published": None}
        with patch.object(sink, "read_record", return_value=record), \
             patch.object(sink, "current_publish_target", return_value=self.contract):
            with self.assertRaisesRegex(sink.SinkError, "RESULT_PUBLICATION_PIN_NOT_REGISTERED"):
                sink.publish_record(rid, runner=lambda *a, **kw: self.fail("historical POST/read not admitted here"))
        # A previously published old receipt is still settled and no new work starts.
        record["published"] = {"id": 7, "url": "https://github.com/G-ACE-inc/server-core/issues/100#issuecomment-7"}
        with patch.object(sink, "read_record", return_value=record), \
             patch.object(sink, "current_publish_target", side_effect=AssertionError("no new publication")):
            self.assertIsNone(sink.publish_record(rid))
        self.assertEqual(record["publication_issue"], retired)

    def test_owner_history_adapter_checks_exact_commit_and_blob(self):
        source_sha = "a"*40
        raw = json.dumps({"result_return": self.contract}).encode()
        row = {"content": base64.b64encode(raw).decode(),
               "sha": hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()}
        owner = owner_prepare.GitHubOwner()
        with patch.object(owner, "repo_api", side_effect=[{"sha": source_sha}, row]) as api:
            result = owner.read_registry_contract(source_sha)
            self.assertTrue(result["verified"])
            self.assertEqual(result["contract"], self.contract)
            self.assertEqual(api.call_args_list[0].args[0], "git/commits/" + source_sha)
        with patch.object(owner, "repo_api", return_value={"sha": "b"*40}):
            with self.assertRaisesRegex(owner_prepare.PrepareError, "SOURCE_UNVERIFIED"):
                owner.read_registry_contract(source_sha)
        with patch.object(owner, "repo_api", side_effect=[{"sha": source_sha}, {**row, "sha": "b"*40}]):
            with self.assertRaisesRegex(owner_prepare.PrepareError, "BLOB_MISMATCH"):
                owner.read_registry_contract(source_sha)

    def test_active_registry_bound_and_link_validation_remain_strict(self):
        self.rotate(1,109)
        invalid = {**self.contract, "previous_registry": {**self.contract["previous_registry"],
                   "retired_issue_number": self.contract["issue_number"]}}
        with self.assertRaisesRegex(target.ResultTargetError, "REGISTRY_HISTORY_INVALID"):
            target.validate_registry_link(invalid, invalid["previous_registry"])
        self.assertEqual(rotation.plan_rotation({**self.contract, "successor_issue_numbers": list(range(200,209))},
                         "2"*40, "2"*64, None, self.runner, self.reader)["reason"],
                         "REGISTRY_ROTATION_NOT_ADMITTED")


if __name__ == "__main__":
    unittest.main()
