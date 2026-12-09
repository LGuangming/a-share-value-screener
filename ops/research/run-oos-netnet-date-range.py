#!/usr/bin/env python3
"""Frozen Net-Net holdout, adjusted-price proxy; no missing financial substitution."""
from collections import deque,Counter,defaultdict
from datetime import date
from pathlib import Path
from dataclasses import asdict
import os,sys,json,fcntl,math,bisect,re
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt04_research as bt04,bt05_research as bt05,technical_strategies as ts
from value_screener.backtest_engine import Bar
from value_screener import fundamental_backtest_signals as fs,backtest_financial_daily as fd
from value_screener.rules import assess,ScreenConfig
from value_screener.technical_research import sha256,write_new
MARKET=Path("/var/lib/ashare-generic-research-work/issue-6841906624/output")
NAME=Path("/var/lib/ashare-generic-research-work/issue-6850040488/output")
def need(ok,msg):
    if not ok:raise ValueError(msg)
def read(p):return bt04.json_file(p)
def main():
    freeze_path=Path("/var/lib/ashare-generic-research-work/issue-6887257956/output/frozen-candidates.json")
    need(sha256(freeze_path)=="764248d37e0fbfad9da71b09430344ac78df3f7c2d70efdd099d727233dd2549","candidate freeze identity")
    freeze=read(freeze_path)
    need(freeze["development_through"]==20251231 and freeze["no_parameter_selection_on_holdout"] is True and freeze["formal_backtest_ready"] is False,"freeze scope")
    need(freeze["netnet"]=={"initial_cash":100000,"holding_sessions":120,"max_positions":15,"exposure_cap":1.0,"stop_loss_rate":None,"rebalance_sessions":20,"signal_rule":"NETNET_V1_UNCHANGED"},"frozen NET rule")
    root=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"oos-2026-financial-events-v1"
    if not (root/"snapshot-manifest.json").is_file():
        write_new(OUT/"report.json",{"status":"OOS_NETNET_FIN20_HANDOFF_REQUIRED","formal_backtest_ready":False,"returns_computed":False});return
    fm=root/"snapshot-manifest.json";financial=read(fm);fmhash=sha256(fm)
    need(root.resolve()==root and not os.access(root,os.W_OK) and fm.resolve()==fm and not os.access(fm,os.W_OK),"immutable financial handoff")
    need(financial["schema"]=="oos-fin20-financial-events-v1" and financial["formal_backtest_ready"] is False and financial["pit_certified"] is False and financial["source_manifest_sha256"]=="bbac0c9b8963ade0f935a95123b54963abc2210214b536464a94cfb1baf50cd7" and financial["version_policy"]=="consistent_existing_source_row_no_merge_v1","financial manifest")
    cutoff=date.fromisoformat(financial["source_cutoff"]);need(cutoff>=date(2026,10,31),"financial cutoff")
    source_end=min(cutoff,date(2026,12,4))
    args=sys.argv[1:]
    need(len(args)==2 and all(re.fullmatch(r"2026-[0-9]{2}-[0-9]{2}",v) for v in args),"exact YYYY-MM-DD start and end")
    start,end=map(date.fromisoformat,args)
    need(date(2026,1,5)<=start<end<=source_end,"date range outside verified market and financial scope")
    events={};file_hashes={}
    for kind,fields in fs.FIELDS.items():
        entry=financial["files"][kind];p=root/(kind+"-events.jsonl")
        need(entry["path"]==p.name and p.resolve()==p and not os.access(p,os.W_OK) and sha256(p)==entry["sha256"],"financial file identity")
        file_hashes[p]=entry["sha256"];by=defaultdict(list);n=0
        with p.open() as f:
            for line in f:
                x=json.loads(line);c=x["ts_code"];d=date.fromisoformat(x["available"]);n+=1
                need(d<=source_end and (not by[c] or by[c][-1][0]<d),"event grain")
                if x["status"]==fs.VALID:
                    need(x["disclosed"] and x["period"] and date.fromisoformat(x["period"])<=date.fromisoformat(x["disclosed"])<d,"future disclosure")
                by[c].append((d,x))
        need(n==entry["rows"] and n>0,"financial count")
        events[kind]={c:([v[0] for v in rs],[v[1] for v in rs]) for c,rs in by.items()}
        counts=financial["coverage"][kind]["codes_by_period"]
        need(all(counts.get(p,0)>0 for p in ("20250930","20251231","20260331","20260630","20260930")),"missing 2026 report periods")
    def asof(kind,code,day):
        rs=events[kind].get(code)
        if rs is None:return None
        i=bisect.bisect_right(rs[0],day)-1
        if i<0:return None
        row=rs[1][i]
        return row if row["status"]==fs.VALID else None
    raw=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"fundamental-financial-v1/raw"
    industry=raw.parent.parent/"fundamental-industry-v1/industry.json"
    ih=sha256(industry);metadata=fs.usable_metadata(fs.load_industry(raw,industry))
    need(metadata and ih=="d321844dcd76040bd3477ea36e909c64c7f3b08ebe2b5f57658fa937bf16a2b5","industry metadata identity")
    work=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"bt05-h1-v3"
    source=read(work/"settlement-v5/signals/run.json")
    need(source["run_id"]=="bf9604424fc9c55f186d2e1510f45e573046e7f52e89346be47d6d9ca973ab96" and source["run_id"]==bt05.identity({k:v for k,v in source.items() if k!="run_id"}),"frozen signal identity")
    for name in ("technical_strategies.py","backtest_engine.py"):
        need(sha256(SRC/"backend/value_screener"/name)==source["code_sha256"][name],"frozen engine hash")
    config=ts.TechnicalConfig(**source["technical_config"])
    warmup=date.fromisoformat(source["warmup"]);last=date(2025,12,31)
    need(source["end"]==last.isoformat(),"historical end")
    cal=Path("/etc/ashare-control/bt05-h1-reference/calendar.json")
    oldcfg=read(Path("/etc/ashare-control/h1-v5.json"))
    need(sha256(cal)==oldcfg["calendar_sha256"]==source["calendar_sha256"],"history calendar")
    olddays=bt04.read_calendar(cal,warmup,last)
    newcal=Path("/var/lib/ashare-generic-research-work/issue-6865644336/source/backend/tests/fixtures/bt05-2026-sse-scheduled-calendar.json")
    need(sha256(newcal)=="8cbe1b3f0fb2624d7ee202529f14806c5bff34761b0ff122461091d9b2786d7a","scheduled calendar")
    newdays=[date.fromisoformat(x) for x in read(newcal)["sessions"]]
    need(len(newdays)==223 and newdays==sorted(set(newdays)) and newdays[0]==date(2026,1,5) and newdays[-1]==date(2026,12,4),"OOS dates")
    selected=[d for d in newdays if start<=d<=end]
    need(len(selected)>=20,"minimum 20 trading sessions")
    days=olddays+newdays;index={d:i for i,d in enumerate(days)}
    mi=MARKET/"market-build-receipts.json";ni=NAME/"candidate-receipt-index.json"
    need(sha256(mi)=="115590a2eb08684dde5fe5a013a98310bd572f824e7bbc5864e181bb8332370a" and sha256(ni)=="474f435557d508ad1dc4e283b1e27d5d248b23be5b291218634fdaf010f9d82e","OOS indices")
    market_idx=read(mi);name_idx=read(ni)
    need(set(market_idx)==set(name_idx)=={d.isoformat() for d in newdays},"daily indices")
    db=bt04.connect(OUT)
    try:
        oldfiles,oldsecurity,refs=bt04.receipts(db,Path(oldcfg["market"]),Path(oldcfg["security"]),olddays)
        need(refs==source["inputs"],"historical input scope")
        newfiles=[];names=[];input_hashes=[]
        for d in newdays:
            ds=d.isoformat();rel=Path(f"year=2026/month={d.month:02d}/day={d:%Y%m%d}")
            mr=MARKET/"market"/rel/"manifest.json";nr=NAME/"namechange-candidates"/rel/"manifest.json"
            need(sha256(mr)==market_idx[ds] and sha256(nr)==name_idx[ds],"daily receipts")
            m,n=read(mr),read(nr);mp=bt04.output_file(MARKET/"market",mr.parent,m["outputs"]["market"],"market")
            np=nr.parent/n["file"]
            need(n["file"]=="namechange-evidence.parquet" and np.resolve()==np and sha256(np)==n["sha256"] and n["market_receipt_sha256"]==market_idx[ds] and n["market_sha256"]==m["outputs"]["market"]["sha256"],"sidecar scope")
            newfiles.append(str(mp));names.append(str(np))
            input_hashes.append((str(mp),m["outputs"]["market"]["sha256"],str(np),n["sha256"]))
        n,u,bad=db.execute("SELECT count(*),count(DISTINCT(ts_code,trade_date)),count(*) FILTER(WHERE entry_eligible IS DISTINCT FROM FALSE OR st_certified IS DISTINCT FROM FALSE OR capture_time_certified IS DISTINCT FROM FALSE) FROM read_parquet(?,hive_partitioning=false)",[names]).fetchone()
        need(n==u==710764 and bad==0,"sidecar eligibility boundary")
        # Same provisional normal-name / limit-band evidence as the MA holdout.
        # Preserve the historical minimum listing-age execution gate.
        ages={};prior={}
        for part,(_,ds) in enumerate(bt04.expected(olddays).items()):
            for day,bars,eligible,factors in bt05.partition_days(db,oldfiles[part],oldsecurity[part],ds,ages,config.min_listing_sessions):
                prior={c:bars[c].close*factors[c] for c in eligible if factors.get(c) is not None and factors[c]>0}
        need(prior,"prior session benchmark")
        
        class Proxy:
            def __init__(self,hold,positions,stop=None):
                self.hold=hold;self.positions=positions;self.stop=stop
                self.cash=100000.;self.pos={};self.prev=[];self.last=100000.;self.peak=100000.;self.dd=0.
                self.buys=self.sells=self.wins=self.blocked=self.stale=self.fees=0
                self.profit=self.loss=0.;self.curve=[]
            def step(self,i,d,bars,elig,candidates):
                for c,p in list(self.pos.items()):
                    b=bars.get(c)
                    if i-p["entry"]<self.hold and not p["pending"]:continue
                    if b is None or b[5] or b[4] is None or b[0]<=b[4]+1e-7:
                        self.blocked+=1;continue
                    price=max(b[4],b[0]*(1-.0005))*b[2]
                    gross=price*p["units"];fee=max(5.,.0003*gross)+.0005*gross
                    self.cash+=gross-fee;self.fees+=fee
                    pnl=gross-fee-p["cost"];self.sells+=1;self.wins+=pnl>0
                    self.profit+=max(pnl,0);self.loss+=max(-pnl,0);del self.pos[c]
                for c in self.prev:
                    if c in self.pos or len(self.pos)>=self.positions:continue
                    b=bars.get(c)
                    if c not in elig or b is None or b[5] or b[3] is None or b[0]>=b[3]-1e-7:continue
                    price=min(b[3],b[0]*(1+.0005))
                    equity=self.cash+sum(p["units"]*(bars[k][0]*bars[k][2] if k in bars else p["mark"]) for k,p in self.pos.items())
                    budget=min(self.cash,equity/self.positions)
                    shares=max(0,math.floor((budget-5)/price/100)*100)
                    while shares and price*shares+max(5.,price*shares*.0003)>budget+1e-8:shares-=100
                    if not shares:continue
                    gross=shares*price;fee=max(5.,gross*.0003);self.cash-=gross+fee;self.fees+=fee
                    self.pos[c]={"entry":i,"units":shares/b[2],"mark":price*b[2],"cost":gross+fee,"entry_value":gross,"pending":False};self.buys+=1
                for c,p in self.pos.items():
                    b=bars.get(c)
                    if b is None:self.stale+=1
                    else:
                        p["mark"]=b[1]*b[2]
                        if self.stop is not None and not b[5] and p["mark"]*p["units"]<=p["entry_value"]*(1-self.stop):p["pending"]=True
                self.last=self.cash+sum(p["units"]*p["mark"] for p in self.pos.values())
                self.peak=max(self.peak,self.last);self.dd=min(self.dd,self.last/self.peak-1)
                self.curve.append((d.isoformat(),round(self.last,6)));self.prev=candidates
            def metrics(self):
                return {"total_return":self.last/100000-1,"annualized_return":(self.last/100000)**(252/len(self.curve))-1,"max_drawdown":self.dd,
                "buys":self.buys,"closed_trades":self.sells,"win_rate":self.wins/self.sells if self.sells else None,
                "profit_factor":self.profit/self.loss if self.loss else None,"fees_paid":self.fees,"blocked_sell_attempts":self.blocked,
                "stale_mark_count":self.stale,"open_positions":len(self.pos)}

        net=Proxy(120,15);benchmark=1.;prev=prior;coverage={};eligible_rows=0;market_pairs=0;signal_days=0
        for i,(d,path,np) in enumerate(zip(newdays,newfiles,names)):
            if d>end:break
            rows=db.execute("""SELECT m.ts_code,m.open,m."close",m.adj_factor,m.up_limit,m.down_limit,m.limits_valid,m.suspend_event_count,m.vol,m.factor_valid,m.ohlcv_valid,m.pb,m.total_mv,n.candidate_status
              FROM read_parquet(?,hive_partitioning=false) m JOIN read_parquet(?,hive_partitioning=false) n USING(ts_code,trade_date)
              WHERE regexp_full_match(m.ts_code,?) ORDER BY m.ts_code""",[path,np,bt04.MAIN_SQL]).fetchall()
            bars={};elig=set();exec_eligible=set();rank=[];ready=0;fiscal=Counter()
            for c,o,cl,f,u,l,lok,ev,v,fok,ook,pb,mv,status in rows:
                need(c not in bars and fok and ook and f is not None and f>0 and ev is not None,"invalid price row")
                suspended=ev>0 or v<=0
                age=ages.get(c,0)
                if not suspended:ages[c]=age+1
                bars[c]=(o,cl,f,u if lok else None,l if lok else None,suspended)
                if not (status=="NORMAL_NAME_CANDIDATE" and lok and u is not None and l is not None and u+l>0 and abs(u-l-.10*(u+l))<=.021 and abs(u-l-.05*(u+l))>.021 and not suspended):continue
                elig.add(c)
                if age>=config.min_listing_sessions:exec_eligible.add(c)
                if d<start or i%20 or c not in metadata:continue
                b=asof("balancesheet",c,d);inc=asof("income",c,d);cash=asof("cashflow",c,d)
                if b is None or (d-date.fromisoformat(b["period"])).days>540 or b["total_cur_assets"] is None or b["total_liab"] is None or mv is None or mv<=0:continue
                ready+=1;fiscal[b["period"].replace("-","")]+=1
                result=assess({"ts_code":c,"name":c,"industry":metadata[c]["industry"]},{"close":cl,"pb":pb,"total_mv":mv},b,inc,cash,ScreenConfig())
                if result["is_candidate"]:rank.append((result["coverage"],c))
            current={c:bars[c][1]*bars[c][2] for c in exec_eligible}
            if d<start:
                prev=current;continue
            eligible_rows+=len(elig)
            if i%20==0:
                coverage[d.strftime("%Y%m%d")]={"eligible":len(elig),"financial_ready":ready,"signals":len(rank),"periods":dict(fiscal)}
                signal_days+=bool(rank)
            paired=sorted(prev.keys()&current.keys())
            if len(paired)>=100:
                benchmark*=sum(current[c]/prev[c] for c in paired)/len(paired);market_pairs+=len(paired)
            prev=current
            net.step(i,d,bars,exec_eligible,[c for _,c in sorted(rank,key=lambda x:(-x[0],x[1]))])
        need([d for d,_ in net.curve]==[d.isoformat() for d in selected] and coverage,"interval coverage")
        for mp,mh,np,nh in input_hashes:need(sha256(Path(mp))==mh and sha256(Path(np))==nh,"market drift")
        need(sha256(fm)==fmhash and sha256(industry)==ih and all(sha256(p)==h for p,h in file_hashes.items()),"financial drift")
        need(bt04.receipts(db,Path(oldcfg["market"]),Path(oldcfg["security"]),olddays)[2]==refs,"historical drift")
    finally:db.close()
    detail=OUT/"proxy-equity.json";write_new(detail,{"netnet":net.curve,"formal_backtest_ready":False})
    write_new(OUT/"report.json",{"status":"OOS_NETNET_DATE_RANGE_RESEARCH_ONLY","formal_backtest_ready":False,"returns_computed":True,
      "requested_start":int(start.strftime("%Y%m%d")),"requested_end":int(end.strftime("%Y%m%d")),"start":int(net.curve[0][0].replace("-","")),"end":int(net.curve[-1][0].replace("-","")),"full_holdout":len(net.curve)==223,"sessions":len(net.curve),
      "source_cutoff":int(cutoff.strftime("%Y%m%d")),"financial_manifest_sha256":fmhash,"frozen_protocol_sha256":sha256(freeze_path),
      "industry_sha256":ih,"equity_detail_sha256":sha256(detail),"provisional_entry_rows":eligible_rows,"signal_days":signal_days,"rebalance_coverage":coverage,
      "netnet":net.metrics(),"market_equal_weight_proxy_return":benchmark-1,"market_pairs":market_pairs,
      "limitations":{"adjusted_price_proxy_not_cash_ledger":True,"provisional_name_candidates_not_certified":True,"industry_snapshot_not_historical":True,
      "financial_revision_release_not_certified":True,"historical_min_listing_age_execution_gate":True,"fresh_cash_at_selected_start":True,"pre_start_holdings_not_carried":True,"fixed_20_session_rebalance_from_oos_start":True,"no_future_parameter_selection":True,"no_missing_dividend_zero_assumption":True}})
if __name__=="__main__":main()
