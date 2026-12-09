#!/usr/bin/env python3
"""Fixed strategy dispatch for P2. No arbitrary paths or arguments."""
import json,os,re,subprocess,sys
from pathlib import Path
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(SRC/"backend"))
from value_screener.technical_research import write_new,sha256
from value_screener.bt05_research import identity
TECH={"ma_trend_research_v0","oversold_reversion_v0"}
FUND={"netnet_v1":("run-netnet-custom-parameters.py","netnet_v1","NETNET_CUSTOM_PARAMETER_RESEARCH"),"quality_momentum_v0":("run-quality-custom-parameters.py","custom","QUALITY_CUSTOM_PARAMETER_RESEARCH")}
def need(ok,msg):
    if not ok:raise ValueError(msg)
def integer(x,lo,hi):
    need(re.fullmatch(r"[0-9]{1,8}",x) is not None and lo<=int(x)<=hi,"parameter range");return int(x)
def read(p):
    need(p.is_file() and not p.is_symlink(),"unsafe output");return json.loads(p.read_text())
def main():
    args=sys.argv[1:]
    need(len(args)==8 and args[0]=="run","fixed run mode")
    _,k,cash,holding,positions,cap,stop,density=args
    need(k in TECH or k in FUND,"unsupported strategy")
    if k in TECH:
        subprocess.run([sys.executable,"-I","-B",str(SRC/"ops/research/run-backtest-parameter-v1.py"),*args],check=True);return
    need(density=="none","unsupported density")
    params={"initial_cash":integer(cash,10000,10000000),"holding_sessions":integer(holding,5,250 if k=="netnet_v1" else 20),"max_positions":integer(positions,1,20 if k=="netnet_v1" else 10),"exposure_cap":integer(cap,20,100)/100,"stop_loss_rate":None if stop=="none" else integer(stop,1,20)/100}
    need(params["exposure_cap"] in (.2,.4,.6,.8,1.),"unsupported cap")
    entry,folder,state=FUND[k]
    temp=OUT/"fundamental";temp.mkdir(mode=0o700)
    subprocess.run([sys.executable,"-I","-B",str(SRC/"ops/research"/entry),*args[1:]],env={**os.environ,"ASHARE_JOB_OUTPUT":str(temp)},check=True)
    report=read(temp/"report.json")
    need(report["status"]==state and report["formal_backtest_ready"] is False and report["parameters"]==params,"research report invalid")
    row=report["results"][folder];need(row["status"]=="COMPLETED_NOT_CERTIFIED" and row["sessions"]==1338 and row["formal_backtest_ready"] is False,"research not completed")
    root=temp/folder;projection=read(root/"projection.json");run=read(root/"run.json")
    need(sha256(root/"projection.json")==row["projection_sha256"] and sha256(root/"summary.json")==row["summary_sha256"],"research checksum")
    need(run["run_id"]==row["run_id"]==projection["run_id"]==identity({a:b for a,b in run.items() if a!="run_id"}),"run identity")
    need(projection["strategy_id"]==k and projection["sessions"]==1338 and all(projection["config"][a]==b for a,b in params.items() if a!="exposure_cap") and projection["policy"]["exposure_cap"]==params["exposure_cap"],"projection parameters")
    root.rename(OUT/"portfolio")
    write_new(OUT/"report.json",{"status":"PARAMETER_RUN_COMPLETED_NOT_CERTIFIED","formal_backtest_ready":False,"sessions":1338,"run_id":row["run_id"],"parameters":{"strategy":"NETNET" if k=="netnet_v1" else "QUALITY",**params,"min_reversal_signals":None},"metrics":projection["metrics"]})
if __name__=="__main__":main()
