"""FIN24-D: pinned legacy capture import, exact shadow parity and approved update inbox.

No production connection. All database actions require an isolated database marker
and dedicated owner identity. The web reader role cannot run these operations.
"""
import argparse
from collections import Counter
import csv
from datetime import date
import io
import json
from pathlib import Path
import re
import time
try:
    from . import fin24_postgres_sync as s
    from . import fin21_website_reconcile as h
except ImportError:
    import fin24_postgres_sync as s
    import fin21_website_reconcile as h

TABLES={
 "stocks":("ts_code","name","industry","market","list_date","is_st","updated_at"),
 "daily_prices":("ts_code","trade_date","close","pb","turnover_rate","market_cap_yuan","raw"),
 "price_history":("ts_code","trade_date","close"),
 "financial_reports":("ts_code","kind","end_date","disclosed_at","report_type","metrics","raw","ingested_at"),
 "job_runs":("run_id","job_type","trade_date","started_at","finished_at","status","metrics","error_text"),
 "screen_results":("trade_date","ts_code","run_id","strategy","price","pb","market_cap_yuan","ncav_yuan","ncav_coverage",
 "stress_ncav_yuan","stress_coverage","liability_ratio","report_date","disclosed_at","operating_cf_yuan","net_profit_yuan",
 "is_candidate","status","signal","flags","assessment","created_at")}
KEYS={"stocks":("ts_code",),"daily_prices":("ts_code","trade_date"),"price_history":("ts_code","trade_date"),
 "financial_reports":("ts_code","kind","end_date","disclosed_at","report_type"),"job_runs":("run_id",),
 "screen_results":("trade_date","ts_code","strategy")}
GUARD="""DO $guard$
BEGIN
 IF current_database()<>'ashare_test' OR current_user<>'fin24_owner' OR
 NOT EXISTS(SELECT 1 FROM fin24_lab.identity WHERE singleton AND purpose='fin24-shadow-isolated-v1')
 THEN RAISE EXCEPTION 'not an approved isolated FIN24 lab'; END IF;
END $guard$;
"""
def require(ok,msg): s.require(ok,msg)

def read_capture(path,approval):
    b=s.pinned(path,approval)
    require(len(b)<=256*1024*1024,"capture exceeds 256 MiB safety bound")
    rows={t:[] for t in TABLES}; seen={t:set() for t in TABLES}; meta=None
    for line in b.splitlines():
        r=s.decode(line)
        require(set(r)=={"table","row"} and isinstance(r["row"],dict),"invalid capture row")
        t,p=r["table"],r["row"]
        if t=="capture":
            require(meta is None and p["schema"]=="fin24-d-legacy-v1","capture identity")
            require(p["scan_date"] is not None,"no published scan date")
            s.iso(p["scan_date"]);meta=p;continue
        require(t in TABLES and set(p)==set(TABLES[t]),"unexpected capture schema")
        k=tuple(p[c] for c in KEYS[t])
        require(k not in seen[t] and all(x is not None for x in k),"duplicate capture key")
        seen[t].add(k);rows[t].append((p,line.decode('utf-8')))
    require(meta is not None and rows["stocks"] and rows["job_runs"] and rows["screen_results"],"incomplete legacy capture")
    codes={r["ts_code"] for r,_ in rows["stocks"]}
    require(all(re.fullmatch(s.CODE_PATTERN,c) for c in codes),"non-mainboard capture")
    for t in TABLES:
        if t!="job_runs":
            require(all(r["ts_code"] in codes for r,_ in rows[t]),"capture foreign code")
    require(all(r["trade_date"]==meta["scan_date"] for r,_ in rows["screen_results"]),"mixed scan date")
    return meta,rows

def import_sql(meta,rows,approval):
    # Replace only the lab's bounded legacy clone. Shadow tables are untouched.
    sql=s.BEGIN+GUARD+"""TRUNCATE public.screen_results,public.financial_reports,public.price_history,
 public.daily_prices,public.job_runs,public.financial_fetch_log,public.stocks;
"""
    for t,cols in TABLES.items():
        names=",".join(cols)
        sql+="CREATE TEMP TABLE incoming_"+t+"(payload jsonb NOT NULL);\n"
        sql+="COPY pg_temp.incoming_"+t+" FROM STDIN WITH (FORMAT csv);\n"
        sql+=s.copy_csv((raw,) for _,raw in rows[t])
        sql+=f"INSERT INTO public.{t}({names}) SELECT "+",".join("r."+c for c in cols)+f" FROM pg_temp.incoming_{t} i CROSS JOIN LATERAL jsonb_populate_record(NULL::public.{t},i.payload->\'row\') r;\n"
    m=s.canonical({"capture_sha":approval,**meta,"counts":{t:len(v) for t,v in rows.items()}})
    sql+="CREATE TEMP TABLE incoming_capture(payload jsonb);\nCOPY pg_temp.incoming_capture FROM STDIN WITH (FORMAT csv);\n"+s.copy_csv([(m,)])
    sql+="UPDATE fin24_lab.identity SET legacy_capture=(SELECT payload FROM pg_temp.incoming_capture) WHERE singleton;\nCOMMIT;\n"
    return sql

def guarded(sql):
    return s.BEGIN+GUARD+sql+"\nCOMMIT;\n"

def verify_shadow(meta,rows):
    expected={c:p for c,_,p in rows}
    result=s.execute(guarded("SELECT jsonb_build_object('snapshot_id',snapshot_id,'code',code,'payload',payload) FROM fin24_research.shadow_rows ORDER BY code;"))
    actual={}
    for line in result.splitlines():
        r=s.decode(line)
        require(r["snapshot_id"]==meta["snapshot_id"] and r["code"] not in actual,"mixed or duplicate database row")
        actual[r["code"]]=r["payload"]
    require(set(actual)==set(expected),"shadow universe mismatch")
    # Python equality preserves null/zero distinctions from validated inputs.
    mismatches=[c for c in actual if actual[c]!=expected[c]]
    require(not mismatches,"shadow payload mismatch: "+str(len(mismatches)))
    return {"codes":len(actual),"metrics":sum(len(p["metrics"]) for p in actual.values()),
        "statements":sum(len(p["statements"]) for p in actual.values()),
        "provider_pe_available":sum(p["market"]["provider_pe_ttm"] is not None for p in actual.values()),
        "current_listed_evidence":sum(p["security"]["scope"]=="both_codes" and
            p["security"]["listing_hint"]==s.LISTED for p in actual.values())}

def compare_legacy(meta,rows,sql_path):
    # Capture metadata and fresh cloned legacy observations are distinct from original H.
    capture=s.decode(s.execute(guarded("SELECT legacy_capture FROM fin24_lab.identity WHERE singleton;")))
    require(capture and capture["schema"]=="fin24-d-legacy-v1","missing legacy capture")
    # Run the original H selection on the isolated clone. No live legacy DB connection.
    raw=s.execute(sql_path.read_text())
    reader=csv.DictReader(io.StringIO(raw))
    require(tuple(reader.fieldnames or ())==h.HEADER,"legacy observation header")
    web={}
    for r in reader:
        key=(r["code"],r["field"])
        require(key not in web and key[1] in h.FIELDS,"legacy observation key")
        web[key]=(h.iso(r["observation_date"]),h.number(r["value"]),int(r["top_count"]))
    require(web and len(web)==len({c for c,_ in web})*len(h.FIELDS),"legacy field grid")
    fin={}
    for c,_,p in rows:
        for f,(_,_,scope,_) in h.FIELDS.items():
            fin[c,f]=(h.iso(p["period"] if scope=="financial" else p["market"]["date"]),
                h.number(p["metrics"][f]["value"] if scope=="financial" else p["market"][f]))
    counts=Counter(); fields=Counter()
    diffs=[]
    for key in sorted(fin.keys()|web.keys()):
        state,delta=h.classify(fin.get(key),web.get(key),key[1])
        counts[state]+=1;fields[key[1],state]+=1
        if state=="value_difference":diffs.append({"code":key[0],"field":key[1],"difference":str(delta)})
    return {"capture":capture,"snapshot_market_date":meta["market_date"],
        "scan_date_matches":capture["scan_date"]==meta["market_date"],"cells":sum(counts.values()),
        "counts":dict(sorted(counts.items())),"by_field":[{"field":f,"status":st,"count":n} for (f,st),n in sorted(fields.items())],
        "value_differences":diffs,"comparison_pass":not diffs and capture["scan_date"]==meta["market_date"],
        "live_website_parity_certified":False}

def storage_report(keep):
    require(type(keep) is int and 2<=keep<=60,"retention keep range 2–60")
    return s.decode(s.execute(guarded(f"""
WITH ranked AS (SELECT snapshot_id,asof,market_date,staged_at,
 row_number() OVER(ORDER BY market_date DESC,asof DESC,staged_at DESC,snapshot_id) rn
 FROM fin24_research.snapshots), protected AS (
 SELECT snapshot_id FROM fin24_research.shadow_pointer WHERE snapshot_id IS NOT NULL
 UNION SELECT from_snapshot FROM fin24_research.shadow_events WHERE from_snapshot IS NOT NULL
 UNION SELECT to_snapshot FROM fin24_research.shadow_events WHERE to_snapshot IS NOT NULL
)
SELECT jsonb_build_object('keep_recent',{keep},'snapshot_count',(SELECT count(*) FROM ranked),
 'protected_count',(SELECT count(*) FROM protected),
 'prune_candidates',coalesce((SELECT jsonb_agg(snapshot_id ORDER BY rn) FROM ranked
 WHERE rn>{keep} AND snapshot_id NOT IN(SELECT snapshot_id FROM protected)),'[]'::jsonb),
 'relation_bytes',(SELECT coalesce(sum(pg_total_relation_size(c.oid)),0) FROM pg_class c
 JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='fin24_research' AND c.relkind='r'),
 'destructive_prune_enabled',false);
""")))

def prepare_from_args(a):
    return s.prepare(a.reader,a.financial_sha,a.source_sha,a.diagnostics,a.diagnostics_sha,a.h_sha)

def stage_approved(meta,rows,expected,activate=False):
    require(expected=="none" or s.SHA.fullmatch(expected),"invalid expected current")
    # A single guarded transaction with the same advisory lock as FIN24-B.
    old="NULL" if expected=="none" else "'"+expected+"'"
    prefix=GUARD+f"""
DO $gate$
DECLARE current_id text; current_day date; current_asof date;
BEGIN
 SELECT snapshot_id INTO STRICT current_id FROM fin24_research.shadow_pointer WHERE singleton FOR UPDATE;
 IF current_id IS DISTINCT FROM {old} THEN RAISE EXCEPTION 'stale approved pointer'; END IF;
 SELECT market_date,asof INTO current_day,current_asof FROM fin24_research.snapshots WHERE snapshot_id=current_id;
 IF current_day IS NOT NULL AND (current_day>'{meta["market_date"]}'::date OR current_asof>'{meta["asof"]}'::date)
 THEN RAISE EXCEPTION 'older snapshot must use explicit rollback'; END IF;
END $gate$;
"""
    # FIN24-B already verifies immutable content and membership.
    body=s.stage_sql(meta,rows).replace(s.BEGIN,s.BEGIN+prefix,1)
    if activate:
        sid=meta["snapshot_id"]
        body=body.removesuffix("COMMIT;\n")+f"""
INSERT INTO fin24_research.shadow_events(from_snapshot,to_snapshot,reason)
SELECT snapshot_id,'{sid}','activate' FROM fin24_research.shadow_pointer
WHERE singleton AND snapshot_id IS DISTINCT FROM '{sid}';
UPDATE fin24_research.shadow_pointer SET snapshot_id='{sid}' WHERE singleton;
COMMIT;
"""
    result=s.decode(s.execute(body))
    return {"stage":result,"activation_requested":activate,
        "active_after":s.execute(guarded("SELECT snapshot_id FROM fin24_research.shadow_pointer WHERE singleton;")) or None}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="command",required=True)
    c=sub.add_parser("import-legacy");c.add_argument("--capture",type=Path,required=True);c.add_argument("--sha",required=True);c.add_argument("--execute",action="store_true",required=True)
    for cmd in ("stage-approved","audit"):
        c=sub.add_parser(cmd);c.add_argument("--reader",type=Path,required=True);c.add_argument("--diagnostics",type=Path,required=True)
        for k in ("financial-sha","source-sha","diagnostics-sha","h-sha"):c.add_argument("--"+k,required=True)
        if cmd=="stage-approved":
            c.add_argument("--expected-current",required=True);c.add_argument("--activate-shadow",action="store_true");c.add_argument("--execute",action="store_true",required=True)
    c=sub.add_parser("retention");c.add_argument("--keep",type=int,default=20)
    a=p.parse_args()
    if a.command=="import-legacy":
        meta,rows=read_capture(a.capture,a.sha);s.execute(import_sql(meta,rows,a.sha))
        out={"capture":meta,"sha":a.sha,"counts":{t:len(r) for t,r in rows.items()}}
    elif a.command=="retention":out=storage_report(a.keep)
    else:
        meta,rows=prepare_from_args(a)
        if a.command=="stage-approved":out=stage_approved(meta,rows,a.expected_current,a.activate_shadow)
        else:
            t=time.perf_counter()
            out={"shadow_exact_parity":verify_shadow(meta,rows),"legacy_comparison":compare_legacy(meta,rows,Path(__file__).with_name("fin21_website_export.sql")),
                "elapsed_seconds":round(time.perf_counter()-t,3),"snapshot_id":meta["snapshot_id"],"production_published":False}
    print(json.dumps(out,indent=2))
if __name__=="__main__": main()
