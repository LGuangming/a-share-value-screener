"""D7: lab-only display snapshot staging, same-day comparison and CAS switch.

No legacy writes; no production connections. The older FIN24-B pointer remains
independent. The first release is display-only, never strategy recalculation.
"""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
try:
    from . import fin24_lab as lab
    from . import fin24_postgres_sync as s
    from . import fin24_split_storage_proof as proof
except ImportError:
    import fin24_lab as lab
    import fin24_postgres_sync as s
    import fin24_split_storage_proof as proof

def initialize():
    schema=Path(__file__).resolve().parents[1]/"database/fin24-display-schema.sql"
    s.execute(lab.guarded(schema.read_text()+"""
GRANT USAGE ON SCHEMA fin24_display TO fin24_reader;
GRANT SELECT ON fin24_display.display_rows,fin24_display.display_current_listed TO fin24_reader;
"""))
    return {"status":"ISOLATED_SCHEMA_READY","production_published":False}

def inputs(a):
    meta,rows=s.prepare(a.reader,a.financial_sha,a.source_sha,a.diagnostics,a.diagnostics_sha,a.h_sha)
    base={c:p for c,_,p in rows}
    with tempfile.TemporaryDirectory(prefix="fin24-display-") as d:
        output=Path(d)/"proof"
        report=proof.build(a.reader,a.financial_sha,a.preview,a.preview_sha,output)
        with closing(sqlite3.connect((output/"split.sqlite3").as_uri()+"?mode=ro",uri=True)) as db:
            for sid,day in zip(report["snapshot_ids"],report["market_dates"]):
                out=[]
                for code,fp,mp in db.execute("SELECT code,finance_payload,market_payload FROM snapshot_rows WHERE snapshot_id=? ORDER BY code",(sid,)):
                    raw=base[code]
                    finance=s.decode(fp)
                    s.require(finance=={k:v for k,v in raw.items() if k not in ("market","security")},"proof finance mismatch")
                    payload={**finance,"security":raw["security"],"market":s.decode(mp)}
                    s.validate_row(payload,day)
                    if day==meta["market_date"]:s.require(payload==raw,"old row mismatch")
                    out.append((code,s.sha(s.canonical(payload).encode()),payload))
                s.require(len(out)==len(base) and {c for c,_,_ in out}==set(base),"display code grid")
                info={"schema":"fin24-display-v1","source_sha":meta["source_sha"],"asof":meta["asof"],
                    "market_date":day,"formula_version":meta["formula_version"],"codes":len(out),
                    "base_snapshot":meta["snapshot_id"],"base_financial_sha":a.financial_sha,
                    "diagnostics_sha":a.diagnostics_sha,"market_source_sha":a.financial_sha if day==meta["market_date"] else a.preview_sha,
                    "security_evidence_asof":meta["asof"],"listing_certified":False,"financial_freshness_certified":False,
                    "production_published":False,"pit_certified":False}
                info["snapshot_id"]=s.sha(s.canonical(info).encode())
                yield info,out

def stage_sql(meta,rows):
    data=[]
    for code,_,p in rows:
        f={k:v for k,v in p.items() if k!="market"};m=p["market"]
        fh=s.sha(s.canonical(f).encode());mh=s.sha(s.canonical(m).encode())
        data.append((code,fh,mh,s.canonical(f),s.canonical(m)))
    return s.BEGIN+lab.GUARD+"""CREATE TEMP TABLE incoming_display_meta(metadata jsonb);
CREATE TEMP TABLE incoming_display(code text PRIMARY KEY,finance_sha text,market_sha text,finance jsonb,market jsonb);
COPY pg_temp.incoming_display_meta FROM STDIN WITH (FORMAT csv);
"""+s.copy_csv([(s.canonical(meta),)])+"""COPY pg_temp.incoming_display FROM STDIN WITH (FORMAT csv);
"""+s.copy_csv(data)+"""
CREATE TEMP TABLE reuse_fin AS SELECT i.code FROM pg_temp.incoming_display i JOIN fin24_display.finance_versions f USING(code,finance_sha);
CREATE TEMP TABLE reuse_market AS SELECT i.code FROM pg_temp.incoming_display i JOIN fin24_display.market_versions m USING(code,market_sha);
DO $stage$
DECLARE j jsonb; sid text; n integer;
BEGIN
 SELECT metadata INTO STRICT j FROM pg_temp.incoming_display_meta;
 sid:=j->>'snapshot_id'; n:=(j->>'codes')::integer;
 IF n<>(SELECT count(*) FROM pg_temp.incoming_display) OR EXISTS(
 SELECT 1 FROM pg_temp.incoming_display WHERE finance->>'code' IS DISTINCT FROM code OR market->>'date' IS DISTINCT FROM j->>'market_date')
 THEN RAISE EXCEPTION 'display input grain/date'; END IF;
 INSERT INTO fin24_display.snapshots(snapshot_id,source_sha,asof,market_date,formula_version,codes,metadata)
 VALUES(sid,j->>'source_sha',(j->>'asof')::date,(j->>'market_date')::date,j->>'formula_version',n,j) ON CONFLICT DO NOTHING;
 IF NOT EXISTS(SELECT 1 FROM fin24_display.snapshots x WHERE x.snapshot_id=sid AND x.metadata=j)
 THEN RAISE EXCEPTION 'display identity collision'; END IF;
 INSERT INTO fin24_display.finance_versions SELECT code,finance_sha,finance FROM pg_temp.incoming_display ON CONFLICT DO NOTHING;
 INSERT INTO fin24_display.market_versions SELECT code,market_sha,market FROM pg_temp.incoming_display ON CONFLICT DO NOTHING;
 IF EXISTS(SELECT 1 FROM pg_temp.incoming_display i JOIN fin24_display.finance_versions f USING(code,finance_sha) JOIN fin24_display.market_versions m USING(code,market_sha)
 WHERE f.payload IS DISTINCT FROM i.finance OR m.payload IS DISTINCT FROM i.market)
 THEN RAISE EXCEPTION 'display version collision'; END IF;
 INSERT INTO fin24_display.members SELECT sid,code,finance_sha,market_sha FROM pg_temp.incoming_display ON CONFLICT DO NOTHING;
 IF n<>(SELECT count(*) FROM fin24_display.members WHERE snapshot_id=sid) OR EXISTS(
 SELECT 1 FROM pg_temp.incoming_display i LEFT JOIN fin24_display.members m ON m.snapshot_id=sid AND m.code=i.code
 WHERE m.finance_sha IS DISTINCT FROM i.finance_sha OR m.market_sha IS DISTINCT FROM i.market_sha)
 THEN RAISE EXCEPTION 'display membership mismatch'; END IF;
END $stage$;
SELECT jsonb_build_object('snapshot_id',metadata->>'snapshot_id','market_date',metadata->>'market_date',
 'codes',(metadata->>'codes')::integer,'finance_reused',(SELECT count(*) FROM pg_temp.reuse_fin),
 'market_reused',(SELECT count(*) FROM pg_temp.reuse_market),'production_published',false)
FROM pg_temp.incoming_display_meta;
COMMIT;
"""

def verify(meta,rows,active=False):
    sid=meta["snapshot_id"];s.require(s.SHA.fullmatch(sid),"snapshot identity")
    query=("SELECT jsonb_build_object('code',code,'payload',payload,'snapshot_id',snapshot_id) FROM fin24_display.display_rows ORDER BY code;" if active else
        "SELECT jsonb_build_object('code',m.code,'payload',f.payload||jsonb_build_object('market',v.payload),'snapshot_id',m.snapshot_id) FROM fin24_display.members m JOIN fin24_display.finance_versions f USING(code,finance_sha) JOIN fin24_display.market_versions v USING(code,market_sha) WHERE m.snapshot_id='"+sid+"' ORDER BY m.code;")
    actual={}
    for line in s.execute(lab.guarded(query)).splitlines():
        r=s.decode(line);s.require(r["snapshot_id"]==sid and r["code"] not in actual,"mixed display snapshot")
        actual[r["code"]]=r["payload"]
    s.require(actual=={c:p for c,_,p in rows},"display payload mismatch")
    return len(actual)

def compare(meta,rows):
    result=lab.compare_legacy(meta,rows,Path(__file__).with_name("fin21_website_export.sql"))
    # Do not carry previous listing coverage into a changed current website universe.
    expected=sorted(c for c,_,p in rows if p["security"]["scope"]=="both_codes")
    actual=s.execute(lab.guarded("SELECT ts_code FROM public.stocks ORDER BY ts_code;")).splitlines()
    result["same_legacy_code_grid"]=actual==expected
    cutoff=s.iso(meta["asof"])
    result["legacy_reports_disclosed_after_financial_cutoff"]=int(s.execute(lab.guarded(
        "SELECT count(*) FROM public.financial_reports WHERE report_type=\'1\' AND disclosed_at>\'"+cutoff+"\'::date;")))
    result["comparison_pass"]=result["comparison_pass"] and result["same_legacy_code_grid"] and not result["counts"].get("website_ambiguous_latest",0) and result["legacy_reports_disclosed_after_financial_cutoff"]==0
    return result

def switch_sql(meta,expected,reason,capture_sha=None):
    sid=meta["snapshot_id"]
    s.iso(meta["market_date"])
    s.require(s.SHA.fullmatch(sid) and (expected=="none" or s.SHA.fullmatch(expected)),"invalid pointer identity")
    s.require(reason in ("activate","rollback"),"invalid switch reason")
    if reason=="activate":s.require(s.SHA.fullmatch(capture_sha or ""),"same-day comparison capture required")
    old="NULL" if expected=="none" else "'"+expected+"'"
    gate="" if reason=="rollback" else f"""
 IF NOT EXISTS(SELECT 1 FROM fin24_lab.identity WHERE singleton AND legacy_capture->>'capture_sha'='{capture_sha}'
   AND legacy_capture->>'scan_date'='{meta["market_date"]}') THEN RAISE EXCEPTION 'legacy capture changed'; END IF;
 IF EXISTS(SELECT 1 FROM fin24_display.snapshots WHERE snapshot_id=old_id AND
  (market_date>(SELECT market_date FROM fin24_display.snapshots WHERE snapshot_id='{sid}') OR
   asof>(SELECT asof FROM fin24_display.snapshots WHERE snapshot_id='{sid}'))) THEN RAISE EXCEPTION 'date moved backward'; END IF;
"""
    return lab.guarded(f"""
DO $switch$
DECLARE old_id text; n integer;
BEGIN
 SELECT snapshot_id INTO STRICT old_id FROM fin24_display.pointer WHERE singleton FOR UPDATE;
 IF old_id IS DISTINCT FROM {old} THEN RAISE EXCEPTION 'display compare-and-swap failed'; END IF;
 SELECT codes INTO STRICT n FROM fin24_display.snapshots WHERE snapshot_id='{sid}';
 IF n<>(SELECT count(*) FROM fin24_display.members WHERE snapshot_id='{sid}') THEN RAISE EXCEPTION 'incomplete snapshot'; END IF;
 {gate}
 IF '{reason}'='rollback' AND NOT EXISTS(SELECT 1 FROM fin24_display.events WHERE to_snapshot='{sid}')
 THEN RAISE EXCEPTION 'never active rollback target'; END IF;
 IF old_id IS DISTINCT FROM '{sid}' THEN
 UPDATE fin24_display.pointer SET snapshot_id='{sid}' WHERE singleton;
 INSERT INTO fin24_display.events(from_snapshot,to_snapshot,reason) VALUES(old_id,'{sid}','{reason}');
 END IF;
END $switch$;
SELECT jsonb_build_object('active_display_snapshot',snapshot_id,'action','{reason}','production_published',false) FROM fin24_display.pointer WHERE singleton;
""")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("init","stage","activate","rollback"))
    for k in ("reader","diagnostics","preview"):p.add_argument("--"+k,type=Path)
    for k in ("financial-sha","source-sha","diagnostics-sha","h-sha","preview-sha","target","expected-current"):p.add_argument("--"+k)
    p.add_argument("--execute",action="store_true",required=True)
    a=p.parse_args()
    if a.action=="init":print(json.dumps(initialize(),indent=2));return
    s.require(all(getattr(a,k) for k in ("reader","diagnostics","preview","financial_sha","source_sha","diagnostics_sha","h_sha","preview_sha")),"pinned inputs required")
    for meta,rows in inputs(a):
        if a.action=="stage":
            result=s.decode(s.execute(stage_sql(meta,rows)));result["verified_codes"]=verify(meta,rows)
            print(json.dumps(result,indent=2));continue
        if a.target!=meta["snapshot_id"]:continue
        verify(meta,rows)
        comparison=compare(meta,rows) if a.action=="activate" else None
        if comparison is not None:
            print(json.dumps(comparison,indent=2))
            s.require(comparison["comparison_pass"],"same-day display comparison failed")
        result=s.decode(s.execute(switch_sql(meta,a.expected_current,a.action,comparison["capture"]["capture_sha"] if comparison else None)))
        result["verified_codes"]=verify(meta,rows,True)
        print(json.dumps(result,indent=2));return
    if a.action!="stage":raise ValueError("unknown approved target")
if __name__=="__main__":main()
