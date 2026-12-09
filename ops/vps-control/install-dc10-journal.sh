#!/bin/bash
# Explicitly approved journal hook installation, no deployment or image deletion.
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
CONTROL=/opt/ashare-control
TARGET=$CONTROL/production_authorized_tasks.py
DEST=$CONTROL/dc10
MODULES=(docker-image-gc.py deployment_history.py deployment_history_store.py deployment_history_integration.py)
UNITS=(ashare-authorized-release ashare-authorized-technical)
ACTIVE=()
CHANGED=0
COMMITTED=0
WORK=$(mktemp -d /root/ashare-dc10-install.XXXXXX)
BACKUP=$WORK/production-wrapper.before.py
CANDIDATE=$WORK/production-wrapper.candidate.py

finish() {
    local rc=$? restore unit
    trap - EXIT
    set +e
    if (( CHANGED == 1 && COMMITTED == 0 )); then
        restore=$(mktemp "$CONTROL/.dc10-restore.XXXXXX")
        if cp -p "$BACKUP" "$restore" && mv -T "$restore" "$TARGET"; then
            echo "PRODUCTION_WRAPPER_RESTORED"
        else
            rc=1
            echo "BLOCK: WRAPPER RESTORE FAILED"
        fi
    fi
    exec 8<&- 9<&-
    for unit in "${ACTIVE[@]}"; do
        systemctl start "$unit" || rc=1
        systemctl is-active --quiet "$unit" || rc=1
    done
    echo "BACKUP_DIR=$WORK"
    if (( rc == 0 && COMMITTED == 1 )); then
        echo "AUTOMATIC_IMAGE_DELETION=DISABLED"
        echo "DC10-B6 INSTALLATION: PASS"
    else
        if (( rc == 0 )); then rc=1; fi
        echo "DC10-B6 INSTALLATION: BLOCKED (exit=$rc)"
    fi
    exit "$rc"
}
trap finish EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

echo "===== 1. REGRESSION TESTS ====="
cd "$HERE"
python3 -B -m unittest -v test_docker_image_gc test_deployment_history \
    test_deployment_history_store test_deployment_history_integration \
    test_dc10_wrapper_patch

echo "===== 2. TRUSTED PATHS AND HASHES ====="
python3 -I -B - <<'PY'
import stat
from pathlib import Path
for value in ("/opt/ashare-control", "/opt/ashare-control/production_authorized_tasks.py",
              "/var/lib/ashare-control-snapshots", "/opt/ashare/scripts/ashare-update.py",
              "/opt/ashare/scripts/ashare-production-deploy.sh"):
    p = Path(value)
    assert p.resolve() == p, "symlink"
    for q in (p, *p.parents):
        s = q.stat()
        assert s.st_uid == 0 and not s.st_mode & 0o022, "untrusted path"
for value in ("/run/lock/ashare-release-fetch.lock",
              "/run/lock/ashare-production-pipeline.lock"):
    p = Path(value)
    s = p.lstat()
    assert stat.S_ISREG(s.st_mode) and s.st_uid == 0 and s.st_nlink == 1
    assert not s.st_mode & 0o022
print("TRUSTED_PATHS: PASS")
PY
sha256sum -c <<'HASHES'
be0c84088409c7e78113003892d1a2e652991a7c09ecc760394c7ece5a51b518  /opt/ashare/scripts/ashare-update.py
08a29bf599c1bc693db99d97a2c9007c594b46c98c4bba0976bdca84c8be1f2c  /opt/ashare/scripts/ashare-production-deploy.sh
8ce2a5c9c9ca871030d80b6965360ed9bbaad05fb87c6d2c72c89606615527e5  /opt/ashare-control/production_authorized_tasks.py
HASHES
python3 -B dc10_wrapper_patch.py "$TARGET" "$CANDIDATE"
cp -p "$TARGET" "$BACKUP"

echo "===== 3. CHECK TIMER AND SERVICE STATE ====="
for unit in "${UNITS[@]}"; do
    systemctl show "$unit.service" -p ExecStart --value | grep -F "$TARGET" >/dev/null
    state=$(systemctl show "$unit.timer" -p ActiveState --value)
    echo "$unit.timer: $state"
    case "$state" in
        active) ACTIVE+=("$unit.timer");;
        inactive) ;;
        *) echo "BLOCK: unexpected timer state"; exit 1;;
    esac
done
for unit in "${ACTIVE[@]}"; do systemctl stop "$unit"; done
for unit in "${UNITS[@]}"; do
    [[ $(systemctl show "$unit.service" -p ActiveState --value) == inactive ]]
    job=$(systemctl show "$unit.service" -p Job --value)
    [[ -z "$job" || "$job" == 0 ]]
done

echo "===== 4. ACQUIRE EXISTING LOCKS ====="
exec 8</run/lock/ashare-release-fetch.lock
flock -n 8
exec 9</run/lock/ashare-production-pipeline.lock
flock -n 9
cmp -s "$BACKUP" "$TARGET"

echo "===== 5. INSTALL OR VERIFY HISTORY MODULES ====="
if [[ -e "$DEST" || -L "$DEST" ]]; then
    [[ -d "$DEST" && ! -L "$DEST" ]]
    [[ $(stat -c '%u:%a' "$DEST") == 0:700 ]]
    for f in "${MODULES[@]}"; do
        [[ -f "$DEST/$f" && ! -L "$DEST/$f" ]]
        [[ $(stat -c '%u:%a:%h' "$DEST/$f") == 0:600:1 ]]
        cmp -s "$HERE/$f" "$DEST/$f"
    done
    [[ $(find "$DEST" -mindepth 1 -maxdepth 1 -printf '.' | wc -c) == 4 ]]
    echo "EXISTING_MODULES: VERIFIED"
else
    stage=$(mktemp -d "$CONTROL/.dc10-modules.XXXXXX")
    chmod 700 "$stage"
    for f in "${MODULES[@]}"; do
        install -o root -g root -m 0600 "$HERE/$f" "$stage/$f"
    done
    mv -T "$stage" "$DEST"
fi

echo "===== 6. INITIALIZE OR VERIFY JOURNAL ====="
python3 -I -B - <<'PY'
import os
import sys
sys.path.insert(0, "/opt/ashare-control/dc10")
import deployment_history_store as store
p = store.DIRECTORY / store.NAME
if not os.path.lexists(p):
    store.initialize_local()
with store.local_directory() as fd:
    d = store.read_at(fd)
print("JOURNAL_SCHEMA:", d["schema"])
print("CERTIFIED_RECORDS:", len(d["records"]))
PY

echo "===== 7. INSTALL REVIEWED WRAPPER ====="
cmp -s "$BACKUP" "$TARGET"
staged=$(mktemp "$CONTROL/.dc10-wrapper.XXXXXX")
cp "$CANDIDATE" "$staged"
chmod --reference="$TARGET" "$staged"
chown --reference="$TARGET" "$staged"
CHANGED=1
mv -T "$staged" "$TARGET"
cmp -s "$CANDIDATE" "$TARGET"
python3 -B "$TARGET" check

echo "===== 8. VERIFY PRODUCTION HEALTH ====="
[[ $(docker inspect ashare-web-1 --format '{{.State.Health.Status}}') == healthy ]]
[[ $(docker inspect ashare-postgres --format '{{.State.Health.Status}}') == healthy ]]
[[ $(docker inspect openresty --format '{{.State.Running}}') == true ]]
sha256sum "$TARGET" "$DEST"/*.py
echo "PRODUCTION_HEALTH: PASS"
COMMITTED=1
