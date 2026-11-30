# Windmill repeat-work patches for FLD (agent-annotate-265, 2026-11-30)

Not applied. Each patch is for FLD's owner, made against the live copies read 2026-11-30 (kept outside the repo in orch-20261124/windmill-265/handoff-src/a and b, as they carry contact addresses). Full numbers: windmill-265-report.md.

| Patch | File | Why (one line) | Cost |
|---|---|---|---|
| fld-down_alert-one-check.patch | Windmill script f/fld_ops/down_alert | When the site is healthy, check once a minute instead of 6 times, and write the state variable only when it changes: the job holds a worker slot 84% of the day today (1399 runs × 50 s). | A new outage is seen within 60 s instead of 10 s (about 25 s later on average). Alerts, outage behaviour and recovery-mail retries unchanged (a run keeps checking until the "back" mail is sent). |
| fld-cleanup_hourly-read-120s.patch | Windmill script f/fld_ops/cleanup_hourly | Read the Orca screen every 120 s instead of 30 s; each read starts a Node CLI (~1.1 s CPU) for the whole ~15-min run. | The result is noticed up to 90 s later. Still inside the 300 s the tab lives. |
| fld-mergewatch-backoff.patch | fld-uat uat/mergewatch.py | A commit that is checked but not processed (blocked, retryable) re-ran on every tick: 775 on_merge runs of one commit in 3 days. After 3 immediate retries it now waits 10 min, doubling to 6 h; a new commit starts fresh. | A blocked commit that later becomes processable waits up to its current backoff. |

Tests:
- `python3 -I test_down_alert.py <patched copy of down_alert.py>` → ok (fake wmill, no network).
- `sh run_mergewatch_tests.sh` → applies the patch to a scratch copy of fld-uat, runs FLD's tests/test_mergewatch.py plus test_mergewatch_backoff.py: 15 passed. The patch also resets the failure count when a new commit arrives.
- `sh make_patches.sh` rebuilds the .patch files.

Also recommended (no patch, owner decides):
1. FLD: move cleanup_hourly to the dispatch + suspend/resume pattern f/build/dispatch already uses, so it holds no worker slot for 15 min an hour.
2. FLD: apply ../handoff-0ko patches (skip work while the M1 Max is away; one notice per failure cause).
3. FLD: merge the three host-dispatch primitives (f/build/dispatch, f/uat/dispatch_m5, f/host/launch) into one.
4. FLD: merge job_failed_notice's failure scan with backlog_watch's; both scan failures every 10 min.
5. Rebex: move f/rebex_image/host_step from polling in its slot (30 s Node reads) to dispatch + suspend/resume; its jobs waited up to 48 min for a slot this week.
6. Rebex: closing the Windmill run page when done stops the browser's 500 ms polling (one job page polled 1813 times).
