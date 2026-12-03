#!/bin/bash
set -Eeuo pipefail
umask 077
test "$(id -u)" = 0
test "$#" = 1 && test "$1" = --approve-h1-v5-profile
here="$(cd -- "$(dirname -- "$0")" && pwd -P)"
cfg=/etc/ashare-control
dest=/opt/ashare-control
profile=bt05-h1-v5-baseline
drop=/etc/systemd/system/ashare-research-worker.service.d/90-h1-v5.conf
test -f "$cfg/h1-v5.json"
test -f "$dest/h1_v5_runner.py"
test ! -e "$dest/profiles/$profile"
test ! -e "$drop"
backup="$(mktemp -d /root/ashare-h1-v5-profile.XXXXXX)"
units=(ashare-vps-control ashare-research-worker)
active=()
for u in "${units[@]}"; do
  if systemctl is-active --quiet "$u.timer"; then active+=("$u.timer"); fi
done
changed=0
finish(){
  rc=$?
  trap - EXIT
  set +e
  if ((rc != 0 && changed)); then
    cp -a "$backup/config.json" "$cfg/config.json"
    cp -a "$backup/research-worker.json" "$cfg/research-worker.json"
    cp -a "$backup/worker.py" "$dest/worker.py"
    rm -f "$dest/profiles/$profile" "$drop"
    systemctl daemon-reload
  fi
  for t in "${active[@]}"; do systemctl start "$t" || rc=1; done
  echo "BACKUP: $backup"
  exit "$rc"
}
trap finish EXIT
for u in "${units[@]}"; do systemctl stop "$u.timer"; done
for u in "${units[@]}"; do
  case "$(systemctl show -p ActiveState --value "$u.service")" in
    inactive|failed) ;;
    *) echo "Active worker: $u"; exit 1;;
  esac
done
cp -a "$cfg/config.json" "$cfg/research-worker.json" "$dest/worker.py" "$backup/"
changed=1
install -o root -g root -m 0644 "$here/worker.py" "$dest/worker.py"
install -o root -g root -m 0755 "$here/profiles/$profile" "$dest/profiles/$profile"
/usr/bin/python3 -I - "$cfg" "$profile" <<'PY'
import json,sys
from pathlib import Path
cfg=Path(sys.argv[1]);name=sys.argv[2]
b=cfg/"config.json";w=cfg/"research-worker.json"
bridge=json.loads(b.read_text());worker=json.loads(w.read_text())
if name in bridge["profiles"] or name in bridge.get("async_profiles",{}) or name in worker["profiles"]:
    raise ValueError("Profile already registered")
bridge.setdefault("async_profiles",{})[name]="research"
worker["profiles"][name]={"script":"/opt/ashare-control/profiles/"+name,"timeout_seconds":43200}
for p,d in ((b,bridge),(w,worker)):
    p.write_text(json.dumps(d,indent=2)+"\n")
PY
install -d -o root -g root -m 0755 "$(dirname "$drop")"
printf '[Service]\nTimeoutStartSec=13h\n' > "$drop"
chmod 0644 "$drop"
runuser -u ashare-research -- /usr/bin/python3 -I -B -c 'import sys;from pathlib import Path;sys.path.insert(0,"/opt/ashare-control");import worker;assert "bt05-h1-v5-baseline" in worker.config(Path("/etc/ashare-control/research-worker.json"),"research")["profiles"]'
systemctl daemon-reload
systemd-analyze verify ashare-research-worker.service
echo "V5 PROFILE REGISTERED; NOT STARTED"
