#!/usr/bin/env bash
# FIN24-D8: host loopback socket, backend connection inside the lab Web namespace.
# No changes to Docker networks, production proxy, firewall or DB ports.
set -Eeuo pipefail
umask 077
[[ $EUID == 0 ]]
WEB=fin24-lab-web
PG=fin24-lab-postgres
LAB=/opt/ashare/backtest/fin24-lab
LABEL=org.ashare.fin24.lab
UNIT=fin24-lab-loopback
DIR=/etc/systemd/system
SCRIPT="$LAB/loopback-proxy.sh"
guard() {
  [[ "$(docker inspect --format '{{index .Config.Labels "org.ashare.fin24.lab"}} {{.State.Running}}' "$WEB")" == "isolated-v1 true" ]]
  [[ "$(docker inspect --format '{{index .Config.Labels "org.ashare.fin24.lab"}} {{.State.Running}}' "$PG")" == "isolated-v1 true" ]]
  [[ "$(docker network inspect --format '{{.Internal}} {{index .Labels "org.ashare.fin24.lab"}}' fin24-lab-internal)" == "true isolated-v1" ]]
}
case "$1" in
install)
  guard
  test -d "$LAB" && test ! -L "$LAB"
  for f in "$DIR/$UNIT.socket" "$DIR/$UNIT.service" "$SCRIPT"; do test ! -e "$f" && test ! -L "$f"; done
  command -v nsenter >/dev/null
  command -v ss >/dev/null
  test -z "$(ss -H -ltn 'sport = :3198')"
  PROXY=/usr/lib/systemd/systemd-socket-proxyd
  if [[ ! -x "$PROXY" ]]; then PROXY=/lib/systemd/systemd-socket-proxyd; fi
  test -x "$PROXY"
  cat > "$SCRIPT" <<'SH'
#!/usr/bin/env bash
set -Eeuo pipefail
WEB=fin24-lab-web
[[ "$(docker inspect --format '{{index .Config.Labels "org.ashare.fin24.lab"}} {{.State.Running}}' "$WEB")" == "isolated-v1 true" ]]
PID=$(docker inspect --format '{{.State.Pid}}' "$WEB")
[[ $PID =~ ^[0-9]+$ && $PID -gt 1 ]]
PROXY=/usr/lib/systemd/systemd-socket-proxyd
if [[ ! -x "$PROXY" ]]; then PROXY=/lib/systemd/systemd-socket-proxyd; fi
exec nsenter -t "$PID" -n -- "$PROXY" 127.0.0.1:3000
SH
  chmod 700 "$SCRIPT"
  cat > "$DIR/$UNIT.socket" <<'UNIT'
# FIN24 isolated lab only
[Unit]
Description=FIN24 isolated Web loopback socket
[Socket]
ListenStream=127.0.0.1:3198
Accept=no
[Install]
WantedBy=sockets.target
UNIT
  cat > "$DIR/$UNIT.service" <<'UNIT'
# FIN24 isolated lab only
[Unit]
Description=FIN24 isolated Web namespace socket relay
Requires=fin24-lab-loopback.socket
After=docker.service fin24-lab-loopback.socket
[Service]
Type=simple
ExecStart=/opt/ashare/backtest/fin24-lab/loopback-proxy.sh
Restart=no
UNIT
  chmod 644 "$DIR/$UNIT.socket" "$DIR/$UNIT.service"
  systemctl daemon-reload
  systemctl start "$UNIT.socket"
  # Explicitly not enabled at boot. Restart service after lab container recreation.
  curl --noproxy '*' -fsS --max-time 10 http://127.0.0.1:3198/login >/dev/null
  ss -H -ltn 'sport = :3198'
  echo "FIN24_LOOPBACK_PASS"
  ;;
status)
  guard
  systemctl is-active "$UNIT.socket"
  curl --noproxy '*' -fsS --max-time 10 http://127.0.0.1:3198/login >/dev/null
  ss -H -ltn 'sport = :3198'
  echo "FIN24_LOOPBACK_PASS"
  ;;
refresh)
  guard
  test -f "$DIR/$UNIT.socket" && test -f "$DIR/$UNIT.service"
  grep -Fxq '# FIN24 isolated lab only' "$DIR/$UNIT.socket"
  grep -Fxq '# FIN24 isolated lab only' "$DIR/$UNIT.service"
  systemctl stop "$UNIT.service"
  systemctl start "$UNIT.socket"
  curl --noproxy '*' -fsS --max-time 10 http://127.0.0.1:3198/login >/dev/null
  echo "FIN24_LOOPBACK_PASS"
  ;;
*) echo "Usage: install | status | refresh"; exit 1;;
esac
