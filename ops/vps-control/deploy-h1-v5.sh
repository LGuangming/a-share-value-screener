#!/bin/bash
set -Eeuo pipefail
umask 077
test "$(id -u)" = 0
test "$#" = 1 && test "$1" = --approve-h1-v5-deploy
here="$(cd -- "$(dirname -- "$0")" && pwd -P)"
exec 9>/run/lock/ashare-h1-v5-deploy.lock
flock -n 9
for f in install-h1-v5.sh register-h1-v5.sh profiles/bt05-h1-v5-baseline; do
  bash -n "$here/$f"
done
bash "$here/install-h1-v5.sh" --approve-h1-v5
# Registration owns its own configuration rollback. Retain the independently
# installed V5 service on failure for local diagnosis; do not start a job.
if ! bash "$here/register-h1-v5.sh" --approve-h1-v5-profile; then
  echo "V5 installed but registration failed; inspect backup before retry" >&2
  exit 1
fi
echo "V5 DEPLOYED AND REGISTERED; NO BACKTEST STARTED"
