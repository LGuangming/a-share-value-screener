"""BT05-F: immutable candidate review worklist. Never grants approval."""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import date
import json
from pathlib import Path

from . import bt05_dividend_capture as capture
from . import bt05_dividend_reconcile as reconcile
from .bt04_research import json_file, read_calendar
from .technical_research import sha256, write_new

STATUS = "DIVIDEND_WORKLIST_NOT_REVIEWED"
ECONOMIC = ("record_date", "ex_date", "pay_date", "div_listdate",
            "cash_div_tax", "stk_div", "stk_bo_rate", "stk_co_rate",
            "base_share", "base_date")


def diagnose(rows):
    impl = {capture.identity(r):r for r in rows if r["div_proc"] == "实施"}
    distinct = list(impl.values())
    varying = [f for f in ECONOMIC
               if len({capture.identity(r.get(f)) for r in distinct}) > 1]
    if not rows:
        reason = "no_provider_row"
    elif not distinct:
        reason = "no_implemented_row"
    elif len(distinct) == 1:
        reason = "one_distinct_implementation"
    elif varying:
        reason = "multiple_implementations_economic_fields_differ"
    else:
        reason = "multiple_implementations_same_economic_fields_review"
    representative,hashes=reconcile.equivalent_implementation(rows)
    equivalent=representative is not None and len(hashes)>1
    base_diff=len({r.get("base_date") for r in distinct})>1
    equivalence=("ann_date_and_base_date" if base_diff else "ann_date_only") if equivalent else None
    return {"diagnostic":reason, "matching_rows":len(rows),
            "ann_date_only_equivalent":equivalence=="ann_date_only",
            "implementation_equivalence":equivalence,
            "distinct_implemented_rows":len(distinct),
            "varying_economic_fields":varying,
            "raw_rows":[{"sha256":capture.identity(r),"row":r} for r in rows]}


def build(candidate, raw, calendar):
    h = sha256(candidate)
    ch = sha256(calendar)
    doc = json_file(candidate)
    if doc.get("status") != reconcile.STATUS or doc.get("calendar_sha256") != ch:
        raise ValueError("Candidate/calendar mismatch")
    start,end = map(date.fromisoformat,(doc["from"],doc["through"]))
    sessions = read_calendar(calendar,start,end)
    evidence = capture.audit(raw,sessions)
    if evidence["missing_sessions"] or evidence["inputs"] != doc["dividend_inputs"]:
        raise ValueError("Original dividend receipt set changed or incomplete")
    by_day = {d.isoformat():capture.receipt(raw,d)[1] for d in sessions}
    seen = set()
    keys = set()
    rows = []
    for event in doc["events"]:
        eid = event["id"]
        body = {k:v for k,v in event.items() if k!="id"}
        key = (event["code"],event["ex"])
        if (capture.identity(body)!=eid or eid in seen or key in keys
            or key[1] not in by_day
            or event["kind"] not in ("cash_only","cash_bonus_same_day","cash_bonus_delayed","blocked")):
            raise ValueError("Invalid candidate identity, date, kind or grain")
        seen.add(eid)
        keys.add(key)
        detail = diagnose([r for r in by_day[key[1]] if r["ts_code"]==key[0]])
        if event["kind"]!="blocked":
            representative,hashes=reconcile.equivalent_implementation(
                [r["row"] for r in detail["raw_rows"]])
            if representative is None or event.get("raw_row_sha256")!=capture.identity(representative):
                raise ValueError("Candidate raw implementation mismatch")
            if len(hashes)>1:
                if (event.get("implementation_equivalence")!=detail["implementation_equivalence"] or
                    event.get("raw_row_sha256s")!=hashes):
                    raise ValueError("Candidate equivalent implementation lineage mismatch")
            elif "raw_row_sha256s" in event or "implementation_equivalence" in event:
                raise ValueError("Unexpected equivalent implementation lineage")
        rows.append({"candidate":event,"provider_evidence":detail,
                     "review_state":"blocked" if event["kind"]=="blocked" else "pending_review",
                     "issuer_announcement_required":True})
    kinds = Counter(r["candidate"]["kind"] for r in rows)
    if (doc["counts"]["blocked"]!=kinds["blocked"] or
        doc["counts"]["candidate"]!=len(rows)-kinds["blocked"]):
        raise ValueError("Candidate counts mismatch")
    if (sha256(candidate)!=h or sha256(calendar)!=ch or
        capture.audit(raw,sessions)!=evidence):
        raise ValueError("Review input changed")
    return {"status":STATUS,"candidate_sha256":h,"calendar_sha256":ch,
            "from":doc["from"],"through":doc["through"],
            "withholding_assumption":doc["withholding_assumption"],
            "event_count":len(rows),"event_kinds":dict(kinds),
            "diagnostics":dict(Counter(r["provider_evidence"]["diagnostic"] for r in rows)),
            "empty_response_days":[d for d,rs in by_day.items() if not rs],
            "formal_backtest_ready":False,"accepted_count":0,
            "rows":rows}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("candidate","raw","calendar","output"):
        p.add_argument("--"+name,required=True,type=Path)
    a=p.parse_args()
    raw=a.raw.resolve(strict=True)
    output=a.output.resolve()
    if output.is_relative_to(raw) or output.exists():
        p.error("New output outside source archive required")
    result=build(a.candidate,raw,a.calendar)
    write_new(output,result)
    print(json.dumps({k:v for k,v in result.items() if k!="rows"},ensure_ascii=False))

if __name__=="__main__":
    main()
