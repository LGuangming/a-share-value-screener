"""Production scheduler adapter: private configuration, durable review block.

This command runs after existing scans; it never launches a duplicate scan.
A financial review block is retained across timer invocations, preventing
repeated disclosure/task calls until the operator resolves the block.
"""
import argparse
import fcntl
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
from datetime import datetime,timezone
import uuid
try:
    from . import fin24_production_daily as daily
except ImportError:
    import fin24_production_daily as daily

s=daily.s
PATHS=("snapshot","weekend","raw","base","reader","diagnostics")
SHAS=("snapshot_sha","source_sha","financial_sha","diagnostics_sha","h_sha")

def private(path,directory=False):
    s.require(path.is_absolute() and path.resolve()==path and
              (path.is_dir() if directory else path.is_file()) and
              path.stat().st_uid==0 and not path.stat().st_mode&0o077,
              "root-owned private path required")

def load_config(path):
    private(path)
    doc=s.decode(path.read_bytes())
    s.require(set(doc)==set(PATHS+SHAS+("schema",)) and
              doc["schema"]=="fin24-production-daily-config-v1","configuration schema")
    for k in PATHS:
        p=Path(doc[k])
        s.require(p.is_absolute() and p.resolve()==p and p.is_dir(),"invalid input directory: "+k)
        doc[k]=p
    for k in SHAS:s.require(s.SHA.fullmatch(doc[k]),"invalid pinned input: "+k)
    doc.pop("schema")
    return doc

def write(path,doc):
    fd,tmp=tempfile.mkstemp(prefix=".fin24-",dir=path.parent)
    with os.fdopen(fd,"w") as stream:
        json.dump(doc,stream,indent=2);stream.write("\n");stream.flush();os.fsync(stream.fileno())
    os.replace(tmp,path)

def run(config,state,apply):
    private(state,True)
    values=load_config(config)
    with (state/"scheduler.lock").open("a") as fd:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        block=state/"financial-review-block.json"
        if block.exists():
            private(block)
            result=s.decode(block.read_bytes())
            print(json.dumps(result,indent=2))
            return 3
        stamp=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")+"-"+uuid.uuid4().hex[:8]
        output=state/"runs"/stamp
        args=SimpleNamespace(**values,output=output,apply=apply)
        result=daily.run(args)
        report={**result,"run_directory":str(output),"apply_requested":apply}
        if output.exists():write(output/"daily-report.json",report)
        write(state/"last-result.json",report)
        if result["status"]=="FINANCIAL_REVIEW_REQUIRED":
            write(block,report)
            print(json.dumps(report,indent=2))
            return 3
        print(json.dumps(report,indent=2))
        return 0

def main():
    os.umask(0o077)
    s.require(os.geteuid()==0,"root operator required")
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config",type=Path,required=True)
    p.add_argument("--state",type=Path,required=True)
    p.add_argument("--apply",action="store_true")
    x=p.parse_args()
    raise SystemExit(run(x.config,x.state,x.apply))

if __name__=="__main__":main()
