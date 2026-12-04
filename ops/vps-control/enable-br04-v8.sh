#!/bin/bash
# BR04 V8 candidate: check first; optional exact-revision opt-in installs only a disposable target.
set -Eeuo pipefail
umask 077
test "$(id -u)" = 0
test "$#" = 2
mode="$1"; expected="$2"
case "$mode" in --check|--approve) ;; *) exit 2;; esac
[[ "$expected" =~ ^[0-9a-f]{40}$ ]]
root="$(cd -- "$(dirname -- "$0")" && pwd -P)"
test "$(git -C "$root" rev-parse HEAD)" = "$expected"
test -z "$(git -C "$root" status --porcelain --untracked-files=all)"
command -v setfacl >/dev/null
command -v getfacl >/dev/null
id ashare-control >/dev/null
id ashare-research >/dev/null
test "$(id -gn ashare-research)" = ashare-control-research
cfg=/etc/ashare-control
dest=/opt/ashare-control
base=/var/lib/ashare-research-work
sandbox="$base/br04-sandbox"
spool=/var/lib/ashare-control-spool/operations
unit=ashare-operations-worker
drop=/etc/systemd/system/ashare-vps-control.service.d/br04-operations.conf
units=(ashare-vps-control ashare-research-worker ashare-collection-worker)
check="$(mktemp -d /tmp/br04-check.XXXXXX)"
cleanup_check(){ rm -rf -- "$check"; }
trap cleanup_check EXIT
chmod 0755 "$check"
cp -a "$root/." "$check/"
chmod -R a+rX "$check"
echo "===== OFFLINE REGRESSION ====="
runuser -u ashare-research -- /usr/bin/python3 -B -m unittest discover -s "$check" -p 'test*.py' -v
echo "===== CURRENT INSTALLATION ====="
for u in "${units[@]}"; do
    echo "$u: $(systemctl show -p ActiveState --value "$u.service") / timer $(systemctl show -p ActiveState --value "$u.timer")"
done
/usr/bin/python3 - "$dest" <<'PY'
import ast,json,sys
from pathlib import Path
p=Path(sys.argv[1])
for n in ("bridge.py","worker.py"):
    assert (p/n).is_file() and not (p/n).is_symlink()
tree=ast.parse((p/"bridge.py").read_text())
for node in tree.body:
    if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="VERSION" for t in node.targets):
        print("Installed bridge version:",ast.literal_eval(node.value))
state=Path("/var/lib/ashare-control")
counts={}
for f in state.glob("issue-*.json"):
    d=json.loads(f.read_text());k=d.get("delivery","unknown")
    counts[k]=counts.get(k,0)+1
print("Delivery counts:",counts)
PY
echo "BR04 OFFLINE CHECK PASS"
if [[ "$mode" == --check ]]; then exit 0; fi

# Refuse to take over existing operation artifacts; no production data target is added.
for p in "$sandbox" "$spool" "$cfg/operations-worker.json" "$drop" "/etc/systemd/system/$unit.service" "/etc/systemd/system/$unit.timer" "$dest/profiles/br04-smoke"; do
    test ! -e "$p" && test ! -L "$p" || { echo "Existing BR04 path: $p; inspect before retry" >&2; exit 1; }
done
backup="$(mktemp -d /root/ashare-br04-backup.XXXXXX)"
cp -a "$dest/bridge.py" "$dest/worker.py" "$cfg/config.json" "$backup/"
getfacl -p "$base" "$cfg" > "$backup/parents.acl"
active=()
for u in "${units[@]}"; do
    if systemctl is-active --quiet "$u.timer"; then active+=("$u.timer"); fi
done
changed=0
finish(){
    rc=$?
    trap - EXIT
    set +e
    if (( rc != 0 && changed )); then
        systemctl disable --now "$unit.timer" >/dev/null 2>&1
        systemctl stop "$unit.service" >/dev/null 2>&1
        cp -a "$backup/bridge.py" "$backup/worker.py" "$dest/"
        cp -a "$backup/config.json" "$cfg/"
        rm -f -- "$cfg/.br04-config.tmp" "$cfg/operations-worker.json" "$drop" "/etc/systemd/system/$unit.service" "/etc/systemd/system/$unit.timer" "$dest/profiles/br04-smoke"
        setfacl --restore="$backup/parents.acl"
        systemctl daemon-reload
        echo "Rolled back installed code/config; preserved candidate spool/sandbox for audit."
    fi
    for t in "${active[@]}"; do systemctl start "$t" || rc=1; done
    cleanup_check
    echo "Backup: $backup"
    exit "$rc"
}
trap finish EXIT
for u in "${units[@]}"; do systemctl stop "$u.timer"; done
# Stopping timers does not stop a running oneshot worker. Allow an idle
# polling invocation to finish naturally; never kill an active research job.
deadline=$((SECONDS + 120))
while :; do
    busy=()
    for u in "${units[@]}"; do
        state="$(systemctl show -p ActiveState --value "$u.service")"
        job="$(systemctl show -p Job --value "$u.service")"
        case "$state" in
            inactive|failed)
                if [[ -n "$job" && "$job" != 0 ]]; then busy+=("$u:$state:job=$job"); fi ;;
            *) busy+=("$u:$state") ;;
        esac
    done
    if (( ${#busy[@]} == 0 )); then break; fi
    if (( SECONDS >= deadline )); then
        printf 'Active worker after drain window: %s\n' "${busy[@]}" >&2
        echo "No installed files changed; retry after current work completes" >&2
        exit 1
    fi
    printf 'Waiting for natural worker exit: %s\n' "${busy[*]}"
    sleep 2
done
echo "BR04 WORKER DRAIN PASS"
/usr/bin/python3 - <<'PY'
import json
from pathlib import Path
for p in Path("/var/lib/ashare-control").glob("issue-*.json"):
    if json.loads(p.read_text()).get("delivery")!="closed":
        raise SystemExit("Outstanding Bridge receipt: drain before installing")
PY
changed=1
install -d -o ashare-research -g ashare-control-research -m 0750 "$sandbox"
# Only the disposable target is exposed for inspection.
runuser -u ashare-control -- /usr/bin/python3 -I -c 'import os,sys;assert os.access(sys.argv[1],os.X_OK)' "$base" || setfacl -m u:ashare-control:--x "$base"
setfacl -m u:ashare-control:r-x "$sandbox"
install -d -o root -g root -m 0755 "$spool"
install -d -o ashare-control -g ashare-control-research -m 2750 "$spool/requests"
install -d -o ashare-research -g ashare-control-research -m 2750 "$spool/results"
# Do not depend on supplementary groups of the interactive runuser or service.
# Default ACLs propagate to new receipt/request files; fchmod(0640) retains the
# named reader's effective read bit while removing execute and write.
setfacl -m u:ashare-research:r-x,d:u:ashare-research:r-x "$spool/requests"
setfacl -m u:ashare-control:r-x,d:u:ashare-control:r-x "$spool/results"
runuser -u ashare-research -- /usr/bin/python3 -I -c 'import os,sys;assert os.access(sys.argv[1],os.X_OK)' "$cfg" || setfacl -m u:ashare-research:--x "$cfg"
install -o root -g root -m 0644 "$root/bridge.py" "$root/worker.py" "$dest/"
cat > "$backup/br04-smoke" <<'EOF'
#!/bin/sh
set -eu
test -d signals
test -f signals/progress.note.txt
printf 'BR04 smoke passed\n'
EOF
install -o root -g root -m 0755 "$backup/br04-smoke" "$dest/profiles/br04-smoke"
cp -a "$cfg/config.json" "$cfg/.br04-config.tmp"
/usr/bin/python3 - "$cfg" "$sandbox" <<'PY'
import json,os,sys
from pathlib import Path
cfg=Path(sys.argv[1]);root=sys.argv[2]
p=cfg/".br04-config.tmp";d=json.loads(p.read_text())
assert "operation_targets" not in d and "inspect_targets" not in d
targets={"br04-sandbox":{"root":root,"operations":["mkdir","ensure_directory_mode","ensure_directory","hash_file","log_summary","write_note","run_command","workflow"],"commands":["br04-smoke"]}}
d["operation_targets"]=targets
d["inspect_targets"]={"br04-sandbox":{"root":root,"operations":["stat","list","log_summary"]}}
with p.open("w") as f:
    json.dump(d,f,indent=2);f.write("\n");f.flush();os.fsync(f.fileno())
os.replace(p,cfg/"config.json")
w={"repository_id":d["repository_id"],"profiles":{"br04-smoke":{"script":"/opt/ashare-control/profiles/br04-smoke","timeout_seconds":30}},"operation_targets":targets}
with (cfg/"operations-worker.json").open("x") as f:json.dump(w,f,indent=2)
PY
chown root:ashare-control-research "$cfg/operations-worker.json"
chmod 0640 "$cfg/operations-worker.json"
install -d -o root -g root -m 0755 "$(dirname "$drop")"
cat > "$drop" <<EOF
[Service]
ReadWritePaths=$spool/requests
ReadOnlyPaths=$sandbox $spool/results
EOF
cat > "/etc/systemd/system/$unit.service" <<EOF
[Unit]
Description=BR04 restricted operations worker

[Service]
Type=oneshot
User=ashare-research
Group=ashare-control-research
ExecStart=/usr/bin/python3 -I $dest/worker.py --lane operations --config $cfg/operations-worker.json
TimeoutStartSec=370s
UMask=0077
NoNewPrivileges=yes
PrivateTmp=yes
PrivateNetwork=yes
ProtectSystem=strict
ProtectHome=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
CapabilityBoundingSet=
ReadWritePaths=$sandbox $spool/results
ReadOnlyPaths=$spool/requests
InaccessiblePaths=-$cfg/github-token -$cfg/research-worker.json -$cfg/collection-worker.json -/var/lib/ashare-control -/var/lib/ashare-control-spool/research -/var/lib/ashare-control-spool/collection -/run/docker.sock
EOF
cat > "/etc/systemd/system/$unit.timer" <<EOF
[Unit]
Description=Poll BR04 operations queue

[Timer]
OnBootSec=30s
OnUnitInactiveSec=15s
Unit=$unit.service

[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
runuser -u ashare-control -- /usr/bin/python3 -I -c 'import sys;sys.path.insert(0,"/opt/ashare-control");import bridge;assert bridge.VERSION==8;bridge.config("/etc/ashare-control/config.json");print("Bridge config PASS")'
runuser -u ashare-research -- /usr/bin/python3 -I -c 'import sys;sys.path.insert(0,"/opt/ashare-control");import worker;worker.config("/etc/ashare-control/operations-worker.json","operations");print("Operations config PASS")'
# Verify real directory operations rather than external test -r/-x:
# some implementations of effective-ID access checks do not honor named ACLs.
runuser -u ashare-control -- /usr/bin/python3 -I -c 'import os,sys;sys.path.insert(0,"/opt/ashare-control");import bridge;[(os.close(bridge.open_local(p,True)),os.listdir(p)) for p in sys.argv[1:]]' "$spool/requests" "$spool/results" "$sandbox"
runuser -u ashare-research -- /usr/bin/python3 -I -c 'import os,sys;sys.path.insert(0,"/opt/ashare-control");import bridge;[(os.close(bridge.open_local(p,True)),os.listdir(p)) for p in sys.argv[1:]]' "$spool/requests" "$spool/results"
# Exercise actual 0640 file permissions, including the atomic worker receipt
# write pattern, under the two real service identities.
probe="$spool/requests/.br04-permission-probe"
receipt="$spool/results/.br04-permission-probe"
runuser -u ashare-control -- /usr/bin/python3 -I -c 'import os,sys; f=os.open(sys.argv[1],os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600);os.write(f,b"BR04 ACL probe");os.fchmod(f,0o640);os.close(f)' "$probe"
runuser -u ashare-research -- /usr/bin/python3 -I -c 'import sys;from pathlib import Path;assert Path(sys.argv[1]).read_bytes()==b"BR04 ACL probe"' "$probe"
runuser -u ashare-research -- /usr/bin/python3 -I -c 'import sys;from pathlib import Path;sys.path.insert(0,"/opt/ashare-control");import worker;worker.store(Path(sys.argv[1]),{"probe":True})' "$receipt"
runuser -u ashare-control -- /usr/bin/python3 -I -c 'import sys;from pathlib import Path;sys.path.insert(0,"/opt/ashare-control");import bridge;assert bridge.bounded_json(Path(sys.argv[1]))=={"probe":True}' "$receipt"
# Attempt real non-destructive write opens against the opposite queue. Never
# truncate or modify the other identity's probe file.
deny_write() {
    runuser -u "$1" -- /usr/bin/python3 -I - "$2" "$3" <<'PY'
import os,sys,uuid
from pathlib import Path
directory=Path(sys.argv[1])
file=Path(sys.argv[2])
candidate=directory/(".br04-deny-"+uuid.uuid4().hex)
try:
    fd=os.open(candidate,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
except PermissionError:
    pass
else:
    os.close(fd)
    candidate.unlink()
    raise SystemExit("Opposite queue directory unexpectedly writable")
try:
    fd=os.open(file,os.O_WRONLY|os.O_NOFOLLOW)
except PermissionError:
    pass
else:
    os.close(fd)
    raise SystemExit("Opposite queue file unexpectedly writable")
PY
}
deny_write ashare-control "$spool/results" "$receipt"
deny_write ashare-research "$spool/requests" "$probe"
runuser -u ashare-control -- rm -- "$probe"
runuser -u ashare-research -- rm -- "$receipt"
echo "BR04 TWO-WAY SPOOL ACL PASS"
systemctl start "$unit.service"
systemctl enable --now "$unit.timer"
echo "BR04 V8 SANDBOX READY; no live research target, production service or database mutation authorized."
