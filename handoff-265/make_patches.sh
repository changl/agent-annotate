#!/bin/sh
# Write one unified patch per FLD file from the a/ (live) and b/ (proposed) copies.
# a/ and b/ hold whole FLD files (with contact addresses), so they live outside the repo.
OUT=$(cd "$(dirname "$0")" && pwd)
cd /Users/changlee/projects/agent-annotate/shared/agents/orch-20261124/windmill-265/handoff-src || exit 1
git diff --no-index a/down_alert.py b/down_alert.py > "$OUT/fld-down_alert-one-check.patch"
git diff --no-index a/cleanup_hourly.py b/cleanup_hourly.py > "$OUT/fld-cleanup_hourly-read-120s.patch"
git diff --no-index a/mergewatch.py b/mergewatch.py > "$OUT/fld-mergewatch-backoff.patch"
wc -l "$OUT"/fld-*.patch
