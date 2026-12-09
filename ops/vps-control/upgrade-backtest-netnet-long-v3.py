#!/usr/bin/python3
"""Install the already-tested long Net-Net engine beside P2; preserve old jobs.
Run locally as root, before deploying the matching web revision.
"""
import argparse,fcntl,importlib.util,os,re,shutil,subprocess
from pathlib import Path
s=importlib.util.spec_from_file_location("p2",Path(__file__).with_name("upgrade-backtest-parameter-v2.py"))
p2=importlib.util.module_from_spec(s);s.loader.exec_module(p2)
p1=p2.p1
REV="15ea25de3b1daf6c08c0f5c67fb1d45f00eed9d6"
DEST=Path("/opt/ashare-backtest-parameter-netnet-v3")
DROP=p2.DROP.with_name("30-netnet-long-v3.conf")
UNIT=p2.UNIT.replace(str(p2.DEST/"consumer/backtest-parameter-consumer.py"),str(DEST/"consumer/backtest-parameter-consumer.py")).replace("\nReadOnlyPaths=", " --netnet-long-engine "+str(DEST/"engine")+"\nReadOnlyPaths=")+"ReadOnlyPaths="+str(DEST)+"\n"
def need(ok,msg):p1.need(ok,msg)
def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument("web_revision");a.add_argument("engine_checkout",type=Path);a.add_argument("--activate",action="store_true");a=a.parse_args()
    need(os.geteuid()==0 and re.fullmatch(r"[0-9a-f]{40}",a.web_revision),"root and pinned checkout required")
    repo=Path(__file__).resolve().parents[2]
    p2.checkout(repo,a.web_revision);p2.checkout(a.engine_checkout,REV)
    p1.trusted(p2.DROP);p1.trusted(p2.DEST/"revisions")
    need(p2.DROP.read_text()==p2.UNIT and p2.DEST.joinpath("revisions").read_text().splitlines()[1]==p2.FUND,"P2 identity")
    need(not DEST.exists() and not DROP.exists(),"V3 already staged")
    need(shutil.disk_usage(p1.QUEUE).free>=4*1024**3,"disk headroom")
    with os.fdopen(os.open(p1.LOCK,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),"r+") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        need(p1.check_active(p1.TIMER),"timer inactive")
        p1.run(["/usr/bin/python3","-I","-B","-m","unittest","discover","-s",str(repo/"backend/tests"),"-p","test_backtest_parameter_consumer.py"],True)
        if not a.activate:print("V3 PREFLIGHT PASS");return
        p1.run(["/usr/bin/systemctl","stop",p1.TIMER])
        changed=False
        try:
            need(not p1.check_active(p1.SERVICE),"active parameter job")
            DEST.mkdir(mode=0o755)
            (DEST/"engine").mkdir(mode=0o755);(DEST/"consumer").mkdir(mode=0o755)
            archive=p2.git(a.engine_checkout,"archive","--format=tar",REV)
            subprocess.run(["/usr/bin/tar","-xf","-","-C",str(DEST/"engine"),"--no-same-owner"],input=archive,check=True,env=p1.ENV)
            for x in (DEST/"engine").rglob("*"):
                need(not x.is_symlink(),"engine symlink");os.chown(x,0,0);os.chmod(x,0o755 if x.is_dir() else 0o644)
            for name in ("backtest-parameter-consumer.py","export-backtest-research.py","export-fundamental-backtest-research.py"):
                p1.atomic(DEST/"consumer"/name,(repo/"ops/vps-control"/name).read_text())
            p1.atomic(DEST/"revisions",a.web_revision+"\n"+REV+"\n")
            p1.run(["/usr/sbin/runuser","-u","ashare-research","--","/usr/bin/test","-r",str(DEST/"engine/ops/research/run-backtest-parameter-v2.py")])
            p1.atomic(DROP,UNIT);changed=True
            p1.run(["/usr/bin/systemctl","daemon-reload"])
            p1.run(["/usr/bin/systemd-analyze","verify",str(Path("/etc/systemd/system")/p1.SERVICE)],True)
            actual=p1.run(["/usr/bin/systemctl","show","-p","ExecStart","--value",p1.SERVICE],True).stdout
            need(str(DEST/"consumer/backtest-parameter-consumer.py") in actual and "--netnet-long-engine" in actual and str(p2.DEST/"engine") in actual,"worker identity")
            p1.run(["/usr/bin/systemctl","start",p1.TIMER])
            need(p1.check_active(p1.TIMER),"timer start")
            print("V3 WORKER ACTIVE; deploy matching Web only after this result; queued job acceptance pending")
        except BaseException:
            if changed:
                need(DROP.read_text()==UNIT,"drop-in drift");DROP.unlink()
                p1.run(["/usr/bin/systemctl","daemon-reload"])
            p1.run(["/usr/bin/systemctl","start",p1.TIMER])
            raise
if __name__=="__main__":main()
