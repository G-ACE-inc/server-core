#!/usr/bin/env python3
"""Host-local fixed-service Compose deploy using approved registry admission.

Never exposed to network or the existing read-only Receiver. No shell invocation.
Requires separately approved Host service permission and explicit --apply.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time

from servercore_service_deploy_admission import (
    AdmissionError, REGISTRY, SHA, inspect_host, compose_prefix,
)


def command(args, *, timeout=120):
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        raise AdmissionError("HOST_EXECUTION_FAILED") from None
    if result.returncode:
        raise AdmissionError("HOST_COMMAND_FAILED")
    return result.stdout.strip()



def wait_for_service_health(container_id, *, timeout_seconds=120, poll_seconds=2):
    """Compose may return before Docker's health start period completes."""
    deadline = time.monotonic() + timeout_seconds
    while True:
        status = command(["docker", "inspect", "--format", "{{.State.Status}}", container_id], timeout=15)
        if status != "running":
            raise AdmissionError("SERVICE_RUNTIME_MISMATCH")
        health = command(["docker", "inspect", "--format",
                          "{{if .State.Health}}{{.State.Health.Status}}{{else}}NONE{{end}}",
                          container_id], timeout=15)
        if health in {"healthy", "NONE"}:
            return health
        if health not in {"starting", "unhealthy"}:
            raise AdmissionError("SERVICE_HEALTH_STATUS_INVALID")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise AdmissionError("SERVICE_HEALTH_NOT_READY")
        time.sleep(min(poll_seconds, remaining))


def verify_existing_project(prefix, admission, service):
    """Do not create a new Compose project when targeting an explicit live project."""
    project = admission.get("compose_project_name")
    if project is None:
        return None
    ids = command([*prefix, "ps", "--all", "--quiet", service], timeout=30).splitlines()
    if not ids and admission.get("project_control") is True and admission.get("allow_initial_placement") is True:
        # Only the exact approved service may be placed for the first time.
        # Do not adopt another project's container or an existing name.
        if command(["docker", "ps", "--all", "--quiet", "--filter",
                    "name=^/server-core-project-control$"], timeout=15):
            raise AdmissionError("PROJECT_CONTROL_INITIAL_NAME_CONFLICT")
        if command(["docker", "ps", "--all", "--quiet", "--filter",
                    "label=com.docker.compose.project=" + project], timeout=15):
            raise AdmissionError("PROJECT_CONTROL_INITIAL_PROJECT_CONFLICT")
        return None
    if len(ids) != 1 or not re.fullmatch(r"[a-f0-9]{12,64}", ids[0]):
        raise AdmissionError("EXISTING_COMPOSE_SERVICE_REQUIRED")
    fmt = ('{{index .Config.Labels "com.docker.compose.project"}}|'
           '{{index .Config.Labels "com.docker.compose.service"}}|'
           '{{index .Config.Labels "com.docker.compose.project.working_dir"}}')
    identity = command(["docker", "inspect", "--format", fmt, ids[0]], timeout=15)
    if identity != "|".join((project, service, admission["root"])):
        raise AdmissionError("EXISTING_COMPOSE_PROJECT_MISMATCH")
    return ids[0]


def verify_project_control_config(prefix, admission):
    """Read resolved Compose without returning credential paths or values."""
    try:
        config = json.loads(command([*prefix, "config", "--format", "json"], timeout=45))
        service = config["services"]["server-core-project-control"]
        networks = config["networks"]
        if (service.get("container_name") != "server-core-project-control"
                or service.get("image") != "server-core-project-control:hostsha-" + admission["target_sha"]
                or service.get("user") != f"{os.getuid()}:{os.getgid()}"
                or service.get("ports") or service.get("privileged")
                or service.get("read_only") is not True
                or service.get("depends_on")
                or set(service.get("networks", {})) != {"default", "gace-internal"}
                or networks["gace-internal"].get("external") is not True
                or networks["gace-internal"].get("name") != "gace-internal"):
            raise AdmissionError("PROJECT_CONTROL_COMPOSE_TOPOLOGY_MISMATCH")
        mounts = service.get("volumes", [])
        refs = admission.get("configuration_refs")
        if not isinstance(refs, dict) or set(refs) != {"gh_config_dir", "delivery_secret_file"}:
            raise AdmissionError("PROJECT_CONTROL_OWNER_CONFIG_REFERENCE_INVALID")
        expected = {"/run/gh": ("directory", refs["gh_config_dir"]),
                    "/run/secrets/project-control-delivery": ("file", refs["delivery_secret_file"])}
        environment = service.get("environment", {})
        if (environment.get("GH_CONFIG_DIR") != "/run/gh"
                or environment.get("GACE_PROJECT_CONTROL_DELIVERY_SECRET_FILE") != "/run/secrets/project-control-delivery"):
            raise AdmissionError("PROJECT_CONTROL_CONFIG_REFERENCE_MISMATCH")
        identities = []
        if len(mounts) != len(expected):
            raise AdmissionError("PROJECT_CONTROL_MOUNT_MISMATCH")
        for mount in mounts:
            reference = expected.pop(mount.get("target"), None)
            if (reference is None or mount.get("type") != "bind" or mount.get("read_only") is not True
                    or not isinstance(mount.get("source"), str)):
                raise AdmissionError("PROJECT_CONTROL_MOUNT_MISMATCH")
            kind, approved_path = reference
            if mount["source"] != approved_path:
                raise AdmissionError("PROJECT_CONTROL_CONFIG_REFERENCE_MISMATCH")
            path = Path(mount["source"])
            if (not path.is_absolute() or path.resolve(strict=True) != path
                    or (kind == "directory" and not path.is_dir())
                    or (kind == "file" and not path.is_file())
                    or not os.access(path, os.R_OK | (os.X_OK if kind == "directory" else 0))):
                raise AdmissionError("PROJECT_CONTROL_MOUNT_UNAVAILABLE")
            info = path.stat()
            identities.append((mount["target"], str(path), info.st_dev, info.st_ino,
                               info.st_mtime_ns, info.st_ctime_ns, info.st_size))
        if command(["docker", "network", "inspect", "--format", "{{.Name}}", "gace-internal"], timeout=15) != "gace-internal":
            raise AdmissionError("PROJECT_CONTROL_INTERNAL_NETWORK_UNAVAILABLE")
        return tuple(sorted(identities))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        if isinstance(exc, AdmissionError):
            raise
        raise AdmissionError("PROJECT_CONTROL_CONFIG_UNVERIFIED") from None


def deploy(registry, repository, target_sha, service, *, apply=False,
           decision_reader=None, initial_consumer=None):
    # These capabilities are injected by the existing independently authorized
    # owner-local process. There is no request/CLI field to supply a grant.
    def inspect():
        if decision_reader is None:
            return inspect_host(registry, repository, target_sha, service)
        return inspect_host(registry, repository, target_sha, service, decision_reader=decision_reader)
    a = inspect()
    prefix = compose_prefix(a)
    # Validate project-owned Compose topology before any apply. No arbitrary service name.
    services = command([*prefix, "config", "--services"], timeout=45).splitlines()
    if service not in services:
        raise AdmissionError("COMPOSE_SERVICE_MISMATCH")
    before_id = verify_existing_project(prefix, a, service)
    config_identity = None
    if a.get("project_control") is True:
        config_identity = verify_project_control_config(prefix, a)
    core = repository == "G-ACE-inc/server-core"
    image = None
    if core:
        control = a.get("project_control") is True
        tag = ("server-core-project-control:hostsha-" if control else "server-core-bounded-host:hostsha-") + target_sha
        image = command(["docker", "image", "inspect", "--format", "{{.Id}}", tag], timeout=15)
        revision = command(["docker", "image", "inspect", "--format",
                            '{{index .Config.Labels "org.opencontainers.image.revision"}}', image], timeout=15)
        if (not re.fullmatch(r"sha256:[a-f0-9]{64}", image) or revision != target_sha
                or (control and image != a["approved_image_id"])):
            raise AdmissionError("SERVICE_IMAGE_SOURCE_MISMATCH")
    if not apply:
        return {"state": "SERVICE_DEPLOY_PREFLIGHT_PASS", "repository": repository,
                "service": service, "source_sha": target_sha, "mutation_performed": False,
                **({"placement": "INITIAL" if before_id is None else "UPDATE",
                    "image_id": image} if a.get("project_control") is True else {})}
    # Exact source+Compose hash must still be stable after preflight.
    inspected = inspect()
    if inspected != a:
        raise AdmissionError("COMPOSE_CHANGED_DURING_PREFLIGHT")
    if verify_existing_project(prefix, a, service) != before_id:
        raise AdmissionError("COMPOSE_SERVICE_CHANGED_DURING_PREFLIGHT")
    if a.get("project_control") is True:
        if verify_project_control_config(prefix, a) != config_identity:
            raise AdmissionError("PROJECT_CONTROL_CONFIG_CHANGED_DURING_PREFLIGHT")
        # Recheck the exact approved image tag immediately before Compose up.
        if command(["docker", "image", "inspect", "--format", "{{.Id}}", tag], timeout=15) != image:
            raise AdmissionError("SERVICE_IMAGE_SOURCE_MISMATCH")
        if before_id is None:
            # The existing independent owner decision authority must atomically
            # consume the exact one-use initial placement before Docker up.
            # Failure or uncertain outcome is not permission to try again.
            if not callable(initial_consumer):
                raise AdmissionError("PROJECT_CONTROL_INITIAL_CONSUMPTION_REQUIRED")
            try:
                if initial_consumer(json.loads(json.dumps(a["owner_decision"]))) is not True:
                    raise AdmissionError("PROJECT_CONTROL_INITIAL_CONSUMPTION_DENIED")
            except AdmissionError:
                raise
            except (OSError, RuntimeError, ValueError, TypeError, KeyError):
                raise AdmissionError("PROJECT_CONTROL_INITIAL_CONSUMPTION_UNVERIFIED") from None
    flags = ["--no-build", "--pull", "never"] if core else ["--build"]
    initial = a.get("project_control") is True and before_id is None
    recovered = False
    try:
        command([*prefix, "up", "--detach", "--no-deps", *flags, service], timeout=900)
    except AdmissionError:
        if not initial:
            raise
        # Initial permission was already consumed. Compose may have placed
        # the service before losing its response. Inspect the same admitted
        # project once; never call up or consume the decision again.
        if verify_project_control_config(prefix, a) != config_identity:
            raise AdmissionError("PROJECT_CONTROL_INITIAL_RESULT_UNRESOLVED") from None
        if verify_existing_project(prefix, a, service) is None:
            raise AdmissionError("PROJECT_CONTROL_INITIAL_RESULT_UNRESOLVED") from None
        recovered = True
    # Docker Compose ps ID must correspond to the registered service (not arbitrary docker ps).
    ids = command([*prefix, "ps", "--quiet", service], timeout=30).splitlines()
    if len(ids) != 1 or not re.fullmatch(r"[a-f0-9]{12,64}", ids[0]):
        raise AdmissionError("COMPOSE_CONTAINER_ID_MISSING")
    container_id = ids[0]
    if a.get("compose_project_name") and verify_existing_project(prefix, a, service) != container_id:
        raise AdmissionError("SERVICE_RUNTIME_MISMATCH")
    label = command(["docker", "inspect", "--format",
                     '{{index .Config.Labels "com.docker.compose.service"}}', container_id], timeout=15)
    status = command(["docker", "inspect", "--format", "{{.State.Status}}", container_id], timeout=15)
    if label != service or status != "running":
        raise AdmissionError("SERVICE_RUNTIME_MISMATCH")
    health = wait_for_service_health(container_id)
    if core and (health != "healthy" or command(
            ["docker", "inspect", "--format", "{{.Image}}", container_id], timeout=15) != image):
        raise AdmissionError("SERVICE_IMAGE_SOURCE_MISMATCH")
    return {"state": "SERVICE_DEPLOY_RUNTIME_RUNNING", "repository": repository,
            "service": service, "source_sha": target_sha, "container_id": container_id,
            "health": health, "mutation_performed": True,
            **({"initial_placement_response_recovered": True} if recovered else {})}


def main(argv=None, *, decision_reader=None, initial_consumer=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository", required=True)
    ap.add_argument("--target-sha", required=True)
    ap.add_argument("--service", required=True)
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    try:
        result = deploy(json.loads(REGISTRY.read_text()), args.repository, args.target_sha,
                        args.service, apply=args.apply, decision_reader=decision_reader,
                        initial_consumer=initial_consumer)
        print(json.dumps(result, sort_keys=True))
    except AdmissionError as exc:
        print(json.dumps({"state": "FAIL", "failure_class": str(exc)}))
        return 1
    except (OSError, ValueError):
        print(json.dumps({"state": "FAIL", "failure_class": "SERVICE_DEPLOY_DENIED"}))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
