#!/usr/bin/env python3
"""2026 MA fixed-rule adjusted-price sensitivity; NOT a certified cash-ledger backtest."""
from collections import deque,Counter,defaultdict
from datetime import date
from pathlib import Path
from dataclasses import asdict
import os,sys,json,fcntl,math
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt04_research as bt04,bt05_research as bt05,technical_strategies as ts
from value_screener.backtest_engine import Bar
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
    need(freeze["ma_comparator"]=={"initial_cash":100000,"holding_sessions":40,"max_positions":10,"exposure_cap":1.0,"stop_loss_rate":None,"spread_max":.05,"ranking":"ASCENDING_SPREAD","market_filter":"ELIGIBLE_EQUAL_WEIGHT_MA50","not_approved_as_effective":True},"frozen MA rule")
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
        # Separate provisional research universe. Never set the input sidecar's
        # certified or eligible flags, and do not infer non-ST from price limits alone.
        entries=defaultdict(set);rank=defaultdict(list)
        total=0;historical=0;seen_dates=set()
        cols='ts_code,trade_date,open,high,low,"close",vol,amount,adj_factor,up_limit,down_limit,factor_valid,limits_valid,ohlcv_valid,suspend_event_count'
        for shard in range(16):
            sql=f"""WITH old AS (SELECT {cols},NULL::VARCHAR AS candidate_status FROM read_parquet(?,hive_partitioning=false)
              WHERE regexp_full_match(ts_code,?) AND cast(substr(ts_code,1,6) AS BIGINT)%16=? AND trade_date BETWEEN ? AND ?),
              new AS (SELECT {','.join('m.'+x for x in cols.split(','))},n.candidate_status FROM read_parquet(?,hive_partitioning=false) m
              LEFT JOIN read_parquet(?,hive_partitioning=false) n USING(ts_code,trade_date)
              WHERE regexp_full_match(m.ts_code,?) AND cast(substr(m.ts_code,1,6) AS BIGINT)%16=?)
              SELECT * FROM old UNION ALL SELECT * FROM new ORDER BY ts_code,trade_date"""
            cur=db.execute(sql,[oldfiles,bt04.MAIN_SQL,shard,warmup,last,newfiles,names,bt04.MAIN_SQL,shard])
            def observations():
                nonlocal total,historical
                code=None;age=0
                while rows:=cur.fetchmany(4096):
                    for c,d,o,h,l,cl,v,amount,adj,up,down,fok,lok,ook,events,nstatus in rows:
                        need(d in index and ook and events is not None and events>=0,"observation validity")
                        if c!=code:code=c;age=0
                        suspended=events>0 or v<=0
                        good=False
                        if d>last:
                            total+=1;seen_dates.add(d);need(nstatus is not None,"name coverage")
                            if lok and up is not None and down is not None:
                                s=up+down
                                # Strict daily normal-name AND unambiguous ten-percent band.
                                good=nstatus=="NORMAL_NAME_CANDIDATE" and s>0 and abs(up-down-.10*s)<=.021 and abs(up-down-.05*s)>.021 and fok and not suspended
                            if good and age>=config.min_listing_sessions:entries[d].add(c)
                        else:historical+=1
                        if not suspended:age+=1
                        b=Bar(c,d,o,h,l,cl,v,up if lok else None,down if lok else None,suspended)
                        yield ts.Observation(b,adj if fok else None,amount*1000,True if good else None,age,index[d])
            for signal in ts.generate_signals(observations(),config):
                if signal.day>last and signal.strategy_id==ts.TREND:
                    rank[signal.day].append((signal.score,signal.ts_code))
        need(total==710764 and seen_dates==set(newdays) and historical==4529503,"observation coverage")
        # Reconstruct frozen broad-market filter using historical eligibility, then
        # the provisional daily normal-name universe. This is not an official index.
        prev={};market_level=1.;history=deque(maxlen=50);ages={}
        def advance(cur):
            nonlocal prev,market_level
            paired=sorted(prev.keys()&cur.keys())
            ok=False;daily=None
            if len(paired)>=100:
                daily=sum(cur[c]/prev[c] for c in paired)/len(paired)
                market_level*=daily;history.append(market_level)
                ok=len(history)==50 and market_level>sum(history)/50
            else:history.clear()
            prev=cur
            return ok,daily
        for part,(_,ds) in enumerate(bt04.expected(olddays).items()):
            for day,bars,eligible,factors in bt05.partition_days(db,oldfiles[part],oldsecurity[part],ds,ages,config.min_listing_sessions):
                advance({c:bars[c].close*factors[c] for c in eligible if factors.get(c) is not None and factors[c]>0})
        # Adjusted economic units are used only as a price-return proxy.
        # Real cash/share entitlements, tax withholding and rights elections are not modeled.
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
                return {"total_return":self.last/100000-1,"annualized_return":(self.last/100000)**(252/223)-1,"max_drawdown":self.dd,
                "buys":self.buys,"closed_trades":self.sells,"win_rate":self.wins/self.sells if self.sells else None,
                "profit_factor":self.profit/self.loss if self.loss else None,"fees_paid":self.fees,"blocked_sell_attempts":self.blocked,
                "stale_mark_count":self.stale,"open_positions":len(self.pos)}
        original=Proxy(10,5,.05);frozen=Proxy(40,10)
        benchmark=1.;updays=0;eligible_rows=0;signal_days=0
        for i,(d,path) in enumerate(zip(newdays,newfiles)):
            rows=db.execute("""SELECT ts_code,open,"close",adj_factor,up_limit,down_limit,limits_valid,suspend_event_count,vol,factor_valid,ohlcv_valid
              FROM read_parquet(?,hive_partitioning=false) WHERE regexp_full_match(ts_code,?) ORDER BY ts_code""",[path,bt04.MAIN_SQL]).fetchall()
            bars={}
            for c,o,cl,f,u,l,lok,events,v,fok,ook in rows:
                need(c not in bars and fok and ook and f is not None and f>0 and events is not None,"invalid price row")
                bars[c]=(o,cl,f,u if lok else None,l if lok else None,events>0 or v<=0)
            elig=entries[d];need(elig<=bars.keys(),"entry universe")
            eligible_rows+=len(elig)
            ok,daily=advance({c:bars[c][1]*bars[c][2] for c in elig})
            if daily is not None:benchmark*=daily
            updays+=ok
            ordered=sorted(rank[d],key=lambda x:(-x[0],x[1]))
            early=sorted((score,c) for score,c in rank[d] if 0<score<=.05)
            signal_days+=bool(early and ok)
            original.step(i,d,bars,elig,[c for _,c in ordered])
            frozen.step(i,d,bars,elig,[c for _,c in early] if ok else [])
        for mp,mh,np,nh in input_hashes:need(sha256(Path(mp))==mh and sha256(Path(np))==nh,"OOS input drift")
        need(bt04.receipts(db,Path(oldcfg["market"]),Path(oldcfg["security"]),olddays)[2]==refs,"historical drift")
    finally:db.close()
    detail=OUT/"proxy-equity.json"
    write_new(detail,{"original":original.curve,"frozen":frozen.curve,"formal_backtest_ready":False})
    write_new(OUT/"report.json",{"status":"OOS_MA_PRICE_PROXY_RESEARCH_ONLY","formal_backtest_ready":False,
        "start":20260105,"end":20261204,"sessions":223,"market_rows":total,"provisional_entry_rows":eligible_rows,"st_certified_rows":0,
        "market_up_days":updays,"frozen_signal_days":signal_days,"original":original.metrics(),"frozen_v2":frozen.metrics(),
        "market_equal_weight_proxy_return":benchmark-1,"equity_detail_sha256":sha256(detail),"frozen_protocol_sha256":sha256(freeze_path),
        "netnet_status":"BLOCKED_2026_FINANCIAL_PIT_INPUTS",
        "limitations":{"adjusted_price_proxy_not_cash_ledger":True,"missing_dividend_capture_not_assumed_zero":True,"provisional_name_candidates_not_certified":True,"capture_time_unknown":True,"no_actual_share_entitlement_or_rights_settlement":True,"missing_marks_retained_not_certified":True,"not_for_parameter_selection":True}})
if __name__=="__main__":main()
