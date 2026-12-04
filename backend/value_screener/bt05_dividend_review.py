"""BT05-F3: explicit per-event review worksheet, bound to immutable evidence.

No automatic approval, issuer announcement retrieval, or economic validation
of a reviewer's assertions. The resulting review is research-only.
"""
from __future__ import annotations
import argparse
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

from . import bt05_dividend_worklist as worklist
from .bt04_research import json_file
from .technical_research import sha256, write_new

FIXED = ("candidate_sha256","worklist_sha256","id","code","kind","record",
         "ex","pay","cash_per_old_share_gross","cash_per_old_share_net",
         "share_multiplier","factor_ratio_expected","factor_ratio_observed",
         "implementation_equivalence","provider_diagnostic","raw_row_sha256s")
EDITABLE = ("decision","issuer_evidence_url","review_note")
FIELDS = FIXED + EDITABLE


def rows(doc, wh):
    out = []
    for item in doc["rows"]:
        event = item["candidate"]
        detail = item["provider_evidence"]
        fields = dict(event, candidate_sha256=doc["candidate_sha256"],
                      worklist_sha256=wh, provider_diagnostic=detail["diagnostic"],
                      raw_row_sha256s=";".join(sorted({r["sha256"] for r in detail["raw_rows"]})))
        row = {k:str(fields[k]) if fields.get(k) is not None else "" for k in FIXED}
        row.update(decision="block" if event["kind"]=="blocked" else "defer",
                   issuer_evidence_url="",review_note="")
        out.append(row)
    return out


def checked(candidate, worklist_path, raw, calendar):
    h = sha256(worklist_path)
    doc = json_file(worklist_path)
    if doc != worklist.build(candidate, raw, calendar) or sha256(worklist_path)!=h:
        raise ValueError("Worklist no longer matches verified candidate and raw receipts")
    return doc,h


def export(path, expected):
    if not path.parent.is_dir() or path.exists():
        raise ValueError("New worksheet file required")
    with NamedTemporaryFile(mode="w",encoding="utf-8-sig",newline="",
                            dir=path.parent,delete=False) as f:
        tmp=Path(f.name)
        try:
            w=csv.DictWriter(f,fieldnames=FIELDS)
            w.writeheader()
            w.writerows(expected)
            f.flush()
            os.fsync(f.fileno())
            os.link(tmp,path)
        finally:
            tmp.unlink(missing_ok=True)


def independent_url(s):
    try:
        u=urlsplit(s)
        return (u.scheme=="https" and bool(u.hostname)
                and not u.username and not u.password and bool(u.path)
                and u.path!="/" and not any(c.isspace() for c in s))
    except ValueError:
        return False


def import_review(path, expected, reviewer):
    if not isinstance(reviewer,str) or not reviewer.strip():
        raise ValueError("Explicit reviewer identity required")
    expected_by_id={r["id"]:r for r in expected}
    if len(expected_by_id)!=len(expected) or not expected:
        raise ValueError("Invalid expected worksheet")
    h=sha256(path)
    decisions={}
    with path.open(encoding="utf-8-sig",newline="") as f:
        reader=csv.DictReader(f)
        if reader.fieldnames!=list(FIELDS):
            raise ValueError("Worksheet columns changed")
        for r in reader:
            eid=r["id"]
            if None in r or any(v is None for v in r.values()) or eid in decisions or eid not in expected_by_id:
                raise ValueError("Invalid, duplicate or unknown event row")
            want=expected_by_id[eid]
            if any(r[k]!=want[k] for k in FIXED):
                raise ValueError("Immutable review field changed: "+eid)
            decision=r["decision"].strip().lower()
            url=r["issuer_evidence_url"].strip()
            note=r["review_note"].strip()
            if decision not in ("accept","block","defer"):
                raise ValueError("Explicit accept/block/defer decision required")
            if want["kind"]=="blocked" and decision!="block":
                raise ValueError("Blocked event cannot be approved or deferred")
            if decision=="accept" and (not independent_url(url) or not note):
                raise ValueError("Acceptance requires announcement URL and review note")
            decisions[eid]={"id":eid,"decision":decision,
                            "issuer_evidence_url":url,"review_note":note}
    if decisions.keys()!=expected_by_id.keys() or sha256(path)!=h:
        raise ValueError("Incomplete worksheet or changed review input")
    ordered=[decisions[r["id"]] for r in expected]
    return {"status":"OPERATOR_REVIEWED_RESEARCH_NOT_CERTIFIED",
            "candidate_sha256":expected[0]["candidate_sha256"],
            "worklist_sha256":expected[0]["worklist_sha256"],
            "review_worksheet_sha256":h,"reviewer":reviewer.strip(),
            "reviewed_at_utc":datetime.now(timezone.utc).isoformat(),
            "accepted_ids":[r["id"] for r in ordered if r["decision"]=="accept"],
            "decisions":ordered,
            "limitations":["reviewer_assertions_not_independently_verified_by_tool",
                           "deferred_and_blocked_events_remain_blocked",
                           "not_formal_backtest_certification"]}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("task",choices=("export","import"))
    for name in ("candidate","worklist","raw","calendar","output"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--worksheet",type=Path)
    p.add_argument("--reviewer")
    a=p.parse_args()
    raw=a.raw.resolve(strict=True)
    output=a.output.resolve()
    if output.is_relative_to(raw) or output.exists():
        p.error("New output outside raw archive required")
    doc,h=checked(a.candidate,a.worklist,raw,a.calendar)
    expected=rows(doc,h)
    if a.task=="export":
        if a.worksheet or a.reviewer:
            p.error("Export does not accept a review or reviewer")
        export(output,expected)
        print(json.dumps({"rows":len(expected),"accepted_count":0,
                          "status":"WORKSHEET_NOT_REVIEWED"}))
    else:
        if a.worksheet is None or not a.reviewer:
            p.error("Import requires worksheet and explicit reviewer")
        review=import_review(a.worksheet,expected,a.reviewer)
        # The candidate and evidence must still be the exact versions reviewed.
        if checked(a.candidate,a.worklist,raw,a.calendar)!=(doc,h):
            raise ValueError("Evidence changed during review import")
        write_new(output,review)
        print(json.dumps({"rows":len(expected),"accepted_count":len(review["accepted_ids"]),
                          "blocked_or_deferred_count":len(expected)-len(review["accepted_ids"]),
                          "formal_backtest_ready":False}))


if __name__=="__main__":
    main()
