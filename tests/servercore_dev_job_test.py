"""Isolated development terminal (design 16.11): provisioner admission, sandbox shape, Receiver and sender wiring."""
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


job = load("servercore_dev_job_socket", "servercore_dev_job_socket.py")
receiver = load("servercore_bounded_host_receiver", "servercore_bounded_host_receiver.py")
sender = load("servercore_bounded_host_gateway_send", "servercore_bounded_host_gateway_send.py")

DESIGN = "# D\n\n## 16. X\n\n### 16.11 Current design baseline\n\nBody text.\n\n### 16.12 Next\nunrelated\n"
IMAGE = "img:test"


def run_git(root, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(root), *args],
                   check=True, capture_output=True)


def head(root):
    return subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], check=True, capture_output=True,
                          text=True).stdout.strip()


class Fake:
    """Replaces run_bounded: records every docker argv; no Docker is executed."""

    def __init__(self, exit_code=0, sha="0" * 40):
        self.calls, self.exit_code, self.sha = [], exit_code, sha

    def __call__(self, cmd, timeout, kill):
        self.calls.append(cmd)
        full = [cmd[cmd.index("--entrypoint") + 1]] + cmd[cmd.index(IMAGE) + 1:]
        if full[:2] == ["git", "rev-parse"]:
            return 0, (self.sha + "\n").encode(), b"", False, False
        if full[:2] == ["git", "status"]:
            return 0, b" M README.md\n", b"", False, False
        if full[:2] == ["git", "diff"]:
            return 0, b" 1 file changed, 1 insertion(+)\n", b"", False, False
        return self.exit_code, b"job-out", b"job-err", False, False


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "server-core"
        self.root.mkdir()
        self.state = self.tmp / "state"
        run_git(self.root, "init", "-q", "-b", "main")
        (self.root / "README.md").write_text("hello\n")
        (self.root / "docs").mkdir()
        (self.root / "docs/SERVER_CORE_DESIGN.md").write_text(DESIGN)
        (self.root / "operations").mkdir()
        self.write_contract()
        self.commit()
        self.sid = "req_" + "a" * 24
        self.fake = Fake(sha=head(self.root))

    def write_contract(self, executables=("git", "python3", "sh"), design=DESIGN):
        contract = {
            "allowed_command_ids": ["dev.job"], "command_effects": {"dev.job": "dev_job"},
            "dev_job": {"image": IMAGE, "design_section_sha256": job.design_section_digest(design),
                        "allowed_executables": list(executables),
                        "registered_repositories": {"G-ACE-inc/server-core": {
                            "owner": "G-ACE-inc", "root": str(self.root), "branch": "main", "project_item": "P1"}}}}
        (self.root / "operations/github-project-bounded-host.json").write_text(json.dumps(contract))

    def commit(self):
        run_git(self.root, "add", "-A")
        run_git(self.root, "commit", "-q", "-m", "c")

    def request(self, **over):
        value = {"schema": job.SCHEMA, "id": "req_" + os.urandom(12).hex(), "repository": "G-ACE-inc/server-core",
                 "expected_sha": head(self.root), "session": self.sid, "argv": ["git", "status"],
                 "timeout_s": 5, "fresh": False}
        value.update(over)
        return value

    def go(self, value=None, runner=None, **kwargs):
        return job.handle_request(value or self.request(), root=self.root, state_dir=self.state, binary="/usr/bin/docker",
                                  runner=runner or self.fake, **kwargs)

    def denied(self, code, value=None, **kwargs):
        before = len(self.fake.calls)
        with self.assertRaises(job.JobError) as ctx:
            self.go(value, **kwargs)
        self.assertEqual(str(ctx.exception), code)
        self.assertEqual(len(self.fake.calls), before, "denied request must not start a container")


class TrustedOwnerLaunch(unittest.TestCase):
    def test_socket_request_cannot_select_owner_operation(self):
        with self.assertRaisesRegex(job.JobError, "REQUEST_SHAPE_INVALID"):
            job.validate({"schema": job.SCHEMA, "owner_runtime": {}}, {})

    def test_missing_or_unregistered_owner_capability_does_not_invoke(self):
        from types import SimpleNamespace
        root = Path("/owner")
        owner = SimpleNamespace(ROOT=root)
        with patch.object(job, "load_policy", return_value={"registered_repositories":{"G-ACE-inc/server-core":{"owner":"G-ACE-inc","root":str(root)}}}):
            with self.assertRaisesRegex(job.JobError, "OWNER_RUNTIME_CAPABILITIES_REQUIRED"):
                job.run_owner_operation(session="req_"+"a"*24, expected_sha="b"*40,
                    owner_runtime={}, owner_job=owner, project_control=None, root=root)
            with self.assertRaisesRegex(job.JobError, "OWNER_RUNTIME_EXACT_SESSION_REQUIRED"):
                job.run_owner_operation(session="req_"+"a"*24, expected_sha="b"*40,
                    owner_runtime=dict.fromkeys(("entry","argv","owner_admission","capabilities","owner_control","current_reader")),
                    owner_job=owner, project_control=None, root=root)

class ProvisionerPositive(Base):
    def test_sandbox_shape_is_fixed_and_minimal(self):
        result = self.go(self.request(argv=["python3", "-c", "print(1)"]))
        cmd = self.fake.calls[0]
        workspace = str(self.root / ".worktrees/dev-jobs" / self.sid)
        for flag in ("--rm", "--read-only"):
            self.assertIn(flag, cmd)
        self.assertEqual(cmd[cmd.index("--network") + 1], "none")
        self.assertEqual(cmd[cmd.index("--cap-drop") + 1], "ALL")
        self.assertEqual(cmd[cmd.index("--user") + 1], "1000:1000")
        self.assertEqual(cmd[cmd.index("--pull") + 1], "never")
        self.assertIn("no-new-privileges:true", cmd)
        self.assertEqual(cmd.count("--mount"), 1)
        self.assertEqual(cmd[cmd.index("--mount") + 1], "type=bind,src=%s,dst=/work" % workspace)
        flat = " ".join(cmd)
        for forbidden in ("docker.sock", "--privileged", "--volume", " -v ", "--env-file", "--network host", "/run/secrets"):
            self.assertNotIn(forbidden, flat)
        self.assertEqual(result["job_exit"], 0)
        self.assertEqual(result["stdout"], "job-out")
        self.assertEqual(result["changed"], [" M README.md"])
        self.assertEqual(result["project_item"], "P1")
        self.assertEqual(result["base_sha"], head(self.root))
        self.assertTrue((Path(workspace) / "README.md").is_file())  # real clone + checkout of the commit
        self.assertFalse((Path(workspace) / "operations/master-internal-repositories.json").exists())

    def test_workspace_is_clone_of_commit_not_dirty_working_tree(self):
        (self.root / "README.md").write_text("DIRTY HOST BYTES\n")
        self.go()
        self.assertEqual((self.root / ".worktrees/dev-jobs" / self.sid / "README.md").read_text(), "hello\n")

    def test_failing_job_is_reported_not_raised_and_retry_in_same_session_reuses_workspace(self):
        failing = Fake(exit_code=3, sha=head(self.root))
        first = self.go(self.request(argv=["python3", "-c", "raise SystemExit(3)"]), runner=failing)
        self.assertEqual(first["job_exit"], 3)
        workspace = self.root / ".worktrees/dev-jobs" / self.sid
        (workspace / "marker.txt").write_text("kept")
        second = self.go(self.request(argv=["git", "status"]))
        self.assertEqual(second["job_exit"], 0)
        self.assertTrue((workspace / "marker.txt").exists())
        third = self.go(self.request(fresh=True))
        self.assertFalse((workspace / "marker.txt").exists())
        self.assertEqual(third["job_exit"], 0)

    def test_diff_stdout_is_bounded_and_no_git_remote_is_available(self):
        """The sandbox can return a small diff, but its result is not a GitHub promotion."""
        patch_text = "diff --git a/README.md b/README.md\n+added line\n"

        class DiffFake(Fake):
            def __call__(self, cmd, timeout, kill):
                args = [cmd[cmd.index("--entrypoint") + 1]] + cmd[cmd.index(IMAGE) + 1:]
                if args[:2] == ["git", "diff"] and "--shortstat" not in args:
                    self.calls.append(cmd)
                    return 0, patch_text.encode(), b"", False, False
                return super().__call__(cmd, timeout, kill)

        runner = DiffFake(sha=head(self.root))
        result = self.go(self.request(argv=["git", "diff", "--", "README.md"]), runner=runner)
        self.assertEqual(result["stdout"], patch_text)
        self.assertFalse(result["stdout_truncated"])
        self.assertFalse(result["stderr_truncated"])
        self.assertEqual(result["changed"], [" M README.md"])
        workspace = self.root / ".worktrees/dev-jobs" / self.sid
        remotes = subprocess.run(["git", "-C", str(workspace), "remote"], capture_output=True, text=True, check=True)
        self.assertEqual(remotes.stdout, "")
        self.assertLessEqual(len(result["stdout"]), job.RESULT_CHARS)

    def test_diff_output_limit_is_not_a_complete_patch_guarantee(self):
        """Never promote a patch that is only a tail of an oversized stdout."""
        self.assertEqual(job._text(b"x" * (job.RESULT_CHARS + 10)), "x" * job.RESULT_CHARS)

        class OversizedFake(Fake):
            def __call__(self, cmd, timeout, kill):
                args = [cmd[cmd.index("--entrypoint") + 1]] + cmd[cmd.index(IMAGE) + 1:]
                if args[:2] == ["git", "diff"] and "--shortstat" not in args:
                    self.calls.append(cmd)
                    return 0, b"x" * (job.RESULT_CHARS + 10), b"", False, False
                return super().__call__(cmd, timeout, kill)

        result = self.go(self.request(argv=["git", "diff", "--", "README.md"]),
                         runner=OversizedFake(sha=head(self.root)))
        self.assertTrue(result["stdout_truncated"])
        self.assertFalse(result["stderr_truncated"])
        self.assertEqual(len(result["stdout"]), job.RESULT_CHARS)

    def test_records_are_private(self):
        value = self.request()
        self.go(value)
        mode = (self.state / (value["id"] + ".json")).stat().st_mode & 0o777
        self.assertEqual(mode, 0o600)
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o700)


class ActualPatchOriginal(Base):
    def test_existing_worker_records_actual_git_apply_and_replay_keeps_original(self):
        # Real git and Python operations in the private disposable workspace.
        # Replace only the Docker transport in this isolated regression.
        def actual(cmd, timeout, kill):
            argv=[cmd[cmd.index("--entrypoint")+1]]+cmd[cmd.index(IMAGE)+1:]
            mount=cmd[cmd.index("--mount")+1]
            cwd=Path(mount.split("src=",1)[1].split(",dst=",1)[0])
            proc=subprocess.run(argv,cwd=cwd,capture_output=True,timeout=timeout)
            return proc.returncode,proc.stdout,proc.stderr,False,False
        workspace=job.workspace_path(job.workspace_base(self.root),self.sid)
        job.create_workspace(self.root,workspace,head(self.root))
        patch_data=b"diff --git a/README.md b/README.md\n--- a/README.md\n+++ b/README.md\n@@ -1 +1 @@\n-hello\n+actual work\n"
        (workspace/"change.patch").write_bytes(patch_data)
        self.state.mkdir(mode=0o700)
        _,meta,_=job.state_paths(self.state,"req_"+"b"*24,self.sid)
        job._write_private(meta,{"base_sha":head(self.root),"repository":"G-ACE-inc/server-core"})
        req=self.request(argv=["git","apply","change.patch"])
        result=self.go(req,runner=actual)
        self.assertEqual(result["job_exit"],0)
        self.assertNotIn("work_original",result)
        original,_,_=job.state_paths(self.state,req["id"],self.sid)
        record=json.loads(original.read_text())
        import hashlib
        proof=record["work_original"]
        self.assertEqual(proof["paths"],["README.md"])
        self.assertEqual(proof["before"],{"README.md":hashlib.sha256(b"hello\n").hexdigest()})
        self.assertEqual(proof["after"],{"README.md":hashlib.sha256(b"actual work\n").hexdigest()})
        self.assertEqual(proof["patch_sha256"],hashlib.sha256(patch_data).hexdigest())
        self.assertLess(proof["started_ns"],proof["ended_ns"])
        self.assertEqual(proof["scope"],"DEV_JOB_SANDBOX")
        self.assertEqual((workspace/"README.md").read_bytes(),b"actual work\n")
        saved=original.read_bytes()
        def no_dispatch(*args):
            raise AssertionError("original effect must never be replayed")
        again=self.go(req,runner=no_dispatch)
        self.assertTrue(again["replayed"])
        self.assertNotIn("work_original",again)
        self.assertEqual(original.read_bytes(),saved)
        self.assertEqual((self.root/"README.md").read_bytes(),b"hello\n")

    def test_missing_original_and_non_patch_never_create_measurement(self):
        for argv in (["git","status"],["git","apply","../outside.patch"],["git","apply","change.patch"]):
            result=self.go(self.request(argv=argv))
            original,_,_=job.state_paths(self.state,result["request_id"],self.sid)
            self.assertNotIn("work_original",json.loads(original.read_text()))


class IndependentCheckoutAdmission(Base):
    def candidate(self):
        return {
            "owner": "G-ACE-inc", "root": str(self.root / ".worktrees/cu445"),
            "branch": "feat/cu445-next-agent-loop", "expected_sha": "b" * 40,
            "project_item": "PVTI_fixture", "owner_current": "https://github.com/G-ACE-inc/server-core/issues/445",
            "change_unit": "CU445", "mutation_owner": "GPT_CHAT", "sessions": ["req_" + "b" * 24],
        }

    def policy(self, candidate):
        policy = job.load_policy(self.root)
        policy["registered_repositories"]["G-ACE-inc/server-core"]["isolated_checkouts"] = [candidate]
        return policy

    def test_exact_owner_pin_and_session_choose_independent_root_preserve_main(self):
        candidate = self.candidate()
        policy = self.policy(candidate)
        _, main = job.validate(self.request(), policy)
        self.assertEqual(main["root"], str(self.root))
        request = self.request(expected_sha=candidate["expected_sha"], session=candidate["sessions"][0])
        _, selected = job.validate(request, policy)
        self.assertEqual(selected["root"], candidate["root"])
        self.assertEqual(selected["allowed_branches"], [candidate["branch"]])
        self.assertEqual(selected["project_item"], candidate["project_item"])
        self.assertRegex(selected["candidate_binding_sha256"], r"^[a-f0-9]{64}$")
        self.assertEqual(head(self.root), self.request()["expected_sha"])

    def test_candidate_session_and_sha_mismatch_deny_without_main_fallback(self):
        c = self.candidate()
        for request in (self.request(expected_sha=c["expected_sha"]),
                        self.request(session=c["sessions"][0])):
            with self.assertRaisesRegex(job.JobError, "ISOLATED_CHECKOUT_SESSION_OR_SHA_DENIED"):
                job.validate(request, self.policy(c))

    def test_invalid_owner_or_root_or_project_mapping_deny(self):
        for field, bad in (("owner", "other"), ("root", str(self.root)),
                           ("root", "/home/admin1/projects/../outside"),
                           ("project_item", "missing"), ("change_unit", "CU40"),
                           ("mutation_owner", "OTHER"), ("branch", "main")):
            c = self.candidate()
            c[field] = bad
            with self.assertRaisesRegex(job.JobError, "ISOLATED_CHECKOUT_REGISTRY_INVALID"):
                job.validate(self.request(), self.policy(c))

    def test_uncommitted_candidate_grant_is_ignored(self):
        path = self.root / job.CONTRACT_REL
        contract = json.loads(path.read_text())
        c = self.candidate()
        contract["dev_job"]["registered_repositories"]["G-ACE-inc/server-core"]["isolated_checkouts"] = [c]
        path.write_text(json.dumps(contract))
        self.denied("STALE_SHA", self.request(expected_sha=c["expected_sha"], session=c["sessions"][0]))

    def test_actual_separate_git_checkout_pin_and_origin(self):
        old = head(self.root)
        other = self.root / ".worktrees/cu445"
        other.parent.mkdir()
        subprocess.run(["git", "clone", "-q", "--no-hardlinks", str(self.root), str(other)], check=True, capture_output=True)
        branch = self.candidate()["branch"]
        run_git(other, "checkout", "-q", "-b", branch)
        (other / "candidate.txt").write_text("candidate\n")
        run_git(other, "add", "-A")
        run_git(other, "commit", "-q", "-m", "candidate")
        run_git(other, "remote", "set-url", "origin", "https://github.com/G-ACE-inc/server-core.git")
        entry = {**self.candidate(), "branch": branch, "allowed_branches": [branch],
                 "candidate_binding_sha256": "a" * 64, "candidate_primary_root": str(self.root)}
        self.assertEqual(job.check_registered_root(entry, self.root), other)
        job.check_head(other, entry, head(other))
        job.verify_candidate_origin(other, "G-ACE-inc/server-core", entry)
        self.assertEqual(head(self.root), old)
        self.assertFalse((self.root / "candidate.txt").exists())
        run_git(other, "remote", "set-url", "origin", "https://github.com/other/server-core.git")
        with self.assertRaisesRegex(job.JobError, "ISOLATED_CHECKOUT_ORIGIN_DENIED"):
            job.verify_candidate_origin(other, "G-ACE-inc/server-core", entry)


    def test_trusted_owner_launch_with_committed_candidate_and_revocation(self):
        # Real separate git roots and committed test-only registry. The
        # preloaded entry is an isolated test implementation, not a real grant.
        from types import SimpleNamespace
        repo = "G-ACE-inc/server-core"
        candidate = self.candidate()
        other = Path(candidate["root"])
        other.parent.mkdir()
        subprocess.run(["git", "clone", "-q", "--no-hardlinks", str(self.root), str(other)], check=True, capture_output=True)
        run_git(other, "checkout", "-q", "-b", candidate["branch"])
        run_git(other, "remote", "set-url", "origin", "https://github.com/"+repo+".git")
        (other / "scripts").mkdir(exist_ok=True)
        source = other / "scripts/cu40_next_installed.py"
        source.write_text("def run_registered_owner_operation(argv, **kw):\n    return argv, kw\n")
        run_git(other, "add", "scripts")
        run_git(other, "commit", "-qm", "candidate")
        candidate["expected_sha"] = head(other)
        contract = json.loads((self.root / job.CONTRACT_REL).read_text())
        contract["dev_job"]["registered_repositories"][repo]["isolated_checkouts"] = [candidate]
        (self.root / job.CONTRACT_REL).write_text(json.dumps(contract))
        (self.root / "scripts").mkdir(exist_ok=True)
        for filename in ("servercore_dev_job_socket.py", "github_project_control.py", "work_routine_design_entry_gate.py"):
            shutil.copyfile(ROOT / "scripts" / filename, self.root / "scripts" / filename)
        shutil.copyfile(ROOT / "operations/github-project-control.json", self.root / "operations/github-project-control.json")
        shutil.copyfile(ROOT / "operations/github-project-rule-plane.json", self.root / "operations/github-project-rule-plane.json")
        # Exclude the independent clone from the primary committed tree.
        run_git(self.root, "add", "operations", "scripts")
        run_git(self.root, "commit", "-qm", "isolated owner contract")
        def loaded(name, path):
            spec = importlib.util.spec_from_file_location(name, path)
            mod = importlib.util.module_from_spec(spec)
            sys.modules[name] = mod
            self.addCleanup(sys.modules.pop, name, None)
            # A clean checkout is part of the actual admission boundary.
            with patch.object(sys, "dont_write_bytecode", True):
                spec.loader.exec_module(mod)
            return mod
        owner = loaded("cu445_fixture_owner", self.root / "scripts/servercore_dev_job_socket.py")
        owner.ROOT = self.root
        control = loaded("cu445_fixture_control", self.root / "scripts/github_project_control.py")
        entry = loaded("cu445_fixture_candidate", source)
        current = {"issue_url":candidate["owner_current"],"item_id":candidate["project_item"],
                   "fields":{"Mutation Owner":"GPT_CHAT","Change Unit":"CU445"}}
        admitted = [True]
        readers = ("store_authority_reader", "route_authorizer", "projection_authorizer",
                   "admission_original_reader", "checkpoint_original_reader", "work_receipt_reader",
                   "owner_host_source_reader", "transfer_authorizer")
        caps = {k:lambda *a:None for k in readers}
        caps.update(owner_current=current["issue_url"],mutation_owner="GPT_CHAT",change_unit="CU445",
                    source_root=self.root,manifest={},acceptance_verifiers={"test":lambda *a:False})
        payload = {"entry":entry.run_registered_owner_operation,"argv":["status"],
                   "owner_admission":lambda c,r:admitted[0],"capabilities":caps,
                   "owner_control":None,"current_reader":lambda url:current}
        opts = dict(session=candidate["sessions"][0], expected_sha=candidate["expected_sha"],
                    owner_runtime=payload, owner_job=owner, project_control=control, root=self.root)
        with patch.object(control,"verify_project_identity"), patch.object(control,"find_item_id",return_value=current["item_id"]), patch.object(control,"read_field_value",side_effect=lambda item,field,contract:current["fields"][field]):
            caps["project_changed_condition_reader"] = lambda *a: False
            argv, passed = owner.run_owner_operation(**opts)
            placement = passed["project_placement_reader"](current["issue_url"], current["item_id"], "GPT_CHAT", "CU445")
            self.assertEqual(placement["placement_realpath"], str(other))
            self.assertEqual(placement["head"], candidate["expected_sha"])
            self.assertEqual(placement["project_item_id"], current["item_id"])
            self.assertFalse(passed["project_changed_condition_reader"]())
            with self.assertRaisesRegex(owner.JobError, "PROJECT_PLACEMENT_SCOPE_MISMATCH"):
                passed["project_placement_reader"](current["issue_url"], "wrong", "GPT_CHAT", "CU445")
            # Proposal generation validates a private copy, never changes
            # the committed registry or replaces a previously admitted entry.
            with self.assertRaisesRegex(owner.JobError, "REGISTRATION_ALREADY_EXISTS"):
                owner.propose_cu445_checkout(expected_sha=candidate["expected_sha"],
                    sessions=candidate["sessions"], project_control=control, root=self.root)
            base_policy = owner.load_policy(self.root)
            base_policy["registered_repositories"][repo].pop("isolated_checkouts")
            original = (self.root / job.CONTRACT_REL).read_bytes()
            with patch.object(owner,"load_policy",return_value=base_policy):
                proposal = owner.propose_cu445_checkout(expected_sha=candidate["expected_sha"],
                    sessions=candidate["sessions"], project_control=control, root=self.root)
            self.assertEqual(proposal["registry_entry"], candidate)
            self.assertTrue(proposal["proposal_only"])
            self.assertFalse(proposal["registry_written"])
            self.assertFalse(proposal["dispatch_authorized"])
            self.assertEqual((self.root / job.CONTRACT_REL).read_bytes(), original)
            self.assertNotIn("isolated_checkouts", base_policy["registered_repositories"][repo])
            review_branch = "feat/cu445-native-exchange-rev989-review"
            run_git(other, "checkout", "-qb", review_branch)
            with patch.object(owner,"load_policy",return_value=base_policy):
                reviewed = owner.propose_cu445_checkout(expected_sha=candidate["expected_sha"],
                    sessions=candidate["sessions"], project_control=control, root=self.root)
                self.assertEqual(reviewed["registry_entry"], {**candidate, "branch":review_branch})
                self.assertFalse(reviewed["dispatch_authorized"])
                self.assertFalse(reviewed["registry_written"])
                marker = other / "uncommitted-candidate"
                marker.write_text("preserve")
                with self.assertRaisesRegex(owner.JobError,"OWNER_REGISTRATION_CANDIDATE_DIRTY"):
                    owner.propose_cu445_checkout(expected_sha=candidate["expected_sha"],
                        sessions=candidate["sessions"], project_control=control, root=self.root)
                self.assertEqual(marker.read_text(),"preserve")
                marker.unlink()
                run_git(other, "checkout", "-qb", "feat/unreviewed")
                with self.assertRaisesRegex(owner.JobError,"OWNER_REGISTRATION_REVIEW_BRANCH_REQUIRED"):
                    owner.propose_cu445_checkout(expected_sha=candidate["expected_sha"],
                        sessions=candidate["sessions"], project_control=control, root=self.root)
            run_git(other, "checkout", "-q", candidate["branch"])
            self.assertEqual((self.root / job.CONTRACT_REL).read_bytes(), original)
            self.assertEqual(argv,["status"])
            self.assertIs(passed["store_authority_reader"],caps["store_authority_reader"])
            self.assertIs(passed["admission_original_reader"],caps["admission_original_reader"])
            self.assertTrue(passed["owner_admission"](current,candidate["expected_sha"]))
            admitted[0]=False
            self.assertFalse(passed["owner_admission"](current,candidate["expected_sha"]))
            with self.assertRaisesRegex(owner.JobError,"OWNER_RUNTIME_ADMISSION_DENIED"):
                owner.run_owner_operation(**opts)
            admitted[0]=True
            with self.assertRaisesRegex(owner.JobError,"ISOLATED_CHECKOUT_SESSION_OR_SHA_DENIED"):
                owner.run_owner_operation(**{**opts,"session":"req_"+"c"*24})
            caps.pop("work_receipt_reader")
            with self.assertRaisesRegex(control.ControlError,"OWNER_RUNTIME_CAPABILITIES_REQUIRED"):
                owner.run_owner_operation(**opts)
            caps["work_receipt_reader"]=lambda *a:None
            # Actual committed provider entry is mandatory; a historical
            # receipt may omit it but a current owner launch may not.
            mp = self.root / "operations/github-project-rule-plane.json"
            original = mp.read_text(encoding="utf-8")
            for change, error in (("missing", "OWNER_RUNTIME_DEVELOPMENT_ENTRY_REQUIRED"),
                                  ("fallback", "OWNER_RUNTIME_DEVELOPMENT_ENTRY_INVALID"),
                                  ("progress", "OWNER_RUNTIME_DEVELOPMENT_ENTRY_INVALID")):
                doc = json.loads(original)
                profile = doc["rule_planes"]["gpt_chat"]
                if change == "missing":
                    profile.pop("development_entry")
                elif change == "fallback":
                    profile["development_entry"]["controller"]["primary_unavailable"] = "SWITCH_WHOLE_ENGINE"
                else:
                    profile["development_entry"]["progress"]["completion"] = "FINAL_ONLY"
                mp.write_text(json.dumps(doc), encoding="utf-8")
                run_git(self.root, "add", str(mp))
                run_git(self.root, "commit", "-qm", "negative development entry fixture")
                with self.assertRaisesRegex(owner.JobError,error):
                    owner.run_owner_operation(**opts)
            mp.write_text(original, encoding="utf-8")
            run_git(self.root, "add", str(mp))
            run_git(self.root, "commit", "-qm", "restore development entry fixture")
            source.write_text("# dirty\n")
            with self.assertRaisesRegex(owner.JobError,"OWNER_RUNTIME_SOURCE_UNVERIFIED"):
                owner.run_owner_operation(**opts)
        self.assertFalse(self.fake.calls)

    def run_actual_runtime_integration(self):
        """Explicit CI entry: actual candidate pin, real local store and two refills.
        All owner and Project authority is local test-only; never a formal grant.
        """
        candidate = self.candidate()
        other = Path(candidate["root"])
        other.parent.mkdir()
        pin = os.environ["GACE_CU445_CANDIDATE_SHA"]
        legacy = Path(os.environ["GACE_CU445_LEGACY_ROOT"]).resolve()
        run_git(self.root, "remote", "add", "origin", "https://github.com/G-ACE-inc/server-core.git")
        subprocess.run(["git", "init", "-q", str(other)], check=True)
        run_git(other, "fetch", "--depth=1", str(ROOT), pin)
        run_git(other, "checkout", "-q", "-B", candidate["branch"], pin)
        run_git(other, "remote", "add", "origin", "https://github.com/G-ACE-inc/server-core.git")
        self.assertEqual(head(other), pin)
        candidate["expected_sha"] = pin
        contract = json.loads((self.root / job.CONTRACT_REL).read_text())
        contract["dev_job"]["registered_repositories"]["G-ACE-inc/server-core"]["isolated_checkouts"] = [candidate]
        (self.root / job.CONTRACT_REL).write_text(json.dumps(contract))
        (self.root / "scripts").mkdir(exist_ok=True)
        for name in ("servercore_dev_job_socket.py", "servercore_dev_job_host_bootstrap.py", "github_project_control.py", "work_routine_design_entry_gate.py",
                     "servercore_service_deploy_socket.py", "servercore_registered_service_deploy.py",
                     "servercore_service_deploy_admission.py", "servercore_registered_docker_ops.py",
                     "servercore_terminal_parallel_scope.py", "gace_project_current_recovery.py"):
            shutil.copyfile(ROOT / "scripts" / name, self.root / "scripts" / name)
        for name in ("github-project-control.json", "github-project-rule-plane.json"):
            shutil.copyfile(ROOT / "operations" / name, self.root / "operations" / name)
        run_git(self.root, "add", "operations", "scripts")
        run_git(self.root, "commit", "-qm", "isolated provider integration")
        runner = self.tmp / "owner-integration.py"
        runner.write_text(r'''
import contextlib, copy, hashlib, importlib.util, io, json, pathlib, subprocess, sys, time
root, candidate, legacy, state = map(pathlib.Path, sys.argv[1:5])
pin, session, item, owner_head = sys.argv[5:]
sys.path[:0] = [str(candidate / "scripts"), str(candidate)]
def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, root / "scripts" / filename)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod
job = load("servercore_dev_job_socket", "servercore_dev_job_socket.py")
boot = load("owner_boot_fixture", "servercore_dev_job_host_bootstrap.py")
pc = load("github_project_control", "github_project_control.py")
job.ROOT = boot.ROOT = root
# Fresh process: no candidate module or stale bytecode has been imported.
assert not any(name in sys.modules for name in boot.OWNER_CANDIDATE_MODULES)
policy=job.load_policy(root)
entry=job.select_registered_checkout("G-ACE-inc/server-core",
    policy["registered_repositories"]["G-ACE-inc/server-core"],
    {"session":session,"expected_sha":pin},policy)
installed=boot._load_fixed_owner_candidate(candidate,entry,pin,job)
from cu40_next_adapters import isolated_verifiers, OWNER_PRODUCT_PAIRS
from cu40_next_protected_store import ProtectedStore, local_host_identity
from cu40_next_runtime import Observation, digest
installed.CONTABO_OWNER_ROOT = root
boot.RUN_DIR = state.parent
boot.UNIT = state.parent / "not-installed.service"
owner = "https://github.com/G-ACE-inc/server-core/issues/445"
fields = {"Mutation Owner":"GPT_CHAT", "Change Unit":"CU445"}
body = ["## Isolated integration only\n"]
def current():
    return {"issue_url":owner, "item_id":item, "fields":fields, "state":"OPEN",
            "recovery":"READY_FOR_OWNER_CURRENT_RECHECK","missing_fields":[],
            "current_body":body[0], "current_body_sha256":hashlib.sha256(body[0].encode()).hexdigest()}
installed.recover_current = lambda *a: {"current":current()}
provider_current = load("gace_project_current_recovery", "gace_project_current_recovery.py")
provider_current.recover = lambda *a, **kw: {"issue_items":[current()]}
pc.verify_project_identity = lambda *a: None
pc.find_item_id = lambda *a: item
pc.read_field_value = lambda i, f, c: fields[f]
def write(owner_arg, item_arg, expected, updated):
    assert owner_arg == owner and item_arg == item and expected == current()["current_body_sha256"]
    body[0] = updated
state.mkdir(mode=0o700)
st = state.stat()
binding = dict(owner_current=owner, project_item_id=item, mutation_owner="GPT_CHAT",
               change_unit="CU445", root=str(state), root_device=st.st_dev, root_inode=st.st_ino,
               host_identity=local_host_identity(), namespace=digest(["isolated-owner-fixture",pin]),
               writer_epoch=1, authority_evidence=owner)
manifest = json.loads((candidate / "operations/cu40-next-adopted-source-manifest.json").read_text())
allow = [True]
def deny(*args): return False
def absent(*args): return None
kind,producer,confirmation,effect,resource,req = next(p for p in OWNER_PRODUCT_PAIRS if p[0]=="consumer")
receipts = {}
# Only this integration's new first child uses the actual DevJob worker,
# private ledger and exact commit bytes. Local Git backs fixture readbacks;
# no CI/GitHub/Project authority is asserted beyond the isolated test.
import base64
job.STATE_DIR=state.parent/"actual-dev-job-ledger"
job.STATE_DIR.mkdir(mode=0o700)
work_request="req_"+"d"*24
ci_inventory=[{"workflow_path":".github/workflows/server-core-guard.yml","event":"push","required_jobs":["guard"]}]
patch_result={}
def run_local(*argv,cwd,timeout=20):
    p=subprocess.run(argv,cwd=cwd,capture_output=True,timeout=timeout,check=True)
    return p.stdout
def fixture_sandbox(cmd,timeout,kill):
    mount=cmd[cmd.index("--mount")+1];path=mount.split("src=",1)[1].split(",dst=",1)[0]
    argv=[cmd[cmd.index("--entrypoint")+1]]+cmd[cmd.index(policy["image"])+1:]
    p=subprocess.run(argv,cwd=path,capture_output=True,timeout=timeout)
    return p.returncode,p.stdout,p.stderr,False,False
def execute_patch(packet):
    assert packet["request_id"]==work_request and packet["required_ci"]==ci_inventory
    rel=packet["work_paths"][0];assert rel=="output-1.txt"
    raw=("diff --git a/"+rel+" b/"+rel+"\nnew file mode 100644\n--- /dev/null\n+++ b/"+rel+"\n@@ -0,0 +1 @@\n+Actual DevJob consumer output\n")
    common=dict(schema=job.SCHEMA,repository="G-ACE-inc/server-core",expected_sha=pin,session=session,timeout_s=5,fresh=False)
    prep=job.handle_request({**common,"id":"req_"+"e"*24,"argv":["python3","-c","from pathlib import Path; Path('actual.patch').write_text("+repr(raw)+")"]},
        root=root,state_dir=job.STATE_DIR,binary="/usr/bin/docker",runner=fixture_sandbox)
    assert prep["job_exit"]==0,prep
    result=job.handle_request({**common,"id":work_request,"argv":["git","apply","actual.patch"]},
        root=root,state_dir=job.STATE_DIR,binary="/usr/bin/docker",runner=fixture_sandbox)
    assert result["job_exit"]==0 and not result["replayed"],result
    workspace=job.workspace_path(job.workspace_base(candidate),session)
    run_local("git","add",rel,cwd=workspace)
    run_local("git","-c","user.name=fixture","-c","user.email=fixture@example.invalid","commit","-qm","actual isolated patch",cwd=workspace)
    revision=run_local("git","rev-parse","HEAD",cwd=workspace).decode().strip()
    blob=run_local("git","rev-parse",revision+":"+rel,cwd=workspace).decode().strip()
    run_local("python3","-c","from pathlib import Path; assert Path('output-1.txt').read_bytes()==b'Actual DevJob consumer output\\n'",cwd=workspace)
    patch_result.update(workspace=workspace,revision=revision,path=rel,blob=blob,checked=True)
    return {"source_revision":revision,"source_files":{rel:blob},"required_ci":[{**ci_inventory[0],"run_id":100,"run_attempt":1}]}
def read_patch_original(path,**kwargs):
    assert patch_result.get("checked"),path
    workspace=patch_result["workspace"];rev=patch_result["revision"];rel=patch_result["path"];blob=patch_result["blob"]
    if "/commits/" in path:
        requested=path.split("/commits/",1)[1].split("?",1)[0];assert requested==rev
        parent=run_local("git","rev-parse",rev+"^",cwd=workspace).decode().strip()
        changes=run_local("git","diff-tree","--no-commit-id","--name-status","-r",rev,cwd=workspace).decode().strip().split("\t")
        assert changes==["A",rel],changes
        return {"sha":rev,"parents":[{"sha":parent}],"files":[{"filename":rel,"status":"added","sha":blob}]}
    if "/contents/" in path:
        assert path.endswith(rel+"?ref="+rev),path
        return {"type":"file","path":rel,"sha":run_local("git","rev-parse",rev+":"+rel,cwd=workspace).decode().strip()}
    if "/git/blobs/" in path:
        assert path.endswith(blob),path
        raw=run_local("git","cat-file","blob",blob,cwd=workspace)
        return {"sha":blob,"encoding":"base64","content":base64.b64encode(raw).decode()}
    if path.endswith("/actions/runs/100"):
        return {"id":100,"head_sha":rev,"event":"push","run_attempt":1,"path":ci_inventory[0]["workflow_path"],"status":"completed","conclusion":"success"}
    if "/actions/runs/100/attempts/1/jobs?" in path:
        return {"total_count":1,"jobs":[{"id":101,"name":"guard","head_sha":rev,"run_id":100,"run_attempt":1,"status":"completed","conclusion":"success"}]}
    raise AssertionError(path)
outputs = state.parent / "actual-native-outputs"
outputs.mkdir()
def verify_work(action, intent, candidate_result):
    rel=action["work_paths"][0]
    path=outputs/rel
    if path.parent!=outputs or not path.is_file():return Observation("UNKNOWN",detail="TEST_ONLY_OUTPUT_MISSING")
    actual=hashlib.sha256(path.read_bytes()).hexdigest()
    if candidate_result!={"sha256":actual}:return Observation("UNKNOWN",detail="TEST_ONLY_OUTPUT_MISMATCH")
    return Observation("OBSERVED",owner,pin,"Test-only actual independent output readback")
verifiers=isolated_verifiers(legacy,manifest["blobs"],manifest["source_revision"])
verifiers["native_effect_readback"]=verify_work
caps = dict(owner_current=owner, mutation_owner="GPT_CHAT", change_unit="CU445",
            manifest=manifest, source_root=legacy, store_authority_reader=lambda _:copy.deepcopy(binding),
            route_authorizer=lambda stage,*a:allow[0] and stage=="owner-readback", projection_authorizer=lambda *a:True, projection_writer=write,
            admission_original_reader=absent, checkpoint_original_reader=absent, work_receipt_reader=lambda a,i,o:receipts.get(i["id"]),
            owner_host_source_reader=absent, transfer_authorizer=deny,
            acceptance_verifiers={k:lambda *a:Observation("UNKNOWN") for k in ["r",*req.split()]},
            verifiers=verifiers)
from types import SimpleNamespace
def maintenance(**operations):
    # CI supplies only isolated fixture authorities, but uses the same existing
    # maintenance main, committed registry/manifest, and native Runtime.
    context=SimpleNamespace(**{k:v for k,v in caps.items() if k not in
        ("owner_current","mutation_owner","change_unit","manifest")},
        session=session,expected_sha=pin,
        owner_admission=lambda c,r:allow[0] and r==pin,**operations)
    returned=[]
    code=boot.main(["--expected-head",owner_head,"--owner-run"],owner_context=context,result_sink=returned.append)
    assert code==0 and len(returned)==1,(code,returned)
    return returned[0]
def invoke(argv=(), control=None):
    delivery=maintenance(owner_control=control or {"operation":"native-cli","args":list(argv)})
    assert delivery["exit_code"]==0, delivery
    return delivery["result"]
scope = {"current":owner,"intent":"isolated integration fixture, no formal acceptance"}
actions = {}
paths = list(manifest["blobs"])[:4]
for n,path in enumerate(paths[:3]):
    actions[str(n)] = dict(requirements=["r"], depends_on=[str(n-1)] if n else [],
        resources=["fixture-"+str(n)], owner_current=owner,intent=scope["intent"],effect="observe",
        runtime_route=None,source_path=path,source_revision=manifest["source_revision"],verification_route="isolated_blob")
actions[producer]=dict(requirements=req.split(),depends_on=["2"],resources=[resource],
    owner_current=owner,intent=scope["intent"],effect=effect,runtime_route=None,
    source_revision=pin,verification_route="owner_execution_readback")
actions[confirmation]={**actions[producer],"effect":"observe","depends_on":[producer]}
goal = dict(scope=scope, objective="isolated owner integration", requirements={k:{"status":"MISSING","description":"fixture only"} for k in ["r",*req.split()]}, actions=actions)
turn = dict(scope=scope, phase="START", profile="GPT_CHAT", manifest_verified=True, rule_plane_read=True,
    current_verified=True,purpose_verified=True,cu_verified=True,purpose_cu_aligned=True,source_evidence=owner,
    mutation_scope="routine_fix",design_status="DESIGN_NOT_APPLICABLE",remaining_actions=list(actions),independent_actions=[],completed_actions=[])
input_path = state.parent / "owner-input.json"
input_path.write_text(json.dumps(dict(goal=goal,turn=turn)))
s = invoke(["--input",str(input_path),"start"])
identity = s["goal_identity"]
# Use the existing actual owner launcher for reconnect and consumer return,
# not a direct InstalledRuntime test-only method call.
ids = []
events = []
reviews = []
def consume(work):
    assert events, "progress must precede next actual work"
    if len(work)==1 and work[0].get("operation")=="replan":
        review=work[0]
        assert review["goal_identity"]==identity
        assert review["expected_revision"]==events[-1]["snapshot_revision"]
        if len(ids)==4: return None
        assert len(ids)==3 and not reviews
        reviews.append(review["expected_revision"])
        return dict(add_actions={"3":dict(requirements=["r"],depends_on=["2"],
            resources=["fixture-3"],owner_current=owner,intent=scope["intent"],effect="observe",
            runtime_route=None,source_path=paths[3],source_revision=manifest["source_revision"],
            verification_route="isolated_blob")},retire_actions=[],
            reason="Actual continuation review of remaining isolated fixture evidence",evidence=owner)
    candidates = {}
    for packet in work:
        if packet.get("owner_delivery_parent",{}).get("action")==producer:
            ident=packet["candidate_identity"]
            if packet.get("request_id")==work_request:
                candidates[packet["action"]]={**ident,"result":execute_patch(packet)}
                continue
            rel=packet["work_paths"][0]
            path=outputs/rel
            assert path.parent==outputs and not path.exists() and ident["operation_id"] not in receipts
            started=time.monotonic_ns()
            path.write_text("Actual isolated producer work "+packet["action"],encoding="utf-8")
            ended=time.monotonic_ns()
            value=hashlib.sha256(path.read_bytes()).hexdigest()
            record=dict(operation_id=ident["operation_id"],action_digest=ident["action_digest"],
                kind="IMPLEMENTATION_TOOL",clock_id="test-only-local",started_ns=started,ended_ns=ended,
                resources=packet["resources"],before={},after={rel:value},scope="ADMITTED_TOOL",exit_code=0)
            record["receipt_id"]=digest(record);receipts[ident["operation_id"]]=record
            candidates[packet["action"]]={**ident,"result":{"sha256":value}}
            continue
        n = int(packet["action"])
        path = paths[n]
        assert packet["stage"] == "EXECUTE_MAPPED_WORK"
        assert packet["source_path"] == path
        assert packet["operation_id"] not in ids
        ids.append(packet["operation_id"])
        actual = (legacy/path).read_bytes()
        assert hashlib.sha1(("blob "+str(len(actual))+"\0").encode()+actual).hexdigest()==manifest["blobs"][path]
        candidates[str(n)] = {**packet["candidate_identity"], "result":{"actual_path":path}}
    return candidates
def progress(native):
    assert native["goal_identity"] == identity
    events.append(copy.deepcopy(native))
    for line in native["evaluated_current_lines"]: print(line)
    print(native["evaluated_summary_line"])
# Hold the first saved candidate across automatic advance, then lose
# the actual reconcile response after persistence and projection.
from cu40_next_runtime import Runtime
from unittest.mock import patch
original_pending = Runtime._pending_task
original_exchange = boot.exchange_registered_owner_work
reconciled_ids = []
def held_pending(self, name, intent, action, deadline, **kwargs):
    if name == "0" and intent["state"] == "AWAIT_ACCEPTANCE":
        return False
    return original_pending(self, name, intent, action, deadline, **kwargs)
def lost_reconcile_response(*args, **kwargs):
    returned = original_exchange(*args, **kwargs)
    command = kwargs.get("work_command") or {}
    if command.get("stage") == "RECONCILE_EXISTING_CANDIDATE" and command["action"] == "0":
        assert returned["exit_code"] == 0, returned
        assert not reconciled_ids
        reconciled_ids.append(command["candidate_identity"]["operation_id"])
        raise TimeoutError("test-only lost response after durable reconcile")
    return returned
with patch.object(Runtime,"_pending_task",held_pending), patch.object(boot,"exchange_registered_owner_work",lost_reconcile_response):
    delivery = maintenance(goal_identity=identity, consume_work=consume, progress_sink=progress, max_exchanges=4)
assert delivery["exit_code"] == 0, delivery
s = delivery["result"]
assert len(ids) == 2 and len(events) == 4, (ids,events)
assert reconciled_ids == ids[:1]
assert any(p["candidate_identity"]["operation_id"]==ids[0] for p in events[1]["reconcile_candidates"]), events[1]
assert not any(p["candidate_identity"]["operation_id"]==ids[0] for p in events[2]["reconcile_candidates"]), events[2]
assert any(p["action"]=="1" for p in events[2]["work"]), events[2]
print("ACTUAL_OWNER_RECONCILE_LOST_RESPONSE_AND_REFILL_TEST_ONLY",pin,ids[0])
assert s["goal_identity"] == identity
snap=ProtectedStore(owner,caps["store_authority_reader"]).load()
for n in range(2):
    assert snap["observations"][str(n)]["kind"]=="OBSERVED", snap["observations"]
    assert snap["intents"][str(n)]["id"]==ids[n]
assert any(p["action"]=="2" for p in s["next_packet"]), s
assert events[-1]["evaluated_current_lines"] and events[-1]["evaluated_progress_updates"]
assert not s["verified_complete"]
# Continue through the actual registered exchange, not a synthetic CLI result.
# The existing caller handles replan then independently reads the fourth blob.
delivery = maintenance(goal_identity=identity, consume_work=consume, progress_sink=progress,
    cursor=s["native_work"]["progress_cursor"], max_exchanges=8)
assert delivery["exit_code"]==0, delivery
s=delivery["result"]
before=ProtectedStore(owner,caps["store_authority_reader"]).load()
assert len(ids)==4 and len(reviews)==1 and len(set(ids))==4, (ids,reviews)
assert s["goal_identity"]==identity and before["goal_identity"]==identity
assert all(before["observations"][str(n)]["kind"]=="OBSERVED" for n in range(4)), before["observations"]
assert all(before["intents"][str(n)]["id"]==ids[n] for n in range(4))
assert s["snapshot_revision"]>reviews[0] and not s["verified_complete"]
print("ACTUAL_OWNER_RUNTIME_REPLAN_REFILL_TEST_ONLY",pin,s["snapshot_revision"])
# Continue the same integrated Goal through the existing owner producer.
# All work receipts below originate from actual isolated file operations.
assert s["native_work"]["continuation_review"]["gpt_review_packet"]["inputs"]["mechanical_blocked"][producer]=="OWNER_ORIGINAL_MAPPING_UNBOUND"
work=[dict(description="Actual local producer output "+str(j),resources=["fixture-output:"+str(j)],
    work_paths=["output-"+str(j)+".txt"],expected_tests=["independent-output-readback"],
    after=[j-1] if j>1 else []) for j in range(1,4)]
producer_context=dict(session=session,expected_sha=pin,candidate_module=installed,
    owner_admission=lambda c,r:allow[0] and r==pin,capabilities=caps,goal_identity=identity,
    consume_work=consume,progress_sink=progress)
work[0].update(request_id=work_request,required_ci=ci_inventory)
from scripts import chat_cu_continuation as fixture_api
fixture_api.api_read=read_patch_original
control=dict(operation="bind-owner-native-work",expected_revision=s["snapshot_revision"],
    action_name=producer,work=work,authority_evidence=owner)
delivered=maintenance(goal_identity=identity,owner_control=control,mapping_authorizer=lambda _:True)
assert delivered["native_delivery"] is None
native=delivered["owner_result"]["status"]["native_work"]
assert native["goal_identity"]==identity and native["work"]
# The interactive producer result is consumed by a subsequent normal native
# entry, not by replaying the producer or assuming an external Tool hook.
s=maintenance(goal_identity=identity,cursor=native["progress_cursor"],
    consume_work=consume,progress_sink=progress,max_exchanges=8)["result"]
assert s["goal_identity"]==identity and len(receipts)==2
before=ProtectedStore(owner,caps["store_authority_reader"]).load()
for j in range(1,4):
    name=producer+"-actual-work-"+str(j)
    o=before["observations"][name]
    assert o["kind"]=="OBSERVED",o
    if j==1:
        raw=json.loads(job.state_paths(job.STATE_DIR,work_request,session)[0].read_text())
        assert o["work_execution"]["receipt_id"]==digest(raw),o
        assert o["work_execution"]["after"]==raw["work_original"]["after"],o
        assert o["work_execution"]["operation_id"]==before["intents"][name]["id"],o
        assert o["revision"]==patch_result["revision"],o
        print("ACTUAL_DEV_JOB_PATCH_ORIGINAL_AND_NEXT_CONSUMER_TEST_ONLY",pin,o["id"])
    else:
        assert o["work_execution"]==receipts[o["id"]],o
assert producer not in before["intents"] and confirmation not in before["intents"]
assert s["native_work"]["continuation_review"]["gpt_review_packet"]["inputs"]["mechanical_blocked"][producer]=="OWNER_ORIGINAL_MAPPING_UNBOUND"
# The real external GPT/Freecode delivery original is not supplied by CI.
# Reserve and reconcile through the same trusted existing owner entry; retain
# UNKNOWN rather than inventing a caller session or accepting a fixture grant.
control=dict(operation="reserve-owner-delivery",expected_revision=before["revision"],action_name=producer,
    delivery_kind=kind)
authorize_delivery=lambda *a:True
reserved=maintenance(owner_control=control,delivery_original_reader=absent,delivery_original_authorizer=authorize_delivery)
assert reserved["dispatch_authorized"] is False
oid=reserved["operation_id"]
control.update(operation="reconcile-owner-delivery",expected_revision=reserved["status"]["snapshot_revision"])
observed=maintenance(goal_identity=identity,consume_work=consume,progress_sink=progress,owner_control=control,
    delivery_original_reader=absent,delivery_original_authorizer=authorize_delivery)
before=ProtectedStore(owner,caps["store_authority_reader"]).load()
assert before["goal_identity"]==identity and before["turn"]["pending_actions"][producer]==oid
assert before["observations"][producer]["kind"]=="UNKNOWN"
assert confirmation not in before["intents"] and not observed["owner_result"]["status"]["verified_complete"]
print("ACTUAL_OWNER_PRODUCER_CHILDREN_AND_ORIGINAL_BOUNDARY_TEST_ONLY",pin,before["revision"])
allow[0]=False
try:
    boot.launch_registered_owner(owner_head,session=session,expected_sha=pin,candidate_module=installed,
        argv=["status"],owner_admission=producer_context["owner_admission"],capabilities=caps)
except job.JobError as exc: assert str(exc)=="OWNER_RUNTIME_ADMISSION_DENIED"
else: raise AssertionError("revoked admission accepted")
returned=[]
context=SimpleNamespace(**{k:v for k,v in caps.items() if k not in
    ("owner_current","mutation_owner","change_unit","manifest")},
    session=session,expected_sha=pin,candidate_module=installed,owner_admission=lambda *a:False,
    goal_identity=identity)
assert boot.main(["--expected-head",owner_head,"--owner-run"],owner_context=context,result_sink=returned.append)==1
assert not returned
assert ProtectedStore(owner,caps["store_authority_reader"]).load()==before
print("ACTUAL_OWNER_RUNTIME_TWO_REFILLS_TEST_ONLY",pin,s["snapshot_revision"])
''', encoding="utf-8")
        result = subprocess.run([sys.executable, "-B", str(runner), str(self.root), str(other), str(legacy),
                                 str(self.tmp / "protected"), pin, candidate["sessions"][0], candidate["project_item"],
                                 head(self.root)], capture_output=True, text=True, timeout=90)
        print(result.stdout)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertIn("ACTUAL_OWNER_RECONCILE_LOST_RESPONSE_AND_REFILL_TEST_ONLY", result.stdout)
        self.assertIn("ACTUAL_OWNER_RUNTIME_TWO_REFILLS_TEST_ONLY", result.stdout)
        self.assertIn("ACTUAL_OWNER_RUNTIME_REPLAN_REFILL_TEST_ONLY", result.stdout)
        self.assertIn("ACTUAL_OWNER_PRODUCER_CHILDREN_AND_ORIGINAL_BOUNDARY_TEST_ONLY", result.stdout)
        self.assertIn("ACTUAL_DEV_JOB_PATCH_ORIGINAL_AND_NEXT_CONSUMER_TEST_ONLY", result.stdout)
        self.assertFalse(self.fake.calls)

    def test_candidate_nested_placement_rejects_sibling_linked_and_symlink(self):
        c = self.candidate()
        c["root"] = str(self.root.parent / "server-core-cu445")
        with self.assertRaisesRegex(job.JobError, "ISOLATED_CHECKOUT_REGISTRY_INVALID"):
            job.validate(self.request(), self.policy(c))
        c = self.candidate(); target = Path(c["root"]); target.parent.mkdir()
        run_git(self.root, "worktree", "add", "--detach", str(target), head(self.root))
        _, selected = job.validate(self.request(expected_sha=c["expected_sha"], session=c["sessions"][0]), self.policy(c))
        with self.assertRaisesRegex(job.JobError, "REGISTERED_ROOT_DENIED"):
            job.check_registered_root(selected, self.root)
        run_git(self.root, "worktree", "remove", str(target))
        outside = self.tmp / "outside"; outside.mkdir(); (outside / ".git").mkdir()
        target.symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(job.JobError, "REGISTERED_ROOT_DENIED"):
            job.check_registered_root(selected, self.root)


class ProvisionerNegative(Base):
    def test_unregistered_and_wrong_owner_repository(self):
        self.denied("REPOSITORY_NOT_REGISTERED", self.request(repository="G-ACE-inc/other"))
        self.denied("REPOSITORY_NOT_REGISTERED", self.request(repository="evil/server-core"))
        self.denied("REPOSITORY_INVALID", self.request(repository="../x"))

    def test_shape_rejects_unknown_fields_such_as_mounts(self):
        self.denied("REQUEST_SHAPE_INVALID", self.request(mounts=["/var/run/docker.sock:/var/run/docker.sock"]))
        value = self.request()
        del value["fresh"]
        self.denied("REQUEST_SHAPE_INVALID", value)
        self.denied("REQUEST_SHAPE_INVALID", self.request(schema="other"))

    def test_executable_allowlist_and_argv_bounds(self):
        for argv in (["rm", "-rf", "/"], ["bash", "-c", "x"], ["/bin/sh", "-c", "x"], ["docker", "ps"], ["../git"]):
            self.denied("EXECUTABLE_NOT_ALLOWED", self.request(argv=argv))
        self.denied("ARGV_INVALID", self.request(argv=[]))
        self.denied("ARGV_INVALID", self.request(argv=["git"] + ["x"] * 8))
        self.denied("ARGV_INVALID", self.request(argv=["git", "x" * 1300]))
        self.denied("ARGV_INVALID", self.request(argv=["git", "a\x00b"]))
        self.denied("ARGV_INVALID", self.request(argv=["python3", "-c", "x" * 1100, "y" * 1100, "z" * 400]))
        self.denied("ARGV_INVALID", self.request(argv="git status"))
        self.denied("TIMEOUT_INVALID", self.request(timeout_s=0))
        self.denied("TIMEOUT_INVALID", self.request(timeout_s=job.MAX_TIMEOUT + 1))
        self.denied("TIMEOUT_INVALID", self.request(timeout_s=True))
        self.denied("FRESH_INVALID", self.request(fresh="yes"))
        self.denied("SESSION_INVALID", self.request(session="../../etc"))
        self.denied("SESSION_INVALID", self.request(session="req_" + "A" * 24))
        self.denied("EXPECTED_SHA_INVALID", self.request(expected_sha="HEAD"))

    def test_uncommitted_contract_widening_is_ignored(self):
        self.write_contract(executables=("git", "python3", "sh", "bash"))  # working tree only, not committed
        self.denied("EXECUTABLE_NOT_ALLOWED", self.request(argv=["bash", "-c", "id"]))

    def test_stale_sha(self):
        self.denied("STALE_SHA", self.request(expected_sha="b" * 40))

    def test_branch_must_match_registry(self):
        run_git(self.root, "checkout", "-q", "-b", "feature")
        self.denied("BRANCH_NOT_REGISTERED", self.request())

    def test_registered_main_can_be_used_after_checkout_moves_to_main(self):
        run_git(self.root, "checkout", "-q", "-b", "feature/old")
        self.write_contract()
        contract = json.loads((self.root / "operations/github-project-bounded-host.json").read_text())
        entry = contract["dev_job"]["registered_repositories"]["G-ACE-inc/server-core"]
        entry["branch"] = "feature/old"
        entry["allowed_branches"] = ["feature/old", "main"]
        (self.root / "operations/github-project-bounded-host.json").write_text(json.dumps(contract))
        self.commit()
        run_git(self.root, "checkout", "-q", "main")
        self.go(self.request())

    def test_unregistered_branch_still_denied_with_main_allowed(self):
        self.write_contract()
        contract = json.loads((self.root / "operations/github-project-bounded-host.json").read_text())
        entry = contract["dev_job"]["registered_repositories"]["G-ACE-inc/server-core"]
        entry["allowed_branches"] = ["main", "feature/old"]
        (self.root / "operations/github-project-bounded-host.json").write_text(json.dumps(contract))
        self.commit()
        run_git(self.root, "checkout", "-q", "-b", "feature/unapproved")
        self.denied("BRANCH_NOT_REGISTERED", self.request())

    def test_detached_head_at_registered_branch_tip_is_allowed(self):
        run_git(self.root, "checkout", "-q", "--detach", "HEAD")
        self.assertEqual(self.go(self.request())["job_exit"], 0)

    def test_design_digest_missing_stale_or_modified(self):
        (self.root / "docs/SERVER_CORE_DESIGN.md").write_text(DESIGN.replace("Body text.", "Widened acceptance."))
        self.commit()
        self.denied("DESIGN_NOT_VERIFIED", self.request())
        (self.root / "docs/SERVER_CORE_DESIGN.md").write_text("# D\n\n## 16. X\n")
        self.commit()
        self.denied("DESIGN_NOT_VERIFIED", self.request())

    def test_design_change_with_matching_contract_digest_is_accepted_only_when_both_committed(self):
        changed = DESIGN.replace("Body text.", "Reviewed change.")
        (self.root / "docs/SERVER_CORE_DESIGN.md").write_text(changed)
        self.write_contract(design=changed)
        self.commit()
        self.assertEqual(self.go(self.request())["job_exit"], 0)

    def test_symlinked_worktrees_parent_is_denied_and_nothing_created_outside(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        os.symlink(outside, self.root / ".worktrees")
        self.denied("WORKSPACE_PATH_SYMLINK_DENIED")
        self.assertEqual(list(outside.iterdir()), [])

    def test_symlinked_dev_jobs_and_session_path_are_denied(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        (self.root / ".worktrees").mkdir()
        os.symlink(outside, self.root / ".worktrees/dev-jobs")
        self.denied("WORKSPACE_PATH_SYMLINK_DENIED")
        os.unlink(self.root / ".worktrees/dev-jobs")
        (self.root / ".worktrees/dev-jobs").mkdir()
        os.symlink(outside, self.root / ".worktrees/dev-jobs" / self.sid)
        self.denied("WORKSPACE_PATH_SYMLINK_DENIED")
        self.assertEqual(list(outside.iterdir()), [])

    def test_registered_root_must_be_real_and_not_sibling(self):
        entry = {"root": str(self.tmp / "nope")}
        with self.assertRaises(job.JobError):
            job.check_registered_root(entry, self.root)
        link = self.tmp / "link"
        os.symlink(self.root, link)
        with self.assertRaises(job.JobError):
            job.check_registered_root({"root": str(link)}, self.root)
        with self.assertRaises(job.JobError):  # real git repo but neither the canonical root nor under projects/
            sibling = self.tmp / "sibling"
            (sibling / ".git").mkdir(parents=True)
            job.check_registered_root({"root": str(sibling)}, self.root)

    def test_replay_returns_stored_result_without_reexecution(self):
        value = self.request()
        first = self.go(value)
        calls = len(self.fake.calls)
        again = self.go(value)
        self.assertEqual(len(self.fake.calls), calls)
        self.assertTrue(again["replayed"])
        self.assertEqual(again["stdout"], first["stdout"])

    def test_same_request_id_excludes_concurrent_different_session_and_preserves_original(self):
        value = self.request()
        entered, release = threading.Event(), threading.Event()
        completed, errors = [], []
        def blocking_runner(cmd, timeout, kill):
            if not entered.is_set():
                entered.set()
                if not release.wait(10):
                    raise RuntimeError("test release missing")
            return self.fake(cmd, timeout, kill)
        def first():
            try:
                completed.append(self.go(value, runner=blocking_runner))
            except Exception as exc:
                errors.append(exc)
        worker = threading.Thread(target=first)
        worker.start()
        try:
            self.assertTrue(entered.wait(10), "first request did not reach the actual worker")
            with self.assertRaisesRegex(job.JobError, "^DEV_JOB_BUSY$"):
                self.go({**value, "session":"req_" + "d" * 24})
        finally:
            release.set()
            worker.join(10)
        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(len(completed), 1)
        path = self.state / (value["id"] + ".json")
        original = path.read_bytes()
        count = len(self.fake.calls)
        replay = self.go(value)
        self.assertTrue(replay["replayed"])
        self.assertNotIn("request_payload_sha256", replay)
        self.denied("DEV_JOB_REPLAY_BINDING_DENIED", {**value, "session":"req_" + "d" * 24})
        self.denied("DEV_JOB_REPLAY_PAYLOAD_MISMATCH", {**value, "argv":["git", "diff"]})
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(len(self.fake.calls), count)

    def test_legacy_replay_without_request_digest_retains_exact_binding(self):
        value = self.request()
        self.go(value)
        path = self.state / (value["id"] + ".json")
        record = json.loads(path.read_text(encoding="utf-8"))
        record.pop("request_payload_sha256")
        path.write_text(json.dumps(record), encoding="utf-8")
        calls = len(self.fake.calls)
        self.assertTrue(self.go(value)["replayed"])
        self.denied("DEV_JOB_REPLAY_BINDING_DENIED", {**value, "session":"req_" + "e" * 24})
        self.assertEqual(len(self.fake.calls), calls)

    def test_conflicting_writer_in_same_session_is_busy(self):
        self.go()
        _, _, lock_path = job.state_paths(self.state, "req_" + "c" * 24, self.sid)
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.denied("DEV_JOB_BUSY", self.request())

    def test_session_base_mismatch_requires_fresh(self):
        self.go()
        (self.root / "README.md").write_text("v2\n")
        self.commit()
        self.fake.sha = head(self.root)
        self.denied("SESSION_BASE_MISMATCH", self.request())
        self.assertEqual(self.go(self.request(fresh=True))["job_exit"], 0)
        self.assertEqual((self.root / ".worktrees/dev-jobs" / self.sid / "README.md").read_text(), "v2\n")

    def test_session_limit(self):
        base = job.workspace_base(self.root)
        for i in range(job.MAX_SESSIONS):
            (base / ("req_%024x" % i)).mkdir()
        self.denied("SESSION_LIMIT_REACHED", self.request(session="req_" + "e" * 24))

    def test_workspace_budget_exceeded_discards_workspace(self):
        with patch.object(job, "WORKSPACE_BYTES", 10):
            result = self.go()
        self.assertTrue(result["workspace_budget_exceeded"])
        self.assertFalse((self.root / ".worktrees/dev-jobs" / self.sid).exists())

    def test_workspace_create_failure_is_cleaned(self):
        def broken(root, workspace, sha):
            workspace.mkdir()
            raise job.JobError("WORKSPACE_CREATE_FAILED")
        with self.assertRaises(job.JobError):
            self.go(clone=broken)

    def test_collection_failure_reports_unknown_not_crash(self):
        def collect_fails(cmd, timeout, kill):
            self.fake.calls.append(cmd)
            full = cmd[cmd.index(IMAGE) + 1:]
            return (0, b"x", b"", False, False) if cmd[cmd.index("--entrypoint") + 1] == "python3" else (1, b"", b"e", False, False)
        result = self.go(self.request(argv=["python3", "-c", "1"]), runner=collect_fails)
        self.assertEqual(result["workspace_head"], "UNKNOWN")
        self.assertEqual(result["changed"], [])


class BoundedRunner(unittest.TestCase):
    def test_wall_clock_timeout_kills(self):
        started = time.monotonic()
        rc, _, _, timed_out, _ = job.run_bounded(["sleep", "10"], 1)
        self.assertTrue(timed_out)
        self.assertEqual(rc, 124)
        self.assertLess(time.monotonic() - started, 6)

    def test_output_cap_kills_runaway_writer(self):
        rc, out, _, _, exceeded = job.run_bounded([sys.executable, "-c", "import sys\nwhile True: sys.stdout.write('x'*65536)"], 20)
        self.assertTrue(exceeded)
        self.assertLessEqual(len(out), job.CAPTURE_CAP)

    def test_normal_output_and_exit_code(self):
        rc, out, err, timed_out, exceeded = job.run_bounded([sys.executable, "-c", "import sys;print('o');sys.stderr.write('e');sys.exit(4)"], 10)
        self.assertEqual((rc, out.strip(), err, timed_out, exceeded), (4, b"o", b"e", False, False))


class ReceiverWiring(unittest.TestCase):
    CONTRACT = {"request_schema": "gace.servercore-bounded-host.request/v1", "allowed_command_ids": ["dev.job", "project.git_head"]}

    def req(self, **over):
        value = {"schema": self.CONTRACT["request_schema"], "id": "req_" + "1" * 24, "command_id": "dev.job",
                 "expected_sha": "a" * 40, "repository": "G-ACE-inc/server-core", "session": "req_" + "2" * 24,
                 "argv": ["git", "status"], "timeout_s": 5, "fresh": False}
        value.update(over)
        return value

    def test_validate_request_exact_shape(self):
        parsed = receiver.validate_request(self.req(), self.CONTRACT)
        self.assertEqual(parsed["argv"], ["git", "status"])
        for bad in ({"extra": 1}, {"timeout_s": 16}, {"fresh": 1}, {"argv": []}, {"argv": ["x"] * 9},
                    {"session": "s"}, {"repository": "no-slash"}):
            with self.assertRaises(receiver.ReceiverError):
                receiver.validate_request(self.req(**bad), self.CONTRACT)
        value = self.req()
        del value["argv"]
        with self.assertRaises(receiver.ReceiverError):
            receiver.validate_request(value, self.CONTRACT)
        with self.assertRaises(receiver.ReceiverError):  # command not in contract
            receiver.validate_request(self.req(), {**self.CONTRACT, "allowed_command_ids": ["project.git_head"]})

    def test_record_fields_pass_fail_timeout(self):
        base = {"session": "s", "base_sha": "a" * 40, "workspace_head": "a" * 40, "changed": [" M x"] * 30,
                "diff_stat": "d", "duration_ms": 5, "replayed": False, "stdout": "out", "stderr": "err",
                "timed_out": False, "output_limit_exceeded": False, "workspace_budget_exceeded": False}
        state, code, out, err = receiver.dev_job_record_fields({**base, "job_exit": 0})
        self.assertEqual((state, code, err), ("PASS", 0, "err"))
        meta = json.loads(out.split("\n", 1)[0][len("GACE_DEV_JOB "):])
        self.assertEqual(len(meta["changed"]), 10)
        self.assertIn("stdout_truncated", meta)
        self.assertIn("stderr_truncated", meta)
        self.assertTrue(out.endswith("\nout"))
        self.assertEqual(receiver.dev_job_record_fields({**base, "job_exit": 2})[:2], ("FAIL", 2))
        self.assertEqual(receiver.dev_job_record_fields({**base, "job_exit": 0, "timed_out": True})[:2], ("FAIL", 1))
        self.assertEqual(receiver.dev_job_record_fields({**base, "job_exit": 124, "timed_out": True})[:2], ("FAIL", 124))
        self.assertEqual(receiver.dev_job_record_fields({**base, "job_exit": 0, "output_limit_exceeded": True})[0], "FAIL")

    def serve(self, reply):
        path = tempfile.mktemp(prefix="gdj", suffix=".sock", dir="/tmp")
        seen = []

        class H(socketserver.StreamRequestHandler):
            def handle(self_inner):
                seen.append(json.loads(self_inner.rfile.readline()))
                self_inner.wfile.write((json.dumps(reply) + "\n").encode())

        server = socketserver.ThreadingUnixStreamServer(path, H)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close(), os.path.exists(path) and os.unlink(path)))
        return path, seen

    def dispatch(self, reply):
        root = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, root, True)
        run_git(root, "init", "-q", "-b", "main")
        (root / "f").write_text("x")
        run_git(root, "add", "-A")
        run_git(root, "commit", "-q", "-m", "c")
        request = receiver.validate_request(self.req(expected_sha=head(root)), self.CONTRACT)
        path, seen = self.serve(reply)
        return receiver.dispatch_dev_job(request, root, path), seen, request

    def test_dispatch_forwards_exact_manifest_and_maps_result(self):
        reply = {"ok": True, "request_id": "req_" + "1" * 24, "session": "req_" + "2" * 24, "job_exit": 0,
                 "stdout": "o", "stderr": "", "changed": [], "base_sha": "a" * 40}
        result, seen, request = self.dispatch(reply)
        self.assertEqual(set(seen[0]), {"schema", "id", "repository", "expected_sha", "session", "argv", "timeout_s", "fresh"})
        self.assertEqual(result["read_only"], False)
        self.assertEqual(result["source_sha"], request["expected_sha"])
        self.assertEqual(result["stdout"], "o")

    def test_cross_repo_sha_is_independent_of_servercore_host_sha(self):
        host_sha = "a" * 40
        repo_sha = "b" * 40
        parsed = receiver.validate_request(self.req(repo_sha=repo_sha), self.CONTRACT)
        self.assertEqual(parsed["expected_sha"], host_sha)
        self.assertEqual(parsed["repo_sha"], repo_sha)
        for invalid in ("bad", "z" * 40, 123):
            with self.assertRaises(receiver.ReceiverError):
                receiver.validate_request(self.req(repo_sha=invalid), self.CONTRACT)

        reply = {"ok": True, "request_id": "req_" + "1" * 24, "session": "req_" + "2" * 24,
                 "job_exit": 0, "base_sha": repo_sha}
        root = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, root, True)
        run_git(root, "init", "-q", "-b", "main")
        (root / "f").write_text("x")
        run_git(root, "add", "-A")
        run_git(root, "commit", "-q", "-m", "c")
        host_sha = head(root)
        request = receiver.validate_request(self.req(expected_sha=host_sha, repo_sha=repo_sha), self.CONTRACT)
        path, seen = self.serve(reply)
        result = receiver.dispatch_dev_job(request, root, path)
        self.assertEqual(seen[0]["expected_sha"], repo_sha)
        self.assertEqual(result["source_sha"], host_sha)
        self.assertEqual(result["base_sha"], repo_sha)

    def test_dispatch_denials_are_terminal_and_failures_retryable(self):
        with self.assertRaises(receiver.ReceiverError) as ctx:
            self.dispatch({"ok": False, "error": "REPOSITORY_NOT_REGISTERED"})
        self.assertEqual((ctx.exception.code, ctx.exception.status), ("DEV_JOB_DENIED_REPOSITORY_NOT_REGISTERED", 422))
        for error in ("DEV_JOB_BUSY", "INTERNAL_ERROR", "WORKSPACE_CREATE_FAILED"):
            with self.assertRaises(receiver.ReceiverError) as ctx:
                self.dispatch({"ok": False, "error": error})
            self.assertEqual((ctx.exception.code, ctx.exception.status), ("DEV_JOB_EXECUTION_FAILED", 503))
        with self.assertRaises(receiver.ReceiverError) as ctx:
            self.dispatch({"ok": True, "request_id": "req_" + "9" * 24, "session": "req_" + "2" * 24})
        self.assertEqual(ctx.exception.code, "DEV_JOB_RESULT_MISMATCH")
        root = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, root, True)
        run_git(root, "init", "-q", "-b", "main")
        (root / "f").write_text("x")
        run_git(root, "add", "-A")
        run_git(root, "commit", "-q", "-m", "c")
        request = receiver.validate_request(self.req(expected_sha=head(root)), self.CONTRACT)
        with self.assertRaises(receiver.ReceiverError) as ctx:
            receiver.dispatch_dev_job(request, root, "/nonexistent/x.sock")
        self.assertEqual((ctx.exception.code, ctx.exception.status), ("DEV_JOB_EXECUTOR_UNAVAILABLE", 503))
        with self.assertRaises(receiver.bounded_host.BoundaryError):  # stale Host SHA is rejected before the socket
            receiver.dispatch_dev_job({**request, "expected_sha": "b" * 40}, root, "/nonexistent/x.sock")


class SenderWiring(unittest.TestCase):
    CONTRACT = {"request_schema": "gace.servercore-bounded-host.request/v1", "allowed_command_ids": ["dev.job", "project.git_head"]}

    def call(self, **over):
        args = dict(repository="G-ACE-inc/server-core", session="req_" + "2" * 24, argv=["git", "status"],
                    timeout_s=5, fresh=False)
        args.update(over)
        return sender.validate_cli("dev.job", "a" * 40, self.CONTRACT, **args)

    def test_valid_and_invalid_job(self):
        request = self.call()
        self.assertEqual(request["argv"], ["git", "status"])
        self.assertIs(request["fresh"], False)
        for bad in ({"timeout_s": 16}, {"argv": []}, {"fresh": None}, {"session": "x"}, {"repository": None}):
            with self.assertRaises(sender.SendError):
                self.call(**bad)

    def test_target_repository_sha_is_optional_and_validated(self):
        self.assertNotIn("repo_sha", self.call())
        self.assertEqual(self.call(repo_sha="b" * 40)["repo_sha"], "b" * 40)
        for invalid in ("short", "z" * 40, 5):
            with self.assertRaises(sender.SendError):
                self.call(repo_sha=invalid)

    def test_job_fields_rejected_for_other_commands(self):
        with self.assertRaises(sender.SendError):
            sender.validate_cli("project.git_head", "a" * 40, self.CONTRACT, argv=["git"])
        with self.assertRaises(sender.SendError):
            sender.validate_cli("project.git_head", "a" * 40, self.CONTRACT, repository="G-ACE-inc/server-core")


class ContractAndInstallerFiles(unittest.TestCase):
    def test_committed_contract_matches_design_and_registered_projects(self):
        contract = json.loads((ROOT / "operations/github-project-bounded-host.json").read_text())
        policy = contract["dev_job"]
        self.assertEqual(policy["design_section_sha256"],
                         job.design_section_digest((ROOT / "docs/SERVER_CORE_DESIGN.md").read_text(encoding="utf-8")))
        self.assertEqual(set(policy["registered_repositories"]), {"G-ACE-inc/server-core", "seigo-gace/TGserver", "seigo-gace/debug-ai", "seigo-gace/webhook-gateway", "seigo-gace/asteria", "seigo-gace/astera_v8", "seigo-gace/astera-app", "seigo-gace/modular-catalog", "seigo-gace/Deterministic-Japanese-Parser-MCP", "seigo-gace/Libral-Vault", "seigo-gace/ai-core"})
        self.assertEqual(policy["registered_repositories"]["seigo-gace/TGserver"]["root"], "/home/admin1/projects/TGserver")
        self.assertEqual(policy["registered_repositories"]["seigo-gace/debug-ai"]["root"], "/home/admin1/projects/debug-ai")
        self.assertEqual(policy["registered_repositories"]["seigo-gace/webhook-gateway"]["root"], "/home/admin1/projects/webhook-gateway")
        self.assertEqual(policy["registered_repositories"]["seigo-gace/asteria"]["branch"], "feat/translation-safety-completion-20261005")
        self.assertEqual(policy["allowed_executables"], ["git", "python3", "sh"])
        self.assertEqual(contract["command_effects"]["dev.job"], "dev_job")
        self.assertEqual(policy["registered_repositories"]["G-ACE-inc/server-core"]["branch"], "main")
        self.assertEqual(policy["registered_repositories"]["seigo-gace/modular-catalog"]["root"], "/home/admin1/projects/Catalog/modular-catalog")
        self.assertEqual(policy["registered_repositories"]["seigo-gace/Libral-Vault"]["root"], "/home/admin1/projects/libral-vault")
        self.assertEqual(policy["registered_repositories"]["seigo-gace/ai-core"]["root"], "/home/admin1/projects/ai-core/.worktrees/source-import-20261013")
        self.assertEqual(policy["registered_repositories"]["seigo-gace/ai-core"]["branch"], "import/server-baseline-20261013")
        self.assertNotIn("seigo-gace/gace-dev-kb", policy["registered_repositories"], "KB consumer must remain outside VPS developer control")

    def test_unit_has_no_docker_socket_mount_and_runs_as_user(self):
        text = (ROOT / "scripts/servercore_dev_job_host_bootstrap.py").read_text()
        self.assertNotIn("User=root", text)
        self.assertNotIn("docker.sock", (ROOT / "scripts/servercore_dev_job_socket.py").read_text())


class SessionReclamationAtCap(Base):
    """At the session cap only idle, unlocked sessions are reclaimed (oldest first); active work is never evicted."""

    def fill(self, idle_hours):
        base = job.workspace_base(self.root)
        now = time.time()
        names = []
        for i, hours in enumerate(idle_hours):
            path = base / ("req_%024x" % i)
            path.mkdir()
            (path / "work.txt").write_text("edit")
            os.utime(path, (now - hours * 3600, now - hours * 3600))
            names.append(path.name)
        return base, names

    def test_oldest_idle_session_is_reclaimed_to_make_room(self):
        base, names = self.fill([5, 4, 3, 0.1, 0.1, 0.1, 0.1, 0.1])  # 8 live, three idle for hours
        result = self.go(self.request(session="req_" + "e" * 24))
        self.assertEqual(result["job_exit"], 0)
        self.assertFalse((base / names[0]).exists(), "the least recently used idle session is reclaimed")
        for kept in names[1:]:
            self.assertTrue((base / kept).exists(), "only as many as needed are reclaimed")
        self.assertEqual(len([p for p in base.iterdir() if p.is_dir()]), job.MAX_SESSIONS)

    def test_recent_work_is_never_reclaimed(self):
        base, names = self.fill([0.5] * job.MAX_SESSIONS)  # all idle for 30 min < 1 h
        self.denied("SESSION_LIMIT_REACHED", self.request(session="req_" + "e" * 24))
        self.assertTrue(all((base / n).exists() for n in names))

    def test_running_session_is_not_reclaimed_even_when_idle(self):
        base, names = self.fill([5] + [0.1] * (job.MAX_SESSIONS - 1))
        self.state.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(self.state / (names[0] + ".lock"), os.O_CREAT | os.O_RDWR, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.denied("SESSION_LIMIT_REACHED", self.request(session="req_" + "e" * 24))
        self.assertTrue((base / names[0] / "work.txt").exists())

    def test_ttl_does_not_remove_running_session(self):
        base, names = self.fill([25])
        self.state.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(self.state / (names[0] + ".lock"), os.O_CREAT | os.O_RDWR, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = self.go(self.request(session="req_" + "e" * 24))
        self.assertEqual(result["job_exit"], 0)
        self.assertTrue((base / names[0] / "work.txt").exists(),
                        "expired but locked active session must not be removed")

    def test_ttl_prune_and_cap_are_unchanged(self):
        self.assertEqual(job.MAX_SESSIONS, 8)
        self.assertEqual(job.SESSION_TTL_SECONDS, 24 * 3600)
        base, names = self.fill([25])  # beyond the 24 h TTL
        self.go(self.request(session="req_" + "e" * 24))
        self.assertFalse((base / names[0]).exists())

    def test_use_refreshes_the_idle_clock(self):
        self.go()  # creates the session
        workspace = job.workspace_base(self.root) / self.sid
        old = time.time() - 5 * 3600
        os.utime(workspace, (old, old))
        self.go()  # reuse (fresh=false) marks it recently used
        self.assertGreater(workspace.stat().st_mtime, time.time() - 60)


class WorkspaceUnderRestrictiveUmask(unittest.TestCase):
    """Regression: the Host unit runs with UMask=0117; `git clone` then made 0660 directories and failed."""

    def make_repo(self):
        tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        root = tmp / "repo"
        root.mkdir()
        run_git(root, "init", "-q", "-b", "main")
        (root / "a.txt").write_text("x\n")
        run_git(root, "add", "a.txt")
        run_git(root, "commit", "-q", "-m", "c")
        sha = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], check=True,
                             capture_output=True, text=True).stdout.strip()
        return tmp, root, sha

    def test_workspace_is_created_and_traversable_under_umask_0117(self):
        tmp, root, sha = self.make_repo()
        workspace = tmp / "ws"
        old = os.umask(0o117)
        try:
            job.create_workspace(root, workspace, sha)  # real git clone + checkout + remote remove
        finally:
            os.umask(old)
        self.assertEqual((workspace / "a.txt").read_text(), "x\n")
        for directory in (workspace, workspace / ".git", workspace / ".git" / "objects", workspace / ".git" / "refs"):
            self.assertEqual(os.stat(directory).st_mode & 0o111, 0o111, str(directory))
        self.assertEqual(os.stat(workspace).st_mode & 0o777, 0o755)
        head = subprocess.run(["git", "-C", str(workspace), "-c", "safe.directory=" + str(workspace),
                               "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
        self.assertEqual(head, sha)

    def test_only_the_git_children_get_the_traversable_umask(self):
        tmp, root, sha = self.make_repo()
        seen = []

        def spy(step, **kwargs):
            seen.append((step[0], kwargs.get("umask")))
            return subprocess.run(step, **kwargs)

        old = os.umask(0o117)
        try:
            job.create_workspace(root, tmp / "ws", sha, runner=spy)
            self.assertEqual(os.umask(0o117), 0o117)  # the process (socket + private state) stays restrictive
        finally:
            os.umask(old)
        self.assertEqual(seen, [("git", 0o022)] * 3)


if __name__ == "__main__":
    unittest.main()
