#!/bin/bash
# Explicit local root migration of H1 research pin. Preserve original evidence.
set -Eeuo pipefail
umask 077
test "$(id -u)" = 0
test "$#" = 1 && test "$1" = --approve-h1-settlement
old=0a944dd40c772f06dd24d6b1b637b5d90f5d150b
new=5ca3dc8f56d49e0cab250069392f704a172322fc
src=/opt/ashare-bt05-h1-bonus-source
next=/opt/ashare-bt05-h1-settlement-source
cfg=/etc/ashare-control/h1.json
dest=/opt/ashare-control/h1_runner.py
work=/var/lib/ashare-research-work/bt05-h1-v3
py=/opt/ashare-research-runtime/bin/python
here="$(cd -- "$(dirname -- "$0")" && pwd -P)"
test "$(git -C "$src" rev-parse HEAD)" = "$old"
test "$(git -C "$next" rev-parse HEAD)" = "$new"
test -z "$(git -C "$src" status --porcelain --untracked-files=all)"
test -z "$(git -C "$next" status --porcelain --untracked-files=all)"
test "$(git -C "$next" diff --name-only "$old" "$new")" = "$(printf 'backend/tests/test_bt05_dividend.py\nbackend/tests/test_bt05_portfolio.py\nbackend/tests/test_bt05_provider_actions.py\nbackend/value_screener/bt05_actions.py\nbackend/value_screener/bt05_dividend_reconcile.py\nbackend/value_screener/bt05_dividend_worklist.py\nbackend/value_screener/bt05_portfolio.py\nbackend/value_screener/bt05_research.py')"
test -f "$work/signals/summary.json"
test -f "$work/dividend-candidates.json"
test -f "$work/portfolio/month-2022-03.json"
test ! -e "$work/settlement-v3" && test ! -L "$work/settlement-v3"
oldhash="$(/usr/bin/python3 -I /opt/ashare-control/runtime_slots.py digest "$src/backend")"
newhash="$(/usr/bin/python3 -I /opt/ashare-control/runtime_slots.py digest "$next/backend")"
backup="$(mktemp -d /root/ashare-h1-settlement.XXXXXX)"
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
  if ((rc==0)); then echo "H1 SETTLEMENT MIGRATION PASS"; fi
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
assert d["revision"]==old and d["backend"]=="/opt/ashare-bt05-h1-bonus-source/backend"
assert d["backend_sha256"]==oldhash
contract=json.loads((w/"contract-v2.json").read_text())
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
assert hashlib.sha256((w/"signals/summary.json").read_bytes()).hexdigest()=="421da0415891a377b5828e99d08bc009f257244718d07aa167ede09c1944113c"
assert hashlib.sha256((w/"dividend-candidates.json").read_bytes()).hexdigest()=="d040a1a3bcc49af199a1da48c6092ee5aa7de377c5d82e6072f94e5241898953"
for f in (w/"contract-v2.json",w/"signals/summary.json",w/"dividend-candidates.json",w/"portfolio/month-2022-03.json"):
    print(f.name,hashlib.sha256(f.read_bytes()).hexdigest())
PY
# Offline acceptance using actual verified raw receipt and observed factor pair.
runuser -u ashare-research -- env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$next/backend" "$py" -P - <<'PY'
from pathlib import Path
from datetime import date
from value_screener import bt05_dividend_capture as cap,bt05_dividend_reconcile as rec,bt05_research as bt05
from value_screener.technical_research import sha256
from value_screener.bt05_actions import provider_document
from value_screener.bt04_research import json_file
w=Path("/var/lib/ashare-research-work/bt05-h1-v3")
p=w/"dividend-candidates.json"
provider_document(p,sha256(p))
out=w/"portfolio"
rid=json_file(out/"run.json")["run_id"]
prev=None;days=0
for f in sorted(out.glob("month-*.json")):
    body,prev=bt05.verify_checkpoint(f,rid,prev)
    days+=len(body["sessions"])
assert body["month"]=="2022-03" and days==427
day=date(2022,4,26)
receipt,rows=cap.receipt(Path("/var/lib/ashare-collection-work/dividend"),day)
rows=[r for r in rows if r["ts_code"]=="603179.SH" and r["div_proc"]=="实施"]
event=rec.candidate("603179.SH",day,(date(2022,4,25),1.9452,27.33),
                    (day,2.5571,20.3),rows,.2,"local verified diagnostic")
assert event["kind"]=="cash_bonus_delayed" and event["shares_tradable_on"]=="2022-04-27"
assert abs(event["share_multiplier"]-1.3)<1e-12 and abs(event["cash_per_old_share_net"]-.24)<1e-12
print("OLD CHECKPOINT CHAIN PASS:",days)
print("EXACT BLOCKER RECONCILIATION PASS:",event["kind"],event["shares_tradable_on"])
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
echo "Existing original contracts, signals, candidate and 427-day checkpoints retained. New run uses settlement-v3."
