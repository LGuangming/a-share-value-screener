#!/usr/bin/env python3
"""Compare independent fixed policy sensitivities with unchanged I6 reference."""
import argparse,fcntl,json,os,re,sys,traceback
from datetime import date
from pathlib import Path
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
WORK=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"bt05-h1-v3"
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt05_research as bt05
from value_screener.technical_research import sha256,write_new
def read(p):return json.loads(p.read_text())
def need(ok,msg):
    if not ok:raise ValueError(msg)
FIELDS=("total_return","annualized_return","max_drawdown","economic_profit_factor","economic_win_rate","closed_trades","fees_paid","delisting_net_pnl","blocked_sell_attempts","stale_mark_count","sharpe_zero_rf")
def main():
    need(len(sys.argv)==2 and sys.argv[1] in ("resume","density"),"fixed study selection")
    mode=sys.argv[1]
    base=WORK/"settlement-v5";ref=read(WORK/"i4-v1-delisting-stress/run.json")
    need(ref["run_id"]=="d8af2c38be6ba48038cebcd816ba563afb286cc0780338c7f7a3a9bd3fb3d36d","reference identity")
    for name,h in ref["code_sha256"].items():
        if name not in ("bt05_research.py","bt05_portfolio.py"):
            need(sha256(SRC/"backend/value_screener"/name)==h,"dependency identity")
    cfg=read(Path("/etc/ashare-control/h1-v5.json"))
    cal=Path("/etc/ashare-control/bt05-h1-reference/calendar.json")
    need(sha256(cal)==cfg["calendar_sha256"],"calendar identity")
    actions=base/"dividend-candidates.json"
    events=SRC/"backend/tests/fixtures/bt05-i4-delisting-pilot.json"
    need(sha256(actions)==ref["action_input_sha256"] and sha256(events)==ref["delisting_input_sha256"],"action evidence")
    signals=base/"signals"
    for sh in ref["signals"]:
        n=sh["shard"]
        need(sha256(signals/f"shard-{n:03d}.json")==sh["receipt"] and sha256(signals/f"shard-{n:03d}.jsonl")==sh["data"],"signal evidence")
    i6=WORK/"i6-stop-sensitivity/stop_none"
    # I6 directory name is not assumed; independently match a unique immutable run.
    if not (i6/"summary.json").exists():
        matches=[]
        for p in WORK.glob("i6*/stop_none/run.json"):
            q=read(p)
            if q["config"]==dict(ref["config"],stop_loss_rate=None) and all(q.get(k)==ref[k] for k in ("inputs","signals","action_input_sha256","delisting_input_sha256","bt04_run_id")):
                matches.append(p.parent)
        need(len(matches)==1,"unique I6 no-stop reference required")
        i6=matches[0]
    br=read(i6/"run.json");bs=read(i6/"summary.json")
    need(br["config"]==dict(ref["config"],stop_loss_rate=None),"baseline config")
    need(br["run_id"]==bs["run_id"]==bt05.identity({k:v for k,v in br.items() if k!="run_id"}),"baseline digest")
    need(bs["sessions"]==1338 and bs["rows_seen_including_warmup"]==4529503,"baseline coverage")
    for k in ("inputs","signals","action_input_sha256","delisting_input_sha256","bt04_run_id","fee_periods","fee_input_sha256"):
        need(br[k]==ref[k],"baseline input")
    strategies=ref["strategies"] if mode=="resume" else ["oversold_reversion_v0"]
    scratch=OUT/"scratch";scratch.mkdir()
    folder=OUT/"portfolio";folder.mkdir()
    cp=OUT/"execution-config.json";write_new(cp,br["config"])
    kwargs=({"resume_sensitivity":Path("/var/lib/ashare-generic-research-work/issue-6811344971/output/resume-timing-detail.json")} if mode=="resume" else {"min_reversal_signals":10})
    report={"status":"POLICY_SENSITIVITY_NOT_CERTIFIED","formal_backtest_ready":False,"baseline_run_id":br["run_id"],
        "policy":"OPTIMISTIC_RESUME_OPEN" if mode=="resume" else "REVERSAL_MIN_DAILY_SIGNALS_10","results":{}}
    start,end=map(date.fromisoformat,(ref["start"],ref["end"]))
    try:
        with (WORK/"pipeline.lock").open("rb") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            bt05.run(argparse.Namespace(market=Path(cfg["market"]),security=Path(cfg["security"]),
                signals=signals,scratch=scratch,output=folder,calendar=cal,start=start,end=end,
                config=cp,fees=None,actions=actions,provider_candidate_sha256=ref["action_input_sha256"],
                delistings=events,strategies=strategies,**kwargs))
        summary=read(folder/"summary.json");run=read(folder/"run.json")
        need(run["run_id"]==summary["run_id"]==bt05.identity({k:v for k,v in run.items() if k!="run_id"}),"run digest")
        for k in ("inputs","signals","action_input_sha256","delisting_input_sha256","bt04_run_id","fee_periods","fee_input_sha256","config"):
            need(run[k]==br[k],"new run input")
        need(summary["sessions"]==1338 and summary["rows_seen_including_warmup"]==4529503 and summary["formal_backtest_ready"] is False,"new coverage")
        report["sessions"]=summary["sessions"];report["run_id"]=run["run_id"]
        for k in strategies:
            old=bs["results"][k]["metrics"];new=summary["results"][k]["metrics"]
            report["results"][k]={"baseline":{f:old.get(f) for f in FIELDS},"sensitivity":{f:new.get(f) for f in FIELDS}}
        # Provide annual realized portfolio NAV returns with exact checkpoint chain.
        years={};previous=None
        last={k:br["config"]["initial_cash"] for k in strategies}
        for item in summary["checkpoints"]:
            body,h=bt05.verify_checkpoint(folder/item["file"],run["run_id"],previous)
            need(h==item["sha256"],"checkpoint digest")
            previous=h
            for k in strategies:
                for record in body["records"][k]:
                    e=record["equity"];year=e["day"][:4]
                    row=years.setdefault(k,{}).setdefault(year,{"start_equity":last[k],"end_equity":last[k]})
                    row["end_equity"]=e["equity"];last[k]=e["equity"]
        for k,yy in years.items():
            report["results"][k]["annual_returns"]={y:v["end_equity"]/v["start_equity"]-1 if v["start_equity"]>0 else None for y,v in yy.items()}
    except Exception as e:
        traceback.print_exc();message=str(e)
        d=re.search(r"\b20\d{2}-\d{2}-\d{2}\b",message)
        report.update(status="POLICY_SENSITIVITY_BLOCKED",checkpoint_count=len(list(folder.glob("month-*.json"))),
            error_type=type(e).__name__.upper(),event_date=int(d[0].replace("-","")) if d else None,
            securities={c:True for c in sorted(set(re.findall(r"\b\d{6}\.(?:SH|SZ)\b",message)))})
    write_new(OUT/"report.json",report)
if __name__=="__main__":main()
