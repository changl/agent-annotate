#!/bin/sh
# Write one unified patch per FLD file from the a/ (live) and b/ (proposed) copies.
# a/ and b/ hold whole FLD files (with contact addresses), so they live outside the repo.
# A patch is replaced only when its diff succeeds (git diff --no-index exits 1 when files differ).
OUT=$(cd "$(dirname "$0")" && pwd)
cd /Users/changlee/projects/agent-annotate/shared/agents/orch-20261124/windmill-265/handoff-src || exit 1
make() {
    git diff --no-index "a/$1" "b/$1" > "$OUT/$2.tmp"
    if [ $? -ne 1 ]; then echo "no diff for $1; $2 left as it was" >&2; mv "$OUT/$2.tmp" "$HOME/attic/$2.failed.$$"; return 1; fi
    mv "$OUT/$2.tmp" "$OUT/$2"
}
status=0
make down_alert.py fld-down_alert-one-check.patch || status=1
make cleanup_hourly.py fld-cleanup_hourly-read-120s.patch || status=1
make mergewatch.py fld-mergewatch-backoff.patch || status=1
wc -l "$OUT"/fld-*.patch
exit $status
