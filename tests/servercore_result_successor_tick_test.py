import fcntl
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import servercore_result_successor_tick as tick
import servercore_result_successor_prepare as prepare

BASE = "a" * 40
PIN = "b" * 64
IDENTITY = "c" * 64


class OwnerTickTests(unittest.TestCase):
    def setUp(self):
        self.owner = Mock()
        self.owner.main_sha.return_value = BASE
        self.owner.repo = "G-ACE-inc/server-core"
        self.owner.source_blob.side_effect = lambda sha, path: json.dumps({"result_return":{"issue_number":376}})
        # CI runners may have an unsafe /tmp; fixture only replaces chain acquisition.
        self.tmp = tempfile.TemporaryDirectory()
        self.directory = self.tmp.name
        self.addCleanup(self.tmp.cleanup)
        self.chain = patch.object(prepare, "_owner_attempt_chain",
             side_effect=lambda path: ([os.open(path, os.O_RDONLY | os.O_DIRECTORY)], []))
        self.chain.start()
        self.addCleanup(self.chain.stop)
        self.verify = patch.object(prepare, "_verify_owner_attempt_chain")
        self.verify.start()
        self.addCleanup(self.verify.stop)
        self.uid = patch.object(tick, "OWNER_UID", os.geteuid())
        self.uid.start()
        self.addCleanup(self.uid.stop)
        self.source = patch.object(tick, "verify_source", return_value=(BASE, PIN))
        self.source = self.source.start()
        self.addCleanup(self.source.stop)
        self.plan = patch.object(prepare, "prepare_monotonic")
        self.plan = self.plan.start()
        self.addCleanup(patch.stopall)
        self.durable = patch.object(prepare, "prepare_monotonic_durable")
        self.durable = self.durable.start()
        self.durable.return_value = {"claim_state":"FRESH_CLAIM_PREPARED","durable_attempt":"RECORDED_BEFORE_WRITE","secret":"never emit"}
        self.plan.return_value = {"action":"OWNER_CREATE_IF_STILL_ABSENT","identity":IDENTITY,"claim_state":"ABSENT_OBSERVED"}

    def run_tick(self):
        return tick.tick(self.owner, ROOT, self.directory)

    def record(self, identity=IDENTITY):
        path = Path(self.directory)/("successor-"+identity+".json")
        path.write_text(json.dumps({"schema":"servercore.owner-successor-attempt/v1",
                "identity":identity,"source_sha":BASE,"contract_sha256":PIN}))
        path.chmod(0o600)

    def test_no_capacity_need_or_unknown_no_mutation(self):
        for action in ("NONE", "WAIT_FOR_CAPACITY_EVIDENCE", "REGISTERED_POOL_LIMIT_REQUIRES_OWNER_REVIEW", "OWNER_REVIEW"):
            self.plan.return_value = {"action":action}
            self.assertEqual(self.run_tick()["state"], action)
        self.durable.assert_not_called()

    def test_single_fresh_exact_identity_only_to_existing_durable(self):
        result = self.run_tick()
        self.assertEqual(result["state"], "FRESH_CLAIM_PREPARED")
        self.assertNotIn("secret", result)
        self.durable.assert_called_once_with(self.owner, BASE, PIN, approved_identity=IDENTITY, attempt_dir=self.directory)

    def test_existing_claim_no_mutation(self):
        self.plan.return_value["claim_state"] = "EXISTING_CLAIM_RECHECK_REQUIRED"
        self.run_tick()
        self.durable.assert_not_called()

    def test_prior_unknown_other_identity_blocks_new_claim(self):
        self.record("d"*64)
        with patch.object(tick, "previous_adopted", side_effect=tick.TickError("UNKNOWN")):
            with self.assertRaises(tick.TickError):
                self.run_tick()
        self.durable.assert_not_called()

    def test_prior_confirmed_adoption_allows_next_identity(self):
        self.record("d"*64)
        with patch.object(tick, "previous_adopted") as previous:
            self.run_tick()
        previous.assert_called_once()
        self.durable.assert_called_once()

    def test_same_record_durable_recheck_no_bypass(self):
        self.record()
        self.durable.return_value = {"claim_state":"ABSENT_NOT_PROOF_OF_TERMINAL","durable_attempt":"EXISTING_READBACK_ONLY"}
        with patch.object(tick, "previous_adopted") as previous:
            result = self.run_tick()
        self.assertEqual(result["state"], "ABSENT_NOT_PROOF_OF_TERMINAL")
        previous.assert_not_called()
        self.durable.assert_called_once()

    def test_changed_main_or_source_blocks(self):
        self.source.side_effect = [(BASE, PIN), ("d"*40, PIN)]
        with self.assertRaisesRegex(tick.TickError, "MAIN_CHANGED"):
            self.run_tick()
        self.durable.assert_not_called()

    def test_actor_rejects_before_planning(self):
        self.owner.require_actor.side_effect = tick.TickError("ACTOR")
        with self.assertRaisesRegex(tick.TickError, "ACTOR"):
            self.run_tick()
        self.plan.assert_not_called()
        self.durable.assert_not_called()

    def test_directory_overlap_rejected(self):
        fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(self.run_tick()["state"], "OWNER_TICK_ALREADY_RUNNING")
            self.plan.assert_not_called()
        finally:
            os.close(fd)

    def test_unknown_directory_entry_fails_closed(self):
        (Path(self.directory)/"unrecognized").touch()
        with self.assertRaises(tick.TickError):
            self.run_tick()
        self.durable.assert_not_called()


class SourceTests(unittest.TestCase):
    def test_remote_exact_and_changed_main(self):
        owner = Mock()
        owner.main_sha.return_value = BASE
        owner.source_blob.return_value = "abc"
        self.assertEqual(tick.verify_source(owner, ROOT, lambda path: b"abc")[0], BASE)
        with self.assertRaisesRegex(tick.TickError,"SOURCE_MISMATCH"):
            tick.verify_source(owner, ROOT, lambda path: b"changed")
        owner.main_sha.side_effect = [BASE, "d"*40]
        with self.assertRaisesRegex(tick.TickError,"MAIN_CHANGED"):
            tick.verify_source(owner, ROOT, lambda path: b"abc")

    def test_owner_write_rechecks_actor_without_post(self):
        owner = tick.Owner()
        with patch.object(owner, "require_actor", side_effect=tick.TickError("ACTOR")), \
                patch.object(prepare.GitHubOwner, "api") as api:
            with self.assertRaises(tick.TickError):
                owner.api("anything", method="POST")
        api.assert_not_called()


class PriorAdoptionTests(unittest.TestCase):
    def test_exact_adopted_merged_predecessor_and_unknown_refusal(self):
        owner = Mock()
        owner.repo = "G-ACE-inc/server-core"
        owner.assert_branch = Mock()
        old_contract = {"issue_number":376,"successor_issue_numbers":[380,446,467]}
        ident = {"identity":IDENTITY,"registered":[376,380,446,467]}
        old = {prepare.PATHS[0]:json.dumps({"result_return":old_contract})}
        record = {"source_sha":BASE,"contract_sha256":prepare.digest(old[prepare.PATHS[0]]),"identity":IDENTITY}
        owner.source.return_value = old
        next_contract = {"issue_number":376,"successor_issue_numbers":[380,446,467,9999]}
        owner.source_blob.return_value = json.dumps({"result_return":next_contract})
        pr = {"state":"closed","merged":True,"base":{"ref":"main"},
              "head":{"ref":"fix/terminal-result-capacity-preallocate-"+IDENTITY,
                      "sha":"d"*40,"repo":{"full_name":owner.repo}}}
        owner.repo_api.side_effect = lambda path: [{"number":1}] if path.startswith("pulls?") else pr
        with patch.object(tick.target,"_successor_issue_identity",return_value=ident), \
                 patch.object(prepare,"successor_changes",return_value={"verified":"exact"}) as changes:
            tick.previous_adopted(owner, record, next_contract)
            owner.assert_branch.assert_called_once_with(BASE,"d"*40,{"verified":"exact"})
            changes.assert_called_once()
            with self.assertRaisesRegex(tick.TickError,"HISTORY_REVIEW"):
                tick.previous_adopted(owner,record,old_contract)
            pr["merged"] = False
            with self.assertRaisesRegex(tick.TickError,"RECHECK_REQUIRED"):
                tick.previous_adopted(owner,record,next_contract)

    def test_source_actual_no_follow_and_mode_protection(self):
        # CI may have an unprotected parent: test real rejection, then only
        # assert positive reads when the entire fixture ancestor chain is safe.
        with tempfile.TemporaryDirectory() as p:
            base = Path(p)
            source = base/"source"
            source.write_text("abc")
            link = base/"link"
            link.symlink_to(source)
            with self.assertRaises((tick.TickError,OSError)):
                tick.local_bytes(link)
            source.chmod(0o666)
            with self.assertRaises((tick.TickError,OSError)):
                tick.local_bytes(source)


class ProtectedOwnerGhTests(unittest.TestCase):
    def test_exact_checked_binary_ignores_path_and_preserves_arguments(self):
        # The runner's /usr/bin/true may itself be a symlink; create a real
        # protected executable instead and check the actual argv, without network.
        with tempfile.TemporaryDirectory(dir=Path.home()) as d:
            binary = Path(d) / "gh"
            binary.write_text("#!/bin/sh\n[ \"$#\" -eq 4 ] && [ \"$1\" = api ] && [ \"$2\" = user ] && [ \"$3\" = --method ] && [ \"$4\" = GET ]\n")
            binary.chmod(0o700)
            with patch.object(tick, "OWNER_GH", binary), patch.dict(os.environ, {"PATH": ""}):
                result = tick.protected_gh_runner(["gh", "api", "user", "--method", "GET"],
                                                  capture_output=True, timeout=5)
            self.assertEqual(result.returncode, 0)

    def test_does_not_resolve_foreign_path_or_allow_arbitrary_command(self):
        with patch.object(tick.subprocess, "run") as run:
            for args, kwargs in ((["sh", "api", "user"], {}),
                                 (["gh", "auth", "token"], {}),
                                 (["gh", "api", "user"], {"shell": True}),
                                 (["gh", "api", "user"], {"executable": "/bin/true"})):
                with self.assertRaisesRegex(tick.TickError, "COMMAND_INVALID"):
                    tick.protected_gh_runner(args, **kwargs)
            run.assert_not_called()

    def test_writable_ancestor_symlink_and_writable_binary_stop_before_run(self):
        with tempfile.TemporaryDirectory(dir=Path.home()) as d:
            base = Path(d)
            binary = base / "gh"
            binary.write_text("fixture")
            binary.chmod(0o755)
            linked = base / "link"
            linked.symlink_to(binary)
            with patch.object(tick.subprocess, "run") as run:
                with patch.object(tick, "OWNER_GH", linked):
                    with self.assertRaises((tick.TickError, OSError)):
                        tick.protected_gh_runner(["gh", "api", "user"])
                binary.chmod(0o775)
                with patch.object(tick, "OWNER_GH", binary):
                    with self.assertRaises((tick.TickError, OSError)):
                        tick.protected_gh_runner(["gh", "api", "user"])
                binary.chmod(0o755)
                base.chmod(0o775)
                with patch.object(tick, "OWNER_GH", binary):
                    with self.assertRaises((tick.TickError, OSError)):
                        tick.protected_gh_runner(["gh", "api", "user"])
                run.assert_not_called()
                base.chmod(0o700)

    def test_main_uses_protected_runner_not_shell_lookup(self):
        with patch.object(sys, "argv", ["tick"]), patch.object(tick, "tick", return_value={"state": "NONE"}) as actual, \
                patch("builtins.print"):
            self.assertEqual(tick.main(), 0)
            self.assertIs(actual.call_args.args[0].runner, tick.protected_gh_runner)


if __name__ == "__main__":
    unittest.main()
