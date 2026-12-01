"""FIN24-B: stage immutable research versions, explicitly switch shadow pointer.

Uses psql with a dedicated FIN24_DB_URL, never website writer/reader credentials
implicitly. No existing production table is modified.
"""
import argparse
from collections import Counter
import csv
from datetime import date
from decimal import Decimal
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit,unquote,parse_qsl
try:
    from .fin21_latest import METRICS, APIS, CODE_PATTERN
    from .fin24_financial_reader import MARKET_FIELDS, SCHEMA, json_number
except ImportError:
    from fin21_latest import METRICS, APIS, CODE_PATTERN
    from fin24_financial_reader import MARKET_FIELDS, SCHEMA, json_number

SHA = re.compile("[0-9a-f]{64}")
LISTED = "reported_listed_not_tradability_certified"
DELISTED = "delist_date_on_or_before_cutoff"
SCOPES = {"both_codes","fin21_only_code","website_only_code"}
HINTS = {LISTED,DELISTED,"invalid_stock_basic_dates","no_stock_basic_evidence",
    "conflicting_stock_basic_evidence","incomplete_or_conflicting_dates",
    "list_date_after_cutoff","reported_delisted_date_unconfirmed",
    "reported_paused_not_daily_suspension_evidence","unknown_list_status"}

def require(ok, message):
    if not ok:
        raise ValueError(message)

def sha(data):
    return hashlib.sha256(data).hexdigest()

def pinned(path, approval):
    require(isinstance(approval,str) and SHA.fullmatch(approval),"invalid approval")
    require(not path.is_symlink() and path.is_file(),"invalid input file")
    b=path.read_bytes()
    require(sha(b)==approval,"input hash mismatch: "+path.name)
    return b

def unique_pairs(pairs):
    d={}
    for k,v in pairs:
        require(k not in d,"duplicate JSON key")
        d[k]=v
    return d

def decode(b):
    def reject(s):
        raise ValueError("nonfinite JSON number")
    return json.loads(b,object_pairs_hook=unique_pairs,parse_constant=reject)

def canonical(obj):
    return json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False,ensure_ascii=False)

def iso(s):
    require(isinstance(s,str) and date.fromisoformat(s).isoformat()==s,"invalid ISO date")
    return s

def compact(s):
    if s is None:
        return
    require(isinstance(s,str) and re.fullmatch("[0-9]{8}",s),"invalid compact date")
    iso(s[:4]+"-"+s[4:6]+"-"+s[6:])

def text(v):
    return isinstance(v,str) and bool(v)

def nullable_text(v):
    return v is None or isinstance(v,str)

def count(v):
    return type(v) is int and 0<=v<=2**53-1

def numeric(v):
    json_number(v)

def validate_row(r,day):
    require(isinstance(r,dict) and re.fullmatch(CODE_PATTERN,r["code"]),"invalid row code")
    compact(r["period"])
    require(nullable_text(r["company_type"]) and text(r["selection_status"]),"invalid selection")
    require(set(r["metrics"])==set(METRICS),"metric grid mismatch")
    for m in r["metrics"].values():
        require(text(m["status"]) and nullable_text(m["unit"]) and
            ((m["status"]=="ok")==(m["value"] is not None)),"metric status/value mismatch")
        numeric(m["value"])
    require(set(r["statements"])==set(APIS),"statement grid mismatch")
    for s in r["statements"].values():
        require(text(s["status"]) and nullable_text(s["group_id"]),"statement metadata")
        compact(s["candidate_date"])
    m=r["market"]
    require(m["date"]==day and text(m["status"]) and type(m["has_price"]) is bool
        and type(m["has_daily_basic"]) is bool,"market identity mismatch")
    for k in MARKET_FIELDS:
        numeric(m[k])
    q=r["quality"]
    require(set(q)=={"checks","outside_tolerance","within_tolerance","unavailable"}
        and all(count(v) for v in q.values())
        and q["checks"]==q["outside_tolerance"]+q["within_tolerance"]+q["unavailable"],"quality counts")

def read_csv(path,info):
    b=pinned(path,info["sha256"])
    require(len(b)==info["bytes"],"CSV size mismatch")
    reader=csv.DictReader(io.StringIO(b.decode("utf-8"),newline=""))
    require(reader.fieldnames and len(set(reader.fieldnames))==len(reader.fieldnames),"invalid CSV header")
    rows={}
    for r in reader:
        require(None not in r and all(v is not None for v in r.values()),"malformed CSV row")
        c=r["code"]
        require(re.fullmatch(CODE_PATTERN,c) and c not in rows,"duplicate or invalid CSV code")
        rows[c]=r
    return rows

def flag(s):
    require(s in ("True","False"),"invalid diagnostic boolean")
    return s=="True"

def prepare(reader, financial_sha, source_sha, diagnostics, diagnostics_sha, h_sha):
    b=pinned(reader/"financial.json",financial_sha)
    d=decode(b)
    m=decode((reader/"manifest.json").read_bytes())
    require(d["schema"]==m["schema"]==SCHEMA and
        d["fin21_manifest_sha256"]==m["source_manifest_sha256"]==source_sha
        and SHA.fullmatch(source_sha) and d["production_published"] is False
        and m["production_published"] is False and d["pit_certified"] is False
        and m["files"]["financial.json"]=={"bytes":len(b),"sha256":financial_sha},"FIN24-A identity mismatch")
    require(iso(d["market_date"])<=iso(d["asof"]) and text(d["formula_version"]),"invalid snapshot identity")
    require(count(d["codes"]) and d["codes"]>0 and d["codes"]==m["codes"]==len(d["rows"]),"code count mismatch")
    report=decode(pinned(diagnostics/"report.json",diagnostics_sha))
    require(report["state"]=="fin21_h2_h3_diagnostics" and report["fin21_manifest_sha256"]==source_sha
        and report["h_report_sha256"]==h_sha and SHA.fullmatch(h_sha)
        and report["production_published"] is False and report["pit_certified"] is False
        and report["listing_certified"] is False,"diagnostic identity mismatch")
    coverage=read_csv(diagnostics/"coverage.csv",report["files"]["coverage.csv"])
    pe=read_csv(diagnostics/"pe_ttm.csv",report["files"]["pe_ttm.csv"])
    require(set(coverage)==set(pe) and len(coverage)==report["codes"],"diagnostic universe mismatch")
    require(Counter(r["scope"] for r in coverage.values())==report["scope_counts"],"scope counts mismatch")
    require(Counter(r["diagnostic_hint"] for r in pe.values())==report["pe_diagnostic_counts"],"PE counts mismatch")
    codes=set(); rows=[]; stats=Counter({k:0 for k in ("legacy_income_missing","legacy_cashflow_missing","legacy_both_missing",
        "legacy_both_missing_all_four_metrics_available","legacy_pe_missing","legacy_pe_missing_provider_available",
        "positive_profit_provider_pe_missing","delisted_evidence","current_listed_evidence","fin21_only")})
    for r in d["rows"]:
        validate_row(r,d["market_date"])
        c=r["code"]
        require(c not in codes and c in coverage,"missing or duplicate code")
        codes.add(c)
        v=coverage[c]; p=pe[c]
        hint=v["listing_hint"]; scope=v["scope"]
        require(hint in HINTS and scope in SCOPES-{"website_only_code"},"invalid listing evidence")
        listed=v["list_date"] or None; delisted=v["delist_date"] or None
        if listed: iso(listed)
        if delisted: iso(delisted)
        require(hint!=DELISTED or (delisted and delisted<=d["asof"]),"invalid delist hint")
        require(hint!=LISTED or (listed and listed<=d["asof"] and v["list_status"]=="L"
            and (not delisted or delisted>d["asof"])),"invalid listed hint")
        ids=decode(v["stock_basic_version_ids"])
        require(isinstance(ids,list) and all(count(x) for x in ids) and len(set(ids))==len(ids),"invalid listing version IDs")
        require((v["fin21_period"] or None)==r["period"] and v["selection_status"]==r["selection_status"],"diagnostic period mismatch")
        for field,key in (("income_fin21_status","income"),("cashflow_fin21_status","cashflow"),("balance_fin21_status","balancesheet")):
            require(v[field]==r["statements"][key]["status"],"statement diagnostic mismatch")
        for field,key in (("revenue_status","revenue_ytd"),("net_profit_status","net_profit_ytd"),
                          ("parent_profit_status","parent_profit_ytd"),("operating_cashflow_status","operating_cashflow_ytd")):
            require(v[field]==r["metrics"][key]["status"],"metric diagnostic mismatch")
        inc=flag(v["income_website_missing"]); cash=flag(v["cashflow_website_missing"])
        if inc: stats["legacy_income_missing"]+=1
        if cash: stats["legacy_cashflow_missing"]+=1
        if inc and cash:
            stats["legacy_both_missing"]+=1
            for k in ("revenue_ytd","net_profit_ytd","parent_profit_ytd","operating_cashflow_ytd"):
                stats["legacy_both_missing_available_"+k]+=int(r["metrics"][k]["status"]=="ok")
            if all(r["metrics"][k]["status"]=="ok" for k in
                   ("revenue_ytd","net_profit_ytd","parent_profit_ytd","operating_cashflow_ytd")):
                stats["legacy_both_missing_all_four_metrics_available"]+=1
        if p["reconciliation_status"]=="website_value_missing":
            stats["legacy_pe_missing"]+=1
            fv=r["market"]["provider_pe_ttm"]
            require(fv is not None and p["fin21_provider_pe"] and
                Decimal(str(fv))==Decimal(p["fin21_provider_pe"]),"provider PE evidence mismatch")
            stats["legacy_pe_missing_provider_available"]+=1
        if p["diagnostic_hint"]=="provider_pe_missing_positive_fin21_ttm_profit":
            stats["positive_profit_provider_pe_missing"]+=1
        if hint==DELISTED: stats["delisted_evidence"]+=1
        if hint==LISTED and scope=="both_codes": stats["current_listed_evidence"]+=1
        if scope=="fin21_only_code": stats["fin21_only"]+=1
        security={"scope":scope,"listing_hint":hint,"list_status":v["list_status"] or None,
                  "list_date":listed,"delist_date":delisted,"stock_basic_version_ids":sorted(ids),
                  "listing_certified":False}
        payload={**r,"security":security}
        rows.append((c,sha(canonical(payload).encode()),payload))
    require(codes=={c for c,r in coverage.items() if r["scope"]!="website_only_code"},"FIN24-A universe mismatch")
    require(stats["legacy_income_missing"]==report["website_income_missing_codes"] and
        stats["legacy_cashflow_missing"]==report["website_cashflow_missing_codes"] and
        stats["legacy_both_missing"]==report["website_both_reports_missing_codes"] and
        stats["legacy_pe_missing"]==report["pe_diagnostic_counts"].get("website_export_missing_provider_pe",0),
        "missing counts mismatch")
    identity={"source_sha":source_sha,"financial_sha":financial_sha,"diagnostics_sha":diagnostics_sha,
        "h_report_sha":h_sha,"asof":d["asof"],"market_date":d["market_date"],"formula_version":d["formula_version"],
        "codes":d["codes"],"scope_counts":report["scope_counts"],"review_counts":dict(sorted(stats.items())),
        "pit_certified":False,"production_published":False,"listing_certified":False}
    snapshot_id=sha(canonical(identity).encode())
    return {"snapshot_id":snapshot_id,**identity},sorted(rows)

def copy_csv(rows):
    out=io.StringIO(newline="")
    w=csv.writer(out,lineterminator="\n")
    w.writerows(rows)
    return out.getvalue()+"\\.\n"

BEGIN="""BEGIN;
SET LOCAL search_path=pg_catalog,pg_temp;
SET LOCAL statement_timeout='180s';
SET LOCAL lock_timeout='10s';
SELECT pg_advisory_xact_lock(240024,1) AS locked \\gset
"""
STAGE_SQL="""
DO $body$
DECLARE s jsonb; sid text; n integer;
BEGIN
 SELECT metadata INTO STRICT s FROM pg_temp.incoming_identity;
 sid:=s->>'snapshot_id'; n:=(s->>'codes')::integer;
 IF (SELECT count(*) FROM pg_temp.incoming_rows)<>n THEN RAISE EXCEPTION 'input count mismatch'; END IF;
 INSERT INTO fin24_research.snapshots(snapshot_id,source_sha,financial_sha,diagnostics_sha,asof,market_date,formula_version,codes,metadata)
 VALUES(sid,s->>'source_sha',s->>'financial_sha',s->>'diagnostics_sha',(s->>'asof')::date,
   (s->>'market_date')::date,s->>'formula_version',n,s)
 ON CONFLICT(snapshot_id) DO NOTHING;
 IF NOT EXISTS(SELECT 1 FROM fin24_research.snapshots x WHERE x.snapshot_id=sid AND x.metadata=s)
 THEN RAISE EXCEPTION 'snapshot identity collision'; END IF;
 INSERT INTO fin24_research.row_versions(code,row_sha,payload)
 SELECT code,row_sha,payload FROM pg_temp.incoming_rows ON CONFLICT(code,row_sha) DO NOTHING;
 IF EXISTS(SELECT 1 FROM pg_temp.incoming_rows i LEFT JOIN fin24_research.row_versions v USING(code,row_sha)
           WHERE v.payload IS DISTINCT FROM i.payload)
 THEN RAISE EXCEPTION 'row version mismatch'; END IF;
 INSERT INTO fin24_research.snapshot_members(snapshot_id,code,row_sha)
 SELECT sid,code,row_sha FROM pg_temp.incoming_rows ON CONFLICT(snapshot_id,code) DO NOTHING;
 IF EXISTS(SELECT 1 FROM pg_temp.incoming_rows i LEFT JOIN fin24_research.snapshot_members m
      ON m.snapshot_id=sid AND m.code=i.code WHERE m.row_sha IS DISTINCT FROM i.row_sha)
    OR (SELECT count(*) FROM fin24_research.snapshot_members m WHERE m.snapshot_id=sid)<>n
 THEN RAISE EXCEPTION 'snapshot membership mismatch'; END IF;
END $body$;
SELECT jsonb_build_object('action','stage','snapshot_id',i.metadata->>'snapshot_id',
 'codes',(i.metadata->>'codes')::integer,'new_row_versions',
 (SELECT count(*) FROM pg_temp.incoming_rows r LEFT JOIN pg_temp.preexisting p USING(code,row_sha) WHERE p.code IS NULL),
 'reused_row_versions',(SELECT count(*) FROM pg_temp.preexisting),
 'active_shadow_snapshot',(SELECT snapshot_id FROM fin24_research.shadow_pointer WHERE singleton),
 'production_published',false)
FROM pg_temp.incoming_identity i;
COMMIT;
"""

def stage_sql(meta,rows):
    return BEGIN+"""CREATE TEMP TABLE incoming_identity(metadata jsonb NOT NULL);
CREATE TEMP TABLE incoming_rows(code text PRIMARY KEY,row_sha text NOT NULL,payload jsonb NOT NULL);
COPY pg_temp.incoming_identity FROM STDIN WITH (FORMAT csv);
"""+copy_csv([(canonical(meta),)])+"""COPY pg_temp.incoming_rows FROM STDIN WITH (FORMAT csv);
"""+copy_csv((c,h,canonical(p)) for c,h,p in rows)+"""
CREATE TEMP TABLE preexisting AS SELECT i.code,i.row_sha
FROM pg_temp.incoming_rows i JOIN fin24_research.row_versions v USING(code,row_sha);
"""+STAGE_SQL

def switch_sql(target,expected,reason):
    require(SHA.fullmatch(target) and (expected=="none" or SHA.fullmatch(expected)),"invalid pointer identity")
    require(reason in ("activate","rollback"),"invalid switch reason")
    # Only fixed, validated SHA strings enter SQL.
    old="NULL" if expected=="none" else "'"+expected+"'"
    return BEGIN+f"""
DO $body$
DECLARE old_id text; target_id text:='{target}'; expected_id text:={old};
BEGIN
 SELECT snapshot_id INTO STRICT old_id FROM fin24_research.shadow_pointer WHERE singleton FOR UPDATE;
 IF old_id IS DISTINCT FROM expected_id THEN RAISE EXCEPTION 'shadow pointer compare-and-swap failed'; END IF;
 IF NOT EXISTS(SELECT 1 FROM fin24_research.snapshots s WHERE s.snapshot_id=target_id
   AND s.codes=(SELECT count(*) FROM fin24_research.snapshot_members m WHERE m.snapshot_id=target_id))
 THEN RAISE EXCEPTION 'target snapshot unavailable or incomplete'; END IF;
 IF old_id IS DISTINCT FROM target_id AND '{reason}'='rollback' AND NOT EXISTS(
    SELECT 1 FROM fin24_research.shadow_events e WHERE e.to_snapshot=target_id)
 THEN RAISE EXCEPTION 'rollback target was never active'; END IF;
 IF old_id IS DISTINCT FROM target_id THEN
   UPDATE fin24_research.shadow_pointer SET snapshot_id=target_id WHERE singleton;
   INSERT INTO fin24_research.shadow_events(from_snapshot,to_snapshot,reason) VALUES(old_id,target_id,'{reason}');
 END IF;
END $body$;
SELECT jsonb_build_object('action','{reason}','active_shadow_snapshot',snapshot_id,'production_published',false)
FROM fin24_research.shadow_pointer WHERE singleton;
COMMIT;
"""

def execute(sql):
    url=os.environ.get("FIN24_DB_URL")
    require(url and url.startswith(("postgresql://","postgres://")),"dedicated FIN24_DB_URL required")
    # No password in command line or logs; do not inherit PG* connection settings.
    env={k:v for k,v in os.environ.items() if not k.startswith("PG") and k!="FIN24_DB_URL"}
    u=urlsplit(url)
    require(u.hostname and u.username and u.path.startswith("/") and len(u.path)>1
        and not u.fragment,"invalid dedicated PostgreSQL URL")
    opts=dict(parse_qsl(u.query,strict_parsing=True))
    require(set(opts)<={"sslmode"} and opts.get("sslmode","prefer") in
        {"disable","allow","prefer","require","verify-ca","verify-full"},"unsupported PostgreSQL URL options")
    env.update(PGHOST=u.hostname,PGPORT=str(u.port or 5432),PGUSER=unquote(u.username),
        PGPASSWORD=unquote(u.password or ""),PGDATABASE=unquote(u.path[1:]),
        PGCONNECT_TIMEOUT="10",PGAPPNAME="fin24-shadow-sync",
        PGSSLMODE=opts.get("sslmode","prefer"),PGPASSFILE="/dev/null")
    p=subprocess.run(["psql","-X","-w","-qAt","-v","ON_ERROR_STOP=1"],input=sql,text=True,
        stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env)
    if p.returncode:
        # Database messages may contain row contents; don't print them into shared logs.
        raise RuntimeError("FIN24 PostgreSQL transaction failed (psql exit "+str(p.returncode)+")")
    return p.stdout.strip()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="action",required=True)
    p=sub.add_parser("stage")
    p.add_argument("--reader",type=Path,required=True)
    p.add_argument("--diagnostics",type=Path,required=True)
    for k in ("financial-sha","source-sha","diagnostics-sha","h-sha"):
        p.add_argument("--"+k,required=True)
    p.add_argument("--execute",action="store_true",help="explicitly write isolated schema; default offline preview")
    p=sub.add_parser("switch")
    p.add_argument("--target",required=True)
    p.add_argument("--expected-current",required=True)
    p.add_argument("--reason",choices=("activate","rollback"),required=True)
    p.add_argument("--execute",action="store_true",required=True)
    args=parser.parse_args()
    if args.action=="stage":
        meta,rows=prepare(args.reader,args.financial_sha,args.source_sha,args.diagnostics,args.diagnostics_sha,args.h_sha)
        print(json.dumps(meta,indent=2),flush=True)
        if args.execute:
            print(execute(stage_sql(meta,rows)),flush=True)
    else:
        print(execute(switch_sql(args.target,args.expected_current,args.reason)),flush=True)

if __name__=="__main__":
    main()
