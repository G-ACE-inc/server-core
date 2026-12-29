import hashlib
import json
import os
import tempfile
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


class MonotonicOwner(FakeOwner):
    def __init__(self, sources, contract):
        super().__init__(sources, contract)
        self.unknown_claim = False
        self.deny_claim = False
        self.changed_main = False

    def reservation_snapshot(self, *args):
        raise AssertionError("append-only Source prep must not claim global reservation proof")

    def owner_lock_snapshot(self, *args):
        raise AssertionError("append-only Source prep must not claim global dispatch lock")

    def main_sha(self):
        return "f"*40 if self.changed_main else BASE

    def repo_api(self, suffix, **kwargs):
        method = kwargs.get("method", "GET")
        payload = kwargs.get("payload", {})
        if suffix == "git/refs" and method == "POST" and "preallocate-" in payload.get("ref", ""):
            self.prewrite_guard()
            self.writes.append((suffix, method))
            if self.deny_claim:
                raise prepare.PrepareError("OWNER_MUTATION_OUTCOME_UNKNOWN_RECHECK_ONLY")
            if self.head is not None:
                raise AssertionError("duplicate Source ref creation")
            self.head = payload["sha"]
            if self.unknown_claim:
                raise prepare.PrepareError("OWNER_MUTATION_OUTCOME_UNKNOWN_RECHECK_ONLY")
            return {"ref": payload["ref"]}
        if suffix.startswith("git/refs/heads/fix/terminal-result-capacity-preallocate-") and method == "PATCH":
            self.prewrite_guard()
            self.writes.append(("git/refs/heads/claim", method))
            assert self.head == BASE and payload == {"sha": HEAD, "force": False}
            self.head = HEAD
            return {"object": {"sha": HEAD}}
        return super().repo_api(suffix, **kwargs)


class MonotonicPreparationTests(unittest.TestCase):
    def setUp(self):
        self.sources = {p: (ROOT / p).read_text(encoding="utf-8") for p in prepare.PATHS}
        self.contract = json.loads(self.sources[prepare.PATHS[0]])["result_return"]
        self.pin = prepare.digest(self.sources[prepare.PATHS[0]])
        self.owner = MonotonicOwner(self.sources, self.contract)

    def test_atomic_branch_claim_prepares_one_issue_and_unforced_append_pr_without_global_lock(self):
        plan = prepare.prepare_monotonic(self.owner, BASE, self.pin)
        self.assertEqual(plan["claim_state"], "ABSENT_OBSERVED")
        self.assertEqual(self.owner.writes, [])
        with self.assertRaisesRegex(prepare.PrepareError, "APPROVAL_IDENTITY_REQUIRED"):
            prepare.prepare_monotonic(self.owner, BASE, self.pin, apply=True)
        self.assertEqual(self.owner.writes, [])
        first = prepare.prepare_monotonic(self.owner, BASE, self.pin, apply=True,
                                         approved_identity=plan["identity"])
        self.assertEqual(first["claim_state"], "FRESH_CLAIM_PREPARED")
        self.assertTrue(first["source_prepare_only"])
        self.assertFalse(first["main_updated"])
        self.assertFalse(first["runtime_cutover_verified"])
        self.assertEqual(self.owner.writes, [("git/refs", "POST"), ("issues", "POST"),
                         ("git/trees", "POST"), ("git/commits", "POST"),
                         ("git/refs/heads/claim", "PATCH"), ("pulls", "POST")])
        old = json.loads(self.sources[prepare.PATHS[0]])
        updated = json.loads(self.owner.files[prepare.PATHS[0]])
        self.assertEqual(updated["result_return"]["successor_issue_numbers"].pop(), ISSUE)
        self.assertEqual(updated, old)
        previous = self.owner.writes.copy()
        second = prepare.prepare_monotonic(self.owner, BASE, self.pin, apply=True,
                                          approved_identity=plan["identity"])
        self.assertEqual((second["claim_state"], second["state"], second["pr"]),
                         ("EXISTING_CLAIM_READBACK_ONLY", "PR_OBSERVED", 17))
        self.assertEqual(self.owner.writes, previous)

    def test_monotonic_preparation_preserves_publisher_contract_and_does_not_authorize_dispatch(self):
        # The exact existing Source publisher registration is not changed by
        # a safe append-only draft. A synthetic config tests this independently
        # of the production ID and without any real GitHub or Host operations.
        from unittest.mock import patch
        from contextlib import redirect_stdout, redirect_stderr
        import io
        sources = dict(self.sources)
        old = json.loads(sources[prepare.PATHS[0]])
        old["result_return"]["publisher_user_ids"]=[123]
        # Preserve the canonical multiline source convention used by source
        # append. Only the fixture publisher value changes, not other fields.
        sources[prepare.PATHS[0]] = json.dumps(old, indent=2, ensure_ascii=False)+"\n"
        contract = old["result_return"]
        owner = MonotonicOwner(sources,contract)
        pin = prepare.digest(sources[prepare.PATHS[0]])
        with patch.object(target,"load_target",return_value=contract):
            plan = prepare.prepare_monotonic(owner,BASE,pin)
            result = prepare.prepare_monotonic(owner,BASE,pin,apply=True,approved_identity=plan["identity"])
        after = json.loads(owner.files[prepare.PATHS[0]])["result_return"]
        self.assertEqual(after["publisher_user_ids"],[123])
        self.assertEqual(after["successor_issue_numbers"].pop(),ISSUE)
        self.assertEqual(after,contract)
        self.assertTrue(result["source_prepare_only"])
        self.assertTrue(result["global_admission_lock_required_for_runtime_cutover"])
        self.assertFalse(result["main_updated"])
        self.assertFalse(result["runtime_cutover_verified"])
        # A prepared empty standby does not grant return authority. The
        # normal dispatcher must still refuse missing Publisher admission.
        bad = dict(contract)
        del bad["publisher_user_ids"]
        out,err=io.StringIO(),io.StringIO()
        with patch.object(target,"load_target",return_value=bad), \
                patch.object(target,"_select_available_target_with_count") as select, \
                redirect_stdout(out),redirect_stderr(err):
            self.assertEqual(target.main(["--repository",target.OWNER]),48)
        self.assertIn("RESULT_PUBLISHER_AUTHORITY_NOT_ADMITTED",err.getvalue())
        select.assert_not_called()

    def test_unknown_claim_or_unknown_issue_never_repeats_protected_post(self):
        for failure in ("claim", "issue"):
            owner = MonotonicOwner(self.sources, self.contract)
            plan = prepare.prepare_monotonic(owner, BASE, self.pin)
            owner.unknown_claim = failure == "claim"
            owner.unknown_create = failure == "issue"
            with self.assertRaisesRegex(prepare.PrepareError, "OUTCOME_UNKNOWN_RECHECK_ONLY"):
                prepare.prepare_monotonic(owner, BASE, self.pin, apply=True,
                                          approved_identity=plan["identity"])
            previous = owner.writes.copy()
            result = prepare.prepare_monotonic(owner, BASE, self.pin, apply=True,
                                              approved_identity=plan["identity"])
            self.assertEqual(result["claim_state"], "EXISTING_CLAIM_RECHECK_REQUIRED")
            self.assertEqual(owner.writes, previous)
            self.assertEqual(owner.writes.count(("git/refs", "POST")), 1)
            self.assertEqual(owner.writes.count(("issues", "POST")), int(failure == "issue"))

    def test_existing_writable_standby_prevents_unnecessary_issue_and_unknown_is_not_full(self):
        def enough(args, **kw):
            self.assertNotIn("?state=all", args[-1])
            return SimpleNamespace(returncode=0, stdout=json.dumps({
                "comments": 0, "state": "open", "locked": False}))
        self.owner.runner = enough
        result = prepare.prepare_monotonic(self.owner, BASE, self.pin, apply=True,
                                           approved_identity="unneeded")
        self.assertEqual(result["action"], "NONE")
        self.assertEqual(self.owner.writes, [])
        self.owner.runner = lambda *a, **kw: SimpleNamespace(returncode=1, stdout="", stderr="HTTP 429")
        result = prepare.prepare_monotonic(self.owner, BASE, self.pin, apply=True,
                                           approved_identity="unneeded")
        self.assertEqual(result["action"], "WAIT_FOR_CAPACITY_EVIDENCE")
        self.assertEqual(self.owner.writes, [])

    def test_permissions_and_source_cas_fail_closed_before_issue_create(self):
        owner = MonotonicOwner(self.sources, self.contract)
        owner.deny_claim = True
        plan = prepare.prepare_monotonic(owner, BASE, self.pin)
        with self.assertRaisesRegex(prepare.PrepareError, "OUTCOME_UNKNOWN_RECHECK_ONLY"):
            prepare.prepare_monotonic(owner, BASE, self.pin, apply=True,
                                      approved_identity=plan["identity"])
        self.assertEqual(owner.writes, [("git/refs", "POST")])
        observed = prepare.prepare_monotonic(owner, BASE, self.pin, recheck_only=True)
        self.assertEqual(observed["claim_state"], "ABSENT_NOT_PROOF_OF_TERMINAL")
        self.assertFalse(observed["mutation_retry_authorized"])
        self.assertEqual(owner.writes, [("git/refs", "POST")])
        owner = MonotonicOwner(self.sources, self.contract)
        plan = prepare.prepare_monotonic(owner, BASE, self.pin)
        old_api = owner.repo_api
        def change_after_claim(suffix, **kwargs):
            response = old_api(suffix, **kwargs)
            if suffix == "git/refs" and kwargs.get("method") == "POST":
                owner.changed_main = True
            return response
        owner.repo_api = change_after_claim
        with self.assertRaisesRegex(prepare.PrepareError, "OWNER_MAIN_CHANGED"):
            prepare.prepare_monotonic(owner, BASE, self.pin, apply=True,
                                      approved_identity=plan["identity"])
        self.assertEqual(owner.writes, [("git/refs", "POST")])
        observed = prepare.prepare_monotonic(owner, BASE, self.pin, recheck_only=True)
        self.assertEqual((observed["claim_state"], observed["current_main"]),
                         ("EXISTING_CLAIM_RECHECK_REQUIRED", "f"*40))
        self.assertFalse(observed["mutation_retry_authorized"])
        self.assertEqual(owner.writes, [("git/refs", "POST")])



class DurableMonotonicPreparationTests(unittest.TestCase):
    def setUp(self):
        self.sources = {p: (ROOT / p).read_text(encoding="utf-8") for p in prepare.PATHS}
        self.contract = json.loads(self.sources[prepare.PATHS[0]])["result_return"]
        self.pin = prepare.digest(self.sources[prepare.PATHS[0]])
        self.owner = MonotonicOwner(self.sources, self.contract)
        self.identity = prepare.prepare_monotonic(self.owner, BASE, self.pin)["identity"]
        # The Owner path contract rejects group/other-writable ancestors,
        # including the usual shared /tmp. Use the current test Owner's home.
        self.tmp = tempfile.TemporaryDirectory(dir=Path.home().resolve())
        self.addCleanup(self.tmp.cleanup)
        self.parent = Path(self.tmp.name) / "parent"
        self.parent.mkdir(mode=0o700)
        self.directory = str(self.parent / "attempt")
        Path(self.directory).mkdir(mode=0o700)
        self.marker = Path(self.directory) / ("successor-" + self.identity + ".json")

    def apply(self, **kwargs):
        return prepare.prepare_monotonic_durable(self.owner, BASE, self.pin,
            approved_identity=self.identity, attempt_dir=kwargs.get("directory", self.directory))

    def test_attempt_is_fsynced_before_first_remote_write_and_absent_unknown_never_replayed(self):
        self.owner.deny_claim = True
        prior = self.owner.repo_api
        def assert_durable(suffix, **kwargs):
            if kwargs.get("method") == "POST":
                record = json.loads(self.marker.read_text())
                self.assertEqual(record["identity"], self.identity)
                self.assertEqual(record["source_sha"], BASE)
                self.assertEqual(self.marker.stat().st_mode & 0o777, 0o600)
            return prior(suffix, **kwargs)
        self.owner.repo_api = assert_durable
        with self.assertRaisesRegex(prepare.PrepareError, "OUTCOME_UNKNOWN_RECHECK_ONLY"):
            self.apply()
        self.assertIsNone(self.owner.head)
        self.assertEqual(self.owner.writes, [("git/refs", "POST")])
        self.owner.deny_claim = False
        result = self.apply()
        self.assertEqual(result["claim_state"], "ABSENT_NOT_PROOF_OF_TERMINAL")
        self.assertEqual(result["durable_attempt"], "EXISTING_READBACK_ONLY")
        self.assertFalse(result["mutation_retry_authorized"])
        self.assertEqual(self.owner.writes, [("git/refs", "POST")])

    def test_success_is_preserved_and_second_invocation_only_reads_back(self):
        first = self.apply()
        self.assertTrue(first["applied"])
        self.assertEqual(first["durable_attempt"], "RECORDED_BEFORE_WRITE")
        prepared = json.loads(self.owner.files[prepare.PATHS[0]])["result_return"]
        self.assertEqual(prepared["publisher_user_ids"], self.contract["publisher_user_ids"])
        self.assertEqual(prepared["successor_issue_numbers"].pop(), ISSUE)
        self.assertEqual(prepared, self.contract)
        self.assertTrue(first["source_prepare_only"])
        self.assertFalse(first["main_updated"])
        self.assertFalse(first["runtime_cutover_verified"])
        previous = list(self.owner.writes)
        result = self.apply()
        self.assertEqual(result["state"], "PR_OBSERVED")
        self.assertEqual(result["durable_attempt"], "EXISTING_READBACK_ONLY")
        self.assertEqual(self.owner.writes, previous)

    def test_unconfigured_insecure_symlink_and_malformed_attempt_fail_closed(self):
        for directory in (None, self.directory + "/missing"):
            with self.assertRaisesRegex(prepare.PrepareError, "PROTECTED_ATTEMPT_DIR_REQUIRED"):
                self.apply(directory=directory)
        os.chmod(self.directory, 0o755)
        with self.assertRaisesRegex(prepare.PrepareError, "PROTECTED_ATTEMPT_DIR_REQUIRED"):
            self.apply()
        os.chmod(self.directory, 0o700)
        symlink = Path(self.directory) / "link"
        symlink.symlink_to(self.directory)
        with self.assertRaisesRegex(prepare.PrepareError, "PROTECTED_ATTEMPT_DIR_REQUIRED"):
            self.apply(directory=str(symlink))
        self.marker.write_text("{")
        os.chmod(self.marker, 0o600)
        with self.assertRaisesRegex(prepare.PrepareError, "ATTEMPT_READBACK_INVALID"):
            self.apply()
        self.assertEqual(self.owner.writes, [])

    def test_writable_ancestor_and_symlink_parent_reject_before_any_write(self):
        for parent in (self.parent, Path(self.tmp.name)):
            os.chmod(parent, 0o775)
            try:
                with self.assertRaisesRegex(prepare.PrepareError, "PROTECTED_ATTEMPT_DIR_REQUIRED"):
                    self.apply()
                self.assertEqual(self.owner.writes, [])
                self.assertFalse(self.marker.exists())
            finally:
                os.chmod(parent, 0o700)
        alias = Path(self.tmp.name) / "alias"
        alias.symlink_to(self.parent, target_is_directory=True)
        with self.assertRaisesRegex(prepare.PrepareError, "PROTECTED_ATTEMPT_DIR_REQUIRED"):
            self.apply(directory=str(alias / "attempt"))
        self.assertEqual(self.owner.writes, [])

    def test_parent_replacement_during_plan_rejects_stale_directory_fd(self):
        original = self.owner.main_sha
        moved = Path(self.tmp.name) / "moved"
        changed = False
        def changed_main():
            nonlocal changed
            if not changed:
                changed = True
                self.parent.rename(moved)
                self.parent.mkdir(mode=0o700)
                Path(self.directory).mkdir(mode=0o700)
            return original()
        self.owner.main_sha = changed_main
        with self.assertRaisesRegex(prepare.PrepareError, "PROTECTED_ATTEMPT_DIR_REQUIRED"):
            self.apply()
        self.assertEqual(self.owner.writes, [])
        self.assertFalse(self.marker.exists())
        self.assertFalse((moved / "attempt" / self.marker.name).exists())

    def test_parent_mode_change_after_first_claim_stops_further_writes(self):
        original = self.owner.repo_api
        def change_parent(suffix, **kwargs):
            result = original(suffix, **kwargs)
            if suffix == "git/refs" and kwargs.get("method") == "POST":
                os.chmod(self.parent, 0o775)
            return result
        self.owner.repo_api = change_parent
        try:
            with self.assertRaisesRegex(prepare.PrepareError, "PROTECTED_ATTEMPT_DIR_REQUIRED"):
                self.apply()
            self.assertEqual(self.owner.writes, [("git/refs", "POST")])
            self.assertTrue(self.marker.exists())
        finally:
            os.chmod(self.parent, 0o700)
        result = self.apply()
        self.assertEqual(result["durable_attempt"], "EXISTING_READBACK_ONLY")
        self.assertEqual(self.owner.writes, [("git/refs", "POST")])

    def test_marker_inode_replacement_after_first_claim_stops_further_writes(self):
        original = self.owner.repo_api
        def replace_marker(suffix, **kwargs):
            result = original(suffix, **kwargs)
            if suffix == "git/refs" and kwargs.get("method") == "POST":
                replacement = self.marker.with_suffix(".replacement")
                replacement.write_bytes(self.marker.read_bytes())
                os.chmod(replacement, 0o600)
                os.replace(replacement, self.marker)
            return result
        self.owner.repo_api = replace_marker
        with self.assertRaisesRegex(prepare.PrepareError, "ATTEMPT_READBACK_INVALID"):
            self.apply()
        self.assertEqual(self.owner.writes, [("git/refs", "POST")])
        result = self.apply()
        self.assertEqual(result["durable_attempt"], "EXISTING_READBACK_ONLY")
        self.assertEqual(self.owner.writes, [("git/refs", "POST")])

    def test_failed_fsync_never_dispatches_and_marker_forbids_automatic_retry(self):
        with patch.object(prepare.os, "fsync", side_effect=OSError()):
            with self.assertRaisesRegex(prepare.PrepareError, "ATTEMPT_STORAGE_FAILED"):
                self.apply()
        self.assertEqual(self.owner.writes, [])
        self.assertTrue(self.marker.exists())
        result = self.apply()
        self.assertEqual(result["durable_attempt"], "EXISTING_READBACK_ONLY")
        self.assertEqual(self.owner.writes, [])

if __name__ == "__main__":
    unittest.main()
