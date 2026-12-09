#!/usr/bin/env python3
"""Validate the existing read-only snapshot and directly build historical signals.

A failed validation is a structured BLOCKED receipt, not a successful backtest.
No source writes or permission changes.
"""
import json,os,sys,stat,grp,re,traceback
from pathlib import Path
src=Path(os.environ["ASHARE_SOURCE_ROOT"]);out=Path(os.environ["ASHARE_JOB_OUTPUT"])
sys.path.insert(0,str(src/"backend"))
from value_screener import bt04_research as bt04
from value_screener import fundamental_backtest_signals as signals
from value_screener.technical_research import write_new,sha256
work=Path(os.environ["ASHARE_RESEARCH_INPUT"])/"bt05-h1-v3"
snapshot=work.parent/"fundamental-financial-v1"
stage="SNAPSHOT_LAYOUT"
def need(ok,msg):signals.require(ok,msg)
try:
    gid=grp.getgrnam("ashare-control-research").gr_gid
    need(snapshot.resolve(strict=True)==snapshot and snapshot.is_dir(),"snapshot canonical path")
    for p in (snapshot,*snapshot.rglob("*")):
        s=p.lstat()
        need(s.st_uid==0 and s.st_gid==gid and not s.st_mode&0o227,"snapshot ownership or mode")
        need((stat.S_ISDIR(s.st_mode) and stat.S_IMODE(s.st_mode)==0o550) or
             (stat.S_ISREG(s.st_mode) and stat.S_IMODE(s.st_mode)==0o440 and s.st_nlink==1),"snapshot file type or mode")
    raw=snapshot/"raw"
    stage="SNAPSHOT_MANIFEST"
    manifest=bt04.json_file(snapshot/"manifest.json")
    need(manifest["schema"]=="fundamental-financial-snapshot-v1" and manifest["formal_backtest_ready"] is False,"snapshot schema")
    expected=manifest["files"]
    need(isinstance(expected,dict) and 0<len(expected)<5000,"snapshot file inventory")
    need(all(not Path(p).is_absolute() and ".." not in Path(p).parts and
        (p=="stock_basic/stock_basic_snapshot.json" or p.startswith(("disclosures/","financial/balancesheet/","financial/income/","financial/cashflow/"))) and re.fullmatch(r"[0-9a-f]{64}",h) for p,h in expected.items()),"snapshot file identity")
    need({p.relative_to(snapshot).as_posix() for p in snapshot.rglob("*") if p.is_file()}=={"manifest.json",*("raw/"+p for p in expected)},"unexpected snapshot file")
    stage="SNAPSHOT_HASHES"
    need(signals.fd.source_identity(raw)==expected,"snapshot checksum mismatch")
    need(sum((raw/p).stat().st_size for p in expected)==manifest["bytes"],"snapshot bytes")
    need(not os.access(raw,os.W_OK),"snapshot writable")
    mh=sha256(snapshot/"manifest.json")
    print("EXISTING SNAPSHOT VERIFIED",len(expected),manifest["bytes"],mh,flush=True)
    stage="CALENDAR_AND_MARKET"
    cfg=json.loads(Path("/etc/ashare-control/h1-v5.json").read_text())
    cal=Path("/etc/ashare-control/bt05-h1-reference/calendar.json")
    contract=bt04.json_file(work/"settlement-v5/signals/run.json")
    need(sha256(cal)==cfg["calendar_sha256"]==contract["calendar_sha256"],"calendar identity")
    stage="INDUSTRY_SNAPSHOT"
    industry=snapshot.parent/"fundamental-industry-v1/industry.json"
    st=industry.lstat()
    need(industry.resolve(strict=True)==industry and stat.S_ISREG(st.st_mode) and st.st_uid==0 and st.st_gid==gid and stat.S_IMODE(st.st_mode)==0o440,"industry snapshot permissions")
    signals.load_industry(raw,industry)
    stage="SIGNAL_BUILD"
    db=bt04.connect(out)
    try:report=signals.build(db,raw,Path(cfg["market"]),Path(cfg["security"]),cal,contract,out,industry)
    finally:db.close()
    need(sha256(snapshot/"manifest.json")==mh,"snapshot manifest drift")
    report.update(snapshot_manifest_sha256=mh,snapshot_files=len(expected),snapshot_bytes=manifest["bytes"])
    write_new(out/"report.json",report)
except Exception as e:
    traceback.print_exc()
    frame=traceback.extract_tb(e.__traceback__)[-1]
    kind=re.sub("[^A-Z0-9_]","_",type(e).__name__.upper())
    file=re.sub("[^A-Z0-9_]","_",Path(frame.filename).name.upper())
    write_new(out/"report.json",{"status":"FUNDAMENTAL_BUILD_BLOCKED","formal_backtest_ready":False,
        "stage":stage,"exception":kind,"source_file":file,"source_line":frame.lineno})
