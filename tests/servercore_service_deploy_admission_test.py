import importlib.util
from pathlib import Path
import unittest

f=Path(__file__).resolve().parents[1]/"scripts/servercore_service_deploy_admission.py"
spec=importlib.util.spec_from_file_location("service_admission",f)
mod=importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
SHA="a"*40
entry={"repository":"seigo-gace/debug-ai","enabled":True,"revoked":False,
       "delegation_mode":"MASTER_INTERNAL_PERSISTENT","allow_production":True,
       "server_project_path":"/home/admin1/projects/debug-ai",
       "allowed_operations":["deploy"],
       "remote":"https://github.com/seigo-gace/debug-ai.git",
       "allowed_branches":["main","master-internal-runtime-20261008"],
       "runtime_target":{"compose_file":"compose.yaml","compose_digest":"a"*64,
                         "services":["debug-ai","sandbox-runner"],"health_service":"debug-ai"}}
def registered(): return {"repositories":[entry.copy()]}


class ServiceAdmissionTests(unittest.TestCase):
    def test_registered_service(self):
        x=mod.require_registered(registered(),"seigo-gace/debug-ai",SHA,"debug-ai")
        self.assertEqual(x["compose_file"],"compose.yaml")

    def test_disallow_unregistered_runtime(self):
        with self.assertRaisesRegex(mod.AdmissionError,"REGISTERED_REPOSITORY_NOT_UNIQUE"):
            mod.require_registered(registered(),"seigo-gace/TGserver",SHA,"tgs")

    def test_source_only_not_deploy(self):
        data=registered()
        data["repositories"][0]["allowed_operations"]=["reflect"]
        with self.assertRaisesRegex(mod.AdmissionError,"DEPLOY_OPERATION_NOT_REGISTERED"):
            mod.require_registered(data,"seigo-gace/debug-ai",SHA,"debug-ai")

    def test_gateway_api_only_deploy_does_not_expand_docker_access(self):
        data = registered()
        e = data["repositories"][0]
        e["repository"] = "seigo-gace/webhook-gateway"
        e["remote"] = "https://github.com/seigo-gace/webhook-gateway.git"
        e["allowed_operations"] = ["deploy", "docker.operation"]
        e["runtime_target"] = {**entry["runtime_target"],
                               "services": ["api", "worker", "postgres"],
                               "deploy_services": ["api"]}
        x = mod.require_registered(data, "seigo-gace/webhook-gateway", SHA, "api")
        self.assertEqual(x["service"], "api")
        for service in ("worker", "postgres"):
            with self.assertRaisesRegex(mod.AdmissionError, "DEPLOY_SERVICE_NOT_REGISTERED"):
                mod.require_registered(data, "seigo-gace/webhook-gateway", SHA, service)
        read = mod.require_registered(data, "seigo-gace/webhook-gateway", SHA,
                                      "worker", permission="docker.operation")
        self.assertEqual(read["service"], "worker")

    def test_invalid_deploy_services_list_is_denied(self):
        data = registered()
        data["repositories"][0]["runtime_target"] = {
            **entry["runtime_target"], "deploy_services": ["debug-ai", "unregistered"]}
        with self.assertRaisesRegex(mod.AdmissionError, "DEPLOY_SERVICE_NOT_REGISTERED"):
            mod.require_registered(data, "seigo-gace/debug-ai", SHA, "debug-ai")

    def test_core_exact_registered_receiver_only(self):
        import json
        registry = json.loads((f.parents[1] / "operations/master-internal-repositories.json").read_text())
        a = mod.require_registered(registry, "G-ACE-inc/server-core", SHA, "receiver")
        self.assertEqual(a["root"], "/home/admin1/server-core")
        self.assertEqual(mod.compose_prefix(a)[:2],
                         ["env", "GACE_CHAT_HOST_IMAGE=server-core-bounded-host:hostsha-" + SHA])
        with self.assertRaisesRegex(mod.AdmissionError, "SERVICE_NOT_REGISTERED"):
            mod.require_registered(registry, "G-ACE-inc/server-core", SHA, "gateway-tunnel")
        with self.assertRaisesRegex(mod.AdmissionError, "DOCKER_OPERATION_NOT_REGISTERED"):
            mod.require_registered(registry, "G-ACE-inc/server-core", SHA, "receiver", permission="docker.operation")

    def test_review_registry_declares_scope_but_not_owner_authority(self):
        import json
        registry = json.loads((f.parents[1] / "operations/master-internal-repositories.json").read_text())
        service = "server-core-project-control"
        entry = next(x for x in registry["repositories"] if x["repository"] == "G-ACE-inc/server-core")
        self.assertEqual(entry["project_control_runtime_target"], {
            "services": [service], "deploy_services": [service],
            "compose_file": "docker-compose.project-control.yml",
            "compose_project_name": service, "health_service": service})
        with self.assertRaisesRegex(mod.AdmissionError, "PROJECT_CONTROL_OWNER_DECISION_REQUIRED"):
            mod.require_registered(registry, entry["repository"], SHA, service)
        with self.assertRaisesRegex(mod.AdmissionError, "DOCKER_OPERATION_NOT_REGISTERED"):
            mod.require_registered(registry, entry["repository"], SHA, service, permission="docker.operation")
        self.assertEqual(mod.require_registered(registry, entry["repository"], SHA, "receiver")["service"], "receiver")

    def control_fixture(self):
        import json
        registry = json.loads((f.parents[1] / "operations/master-internal-repositories.json").read_text())
        e = next(x for x in registry["repositories"] if x["repository"] == "G-ACE-inc/server-core")
        service = "server-core-project-control"
        e["project_control_runtime_target"] = {"compose_file": "docker-compose.project-control.yml",
            "compose_project_name": service, "services": [service],
            "deploy_services": [service], "health_service": service}
        return registry, e, service

    def control_decision(self, sha=SHA, digest="b"*64, gh=None):
        return {"source_revision": sha, "record": {
            "repository": "G-ACE-inc/server-core", "service": "server-core-project-control",
            "approved_source_sha": sha, "compose_file": "docker-compose.project-control.yml",
            "compose_project_name": "server-core-project-control", "state": "OWNER_SERVICE_DEPLOY_APPROVED",
            "dispatch_authorized": True, "revoked": False, "decision_evidence": "https://example.invalid/test-only",
            "compose_digest": digest, "approved_image_id": "sha256:"+"c"*64,
            "allow_initial_placement": True, "configuration_verified": True,
            "configuration_evidence": "https://example.invalid/test-config",
            "configuration_refs": {"gh_config_dir": gh or mod.PROJECT_CONTROL_GH_CONFIG,
                                   "delivery_secret_file": "/fixture/signing-file"}}}

    def test_control_separate_exact_registration(self):
        registry, e, service = self.control_fixture()
        runtime = e.pop("project_control_runtime_target")
        proof = self.control_decision()
        read = lambda *args: proof
        with self.assertRaisesRegex(mod.AdmissionError, "SERVICE_NOT_REGISTERED"):
            mod.require_registered(registry, e["repository"], SHA, service, decision_reader=read)
        e["project_control_runtime_target"] = runtime
        with self.assertRaisesRegex(mod.AdmissionError, "PROJECT_CONTROL_OWNER_DECISION_REQUIRED"):
            mod.require_registered(registry, e["repository"], SHA, service)
        a = mod.require_registered(registry, e["repository"], SHA, service, decision_reader=read)
        self.assertTrue(a["project_control"])
        self.assertEqual(mod.compose_prefix(a)[:2], ["env", "GACE_PROJECT_CONTROL_IMAGE=server-core-project-control:hostsha-"+SHA])
        self.assertEqual(mod.require_registered(registry, e["repository"], SHA, "receiver")["compose_file"], "compose.chat-host.yml")
        with self.assertRaisesRegex(mod.AdmissionError, "PROJECT_CONTROL_OWNER_DECISION_INVALID"):
            mod.require_registered(registry, e["repository"], "d"*40, service, decision_reader=read)
        for field, value in (("service", "receiver"), ("revoked", True), ("dispatch_authorized", False),
                             ("approved_image_id", "invalid"), ("configuration_verified", False)):
            bad = self.control_decision()
            bad["record"][field] = value
            with self.assertRaisesRegex(mod.AdmissionError, "PROJECT_CONTROL_OWNER_DECISION_INVALID"):
                mod.require_registered(registry, e["repository"], SHA, service, decision_reader=lambda *args: bad)
        e["server_project_path"] = "/home/admin1/projects/server-core"
        with self.assertRaisesRegex(mod.AdmissionError, "HOST_REPOSITORY_PATH_DENIED"):
            mod.require_registered(registry, e["repository"], SHA, service, decision_reader=read)
        e["server_project_path"] = "/home/admin1/server-core"
        runtime["approved_source_sha"] = SHA
        with self.assertRaisesRegex(mod.AdmissionError, "PROJECT_CONTROL_DEPLOY_REGISTRATION_INVALID"):
            mod.require_registered(registry, e["repository"], SHA, service, decision_reader=read)
        runtime.pop("approved_source_sha")
        runtime["deploy_services"].append("server-core-bounded-host")
        with self.assertRaisesRegex(mod.AdmissionError, "PROJECT_CONTROL_DEPLOY_REGISTRATION_INVALID"):
            mod.require_registered(registry, e["repository"], SHA, service, decision_reader=read)

    def test_control_tracked_registry_clean_git_preflight(self):
        import hashlib, json, subprocess, tempfile
        from unittest.mock import patch
        registry, e, service = self.control_fixture()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            e["server_project_path"] = str(root)
            (root / "operations").mkdir()
            reg = root / "operations/master-internal-repositories.json"
            reg.write_text(json.dumps(registry))
            compose = root / "docker-compose.project-control.yml"
            compose.write_text("services: {}\n")
            def git(*args):
                return subprocess.check_output(["git", "-C", str(root), *args], stderr=subprocess.DEVNULL, text=True).strip()
            git("init", "-b", "main")
            git("remote", "add", "origin", e["remote"])
            git("add", ".")
            git("-c", "user.name=CI", "-c", "user.email=ci@example.invalid", "commit", "-m", "static scope")
            sha = git("rev-parse", "HEAD")
            proof = self.control_decision(sha, hashlib.sha256(compose.read_bytes()).hexdigest())
            with patch.object(mod, "CORE_ROOT", str(root)):
                a = mod.inspect_host(json.loads(reg.read_text()), e["repository"], sha, service,
                                     decision_reader=lambda *args: proof)
                self.assertEqual(a["state"], "DEPLOY_ADMISSION_PREFLIGHT_PASS")
                self.assertEqual(git("status", "--porcelain"), "")
                self.assertNotIn("approved_source_sha", reg.read_text())
                forged = json.loads(reg.read_text())
                forged["unexpected_caller_override"] = True
                with self.assertRaisesRegex(mod.AdmissionError, "PROJECT_CONTROL_TRACKED_REGISTRY_MISMATCH"):
                    mod.inspect_host(forged, e["repository"], sha, service,
                                     decision_reader=lambda *args: proof)
                git("update-index", "--assume-unchanged", "operations/master-internal-repositories.json")
                reg.write_text(reg.read_text()+"\n")
                self.assertEqual(git("status", "--porcelain"), "")
                with self.assertRaisesRegex(mod.AdmissionError, "PROJECT_CONTROL_TRACKED_REGISTRY_MISMATCH"):
                    mod.inspect_host(json.loads(reg.read_text()), e["repository"], sha, service,
                                     decision_reader=lambda *args: proof)
                git("update-index", "--no-assume-unchanged", "operations/master-internal-repositories.json")
                git("restore", "--", "operations/master-internal-repositories.json")
                reg.write_text(reg.read_text()+"\n")
                with self.assertRaisesRegex(mod.AdmissionError, "HOST_CHECKOUT_DIRTY"):
                    mod.inspect_host(json.loads(reg.read_text()), e["repository"], sha, service,
                                     decision_reader=lambda *args: proof)
                git("restore", "--", "operations/master-internal-repositories.json")
                proof["record"]["compose_digest"] = "a"*64
                with self.assertRaisesRegex(mod.AdmissionError, "COMPOSE_DIGEST_MISMATCH"):
                    mod.inspect_host(json.loads(reg.read_text()), e["repository"], sha, service,
                                     decision_reader=lambda *args: proof)

    def test_no_unregistered_service(self):
        with self.assertRaisesRegex(mod.AdmissionError,"SERVICE_NOT_REGISTERED"):
            mod.require_registered(registered(),"seigo-gace/debug-ai",SHA,"database")

    def test_no_path_escape(self):
        data=registered()
        data["repositories"][0]["server_project_path"]="/home/admin1/projects/../secret"
        with self.assertRaisesRegex(mod.AdmissionError,"HOST_REPOSITORY_PATH_DENIED"):
            mod.require_registered(data,"seigo-gace/debug-ai",SHA,"debug-ai")

    def test_no_unauthorized_delegation(self):
        data=registered()
        data["repositories"][0]["revoked"]=True
        with self.assertRaisesRegex(mod.AdmissionError,"DELEGATION_DISABLED"):
            mod.require_registered(data,"seigo-gace/debug-ai",SHA,"debug-ai")

    def test_deny_compose_path_injection(self):
        data=registered()
        data["repositories"][0]["runtime_target"]={**entry["runtime_target"],"compose_file":"../../unsafe.yaml"}
        with self.assertRaisesRegex(mod.AdmissionError,"COMPOSE_PATH_INVALID"):
            mod.require_registered(data,"seigo-gace/debug-ai",SHA,"debug-ai")

    def test_deny_registered_remote_mismatch(self):
        data=registered()
        data["repositories"][0]["remote"]="https://github.com/other/other.git"
        with self.assertRaisesRegex(mod.AdmissionError,"REGISTERED_REMOTE_INVALID"):
            mod.require_registered(data,"seigo-gace/debug-ai",SHA,"debug-ai")

    def test_deny_missing_registered_branches(self):
        data=registered()
        data["repositories"][0]["allowed_branches"]=[]
        with self.assertRaisesRegex(mod.AdmissionError,"REGISTERED_BRANCHES_INVALID"):
            mod.require_registered(data,"seigo-gace/debug-ai",SHA,"debug-ai")

    def test_reject_duplicate_registration(self):
        data=registered()
        data["repositories"].append(entry)
        with self.assertRaisesRegex(mod.AdmissionError,"REGISTERED_REPOSITORY_NOT_UNIQUE"):
            mod.require_registered(data,"seigo-gace/debug-ai",SHA,"debug-ai")


    def test_owner_registered_ordered_overrides(self):
        data = registered()
        runtime = data["repositories"][0]["runtime_target"] = dict(entry["runtime_target"])
        runtime["compose_overrides"] = [
            {"path": "/home/admin1/projects/debug-ai/first.yml", "sha256": "b"*64},
            {"path": "/home/admin1/projects/debug-ai/second.yml", "sha256": "c"*64}]
        result = mod.require_registered(data, "seigo-gace/debug-ai", SHA, "debug-ai")
        self.assertEqual(mod.compose_prefix(result)[-4:],
                         ["-f", runtime["compose_overrides"][0]["path"],
                          "-f", runtime["compose_overrides"][1]["path"]])
        runtime["compose_overrides"].append(runtime["compose_overrides"][0])
        with self.assertRaisesRegex(mod.AdmissionError, "COMPOSE_OVERRIDE_REGISTRY_INVALID"):
            mod.require_registered(data, "seigo-gace/debug-ai", SHA, "debug-ai")

    def test_worktree_requires_fixed_compose_project(self):
        data = registered()
        e = data["repositories"][0]
        e["server_project_path"] += "/.worktrees/release"
        runtime = e["runtime_target"] = dict(entry["runtime_target"])
        runtime["git_common_dir"] = "/home/admin1/projects/debug-ai/.git"
        with self.assertRaisesRegex(mod.AdmissionError, "WORKTREE_COMPOSE_PROJECT_REQUIRED"):
            mod.require_registered(data, "seigo-gace/debug-ai", SHA, "debug-ai")
        runtime["compose_project_name"] = "debug-ai"
        a = mod.require_registered(data, "seigo-gace/debug-ai", SHA, "debug-ai")
        self.assertIn("--project-name", mod.compose_prefix(a))
        runtime["compose_project_directory"] = "/home/admin1/projects/debug-ai"
        with self.assertRaisesRegex(mod.AdmissionError, "COMPOSE_PROJECT_DIRECTORY_MISMATCH"):
            mod.require_registered(data, "seigo-gace/debug-ai", SHA, "debug-ai")

    def test_worktree_requires_exact_registered_common_dir(self):
        import tempfile, subprocess
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            def git(*args):
                subprocess.run(["git", "-C", str(repo), *args], check=True,
                               capture_output=True)
            git("init")
            git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                "commit", "--allow-empty", "-m", "fixture")
            wt = repo / ".worktrees" / "release"
            git("worktree", "add", "-b", "release", str(wt))
            with self.assertRaisesRegex(mod.AdmissionError, "HOST_CHECKOUT_INVALID"):
                mod.verify_checkout_layout({"root": str(wt)})
            self.assertEqual(mod.verify_checkout_layout(
                {"root": str(wt), "git_common_dir": str(repo / ".git")}), wt)
            with self.assertRaises(mod.AdmissionError):
                mod.verify_checkout_layout({"root": str(wt), "git_common_dir": str(repo / "bad")})

    def test_override_bytes_and_symlink_rejected(self):
        import tempfile, hashlib
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = root / "compose.yml"
            base.write_text("base")
            override = root / "override.yml"
            override.write_text("override")
            config = {"root": str(root), "compose_file": base.name,
                      "compose_digest": hashlib.sha256(base.read_bytes()).hexdigest(),
                      "compose_overrides": [{"path": str(override),
                            "sha256": hashlib.sha256(override.read_bytes()).hexdigest()}]}
            mod.verify_compose_files(config)
            override.write_text("changed")
            with self.assertRaisesRegex(mod.AdmissionError, "COMPOSE_OVERRIDE_DIGEST_MISMATCH"):
                mod.verify_compose_files(config)
            override.unlink()
            override.symlink_to(base)
            with self.assertRaisesRegex(mod.AdmissionError, "COMPOSE_OVERRIDE_FILE_NOT_CANONICAL"):
                mod.verify_compose_files(config)

if __name__=="__main__": unittest.main()
