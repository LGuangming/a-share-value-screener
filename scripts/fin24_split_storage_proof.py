"""D10E split finance/market version proof using a pinned FIN24-A and D10B.

A private SQLite research artifact, not a migration of the live FIN24 schema.
Financial identity retains the original cutoff; the market date can advance.
Only identical code grids are accepted in this initial proof.
"""
import argparse
from contextlib import closing
from datetime import date
import json
from pathlib import Path
import sqlite3
import tempfile
try:
    from . import fin20_archive as a
    from . import fin24_postgres_sync as s
    from . import fin24_financial_reader as reader
except ImportError:
    import fin20_archive as a
    import fin24_postgres_sync as s
    import fin24_financial_reader as reader

SCHEMA="""
PRAGMA foreign_keys=ON;
CREATE TABLE finance_versions(code TEXT,finance_sha TEXT,payload TEXT NOT NULL,
 PRIMARY KEY(code,finance_sha));
CREATE TABLE market_versions(code TEXT,market_sha TEXT,payload TEXT NOT NULL,
 PRIMARY KEY(code,market_sha));
CREATE TABLE snapshots(snapshot_id TEXT PRIMARY KEY,financial_cutoff TEXT NOT NULL,
 market_date TEXT NOT NULL,source_sha TEXT NOT NULL,market_source_sha TEXT NOT NULL);
CREATE TABLE members(snapshot_id TEXT,code TEXT,finance_sha TEXT,market_sha TEXT,
 PRIMARY KEY(snapshot_id,code),
 FOREIGN KEY(snapshot_id) REFERENCES snapshots(snapshot_id),
 FOREIGN KEY(code,finance_sha) REFERENCES finance_versions(code,finance_sha),
 FOREIGN KEY(code,market_sha) REFERENCES market_versions(code,market_sha));
CREATE VIEW snapshot_rows AS SELECT s.snapshot_id,s.financial_cutoff,s.market_date,
 m.code,f.payload finance_payload,v.payload market_payload
 FROM snapshots s JOIN members m USING(snapshot_id)
 JOIN finance_versions f USING(code,finance_sha)
 JOIN market_versions v USING(code,market_sha);
"""

def content(value):
    b=s.canonical(value)
    return s.sha(b.encode()),b

def insert_version(db,table,code,payload):
    h,b=content(payload)
    db.execute("INSERT OR IGNORE INTO "+table+" VALUES (?,?,?)",(code,h,b))
    s.require(db.execute("SELECT payload FROM "+table+" WHERE code=? AND "+("finance_sha" if table=="finance_versions" else "market_sha")+"=?",(code,h)).fetchone()==(b,),"version collision")
    return h

def build(base,base_sha,preview,preview_sha,output):
    base,preview,output=(x.resolve() for x in (base,preview,output))
    a.separate(output,base,preview)
    financial=s.decode(s.pinned(base/"financial.json",base_sha))
    p=s.decode(s.pinned(preview/"manifest.json",preview_sha))
    s.require(financial["schema"]==reader.SCHEMA and financial["production_published"] is False and financial["pit_certified"] is False,"base schema")
    s.require(p["state"]=="fin24-frozen-finance-market-preview-v1" and p["eligible_for_fin24_activation"] is False
        and p["production_published"] is False and p["financial_recomputed"] is False
        and p["financial_cutoff"]==financial["asof"]
        and p["base_fin21_sha256"]==financial["fin21_manifest_sha256"]
        and p["base_market_date"]==financial["market_date"]
        and p["formula_version"]==financial["formula_version"],"preview provenance mismatch")
    old=s.iso(financial["market_date"]);new=s.iso(p["market_date"]);cutoff=s.iso(financial["asof"])
    s.require(old<=cutoff and new>old,"next market day required")
    index={}
    for r in financial["rows"]:
        s.validate_row(r,old)
        s.require(r["code"] not in index,"duplicate financial code")
        index[r["code"]]=r
    s.require(len(index)==financial["codes"]==p["codes"] and bool(index),"code count mismatch")
    path=a.safe(preview,"market_preview.parquet")
    a.check(path,p["files"]["market_preview.parquet"])
    updated={}
    with closing(a.connection()) as con:
        sql="SELECT code,market_date,market_status,has_price,has_daily_basic,cached_financial_code,period,"+",".join(reader.MARKET_FIELDS)+" FROM read_parquet(?)"
        for code,d,status,price,basic,cached,period,*values in con.execute(sql,[str(path)]).fetchall():
            s.require(code in index and code not in updated and cached is True and d.isoformat()==new and period==index[code]["period"],"preview code/date/period mismatch")
            market={"date":new,"status":status,"has_price":price,"has_daily_basic":basic,
                **dict(zip(reader.MARKET_FIELDS,map(reader.json_number,values)))}
            s.validate_row({**index[code],"market":market},new)
            updated[code]=market
    s.require(set(index)==set(updated),"preview universe changed; explicit no-finance handling required")
    output.parent.mkdir(parents=True,exist_ok=True)
    tmp=Path(tempfile.mkdtemp(prefix=".fin24-split-",dir=output.parent))
    dbpath=tmp/"split.sqlite3"
    with closing(sqlite3.connect(dbpath)) as db:
        db.executescript(SCHEMA)
        ids=[]
        for day,market_source in ((old,base_sha),(new,preview_sha)):
            meta={"financial_cutoff":cutoff,"market_date":day,"source_sha":base_sha,"market_source_sha":market_source}
            sid,_=content(meta);ids.append(sid)
            db.execute("INSERT INTO snapshots VALUES (?,?,?,?,?)",(sid,cutoff,day,base_sha,market_source))
            for code,r in sorted(index.items()):
                finance={k:v for k,v in r.items() if k!="market"}
                market=r["market"] if day==old else updated[code]
                fh=insert_version(db,"finance_versions",code,finance)
                mh=insert_version(db,"market_versions",code,market)
                db.execute("INSERT INTO members VALUES (?,?,?,?)",(sid,code,fh,mh))
            db.commit()
        for sid,day in zip(ids,(old,new)):
            count=0
            for code,fp,mp in db.execute("SELECT code,finance_payload,market_payload FROM snapshot_rows WHERE snapshot_id=?",(sid,)):
                reconstructed={**s.decode(fp),"market":s.decode(mp)}
                expected=index[code] if day==old else {**index[code],"market":updated[code]}
                s.require(s.canonical(reconstructed)==s.canonical(expected),"reconstruction mismatch")
                count+=1
            s.require(count==len(index),"member count mismatch")
        counts={t:db.execute("SELECT count(*) FROM "+t).fetchone()[0] for t in ("finance_versions","market_versions","snapshots","members")}
        s.require(counts["finance_versions"]==len(index) and counts["market_versions"]==2*len(index)
            and counts["members"]==2*len(index),"unexpected reuse counts")
        s.require(db.execute("PRAGMA integrity_check").fetchone()==("ok",) and not db.execute("PRAGMA foreign_key_check").fetchone(),"split DB integrity")
    s.pinned(base/"financial.json",base_sha);s.pinned(preview/"manifest.json",preview_sha);a.check(path,p["files"]["market_preview.parquet"])
    report={"state":"fin24-d10e-split-storage-proof-v1","financial_cutoff":cutoff,
        "market_dates":[old,new],"codes":len(index),"counts":counts,"finance_versions_reused":len(index),
        "new_finance_versions_second_day":0,"reconstructed_rows":2*len(index),"snapshot_ids":ids,
        "base_financial_sha256":base_sha,"market_preview_manifest_sha256":preview_sha,
        "database":a.file_info(dbpath),"eligible_for_fin24_activation":False,
        "listing_certified":False,"financial_freshness_certified":False,"production_published":False,"pit_certified":False}
    (tmp/"report.json").write_text(json.dumps(report,indent=2)+"\n")
    s.require(not output.exists(),"output appeared");tmp.rename(output)
    print(json.dumps(report,indent=2))
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("base","preview","output"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--base-sha",required=True);p.add_argument("--preview-sha",required=True)
    x=p.parse_args();build(x.base,x.base_sha,x.preview,x.preview_sha,x.output)
if __name__=="__main__":main()
