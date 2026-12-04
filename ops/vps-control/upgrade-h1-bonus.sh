#!/bin/bash
# Explicit local root migration of H1 research pin. Preserve original evidence.
set -Eeuo pipefail
umask 077
test "$(id -u)" = 0
test "$#" = 1 && test "$1" = --approve-h1-bonus
old=6b677deb7931d36bcb58961e4b9d1f7e1e50e70e
new=0a944dd40c772f06dd24d6b1b637b5d90f5d150b
src=/opt/ashare-bt05-h1-source
next=/opt/ashare-bt05-h1-bonus-source
cfg=/etc/ashare-control/h1.json
dest=/opt/ashare-control/h1_runner.py
work=/var/lib/ashare-research-work/bt05-h1-v3
py=/opt/ashare-research-runtime/bin/python
here="$(cd -- "$(dirname -- "$0")" && pwd -P)"
test "$(git -C "$src" rev-parse HEAD)" = "$old"
test "$(git -C "$next" rev-parse HEAD)" = "$new"
test -z "$(git -C "$src" status --porcelain --untracked-files=all)"
test -z "$(git -C "$next" status --porcelain --untracked-files=all)"
test "$(git -C "$next" diff --name-only "$old" "$new")" = "$(printf 'backend/tests/test_bt05_provider_actions.py\nbackend/value_screener/bt05_actions.py')"
test -f "$work/signals/summary.json"
test -f "$work/dividend-candidates.json"
test -z "$(find "$work/portfolio" -maxdepth 1 -type f ! -name '.bt05.lock' -print -quit)"
test ! -e "$work/contract-v2.json"
oldhash="$(/usr/bin/python3 -I /opt/ashare-control/runtime_slots.py digest "$src/backend")"
newhash="$(/usr/bin/python3 -I /opt/ashare-control/runtime_slots.py digest "$next/backend")"
backup="$(mktemp -d /root/ashare-h1-bonus.XXXXXX)"
units=(ashare-vps-control ashare-research-worker ashare-collection-worker)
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
    cp -a "$backup/h1.json" "$cfg" || rc=1
    cp -a "$backup/h1_runner.py" "$dest" || rc=1
  fi
  for t in "${active[@]}"; do systemctl start "$t" || rc=1; done
  echo "BACKUP: $backup"
  if ((rc==0)); then echo "H1 BONUS MIGRATION PASS"; fi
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
/usr/bin/python3 -I - "$old" "$new" "$oldhash" "$newhash" "$next" "$backup" <<'PY'
import json,sys,hashlib
from pathlib import Path
old,new,oldhash,newhash,nextdir,backup=sys.argv[1:]
b=Path(backup)
w=Path("/var/lib/ashare-research-work/bt05-h1-v3")
p=Path("/etc/ashare-control/h1.json")
d=json.loads(p.read_text())
assert d["revision"]==old and d["backend"]=="/opt/ashare-bt05-h1-source/backend"
assert d["backend_sha256"]==oldhash
contract=json.loads((w/"contract.json").read_text())
assert all(contract[k]==v for k,v in d.items())
assert contract["warmup"]=="2020-01-01" and contract["start"]=="2020-07-01" and contract["end"]=="2025-12-31"
s=json.loads((w/"signals/summary.json").read_text())
assert s["shards_completed"]==16 and s["rows"]==4529503
c=json.loads((w/"dividend-candidates.json").read_text())
assert c["counts"]["candidate"]==12085 and c["counts"]["blocked"]==1292
for f in Path("/var/lib/ashare-control").glob("issue-*.json"):
    assert json.loads(f.read_text()).get("delivery") not in ("queued","running"),"Outstanding bridge task"
d.update(revision=new,backend=nextdir+"/backend",backend_sha256=newhash)
(b/"new-h1.json").write_text(json.dumps(d,indent=2)+"\n")
for f in (w/"contract.json",w/"signals/summary.json",w/"dividend-candidates.json"):
    print(f.name,hashlib.sha256(f.read_bytes()).hexdigest())
PY
# Verify actual candidate under the new backend and research UID before switching.
runuser -u ashare-research -- env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$next/backend" "$py" -P -c '
from pathlib import Path
from value_screener.bt05_actions import provider_document
from value_screener.technical_research import sha256
p=Path("/var/lib/ashare-research-work/bt05-h1-v3/dividend-candidates.json")
d=provider_document(p,sha256(p))
print("PROVIDER ACTION VALIDATION PASS:",d["counts"])
'
cp -a "$cfg" "$backup/h1.json"
cp -a "$dest" "$backup/h1_runner.py"
changed=1
install -o root -g root -m 0644 "$here/h1_runner.py" "$dest"
# Preserve existing owner, group, ACL on configuration by copying original metadata.
cat "$backup/new-h1.json" > "$cfg"
for lane in collection research; do
  runuser -u "ashare-$lane" -- "$py" -I -c '
import sys
sys.path.insert(0,"/opt/ashare-control")
import h1_runner as h
d=h.load("capture" if sys.argv[1]=="collection" else "baseline")
print("H1 pinned source validated:",sys.argv[1],d["revision"])
' "$lane"
done
echo "Existing original contract, signal shards and candidate retained."
