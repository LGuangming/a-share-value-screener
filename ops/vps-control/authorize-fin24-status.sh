#!/bin/bash
# One-time local root approval; no new remote shell, profile, or database writes.
set -Eeuo pipefail
umask 077
test "$(id -u)" = 0
test "$#" = 2 && test "$1" = --approve
rev=$2
src=$(cd -- "$(dirname -- "$0")" && pwd -P)
test "$(git -C "$src" rev-parse HEAD)" = "$rev"
test -z "$(git -C "$src" status --porcelain --untracked-files=all)"
dest=/opt/ashare-control
cfg=/etc/ashare-control/config.json
service=/etc/systemd/system/ashare-fin24-status.service
timer=/etc/systemd/system/ashare-fin24-status.timer
report=/var/lib/ashare-control-snapshots/fin24-status.json
git -C "$src" show b7bd34f638cdd58c366e5a9ed746a0bb90f864d5:ops/vps-control/bridge.py | cmp - "$dest/bridge.py"
test -d /var/lib/ashare-fin24-daily
for p in "$service" "$timer" "$report" "$dest/fin24_status_report.py"; do test ! -e "$p" && test ! -L "$p"; done
/usr/bin/python3 -B "$src/test_fin24_status_report.py"
backup=$(mktemp -d /root/ashare-fin24-report-backup.XXXXXX)
cp -a "$dest/bridge.py" "$cfg" "$backup/"
systemctl is-active --quiet ashare-vps-control.timer
changed=0
committed=0
finish(){
 rc=$?
 trap - EXIT
 set +e
 if ((changed && !committed)); then
   systemctl disable --now ashare-fin24-status.timer
   systemctl stop ashare-fin24-status.service
   cp -a "$backup/bridge.py" "$dest/bridge.py"
   cp -a "$backup/config.json" "$cfg"
   rm -f "$service" "$timer" "$report" "$dest/fin24_status_report.py"
   systemctl daemon-reload
 fi
 systemctl start ashare-vps-control.timer || rc=1
 echo "Backup: $backup"
 exit "$rc"
}
trap finish EXIT
systemctl stop ashare-vps-control.timer
deadline=$((SECONDS+60))
while :; do
 state=$(systemctl show ashare-vps-control.service -p ActiveState --value)
 job=$(systemctl show ashare-vps-control.service -p Job --value)
 if [[ "$state" == inactive || "$state" == failed ]] && [[ -z "$job" || "$job" == 0 ]]; then break; fi
 if ((SECONDS>=deadline)); then echo "BLOCK: Bridge active"; exit 1; fi
 sleep 2
done
changed=1
stage=$(mktemp "$dest/.bridge-fin24-XXXXXX")
install -o root -g root -m 0644 "$src/bridge.py" "$stage"
mv -f "$stage" "$dest/bridge.py"
install -o root -g root -m 0644 "$src/fin24_status_report.py" "$dest/fin24_status_report.py"
/usr/bin/python3 - "$cfg" <<'PY'
import json,os,subprocess,sys,tempfile
from pathlib import Path
p=Path(sys.argv[1]);d=json.loads(p.read_text())
reports=d.setdefault("reports",{})
assert "fin24-status" not in reports
reports["fin24-status"]={"kind":"fin24_status","file":"/var/lib/ashare-control-snapshots/fin24-status.json"}
fd,tmp=tempfile.mkstemp(dir=p.parent,prefix=".fin24-report-");os.close(fd)
try:
    subprocess.run(["cp","--preserve=mode,ownership","--",str(p),tmp],check=True)
    with open(tmp,"w") as f:
        json.dump(d,f,indent=2);f.write("\n");f.flush();os.fsync(f.fileno())
    os.replace(tmp,p)
finally:
    if os.path.exists(tmp):os.unlink(tmp)
PY
cat >"$service" <<'EOF'
[Unit]
Description=FIN24 bounded read-only production status
After=docker.service
[Service]
Type=oneshot
User=root
UMask=0077
ExecStart=/usr/bin/python3 -I -B /opt/ashare-control/fin24_status_report.py
TimeoutStartSec=150
NoNewPrivileges=yes
EOF
cat >"$timer" <<'EOF'
[Unit]
Description=Refresh FIN24 read-only status snapshot
[Timer]
OnBootSec=2min
OnUnitInactiveSec=5min
AccuracySec=30s
[Install]
WantedBy=timers.target
EOF
chmod 644 "$service" "$timer"
systemd-analyze verify "$service" "$timer"
systemctl daemon-reload
systemctl start ashare-fin24-status.service
runuser -u ashare-control -- /usr/bin/python3 -I -B -c 'import sys;from pathlib import Path;sys.path.insert(0,"/opt/ashare-control");import bridge;d=bridge.config("/etc/ashare-control/config.json");assert d["reports"]["fin24-status"]["kind"]=="fin24_status";r=bridge.clean_report("fin24_status",bridge.bounded_json(Path("/var/lib/ashare-control-snapshots/fin24-status.json")));assert r["state"]=="observed";print(bridge.dump(r))'
systemctl enable --now ashare-fin24-status.timer
committed=1
echo "FIN24 READ-ONLY AUTHORIZATION PASS"
