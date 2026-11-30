#!/usr/bin/env bash
# FIN24-D9: private full lab dump, restore in a distinct disposable server,
# and compare every table's deterministic logical bytes, including pointer/events.
set -Eeuo pipefail
umask 077
[[ $EUID == 0 && $# == 0 ]]
LAB=/opt/ashare/backtest/fin24-lab
PG=fin24-lab-postgres
[[ "$(docker inspect --format '{{index .Config.Labels "org.ashare.fin24.lab"}} {{.State.Running}}' "$PG")" == "isolated-v1 true" ]]
test -d "$LAB" && test ! -L "$LAB"
OUT=$(mktemp -d "$LAB/backup-restore-XXXXXX")
echo "RESULT DIRECTORY: $OUT"
IMAGE=$(docker inspect --format '{{.Image}}' "$PG")
[[ $IMAGE =~ ^sha256:[a-f0-9]{64}$ ]]
# Verify source DB identity before taking a dump; no production connection.
test "$(docker exec "$PG" psql -X -qAt -U fin24_owner -d ashare_test -c \
 "SELECT purpose FROM fin24_lab.identity WHERE singleton")" = fin24-shadow-isolated-v1
fingerprint() {
  local server=$1 dest=$2
  mkdir "$dest"
  # Fixed audited lab relations; primary keys define stable row ordering.
  local tables=(
    'public.stocks:ts_code'
    'public.daily_prices:ts_code,trade_date'
    'public.price_history:ts_code,trade_date'
    'public.price_history_fetches:trade_date'
    'public.financial_reports:ts_code,kind,end_date,disclosed_at,report_type'
    'public.financial_fetch_log:ts_code'
    'public.job_runs:run_id'
    'public.screen_results:trade_date,ts_code,strategy'
    'fin24_research.snapshots:snapshot_id'
    'fin24_research.row_versions:code,row_sha'
    'fin24_research.snapshot_members:snapshot_id,code'
    'fin24_research.shadow_pointer:singleton'
    'fin24_research.shadow_events:event_id'
    'fin24_lab.identity:singleton'
  )
  local entry table keys display
  display=$(docker exec "$server" psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d ashare_test -c "SELECT EXISTS(SELECT 1 FROM pg_namespace WHERE nspname='fin24_display')")
  if [[ "$display" == t ]]; then
    tables+=('fin24_display.finance_versions:code,finance_sha' 'fin24_display.market_versions:code,market_sha' 'fin24_display.snapshots:snapshot_id' 'fin24_display.members:snapshot_id,code' 'fin24_display.pointer:singleton' 'fin24_display.events:event_id')
  fi
  # Reject unknown tables rather than asserting full parity for an incomplete inventory.
  printf '%s\n' "${tables[@]}" | cut -d: -f1 | LC_ALL=C sort > "$dest/expected-tables"
  docker exec "$server" psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d ashare_test -c \
    "SELECT schemaname||'.'||tablename FROM pg_tables WHERE schemaname IN ('public','fin24_lab','fin24_research','fin24_display') ORDER BY 1" \
    | LC_ALL=C sort > "$dest/actual-tables"
  diff -u "$dest/expected-tables" "$dest/actual-tables"
  for entry in "${tables[@]}"; do
    table=${entry%%:*}
    keys=${entry#*:}
    docker exec "$server" psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d ashare_test -c \
      "SELECT count(*) FROM $table" > "$dest/$table.count"
    docker exec "$server" psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d ashare_test -c \
      "SET TIME ZONE 'UTC'; COPY (SELECT to_jsonb(t)::text FROM $table t ORDER BY $keys) TO STDOUT" \
      | sha256sum | awk '{print $1}' > "$dest/$table.sha256"
  done
  docker exec "$server" psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d ashare_test -c \
    "SELECT current_database(),has_table_privilege('screener_reader','public.stocks','SELECT'),
     has_table_privilege('screener_reader','public.stocks','INSERT,UPDATE,DELETE,TRUNCATE'),
     has_table_privilege('fin24_reader','fin24_research.shadow_rows','SELECT'),
     has_table_privilege('fin24_reader','fin24_research.row_versions','SELECT'),
     has_table_privilege('fin24_reader','fin24_research.shadow_pointer','UPDATE')" > "$dest/privileges"
  test "$(cat "$dest/privileges")" = 'ashare_test|t|f|t|f|f'
  if [[ "$display" == t ]]; then
    docker exec "$server" psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d ashare_test -c \
      "SELECT has_table_privilege('fin24_reader','fin24_display.display_rows','SELECT'),has_table_privilege('fin24_reader','fin24_display.display_current_listed','SELECT'),has_table_privilege('fin24_reader','fin24_display.finance_versions','SELECT'),has_table_privilege('fin24_reader','fin24_display.market_versions','SELECT'),has_table_privilege('fin24_reader','fin24_display.pointer','UPDATE')" > "$dest/display-privileges"
    test "$(cat "$dest/display-privileges")" = 't|t|f|f|f'
  fi
}
echo "===== SOURCE LOGICAL FINGERPRINT ====="
fingerprint "$PG" "$OUT/source-before"
echo "===== LAB DATABASE BACKUP ====="
docker exec "$PG" pg_dump -U postgres -d ashare_test -Fc --no-password > "$OUT/lab.dump.part"
test -s "$OUT/lab.dump.part"
mv "$OUT/lab.dump.part" "$OUT/lab.dump"
(cd "$OUT"; sha256sum lab.dump > SHA256SUMS; sha256sum -c SHA256SUMS)
fingerprint "$PG" "$OUT/source-after"
diff -qr "$OUT/source-before" "$OUT/source-after"
echo "===== ISOLATED RESTORE ====="
# Random password is not printed or placed on command line.
python3 - "$OUT/restore.env" <<'PY'
import pathlib,secrets,sys
pathlib.Path(sys.argv[1]).write_text("POSTGRES_PASSWORD="+secrets.token_hex(32)+"\n")
PY
CID=""
cleanup() {
  if [[ -n "$CID" ]]; then
    if [[ "$(docker inspect --format '{{index .Config.Labels "org.ashare.fin24.restore"}}' "$CID" 2>/dev/null || true)" == disposable-v1 ]]; then
      docker rm -f -v "$CID" >/dev/null || true
    fi
  fi
  rm -f "$OUT/restore.env"
}
trap cleanup EXIT
CID=$(docker run -d --pull=never --network none --memory 512m --cpus 1 \
  --label org.ashare.fin24.restore=disposable-v1 --env-file "$OUT/restore.env" "$IMAGE")
for i in $(seq 1 90); do
  docker exec "$CID" pg_isready -h 127.0.0.1 -U postgres >/dev/null 2>&1 && break
  sleep 1
done
docker exec "$CID" pg_isready -h 127.0.0.1 -U postgres
docker exec -i "$CID" psql -X -q -v ON_ERROR_STOP=1 -U postgres -d postgres <<'SQL'
CREATE ROLE fin24_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
CREATE ROLE screener_reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
CREATE ROLE fin24_reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
CREATE DATABASE ashare_test OWNER fin24_owner;
REVOKE CONNECT,TEMP ON DATABASE ashare_test FROM PUBLIC;
GRANT CONNECT ON DATABASE ashare_test TO screener_reader,fin24_reader;
SQL
docker exec -i "$CID" pg_restore -U postgres -d ashare_test --exit-on-error --single-transaction < "$OUT/lab.dump"
fingerprint "$CID" "$OUT/restored"
diff -qr "$OUT/source-before" "$OUT/restored"
echo "===== RESTORE PASS ====="
python3 - "$OUT" <<'PY'
import json,pathlib,sys
p=pathlib.Path(sys.argv[1]); counts={f.name.removesuffix(".count"):int(f.read_text()) for f in (p/"restored").glob("*.count")}
report={"status":"PASS","table_counts":counts,"backup_bytes":(p/"lab.dump").stat().st_size,
"backup_sha256":(p/"SHA256SUMS").read_text().split()[0],"all_table_hashes_equal":True,
"read_privileges_match":True,"production_published":False,
"scope":"lab database logical restore; role login secrets/config and offsite disaster recovery excluded"}
(p/"report.json").write_text(json.dumps(report,indent=2)+"\n")
print(json.dumps(report,indent=2))
PY
echo "RESULT DIRECTORY: $OUT"
