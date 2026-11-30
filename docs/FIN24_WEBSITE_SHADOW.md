# FIN24-C — website shadow read integration

## Scope and default mode

The production default is unchanged: FIN24_READ_MODE unset, empty or
`legacy` makes no FIN24 database connection and emits no shadow fields
or panels. The only other accepted mode is `shadow`. An unrecognized mode
fails closed as unavailable. No production cutover mode exists in this
revision. FIN24_READ_URL is a server-only, independently provisioned
PostgreSQL reader DSN; no fallback to legacy reader or writer credentials.
Configure only on the server, never NEXT_PUBLIC_*, and restart the web
process when changing configuration.

Use a dedicated non-superuser login with only CONNECT to the approved
shadow database, USAGE on fin24_research, and SELECT on the two views
required by this adapter. Do not grant membership in a writer role,
base-table access, or PUBLIC access. Illustrative DBA statements, after
provisioning a dedicated role and password through secure operations:

```sql
GRANT USAGE ON SCHEMA fin24_research TO fin24_reader;
GRANT SELECT ON fin24_research.shadow_rows,
    fin24_research.shadow_current_listed TO fin24_reader;
```

The adapter additionally requests default_transaction_read_only, a
five-second statement timeout and max three pool connections. Every
query uses the currently active shadow pointer within a single SQL
statement. Connection failures are generic and do not leak credentials.
No database migration or grant is performed by the web application.

## Website entry points
* /stocks/[code] finance tab: separate standardized financial panel,
  including all 28 metric status/unit entries and three statement statuses.
* /api/research/[code]: optional shadow field, source identity, explicit
  ready/not_covered/unavailable status; private no-store response.
* /research and quick preview: collapsible shadow research facts.
* /compare: separate financial comparison, retains existing picker and
  candidate labels. Do not display mixed immutable snapshot versions;
  ask user to refresh/reselect. Uncovered rows are not filled from legacy.
* / dashboard: compact shadow metric projection for existing published
  Net-Net candidates only, with same market date required. A date mismatch
  is explicitly visible. No candidate/rank/risk/eligibility recalculation;
  legacy filter bounds, pressure test, NCAV coverage and historical
  trading observations continue to use their original published fields.
  Other strategy results remain legacy until their separate scanner
  contracts are certified.

Raw total assets/liabilities/cash, historical series, turnover, PS,
dividend yield, legacy disclosed dates and stress-test values are not
provided by the standardized contract. They remain in their existing
legacy panels; do not pretend missing FIN24 fields are equivalent.
Provider and independent PE are shown separately. No null-to-zero fill.
Do not certify PIT or current trade eligibility from listing evidence.

## CI and real VPS acceptance
The CI integration uses the FIN24-B disposable PostgreSQL fixture and
a restricted reader role. Verify actual financial reads, no base-table
access or write permission, default legacy mode, null/zero preservation,
date mismatch, duplicate/mixed snapshot rejection and invalid code
handling. The screen projection also has synthetic nonempty fixtures.
Existing TypeScript, build, website and scanner regressions remain active.

FIN24-D should first provision a durable **isolated** research shadow
database and import the accepted 3,431-code FIN24-A/H2/H3 snapshot using
FIN24-B. The prior disposable VPS container was removed. Deploy a separate
test web instance, configure shadow mode and the read-only URL, and check
all four surfaces, including the 184 complete financial gap recoveries
and 2,238 provider PE fields, remaining unavailable metrics, date alignment,
mixed version handling and realistic concurrency. Compare legacy results
without changing legacy candidate/risk/trading logic. Database tests are
not a substitute for browser and full-stack real-data acceptance.
Only explicit approval permits production deployment or a future cutover.
