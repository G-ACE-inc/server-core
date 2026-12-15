#!/usr/bin/env python3
"""Registered service deploy admission — read-only authorization/preflight.

This module does NOT execute Docker, mutate a checkout, or grant a receiver
new permissions. A later, separately authorized Host executor may consume its
validated fixed service mapping. Never infer deploy ownership from docker ps.
"""
import hashlib
import json
from pathlib import Path
import re
import subprocess

CORE_ROOT = "/home/admin1/server-core"
REGISTRY = Path(CORE_ROOT) / "operations/master-internal-repositories.json"
PROJECT_CONTROL_GH_CONFIG = "/home/admin1/.config/gh"
SHA = re.compile(r"^[0-9a-f]{40}$")
REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


class AdmissionError(ValueError):
    pass


def read_project_control_decision(reader, repository, target_sha, service, runtime):
    """Only the existing trusted owner-local composition supplies this reader.

    A tracked registry grants static service scope only. The independent
    decision original binds the already adopted commit and exact configuration.
    No CLI/request JSON, registry field, or caller-proposed record is authority.
    """
    if not callable(reader):
        raise AdmissionError("PROJECT_CONTROL_OWNER_DECISION_REQUIRED")
    try:
        proof = reader(repository, target_sha, service)
        if (not isinstance(proof, dict) or set(proof) != {"record", "source_revision"}
                or proof["source_revision"] != target_sha
                or not isinstance(proof["record"], dict)):
            raise AdmissionError("PROJECT_CONTROL_OWNER_DECISION_INVALID")
        record = proof["record"]
        expected = {"repository": repository, "service": service, "approved_source_sha": target_sha,
                    "compose_file": runtime["compose_file"],
                    "compose_project_name": runtime["compose_project_name"],
                    "state": "OWNER_SERVICE_DEPLOY_APPROVED",
                    "dispatch_authorized": True, "revoked": False}
        if (any(record.get(k) != v for k, v in expected.items())
                or record.get("dispatch_authorized") is not True or record.get("revoked") is not False
                or not isinstance(record.get("decision_evidence"), str)
                or not record["decision_evidence"].startswith("https://")
                or not re.fullmatch(r"[0-9a-f]{64}", str(record.get("compose_digest", "")))
                or not re.fullmatch(r"sha256:[a-f0-9]{64}", str(record.get("approved_image_id", "")))
                or type(record.get("allow_initial_placement")) is not bool
                or record.get("configuration_verified") is not True
                or not isinstance(record.get("configuration_evidence"), str)
                or not record["configuration_evidence"].startswith("https://")):
            raise AdmissionError("PROJECT_CONTROL_OWNER_DECISION_INVALID")
        refs = record.get("configuration_refs")
        if (not isinstance(refs, dict) or set(refs) != {"gh_config_dir", "delivery_secret_file"}
                or refs["gh_config_dir"] != PROJECT_CONTROL_GH_CONFIG
                or not isinstance(refs["delivery_secret_file"], str)
                or not Path(refs["delivery_secret_file"]).is_absolute()
                or str(Path(refs["delivery_secret_file"])) != refs["delivery_secret_file"]
                or ".." in Path(refs["delivery_secret_file"]).parts):
            raise AdmissionError("PROJECT_CONTROL_OWNER_CONFIG_REFERENCE_INVALID")
        # Snapshot the independent original, not a mutable reference returned
        # by the owner reader. The executor re-reads it before any mutation.
        return json.loads(json.dumps(record, sort_keys=True, allow_nan=False))
    except AdmissionError:
        raise
    except (OSError, RuntimeError, ValueError, TypeError, KeyError):
        raise AdmissionError("PROJECT_CONTROL_OWNER_DECISION_UNVERIFIED") from None


def require_registered(registry, repository, target_sha, service, *, permission="deploy",
                       decision_reader=None):
    if not isinstance(repository, str) or not REPO.fullmatch(repository):
        raise AdmissionError("REPOSITORY_INVALID")
    if not isinstance(target_sha, str) or not SHA.fullmatch(target_sha):
        raise AdmissionError("TARGET_SHA_INVALID")
    if not isinstance(service, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", service):
        raise AdmissionError("SERVICE_INVALID")
    if not isinstance(registry, dict) or not isinstance(registry.get("repositories"), list):
        raise AdmissionError("REGISTRY_INVALID")
    matches = [x for x in registry["repositories"] if isinstance(x, dict) and x.get("repository") == repository]
    if len(matches) != 1:
        raise AdmissionError("REGISTERED_REPOSITORY_NOT_UNIQUE")
    entry = matches[0]
    if entry.get("enabled") is not True or entry.get("revoked") is not False:
        raise AdmissionError("DELEGATION_DISABLED")
    if entry.get("delegation_mode") != "MASTER_INTERNAL_PERSISTENT" or entry.get("allow_production") is not True:
        raise AdmissionError("DELEGATION_AUTHORITY_DENIED")
    grants = entry.get("allowed_operations", [])
    if permission == "deploy":
        if "deploy" not in grants:
            raise AdmissionError("DEPLOY_OPERATION_NOT_REGISTERED")
    elif permission == "docker.operation":
        # Preserve the already-qualified DebugAI legacy grant, without allowing
        # new per-repository Docker rights to imply image build/deploy rights.
        if "docker.operation" not in grants and not (
            repository == "seigo-gace/debug-ai" and "deploy" in grants
        ):
            raise AdmissionError("DOCKER_OPERATION_NOT_REGISTERED")
    else:
        raise AdmissionError("OPERATION_PERMISSION_INVALID")
    # A separately approved fixed service mapping; the existing Receiver
    # grant does not confer Project Control deployment authority.
    control = repository == "G-ACE-inc/server-core" and service == "server-core-project-control"
    runtime = entry.get("project_control_runtime_target") if control else entry.get("runtime_target")
    decision = None
    if control:
        if permission != "deploy" or not isinstance(runtime, dict):
            raise AdmissionError("SERVICE_NOT_REGISTERED")
        # Never put the commit's own SHA or mutable approval in tracked scope.
        if (set(runtime) != {"services", "deploy_services", "compose_file",
                             "compose_project_name", "health_service"}
                or runtime.get("services") != [service] or runtime.get("deploy_services") != [service]
                or runtime.get("compose_file") != "docker-compose.project-control.yml"
                or runtime.get("compose_project_name") != "server-core-project-control"
                or runtime.get("health_service") != service):
            raise AdmissionError("PROJECT_CONTROL_DEPLOY_REGISTRATION_INVALID")
        if entry.get("server_project_path") != CORE_ROOT:
            raise AdmissionError("HOST_REPOSITORY_PATH_DENIED")
        decision = read_project_control_decision(decision_reader, repository, target_sha, service, runtime)
    if not isinstance(runtime, dict) or not isinstance(runtime.get("services"), list):
        raise AdmissionError("DEPLOY_RUNTIME_NOT_REGISTERED")
    if service not in runtime["services"] or len(set(runtime["services"])) != len(runtime["services"]):
        raise AdmissionError("SERVICE_NOT_REGISTERED")
    # Deployment can be more restricted than registered Docker read/status.
    if permission == "deploy" and "deploy_services" in runtime:
        permitted = runtime["deploy_services"]
        if (not isinstance(permitted, list) or not permitted
                or any(not isinstance(item, str) or item not in runtime["services"] for item in permitted)
                or len(set(permitted)) != len(permitted) or service not in permitted):
            raise AdmissionError("DEPLOY_SERVICE_NOT_REGISTERED")
    compose = runtime.get("compose_file")
    digest = decision["compose_digest"] if control else runtime.get("compose_digest")
    if not isinstance(compose, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+\.ya?ml", compose):
        raise AdmissionError("COMPOSE_PATH_INVALID")
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise AdmissionError("COMPOSE_DIGEST_INVALID")
    path = entry.get("server_project_path")
    if control and path != CORE_ROOT:
        raise AdmissionError("HOST_REPOSITORY_PATH_DENIED")
    core_receiver = (repository == "G-ACE-inc/server-core" and path == "/home/admin1/server-core"
                     and service == "receiver" and compose == "compose.chat-host.yml"
                     and runtime.get("compose_project_name") == "server-core-chat-host")
    if (not isinstance(path, str) or ".." in Path(path).parts
            or not (path.startswith("/home/admin1/projects/") or core_receiver
                    or (control and path == CORE_ROOT))):
        raise AdmissionError("HOST_REPOSITORY_PATH_DENIED")
    # Existing protected Docker registry override schema, in exact declared order.
    overrides = runtime.get("compose_overrides", [])
    if not isinstance(overrides, list) or len(overrides) > 4:
        raise AdmissionError("COMPOSE_OVERRIDE_REGISTRY_INVALID")
    seen = {str(Path(path) / compose)}
    for item in overrides:
        if (not isinstance(item, dict) or set(item) != {"path", "sha256"}
                or not isinstance(item["path"], str)
                or not item["path"].startswith("/home/admin1/")
                or ".." in Path(item["path"]).parts
                or str(Path(item["path"])) != item["path"]
                or not re.fullmatch(r"[A-Za-z0-9_.-]+\.ya?ml", Path(item["path"]).name)
                or not isinstance(item["sha256"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", item["sha256"])
                or item["path"] in seen):
            raise AdmissionError("COMPOSE_OVERRIDE_REGISTRY_INVALID")
        seen.add(item["path"])
    common = runtime.get("git_common_dir")
    if "git_common_dir" in runtime:
        if (not isinstance(common, str) or not common.startswith("/home/admin1/projects/")
                or str(Path(common)) != common or ".." in Path(common).parts
                or Path(common).name != ".git"
                or Path(path) == Path(common).parent
                or Path(common).parent not in Path(path).parents):
            raise AdmissionError("WORKTREE_REGISTRY_INVALID")
    project = registered_project_name(runtime, path)
    remote = entry.get("remote")
    branches = entry.get("allowed_branches")
    if not isinstance(remote, str) or remote != "https://github.com/" + repository + ".git":
        raise AdmissionError("REGISTERED_REMOTE_INVALID")
    if not isinstance(branches, list) or not branches or any(not isinstance(x, str) or not x for x in branches):
        raise AdmissionError("REGISTERED_BRANCHES_INVALID")
    return {"remote": remote, "allowed_branches": list(branches),
            "repository": repository, "target_sha": target_sha, "service": service,
            "root": path, "compose_file": compose, "compose_digest": digest,
            "health_service": runtime.get("health_service"), "health_url": runtime.get("health_url"),
            "compose_overrides": [dict(item) for item in overrides], "git_common_dir": common,
            "compose_project_name": project,
            **({"project_control": True, "approved_image_id": decision["approved_image_id"],
                "allow_initial_placement": decision["allow_initial_placement"],
                "configuration_refs": decision["configuration_refs"],
                "owner_decision": decision} if control else {})}


def registered_project_name(runtime, root):
    """Only allow an explicit project label, not a different project directory."""
    project = runtime.get("compose_project_name")
    if "compose_project_name" in runtime and (
            not isinstance(project, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", project)):
        raise AdmissionError("COMPOSE_PROJECT_NAME_INVALID")
    if runtime.get("compose_project_directory", root) != root:
        raise AdmissionError("COMPOSE_PROJECT_DIRECTORY_MISMATCH")
    if runtime.get("git_common_dir") is not None and project is None:
        raise AdmissionError("WORKTREE_COMPOSE_PROJECT_REQUIRED")
    return project


def compose_prefix(admission):
    """Only use files resolved from the protected registry, never request flags."""
    root = admission["root"]
    prefix = ["docker", "compose", "--project-directory", root]
    if root == "/home/admin1/server-core" and admission["compose_file"] == "compose.chat-host.yml":
        target = admission.get("target_sha")
        if not isinstance(target, str) or not SHA.fullmatch(target):
            raise AdmissionError("TARGET_SHA_INVALID")
        prefix = ["env", "GACE_CHAT_HOST_IMAGE=server-core-bounded-host:hostsha-" + target, *prefix]
    if admission.get("project_control") is True:
        target = admission.get("target_sha")
        if not isinstance(target, str) or not SHA.fullmatch(target):
            raise AdmissionError("TARGET_SHA_INVALID")
        prefix = ["env", "GACE_PROJECT_CONTROL_IMAGE=server-core-project-control:hostsha-" + target, *prefix]
    if admission.get("compose_project_name"):
        prefix.extend(["--project-name", admission["compose_project_name"]])
    prefix.extend(["-f", str(Path(root) / admission["compose_file"])])
    for item in admission.get("compose_overrides", []):
        prefix.extend(["-f", item["path"]])
    return prefix


def read_git(root, *args):
    cmd = ["git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
           "-c", "safe.directory=" + str(root), "-C", str(root)]
    result = subprocess.run([*cmd, *args], capture_output=True, text=True, timeout=15)
    if result.returncode:
        raise AdmissionError("HOST_GIT_READ_FAILED")
    return result.stdout.strip()


def verify_checkout_layout(admission):
    root = Path(admission["root"])
    marker = root / ".git"
    if not root.is_dir() or root.resolve() != root or marker.is_symlink():
        raise AdmissionError("HOST_CHECKOUT_INVALID")
    common = admission.get("git_common_dir")
    if common is None:
        if not marker.is_dir():
            raise AdmissionError("HOST_CHECKOUT_INVALID")
        common = str(marker)
    else:
        # Opt-in only: an owner-registered linked worktree within the same repo.
        registered = Path(common)
        if (not marker.is_file() or not registered.is_dir()
                or registered.resolve() != registered
                or registered.parent not in root.parents):
            raise AdmissionError("HOST_WORKTREE_INVALID")
        gitdir = Path(read_git(root, "rev-parse", "--absolute-git-dir"))
        worktrees = registered / "worktrees"
        if (gitdir.resolve() != gitdir or not gitdir.is_dir()
                or gitdir.parent != worktrees or worktrees.resolve() != worktrees):
            raise AdmissionError("HOST_WORKTREE_INVALID")
    if read_git(root, "rev-parse", "--show-toplevel") != str(root):
        raise AdmissionError("HOST_CHECKOUT_INVALID")
    if read_git(root, "rev-parse", "--path-format=absolute", "--git-common-dir") != common:
        raise AdmissionError("HOST_WORKTREE_COMMON_DIR_MISMATCH")
    return root


def verify_compose_files(admission):
    root = Path(admission["root"])
    files = [(root / admission["compose_file"], admission["compose_digest"])]
    files.extend((Path(item["path"]), item["sha256"])
                 for item in admission.get("compose_overrides", []))
    for index, (path, digest) in enumerate(files):
        prefix = "COMPOSE" if index == 0 else "COMPOSE_OVERRIDE"
        if not path.is_file() or path.resolve() != path or path.is_symlink():
            raise AdmissionError(prefix + "_FILE_NOT_CANONICAL")
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise AdmissionError(prefix + "_DIGEST_MISMATCH")


def inspect_host(registry, repository, target_sha, service, *, decision_reader=None):
    admission = require_registered(registry, repository, target_sha, service, decision_reader=decision_reader)
    root = verify_checkout_layout(admission)
    verify_compose_files(admission)
    if read_git(root, "remote", "get-url", "origin") != admission["remote"]:
        raise AdmissionError("HOST_ORIGIN_MISMATCH")
    if read_git(root, "symbolic-ref", "--short", "HEAD") not in admission["allowed_branches"]:
        raise AdmissionError("HOST_BRANCH_DENIED")
    if read_git(root, "rev-parse", "HEAD") != target_sha:
        raise AdmissionError("HOST_SOURCE_SHA_MISMATCH")
    # The core receiver consumes a prebuilt exact-source image and a pinned
    # Compose file, never the untracked request spool as a build context.
    status_args = ["status", "--porcelain"]
    if repository == "G-ACE-inc/server-core":
        status_args.append("--untracked-files=no")
    if read_git(root, *status_args):
        raise AdmissionError("HOST_CHECKOUT_DIRTY")
    if admission.get("project_control") is True:
        # Require the actual committed registration, not a caller's synthetic
        # registry or a worktree file hidden by Git index flags.
        registry_path = root / "operations/master-internal-repositories.json"
        try:
            if registry_path.is_symlink() or registry_path.resolve(strict=True) != registry_path:
                raise AdmissionError("PROJECT_CONTROL_TRACKED_REGISTRY_MISMATCH")
            raw = registry_path.read_bytes()
            git_blob = hashlib.sha1(b"blob " + str(len(raw)).encode("ascii") + b"\0" + raw).hexdigest()
            if (read_git(root, "rev-parse", "HEAD:operations/master-internal-repositories.json") != git_blob
                    or json.loads(raw) != registry):
                raise AdmissionError("PROJECT_CONTROL_TRACKED_REGISTRY_MISMATCH")
        except (OSError, ValueError, subprocess.TimeoutExpired):
            raise AdmissionError("PROJECT_CONTROL_TRACKED_REGISTRY_MISMATCH") from None
    return {**admission, "state": "DEPLOY_ADMISSION_PREFLIGHT_PASS", "mutation_performed": False}


def main(argv=None, *, decision_reader=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository", required=True)
    ap.add_argument("--target-sha", required=True)
    ap.add_argument("--service", required=True)
    args = ap.parse_args(argv)
    try:
        result = inspect_host(json.loads(REGISTRY.read_text()), args.repository, args.target_sha, args.service,
                              decision_reader=decision_reader)
        print(json.dumps({k: v for k, v in result.items() if k not in {"owner_decision", "configuration_refs"}}, sort_keys=True))
    except AdmissionError as exc:
        print(json.dumps({"state": "FAIL", "failure_class": str(exc)}))
        return 1
    except (OSError, ValueError, subprocess.TimeoutExpired):
        print(json.dumps({"state":"FAIL", "failure_class":"DEPLOY_ADMISSION_DENIED"}))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
