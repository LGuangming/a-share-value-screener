# FIN24-D8–D11 operational acceptance

Baseline: FIN24-D real snapshot 2f593dd3499f9532cd97b1dc7d3f5f1dfc03d4db0d69f96d6400e11c6a316292,
market day 2026-11-27, 3,431 rows and 3,194 listed evidence records. The
VPS trial captured 27,448 legacy comparison cells, 21,564 equal comparable
values, zero value differences, 245 API requests at four workers, P95 43.582ms.
Host loopback returned 000, namespace loopback 200. This is not production cutover.

## D8
Run `bash scripts/fin24_lab_loopback.sh install` on root VPS after CI.
Only opens host 127.0.0.1:3198 through systemd socket activation; Web and
database remain on the existing internal network, no published database
port, no public proxy changes. Requires systemd-socket-proxyd, nsenter, ss
and free port 3198. The service enters the live lab Web namespace and connects
to 127.0.0.1:3000. No public bind. After Web container recreation run
`bash scripts/fin24_lab_loopback.sh refresh` so the old namespace is released.
The socket is not enabled at boot. Stop the two fin24-lab-loopback units
if the test is complete; do not modify other units. Validate host HTTP 200.
For browser testing use SSH local forwarding to VPS loopback and log in
with the lab-only password. Do not publish or share the lab env file.

## D9
Run `bash scripts/fin24_lab_backup.sh` while no other lab update or import
is running. Creates a root-private custom pg_dump in a unique directory,
checks SHA256, restores into a new PostgreSQL container with --network none
and separate storage, compares deterministic per-table contents and counts,
active pointer, events and key read privileges. Source fingerprints before
and after must match. It deletes only its own disposable restore container
and its temporary password file. Keeps the actual backup, receipt and hashes.
Does not back up role login secrets, root config or provide offsite DR.
No actual source DB deletion. A production restore procedure is separate.

## D10
Use a NEW independently verified FIN20 snapshot with cutoff >= the target
committed market day and a fresh read-only legacy capture for that same
published scan date. The 2026-11-28 cutoff cannot be relabelled 2026-11-30.
Do not run collection twice or reuse stale website values as current.
Use actual paths/approved hashes:

```bash
python scripts/fin24_next_session.py --snapshot "$FIN20" --snapshot-sha "$FIN20_SHA" \
  --raw /opt/ashare/archive/a-share-backtest/01_raw_data \
  --capture "$CAPTURE" --capture-sha "$CAPTURE_SHA" \
  --market-day 2026-11-30 --previous-market-day 2026-11-27 \
  --expected-current "$ACTIVE_SNAPSHOT" --output "$NEW_RUN"
```

It builds FIN21, derives an H grid from the very same pinned legacy capture,
runs H/H2/H3 and FIN24-A, validates all rows, writes a report and a **stage-only**
proposed descriptor. It creates no approval, runs no DB writes and does not
automatically select a newer FIN20 snapshot. Investigate review cells before
approving. Actual finance/market collection and FIN20 refresh must already
be complete; this tool does not implement that upstream schedule.

For an approved descriptor, existing fin24_lab_update requires independent
SHA approval. Before setting activate_shadow=true, import the corresponding
pinned legacy capture into lab (maintenance window), review same-day
comparison and verify current pointer. Scheduled activation additionally
requires lab comparison_pass. Back up the lab first. Run one approved
update manually, audit exact parity, and verify replay. Use the previous
snapshot for explicit guarded rollback if needed; old legacy clone must
also be restored for an aligned dashboard. No auto approval or prune.

`bash scripts/fin24_lab_timer.sh install` installs the immutable reviewed
source and a weekday 20:30 Asia/Shanghai timer, but does **not** enable it.
The 20:30 time is a proposed check after daily collection, not evidence of
collection completion. Missing descriptor or approval file skips service.
Enable only after verifying real second session, approved descriptor,
manual service execution, permissions and operator review. Timer consumes
approved inbox only; upstream collection/build is not automated by it.

## D11
Run the existing lab HTTP CLI with pinned source arguments, --full-universe,
--workers 8, --p95-limit-ms 500, --max-limit-ms 5000. These latency thresholds
are provisional lab acceptance targets, not a production SLA. Report all
3,194 overlap stocks, failure counts and page markers; this must not be
treated as actual browser interaction. The archive mount remains empty, so
historical archive functionality is not certified. With SSH tunnel to
localhost:3198, manually check screening filters, stock research tabs,
comparison selection and cross-snapshot indicators. Record observed results.
No production cutover, no automatic cleanup, no claim of PIT certification.
