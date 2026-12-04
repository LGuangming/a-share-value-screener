#!/bin/bash
# Local root approval: install only the narrowly scoped research timeout fix.
set -Eeuo pipefail
umask 077
test "$(id -u)" = 0
test "$#" = 2 && test "$1" = --approve
rev=$2
src=$(cd -- "$(dirname -- "$0")" && pwd -P)
test "$(git -C "$src" rev-parse HEAD)" = "$rev"
test -z "$(git -C "$src" status --porcelain --untracked-files=all)"
dest=/opt/ashare-control
cfg=/etc/ashare-control/research-worker.json
timer=ashare-research-worker.timer
service=ashare-research-worker.service
grep -q '^VERSION=11 ' "$dest/bridge.py"
git -C "$src" show b7bd34f638cdd58c366e5a9ed746a0bb90f864d5:ops/vps-control/worker.py | cmp - "$dest/worker.py"
git -C "$src" show b7bd34f638cdd58c366e5a9ed746a0bb90f864d5:ops/vps-control/bridge.py | cmp - "$dest/bridge.py"
/usr/bin/python3 -B "$src/test_research_timeout.py"
# Validate the actual prior authorization without printing credentials or arbitrary paths.
python3 - "$cfg" <<'PY'
import json,sys
from pathlib import Path
d=json.loads(Path(sys.argv[1]).read_text())
p=d["profiles"]["bt05-h1-v5-baseline"]
assert p["script"]=="/opt/ashare-control/profiles/bt05-h1-v5-baseline", "Unexpected V5 script identity"
assert p["timeout_seconds"]==43200, "Unexpected V5 approved timeout; inspect before changing"
for k,v in d["profiles"].items():
    if k!="bt05-h1-v5-baseline":
        assert type(v["timeout_seconds"]) is int and 1<=v["timeout_seconds"]<=7200, "Unexpected other timeout: "+k
print("V5 EXISTING 43200-SECOND AUTHORIZATION PASS")
PY
# Require an outer timeout of at least 12h plus a 10-minute cleanup margin.
# Use systemd's actual effective value via D-Bus rather than guessing from unit text.
python3 - <<'PY'
import subprocess
p=subprocess.check_output(["/usr/bin/busctl","get-property","org.freedesktop.systemd1","/org/freedesktop/systemd1/unit/ashare_2dresearch_2dworker_2eservice","org.freedesktop.systemd1.Service","TimeoutStartUSec"],text=True).split()
assert len(p)==2 and p[0]=="t" and int(p[1])>=43800*1000000, "Outer worker timeout too short; inspect existing override"
print("OUTER SYSTEMD TIMEOUT PASS")
PY
backup=$(mktemp -d /root/ashare-v11-timeout-backup.XXXXXX)
cp -a "$dest/worker.py" "$backup/"
active=0; changed=0; committed=0
if systemctl is-active --quiet "$timer"; then active=1; fi
finish(){
    rc=$?
    trap - EXIT
    set +e
    if ((changed && !committed)); then
        install -o root -g root -m 0644 "$backup/worker.py" "$dest/worker.py" || rc=1
    fi
    if ((active)); then systemctl start "$timer" || rc=1; fi
    echo "Backup: $backup"
    exit "$rc"
}
trap finish EXIT
# Do not stop any running task. Pause only the timer that starts research jobs.
systemctl stop "$timer"
deadline=$((SECONDS+60))
while :; do
    state=$(systemctl show "$service" -p ActiveState --value)
    job=$(systemctl show "$service" -p Job --value)
    if [[ "$state" == inactive || "$state" == failed ]] && [[ -z "$job" || "$job" == 0 ]]; then break; fi
    if ((SECONDS>=deadline)); then echo "BLOCK: research worker still active"; exit 1; fi
    sleep 2
done
changed=1
# Replace by rename: other lanes may be importing the identical shared worker.
stage=$(mktemp "$dest/.worker-timeout-XXXXXX")
install -o root -g root -m 0644 "$src/worker.py" "$stage"
mv -f -- "$stage" "$dest/worker.py"
runuser -u ashare-research -g ashare-control-research -- /usr/bin/python3 -I -B -c 'import sys;from pathlib import Path;sys.path.insert(0,"/opt/ashare-control");import worker;d=worker.config(Path("/etc/ashare-control/research-worker.json"),"research");assert d["profiles"]["bt05-h1-v5-baseline"]["timeout_seconds"]==43200;print("RESEARCH WORKER CONFIG PASS")'
committed=1
systemctl reset-failed "$service"
echo "V11 RESEARCH TIMEOUT FIX INSTALLED; existing queued request will be handled by the original timer"
