#!/usr/bin/env python3
"""Independent exposure and density sweeps; all original evidence gates retained."""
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
STRATEGY="oversold_reversion_v0"
FIELDS=("total_return","annualized_return","max_drawdown","economic_profit_factor","economic_win_rate","closed_trades","fees_paid","delisting_net_pnl","blocked_sell_attempts","stale_mark_count","sharpe_zero_rf")
def period_metrics(curve,initial):
    # Use prior closing NAV as starting capital, not the first session close.
    groups={};prior=initial
    for day,equity,cash in curve:
        key="DEVELOPMENT" if day[:4]<="2022" else "LATER_PERIOD"
        p=groups.setdefault(key,{"start":prior,"peak":prior,"end":prior,"drawdown":0.,"sessions":0,"cash_fraction_sum":0.})
        p["end"]=equity;p["peak"]=max(p["peak"],equity)
        p["drawdown"]=min(p["drawdown"],equity/p["peak"]-1)
        p["sessions"]+=1;p["cash_fraction_sum"]+=cash/equity if equity>0 else 0.
        prior=equity
    return {k:{"return":v["end"]/v["start"]-1,"max_drawdown":v["drawdown"],"sessions":v["sessions"],
               "mean_cash_fraction":v["cash_fraction_sum"]/v["sessions"]} for k,v in groups.items()}

def report_run(folder,run,summary):
    need(run["run_id"]==summary["run_id"]==bt05.identity({k:v for k,v in run.items() if k!="run_id"}),"run identity")
    need(summary["sessions"]==1338 and summary["rows_seen_including_warmup"]==4529503 and summary["formal_backtest_ready"] is False,"coverage")
    previous=None;curve=[]
    for item in summary["checkpoints"]:
        body,h=bt05.verify_checkpoint(folder/item["file"],run["run_id"],previous)
        need(h==item["sha256"],"checkpoint digest");previous=h
        for record in body["records"][STRATEGY]:
            e=record["equity"];curve.append((e["day"],e["equity"],e["cash"]))
    need(len(curve)==1338 and len({d for d,_,_ in curve})==1338,"curve coverage")
    metrics=summary["results"][STRATEGY]["metrics"]
    return {"status":"COMPLETED","run_id":run["run_id"],"metrics":{f:metrics.get(f) for f in FIELDS},
            "historical_subperiods":period_metrics(curve,run["config"]["initial_cash"])}

def main():
    need(len(sys.argv)==1,"fixed sweep")
    ref=read(WORK/"i4-v1-delisting-stress/run.json");base=WORK/"settlement-v5"
    need(ref["run_id"]=="d8af2c38be6ba48038cebcd816ba563afb286cc0780338c7f7a3a9bd3fb3d36d","reference identity")
    for name,h in ref["code_sha256"].items():
        if name not in ("bt05_research.py","bt05_portfolio.py","bt05_actions.py"):
            need(sha256(SRC/"backend/value_screener"/name)==h,"dependency identity")
    cfg=read(Path("/etc/ashare-control/h1-v5.json"));cal=Path("/etc/ashare-control/bt05-h1-reference/calendar.json")
    need(sha256(cal)==cfg["calendar_sha256"],"calendar identity")
    actions=base/"dividend-candidates.json";events=SRC/"backend/tests/fixtures/bt05-i4-delisting-pilot.json"
    need(sha256(actions)==ref["action_input_sha256"] and sha256(events)==ref["delisting_input_sha256"],"action identity")
    signals=base/"signals"
    for sh in ref["signals"]:
        n=sh["shard"]
        need(sha256(signals/f"shard-{n:03d}.json")==sh["receipt"] and sha256(signals/f"shard-{n:03d}.jsonl")==sh["data"],"signal identity")
    prior_folder=Path("/var/lib/ashare-generic-research-work/issue-6812246758/output/density10_cap40")
    br=read(prior_folder/"run.json");bs=read(prior_folder/"summary.json")
    need(br["run_id"]=="a2445b83ea651d15f655e9ca9d7f655bc9281d7bf35849107e2a5941768b474a","density baseline identity")
    need(br["min_reversal_signals"]==10 and br["exposure_cap"]==.4 and br["config"]==dict(ref["config"],stop_loss_rate=None),"baseline policy")
    for k in ("inputs","signals","action_input_sha256","delisting_input_sha256","bt04_run_id","fee_periods","fee_input_sha256"):
        need(br[k]==ref[k],"baseline evidence")
    report={"status":"RANDOM_RANK_PILOT_NOT_CERTIFIED","formal_backtest_ready":False,"reference_run_id":br["run_id"],
            "completed_new_runs":0,"failed_new_runs":0,"independent_out_of_sample":False,
            "baseline":report_run(prior_folder,br,bs),"results":{}}
    scratch=OUT/"scratch";scratch.mkdir()
    variants=[(f"SEED_{seed}",1,0,seed) for seed in (11,23,37,53,71)]
    start,end=map(date.fromisoformat,(ref["start"],ref["end"]))
    with (WORK/"pipeline.lock").open("rb") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        for label,multiplier,delay,seed in variants:
            folder=OUT/label;folder.mkdir()
            config=dict(br["config"])
            for field in ("commission_rate","min_commission","sell_tax_rate","slippage_rate"):config[field]*=multiplier
            cp=folder/"execution-config.json";write_new(cp,config)
            try:
                bt05.run(argparse.Namespace(market=Path(cfg["market"]),security=Path(cfg["security"]),
                    signals=signals,scratch=scratch,output=folder,calendar=cal,start=start,end=end,
                    config=cp,fees=None,actions=actions,provider_candidate_sha256=ref["action_input_sha256"],
                    delistings=events,strategies=[STRATEGY],min_reversal_signals=10,exposure_cap=.4,entry_delay_sessions=delay,random_rank_seed=seed))
                run=read(folder/"run.json");summary=read(folder/"summary.json")
                for k in ("inputs","signals","action_input_sha256","delisting_input_sha256","bt04_run_id","fee_input_sha256"):
                    need(run[k]==br[k],"changed input")
                need(run["min_reversal_signals"]==10 and run["exposure_cap"]==.4 and run.get("entry_delay_sessions",0)==delay and run["config"]==config and run["random_rank_seed"]==seed,"policy identity")
                expected_fees=[dict(p,**{k:p[k]*multiplier for k in ("commission_rate","min_commission","sell_tax_rate","slippage_rate")}) for p in br["fee_periods"]]
                need(run["fee_periods"]==expected_fees,"fee policy")
                result=report_run(folder,run,summary);report["completed_new_runs"]+=1
            except Exception as e:
                traceback.print_exc();message=str(e)
                d=re.search(r"\b20\d{2}-\d{2}-\d{2}\b",message)
                result={"status":"BLOCKED","error_type":type(e).__name__.upper(),
                    "checkpoint_count":len(list(folder.glob("month-*.json"))),
                    "event_date":int(d[0].replace("-","")) if d else None,
                    "securities":{c:True for c in sorted(set(re.findall(r"\b\d{6}\.(?:SH|SZ)\b",message)))}}
                report["failed_new_runs"]+=1
            report["results"][label]=result
    if report["failed_new_runs"]:report["status"]="RANDOM_RANK_PILOT_PARTIAL_BLOCKED"
    completed=[r["metrics"]["total_return"] for r in report["results"].values() if r["status"]=="COMPLETED"]
    report["completed_seed_mean_return"]=sum(completed)/len(completed) if completed else None
    report["original_rank_beats_completed_seeds"]=sum(report["baseline"]["metrics"]["total_return"]>x for x in completed)
    report["same_signal_pool_only"]=True
    write_new(OUT/"report.json",report)
if __name__=="__main__":main()
