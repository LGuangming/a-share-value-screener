# FIN24-D7 first display release gate

The new standardized mode is an additive display adapter, NOT a replacement
for the legacy scanner, ranks, stress test, raw reports or history. Existing
legacy and shadow modes and pointers remain independent. No production
deployment or connection is authorized by this lab implementation.

## Lab acceptance order

1. CI exact revision passes; get the accepted Web artifact and actual image
   revision from the same run. Keep prior lab Web/image and original DB dump.
2. Use the existing lab owner.env and psql shim. Run the updated D9 backup
   script before migration. It recognizes the original 14-table schema and,
   after initialization, verifies the additional six display tables and grants.
3. In a reviewed checkout run `python scripts/fin24_display_lab.py init --execute`
   and `stage --execute` with the common pinned arguments below. Requires the
   dedicated ashare_test lab marker and fin24_owner. The two snapshots are
   staged without changing either active pointer.
4. Verify old-day stage, next-day finance reuse, exact payload reconstruction
   and snapshot IDs. Activate the old-day target with the original same-day
   legacy clone if available. Capture and import the new-day legacy clone
   using the existing bounded read-only capture and lab import commands,
   retaining the old capture for rollback. Run activate for the new target.
   The same-day comparison must pass, with no value differences, ambiguity,
   universe changes or legacy consolidated reports disclosed after cutoff.
   Listing evidence remains from the accepted finance base, not certified
   current tradability. New/removed security codes need separate review.
5. Launch the exact accepted lab Web with standardized mode; this is not
   a production deployment. Preserve the existing isolated Web container
   (stop/rename only after its isolation label is verified). Run
   `bash scripts/fin24_lab_vps.sh start-web IMAGE_ID MERGE_REV 3198 standardized`.
   Refresh the existing loopback socket service. Confirm /login and no
   public exposure. Run authenticated full-universe HTTP acceptance.
   Compare visible homepage row count and candidate coverage with independent
   successful-run SQL counts (not merely status 200 or panel headings).
6. Check browser filters, compare picker, research tabs, finance/market
   dates and existing published candidate results. Explicitly test
   rollback to the previously active display target, restore matching
   legacy capture, and re-activate the accepted newer target. Verify
   unchanged legacy/shadow pointer. Run updated D9 backup/restore again.

Common arguments:
```bash
COMMON=(
 --reader "$INPUT/reader"
 --financial-sha "$ACCEPTED_FINANCIAL_SHA"
 --source-sha "$ACCEPTED_FIN21_SHA"
 --diagnostics "$INPUT/diagnostics"
 --diagnostics-sha "$ACCEPTED_DIAGNOSTICS_SHA"
 --h-sha "$ACCEPTED_H_SHA"
 --preview "$PREVIEW"
 --preview-sha "$REVIEWED_PREVIEW_SHA"
)
python scripts/fin24_display_lab.py stage "${COMMON[@]}" --execute
python scripts/fin24_display_lab.py activate "${COMMON[@]}" --target "$APPROVED_TARGET" --expected-current "$CURRENT_OR_NONE" --execute
python scripts/fin24_lab_http.py "${COMMON[@]}" --target "$APPROVED_TARGET" --web-env "$LAB/web.env" --full-universe --workers 4 --expected-screen-rows "$VERIFIED_SCREEN_ROWS" --expected-candidates "$VERIFIED_CANDIDATES" --expected-covered-candidates "$VERIFIED_COVERED_CANDIDATES" --output "$RUN/display-http.json"
python scripts/fin24_display_lab.py rollback "${COMMON[@]}" --target "$PREVIOUS_TARGET" --expected-current "$APPROVED_TARGET" --execute
```

Use actual previously verified hashes, not a hash of unreviewed files.
Activation and rollback use separate explicit CAS. Rollback requires a
previously activated target; matching legacy clone is a separate operator
step. The snapshot dates stay distinct. If either stage or comparison
fails, do not bypass the gate. Existing legacy website remains unchanged.

## Production still requires separate approval

The current commands are deliberately restricted to the isolated lab.
After real lab acceptance, provision production-owned display schema and
a dedicated read-only server-side DSN, review a production-specific
migration/activation/rollback procedure, run preflight and deploy the
accepted image through the production release workflow with explicit
approval. Preserve current image/environment and default legacy mode as
fallback. Do not connect production to the lab database or join the
lab to the production network. No automatic daily activation yet:
manual approved refresh is acceptable for first release only if ongoing
freshness checks and rollback have been accepted. Finance/market
split storage is not PIT certification. Historical archive functionality
and complete strategy source switching are separate acceptance scopes.

## Dashboard publication consistency

In standardized mode, the dashboard uses uncached latest publication and
screening queries. For full-scope Net-Net publications with a valid
`rows_published` count, mismatches fail closed. Legacy/shadow caching is
unchanged. On each activation/rollback, independently count successful-run
Net-Net rows, candidates, and their intersection with display_current_listed
for the expected scan date; supply these counts to the HTTP acceptance.
A `0/0` candidate panel does not pass when published candidates exist.
