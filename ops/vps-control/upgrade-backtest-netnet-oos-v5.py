#!/usr/bin/python3
"""Root-local upgrade preserving all P1–V4 engines and queued history."""
import argparse,fcntl,importlib.util,os,re,shutil,subprocess,sys
from pathlib import Path
sys.dont_write_bytecode=True
spec=importlib.util.spec_from_file_location("v4",Path(__file__).with_name("upgrade-backtest-netnet-date-v4.py"))
v4=importlib.util.module_from_spec(spec);spec.loader.exec_module(v4)
v3,p2,p1=v4.v3,v4.p2,v4.p1
REV="af8b9996950d314c79612a20dc3ec8b7f830d95b"
DEST=Path("/opt/ashare-backtest-parameter-netnet-oos-v5")
DROP=v4.DROP.with_name("50-netnet-oos-v5.conf")
MARKER=p1.QUEUE/"results/oos-v5-ready.json"
ENTRY="ops/research/run-oos-netnet-date-projected.py"
UNIT=v4.UNIT.replace(str(v4.DEST/"consumer/backtest-parameter-consumer.py"),str(DEST/"consumer/backtest-parameter-consumer.py")).replace("\nReadOnlyPaths="," --netnet-oos-engine "+str(DEST/"engine")+"\nReadOnlyPaths=",1)+"ReadOnlyPaths="+str(DEST)+"\n"
def need(ok,msg):p1.need(ok,msg)
def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument("web_revision");a.add_argument("engine_checkout",type=Path);a.add_argument("--activate",action="store_true");a=a.parse_args()
    need(os.geteuid()==0 and re.fullmatch("[0-9a-f]{40}",a.web_revision),"root and pinned source required")
    repo=Path(__file__).resolve().parents[2]
    p2.checkout(repo,a.web_revision);p2.checkout(a.engine_checkout,REV)
    p1.trusted(v4.DROP);p1.trusted(v4.DEST/"revisions")
    need(v4.DROP.read_text()==v4.UNIT and v4.DEST.joinpath("revisions").read_text().splitlines()[1]==v4.REV,"V4 identity")
    need(MARKER.parent.resolve(strict=True)==MARKER.parent and not MARKER.exists() and not MARKER.is_symlink(),"V5 readiness already present")
    need(not DEST.exists() and not DEST.is_symlink() and not DROP.exists() and not DROP.is_symlink(),"V5 already staged")
    need(shutil.disk_usage(p1.QUEUE).free>=4*1024**3,"disk headroom")
    with os.fdopen(os.open(p1.LOCK,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),"r+") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        need(p1.check_active(p1.TIMER),"timer inactive")
        need(not p1.check_active(p1.SERVICE),"active parameter job")
        p1.run(["/usr/bin/python3","-I","-B","-m","unittest","discover","-s",str(repo/"backend/tests"),"-p","test_backtest_parameter_consumer.py"],True)
        if not a.activate:print("V5 PREFLIGHT PASS");return
        p1.run(["/usr/bin/systemctl","stop",p1.TIMER])
        changed=False;created=False
        try:
            need(not p1.check_active(p1.SERVICE),"active parameter job")
            DEST.mkdir(mode=0o755);created=True;DEST.chmod(0o755)
            for name in ("engine","consumer"):
                x=DEST/name;x.mkdir(mode=0o755);x.chmod(0o755)
            archive=p2.git(a.engine_checkout,"archive","--format=tar",REV)
            subprocess.run(["/usr/bin/tar","-xf","-","-C",str(DEST/"engine"),"--no-same-owner"],input=archive,check=True,env=p1.ENV)
            for x in (DEST/"engine").rglob("*"):
                need(not x.is_symlink(),"engine symlink");os.chown(x,0,0);os.chmod(x,0o755 if x.is_dir() else 0o644)
            for name in ("backtest-parameter-consumer.py","export-backtest-research.py","export-fundamental-backtest-research.py"):
                p1.atomic(DEST/"consumer"/name,(repo/"ops/vps-control"/name).read_text())
            p1.atomic(DEST/"revisions",a.web_revision+"\n"+REV+"\n")
            p1.run(["/usr/sbin/runuser","-u","ashare-research","--","/usr/bin/test","-r",str(DEST/"engine"/ENTRY)])
            p1.atomic(DROP,UNIT);changed=True
            p1.run(["/usr/bin/systemctl","daemon-reload"])
            p1.run(["/usr/bin/systemd-analyze","verify",str(Path("/etc/systemd/system")/p1.SERVICE)],True)
            actual=p1.run(["/usr/bin/systemctl","show","-p","ExecStart","--value",p1.SERVICE],True).stdout
            need(all(x in actual for x in (str(DEST/"consumer/backtest-parameter-consumer.py"),"--netnet-oos-engine",str(DEST/"engine"),str(v4.DEST/"engine"),str(v3.DEST/"engine"),str(p2.DEST/"engine"))),"V5 worker identity")
            p1.run(["/usr/bin/systemctl","start",p1.TIMER]);need(p1.check_active(p1.TIMER),"timer start")
            p1.atomic(MARKER,'{"schema":"ashare-oos-worker-ready-v1","engine_revision":"'+REV+'"}\n',0o644)
            print("V5 WORKER ACTIVE; OOS date submission ready after Web release")
        except BaseException:
            MARKER.unlink(missing_ok=True)
            if changed:
                need(DROP.read_text()==UNIT,"drop-in drift");DROP.unlink();p1.run(["/usr/bin/systemctl","daemon-reload"])
            if created:shutil.rmtree(DEST)
            p1.run(["/usr/bin/systemctl","start",p1.TIMER])
            raise
if __name__=="__main__":main()
