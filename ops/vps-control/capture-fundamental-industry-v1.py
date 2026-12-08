#!/usr/bin/env python3
"""Root-local, two-request official stock_basic industry snapshot; no credential output."""
from datetime import datetime,timezone
import fcntl,grp,json,os,sys,tempfile
from pathlib import Path
src=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(src/"backend"))
from value_screener.tushare_client import TushareClient
from value_screener.technical_research import sha256,write_new
from value_screener.technical_strategies import MAINBOARD
parent=Path("/var/lib/ashare-research-work")
dest=parent/"fundamental-industry-v1"
stock=parent/"fundamental-financial-v1/raw/stock_basic/stock_basic_snapshot.json"
tokenpath=Path("/etc/ashare-control/tushare-token")
def need(ok,msg):
    if not ok:raise ValueError(msg)
def main():
    need(os.geteuid()==0,"root-only local capture")
    os.umask(0o077)
    need(parent.resolve(strict=True)==parent and stock.resolve(strict=True)==stock,"noncanonical path")
    need(not dest.exists() and not dest.is_symlink(),"industry snapshot exists; verify before reuse")
    snap=json.loads(stock.read_text());h=sha256(stock)
    need(snap["status"]=="current_snapshot_not_historical","frozen universe")
    universe={r["ts_code"] for r in snap["records"]}
    need(len(universe)==len(snap["records"]),"duplicate universe")
    need(tokenpath.resolve(strict=True)==tokenpath and tokenpath.is_file() and tokenpath.stat().st_uid==0 and not tokenpath.stat().st_mode&0o022,"untrusted credential")
    with Path("/var/lib/ashare-collection-work/collection.lock").open("rb") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        client=TushareClient(tokenpath.read_text().strip(),api_source="official")
        rows={};counts={}
        for status in ("L","D"):
            try:items=client.query("stock_basic",{"exchange":"","list_status":status},"ts_code,industry,list_status",retries=1)
            except Exception:raise RuntimeError("Official stock_basic request failed; no credential or response logged") from None
            need(bool(items),"empty stock_basic status")
            counts[status]=len(items)
            for row in items:
                code=row.get("ts_code")
                need(row.get("list_status")==status,"unexpected list status")
                if code not in universe:continue
                need(code not in rows,"duplicate provider code")
                value=row.get("industry")
                rows[code]={"industry":value.strip() if isinstance(value,str) and value.strip() else None,"list_status":status}
    need(sha256(stock)==h,"frozen universe changed")
    mainboard={c for c in universe if MAINBOARD.fullmatch(c)}
    known={c for c in mainboard if c in rows and rows[c]["industry"]}
    need(known,"no usable mainboard industry")
    doc={"schema":"fundamental-industry-snapshot-v1","formal_backtest_ready":False,"source":"Tushare official stock_basic","captured_at_utc":datetime.now(timezone.utc).isoformat(),"universe_sha256":h,"provider_counts":counts,"records":rows}
    gid=grp.getgrnam("ashare-control-research").gr_gid
    stage=Path(tempfile.mkdtemp(prefix=".fundamental-industry-v1-",dir=parent))
    path=stage/"industry.json";write_new(path,doc)
    os.chown(path,0,gid);os.chmod(path,0o440)
    os.chown(stage,0,gid);os.chmod(stage,0o550)
    need(not dest.exists() and not dest.is_symlink(),"destination appeared")
    os.rename(stage,dest)
    print("PROVIDER_ROWS",json.dumps(counts))
    print("MAINBOARD",len(mainboard),"KNOWN_INDUSTRY",len(known),"UNKNOWN_INDUSTRY",len(mainboard-known))
    print("DELISTED_KNOWN",sum(rows[c]["list_status"]=="D" for c in known))
    print("INDUSTRY_SHA256",sha256(dest/"industry.json"))
    print("FUNDAMENTAL INDUSTRY SNAPSHOT PASS")
if __name__=="__main__":main()
