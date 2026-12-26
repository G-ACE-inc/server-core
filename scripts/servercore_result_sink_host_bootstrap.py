#!/usr/bin/env python3
"""Idempotent opt-in installer for the separate bounded Host result sink.

Installs ONE admin1 user-level systemd unit (no root, no new Token, workflow,
MCP or network listener). The UNIX socket lives next to the source-reflect
socket; the read-only Receiver can connect but never receives Docker access.
Preflight (default) mutates nothing.
"""
import argparse
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import time

ROOT = Path("/home/admin1/server-core")
UNIT = Path("/home/admin1/.config/systemd/user/gace-servercore-result-sink.service")
RUN_DIR = Path("/run/gace")
SOCKET = RUN_DIR / "servercore-result.sock"
SERVICE = UNIT.name
SHA = re.compile(r"^[0-9a-f]{40}$")
APPROVED_ORIGINS = frozenset((
    "https://github.com/G-ACE-inc/server-core.git",
    "git@github.com:G-ACE-inc/server-core.git",
))

UNIT_TEXT = """[Unit]
Description=G-ACE server-core bounded Host result sink and publisher (UNIX only)

[Service]
Type=simple
WorkingDirectory=/home/admin1/server-core
ExecStartPre=/usr/bin/test -d /run/gace
ExecStart=/usr/bin/python3 /home/admin1/server-core/scripts/servercore_result_sink.py
UMask=0117
NoNewPrivileges=yes
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
"""


class AdmissionError(Exception):
    pass


def git(*args):
    cmd = ["git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
           "-c", "safe.directory=" + str(ROOT), "-C", str(ROOT), *args]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=25)
    except (OSError, subprocess.TimeoutExpired):
        raise AdmissionError("GIT_PREFLIGHT_FAILED") from None
    if result.returncode:
        raise AdmissionError("GIT_PREFLIGHT_FAILED")
    return result.stdout.strip()


def configured_unit(devlog_outbox=None, devlog_producer_revision=None):
    """Explicit existing owner-local configuration; no inferred outbox or revision."""
    if devlog_outbox is None and devlog_producer_revision is None:
        return UNIT_TEXT
    if (devlog_outbox is None or not isinstance(devlog_producer_revision,str)
            or not SHA.fullmatch(devlog_producer_revision)):
        raise AdmissionError("DEVLOG_OWNER_CONFIG_PAIR_REQUIRED")
    outbox=str(devlog_outbox)
    # systemd ExecStart argument syntax must not reinterpret path characters.
    # The producer binding separately verifies the actual private existing DB.
    if not re.fullmatch(r"/[A-Za-z0-9_./-]+",outbox) or Path(outbox).resolve()!=Path(outbox):
        raise AdmissionError("DEVLOG_OWNER_OUTBOX_PATH_INVALID")
    return UNIT_TEXT.replace(
        "ExecStart=/usr/bin/python3 /home/admin1/server-core/scripts/servercore_result_sink.py\n",
        "ExecStart=/usr/bin/python3 /home/admin1/server-core/scripts/servercore_result_sink.py"
        + " --devlog-outbox " + outbox + " --devlog-producer-revision "
        + devlog_producer_revision + "\n")


def preflight(expected_head, *, devlog_outbox=None, devlog_producer_revision=None):
    if not isinstance(expected_head, str) or not SHA.fullmatch(expected_head):
        raise AdmissionError("EXPECTED_SHA_INVALID")
    if not ROOT.is_dir() or ROOT.is_symlink() or ROOT.resolve() != ROOT:
        raise AdmissionError("CANONICAL_ROOT_DENIED")
    if not (ROOT / ".git").is_dir() or (ROOT / ".git").is_symlink():
        raise AdmissionError("GIT_CHECKOUT_INVALID")
    if not (ROOT / "scripts/servercore_result_sink.py").is_file():
        raise AdmissionError("RESULT_SINK_SOURCE_MISSING")
    if git("rev-parse", "--abbrev-ref", "HEAD") != "main":
        raise AdmissionError("BRANCH_NOT_MAIN")
    if git("remote", "get-url", "origin") not in APPROVED_ORIGINS:
        raise AdmissionError("REMOTE_ORIGIN_DENIED")
    if git("rev-parse", "HEAD") != expected_head:
        raise AdmissionError("SOURCE_HEAD_MISMATCH")
    # Tracked source files must be exact; Host-local registry edits owned by other CUs are not touched.
    if [line for line in git("status", "--porcelain", "--", "scripts").splitlines() if line]:
        raise AdmissionError("RESULT_SINK_SOURCE_DIRTY")
    if not RUN_DIR.is_dir() or RUN_DIR.is_symlink():
        raise AdmissionError("SOCKET_PARENT_MISSING")
    if os.geteuid() == 0:
        raise AdmissionError("ROOT_INSTALL_DENIED")
    if UNIT.is_symlink():
        raise AdmissionError("UNIT_SYMLINK_DENIED")
    desired=configured_unit(devlog_outbox,devlog_producer_revision)
    if UNIT.exists() and UNIT.read_text() not in (UNIT_TEXT,desired):
        raise AdmissionError("EXISTING_UNIT_CONFLICT")
    if devlog_outbox is not None:
        # Reuse the existing producer's exact-source and existing-outbox checks.
        # No install, restart, new DB or credentials in preflight.
        from servercore_result_sink import bind_existing_devlog_producer
        try:
            bind_existing_devlog_producer(devlog_outbox,devlog_producer_revision)
        except Exception:
            raise AdmissionError("DEVLOG_OWNER_BINDING_UNVERIFIED") from None
    return desired


def systemctl_user(*args):
    try:
        result = subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        raise AdmissionError("SYSTEMD_COMMAND_FAILED") from None
    if result.returncode:
        raise AdmissionError("SYSTEMD_COMMAND_FAILED")


BOUNDED_HOST_CONTAINER = "server-core-bounded-host"


def remount_bounded_host_consumer():
    """Restart the Receiver when Host /run/gace was recreated so stale bind mounts see live sockets."""
    try:
        inspect = subprocess.run(
            ["docker", "inspect", "-f", "{{.State.Running}}", BOUNDED_HOST_CONTAINER],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {"state": "BOUNDED_HOST_REMOUNT_SKIPPED", "reason": "DOCKER_UNAVAILABLE"}
    if inspect.returncode or inspect.stdout.strip() != "true":
        return {"state": "BOUNDED_HOST_REMOUNT_SKIPPED", "reason": "CONTAINER_NOT_RUNNING"}
    try:
        restart = subprocess.run(
            ["docker", "restart", BOUNDED_HOST_CONTAINER],
            capture_output=True,
            text=True,
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {"state": "BOUNDED_HOST_REMOUNT_FAILED", "reason": "DOCKER_RESTART_FAILED"}
    if restart.returncode:
        return {"state": "BOUNDED_HOST_REMOUNT_FAILED", "reason": "DOCKER_RESTART_NONZERO"}
    return {"state": "BOUNDED_HOST_REMOUNTED"}


def install_unit_file(desired):
    # Only the exact old unit can migrate. Already configured units may not
    # silently change revision, outbox, or disable the producer.
    if UNIT.is_symlink():
        raise AdmissionError("UNIT_SYMLINK_DENIED")
    if UNIT.exists():
        existing=UNIT.read_text()
        if existing==desired:
            return
        if existing!=UNIT_TEXT or desired==UNIT_TEXT:
            raise AdmissionError("EXISTING_UNIT_CONFLICT")
        tmp=UNIT.with_suffix(".service.cu445-new")
        fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o644)
        try:
            with os.fdopen(fd,"w",encoding="utf-8") as stream:
                stream.write(desired)
                stream.flush()
                os.fsync(stream.fileno())
            if UNIT.is_symlink() or UNIT.read_text()!=existing:
                raise AdmissionError("EXISTING_UNIT_CHANGED")
            os.replace(tmp,UNIT)
            directory=os.open(UNIT.parent,os.O_RDONLY|os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            tmp.unlink(missing_ok=True)
    else:
        UNIT.parent.mkdir(parents=True,exist_ok=True)
        fd=os.open(UNIT,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o644)
        with os.fdopen(fd,"w",encoding="utf-8") as stream:
            stream.write(desired)


def install(expected_head, *, devlog_outbox=None, devlog_producer_revision=None):
    desired=preflight(expected_head,devlog_outbox=devlog_outbox,
                      devlog_producer_revision=devlog_producer_revision)
    install_unit_file(desired)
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
    result = {"state": "RESULT_SINK_READY", "sha": expected_head, "socket": str(SOCKET)}
    result["devlog_configured"] = devlog_outbox is not None
    result["bounded_host"] = remount_bounded_host_consumer()
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--expected-head", required=True)
    parser.add_argument("--install", action="store_true")
    parser.add_argument("--devlog-outbox",type=Path,
                        help="owner-supplied existing private TGserver outbox, never created here")
    parser.add_argument("--devlog-producer-revision",
                        help="owner-supplied adopted exact TGserver revision")
    args = parser.parse_args()
    config={"devlog_outbox":args.devlog_outbox,"devlog_producer_revision":args.devlog_producer_revision}
    try:
        if args.install:
            result = install(args.expected_head,**config)
        else:
            preflight(args.expected_head,**config)
            result = {"state": "RESULT_SINK_PREFLIGHT_PASS", "sha": args.expected_head,
                      "devlog_configured":args.devlog_outbox is not None,
                      "mutation_performed": False}
        print(json.dumps(result, sort_keys=True))
        return 0
    except (AdmissionError, OSError) as exc:
        code = str(exc) if isinstance(exc, AdmissionError) else "HOST_PERMISSION_OR_IO_DENIED"
        print(json.dumps({"state": "FAIL", "failure_class": code}, sort_keys=True))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
