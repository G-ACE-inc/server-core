#!/usr/bin/env python3
"""Fixed ServerTerminal release procedure, independent of the restarting Writer.

The existing service-deploy socket may schedule this one-shot only after the
explicit protected terminal.maintenance grant is installed. Initial installation
is an authenticated Host administrator operation, not an old Terminal command.
No caller shell, paths, Compose flags, new credentials or permanent daemon.
"""
import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

from servercore_contabo_terminal_recover import (
    ROOT, SHA, ORIGINS, RecoveryError, checked_local_root, command, reconcile_source,
)
from servercore_result_sink import gh_binary

REPOSITORY = "G-ACE-inc/server-core"
SERVICE = "terminal-release"
SCOPE = "gace.terminal.maintenance"
DESCRIPTOR = {"kind": "terminal_release_v1", "service": SERVICE}
REGISTRY = ROOT / "operations/master-internal-repositories.json"
WRITER_LOCK = Path("/tmp/gace-servercore-service-deploy.lock")
REFLECT_LOCK = Path("/tmp/gace-servercore-source-reflect.lock")
DEV_STATE = Path("/home/admin1/logs/servercore-dev-jobs")
WRITER = "gace-servercore-service-deploy.service"
SINK = "gace-servercore-result-sink.service"
RECEIVER = "server-core-bounded-host"
COMPOSE = "compose.chat-host.yml"
REQ = re.compile(r"req_[a-f0-9]{24}\Z")
IMAGE = re.compile(r"sha256:[a-f0-9]{64}\Z")
PROJECT = re.compile(r"[a-z0-9][a-z0-9_-]{0,62}\Z")
CHECKS = frozenset(("server-core-guard", "github-project-control-verify",
                    "project-control-runtime-readback-command-verify"))
# The other installed executors are not restarted by this operation.
UNCHANGED = (
    COMPOSE, "scripts/servercore_source_reflect.py",
    "scripts/servercore_source_reflect_socket.py",
    "scripts/servercore_source_reflect_admission.py",
    "scripts/servercore_dev_job_socket.py", "scripts/servercore_dev_job_host_bootstrap.py",
    "scripts/servercore_docker_logs_socket.py", "scripts/servercore_service_deploy_host_bootstrap.py",
    "scripts/servercore_result_sink_host_bootstrap.py",
)
BUILD_FILES = (
    "Dockerfile.bounded-host", "operations/github-project-bounded-host.json",
    "scripts/servercore_bounded_host.py", "scripts/gace_internal_delivery_auth.py",
    "scripts/servercore_terminal_parallel_scope.py", "scripts/servercore_bounded_host_receiver.py",
)


def require_maintenance(registry, request):
    """Separate explicit grant; ordinary reflect/deploy never implies this."""
    if (request.get("repository") != REPOSITORY or request.get("service") != SERVICE
            or not REQ.fullmatch(str(request.get("id", "")))
            or not SHA.fullmatch(str(request.get("target_sha", "")))):
        raise RecoveryError("TERMINAL_MAINTENANCE_TARGET_DENIED")
    entries = registry.get("repositories") if isinstance(registry, dict) else None
    if not isinstance(entries, list):
        raise RecoveryError("TERMINAL_MAINTENANCE_NOT_REGISTERED")
    matches = [e for e in entries if isinstance(e, dict) and e.get("repository") == REPOSITORY]
    if len(matches) != 1:
        raise RecoveryError("TERMINAL_MAINTENANCE_NOT_REGISTERED")
    e = matches[0]
    if (e.get("enabled") is not True or e.get("revoked") is not False
            or e.get("allow_production") is not True
            or e.get("delegation_mode") != "MASTER_INTERNAL_PERSISTENT"
            or e.get("authority") != "gace-master"
            or e.get("issuer") != "master:seigo-gace"
            or e.get("request_identity") != "debugai.authenticated-control"
            or e.get("master_principal") != "seigo-gace"
            or e.get("server_project_path") != str(ROOT)
            or e.get("remote") != "https://github.com/G-ACE-inc/server-core.git"
            or e.get("allowed_branches") != ["main"]
            or "terminal.maintenance" not in e.get("allowed_operations", [])
            or SCOPE not in e.get("allowed_scopes", [])
            or e.get("terminal_maintenance") != DESCRIPTOR):
        raise RecoveryError("TERMINAL_MAINTENANCE_NOT_REGISTERED")
    return e


def git(*args):
    return command("git", "-C", str(ROOT), *args)


def registry_at(sha):
    return json.loads(git("show", sha + ":operations/master-internal-repositories.json"))


def checked_main(before, target):
    checked_local_root(ROOT)
    if (not SHA.fullmatch(before) or not SHA.fullmatch(target)
            or git("remote", "get-url", "origin") not in ORIGINS
            or git("branch", "--show-current") != "main"
            or git("rev-parse", "HEAD") != before):
        raise RecoveryError("TERMINAL_SOURCE_IDENTITY_MISMATCH")
    git("fetch", "--no-tags", "origin", "refs/heads/main")
    head = git("rev-parse", "FETCH_HEAD")
    if (not SHA.fullmatch(head) or git("merge-base", before, head) != before
            or git("merge-base", target, head) != target
            or git("merge-base", before, target) != before):
        raise RecoveryError("TERMINAL_SOURCE_NOT_FAST_FORWARD")
    # The request itself is committed to main. Permit only subsequent request
    # spool changes, never silently promote different product/registry source.
    changes = git("diff", "--no-renames", "--name-only", "-z", target, head).split("\0")
    if any(p and not re.fullmatch(r"\.github/chat-host-requests/req_[a-f0-9]{24}\.json", p)
           for p in changes):
        raise RecoveryError("TERMINAL_RELEASE_SOURCE_ADVANCED")
    for path in UNCHANGED:
        if git("rev-parse", before + ":" + path) != git("rev-parse", target + ":" + path):
            raise RecoveryError("TERMINAL_EXTERNAL_EXECUTOR_CHANGE")
        if git("hash-object", "--no-filters", "--", path) != git("rev-parse", before + ":" + path):
            raise RecoveryError("TERMINAL_EXTERNAL_EXECUTOR_DIRTY")
    return head


def verify_ci(target):
    """Exact adopted main CI, using the existing Host GitHub client."""
    raw = command(gh_binary(), "api", "repos/" + REPOSITORY
                  + "/actions/runs?event=push&head_sha=" + target + "&per_page=100", timeout=40)
    runs = json.loads(raw).get("workflow_runs", [])
    latest = {}
    for run in runs:
        if (run.get("name") not in CHECKS or run.get("head_sha") != target
                or run.get("event") != "push" or run.get("head_branch") != "main"):
            continue
        name = run["name"]
        if name not in latest or run.get("id", 0) > latest[name].get("id", 0):
            latest[name] = run
    if set(latest) != CHECKS or any(r.get("status") != "completed" or r.get("conclusion") != "success"
                                  for r in latest.values()):
        raise RecoveryError("TERMINAL_EXACT_MAIN_CI_NOT_PASS")


def receiver_identity():
    fields = ('{{.Id}}|{{.Image}}|{{index .Config.Labels "com.docker.compose.project"}}|'
              '{{index .Config.Labels "com.docker.compose.service"}}|'
              '{{index .Config.Labels "com.docker.compose.project.working_dir"}}|'
              '{{index .Config.Labels "com.docker.compose.project.config_files"}}|'
              '{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{end}}')
    parts = command("docker", "inspect", "--format", fields, RECEIVER).split("|")
    if (len(parts) != 8 or not re.fullmatch(r"[a-f0-9]{64}", parts[0])
            or not IMAGE.fullmatch(parts[1]) or not PROJECT.fullmatch(parts[2])
            or parts[3:6] != ["receiver", str(ROOT), str(ROOT / COMPOSE)]):
        raise RecoveryError("TERMINAL_RECEIVER_TOPOLOGY_MISMATCH")
    return {"id": parts[0], "image": parts[1], "project": parts[2],
            "state": parts[6], "health": parts[7]}


def build_image(target):
    # Fixed COPY inputs only. No dirty workspace, request spool or secrets.
    with tempfile.TemporaryDirectory(prefix="gace-terminal-release-") as tmp:
        context = Path(tmp)
        for path in BUILD_FILES:
            dest = context / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            result = subprocess.run(["git", "-C", str(ROOT), "show", target + ":" + path],
                                    capture_output=True, timeout=30, check=False)
            if result.returncode:
                raise RecoveryError("TERMINAL_BUILD_SOURCE_MISSING")
            dest.write_bytes(result.stdout)
        tag = "gace-servercore-terminal:hostsha-" + target
        command("docker", "build", "--label", "org.opencontainers.image.revision=" + target,
                "--tag", tag, "-f", str(context / "Dockerfile.bounded-host"), str(context), timeout=900)
        image = command("docker", "image", "inspect", "--format", "{{.Id}}", tag)
        revision = command("docker", "image", "inspect", "--format",
                           '{{index .Config.Labels "org.opencontainers.image.revision"}}', image)
        if not IMAGE.fullmatch(image) or revision != target:
            raise RecoveryError("TERMINAL_IMAGE_REVISION_MISMATCH")
        return image


@contextmanager
def locked(path, wait=30):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise RecoveryError("TERMINAL_MAINTENANCE_BUSY") from None
                time.sleep(.2)
        yield
    finally:
        os.close(fd)


def compose(project, image, *args):
    env = dict(os.environ)
    env["GACE_CHAT_HOST_IMAGE"] = image
    return command("docker", "compose", "--project-directory", str(ROOT),
                   "--project-name", project, "-f", str(ROOT / COMPOSE), *args,
                   env=env, timeout=120)


def restart_workers():
    for service in (WRITER, SINK):
        command("systemctl", "--user", "restart", service, timeout=60)
        if command("systemctl", "--user", "is-active", service) != "active":
            raise RecoveryError("TERMINAL_WORKER_NOT_ACTIVE")
    for name in ("servercore-service-deploy.sock", "servercore-result.sock"):
        if not (Path("/run/gace") / name).is_socket():
            raise RecoveryError("TERMINAL_WORKER_SOCKET_NOT_READY")


def activate_receiver(project, image):
    compose(project, image, "up", "--detach", "--no-deps", "--no-build", "--pull", "never", "receiver")
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        identity = receiver_identity()
        if (identity["project"] == project and identity["image"] == image
                and identity["state"] == "running" and identity["health"] == "healthy"):
            return identity
        time.sleep(2)
    raise RecoveryError("TERMINAL_RECEIVER_NOT_HEALTHY")


def reflect_source(before, head):
    if git("status", "--porcelain", "--untracked-files=no"):
        result = reconcile_source(before, head)
        if result.get("state") != "SOURCE_RECONCILED":
            raise RecoveryError("TERMINAL_RECONCILIATION_FAILED")
        return result["backup_sha"]
    command(sys.executable, "-B", "scripts/servercore_source_reflect.py",
            "--expected-before", before, "--target-sha", head, timeout=160)
    return None


def rollback_source(before, head, backup):
    if git("rev-parse", "HEAD") == head and head != before:
        if git("status", "--porcelain", "--untracked-files=no"):
            raise RecoveryError("TERMINAL_ROLLBACK_SOURCE_DIRTY")
        git("reset", "--keep", before)
        if backup:
            git("stash", "apply", backup)
    if git("rev-parse", "HEAD") != before:
        raise RecoveryError("TERMINAL_ROLLBACK_HEAD_MISMATCH")


def check_other_jobs():
    # A separate registered dev-job executor has per-session locks. Never
    # interrupt live work. Preserve old unknown results and do not replay.
    if DEV_STATE.is_dir():
        for path in DEV_STATE.glob("*.lock"):
            with locked(path, wait=0):
                pass
    with locked(REFLECT_LOCK, wait=0):
        pass


def rollout(request, before, *, bootstrap=False):
    target = request["target_sha"]
    if not bootstrap:
        require_maintenance(json.loads(REGISTRY.read_text()), request)
    head = checked_main(before, target)
    require_maintenance(registry_at(target), request)
    verify_ci(target)
    old = receiver_identity()
    if old["state"] != "running" or old["health"] != "healthy":
        raise RecoveryError("TERMINAL_RECEIVER_PRESTATE_NOT_HEALTHY")
    for service in (WRITER, SINK):
        if command("systemctl", "--user", "is-active", service) != "active":
            raise RecoveryError("TERMINAL_WORKER_PRESTATE_NOT_ACTIVE")
    image = build_image(target)
    with locked(WRITER_LOCK):
        if not bootstrap:
            require_maintenance(json.loads(REGISTRY.read_text()), request)
        if checked_main(before, target) != head or receiver_identity() != old:
            raise RecoveryError("TERMINAL_PRESTATE_CHANGED")
        backup = None
        source_applied = False
        receiver_stopped = False
        try:
            # No new ingress while the independent unit holds the Writer lock.
            receiver_stopped = True
            compose(old["project"], old["image"], "stop", "receiver")
            check_other_jobs()
            backup = reflect_source(before, head)
            source_applied = True
            if git("rev-parse", "HEAD") != head or git("status", "--porcelain", "--untracked-files=no"):
                raise RecoveryError("TERMINAL_SOURCE_READBACK_MISMATCH")
            restart_workers()
            active = activate_receiver(old["project"], image)
            return {"state": "SERVICE_DEPLOY_PASS", "activated_sha": head,
                    "container_id": active["id"], "health": active["health"],
                    "http_health": "NOT_INDEPENDENTLY_VERIFIED", "backup_sha": backup,
                    "recreated": active["id"] != old["id"], "maintenance": True}
        except Exception as exc:
            failure = str(exc) if isinstance(exc, RecoveryError) else "TERMINAL_RELEASE_INTERNAL_ERROR"
            rollback = "NOT_VERIFIED"
            if receiver_stopped:
                try:
                    # Remove the new Receiver first if it was started; restore
                    # old source and workers before recreating the old image.
                    compose(old["project"], old["image"], "stop", "receiver")
                    if source_applied:
                        rollback_source(before, head, backup)
                        restart_workers()
                    elif git("rev-parse", "HEAD") != before:
                        raise RecoveryError("TERMINAL_ROLLBACK_SOURCE_UNCERTAIN")
                    activate_receiver(old["project"], old["image"])
                    rollback = "OLD_RECEIVER_HEALTHY"
                except Exception:
                    rollback = "OWNER_RECOVERY_REQUIRED"
            return {"state": "FAIL", "failure_class": failure, "rollback": rollback,
                    "backup_sha": backup, "maintenance": True}


def launch_unit(request_id):
    if not REQ.fullmatch(request_id):
        raise RecoveryError("TERMINAL_MAINTENANCE_TARGET_DENIED")
    # Independent transient user unit, same Docker-admitted principal as the
    # existing Writer. No caller-provided executable, arguments or shell text.
    invocation = "/usr/bin/python3 -B " + str(ROOT / "scripts/servercore_terminal_release.py") + " --request-id " + request_id
    command("systemd-run", "--user", "--collect", "--unit=gace-terminal-release-" + request_id,
            "--property=Type=exec", "--property=RuntimeMaxSec=1800",
            "--property=WorkingDirectory=" + str(ROOT), "/usr/bin/sg", "docker", "-c", invocation,
            timeout=20)


def enqueue(request, registry_path, lock_path, result_dir):
    from servercore_service_deploy_socket import read_result, write_result, deploy_duplicate
    require_maintenance(json.loads(Path(registry_path).read_text()), request)
    with locked(lock_path, wait=0):
        previous = read_result(request["id"], result_dir)
        if previous is not None:
            return deploy_duplicate(request, previous)
        require_maintenance(json.loads(Path(registry_path).read_text()), request)
        before = git("rev-parse", "HEAD")
        if not SHA.fullmatch(before):
            raise RecoveryError("TERMINAL_SOURCE_IDENTITY_MISMATCH")
        record = {"request_id": request["id"], "repository": REPOSITORY, "service": SERVICE,
                  "source_sha": request["target_sha"], "before_sha": before,
                  "maintenance": True, "state": "QUEUED"}
        write_result(request["id"], record, result_dir, durable=True)
        try:
            launch_unit(request["id"])
        except Exception:
            write_result(request["id"], {**record, "state": "FAIL",
                         "failure_class": "TERMINAL_MAINTENANCE_LAUNCH_FAILED"}, result_dir, durable=True)
            raise RecoveryError("TERMINAL_MAINTENANCE_LAUNCH_FAILED") from None
    return {"state": "SERVICE_DEPLOY_ACCEPTED"}


def status_readback(record, result_dir=None, lock_path=WRITER_LOCK):
    """A lost one-shot is unknown, never a second execution."""
    if (record.get("maintenance") is not True or record.get("bootstrap") is True
            or record.get("state") not in {"QUEUED", "RUNNING"}):
        return record
    from servercore_service_deploy_socket import read_result, write_result
    try:
        with locked(lock_path, wait=0):
            rid = record["request_id"]
            if not REQ.fullmatch(rid):
                return record
            current = read_result(rid, result_dir)
            if not current or current.get("state") not in {"QUEUED", "RUNNING"}:
                return current or record
            outcome = subprocess.run(
                ["systemctl", "--user", "show", "gace-terminal-release-" + rid + ".service",
                 "--property=LoadState", "--property=ActiveState"],
                capture_output=True, text=True, timeout=5, check=False)
            fields = dict(line.split("=", 1) for line in outcome.stdout.splitlines() if "=" in line)
            if fields.get("LoadState") == "not-found" or fields.get("ActiveState") in {"inactive", "failed"}:
                latest = read_result(rid, result_dir)
                if latest and latest.get("state") in {"QUEUED", "RUNNING"}:
                    result = {**latest, "state": "FAIL", "failure_class": "TERMINAL_MAINTENANCE_RESULT_UNKNOWN",
                              "rollback": "NOT_VERIFIED"}
                    write_result(rid, result, result_dir, durable=True)
                    return result
                return latest or current
            return current
    except (OSError, RecoveryError, subprocess.TimeoutExpired):
        return record


def main():
    from servercore_service_deploy_socket import read_result, write_result
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--request-id", required=True)
    ap.add_argument("--bootstrap", action="store_true")
    ap.add_argument("--expected-before")
    ap.add_argument("--target-sha")
    args = ap.parse_args()
    if not REQ.fullmatch(args.request_id):
        return 1
    if args.bootstrap:
        # One-time initial admission by the existing authenticated OS owner.
        # Never dispatch through the currently unadmitted active Terminal.
        if (not sys.stdin.isatty() or not args.expected_before or not args.target_sha
                or not SHA.fullmatch(args.expected_before) or not SHA.fullmatch(args.target_sha)):
            print(json.dumps({"state": "FAIL", "failure_class": "INITIAL_HOST_INSTALLATION_REQUIRED"}))
            return 1
        try:
            checked_local_root(ROOT)
            checked_main(args.expected_before, args.target_sha)
            script = Path(__file__).resolve()
            if git("hash-object", "--no-filters", "--", str(script)) != git(
                    "rev-parse", args.target_sha + ":scripts/servercore_terminal_release.py"):
                raise RecoveryError("INITIAL_RELEASE_SOURCE_MISMATCH")
            request = {"id": args.request_id, "repository": REPOSITORY, "service": SERVICE,
                       "target_sha": args.target_sha}
            require_maintenance(registry_at(args.target_sha), request)
            if read_result(args.request_id) is not None:
                raise RecoveryError("INITIAL_REQUEST_ALREADY_EXISTS")
            record = {"request_id": args.request_id, "repository": REPOSITORY, "service": SERVICE,
                      "source_sha": args.target_sha, "before_sha": args.expected_before,
                      "maintenance": True, "bootstrap": True, "state": "RUNNING"}
            write_result(args.request_id, record, durable=True)
            try:
                result = rollout(request, args.expected_before, bootstrap=True)
            except Exception as exc:
                result = {"state": "FAIL", "failure_class": str(exc) if isinstance(exc, RecoveryError)
                          else "TERMINAL_RELEASE_INTERNAL_ERROR"}
            write_result(args.request_id, {**record, **result}, durable=True)
            print(json.dumps({**record, **result}, sort_keys=True))
            return 0 if result.get("state") == "SERVICE_DEPLOY_PASS" else 1
        except RecoveryError as exc:
            print(json.dumps({"state": "FAIL", "failure_class": str(exc)}))
            return 1
    if args.expected_before or args.target_sha:
        return 1
    record = read_result(args.request_id)
    if (not isinstance(record, dict) or record.get("state") != "QUEUED"
            or record.get("maintenance") is not True or record.get("request_id") != args.request_id):
        return 1
    request = {"id": args.request_id, "repository": record.get("repository"),
               "service": record.get("service"), "target_sha": record.get("source_sha")}
    try:
        require_maintenance(json.loads(REGISTRY.read_text()), request)
        write_result(args.request_id, {**record, "state": "RUNNING"}, durable=True)
        result = rollout(request, record["before_sha"])
    except Exception as exc:
        result = {"state": "FAIL", "failure_class": str(exc) if isinstance(exc, RecoveryError)
                  else "TERMINAL_RELEASE_INTERNAL_ERROR"}
    write_result(args.request_id, {**record, **result}, durable=True)
    return 0 if result.get("state") == "SERVICE_DEPLOY_PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
