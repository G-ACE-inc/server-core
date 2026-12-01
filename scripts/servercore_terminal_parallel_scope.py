"""Scheduling only: preserve global exclusivity unless complete scope is declared."""
from contextlib import contextmanager, ExitStack
import hashlib
import os
from pathlib import Path
import re
import time

RESOURCE = re.compile(r"[a-z][a-z0-9-]{0,23}:[a-z0-9][a-z0-9._/-]{0,127}\Z")
REQUEST = re.compile(r"req_[a-f0-9]{24}\Z")
MAX_RESOURCES = 8
MAX_PARALLEL = 4


def normalize_resources(value):
    if (not isinstance(value, list) or not 1 <= len(value) <= MAX_RESOURCES
            or any(not isinstance(x, str) or not RESOURCE.fullmatch(x)
                   or any(part in ("", ".", "..") for part in x.split(":", 1)[1].split("/"))
                   for x in value) or len(set(value)) != len(value)):
        raise ValueError("HOST_PARALLEL_RESOURCES_INVALID")
    return sorted(value)


class ExecutionBusy(RuntimeError):
    """A new operation could not claim its existing execution resources."""


@contextmanager
def file_lock(path, mode, *, wait=True):
    import fcntl
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as lock:
        try:
            fcntl.flock(lock.fileno(), mode | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError:
            raise ExecutionBusy("HOST_COMMAND_BUSY") from None
        yield


def private_lock_root(result_dir):
    base = Path(result_dir)
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    if base.is_symlink() or not base.is_dir() or base.stat().st_uid != os.getuid():
        raise ValueError("HOST_PARALLEL_LOCK_ROOT_INVALID")
    os.chmod(base, 0o700)
    root = base / ".terminal-execution-locks"
    root.mkdir(exist_ok=True, mode=0o700)
    if root.is_symlink() or not root.is_dir() or root.stat().st_uid != os.getuid():
        raise ValueError("HOST_PARALLEL_LOCK_ROOT_INVALID")
    os.chmod(root, 0o700)
    return root


@contextmanager
def bounded_slot(root, *, wait=True):
    import fcntl
    while True:
        for n in range(MAX_PARALLEL):
            fd = os.open(root / ("slot-" + str(n)), os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            try:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    continue
                yield
                return
            finally:
                os.close(fd)
        if not wait:
            raise ExecutionBusy("HOST_COMMAND_BUSY")
        time.sleep(.05)


@contextmanager
def execution_lock(global_path, result_dir, request_id, resources=None, *, repository=None, wait=True):
    """Global exclusive compatibility; scoped locks are cooperative, not a sandbox."""
    import fcntl
    if not isinstance(request_id, str) or not REQUEST.fullmatch(request_id):
        raise ValueError("HOST_PARALLEL_REQUEST_INVALID")
    if resources is None:
        with file_lock(global_path, fcntl.LOCK_EX, wait=wait):
            yield
        return
    keys = set(normalize_resources(resources))
    if repository is not None:
        key = "repo:" + repository.lower()
        if not RESOURCE.fullmatch(key):
            raise ValueError("HOST_PARALLEL_REPOSITORY_INVALID")
        keys.add(key)
    with file_lock(global_path, fcntl.LOCK_SH, wait=wait):
        root = private_lock_root(result_dir)
        with ExitStack() as stack:
            stack.enter_context(file_lock(root / ("request-" + request_id), fcntl.LOCK_EX, wait=wait))
            for key in sorted(keys):
                digest = hashlib.sha256(key.encode()).hexdigest()
                stack.enter_context(file_lock(root / ("resource-" + digest), fcntl.LOCK_EX, wait=wait))
            stack.enter_context(bounded_slot(root, wait=wait))
            yield
