#!/bin/bash
set -Eeuo pipefail
umask 077
test "$(id -u)" = 0
test "$#" = 1 && test "$1" = --approve-h1-v5
here="$(cd -- "$(dirname -- "$0")" && pwd -P)"
rev=6bc046d07a05658e6fe73716d72716583d4783ac
src=/opt/ashare-bt05-h1-v5-source
cfg=/etc/ashare-control/h1-v5.json
runner=/opt/ashare-control/h1_v5_runner.py
unit=/etc/systemd/system/h1-v5.service
py=/opt/ashare-research-runtime/bin/python
test "$(git -C "$src" rev-parse HEAD)" = "$rev"
test -z "$(git -C "$src" status --porcelain --untracked-files=all)"
test -f /var/lib/ashare-research-work/bt05-h1-v3/settlement-v4/dividend-candidates.json
for p in "$cfg" "$runner" "$unit"; do
  test ! -e "$p" && test ! -L "$p"
done
hash="$(/usr/bin/python3 -I /opt/ashare-control/runtime_slots.py digest "$src/backend")"
tmp="$(mktemp)"
finish(){
  rc=$?
  trap - EXIT
  rm -f "$tmp"
  if ((rc != 0)); then
    rm -f "$cfg" "$runner" "$unit"
    systemctl daemon-reload || true
  fi
  exit "$rc"
}
trap finish EXIT
/usr/bin/python3 -I - "$rev" "$src/backend" "$hash" "$tmp" <<'PY'
import json,sys
from pathlib import Path
rev,backend,digest,out=sys.argv[1:]
d=json.loads(Path("/etc/ashare-control/h1.json").read_text())
assert d["revision"]=="78336d3de795479d172811de616a18d30747d416"
d.update(revision=rev,backend=backend,backend_sha256=digest)
Path(out).write_text(json.dumps(d,indent=2)+"\n")
PY
install -o root -g "$(id -gn ashare-research)" -m 0640 "$tmp" "$cfg"
install -o root -g root -m 0644 "$here/h1_v5_runner.py" "$runner"
install -o root -g root -m 0644 "$here/h1-v5.service" "$unit"
runuser -u ashare-research -- "$py" -I -B -c 'import sys;sys.path.insert(0,"/opt/ashare-control");import h1_v5_runner as h;h.load("baseline")'
systemd-analyze verify "$unit"
systemctl daemon-reload
echo "H1 V5 INSTALLED; NOT STARTED"
