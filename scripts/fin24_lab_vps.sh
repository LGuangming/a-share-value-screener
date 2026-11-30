#!/usr/bin/env bash
# FIN24-D isolated persistent lab. Never joins production database/network.
set -Eeuo pipefail
umask 077
ROOT=/opt/ashare/backtest/fin24-lab
PG=fin24-lab-postgres
WEB=fin24-lab-web
NET=fin24-lab-internal
VOL=fin24-lab-pgdata
LABEL=org.ashare.fin24.lab
BASE=$(cd "$(dirname "$0")/.." && pwd)
[[ $EUID == 0 ]] || { echo "Run as root"; exit 1; }
[[ $# -ge 1 ]] || { echo "init | start-web IMAGE_ID REVISION [PORT] [shadow|standardized] | status"; exit 1; }
owned() {
  [[ "$(docker inspect --format '{{index .Config.Labels "org.ashare.fin24.lab"}}' "$1")" == isolated-v1 ]]
}
ready() {
  test -d "$ROOT" && test ! -L "$ROOT" && test -f "$ROOT/web.env"
  owned "$PG"
  [[ "$(docker network inspect --format '{{.Internal}} {{index .Labels "org.ashare.fin24.lab"}}' "$NET")" == "true isolated-v1" ]]
}
case "$1" in
init)
  [[ $# == 1 ]]
  test ! -e "$ROOT"
  ! docker container inspect "$PG" >/dev/null 2>&1
  ! docker container inspect "$WEB" >/dev/null 2>&1
  ! docker network inspect "$NET" >/dev/null 2>&1
  ! docker volume inspect "$VOL" >/dev/null 2>&1
  PG_IMAGE=$(docker inspect --format '{{.Image}}' ashare-postgres)
  [[ $PG_IMAGE =~ ^sha256:[a-f0-9]{64}$ ]]
  mkdir -m 700 "$ROOT"
  docker network create --internal --label "$LABEL=isolated-v1" "$NET" >/dev/null
  docker volume create --label "$LABEL=isolated-v1" "$VOL" >/dev/null
  python3 - "$ROOT" <<'PY'
import pathlib,secrets,sys
r=pathlib.Path(sys.argv[1]);admin,owner,legacy,shadow,site,session=(secrets.token_hex(32) for _ in range(6))
(r/"postgres.env").write_text("POSTGRES_PASSWORD="+admin+"\n")
(r/"web.env").write_text(
    "DATABASE_DRIVER=postgres\nARCHIVE_STORAGE_DRIVER=local\nARCHIVE_LOCAL_ROOT=/data/archive\n"
    "DATABASE_READ_URL=postgresql://screener_reader:"+legacy+"@postgres:5432/ashare_test\n"
    "FIN24_READ_MODE=shadow\nFIN24_READ_URL=postgresql://fin24_reader:"+shadow+"@postgres:5432/ashare_test\n"
    "SITE_ACCESS_PASSWORD="+site+"\nSITE_SESSION_SECRET="+session+"\n")
(r/"owner.env").write_text("FIN24_DB_URL=postgresql://fin24_owner:"+owner+"@127.0.0.1:5432/ashare_test?sslmode=disable\n")
(r/"roles.sql").write_text(
    "CREATE ROLE fin24_owner LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD '"+owner+"';\n"
    "CREATE ROLE screener_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD '"+legacy+"';\n"
    "CREATE ROLE fin24_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD '"+shadow+"';\n"
    "CREATE DATABASE ashare_test OWNER fin24_owner;\n"
    "REVOKE CONNECT,TEMP ON DATABASE ashare_test FROM PUBLIC;\n"
    "GRANT CONNECT ON DATABASE ashare_test TO screener_reader,fin24_reader;\n")
PY
  docker run -d --name "$PG" --label "$LABEL=isolated-v1" --restart unless-stopped \
    --pull=never --network "$NET" --network-alias postgres --memory 512m --cpus 1 \
    --env-file "$ROOT/postgres.env" -v "$VOL:/var/lib/postgresql" "$PG_IMAGE" >/dev/null
  for i in $(seq 1 90); do
    docker exec "$PG" pg_isready -h 127.0.0.1 -U postgres >/dev/null 2>&1 && break
    sleep 1
  done
  docker exec "$PG" pg_isready -h 127.0.0.1 -U postgres
  docker exec "$PG" psql -X -qAt -U postgres -d postgres -c 'SHOW data_directory' | grep -Eq '^/var/lib/postgresql(/|$)'
  docker exec -i "$PG" psql -X -q -v ON_ERROR_STOP=1 -U postgres -d postgres < "$ROOT/roles.sql"
  rm "$ROOT/roles.sql"
  {
    cat "$BASE/database/neon-schema.sql" "$BASE/database/fin24-research-schema.sql"
    cat <<'SQL'
BEGIN;
CREATE SCHEMA fin24_lab;
REVOKE ALL ON SCHEMA fin24_lab FROM PUBLIC;
CREATE TABLE fin24_lab.identity(singleton boolean PRIMARY KEY CHECK(singleton),purpose text NOT NULL,legacy_capture jsonb);
INSERT INTO fin24_lab.identity VALUES(true,'fin24-shadow-isolated-v1',NULL);
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO screener_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO screener_reader;
GRANT USAGE ON SCHEMA fin24_research TO fin24_reader;
GRANT SELECT ON fin24_research.shadow_rows,fin24_research.shadow_current_listed TO fin24_reader;
COMMIT;
SQL
  } | docker exec -i "$PG" psql -X -q -v ON_ERROR_STOP=1 -U fin24_owner -d ashare_test
  mkdir -m 700 "$ROOT/bin"
  cat > "$ROOT/bin/psql" <<'SH'
#!/bin/sh
set -eu
test "$(docker inspect --format '{{index .Config.Labels "org.ashare.fin24.lab"}}' fin24-lab-postgres)" = isolated-v1
exec docker exec -i fin24-lab-postgres psql -h /var/run/postgresql -U fin24_owner -d ashare_test "$@"
SH
  chmod 700 "$ROOT/bin/psql"
  echo "FIN24_LAB_INITIALIZED: $ROOT"
  ;;
start-web)
  [[ $# == 3 || $# == 4 || $# == 5 ]]
  ready
  IMG=$2 REV=$3 PORT=3198 MODE=shadow
  if [[ $# -ge 4 ]]; then PORT=$4; fi
  if [[ $# == 5 ]]; then MODE=$5; fi
  [[ "$MODE" == shadow || "$MODE" == standardized ]]
  [[ $IMG =~ ^sha256:[a-f0-9]{64}$ && $REV =~ ^[a-f0-9]{40}$ && $PORT =~ ^[0-9]+$ ]]
  ((PORT >= 1024 && PORT <= 65535))
  [[ "$(docker image inspect --format '{{.Id}}' "$IMG")" == "$IMG" ]]
  [[ "$(docker image inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$IMG")" == "$REV" ]]
  ! docker container inspect "$WEB" >/dev/null 2>&1
  docker run -d --name "$WEB" --label "$LABEL=isolated-v1" --pull=never \
    --network "$NET" --publish "127.0.0.1:$PORT:3000" --memory 768m --cpus 1.5 \
    --user 10001:10010 --cap-drop ALL --security-opt no-new-privileges \
    --env-file "$ROOT/web.env" --env "FIN24_READ_MODE=$MODE" --tmpfs /data/archive:ro,size=1m \
    "$IMG" /app/test-web-launch.cjs >/dev/null
  echo "FIN24_LAB_WEB: http://127.0.0.1:$PORT"
  echo "FIN24_LAB_READ_MODE: $MODE"
  ;;
status)
  [[ $# == 1 ]]
  ready
  docker inspect --format '{{.Name}} {{.State.Status}} {{.Image}}' "$PG"
  if docker container inspect "$WEB" >/dev/null 2>&1; then
    owned "$WEB"; docker inspect --format '{{.Name}} {{.State.Status}} {{.Image}}' "$WEB"
  fi
  ;;
*) echo "Unknown lab action"; exit 1;;
esac
