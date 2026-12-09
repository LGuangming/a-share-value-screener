"""Shared historical fundamental signal builder (research only, no PIT certification).

Uses disclosure-corroborated report versions and existing live strategy rules.
Current industry metadata is a provisional proxy; unknown industry is excluded.
A 20-session entry schedule is explicit, not a retrospective optimized choice.
"""
from collections import defaultdict
from datetime import date
import hashlib
import json
from pathlib import Path
from . import bt04_research as bt04, backtest_financial_daily as fd
from .backtest_financial_evidence import batch_rows, canonical, BATCH
from .financial_archive_import import finite
from .rules import assess, ScreenConfig, netnet_financial_industry
from .quality_momentum import calculate, comparable_period
from .technical_research import sha256, write_new

NET="netnet_v1"
QUALITY="quality_momentum_v0"
FIELDS={"balancesheet":("total_cur_assets","total_liab","total_assets","accounts_receiv","inventories","prepayment","minority_int"),
        "income":("n_income",),"cashflow":("n_cashflow_act",)}
VALID="calendar_correlated_not_pit_certified"

def require(ok,message):
    if not ok:raise ValueError(message)

def enriched_events(rows,kind,calendar):
    versions={hashlib.sha256(canonical(row).encode()).hexdigest():row for row in rows}
    for available,period,disclosed,version,status,*_ in fd.candidate_events(rows,kind,calendar):
        row=versions.get(version,{}) if status==VALID else {}
        yield (available,period,disclosed,version,status,
               *(float(row[k]) if finite(row.get(k)) else None for k in FIELDS[kind]))

def load_financial_events(db,raw):
    initial=fd.source_identity(raw)
    cal,_=fd.disclosure_evidence(raw)
    snapshot=raw/"stock_basic/stock_basic_snapshot.json"
    doc=bt04.json_file(snapshot)
    require(doc["status"]=="current_snapshot_not_historical","invalid frozen universe")
    metadata={}
    for row in doc["records"]:
        code=row["ts_code"]
        require(code not in metadata,"duplicate security snapshot")
        metadata[code]={"name":code,"industry":row.get("industry")}
    codes=sorted(metadata)
    require(codes,"empty financial universe")
    for kind,fields in FIELDS.items():
        table="fund_"+kind
        db.execute(f"CREATE TEMP TABLE {table}(ts_code VARCHAR,available DATE,period DATE,disclosed DATE,version VARCHAR,status VARCHAR,"+",".join(f"{k} DOUBLE" for k in fields)+")")
        types=("VARCHAR","DATE","DATE","DATE","VARCHAR","VARCHAR")+("DOUBLE",)*len(fields)
        for start in range(0,len(codes),BATCH):
            rows,_=batch_rows(raw,kind,codes,start)
            grouped=defaultdict(list)
            for row in rows:grouped[row["ts_code"]].append(row)
            events=[(code,*event) for code,rs in grouped.items() for event in enriched_events(rs,kind,cal)]
            fd.insert_columns(db,table,types,events)
        n,u,bad=db.execute(f"SELECT count(*),count(DISTINCT(ts_code,available)),count(*) FILTER(WHERE disclosed>=available) FROM {table}").fetchone()
        require(n==u and n>0 and bad==0,"financial event grain/date")
    require(fd.source_identity(raw)==initial,"financial source changed")
    return metadata,initial

def usable_metadata(metadata):
    return {c:r for c,r in metadata.items() if isinstance(r.get("industry"),str) and r["industry"].strip() and not netnet_financial_industry(r["industry"])}

def signals_for_day(day,rows,metadata):
    # rows are already point-in-time and eligible under the provisional security gate.
    net=[];market={};financial={};eligible={};net_ready=0
    seen=set()
    for (code,price,pb,mv,amount20,momentum,bp,bd,ca,liab,assets,receiv,inv,prepay,minority,ip,idd,profit,cp,cd,cash) in rows:
        require(code not in seen,"duplicate daily observation");seen.add(code)
        if code not in metadata:continue
        eligible[code]=metadata[code]
        require(all(x is None or x<day for x in (bd,idd,cd)),"future financial disclosure")
        balance=None if bp is None or bd is None or (day-bp).days>540 else dict(total_cur_assets=ca,total_liab=liab,total_assets=assets,accounts_receiv=receiv,inventories=inv,prepayment=prepay,minority_int=minority)
        if balance is not None and ca is not None and liab is not None and price is not None and mv is not None and mv>0:
            net_ready+=1
            v=assess({"ts_code":code,"name":code,"industry":metadata[code]["industry"]},{"close":price,"pb":pb,"total_mv":mv},balance,{"n_income":profit},{"n_cashflow_act":cash},ScreenConfig())
            if v["is_candidate"]:
                net.append({"strategy_id":NET,"day":day.isoformat(),"ts_code":code,"score":v["coverage"]})
        if amount20 is not None and momentum is not None and bp is not None and bd is not None and idd is not None and cd is not None:
            market[code]=dict(price=price,momentum60=momentum,amount20_yuan=amount20)
            financial[code]=dict(report_date=bp,income_end_date=ip,cashflow_end_date=cp,ann_date=max(bd,idd,cd),balance={"total_assets":assets},income={"n_income":profit},cashflow={"n_cashflow_act":cash},quote={"pb":pb})
    try: quality,cov=calculate(day,eligible,market,financial)
    except RuntimeError: quality=[];cov={"ready":0}
    quality=[{"strategy_id":QUALITY,"day":day.isoformat(),"ts_code":r["ts_code"],"score":r["score"]} for r in quality]
    net.sort(key=lambda r:(-r["score"],r["ts_code"]))
    return net+quality,{"eligible":len(eligible),"net_ready":net_ready,"quality_ready":cov["ready"],"net_signals":len(net),"quality_signals":len(quality)}

def month_rows(db,history,current_security,days):
    # The complete session index distinguishes suspensions/missing days from 60 valid observations.
    return db.execute("""WITH raw AS (
      SELECT m.ts_code,m.trade_date,c.idx,m."close" AS price,m.pb,m.total_mv,m.amount,m.vol,
        m.limits_valid,m.suspend_event_count,m.st_normal_evidence,m.st_ann_date,
        CASE WHEN m.ohlcv_valid AND m.factor_valid AND m.vol>0 AND m.adj_factor>0
          AND m."close">0 AND m.amount>=0 THEN m."close"*m.adj_factor END AS adjusted,
        CASE WHEN m.ohlcv_valid AND m.factor_valid AND m.vol>0 AND m.adj_factor>0
          AND m."close">0 AND m.amount>=0 THEN m.amount*1000 END AS amount_valid
      FROM read_parquet(?,hive_partitioning=false) m JOIN calendar_index c USING(trade_date)
      WHERE regexp_full_match(m.ts_code,?)
    ), roll AS (
      SELECT *, lag(idx,60) OVER w AS lag_idx,lag(adjusted,60) OVER w AS lag_adjusted,
        count(adjusted) OVER (PARTITION BY ts_code ORDER BY idx ROWS BETWEEN 60 PRECEDING AND CURRENT ROW) AS valid61,
        avg(amount_valid) OVER (PARTITION BY ts_code ORDER BY idx ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) AS avg20
      FROM raw WINDOW w AS (PARTITION BY ts_code ORDER BY idx)
    ), m AS (
      SELECT r.*, CASE WHEN idx-lag_idx=60 AND valid61=61 THEN adjusted/lag_adjusted-1 END AS momentum,
        CASE WHEN idx-lag_idx=60 AND valid61=61 THEN avg20 END AS amount20
      FROM roll r JOIN read_parquet(?,hive_partitioning=false) s USING(ts_code,trade_date)
      WHERE r.trade_date IN (SELECT unnest(?::DATE[])) AND r.adjusted IS NOT NULL AND r.limits_valid
        AND r.suspend_event_count=0 AND r.st_normal_evidence AND r.st_ann_date<r.trade_date
        AND s.listing_evidence='within_snapshot_listing_dates_not_certified'
        AND s.historical_st_type='NORMAL' AND s.st_evidence='historical_merged_not_certified'
    ) SELECT m.trade_date,m.ts_code,m.price,m.pb,m.total_mv,m.amount20,m.momentum,
        b.period,b.disclosed,b.total_cur_assets,b.total_liab,b.total_assets,b.accounts_receiv,b.inventories,b.prepayment,b.minority_int,
        i.period,i.disclosed,i.n_income,f.period,f.disclosed,f.n_cashflow_act
      FROM m
      ASOF LEFT JOIN fund_balancesheet b ON m.ts_code=b.ts_code AND m.trade_date>=b.available
      ASOF LEFT JOIN fund_income i ON m.ts_code=i.ts_code AND m.trade_date>=i.available
      ASOF LEFT JOIN fund_cashflow f ON m.ts_code=f.ts_code AND m.trade_date>=f.available
      ORDER BY m.trade_date,m.ts_code""",[history,bt04.MAIN_SQL,current_security,days]).fetchall()

def load_industry(raw,path):
    doc=bt04.json_file(path)
    snapshot=raw/"stock_basic/stock_basic_snapshot.json"
    require(doc["schema"]=="fundamental-industry-snapshot-v1" and doc["formal_backtest_ready"] is False and doc["source"]=="Tushare official stock_basic" and doc["universe_sha256"]==sha256(snapshot),"industry snapshot identity")
    universe={r["ts_code"] for r in bt04.json_file(snapshot)["records"]}
    records=doc["records"]
    require(isinstance(records,dict) and set(records)<=universe,"industry universe mismatch")
    require(all(isinstance(r,dict) and r.get("list_status") in ("L","D") and (r.get("industry") is None or isinstance(r["industry"],str) and bool(r["industry"].strip())) for r in records.values()),"invalid industry records")
    return records

def build(db,raw,market,security,calendar,contract,out,industry_path):
    start,end,warmup=(date.fromisoformat(contract[k]) for k in ("start","end","warmup"))
    sessions=bt04.read_calendar(calendar,warmup,end)
    mf,sf,identities=bt04.receipts(db,market,security,sessions)
    require(identities==contract["inputs"],"historical market/security changed from accepted research")
    industry_hash=sha256(industry_path)
    industry=load_industry(raw,industry_path)
    require(usable_metadata(industry),"no usable industry metadata")
    md,financial_identity=load_financial_events(db,raw)
    for code,row in md.items():row["industry"]=industry.get(code,{}).get("industry")
    metadata=usable_metadata(md)
    require(metadata,"no usable industry metadata")
    db.execute("CREATE TEMP TABLE calendar_index(trade_date DATE,idx INTEGER)")
    db.executemany("INSERT INTO calendar_index VALUES (?,?)",[(day,i) for i,day in enumerate(sessions)])
    run_days=[d for d in sessions if start<=d<=end]
    rebalance=set(run_days[::20]);counts={};output=out/"fundamental-signals.jsonl"
    with output.open("x",encoding="utf-8") as f:
        for index,(_,month) in enumerate(bt04.expected(sessions).items()):
            days=sorted(set(month)&rebalance)
            if not days:continue
            rows=defaultdict(list)
            # 5 previous calendar partitions safely cover 61 sessions, even across holidays.
            for row in month_rows(db,mf[max(0,index-5):index+1],sf[index],days):rows[row[0]].append(row[1:])
            for day in days:
                candidates,stats=signals_for_day(day,rows[day],metadata)
                if not stats["eligible"]:print("NO_ELIGIBLE_SIGNAL_DAY",day.isoformat(),flush=True)
                counts[day.isoformat()]=stats
                for s in candidates:f.write(json.dumps(s,separators=(",",":"),allow_nan=False)+"\n")
    require(len(counts)==len(rebalance),"rebalance day coverage")
    require(sha256(industry_path)==industry_hash,"industry source changed")
    require(fd.source_identity(raw)==financial_identity,"financial source changed after signals")
    _,_,after=bt04.receipts(db,market,security,sessions);require(after==identities,"market/security changed after signals")
    totals={k:sum(s[k] for s in counts.values()) for k in ("eligible","net_ready","quality_ready","net_signals","quality_signals")}
    require(totals["net_signals"]>0 and totals["quality_signals"]>0,"no signals for a strategy")
    receipt={"schema":"fundamental-signals-v1","formal_backtest_ready":False,"status":"FUNDAMENTAL_SIGNALS_RESEARCH_ONLY",
             "start":start.isoformat(),"end":end.isoformat(),"sessions":len(run_days),"rebalance_sessions":20,"rebalance_days":len(counts),
             "signals_sha256":sha256(output),"industry_snapshot_sha256":industry_hash,"financial_sources":financial_identity,"market_security_inputs":identities,"coverage_by_day":counts,
             "totals":totals,"limitations":["current_industry_proxy_not_historical_unknown_excluded","historical_report_revision_completeness_unknown","YTD_NOT_TTM","netnet_default_price_pb_coverage_rules_missing_pb_allowed","fixed_20_session_entry_schedule","no_execution_yet"]}
    write_new(out/"fundamental-signals-manifest.json",receipt)
    return {"status":"FUNDAMENTAL_SIGNALS_RESEARCH_ONLY","formal_backtest_ready":False,"sessions":len(run_days),"rebalance_days":len(counts),"totals":totals,
            "metadata_codes":len(md),"known_industry_codes":sum(bool(r.get("industry")) for r in md.values()),"usable_industry_codes":len(metadata),"empty_eligible_dates":sum(s["eligible"]==0 for s in counts.values()),"industry_snapshot_sha256":industry_hash,"empty_quality_dates":sum(s["quality_ready"]==0 for s in counts.values()),
            "empty_net_dates":sum(s["net_ready"]==0 for s in counts.values()),"signals_sha256":sha256(output),"manifest_sha256":sha256(out/"fundamental-signals-manifest.json")}
