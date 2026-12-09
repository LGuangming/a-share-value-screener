"""DC10-B5: durable, local deployment journal storage; no Docker calls.

Not installed or invoked by the production service. The caller must hold the
reviewed production pipeline lock and supply independently verified apply
evidence. The separate journal lock serializes journal readers/writers.
"""
import contextlib
import fcntl
import json
import os
from pathlib import Path
import secrets
import stat

import deployment_history as history

DIRECTORY = Path("/var/lib/ashare-control-snapshots")
NAME = "deployment-history.json"
LOCK = ".deployment-history.lock"
MAX_BYTES = 4 * 1024 * 1024
FLAGS = os.O_NOFOLLOW | os.O_CLOEXEC


def _check_directory(fd):
    info = os.fstat(fd)
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
            or info.st_mode & 0o022):
        raise ValueError("untrusted journal directory")


def _check_file(fd):
    info = os.fstat(fd)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
        raise ValueError("untrusted journal file")
    return info


@contextlib.contextmanager
def _locked(dir_fd):
    _check_directory(dir_fd)
    fd = os.open(LOCK, os.O_RDWR | os.O_CREAT | os.O_NONBLOCK | FLAGS,
                 0o600, dir_fd=dir_fd)
    try:
        _check_file(fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def _unique_keys(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _read(dir_fd):
    fd = os.open(NAME, os.O_RDONLY | os.O_NONBLOCK | FLAGS, dir_fd=dir_fd)
    with os.fdopen(fd, "rb") as stream:
        if _check_file(stream.fileno()).st_size > MAX_BYTES:
            raise ValueError("journal too large")
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("journal too large")
    return history.validate(json.loads(data, object_pairs_hook=_unique_keys))


def _write(dir_fd, doc, *, create=False):
    data = (json.dumps(history.validate(doc), sort_keys=True,
                       allow_nan=False, separators=(",", ":")) + "\n").encode()
    if len(data) > MAX_BYTES:
        raise ValueError("journal too large")
    tmp = ".deployment-history-" + secrets.token_hex(16)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | FLAGS,
                 0o600, dir_fd=dir_fd)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if create:
            # No-clobber initialization even if an unexpected file appears.
            os.link(tmp, NAME, src_dir_fd=dir_fd, dst_dir_fd=dir_fd,
                    follow_symlinks=False)
            os.unlink(tmp, dir_fd=dir_fd)
        else:
            os.replace(tmp, NAME, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
        os.fsync(dir_fd)
    finally:
        try:
            os.unlink(tmp, dir_fd=dir_fd)
        except FileNotFoundError:
            pass


def initialize_at(dir_fd):
    """Explicit first-time initialization. Never replace existing state."""
    with _locked(dir_fd):
        _write(dir_fd, history.empty(), create=True)


def read_at(dir_fd):
    with _locked(dir_fd):
        return _read(dir_fd)


def update_at(dir_fd, event):
    with _locked(dir_fd):
        # Missing/corrupt/untrusted state blocks; never silently bootstrap.
        before = _read(dir_fd)
        after, status = history.record_success(before, event)
        if status == "registered":
            _write(dir_fd, after)
        return after, status


@contextlib.contextmanager
def local_directory():
    """Production path only; root-owned non-writable ancestor chain."""
    if os.geteuid() != 0 or DIRECTORY.resolve() != DIRECTORY:
        raise ValueError("root-only trusted journal path")
    for path in (DIRECTORY, *DIRECTORY.parents):
        info = path.stat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != 0
                or info.st_mode & 0o022):
            raise ValueError("untrusted journal ancestor")
    fd = os.open(DIRECTORY, os.O_RDONLY | os.O_DIRECTORY | FLAGS)
    try:
        _check_directory(fd)
        yield fd
    finally:
        os.close(fd)


def initialize_local():
    with local_directory() as fd:
        initialize_at(fd)


def record_local_success(event):
    with local_directory() as fd:
        return update_at(fd, event)
