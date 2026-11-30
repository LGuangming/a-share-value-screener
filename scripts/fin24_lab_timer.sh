#!/usr/bin/env bash
# Install only a scheduler for explicitly approved lab updates.
# No auto-approval, no production deployment, no data deletion.
set -Eeuo pipefail
umask 077
[[ $EUID == 0 && $# == 1 ]]
LAB=/opt/ashare/backtest/fin24-lab
PY=/opt/ashare-research-runtime/bin/python
SRC=$(cd "$(dirname "$0")/.." && pwd)
UNIT=fin24-lab-approved-update
DIR=/etc/systemd/system
[[ "$1" == install ]]
[[ "$(docker inspect --format '{{index .Config.Labels "org.ashare.fin24.lab"}}' fin24-lab-postgres)" == isolated-v1 ]]
test -d "$LAB" && test ! -L "$LAB"
test -x "$PY" && test -x "$LAB/bin/psql"
test -f "$LAB/owner.env" && test ! -L "$LAB/owner.env"
for f in "$DIR/$UNIT.service" "$DIR/$UNIT.timer" "$LAB/update-source"; do
  test ! -e "$f" && test ! -L "$f"
done
REV=$(git -C "$SRC" rev-parse HEAD)
[[ $REV =~ ^[0-9a-f]{40}$ ]]
# Freeze the reviewed source tree: no git pull by a timer.
mkdir -m 700 "$LAB/update-source"
git -C "$SRC" archive "$REV" scripts | tar -xf - -C "$LAB/update-source"
printf '%s\n' "$REV" > "$LAB/update-source/REVISION"
cat > "$DIR/$UNIT.service" <<'UNIT'
# FIN24 isolated lab only
[Unit]
Description=FIN24 approved shadow snapshot update
After=docker.service
ConditionPathExists=/opt/ashare/backtest/fin24-lab/approved-update.json
ConditionPathExists=/opt/ashare/backtest/fin24-lab/approved-update.sha256
[Service]
Type=oneshot
User=root
UMask=0077
EnvironmentFile=/opt/ashare/backtest/fin24-lab/owner.env
Environment=PATH=/opt/ashare/backtest/fin24-lab/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
WorkingDirectory=/opt/ashare/backtest/fin24-lab/update-source
ExecStart=/usr/bin/flock -n /opt/ashare/backtest/fin24-lab/update.lock /opt/ashare-research-runtime/bin/python scripts/fin24_lab_update.py --descriptor /opt/ashare/backtest/fin24-lab/approved-update.json --approval-file /opt/ashare/backtest/fin24-lab/approved-update.sha256 --input-root /opt/ashare/backtest --execute
TimeoutStartSec=600
UNIT
cat > "$DIR/$UNIT.timer" <<'UNIT'
# FIN24 isolated lab only
[Unit]
Description=FIN24 daily approved update check
[Timer]
OnCalendar=Mon..Fri *-*-* 20:30:00 Asia/Shanghai
Persistent=false
[Install]
WantedBy=timers.target
UNIT
chmod 644 "$DIR/$UNIT.service" "$DIR/$UNIT.timer"
systemd-analyze verify "$DIR/$UNIT.service" "$DIR/$UNIT.timer"
systemctl daemon-reload
# Install but do not enable until a second real approved bundle has been verified.
echo "FIN24_UPDATE_TIMER_INSTALLED_NOT_ENABLED"
echo "REVIEWED_REVISION: $REV"
