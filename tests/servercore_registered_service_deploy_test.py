import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

root = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(root))
spec = importlib.util.spec_from_file_location("service_deploy", root / "servercore_registered_service_deploy.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
SHA="a"*40
A={"root":"/home/admin1/projects/debug-ai","compose_file":"compose.yaml",
   "compose_digest":"a"*64,"service":"debug-ai","source_sha":SHA}
def cmd(args,timeout=120):
    if args[-2:] == ["config","--services"]: return "debug-ai\nsandbox-runner"
    if args[-3:] == ["ps","--quiet","debug-ai"]: return "a"*64
    if args[-3:] == ["--detach","--no-deps","--build"]: return ""
    if args[-1] == "a"*64 and "com.docker.compose.service" in " ".join(args): return "debug-ai"
    if args[-1] == "a"*64 and "{{.State.Status}}" in args: return "running"
    if args[-1] == "a"*64 and ".State.Health" in " ".join(args): return "healthy"
    return ""


class DeployTests(unittest.TestCase):
    def test_dry_run_never_mutates(self):
        with patch.object(m,"inspect_host",return_value=A),patch.object(m,"command",side_effect=cmd) as run:
            result=m.deploy({},"seigo-gace/debug-ai",SHA,"debug-ai")
        self.assertEqual(result["state"],"SERVICE_DEPLOY_PREFLIGHT_PASS")
        self.assertEqual(run.call_count,1)
        self.assertNotIn("up",run.call_args.args[0])

    def test_unregistered_service_denied(self):
        with patch.object(m,"inspect_host",side_effect=m.AdmissionError("SERVICE_NOT_REGISTERED")), \
             patch.object(m,"command") as run:
            with self.assertRaises(m.AdmissionError):m.deploy({},"seigo-gace/debug-ai",SHA,"postgres",apply=True)
            run.assert_not_called()

    def test_compose_absent_service_denied(self):
        with patch.object(m,"inspect_host",return_value=A),patch.object(m,"command",return_value="other"):
            with self.assertRaisesRegex(m.AdmissionError,"COMPOSE_SERVICE_MISMATCH"):
                m.deploy({},"seigo-gace/debug-ai",SHA,"debug-ai",apply=True)

    def test_runtime_service_must_match(self):
        def wrong(args,timeout=120):
            x=cmd(args,timeout)
            return "other" if "com.docker.compose.service" in " ".join(args) else x
        with patch.object(m,"inspect_host",return_value=A),patch.object(m,"command",side_effect=wrong):
            with self.assertRaisesRegex(m.AdmissionError,"SERVICE_RUNTIME_MISMATCH"):
                m.deploy({},"seigo-gace/debug-ai",SHA,"debug-ai",apply=True)

    def test_health_starting_is_polled_until_healthy(self):
        seen = [0]
        def warmup(args, timeout=120):
            if ".State.Health" in " ".join(args):
                seen[0] += 1
                return "starting" if seen[0] == 1 else "healthy"
            return cmd(args, timeout)
        with patch.object(m, "inspect_host", return_value=A), \
             patch.object(m, "command", side_effect=warmup), \
             patch.object(m.time, "sleep", return_value=None) as sleeper:
            out = m.deploy({}, "seigo-gace/debug-ai", SHA, "debug-ai", apply=True)
        self.assertEqual(out["health"], "healthy")
        self.assertEqual(out["state"], "SERVICE_DEPLOY_RUNTIME_RUNNING")
        self.assertEqual(seen[0], 2)
        sleeper.assert_called_once()

    def test_health_starting_forever_exhausts_bounded_timeout(self):
        def never_ready(args, timeout=120):
            return "starting" if ".State.Health" in " ".join(args) else cmd(args, timeout)
        with patch.object(m, "command", side_effect=never_ready):
            with self.assertRaisesRegex(m.AdmissionError, "SERVICE_HEALTH_NOT_READY"):
                m.wait_for_service_health("a" * 64, timeout_seconds=0)

    def test_health_check_detects_container_stopped(self):
        def stopped(args, timeout=120):
            return "exited" if "{{.State.Status}}" in args else cmd(args, timeout)
        with patch.object(m, "command", side_effect=stopped):
            with self.assertRaisesRegex(m.AdmissionError, "SERVICE_RUNTIME_MISMATCH"):
                m.wait_for_service_health("a" * 64, timeout_seconds=0)

    def test_runtime_success_evidence(self):
        with patch.object(m,"inspect_host",return_value=A),patch.object(m,"command",side_effect=cmd):
            out=m.deploy({},"seigo-gace/debug-ai",SHA,"debug-ai",apply=True)
        self.assertEqual(out["state"],"SERVICE_DEPLOY_RUNTIME_RUNNING")
        self.assertEqual(out["container_id"],"a"*64)


    def test_same_overrides_used_for_preflight_and_apply(self):
        registered = {**A, "compose_overrides": [
            {"path": "/home/admin1/projects/debug-ai/owner.yml", "sha256": "b"*64}]}
        with patch.object(m, "inspect_host", return_value=registered), \
             patch.object(m, "command", side_effect=cmd) as run:
            m.deploy({}, "seigo-gace/debug-ai", SHA, "debug-ai", apply=True)
        compose_calls = [c.args[0] for c in run.call_args_list if c.args[0][:2] == ["docker", "compose"]]
        self.assertEqual(len(compose_calls), 3)
        for call in compose_calls:
            self.assertIn("/home/admin1/projects/debug-ai/owner.yml", call)
            self.assertEqual(call.count("-f"), 2)

    def test_explicit_project_must_exist_before_any_mutation(self):
        a = {**A, "compose_project_name": "debug-ai"}
        with patch.object(m, "inspect_host", return_value=a), \
             patch.object(m, "command", side_effect=["debug-ai", ""]) as run:
            with self.assertRaisesRegex(m.AdmissionError, "EXISTING_COMPOSE_SERVICE_REQUIRED"):
                m.deploy({}, "seigo-gace/debug-ai", SHA, "debug-ai", apply=True)
        self.assertFalse(any("up" in c.args[0] for c in run.call_args_list))

    def test_control_first_placement_only_exact_approved_image(self):
        service = "server-core-project-control"
        image = "sha256:"+"b"*64
        a = {**A, "root": "/home/admin1/server-core", "compose_file": "docker-compose.project-control.yml",
             "compose_project_name": service, "service": service, "target_sha": SHA,
             "project_control": True, "allow_initial_placement": True, "approved_image_id": image,
             "owner_decision": {"decision_evidence": "https://example.invalid/test-only"}}
        def answer(args, timeout=120):
            if args[-2:] == ["config", "--services"]: return service+"\nserver-core-bounded-host"
            if args[-4:] == ["ps", "--all", "--quiet", service]: return ""
            if args[:2] == ["docker", "ps"]: return ""
            if args[:3] == ["docker", "image", "inspect"]:
                return SHA if "revision" in " ".join(args) else image
            raise AssertionError(args)
        with patch.object(m, "inspect_host", return_value=a), patch.object(m, "command", side_effect=answer) as run, patch.object(m,"verify_project_control_config"):
            result = m.deploy({}, "G-ACE-inc/server-core", SHA, service)
            self.assertEqual(result["placement"], "INITIAL")
            self.assertEqual(result["image_id"], image)
            self.assertFalse(any("up" in c.args[0] for c in run.call_args_list))
        with patch.object(m, "inspect_host", return_value={**a, "allow_initial_placement":False}), patch.object(m,"command",side_effect=answer):
            with self.assertRaisesRegex(m.AdmissionError,"EXISTING_COMPOSE_SERVICE_REQUIRED"):
                m.deploy({}, "G-ACE-inc/server-core", SHA, service)
        with patch.object(m,"inspect_host",return_value={**a,"approved_image_id":"sha256:"+"c"*64}), patch.object(m,"command",side_effect=answer), patch.object(m,"verify_project_control_config"):
            with self.assertRaisesRegex(m.AdmissionError,"SERVICE_IMAGE_SOURCE_MISMATCH"):
                m.deploy({}, "G-ACE-inc/server-core", SHA, service)
        with patch.object(m, "inspect_host", return_value=a), patch.object(m, "command", side_effect=answer) as run, patch.object(m, "verify_project_control_config"):
            with self.assertRaisesRegex(m.AdmissionError, "PROJECT_CONTROL_INITIAL_CONSUMPTION_REQUIRED"):
                m.deploy({}, "G-ACE-inc/server-core", SHA, service, apply=True)
            self.assertFalse(any("up" in c.args[0] for c in run.call_args_list))
        with patch.object(m, "inspect_host", return_value=a), patch.object(m, "command", side_effect=answer) as run, patch.object(m, "verify_project_control_config"):
            with self.assertRaisesRegex(m.AdmissionError, "PROJECT_CONTROL_INITIAL_CONSUMPTION_DENIED"):
                m.deploy({}, "G-ACE-inc/server-core", SHA, service, apply=True, initial_consumer=lambda decision: False)
            self.assertFalse(any("up" in c.args[0] for c in run.call_args_list))
        with patch.object(m, "command", side_effect=["", "d"*64]):
            with self.assertRaisesRegex(m.AdmissionError, "PROJECT_CONTROL_INITIAL_NAME_CONFLICT"):
                m.verify_existing_project(["docker","compose"],a,service)

    def test_control_initial_lost_response_only_recovers_exact_running_container(self):
        service="server-core-project-control"; image="sha256:"+"b"*64; container="c"*64
        a={**A,"root":"/home/admin1/server-core","compose_file":"docker-compose.project-control.yml",
           "compose_project_name":service,"service":service,"target_sha":SHA,
           "project_control":True,"allow_initial_placement":True,"approved_image_id":image,
           "owner_decision":{"decision_evidence":"https://example.invalid/test-only"}}
        from unittest.mock import Mock
        for scenario in ("exact","absent","wrong_image","changed_config"):
            with self.subTest(scenario=scenario):
                consumed=Mock(return_value=True); placed=[False]
                def answer(args,timeout=120):
                    if args[-2:]==["config","--services"]:return service
                    if args[:3]==["docker","image","inspect"]:return SHA if "revision" in " ".join(args) else image
                    if "up" in args:
                        placed[0]=True
                        raise m.AdmissionError("HOST_EXECUTION_FAILED")
                    if args[-3:]==["ps","--quiet",service]:return container
                    if "{{.State.Status}}" in args:return "running"
                    if any(".State.Health" in arg for arg in args):return "healthy"
                    if "{{.Image}}" in args:return "sha256:"+"d"*64 if scenario=="wrong_image" else image
                    if any("com.docker.compose.service" in arg for arg in args):return service
                    raise AssertionError(args)
                def existing(*args):
                    return container if placed[0] and scenario!="absent" else None
                def config(*args):
                    return ("changed",) if placed[0] and scenario=="changed_config" else ("exact",)
                with patch.object(m,"inspect_host",return_value=a),patch.object(m,"command",side_effect=answer) as run, \
                     patch.object(m,"verify_existing_project",side_effect=existing),patch.object(m,"verify_project_control_config",side_effect=config):
                    if scenario=="exact":
                        result=m.deploy({},"G-ACE-inc/server-core",SHA,service,apply=True,initial_consumer=consumed)
                        self.assertTrue(result["initial_placement_response_recovered"])
                        self.assertEqual(result["container_id"],container)
                        self.assertEqual(result["state"],"SERVICE_DEPLOY_RUNTIME_RUNNING")
                    else:
                        with self.assertRaises(m.AdmissionError):
                            m.deploy({},"G-ACE-inc/server-core",SHA,service,apply=True,initial_consumer=consumed)
                    consumed.assert_called_once_with(a["owner_decision"])
                    self.assertEqual(sum("up" in call.args[0] for call in run.call_args_list),1)

    def test_control_resolved_config_checks_mounts_network_and_no_public_ports(self):
        import json, os, tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve(); gh=root/"gh";gh.mkdir(); secret=root/"secret";secret.write_text("fixture")
            a={"target_sha":SHA, "configuration_refs":{"gh_config_dir":str(gh),"delivery_secret_file":str(secret)}}
            service={"container_name":"server-core-project-control","image":"server-core-project-control:hostsha-"+SHA,
                "user":f"{os.getuid()}:{os.getgid()}","read_only":True,
                "environment":{"GH_CONFIG_DIR":"/run/gh","GACE_PROJECT_CONTROL_DELIVERY_SECRET_FILE":"/run/secrets/project-control-delivery"},
                "networks":{"default":None,"gace-internal":None},
                "volumes":[{"type":"bind","source":str(gh),"target":"/run/gh","read_only":True},
                           {"type":"bind","source":str(secret),"target":"/run/secrets/project-control-delivery","read_only":True}]}
            config={"services":{"server-core-project-control":service},"networks":{"gace-internal":{"name":"gace-internal","external":True}}}
            with patch.object(m,"command",side_effect=[json.dumps(config),"gace-internal"]):
                m.verify_project_control_config(["docker","compose"],a)
            other=root/"other";other.write_text("other fixture")
            service["volumes"][1]["source"]=str(other)
            with patch.object(m,"command",return_value=json.dumps(config)):
                with self.assertRaisesRegex(m.AdmissionError,"PROJECT_CONTROL_CONFIG_REFERENCE_MISMATCH"):
                    m.verify_project_control_config(["docker","compose"],a)
            service["volumes"][1]["source"]=str(secret)
            service["ports"]=[{"published":"8788"}]
            with patch.object(m,"command",return_value=json.dumps(config)):
                with self.assertRaisesRegex(m.AdmissionError,"PROJECT_CONTROL_COMPOSE_TOPOLOGY_MISMATCH"):
                    m.verify_project_control_config(["docker","compose"],a)
            service.pop("ports");secret.unlink()
            with patch.object(m,"command",return_value=json.dumps(config)):
                with self.assertRaisesRegex(m.AdmissionError,"PROJECT_CONTROL_CONFIG_UNVERIFIED|PROJECT_CONTROL_MOUNT_UNAVAILABLE"):
                    m.verify_project_control_config(["docker","compose"],a)

    def test_existing_project_workdir_mismatch_blocks_apply(self):
        a = {**A, "compose_project_name": "debug-ai"}
        with patch.object(m, "inspect_host", return_value=a), \
             patch.object(m, "command", side_effect=["debug-ai", "a"*64,
                                                       "debug-ai|debug-ai|/different"]) as run:
            with self.assertRaisesRegex(m.AdmissionError, "EXISTING_COMPOSE_PROJECT_MISMATCH"):
                m.deploy({}, "seigo-gace/debug-ai", SHA, "debug-ai", apply=True)
        self.assertFalse(any("up" in c.args[0] for c in run.call_args_list))

    def test_changed_override_mapping_blocks_apply(self):
        after = {**A, "compose_overrides": [
            {"path": "/home/admin1/projects/debug-ai/other.yml", "sha256": "b"*64}]}
        with patch.object(m, "inspect_host", side_effect=[A, after]), \
             patch.object(m, "command", side_effect=cmd) as run:
            with self.assertRaisesRegex(m.AdmissionError, "COMPOSE_CHANGED_DURING_PREFLIGHT"):
                m.deploy({}, "seigo-gace/debug-ai", SHA, "debug-ai", apply=True)
        self.assertEqual(run.call_count, 1)

if __name__=="__main__":unittest.main()
