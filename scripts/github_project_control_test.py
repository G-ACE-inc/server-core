#!/usr/bin/env python3
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "github_project_control.py"
CONTRACT = ROOT / "operations" / "github-project-control.json"
ITEM_URL = "https://github.com/seigo-gace/asteria/issues/6"


MOCK_GH = r'''#!/usr/bin/env python3
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
state_path = Path(os.environ["MOCK_GH_STATE"])
log_path = Path(os.environ["MOCK_GH_LOG"])
item_url = os.environ["MOCK_ITEM_URL"]

def load_state():
    return json.loads(state_path.read_text()) if state_path.exists() else {}

def save_state(value):
    state_path.write_text(json.dumps(value))

def arg(name):
    prefix = name + "="
    return next((value[len(prefix):] for value in args if value.startswith(prefix)), None)

with log_path.open("a", encoding="utf-8") as fh:
    fh.write(json.dumps(args) + "\n")

if args[:2] == ["project", "view"]:
    print(json.dumps({"id":"PVT_kwHODOQFoM4BEJII","title":"G-ACE Development Platform"}))
    raise SystemExit(0)

if args[:2] == ["project", "item-list"]:
    if os.environ.get("MOCK_GH_ITEM_MISSING") == "1":
        print(json.dumps({"items":[]}))
    else:
        print(json.dumps({"items":[{"id":"PVTI_TEST","content":{"url":item_url}}]}))
    raise SystemExit(0)

if args[:2] == ["api", "graphql"]:
    query = arg("query") or ""
    if "fields(first: 100)" in query:
        if os.environ.get("MOCK_GH_FIELD_MISSING") == "1":
            nodes = []
        elif os.environ.get("MOCK_GH_FIELD_TYPE") == "single":
            options = [{"id":"OPT_SOURCE","name":"SOURCE_IN_PROGRESS"}]
            if os.environ.get("MOCK_GH_OPTION_MISSING") != "1":
                options.append({"id":"OPT_CI","name":"CI_PASS"})
            nodes = [
                {"__typename":"ProjectV2SingleSelectField","id":"PVTSSF_GATE","name":"Gate","options":options},
                {"__typename":"ProjectV2Field","id":"PVTF_WAVE","name":"Wave","dataType":"TEXT"},
                {"__typename":"ProjectV2Field","id":"PVTF_CHANGE_UNIT","name":"Change Unit","dataType":"TEXT"},
                {"__typename":"ProjectV2Field","id":"PVTF_MUTATION_OWNER","name":"Mutation Owner","dataType":"TEXT"},
            ]
        elif os.environ.get("MOCK_GH_FIELD_TYPE") == "unsupported":
            nodes = [{"__typename":"ProjectV2Field","id":"PVTF_GATE","name":"Gate","dataType":"NUMBER"}]
        else:
            nodes = [
                {"__typename":"ProjectV2Field","id":"PVTF_GATE","name":"Gate","dataType":"TEXT"},
                {"__typename":"ProjectV2Field","id":"PVTF_WAVE","name":"Wave","dataType":"TEXT"},
                {"__typename":"ProjectV2Field","id":"PVTF_CHANGE_UNIT","name":"Change Unit","dataType":"TEXT"},
                {"__typename":"ProjectV2Field","id":"PVTF_MUTATION_OWNER","name":"Mutation Owner","dataType":"TEXT"},
            ]
        print(json.dumps({"data":{"node":{"fields":{"nodes":nodes}}}}))
        raise SystemExit(0)

    if "updateProjectV2ItemFieldValue" in query:
        field_id = arg("field")
        encoded_value = arg("value")
        field_name = {
            "PVTF_GATE":"Gate",
            "PVTSSF_GATE":"Gate",
            "PVTF_WAVE":"Wave",
            "PVTF_CHANGE_UNIT":"Change Unit",
            "PVTF_MUTATION_OWNER":"Mutation Owner",
        }.get(field_id)
        if field_name is None:
            raise SystemExit(3)
        value = encoded_value
        if field_id == "PVTSSF_GATE":
            value = {"OPT_SOURCE":"SOURCE_IN_PROGRESS","OPT_CI":"CI_PASS"}.get(encoded_value)
            if value is None:
                raise SystemExit(4)
        if os.environ.get("MOCK_GH_NO_UPDATE") != "1":
            state = load_state()
            state[field_name] = value
            save_state(state)
        print(json.dumps({"data":{"updateProjectV2ItemFieldValue":{"projectV2Item":{"id":"PVTI_TEST"}}}}))
        raise SystemExit(0)

    if "fieldValueByName" in query:
        field = arg("field")
        value = load_state().get(field)
        if value is None:
            payload = None
        elif os.environ.get("MOCK_GH_FIELD_TYPE") == "single" and field == "Gate":
            payload = {"name": value}
        else:
            payload = {"text": value}
        print(json.dumps({"data":{"node":{"fieldValueByName":payload}}}))
        raise SystemExit(0)

raise SystemExit(2)
'''


class OwnerRuntimeBindingTest(unittest.TestCase):
    def test_project_readback_and_independent_capabilities(self):
        import github_project_control as control
        from unittest.mock import patch
        contract=json.loads(CONTRACT.read_text())
        entry={"owner_current":"https://github.com/G-ACE-inc/server-core/issues/445",
               "project_item":"PVTI_TEST","mutation_owner":"GPT_CHAT","change_unit":"CU445"}
        fields={"Mutation Owner":"GPT_CHAT","Change Unit":"CU445"}
        with patch.object(control,"verify_project_identity"), patch.object(control,"find_item_id",return_value="PVTI_TEST"), patch.object(control,"read_field_value",side_effect=lambda item,field,c:fields[field]), patch.object(control,"edit_field") as edit:
            current=control.read_registered_owner_project(entry,contract)
            self.assertTrue(control.registered_owner_current_matches(entry,current))
            fields["Change Unit"]="CU40"
            with self.assertRaisesRegex(control.ControlError,"OWNER_RUNTIME_PROJECT_OWNER_MISMATCH"):
                control.read_registered_owner_project(entry,contract)
            edit.assert_not_called()
        required=("store_authority_reader","route_authorizer","projection_authorizer","admission_original_reader",
                  "checkpoint_original_reader","work_receipt_reader","owner_host_source_reader","transfer_authorizer")
        readers={k:lambda *args:None for k in required}
        supplied={**readers,"owner_current":entry["owner_current"],"mutation_owner":"GPT_CHAT","change_unit":"CU445",
                  "manifest":{},"source_root":ROOT,"acceptance_verifiers":{"test":lambda *args:False}}
        got=control.bind_registered_owner_capabilities(entry,supplied)
        for key in required:
            self.assertIs(got[key],supplied[key])
            with self.assertRaisesRegex(control.ControlError,"OWNER_RUNTIME_CAPABILITIES_REQUIRED"):
                control.bind_registered_owner_capabilities(entry,{k:v for k,v in supplied.items() if k!=key})
        no_work={k:v for k,v in supplied.items() if k!="work_receipt_reader"}
        self.assertEqual(control.bind_registered_owner_capabilities(entry,no_work,registered_patch_reader=True),no_work)
        for key in required:
            if key=="work_receipt_reader": continue
            with self.assertRaisesRegex(control.ControlError,"OWNER_RUNTIME_CAPABILITIES_REQUIRED"):
                control.bind_registered_owner_capabilities(entry,{k:v for k,v in no_work.items() if k!=key},registered_patch_reader=True)
        with self.assertRaisesRegex(control.ControlError,"OWNER_RUNTIME_CAPABILITIES_REQUIRED"):
            control.bind_registered_owner_capabilities(entry,{**supplied,"work_receipt_reader":False},registered_patch_reader=True)
        with self.assertRaisesRegex(control.ControlError,"OWNER_RUNTIME_CAPABILITY_BINDING_MISMATCH"):
            control.bind_registered_owner_capabilities(entry,{**supplied,"change_unit":"CU40"})
        with self.assertRaisesRegex(control.ControlError,"OWNER_RUNTIME_CAPABILITY_BINDING_MISMATCH"):
            control.bind_registered_owner_capabilities(entry,{**supplied,"owner_original_reader":lambda *args:True})


class RunnerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.mock = self.dir / "gh"
        self.mock.write_text(MOCK_GH, encoding="utf-8")
        self.mock.chmod(0o755)
        self.state = self.dir / "state.json"
        self.log = self.dir / "gh.log"
        self.env = os.environ.copy()
        self.env.update({
            "GACE_PROJECT_CONTROL_GH_BIN": str(self.mock),
            "GACE_PROJECT_CONTROL_LOCK": str(self.dir / "control.lock"),
            "MOCK_GH_STATE": str(self.state),
            "MOCK_GH_LOG": str(self.log),
            "MOCK_ITEM_URL": ITEM_URL,
        })

    def tearDown(self):
        self.tmp.cleanup()

    def request(self, **overrides):
        value = {
            "schema": "gace.github-project-control/v1",
            "id": "gpc_" + "a" * 24,
            "actor": "seigo-gace",
            "operation": "set_field",
            "item_url": ITEM_URL,
            "field": "Gate",
            "value": "CI_PASS",
        }
        value.update(overrides)
        path = self.dir / "request.json"
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    def run_request(self, request, *extra):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--request", str(request), "--contract", str(CONTRACT), *extra],
            cwd=ROOT,
            env=self.env,
            text=True,
            capture_output=True,
            check=False,
        )

    def log_calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def test_mutates_only_bounded_field_and_exact_readback_passes(self):
        self.state.write_text(json.dumps({"Gate":"SOURCE_IN_PROGRESS"}), encoding="utf-8")
        result = self.run_request(self.request())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("RESULT=PASS", result.stdout)
        self.assertIn("MUTATION_PERFORMED=YES", result.stdout)
        self.assertIn("GH_CLI_CONTRACT=PASS", result.stdout)
        self.assertIn("READBACK=CI_PASS", result.stdout)
        calls = self.log_calls()
        mutations = [
            call for call in calls
            if call[:2] == ["api", "graphql"]
            and any("updateProjectV2ItemFieldValue" in arg for arg in call)
        ]
        self.assertEqual(len(mutations), 1)
        self.assertIn("field=PVTF_GATE", mutations[0])
        self.assertIn("value=CI_PASS", mutations[0])
        self.assertFalse(any(call[:2] == ["project", "item-edit"] for call in calls))

    def test_matching_value_is_idempotent_and_skips_mutation(self):
        self.state.write_text(json.dumps({"Gate":"CI_PASS"}), encoding="utf-8")
        result = self.run_request(self.request())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("MUTATION_PERFORMED=NO", result.stdout)
        self.assertFalse(any(
            call[:2] == ["api", "graphql"]
            and any("updateProjectV2ItemFieldValue" in arg for arg in call)
            for call in self.log_calls()
        ))

    def test_external_repository_and_unknown_field_fail_before_github(self):
        bad_url = self.run_request(self.request(item_url="https://github.com/other/repo/issues/1"), "--validate-only")
        self.assertNotEqual(bad_url.returncode, 0)
        self.assertIn("ERROR=REQUEST_ITEM_URL_NOT_ALLOWED", bad_url.stdout)
        bad_field = self.run_request(self.request(field="Status"), "--validate-only")
        self.assertNotEqual(bad_field.returncode, 0)
        self.assertIn("ERROR=REQUEST_FIELD_NOT_ALLOWED", bad_field.stdout)
        self.assertFalse(self.log.exists())

    def test_gate_value_is_bounded(self):
        result = self.run_request(self.request(value="ci pass"), "--validate-only")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ERROR=REQUEST_VALUE_NOT_ALLOWED", result.stdout)
        self.assertFalse(self.log.exists())

    def test_readback_mismatch_fails(self):
        self.state.write_text(json.dumps({"Gate":"SOURCE_IN_PROGRESS"}), encoding="utf-8")
        self.env["MOCK_GH_NO_UPDATE"] = "1"
        result = self.run_request(self.request())
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ERROR=PROJECT_FIELD_READBACK_MISMATCH", result.stdout)

    def test_missing_project_item_fails_closed(self):
        self.state.write_text(json.dumps({"Gate":"SOURCE_IN_PROGRESS"}), encoding="utf-8")
        self.env["MOCK_GH_ITEM_MISSING"] = "1"
        result = self.run_request(self.request())
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ERROR=PROJECT_ITEM_NOT_FOUND_OR_AMBIGUOUS", result.stdout)


    def test_unsupported_field_type_fails_before_mutation(self):
        self.state.write_text(json.dumps({"Gate":"SOURCE_IN_PROGRESS"}), encoding="utf-8")
        self.env["MOCK_GH_FIELD_TYPE"] = "unsupported"
        result = self.run_request(self.request())
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ERROR=PROJECT_FIELD_TYPE_UNSUPPORTED", result.stdout)
        self.assertFalse(any(
            call[:2] == ["api", "graphql"]
            and any("updateProjectV2ItemFieldValue" in arg for arg in call)
            for call in self.log_calls()
        ))

    def test_single_select_field_uses_option_id_and_exact_readback(self):
        self.state.write_text(json.dumps({"Gate":"SOURCE_IN_PROGRESS"}), encoding="utf-8")
        self.env["MOCK_GH_FIELD_TYPE"] = "single"
        result = self.run_request(self.request())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("RESULT=PASS", result.stdout)
        self.assertIn("READBACK=CI_PASS", result.stdout)
        mutations = [
            call for call in self.log_calls()
            if call[:2] == ["api", "graphql"]
            and any("updateProjectV2ItemFieldValue" in arg for arg in call)
        ]
        self.assertEqual(len(mutations), 1)
        self.assertIn("field=PVTSSF_GATE", mutations[0])
        self.assertIn("value=OPT_CI", mutations[0])

    def test_single_select_unknown_option_fails_closed(self):
        self.state.write_text(json.dumps({"Gate":"SOURCE_IN_PROGRESS"}), encoding="utf-8")
        self.env["MOCK_GH_FIELD_TYPE"] = "single"
        self.env["MOCK_GH_OPTION_MISSING"] = "1"
        result = self.run_request(self.request())
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ERROR=PROJECT_FIELD_OPTION_NOT_FOUND_OR_AMBIGUOUS", result.stdout)
        self.assertFalse(any(
            call[:2] == ["api", "graphql"]
            and any("updateProjectV2ItemFieldValue" in arg for arg in call)
            for call in self.log_calls()
        ))


if __name__ == "__main__":
    unittest.main()
