import importlib.util
import json
import os
from pathlib import Path
import sys
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
spec = importlib.util.spec_from_file_location(
    "contabo_recover", SCRIPTS / "servercore_contabo_terminal_recover.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

OLD = "a" * 40
NEW = "b" * 40


class RecoverTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve() / "server-core"
        (self.root / ".git").mkdir(parents=True)
        (self.root / "operations").mkdir()
        (self.root / "operations/github-project-bounded-host.json").write_text(
            json.dumps({"result_return": {"issue_number": 351}}))
        self.uid = self.root.stat().st_uid
        if self.uid == 0:
            self.skipTest("A non-root CI user is required by the real Host contract")
        self.commands = []
        self.head = OLD
        self.remote_head = NEW
        self.branch = "main"
        self.origin = "https://github.com/G-ACE-inc/server-core.git"
        self.dirty = False
        self.fail_reflect = False
        self.socket_patcher = patch.object(m, "result_sink_readiness", return_value=True)
        self.socket_patcher.start()
        self.addCleanup(self.socket_patcher.stop)
        uid_patcher = patch.object(m.os, "geteuid", return_value=self.uid)
        uid_patcher.start()
        self.addCleanup(uid_patcher.stop)

    def fake_command(self, *argv, **kwargs):
        self.commands.append(argv)
        if "remote" in argv and "get-url" in argv:
            return self.origin
        if "branch" in argv:
            return self.branch
        if "status" in argv:
            return " M scripts/other.py" if self.dirty else ""
        if "rev-parse" in argv:
            if "FETCH_HEAD" in argv:
                return self.remote_head
            return self.head
        if "fetch" in argv:
            return ""
        if any(arg.endswith("/servercore_source_reflect.py") for arg in argv):
            if self.fail_reflect:
                raise m.RecoveryError("COMMAND_FAILED")
            self.head = NEW
            return ""
        if "restart" in argv:
            return ""
        if "is-active" in argv:
            return "active"
        raise AssertionError(argv)

    def test_read_only_preflight_reports_dirty_and_source_only_together(self):
        self.dirty = True
        registry = self.root / "operations/master-internal-repositories.json"
        registry.write_text(json.dumps({"repositories": [{
            "repository": "G-ACE-inc/server-core", "enabled": True, "revoked": False,
            "delegation_mode": "MASTER_INTERNAL_PERSISTENT", "allow_production": True,
            "allowed_operations": ["reflect", "host.command"],
            "runtime_target": {"kind": "source_only"},
        }]}))
        before = registry.read_bytes()
        with patch.object(m, "command", side_effect=self.fake_command):
            out = m.maintenance_preflight(root=self.root)
        self.assertEqual(out["state"], "FULL_TERMINAL_ROLLOUT_NOT_ADMITTED")
        self.assertEqual(out["blockers"], ["TRACKED_WORKTREE_DIRTY", "RUNTIME_DEPLOY_NOT_REGISTERED"])
        self.assertEqual(out["source_scope"], "REFLECT_REGISTERED_NOT_ADMITTED")
        self.assertEqual(out["local_recovery_scope"], "RESULT_SINK_ONLY")
        self.assertFalse(out["mutation_performed"])
        self.assertEqual(registry.read_bytes(), before)
        self.assertNotIn("scripts/other.py", json.dumps(out))
        self.assertEqual(len(self.commands), 4)
        self.assertTrue(all(call[:2] == ("git", "--no-optional-locks") for call in self.commands))
        self.assertFalse(any(any(word in call for word in ("fetch", "merge", "restart", "docker"))
                             for call in self.commands))

    def test_clean_or_registered_never_implies_full_rollout_admitted(self):
        registry = self.root / "operations/master-internal-repositories.json"
        registry.write_text(json.dumps({"repositories": [{
            "repository": "G-ACE-inc/server-core", "enabled": True, "revoked": False,
            "delegation_mode": "MASTER_INTERNAL_PERSISTENT", "allow_production": True,
            "allowed_operations": ["reflect", "deploy"],
            "runtime_target": {"kind": "compose"},
        }]}))
        with patch.object(m, "command", side_effect=self.fake_command):
            out = m.maintenance_preflight(root=self.root)
        self.assertEqual(out["blockers"], ["RUNTIME_DEPLOY_REQUIRES_EXISTING_ADMISSION"])
        self.assertEqual(out["active_runtime_parity"], "NOT_VERIFIED")
        self.assertEqual(out["source_reflect_admission"], "NOT_VERIFIED")

    def test_unverified_registry_never_authorizes_maintenance(self):
        with patch.object(m, "command", side_effect=self.fake_command):
            out = m.maintenance_preflight(root=self.root)
        self.assertEqual(out["blockers"], ["REGISTRY_UNVERIFIED"])
        self.assertFalse(out["mutation_performed"])

    def test_fast_forward_and_only_sink_restart(self):
        with patch.object(m, "command", side_effect=self.fake_command):
            out = m.recover(root=self.root)
        self.assertEqual(out["state"], "SOURCE_AND_SINK_ACTIVE")
        self.assertEqual((out["before_head"], out["after_head"], out["result_issue"]),
                         (OLD, NEW, 351))
        self.assertEqual(out["result_publication"], "NOT_VERIFIED")
        self.assertEqual(sum(any(arg.endswith("/servercore_source_reflect.py") for arg in call) for call in self.commands), 1)
        restarts = [call for call in self.commands if "restart" in call]
        self.assertEqual(restarts, [("systemctl", "--user", "restart",
                                     "gace-servercore-result-sink.service")])
        self.assertFalse(any("docker" in call for call in self.commands))

    def test_already_current_does_not_reflect(self):
        self.remote_head = OLD
        with patch.object(m, "command", side_effect=self.fake_command):
            out = m.recover(root=self.root)
        self.assertEqual(out["before_head"], out["after_head"])
        self.assertFalse(any(any(arg.endswith("/servercore_source_reflect.py") for arg in call) for call in self.commands))

    def test_dirty_checkout_denies_mutation(self):
        self.dirty = True
        with patch.object(m, "command", side_effect=self.fake_command):
            with self.assertRaisesRegex(m.RecoveryError, "TRACKED_WORKTREE_DIRTY"):
                m.recover(root=self.root)
        self.assertFalse(any("fetch" in call or "restart" in call for call in self.commands))

    def test_wrong_remote_denies_mutation(self):
        self.origin = "file:///tmp/other.git"
        with patch.object(m, "command", side_effect=self.fake_command):
            with self.assertRaisesRegex(m.RecoveryError, "REMOTE_ORIGIN_DENIED"):
                m.recover(root=self.root)
        self.assertFalse(any("fetch" in call or "restart" in call for call in self.commands))

    def test_source_reflect_failure_never_restarts(self):
        self.fail_reflect = True
        with patch.object(m, "command", side_effect=self.fake_command):
            with self.assertRaisesRegex(m.RecoveryError, "COMMAND_FAILED"):
                m.recover(root=self.root)
        self.assertFalse(any("restart" in call for call in self.commands))

    def test_cannot_represent_sink_active_as_publication(self):
        self.remote_head = OLD
        with patch.object(m, "command", side_effect=self.fake_command):
            result = m.recover(root=self.root)
        self.assertNotEqual(result["result_publication"], "VERIFIED")


class ResultSinkReadinessTests(unittest.TestCase):
    """Actual existing read-only UNIX query; no Host or result publication."""
    def test_existing_sink_query_and_stale_socket(self):
        import threading
        sys.path.insert(0, str(SCRIPTS))
        self.addCleanup(sys.path.remove, str(SCRIPTS))
        import servercore_result_sink as sink
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "fixture.sock"
            try:
                server = sink.Server(str(path), sink.Handler)
            except PermissionError:
                # Restricted developer sandboxes may forbid a filesystem
                # UNIX listener while allowing socketpair. Exercise the same
                # actual Handler over a real connected stream, never fake its
                # response or skip the lookup assertion.
                self.check_socketpair_query(sink)
                return
            # Real readiness requires the existing publisher to be alive. An
            # inert worker suffices here; this read-only test must never POST.
            self.assertFalse(server.verify_request(None, None))
            stop_publisher = threading.Event()
            publisher = threading.Thread(target=stop_publisher.wait, daemon=True)
            server.bind_publisher(publisher)
            publisher.start()
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with patch.object(sink, "read_record", return_value=None) as read, \
                        patch.object(sink, "accept_record") as accept:
                    self.assertTrue(m.result_sink_readiness(path=path, timeout=2))
                    read.assert_called_once()
                    self.assertRegex(read.call_args.args[0], r"^req_[a-f0-9]{24}$")
                    accept.assert_not_called()
            finally:
                server.shutdown()
                server.server_close()
                thread.join(3)
                stop_publisher.set()
                publisher.join(3)
            self.assertFalse(m.result_sink_readiness(path=path, timeout=1))

    def check_socketpair_query(self, sink):
        import socket
        import threading
        from types import SimpleNamespace

        client, server = socket.socketpair()
        metadata = SimpleNamespace(st_uid=os.geteuid(), st_dev=1, st_ino=2)
        path = SimpleNamespace(is_symlink=lambda: False, is_socket=lambda: True,
                               stat=lambda: metadata)

        class Connected:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                client.close()

            def connect(self, _):
                pass

            def __getattr__(self, name):
                return getattr(client, name)

        with patch.object(sink, "read_record", return_value=None) as read, \
                patch.object(sink, "accept_record") as accept:
            def serve():
                with server:
                    sink.Handler(server, None, SimpleNamespace())

            thread = threading.Thread(target=serve, daemon=True)
            thread.start()
            try:
                with patch.object(m.socket, "socket", return_value=Connected()):
                    self.assertTrue(m.result_sink_readiness(path=path, timeout=2))
            finally:
                client.close()
                thread.join(3)
            read.assert_called_once()
            self.assertRegex(read.call_args.args[0], r"^req_[a-f0-9]{24}$")
            accept.assert_not_called()
        with patch.object(m.socket, "socket", side_effect=ConnectionRefusedError):
            self.assertFalse(m.result_sink_readiness(path=path, timeout=1))


    def test_bounded_startup_wait(self):
        clock = [0.0]
        with patch.object(m.time, "monotonic", side_effect=lambda: clock[0]), \
                patch.object(m.time, "sleep", side_effect=lambda delay: clock.__setitem__(0, clock[0] + delay)), \
                patch.object(m, "command", return_value="active"), \
                patch.object(m, "result_sink_readiness", side_effect=[False, False, True]) as probe:
            self.assertTrue(m.wait_for_result_sink(timeout=5))
        self.assertEqual(probe.call_count, 3)
        clock[0] = 0.0
        with patch.object(m.time, "monotonic", side_effect=lambda: clock[0]), \
                patch.object(m.time, "sleep", side_effect=lambda delay: clock.__setitem__(0, clock[0] + delay)), \
                patch.object(m, "command", return_value="active"), \
                patch.object(m, "result_sink_readiness", return_value=False):
            self.assertFalse(m.wait_for_result_sink(timeout=3))


class ReconciliationTests(unittest.TestCase):
    """Actual Git checkout and stash; no production service is touched."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve() / "checkout"
        self.root.mkdir()
        if self.root.stat().st_uid == 0:
            self.skipTest("A non-root CI user is required by the real Host contract")
        self.remote = self.root.parent / "remote.git"
        subprocess.run(["git", "init", "--bare", str(self.remote)],
                       check=True, capture_output=True)
        self.git("init", "-b", "main")
        self.git("config", "user.email", "reconcile-test@example.invalid")
        self.git("config", "user.name", "Reconcile Test")
        self.git("remote", "add", "origin", str(self.remote))
        self.path = "scripts/chat_cu_continuation.py"
        (self.root / "scripts").mkdir()
        (self.root / self.path).write_text("old\n")
        (self.root / "other.txt").write_text("preserve\n")
        self.git("add", ".")
        self.git("commit", "-m", "before")
        self.before = self.git("rev-parse", "HEAD")
        (self.root / self.path).write_text("adopted\n")
        self.git("add", self.path)
        self.git("commit", "-m", "adopted target")
        self.target = self.git("rev-parse", "HEAD")
        self.git("push", "origin", "main")
        self.git("reset", "--hard", self.before)
        (self.root / self.path).write_text("adopted\n")
        self.real_command = m.command
        self.reflected = False
        self.fail = False
        origins = patch.object(m, "ORIGINS", frozenset((str(self.remote),)))
        origins.start()
        self.addCleanup(origins.stop)
        spec_reflect = importlib.util.spec_from_file_location(
            "reflect_for_test", SCRIPTS / "servercore_source_reflect.py")
        self.reflect_module = importlib.util.module_from_spec(spec_reflect)
        spec_reflect.loader.exec_module(self.reflect_module)
        local = patch.object(self.reflect_module, "CANONICAL_ROOT", self.root)
        local.start()
        self.addCleanup(local.stop)

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.root), *args],
                              capture_output=True, text=True,
                              check=True).stdout.strip()

    def execute(self, *args, **kwargs):
        if any(x == "scripts/servercore_source_reflect.py" for x in args):
            self.reflected = True
            if self.fail:
                raise m.RecoveryError("TEST_REFLECT_FAILED")
            self.reflect_module.reflect(self.root, self.before, self.target,
                                        allowed_origins=m.ORIGINS)
            return ""
        self.assertNotIn("restart", args)
        self.assertNotIn("docker", args)
        return self.real_command(*args, **kwargs)

    def run_reconcile(self):
        with patch.object(m, "command", side_effect=self.execute):
            return m.reconcile_source(self.before, self.target, root=self.root)

    def test_actual_reconcile_preserves_backup_and_uses_original_guard(self):
        out = self.run_reconcile()
        self.assertEqual(out["state"], "SOURCE_RECONCILED")
        self.assertTrue(self.reflected)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.target)
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(self.git("rev-parse", "refs/stash"), out["backup_sha"])
        self.assertEqual(self.git("show", out["backup_sha"] + ":" + self.path), "adopted")
        self.assertEqual(out["runtime_deploy"], "NOT_EXECUTED")

    def test_exact_adopted_older_override_survives_target_advancing(self):
        adopted = self.git("hash-object", "--no-filters", "--", self.path)
        self.git("restore", "--source=HEAD", "--worktree", "--", self.path)
        self.git("merge", "--ff-only", self.target)
        (self.root / self.path).write_text("newer adopted release\n")
        self.git("add", self.path)
        self.git("commit", "-m", "newer adopted target")
        self.target = self.git("rev-parse", "HEAD")
        self.git("push", "origin", "main")
        self.git("reset", "--hard", self.before)
        (self.root / self.path).write_text("adopted\n")
        with self.assertRaisesRegex(m.RecoveryError, "UNKNOWN_LOCAL_CONTENT_DENIED"):
            self.run_reconcile()
        with patch.dict(m.ADOPTED_EARLIER, {self.path: adopted}):
            out = self.run_reconcile()
        self.assertEqual(out["state"], "SOURCE_RECONCILED")
        self.assertEqual(self.git("show", out["backup_sha"] + ":" + self.path), "adopted")
        self.assertEqual((self.root / self.path).read_text(), "newer adopted release\n")

    def test_unknown_content_and_extra_path_never_discarded(self):
        (self.root / self.path).write_text("unknown\n")
        with self.assertRaisesRegex(m.RecoveryError, "UNKNOWN_LOCAL_CONTENT_DENIED"):
            self.run_reconcile()
        self.assertEqual((self.root / self.path).read_text(), "unknown\n")
        (self.root / self.path).write_text("adopted\n")
        (self.root / "other.txt").write_text("unknown other\n")
        with self.assertRaisesRegex(m.RecoveryError, "UNRECOGNIZED_TRACKED_CHANGE"):
            self.run_reconcile()
        self.assertFalse(self.reflected)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.before)

    def test_staged_change_never_discarded(self):
        self.git("add", self.path)
        with self.assertRaisesRegex(m.RecoveryError, "STAGED_CHANGE_DENIED"):
            self.run_reconcile()
        self.assertFalse(self.reflected)
        self.assertEqual(self.git("diff", "--cached", "--name-only"), self.path)

    def test_reflection_failure_restores_exact_original_and_retains_backup(self):
        self.fail = True
        out = self.run_reconcile()
        self.assertEqual(out["state"], "FAIL")
        self.assertEqual(out["rollback"], "ORIGINAL_FILES_RESTORED_BACKUP_RETAINED")
        self.assertEqual(self.git("rev-parse", "HEAD"), self.before)
        self.assertEqual((self.root / self.path).read_text(), "adopted\n")
        self.assertEqual(self.git("rev-parse", "refs/stash"), out["backup_sha"])


class SourceAuthorityTests(unittest.TestCase):
    def test_noninteractive_reconciliation_uses_existing_registered_authority(self):
        import io
        with patch.object(sys, "argv", ["recover", "--reconcile-source",
                "--expected-before", OLD, "--target-sha", NEW]), \
             patch.object(sys, "stdin", io.StringIO()), \
             patch.object(sys, "stdout", io.StringIO()), \
             patch.object(m, "checked_local_root"), \
             patch.object(m, "require_source_authority") as authority, \
             patch.object(m, "reconcile_source", return_value={"state": "SOURCE_RECONCILED"}) as reconcile:
            self.assertEqual(m.main(), 0)
        authority.assert_called_once_with(NEW)
        reconcile.assert_called_once_with(OLD, NEW)

    def test_authority_denial_prevents_reconciliation(self):
        import io
        with patch.object(sys, "argv", ["recover", "--reconcile-source",
                "--expected-before", OLD, "--target-sha", NEW]), \
             patch.object(sys, "stdin", io.StringIO()), \
             patch.object(sys, "stdout", io.StringIO()), \
             patch.object(m, "checked_local_root"), \
             patch.object(m, "require_source_authority", side_effect=m.RecoveryError("SOURCE_REFLECT_AUTHORITY_DENIED")), \
             patch.object(m, "reconcile_source") as reconcile:
            self.assertEqual(m.main(), 1)
        reconcile.assert_not_called()


if __name__ == "__main__":
    unittest.main()
