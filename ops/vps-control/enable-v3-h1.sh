#!/bin/bash
# V3 H1 activation: explicit local root approval of fixed research scope.
# Run from exact CI-passed bridge checkout; pinned research checkout already exists.
set -Eeuo pipefail
umask 077
test "$(id -u)" = 0
test "${1:-}" = --approve-h1
test "$#" = 1
root="$(cd -- "$(dirname -- "$0")" && pwd -P)"
cfg=/etc/ashare-control
dest=/opt/ashare-control
src=/opt/ashare-bt05-h1-source
rev=6b677deb7931d36bcb58961e4b9d1f7e1e50e70e
base=/var/lib/ashare-collection-work
ref="$cfg/bt05-h1-reference"
test "$(git -C "$src" rev-parse HEAD)" = "$rev"
test -z "$(git -C "$src" status --porcelain --untracked-files=all)"
test ! -e "$cfg/h1.json" && test ! -L "$cfg/h1.json"
test ! -e "$ref" && test ! -L "$ref"
test ! -e "$dest/h1_runner.py" && test ! -L "$dest/h1_runner.py"
for name in collect-dividend-full bt04-signals-full bt05-backtest-full; do
  test ! -e "$dest/profiles/$name" && test ! -L "$dest/profiles/$name"
done
command -v setfacl >/dev/null
command -v getfacl >/dev/null
test -d "$base/dividend"
# Validate all pinned imports before using root privileges for the installer.
backend="$src/backend"
PY=/opt/ashare-research-runtime/bin/python
digest="$(/usr/bin/python3 -I "$dest/runtime_slots.py" digest "$backend")"
test -n "$digest"
units=(ashare-vps-control ashare-research-worker ashare-collection-worker)
active=()
for unit in "${units[@]}"; do
  if systemctl is-active --quiet "$unit.timer"; then active+=("$unit.timer"); fi
done
backup="$(mktemp -d /root/ashare-v3-h1-backup.XXXXXX)"
changed=0
finish() {
  rc=$?
  trap - EXIT
  set +e
  if (( rc != 0 && changed )); then
    echo "Restoring previous Bridge configuration"
    cp -a "$backup/bridge.py" "$backup/worker.py" "$dest/" || rc=1
    cp -a "$backup/config.json" "$backup/research-worker.json" "$backup/collection-worker.json" "$cfg/" || rc=1
    rm -f -- "$dest/h1_runner.py" "$cfg/h1.json" "$dest/profiles/collect-dividend-full" "$dest/profiles/bt04-signals-full" "$dest/profiles/bt05-backtest-full"
    if test -d "$ref" && test ! -L "$ref"; then
      rm -f -- "$ref/calendar.json" "$ref/benchmark-000300.SH.json" "$ref/benchmark-000905.SH.json" "$ref/benchmark-000852.SH.json"
      rmdir "$ref" || rc=1
    fi
    setfacl --restore="$backup/collection-base.acl" || rc=1
  fi
  for timer in "${active[@]}"; do
    systemctl start "$timer" || rc=1
  done
  echo "Backup: $backup"
  if (( rc == 0 )); then echo "BRIDGE V3 H1 READY"; fi
  exit "$rc"
}
trap finish EXIT
trap 'echo "Installation error at line $LINENO" >&2' ERR
for unit in "${units[@]}"; do systemctl stop "$unit.timer"; done
for unit in "${units[@]}" ashare-bt05-h1-capture; do
  for i in $(seq 1 30); do
    case "$(systemctl show -p ActiveState --value "$unit.service")" in
      inactive|failed) break ;;
      *) sleep 1 ;;
    esac
  done
  case "$(systemctl show -p ActiveState --value "$unit.service")" in
    inactive|failed) ;;
    *) echo "Active worker: $unit; retry after completion" >&2; exit 1 ;;
  esac
done
/usr/bin/python3 - <<'PY'
import json
from pathlib import Path
for p in Path("/var/lib/ashare-control").glob("issue-*.json"):
    if json.loads(p.read_text()).get("delivery") in ("queued","running"):
        raise SystemExit("Outstanding Bridge task; finish it before upgrade")
PY
# Validate original reference receipts as the existing collection UID.
runuser -u ashare-collection -- env PYTHONPATH="$backend" PYTHONDONTWRITEBYTECODE=1 \
  "$PY" -P -m value_screener.bt05_h1_reference \
  --archive "$base/reference" --candidate "$base/reference-candidate.json" \
  --pilot "$cfg/pilot-reference" > "$backup/reference-prepared.json"
mkdir "$backup/export"
PYTHONPATH="$backend" PYTHONDONTWRITEBYTECODE=1 "$PY" -P - "$backup" <<'PY'
import json,sys
from pathlib import Path
from value_screener import bt05_reference_capture as ref
p=Path(sys.argv[1])
d=json.loads((p/"reference-prepared.json").read_text())
assert d["status"]=="BT05_H1_REFERENCE_PREPARED_NOT_CERTIFIED"
assert sum(d["year_counts"].values())==1455
candidate=p/"reference-candidate.json";review=p/"reference-review.json"
ref.write_new(candidate,d["reference"])
ref.write_new(review,{"status":"OPERATOR_REVIEWED_REFERENCE_NOT_CERTIFIED",
    "candidate_sha256":ref.sha256(candidate),
    "reviewer":"Local administrator: explicit H1 research approval",
    "independent_calendar_source":"; ".join(d["calendar_sources"]),
    "index_source_check":"Provider annual receipts and pilot overlap only; full index history not independently verified"})
ref.review(candidate,review,p/"export")
print("Full reference schedule PASS:",d["year_counts"])
PY
cp -a "$dest/bridge.py" "$dest/worker.py" "$cfg/config.json" "$cfg/research-worker.json" "$cfg/collection-worker.json" "$backup/"
getfacl -p "$base" > "$backup/collection-base.acl"
changed=1
install -d -o root -g ashare-control-collection -m 0750 "$ref"
setfacl -m u:ashare-research:--x "$ref"
for f in "$backup"/export/*.json; do
  install -o root -g ashare-control-collection -m 0640 "$f" "$ref/"
  setfacl -m u:ashare-research:r-- "$ref/$(basename "$f")"
done
# Only traversal to the collection state root; individual verified dividend
# receipts are shared read-only by the collection worker after capture.
setfacl -m u:ashare-research:--x "$base"
install -o root -g root -m 0644 "$root/bridge.py" "$root/worker.py" "$root/h1_runner.py" "$dest/"
for pair in collect-dividend-full:capture bt04-signals-full:signals bt05-backtest-full:baseline; do
  name="${pair%:*}"; stage="${pair#*:}"
  printf '#!/bin/sh\nexec /opt/ashare-research-runtime/bin/python -I /opt/ashare-control/h1_runner.py %s\n' "$stage" > "$backup/$name"
  install -o root -g root -m 0755 "$backup/$name" "$dest/profiles/$name"
done
/usr/bin/python3 - "$digest" "$rev" <<'PY'
import hashlib,json,os,sys,tempfile
from pathlib import Path
cfg=Path("/etc/ashare-control");dest=Path("/opt/ashare-control/profiles")
b=cfg/"config.json";r=cfg/"research-worker.json";c=cfg/"collection-worker.json"
bridge=json.loads(b.read_text());research=json.loads(r.read_text());collection=json.loads(c.read_text())
assert research["repository_id"]==collection["repository_id"]==bridge["repository_id"]
m=json.loads((cfg/"maintenance.json").read_text())
market=Path(m["existing_market"]);security=Path("/var/lib/ashare-research-work/bt03-security-2020-2025-v1/security")
assert market.is_absolute() and market.resolve()==market and market.is_dir()
assert security.is_dir() and security.resolve()==security
ref=cfg/"bt05-h1-reference"
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
plan={"python":"/opt/ashare-research-runtime/bin/python","backend":"/opt/ashare-bt05-h1-source/backend",
      "revision":sys.argv[2],"backend_sha256":sys.argv[1],"market":str(market),"security":str(security),
      "calendar_sha256":sha(ref/"calendar.json"),"benchmark_sha256":sha(ref/"benchmark-000300.SH.json")}
p=cfg/"h1.json"
with p.open("x") as f:
    json.dump(plan,f,indent=2);f.flush();os.fsync(f.fileno())
os.chmod(p,0o640)
for name,lane in (("collect-dividend-full","collection"),("bt04-signals-full","research"),("bt05-backtest-full","research")):
    w=collection if lane=="collection" else research
    assert name not in w["profiles"] and name not in bridge["async_profiles"] and name not in bridge["profiles"]
    w["profiles"][name]={"script":str(dest/name),"timeout_seconds":7200}
    bridge["async_profiles"][name]=lane
for name,lane,kind in (("dividend","collection","dividend_capture"),("progress","research","progress"),
                       ("signals","research","signals"),("reconcile","research","h1_reconcile"),
                       ("preflight","research","preflight"),("portfolio","research","portfolio")):
    alias="bt05-h1-"+name
    assert alias not in bridge["reports"]
    bridge["reports"][alias]={"kind":kind,"file":f"/var/lib/ashare-control-spool/{lane}/results/{alias}.json"}
def save(p,d):
    st=p.stat()
    with tempfile.NamedTemporaryFile(mode="w",dir=p.parent,delete=False) as f:
        json.dump(d,f,indent=2);f.write("\n");f.flush()
        os.fchown(f.fileno(),st.st_uid,st.st_gid);os.fchmod(f.fileno(),0o640);os.fsync(f.fileno());tmp=f.name
    os.replace(tmp,p)
save(r,research);save(c,collection);save(b,bridge)
PY
setfacl -m u:ashare-collection:r--,u:ashare-research:r-- "$cfg/h1.json"
for lane in collection research; do
  runuser -u "ashare-$lane" -- "$PY" -I -c '
import sys
from pathlib import Path
sys.path.insert(0,"/opt/ashare-control")
import h1_runner,worker
lane=sys.argv[1]
d=h1_runner.load("capture" if lane=="collection" else "signals")
w=worker.config(Path("/etc/ashare-control")/(lane+"-worker.json"),lane)
if lane=="research":
    for k in ("market","security"):
        for year in range(2020,2026):
            for month in range(1,13):
                p=Path(d[k])/f"year={year}"/f"month={month:02d}"/"manifest.json"
                with p.open("rb") as f:f.read(1)
print("V3 lane validated:",lane)
' "$lane"
done
runuser -u ashare-control -- /usr/bin/python3 -I -c '
import sys
sys.path.insert(0,"/opt/ashare-control")
import bridge
d=bridge.config("/etc/ashare-control/config.json")
assert bridge.VERSION==5
assert d["async_profiles"]["collect-dividend-full"]=="collection"
assert d["async_profiles"]["bt04-signals-full"]=="research"
assert d["async_profiles"]["bt05-backtest-full"]=="research"
print("V3 profile validation PASS")
'
echo "Approved fixed H1 profiles; no API requests or research jobs started by installer."
