"""DC10-B4: pure deployment journal contract. No host I/O or GC authority.

A trusted integration must supply an explicit completed apply outcome from the
reviewed deployment path, not infer success from a healthy container alone.
This module is deliberately not wired into any production service.
"""
import re

SCHEMA = "DC10_SUCCESSFUL_DEPLOYMENTS_V1"
PREFIX = "ghcr.io/lguangming/a-share-value-screener-"
REV = re.compile(r"[0-9a-f]{40}")
ID = re.compile(r"sha256:[0-9a-f]{64}")
ROLES = ("web", "worker")
NO_CHANGE = {"already_current", "busy", "failed", "rolled_back", "unknown"}


def pair(value):
    if not isinstance(value, dict) or set(value) != {"revision", "images"}:
        raise ValueError("invalid deployment pair")
    revision = value["revision"]
    if not isinstance(revision, str) or not REV.fullmatch(revision):
        raise ValueError("invalid revision")
    images = value["images"]
    if not isinstance(images, dict) or set(images) != set(ROLES):
        raise ValueError("invalid roles")
    result = {}
    for role in ROLES:
        img = images[role]
        if not isinstance(img, dict) or set(img) != {"ref", "id", "revision"}:
            raise ValueError("invalid image evidence")
        ref, image_id = img["ref"], img["id"]
        if (not isinstance(ref, str) or not re.fullmatch(
                re.escape(PREFIX + role + "@") + ID.pattern, ref)
                or not isinstance(image_id, str) or not ID.fullmatch(image_id)
                or img["revision"] != revision):
            raise ValueError("invalid role digest, id or revision")
        result[role] = {"ref": ref, "id": image_id, "revision": revision}
    if result["web"]["id"] == result["worker"]["id"]:
        raise ValueError("shared production image id")
    return {"revision": revision, "images": result}


def identity(value):
    return tuple(value["images"][role][key]
                 for role in ROLES for key in ("ref", "id"))


def empty():
    return {"schema": SCHEMA, "records": []}


def positive(value):
    return type(value) is int and value > 0


def validate(journal):
    if not isinstance(journal, dict) or set(journal) != {"schema", "records"}:
        raise ValueError("invalid journal")
    if journal["schema"] != SCHEMA or not isinstance(journal["records"], list):
        raise ValueError("invalid journal schema")
    records = []
    seen_events = set()
    last_time = 0
    for row in journal["records"]:
        if not isinstance(row, dict) or set(row) != {
                "pair", "verified_unix", "run_id", "attempt", "event_id"}:
            raise ValueError("invalid record")
        event_id = row["event_id"]
        if (not isinstance(event_id, str)
                or not re.fullmatch(r"[0-9a-f]{64}", event_id)
                or event_id in seen_events
                or not positive(row["run_id"]) or not positive(row["attempt"])
                or not positive(row["verified_unix"])
                or row["verified_unix"] < last_time):
            raise ValueError("invalid event identity or time")
        seen_events.add(event_id)
        last_time = row["verified_unix"]
        records.append({**row, "pair": pair(row["pair"])})
    return {"schema": SCHEMA, "records": records}


def record_success(journal, event):
    """Return validated journal and status; never mutate either argument.

    event_id identifies a single successful local apply occurrence (not a
    GitHub run). The integration must derive it from durable apply evidence.
    A repeat deployment of a previously used pair after a different pair is
    a valid occurrence, but repeated checks of an unchanged pair are not.
    """
    doc = validate(journal)
    outcome = event.get("outcome")
    if outcome in NO_CHANGE:
        return doc, "not_registered"
    if outcome != "applied":
        raise ValueError("unknown apply outcome")
    for key in ("apply_success_verified", "health_verified", "receipt_verified"):
        if event.get(key) is not True:
            raise ValueError("incomplete deployment evidence")
    before = pair(event["before"])
    expected = pair(event["expected"])
    after = pair(event["after"])
    if expected != after:
        raise ValueError("applied pair does not match verified release")
    if before == after:
        return doc, "unchanged"
    row = {"pair": after, "verified_unix": event["verified_unix"],
           "run_id": event["run_id"], "attempt": event["attempt"],
           "event_id": event["event_id"]}
    for prior in doc["records"]:
        if prior["event_id"] == row["event_id"]:
            if prior != row:
                raise ValueError("conflicting event replay")
            return doc, "duplicate"
    if doc["records"] and doc["records"][-1]["pair"] == after:
        return doc, "unchanged"
    doc["records"].append(row)
    return validate(doc), "registered"


def protection(journal, observed_pairs=()):
    """Protect three distinct certified pairs PLUS every uncertified seed pair.

    Seed protection is not retired here. No deletion decisions are returned.
    """
    rows = validate(journal)["records"]
    selected = []
    identities = set()
    for row in reversed(rows):
        value = row["pair"]
        key = identity(value)
        if key not in identities:
            selected.append(value)
            identities.add(key)
        if len(selected) == 3:
            break
    seed = [pair(value) for value in observed_pairs]
    return {"certified_pairs": selected,
            "certified_distinct_count": len(selected),
            "protected_image_ids": sorted({img["id"] for value in selected + seed
                                           for img in value["images"].values()}),
            "apply_enabled": False}
