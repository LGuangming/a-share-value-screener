#!/bin/bash
# Install the local release gate and stage the consolidated V11 candidate.
# No remote root execution, new credentials, or external CI service.
set -Eeuo pipefail
umask 077
test "$(id -u)" = 0
test "$#" = 2
test "$1" = --approve
rev="$2"
[[ "$rev" =~ ^[a-f0-9]{40}$ ]]
src="$(cd -- "$(dirname -- "$0")" && pwd -P)"
test "$(git -C "$src" rev-parse HEAD)" = "$rev"
test -z "$(git -C "$src" status --porcelain --untracked-files=all)"
dest=/opt/ashare-control
root=/var/lib/ashare-br04-release
manager="$dest/release_manager.py"
unit=ashare-br04-release
version="$(sed -nE 's/^VERSION=([0-9]+) .*/\1/p' "$dest/bridge.py")"
case "$version" in 10|11) ;; *) echo "Expected installed V10 or V11"; exit 1 ;; esac
if [[ "$version" == 11 ]]; then
    cmp "$src/bridge.py" "$dest/bridge.py"
    cmp "$src/worker.py" "$dest/worker.py"
fi
# Do not overwrite a different previously installed release gate.
for p in "$root" "$root/candidates"; do
    if [[ -e "$p" || -L "$p" ]]; then
        test -d "$p" && test ! -L "$p"
        test "$(stat -c '%u:%a' "$p")" = 0:700
    else
        install -d -o root -g root -m 0700 "$p"
    fi
done
if [[ -e "$manager" || -L "$manager" ]]; then
    test -f "$manager" && test ! -L "$manager"
    cmp "$src/release_manager.py" "$manager"
else
    install -o root -g root -m 0644 "$src/release_manager.py" "$manager"
fi
work="$(mktemp -d /tmp/br04-release-unit.XXXXXX)"
trap 'rm -rf -- "$work"' EXIT
cat > "$work/$unit.service" <<'EOF'
[Unit]
Description=Apply locally approved BR04 release during an idle window

[Service]
Type=oneshot
User=root
Group=root
UMask=0077
PrivateNetwork=yes
PrivateTmp=yes
NoNewPrivileges=yes
ExecStart=/usr/bin/python3 -I /opt/ashare-control/release_manager.py apply
TimeoutStartSec=700
EOF
cat > "$work/$unit.timer" <<'EOF'
[Unit]
Description=Check local BR04 release approval

[Timer]
OnBootSec=2min
OnUnitInactiveSec=5min
Unit=ashare-br04-release.service

[Install]
WantedBy=timers.target
EOF
for f in "$unit.service" "$unit.timer"; do
    p="/etc/systemd/system/$f"
    if [[ -e "$p" || -L "$p" ]]; then
        test -f "$p" && test ! -L "$p"
        cmp "$work/$f" "$p"
    else
        install -o root -g root -m 0644 "$work/$f" "$p"
    fi
done
systemctl daemon-reload
systemctl enable --now "$unit.timer"
if [[ "$version" == 10 ]]; then
    /usr/bin/python3 -I "$manager" stage "$rev" 11
    /usr/bin/python3 -I "$manager" apply
fi
/usr/bin/python3 -I "$manager" status
systemctl is-active "$unit.timer"
grep '^VERSION=' "$dest/bridge.py"
echo "BR04 RELEASE GATE INSTALLED"
