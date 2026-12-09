"""DC10-B6 adapter for a reviewed, successful local updater invocation.

Call only from the authorized root deployment wrapper after exit code zero
and its health check. This is not a CLI and must never accept remote events.
The receipt's deployment_authorized=False is intentional publication policy,
not proof of a failed deployment. Actual apply evidence comes from the updater.
"""
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import stat
import time

import deployment_history as history
import deployment_history_store as store

CONFIG = Path("/opt/ashare/config")
PREFIX = history.PREFIX
ROLES = history.ROLES
LOCKS = (Path("/run/lock/ashare-release-fetch.lock"),
         Path("/run/lock/ashare-production-pipeline.lock"))
UPDATER = Path("/opt/ashare/scripts/ashare-update.py")
DEPLOY = Path("/opt/ashare/scripts/ashare-production-deploy.sh")
HASHES = {
    UPDATER: "be0c84088409c7e78113003892d1a2e652991a7c09ecc760394c7ece5a51b518",
    DEPLOY: "08a29bf599c1bc693db99d97a2c9007c594b46c98c4bba0976bdca84c8be1f2c",
}
READY = "PASS: authenticated loopback SQL/archive/snapshot readiness"
SUCCESS = "PASS: latest release installed and receipt saved automatically."
UNCHANGED = "NO UPDATE: both production image digests already installed; no restart."
ROLLBACK = "FAIL: restoring previous image configuration"


def one(lines, pattern):
    hits = [(i, m) for i, line in enumerate(lines)
            if (m := re.fullmatch(pattern, line))]
    if len(hits) != 1:
        raise ValueError("missing or ambiguous apply evidence")
    return hits[0]


def parse_apply(stdout, returncode):
    """Parse only exact fixed messages emitted by the hash-reviewed scripts."""
    if returncode != 0:
        return None
    lines = stdout.splitlines()
    if ROLLBACK in lines:
        raise ValueError("rollback in successful updater transcript")
    if UNCHANGED in lines:
        if SUCCESS in lines or lines.count(UNCHANGED) != 1:
            raise ValueError("conflicting updater outcomes")
        return None
    verified_at, verified = one(lines,
        r"VERIFIED: successful production run ([1-9][0-9]*), revision ([0-9a-f]{40})")
    rev_at, rev = one(lines, r"Revision: ([0-9a-f]{40})")
    if verified.group(2) != rev.group(1):
        raise ValueError("revision mismatch")
    old, new, indices = {}, {}, []
    for role in ROLES:
        ref = re.escape(PREFIX + role) + r"@sha256:[0-9a-f]{64}"
        i, m = one(lines, role.capitalize() + r": (" + ref + r") -> (" + ref + r")")
        old[role], new[role] = m.groups()
        indices.append(i)
    backup_at, backup = one(lines,
        r"PASS: pair installed; rollback config (/opt/ashare/config/\.env\.rollback-[A-Za-z0-9]{8})")
    success_at, _ = one(lines, re.escape(SUCCESS))
    if (old == new or not verified_at < rev_at < min(indices)
            or not max(indices) < backup_at < success_at
            or sum(line == READY for line in lines[max(indices)+1:backup_at]) < 2):
        raise ValueError("apply sequence or readiness not verified")
    return {"run_id": int(verified.group(1)), "revision": rev.group(1),
            "old": old, "new": new, "backup": backup.group(1)}


def positive_number(value):
    if isinstance(value, str) and re.fullmatch(r"[1-9][0-9]*", value):
        value = int(value)
    if not history.positive(value):
        raise ValueError("invalid publication identity")
    return value


def env_refs(text):
    result = {}
    for role in ROLES:
        values = re.findall(r"^" + role.upper() + r"_IMAGE=(.*)$", text, re.M)
        if len(values) != 1 or not re.fullmatch(
                re.escape(PREFIX + role + "@") + history.ID.pattern, values[0]):
            raise ValueError("invalid pinned rollback configuration")
        result[role] = values[0]
    return result


def build_event(evidence, receipt, inventory, backup_text, now):
    if (receipt.get("complete") is not True
            or receipt.get("deployment_authorized") is not False
            or receipt.get("revision") != evidence["revision"]
            or positive_number(receipt.get("run_id")) != evidence["run_id"]
            or any(receipt.get(role + "_image") != evidence["new"][role]
                   for role in ROLES)):
        raise ValueError("saved publication receipt mismatch")
    attempt = positive_number(receipt.get("attempt"))
    if env_refs(backup_text) != evidence["old"]:
        raise ValueError("rollback evidence mismatch")
    def local_pair(refs):
        images = {}
        for role, ref in refs.items():
            matches = [row for row in inventory["images"] if ref in row["refs"]]
            if len(matches) != 1:
                raise ValueError("missing or ambiguous local image")
            row = matches[0]
            images[role] = {"ref": ref, "id": row["id"], "revision": row["revision"]}
        return history.pair({"revision": images["web"]["revision"], "images": images})
    before, after = local_pair(evidence["old"]), local_pair(evidence["new"])
    if after["revision"] != evidence["revision"] or any(
            inventory["configured"][role]["ref"] != after["images"][role]["ref"]
            or inventory["configured"][role]["id"] != after["images"][role]["id"]
            or inventory["configured"][role]["revision"] != after["revision"]
            for role in ROLES):
        raise ValueError("production pair changed after apply")
    event_id = hashlib.sha256(json.dumps(
        {**evidence, "attempt": attempt}, sort_keys=True,
        separators=(",", ":")).encode()).hexdigest()
    return {"outcome": "applied", "apply_success_verified": True,
            "health_verified": True, "receipt_verified": True,
            "before": before, "expected": after, "after": after,
            "run_id": evidence["run_id"], "attempt": attempt,
            "verified_unix": now, "event_id": event_id}


def trusted(path, *, private=False):
    if path.resolve() != path:
        raise ValueError("symlinked integration path")
    for p in (path, *path.parents):
        info = p.stat()
        if info.st_uid != 0 or info.st_mode & 0o022:
            raise ValueError("untrusted integration path")
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or (private and info.st_mode & 0o077):
        raise ValueError("untrusted integration file")


@contextlib.contextmanager
def locked():
    # Updater holds fetch lock, then deploy child holds pipeline lock.
    # Reacquire both only AFTER updater exits, in the same order, nonblocking.
    with contextlib.ExitStack() as stack:
        for path in LOCKS:
            # /run/lock can legitimately be root-owned mode 1777.
            # Sticky ownership plus root-owned single-link file prevents
            # unprivileged replacement. All higher ancestors must be trusted.
            if path.parent.resolve() != path.parent:
                raise ValueError("symlinked lock directory")
            for parent in path.parents:
                info = parent.stat()
                if (not stat.S_ISDIR(info.st_mode) or info.st_uid != 0
                        or (info.st_mode & 0o022 and
                            (parent != path.parent or not info.st_mode & stat.S_ISVTX))):
                    raise ValueError("untrusted lock directory")
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
            stack.callback(os.close, fd)
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0
                    or info.st_mode & 0o022 or info.st_nlink != 1):
                raise ValueError("untrusted integration lock")
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def record_after_apply(stdout, returncode):
    if os.geteuid() != 0:
        raise ValueError("root-only deployment registration")
    evidence = parse_apply(stdout, returncode)
    if evidence is None:
        return "not_registered"
    with locked():
        for path, digest in HASHES.items():
            trusted(path)
            if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise ValueError("reviewed helper changed")
        receipt_path = CONFIG / "production-release.json"
        backup_path = Path(evidence["backup"])
        trusted(receipt_path, private=True)
        trusted(backup_path, private=True)
        gc = Path(__file__).resolve().with_name("docker-image-gc.py")
        trusted(gc)
        module = runpy.run_path(str(gc))
        for path in (module["APP"], module["CONF"],
                     module["APP"] / "compose.yaml",
                     module["APP"] / "compose.loopback.yaml"):
            module["trusted"](path)
        inventory = module["inventory"]()
        event = build_event(evidence, json.loads(receipt_path.read_text()),
                            inventory, backup_path.read_text(), int(time.time()))
        with store.local_directory() as fd:
            doc = store.read_at(fd)
            for row in doc["records"]:
                if row["event_id"] == event["event_id"]:
                    event["verified_unix"] = row["verified_unix"]
                    break
            _, status = store.update_at(fd, event)
            return status
