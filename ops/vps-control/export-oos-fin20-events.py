#!/usr/bin/env python3
"""Local, read-only FIN20 -> OOS financial event handoff. No provider or DB writes.
Pass the already-reviewed FIN20 snapshot and its exact manifest SHA256.
Only the versions/calendar tables are read; no latest-only finance substitution.
"""
import argparse,json,os,pwd,sys,tempfile,shutil,re,stat,hashlib
from datetime import date
from pathlib import Path
from collections import Counter,defaultdict
SRC=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(SRC/"backend"))
from value_screener import fundamental_backtest_signals as fs,backtest_financial_daily as fd
from value_screener.technical_research import sha256,write_new
from value_screener import bt04_research as bt04
DEST=Path("/var/lib/ashare-research-work/oos-2026-financial-events-v1")
def need(ok,msg):
    if not ok:raise ValueError(msg)
def read(p):return json.loads(p.read_text())
def trusted(p):
    need(p.resolve(strict=True)==p,"noncanonical trusted path")
    for x in (p,*p.parents):
        s=x.stat();need(s.st_uid==0 and not s.st_mode&0o022,"untrusted administrative path")
def verified_copy(root,relative,dest,expected,size=None):
    # Treat the shared archive as data, never executable input. Traverse each
    # component without following symlinks, then authenticate the copied bytes.
    rel=Path(relative)
    need(not rel.is_absolute() and rel.parts and ".." not in rel.parts,"unsafe source relative path")
    need(root.is_absolute() and ".." not in root.parts,"unsafe archive root")
    need(re.fullmatch("[0-9a-f]{64}",expected) is not None,"invalid source digest")
    flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW
    directory=os.open("/",flags)
    try:
        for part in (*root.parts[1:],*rel.parts[:-1]):
            fd=os.open(part,flags,dir_fd=directory);os.close(directory);directory=fd
        fd=os.open(rel.name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=directory)
        with os.fdopen(fd,"rb") as src:
            st=os.fstat(src.fileno())
            need(stat.S_ISREG(st.st_mode),"source is not a regular file")
            limit=64*1024*1024 if size is None else size
            need(type(limit) is int and 0<st.st_size<=limit and (size is None or st.st_size==size),"source size mismatch")
            target=dest/rel;target.parent.mkdir(parents=True,exist_ok=True)
            h=hashlib.sha256();n=0
            with target.open("xb") as out:
                while chunk:=src.read(1024*1024):
                    n+=len(chunk);need(n<=limit,"source grew during copy")
                    h.update(chunk);out.write(chunk)
            need(n==st.st_size and h.hexdigest()==expected,"copied source digest mismatch")
    finally:os.close(directory)

def stage_verified_archive(root,expected,dest):
    verified_copy(root,"manifest.json",dest,expected)
    m=read(dest/"manifest.json")
    need(m["state"]=="financial_snapshot_staged_not_pit_certified" and m["pit_certified"] is False,"FIN20 schema")
    seen=set()
    for name in ("versions","calendar"):
        for part in m["layers"]["ledger"]["tables"][name]["partitions"]:
            for item in part["files"]:
                rel=item["path"]
                need(rel not in seen,"duplicate source path");seen.add(rel)
                verified_copy(root,rel,dest,item["sha256"],item["bytes"])
    need(seen,"no ledger source files")
    return len(seen)

# FIN19-compatible distinction: metadata differences are not financial
# conflicts. Never merge complementary reports or guess a conflict winner.
META={"ts_code","end_date","ann_date","f_ann_date","report_type","comp_type","end_type","update_flag"}
def normalize_versions(rows,kind,stats):
    groups=defaultdict(list);out=[]
    for row in rows:
        period,disclosed,status=fd.evidence(row,kind)
        if not period or not disclosed or status=="non_consolidated_or_unknown":
            out.append(row);continue
        groups[(period,disclosed)].append(row)
    for key,rs in groups.items():
        if len(rs)==1:out.extend(rs);continue
        values={};conflict=False;types={}
        for row in rs:
            for k in ("f_ann_date","comp_type","end_type"):
                v=row.get(k)
                if v is None or v=="":continue
                v=str(v)
                if k in types and types[k]!=v:conflict=True
                types[k]=v
            for k,v in row.items():
                if k in META or v is None:continue
                if k in values and (values[k]!=v or isinstance(v,bool)!=isinstance(values[k],bool)):
                    conflict=True
                else:values[k]=v
        if conflict:
            stats["non_null_value_or_identity_conflict"]+=1;out.extend(rs);continue
        # Select a real existing record covering all available strategy inputs.
        # Do not fill any field using another record.
        required={k:values[k] for k in fs.FIELDS[kind] if k in values}
        candidates=[r for r in rs if all(k in r and r[k] is not None and r[k]==v for k,v in required.items())
            and all(str(r.get(k))==v for k,v in types.items())
            and fd.evidence(r,kind)[2]=="candidate_not_pit_certified"]
        if not candidates:
            stats["no_complete_consistent_source_row"]+=1;out.extend(rs);continue
        row=min(candidates,key=lambda r:(-sum(v is not None for k,v in r.items() if k not in META),json.dumps(r,sort_keys=True,separators=(",",":"),allow_nan=False)))
        stats["consistent_existing_row_selected"]+=1;stats["equivalent_versions_removed"]+=len(rs)-1
        out.append(row)
    return out

def export(root,expected,stage):
    mp=root/"manifest.json";need(sha256(mp)==expected,"manifest identity")
    m=read(mp);need(m["state"]=="financial_snapshot_staged_not_pit_certified" and m["pit_certified"] is False,"FIN20 schema")
    cutoff=date.fromisoformat(m["asof"]);need(cutoff>=date(2026,10,31),"financial source too old")
    layer=m["layers"]["ledger"];files={};seen={}
    for table in ("versions","calendar"):
        t=layer["tables"][table];ps=[]
        for part in t["partitions"]:
            for item in part["files"]:
                q=root/item["path"]
                need(q.is_relative_to(root) and q.resolve()==q and q.is_file() and q.stat().st_size==item["bytes"] and sha256(q)==item["sha256"],"FIN20 source file")
                need(q not in seen,"duplicate file");seen[q]=item["sha256"];ps.append(str(q))
        need(ps,"missing ledger table");files[table]=ps
    db=bt04.connect(stage)
    try:
        for t in files:
            n=db.execute("SELECT count(*) FROM read_parquet(?,hive_partitioning=false)",[files[t]]).fetchone()[0]
            need(n==layer["tables"][t]["rows"],"ledger row count")
        cal=defaultdict(set)
        for c,period,actual in db.execute("SELECT code,period,actual_date FROM read_parquet(?,hive_partitioning=false) WHERE period >= '20240930'",[files["calendar"]]).fetchall():
            d=fd.parsed(actual)
            if d is not None and d<=cutoff:cal[(c,period)].add(d)
        coverage={};exports={}
        for kind in fs.FIELDS:
            cur=db.execute("SELECT code,payload FROM read_parquet(?,hive_partitioning=false) WHERE api=? AND period >= '20240930' AND period <= '20260930' AND regexp_full_match(code,?) ORDER BY code,period,candidate_date,row_hash",[files["versions"],kind,bt04.MAIN_SQL])
            counts=Counter();versions=Counter();codes=defaultdict(set);last=None;rows=[];target=stage/(kind+"-events.jsonl")
            with target.open("x") as f:
                def flush(c,rs):
                    if not rs:return
                    for available,period,disclosed,version,status,*metrics in fs.enriched_events(normalize_versions(rs,kind,versions),kind,cal):
                        if available>date(2026,12,4) or available>cutoff:continue
                        record={"ts_code":c,"available":available.isoformat(),"period":period.isoformat() if period else None,"disclosed":disclosed.isoformat() if disclosed else None,"version":version,"status":status,**dict(zip(fs.FIELDS[kind],metrics))}
                        f.write(json.dumps(record,allow_nan=False,separators=(",",":"))+"\n")
                        counts[status]+=1
                        if status==fs.VALID and period:codes[period.strftime("%Y%m%d")].add(c)
                while batch:=cur.fetchmany(2048):
                    for c,payload in batch:
                        if last is not None and c!=last:flush(last,rows);rows=[]
                        last=c;row=json.loads(payload);need(row["ts_code"]==c,"payload code");rows.append(row)
                if last is not None:flush(last,rows)
            coverage[kind]={"statuses":dict(counts),"version_resolution":dict(versions),"codes_by_period":{p:len(v) for p,v in sorted(codes.items())}}
            exports[kind]={"path":target.name,"sha256":sha256(target),"rows":sum(counts.values())}
        need(sha256(mp)==expected and all(sha256(q)==h for q,h in seen.items()),"input drift")
        report={"schema":"oos-fin20-financial-events-v1","formal_backtest_ready":False,"pit_certified":False,"version_policy":"consistent_existing_source_row_no_merge_v1","source_manifest_sha256":expected,"source_cutoff":cutoff.isoformat(),"holdout_end":"2026-12-04","full_holdout_cutoff":cutoff>=date(2026,12,4),"coverage":coverage,"files":exports}
        write_new(stage/"snapshot-manifest.json",report)
    finally:db.close()
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("snapshot",type=Path);p.add_argument("manifest_sha256");p.add_argument("--publish",action="store_true");a=p.parse_args()
    need(os.geteuid()==0 and re.fullmatch("[0-9a-f]{64}",a.manifest_sha256),"local administrator and pinned manifest")
    root=a.snapshot;trusted(SRC)
    need(root.is_absolute() and root.parent==Path("/opt/ashare/archive/a-share-backtest/financial_snapshots") and root.resolve(strict=True)==root,"only canonical managed FIN20 snapshots")
    need(not DEST.exists() and not DEST.is_symlink(),"existing immutable snapshot; inspect instead of overwrite")
    stage=Path(tempfile.mkdtemp(prefix=".oos-financial-",dir=DEST.parent))
    try:
        with tempfile.TemporaryDirectory(prefix="ashare-fin20-verified-",dir="/root") as tmp:
            private=Path(tmp);trusted(private)
            n=stage_verified_archive(root,a.manifest_sha256,private)
            print("VERIFIED_LEDGER_FILES:",n,flush=True)
            report=export(private,a.manifest_sha256,stage)
        print(json.dumps(report,ensure_ascii=False,indent=2))
        required=("20250930","20251231","20260331","20260630","20260930")
        need(all(report["coverage"][k]["codes_by_period"].get(p,0)>0 for k in fs.FIELDS for p in required),"missing required report periods")
        if not a.publish:
            print("PREFLIGHT ONLY; no research snapshot installed");return
        install(stage)
    finally:
        if stage.exists():shutil.rmtree(stage)

def install(stage):
    need(not DEST.exists() and not DEST.is_symlink(),"existing immutable snapshot; inspect instead of overwrite")
    gid=pwd.getpwnam("ashare-research").pw_gid
    for item in stage.iterdir():
        need(item.is_file() and not item.is_symlink(),"unexpected staging file")
        os.chown(item,0,gid);item.chmod(0o440)
    os.chown(stage,0,gid);stage.chmod(0o550);stage.rename(DEST)
    print("FIN20 EVENTS INSTALLED")
if __name__=="__main__":main()
