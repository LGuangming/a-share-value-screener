#!/bin/bash
# Install only the advisory GC plan schedule. Never delete Docker objects.
set -Eeuo pipefail
set +H
umask 077
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export SYSTEMD_PAGER=cat
[[ $# == 2 && $1 == --approve && $2 =~ ^[0-9a-f]{40}$ ]]
[[ $(id -u) == 0 ]]
REV=$2
HERE=$(cd -- "$(dirname -- "$0")" && pwd -P)
SRC=$(git -C "$HERE" rev-parse --show-toplevel)
[[ $(git -C "$SRC" rev-parse HEAD) == "$REV" ]]
[[ -z $(git -C "$SRC" status --porcelain --untracked-files=all) ]]
DEST=/opt/ashare-control/dc10-plan
UNIT=ashare-docker-image-plan
OUT=/var/lib/ashare-control-snapshots/docker-image-gc-plan.json
WORK=$(mktemp -d /root/ashare-dc10-plan.XXXXXX)
cd "$HERE"
echo "===== 1. ALL DC10 TESTS ====="
python3 -B -m unittest -v test_docker_image_gc test_deployment_history \
    test_deployment_history_store test_deployment_history_integration \
    test_dc10_wrapper_patch test_docker_image_gc_plan

echo "===== 2. INSTALLED JOURNAL AND WRAPPER ====="
sha256sum -c <<'HASHES'
be0c84088409c7e78113003892d1a2e652991a7c09ecc760394c7ece5a51b518  /opt/ashare/scripts/ashare-update.py
08a29bf599c1bc693db99d97a2c9007c594b46c98c4bba0976bdca84c8be1f2c  /opt/ashare/scripts/ashare-production-deploy.sh
9a80aa23ae30b255c240cc3bca2569ee0a427ec01a4bcb579d727d430e380e33  /opt/ashare-control/production_authorized_tasks.py
HASHES
python3 -I -B - <<'PY'
from pathlib import Path
import stat
for v in ("/opt/ashare-control","/opt/ashare-control/dc10",
          "/etc/systemd/system","/var/lib/ashare-control-snapshots",
          "/var/lib/ashare-control-snapshots/deployment-history.json"):
    p=Path(v)
    assert p.resolve()==p
    for q in (p,*p.parents):
        s=q.stat()
        assert s.st_uid==0 and not s.st_mode&0o022
    if p.name=="deployment-history.json":
        s=p.stat()
        assert stat.S_ISREG(s.st_mode) and stat.S_IMODE(s.st_mode)==0o600 and s.st_nlink==1
print("TRUSTED_PATHS: PASS")
PY
for F in docker-image-gc.py deployment_history.py deployment_history_store.py deployment_history_integration.py; do
    [[ -f /opt/ashare-control/dc10/$F && ! -L /opt/ashare-control/dc10/$F ]]
    [[ $(stat -c '%u:%a:%h' "/opt/ashare-control/dc10/$F") == 0:600:1 ]]
    cmp -s "$HERE/$F" "/opt/ashare-control/dc10/$F"
done
python3 -B /opt/ashare-control/production_authorized_tasks.py check

echo "===== 3. INSTALL ADVISORY PLAN ====="
cat >"$WORK/$UNIT.service" <<'EOF'
[Unit]
Description=A-Share read-only Docker image retention plan
After=docker.service
[Service]
Type=oneshot
User=root
UMask=0077
ExecStart=/usr/bin/python3 -I -B /opt/ashare-control/dc10-plan/docker_image_gc_plan.py --write-plan
TimeoutStartSec=5min
EOF
cat >"$WORK/$UNIT.timer" <<'EOF'
[Unit]
Description=A-Share daily read-only Docker image retention plan
[Timer]
OnCalendar=*-*-* 12:15:00 Asia/Shanghai
Persistent=false
AccuracySec=1min
[Install]
WantedBy=timers.target
EOF
install_new_or_verify() {
    local src=$1 target=$2 mode=$3
    if [[ -e "$target" || -L "$target" ]]; then
        [[ -f "$target" && ! -L "$target" ]]
        [[ $(stat -c '%u:%a:%h' "$target") == "0:$mode:1" ]]
        cmp -s "$src" "$target"
    else
        local temp
        temp=$(mktemp "$(dirname -- "$target")/.dc10-plan.XXXXXX")
        install -o root -g root -m "$mode" "$src" "$temp"
        # No overwrite even if the destination appeared after preflight.
        ln "$temp" "$target"
        unlink "$temp"
    fi
}
if [[ -e "$DEST" || -L "$DEST" ]]; then
    [[ -d "$DEST" && ! -L "$DEST" ]]
    [[ $(stat -c '%u:%a' "$DEST") == 0:700 ]]
else
    install -d -o root -g root -m 0700 "$DEST"
fi
install_new_or_verify "$HERE/docker_image_gc_plan.py" "$DEST/docker_image_gc_plan.py" 600
systemd-analyze verify "$WORK/$UNIT.service" "$WORK/$UNIT.timer"
for suffix in service timer; do
    install_new_or_verify "$WORK/$UNIT.$suffix" "/etc/systemd/system/$UNIT.$suffix" 644
done
systemctl daemon-reload
systemctl enable --now "$UNIT.timer"
systemctl is-active --quiet "$UNIT.timer"
systemctl is-enabled --quiet "$UNIT.timer"

echo "===== 4. FIRST READ-ONLY PLAN ====="
if systemctl start "$UNIT.service"; then
    python3 -I -B - "$OUT" <<'PY'
import json,sys
from pathlib import Path
d=json.loads(Path(sys.argv[1]).read_text())
assert d["status"]=="DC10_IMAGE_GC_PLAN_V1"
assert d["apply_enabled"] is False
assert d["deletable_count"]==0
assert all(r["deletion_permitted"] is False for r in d["images"])
print("CERTIFIED_RECORDS:",d["certified_record_count"])
print("LOCAL_IMAGES:",d["local_image_count"])
print("REVIEW_ONLY:",d["review_only_count"])
print("DELETABLE: 0")
print("FIRST_PLAN: PASS")
PY
else
    echo "FIRST_PLAN: BLOCKED; timer remains active, no deletion is possible"
    systemctl show "$UNIT.service" -p Result -p ExecMainStatus
    exit 1
fi

echo "===== 5. PRODUCTION HEALTH AND TIMER STATE ====="
[[ $(docker inspect ashare-web-1 --format '{{.State.Health.Status}}') == healthy ]]
[[ $(docker inspect ashare-postgres --format '{{.State.Health.Status}}') == healthy ]]
[[ $(docker inspect openresty --format '{{.State.Running}}') == true ]]
for U in ashare-authorized-release ashare-authorized-technical "$UNIT"; do
    systemctl show "$U.timer" -p ActiveState -p UnitFileState
done
echo "PLAN=$OUT"
echo "AUTOMATIC_IMAGE_DELETION=DISABLED"
echo "DC10 ADVISORY PLAN INSTALLATION: PASS"
