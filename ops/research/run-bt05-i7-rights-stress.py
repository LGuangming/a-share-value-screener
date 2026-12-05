#!/usr/bin/env python3
"""Re-run two blocked I7 experiments under explicit rights non-subscription stress."""
import argparse
import fcntl
import json
import os
import re
import sys
import traceback
from datetime import date
from pathlib import Path

SRC=Path(os.environ["ASHARE_SOURCE_ROOT"])
WORK=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"bt05-h1-v3"
OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
BASE=WORK/"settlement-v5"
I4=WORK/"i4-v1-delisting-stress"
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt05_research as bt05
from value_screener.technical_research import sha256,write_new

def read(p):return json.loads(p.read_text())
def require(ok,msg):
    if not ok:raise ValueError(msg)

def failure(e):
    message=str(e)
    prefixes={
        "Unsupported corporate action while holding":"UNSUPPORTED_HELD_ACTION",
        "Corporate action or factor gap while holding":"FACTOR_GAP",
        "Unreconciled documented rights stress":"RIGHTS_EVIDENCE_MISMATCH",
        "Unreconciled corporate action or fractional shares":"UNRECONCILED_OR_FRACTIONAL",
        "Overlapping corporate action before share availability":"OVERLAPPING_SHARE_LOCK",
        "Delisting evidence conflicts":"DELISTING_CONFLICT",
    }
    reason=next((v for k,v in prefixes.items() if message.startswith(k)),"OTHER")
    day=re.search(r"\b20\d{2}-\d{2}-\d{2}\b",message)
    return {"reason":reason,"date":int(day[0].replace("-","")) if day else None,
            "securities":{c:True for c in sorted(set(re.findall(r"\b\d{6}\.(?:SH|SZ)\b",message)))}}

def main():
    require(len(sys.argv)==1,"fixed study")
    cfg=read(Path("/etc/ashare-control/h1-v5.json"))
    ref=read(I4/"run.json");base=read(I4/"summary.json")
    require(ref["run_id"]==base["run_id"]=="d8af2c38be6ba48038cebcd816ba563afb286cc0780338c7f7a3a9bd3fb3d36d","baseline identity")
    require(bt05.identity({k:v for k,v in ref.items() if k!="run_id"})==ref["run_id"],"baseline digest")
    require(base["sessions"]==1338 and base["rows_seen_including_warmup"]==4529503,"coverage")
    require(ref["fee_input_sha256"] is None,"fee evidence changed")
    for name,h in ref["code_sha256"].items():
        if name not in ("bt05_research.py","bt05_portfolio.py"):
            require(sha256(SRC/"backend/value_screener"/name)==h,"engine dependency changed: "+name)
    actions=BASE/"dividend-candidates.json"
    rights=SRC/"backend/tests/fixtures/bt05-i7-rights-no-subscription.json"
    events=SRC/"backend/tests/fixtures/bt05-i4-delisting-pilot.json"
    calendar=Path("/etc/ashare-control/bt05-h1-reference/calendar.json")
    require(sha256(actions)==ref["action_input_sha256"],"action evidence")
    require(sha256(events)==ref["delisting_input_sha256"],"delisting evidence")
    require(sha256(calendar)==cfg["calendar_sha256"],"calendar identity")
    signals=BASE/"signals"
    for sh in ref["signals"]:
        n=sh["shard"]
        require(sha256(signals/f"shard-{n:03d}.json")==sh["receipt"] and sha256(signals/f"shard-{n:03d}.jsonl")==sh["data"],"signal evidence")
    rights_hash=sha256(rights)
    start,end=map(date.fromisoformat,(ref["start"],ref["end"]))
    scratch=OUT/"scratch";scratch.mkdir(mode=0o700)
    report={"status":"I7_C_RIGHTS_STRESS_NOT_CERTIFIED","formal_backtest_ready":False,
            "reference_run_id":ref["run_id"],"rights_stress_sha256":rights_hash,
            "sessions":1338,"completed_new_runs":0,"failed_new_runs":0,"results":{}}
    with (WORK/"pipeline.lock").open("rb") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        for hold,positions,stop in ((20,5,.05),(10,10,None)):
            label=f"hold{hold}_pos{positions}_{'stop05' if stop else 'none'}"
            folder=OUT/label;folder.mkdir(mode=0o700)
            config=dict(ref["config"],holding_sessions=hold,max_positions=positions,stop_loss_rate=stop)
            cp=folder/"execution-config.json";write_new(cp,config)
            try:
                bt05.run(argparse.Namespace(market=Path(cfg["market"]),security=Path(cfg["security"]),
                    signals=signals,scratch=scratch,output=folder,calendar=calendar,
                    start=start,end=end,config=cp,fees=None,actions=actions,
                    provider_candidate_sha256=ref["action_input_sha256"],delistings=events,
                    rights_stress=rights,strategies=ref["strategies"]))
                summary=read(folder/"summary.json");run=read(folder/"run.json")
                require(run["run_id"]==summary["run_id"]==bt05.identity({k:v for k,v in run.items() if k!="run_id"}),"new run identity")
                for k in ref:
                    if k not in ("run_id","config","code_sha256","limitations"):
                        require(run[k]==ref[k],"unchanged input: "+k)
                require(run["config"]==config and run["rights_stress_sha256"]==rights_hash,"changed execution contract")
                require(summary["sessions"]==1338 and summary["rows_seen_including_warmup"]==4529503 and summary["formal_backtest_ready"] is False,"coverage")
                metrics=("total_return","annualized_return","max_drawdown","economic_profit_factor","economic_win_rate",
                         "closed_trades","fees_paid","delisting_net_pnl","blocked_sell_attempts","stale_mark_count","sharpe_zero_rf")
                result={k:{f:v["metrics"].get(f) for f in metrics} for k,v in summary["results"].items()}
                report["results"][label]={"status":"COMPLETED","run_id":run["run_id"],"results":result}
                report["completed_new_runs"]+=1
            except Exception as e:
                traceback.print_exc()
                report["results"][label]={"status":"FAILED","checkpoint_count":len(list(folder.glob("month-*.json"))),**failure(e)}
                report["failed_new_runs"]+=1
            # Even partial scenarios retain independently hashed checkpoints.
            ledger={}
            for path in sorted(folder.glob("month-*.json")):
                doc=read(path)
                require(bt05.identity(doc["body"])==doc["sha256"],"checkpoint integrity")
                for strategy,days in doc["body"]["records"].items():
                    for record in days:
                        for a in record["corporate_actions"]:
                            if a["type"]=="RIGHTS_NO_SUBSCRIPTION_STRESS":
                                key=a["code"]+"_"+a["day"].replace("-","")
                                require(a["old_shares"]==a["new_shares"] and a["subscription_cash"]==0 and a["net_cash_receivable"]==0,"rights accounting")
                                ledger.setdefault(strategy,{})[key]={"shares":a["old_shares"],"factor_before":a["factor_before"],"factor_after":a["factor_after"]}
            report["results"][label]["rights_ledger"]=ledger
    if report["failed_new_runs"]:report["status"]="I7_C_RIGHTS_STRESS_PARTIAL_BLOCKED"
    write_new(OUT/"report.json",report)
if __name__=="__main__":main()
