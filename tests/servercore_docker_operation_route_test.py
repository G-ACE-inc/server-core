"""Regression coverage for the existing CHAT → Host registered Docker operation lane."""
import importlib.util
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

writer = load("servercore_service_deploy_socket")
receiver = load("servercore_bounded_host_receiver")
sender = load("servercore_bounded_host_gateway_send")
SHA = "a"*40
REPO = "seigo-gace/debug-ai"
SESSION = "req_" + "1"*24
REQUEST = {
    "schema": writer.DOCKER_OP_SCHEMA, "id": SESSION, "repository": REPO,
    "service": "debug-ai", "target_sha": SHA, "operation": "restart",
    "argv": [], "tail": 100
}
CONTRACT = {"request_schema": "gace.servercore-bounded-host.request/v1",
            "allowed_command_ids": ["docker.operation"]}

class DockerRouteTests(unittest.TestCase):
    def test_deploy_denial_preserves_safe_specific_cause(self):
        request = {"id": SESSION, "command_id": "service.deploy", "expected_sha": SHA,
                   "repository": REPO, "service": "debug-ai"}
        for error, code, status in [
            ("HOST_CHECKOUT_DIRTY", "HOST_CHECKOUT_DIRTY", 422),
            ("DEPLOY_OPERATION_NOT_REGISTERED", "DEPLOY_OPERATION_NOT_REGISTERED", 422),
            ("COMPOSE_OVERRIDE_DIGEST_MISMATCH", "COMPOSE_OVERRIDE_DIGEST_MISMATCH", 422),
            ("DEPLOY_LOCK_BUSY", "DEPLOY_EXECUTOR_BUSY", 503),
            ("/private/config value", "DEPLOY_ADMISSION_DENIED", 422),
            (["invalid"], "DEPLOY_ADMISSION_DENIED", 422),
        ]:
            with self.subTest(error=error), patch.object(
                    receiver, "deploy_socket_call", return_value={"ok": False, "error": error}):
                with self.assertRaises(receiver.ReceiverError) as err:
                    receiver.dispatch_deploy(request)
                self.assertEqual((err.exception.code, err.exception.status), (code, status))

    def test_deploy_status_requires_original_id_and_sha(self):
        request = {"command_id": "service.deploy_status", "deploy_request_id": SESSION,
                   "expected_sha": SHA}
        record = {"ok": True, "request_id": SESSION, "source_sha": SHA,
                  "state": "SERVICE_DEPLOY_PASS", "repository": REPO, "service": "debug-ai",
                  "compose_override_digests": ["b"*64]}
        with patch.object(receiver, "deploy_socket_call", return_value=record):
            result = receiver.dispatch_deploy_status(request)
            self.assertEqual(result["compose_override_digests"], ["b"*64])
        for wrong in ({"request_id": "req_"+"2"*24}, {"source_sha": "b"*40}):
            with patch.object(receiver, "deploy_socket_call", return_value={**record, **wrong}):
                with self.assertRaisesRegex(receiver.ReceiverError, "DEPLOY_RESULT_MISMATCH"):
                    receiver.dispatch_deploy_status(request)

    def test_deploy_status_reports_safe_failure_not_permission_guess(self):
        request = {"command_id": "service.deploy_status", "deploy_request_id": SESSION,
                   "expected_sha": SHA}
        for failure, code in [("SERVICE_HEALTH_NOT_READY", "SERVICE_HEALTH_NOT_READY"),
                              ("private text", "DEPLOY_FAILED_OR_SHA_MISMATCH")]:
            record = {"ok": True, "request_id": SESSION, "source_sha": SHA,
                      "state": "FAIL", "failure_class": failure}
            with patch.object(receiver, "deploy_socket_call", return_value=record):
                with self.assertRaisesRegex(receiver.ReceiverError, code):
                    receiver.dispatch_deploy_status(request)

    def host_admission_failure(self, error):
        request = {"id": SESSION, "command_id": "host.command", "expected_sha": SHA,
                   "repository": REPO, "repo_sha": SHA, "command": "printf ok"}
        with patch.object(receiver.bounded_host, "checked_root", return_value=Path("/unused")), \
             patch.object(receiver.bounded_host, "head_sha", return_value=SHA), \
             patch.object(receiver, "deploy_socket_call", return_value={"ok": False, "error": error}):
            with self.assertRaises(receiver.ReceiverError) as raised:
                receiver.dispatch_host_command(request, Path("/unused"))
        return raised.exception

    def test_host_sha_mismatch_is_not_reported_as_missing_permission(self):
        error = self.host_admission_failure("HOST_COMMAND_SHA_MISMATCH")
        self.assertEqual(str(error), "HOST_COMMAND_SHA_MISMATCH")
        self.assertEqual(error.status, 422)

    def test_host_registration_and_root_denials_remain_distinct(self):
        for code in ["HOST_COMMAND_NOT_REGISTERED", "HOST_COMMAND_ROOT_INVALID"]:
            with self.subTest(code=code):
                self.assertEqual(str(self.host_admission_failure(code)), code)

    def test_host_busy_is_retryable_infrastructure_not_permission_denial(self):
        error = self.host_admission_failure("DEPLOY_LOCK_BUSY")
        self.assertEqual(str(error), "HOST_COMMAND_BUSY")
        self.assertEqual(error.status, 503)

    def test_host_unknown_writer_errors_do_not_disclose_private_text(self):
        for code in ["/private/path secret", "UNKNOWN_PRIVATE_CODE", None, ["bad"]]:
            with self.subTest(code=code):
                error = self.host_admission_failure(code)
                self.assertEqual(str(error), "HOST_COMMAND_ADMISSION_DENIED")
                self.assertEqual(error.status, 422)

    def test_compose_ps_without_container_is_not_success(self):
        from servercore_registered_docker_ops import operate, DockerOperationError
        entry = {"server_project_path": "/home/admin1/projects/TGserver",
                 "runtime_target": {"compose_file": "docker-compose.yml", "services": ["redis"]}}
        class Result:
            returncode = 0
            stdout = ""
            stderr = ""
        with self.assertRaisesRegex(DockerOperationError, "SERVICE_NOT_RUNNING_OR_NOT_COMPOSE_OWNED"):
            operate(entry, "redis", "ps", runner=lambda *args, **kwargs: Result())
        with self.assertRaisesRegex(DockerOperationError, "SERVICE_NOT_RUNNING_OR_NOT_COMPOSE_OWNED"):
            operate(entry, "redis", "inspect", runner=lambda *args, **kwargs: Result())

    def test_writer_validates_exact_request(self):
        self.assertEqual(writer.validate_docker_operation(REQUEST), REQUEST)
        with self.assertRaisesRegex(writer.AdmissionError, "KEYS"):
            writer.validate_docker_operation({**REQUEST, "shell": "docker rm -f everything"})
        with self.assertRaisesRegex(writer.AdmissionError, "OPERATION_DENIED"):
            writer.validate_docker_operation({**REQUEST, "operation": "down"})
        with self.assertRaisesRegex(writer.AdmissionError, "EXEC_ARGS_DENIED"):
            writer.validate_docker_operation({**REQUEST, "operation": "exec"})
        with self.assertRaisesRegex(writer.AdmissionError, "TAIL_INVALID"):
            writer.validate_docker_operation({**REQUEST, "tail": 0})

    def test_sender_gateway_payload_and_rejections(self):
        record = sender.validate_cli("docker.operation", SHA, CONTRACT,
                                     repository=REPO, service="debug-ai",
                                     argv=["python3", "-V"], tail=100,
                                     docker_operation="exec")
        self.assertEqual(record["operation"], "exec")
        self.assertEqual(record["argv"], ["python3", "-V"])
        self.assertEqual(record["repository"], REPO)
        with self.assertRaisesRegex(sender.SendError, "DOCKER_OPERATION_INVALID"):
            sender.validate_cli("docker.operation", SHA, CONTRACT, repository=REPO,
                                service="debug-ai", argv=[], docker_operation="rm")
        with self.assertRaisesRegex(sender.SendError, "TARGET_INVALID"):
            sender.validate_cli("docker.operation", SHA, CONTRACT, repository="../../root",
                                service="debug-ai", argv=[], docker_operation="ps")

    def test_receiver_schema_and_no_unregistered_operation(self):
        payload = {
            "schema": CONTRACT["request_schema"], "id": SESSION,
            "command_id": "docker.operation", "expected_sha": SHA,
            "repository": REPO, "service": "debug-ai",
            "operation": "restart", "argv": [], "tail": 100,
        }
        self.assertEqual(receiver.validate_request(payload, CONTRACT)["operation"], "restart")
        with self.assertRaisesRegex(receiver.ReceiverError, "UNSUPPORTED"):
            receiver.validate_request({**payload, "operation": "down"}, CONTRACT)
        with self.assertRaisesRegex(receiver.ReceiverError, "KEYS_INVALID"):
            receiver.validate_request({**payload, "docker_socket": "/var/run/docker.sock"}, CONTRACT)

    def test_writer_idempotent_registered_operation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            registry = root / "registry.json"
            registry.write_text(json.dumps({"repositories": [{
                "repository": REPO, "server_project_path": "/home/admin1/projects/debug-ai",
                "runtime_target": {"compose_file": "compose.yaml", "services": ["debug-ai"]}
            }]}))
            lock, result_dir = root / "lock", root / "results"
            with patch.object(writer, "require_registered", return_value={}), \
                 patch.object(writer, "check_registered_compose_path", return_value=None), \
                 patch.object(writer, "operate", return_value={
                     "service": "debug-ai", "operation": "restart", "exit_code": 0,
                     "stdout": "ok", "stderr": ""
                 }) as operation:
                first = writer.run_docker_operation(REQUEST, registry_path=registry,
                                                    lock_path=lock, result_dir=result_dir)
                second = writer.run_docker_operation(REQUEST, registry_path=registry,
                                                     lock_path=lock, result_dir=result_dir)
            self.assertEqual(first["state"], "DOCKER_OPERATION_PASS")
            self.assertEqual(second["state"], "DOCKER_OPERATION_DUPLICATE")
            self.assertEqual(operation.call_count, 1)
            self.assertEqual(writer.read_result(SESSION, result_dir)["state"], "DOCKER_OPERATION_PASS")

    def test_writer_admission_denied_before_docker(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            registry = root / "registry.json"
            registry.write_text(json.dumps({"repositories": []}))
            with patch.object(writer, "require_registered",
                              side_effect=writer.DeployAdmissionError("SERVICE_NOT_REGISTERED")), \
                 patch.object(writer, "operate") as operation:
                with self.assertRaises(writer.DeployAdmissionError):
                    writer.run_docker_operation(REQUEST, registry_path=registry,
                                                lock_path=root/"lock", result_dir=root/"result")
                operation.assert_not_called()

    def test_registered_compose_digest_and_path_rechecked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".git").mkdir()
            compose = root / "compose.yaml"
            compose.write_text("services: {}\\n")
            admitted = {"root": str(root), "compose_file": "compose.yaml",
                        "compose_digest": hashlib.sha256(compose.read_bytes()).hexdigest()}
            self.assertEqual(writer.check_registered_compose_path(admitted), root)
            compose.write_text("services: {other: {}}\\n")
            with self.assertRaisesRegex(writer.AdmissionError, "DOCKER_COMPOSE_DIGEST_CHANGED"):
                writer.check_registered_compose_path(admitted)

    def test_receiver_requires_correlated_host_receipt(self):
        request = {
            "id": SESSION, "command_id": "docker.operation",
            "expected_sha": SHA, "repository": REPO,
            "service": "debug-ai", "operation": "ps", "argv": [], "tail": 100
        }
        reply = {
            "ok": True, "request_id": SESSION, "state": "DOCKER_OPERATION_PASS",
            "repository": REPO, "service": "debug-ai", "operation": "ps",
            "source_sha": SHA, "stdout": "running", "stderr": "", "exit_code": 0
        }
        with patch.object(receiver.bounded_host, "checked_root", return_value=Path("/x")), \
             patch.object(receiver.bounded_host, "head_sha", return_value=SHA), \
             patch.object(receiver, "deploy_socket_call", return_value=reply):
            result = receiver.dispatch_docker_operation(request, Path("/x"))
        self.assertEqual(result["stdout"], "running")
        self.assertFalse(result["stdout_truncated"])
        self.assertTrue(result["read_only"])

    def test_receiver_preserves_latest_compose_logs_and_truncation_marker(self):
        request = {"id": SESSION, "command_id": "docker.operation", "expected_sha": SHA,
                   "repository": REPO, "service": "debug-ai", "operation": "logs", "argv": [], "tail": 200}
        payload = "old:" + "x" * 18000 + ":LATEST"
        reply = {"ok": True, "request_id": SESSION, "state": "DOCKER_OPERATION_PASS",
                 "repository": REPO, "service": "debug-ai", "operation": "logs",
                 "source_sha": SHA, "stdout": payload, "stderr": "", "exit_code": 0}
        with patch.object(receiver.bounded_host, "checked_root", return_value=Path("/x")), \
             patch.object(receiver.bounded_host, "head_sha", return_value=SHA), \
             patch.object(receiver, "deploy_socket_call", return_value=reply):
            result = receiver.dispatch_docker_operation(request, Path("/x"))
        self.assertEqual(result["stdout"], payload)
        self.assertFalse(result["stdout_truncated"])

class HostTerminalRouteTests(unittest.TestCase):
    def test_gateway_and_receiver_use_existing_route(self):
        contract = {"request_schema": "gace.servercore-bounded-host.request/v1",
                    "allowed_command_ids": ["host.command"]}
        req = sender.validate_cli("host.command", SHA, contract,
                                   repository=REPO, repo_sha="b"*40, host_command="docker compose ps")
        self.assertEqual(req["command"], "docker compose ps")
        self.assertEqual(req["repo_sha"], "b"*40)
        self.assertEqual(receiver.validate_request(req, contract)["repository"], REPO)
        with self.assertRaisesRegex(receiver.ReceiverError, "HOST_COMMAND_TARGET_INVALID"):
            receiver.validate_request({**req, "repository": "../../tmp"}, contract)
        with self.assertRaisesRegex(sender.SendError, "HOST_COMMAND_TARGET_INVALID"):
            sender.validate_cli("host.command", SHA, contract,
                                repository=REPO, repo_sha="b"*40, host_command="bad\x00command")
        with self.assertRaisesRegex(receiver.ReceiverError, "HOST_COMMAND_TARGET_INVALID"):
            receiver.validate_request({**req, "command": "bad\x00command"}, contract)

    def test_writer_rejects_unregistered_host_command(self):
        # Current Terminal registration is independent of old DebugAI grants.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = {"schema": writer.HOST_COMMAND_SCHEMA, "id": SESSION,
                       "repository": "unknown-unregistered/checkout", "target_sha": SHA,
                       "command": "docker ps"}
            with self.assertRaisesRegex(writer.AdmissionError, "HOST_COMMAND_NOT_REGISTERED"):
                writer.run_host_command(payload, registry_path=root / "unused",
                                        lock_path=root / "lock", result_dir=root / "results")


class CrossRepoComposeScopeTests(unittest.TestCase):
    def test_cross_repo_docker_grant_does_not_imply_deploy(self):
        from servercore_service_deploy_admission import require_registered, AdmissionError
        entry = {"repository": "seigo-gace/TGserver", "enabled": True,
                 "revoked": False, "delegation_mode": "MASTER_INTERNAL_PERSISTENT",
                 "allow_production": True, "allowed_operations": ["docker.operation"],
                 "runtime_target": {"compose_file": "docker-compose.yml",
                                    "compose_digest": "a" * 64,
                                    "services": ["conversation-collector"]},
                 "server_project_path": "/home/admin1/projects/TGserver",
                 "remote": "https://github.com/seigo-gace/TGserver.git",
                 "allowed_branches": ["main"]}
        registry = {"repositories": [entry]}
        admitted = require_registered(registry, "seigo-gace/TGserver", "a" * 40,
                                      "conversation-collector", permission="docker.operation")
        self.assertEqual(admitted["service"], "conversation-collector")
        with self.assertRaisesRegex(AdmissionError, "DEPLOY_OPERATION_NOT_REGISTERED"):
            require_registered(registry, "seigo-gace/TGserver", "a" * 40,
                               "conversation-collector")
        entry["allowed_operations"] = []
        with self.assertRaisesRegex(AdmissionError, "DOCKER_OPERATION_NOT_REGISTERED"):
            require_registered(registry, "seigo-gace/TGserver", "a" * 40,
                               "conversation-collector", permission="docker.operation")

    def test_override_command_order_and_registry_rejection(self):
        from servercore_registered_docker_ops import checked_service, DockerOperationError
        entry = {"server_project_path": "/home/admin1/projects/TGserver",
                 "runtime_target": {"compose_file": "docker-compose.yml",
                 "services": ["conversation-collector"],
                 "compose_overrides": [{"path": "/home/admin1/logs/TGserver/deployments/20261005/collector-runtime.override.yml",
                   "sha256": "0" * 64}]}}
        prefix, root = checked_service(entry, "conversation-collector")
        self.assertEqual(prefix[-2:], ["-f", entry["runtime_target"]["compose_overrides"][0]["path"]])
        self.assertEqual(root, "/home/admin1/projects/TGserver")
        invalid = json.loads(json.dumps(entry))
        invalid["runtime_target"]["compose_overrides"][0]["path"] = "../../etc/passwd"
        with self.assertRaisesRegex(DockerOperationError, "COMPOSE_OVERRIDE_REGISTRY_INVALID"):
            checked_service(invalid, "conversation-collector")

    def test_override_digest_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".git").mkdir()
            compose = root / "docker-compose.yml"
            compose.write_text("services: {}\n")
            override = root / "collector-runtime.override.yml"
            override.write_text("services: {}\n")
            admitted = {"root": str(root), "compose_file": compose.name,
                        "compose_digest": hashlib.sha256(compose.read_bytes()).hexdigest(),
                        "compose_overrides": [{"path": str(override),
                          "sha256": hashlib.sha256(override.read_bytes()).hexdigest()}]}
            self.assertEqual(writer.check_registered_compose_path(admitted), root)
            override.write_text("services: {other: {}}\n")
            with self.assertRaisesRegex(writer.AdmissionError, "DOCKER_COMPOSE_OVERRIDE_DIGEST_CHANGED"):
                writer.check_registered_compose_path(admitted)


if __name__ == "__main__":
    unittest.main()
