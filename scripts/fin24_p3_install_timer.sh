#!/usr/bin/env bash
# Install disabled systemd units for the approved P3 checkout. No scan or activation.
set -Eeuo pipefail
umask 077
[[ $EUID == 0 && $# == 2 ]]
REV="$1"
CONFIG="$2"
SOURCE="$(cd "$(dirname "$0")/.." && pwd -P)"
STATE=/var/lib/ashare-fin24-daily
PY=/opt/ashare-research-runtime/bin/python
SERVICE=/etc/systemd/system/ashare-fin24-daily.service
TIMER=/etc/systemd/system/ashare-fin24-daily.timer
[[ "$SOURCE" =~ ^/opt/ashare/[a-zA-Z0-9_./-]+$ && "$REV" =~ ^[a-f0-9]{40}$ ]]
[[ "$(git -C "$SOURCE" rev-parse HEAD)" == "$REV" ]]
git -C "$SOURCE" diff --quiet
git -C "$SOURCE" diff --cached --quiet
[[ -x "$PY" && -f "$CONFIG" && ! -L "$CONFIG" ]]
[[ ! -e "$SERVICE" && ! -e "$TIMER" && ! -e "$STATE" ]]
"$PY" - "$SOURCE" "$CONFIG" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from scripts.fin24_production_scheduled import load_config
load_config(Path(sys.argv[2]))
print("P3 config validation PASS")
PY
install -d -m 0700 "$STATE"
install -m 0600 "$CONFIG" "$STATE/config.json"
cat > "$SERVICE" <<EOF
[Unit]
Description=A-share FIN24 production display refresh
After=docker.service
Requires=docker.service
[Service]
Type=oneshot
User=root
WorkingDirectory=$SOURCE
UMask=0077
Nice=10
TimeoutStartSec=1800
ExecStart=$PY $SOURCE/scripts/fin24_production_scheduled.py --config $STATE/config.json --state $STATE --apply
EOF
cat > "$TIMER" <<'EOF'
[Unit]
Description=Check for new A-share production scan every 30 minutes
[Timer]
OnBootSec=2min
OnUnitInactiveSec=30min
AccuracySec=1min
Unit=ashare-fin24-daily.service
[Install]
WantedBy=timers.target
EOF
chmod 0644 "$SERVICE" "$TIMER"
systemd-analyze verify "$SERVICE" "$TIMER"
systemctl daemon-reload
echo "P3 TIMER INSTALLED (NOT ENABLED OR STARTED)"
echo "Review and run a no-apply check before enabling."
