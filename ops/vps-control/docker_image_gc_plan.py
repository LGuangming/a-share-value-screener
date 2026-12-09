#!/usr/bin/python3
"""DC10-C: advisory pair-based retention report. No deletion path.

Unknown task/replay references and incomplete lock coverage are hard blockers.
Only a strictly older, certified, intact pair can become a review candidate.
Historical rollback references remain visible and protected until reviewed.
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import time

CONTROL = Path("/opt/ashare-control/dc10")
OUT = Path("/var/lib/ashare-control-snapshots/docker-image-gc-plan.json")
SCHEMA = "DC10_IMAGE_GC_PLAN_V1"
MIN_AGE = 72 * 3600


def age_seconds(value, now):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return None
        return now - parsed.timestamp()
    except (ValueError, TypeError, AttributeError, OverflowError):
        return None


def plan(inventory, preview, journal, history, now):
    doc = history.validate(journal)
    rows = inventory["images"]
    by_id = {r["id"]: r for r in rows}
    if len(by_id) != len(rows):
        raise ValueError("duplicate image ID")
    current = history.pair({
        "revision": preview["current"]["revision"],
        "images": preview["current"]["images"]})
    recent = history.protection(doc)
    recent_ids = set(recent["protected_image_ids"])
    configured_ids = {v["id"] for v in current["images"].values()}
    rollback_ids = set(preview["protected_image_ids"]) - configured_ids
    active_ids = {r["id"] for r in rows
                  if r["reason"] == "container_or_current_compose"} | configured_ids
    if not active_ids <= set(by_id) or not rollback_ids <= set(by_id):
        raise ValueError("incomplete local inventory")
    records = doc["records"]
    last_matches = bool(records and records[-1]["pair"] == current)
    recent_local = all(
        img["id"] in by_id and img["ref"] in by_id[img["id"]]["refs"]
        and by_id[img["id"]]["revision"] == p["revision"]
        for p in recent["certified_pairs"] for img in p["images"].values())
    gates = {
        "current_pair_journal_matches": last_matches,
        "current_release_receipt_matches": preview["current"]["release_receipt_matches"] is True,
        "three_distinct_certified_pairs": recent["certified_distinct_count"] >= 3,
        "three_distinct_certified_pairs_local": recent["certified_distinct_count"] >= 3 and recent_local,
        "task_and_replay_references_verified": False,
        "all_image_consumers_lock_coverage_verified": False,
        "deletion_authorized": False,
    }
    # No revision-only matching, no tag aliases, no unknown images, no
    # single-leg candidates. An archived config is never a deletion permit.
    review = {}
    if all(gates[k] for k in ("current_pair_journal_matches",
                            "current_release_receipt_matches",
                            "three_distinct_certified_pairs",
                            "three_distinct_certified_pairs_local")):
        last_use = {}
        for rec in records:
            for img in rec["pair"]["images"].values():
                last_use[img["id"]] = max(last_use.get(img["id"], 0),
                                         rec["verified_unix"])
        seen = set()
        for rec in reversed(records):
            p = rec["pair"]
            key = history.identity(p)
            if key in seen:
                continue
            seen.add(key)
            ids = {v["id"] for v in p["images"].values()}
            if ids & (recent_ids | active_ids) or not ids <= set(by_id):
                continue
            eligible = True
            for role, img in p["images"].items():
                row = by_id[img["id"]]
                age = age_seconds(row["created"], now)
                if (row["kind"] != role or row["revision"] != p["revision"]
                        or set(row["refs"]) != {img["ref"]}
                        or age is None or age < MIN_AGE
                        or now - last_use[img["id"]] < MIN_AGE):
                    eligible = False
            if eligible:
                for image_id in ids:
                    review[image_id] = {"revision": p["revision"],
                                        "pair_ids": sorted(ids)}
    decisions = []
    for r in rows:
        image_id = r["id"]
        if image_id in active_ids:
            reason = "container_or_current_compose"
        elif image_id in recent_ids:
            reason = "recent_certified_pair"
        elif image_id in review:
            reason = "older_certified_pair_requires_dependency_review"
        elif image_id in rollback_ids:
            reason = "rollback_config_reference"
        elif r["kind"] not in ("web", "worker"):
            reason = "test_unmanaged_or_ambiguous"
        else:
            reason = "insufficient_certified_pair_evidence"
        decisions.append({
            "id": image_id, "kind": r["kind"], "revision": r["revision"],
            "refs": r["refs"], "created": r["created"],
            "rollback_config_reference": image_id in rollback_ids,
            "decision": "review_only" if image_id in review else "retain",
            "reason": reason, "pair_ids": review.get(image_id, {}).get("pair_ids", []),
            "deletion_permitted": False,
        })
    return {"status": SCHEMA, "captured_unix": now, "apply_enabled": False,
            "gates": gates, "current_revision": current["revision"],
            "certified_record_count": len(records),
            "certified_distinct_protected_count": recent["certified_distinct_count"],
            "local_image_count": len(decisions), "review_only_count": len(review),
            "deletable_count": 0, "images": decisions}


def trusted(path):
    if path.resolve() != path:
        raise ValueError("symlink")
    for p in (path, *path.parents):
        s = p.stat()
        if s.st_uid != 0 or s.st_mode & 0o022:
            raise ValueError("untrusted path")


def collect():
    for name in ("docker-image-gc.py", "deployment_history.py",
                 "deployment_history_store.py", "deployment_history_integration.py"):
        trusted(CONTROL / name)
    sys.path.insert(0, str(CONTROL))
    import deployment_history as history
    import deployment_history_store as store
    import deployment_history_integration as integration
    gc = runpy.run_path(str(CONTROL / "docker-image-gc.py"))
    for p in (gc["APP"], gc["CONF"], gc["APP"] / "compose.yaml",
              gc["APP"] / "compose.loopback.yaml"):
        gc["trusted"](p)
    with integration.locked():
        inventory = gc["inventory"]()
        preview = gc["read_history"](inventory)
        with store.local_directory() as fd:
            journal = store.read_at(fd)
        return plan(inventory, preview, journal, history, int(time.time()))


def save(report):
    trusted(OUT.parent)
    if OUT.is_symlink():
        raise ValueError("symlinked plan")
    fd, tmp = tempfile.mkstemp(prefix=".dc10-plan-", dir=OUT.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            os.fchmod(stream.fileno(), 0o600)
            json.dump(report, stream, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, OUT)
        dirfd = os.open(OUT.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(dirfd)
        finally:
            os.close(dirfd)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def main():
    if os.geteuid() != 0 or sys.argv[1:] not in (["--preview"], ["--write-plan"]):
        raise SystemExit("root-only: --preview or --write-plan")
    rc = 0
    try:
        report = collect()
    except Exception as exc:
        rc = 1
        report = {"status": "DC10_IMAGE_GC_PLAN_BLOCKED",
                  "captured_unix": int(time.time()), "apply_enabled": False,
                  "deletable_count": 0, "images": [],
                  "reason": "pipeline_busy" if isinstance(exc, BlockingIOError)
                            else "inspection_or_journal_invalid"}
    if sys.argv[1:] == ["--write-plan"]:
        save(report)
    print(json.dumps(report, indent=2))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
