"""V3 fixed H1 research and collection jobs, no remote parameters.

Only locally pinned runtime, scope and inputs. Separate UID/lanes remain.
Reports are bounded aggregates, not raw logs or raw trades.
"""
from __future__ import annotations
from collections import Counter
from datetime import date,datetime,timezone,timedelta
import fcntl,json,os,pwd,subprocess,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import bridge,worker,runtime_slots
from research_runner import trusted,local_input
from collection_runner import reserve

CONFIG=Path("/etc/ashare-control/h1.json")
CBASE=Path("/var/lib/ashare-collection-work")
RBASE=Path("/var/lib/ashare-research-work")
RAW=CBASE/"dividend"
WORK=RBASE/"bt05-h1-v3"
RUN=WORK/"settlement-v5"
V4=WORK/"settlement-v4"
REF=Path("/etc/ashare-control/bt05-h1-reference")
START=date(2020,7,1)
END=date(2025,12,31)
WARMUP=date(2020,1,1)
REV="6bc046d07a05658e6fe73716d72716583d4783ac"
CONFIG=Path("/etc/ashare-control/h1-v5.json")
DAILY=1600
EXECUTION={"initial_cash":100000,"max_positions":5,"holding_sessions":10,"lot_size":100,
           "commission_rate":.0003,"min_commission":5,"sell_tax_rate":.0005,
           "slippage_rate":.0005,"strict_tradeability":True,"stop_loss_rate":.05}

def load(stage,path=CONFIG):
    d=bridge.bounded_json(trusted(path))
    if set(d)!={"python","backend","backend_sha256","revision","market","security","calendar_sha256","benchmark_sha256"} or d["revision"]!=REV:
        raise ValueError("Invalid fixed H1 plan")
    if pwd.getpwuid(os.geteuid()).pw_name!=("ashare-collection" if stage=="capture" else "ashare-research"):
        raise ValueError("Wrong H1 worker lane")
    trusted(d["python"])
    if runtime_slots.tree_hash(d["backend"])!=d["backend_sha256"]:
        raise ValueError("H1 source digest mismatch")
    sys.path.insert(0,d["backend"])
    from value_screener.technical_research import sha256
    if sha256(REF/"calendar.json")!=d["calendar_sha256"] or sha256(REF/"benchmark-000300.SH.json")!=d["benchmark_sha256"]:
        raise ValueError("H1 reference bytes changed")
    if stage!="capture":
        for k in ("market","security"):
            p=Path(d[k])
            if not p.is_absolute() or p.resolve()!=p or not p.is_dir():
                raise ValueError("Missing H1 source directory")
        if Path(d["security"])!=RBASE/"bt03-security-2020-2025-v1/security":
            raise ValueError("Wrong H1 security dataset")
    return d

def publish(lane,name,doc):
    worker.store(bridge.SPOOL/lane/"results"/("bt05-h1-"+name+".json"),doc)

def batches(items,n=100):
    for i in range(0,len(items),n):yield items[i:i+n]

def share_receipts(root,sessions,div):
    # Grant the offline UID read-only access to exactly the verified receipts.
    # No credential, raw logs, other collection files or write access granted.
    dirs={root};files=[]
    for day in sessions:
        found=div.receipt(root,day)
        if found is None:raise ValueError("Missing receipt for export")
        doc,_=found
        folder=div.folder(root,day)
        for p in (folder,folder.parent,folder.parent.parent):
            if p.resolve()!=p or not p.is_dir():raise ValueError("Invalid receipt directory")
            dirs.add(p)
        files.extend((folder/"manifest.json",folder/doc["file"]))
    for items,mode in ((sorted(dirs),"r-x"),(files,"r--")):
        for batch in batches(items):
            subprocess.run(["/usr/bin/setfacl","-m","u:ashare-research:"+mode,"--",*map(str,batch)],
                           check=True,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

def capture(d):
    from value_screener import bt05_dividend_capture as div
    from value_screener.tushare_client import TushareClient
    if not os.environ.get("TUSHARE_TOKEN") or os.environ.get("TUSHARE_API_SOURCE")!="official":
        raise ValueError("Missing isolated official credential")
    sessions=div.read_calendar(REF/"calendar.json",START,END)
    if not sessions or RAW.resolve()!=RAW:raise ValueError("Invalid capture scope")
    def progress(state,used):
        a=div.audit(RAW,sessions)
        publish("collection","dividend",{"status":"BT05_DIVIDEND_CAPTURE_V1","state":state,
            **{k:a[k] for k in ("expected_sessions","verified_sessions","rows","empty_responses")},
            "new_requests":used,"formal_backtest_ready":False})
        return a
    used=0
    with (CBASE/"collection.lock").open("a") as f:
        fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try:
            a=progress("running",used)
            client=TushareClient(os.environ["TUSHARE_TOKEN"],api_source="official")
            # A single client preserves the rolling minute rate cap across batches.
            for _ in range(4):
                missing=len(a["missing_sessions"])
                if not missing:break
                now=datetime.now(timezone.utc)
                today=now.astimezone(timezone(timedelta(hours=8))).date().isoformat()
                bp=CBASE/"budget.json"
                prior=json.loads(bp.read_text()) if bp.exists() else {"day":today,"reserved":0}
                if prior["day"]>today or type(prior["reserved"]) is not int or prior["reserved"]<0:
                    raise ValueError("Invalid budget checkpoint")
                budget=min(500,missing,DAILY-(prior["reserved"] if prior["day"]==today else 0))
                if budget<=0:
                    progress("budget_exhausted",used);return 2
                reserve(CBASE,budget,DAILY,now)
                result=div.collect(RAW,sessions,client,budget)
                used+=result["new_requests"]
                a=progress("running",used)
            if a["missing_sessions"]:
                progress("partial",used);return 2
            share_receipts(RAW,sessions,div)
            progress("capture_complete",used);return 0
        except Exception:
            progress("failed",used);return 2

def research(stage,d):
    from value_screener import bt05_dividend_reconcile as reconcile,bt04_research as bt04
    from value_screener.bt05_actions import provider_document
    from value_screener.technical_research import sha256,write_new
    if WORK.resolve()!=WORK:raise ValueError("Invalid H1 work root")
    WORK.mkdir(mode=0o700,exist_ok=True)
    for p in (WORK/"signals",WORK/"scratch",RUN,RUN/"signals",RUN/"portfolio"):
        if p.resolve()!=p:raise ValueError("Invalid H1 work directory")
        p.mkdir(mode=0o700,exist_ok=True)
    contract={**d,"warmup":WARMUP.isoformat(),"start":START.isoformat(),"end":END.isoformat(),"execution":EXECUTION}
    def immutable(p,doc):
        if p.exists():
            if json.loads(p.read_text())!=doc:raise ValueError("H1 contract changed")
        else:write_new(p,doc)
    immutable(RUN/"contract.json",contract)
    immutable(WORK/"config.json",EXECUTION)
    env={"PATH":"/usr/bin:/bin","LANG":"C.UTF-8","PYTHONPATH":d["backend"],
         "PYTHONDONTWRITEBYTECODE":"1","PYTHONNOUSERSITE":"1","TMPDIR":str(WORK/"scratch")}
    common=["--market",d["market"],"--security",d["security"],"--scratch",str(WORK/"scratch"),
            "--calendar",str(REF/"calendar.json")]
    period=["--start",START.isoformat(),"--end",END.isoformat()]
    warm=["--warmup",WARMUP.isoformat()]
    started=time.monotonic()
    def state(phase,status,code=None):
        doc={"status":status,"stage":phase,"elapsed_seconds":round(time.monotonic()-started,3)}
        if code is not None:doc["exit_code"]=code
        publish("research","progress",doc)
    def call(phase,module,args,allow_blocked=False):
        state(phase,"running")
        with (RUN/(phase+"-latest.log")).open("wb") as f:
            with subprocess.Popen([d["python"],"-P","-m","value_screener."+module,*args],
                    cwd="/",env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT) as p:
                written=0
                while chunk:=p.stdout.read(65536):
                    piece=chunk[:max(0,1048576-written)]
                    if piece:f.write(piece);written+=len(piece)
                code=p.wait()
        if code and not (allow_blocked and code==2):
            state(phase,"failed",code);raise ValueError("H1 module failed")
    with (WORK/"pipeline.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        phase="signals" if stage=="signals" else "reconcile"
        try:
            if stage=="signals":
                call("signals","bt04_research",common+period+warm+["--output",str(WORK/"signals"),"--shards","16","--provisional"])
                publish("research","signals",bridge.clean_report("signals",bt04.json_file(WORK/"signals"/"summary.json")) |
                        {"status":"BT04_RESEARCH_ONLY_NOT_CERTIFIED"})
                state("signals","completed",0);return 0
            # Rebuild signals in the V5 directory rather than reuse uncertified V4 artifacts.
            signals=RUN/"signals"
            if not (signals/"summary.json").is_file():
                phase="signals"
                call("signals","bt04_research",common+period+warm+
                     ["--output",str(signals),"--shards","16","--provisional"])
            if not (signals/"summary.json").is_file():
                raise ValueError("Full V5 signals required")
            phase="reconcile"
            state("reconcile","running")
            candidate=RUN/"dividend-candidates.json"
            doc=reconcile.build(Path(d["market"]),Path(d["security"]),RAW,WORK/"scratch",
                  REF/"calendar.json",WARMUP,START,END,.2)
            previous=bt04.json_file(V4/"dividend-candidates.json")
            if any(doc[k]!=previous[k] for k in ("from","through","warmup","calendar_sha256","market_inputs","dividend_inputs","withholding_assumption")):
                raise ValueError("H1 source scope changed")
            prior={(x["code"],x["ex"]):x for x in previous["events"]}
            current={(x["code"],x["ex"]):x for x in doc["events"]}
            if prior.keys()!=current.keys():raise ValueError("H1 event grain changed")
            for key, old in prior.items():
                if old["kind"]!="blocked" and current[key]!=old:
                    raise ValueError("Previously supported event changed")
                if old["kind"]=="blocked" and current[key]!=old and old.get("reason")!="missing_or_conflicting_implemented_dividend":
                    raise ValueError("Unexpected blocked event change")
            immutable(candidate,doc)
            transitions=Counter((prior[k]["kind"],current[k]["kind"]) for k in prior)
            immutable(RUN/"transition-summary.json",{"transitions":[{"before":a,"after":b,"count":n} for (a,b),n in sorted(transitions.items())],"blocked_reasons":dict(Counter(x["reason"] for x in doc["events"] if x["kind"]=="blocked"))})
            counts=Counter(x["kind"] for x in doc["events"])
            publish("research","reconcile",{"status":"BT05_H1_RECONCILE_V1",**doc["counts"],
                "cash_only":counts["cash_only"],"cash_bonus_same_day":counts["cash_bonus_same_day"],
                "other":sum(v for k,v in counts.items() if k not in ("cash_only","cash_bonus_same_day","blocked"))})
            h=sha256(candidate)
            # Provider mode supports reconciled same-day and delayed shares.
            # Preserve explicit blocked events and fractional-share hard stops.
            provider_document(candidate,h)
            action=["--actions",str(candidate),"--provider-candidate-sha256",h]
            phase="preflight"
            # Always rerun preflight on exact current sources; private new receipt.
            pre=RUN/("preflight-"+str(time.time_ns())+".json")
            call(phase,"bt05_preflight",common+period+warm+action+
                 ["--dividend",str(RAW),"--benchmark",str(REF/"benchmark-000300.SH.json"),"--output",str(pre)],allow_blocked=True)
            pre_doc=bridge.clean_report("preflight",bt04.json_file(pre))
            publish("research","preflight",{"status":"BT05_PREFLIGHT_RESEARCH_ONLY",
                "research_preflight_pass":pre_doc["research_preflight_pass"],
                "checks":pre_doc["checks"],"blockers":pre_doc["blockers"],
                "resource_observation":pre_doc["resources"]})
            if pre_doc["research_preflight_pass"] is not True:raise ValueError("Preflight blocked")
            phase="portfolio"
            call(phase,"bt05_research",common+period+action+["--signals",str(signals),
                 "--output",str(RUN/"portfolio"),"--config",str(WORK/"config.json")])
            out=bt04.json_file(RUN/"portfolio"/"summary.json")
            # Verify checkpoint chain and compare the existing price index.
            from value_screener import bt05_walk_forward as wf
            sessions=bt04.read_calendar(REF/"calendar.json",START,END)
            levels,ref=wf.benchmark(REF/"benchmark-000300.SH.json",sessions)
            comparisons={}
            for name,result in out["results"].items():
                comp=wf.comparison(RUN/"portfolio",out,name,levels,sessions,EXECUTION["initial_cash"])
                comparisons[name]=comp
                result["metrics"].update({k:comp[k] for k in ("benchmark_return","excess_return_difference","benchmark_max_drawdown")})
            immutable(RUN/"benchmark-comparison.json",{"benchmark":ref,"results":comparisons,"formal_backtest_ready":False})
            # Retain full result privately; publish a bounded numeric summary.
            safe=bridge.clean_report("portfolio",out)
            publish("research","portfolio",{"status":"BT05_ENGINEERING_ONLY_NOT_CERTIFIED",
                "sessions":safe.get("sessions"),"rows_seen_including_warmup":safe.get("rows_seen_including_warmup"),
                "results":{k:{"metrics":v} for k,v in safe["results"].items()}})
            state(phase,"completed",0);return 0
        except Exception:
            import traceback
            # Private local diagnostics, never passed through Bridge reports.
            with (RUN/"baseline-error-latest.log").open("w") as f:
                traceback.print_exc(file=f)
            state(phase,"blocked" if phase=="reconcile" else "failed",2)
            return 2

def main():
    if len(sys.argv)!=2 or sys.argv[1] not in ("baseline",) or os.geteuid()==0:
        raise SystemExit("Fixed non-root H1 profile required")
    stage=sys.argv[1]
    d=load(stage)
    raise SystemExit(capture(d) if stage=="capture" else research(stage,d))

if __name__=="__main__":main()
