#!/usr/bin/env python3
"""Independently reconcile both cap30 cases and prepare research-only projections."""
from collections import defaultdict
from math import isclose,sqrt
from pathlib import Path
import importlib.util,json,os,statistics,sys
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt05_research as bt05
from value_screener.technical_research import sha256,write_new
ROOT=Path("/var/lib/ashare-generic-research-work/issue-6864848958/output")
SIGNALS=Path("/var/lib/ashare-generic-research-work/issue-6862391135/output")
QUALITY="quality_momentum_v0"
CASES={
    "cap30":("32d1e69c79ed0d68e20514e85f2e2d57cd16975242e9d194f17747dede583a94","26cdaa46b845dabd2792b1803ab2a427be65e9fc483005ad2c0ac823f10ab9be",1,0),
    "cap30_stress":("bd57dc0379ccaef5808412d96647d9915a307a10d05e530b667307c08a11f0b4","39c04525b8a0344b86ebe4b2d833415dea3773c45185b81eeaa415175c2b74c8",2,1)}
def need(ok,msg):
    if not ok:raise ValueError(msg)
def read(p):return json.loads(p.read_text())
def close(a,b):return isclose(a,b,rel_tol=1e-7,abs_tol=1e-7)
def period_metrics(points,initial):
    groups={};prior=initial
    for x in points:
        eq=x["equity"];key="2020_2022" if x["day"][:4]<="2022" else "2023_2025"
        p=groups.setdefault(key,{"start":prior,"end":prior,"peak":prior,"max_drawdown":0.,"sessions":0})
        p["end"]=eq;p["peak"]=max(eq,p["peak"]);p["max_drawdown"]=min(p["max_drawdown"],eq/p["peak"]-1)
        p["sessions"]+=1;prior=eq
    return {k:{"sessions":v["sessions"],"total_return":v["end"]/v["start"]-1,"max_drawdown":v["max_drawdown"]} for k,v in groups.items()}
def main():
    manifest=SIGNALS/"fundamental-signals-manifest.json";signal_file=SIGNALS/"fundamental-signals.jsonl"
    mh="1ffa4032b2630c6b0ff31944dbb8a20460052e3c53e1b5b52aa33d57d97a9c05";sh="6727fe16d3b190ac13a01e309bce3cad405aa31859dbf8f49513b48777a06327"
    need(sha256(manifest)==mh and sha256(signal_file)==sh,"signal identity")
    original=defaultdict(set)
    for line in signal_file.open():
        x=json.loads(line)
        if x["strategy_id"]==QUALITY:
            need(x["ts_code"] not in original[x["day"]],"duplicate signal")
            original[x["day"]].add(x["ts_code"])
    need(sum(map(len,original.values()))==19193 and len(original)==67,"signal coverage")
    spec=importlib.util.spec_from_file_location("exporter",SRC/"ops/research/validate-fundamental-publication.py")
    exp=importlib.util.module_from_spec(spec);spec.loader.exec_module(exp)
    source_report=read(ROOT/"report.json")
    need(source_report["status"]=="QUALITY_CAP30_STRESS_RESEARCH" and source_report["signal_manifest_sha256"]==mh,"source report scope")
    results={};dates_ref=None
    for k,(rid,summary_hash,mult,delay) in CASES.items():
        folder=ROOT/k;run=read(folder/"run.json");summary=read(folder/"summary.json")
        need(sha256(folder/"summary.json")==summary_hash and run["run_id"]==rid,"run identity")
        need(run["fundamental_signal_manifest_sha256"]==mh and run["fundamental_signal_sha256"]==sh and run["exposure_cap"]==.3 and run["entry_delay_sessions"]==delay and run["cost_multiplier"]==mult,"scenario identity")
        projection=exp.select_run(QUALITY,rid,folder)
        points=projection["equity"];days=[p["day"] for p in points]
        need(len(days)==1338 and len(set(days))==1338 and len(projection["monthly"])==66,"history coverage")
        if dates_ref is None:dates_ref=days
        else:need(dates_ref==days,"comparison calendar")
        metrics=projection["metrics"];given=source_report["results"][k]["metrics"]
        need(all(metrics[x]==v for x,v in given.items()),"report metric identity")
        prior=None;index=0;buys=sells=0;fees=0.;returns=[];previous=run["config"]["initial_cash"]
        for ref in summary["checkpoints"]:
            body,h=bt05.verify_checkpoint(folder/ref["file"],rid,prior);need(h==ref["sha256"],"checkpoint chain");prior=h
            for rec in body["records"][QUALITY]:
                d=days[index];eq=rec["equity"]["equity"]
                need(rec["equity"]["day"]==d and eq==points[index]["equity"],"daily equity")
                returns.append(eq/previous-1);previous=eq
                for f in rec["fills"]:
                    need(f["day"]==d and f["fees"]>=0,"fill date or fee")
                    fees+=f["fees"]
                    if f["side"]=="BUY":
                        j=index-1-delay
                        need(j>=0 and f["signal_day"]==days[index-1] and f["ts_code"] in original[days[j]],"original signal timing")
                        buys+=1
                    elif f["side"]=="SELL":sells+=1
                    else:raise ValueError("fill side")
                index+=1
        trades=projection["trades"];pnl=[t["net_pnl"] for t in trades]
        need(index==1338 and sells==len(trades)==metrics["closed_trades"] and metrics["delisting_settlements"]==0 and buys-sells==metrics["open_positions"],"trade counts")
        need(close(fees,metrics["fees_paid"]) and close(sum(x>0 for x in pnl)/len(pnl),metrics["economic_win_rate"]) and close(sum(max(x,0) for x in pnl)/sum(max(-x,0) for x in pnl),metrics["economic_profit_factor"]),"trade metrics")
        sharpe=sqrt(252)*statistics.mean(returns)/statistics.stdev(returns)
        need(close(sharpe,metrics["sharpe_zero_rf"]),"sharpe")
        projection["policy"].update(cost_multiplier=mult,entry_delay_sessions=delay)
        projection["limitations"]=list(dict.fromkeys(projection["limitations"]+["in_sample_only_not_oos","not_default_strategy_selection"]))
        p=OUT/(k+"-projection.json");write_new(p,projection)
        results[k]={"status":"RECONCILED_RESEARCH_ONLY","run_id":rid,"sessions":1338,"monthly_records":66,
            "buys":buys,"sells":sells,"original_signal_timing_verified":True,"projection_sha256":sha256(p),"cost_multiplier":mult,"entry_delay_sessions":delay,
            "subperiods":period_metrics(points,run["config"]["initial_cash"]),
            "historical_drawdown_within_20pct":metrics["max_drawdown"]>=-.2}
    need(sha256(manifest)==mh and sha256(signal_file)==sh,"signal drift")
    write_new(OUT/"report.json",{"status":"QUALITY_CAP30_RECONCILED_RESEARCH_ONLY","formal_backtest_ready":False,"independent_out_of_sample":False,"source_report_sha256":sha256(ROOT/"report.json"),"results":results})
if __name__=="__main__":main()
