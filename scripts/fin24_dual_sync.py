"""FIN24-D7A: stage a reviewed two-session proof in the isolated PostgreSQL lab.

No production connection. Old shadow reader and pointer are untouched.
Stage never switches; activate/rollback explicitly compare-and-swap dual pointer.
Security evidence is inherited from the original accepted FIN24-B snapshot.
"""
import argparse
from contextlib import closing
import json
from pathlib import Path
try:
    from . import fin20_archive as a
    from . import fin24_postgres_sync as s
    from . import fin24_lab as lab
except ImportError:
    import fin20_archive as a
    import fin24_postgres_sync as s
    import fin24_lab as lab

SCHEMA=Path(__file__).resolve().parents[1]/"database/fin24-dual-schema.sql"
def prepare(proof,approval,base,rows):
    proof=proof.resolve()
    report=s.decode(s.pinned(proof/"report.json",approval))
    s.require(report["state"]=="fin24-d10e-split-storage-proof-v1" and report["production_published"] is False
        and report["eligible_for_fin24_activation"] is False and report["pit_certified"] is False
        and report["financial_cutoff"]==base["asof"] and report["base_financial_sha256"]==base["financial_sha"],
        "review proof provenance mismatch")
    old,new=map(s.iso,report["market_dates"])
    s.require(len(report["snapshot_ids"])==2 and len(set(report["snapshot_ids"]))==2
        and all(s.SHA.fullmatch(x) for x in report["snapshot_ids"]),"invalid proof snapshot IDs")
    n=base["codes"]
    s.require(old==base["market_date"] and new>old and report["codes"]==len(rows)==n
        and report["counts"]=={"finance_versions":n,"market_versions":2*n,"snapshots":2,"members":2*n}
        and report["finance_versions_reused"]==n and report["new_finance_versions_second_day"]==0
        and report["reconstructed_rows"]==2*n,"invalid proof grid")
    expected={code:payload for code,_,payload in rows}
    s.require(len(expected)==n,"duplicate accepted code")
    path=a.safe(proof,"split.sqlite3");a.check(path,report["database"])
    snapshots=[];members=[]
    with closing(a.ro(path)) as db:
        s.require(db.execute("PRAGMA integrity_check").fetchone()==("ok",)
            and not db.execute("PRAGMA foreign_key_check").fetchone(),"proof integrity")
        for t,count in report["counts"].items():
            s.require(t in ("finance_versions","market_versions","snapshots","members")
                and db.execute("SELECT count(*) FROM "+t).fetchone()[0]==count,"proof counts")
        for source_id,day in zip(report["snapshot_ids"],(old,new)):
            src=db.execute("SELECT financial_cutoff,market_date,source_sha,market_source_sha FROM snapshots WHERE snapshot_id=?",(source_id,)).fetchone()
            market_sha=base["financial_sha"] if day==old else report["market_preview_manifest_sha256"]
            s.require(src==(base["asof"],day,base["financial_sha"],market_sha),"proof snapshot mismatch")
            identity={"base_snapshot_id":base["snapshot_id"],"source_sha":base["source_sha"],
                "financial_cutoff":base["asof"],"market_date":day,"security_asof":base["asof"],
                "formula_version":base["formula_version"],"codes":n,
                "market_source_sha":market_sha,"proof_report_sha":approval,"proof_snapshot_id":source_id,
                "production_published":False,"pit_certified":False,"listing_certified":False}
            sid=s.sha(s.canonical(identity).encode());meta={"snapshot_id":sid,**identity}
            snapshots.append(meta);seen=set()
            for code,fp,mp in db.execute("SELECT code,finance_payload,market_payload FROM snapshot_rows WHERE snapshot_id=? ORDER BY code",(source_id,)):
                s.require(code in expected and code not in seen,"proof universe mismatch");seen.add(code)
                original=expected[code];finance=s.decode(fp);market=s.decode(mp)
                s.require(finance=={k:v for k,v in original.items() if k not in ("market","security")},"proof financial payload differs")
                s.validate_row({**finance,"market":market},day)
                if day==old:s.require(market==original["market"],"original market payload differs")
                finance={**finance,"security":original["security"]}
                fh=s.sha(s.canonical(finance).encode());mh=s.sha(s.canonical(market).encode())
                members.append((sid,code,fh,mh,finance,market))
            s.require(seen==set(expected),"incomplete proof universe")
    a.check(path,report["database"]);s.pinned(proof/"report.json",approval)
    return snapshots,members

def stage_sql(base,snapshots,members):
    # Incoming payloads verified before any database transaction. Verify the
    # original accepted v1 database row grid again within the same transaction.
    return s.BEGIN+lab.GUARD+SCHEMA.read_text()+"""
CREATE TEMP TABLE identities(meta jsonb NOT NULL);
CREATE TEMP TABLE incoming(snapshot_id text,code text,finance_sha text,market_sha text,
 finance jsonb,market jsonb,PRIMARY KEY(snapshot_id,code));
COPY pg_temp.identities FROM STDIN WITH (FORMAT csv);
"""+s.copy_csv([(s.canonical(x),) for x in snapshots])+"""
COPY pg_temp.incoming FROM STDIN WITH (FORMAT csv);
"""+s.copy_csv((sid,c,fh,mh,s.canonical(f),s.canonical(m)) for sid,c,fh,mh,f,m in members)+"""
CREATE TEMP TABLE counts AS SELECT
 (SELECT count(*) FROM fin24_dual.finance_versions) old_finance,
 (SELECT count(*) FROM fin24_dual.market_versions) old_market;
DO $stage$
DECLARE b jsonb; i jsonb; sid text; n integer;
BEGIN
 FOR i IN SELECT meta FROM pg_temp.identities LOOP
  sid:=i->>'snapshot_id';n:=(i->>'codes')::integer;
  SELECT metadata INTO STRICT b FROM fin24_research.snapshots WHERE snapshot_id=i->>'base_snapshot_id';
  IF b->>'source_sha' IS DISTINCT FROM i->>'source_sha' OR b->>'asof' IS DISTINCT FROM i->>'financial_cutoff'
     OR b->>'formula_version' IS DISTINCT FROM i->>'formula_version'
     OR (b->>'codes')::integer<>n
     OR (SELECT count(*) FROM pg_temp.incoming x WHERE x.snapshot_id=sid)<>n
  THEN RAISE EXCEPTION 'base or incoming identity mismatch'; END IF;
  IF EXISTS(SELECT 1 FROM pg_temp.incoming x
   LEFT JOIN fin24_research.snapshot_members m ON m.snapshot_id=i->>'base_snapshot_id' AND m.code=x.code
   LEFT JOIN fin24_research.row_versions r ON r.code=m.code AND r.row_sha=m.row_sha
   WHERE x.snapshot_id=sid AND ((r.payload-'market') IS DISTINCT FROM x.finance
      OR x.market->>'date' IS DISTINCT FROM i->>'market_date'
      OR (i->>'market_date'=b->>'market_date' AND r.payload->'market' IS DISTINCT FROM x.market)))
  THEN RAISE EXCEPTION 'accepted source row mismatch'; END IF;
  INSERT INTO fin24_dual.snapshots(snapshot_id,base_snapshot_id,source_sha,financial_cutoff,market_date,security_asof,formula_version,codes,metadata)
  VALUES(sid,i->>'base_snapshot_id',i->>'source_sha',(i->>'financial_cutoff')::date,(i->>'market_date')::date,
       (i->>'security_asof')::date,i->>'formula_version',n,i)
  ON CONFLICT(snapshot_id) DO NOTHING;
  IF NOT EXISTS(SELECT 1 FROM fin24_dual.snapshots z WHERE z.snapshot_id=sid AND z.metadata=i)
  THEN RAISE EXCEPTION 'dual snapshot identity collision'; END IF;
 END LOOP;
 INSERT INTO fin24_dual.finance_versions SELECT DISTINCT code,finance_sha,finance FROM pg_temp.incoming ON CONFLICT DO NOTHING;
 INSERT INTO fin24_dual.market_versions SELECT DISTINCT code,market_sha,market FROM pg_temp.incoming ON CONFLICT DO NOTHING;
 IF EXISTS(SELECT 1 FROM pg_temp.incoming i
  LEFT JOIN fin24_dual.finance_versions f USING(code,finance_sha)
  LEFT JOIN fin24_dual.market_versions v USING(code,market_sha)
  WHERE f.payload IS DISTINCT FROM i.finance OR v.payload IS DISTINCT FROM i.market)
 THEN RAISE EXCEPTION 'dual row collision'; END IF;
 INSERT INTO fin24_dual.members SELECT snapshot_id,code,finance_sha,market_sha FROM pg_temp.incoming ON CONFLICT DO NOTHING;
 IF EXISTS(SELECT 1 FROM pg_temp.incoming i LEFT JOIN fin24_dual.snapshot_rows r USING(snapshot_id,code)
      WHERE r.payload IS DISTINCT FROM (i.finance || jsonb_build_object('market',i.market)))
    OR EXISTS(SELECT 1 FROM pg_temp.identities i WHERE (i.meta->>'codes')::integer <>
       (SELECT count(*) FROM fin24_dual.members m WHERE m.snapshot_id=i.meta->>'snapshot_id'))
 THEN RAISE EXCEPTION 'dual reconstruction mismatch'; END IF;
END $stage$;
SELECT jsonb_build_object('action','dual_stage',
 'snapshots',(SELECT jsonb_agg(meta ORDER BY meta->>'market_date') FROM pg_temp.identities),
 'new_finance_versions',(SELECT count(*) FROM fin24_dual.finance_versions)-old_finance,
 'new_market_versions',(SELECT count(*) FROM fin24_dual.market_versions)-old_market,
 'reconstructed_rows',(SELECT count(*) FROM pg_temp.incoming),
 'active_snapshot',(SELECT snapshot_id FROM fin24_dual.pointer WHERE singleton),
 'production_published',false) FROM pg_temp.counts;
COMMIT;
"""

def switch_sql(target,expected,reason):
    s.require(s.SHA.fullmatch(target) and (expected=="none" or s.SHA.fullmatch(expected)),"invalid pointer identity")
    s.require(reason in ("activate","rollback"),"invalid reason")
    prev="NULL" if expected=="none" else "'"+expected+"'"
    return s.BEGIN+lab.GUARD+f"""
DO $switch$
DECLARE current_id text; target_id text:='{target}'; expected_id text:={prev};
BEGIN
 SELECT snapshot_id INTO STRICT current_id FROM fin24_dual.pointer WHERE singleton FOR UPDATE;
 IF current_id IS DISTINCT FROM expected_id THEN RAISE EXCEPTION 'dual CAS failed'; END IF;
 IF NOT EXISTS(SELECT 1 FROM fin24_dual.snapshots s WHERE s.snapshot_id=target_id AND
  s.codes=(SELECT count(*) FROM fin24_dual.members m WHERE m.snapshot_id=target_id))
 THEN RAISE EXCEPTION 'dual target incomplete'; END IF;
 IF '{reason}'='activate' AND EXISTS(SELECT 1 FROM fin24_dual.snapshots a,fin24_dual.snapshots b
   WHERE a.snapshot_id=current_id AND b.snapshot_id=target_id
    AND (b.market_date<a.market_date OR b.financial_cutoff<a.financial_cutoff))
 THEN RAISE EXCEPTION 'dual activation date moved backward'; END IF;
 IF '{reason}'='rollback' AND NOT EXISTS(SELECT 1 FROM fin24_dual.events WHERE to_snapshot=target_id)
 THEN RAISE EXCEPTION 'dual rollback target not previously active'; END IF;
 IF current_id IS DISTINCT FROM target_id THEN
  UPDATE fin24_dual.pointer SET snapshot_id=target_id WHERE singleton;
  INSERT INTO fin24_dual.events(from_snapshot,to_snapshot,reason) VALUES(current_id,target_id,'{reason}');
 END IF;
END $switch$;
SELECT jsonb_build_object('action','{reason}','active_snapshot',snapshot_id,'production_published',false)
 FROM fin24_dual.pointer WHERE singleton;
COMMIT;
"""

def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest="action",required=True)
    q=sub.add_parser("stage")
    for k in ("reader","diagnostics","proof"):q.add_argument("--"+k,type=Path,required=True)
    for k in ("financial-sha","source-sha","diagnostics-sha","h-sha","proof-sha"):q.add_argument("--"+k,required=True)
    q.add_argument("--execute",action="store_true")
    q=sub.add_parser("switch")
    q.add_argument("--target",required=True);q.add_argument("--expected-current",required=True)
    q.add_argument("--reason",choices=("activate","rollback"),required=True);q.add_argument("--execute",action="store_true",required=True)
    x=p.parse_args()
    if x.action=="stage":
        base,rows=s.prepare(x.reader,x.financial_sha,x.source_sha,x.diagnostics,x.diagnostics_sha,x.h_sha)
        metas,members=prepare(x.proof,x.proof_sha,base,rows)
        print(json.dumps({"snapshots":metas,"members":len(members),"production_published":False},indent=2))
        if x.execute: print(s.execute(stage_sql(base,metas,members)))
    else:print(s.execute(switch_sql(x.target,x.expected_current,x.reason)))
if __name__=="__main__":main()
