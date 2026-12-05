#!/bin/bash
# Local one-time approval of generic research dispatch. Existing lanes untouched.
set -Eeuo pipefail
umask 077
test "$(id -u)" = 0
test "$#" = 2 && test "$1" = --approve
REV="$2"
[[ "$REV" =~ ^[0-9a-f]{40}$ ]]
SRC="$(cd -- "$(dirname -- "$0")" && pwd -P)"
test "$(git -C "$SRC" rev-parse HEAD)" = "$REV"
test -z "$(git -C "$SRC" status --porcelain --untracked-files=all)"
DEST=/opt/ashare-control
test -f "$DEST/bridge.py"
grep -q '^VERSION=11 ' "$DEST/bridge.py"
test -r /etc/ashare-control/github-token
test -x /opt/ashare-research-runtime/bin/python
id ashare-control >/dev/null
id ashare-research >/dev/null
getent group ashare-control-research >/dev/null
test -d /var/lib/ashare-research-work
/usr/bin/python3 -I -B "$SRC/test_generic_research.py"
runuser -u ashare-research -- /opt/ashare-research-runtime/bin/python -I -B -c 'import duckdb; print("Research runtime PASS",duckdb.__version__)'

tmp="$(mktemp -d /tmp/ashare-generic-install.XXXXXX)"
trap 'rm -rf -- "$tmp"' EXIT

cat > "$tmp/ashare-generic-research-bridge.service" <<'EOF'
[Unit]
Description=A-Share owner-authorized generic research dispatcher
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
User=ashare-control
Group=ashare-control
UMask=0077
LoadCredential=github-token:/etc/ashare-control/github-token
ExecStart=/usr/bin/python3 -I -B /opt/ashare-control/generic_research.py dispatch --credential %d/github-token
ReadWritePaths=/var/lib/ashare-generic-research-bridge /var/lib/ashare-generic-research-spool/requests
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
CapabilityBoundingSet=
KillMode=control-group
TimeoutStartSec=180
MemoryMax=512M
CPUQuota=100%
TasksMax=32
EOF
cat > "$tmp/ashare-generic-research-worker.service" <<'EOF'
[Unit]
Description=A-Share isolated offline generic research worker

[Service]
Type=oneshot
User=ashare-research
Group=ashare-control-research
UMask=0077
ExecStart=/usr/bin/python3 -I -B /opt/ashare-control/generic_research.py worker --config /etc/ashare-control/generic-research-worker.json
ReadWritePaths=/var/lib/ashare-generic-research-work /var/lib/ashare-generic-research-spool/results
ReadOnlyPaths=/var/lib/ashare-research-work /var/lib/ashare-generic-research-spool/requests
InaccessiblePaths=-/var/lib/ashare-control -/var/lib/ashare-control-work -/var/lib/ashare-control-spool -/var/lib/ashare-control-snapshots -/etc/ashare-control/github-token -/etc/ashare-control/tushare-token -/run
PrivateNetwork=yes
RestrictAddressFamilies=AF_UNIX
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectKernelLogs=yes
ProtectControlGroups=yes
ProtectProc=invisible
RestrictNamespaces=yes
RestrictSUIDSGID=yes
CapabilityBoundingSet=
KillMode=control-group
TimeoutStartSec=7500
MemoryMax=1G
CPUQuota=100%
TasksMax=64
Nice=10
IOSchedulingClass=idle
EOF
for kind in bridge worker; do
    unit=ashare-generic-research-$kind
    cat > "$tmp/$unit.timer" <<EOF
[Unit]
Description=Poll A-Share generic research $kind

[Timer]
OnBootSec=45s
OnUnitInactiveSec=60s
AccuracySec=10s
Unit=$unit.service

[Install]
WantedBy=timers.target
EOF
done

/usr/bin/python3 -I -B - "$tmp/generic-research-worker.json" <<'PY'
import json,sys
from pathlib import Path
cfg=json.loads(Path("/etc/ashare-control/config.json").read_text())
assert cfg["repository"].lower()=="lguangming/ashare-vps-control"
assert type(cfg["repository_id"]) is int and cfg["repository_id"]>0
assert cfg["actor_ids"]
Path(sys.argv[1]).write_text(json.dumps({"repository_id":cfg["repository_id"]})+"\n")
PY

# Refuse to overwrite an unrelated installation. Re-running an identical approved
# installation is safe; a future version requires its own reviewed upgrade.
check_file() {
    local src="$1" dst="$2"
    if [[ -e "$dst" || -L "$dst" ]]; then
        test -f "$dst" && test ! -L "$dst"
        cmp "$src" "$dst"
    fi
}
check_file "$SRC/generic_research.py" "$DEST/generic_research.py"
check_file "$tmp/generic-research-worker.json" /etc/ashare-control/generic-research-worker.json
for f in "$tmp/"*.service "$tmp/"*.timer; do
    check_file "$f" "/etc/systemd/system/$(basename "$f")"
done

make_dir() {
    local p="$1" u="$2" g="$3" mode="$4"
    if [[ -e "$p" || -L "$p" ]]; then
        test -d "$p" && test ! -L "$p"
        test "$(stat -c '%U:%G:%a' "$p")" = "$u:$g:$mode"
    else
        install -d -o "$u" -g "$g" -m "$mode" "$p"
    fi
}
make_dir /var/lib/ashare-generic-research-spool root root 755
make_dir /var/lib/ashare-generic-research-spool/requests ashare-control ashare-control-research 2750
make_dir /var/lib/ashare-generic-research-spool/results ashare-research ashare-control 2750
make_dir /var/lib/ashare-generic-research-bridge ashare-control ashare-control 700
make_dir /var/lib/ashare-generic-research-work ashare-research ashare-control-research 700

install -o root -g root -m 0644 "$SRC/generic_research.py" "$DEST/generic_research.py"
install -o root -g root -m 0644 "$tmp/generic-research-worker.json" /etc/ashare-control/generic-research-worker.json
for f in "$tmp/"*.service "$tmp/"*.timer; do
    install -o root -g root -m 0644 "$f" "/etc/systemd/system/$(basename "$f")"
done

systemd-analyze verify /etc/systemd/system/ashare-generic-research-{bridge,worker}.{service,timer}
runuser -u ashare-control -- test -w /var/lib/ashare-generic-research-spool/requests
runuser -u ashare-control -- test -r /var/lib/ashare-generic-research-spool/results
runuser -u ashare-research -- test -r /var/lib/ashare-generic-research-spool/requests
runuser -u ashare-research -- test -w /var/lib/ashare-generic-research-spool/results
systemctl daemon-reload
systemctl enable --now ashare-generic-research-bridge.timer ashare-generic-research-worker.timer
systemctl is-active ashare-generic-research-bridge.timer ashare-generic-research-worker.timer
echo "GENERIC RESEARCH GATEWAY INSTALLED $REV"
