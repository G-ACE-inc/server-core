import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("deploy_bootstrap", SCRIPTS / "servercore_dev_job_host_bootstrap.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
HEAD = "a" * 40


def fake_git(dirty=False, branch="main", origin="https://github.com/G-ACE-inc/server-core.git", head=HEAD):
    def run(*args):
        if args[:2] == ("rev-parse", "--abbrev-ref"):
            return branch
        if args[:2] == ("remote", "get-url"):
            return origin
        if args[:1] == ("rev-parse",):
            return head
        if args[:1] == ("status",):
            return " M scripts/x.py" if dirty else ""
        raise AssertionError(args)
    return run


class BootstrapTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name).resolve() / "server-core"
        (root / ".git").mkdir(parents=True)
        (root / "scripts").mkdir()
        (root / "scripts/servercore_dev_job_socket.py").write_text("")
        run_dir = Path(self.tmp.name).resolve() / "run-gace"
        run_dir.mkdir()
        for name, value in (("ROOT", root), ("RUN_DIR", run_dir)):
            patcher = patch.object(m, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(m.os, "geteuid", return_value=1000)
        patcher.start()
        self.addCleanup(patcher.stop)

    def check(self, message, **kw):
        with patch.object(m, "git", side_effect=fake_git(**kw)):
            with self.assertRaisesRegex(m.AdmissionError, message):
                m.preflight(HEAD)

    def test_trusted_owner_entry_is_separate_from_service_install(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        owner = SimpleNamespace(ROOT=m.ROOT, run_owner_operation=Mock(return_value={"test": True}))
        control = object()
        payload = object()
        with patch.object(m, "preflight") as check, patch.object(m, "systemctl_user") as ctl:
            self.assertEqual(m.run_registered_owner_operation(HEAD, session="req_"+"a"*24,
                expected_sha="b"*40, owner_runtime=payload, owner_job=owner, project_control=control), {"test": True})
            check.assert_called_once_with(HEAD)
            ctl.assert_not_called()
            owner.run_owner_operation.assert_called_once_with(session="req_"+"a"*24,
                expected_sha="b"*40, owner_runtime=payload, owner_job=owner, project_control=control, root=m.ROOT)
        with patch.object(m, "preflight", side_effect=m.AdmissionError("SOURCE_HEAD_MISMATCH")):
            with self.assertRaisesRegex(m.AdmissionError, "SOURCE_HEAD_MISMATCH"):
                m.run_registered_owner_operation(HEAD, session="req_"+"a"*24,
                    expected_sha="b"*40, owner_runtime=payload, owner_job=owner, project_control=control)
        self.assertEqual(owner.run_owner_operation.call_count, 1)

    def test_owner_launcher_uses_registered_current_not_request_fields(self):
        from types import ModuleType, SimpleNamespace
        from unittest.mock import Mock
        import re
        owner = "https://github.com/G-ACE-inc/server-core/issues/445"
        session = "req_" + "a" * 24
        rev = "b" * 40
        entry = {"owner_current": owner, "project_item": "item"}
        project = {"item_id": "item"}
        current = {"issue_url": owner, "item_id": "item", "fields": {"Mutation Owner": "GPT_CHAT", "Change Unit": "CU445"}}
        (m.ROOT / "scripts/github_project_control.py").write_text("")
        (m.ROOT / "scripts/servercore_service_deploy_socket.py").write_text("")
        deploy_owner = SimpleNamespace(__file__=str(m.ROOT / "scripts/servercore_service_deploy_socket.py"))
        job = SimpleNamespace(__file__=str(m.ROOT / "scripts/servercore_dev_job_socket.py"), REQ_ID=re.compile(r"req_[a-f0-9]{24}"),
            load_policy=Mock(return_value={"registered_repositories": {"G-ACE-inc/server-core": {}}}),
            select_registered_checkout=Mock(return_value=entry),
            committed_text=Mock(return_value="{}"))
        control = SimpleNamespace(__file__=str(m.ROOT / "scripts/github_project_control.py"), read_registered_owner_project=Mock(return_value=project),
            registered_owner_current_matches=Mock(return_value=True))
        candidate = ModuleType("cu40_next_installed")
        candidate.run_registered_owner_operation = Mock()
        candidate.recover_current = Mock(return_value={"current": current})
        authorize = Mock(return_value=False)
        caps = {"store_authority_reader": Mock()}
        with patch.dict(sys.modules, {"servercore_dev_job_socket": job, "github_project_control": control,
                                     "servercore_service_deploy_socket":deploy_owner,
                                     "cu40_next_installed": candidate}), patch.object(m, "git", return_value=""), patch.object(m, "run_registered_owner_operation") as run:
            m.launch_registered_owner(HEAD, session=session, expected_sha=rev, candidate_module=candidate,
                                      argv=["status"], owner_admission=authorize, capabilities=caps)
            payload = run.call_args.kwargs["owner_runtime"]
            self.assertIs(payload["owner_admission"], authorize)
            self.assertIs(payload["capabilities"]["store_authority_reader"], caps["store_authority_reader"])
            self.assertIs(payload["capabilities"]["deploy_owner"], deploy_owner)
            self.assertNotIn("deploy_owner", caps)
            self.assertIs(payload["entry"], candidate.run_registered_owner_operation)
            self.assertEqual(payload["argv"], [])
            self.assertEqual(payload["owner_control"], {"operation": "native-cli", "args": ["status"]})
            self.assertEqual(payload["current_reader"](owner), current)
            candidate.recover_current.assert_called_once_with(owner, "GPT_CHAT", "CU445")
            job.select_registered_checkout.assert_called_once_with("G-ACE-inc/server-core", {},
                {"session": session, "expected_sha": rev}, job.load_policy.return_value)
            with self.assertRaisesRegex(m.AdmissionError, "OWNER_LAUNCH_CURRENT_MISMATCH"):
                payload["current_reader"]("other")
            control.registered_owner_current_matches.return_value = False
            with self.assertRaisesRegex(m.AdmissionError, "OWNER_LAUNCH_CURRENT_MISMATCH"):
                payload["current_reader"](owner)
            with self.assertRaisesRegex(m.AdmissionError, "OWNER_LAUNCH_CONTEXT_INVALID"):
                m.launch_registered_owner(HEAD, session=session, expected_sha=rev, candidate_module=object(),
                                          argv=["status"], owner_admission=authorize, capabilities=caps)
            self.assertEqual(run.call_count, 1)
            # A preloaded module from the candidate tree must not be run.
            path_before = list(sys.path)
            job.__file__ = str(m.ROOT / ".worktrees/cu445/scripts/servercore_dev_job_socket.py")
            with self.assertRaisesRegex(m.AdmissionError, "OWNER_RUNTIME_PROVIDER_SOURCE_UNVERIFIED"):
                m.launch_registered_owner(HEAD, session=session, expected_sha=rev, candidate_module=candidate,
                                          argv=["status"], owner_admission=authorize, capabilities=caps)
            self.assertEqual(run.call_count, 1)
            self.assertEqual(sys.path, path_before)

    def test_native_owner_exchange_uses_existing_admitted_launcher(self):
        from unittest.mock import Mock
        caps = {"store_authority_reader": Mock()}
        auth = Mock()
        module = object()
        command = {"action": "work", "stage": "CLAIM_BEFORE_WORK", "snapshot_revision": 7}
        with patch.object(m, "launch_registered_owner", return_value={"exit_code": 0}) as launch:
            self.assertEqual(m.exchange_registered_owner_work(HEAD, session="req_"+"a"*24,
                expected_sha="b"*40, candidate_module=module, owner_admission=auth, capabilities=caps,
                goal_identity="original", work_command=command), {"exit_code": 0})
            control = launch.call_args.kwargs["owner_control"]
            self.assertEqual(control, {"operation":"native-consumer-exchange", "goal_identity":"original",
                "cursor":None, "candidates":None, "work_command":command})
            self.assertIs(launch.call_args.kwargs["owner_admission"], auth)
            self.assertEqual(launch.call_args.kwargs["argv"], [])
            with self.assertRaisesRegex(m.AdmissionError, "COMMAND_CONFLICT"):
                m.exchange_registered_owner_work(HEAD, session="req_"+"a"*24, expected_sha="b"*40,
                    candidate_module=module, owner_admission=auth, capabilities=caps,
                    goal_identity="original", work_command=command, candidates={"work":{}})
            launch.assert_called_once()

    def test_native_consumer_continues_independent_work_without_repeating_unknown(self):
        from unittest.mock import Mock
        identity = {"operation_id":"next-original","goal_identity":"goal","action_digest":"digest"}
        host = {"action":"host","stage":"PREPARE_HOST_BEFORE_SEND","operation_id":"next-host",
                "candidate_identity":{**identity,"operation_id":"next-host"}}
        work = {"action":"work","stage":"EXECUTE_MAPPED_WORK","operation_id":"next-original",
                "candidate_identity":identity}
        def result(rev, rows):
            return {"exit_code":0,"result":{"goal_identity":"goal","snapshot_revision":rev,"phase":"ACTIVE",
                "native_work":{"goal_identity":"goal","snapshot_revision":rev,"progress_cursor":{"rev":rev},
                               "work":rows,"next_step":"EXECUTE_MAPPED_WORK"}}}
        opts = dict(session="req_"+"a"*24,expected_sha="b"*40,candidate_module=object(),
                    owner_admission=Mock(),capabilities={},goal_identity="goal")
        event = []
        progress = Mock(side_effect=lambda n:event.append(("progress",n["snapshot_revision"])))
        consume = Mock(side_effect=lambda batch:event.append(("work",batch[0]["operation_id"])) or {"work":{**identity,"result":{"actual":True}}})
        prepare = Mock(return_value=None)
        with patch.object(m,"exchange_registered_owner_work",side_effect=[result(7,[host,work]),result(8,[host,work])]) as exchange:
            out = m.consume_registered_owner_session(HEAD,**opts,consume_work=consume,progress_sink=progress,
                                                     prepare_source=prepare)
            self.assertEqual(out["result"]["snapshot_revision"],8)
            self.assertEqual(event,[("progress",7),("work","next-original"),("progress",8)])
            prepare.assert_called_once_with(host)
            consume.assert_called_once()
            self.assertEqual(exchange.call_count,2)
        prepare = Mock(return_value="exact source")
        with patch.object(m,"exchange_registered_owner_work",side_effect=[result(7,[host]),result(8,[])]) as exchange:
            m.consume_registered_owner_session(HEAD,**opts,consume_work=Mock(),progress_sink=Mock(),
                                               prepare_source=prepare)
            self.assertEqual(exchange.call_args.kwargs["work_command"],
                {"action":"host","stage":"PREPARE_HOST_BEFORE_SEND","snapshot_revision":7,
                 "candidate_identity":host["candidate_identity"],"source":"exact source"})
        with patch.object(m,"exchange_registered_owner_work",return_value=result(7,[work])) as exchange:
            with self.assertRaisesRegex(m.AdmissionError,"CANDIDATE_IDENTITY_INVALID"):
                m.consume_registered_owner_session(HEAD,**opts,consume_work=lambda _:{"work":{**identity,"operation_id":"wrong","result":{}}},
                                                   progress_sink=Mock())
            exchange.assert_called_once()


    def test_native_consumer_reconciles_saved_candidate_and_refills_after_lost_response(self):
        from unittest.mock import Mock
        from copy import deepcopy
        def packet(action, revision):
            return {"action":action,"stage":"RECONCILE_EXISTING_CANDIDATE",
                "snapshot_revision":revision,"candidate_identity":{"operation_id":"next-"+action,
                "goal_identity":"goal","action_digest":"digest-"+action}}
        identity={"operation_id":"next-new","goal_identity":"goal","action_digest":"digest-new"}
        work={"action":"new","stage":"EXECUTE_MAPPED_WORK","operation_id":"next-new","candidate_identity":identity}
        def result(rev, rows, pending, events=()):
            return {"exit_code":0,"result":{"goal_identity":"goal","snapshot_revision":rev,"phase":"ACTIVE",
                "native_work":{"goal_identity":"goal","snapshot_revision":rev,"progress_cursor":{"rev":rev},
                    "work":rows,"reconcile_candidates":pending,"returned_events":list(events),"next_step":"WAIT"}}}
        initial=result(7,[],[packet("first",7),packet("unknown",7)])
        recovered=result(8,[work],[packet("unknown",8)],[{"action":"first","kind":"OBSERVED"}])
        unchanged=result(8,[work],[packet("unknown",8)])
        final=result(9,[],[packet("unknown",9)],[{"action":"new","kind":"OBSERVED"}])
        opts=dict(session="req_"+"a"*24,expected_sha="b"*40,candidate_module=object(),
            owner_admission=Mock(),capabilities={},goal_identity="goal")
        delivered=[]
        progress=Mock(side_effect=lambda n:delivered.append(deepcopy(n)))
        def consume(batch):
            self.assertEqual(batch,[work])
            self.assertEqual(delivered[1]["returned_events"],[{"action":"first","kind":"OBSERVED"}])
            return {"new":{**identity,"result":{"actual":True}}}
        with patch.object(m,"exchange_registered_owner_work",side_effect=[initial,TimeoutError(),unchanged,final]) as exchange, \
                patch.object(m,"launch_registered_owner",return_value=recovered) as read:
            out=m.consume_registered_owner_session(HEAD,**opts,consume_work=consume,progress_sink=progress)
            self.assertEqual(out,final)
            self.assertEqual(exchange.call_args_list[1].kwargs["work_command"],packet("first",7))
            self.assertEqual(exchange.call_args_list[2].kwargs["work_command"],packet("unknown",8))
            self.assertEqual(exchange.call_args_list[3].kwargs["candidates"]["new"]["operation_id"],"next-new")
            self.assertEqual(exchange.call_count,4)
            read.assert_called_once()
            self.assertEqual(read.call_args.kwargs["argv"][-1],"status")
            self.assertEqual(read.call_args.kwargs["argv"][0],"--progress-cursor")
            self.assertEqual(delivered[-1]["reconcile_candidates"],[packet("unknown",9)])
        bad=deepcopy(initial)
        bad["result"]["native_work"]["reconcile_candidates"][0]["candidate_identity"]["goal_identity"]="other"
        with patch.object(m,"exchange_registered_owner_work",return_value=bad) as exchange:
            with self.assertRaisesRegex(m.AdmissionError,"OWNER_NATIVE_RECONCILE_PACKET_INVALID"):
                m.consume_registered_owner_session(HEAD,**opts,consume_work=Mock(),progress_sink=Mock())
            exchange.assert_called_once()


    def test_native_consumer_recovers_stale_claim_and_lost_submission_without_replay(self):
        from unittest.mock import Mock
        def claim(rev):
            return {"action":"a","stage":"CLAIM_BEFORE_WORK","operation_id":None}
        def work(name):
            ident={"operation_id":"next-"+name,"goal_identity":"goal","action_digest":"digest-"+name}
            return {"action":name,"stage":"EXECUTE_MAPPED_WORK","operation_id":ident["operation_id"],
                    "candidate_identity":ident}
        def result(rev, rows):
            return {"exit_code":0,"result":{"goal_identity":"goal","snapshot_revision":rev,"phase":"ACTIVE",
                "native_work":{"goal_identity":"goal","snapshot_revision":rev,"progress_cursor":{"rev":rev},
                "work":rows,"next_step":"WAIT"}}}
        opts=dict(session="req_"+"a"*24,expected_sha="b"*40,candidate_module=object(),
            owner_admission=Mock(),capabilities={},goal_identity="goal")
        stale={"exit_code":1,"result":{"operation":"resume-existing","error":"NATIVE_CONSUMER_COMMAND_STALE","verified_complete":False}}
        a,b=work("a"),work("b")
        final=result(11,[])
        consumer=Mock(side_effect=lambda batch:{w["action"]:{**w["candidate_identity"],"result":{"original":True}} for w in batch})
        progress=Mock()
        with patch.object(m,"exchange_registered_owner_work",side_effect=[
                result(7,[claim(7)]),stale,result(9,[a]),TimeoutError(),final]) as exchange, \
                patch.object(m,"launch_registered_owner",side_effect=[result(8,[claim(8)]),result(10,[b])]) as read:
            out=m.consume_registered_owner_session(HEAD,**opts,consume_work=consumer,progress_sink=progress)
            self.assertEqual(out,final)
            self.assertEqual(exchange.call_count,5)
            self.assertEqual(exchange.call_args_list[1].kwargs["work_command"]["snapshot_revision"],7)
            self.assertEqual(exchange.call_args_list[2].kwargs["work_command"]["snapshot_revision"],8)
            self.assertEqual(list(exchange.call_args_list[3].kwargs["candidates"]),["a"])
            self.assertEqual(list(exchange.call_args_list[4].kwargs["candidates"]),["b"])
            self.assertEqual(consumer.call_count,2)
            self.assertEqual(read.call_count,2)
            self.assertTrue(all(c.kwargs["argv"][-1]=="status" for c in read.call_args_list))
            self.assertEqual([c.args[0]["snapshot_revision"] for c in progress.call_args_list],[7,8,9,10,11])
        for rejection in (
            {"exit_code":1,"result":{"operation":"submit-current","error":"STALE_REVISION","verified_complete":False}},
            {"exit_code":1,"result":{"operation":"claim-gpt","error":"OWNER_RUNTIME_ADMISSION_DENIED","verified_complete":False}},
            {"exit_code":1,"result":{"operation":"claim-gpt","error":"STALE_REVISION","verified_complete":False,"unverified":True}},
        ):
            with patch.object(m,"exchange_registered_owner_work",side_effect=[result(7,[claim(7)]),rejection]) as exchange, \
                    patch.object(m,"launch_registered_owner") as read:
                self.assertEqual(m.consume_registered_owner_session(HEAD,**opts,consume_work=Mock(),progress_sink=Mock()),rejection)
                self.assertEqual(exchange.call_count,2)
                read.assert_not_called()

    def test_native_consumer_projection_recovery_uses_status_then_clean_resume(self):
        from unittest.mock import Mock
        owner="https://github.com/G-ACE-inc/server-core/issues/445"
        def status(rev,phase="ACTIVE",goal="goal"):
            return {"exit_code":0,"result":{"goal_identity":goal,"owner_current":owner,
                "snapshot_revision":rev,"phase":phase,"pending_actions":{},
                "native_work":{"goal_identity":goal,"snapshot_revision":rev,
                    "progress_cursor":{"rev":rev},"work":[],"next_step":"WAIT"}}}
        rejection={"exit_code":1,"result":{"operation":"resume-existing","error":"CURRENT_PROJECTION_UNRESOLVED",
            "owner_current":owner,"snapshot_revision":7,"pending_actions":{},"phase":"ACTIVE",
            "local_operation_applied":True,"verified_complete":False,"refresh_before_retry":True}}
        opts=dict(session="req_"+"a"*24,expected_sha="b"*40,candidate_module=object(),
                  owner_admission=Mock(),capabilities={},goal_identity="goal")
        for readback,expected_calls in ((status(7),2),(status(6),1),(status(8,goal="other"),1),
                                        (status(8,phase="MASTER_PAUSED"),1)):
            consumer=Mock()
            with patch.object(m,"exchange_registered_owner_work",side_effect=[rejection,status(8,phase="MASTER_PAUSED")]) as exchange, \
                    patch.object(m,"launch_registered_owner",return_value=readback) as read:
                result=m.consume_registered_owner_session(HEAD,**opts,consume_work=consumer,progress_sink=Mock())
                self.assertEqual(exchange.call_count,expected_calls)
                read.assert_called_once()
                self.assertEqual(read.call_args.kwargs["argv"][-1],"status")
                consumer.assert_not_called()
                if expected_calls==2:
                    self.assertNotIn("work_command",exchange.call_args.kwargs)
                    self.assertNotIn("candidates",exchange.call_args.kwargs)
                    self.assertEqual(result["result"]["snapshot_revision"],8)
                elif readback["result"]["phase"]=="ACTIVE":
                    self.assertEqual(result,rejection)

    def test_native_consumer_delivers_trial_original_before_candidate_and_keeps_failed_attempt(self):
        import hashlib
        import json
        from unittest.mock import Mock
        identity = {"operation_id":"next-original","goal_identity":"goal","action_digest":"digest"}
        trial = {"pair_id":"pair","engine":"next","condition":{"scope":"same"},
                 "required_requirements":["A01"]}
        work = {"action":"work","stage":"EXECUTE_MAPPED_WORK","operation_id":"next-original",
                "candidate_identity":identity,"owner_trial":trial}
        def result(rev, rows):
            return {"exit_code":0,"result":{"goal_identity":"goal","snapshot_revision":rev,"phase":"ACTIVE",
                "native_work":{"goal_identity":"goal","snapshot_revision":rev,"progress_cursor":{"rev":rev},
                               "work":rows,"next_step":"EXECUTE_MAPPED_WORK"}}}
        raw = json.dumps({**trial,"run_identity":"next-original","result":"CENSORED",
                          "elapsed_seconds":1.25,"cost":None}, indent=2)
        candidate = {"work":{**identity,"result":{"actual":True}}}
        order = []
        def exchange(**kwargs):
            order.append(("exchange",kwargs.get("candidates")))
            return result(7,[work]) if len(order)==1 else result(8,[])
        def progress(native):
            if "comparison_trial_originals" in native:
                order.append(("original",native["comparison_trial_originals"]))
            else:
                order.append(("progress",native["snapshot_revision"]))
        opts = dict(session="req_"+"a"*24,expected_sha="b"*40,candidate_module=object(),
                    owner_admission=Mock(),capabilities={},goal_identity="goal",progress_sink=progress)
        with patch.object(m,"exchange_registered_owner_work",side_effect=lambda *a,**kw:exchange(**kw)) as call:
            out = m.consume_registered_owner_session(HEAD,**opts,consume_work=lambda _:
                {"candidates":candidate,"comparison_originals":{"work":raw}})
            self.assertEqual(out["result"]["snapshot_revision"],8)
            self.assertEqual([x[0] for x in order],["exchange","progress","original","exchange","progress"])
            self.assertEqual(order[2][1],[{"action":"work","operation_id":"next-original",
                "goal_identity":"goal","action_digest":"digest","original_json":raw,
                "sha256":hashlib.sha256(raw.encode()).hexdigest()}])
            self.assertEqual(call.call_args.kwargs["candidates"],candidate)
        # A failed/censored original without a positive candidate is retained,
        # without a submit or repeated execution.
        order.clear()
        with patch.object(m,"exchange_registered_owner_work",return_value=result(7,[work])) as call:
            m.consume_registered_owner_session(HEAD,**opts,consume_work=lambda _:
                {"candidates":{},"comparison_originals":{"work":raw}})
            self.assertEqual([x[0] for x in order],["progress","original"])
            call.assert_called_once()
        for invalid in (raw.replace("next-original","other"),raw.replace('"CENSORED"','NaN')):
            with patch.object(m,"exchange_registered_owner_work",return_value=result(7,[work])) as call:
                with self.assertRaisesRegex(m.AdmissionError,"OWNER_TRIAL_ORIGINAL"):
                    m.consume_registered_owner_session(HEAD,**opts,consume_work=lambda _:
                        {"candidates":candidate,"comparison_originals":{"work":invalid}})
                call.assert_called_once()


    def test_consumer_replans_and_refills_through_same_exchange(self):
        from unittest.mock import Mock
        identity={"operation_id":"next-original","goal_identity":"goal","action_digest":"digest"}
        review={"operation":"replan","expected_revision":7,"goal_identity":"goal","inputs":{"missing_requirements":["T19"]}}
        proposal={"add_actions":{"work":{}},"retire_actions":[],"reason":"connect","evidence":"review"}
        work={"action":"work","stage":"EXECUTE_MAPPED_WORK","operation_id":"next-original","candidate_identity":identity}
        def result(rev,rows,step,review=None):
            return {"exit_code":0,"result":{"goal_identity":"goal","snapshot_revision":rev,"phase":"ACTIVE",
                "native_work":{"goal_identity":"goal","snapshot_revision":rev,"progress_cursor":{"rev":rev},
                               "work":rows,"next_step":step,"continuation_review":review}}}
        first=result(7,[],"CONTINUATION_REVIEW_REQUIRED",{"gpt_review_packet":review})
        second=result(8,[work],"EXECUTE_MAPPED_WORK")
        third=result(9,[],"WAIT")
        candidates={"work":{**identity,"result":{"actual":True}}}
        opts=dict(session="req_"+"a"*24,expected_sha="b"*40,candidate_module=object(),
                  owner_admission=Mock(),capabilities={},goal_identity="goal",progress_sink=Mock())
        consume=Mock(side_effect=[proposal,candidates])
        with patch.object(m,"exchange_registered_owner_work",side_effect=[first,second,third]) as exchange:
            out=m.consume_registered_owner_session(HEAD,**opts,consume_work=consume)
            self.assertEqual(out,third)
            self.assertEqual(consume.call_args_list[0].args[0],[review])
            self.assertEqual(consume.call_args_list[1].args[0],[work])
            self.assertEqual(exchange.call_args_list[1].kwargs["work_command"],
                {"operation":"replan","expected_revision":7,"goal_identity":"goal","proposal":proposal})
            self.assertEqual(exchange.call_args_list[2].kwargs["candidates"],candidates)
        consume=Mock(return_value=proposal)
        with patch.object(m,"exchange_registered_owner_work",return_value=first) as exchange:
            self.assertEqual(m.consume_registered_owner_session(HEAD,**opts,consume_work=consume),first)
            consume.assert_called_once()
            self.assertEqual(exchange.call_count,2)

    def test_owner_producer_continues_same_goal_and_preserves_authorization(self):
        from unittest.mock import Mock
        control = {"operation":"bind-owner-native-work","expected_revision":7}
        opts = dict(session="req_"+"a"*24, expected_sha="b"*40, candidate_module=object(),
                    owner_admission=Mock(), capabilities={}, goal_identity="original",
                    owner_control=control, consume_work=Mock(), progress_sink=Mock())
        before = {"exit_code":0,"result":{"goal_identity":"original","snapshot_revision":7,"phase":"ACTIVE"}}
        native = {"goal_identity":"original","snapshot_revision":8,"progress_cursor":{"rev":8},
                  "work":[{"action":"next"}],"next_step":"EXECUTE_MAPPED_WORK"}
        result = {"status":{"goal_identity":"original","snapshot_revision":8,"phase":"ACTIVE","native_work":native},
                  "projection":{"actual":True}}
        with patch.object(m,"launch_registered_owner",side_effect=[before,result]) as launch, \
                patch.object(m,"consume_registered_owner_session",return_value={"actual":"delivery"}) as consume:
            out = m.continue_registered_owner_producer(HEAD,**opts)
            self.assertEqual(out,{"owner_result":result,"native_delivery":{"actual":"delivery"}})
            self.assertEqual(launch.call_count,2)
            self.assertEqual(launch.call_args_list[0].kwargs["argv"],["status"])
            self.assertIs(launch.call_args.kwargs["owner_control"],control)
            self.assertEqual(consume.call_args.kwargs["cursor"],native["progress_cursor"])
            self.assertIs(consume.call_args.kwargs["owner_admission"],opts["owner_admission"])
            opts["progress_sink"].assert_called_once_with(native)
        review_native={**native,"work":[],"next_step":"CONTINUATION_REVIEW_REQUIRED",
            "continuation_review":{"gpt_review_packet":{"operation":"replan","expected_revision":8,"goal_identity":"original"}}}
        review_result={**result,"status":{**result["status"],"native_work":review_native}}
        with patch.object(m,"launch_registered_owner",side_effect=[before,review_result]), \
                patch.object(m,"consume_registered_owner_session",return_value={"actual":"review delivery"}) as consume:
            self.assertEqual(m.continue_registered_owner_producer(HEAD,**opts)["native_delivery"],{"actual":"review delivery"})
            consume.assert_called_once()
        with patch.object(m,"launch_registered_owner",return_value=before) as launch:
            with self.assertRaisesRegex(m.AdmissionError,"CURRENT_MISMATCH"):
                m.continue_registered_owner_producer(HEAD,**{**opts,"goal_identity":"wrong"})
            launch.assert_called_once()
        with patch.object(m,"launch_registered_owner") as launch:
            with self.assertRaisesRegex(m.AdmissionError,"CONTROL_INVALID"):
                m.continue_registered_owner_producer(HEAD,**{**opts,"owner_control":{"operation":"restore-fenced","expected_revision":7}})
            launch.assert_not_called()
        for stopped in ({**result,"projection":None},
                        {**result,"status":{**result["status"],"phase":"PAUSED"}},
                        {**result,"status":{**result["status"],"native_work":{**native,"work":[],"next_step":"WAIT"}}}):
            with patch.object(m,"launch_registered_owner",side_effect=[before,stopped]), \
                    patch.object(m,"consume_registered_owner_session") as consume:
                self.assertIsNone(m.continue_registered_owner_producer(HEAD,**opts)["native_delivery"])
                consume.assert_not_called()


    def test_both_host_producer_supplies_exact_mapped_source_during_initial_advance(self):
        from copy import deepcopy
        from hashlib import sha256
        from unittest.mock import Mock
        parent = "both-hosts"
        source_reader = Mock(return_value="previous original")
        specs = {target: {"draft": {"chat_decision_checkpoint": {"remaining_actions": [parent]}},
                          "language": "python", "source": "print(" + repr(target) + ")",
                          "source_ref": sha256(target.encode()).hexdigest()}
                 for target in ("gserver", "contabo")}
        control = {"operation": "bind-owner-delivery-hosts", "expected_revision": 7,
                   "action_name": parent, "host_specs": specs}
        options = dict(session="req_"+"a"*24, expected_sha="b"*40, candidate_module=object(),
                       owner_admission=Mock(), capabilities={"owner_host_source_reader": source_reader},
                       goal_identity="original", owner_control=control)
        before = {"exit_code": 0, "result": {"goal_identity": "original", "snapshot_revision": 7, "phase": "ACTIVE"}}
        native = {"goal_identity": "original", "snapshot_revision": 8, "progress_cursor": {"rev": 8}, "work": []}
        result = {"status": {"goal_identity": "original", "snapshot_revision": 8, "phase": "ACTIVE", "native_work": native},
                  "projection": {"actual": True}}
        def launch(*args, **kw):
            read = kw["capabilities"]["owner_host_source_reader"]
            if kw.get("argv") == ["status"]:
                self.assertIs(read, source_reader)
                return before
            for target, spec in specs.items():
                name = parent + "-actual-" + target
                draft = deepcopy(spec["draft"])
                draft["chat_decision_checkpoint"]["remaining_actions"] = [name]
                action = {"owner_delivery_parent": {"action": parent, "kind": "both-hosts", "target": target},
                          "source_revision": options["expected_sha"], "owner_host_source_ref": spec["source_ref"],
                          "host_request": {"language": spec["language"], "draft": draft,
                                           "source_sha256": sha256(spec["source"].encode()).hexdigest()}}
                intent = {"action": name, "id": "next-original", "binding": {"id": "next-original", "goal_identity": "original"}}
                self.assertEqual(read(action, intent, 10), spec["source"])
                for bad in ({**action, "source_revision": "c"*40}, {**action, "owner_host_source_ref": "c"*64},
                            {**action, "host_request": {**action["host_request"], "source_sha256": "c"*64}}):
                    with self.assertRaisesRegex(ValueError, "SOURCE_MISMATCH"):
                        read(bad, intent, 10)
                with self.assertRaisesRegex(ValueError, "SOURCE_MISMATCH"):
                    read(action, {**intent, "action": "other"}, 10)
            self.assertEqual(read({}, {}, 10), "previous original")
            return result
        with patch.object(m, "launch_registered_owner", side_effect=launch) as run:
            self.assertEqual(m.continue_registered_owner_producer(HEAD, **options)["owner_result"], result)
            self.assertEqual(run.call_count, 2)
        source_reader.assert_called_once_with({}, {}, 10)
        self.assertIs(options["capabilities"]["owner_host_source_reader"], source_reader)
        with patch.object(m, "launch_registered_owner", return_value=before) as run:
            with self.assertRaisesRegex(m.AdmissionError, "CAPABILITIES_REQUIRED"):
                m.continue_registered_owner_producer(HEAD, **{**options, "capabilities": {}})
            run.assert_called_once()

    def test_single_host_producer_supplies_original_only_to_exact_replacement(self):
        from copy import deepcopy
        from hashlib import sha256
        from unittest.mock import Mock
        import json
        parent = "runner"
        source_reader = Mock(return_value="older original")
        control = {"operation": "bind-owner-host-effect", "expected_revision": 7,
                   "action_name": parent, "verification_name": "verify", "source_revision": "b"*40,
                   "draft": {"chat_decision_checkpoint": {"remaining_actions": [parent]}},
                   "language": "bash", "source": "printf existing", "source_ref": "d"*64}
        options = dict(session="req_"+"a"*24, expected_sha="b"*40, candidate_module=object(),
                       owner_admission=Mock(), capabilities={"owner_host_source_reader": source_reader},
                       goal_identity="original", owner_control=control)
        before = {"exit_code": 0, "result": {"goal_identity": "original", "snapshot_revision": 7, "phase": "ACTIVE"}}
        native = {"goal_identity": "original", "snapshot_revision": 8, "progress_cursor": {"rev": 8}, "work": []}
        result = {"status": {"goal_identity": "original", "snapshot_revision": 8, "phase": "ACTIVE", "native_work": native},
                  "projection": {"actual": True}}
        action = {"source_revision": options["expected_sha"], "owner_host_source_ref": control["source_ref"],
                  "host_request": {"draft": deepcopy(control["draft"]), "language": control["language"],
                                   "source_sha256": sha256(control["source"].encode()).hexdigest()}}
        suffix = sha256(json.dumps(action, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()[:12]
        name = parent + "-host-" + suffix
        action["host_request"]["draft"]["chat_decision_checkpoint"]["remaining_actions"] = [name]
        intent = {"action": name, "id": "next-original", "binding": {"id": "next-original", "goal_identity": "original"}}
        def launch(*args, **kw):
            read = kw["capabilities"]["owner_host_source_reader"]
            if kw.get("argv") == ["status"]:
                self.assertIs(read, source_reader)
                return before
            self.assertEqual(read(action, intent, 10), control["source"])
            with self.assertRaisesRegex(ValueError, "SOURCE_MISMATCH"):
                read(action, {**intent, "action": parent+"-host-"+"0"*12}, 10)
            with self.assertRaisesRegex(ValueError, "SOURCE_MISMATCH"):
                read({**action, "owner_host_source_ref": "f"*64}, intent, 10)
            self.assertEqual(read({}, {"action": "other-host-original"}, 10), "older original")
            return result
        with patch.object(m, "launch_registered_owner", side_effect=launch) as run:
            self.assertEqual(m.continue_registered_owner_producer(HEAD, **options)["owner_result"], result)
            self.assertEqual(run.call_count, 2)
        source_reader.assert_called_once_with({}, {"action": "other-host-original"}, 10)

    def test_interactive_producer_returns_exact_next_packet_without_tool_callback(self):
        from unittest.mock import Mock
        control = {"operation":"bind-owner-native-work","expected_revision":7}
        opts = dict(session="req_"+"a"*24, expected_sha="b"*40, candidate_module=object(),
                    owner_admission=Mock(), capabilities={}, goal_identity="original",owner_control=control)
        before = {"exit_code":0,"result":{"goal_identity":"original","snapshot_revision":7,"phase":"ACTIVE"}}
        native = {"goal_identity":"original","snapshot_revision":8,"progress_cursor":{"rev":8},
                  "work":[{"action":"next","operation_id":"original-operation"}],"next_step":"EXECUTE_MAPPED_WORK"}
        result = {"status":{"goal_identity":"original","snapshot_revision":8,"phase":"ACTIVE","native_work":native},
                  "projection":{"actual":True}}
        with patch.object(m,"launch_registered_owner",side_effect=[before,result]) as launch, \
                patch.object(m,"consume_registered_owner_session") as consume:
            out=m.continue_registered_owner_producer(HEAD,**opts)
            self.assertEqual(out,{"owner_result":result,"native_delivery":None})
            self.assertEqual(launch.call_count,2)
            consume.assert_not_called()
        with patch.object(m,"launch_registered_owner") as launch:
            with self.assertRaisesRegex(m.AdmissionError,"CAPABILITIES_REQUIRED"):
                m.continue_registered_owner_producer(HEAD,**opts,prepare_source=Mock())
            launch.assert_not_called()

    def test_existing_bootstrap_cli_proposal_is_read_only(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from contextlib import redirect_stdout
        import io, json
        (m.ROOT / "scripts/github_project_control.py").write_text("")
        job = SimpleNamespace(__file__=str(m.ROOT / "scripts/servercore_dev_job_socket.py"),
            JobError=ValueError, propose_cu445_checkout=Mock(return_value={"proposal_only":True,
                "registry_written":False,"dispatch_authorized":False}))
        control = SimpleNamespace(__file__=str(m.ROOT / "scripts/github_project_control.py"),ControlError=RuntimeError)
        out=io.StringIO()
        with patch.dict(sys.modules,{"servercore_dev_job_socket":job,"github_project_control":control}), \
                patch.object(m,"git",return_value=""),patch.object(m,"preflight") as pre, \
                patch.object(m,"install") as install,redirect_stdout(out):
            rc=m.main(["--expected-head",HEAD,"--proposal-candidate","b"*40,
                       "--proposal-session","req_"+"c"*24])
            self.assertEqual(rc,0)
            self.assertEqual(json.loads(out.getvalue())["state"],"CU445_REGISTRATION_PROPOSAL_ONLY")
            pre.assert_called_once_with(HEAD)
            install.assert_not_called()
            job.propose_cu445_checkout.assert_called_once_with(expected_sha="b"*40,
                sessions=["req_"+"c"*24],project_control=control,root=m.ROOT)
            with self.assertRaises(SystemExit):
                m.main(["--expected-head",HEAD,"--proposal-candidate","b"*40])
            job.propose_cu445_checkout.assert_called_once()

    def test_existing_consumer_delivers_nested_prepare_then_advances(self):
        from unittest.mock import Mock
        identity={"operation_id":"next-host","goal_identity":"goal","action_digest":"digest"}
        host={"action":"host","stage":"PREPARE_HOST_BEFORE_SEND","operation_id":"next-host",
              "candidate_identity":identity}
        def status(rev, work):
            return {"goal_identity":"goal","snapshot_revision":rev,"phase":"ACTIVE",
                    "native_work":{"goal_identity":"goal","snapshot_revision":rev,
                                   "progress_cursor":{"rev":rev},"work":work,"next_step":"EXECUTE_MAPPED_WORK"}}
        instruction={"request_id":"req_"+"a"*24,"dispatch_authorized":False}
        prepared={"exit_code":0,"result":{"status":status(8,[{**host,"stage":"ADVANCE_AUTHORIZED_HOST"}]),
                   "prepared_host":{"request_id":instruction["request_id"]},
                   "prepared_host_instruction":instruction}}
        options=dict(session="req_"+"b"*24,expected_sha="c"*40,candidate_module=object(),
                     owner_admission=Mock(),capabilities={},goal_identity="goal",consume_work=Mock(),
                     progress_sink=Mock(),prepare_source=lambda _:"exact source")
        with patch.object(m,"exchange_registered_owner_work",side_effect=[
                {"exit_code":0,"result":status(7,[host])},prepared,
                {"exit_code":0,"result":status(9,[])}]) as exchange:
            out=m.consume_registered_owner_session(HEAD,**options)
            self.assertEqual(out["result"]["snapshot_revision"],9)
            self.assertEqual(options["progress_sink"].call_args_list[1].args[0]["prepared_host_instruction"],instruction)
            self.assertEqual(exchange.call_args.kwargs["work_command"]["stage"],"ADVANCE_AUTHORIZED_HOST")
            self.assertEqual(exchange.call_count,3)
            options["consume_work"].assert_not_called()


    def test_existing_maintenance_entry_dispatches_native_and_producer_without_socket(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        args = ["--expected-head", HEAD, "--owner-run"]
        context = SimpleNamespace(goal_identity="original", cursor={"revision": 7})
        bound = {"session": "req_"+"a"*24, "expected_sha": "b"*40,
                 "candidate_module": object(), "owner_admission": Mock(), "capabilities": {}}
        result = {"exit_code": 0, "result": {"goal_identity": "original"}}
        sink = Mock()
        with patch.object(m, "compose_registered_owner", return_value=bound), \
                patch.object(m, "exchange_registered_owner_work", return_value=result) as exchange, \
                patch.object(m, "consume_registered_owner_session", return_value=result) as consume, \
                patch.object(m, "continue_registered_owner_producer", return_value={"owner_result": result}) as producer, \
                patch.object(m, "launch_registered_owner", return_value=result) as launch, \
                patch.object(m, "install") as install:
            self.assertEqual(m.main(args, owner_context=context, result_sink=sink), 0)
            exchange.assert_called_once_with(HEAD, **bound, goal_identity="original", cursor=context.cursor,
                                             candidates=None, work_command=None)
            context.consume_work = Mock()
            context.progress_sink = Mock()
            self.assertEqual(m.main(args, owner_context=context, result_sink=sink), 0)
            consume.assert_called_once()
            context.cursor = None
            context.owner_control = {"operation": "reconcile-owner-zero", "expected_revision": 7}
            context.zero_original_reader = Mock()
            self.assertEqual(m.main(args, owner_context=context, result_sink=sink), 0)
            producer.assert_called_once()
            self.assertIs(producer.call_args.kwargs["owner_control"]["original_reader"], context.zero_original_reader)
            self.assertNotIn("original_reader",context.owner_control)
            context.owner_control = {"operation": "restore-fenced", "checkpoint_reader": Mock()}
            self.assertEqual(m.main(args, owner_context=context, result_sink=sink), 0)
            launch.assert_called_once_with(HEAD, **bound, argv=[], owner_control=context.owner_control)
            install.assert_not_called()
            self.assertEqual(sink.call_count, 4)
        with self.assertRaises(SystemExit):
            m.main(args)

    def test_maintenance_composition_requires_real_registered_context(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        import re
        job = SimpleNamespace(REQ_ID=re.compile(r"req_[a-f0-9]{24}"),
            load_policy=Mock(return_value={"registered_repositories":{"G-ACE-inc/server-core":{}}}),
            select_registered_checkout=Mock(return_value={"root":str(m.ROOT)}))
        control = Mock()
        candidate = SimpleNamespace()
        context = SimpleNamespace(session="req_"+"a"*24, expected_sha="b"*40, candidate_module=candidate)
        with patch.object(m, "preflight"), patch.object(m, "_owner_provider_modules", return_value=(job, control, object())), \
                patch.dict(sys.modules, {"cu40_next_installed":candidate}):
            with self.assertRaisesRegex(m.AdmissionError, "OWNER_RUNTIME_EXACT_SESSION_REQUIRED"):
                m.compose_registered_owner(HEAD, context)
            control.read_registered_owner_project.assert_not_called()
            job.select_registered_checkout.assert_called_once()

    def test_maintenance_composes_committed_manifest_and_live_owner_capabilities(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        import re
        owner = "https://github.com/G-ACE-inc/server-core/issues/445"
        session = "req_"+"a"*24
        revision = "b"*40
        root = m.ROOT / ".worktrees/cu445"
        (root / "scripts").mkdir(parents=True)
        source = root / "scripts/cu40_next_installed.py"
        source.write_text("candidate source")
        manifest = '{"owner_current":"'+owner+'","source_revision":"'+revision+'","blobs":{}}'
        current = {"issue_url":owner,"item_id":"item","fields":{"Mutation Owner":"GPT_CHAT","Change Unit":"CU445"}}
        entry = {"owner_current":owner,"project_item":"item","expected_sha":revision,"sessions":[session],
                 "change_unit":"CU445","mutation_owner":"GPT_CHAT","candidate_binding_sha256":"bound"}
        job = SimpleNamespace(REQ_ID=re.compile(r"req_[a-f0-9]{24}"),
            load_policy=Mock(return_value={"registered_repositories":{"G-ACE-inc/server-core":{}}}),
            select_registered_checkout=Mock(return_value=entry),check_registered_root=Mock(return_value=root),
            check_head=Mock(),verify_candidate_origin=Mock(),
            committed_text=Mock(side_effect=lambda base, name: {
                "scripts/cu40_next_installed.py":"candidate source",
                "operations/github-project-control.json":"{}",
                "operations/cu40-next-adopted-source-manifest.json":manifest}[name]))
        control = SimpleNamespace(read_registered_owner_project=Mock(return_value={"item_id":"item"}),
            registered_owner_current_matches=Mock(return_value=True),
            bind_registered_owner_capabilities=Mock(side_effect=lambda entry, caps: caps))
        deploy = object()
        candidate = SimpleNamespace(__file__=str(source),candidate_revision=Mock(return_value=revision),
                                    recover_current=Mock(return_value={"current":current}))
        context = SimpleNamespace(session=session,expected_sha=revision,candidate_module=candidate,
                                  source_root=root,owner_admission=Mock(return_value=True),
                                  acceptance_verifiers={"criterion":Mock()})
        keys = ("store_authority_reader","route_authorizer","projection_authorizer","transfer_authorizer",
                "admission_original_reader","checkpoint_original_reader","work_receipt_reader","owner_host_source_reader")
        for name in keys:setattr(context,name,Mock())
        with patch.object(m,"preflight"), patch.object(m,"_owner_provider_modules",return_value=(job,control,deploy)), \
                patch.dict(sys.modules,{"cu40_next_installed":candidate}):
            result = m.compose_registered_owner(HEAD,context)
            caps = result["capabilities"]
            for name in keys:self.assertIs(caps[name],getattr(context,name))
            self.assertEqual(caps["manifest"]["owner_current"],owner)
            self.assertEqual(caps["source_root"],root)
            self.assertIs(caps["deploy_owner"],deploy)
            self.assertIs(result["owner_admission"],context.owner_admission)
            job.check_head.assert_called_once_with(root,entry,revision)
            self.assertNotIn("delivery_original_reader",caps)
            self.assertNotIn("delivery_original_authorizer",caps)
            context.delivery_original_reader=Mock()
            with self.assertRaisesRegex(m.AdmissionError,"OWNER_DELIVERY_ORIGINAL_CAPABILITY_REQUIRED"):
                m.compose_registered_owner(HEAD,context)
            context.delivery_original_authorizer=Mock()
            delivery=m.compose_registered_owner(HEAD,context)["capabilities"]
            self.assertIs(delivery["delivery_original_reader"],context.delivery_original_reader)
            self.assertIs(delivery["delivery_original_authorizer"],context.delivery_original_authorizer)
            context.comparison_inventory_reader=Mock()
            partial=m.compose_registered_owner(HEAD,context)["capabilities"]
            self.assertNotIn("comparison_inventory_reader",partial)
            self.assertIs(partial["delivery_original_reader"],context.delivery_original_reader)
            context.comparison_inventory_authorizer=Mock()
            context.comparison_original_reader=Mock()
            comparison=m.compose_registered_owner(HEAD,context)["capabilities"]
            for name in ("comparison_inventory_reader","comparison_original_reader","comparison_inventory_authorizer"):
                self.assertIs(comparison[name],getattr(context,name))
            context.owner_admission.return_value = False
            with self.assertRaisesRegex(m.AdmissionError,"OWNER_RUNTIME_ADMISSION_DENIED"):
                m.compose_registered_owner(HEAD,context)
            self.assertEqual(control.bind_registered_owner_capabilities.call_count,4)

    def test_owner_original_locators_read_existing_records_and_committed_source(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        import hashlib, json, subprocess, time
        root = m.ROOT / ".worktrees/cu445"
        (root / "scripts").mkdir(parents=True)
        def digest(value):
            return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
        def git(*args):
            return subprocess.check_output(["git", "-C", str(root), *args]).decode().strip()
        git("init")
        git("config", "user.email", "fixture@example.invalid")
        git("config", "user.name", "fixture")
        raw = b"print('owner original')" + bytes([10])
        (root / "command.py").write_bytes(raw)
        git("add", "command.py")
        git("commit", "-m", "original")
        rev = git("rev-parse", "HEAD")
        blob = git("rev-parse", "HEAD:command.py")
        owner = "https://github.com/G-ACE-inc/server-core/issues/445"
        entry = {"owner_current":owner, "project_item":"item", "mutation_owner":"GPT_CHAT", "change_unit":"CU445"}
        job = SimpleNamespace(check_head=Mock())
        ledger = root / "originals"
        ledger.mkdir(mode=0o700)
        decision = {"record":{"independent":"existing decision"}, "source_revision":rev}
        snapshot = {"owner_current":owner, "revision":5}
        binding = {**entry,"project_item_id":"item","namespace":"a"*64,"writer_epoch":2}
        projection = {"original":"projection"}
        record = {"projection":projection, "revision":5, "snapshot_sha256":digest(snapshot),
                  "protected_store_readback_verified":True, "atomic_writer_verified":False,
                  "dispatch_authorized":False, "current_body_sha256":"d"*64}
        def saved(name, value):
            path = ledger / name
            path.write_text(json.dumps(value))
            path.chmod(0o600)
            return {"root":str(ledger), "name":name, "record_sha256":digest(value)}
        decision_pin = saved("decision.json", decision)
        projection_pin = saved("projection.json", record)
        source_pin = {"source_ref":"c"*64,"revision":rev,"path":"command.py","blob_sha":blob}
        candidate = SimpleNamespace(_read_owner_private_record=lambda directory,path:json.loads(path.read_text()))
        rt = SimpleNamespace(__file__=str(root/"scripts/cu40_next_runtime.py"),digest=digest)
        frozen = Mock(return_value={"snapshot":snapshot,"binding":binding})
        store = SimpleNamespace(__file__=str(root/"scripts/cu40_next_protected_store.py"),
                               ProtectedStore=SimpleNamespace(read_frozen_original=frozen))
        current = SimpleNamespace(__file__=str(root/"scripts/cu40_next_current.py"),
                                 validate_projection=lambda p:p,host_projection=lambda s,l:projection)
        context = SimpleNamespace(admission_decision_locator_reader=Mock(return_value=decision_pin),
                     checkpoint_original_locator_reader=Mock(return_value={"binding":binding,"projection_original":projection_pin}),
                     owner_host_source_locator_reader=Mock(return_value=source_pin))
        action = {"owner_current":owner,"source_revision":rev,"owner_host_source_ref":"c"*64,
                  "host_request":{"source_sha256":hashlib.sha256(raw).hexdigest()}}
        intent = {"payload_digest":digest(action)}
        facts = {"owner_current":owner,"snapshot_sha256":digest(snapshot),"snapshot_revision":5,"goal_identity":"b"*64}
        with patch.dict(sys.modules,{"cu40_next_runtime":rt,"cu40_next_protected_store":store,"cu40_next_current":current}):
            caps = m._bind_owner_original_readers(context,candidate,root,entry,rev,job)
            self.assertEqual(caps["admission_original_reader"](action,intent,{}),decision)
            self.assertEqual(caps["checkpoint_original_reader"](facts),{"snapshot":snapshot,"record":record})
            frozen.assert_called_once_with(binding,snapshot_sha256=digest(snapshot),snapshot_revision=5,goal_identity="b"*64)
            (root/"command.py").write_text("changed working copy")
            self.assertEqual(caps["owner_host_source_reader"](action,intent,time.monotonic()+10),raw.decode())
            self.assertEqual(job.check_head.call_count,2)
            context.owner_host_source_locator_reader.return_value={**source_pin,"blob_sha":"a"*40}
            with self.assertRaisesRegex(m.AdmissionError,"OWNER_HOST_SOURCE_DIGEST_MISMATCH") as failure:
                caps["owner_host_source_reader"](action,intent,time.monotonic()+10)
            self.assertIsInstance(failure.exception, RuntimeError)
            context.owner_host_source_locator_reader.return_value=source_pin
            job.check_head.side_effect=Exception("private backend error")
            with self.assertRaisesRegex(RuntimeError,"^OWNER_ORIGINAL_READBACK_UNAVAILABLE$"):
                caps["owner_host_source_reader"](action,intent,time.monotonic()+10)
            job.check_head.side_effect=None
            context.admission_decision_locator_reader.return_value={**decision_pin,"record_sha256":"f"*64}
            with self.assertRaisesRegex(RuntimeError,"OWNER_ORIGINAL_LEDGER_DIGEST_MISMATCH"):
                caps["admission_original_reader"](action,intent,{})
            (ledger/"projection.json").write_text("{}")
            with self.assertRaisesRegex(m.AdmissionError,"OWNER_ORIGINAL_LEDGER_DIGEST_MISMATCH"):
                caps["checkpoint_original_reader"](facts)
            context.admission_original_reader=Mock()
            with self.assertRaisesRegex(m.AdmissionError,"OWNER_ORIGINAL_CAPABILITY_BINDING_MISMATCH"):
                m._bind_owner_original_readers(context,candidate,root,entry,rev,job)

    def test_owner_work_receipt_locator_reads_existing_record(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        import hashlib, json
        root = m.ROOT / ".worktrees/cu445"
        (root / "scripts").mkdir(parents=True)
        ledger = root / "originals"
        ledger.mkdir(mode=0o700)
        owner = "https://github.com/G-ACE-inc/server-core/issues/445"
        def digest(value):
            return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        action = {"owner_current":owner,"work_kind":"IMPLEMENTATION_TOOL","resources":["file:real.py"],"work_paths":["real.py"]}
        intent = {"id":"next-"+"1"*32,"payload_digest":digest(action)}
        receipt = {"operation_id":intent["id"],"action_digest":intent["payload_digest"],
                   "scope":"ADMITTED_TOOL","kind":action["work_kind"],"clock_id":"existing",
                   "started_ns":1,"ended_ns":2,"exit_code":0,"receipt_id":"a"*64,
                   "resources":action["resources"],"before":{"real.py":"b"*64},"after":{"real.py":"c"*64}}
        path = ledger / "actual-work.json"
        def save(value):
            path.write_text(json.dumps(value));path.chmod(0o600)
            return {"root":str(ledger),"name":path.name,"record_sha256":digest(value)}
        pin = save(receipt)
        locator = Mock(return_value=pin)
        context = SimpleNamespace(work_receipt_locator_reader=locator)
        rt = SimpleNamespace(__file__=str(root/"scripts/cu40_next_runtime.py"),digest=digest)
        reader = Mock(side_effect=lambda directory,file:json.loads(file.read_text()))
        candidate = SimpleNamespace(_read_owner_private_record=reader)
        with patch.dict(sys.modules,{"cu40_next_runtime":rt}):
            self.assertTrue(m._owner_original_capability_available(context,"work_receipt_reader"))
            caps=m._bind_owner_original_readers(context,candidate,root,{"owner_current":owner},"b"*40,object())
            observation=SimpleNamespace(kind="OBSERVED")
            self.assertEqual(caps["work_receipt_reader"](action,intent,observation),receipt)
            reader.assert_called_once_with(ledger,path)
            with self.assertRaisesRegex(m.AdmissionError,"OWNER_WORK_RECEIPT_ORIGINAL_SCOPE_MISMATCH"):
                caps["work_receipt_reader"](action,{**intent,"payload_digest":"f"*64},observation)
            locator.return_value=save({**receipt,"operation_id":"next-"+"2"*32})
            with self.assertRaisesRegex(m.AdmissionError,"OWNER_WORK_RECEIPT_ORIGINAL_SCOPE_MISMATCH"):
                caps["work_receipt_reader"](action,intent,observation)
            locator.return_value=save({**receipt,"scope":"ISOLATED_TOOL"})
            with self.assertRaisesRegex(m.AdmissionError,"OWNER_WORK_RECEIPT_ORIGINAL_SCOPE_MISMATCH"):
                caps["work_receipt_reader"](action,intent,observation)
            locator.return_value=pin
            with self.assertRaisesRegex(m.AdmissionError,"OWNER_ORIGINAL_LEDGER_DIGEST_MISMATCH"):
                caps["work_receipt_reader"](action,intent,observation)
            locator.return_value=None
            self.assertIsNone(caps["work_receipt_reader"](action,intent,observation))
            context.work_receipt_reader=Mock()
            self.assertFalse(m._owner_original_capability_available(context,"work_receipt_reader"))
            with self.assertRaisesRegex(m.AdmissionError,"OWNER_ORIGINAL_CAPABILITY_BINDING_MISMATCH"):
                m._bind_owner_original_readers(context,candidate,root,{"owner_current":owner},"b"*40,object())

    def test_fixed_candidate_loader_uses_only_committed_modules(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        root = m.ROOT / ".worktrees/cu445"
        scripts = root / "scripts"
        scripts.mkdir(parents=True)
        pin = "b" * 40
        contents = {name: "# exact fixture original\n" for name in m.OWNER_CANDIDATE_MODULES}
        contents["cu40_next_installed"] = "MODULES = " + repr(m.OWNER_CANDIDATE_MODULES) + "\ndef candidate_revision(): return '" + pin + "'\n"
        for name, source in contents.items():
            (scripts / (name + ".py")).write_text(source)
        job = SimpleNamespace(check_head=Mock(), git=Mock(return_value=SimpleNamespace(returncode=0, stdout="")),
            committed_text=lambda base, path: contents[Path(path).stem])
        old_path = list(sys.path)
        with patch.dict(sys.modules):
            for name in m.OWNER_CANDIDATE_MODULES:
                sys.modules.pop(name, None)
            actual = m._load_fixed_owner_candidate(root, {}, pin, job)
            self.assertEqual(Path(actual.__file__), scripts / "cu40_next_installed.py")
            self.assertEqual(actual.candidate_revision(), pin)
            self.assertEqual(sys.path, old_path)
            sys.modules.pop("cu40_next_installed", None)
            (scripts / "cu40_next_runtime.py").write_text("# unexpected change")
            with self.assertRaisesRegex(m.AdmissionError, "OWNER_RUNTIME_SOURCE_UNVERIFIED"):
                m._load_fixed_owner_candidate(root, {}, pin, job)
            self.assertNotIn("cu40_next_installed", sys.modules)

    def test_cold_start_refuses_before_candidate_import_without_real_owner(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        import re
        session = "req_" + "a"*24
        revision = "b"*40
        root = m.ROOT / ".worktrees/cu445"
        entry = {"owner_current":"https://github.com/G-ACE-inc/server-core/issues/445", "project_item":"item",
            "expected_sha":revision,"sessions":[session],"change_unit":"CU445","mutation_owner":"GPT_CHAT",
            "candidate_binding_sha256":"bound"}
        job = SimpleNamespace(REQ_ID=re.compile(r"req_[a-f0-9]{24}"),
            load_policy=Mock(return_value={"registered_repositories":{"G-ACE-inc/server-core":{}}}),
            select_registered_checkout=Mock(return_value=entry),check_registered_root=Mock(return_value=root),
            check_head=Mock(),verify_candidate_origin=Mock(),committed_text=Mock(return_value="{}"))
        control = SimpleNamespace(read_registered_owner_project=Mock(return_value={"item_id":"item"}))
        context = SimpleNamespace(session=session,expected_sha=revision,owner_admission=Mock(return_value=False))
        with patch.object(m,"preflight"), patch.object(m,"_owner_provider_modules",return_value=(job,control,object())), \
                patch.object(m,"_fixed_owner_current",side_effect=m.AdmissionError("OWNER_RUNTIME_ADMISSION_DENIED")), \
                patch.object(m,"_load_fixed_owner_candidate") as load:
            with self.assertRaisesRegex(m.AdmissionError,"OWNER_RUNTIME_ADMISSION_DENIED"):
                m.compose_registered_owner(HEAD,context)
            load.assert_not_called()
        with patch.object(m,"preflight"), patch.object(m,"_owner_provider_modules",return_value=(job,control,object())), \
                patch.object(m,"_fixed_owner_current"), patch.object(m,"_load_fixed_owner_candidate") as load:
            with self.assertRaisesRegex(m.AdmissionError,"OWNER_RUNTIME_CAPABILITIES_REQUIRED"):
                m.compose_registered_owner(HEAD,context)
            load.assert_not_called()

    def test_maintenance_producer_binds_distinct_owner_originals_and_rejects_missing(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        args=["--expected-head",HEAD,"--owner-run"]
        context=SimpleNamespace(goal_identity="original",owner_control={"operation":"reconcile-owner-comparison","expected_revision":7})
        bound={"session":"req_"+"a"*24,"expected_sha":"b"*40,"candidate_module":object(),
               "owner_admission":Mock(),"capabilities":{}}
        with patch.object(m,"compose_registered_owner",return_value=bound), \
                patch.object(m,"continue_registered_owner_producer",return_value={"owner_result":{}}) as producer:
            sink=Mock()
            self.assertEqual(m.main(args,owner_context=context,result_sink=sink),1)
            producer.assert_not_called()
            context.comparison_inventory_reader=Mock()
            context.comparison_original_reader=Mock()
            context.comparison_inventory_authorizer=Mock()
            self.assertEqual(m.main(args,owner_context=context,result_sink=sink),0)
            ctl=producer.call_args.kwargs["owner_control"]
            self.assertIs(ctl["inventory_reader"],context.comparison_inventory_reader)
            self.assertIs(ctl["original_reader"],context.comparison_original_reader)
            self.assertIs(ctl["inventory_authorizer"],context.comparison_inventory_authorizer)
            context.owner_control["original_reader"]=Mock()
            self.assertEqual(m.main(args,owner_context=context,result_sink=sink),1)
            producer.assert_called_once()

    def test_zero_locator_owner_dispatch_uses_fixed_candidate(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        args=["--expected-head",HEAD,"--owner-run"]
        locator=Mock()
        context=SimpleNamespace(goal_identity="original",zero_original_locator_reader=locator,
            owner_control={"operation":"reconcile-owner-zero","expected_revision":7,"action_name":"zero"})
        bound={"session":"req_"+"a"*24,"expected_sha":"b"*40,"candidate_module":object(),
               "owner_admission":Mock(),"capabilities":{}}
        with patch.object(m,"compose_registered_owner",return_value=bound), \
                patch.object(m,"continue_registered_owner_producer",return_value={"owner_result":{}}) as producer:
            self.assertEqual(m.main(args,owner_context=context,result_sink=Mock()),0)
            ctl=producer.call_args.kwargs["owner_control"]
            self.assertIs(ctl["original_locator_reader"],locator)
            self.assertNotIn("original_reader",ctl)
            context.zero_original_reader=Mock()
            self.assertEqual(m.main(args,owner_context=context,result_sink=Mock()),1)
            producer.assert_called_once()

    def test_transfer_locator_dispatch_uses_exact_frozen_reader(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        args=["--expected-head",HEAD,"--owner-run"]
        owner="https://github.com/G-ACE-inc/server-core/issues/445"
        pin={"binding":{"owner_current":owner},"snapshot_sha256":"a"*64,"snapshot_revision":5,"goal_identity":"b"*64}
        locator=Mock(return_value=pin)
        reader=Mock(return_value={"binding":pin["binding"],"snapshot":{"phase":"MASTER_PAUSED"}})
        root=m.ROOT/"scripts"
        candidate=SimpleNamespace(__file__=str(root/"cu40_next_installed.py"))
        module=SimpleNamespace(__file__=str(root/"cu40_next_protected_store.py"),ProtectedStore=SimpleNamespace(read_frozen_original=reader))
        context=SimpleNamespace(goal_identity="original",transfer_checkpoint_locator_reader=locator,
            owner_control={"operation":"restore-fenced"})
        bound={"session":"req_"+"a"*24,"expected_sha":"b"*40,"candidate_module":candidate,
               "owner_admission":Mock(),"capabilities":{}}
        with patch.dict(sys.modules,{"cu40_next_protected_store":module}),patch.object(m,"compose_registered_owner",return_value=bound),patch.object(m,"launch_registered_owner",return_value={"exit_code":0}) as launch:
            self.assertEqual(m.main(args,owner_context=context,result_sink=Mock()),0)
            callback=launch.call_args.kwargs["owner_control"]["checkpoint_reader"]
            self.assertEqual(callback(owner,"b"*40,"fenced"),reader.return_value)
            reader.assert_called_once_with(**pin)
            locator.return_value={**pin,"binding":{"owner_current":"wrong"}}
            with self.assertRaisesRegex(m.AdmissionError,"LOCATOR_INVALID"):
                callback(owner,"b"*40,"fenced")

    def test_clean_preflight_passes(self):
        with patch.object(m, "git", side_effect=fake_git()):
            m.preflight(HEAD)

    def test_root_install_denied(self):
        with patch.object(m, "git", side_effect=fake_git()), patch.object(m.os, "geteuid", return_value=0):
            with self.assertRaisesRegex(m.AdmissionError, "ROOT_INSTALL_DENIED"):
                m.preflight(HEAD)

    def test_unit_is_user_level_without_root_or_network(self):
        self.assertNotIn("User=root", m.UNIT_TEXT)
        self.assertIn("NoNewPrivileges=no", m.UNIT_TEXT)  # sg is setuid; see UNIT_TEXT note
        self.assertIn("UMask=0117", m.UNIT_TEXT)
        self.assertNotIn("0.0.0.0", m.UNIT_TEXT)
        self.assertIn("WantedBy=default.target", m.UNIT_TEXT)

    def test_preflight_denials(self):
        self.check("BRANCH_NOT_MAIN", branch="feature")
        self.check("REMOTE_ORIGIN_DENIED", origin="file:///tmp/evil.git")
        self.check("SOURCE_HEAD_MISMATCH", head="b" * 40)
        self.check("DEV_JOB_SOURCE_DIRTY", dirty=True)

    def test_expected_head_must_be_exact_sha(self):
        with self.assertRaisesRegex(m.AdmissionError, "EXPECTED_SHA_INVALID"):
            m.preflight("HEAD")

    def test_install_denied_when_preflight_fails(self):
        with patch.object(m, "preflight", side_effect=m.AdmissionError("SOURCE_HEAD_MISMATCH")), \
             patch.object(m, "systemctl_user") as ctl:
            with self.assertRaises(m.AdmissionError):
                m.install(HEAD)
        ctl.assert_not_called()


class UnitUpgradeTests(unittest.TestCase):
    def test_unit_starts_through_sg_docker_without_root(self):
        self.assertIn('ExecStart=/usr/bin/sg docker -c "/usr/bin/python3 /home/admin1/server-core/scripts/', m.UNIT_TEXT)
        self.assertIn("NoNewPrivileges=no", m.UNIT_TEXT)
        self.assertIn("UMask=0117", m.UNIT_TEXT)
        self.assertNotIn("sudo", m.UNIT_TEXT)
        self.assertEqual(m.LEGACY_UNIT_TEXTS, ())
        self.assertIn("servercore_dev_job_socket.py", m.UNIT_TEXT)

    def run_install(self, existing):
        import tempfile, os, stat
        with tempfile.TemporaryDirectory() as tmp:
            unit = Path(tmp) / "x.service"
            if existing is not None:
                unit.write_text(existing)

            class FakeSocket:
                def is_socket(self):
                    return True

                def stat(self):
                    class S:
                        st_uid = os.getuid()
                        st_mode = stat.S_IFSOCK | 0o660
                    return S()
            with patch.object(m, "UNIT", unit), patch.object(m, "preflight"), \
                    patch.object(m, "systemctl_user"), patch.object(m, "SOCKET", FakeSocket()):
                try:
                    return m.install(HEAD), unit.read_text()
                except m.AdmissionError as exc:
                    return str(exc), unit.read_text()

    def test_unknown_unit_is_not_overwritten_and_current_unit_is_idempotent(self):
        result, text = self.run_install(m.UNIT_TEXT)
        self.assertIsInstance(result, dict)
        self.assertEqual(text, m.UNIT_TEXT)
        result, text = self.run_install("[Service]\nExecStart=/bin/true\n")
        self.assertEqual(result, "EXISTING_UNIT_CONFLICT")
        self.assertIn("/bin/true", text)
        self.assertEqual(self.run_install(None)[1], m.UNIT_TEXT)


if __name__ == "__main__":
    unittest.main()
