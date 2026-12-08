#!/usr/bin/python3
"""Root-local P2 activation. Preserve P1 engine, queue, sandbox and history."""
import argparse,copy,fcntl,importlib.util,json,os,re,shutil,subprocess,sys
sys.dont_write_bytecode=True
from pathlib import Path
spec=importlib.util.spec_from_file_location("p1",Path(__file__).with_name("activate-backtest-parameter-v1.py"))
p1=importlib.util.module_from_spec(spec);spec.loader.exec_module(p1)
FUND="13deb654fec8581f26d4fdf84cff0fd450656601"
P1_ENGINE="1ef512f0113f7e8e5cbbc72c0d2b077e827819ea"
DEST=Path("/opt/ashare-backtest-parameter-v2")
DROP=Path("/etc/systemd/system/ashare-backtest-parameter.service.d/20-fundamental-v2.conf")
QUEUE=p1.QUEUE
SETTING="BACKTEST_FUNDAMENTAL_QUEUE_ENABLED"
UNIT=("[Service]\nExecStart=\nExecStart=/usr/bin/python3 -I -B "+str(DEST/"consumer/backtest-parameter-consumer.py")
      +" --root "+str(QUEUE)+" --engine "+str(p1.STAGE/"engine")
      +" --python /opt/ashare-research-runtime/bin/python --research /var/lib/ashare-research-work --fundamental-engine "+str(DEST/"engine")
      +"\nReadOnlyPaths="+str(DEST)+"\n")
def need(ok,msg):p1.need(ok,msg)
def git(repo,*args):
    return subprocess.check_output(["/usr/bin/git","-C",str(repo),*args],env=p1.ENV,stderr=subprocess.DEVNULL)
def checkout(repo,rev):
    p1.trusted(repo)
    need(git(repo,"rev-parse","HEAD").decode().strip()==rev and not git(repo,"status","--porcelain","--untracked-files=all"),"checkout identity or cleanliness")
def transform(s):
    old='      BACKTEST_PARAMETER_QUEUE_ENABLED: "1"\n'
    need(s.count(old)==1 and SETTING not in s and "BACKTEST_PARAMETER_QUEUE_ROOT: /data/backtest-queue" in s,"P1 local Compose drift")
    return s.replace(old,old+'      '+SETTING+': "1"\n',1)
def delta(before,after):
    d=copy.deepcopy(after)
    need(d["services"]["web"]["environment"].pop(SETTING,None)=="1" and d==before,"unrelated Compose delta")
def authenticated():
    script=r'''
const assert=require("node:assert/strict");
(async()=>{
 const base="http://127.0.0.1:3000";
 const req=(p,o={})=>fetch(base+p,{redirect:"manual",signal:AbortSignal.timeout(20000),...o});
 const login=await req("/login",{method:"POST",headers:{"content-type":"application/x-www-form-urlencoded",origin:base,"sec-fetch-site":"same-origin"},body:new URLSearchParams({password:process.env.SITE_ACCESS_PASSWORD,next:"/backtest"})});
 assert.equal(login.status,303);
 const headers={cookie:login.headers.get("set-cookie").split(";")[0]};
 assert.equal((await req("/api/health",{headers})).status,200);
 assert.equal((await req("/api/backtest/jobs")).status,401);
 const jobs=await req("/api/backtest/jobs",{headers});assert.equal(jobs.status,200);assert(Array.isArray((await jobs.json()).jobs));
 for(const [id,ret,dd] of [["netnet_v1","-23.57%","-54.25%"],["quality_momentum_v0","63.47%","-45.85%"],["oversold_reversion_v0","34.33%","-17.26%"],["ma_trend_research_v0","-99.21%","-99.28%"]]){
   const page=await req("/backtest?strategy="+id,{headers});assert.equal(page.status,200);
   const html=await page.text();assert(html.includes(ret)&&html.includes(dd)&&html.includes("自定义组合参数"));
 }
})().catch(()=>{process.exitCode=1});
'''
    p1.run(["/usr/bin/docker","exec","-i","ashare-web-1","/nodejs/bin/node","-"],True,input=script)
def stage(repo,engine,rev):
    need(not DEST.exists() and not DEST.is_symlink(),"P2 stage already exists; inspect before retry")
    need(not DROP.exists() and not DROP.is_symlink(),"P2 drop-in already exists")
    DEST.mkdir(mode=0o755);DEST.chmod(0o755)
    (DEST/"engine").mkdir(mode=0o755);(DEST/"consumer").mkdir(mode=0o755)
    (DEST/"engine").chmod(0o755);(DEST/"consumer").chmod(0o755)
    archive=git(engine,"archive","--format=tar",FUND)
    subprocess.run(["/usr/bin/tar","-xf","-","-C",str(DEST/"engine"),"--no-same-owner"],input=archive,check=True,env=p1.ENV)
    for x in (DEST/"engine").rglob("*"):
        need(not x.is_symlink(),"engine symlink")
        os.chown(x,0,0);os.chmod(x,0o755 if x.is_dir() else 0o644)
    for name in ("backtest-parameter-consumer.py","export-backtest-research.py","export-fundamental-backtest-research.py"):
        p1.atomic(DEST/"consumer"/name,(repo/"ops/vps-control"/name).read_text())
    p1.atomic(DEST/"revisions",rev+"\n"+FUND+"\n")
    p1.run(["/usr/bin/python3","-I","-B","-m","unittest","discover","-s",str(repo/"backend/tests"),"-p","test_backtest_parameter_consumer.py"],True)
    p1.run(["/usr/bin/python3","-I","-B",str(repo/"ops/vps-control/test_backtest_parameter_v2_upgrade.py")],True)
    need((DEST/"engine/ops/research/run-backtest-parameter-v2.py").is_file(),"missing P2 entry")
    p1.run(["/usr/sbin/runuser","-u","ashare-research","--","/usr/bin/test","-r",str(DEST/"engine/ops/research/run-backtest-parameter-v2.py")])
    p1.run(["/usr/sbin/runuser","-u","ashare-research","--","/usr/bin/test","-r","/var/lib/ashare-generic-research-work/issue-6862391135/output/fundamental-signals.jsonl"])
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision");parser.add_argument("engine_checkout",type=Path);parser.add_argument("--activate",action="store_true");a=parser.parse_args()
    need(os.geteuid()==0 and re.fullmatch(r"[0-9a-f]{40}",a.revision),"root and pinned production revision required")
    repo=Path(__file__).resolve().parents[2];checkout(repo,a.revision);checkout(a.engine_checkout,FUND)
    for p in (p1.LOCAL,p1.CONFIG,p1.APP/"compose.yaml",p1.STAGE/"revisions",Path("/etc/systemd/system")/p1.SERVICE,Path("/etc/systemd/system")/p1.TIMER):p1.trusted(p)
    need((p1.STAGE/"revisions").read_text().splitlines()[1]==P1_ENGINE,"P1 engine identity")
    need(shutil.disk_usage(QUEUE).free>=4*1024**3,"disk headroom")
    with os.fdopen(os.open(p1.LOCK,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),"r+") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        live=p1.current(a.revision);before=p1.cfg();p1.match_image(before,live);p1.check_mounts(live,True)
        original=p1.LOCAL.read_text();updated=transform(original)
        need(p1.check_active(p1.TIMER),"P1 timer not active")
        p1.idle()
        if not a.activate:print("P2 PREFLIGHT PASS (no writes)");return
        stage(repo,a.engine_checkout,a.revision)
        p1.atomic(DEST/"compose.original",original,0o600)
        p1.atomic(DEST/"compose.enabled",updated,0o600)
        p1.run(["/usr/bin/systemctl","stop",p1.TIMER])
        drop_changed=False;compose_changed=False
        try:
            p1.idle()
            DROP.parent.mkdir(mode=0o755,exist_ok=True);p1.trusted(DROP.parent)
            p1.atomic(DROP,UNIT);drop_changed=True
            p1.run(["/usr/bin/systemctl","daemon-reload"])
            p1.run(["/usr/bin/systemd-analyze","verify",str(Path("/etc/systemd/system")/p1.SERVICE)],True)
            actual=p1.run(["/usr/bin/systemctl","show","-p","ExecStart","--value",p1.SERVICE],True).stdout
            need(str(DEST/"consumer/backtest-parameter-consumer.py") in actual and str(DEST/"engine") in actual,"P2 worker identity")
            p1.atomic(p1.LOCAL,updated);compose_changed=True
            after=p1.cfg();delta(before,after);p1.match_image(after,live)
            new=p1.recreate(a.revision,live["Image"]);p1.check_mounts(new,True)
            need(SETTING+"=1" in new["Config"]["Env"],"P2 admission flag")
            authenticated()
            p1.run(["/usr/bin/systemctl","start",p1.TIMER]);need(p1.check_active(p1.TIMER),"timer activation failed")
            print("P2 ACTIVATED; four authenticated pages PASS; real queued job acceptance pending")
        except Exception:
            # Preserve queued requests and all historical outputs.
            if compose_changed:
                p1.atomic(p1.LOCAL,original);p1.match_image(p1.cfg(),live);p1.recreate(a.revision,live["Image"])
            if drop_changed:
                need(DROP.read_text()==UNIT,"P2 drop-in drift");DROP.unlink();p1.run(["/usr/bin/systemctl","daemon-reload"])
            p1.run(["/usr/bin/systemctl","start",p1.TIMER])
            raise
if __name__=="__main__":
    try:main()
    except Exception as e:
        print("BLOCK: "+(str(e) if isinstance(e,ValueError) and not isinstance(e,json.JSONDecodeError) else type(e).__name__))
        raise SystemExit(1)
