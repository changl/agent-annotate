# FLD patches from agent-annotate-0ko (not applied; for FLD's owner)

All 78 FLD failures in 72 h were one cause: an away Mac (M1 Max 16 off the tailnet, M5 Max travelling) counted as a failure.
Each patch is `git diff --no-index a/<file> b/<file>`; reviewed by Codex gpt-6.2-sol (high), four rounds.

- `fld-cleanup_hourly-away.patch` (planning/operations/usage-audit-2026-11-06/work/cleanup_hourly.py)
  An away M1 Max 16 is skipped like the M5 Max, ssh gets ConnectTimeout=10 (was ~75 s per call), and an absence over 3 h fails one run.
  The absence ends only when `ssh true` succeeds. Test: `python3 test_away.py <path>/cleanup_hourly.py`.
- `fld-member-sheet-check-away.patch` (services/windmill/scripts/member-sheet-check.py)
  An scp connect failure that a fresh ssh probe confirms ends the run as `mac_away` with no counts, not a failure.
  Any other scp error still fails. Test: `python3 member-sheet-check.py --selftest`.
- `fld-bill_alerts-away.patch` (Windmill f/fld_ops/bill_alerts)
  The run is skipped as `mac_away` only when a TCP connect to the M5 Max's Orca endpoint fails, before anything is sent. After 3 days with no read it fails.
  Every Orca failure after connecting fails as before. Test: `python3 run_bill_selftest.py bill_alerts.py`.
- `fld-job_failed_notice-per-cause.patch` (Windmill f/ops/job_failed_notice)
  One notice per cause (failing Macs, error name, normalized message; fleet receipts by failing host and component) while it lasts. This replaces one notice per path every 6 h.
  A success ends the cause; repeats are at most hourly. Test: `python3 test_notice.py job_failed_notice.py`.
