#!/usr/bin/env python3
"""Root-local staging of narrowly scoped, immutable public financial research inputs.

No ACL change, source modification, network, production restart or credentials copy.
"""
import grp
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile

src=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(src/"backend"))
from value_screener import backtest_financial_daily as fd
from value_screener.backtest_financial_evidence import batch_rows, BATCH
from value_screener.technical_research import sha256,write_new
from value_screener.archive_paths import RAW_PREFIX

PARENT=Path("/var/lib/ashare-research-work")
DEST=PARENT/"fundamental-financial-v1"
CONFIG=Path("/etc/ashare-control/maintenance.json")
def need(ok,msg):
    if not ok:raise ValueError(msg)
def copy_regular(source,target,h,gid):
    need(source.resolve(strict=True)==source and source.is_file() and not source.is_symlink(),"source path not canonical")
    target.parent.mkdir(parents=True,exist_ok=True)
    fdin=os.open(source,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fdin,"rb") as f:
        s=os.fstat(f.fileno());need(stat.S_ISREG(s.st_mode) and 0<s.st_size<=128*1024**2,"source file size/type")
        with target.open("xb") as g:
            shutil.copyfileobj(f,g,1024*1024)
            g.flush();os.fsync(g.fileno());os.fchown(g.fileno(),0,gid);os.fchmod(g.fileno(),0o440)
        need(os.fstat(f.fileno()).st_size==s.st_size,"source size changed")
    need(sha256(target)==h and sha256(source)==h,"source hash changed")
def main():
    need(os.geteuid()==0,"local root only")
    os.umask(0o077)
    need(CONFIG.resolve(strict=True)==CONFIG and CONFIG.stat().st_uid==0 and not CONFIG.stat().st_mode&0o022,"untrusted maintenance config")
    need(PARENT.resolve(strict=True)==PARENT and PARENT.is_dir(),"invalid research parent")
    need(not DEST.exists() and not DEST.is_symlink(),"snapshot already exists; verify before reuse")
    raw=(Path(json.loads(CONFIG.read_text())["archive"])/RAW_PREFIX).resolve(strict=True)
    gid=grp.getgrnam("ashare-control-research").gr_gid
    identity=fd.source_identity(raw)
    need(0<len(identity)<5000,"unexpected input inventory")
    need(all(not Path(p).is_absolute() and ".." not in Path(p).parts and
        (p=="stock_basic/stock_basic_snapshot.json" or p.startswith(("disclosures/","financial/balancesheet/","financial/income/","financial/cashflow/"))) for p in identity),"unexpected source scope")
    total=sum((raw/p).stat().st_size for p in identity)
    need(shutil.disk_usage(PARENT).free>total+4*1024**3,"insufficient disk headroom")
    print("SOURCE FILES",len(identity),"BYTES",total,flush=True)
    # Temporary sibling is private to root until validation is complete.
    stage=Path(tempfile.mkdtemp(prefix=".fundamental-financial-v1-",dir=PARENT))
    try:
        copyroot=stage/"raw"
        for p,h in sorted(identity.items()):
            copy_regular(raw/p,copyroot/p,h,gid)
        need(fd.source_identity(copyroot)==identity and fd.source_identity(raw)==identity,"snapshot source drift")
        calendar,_=fd.disclosure_evidence(copyroot)
        universe=json.loads((copyroot/"stock_basic/stock_basic_snapshot.json").read_text())
        codes=sorted({r["ts_code"] for r in universe["records"]})
        need(len(codes)==len(universe["records"]),"duplicate universe")
        counts={}
        for kind in fd.KINDS:
            count=0
            for start in range(0,len(codes),BATCH):
                rows,_=batch_rows(copyroot,kind,codes,start)
                count+=len(rows)
            counts[kind]=count
        manifest={"schema":"fundamental-financial-snapshot-v1","formal_backtest_ready":False,"files":identity,"bytes":total,"codes":len(codes),"disclosure_keys":len(calendar),"rows":counts}
        write_new(stage/"manifest.json",manifest)
        os.chown(stage/"manifest.json",0,gid);os.chmod(stage/"manifest.json",0o440)
        for p in sorted(stage.rglob("*"),key=lambda p:len(p.parts),reverse=True):
            if p.is_dir():os.chown(p,0,gid);os.chmod(p,0o550)
        os.chown(stage,0,gid);os.chmod(stage,0o550)
        # No existing destination is replaced.
        need(not DEST.exists() and not DEST.is_symlink(),"destination appeared")
        os.rename(stage,DEST)
        d=os.open(PARENT,os.O_DIRECTORY|os.O_RDONLY)
        try:os.fsync(d)
        finally:os.close(d)
    except Exception:
        print("BLOCK: snapshot not validated; inspect staging directory; no original file modified",flush=True)
        raise
    subprocess.run(["runuser","-u","ashare-research","--","test","-r",str(DEST/"manifest.json")],check=True)
    subprocess.run(["runuser","-u","ashare-research","--","test","!","-w",str(DEST/"raw")],check=True)
    print("SNAPSHOT_MANIFEST_SHA256",sha256(DEST/"manifest.json"))
    print("CODES",len(codes),"DISCLOSURE_KEYS",len(calendar),"ROWS",json.dumps(counts))
    print("FUNDAMENTAL READ-ONLY SNAPSHOT PASS")
if __name__=="__main__":main()
