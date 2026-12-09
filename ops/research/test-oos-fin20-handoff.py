#!/usr/bin/env python3
"""Offline fixture test of FIN20 event handoff, no production access."""
import os,sys,json,importlib.util
from pathlib import Path
SRC=Path(os.environ["ASHARE_SOURCE_ROOT"]);OUT=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(SRC/"backend"))
s=importlib.util.spec_from_file_location("exporter",SRC/"ops/vps-control/export-oos-fin20-events.py")
m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
import duckdb
def main():
    root=OUT/"fixture";root.mkdir();stage=OUT/"events";stage.mkdir()
    db=duckdb.connect()
    db.execute("CREATE TABLE versions(api VARCHAR,code VARCHAR,period VARCHAR,candidate_date VARCHAR,row_hash VARCHAR,payload VARCHAR)")
    db.execute("CREATE TABLE calendar(code VARCHAR,period VARCHAR,actual_date VARCHAR)")
    for period,ann in (("20250930","20251030"),("20251231","20260330"),("20260331","20260430"),("20260630","20260830"),("20260930","20261030")):
        db.execute("INSERT INTO calendar VALUES ('600000.SH',?,?)",[period,ann])
        for k,fields in m.fs.FIELDS.items():
            row={"ts_code":"600000.SH","end_date":period,"f_ann_date":ann,"ann_date":ann,"report_type":"1",**{f:1000 for f in fields}}
            db.execute("INSERT INTO versions VALUES (?,?,?,?,?,?)",[k,"600000.SH",period,ann,"a"*64,json.dumps(row)])
            duplicate={**row,"update_flag":"1","extra_financial_field":2000}
            db.execute("INSERT INTO versions VALUES (?,?,?,?,?,?)",[k,"600000.SH",period,ann,"b"*64,json.dumps(duplicate)])
            other={**row,"ts_code":"600001.SH"}
            changed={**other,fields[0]:2000}
            for j,rr in enumerate((other,changed)):
                db.execute("INSERT INTO versions VALUES (?,?,?,?,?,?)",[k,"600001.SH",period,ann,str(j)*64,json.dumps(rr)])
        db.execute("INSERT INTO calendar VALUES ('600001.SH',?,?)",[period,ann])
    tables={}
    for table in ("versions","calendar"):
        q=root/(table+".parquet")
        db.execute("COPY "+table+" TO '"+str(q)+"' (FORMAT PARQUET)")
        n=db.execute("SELECT count(*) FROM "+table).fetchone()[0]
        tables[table]={"rows":n,"partitions":[{"files":[{"path":q.name,"sha256":m.sha256(q),"bytes":q.stat().st_size}]}]}
    db.close()
    manifest=root/"manifest.json";m.write_new(manifest,{"state":"financial_snapshot_staged_not_pit_certified","pit_certified":False,"asof":"2026-11-28","layers":{"ledger":{"tables":tables}}})
    private=OUT/"verified-copy";private.mkdir()
    assert m.stage_verified_archive(root,m.sha256(manifest),private)==2
    result=m.export(private,m.sha256(manifest),stage)
    for k in m.fs.FIELDS:
        events=[json.loads(x) for x in (stage/(k+"-events.jsonl")).read_text().splitlines()]
        valid=[x for x in events if x["status"]==m.fs.VALID]
        assert len(valid)==5 and valid[-1]["available"]=="2026-10-31"
        assert result["coverage"][k]["codes_by_period"]["20260930"]==1
        assert all(x["ts_code"]=="600000.SH" for x in valid)
        assert any(x["status"]=="conflicting_latest_version" and x["ts_code"]=="600001.SH" for x in events)
        stats=result["coverage"][k]["version_resolution"]
        assert stats["consistent_existing_row_selected"]==5 and stats["non_null_value_or_identity_conflict"]==5
    from collections import Counter
    row={"ts_code":"600002.SH","end_date":"20250930","f_ann_date":"20251030","ann_date":"20251030","report_type":"1","total_cur_assets":1000,"total_liab":200}
    a={**row,"inventories":10};b={**row,"accounts_receiv":20}
    stats=Counter();assert len(m.normalize_versions([a,b],"balancesheet",stats))==2 and stats["no_complete_consistent_source_row"]==1
    stats=Counter();rich={**a,"accounts_receiv":20};assert m.normalize_versions([a,b,rich],"balancesheet",stats)==[rich]
    stats=Counter();assert len(m.normalize_versions([a,{**a,"f_ann_date":"20251029"}],"balancesheet",stats))==2
    stats=Counter();assert len(m.normalize_versions([a,{**a,"total_assets":2000},{**a,"total_assets":3000}],"balancesheet",stats))==3
    bad=OUT/"bad";bad.mkdir()
    with (root/"calendar.parquet").open("ab") as f:f.write(b"x")
    try:m.stage_verified_archive(root,m.sha256(manifest),bad)
    except ValueError:pass
    else:raise AssertionError("modified input accepted")
    linkroot=OUT/"link-source";linkroot.mkdir();(linkroot/"manifest.json").symlink_to(manifest)
    reject=OUT/"reject";reject.mkdir()
    try:m.stage_verified_archive(linkroot,m.sha256(manifest),reject)
    except OSError:pass
    else:raise AssertionError("symlink accepted")
    m.write_new(OUT/"report.json",{"status":"FIN20_EVENT_HANDOFF_FIXTURE_PASS","formal_backtest_ready":False,"kinds":3,"periods":5,"source_hash_rejection":True,"private_verified_copy":True,"schema_duplicate_resolution":True,"real_conflict_rejection":True,"complementary_no_merge":True,"disclosure_identity_conflict_rejection":True,"symlink_rejection":True,"disclosure_next_day":True,"actual_financial_data_exported":False})
if __name__=="__main__":main()
