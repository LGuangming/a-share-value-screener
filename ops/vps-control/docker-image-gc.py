#!/usr/bin/python3
"""DC10-A: local, read-only image inventory; never deletes or pulls images."""
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

DOCKER = ["/usr/bin/docker", "--host", "unix:///var/run/docker.sock"]
APP = Path("/opt/ashare/app")
CONF = Path("/opt/ashare/config/.env")
LOCK = Path("/run/lock/ashare-production-pipeline.lock")
ENV = {"PATH": "/usr/bin:/bin", "HOME": "/root"}
PREFIX = "ghcr.io/lguangming/a-share-value-screener-"
REPOS = {PREFIX + role: role for role in ("web", "worker")}
REPOS.update({PREFIX + role + "-test-pr28": "test-" + role
              for role in ("web", "worker")})
ID = re.compile(r"sha256:[a-f0-9]{64}")
REV = re.compile(r"[a-f0-9]{40}")
STAGE = "startup"


def stage(name):
    global STAGE
    STAGE = name


def blocked_report(exc):
    # Only fixed stage names and exception categories, never raw exception text.
    if isinstance(exc, BlockingIOError) and STAGE == "pipeline_lock_acquire":
        reason = "pipeline_busy"
    elif isinstance(exc, FileNotFoundError):
        reason = "required_path_missing"
    elif isinstance(exc, PermissionError):
        reason = "permission_denied"
    elif isinstance(exc, subprocess.TimeoutExpired):
        reason = "docker_timeout"
    elif isinstance(exc, (ValueError, KeyError, TypeError)):
        reason = "validation_or_format_failed"
    else:
        reason = "unexpected_error"
    return {"status": "DC10_IMAGE_GC_PREFLIGHT_BLOCKED",
            "stage": STAGE, "reason": reason, "apply_enabled": False}


def require_id(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ValueError("invalid image identifier")
    return value


def repository(ref):
    return ref.split("@", 1)[0].rsplit(":", 1)[0] if "/" in ref else ref.split(":", 1)[0]


def managed_kind(refs):
    # Any unknown alias protects the entire image; bootstrap aliases are protected too.
    if not refs:
        return None
    kinds = {REPOS.get(repository(ref)) for ref in refs}
    if len(kinds) != 1 or None in kinds or any(":bootstrap-" in ref for ref in refs):
        return None
    return kinds.pop()


def classify(images, container_ids, configured_ids):
    protected = set(container_ids) | set(configured_ids)
    rows = []
    for image in images:
        image_id = require_id(image["id"])
        refs = sorted(set(image["refs"]))
        kind = managed_kind(refs)
        if image_id in protected:
            reason = "container_or_current_compose"
        elif kind is None:
            reason = "unmanaged_or_ambiguous"
        else:
            reason = "deployment_history_and_task_references_unverified"
        rows.append({"id": image_id, "kind": kind, "refs": refs,
                     "created": image["created"], "revision": image["revision"],
                     "decision": "retain", "reason": reason})
    return sorted(rows, key=lambda row: row["id"])


def run(args):
    proc = subprocess.run(DOCKER + args, cwd=APP, env=ENV,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, timeout=60, check=False)
    if proc.returncode:
        # Compose may include sensitive configuration in diagnostics.
        raise ValueError("Docker inspection failed")
    return proc.stdout.strip()


def trusted(path):
    if path.resolve() != path:
        raise ValueError("symlink in trusted path")
    for p in (path, *path.parents):
        s = p.stat()
        if s.st_uid != 0 or s.st_mode & 0o022:
            raise ValueError("untrusted local path")


def inspect_image(ref):
    fmt = ('{{json .Id}}\t{{json .RepoTags}}\t{{json .RepoDigests}}'
           '\t{{json .Created}}\t{{json (index .Config.Labels "org.opencontainers.image.revision")}}')
    fields = [json.loads(value) for value in run(
        ["image", "inspect", "--format", fmt, ref]).split("\t")]
    image_id, tags, digests, created, revision = fields
    return {"id": require_id(image_id), "refs": (tags or []) + (digests or []),
            "created": created,
            "revision": revision if isinstance(revision, str) and REV.fullmatch(revision) else None}


def inventory():
    compose = ["compose", "-p", "ashare", "--env-file", str(CONF),
               "-f", "compose.yaml", "-f", "compose.loopback.yaml", "--profile", "worker"]
    # Resolved config is used only in memory. Never publish the config or environment.
    stage("compose_config")
    services = json.loads(run(compose + ["config", "--format", "json"]))["services"]
    configured = {}
    for role in ("web", "worker"):
        stage("compose_" + role + "_digest")
        ref = services[role]["image"]
        if not isinstance(ref, str) or not re.fullmatch(
                re.escape(PREFIX + role) + r"@sha256:[a-f0-9]{64}", ref):
            raise ValueError("current compose image is not an immutable production digest")
        stage("compose_" + role + "_image_inspect")
        configured[role] = inspect_image(ref)
    stage("production_web_container_lookup")
    web = run(compose + ["ps", "-q", "web"])
    if not re.fullmatch(r"[a-f0-9]{12,64}", web):
        raise ValueError("unexpected production web container")
    stage("production_web_health_and_image")
    actual, state, health = run(["container", "inspect", "--format",
        '{{.Image}} {{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}',
        web]).split()
    if require_id(actual) != configured["web"]["id"] or (state, health) != ("running", "healthy"):
        raise ValueError("current web image or health mismatch")
    stage("container_inventory")
    container_ids = set()
    for cid in set(run(["ps", "-aq", "--no-trunc"]).splitlines()):
        if not re.fullmatch(r"[a-f0-9]{64}", cid):
            raise ValueError("unexpected container identifier")
        container_ids.add(require_id(run(["container", "inspect", "--format", "{{.Image}}", cid])))
    stage("image_inventory_list")
    refs = sorted(set(run(["image", "ls", "-aq", "--no-trunc"]).splitlines()))
    stage("image_inventory_inspect")
    images = [inspect_image(require_id(ref)) for ref in refs]
    # Resolve aliases to canonical IDs and deduplicate.
    unique = {image["id"]: image for image in images}
    configured_ids = {image["id"] for image in configured.values()}
    stage("inventory_consistency")
    if not (container_ids | configured_ids) <= set(unique):
        raise ValueError("inventory changed or incomplete")
    return {"status": "DC10_IMAGE_GC_PREFLIGHT_V1", "mode": "read_only",
            "captured_unix": int(time.time()), "apply_enabled": False,
            "blockers": ["verified_successful_pair_history_missing",
                         "pending_task_and_replay_references_not_validated",
                         "lock_coverage_not_validated"],
            "configured": {role: {"id": img["id"], "revision": img["revision"]}
                           for role, img in configured.items()},
            "images": classify(unique.values(), container_ids, configured_ids)}


def main():
    if sys.argv[1:] != ["--dry-run"] or os.geteuid() != 0:
        raise SystemExit("root-only read-only usage: docker-image-gc.py --dry-run")
    for name, path in (("app", APP), ("env", CONF), ("compose", APP / "compose.yaml"),
                       ("compose_loopback", APP / "compose.loopback.yaml")):
        stage("trusted_" + name)
        trusted(path)
    # Existing lock only: do not create, replace, or change its permissions.
    stage("pipeline_lock_open")
    fd = os.open(LOCK, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        stage("pipeline_lock_permissions")
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022 or info.st_nlink != 1:
            raise ValueError("untrusted production lock")
        stage("pipeline_lock_acquire")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        print(json.dumps(inventory(), indent=2))
    finally:
        os.close(fd)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # No tracebacks or raw subprocess output: potential credential exposure.
        print(json.dumps(blocked_report(exc)), file=sys.stderr)
        sys.exit(1)
