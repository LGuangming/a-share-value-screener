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
CURRENT_IMAGE = None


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
    report = {"status": "DC10_IMAGE_GC_PREFLIGHT_BLOCKED",
              "stage": STAGE, "reason": reason, "apply_enabled": False}
    if CURRENT_IMAGE is not None:
        report["image_id"] = CURRENT_IMAGE
    return report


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


def listing_id(value):
    # Different Docker image stores can display a bare full digest.
    if isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value):
        value = "sha256:" + value
    return require_id(value)


def parse_image(doc):
    if not isinstance(doc, dict):
        raise ValueError("invalid image object")
    refs = []
    for key in ("RepoTags", "RepoDigests"):
        values = doc.get(key)
        if values is None:
            continue
        if not isinstance(values, list) or any(
                not isinstance(v, str) or not v for v in values):
            raise ValueError("invalid image aliases")
        refs.extend(values)
    config = doc.get("Config")
    if config is None:
        config = {}
    if not isinstance(config, dict):
        raise ValueError("invalid image config")
    labels = config.get("Labels")
    if labels is None:
        labels = {}
    if not isinstance(labels, dict):
        raise ValueError("invalid image labels")
    revision = labels.get("org.opencontainers.image.revision")
    created = doc.get("Created")
    if created is not None and not isinstance(created, str):
        raise ValueError("invalid image creation time")
    return {"id": require_id(doc.get("Id")), "refs": refs,
            "created": created,
            "revision": revision if isinstance(revision, str) and REV.fullmatch(revision) else None}


def inspect_image(ref):
    # Parse the native JSON object in memory. Avoid Go template lookups on
    # optional Config/Labels fields. Never print the unfiltered inspect object.
    docs = json.loads(run(["image", "inspect", ref]))
    if not isinstance(docs, list) or len(docs) != 1:
        raise ValueError("unexpected inspect result")
    return parse_image(docs[0])


def enumerate_images(refs):
    global CURRENT_IMAGE
    images = []
    for ref in refs:
        stage("image_inventory_identifier")
        CURRENT_IMAGE = None
        image_id = listing_id(ref)
        CURRENT_IMAGE = image_id
        stage("image_inventory_inspect")
        images.append(inspect_image(image_id))
    CURRENT_IMAGE = None
    return images


def pair_from_refs(refs, images):
    """Resolve immutable refs, not digest suffixes or creation timestamps."""
    pair = {}
    for role in ("web", "worker"):
        matches = sorted(set(ref for ref in refs if re.fullmatch(
            re.escape(PREFIX + role) + r"@sha256:[a-f0-9]{64}", ref)))
        if len(matches) != 1:
            return None
        ref = matches[0]
        local = [img for img in images if ref in img["refs"]]
        if len(local) > 1:
            raise ValueError("ambiguous image alias")
        pair[role] = {"ref": ref, "id": local[0]["id"] if local else None,
                      "revision": local[0]["revision"] if local else None}
    revisions = {v["revision"] for v in pair.values()}
    matched = len(revisions) == 1 and None not in revisions
    return {"images": pair, "revision": pair["web"]["revision"] if matched else None,
            "local_pair_verified": matched}


def history_preview(report, receipt, rollback_records):
    current = pair_from_refs([v["ref"] for v in report["configured"].values()],
                             report["images"])
    if current is None or not current["local_pair_verified"]:
        raise ValueError("current pair revision mismatch")
    for role, image in current["images"].items():
        if image["id"] != report["configured"][role]["id"]:
            raise ValueError("current alias mismatch")
    receipt_matches = (receipt.get("complete") is True
                       and receipt.get("revision") == current["revision"]
                       and all(receipt.get(role + "_image") == current["images"][role]["ref"]
                               for role in ("web", "worker")))
    current["evidence"] = "healthy_web_and_current_compose"
    current["release_receipt_matches"] = receipt_matches
    current["deployment_authorized"] = receipt.get("deployment_authorized") is True
    current["successful_deploy_certified"] = False
    records = []
    protected = {img["id"] for img in current["images"].values()}
    for name, refs in rollback_records:
        pair = pair_from_refs(refs, report["images"])
        # Protect every locally present reference even if a record is partial.
        protected.update(img["id"] for img in report["images"]
                         if set(img["refs"]) & set(refs))
        records.append({"source": name, "pair": pair,
                        "successful_deploy_certified": False})
    return {"status": "DC10_DEPLOYMENT_HISTORY_PREVIEW_V1",
            "mode": "read_only", "apply_enabled": False,
            "captured_unix": report["captured_unix"],
            "current": current, "rollback_records": records,
            "protected_image_ids": sorted(protected),
            "blockers": report["blockers"]}


def read_history(report):
    stage("history_release_receipt")
    path = CONF.parent / "production-release.json"
    trusted(path)
    receipt = json.loads(path.read_text())
    if not isinstance(receipt, dict):
        raise ValueError("invalid release receipt")
    stage("history_rollback_records")
    pattern = re.compile(re.escape(PREFIX) + r"(?:web|worker)@sha256:[a-f0-9]{64}(?![a-f0-9])")
    records = []
    for path in sorted(CONF.parent.glob(".env.rollback-*")):
        if not re.fullmatch(r"\.env\.rollback-[A-Za-z0-9_-]{1,80}", path.name):
            raise ValueError("unexpected rollback name")
        trusted(path)
        if not path.is_file() or path.stat().st_size > 1048576:
            raise ValueError("unexpected rollback file")
        records.append((path.name, pattern.findall(path.read_text())))
    stage("history_pair_validation")
    return history_preview(report, receipt, records)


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
        configured[role]["ref"] = ref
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
    images = enumerate_images(refs)
    # Resolve aliases to canonical IDs and deduplicate.
    unique = {}
    for image in images:
        image_id = image["id"]
        if image_id in unique:
            prior = unique[image_id]
            if (prior["created"], prior["revision"]) != (image["created"], image["revision"]):
                raise ValueError("inconsistent image metadata")
            prior["refs"] = sorted(set(prior["refs"]) | set(image["refs"]))
        else:
            unique[image_id] = image
    configured_ids = {image["id"] for image in configured.values()}
    stage("inventory_consistency")
    if not (container_ids | configured_ids) <= set(unique):
        raise ValueError("inventory changed or incomplete")
    return {"status": "DC10_IMAGE_GC_PREFLIGHT_V1", "mode": "read_only",
            "captured_unix": int(time.time()), "apply_enabled": False,
            "blockers": ["verified_successful_pair_history_missing",
                         "pending_task_and_replay_references_not_validated",
                         "lock_coverage_not_validated"],
            "configured": {role: {"id": img["id"], "revision": img["revision"], "ref": img["ref"]}
                           for role, img in configured.items()},
            "images": classify(unique.values(), container_ids, configured_ids)}


def main():
    if sys.argv[1:] not in (["--dry-run"], ["--history-preview"]) or os.geteuid() != 0:
        raise SystemExit("root-only read-only usage: docker-image-gc.py --dry-run or --history-preview")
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
        report = inventory()
        if sys.argv[1:] == ["--history-preview"]:
            report = read_history(report)
        print(json.dumps(report, indent=2))
    finally:
        os.close(fd)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # No tracebacks or raw subprocess output: potential credential exposure.
        print(json.dumps(blocked_report(exc)), file=sys.stderr)
        sys.exit(1)
