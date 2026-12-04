#!/bin/bash
# One-time local root approval. Does not change the Bridge executable.
set -Eeuo pipefail
umask 077
test "$(id -u)" = 0
test "$#" = 2
mode=$1; rev=$2
case "$mode" in --check|--approve) ;; *) exit 2 ;; esac
[[ "$rev" =~ ^[0-9a-f]{40}$ ]]
src=$(cd -- "$(dirname -- "$0")" && pwd -P)
test "$(git -C "$src" rev-parse HEAD)" = "$rev"
test -z "$(git -C "$src" status --porcelain --untracked-files=all)"
dest=/opt/ashare-control
cfg=/etc/ashare-control
grep -q '^VERSION=11 ' "$dest/bridge.py"
# Check required existing permissions and actual paths, never read out secrets.
runuser -u ashare-control -- /usr/bin/python3 -I -c 'import sys;sys.path.insert(0,"/opt/ashare-control");import bridge;d=bridge.config("/etc/ashare-control/config.json");assert bridge.VERSION==11;assert d["async_profiles"]["bt05-h1-v5-baseline"]=="research";assert d["async_profiles"]["bt03-security-audit"]=="research";assert "bt05-v5-run" in d["pipelines"];print("EXISTING BACKTEST AUTHORIZATION PASS")'
bash -n "$src/authorize-production-tasks.sh"
/usr/bin/python3 -B "$src/test_production_authorized_tasks.py"
# root-only existing verified updater; the local plan path does not deploy.
test -f /opt/ashare/scripts/ashare-update.py
test -f /opt/ashare/scripts/ashare-production-deploy.sh
# Establish that the trusted root path chain is not mutable by Bridge/research.
python3 - <<'PY'
from pathlib import Path
for path in map(Path,("/opt/ashare/scripts/ashare-update.py","/opt/ashare/scripts/ashare-production-deploy.sh","/opt/ashare/app/compose.yaml","/opt/ashare/app/compose.loopback.yaml","/opt/ashare/config/.env","/opt/ashare-control","/etc/ashare-control/config.json")):
    assert path.resolve()==path,path
    for p in (path,*path.parents):
        s=p.stat(); assert s.st_uid==0 and not s.st_mode&0o022,p
print("TRUSTED ROOT PATHS PASS")
PY
# Both scripts were reviewed byte-for-byte against the VPS receipts.
sha256sum -c <<'HASHES'
be0c84088409c7e78113003892d1a2e652991a7c09ecc760394c7ece5a51b518  /opt/ashare/scripts/ashare-update.py
08a29bf599c1bc693db99d97a2c9007c594b46c98c4bba0976bdca84c8be1f2c  /opt/ashare/scripts/ashare-production-deploy.sh
HASHES
/usr/bin/python3 /opt/ashare/scripts/ashare-update.py plan 600000.SH 2025
if [[ "$mode" == --check ]]; then echo "LOCAL AUTHORIZATION PREFLIGHT PASS"; exit 0; fi
# Stop timer activation, never stop a running worker. Preserve prior timer state.
units=(ashare-vps-control ashare-research-worker ashare-collection-worker ashare-operations-worker)
active=()
for u in "${units[@]}"; do
    if systemctl is-active --quiet "$u.timer"; then active+=("$u.timer"); fi
done
systemctl is-active --quiet ashare-vps-control.timer
systemctl is-active --quiet ashare-operations-worker.timer
backup=$(mktemp -d /root/ashare-production-auth-backup.XXXXXX)
repair_dropin=/etc/systemd/system/ashare-operations-worker.service.d/60-bt05-v5-repair.conf
repair_root=/var/lib/ashare-research-work/bt05-h1-v3/settlement-v5
changed=0
committed=0
finish(){
    rc=$?
    trap - EXIT
    set +e
    if (( changed && !committed )); then
        systemctl disable --now ashare-authorized-release.timer ashare-authorized-technical.timer
        cp -a "$backup/config.json" "$backup/operations-worker.json" "$cfg/"
        rm -f "$repair_dropin"
        rm -f "$dest/production_authorized_tasks.py"
        for u in ashare-authorized-release ashare-authorized-technical; do rm -f "/etc/systemd/system/$u.service" "/etc/systemd/system/$u.timer"; done
        systemctl daemon-reload
    fi
    for timer in "${active[@]}"; do systemctl start "$timer" || rc=1; done
    echo "Authorization backup: $backup"
    exit "$rc"
}
trap finish EXIT
echo "===== PAUSE TIMER ACTIVATION (NO WORKER TERMINATION) ====="
systemctl stop "${active[@]}"
deadline=$((SECONDS+120))
while :; do
    busy=()
    for u in "${units[@]}"; do
        state="$(systemctl show -p ActiveState --value "$u.service")"
        job="$(systemctl show -p Job --value "$u.service")"
        case "$state" in
            inactive|failed) if [[ -n "$job" && "$job" != 0 ]]; then busy+=("$u"); fi ;;
            *) busy+=("$u") ;;
        esac
    done
    if (( ${#busy[@]} == 0 )); then break; fi
    if (( SECONDS >= deadline )); then
        echo "BLOCK: active workers remain: ${busy[*]}; original timers will be restored"
        exit 1
    fi
    sleep 2
done
echo "WORKER DRAIN PASS"
python3 - <<'PY'
import json
from pathlib import Path
for p in Path("/var/lib/ashare-control").glob("issue-*.json"):
    if json.loads(p.read_text()).get("delivery")!="closed": raise SystemExit("BLOCK: outstanding Bridge receipt")
PY
# Existing installs are never silently overwritten.
for p in "$dest/production_authorized_tasks.py" "$repair_dropin" /etc/systemd/system/ashare-authorized-{release,technical}.{service,timer}; do
    test ! -e "$p" && test ! -L "$p"
done
test -d "$repair_root" && test "$(realpath "$repair_root")" = "$repair_root"
test "$(stat -c %u "$repair_root")" = "$(id -u ashare-research)"
runuser -u ashare-research -- test -w "$repair_root"
cp -a "$cfg/config.json" "$cfg/operations-worker.json" "$backup/"
changed=1
install -d -o root -g root -m 0755 "$(dirname "$repair_dropin")"
printf '[Service]\nReadWritePaths=%s\n' "$repair_root" >"$repair_dropin"
chmod 0644 "$repair_dropin"
install -d -o root -g root -m 0755 /var/lib/ashare-control-snapshots
install -o root -g root -m 0644 "$src/production_authorized_tasks.py" "$dest/production_authorized_tasks.py"
/usr/bin/python3 "$dest/production_authorized_tasks.py" check
for kind in release technical; do
    if [[ "$kind" == release ]]; then action=deploy; calendar='*-*-* *:00/15:00'; else action=screen; calendar='*-*-* 20,21,22:30:00 Asia/Shanghai'; fi
    cat >"/etc/systemd/system/ashare-authorized-$kind.service" <<EOF
[Unit]
Description=A-Share locally authorized fixed $kind task
After=docker.service
Requires=docker.service
[Service]
Type=oneshot
User=root
UMask=0077
ExecStart=/usr/bin/python3 /opt/ashare-control/production_authorized_tasks.py $action
TimeoutStartSec=45min
KillMode=control-group
EOF
    cat >"/etc/systemd/system/ashare-authorized-$kind.timer" <<EOF
[Unit]
Description=A-Share authorized $kind schedule
[Timer]
OnCalendar=$calendar
Persistent=false
AccuracySec=1min
[Install]
WantedBy=timers.target
EOF
    chmod 0644 "/etc/systemd/system/ashare-authorized-$kind.service" "/etc/systemd/system/ashare-authorized-$kind.timer"
done
# Only bounded, root-written report files become readable through existing V11.
python3 - <<'PY'
import json,os,subprocess,tempfile
from pathlib import Path
p=Path("/etc/ashare-control/config.json")
d=json.loads(p.read_text()); reports=d.setdefault("reports",{})
w=Path("/etc/ashare-control/operations-worker.json")
worker=json.loads(w.read_text())
assert d["operation_targets"]==worker["operation_targets"]
target=d["operation_targets"]["bt05-v5"]
assert target["root"]=="/var/lib/ashare-research-work/bt05-h1-v3/settlement-v5"
target["operations"]=sorted(set(target["operations"])|{"mkdir","ensure_directory","repair_directories"})
worker["operation_targets"]["bt05-v5"]=target
for alias,spec in {
 "production-deploy-status":{"kind":"deployment","file":"/var/lib/ashare-control-snapshots/production-deployment.json"},
 "technical-screen-status":{"kind":"progress","file":"/var/lib/ashare-control-snapshots/technical-screen-progress.json"},
}.items():
    if alias in reports and reports[alias]!=spec:raise ValueError("existing report alias conflict")
    reports[alias]=spec
for path,doc in ((p,d),(w,worker)):
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix=".production-auth-");os.close(fd)
    try:
        subprocess.run(["cp","--preserve=mode,ownership","--",str(path),tmp],check=True)
        with open(tmp,"w") as f: json.dump(doc,f,indent=2);f.write("\n");f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
PY
runuser -u ashare-control -- /usr/bin/python3 -I -c 'import sys;sys.path.insert(0,"/opt/ashare-control");import bridge;d=bridge.config("/etc/ashare-control/config.json");assert d["reports"]["production-deploy-status"]["kind"]=="deployment";assert d["reports"]["technical-screen-status"]["kind"]=="progress";print("BRIDGE READ-ONLY REPORT AUTHORIZATION PASS")'
runuser -u ashare-research -- /usr/bin/python3 -I -c 'import sys;from pathlib import Path;sys.path.insert(0,"/opt/ashare-control");import worker;d=worker.config(Path("/etc/ashare-control/operations-worker.json"),"operations");assert "repair_directories" in d["operation_targets"]["bt05-v5"]["operations"];print("BT05 V5 OWNED DIRECTORY REPAIR AUTHORIZATION PASS")'
systemd-analyze verify /etc/systemd/system/ashare-authorized-{release,technical}.{service,timer}
systemctl daemon-reload
# Authorization installs schedules; no immediate service start, image pull or scan.
committed=1
echo "AUTHORIZATION INSTALLED; timers disabled and not started"
echo "Activate only after confirming existing deployment schedules are not duplicated."
echo "Do not duplicate the existing 1Panel production schedule; retain it as manual fallback."
