# FIN24-D — isolated end-to-end acceptance and approved update

## Status and boundary

D1–D5 establish an isolated persistent PostgreSQL lab, a bounded read-only
legacy website capture, the accepted FIN24 snapshot, a guarded independent
test Web, full SQL payload parity and authenticated HTTP checks. D6 consumes
an independently approved descriptor and reports storage/retention.
No production deployment, production DB writes, PIT certification, or strategy
recalculation. The prior disposable FIN24-B container has been removed.
Do not merge or promote this lab's container or database to production.

## D1 — durable lab

On VPS, from the exact accepted revision, run as root:

```bash
bash scripts/fin24_lab_vps.sh init
bash scripts/fin24_lab_vps.sh status
```

Creates only new names fin24-lab-postgres, fin24-lab-internal, fin24-lab-pgdata,
and /opt/ashare/backtest/fin24-lab (root-only configuration). Init refuses
existing resources. It uses the installed PostgreSQL image ID, a named volume,
internal network and no PostgreSQL published port. It never mounts production
data. On partial failure do not blindly remove or reuse resources; inspect
the labelled lab resources and logs. PostgreSQL restarts with its own volume.
Generated passwords are separate from production credentials. Do not publish
the lab config or copy it into a deployment environment.

In a subshell after successful init, configure the local CLI wrapper:

```bash
LAB=/opt/ashare/backtest/fin24-lab
set -a
source "$LAB/owner.env"
set +a
export PATH="$LAB/bin:$PATH"
PY=/opt/ashare-research-runtime/bin/python
```

The wrapper targets only the labelled lab container. CLI DB writes additionally
check current_database, current_user and the private lab marker. No implicit
use of DATABASE_URL or production network.

## D2/D4 — stage and reconcile

Reuse the accepted FIN24-A/H2/H3 files; use SHA values independently recorded
in FIN24-B report, not freshly calculated unreviewed approvals:

```bash
INPUT=/opt/ashare/backtest/fin21-h2-h3-fin24-a-20261130-033622-7cFCwc
COMMON=(
 --reader "$INPUT/reader"
 --financial-sha 18d3732b7b0ad56f872b419127c18e84ccd4449b595cf32b107e06eaa4d533d9
 --source-sha c863f6a698551de58ddd1f03aae1da68b025cf547889496734fa997834900d5a
 --diagnostics "$INPUT/diagnostics"
 --diagnostics-sha 66715000d90670147b9f9be0ae7cff02515c0392f5355d51f62014439bb54f0c
 --h-sha c51825f61d9200f15bf63111db74f7349c05a3af0391f74d5f8e2d7c32777c6f
)
"$PY" scripts/fin24_lab.py stage-approved "${COMMON[@]}" \
 --expected-current none --activate-shadow --execute
```

First lab stage should insert 3,431 versions; compare active snapshot
2f593dd3499f9532cd97b1dc7d3f5f1dfc03d4db0d69f96d6400e11c6a316292.
A subsequent stage requires that exact current pointer, and must reuse
unchanged rows. Activation is the lab pointer only.

For legacy data, run scripts/fin24_legacy_capture.sql through an explicitly
approved production *read-only* connection using psql -X -qAt -w
-v ON_ERROR_STOP=1 -f -. Use a repeatable-read transaction and redirect to
a private .part file; move to legacy.jsonl only after psql success.
Never pass a production writer DSN or grant new production privileges.
The capture contains mainboard directory, latest quotes, up to 120 recent
price-history observations per code, latest valid consolidated reports,
cash-flow evidence required by latest screening, and actual latest
published scan results and related job records. It is bounded, not a full
production database backup. Source capture timestamp may be newer than the
FIN21 cutoff; do not claim it reproduces original FIN21-H.

Record and review capture hash before importing. Then use the lab wrapper:

```bash
"$PY" scripts/fin24_lab.py import-legacy --capture "$CAPTURE" \
 --sha "$CAPTURE_SHA" --execute
"$PY" scripts/fin24_lab.py audit "${COMMON[@]}" | tee "$LAB/parity-report.json"
"$PY" scripts/fin24_lab.py retention --keep 20
```

Audit compares every stored payload, including status, units and zero/null,
against the pinned projection and listing evidence. Separately compares
eight matching legacy fields at their individual observation dates.
A different scan date or comparable value difference is a failed comparison
gate, not a reason to overwrite historical source values. The report separates
missing values, dates and mismatches. If dates drift, build a fresh aligned
FIN21/H/H2/H3/FIN24-A bundle; do not certify a stale dashboard. Original H
and new legacy capture are separate evidence.

## D3 — test Web artifact

After complete successful CI, download the test-only artifact
fin24-shadow-web-<PR-head-revision>-a<attempt> from the successful PR #49 run.
It contains web.tar, web-id.txt, revision.txt (tested PR merge commit),
head-revision.txt (PR source commit) and SHA256SUMS, and expires in three days.
Verify both commit identities against the approved CI run; the tested merge
commit, not the PR head, is the Web image revision label. Use an authorized GitHub artifact download or gh run download.
No production registry publishing is involved.

```bash
cd "$ARTIFACT_DIR"
sha256sum -c SHA256SUMS
test "$(cat head-revision.txt)" = "$APPROVED_HEAD_REVISION"
test "$(cat revision.txt)" = "$APPROVED_TESTED_MERGE_REVISION"
docker load -i web.tar
IMAGE=$(cat web-id.txt)
test "$(docker image inspect --format '{{.Id}}' "$IMAGE")" = "$IMAGE"
cd "$SOURCE_DIR"
bash scripts/fin24_lab_vps.sh start-web "$IMAGE" "$APPROVED_TESTED_MERGE_REVISION" 3198
```

Only loopback port 3198 is published, and no production network or storage
is mounted. Test Web guard verifies both distinct read-only roles and lab
DSNs. For browser access use a separately authenticated SSH tunnel to
127.0.0.1:3198 and the lab password from its root-only web.env (do not paste
credentials into chat or shared logs). Empty archive mount intentionally
does not certify historical archive charts/financial history.

## D5 — HTTP and concurrency

```bash
"$PY" scripts/fin24_lab_http.py "${COMMON[@]}" \
 --web-env "$LAB/web.env" --port 3198 --workers 4 --samples 40 \
 --output "$LAB/http-report.json"
```

Uses authenticated loopback API only, checks unauthorized rejection,
source/version/row identity, no-store, all originally missing report-pair
codes, positive-profit PE exceptions, a PE-gap sample and systematic
remaining sample. Increase samples to the full overlap for exhaustive API
read testing if VPS resources permit. Report p50/p95/max response time and
page HTTP statuses. SQL audit already checks every row. A browser interaction
check (tabs, comparison selection, filtering, mobile layout), load thresholds
and an aligned-date candidate-set comparison remain independent gates.
No browser certification from HTTP status alone.

## D6 — approved update and non-destructive retention

The scheduler entrypoint scripts/fin24_lab_update.py consumes a single
root-owned independently pinned JSON descriptor. Example shape:

```json
{
  "schema":"fin24-d-update-v1",
  "reader":"/opt/ashare/backtest/<new-run>/reader",
  "diagnostics":"/opt/ashare/backtest/<new-run>/diagnostics",
  "financial_sha":"<approved SHA256>",
  "source_sha":"<approved FIN21 SHA256>",
  "diagnostics_sha":"<approved H2/H3 SHA256>",
  "h_sha":"<approved H report SHA256>",
  "expected_current":"<current shadow snapshot SHA or none>",
  "activate_shadow":false
}
```

After review, put the exact descriptor SHA in a separate private approval
file. A systemd oneshot can run the following with EnvironmentFile pointing
to owner.env and PATH prefixed by the lab bin directory:

```bash
"$PY" scripts/fin24_lab_update.py --descriptor "$LAB/approved-update.json" \
 --approval-file "$LAB/approved-update.sha256" \
 --input-root /opt/ashare/backtest --execute
```

Default approval should stage only; activation must be explicitly true in the
approved descriptor. Same active version is verified and is a no-op. Older
dates and stale expected pointers fail closed. No new data collection or
automatic approval is implemented; scheduler is not installed/enabled yet.
Fresh legacy comparison evidence must accompany each new FIN21 bundle.

Retention defaults to 20 recent snapshots in the inventory report; the active
snapshot and every event-referenced snapshot are protected. It lists old
never-active candidates, reports actual table/index bytes, and deletes
nothing. Durable archive/restore verification and an explicit pruning policy
for previously activated versions are prerequisites to enabling deletion.
This is intentionally not automatic retention enforcement.

## Final gates
All CI, isolated lab creation, approved full staging, exact database payload
parity, aligned legacy comparison, real HTTP and browser tests, recurring
update with a second real aligned snapshot, backup/restore and disk budget
must be reviewed. D7 production cutover remains separate and explicitly
unapproved.
