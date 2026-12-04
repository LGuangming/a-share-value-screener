#!/bin/bash
# Explicit one-time upgrade. Reuse already approved worker profiles only.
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
grep -q '^VERSION=10 ' "$dest/bridge.py"
units=(ashare-vps-control ashare-research-worker ashare-collection-worker ashare-operations-worker)
check="$(mktemp -d /tmp/br04-v11-check.XXXXXX)"
backup=""
active=()
changed=0
finish(){
    rc=$?
    trap - EXIT
    set +e
    if (( rc != 0 && changed )); then
        cp -a "$backup/bridge.py" "$dest/" || rc=1
        cp -a "$backup/config.json" "$cfg/" || rc=1
        rm -f "$cfg/.config.json.br04-v11"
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
echo "BR04 V11 OFFLINE CHECK PASS"
if [[ "$mode" == --check ]]; then exit 0; fi
for u in "${units[@]}"; do
    systemctl is-active --quiet "$u.timer" || { echo "Inactive timer: $u"; exit 1; }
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
/usr/bin/python3 - "$cfg" <<'PY'
import json,sys
from pathlib import Path
cfg=Path(sys.argv[1])
b=json.loads((cfg/"config.json").read_text())
assert "pipelines" not in b
expected={"research-probe":"research","bt03-security-audit":"research","bt05-h1-v5-baseline":"research","collect-reference":"collection"}
for k,v in expected.items():
    assert b["async_profiles"].get(k)==v
for p in Path("/var/lib/ashare-control").glob("issue-*.json"):
    if json.loads(p.read_text()).get("delivery")!="closed":
        raise SystemExit("Outstanding Bridge receipt; finish active tasks before upgrading")
print("BR04 V11 DRAIN AND PROFILE SCOPE PASS")
PY
backup="$(mktemp -d /root/ashare-br04-v11-backup.XXXXXX)"
cp -a "$dest/bridge.py" "$cfg/config.json" "$backup/"
# V11 does not change worker.py; confirm installed V10 worker exactly matches.
cmp "$src/worker.py" "$dest/worker.py"
changed=1
install -o root -g root -m 0644 "$src/bridge.py" "$dest/bridge.py"
/usr/bin/python3 - "$cfg" <<'PY'
import json,os,subprocess,sys
from pathlib import Path
cfg=Path(sys.argv[1]);p=cfg/"config.json";tmp=cfg/".config.json.br04-v11"
if tmp.exists() or tmp.is_symlink():raise ValueError("Unexpected staging file")
d=json.loads(p.read_text())
# No task runs during authorization. All profiles were already approved;
# no new executable, path, credential or privileged command is introduced.
d["pipelines"]={
    "bridge-probe":["research-probe"],
    "bt03-quality":["research-probe","bt03-security-audit"],
    "bt05-v5-run":["research-probe","bt05-h1-v5-baseline"],
    "reference-to-quality":["collect-reference","bt03-security-audit"],
}
subprocess.run(["cp","-a","--",str(p),str(tmp)],check=True)
with tmp.open("w") as f:json.dump(d,f,indent=2);f.write("\n");f.flush();os.fsync(f.fileno())
os.replace(tmp,p)
PY
runuser -u ashare-control -- /usr/bin/python3 -I -c 'import sys;sys.path.insert(0,"/opt/ashare-control");import bridge;assert bridge.VERSION==11;d=bridge.config("/etc/ashare-control/config.json");assert len(d["pipelines"])==4;print("V11 pipeline config PASS")'
for lane in research collection operations; do
    runuser -u ashare-research -- /usr/bin/python3 -I -c 'import sys;sys.path.insert(0,"/opt/ashare-control");import worker,bridge;assert bridge.VERSION==11'
done
echo "BR04 V11 READY; existing profile pipelines available; no production workload started"
