# Bridge V2 research automation contract

## Trust boundary
Keep root-owned dispatcher, credentials, production database and deployment controls outside the research runtime. Never execute repository-supplied migration scripts as root automatically. The research UID must not have sudo, Docker socket, collection credentials or production write access.

## Release admission
Use a dedicated protected release ref and exact commit SHA. Verify successful CI for that SHA and an allowlist of changed research paths. Reject symlinks, unexpected file types, dependency/runtime changes and changes to control scripts. Stage source under a separate unprivileged identity; make admitted source read-only to the research worker. Use an atomic local release pointer and retain the prior release. No remote shell arguments.

## Jobs
Fixed profiles: status, validate, reconcile, baseline, report. Bind each job to release SHA, input digests and unique run directory. Serialize research runs with the existing pipeline lock. Keep V4 evidence immutable. Reuse signals only when input and signal implementation digests match. Enforce resource/time limits.

## Results
Publish bounded structured status, phase, exit code, counts, transition summary, checkpoint month and sanitized exception class/reason. Do not export environment, credentials, raw trades or arbitrary filesystem content. Fail closed on unknown errors. Preserve private detailed logs locally.

## Initial acceptance
1. Test release admission with wrong SHA, failed CI, disallowed paths, symlinks and rollback.
2. Verify research isolation and report redaction.
3. Admit tested H1 V5; validate provider actions and compare V4/V5 candidates.
4. Run independent portfolio through 2025-12-31 and publish aggregate results.
5. Confirm production and collection services unchanged.

This is a design contract, not an installed service. Initial local administrator installation remains required.
