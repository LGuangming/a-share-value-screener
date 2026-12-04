#!/usr/bin/python3
"""Fixed read-only FIN24 report. Never transmit raw logs, credentials or configs."""
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import time
from datetime import date
STATE=Path("/var/lib/ashare-fin24-daily")
OUT=Path("/var/lib/ashare-control-snapshots")
ENV={"PATH":"/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin","HOME":"/root"}
SQL="""
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout='15s';
SELECT jsonb_build_object('db',current_database(),'user',current_user,
 'owner',(SELECT nspowner::regrole::text FROM pg_namespace WHERE nspname='fin24_display'),
 'lab',EXISTS(SELECT 1 FROM pg_namespace WHERE nspname='fin24_lab'),
 'pointer',(SELECT snapshot_id FROM fin24_display.pointer WHERE singleton),
 'active_day',(SELECT market_date FROM fin24_display.snapshots s JOIN fin24_display.pointer p USING(snapshot_id) WHERE p.singleton),
 'active_asof',(SELECT asof FROM fin24_display.snapshots s JOIN fin24_display.pointer p USING(snapshot_id) WHERE p.singleton),
 'scan_day',(SELECT trade_date FROM public.job_runs WHERE job_type='daily_scan' AND status='success' ORDER BY finished_at DESC LIMIT 1));
COMMIT;
"""
def trusted(p,directory=False):
    if p.resolve()!=p:raise ValueError("symlink path")
    for x in (p,*p.parents):
        s=x.stat()
        if s.st_uid!=0 or s.st_mode&0o022:raise ValueError("untrusted path")
    if not (p.is_dir() if directory else p.is_file()):raise ValueError("invalid path")
def call(args,input=None):
    return subprocess.run(args,input=input,text=True,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                          env=ENV,check=True,timeout=25).stdout.strip()
def read_last():
    p=STATE/"last-result.json"
    if not p.exists():return {}
    trusted(p)
    if p.stat().st_mode&0o077 or p.stat().st_size>4*1024*1024:raise ValueError("invalid private result")
    with p.open() as f:
        d=json.load(f); stamp=int(os.fstat(f.fileno()).st_mtime)
    result={"last_result_unix":stamp}
    v=d.get("status")
    result["last_status"]=v if v in ("ALREADY_CURRENT","APPLIED","REHEARSAL_ROLLED_BACK","FINANCIAL_REVIEW_REQUIRED") else "unknown"
    if type(d.get("apply_requested")) is bool:result["apply_requested"]=d["apply_requested"]
    return result
def validate_db(d):
    if d.get("db")!="ashare" or d.get("user")!="postgres" or d.get("owner")!="fin24_display_owner" or d.get("lab") is not False:
        raise ValueError("production identity")
    sid=d.get("pointer")
    if not isinstance(sid,str) or not re.fullmatch(r"[a-f0-9]{64}",sid):raise ValueError("pointer")
    vals={}
    for k in ("active_day","scan_day","active_asof"):
        v=d[k]
        if not isinstance(v,str) or date.fromisoformat(v).isoformat()!=v:raise ValueError("date")
        vals[k]=v
    return {**vals,"snapshot_id":sid}
def collect():
    trusted(STATE,True);trusted(OUT,True)
    r={"status":"LOCAL_FIN24_STATUS_V1","state":"unavailable","captured_unix":int(time.time())}
    try:
        r["timer_active"]=call(["/usr/bin/systemctl","show","ashare-fin24-daily.timer","-p","ActiveState","--value"])=="active"
        v=call(["/usr/bin/systemctl","show","ashare-fin24-daily.service","-p","ActiveState","-p","Result","-p","ExecMainStatus"])
        props=dict(line.split("=",1) for line in v.splitlines())
        r["service_state"]=props["ActiveState"] if props["ActiveState"] in ("inactive","active","activating","deactivating","failed") else "unknown"
        r["service_result"]=props["Result"] if props["Result"] in ("success","exit-code","timeout","signal","resources") else "unknown"
        r["service_exit_code"]=int(props["ExecMainStatus"])
        block=STATE/"financial-review-block.json"
        r["review_block"]=block.exists()
        if r["review_block"]:trusted(block)
        r.update(read_last())
        # The exact production PostgreSQL container used by P3, never lab.
        identity=call(["/usr/bin/docker","inspect","--format",'{{.Name}} {{.State.Running}} {{index .Config.Labels "org.ashare.fin24.lab"}}',"ashare-postgres"])
        if identity.split()[:2]!=["/ashare-postgres","true"] or "isolated-v1" in identity:raise ValueError("container identity")
        d=json.loads(call(["/usr/bin/docker","exec","-i","ashare-postgres","psql","-X","-qAt","-w","-v","ON_ERROR_STOP=1","-U","postgres","-d","ashare","-f","-"],SQL))
        r.update(validate_db(d))
        r["state"]="observed"
    except (ValueError,KeyError,TypeError,OSError,subprocess.SubprocessError):
        # Do not preserve a stale observed status or expose error strings.
        pass
    with tempfile.NamedTemporaryFile(mode="w",dir=OUT,delete=False) as f:
        p=Path(f.name);json.dump(r,f,allow_nan=False);f.write("\n");f.flush()
        os.fchmod(f.fileno(),0o644);os.fsync(f.fileno())
    os.replace(p,OUT/"fin24-status.json")
    print("FIN24 READ-ONLY REPORT:",r["state"])
    return 0 if r["state"]=="observed" else 1
if __name__=="__main__":
    if os.geteuid()!=0:raise SystemExit("local root collector required")
    raise SystemExit(collect())
