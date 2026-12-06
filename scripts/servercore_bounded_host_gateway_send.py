#!/usr/bin/env python3
"""Submit bounded Host requests through the existing Generic Internal Event API."""
import argparse
import hashlib
import json
import os
import re
import secrets
import stat
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

try:
    from scripts import servercore_gserver_target
    from scripts.servercore_terminal_parallel_scope import normalize_resources
except ModuleNotFoundError:
    import servercore_gserver_target
    from servercore_terminal_parallel_scope import normalize_resources

DEFAULT_CONTRACT = Path(__file__).resolve().parents[1] / "operations" / "github-project-bounded-host.json"
SHA_PATTERN = re.compile(r"^[0-9a-f]{40}$")
REPOSITORY_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*$")
SERVICE_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")
REQUEST_ID_PATTERN = re.compile(r"^req_[0-9a-f]{24}$")
FILE_PATH_PATTERN = re.compile(r"^[A-Za-z0-9_.][A-Za-z0-9_./-]{0,159}$")
CONTAINER_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")


class SendError(RuntimeError):
    pass


def config_value(env, direct_name, file_name, *, secret=False):
    """Read one machine setting from an env value or an external Host file."""
    direct = str(env.get(direct_name) or "").strip()
    file_value = str(env.get(file_name) or "").strip()
    if direct and file_value:
        raise SendError("GATEWAY_CONFIG_SOURCE_AMBIGUOUS")
    if not file_value:
        return direct
    path = Path(file_value)
    try:
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
            raise SendError("GATEWAY_CONFIG_FILE_INVALID")
        if secret and info.st_mode & 0o077:
            raise SendError("GATEWAY_TOKEN_FILE_PERMISSIONS_INVALID")
        value = path.read_text(encoding="utf-8").strip()
    except SendError:
        raise
    except (OSError, UnicodeError):
        raise SendError("GATEWAY_CONFIG_FILE_UNREADABLE") from None
    if not value:
        raise SendError("GATEWAY_CONFIG_FILE_EMPTY")
    return value


def load_contract(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        raise SendError("CONTRACT_JSON_INVALID") from None


def gateway_url(value):
    base = str(value or "").strip().rstrip("/")
    if not base:
        raise SendError("GATEWAY_URL_MISSING")
    parsed = urlparse(base)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise SendError("GATEWAY_URL_INVALID")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise SendError("GATEWAY_URL_INVALID")
    if base.endswith("/internal/events"):
        return base
    return base + "/internal/events"


def build_event(request, contract):
    transport = contract.get("transport") or {}
    destination_id = transport.get("destination_id")
    if request.get("host_target"):
        destination_id = servercore_gserver_target.event_destination(request, contract)
    return {
        "eventId": request["id"],
        "eventType": transport.get("event_type"),
        "sourceId": transport.get("source_id"),
        "destinationId": destination_id,
        "subject": "servercore-bounded-host/" + request["command_id"],
        "time": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "data": request,
    }


def validate_cli(command_id, expected_sha, contract, expected_before=None, reflect_repository=None, reflect_branch=None, repository=None,
                 service=None, deploy_request_id=None, path=None, offset=None, container=None, tail=None,
                 session=None, argv=None, timeout_s=None, fresh=None, repo_sha=None,
                 docker_operation=None, host_command=None, source_preflight=False, host_target=None,
                 request_id=None, parallel_resources=None):
    allowed = contract.get("allowed_command_ids") or []
    if command_id not in allowed:
        raise SendError("COMMAND_NOT_REGISTERED")
    if not SHA_PATTERN.match(expected_sha):
        raise SendError("EXPECTED_SHA_INVALID")
    if request_id is not None and (command_id != "host.command" or
                                   not isinstance(request_id, str) or
                                   not REQUEST_ID_PATTERN.fullmatch(request_id)):
        raise SendError("HOST_REQUEST_ID_INVALID")
    request = {
        "schema": contract.get("request_schema"),
        "id": request_id if request_id is not None else "req_" + secrets.token_hex(12),
        "command_id": command_id,
        "expected_sha": expected_sha,
    }
    if command_id == "project.source_reflect":
        if not isinstance(expected_before, str) or not SHA_PATTERN.fullmatch(expected_before):
            raise SendError("REFLECT_BEFORE_INVALID")
        request["expected_before"] = expected_before
        if reflect_repository is not None:
            if not isinstance(reflect_repository, str) or not REPOSITORY_PATTERN.fullmatch(reflect_repository):
                raise SendError("REFLECT_REPOSITORY_INVALID")
            request["repository"] = reflect_repository
        if reflect_branch is not None:
            if not isinstance(reflect_branch, str) or not reflect_branch or reflect_branch.startswith("-"):
                raise SendError("REFLECT_BRANCH_INVALID")
            request["branch"] = reflect_branch
    elif expected_before is not None:
        raise SendError("UNEXPECTED_BEFORE_SHA")
    if command_id in {"service.deploy", "docker.operation"}:
        if not isinstance(repository, str) or not REPOSITORY_PATTERN.fullmatch(repository) \
                or not isinstance(service, str) or not SERVICE_PATTERN.fullmatch(service):
            raise SendError("SERVICE_DEPLOY_TARGET_INVALID")
        request["repository"] = repository
        request["service"] = service
    elif command_id not in {"dev.job", "host.command"} and (repository is not None or service is not None):
        raise SendError("UNEXPECTED_DEPLOY_TARGET")
    if command_id == "dev.job":
        if not isinstance(repository, str) or not REPOSITORY_PATTERN.fullmatch(repository) \
                or not isinstance(session, str) or not REQUEST_ID_PATTERN.fullmatch(session) \
                or not isinstance(argv, list) or not 1 <= len(argv) <= 8 \
                or any(not isinstance(a, str) or not 1 <= len(a) <= 1200 for a in argv) \
                or type(timeout_s) is not int or not 1 <= timeout_s <= 15 or type(fresh) is not bool:
            raise SendError("DEV_JOB_TARGET_INVALID")
        if repo_sha is not None and (not isinstance(repo_sha, str) or not SHA_PATTERN.fullmatch(repo_sha)):
            raise SendError("DEV_JOB_REPO_SHA_INVALID")
        if repo_sha is not None:
            request["repo_sha"] = repo_sha
        request.update({"repository": repository, "session": session, "argv": argv,
                        "timeout_s": timeout_s, "fresh": fresh})
    elif session is not None or (argv is not None and command_id != "docker.operation") or timeout_s is not None or fresh is not None:
        raise SendError("UNEXPECTED_DEV_JOB_TARGET")
    if command_id == "host.command":
        if not isinstance(repository, str) or not REPOSITORY_PATTERN.fullmatch(repository) \
                or not isinstance(host_command, str) or not host_command or "\x00" in host_command:
            raise SendError("HOST_COMMAND_TARGET_INVALID")
        if not isinstance(repo_sha, str) or not SHA_PATTERN.fullmatch(repo_sha):
            raise SendError("HOST_COMMAND_REPO_SHA_INVALID")
        request.update({"repository": repository, "repo_sha": repo_sha, "command": host_command,
                        "command_sha256": hashlib.sha256(host_command.encode("utf-8")).hexdigest()})
        if parallel_resources is not None:
            try:
                request["parallel_resources"] = normalize_resources(parallel_resources)
            except ValueError as exc:
                raise SendError(str(exc)) from None
        if host_target is not None:
            if host_target != servercore_gserver_target.TARGET_ID:
                raise SendError("HOST_TARGET_NOT_REGISTERED")
            request["host_target"] = host_target
            servercore_gserver_target.validate_request(request, contract)
        if source_preflight is True:
            request["source_preflight"] = True
    elif host_command is not None or source_preflight or parallel_resources is not None:
        raise SendError("UNEXPECTED_HOST_COMMAND")
    elif host_target is not None:
        raise SendError("UNEXPECTED_HOST_TARGET")
    if command_id == "docker.operation":
        if docker_operation not in {"ps", "inspect", "logs", "stats", "start", "stop",
                                    "restart", "up", "exec"}:
            raise SendError("DOCKER_OPERATION_INVALID")
        values = argv or []
        if not isinstance(values, list) or len(values) > 10 or any(
                not isinstance(a, str) or not 1 <= len(a) <= 512 for a in values
        ) or sum(map(len, values)) > 1000 or (docker_operation == "exec") != bool(values):
            raise SendError("DOCKER_OPERATION_ARGV_INVALID")
        if tail is None:
            tail = 100
        if type(tail) is not int or not 1 <= tail <= 200:
            raise SendError("DOCKER_OPERATION_TAIL_INVALID")
        request.update({"operation": docker_operation, "argv": values, "tail": tail})
    elif docker_operation is not None:
        raise SendError("UNEXPECTED_DOCKER_OPERATION")
    if command_id == "service.deploy_status":
        if not isinstance(deploy_request_id, str) or not REQUEST_ID_PATTERN.fullmatch(deploy_request_id):
            raise SendError("DEPLOY_REQUEST_ID_INVALID")
        request["deploy_request_id"] = deploy_request_id
    elif deploy_request_id is not None:
        raise SendError("UNEXPECTED_DEPLOY_REQUEST_ID")
    if command_id == "project.file_inspect":
        if not isinstance(path, str) or not FILE_PATH_PATTERN.fullmatch(path) or ".." in path \
                or type(offset) is not int or not 0 <= offset <= 4_000_000:
            raise SendError("FILE_INSPECT_TARGET_INVALID")
        request["path"] = path
        request["offset"] = offset
    elif path is not None or offset is not None:
        raise SendError("UNEXPECTED_FILE_TARGET")
    if command_id == "docker.logs":
        if not isinstance(container, str) or not CONTAINER_PATTERN.fullmatch(container) \
                or type(tail) is not int or not 1 <= tail <= 200:
            raise SendError("DOCKER_LOGS_TARGET_INVALID")
        request["container"] = container
        request["tail"] = tail
    elif container is not None or (tail is not None and command_id != "docker.operation"):
        raise SendError("UNEXPECTED_LOG_TARGET")
    return request


def send(request, contract, *, env=None, opener=None):
    current = dict(os.environ if env is None else env)
    transport = contract.get("transport") or {}
    url_env = transport.get("gateway_url_env", "GACE_EVENT_GATEWAY_URL")
    url_file_env = transport.get("gateway_url_file_env", "GACE_EVENT_GATEWAY_URL_FILE")
    auth_env = transport.get("gateway_token_env", "GACE_EVENT_GATEWAY_TOKEN")
    auth_file_env = transport.get("gateway_token_file_env", "GACE_EVENT_GATEWAY_TOKEN_FILE")
    url = gateway_url(config_value(current, url_env, url_file_env))
    auth_value = config_value(current, auth_env, auth_file_env, secret=True)
    if not auth_value:
        raise SendError("GATEWAY_TOKEN_MISSING")
    body = json.dumps(build_event(request, contract), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    user_agent = str(
        current.get("GACE_EVENT_GATEWAY_USER_AGENT", "G-ACE-server-core-internal-event/1")
    ).strip()
    http_request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {auth_value}",
            "User-Agent": user_agent or "G-ACE-server-core-internal-event/1",
        },
    )
    try:
        timeout = max(1, min(int(current.get("GACE_EVENT_GATEWAY_TIMEOUT_SECONDS", "10")), 30))
    except ValueError as exc:
        raise SendError("GATEWAY_TIMEOUT_INVALID") from exc
    client = opener or urllib.request.build_opener()
    try:
        with client.open(http_request, timeout=timeout) as response:
            status = int(getattr(response, "status", 0) or 0)
            payload = json.loads(response.read(65536))
    except urllib.error.HTTPError as exc:
        raise SendError(f"GATEWAY_HTTP_{exc.code}") from exc
    except Exception as exc:
        raise SendError("GATEWAY_TRANSPORT_FAILED") from exc
    if status != 202 or not isinstance(payload, dict) or payload.get("ok") is not True:
        raise SendError("GATEWAY_DURABLE_RECEIPT_INVALID")
    return payload


def parse_argv(text):
    if text is None:
        return None
    try:
        return json.loads(text)
    except ValueError:
        raise SendError("DEV_JOB_TARGET_INVALID") from None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--command-id", required=True)
    parser.add_argument("--expected-sha", required=True)
    parser.add_argument("--expected-before")
    parser.add_argument("--reflect-repository")
    parser.add_argument("--reflect-branch")
    parser.add_argument("--repository")
    parser.add_argument("--service")
    parser.add_argument("--docker-operation")
    command_input = parser.add_mutually_exclusive_group()
    command_input.add_argument("--host-command")
    command_input.add_argument("--host-command-file", type=Path,
                               help="Read exact UTF-8 command bytes without shell argument or newline loss")
    parser.add_argument("--deploy-request-id")
    parser.add_argument("--path")
    parser.add_argument("--offset", type=int)
    parser.add_argument("--container")
    parser.add_argument("--tail", type=int)
    parser.add_argument("--session")
    parser.add_argument("--job-argv-json")
    parser.add_argument("--timeout-s", type=int)
    parser.add_argument("--fresh", choices=("true", "false"))
    parser.add_argument("--repo-sha")
    parser.add_argument("--source-preflight", action="store_true")
    parser.add_argument("--parallel-resources-json")
    parser.add_argument("--host-target")
    parser.add_argument("--request-id")
    parser.add_argument("--contract", default=str(DEFAULT_CONTRACT))
    args = parser.parse_args()
    contract = load_contract(args.contract)
    parallel_resources = None
    if args.parallel_resources_json is not None:
        try:
            parallel_resources = normalize_resources(json.loads(args.parallel_resources_json))
        except (ValueError, TypeError):
            parser.error("HOST_PARALLEL_RESOURCES_INVALID")
    host_command = args.host_command
    if args.host_command_file is not None:
        if args.command_id != "host.command":
            parser.error("UNEXPECTED_HOST_COMMAND")
        try:
            host_command = args.host_command_file.read_bytes().decode("utf-8")
        except (OSError, UnicodeError):
            parser.error("HOST_COMMAND_FILE_UNREADABLE")
    request = validate_cli(args.command_id, args.expected_sha, contract,
                           expected_before=args.expected_before,
                           reflect_repository=args.reflect_repository, reflect_branch=args.reflect_branch,
                           repository=args.repository, service=args.service,
                           deploy_request_id=args.deploy_request_id,
                           path=args.path, offset=args.offset, container=args.container, tail=args.tail,
                           session=getattr(args, "session"), argv=parse_argv(args.job_argv_json),
                           timeout_s=args.timeout_s,
                           fresh=None if args.fresh is None else args.fresh == "true",
                           repo_sha=args.repo_sha, docker_operation=args.docker_operation,
                           host_command=host_command,
                           source_preflight=args.source_preflight,
                           host_target=args.host_target,
                           request_id=args.request_id, parallel_resources=parallel_resources)
    try:
        receipt = send(request, contract)
        print(json.dumps({"state": "QUEUED", "request_id": request["id"], "gateway": receipt}, sort_keys=True))
        print(f"SERVERCORE_BOUNDED_HOST_COMMAND={request['command_id']}")
        print(f"SERVERCORE_BOUNDED_HOST_SHA={request['expected_sha']}")
        print("SERVERCORE_BOUNDED_HOST_GATEWAY=ACCEPTED")
        return 0
    except SendError as exc:
        print(json.dumps({"state": "FAIL", "failure_class": str(exc)}, sort_keys=True))
        print(f"SERVERCORE_BOUNDED_HOST_GATEWAY={exc}")
        if str(exc).startswith("GATEWAY_HTTP_"):
            print("CHAT_NEXT_ACTION=RESTORE_COMMON_GATEWAY_INGRESS_NOT_REPO_PERMISSIONS")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
