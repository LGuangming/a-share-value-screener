#!/usr/bin/env python3
"""Build BT03-format market partitions from immutable research snapshot, not production receipts."""
from collections import Counter
from pathlib import Path
from datetime import date
import os,json,sys
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
ROOT=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"oos-2026-raw-v1"
sys.path.insert(0,str(SRC/"backend"))
from value_screener import bt03_snapshot_builder as builder,bt04_research as bt04
from value_screener.technical_research import sha256,write_new
def need(ok,msg):
    if not ok:raise ValueError(msg)
def read(p):return json.loads(p.read_text())
def main():
    mp=ROOT/"snapshot-manifest.json";mh="41c860434f416b30a1e1a2b8cba55aede887cec539fed7967d3290ecafd0f31b"
    need(sha256(mp)==mh,"snapshot identity")
    cal=SRC/"backend/tests/fixtures/bt05-2026-sse-scheduled-calendar.json"
    need(sha256(cal)=="8cbe1b3f0fb2624d7ee202529f14806c5bff34761b0ff122461091d9b2786d7a","calendar identity")
    days=[date.fromisoformat(x) for x in read(cal)["sessions"]]
    doc=read(mp);files={(e["dataset"],e["date"]):e for e in doc["files"]}
    need(len(files)==1115 and set(files)=={(ds,d.isoformat()) for ds in builder.MARKET[:-1] for d in days},"file grain")
    out=OUT/"market";out.mkdir();scratch=OUT/"scratch";scratch.mkdir()
    db=bt04.connect(scratch);quality=Counter();receipts={}
    try:
        for d in days:
            sources={}
            for ds in builder.MARKET[:-1]:
                e=files[ds,d.isoformat()]
                p=ROOT/e["path"]
                need(p.resolve()==p.absolute() and sha256(p)==e["sha256"] and p.stat().st_size==e["bytes"],"source integrity")
                n=db.execute("SELECT count(*) FROM read_parquet(?,hive_partitioning=false)",[str(p)]).fetchone()[0]
                sources[ds]=(p,{"sha256":e["sha256"],"bytes":e["bytes"],"rows":n})
            m,status=builder.write_partition(db,sources,out,2026,d.month,d)
            need(status=="built","new partition")
            # Preserve BT03 contract while explicitly marking research snapshot provenance.
            m["limitations"]+=["research_snapshot_not_production_commit","scheduled_calendar_not_certified"]
            m["snapshot_manifest_sha256"]=mh
            marker=out/f"year=2026/month={d.month:02d}/day={d:%Y%m%d}/manifest.json"
            builder.atomic_json(marker,m)
            receipts[d.isoformat()]=sha256(marker);quality.update(m["quality"])
        need(quality["mainboard_rows"]==710764 and quality["rows"]==1230187,"market coverage")
        for k in ("mainboard_missing_keys","invalid_ohlcv","mainboard_invalid_factor","mainboard_invalid_limits"):
            need(quality[k]==0,"blocking mainboard data quality")
        need(sha256(mp)==mh and all(sha256(ROOT/e["path"])==e["sha256"] for e in doc["files"]),"snapshot unchanged")
    finally:db.close()
    detail=OUT/"market-build-receipts.json";write_new(detail,receipts)
    write_new(OUT/"report.json",{"status":"BT03_SNAPSHOT_MARKET_BUILT_NOT_CERTIFIED","formal_backtest_ready":False,
        "partitions_built":len(receipts),"quality":dict(quality),"snapshot_manifest_sha256":mh,
        "calendar_sha256":sha256(cal),"builder_sha256":sha256(Path(builder.__file__)),
        "receipt_index_sha256":sha256(detail),"production_commit_verified":False,"security_evidence_ready":False,"source_modified":False})
if __name__=="__main__":main()
