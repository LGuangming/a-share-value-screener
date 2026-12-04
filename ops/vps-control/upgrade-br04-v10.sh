#!/bin/bash
# V10 in-place upgrade; optional separately approved BT05 read-only inspection.
set -Eeuo pipefail
umask 077
test "$(id -u)" = 0
test "$#" = 2
mode="$1"; rev="$2"
case "$mode" in --check|--approve|--approve-bt05-readonly) ;; *) exit 2 ;; esac
[[ "$rev" =~ ^[a-f0-9]{40}$ ]]
src="$(cd -- "$(dirname -- "$0")" && pwd -P)"
test "$(git -C "$src" rev-parse HEAD)" = "$rev"
test -z "$(git -C "$src" status --porcelain --untracked-files=all)"
dest=/opt/ashare-control
cfg=/etc/ashare-control
spool=/var/lib/ashare-control-spool/operations
units=(ashare-vps-control ashare-research-worker ashare-collection-worker ashare-operations-worker)
grep -q '^VERSION=9 ' "$dest/bridge.py"
test -f "$cfg/operations-worker.json"
test -d "$spool/requests" && test -d "$spool/results"
check="$(mktemp -d /tmp/br04-v10-check.XXXXXX)"
backup=""
active=()
changed=0
finish(){
    rc=$?
    trap - EXIT
    set +e
    if (( rc != 0 && changed )); then
        echo "Restoring V9 program and configuration"
        cp -a "$backup/bridge.py" "$backup/worker.py" "$dest/" || rc=1
        cp -a "$backup/config.json" "$backup/operations-worker.json" "$cfg/" || rc=1
        rm -f -- "$cfg/.config.json.br04-v10" "$cfg/.operations-worker.json.br04-v10"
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
echo "BR04 V10 OFFLINE CHECK PASS"
if [[ "$mode" == --check ]]; then exit 0; fi
# Optional BT05 scope is read-only. No live job, database or deployment command.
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
print("BR04 V10 DRAIN AND SCOPE PASS")
PY
backup="$(mktemp -d /root/ashare-br04-v10-backup.XXXXXX)"
cp -a "$dest/bridge.py" "$dest/worker.py" "$cfg/config.json" "$cfg/operations-worker.json" "$backup/"
changed=1
install -o root -g root -m 0644 "$src/bridge.py" "$src/worker.py" "$dest/"
bt05=""
if [[ "$mode" == --approve-bt05-readonly ]]; then
    candidate=/var/lib/ashare-research-work/bt05-h1-v3/settlement-v5
    if [[ -d "$candidate" ]] && runuser -u ashare-research -- /usr/bin/python3 -I -c 'import sys;from pathlib import Path;sys.path.insert(0,"/opt/ashare-control");import bridge,os;p=Path(sys.argv[1]);assert p.resolve()==p;os.close(bridge.open_local(p,True))' "$candidate"; then
        bt05="$candidate"
    else
        echo "BT05 READ-ONLY SCOPE SKIPPED: target unavailable; sandbox upgrade continues"
    fi
fi
/usr/bin/python3 - "$cfg" "$bt05" <<'PY'
import json,os,subprocess,sys
from pathlib import Path
cfg=Path(sys.argv[1]);bt05=sys.argv[2]
for name in ("config.json","operations-worker.json"):
    p=cfg/name
    d=json.loads(p.read_text())
    spec=d["operation_targets"]["br04-sandbox"]
    spec["operations"]=sorted(set(spec["operations"])|{"verify_directory","run_plan","plan_status"})
    spec["plans"]=["sandbox-health"]
    if bt05:
        d["operation_targets"]["bt05-v5"]={"root":bt05,"operations":["stat","list","log_summary","hash_file","verify_directory","run_plan","plan_status"],"plans":["bt05-v5-health"]}
        if name=="config.json":
            d.setdefault("inspect_targets",{})["bt05-v5"]={"root":bt05,"operations":["stat","list","log_summary"]}
    if name=="operations-worker.json":
        d["plans"]={"sandbox-health":{"target":"br04-sandbox","interval_seconds":900,"steps":[
            {"operation":"ensure_directory","relative":"v10-health","mode":"0700"},
            {"operation":"verify_directory","relative":"v10-health","mode":"0700"}]}}
        if bt05:
            d["plans"]["bt05-v5-health"]={"target":"bt05-v5","interval_seconds":1800,"steps":[
                {"operation":"stat","relative":""},{"operation":"verify_directory","relative":"signals","mode":"0700"}]}
    tmp=cfg/("."+name+".br04-v10")
    if tmp.exists() or tmp.is_symlink():raise ValueError("Unexpected staging file")
    subprocess.run(["cp","-a","--",str(p),str(tmp)],check=True)
    with tmp.open("w") as f:json.dump(d,f,indent=2);f.write("\n");f.flush();os.fsync(f.fileno())
    os.replace(tmp,p)
PY
runuser -u ashare-control -- /usr/bin/python3 -I -c 'import sys;sys.path.insert(0,"/opt/ashare-control");import bridge;assert bridge.VERSION==10;d=bridge.config("/etc/ashare-control/config.json");assert bridge.owner_inspection({"schema":bridge.SCHEMA,"task":"inspect","target":"br04-sandbox","operation":"list","relative":""},d);print("V10 bridge config PASS")'
runuser -u ashare-research -- /usr/bin/python3 -I -c 'import sys;from pathlib import Path;sys.path.insert(0,"/opt/ashare-control");import worker,bridge;d=worker.config(Path("/etc/ashare-control/operations-worker.json"),"operations");r=worker.execute_operation({"schema":bridge.SCHEMA,"task":"inspect","target":"br04-sandbox","operation":"list","relative":""},d);assert r["status"]=="completed";print("V10 owner inspection PASS")'
systemctl start ashare-operations-worker.service
# Validate actual systemd execution, not just config or ordinary runuser.
# The first periodic plan may be the read-only BT05 plan if enabled.
for i in 1 2; do
    if test -f "$spool/results/plan-sandbox-health.json"; then break; fi
    systemctl start ashare-operations-worker.service
done
/usr/bin/python3 - "$spool" <<'PY'
import json,sys
from pathlib import Path
p=Path(sys.argv[1])/"results"/"plan-sandbox-health.json"
d=json.loads(p.read_text())
assert d["status"]=="completed" and d["steps_completed"]==2 and d["verified_steps"]==1
print("V10 SYSTEMD PERIODIC REPAIR AND VERIFY PASS")
PY
if [[ -n "$bt05" ]]; then echo "BT05 V5 READ-ONLY SCOPE ENABLED"; fi
echo "BR04 V10 READY; periodic plans enabled; no live research mutation or remote root deployment authorized"
