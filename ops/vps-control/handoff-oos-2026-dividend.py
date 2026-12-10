#!/usr/bin/env python3
"""Local root-only immutable dividend handoff. No network or credential access."""
import fcntl,grp,hashlib,json,os,re,shutil,stat,subprocess,tempfile
from pathlib import Path
from datetime import date,datetime
SRC=Path("/var/lib/ashare-collection-work/dividend")
DST=Path("/var/lib/ashare-research-work/oos-2026-dividend-223-v1")
OLD=DST.parent/"oos-2026-dividend-100-v1"
DAYS=["2026-01-05","2026-01-06","2026-01-07","2026-01-08","2026-01-09","2026-01-12","2026-01-13","2026-01-14","2026-01-15","2026-01-16","2026-01-19","2026-01-20","2026-01-21","2026-01-22","2026-01-23","2026-01-26","2026-01-27","2026-01-28","2026-01-29","2026-01-30","2026-02-02","2026-02-03","2026-02-04","2026-02-05","2026-02-06","2026-02-09","2026-02-10","2026-02-11","2026-02-12","2026-02-13","2026-02-24","2026-02-25","2026-02-26","2026-02-27","2026-03-02","2026-03-03","2026-03-04","2026-03-05","2026-03-06","2026-03-09","2026-03-10","2026-03-11","2026-03-12","2026-03-13","2026-03-16","2026-03-17","2026-03-18","2026-03-19","2026-03-20","2026-03-23","2026-03-24","2026-03-25","2026-03-26","2026-03-27","2026-03-30","2026-03-31","2026-04-01","2026-04-02","2026-04-03","2026-04-07","2026-04-08","2026-04-09","2026-04-10","2026-04-13","2026-04-14","2026-04-15","2026-04-16","2026-04-17","2026-04-20","2026-04-21","2026-04-22","2026-04-23","2026-04-24","2026-04-27","2026-04-28","2026-04-29","2026-04-30","2026-05-06","2026-05-07","2026-05-08","2026-05-11","2026-05-12","2026-05-13","2026-05-14","2026-05-15","2026-05-18","2026-05-19","2026-05-20","2026-05-21","2026-05-22","2026-05-25","2026-05-26","2026-05-27","2026-05-28","2026-05-29","2026-06-01","2026-06-02","2026-06-03","2026-06-04","2026-06-05","2026-06-08","2026-06-09","2026-06-10","2026-06-11","2026-06-12","2026-06-15","2026-06-16","2026-06-17","2026-06-18","2026-06-22","2026-06-23","2026-06-24","2026-06-25","2026-06-26","2026-06-29","2026-06-30","2026-07-01","2026-07-02","2026-07-03","2026-07-06","2026-07-07","2026-07-08","2026-07-09","2026-07-10","2026-07-13","2026-07-14","2026-07-15","2026-07-16","2026-07-17","2026-07-20","2026-07-21","2026-07-22","2026-07-23","2026-07-24","2026-07-27","2026-07-28","2026-07-29","2026-07-30","2026-07-31","2026-08-03","2026-08-04","2026-08-05","2026-08-06","2026-08-07","2026-08-10","2026-08-11","2026-08-12","2026-08-13","2026-08-14","2026-08-17","2026-08-18","2026-08-19","2026-08-20","2026-08-21","2026-08-24","2026-08-25","2026-08-26","2026-08-27","2026-08-28","2026-08-31","2026-09-01","2026-09-02","2026-09-03","2026-09-04","2026-09-07","2026-09-08","2026-09-09","2026-09-10","2026-09-11","2026-09-14","2026-09-15","2026-09-16","2026-09-17","2026-09-18","2026-09-21","2026-09-22","2026-09-23","2026-09-24","2026-09-28","2026-09-29","2026-09-30","2026-10-08","2026-10-09","2026-10-12","2026-10-13","2026-10-14","2026-10-15","2026-10-16","2026-10-19","2026-10-20","2026-10-21","2026-10-22","2026-10-23","2026-10-26","2026-10-27","2026-10-28","2026-10-29","2026-10-30","2026-11-02","2026-11-03","2026-11-04","2026-11-05","2026-11-06","2026-11-09","2026-11-10","2026-11-11","2026-11-12","2026-11-13","2026-11-16","2026-11-17","2026-11-18","2026-11-19","2026-11-20","2026-11-23","2026-11-24","2026-11-25","2026-11-26","2026-11-27","2026-11-30","2026-12-01","2026-12-02","2026-12-03","2026-12-04"]
FIELDS="ts_code,end_date,ann_date,div_proc,stk_div,stk_bo_rate,stk_co_rate,cash_div,cash_div_tax,record_date,ex_date,pay_date,div_listdate,imp_ann_date,base_date,base_share"
def need(ok,msg):
    if not ok:raise ValueError(msg)
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def regular(p):
    need(p.resolve(strict=True)==p and p.is_file() and not p.is_symlink(),"noncanonical file")
def read(p):
    regular(p);return json.loads(p.read_text())
def date_value(v):
    if v is None or v=="":return
    need(isinstance(v,str) and re.fullmatch(r"[0-9]{8}",v),"provider date")
    date(int(v[:4]),int(v[4:6]),int(v[6:]))
def receipt(root,ds):
    d=date.fromisoformat(ds);day=d.strftime("%Y%m%d")
    p=root/f"year={d.year}/month={d.month:02d}/day={day}/manifest.json"
    m=read(p)
    need(m["version"]==1 and m["status"]=="DIVIDEND_CAPTURE_RESEARCH_NOT_CERTIFIED" and m["source"]=="Tushare official dividend ex_date"
        and m["ex_date"]==ds and m["fields"]==FIELDS and m["request"]=={"ex_date":day},"receipt scope")
    h=m["sha256"];need(isinstance(h,str) and re.fullmatch(r"[0-9a-f]{64}",h) and m["file"]==f"dividend-{h}.json","payload identity")
    data=p.parent/m["file"];rows=read(data)
    need(digest(data)==h and data.stat().st_size==m["bytes"],"payload integrity")
    need(isinstance(rows,list) and len(rows)==m["rows"] and len(rows)<2000 and m["empty_response"] is (not rows),"row count")
    ts=datetime.fromisoformat(m["captured_at_utc"]);need(ts.tzinfo is not None,"capture timestamp")
    for x in rows:
        need(isinstance(x,dict) and set(FIELDS.split(","))<=x.keys() and isinstance(x["ts_code"],str) and re.fullmatch(r"[0-9]{6}\.(SH|SZ|BJ)",x["ts_code"]) and x["ex_date"]==day,"row schema")
        for k in ("end_date","ann_date","record_date","pay_date","div_listdate","imp_ann_date","base_date"):date_value(x[k])
    json.dumps(rows,allow_nan=False)
    return {p.relative_to(root).as_posix():digest(p),data.relative_to(root).as_posix():h},len(rows),int(not rows)
def scan(root,days):
    files={};rows=empty=0
    for d in days:
        f,n,e=receipt(root,d);need(not files.keys()&f.keys(),"duplicate file")
        files.update(f);rows+=n;empty+=e
    return files,rows,empty
def manifest(root,days,files,rows,empty):
    return {"schema":"oos-dividend-research-snapshot-v1","sessions":len(days),"first_date":days[0],"last_date":days[-1],
            "rows":rows,"empty_sessions":empty,"formal_backtest_ready":False,
            "files":[{"path":p,"sha256":h} for p,h in files.items()]}
def verify(root,days,expected,rows,empty,gid):
    need(root.resolve(strict=True)==root,"snapshot canonical root")
    files,n,e=scan(root,days);m=read(root/"snapshot-manifest.json")
    need(files==expected and n==rows and e==empty,"snapshot reconciliation")
    need(m["schema"]=="oos-dividend-research-snapshot-v1" and m["sessions"]==len(days)
        and m["rows"]==rows and m["empty_sessions"]==empty and m["formal_backtest_ready"] is False
        and len(m["files"])==len(files) and {x["path"]:x["sha256"] for x in m["files"]}==files,"snapshot manifest")
    need({x.relative_to(root).as_posix() for x in root.rglob("*") if x.is_file()}==set(files)|{"snapshot-manifest.json"},"extra or missing snapshot file")
    for p in [root,*root.rglob("*")]:
        s=p.lstat()
        need(not stat.S_ISLNK(s.st_mode) and s.st_uid==0 and s.st_gid==gid and stat.S_IMODE(s.st_mode)==(0o750 if p.is_dir() else 0o640),"snapshot owner/mode")
def main():
    need(os.geteuid()==0,"local root required");os.umask(0o077)
    need(SRC.resolve(strict=True)==SRC and DST.parent.resolve(strict=True)==DST.parent,"canonical roots")
    cfg=read(Path("/etc/ashare-control/collection.json"))
    cal=read(Path(cfg["calendar"]))
    days=[d for d in cal["sessions"] if DAYS[0]<=d<=DAYS[-1]]
    need(days==DAYS and len(days)==223,"reviewed calendar identity")
    gid=grp.getgrnam("ashare-control-research").gr_gid
    lock=SRC.parent/"collection.lock";regular(lock)
    with lock.open("rb") as f:
        fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        files,rows,empty=scan(SRC,days)
        need(len(files)==446 and rows==5019 and empty==21,"collection receipt totals")
        prior,n,e=scan(OLD,days[:100])
        need(len(prior)==200 and n==1699 and e==21,"prior scope")
        verify(OLD,days[:100],prior,n,e,gid)
        need(all(files[p]==h for p,h in prior.items()),"prior data changed")
        if DST.exists() or DST.is_symlink():
            verify(DST,days,files,rows,empty,gid)
        else:
            stage=Path(tempfile.mkdtemp(prefix=".dividend-223-",dir=DST.parent))
            try:
                for rel,h in files.items():
                    p=stage/rel;p.parent.mkdir(parents=True,exist_ok=True)
                    shutil.copyfile(SRC/rel,p);need(digest(p)==h,"copy checksum")
                mp=stage/"snapshot-manifest.json"
                mp.write_text(json.dumps(manifest(stage,days,files,rows,empty),ensure_ascii=False,sort_keys=True)+"\n")
                for p in [stage,*stage.rglob("*")]:
                    os.chown(p,0,gid);os.chmod(p,0o750 if p.is_dir() else 0o640)
                verify(stage,days,files,rows,empty,gid)
                need(not DST.exists() and not DST.is_symlink(),"destination appeared")
                stage.rename(DST)
            finally:
                if stage.exists():shutil.rmtree(stage)
        verify(DST,days,files,rows,empty,gid)
    subprocess.run(["runuser","-u","ashare-research","--","test","-r",str(DST/"snapshot-manifest.json")],check=True)
    subprocess.run(["runuser","-u","ashare-research","--","test","!","-w",str(DST)],check=True)
    print("DIVIDEND_SNAPSHOT: PASS")
    print("VERIFIED_SESSIONS:",len(days))
    print("VERIFIED_FILES:",len(files))
    print("ROWS:",rows)
    print("EMPTY_SESSIONS:",empty)
    print("MANIFEST_SHA256:",digest(DST/"snapshot-manifest.json"))
    print("RESEARCH_ACCESS: PASS")
    print("API_REQUESTS: 0")
if __name__=="__main__":main()
