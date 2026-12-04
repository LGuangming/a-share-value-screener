#!/bin/bash
# Upgrade an accepted V8 sandbox in place. Never broaden existing target roots.
set -Eeuo pipefail
umask 077
test "$(id -u)" = 0
test "$#" = 2
mode="$1"; rev="$2"
case "$mode" in --check|--approve) ;; *) exit 2 ;; esac
[[ "$rev" =~ ^[a-f0-9]{40}$ ]]
src="$(cd -- "$(dirname -- "$0")" && pwd -P)"
test "$(git -C "$src" rev-parse HEAD)" = "$rev"
test -z "$(git -C "$src" status --porcelain --untracked-files=all)"
dest=/opt/ashare-control
cfg=/etc/ashare-control
spool=/var/lib/ashare-control-spool/operations
units=(ashare-vps-control ashare-research-worker ashare-collection-worker ashare-operations-worker)
grep -q '^VERSION=8 ' "$dest/bridge.py"
test -f "$cfg/operations-worker.json"
test -d "$spool/requests" && test -d "$spool/results"
check="$(mktemp -d /tmp/br04-v9-check.XXXXXX)"
backup=""
active=()
changed=0
finish(){
    rc=$?
    trap - EXIT
    set +e
    if (( rc != 0 && changed )); then
        echo "Restoring V8 program and configuration"
        cp -a "$backup/bridge.py" "$backup/worker.py" "$dest/" || rc=1
        cp -a "$backup/config.json" "$backup/operations-worker.json" "$cfg/" || rc=1
    fi
    for t in "${active[@]}"; do systemctl start "$t" || rc=1; done
    rm -rf -- "$check"
    if [[ -n "$backup" ]]; then echo "Backup: $backup"; fi
    exit "$rc"
}
trap finish EXIT
chmod 0755 "$check"
cp -a "$src/." "$check/"
chmod -R a+rX "$check"
runuser -u ashare-research -- /usr/bin/python3 -B -m unittest discover -s "$check" -p 'test*.py' -v
echo "BR04 V9 OFFLINE CHECK PASS"
if [[ "$mode" == --check ]]; then exit 0; fi
# Check current authorization before changes. Sandbox only; explicit later
# authorization is required for any production research target.
for u in "${units[@]}"; do
    systemctl is-active --quiet "$u.timer" || { echo "Inactive original timer: $u"; exit 1; }
done
for u in "${units[@]}"; do active+=("$u.timer"); done
for t in "${active[@]}"; do systemctl stop "$t"; done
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
    if (( SECONDS >= deadline )); then echo "Workers remain active: ${busy[*]}"; exit 1; fi
    sleep 2
done
/usr/bin/python3 - "$cfg" "$spool" <<'PY'
import json,sys
from pathlib import Path
cfg=Path(sys.argv[1]);spool=Path(sys.argv[2])
b=json.loads((cfg/"config.json").read_text())
w=json.loads((cfg/"operations-worker.json").read_text())
assert b["repository_id"]==w["repository_id"]
assert b["operation_targets"]==w["operation_targets"]
assert set(b["operation_targets"])=={"br04-sandbox"}
assert b["operation_targets"]["br04-sandbox"]["root"]=="/var/lib/ashare-research-work/br04-sandbox"
assert b["inspect_targets"]["br04-sandbox"]["root"]==b["operation_targets"]["br04-sandbox"]["root"]
for p in Path("/var/lib/ashare-control").glob("issue-*.json"):
    if json.loads(p.read_text()).get("delivery")!="closed":
        raise SystemExit("Outstanding Bridge receipt; no upgrade")
for p in (spool/"requests").glob("issue-*.json"):
    r=spool/"results"/p.name
    if not r.is_file() or json.loads(r.read_text()).get("status") not in ("completed","failed","timeout","rejected","interrupted_unknown_do_not_retry"):
        raise SystemExit("Outstanding Operations receipt; no upgrade")
print("BR04 V9 DRAIN AND SCOPE PASS")
PY
backup="$(mktemp -d /root/ashare-br04-v9-backup.XXXXXX)"
cp -a "$dest/bridge.py" "$dest/worker.py" "$cfg/config.json" "$cfg/operations-worker.json" "$backup/"
changed=1
install -o root -g root -m 0644 "$src/bridge.py" "$src/worker.py" "$dest/"
/usr/bin/python3 - "$cfg" <<'PY'
import json,os,shutil,sys
from pathlib import Path
cfg=Path(sys.argv[1])
for name in ("config.json","operations-worker.json"):
    p=cfg/name
    d=json.loads(p.read_text())
    spec=d["operation_targets"]["br04-sandbox"]
    spec["operations"]=sorted(set(spec["operations"])|{"stat","list","repair_directories"})
    tmp=cfg/("."+name+".br04-v9")
    if tmp.exists() or tmp.is_symlink():raise ValueError("Unexpected staging file")
    # cp -a equivalent including ACL/xattrs, ownership and mode.
    import subprocess
    subprocess.run(["cp","-a","--",str(p),str(tmp)],check=True)
    with tmp.open("w") as f:json.dump(d,f,indent=2);f.write("\n");f.flush();os.fsync(f.fileno())
    os.replace(tmp,p)
PY
runuser -u ashare-control -- /usr/bin/python3 -I -c 'import sys;sys.path.insert(0,"/opt/ashare-control");import bridge;assert bridge.VERSION==9;d=bridge.config("/etc/ashare-control/config.json");assert bridge.owner_inspection({"schema":bridge.SCHEMA,"task":"inspect","target":"br04-sandbox","operation":"list","relative":""},d);print("V9 bridge config PASS")'
runuser -u ashare-research -- /usr/bin/python3 -I -c 'import sys;from pathlib import Path;sys.path.insert(0,"/opt/ashare-control");import worker,bridge;d=worker.config(Path("/etc/ashare-control/operations-worker.json"),"operations");r=worker.execute_operation({"schema":bridge.SCHEMA,"task":"inspect","target":"br04-sandbox","operation":"list","relative":""},d);assert r["status"]=="completed";print("V9 owner directory inspection PASS")'
systemctl start ashare-operations-worker.service
echo "BR04 V9 SANDBOX READY"
