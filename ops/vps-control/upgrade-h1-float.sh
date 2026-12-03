#!/bin/bash
# Explicit local root migration of H1 research pin. Preserve original evidence.
set -Eeuo pipefail
umask 077
test "$(id -u)" = 0
test "$#" = 1 && test "$1" = --approve-h1-float
old=5ca3dc8f56d49e0cab250069392f704a172322fc
new=78336d3de795479d172811de616a18d30747d416
src=/opt/ashare-bt05-h1-settlement-source
next=/opt/ashare-bt05-h1-float-source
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
test -f "$work/portfolio/month-2022-03.json"
test -f "$work/settlement-v3/contract.json"
test -f "$work/settlement-v3/dividend-candidates.json"
# Already installed: verify exact runner and pin via both non-root lanes.
if cmp -s "$dest" "$here/h1_runner.py"; then
  for lane in collection research; do
    runuser -u "ashare-$lane" -- "$py" -I -c '
import sys
sys.path.insert(0,"/opt/ashare-control")
import h1_runner as h
d=h.load("capture" if sys.argv[1]=="collection" else "baseline")
print("H1 pinned source validated:",sys.argv[1],d["revision"])
' "$lane"
  done
  echo "H1 FLOAT MIGRATION ALREADY INSTALLED"
  exit 0
fi
test ! -e "$work/settlement-v4" && test ! -L "$work/settlement-v4"
oldhash="$(/usr/bin/python3 -I /opt/ashare-control/runtime_slots.py digest "$src/backend")"
newhash="$(/usr/bin/python3 -I /opt/ashare-control/runtime_slots.py digest "$next/backend")"
backup="$(mktemp -d /root/ashare-h1-float.XXXXXX)"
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
  if ((rc==0)); then echo "H1 FLOAT MIGRATION PASS"; fi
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
assert d["revision"]==old and d["backend"]=="/opt/ashare-bt05-h1-settlement-source/backend","Unexpected installed revision or backend"
assert d["backend_sha256"]==oldhash
contract=json.loads((w/"settlement-v3/contract.json").read_text())
assert all(contract[k]==v for k,v in d.items())
assert contract["warmup"]=="2020-01-01" and contract["start"]=="2020-07-01" and contract["end"]=="2025-12-31"
s=json.loads((w/"signals/summary.json").read_text())
assert s["shards_completed"]==16 and s["rows"]==4529503
c=json.loads((w/"dividend-candidates.json").read_text())
assert c["counts"]["candidate"]==12085 and c["counts"]["blocked"]==1292
v3=json.loads((w/"settlement-v3/dividend-candidates.json").read_text())
assert v3["counts"]["candidate"]==13004 and v3["counts"]["blocked"]==373
assert all(v3[k]==c[k] for k in ("from","through","warmup","calendar_sha256","market_inputs","dividend_inputs","withholding_assumption"))
for f in Path("/var/lib/ashare-control").glob("issue-*.json"):
    assert json.loads(f.read_text()).get("delivery") not in ("queued","running"),"Outstanding bridge task"
d.update(revision=new,backend=nextdir+"/backend",backend_sha256=newhash)
(b/"new-h1.json").write_text(json.dumps(d,indent=2)+"\n")
assert hashlib.sha256((w/"signals/summary.json").read_bytes()).hexdigest()=="421da0415891a377b5828e99d08bc009f257244718d07aa167ede09c1944113c"
assert hashlib.sha256((w/"dividend-candidates.json").read_bytes()).hexdigest()=="d040a1a3bcc49af199a1da48c6092ee5aa7de377c5d82e6072f94e5241898953"
for f in (w/"settlement-v3/contract.json",w/"settlement-v3/dividend-candidates.json",w/"signals/summary.json",w/"dividend-candidates.json",w/"portfolio/month-2022-03.json"):
    print(f.name,hashlib.sha256(f.read_bytes()).hexdigest())
PY
# Validate every existing candidate and calendar date before changing the pin.
runuser -u ashare-research -- env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$next/backend" "$py" -P - <<'PY'
from pathlib import Path
from datetime import date
from value_screener.bt05_actions import provider_document,Actions
from value_screener.technical_research import sha256
from value_screener.bt04_research import read_calendar
w=Path("/var/lib/ashare-research-work/bt05-h1-v3")
p=w/"settlement-v3/dividend-candidates.json"
h=sha256(p)
doc=provider_document(p,h)
start=date.fromisoformat(doc["from"]);end=date.fromisoformat(doc["through"])
sessions=read_calendar(Path("/etc/ashare-control/bt05-h1-reference/calendar.json"),date.fromisoformat(doc["warmup"]),end)
assert len([d for d in sessions if start<=d<=end])==1338
actions,checked=Actions.load(p,sessions,start,end,h)
assert checked==h and sum(map(len,actions.by_ex.values()))==13004
assert sum(map(len,actions.blocked.values()))==373
assert actions.by_ex[date(2021,6,4)]["603110.SH"].share_multiplier==1.4
print("FULL PROVIDER VALIDATION PASS: 13004 supported, 373 blocked")
print("EXACT FLOAT REGRESSION PASS: 603110.SH")
print("CANDIDATE SHA256:",h)
PY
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
echo "Existing contracts, signals, candidates and checkpoints retained. New run uses settlement-v4."
