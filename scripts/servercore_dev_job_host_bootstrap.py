#!/usr/bin/env python3
"""Idempotent opt-in installer for the trusted isolated development job provisioner.

Installs ONE admin1 user-level systemd unit (no root, no new Token, workflow,
MCP or network listener). The UNIX socket lives next to the source-reflect
socket; the read-only Receiver can connect but never receives Docker access; executed code never
reaches this unit's Docker authority (it only gets a project-local workspace mount).
Preflight (default) mutates nothing.
"""
import argparse
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

ROOT = Path("/home/admin1/server-core")
UNIT = Path("/home/admin1/.config/systemd/user/gace-servercore-dev-job.service")
RUN_DIR = Path("/run/gace")
SOCKET = RUN_DIR / "servercore-dev-job.sock"
SERVICE = UNIT.name
SHA = re.compile(r"^[0-9a-f]{40}$")
APPROVED_ORIGINS = frozenset((
    "https://github.com/G-ACE-inc/server-core.git",
    "git@github.com:G-ACE-inc/server-core.git",
))

LEGACY_UNIT_TEXTS = ()

# The long-lived user systemd manager can start without the docker supplementary group (membership added
# later) and an unprivileged unit cannot setgroups, so the Docker-admitted writer starts through `sg docker`
# (setuid, hence NoNewPrivileges=no). It stays a user-level admin1 unit with a UNIX-only fixed-schema socket.
UNIT_TEXT = """[Unit]
Description=G-ACE server-core isolated development job provisioner (UNIX only)

[Service]
Type=simple
WorkingDirectory=/home/admin1/server-core
ExecStartPre=/usr/bin/test -d /run/gace
ExecStart=/usr/bin/sg docker -c "/usr/bin/python3 /home/admin1/server-core/scripts/servercore_dev_job_socket.py"
UMask=0117
NoNewPrivileges=no
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
"""


class AdmissionError(Exception):
    pass


def git(*args, raw=False):
    cmd = ["git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
           "-c", "safe.directory=" + str(ROOT), "-C", str(ROOT), *args]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=25)
    except (OSError, subprocess.TimeoutExpired):
        raise AdmissionError("GIT_PREFLIGHT_FAILED") from None
    if result.returncode:
        raise AdmissionError("GIT_PREFLIGHT_FAILED")
    return result.stdout if raw else result.stdout.strip()


def preflight(expected_head):
    if not isinstance(expected_head, str) or not SHA.fullmatch(expected_head):
        raise AdmissionError("EXPECTED_SHA_INVALID")
    if not ROOT.is_dir() or ROOT.is_symlink() or ROOT.resolve() != ROOT:
        raise AdmissionError("CANONICAL_ROOT_DENIED")
    if not (ROOT / ".git").is_dir() or (ROOT / ".git").is_symlink():
        raise AdmissionError("GIT_CHECKOUT_INVALID")
    if not (ROOT / "scripts/servercore_dev_job_socket.py").is_file():
        raise AdmissionError("DEV_JOB_SOURCE_MISSING")
    if git("rev-parse", "--abbrev-ref", "HEAD") != "main":
        raise AdmissionError("BRANCH_NOT_MAIN")
    if git("remote", "get-url", "origin") not in APPROVED_ORIGINS:
        raise AdmissionError("REMOTE_ORIGIN_DENIED")
    if git("rev-parse", "HEAD") != expected_head:
        raise AdmissionError("SOURCE_HEAD_MISMATCH")
    # Tracked source files must be exact; Host-local registry edits owned by other CUs are not touched.
    if [line for line in git("status", "--porcelain", "--", "scripts").splitlines() if line]:
        raise AdmissionError("DEV_JOB_SOURCE_DIRTY")
    if not RUN_DIR.is_dir() or RUN_DIR.is_symlink():
        raise AdmissionError("SOCKET_PARENT_MISSING")
    if os.geteuid() == 0:
        raise AdmissionError("ROOT_INSTALL_DENIED")
    if UNIT.is_symlink():
        raise AdmissionError("UNIT_SYMLINK_DENIED")


def run_registered_owner_operation(expected_head, *, session, expected_sha, owner_runtime,
                                   owner_job, project_control):
    """Entry for the existing trusted owner, not the sandbox systemd service.

    No install, restart, dynamic candidate import or caller JSON is involved.
    Source review and real capability supply remain the owner's responsibility.
    """
    preflight(expected_head)
    if Path(owner_job.ROOT) != ROOT:
        raise AdmissionError("OWNER_RUNTIME_PROVIDER_ROOT_MISMATCH")
    return owner_job.run_owner_operation(session=session, expected_sha=expected_sha,
                                        owner_runtime=owner_runtime, owner_job=owner_job,
                                        project_control=project_control, root=ROOT)


def _owner_provider_modules():
    """Reuse the exact committed provider module checks at both local entrypoints."""
    import sys
    import importlib
    import _imp
    # The real caller may have already put the candidate scripts directory
    # first to preload cu40_next_installed. Resolve the existing Provider
    # modules from the committed owner checkout, not that candidate tree.
    # Do not replace an already-loaded foreign module or execute its source.
    provider_dir = ROOT / "scripts"
    _imp.acquire_lock()
    original_path = list(sys.path)
    try:
        for name in ("servercore_dev_job_socket", "github_project_control", "servercore_service_deploy_socket"):
            path = provider_dir / (name + ".py")
            if (not path.is_file() or path.resolve() != path
                    or path.read_text(encoding="utf-8") != git("show", "HEAD:scripts/" + name + ".py", raw=True)):
                raise AdmissionError("OWNER_RUNTIME_PROVIDER_SOURCE_UNVERIFIED")
            loaded = sys.modules.get(name)
            if loaded is not None and (not getattr(loaded, "__file__", None)
                    or Path(loaded.__file__).resolve() != path):
                raise AdmissionError("OWNER_RUNTIME_PROVIDER_SOURCE_UNVERIFIED")
        sys.path.insert(0, str(provider_dir))
        owner_job = importlib.import_module("servercore_dev_job_socket")
        project_control = importlib.import_module("github_project_control")
        deploy_owner = importlib.import_module("servercore_service_deploy_socket")
        if any(Path(module.__file__).resolve() != provider_dir / (name + ".py")
               for name, module in (("servercore_dev_job_socket", owner_job),
                                    ("github_project_control", project_control),
                                    ("servercore_service_deploy_socket", deploy_owner))):
            raise AdmissionError("OWNER_RUNTIME_PROVIDER_SOURCE_UNVERIFIED")
    finally:
        sys.path[:] = original_path
        _imp.release_lock()

    return owner_job, project_control, deploy_owner


def launch_registered_owner(expected_head, *, session, expected_sha, candidate_module,
                            argv, owner_admission, capabilities, owner_control=None):
    """Composition entry for the existing owner-local maintenance process.

    Only an already reviewed, preloaded candidate can be used. The owner
    supplies its actual effect capabilities and admission decision, not a
    request document. Project and Current identity are read from originals.
    The socket entry independently validates both provider and candidate
    sources before invoking the reader or the installed runtime.
    """
    owner_job, project_control, deploy_owner = _owner_provider_modules()

    if (not isinstance(session, str) or not owner_job.REQ_ID.fullmatch(session)
            or not isinstance(expected_sha, str) or not SHA.fullmatch(expected_sha)
            or sys.modules.get("cu40_next_installed") is not candidate_module
            or not callable(getattr(candidate_module, "run_registered_owner_operation", None))
            or not callable(getattr(candidate_module, "recover_current", None))
            or not callable(owner_admission) or not isinstance(capabilities, dict)
            or not isinstance(argv, (list, tuple)) or any(not isinstance(x, str) for x in argv)):
        raise AdmissionError("OWNER_LAUNCH_CONTEXT_INVALID")
    # No caller-controlled repository, Current, checkout or Project selection.
    owner = "https://github.com/G-ACE-inc/server-core/issues/445"
    def current_reader(current):
        if current != owner:
            raise AdmissionError("OWNER_LAUNCH_CURRENT_MISMATCH")
        policy = owner_job.load_policy(ROOT)
        repository = "G-ACE-inc/server-core"
        entry = owner_job.select_registered_checkout(
            repository, policy["registered_repositories"][repository],
            {"session": session, "expected_sha": expected_sha}, policy)
        contract = json.loads(owner_job.committed_text(ROOT, "operations/github-project-control.json"))
        project = project_control.read_registered_owner_project(entry, contract)
        recovered = candidate_module.recover_current(owner, "GPT_CHAT", "CU445")["current"]
        if (not project_control.registered_owner_current_matches(entry, recovered)
                or project["item_id"] != recovered["item_id"]):
            raise AdmissionError("OWNER_LAUNCH_CURRENT_MISMATCH")
        return recovered

    if owner_control is not None and argv:
        raise AdmissionError("OWNER_LAUNCH_CONTEXT_INVALID")
    # The actual existing service-deploy ledger owner is the fixed source
    # of service receipt locators. InstalledRuntime still independently checks
    # owner admission, committed origin, exact receipt identity and route grants.
    if capabilities.get("deploy_owner") not in (None, deploy_owner):
        raise AdmissionError("OWNER_DEPLOY_MODULE_UNVERIFIED")
    capabilities = {**capabilities, "deploy_owner": deploy_owner}
    # The native CLI remains the single operation executor. Return its
    # actual structured result to the trusted caller (rather than its exit
    # code alone); explicit owner-only controls retain their existing result.
    control = {"operation": "native-cli", "args": list(argv)} if owner_control is None else owner_control
    return run_registered_owner_operation(
        expected_head, session=session, expected_sha=expected_sha,
        owner_runtime={"entry": candidate_module.run_registered_owner_operation,
                       "argv": [], "owner_admission": owner_admission,
                       "capabilities": dict(capabilities),
                       "owner_control": control, "current_reader": current_reader},
        owner_job=owner_job, project_control=project_control)


def exchange_registered_owner_work(expected_head, *, session, expected_sha, candidate_module,
                                   owner_admission, capabilities, goal_identity, cursor=None,
                                   candidates=None, work_command=None):
    """Native owner caller: one same-Goal exchange via the real admitted entry.

    No external model is invoked. The actual consumer performs its admitted
    work and submits its original candidate envelopes on a subsequent call.
    Claim/prepare/advance consume exact returned packets, not arbitrary argv.
    """
    if not isinstance(goal_identity, str) or not goal_identity:
        raise AdmissionError("OWNER_NATIVE_GOAL_REQUIRED")
    if candidates is not None and work_command is not None:
        raise AdmissionError("OWNER_NATIVE_COMMAND_CONFLICT")
    control = {"operation": "native-consumer-exchange", "goal_identity": goal_identity,
               "cursor": cursor, "candidates": candidates}
    if work_command is not None:
        control["work_command"] = work_command
    return launch_registered_owner(expected_head, session=session, expected_sha=expected_sha,
        candidate_module=candidate_module, argv=[], owner_admission=owner_admission,
        capabilities=capabilities, owner_control=control)


def consume_registered_owner_session(expected_head, *, session, expected_sha, candidate_module,
                                     owner_admission, capabilities, goal_identity, consume_work,
                                     progress_sink, prepare_source=None, cursor=None, max_exchanges=50):
    """Drive the existing native consumer contract in an admitted local caller.

    The caller supplies its real, separately authorized Tool consumer. It must
    recover existing operation IDs first and establish non-dispatch before any
    new effect; this function never executes arbitrary Tool/Host commands or
    starts another model. No new queue, checkpoint or writer is introduced.
    consume_work also receives the existing gpt_review_packet when the Runtime
    explicitly requests a continuation review, and may return its scoped replan
    proposal or None. The same exchange validates and executes that proposal.
    The same work consumer may return {"candidates": <existing mapping>,
    "comparison_originals": <mapped trial action to exact UTF-8 JSON text>}.
    The same progress sink receives comparison_trial_originals before submission
    so the actual owner can retain the original bytes even if evaluation fails.
    The existing independent inventory/reader/authorizer still control comparison.
    """
    from copy import deepcopy
    if (not callable(consume_work) or not callable(progress_sink)
            or (prepare_source is not None and not callable(prepare_source))
            or type(max_exchanges) is not int or not 1 <= max_exchanges <= 50):
        raise AdmissionError("OWNER_NATIVE_CONSUMER_CAPABILITIES_REQUIRED")
    context = dict(session=session, expected_sha=expected_sha, candidate_module=candidate_module,
                   owner_admission=owner_admission, capabilities=capabilities, goal_identity=goal_identity)
    def read_status(last_cursor):
        # This is the existing admitted read-only entry, not a second write.
        argv = ["status"] if last_cursor is None else [
            "--progress-cursor", json.dumps(last_cursor, ensure_ascii=False, allow_nan=False), "status"]
        return launch_registered_owner(expected_head, session=session, expected_sha=expected_sha,
            candidate_module=candidate_module, argv=argv, owner_admission=owner_admission,
            capabilities=capabilities)

    def translated_operation(kw):
        command = kw.get("work_command")
        if kw.get("candidates") is not None:
            return "submit-current" if command is None else None
        if command is None:
            return "resume-existing"
        if not isinstance(command, dict):
            return None
        if command.get("operation") == "replan":
            proposal = command.get("proposal")
            keys = set(proposal) if isinstance(proposal, dict) else set()
            if keys == {"replaced_action","replacement_name","replacement","reason","evidence"}:
                return "replan-dependency"
            return "replan" if {"add_actions","retire_actions","reason","evidence"} <= keys else None
        return {"CLAIM_BEFORE_WORK":"claim-gpt","ADVANCE_AUTHORIZED_HOST":"advance",
            "RECONCILE_EXISTING_CANDIDATE":"reconcile","PREPARE_HOST_BEFORE_SEND":"prepare-host",
            "REPREPARE_HOST_BEFORE_SEND":"prepare-host",
            "INSPECT_HOST_CONTRACT_BEFORE_REPREPARE":"prepare-host"}.get(command.get("stage"))

    def exchange(**kw):
        try:
            delivery = exchange_registered_owner_work(expected_head, **context, **kw)
        except (TimeoutError, subprocess.TimeoutExpired):
            # Every native write may already have committed. Recover the same
            # admitted Goal once; the caller must never replay its actual Tool.
            return read_status(kw.get("cursor"))
        if (isinstance(delivery,dict) and set(delivery)=={"exit_code","result"}
                and type(delivery["exit_code"]) is int and delivery["exit_code"]==1):
            rejection=delivery["result"]
            operation=translated_operation(kw)
            # The provider and candidate may have different revisions; import
            # neither a caller-selected module nor any new authority here.
            if (isinstance(rejection, dict)
                    and set(rejection)=={"operation","error","owner_current","snapshot_revision",
                                        "pending_actions","phase","local_operation_applied",
                                        "verified_complete","refresh_before_retry"}
                    and operation is not None and rejection["operation"] in ("resume-existing",operation)
                    and rejection["error"]=="CURRENT_PROJECTION_UNRESOLVED"
                    and rejection["owner_current"]=="https://github.com/G-ACE-inc/server-core/issues/445"
                    and type(rejection["snapshot_revision"]) is int and rejection["snapshot_revision"]>=0
                    and isinstance(rejection["pending_actions"],dict)
                    and rejection["phase"] in ("ACTIVE","MASTER_PAUSED","VERIFIED_COMPLETE","ISOLATED_COMPLETE")
                    and type(rejection["local_operation_applied"]) is bool
                    and rejection["verified_complete"] is False and rejection["refresh_before_retry"] is True):
                def matches(response):
                    s=response.get("result",{}) if isinstance(response,dict) and response.get("exit_code")==0 else {}
                    return (isinstance(s,dict) and s.get("goal_identity")==goal_identity
                            and s.get("owner_current")==rejection["owner_current"]
                            and type(s.get("snapshot_revision")) is int
                            and s["snapshot_revision"]>=rejection["snapshot_revision"]
                            and (s["snapshot_revision"]!=rejection["snapshot_revision"]
                                 or (s.get("pending_actions")==rejection["pending_actions"]
                                     and s.get("phase")==rejection["phase"])))
                status=read_status(kw.get("cursor"))
                if not matches(status):
                    return delivery
                if status["result"].get("phase")!="ACTIVE":
                    return status
                # A single admitted repair/resume, with no original candidate
                # or work command. Do not recurse on another projection failure.
                repaired=exchange_registered_owner_work(expected_head,**context,cursor=kw.get("cursor"))
                if repaired.get("exit_code")!=0:
                    return repaired
                return repaired if matches(repaired) else delivery
            if (operation is not None and isinstance(rejection,dict)
                    and set(rejection)=={"operation","error","verified_complete"}
                    and rejection["operation"] in ("resume-existing",operation)
                    and rejection["error"] in ("NATIVE_CONSUMER_COMMAND_STALE","STALE_REVISION","CAS_CONFLICT")
                    and rejection["verified_complete"] is False):
                return read_status(kw.get("cursor"))
        return delivery
    delivery = exchange(cursor=cursor)
    attempted = set()
    last_advance = None
    for index in range(max_exchanges):
        if delivery.get("exit_code") != 0:
            return delivery
        result = delivery.get("result")
        # The existing CLI returns prepare-host as {prepared_host,status};
        # keep the actual packet intact, consume the nested native status.
        prepared = isinstance(result, dict) and isinstance(result.get("prepared_host"), dict)
        status = result.get("status") if prepared else result
        if not isinstance(status, dict) or status.get("goal_identity") != goal_identity:
            raise AdmissionError("OWNER_NATIVE_CONSUMER_GOAL_MISMATCH")
        native = status.get("native_work")
        if not isinstance(native, dict) or native.get("goal_identity") != goal_identity:
            raise AdmissionError("OWNER_NATIVE_CONSUMER_RESULT_INVALID")
        revision = status["snapshot_revision"]
        if native.get("snapshot_revision") != revision:
            raise AdmissionError("OWNER_NATIVE_CONSUMER_RESULT_INVALID")
        # Return actual result/evaluation events before requesting more work.
        # A callback failure does not imply delivery or authorize a replay.
        progress = deepcopy(native)
        if prepared:
            instruction = result.get("prepared_host_instruction")
            if not isinstance(instruction, dict) or instruction.get("dispatch_authorized") is not False:
                raise AdmissionError("OWNER_NATIVE_PREPARED_INSTRUCTION_INVALID")
            progress["prepared_host_instruction"] = deepcopy(instruction)
        progress_sink(progress)
        if status.get("phase") != "ACTIVE" or index + 1 == max_exchanges:
            return delivery
        cursor = native["progress_cursor"]
        work = native.get("work", [])
        # A saved candidate is independent readback, not another Tool request.
        # Consume the exact Runtime packet; its own CAS/identity/authority
        # checks still control evaluation and newly eligible work.
        reconcile = native.get("reconcile_candidates", [])
        if not isinstance(reconcile, list):
            raise AdmissionError("OWNER_NATIVE_RECONCILE_PACKET_INVALID")
        selected = None
        seen = set()
        for packet in reconcile:
            identity = packet.get("candidate_identity") if isinstance(packet, dict) else None
            if (not isinstance(packet, dict)
                    or set(packet) != {"action", "stage", "snapshot_revision", "candidate_identity"}
                    or packet["stage"] != "RECONCILE_EXISTING_CANDIDATE"
                    or type(packet["snapshot_revision"]) is not int or packet["snapshot_revision"] != revision
                    or not isinstance(packet["action"], str) or not packet["action"]
                    or not isinstance(identity, dict)
                    or set(identity) != {"operation_id", "goal_identity", "action_digest"}
                    or identity["goal_identity"] != goal_identity
                    or any(not isinstance(identity[k], str) or not identity[k]
                           for k in ("operation_id", "action_digest"))
                    or identity["operation_id"] in seen):
                raise AdmissionError("OWNER_NATIVE_RECONCILE_PACKET_INVALID")
            seen.add(identity["operation_id"])
            # Do not repeat an unresolved candidate just because another
            # independent operation changed the snapshot revision.
            key = ("reconcile", identity["operation_id"])
            if selected is None and key not in attempted:
                selected = packet
        if selected is not None:
            identifier = selected["candidate_identity"]["operation_id"]
            attempted.add(("reconcile", identifier))
            delivery = exchange(cursor=cursor, work_command=deepcopy(selected))
            continue
        def control_key(w):
            # A fresh unclaimed packet at a new revision is not a replay of an
            # effect. Already reserved Host operations keep their stable key.
            base=(w.get("action"),w.get("stage"),w.get("operation_id"))
            return base+(revision,) if w.get("stage")=="CLAIM_BEFORE_WORK" else base
        control = next((w for w in work if w.get("stage") in
                        ("CLAIM_BEFORE_WORK", "ADVANCE_AUTHORIZED_HOST")
                        and control_key(w) not in attempted), None)
        if control is not None:
            key = control_key(control)
            attempted.add(key)
            command = {"action": control["action"], "stage": control["stage"], "snapshot_revision": revision}
            if control["stage"] != "CLAIM_BEFORE_WORK":
                command["candidate_identity"] = deepcopy(control["candidate_identity"])
            delivery = exchange(cursor=cursor, work_command=command)
            continue
        # Manual preparation is needed only when the existing automatic
        # owner-source path cannot proceed. Read the exact source through the
        # separately admitted consumer; the Runtime still checks its digest
        # and Host preflight. An unavailable source does not authorize a send.
        if prepare_source is not None:
            for item in work:
                key = (item.get("action"), item.get("stage"), item.get("operation_id"))
                if item.get("stage") not in ("PREPARE_HOST_BEFORE_SEND", "REPREPARE_HOST_BEFORE_SEND",
                                               "INSPECT_HOST_CONTRACT_BEFORE_REPREPARE") or key in attempted:
                    continue
                attempted.add(key)
                source = prepare_source(deepcopy(item))
                if source is None:
                    continue
                if not isinstance(source, str):
                    raise AdmissionError("OWNER_NATIVE_CONSUMER_SOURCE_INVALID")
                command = {"action":item["action"], "stage":item["stage"], "snapshot_revision":revision,
                           "candidate_identity":deepcopy(item["candidate_identity"]), "source":source}
                delivery = exchange(cursor=cursor, work_command=command)
                break
            else:
                command = None
            if command is not None:
                continue
        # An unavailable original in one lane does not end other eligible
        # lanes. Respect the existing three-work limit and never replay an ID.
        submitted = False
        eligible = [w for w in work if w.get("stage") in ("EXECUTE_MAPPED_WORK", "RECOVER_ORIGINAL_HOST_RESULT")
                    and w.get("operation_id") and w["operation_id"] not in attempted]
        for start in range(0, len(eligible), 3):
            batch = eligible[start:start+3]
            attempted.update(w["operation_id"] for w in batch)
            returned = consume_work(deepcopy(batch))
            # The actual mapped trial executor can return its exact measured
            # original alongside the existing strict candidate envelope. The
            # original is NOT a candidate field or a successful observation.
            # Deliver its bytes to the same existing owner progress sink,
            # which owns retention and the separately authorized comparison
            # inventory. No measurement is guessed by the Runtime.
            candidates, trial_originals = returned, {}
            if isinstance(returned, dict) and set(returned) == {"candidates", "comparison_originals"}:
                candidates, trial_originals = returned["candidates"], returned["comparison_originals"]
            if candidates is None:
                candidates = {}
            by_action = {w["action"]: w for w in batch}
            if not isinstance(candidates, dict) or not set(candidates) <= set(by_action):
                raise AdmissionError("OWNER_NATIVE_CONSUMER_CANDIDATE_SCOPE_INVALID")
            for action, candidate in candidates.items():
                identity = by_action[action]["candidate_identity"]
                if (not isinstance(candidate, dict) or set(candidate) != set(identity) | {"result"}
                        or any(candidate.get(k) != value for k, value in identity.items())
                        or not isinstance(candidate["result"], dict)):
                    raise AdmissionError("OWNER_NATIVE_CONSUMER_CANDIDATE_IDENTITY_INVALID")
            if not isinstance(trial_originals, dict) or not set(trial_originals) <= set(by_action):
                raise AdmissionError("OWNER_TRIAL_ORIGINAL_SCOPE_INVALID")
            if trial_originals:
                import hashlib
                originals = []
                for action, raw in trial_originals.items():
                    packet = by_action[action]
                    spec = packet.get("owner_trial")
                    if not isinstance(spec, dict) or not isinstance(raw, str):
                        raise AdmissionError("OWNER_TRIAL_ORIGINAL_SCOPE_INVALID")
                    try:
                        data = raw.encode("utf-8")
                        if not 0 < len(data) <= 1048576:
                            raise ValueError("size")
                        def unique(pairs):
                            value = {}
                            for k, v in pairs:
                                if k in value:
                                    raise ValueError("duplicate key")
                                value[k] = v
                            return value
                        def invalid(_):
                            raise ValueError("nonfinite")
                        value = json.loads(data, object_pairs_hook=unique, parse_constant=invalid)
                    except (UnicodeError, ValueError, TypeError):
                        raise AdmissionError("OWNER_TRIAL_ORIGINAL_INVALID") from None
                    fields = ("pair_id", "engine", "condition", "required_requirements")
                    if (not isinstance(value, dict) or any(k not in spec or value.get(k) != spec[k] for k in fields)
                            or value.get("run_identity") != packet["operation_id"]):
                        raise AdmissionError("OWNER_TRIAL_ORIGINAL_IDENTITY_INVALID")
                    # The independent comparison evaluator owns validation
                    # of metrics, originals, conditions, execution receipts,
                    # inventory and acceptance. Preserve even censored/failed
                    # attempts; do not infer their values or rewrite the bytes.
                    originals.append({"action": action, "operation_id": packet["operation_id"],
                        "goal_identity": goal_identity, "action_digest": packet["candidate_identity"]["action_digest"],
                        "original_json": raw, "sha256": hashlib.sha256(data).hexdigest()})
                progress_sink({**deepcopy(native), "comparison_trial_originals": originals})
            if not candidates:
                continue
            delivery = exchange(cursor=cursor, candidates=candidates)
            submitted = True
            break
        if submitted:
            continue
        # Mechanical continuation belongs to the same Runtime. No polling or
        # retry of an unresolved external effect merely because it is pending.
        if not work and native.get("next_step") == "CONTINUE_EXISTING_RUNTIME" and last_advance != revision:
            last_advance = revision
            delivery = exchange(cursor=cursor)
            continue
        # The same work consumer must be able to resolve an explicit Runtime
        # review instead of ending the native/producer loop at this boundary.
        # Do not infer a proposal or bypass the installed replan checks.
        if not work and native.get("next_step") == "CONTINUATION_REVIEW_REQUIRED":
            review = (native.get("continuation_review") or {}).get("gpt_review_packet")
            if review is not None:
                if (not isinstance(review, dict) or review.get("operation") != "replan"
                        or review.get("goal_identity") != goal_identity
                        or type(review.get("expected_revision")) is not int
                        or review["expected_revision"] != revision):
                    raise AdmissionError("OWNER_NATIVE_CONSUMER_REVIEW_INVALID")
                key = ("replan", revision)
                if key not in attempted:
                    attempted.add(key)
                    proposal = consume_work([deepcopy(review)])
                    if proposal is not None and proposal != {}:
                        if not isinstance(proposal, dict):
                            raise AdmissionError("OWNER_NATIVE_CONSUMER_REVIEW_INVALID")
                        delivery = exchange(cursor=cursor, work_command={
                            "operation":"replan","expected_revision":revision,
                            "goal_identity":goal_identity,"proposal":proposal})
                        continue
        # Exact source preparation and any unsupported capability remain in
        # the returned native packet for the existing separately admitted caller.
        return delivery
    return delivery



CONTINUING_OWNER_PRODUCERS = frozenset({"bind-owner-delivery-hosts", "bind-owner-native-work",
               "bind-owner-successor", "bind-owner-host-effect",
               "reconcile-owner-admission", "reconcile-owner-checkpoint",
               "reconcile-owner-comparison", "reconcile-owner-delivery",
               "reconcile-owner-zero", "reconcile-owner-formal-audit", "reconcile-owner-adoption"})


def continue_registered_owner_producer(expected_head, *, session, expected_sha, candidate_module,
                                       owner_admission, capabilities, goal_identity, owner_control,
                                       consume_work=None, progress_sink=None, prepare_source=None, max_exchanges=50):
    """Join an explicit owner producer to the same admitted native consumer.

    The producer retains all existing mapping, readback and effect gates.
    Restore, reserve-only, adoption and rollback are not implicit continuations.
    Never replay a producer or advance a paused or unprojected result.
    An interactive caller without an in-process Tool callback receives the
    original native packet and cursor for the next separately admitted exchange.
    """
    from copy import deepcopy
    allowed = CONTINUING_OWNER_PRODUCERS
    if (not isinstance(owner_control, dict) or owner_control.get("operation") not in allowed
            or type(owner_control.get("expected_revision")) is not int
            or not isinstance(goal_identity, str) or not goal_identity):
        raise AdmissionError("OWNER_PRODUCER_CONTROL_INVALID")
    if ((consume_work is not None and (not callable(consume_work) or not callable(progress_sink)))
            or (progress_sink is not None and not callable(progress_sink))
            or (prepare_source is not None and (consume_work is None or not callable(prepare_source)))
            or type(max_exchanges) is not int or not 1 <= max_exchanges <= 50):
        raise AdmissionError("OWNER_NATIVE_CONSUMER_CAPABILITIES_REQUIRED")
    context = dict(session=session, expected_sha=expected_sha, candidate_module=candidate_module,
                   owner_admission=owner_admission, capabilities=capabilities)
    before = launch_registered_owner(expected_head, **context, argv=["status"])
    status = before.get("result") if before.get("exit_code") == 0 else None
    if (not isinstance(status, dict) or status.get("goal_identity") != goal_identity
            or status.get("snapshot_revision") != owner_control["expected_revision"]
            or status.get("phase") != "ACTIVE"):
        raise AdmissionError("OWNER_PRODUCER_CURRENT_MISMATCH")
    if owner_control["operation"] in ("bind-owner-delivery-hosts", "bind-owner-host-effect"):
        # The existing producers own the exact source originals. Their
        # registered operation validates/authorizes the mapping, then advances
        # immediately. Supply the original during that advance. No new
        # authority, persistence or effect route is introduced.
        from hashlib import sha256
        source_reader = capabilities.get("owner_host_source_reader")
        parent = owner_control.get("action_name")
        both = owner_control["operation"] == "bind-owner-delivery-hosts"
        specs = (deepcopy(owner_control.get("host_specs")) if both else
                 {"single": {k: deepcopy(owner_control.get(k)) for k in ("draft", "language", "source", "source_ref")}})
        if (not callable(source_reader) or not isinstance(parent, str) or not parent
                or not isinstance(specs, dict) or set(specs) != ({"gserver", "contabo"} if both else {"single"})):
            raise AdmissionError("OWNER_BOTH_HOSTS_CAPABILITIES_REQUIRED" if both else "OWNER_HOST_SOURCE_READER_UNCONNECTED")
        for spec in specs.values():
            if (not isinstance(spec, dict) or set(spec) != {"draft", "language", "source", "source_ref"}
                    or not isinstance(spec["source"], str)):
                raise AdmissionError("OWNER_HOST_SOURCE_INVALID")
        def read_mapped_source(action, intent, deadline):
            # Only this invocation's exact mapped children may use the source.
            # Older/reconnected operations retain the independent reader.
            name = intent.get("action", "")
            if both:
                relation = action.get("owner_delivery_parent", {})
                if relation.get("action") != parent:
                    return source_reader(action, intent, deadline)
                target = relation.get("target")
                if target not in specs or relation.get("kind") != "both-hosts":
                    raise ValueError("OWNER_BOTH_HOSTS_PACKET_INVALID")
                expected_name = parent + "-actual-" + target
            else:
                if not isinstance(name, str) or not name.startswith(parent + "-host-"):
                    return source_reader(action, intent, deadline)
                target = "single"
                # Reconstruct the exact existing bind_owner_host_effect
                # replacement identity before its checkpoint name is rebound.
                mapped = deepcopy(action)
                mapped["host_request"]["draft"]["chat_decision_checkpoint"]["remaining_actions"] = [parent]
                suffix = sha256(json.dumps(mapped, ensure_ascii=False, sort_keys=True,
                    separators=(",", ":"), allow_nan=False).encode()).hexdigest()[:12]
                expected_name = parent + "-host-" + suffix
            spec = specs[target]
            request = action.get("host_request", {})
            binding = intent.get("binding", {})
            draft = deepcopy(spec["draft"])
            draft["chat_decision_checkpoint"]["remaining_actions"] = [expected_name]
            if (name != expected_name or not intent.get("id") or binding.get("id") != intent["id"]
                    or binding.get("goal_identity") != goal_identity
                    or action.get("source_revision") != expected_sha
                    or action.get("owner_host_source_ref") != spec["source_ref"]
                    or request.get("language") != spec["language"]
                    or request.get("draft") != draft
                    or request.get("source_sha256") != sha256(spec["source"].encode()).hexdigest()):
                # Runtime catches this source validation error and preserves
                # the existing operation for independent recovery.
                raise ValueError("OWNER_HOST_SOURCE_MISMATCH")
            return spec["source"]
        # Mapping, route, admission, CAS, preflight and receipt gates remain
        # mandatory. Only the original source supplier changes.
        context["capabilities"] = {**capabilities, "owner_host_source_reader": read_mapped_source}
    original = launch_registered_owner(expected_head, **context, argv=[], owner_control=owner_control)
    returned = {"owner_result": original, "native_delivery": None}
    status = original.get("status") if isinstance(original, dict) else None
    if not isinstance(status, dict) or status.get("goal_identity") != goal_identity:
        raise AdmissionError("OWNER_PRODUCER_RESULT_MISMATCH")
    native = status.get("native_work")
    if (not isinstance(native, dict) or native.get("goal_identity") != goal_identity
            or native.get("snapshot_revision") != status.get("snapshot_revision")):
        raise AdmissionError("OWNER_NATIVE_CONSUMER_RESULT_INVALID")
    if progress_sink is not None:
        progress_sink(deepcopy(native))
    if (original.get("projection") is None or status.get("phase") != "ACTIVE"
            or owner_control["operation"] == "reconcile-owner-adoption"):
        # T26's genuine decision is a separate boundary. Deliver it, never
        # imply that T27 has been authorized by this continuation caller.
        return returned
    if consume_work is None:
        # The result sink is the actual interactive caller's delivery path.
        # No tool effect or body delivery is inferred here.
        return returned
    if not native.get("work") and native.get("next_step") not in (
            "CONTINUE_EXISTING_RUNTIME", "CONTINUATION_REVIEW_REQUIRED"):
        return returned
    returned["native_delivery"] = consume_registered_owner_session(
        expected_head, **context, goal_identity=goal_identity,
        consume_work=consume_work, progress_sink=progress_sink, prepare_source=prepare_source,
        cursor=native["progress_cursor"], max_exchanges=max_exchanges)
    return returned



# Fixed candidate module inventory at the trusted maintenance boundary.
# Do not derive executable module names or paths from the caller.
OWNER_CANDIDATE_MODULES = (
    "cu40_next_runtime", "cu40_next_protected_store", "cu40_next_isolated_store",
    "cu40_next_installed", "cu40_next_cli", "cu40_next_adapters", "cu40_next_current",
    "cu40_next_formal", "cu40_next_host_packet", "cu40_next_comparison",
    "cu40_next_bootstrap", "cu40_next_preflight", "cu40_next_parallel",
)


def _fixed_owner_current(entry, project, owner_job, project_control, authorize, revision):
    """Read the actual owning Current before executing any candidate module."""
    import importlib
    import _imp
    import hashlib
    provider = ROOT / "scripts"
    source = provider / "gace_project_current_recovery.py"
    name = "gace_project_current_recovery"
    _imp.acquire_lock()
    original_path = list(sys.path)
    try:
        if (source.resolve(strict=True) != source or
                owner_job.committed_text(ROOT, "scripts/" + source.name) != source.read_text(encoding="utf-8")):
            raise AdmissionError("OWNER_RUNTIME_PROVIDER_SOURCE_UNVERIFIED")
        loaded = sys.modules.get(name)
        if loaded is not None and Path(getattr(loaded, "__file__", "")).resolve() != source:
            raise AdmissionError("OWNER_RUNTIME_PROVIDER_SOURCE_UNVERIFIED")
        sys.path.insert(0, str(provider))
        reader = importlib.import_module(name)
        if Path(reader.__file__).resolve() != source:
            raise AdmissionError("OWNER_RUNTIME_PROVIDER_SOURCE_UNVERIFIED")
        report = reader.recover("PVT_kwHODOQFoM4BEJII", fetch_issue=reader.gh_issue,
                                issue_urls=[entry["owner_current"]], include_body=True)
    finally:
        sys.path[:] = original_path
        _imp.release_lock()
    items = report.get("issue_items", [])
    if len(items) != 1:
        raise AdmissionError("OWNER_RUNTIME_ADMISSION_DENIED")
    current = items[0]
    if (not project_control.registered_owner_current_matches(entry, current)
            or project["item_id"] != current["item_id"] or current.get("state") != "OPEN"
            or current.get("recovery") != "READY_FOR_OWNER_CURRENT_RECHECK"
            or current.get("missing_fields") or current.get("fields", {}).get("Project state mismatch") == "YES"
            or not isinstance(current.get("current_body"), str)
            or hashlib.sha256(current["current_body"].encode()).hexdigest() != current.get("current_body_sha256")
            or not callable(authorize) or authorize(current, revision) is not True):
        raise AdmissionError("OWNER_RUNTIME_ADMISSION_DENIED")
    return current


def _load_fixed_owner_candidate(root, entry, revision, owner_job):
    """Load only the committed, independently admitted CU445 checkout.

    This is the existing maintenance process's missing cold-start call site,
    never the ordinary socket handler. Registration alone is not admission:
    compose_registered_owner verifies the actual owner's decision first.
    """
    import importlib
    import _imp
    root = Path(root)
    scripts = root / "scripts"
    if root != ROOT / ".worktrees/cu445" or scripts.resolve(strict=True) != scripts:
        raise AdmissionError("OWNER_RUNTIME_SOURCE_UNVERIFIED")
    _imp.acquire_lock()
    original_path = list(sys.path)
    prior = set(sys.modules)
    try:
        owner_job.check_head(root, entry, revision)
        dirty = owner_job.git(root, "status", "--porcelain", "--untracked-files=all", "--", "scripts")
        if dirty.returncode or dirty.stdout.strip():
            raise AdmissionError("OWNER_RUNTIME_SOURCE_DIRTY")
        # Verify the whole fixed runtime inventory before importing anything.
        for name in OWNER_CANDIDATE_MODULES:
            path = scripts / (name + ".py")
            if (path.resolve(strict=True) != path or
                    owner_job.committed_text(root, "scripts/" + path.name) != path.read_text(encoding="utf-8")):
                raise AdmissionError("OWNER_RUNTIME_SOURCE_UNVERIFIED")
            loaded = sys.modules.get(name)
            if loaded is not None and Path(getattr(loaded, "__file__", "")).resolve() != path:
                raise AdmissionError("OWNER_RUNTIME_SOURCE_UNVERIFIED")
        # Resolve the fixed inventory through a source-only loader. The normal
        # Python cache may otherwise run stale bytecode from a prior checkout.
        from importlib.machinery import SourceFileLoader
        from importlib.util import spec_from_file_location
        import hashlib
        class VerifiedCandidateLoader(SourceFileLoader):
            def get_code(self, fullname):
                path = scripts / (fullname + ".py")
                raw = path.read_bytes()
                if (path.resolve(strict=True) != path or owner_job.committed_text(
                        root, "scripts/" + path.name).encode("utf-8") != raw):
                    raise AdmissionError("OWNER_RUNTIME_SOURCE_UNVERIFIED")
                self.cu445_verified_source_sha256 = hashlib.sha256(raw).hexdigest()
                return self.source_to_code(raw, str(path))
        class VerifiedCandidateFinder:
            def find_spec(self, fullname, path=None, target=None):
                if fullname not in OWNER_CANDIDATE_MODULES:
                    return None
                source = scripts / (fullname + ".py")
                return spec_from_file_location(fullname, source,
                    loader=VerifiedCandidateLoader(fullname, str(source)))
        for name in OWNER_CANDIDATE_MODULES:
            loaded = sys.modules.get(name)
            if loaded is not None:
                source = scripts / (name + ".py")
                loader = getattr(getattr(loaded, "__spec__", None), "loader", None)
                if getattr(loader, "cu445_verified_source_sha256", None) != hashlib.sha256(source.read_bytes()).hexdigest():
                    raise AdmissionError("OWNER_RUNTIME_SOURCE_UNVERIFIED")
        finder = VerifiedCandidateFinder()
        sys.meta_path.insert(0, finder)
        sys.path.insert(0, str(scripts))
        candidate = importlib.import_module("cu40_next_installed")
        # Later native operations import these same fixed modules on demand.
        # Preload the already verified inventory while its fixed path is in
        # scope, then restore sys.path before returning to the owner.
        for name in OWNER_CANDIDATE_MODULES:
            module = importlib.import_module(name)
            if Path(module.__file__).resolve() != scripts / (name + ".py"):
                raise AdmissionError("OWNER_RUNTIME_SOURCE_UNVERIFIED")
        if (Path(candidate.__file__).resolve() != scripts / "cu40_next_installed.py"
                or tuple(candidate.MODULES) != OWNER_CANDIDATE_MODULES
                or candidate.candidate_revision() != revision):
            raise AdmissionError("OWNER_RUNTIME_SOURCE_UNVERIFIED")
        owner_job.check_head(root, entry, revision)
        return candidate
    except Exception:
        # Do not leave a partly loaded candidate in the owner process after
        # a failed import or source verification. Existing modules stay put.
        for name in OWNER_CANDIDATE_MODULES:
            if name not in prior:
                sys.modules.pop(name, None)
        raise
    finally:
        if "finder" in locals() and finder in sys.meta_path:
            sys.meta_path.remove(finder)
        sys.path[:] = original_path
        _imp.release_lock()


# Existing protected readers can consume an exact original selected by the
# trusted owner without requiring the owner to implement a second file reader.
_OWNER_ORIGINAL_LOCATORS = {
    "admission_original_reader": "admission_decision_locator_reader",
    "checkpoint_original_reader": "checkpoint_original_locator_reader",
    "owner_host_source_reader": "owner_host_source_locator_reader",
    "work_receipt_reader": "work_receipt_locator_reader",
}


def _owner_original_capability_available(context, name):
    direct = getattr(context, name, None)
    locator = getattr(context, _OWNER_ORIGINAL_LOCATORS.get(name, ""), None)
    return ((callable(direct) and locator is None) or
            (direct is None and callable(locator)))


def _bind_owner_original_readers(context, candidate, root, entry, revision, owner_job):
    """Resolve actual owner-selected originals through existing read-only routes.

    Locators are trusted in-process capabilities, never caller JSON. Neither
    finding a file nor reading a frozen snapshot provides a decision or grant.
    Missing originals stay unresolved; no ledger, new writer or fallback is made.
    """
    import hashlib
    from copy import deepcopy
    runtime = sys.modules.get("cu40_next_runtime")
    store = sys.modules.get("cu40_next_protected_store")
    current = sys.modules.get("cu40_next_current")
    result = {}

    class OriginalReadbackError(AdmissionError, RuntimeError):
        """Preserve the provider diagnostic and the Runtime recovery contract."""

    def checked_reader(reader):
        def read(*args):
            try:
                return reader(*args)
            except AdmissionError as exc:
                raise OriginalReadbackError(str(exc)) from None
            except (OSError, RuntimeError, ValueError, TypeError, KeyError):
                raise
            except Exception:
                # A locator or registered checkout can become unavailable.
                # Do not expose backend details or terminate independent work.
                raise OriginalReadbackError("OWNER_ORIGINAL_READBACK_UNAVAILABLE") from None
        return read

    for name, locator_name in _OWNER_ORIGINAL_LOCATORS.items():
        direct = getattr(context, name, None)
        locator = getattr(context, locator_name, None)
        if locator is None:
            result[name] = direct
            continue
        if direct is not None or not callable(locator):
            raise AdmissionError("OWNER_ORIGINAL_CAPABILITY_BINDING_MISMATCH")
        if (runtime is None or not callable(getattr(runtime, "digest", None))
                or Path(getattr(runtime, "__file__", "")).resolve() != root / "scripts/cu40_next_runtime.py"):
            raise AdmissionError("OWNER_RUNTIME_SOURCE_UNVERIFIED")
        if name in ("admission_original_reader", "checkpoint_original_reader", "work_receipt_reader"):
            if not callable(getattr(candidate, "_read_owner_private_record", None)):
                raise AdmissionError("OWNER_ORIGINAL_LEDGER_READER_UNAVAILABLE")
        def ledger(pin):
            if (not isinstance(pin, dict) or set(pin) != {"root", "name", "record_sha256"}
                    or not isinstance(pin["root"], str) or not Path(pin["root"]).is_absolute()
                    or not isinstance(pin["name"], str) or not re.fullmatch(r"[A-Za-z0-9_.-]+[.]json", pin["name"])
                    or not re.fullmatch(r"[a-f0-9]{64}", str(pin["record_sha256"]))):
                raise AdmissionError("OWNER_ORIGINAL_LEDGER_LOCATOR_INVALID")
            directory = Path(pin["root"])
            record = candidate._read_owner_private_record(directory, directory / pin["name"])
            if runtime.digest(record) != pin["record_sha256"]:
                raise AdmissionError("OWNER_ORIGINAL_LEDGER_DIGEST_MISMATCH")
            return record
        if name == "admission_original_reader":
            def read_admission(action, intent, candidate_result, locate=locator):
                if action.get("owner_current") != entry["owner_current"] or intent.get("payload_digest") != runtime.digest(action):
                    raise AdmissionError("OWNER_ADMISSION_ORIGINAL_SCOPE_MISMATCH")
                pin = locate(deepcopy(action), deepcopy(intent), deepcopy(candidate_result))
                if pin is None:
                    return None
                proof = ledger(pin)
                # The existing registered_admission_original_reader independently
                # joins this decision with actual registration and intent facts.
                if set(proof) != {"record", "source_revision"} or proof["source_revision"] != action.get("source_revision"):
                    raise AdmissionError("OWNER_ADMISSION_ORIGINAL_SCOPE_MISMATCH")
                return proof
            result[name] = checked_reader(read_admission)
        elif name == "checkpoint_original_reader":
            if (store is None or current is None or
                    Path(getattr(store, "__file__", "")).resolve() != root / "scripts/cu40_next_protected_store.py" or
                    Path(getattr(current, "__file__", "")).resolve() != root / "scripts/cu40_next_current.py"):
                raise AdmissionError("OWNER_RUNTIME_SOURCE_UNVERIFIED")
            def read_checkpoint(facts, locate=locator):
                if facts.get("owner_current") != entry["owner_current"]:
                    raise AdmissionError("OWNER_CHECKPOINT_ORIGINAL_SCOPE_MISMATCH")
                pin = locate(deepcopy(facts))
                if (not isinstance(pin, dict) or set(pin) != {"binding", "projection_original"}
                        or not isinstance(pin["binding"], dict) or pin["binding"].get("owner_current") != entry["owner_current"]
                        or pin["binding"].get("project_item_id") != entry["project_item"]
                        or pin["binding"].get("mutation_owner") != entry["mutation_owner"]
                        or pin["binding"].get("change_unit") != entry["change_unit"]):
                    raise AdmissionError("OWNER_CHECKPOINT_ORIGINAL_LOCATOR_INVALID")
                original = store.ProtectedStore.read_frozen_original(pin["binding"],
                    snapshot_sha256=facts["snapshot_sha256"], snapshot_revision=facts["snapshot_revision"],
                    goal_identity=facts["goal_identity"])
                record = ledger(pin["projection_original"])
                projection = current.validate_projection(record.get("projection"))
                loc = {"namespace": pin["binding"]["namespace"], "writer_epoch": pin["binding"]["writer_epoch"],
                       "snapshot_sha256": facts["snapshot_sha256"]}
                if (projection != current.host_projection(original["snapshot"], loc)
                        or record.get("revision") != facts["snapshot_revision"] or record.get("snapshot_sha256") != facts["snapshot_sha256"]
                        or record.get("protected_store_readback_verified") is not True
                        or record.get("atomic_writer_verified") is not False or record.get("dispatch_authorized") is not False
                        or not re.fullmatch(r"[a-f0-9]{64}", str(record.get("current_body_sha256")))):
                    raise AdmissionError("OWNER_CHECKPOINT_ORIGINAL_PROJECTION_MISMATCH")
                # Pass the retained independent record unchanged, not a
                # projection reconstructed from the frozen snapshot.
                return {"snapshot": original["snapshot"], "record": record}
            result[name] = checked_reader(read_checkpoint)
        elif name == "work_receipt_reader":
            # Reuse the independently retained work receipt, not candidate
            # result text or inferred elapsed time. The locator is supplied by
            # the actual owner and the existing private reader checks its file
            # ownership, placement and bytes. Runtime.validate_receipt remains
            # the independent shape/resource/interval check at settlement.
            def read_work_receipt(action, intent, observation, locate=locator):
                if (action.get("owner_current") != entry["owner_current"]
                        or intent.get("payload_digest") != runtime.digest(action)
                        or getattr(observation, "kind", None) != "OBSERVED"
                        or not isinstance(intent.get("id"), str)
                        or not intent["id"]):
                    raise AdmissionError("OWNER_WORK_RECEIPT_ORIGINAL_SCOPE_MISMATCH")
                pin = locate(deepcopy(action), deepcopy(intent), deepcopy(observation))
                if pin is None:
                    return None
                record = ledger(pin)
                if (not isinstance(record, dict)
                        or record.get("operation_id") != intent["id"]
                        or record.get("action_digest") != intent["payload_digest"]
                        or record.get("scope") != "ADMITTED_TOOL"
                        or record.get("kind") != action.get("work_kind")):
                    raise AdmissionError("OWNER_WORK_RECEIPT_ORIGINAL_SCOPE_MISMATCH")
                return record
            result[name] = checked_reader(read_work_receipt)
        else:
            def read_source(action, intent, deadline, locate=locator):
                if (action.get("owner_current") != entry["owner_current"]
                        or action.get("source_revision") != revision
                        or intent.get("payload_digest") != runtime.digest(action)
                        or not isinstance(action.get("host_request"), dict)
                        or not re.fullmatch(r"[a-f0-9]{64}", str(action.get("owner_host_source_ref")))):
                    raise AdmissionError("OWNER_HOST_SOURCE_SCOPE_MISMATCH")
                pin = locate(deepcopy(action), deepcopy(intent))
                if (not isinstance(pin, dict) or set(pin) != {"source_ref", "revision", "path", "blob_sha"}
                        or pin["source_ref"] != action["owner_host_source_ref"] or pin["revision"] != revision
                        or not isinstance(pin["path"], str) or not re.fullmatch(r"[A-Za-z0-9_./-]{1,512}", pin["path"])
                        or any(v in ("", ".", "..", ".git") for v in pin["path"].split("/"))
                        or not SHA.fullmatch(str(pin["blob_sha"]))):
                    raise AdmissionError("OWNER_HOST_SOURCE_LOCATOR_INVALID")
                owner_job.check_head(root, entry, revision)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise AdmissionError("OWNER_HOST_SOURCE_DEADLINE_EXCEEDED")
                # Read the committed blob, never a mutable checkout file.
                raw = subprocess.run(["git", "-C", str(root), "show", revision + ":" + pin["path"]],
                    check=True, capture_output=True, timeout=min(10, remaining)).stdout
                if (not 0 < len(raw) <= 180000 or hashlib.sha1(b"blob " + str(len(raw)).encode() + bytes([0]) + raw).hexdigest() != pin["blob_sha"]
                        or hashlib.sha256(raw).hexdigest() != action["host_request"].get("source_sha256")):
                    raise AdmissionError("OWNER_HOST_SOURCE_DIGEST_MISMATCH")
                owner_job.check_head(root, entry, revision)
                return raw.decode("utf-8")
            result[name] = checked_reader(read_source)
    return result


def compose_registered_owner(expected_head, context):
    """Compose the existing owner-local operation from its actual authority.

    This is an in-process maintenance entry, not a socket/JSON contract. The
    committed registration selects the candidate, and the existing owner
    supplies its independent readers and decisions. No grant is constructed
    from the registration or from the candidate's own claims.
    """
    preflight(expected_head)
    import sys
    owner_job, project_control, deploy_owner = _owner_provider_modules()
    session = getattr(context, "session", None)
    revision = getattr(context, "expected_sha", None)
    candidate = getattr(context, "candidate_module", None)
    if (not isinstance(session, str) or not owner_job.REQ_ID.fullmatch(session)
            or not isinstance(revision, str) or not SHA.fullmatch(revision)
            or (candidate is not None and sys.modules.get("cu40_next_installed") is not candidate)):
        raise AdmissionError("OWNER_LAUNCH_CONTEXT_INVALID")
    repository = "G-ACE-inc/server-core"
    policy = owner_job.load_policy(ROOT)
    entry = owner_job.select_registered_checkout(repository, policy["registered_repositories"][repository],
                    {"session": session, "expected_sha": revision}, policy)
    if (not entry.get("candidate_binding_sha256") or entry.get("expected_sha") != revision
            or session not in entry.get("sessions", []) or entry.get("owner_current") !=
            "https://github.com/G-ACE-inc/server-core/issues/445"
            or entry.get("change_unit") != "CU445" or entry.get("mutation_owner") != "GPT_CHAT"):
        raise AdmissionError("OWNER_RUNTIME_EXACT_SESSION_REQUIRED")
    root = owner_job.check_registered_root(entry, ROOT)
    owner_job.check_head(root, entry, revision)
    owner_job.verify_candidate_origin(root, repository, entry)
    contract = json.loads(owner_job.committed_text(ROOT, "operations/github-project-control.json"))
    project = project_control.read_registered_owner_project(entry, contract)
    authorize = getattr(context, "owner_admission", None)
    if candidate is None:
        # An actual authenticated owner can start the fixed candidate from
        # the already registered checkout, without a caller pre-import.
        _fixed_owner_current(entry, project, owner_job, project_control, authorize, revision)
        # The required capabilities must be real before candidate execution.
        required = ("store_authority_reader", "route_authorizer", "projection_authorizer",
                    "transfer_authorizer", "admission_original_reader", "checkpoint_original_reader",
                    "owner_host_source_reader")
        # The fixed, independently verified candidate may supply the existing
        # registered patch ledger reader when neither owner form is supplied.
        # A supplied direct reader or locator must still pass the owner checks.
        work_direct = getattr(context, "work_receipt_reader", None)
        work_locator = getattr(context, "work_receipt_locator_reader", None)
        if work_direct is not None or work_locator is not None:
            required += ("work_receipt_reader",)
        if (any(not _owner_original_capability_available(context, k) for k in required)
                or not isinstance(getattr(context, "acceptance_verifiers", None), dict)
                or not context.acceptance_verifiers
                or any(not callable(v) for v in context.acceptance_verifiers.values())):
            raise AdmissionError("OWNER_RUNTIME_CAPABILITIES_REQUIRED")
        candidate = _load_fixed_owner_candidate(root, entry, revision, owner_job)
    path = root / "scripts/cu40_next_installed.py"
    if (not getattr(candidate, "__file__", None) or Path(candidate.__file__).resolve(strict=True) != path
            or path.resolve(strict=True) != path
            or owner_job.committed_text(root, "scripts/cu40_next_installed.py") != path.read_text(encoding="utf-8")
            or not callable(getattr(candidate, "candidate_revision", None))
            or candidate.candidate_revision() != revision):
        raise AdmissionError("OWNER_RUNTIME_SOURCE_UNVERIFIED")
    current = candidate.recover_current(entry["owner_current"], entry["mutation_owner"], entry["change_unit"])["current"]
    if (not project_control.registered_owner_current_matches(entry, current)
            or project["item_id"] != current["item_id"] or not callable(authorize)
            or authorize(current, revision) is not True):
        raise AdmissionError("OWNER_RUNTIME_ADMISSION_DENIED")
    manifest = json.loads(owner_job.committed_text(root, "operations/cu40-next-adopted-source-manifest.json"))
    source_root = getattr(context, "source_root", None)
    if not isinstance(source_root, (str, Path)) or not Path(source_root).is_absolute():
        raise AdmissionError("OWNER_RUNTIME_ADOPTED_SOURCE_ROOT_REQUIRED")
    source_root = Path(source_root)
    if source_root.resolve(strict=True) != source_root:
        raise AdmissionError("OWNER_RUNTIME_ADOPTED_SOURCE_ROOT_REQUIRED")
    capabilities = {
        "owner_current": entry["owner_current"], "mutation_owner": entry["mutation_owner"],
        "change_unit": entry["change_unit"], "manifest": manifest, "source_root": source_root,
        "store_authority_reader": getattr(context, "store_authority_reader", None),
        "route_authorizer": getattr(context, "route_authorizer", None),
        "projection_authorizer": getattr(context, "projection_authorizer", None),
        "transfer_authorizer": getattr(context, "transfer_authorizer", None),
        "admission_original_reader": getattr(context, "admission_original_reader", None),
        "checkpoint_original_reader": getattr(context, "checkpoint_original_reader", None),
        "work_receipt_reader": getattr(context, "work_receipt_reader", None),
        "owner_host_source_reader": getattr(context, "owner_host_source_reader", None),
        "acceptance_verifiers": getattr(context, "acceptance_verifiers", None),
        "deploy_owner": deploy_owner,
    }
    capabilities.update(_bind_owner_original_readers(context, candidate, root, entry, revision, owner_job))
    # These are the same actual owner capabilities already used by the
    # explicit delivery producer. Carry both into ordinary native exchange
    # so its settled children can return to independent parent evaluation.
    delivery = {name: getattr(context, name, None) for name in
                ("delivery_original_reader", "delivery_original_authorizer")}
    if any(value is not None for value in delivery.values()):
        if not all(callable(value) for value in delivery.values()):
            raise AdmissionError("OWNER_DELIVERY_ORIGINAL_CAPABILITY_REQUIRED")
        capabilities.update(delivery)
    # The same actual owner comparison inventory/original/authority used by
    # explicit reconciliation now travels with ordinary native consumption.
    # An absent comparison supply holds that operation only, not other work.
    comparison = {name: getattr(context, name, None) for name in
                  ("comparison_inventory_reader", "comparison_original_reader",
                   "comparison_inventory_authorizer")}
    if (callable(comparison["comparison_inventory_reader"])
            and callable(comparison["comparison_inventory_authorizer"])):
        if comparison["comparison_original_reader"] is None:
            module = sys.modules.get("cu40_next_comparison")
            source = root / "scripts/cu40_next_comparison.py"
            if (module is not None and getattr(module, "__file__", None)
                    and Path(module.__file__).resolve() == source
                    and source.resolve(strict=True) == source
                    and owner_job.committed_text(root, "scripts/cu40_next_comparison.py") == source.read_text(encoding="utf-8")):
                comparison["comparison_original_reader"] = getattr(module, "read_comparison_host_original", None)
        if all(callable(value) for value in comparison.values()):
            capabilities.update(comparison)
    for name in ("projection_writer", "resume_authorizer", "trial_verifier", "release_verifier",
                 "continuation_catalog_reader", "source_hashes_reader", "project_changed_condition_reader",
                 "verifiers", "formal_binding"):
        value = getattr(context, name, None)
        if value is not None:
            capabilities[name] = value
    support = getattr(getattr(candidate, "InstalledRuntime", None), "supports_registered_patch_work_receipts", None)
    if capabilities.get("work_receipt_reader") is None and callable(support) and support() is True:
        capabilities = project_control.bind_registered_owner_capabilities(entry, capabilities, registered_patch_reader=True)
    else:
        capabilities = project_control.bind_registered_owner_capabilities(entry, capabilities)
    return dict(session=session, expected_sha=revision, candidate_module=candidate,
                owner_admission=authorize, capabilities=capabilities)


def systemctl_user(*args):
    try:
        result = subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        raise AdmissionError("SYSTEMD_COMMAND_FAILED") from None
    if result.returncode:
        raise AdmissionError("SYSTEMD_COMMAND_FAILED")


def install(expected_head):
    preflight(expected_head)
    if UNIT.exists():
        existing = UNIT.read_text()
        if existing in LEGACY_UNIT_TEXTS:
            tmp = UNIT.with_suffix(".service.new")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(UNIT_TEXT)
            os.replace(tmp, UNIT)
        elif existing != UNIT_TEXT:
            raise AdmissionError("EXISTING_UNIT_CONFLICT")
    else:
        UNIT.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(UNIT, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(UNIT_TEXT)
    systemctl_user("daemon-reload")
    systemctl_user("enable", "--now", SERVICE)
    systemctl_user("restart", SERVICE)
    for _ in range(20):
        if SOCKET.is_socket():
            break
        time.sleep(0.5)
    if not SOCKET.is_socket():
        raise AdmissionError("HOST_SOCKET_NOT_RUNNING")
    info = SOCKET.stat()
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o007:
        raise AdmissionError("HOST_SOCKET_ACCESS_INVALID")
    return {"state": "DEV_JOB_READY", "sha": expected_head, "socket": str(SOCKET)}


def main(argv=None, *, owner_context=None, result_sink=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--expected-head", required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--install", action="store_true")
    mode.add_argument("--owner-run", action="store_true", help="Trusted in-process maintenance context only")
    mode.add_argument("--proposal-candidate", help="Read-only CU445 registration proposal for this exact candidate SHA")
    parser.add_argument("--proposal-session", action="append", default=[],
                        help="Exact session identifier supplied by the actual owner; not an admission")
    args = parser.parse_args(argv)
    if bool(args.proposal_candidate) != bool(args.proposal_session):
        parser.error("proposal requires exact candidate and owner-supplied session together")
    if args.owner_run != (owner_context is not None) or (args.owner_run and
            (args.proposal_session or not callable(result_sink))):
        parser.error("owner-run requires trusted in-process context and result sink")
    try:
        if args.owner_run:
            context = compose_registered_owner(args.expected_head, owner_context)
            goal = getattr(owner_context, "goal_identity", None)
            cursor = getattr(owner_context, "cursor", None)
            operation = getattr(owner_context, "owner_control", None)
            candidates = getattr(owner_context, "candidates", None)
            work_command = getattr(owner_context, "work_command", None)
            consume = getattr(owner_context, "consume_work", None)
            progress = getattr(owner_context, "progress_sink", None)
            prepare = getattr(owner_context, "prepare_source", None)
            max_exchanges = getattr(owner_context, "max_exchanges", 50)
            if operation is not None:
                if candidates is not None or work_command is not None or cursor is not None:
                    raise AdmissionError("OWNER_MAINTENANCE_OPERATION_CONFLICT")
                if not isinstance(operation, dict):
                    raise AdmissionError("OWNER_PRODUCER_CONTROL_INVALID")
                # Connect existing producer-specific original/effect owners
                # at the maintenance entry. The trusted owner supplies these
                # callables; the operation carries only its mapped data.
                # Keep compatibility with existing trusted in-process callers
                # that already supplied the same callable in the control.
                kind = operation.get("operation")
                bindings = {
                    "bind-owner-delivery-hosts": {"mapping_authorizer": "mapping_authorizer"},
                    "bind-owner-native-work": {"mapping_authorizer": "mapping_authorizer"},
                    "bind-owner-host-effect": {"mapping_authorizer": "mapping_authorizer"},
                    "bind-owner-successor": {"mapping_authorizer": "mapping_authorizer",
                                             "original_reader": "successor_original_reader"},
                    "reconcile-owner-comparison": {"inventory_reader": "comparison_inventory_reader",
                        "original_reader": "comparison_original_reader", "inventory_authorizer": "comparison_inventory_authorizer"},
                    "compare-original-trials": {"inventory_reader": "comparison_inventory_reader",
                        "original_reader": "comparison_original_reader", "inventory_authorizer": "comparison_inventory_authorizer"},
                    "reserve-owner-delivery": {"original_reader": "delivery_original_reader",
                        "original_authorizer": "delivery_original_authorizer"},
                    "reconcile-owner-delivery": {"original_reader": "delivery_original_reader",
                        "original_authorizer": "delivery_original_authorizer"},
                    "reconcile-owner-zero": {"original_reader": "zero_original_reader"},
                    "restore-delivery-checkpoint": {"checkpoint_reader": "transfer_checkpoint_reader"},
                    "restore-initial": {"checkpoint_reader": "transfer_checkpoint_reader"},
                    "restore-fenced": {"checkpoint_reader": "transfer_checkpoint_reader"},
                    "rollback-delivery-canary": {"original_reader": "canary_original_reader", "legacy_reader": "legacy_reader",
                        "legacy_writer": "legacy_writer", "fence_authorizer": "fence_authorizer"},
                    "legacy-handoff": {"legacy_reader": "legacy_reader", "legacy_writer": "legacy_writer",
                        "fence_authorizer": "fence_authorizer"},
                    "reconcile-owner-adoption": {"decision_reader": "adoption_decision_reader",
                        "decision_authorizer": "adoption_decision_authorizer"},
                }
                if not isinstance(kind, str):
                    raise AdmissionError("OWNER_PRODUCER_CONTROL_INVALID")
                operation = dict(operation)
                selected_bindings = bindings.get(kind, {})
                if kind == "reconcile-owner-zero":
                    locator = getattr(owner_context, "zero_original_locator_reader", None)
                    if locator is not None:
                        if (not callable(locator) or getattr(owner_context, "zero_original_reader", None) is not None
                                or "original_reader" in operation or "original_locator_reader" in operation):
                            raise AdmissionError("OWNER_PRODUCER_CAPABILITY_BINDING_MISMATCH")
                        # The installed producer dispatch resolves the fixed
                        # canonical TGserver/Gateway original reader. Only the
                        # independently supplied locator crosses this boundary.
                        selected_bindings = {"original_locator_reader": "zero_original_locator_reader"}
                if kind in ("restore-fenced", "restore-delivery-checkpoint"):
                    locator = getattr(owner_context, "transfer_checkpoint_locator_reader", None)
                    if locator is not None:
                        if (not callable(locator) or getattr(owner_context, "transfer_checkpoint_reader", None) is not None
                                or "checkpoint_reader" in operation
                                or (kind == "restore-delivery-checkpoint" and operation.get("delivery_kind") != "cutover")):
                            raise AdmissionError("OWNER_PRODUCER_CAPABILITY_BINDING_MISMATCH")
                        module = sys.modules.get("cu40_next_protected_store")
                        candidate = context["candidate_module"]
                        source = Path(candidate.__file__).resolve().parent / "cu40_next_protected_store.py"
                        if (module is None or Path(module.__file__).resolve() != source
                                or not callable(getattr(module.ProtectedStore, "read_frozen_original", None))):
                            raise AdmissionError("OWNER_RUNTIME_SOURCE_UNVERIFIED")
                        def read_checkpoint(owner, revision, transfer_kind):
                            pin = locator(owner, revision, transfer_kind)
                            if (not isinstance(pin, dict) or set(pin) != {"binding", "snapshot_sha256", "snapshot_revision", "goal_identity"}
                                    or not isinstance(pin["binding"], dict) or pin["binding"].get("owner_current") != owner):
                                raise AdmissionError("OWNER_TRANSFER_ORIGINAL_LOCATOR_INVALID")
                            return module.ProtectedStore.read_frozen_original(**pin)
                        operation["checkpoint_reader"] = read_checkpoint
                        selected_bindings = {}
                for field, attribute in selected_bindings.items():
                    existing = operation.get(field)
                    supplied = getattr(owner_context, attribute, None)
                    if (supplied is None and existing is None and field == "original_reader"
                            and kind in ("reconcile-owner-comparison", "compare-original-trials")):
                        # Fixed read-only original path from the exact admitted
                        # candidate, not an authority or caller-selected module.
                        # The separately supplied inventory authorizer still
                        # owns the decision; legacy originals need their reader.
                        module = sys.modules.get("cu40_next_comparison")
                        candidate = context["candidate_module"]
                        path = Path(candidate.__file__).resolve().parent / "cu40_next_comparison.py"
                        if (module is not None and Path(module.__file__).resolve() == path):
                            supplied = getattr(module, "read_comparison_host_original", None)
                    if supplied is not None:
                        if not callable(supplied) or (existing is not None and existing is not supplied):
                            raise AdmissionError("OWNER_PRODUCER_CAPABILITY_BINDING_MISMATCH")
                        operation[field] = supplied
                    if not callable(operation.get(field)):
                        raise AdmissionError("OWNER_PRODUCER_CAPABILITY_UNAVAILABLE")
                if operation.get("operation") in CONTINUING_OWNER_PRODUCERS:
                    result = continue_registered_owner_producer(args.expected_head, **context,
                        goal_identity=goal, owner_control=operation, consume_work=consume,
                        progress_sink=progress, prepare_source=prepare, max_exchanges=max_exchanges)
                else:
                    result = launch_registered_owner(args.expected_head, **context, argv=[], owner_control=operation)
            elif consume is not None:
                if candidates is not None or work_command is not None:
                    raise AdmissionError("OWNER_MAINTENANCE_OPERATION_CONFLICT")
                result = consume_registered_owner_session(args.expected_head, **context,
                    goal_identity=goal, cursor=cursor, consume_work=consume,
                    progress_sink=progress, prepare_source=prepare, max_exchanges=max_exchanges)
            else:
                result = exchange_registered_owner_work(args.expected_head, **context,
                    goal_identity=goal, cursor=cursor, candidates=candidates, work_command=work_command)
            result_sink(result)
            return result.get("exit_code", 0) if isinstance(result, dict) else 0
        elif args.install:
            result = install(args.expected_head)
        elif args.proposal_candidate:
            preflight(args.expected_head)
            import importlib
            # This is the existing owner-local CLI, not the socket request
            # handler. Never import a caller-selected module or write registry.
            provider = ROOT / "scripts"
            for name in ("servercore_dev_job_socket", "github_project_control"):
                path = provider / (name + ".py")
                if (not path.is_file() or path.resolve() != path
                        or path.read_text(encoding="utf-8") != git("show", "HEAD:scripts/" + name + ".py", raw=True)):
                    raise AdmissionError("OWNER_RUNTIME_PROVIDER_SOURCE_UNVERIFIED")
                loaded = sys.modules.get(name)
                if loaded is not None and (not getattr(loaded, "__file__", None)
                        or Path(loaded.__file__).resolve() != path):
                    raise AdmissionError("OWNER_RUNTIME_PROVIDER_SOURCE_UNVERIFIED")
            old_path = list(sys.path)
            try:
                sys.path.insert(0, str(provider))
                job = importlib.import_module("servercore_dev_job_socket")
                control = importlib.import_module("github_project_control")
            finally:
                sys.path[:] = old_path
            if (Path(job.__file__).resolve() != provider / "servercore_dev_job_socket.py"
                    or Path(control.__file__).resolve() != provider / "github_project_control.py"):
                raise AdmissionError("OWNER_RUNTIME_PROVIDER_SOURCE_UNVERIFIED")
            try:
                proposal = job.propose_cu445_checkout(expected_sha=args.proposal_candidate,
                    sessions=args.proposal_session, project_control=control, root=ROOT)
            except (job.JobError, control.ControlError) as exc:
                code = str(exc)
                raise AdmissionError(code if re.fullmatch(r"[A-Z][A-Z_0-9]{1,100}", code)
                                     else "OWNER_REGISTRATION_PROPOSAL_FAILED") from None
            result = {"state":"CU445_REGISTRATION_PROPOSAL_ONLY", "sha":args.expected_head,
                      "mutation_performed":False, **proposal}
        else:
            preflight(args.expected_head)
            result = {"state": "DEV_JOB_PREFLIGHT_PASS", "sha": args.expected_head,
                      "mutation_performed": False}
        print(json.dumps(result, sort_keys=True))
        return 0
    except (AdmissionError, OSError) as exc:
        code = str(exc) if isinstance(exc, AdmissionError) else "HOST_PERMISSION_OR_IO_DENIED"
        print(json.dumps({"state": "FAIL", "failure_class": code}, sort_keys=True))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
