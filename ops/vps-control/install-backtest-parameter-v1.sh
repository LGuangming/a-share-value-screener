#!/bin/bash
# Stage a local fixed-profile research consumer. Does not activate any timer,
# touch production Compose/env, restart containers or modify Bridge privileges.
set -Eeuo pipefail
umask 077
test "$(id -u)" = 0
test "$#" = 3
mode=$1
rev=$2
engine_checkout=$3
case "$mode" in --check|--prepare) ;; *) exit 2 ;; esac
[[ "$rev" =~ ^[0-9a-f]{40}$ ]]
engine_rev=1ef512f0113f7e8e5cbbc72c0d2b077e827819ea
src=$(cd -- "$(dirname -- "$0")" && pwd -P)
repo=$(git -C "$src" rev-parse --show-toplevel)
test "$(git -C "$repo" rev-parse HEAD)" = "$rev"
test -z "$(git -C "$repo" status --porcelain --untracked-files=all)"
test "$(git -C "$engine_checkout" rev-parse HEAD)" = "$engine_rev"
test -z "$(git -C "$engine_checkout" status --porcelain --untracked-files=all)"
dest=/opt/ashare-backtest-parameter-v1
queue=/var/lib/ashare-backtest-parameter-v1
runtime=/opt/ashare-research-runtime/bin/python
id ashare-research >/dev/null
getent group ashare-control-research >/dev/null
test -x "$runtime"
test -d /var/lib/ashare-research-work
test -d /var/lib/ashare-generic-research-work
test -f "$engine_checkout/ops/research/run-backtest-parameter-v1.py"
test -f "$src/export-backtest-research.py"
test -f "$src/backtest-parameter-consumer.py"
test "$(docker inspect ashare-web-1 --format '{{.Config.User}}')" = "10001:10010"
# Reject remapped/rootless user namespace until its host mapping is explicitly reviewed.
if docker info --format '{{json .SecurityOptions}}' | grep -Eq 'userns|rootless'; then
    echo "BLOCK: Docker user mapping requires local review"; exit 1
fi
/usr/bin/python3 -I -B - "$repo" "$engine_checkout" <<'PY'
from pathlib import Path
import sys, os, shutil
for name in sys.argv[1:]:
    p=Path(name).resolve(strict=True)
    for d in (p,*p.parents):
        s=d.stat()
        assert s.st_uid==0 and not s.st_mode&0o022, str(d)
for name in ("/opt","/var/lib","/etc/systemd/system"):
    p=Path(name); assert p.resolve()==p
    for d in (p,*p.parents):
        s=d.stat(); assert s.st_uid==0 and not s.st_mode&0o022,str(d)
assert shutil.disk_usage("/var/lib").free>=4*1024**3,"Insufficient disk headroom"
print("Trusted administrative paths and disk headroom PASS")
PY
for p in "$dest" "$queue" /etc/systemd/system/ashare-backtest-parameter.{service,timer}; do
    test ! -e "$p" && test ! -L "$p"
done
runuser -u ashare-research -- "$runtime" -I -B -c 'import duckdb; print("Research runtime PASS",duckdb.__version__)'
systemd-analyze verify "$src/ashare-backtest-parameter.service" "$src/ashare-backtest-parameter.timer" 2>/dev/null || true
# The installed unit is verified again with all ExecStart paths present.
if [[ "$mode" == --check ]]; then echo "P1 PREPARE PREFLIGHT PASS (no changes)"; exit 0; fi

changed=0
finish(){
    rc=$?
    trap - EXIT
    if ((rc!=0 && changed)); then
        echo "BLOCK: staging incomplete; no timer enabled or production Compose changed"
        echo "Inspect new staging paths before removing them; no automatic deletion."
    fi
    exit "$rc"
}
trap finish EXIT
changed=1
install -d -o root -g root -m 0755 "$dest" "$dest/engine" "$dest/consumer" "$queue"
# Archive only tracked files from the verified engine revision; no Git metadata or secrets.
git -C "$engine_checkout" archive "$engine_rev" | tar -xf - -C "$dest/engine" --no-same-owner
# Only trusted root-owned, non-writable source reaches the research process.
chown -R root:root "$dest/engine"
chmod -R go-w "$dest/engine"
if find "$dest/engine" -type l -print -quit | grep -q .; then echo "BLOCK: engine symlink"; exit 1; fi
chmod -R a+rX "$dest/engine"
install -o root -g root -m 0644 "$src/backtest-parameter-consumer.py" "$src/export-backtest-research.py" "$dest/consumer/"
install -o root -g root -m 0644 "$src/backtest-parameter-compose.fragment.yaml" "$dest/"
printf '%s\n%s\n' "$rev" "$engine_rev" > "$dest/revisions"
chmod 0644 "$dest/revisions"
# Web UID owns request directory; setgid makes request files group-readable
# by the research worker. Web never receives worker's private work mount.
install -d -o 10001 -g ashare-control-research -m 2750 "$queue/requests"
install -d -o ashare-research -g 10010 -m 2750 "$queue/statuses" "$queue/results"
install -d -o ashare-research -g ashare-control-research -m 0700 "$queue/work"
runuser -u ashare-research -- test -r "$queue/requests"
runuser -u ashare-research -- test ! -w "$queue/requests"
runuser -u ashare-research -- test -w "$queue/statuses"
runuser -u ashare-research -- test -w "$queue/results"
runuser -u ashare-research -- test -w "$queue/work"
# Check actual numeric Web identity without granting host credentials.
setpriv --reuid=10001 --regid=10010 --clear-groups /usr/bin/python3 -I -B - "$queue" <<'PY'
from pathlib import Path
import os,sys
q=Path(sys.argv[1]);r=q/"requests"
assert os.access(r,os.W_OK|os.X_OK)
for k in ("statuses","results"):
    assert os.access(q/k,os.R_OK|os.X_OK) and not os.access(q/k,os.W_OK)
assert not os.access(q/"work",os.R_OK|os.X_OK)
p=r/".permission-check"
fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o640)
os.close(fd)
PY
runuser -u ashare-research -- test -r "$queue/requests/.permission-check"
rm -- "$queue/requests/.permission-check"
for name in ashare-backtest-parameter.service ashare-backtest-parameter.timer; do
    install -o root -g root -m 0644 "$src/$name" "/etc/systemd/system/$name"
done
systemd-analyze verify /etc/systemd/system/ashare-backtest-parameter.{service,timer}
systemctl daemon-reload
echo "P1 STAGED ONLY; timer disabled, production configuration untouched"
