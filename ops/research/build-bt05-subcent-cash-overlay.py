#!/usr/bin/env python3
"""Build isolated, hash-bound candidate overlay; validate every changed row."""
from datetime import date
from collections import Counter
from pathlib import Path
import json,os,sys
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
WORK=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"bt05-h1-v3"
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt04_research as bt04
from value_screener import bt05_dividend_capture as cap
from value_screener.bt05_actions import Actions,provider_document
from value_screener.bt05_rounding_overlay import repair
from value_screener.technical_research import sha256,write_new
def read(p):return json.loads(p.read_text())
def need(ok,msg):
    if not ok:raise ValueError(msg)
def main():
    inv=Path("/var/lib/ashare-generic-research-work/issue-6810957512/output/action-inventory.json")
    detail=Path("/var/lib/ashare-generic-research-work/issue-6811345358/output/implementation-reconciliation.json")
    need(sha256(inv)=="c8a15769ac2cb8ff22c9e6fbf15536692efa04736a3f208bd3b423affabb231c","inventory identity")
    need(sha256(detail)=="ff810ca9602e3e6b026140c844ab69eebef6a231c7ac8acb8db232cefdd785fa","reconciliation identity")
    inventory=read(inv); reconciliation=read(detail)
    zero_path=Path("/var/lib/ashare-generic-research-work/issue-6838523106/output/zero-factor-evidence.json")
    zh=sha256(zero_path);need(zh=="8abb4fe1f41a960334dd6f1eca2266bfecaa01538429bb0668c7b58c54ac023a","zero factor evidence identity")
    zero=read(zero_path);need(len(zero)==81,"zero evidence coverage")
    original=WORK/"settlement-v5/dividend-candidates.json"
    ref=read(WORK/"i4-v1-delisting-stress/run.json")
    oh=sha256(original);need(oh==ref["action_input_sha256"],"original identity")
    doc=provider_document(original,oh)
    cal=Path("/etc/ashare-control/bt05-h1-reference/calendar.json")
    need(sha256(cal)==doc["calendar_sha256"],"calendar identity")
    start,end=map(date.fromisoformat,(doc["from"],doc["through"]))
    sessions=bt04.read_calendar(cal,date.fromisoformat(doc["warmup"]),end)
    refs={x["day"]:x for x in doc["dividend_inputs"]}; raw=Path("/var/lib/ashare-collection-work/dividend")
    eligible={k for k,v in reconciliation.items() if v["classification"]=="CENT_ROUNDING_MATCH_EXPLICIT_TERMS"}
    need(len(eligible)==81 and eligible==set(zero),"explicit terms scope")
    cache={};changed={};outrows=[];counts=Counter();rejected={};reasons=Counter()
    for row in doc["events"]:
        k=row["code"]+"_"+row["ex"].replace("-","")
        if k not in eligible:
            outrows.append(row);continue
        d=date.fromisoformat(row["ex"])
        if d not in cache:
            m,rows=cap.receipt(raw,d);h=refs[row["ex"]]
            need(m["sha256"]==h["data"] and sha256(cap.folder(raw,d)/"manifest.json")==h["receipt"],"raw dividend identity")
            cache[d]=rows
        rr=[x for x in cache[d] if x["ts_code"]==row["code"]]
        why=[]
        candidate=repair(row,inventory[k],rr,sessions,doc["withholding_assumption"],why,(zero[k],zh))
        if candidate is None:
            need(len(why)==1,"rejection coverage")
            reasons[why[0]]+=1;rejected[k]={"reason":why[0],"candidate_id":row["id"]}
            counts["REMAINS_BLOCKED"]+=1;outrows.append(row);continue
        need(candidate["raw_row_sha256"]==reconciliation[k]["raw_row_sha256"],"selected implementation identity")
        need(candidate["repair_policy"]=="explicit_subcent_cash_unchanged_factor_not_certified","restricted repair policy")
        counts["REPAIRED"]+=1;outrows.append(candidate);changed[k]={"old_id":row["id"],"new_id":candidate["id"]}
    need(sum(counts.values())==81,"repair coverage")
    # The original candidate file stays unchanged. Preserve its non-event identity fields.
    fixed=dict(doc,events=outrows,counts=dict(doc["counts"],candidate=doc["counts"]["candidate"]+len(changed),blocked=doc["counts"]["blocked"]-len(changed)))
    target=OUT/"rounding-candidates.json";write_new(target,fixed)
    h=sha256(target)
    Actions.load(target,sessions,start,end,h)
    need(sha256(original)==oh,"original changed")
    detailout=OUT/"repair-mapping.json";write_new(detailout,changed)
    rejected_out=OUT/"rejected-events.json";write_new(rejected_out,rejected)
    write_new(OUT/"report.json",{"status":"SUBCENT_CASH_OVERLAY_VALIDATED_NOT_CERTIFIED","formal_backtest_ready":False,
        "eligible_events":81,"repaired_events":len(changed),"eligible_remaining_blocked":81-len(changed),
        "remaining_blocked_events":fixed["counts"]["blocked"],"original_candidate_sha256":oh,"overlay_sha256":h,
        "mapping_sha256":sha256(detailout),"rejection_counts":dict(reasons),"rejections_sha256":sha256(rejected_out),"zero_factor_evidence_sha256":zh,"loader_validated":True,"original_modified":False})
if __name__=="__main__":main()
