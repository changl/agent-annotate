#!/usr/bin/env python3
"""Daily Windmill cost and speed check on the M1 Max (launchd, no AI). Bead agent-annotate-265.

One 10-minute window:
  cost   CPU of the Docker VM and Docker's backend on the Mac (all of Windmill: only Windmill runs in the VM)
  db     transactions, queue scans and worker pings per second
  speed  start delay of isolated bash and nativets previews (one every 100 s, so each meets idle workers)
Over the last 24 h:
  repeats  the same runnable with the same arguments started over 48 times by something other than a schedule
  waits    jobs that waited over 5 min for a worker
Writes ~/.local/state/windmill-perf/latest.json {"at", "numbers", "problems"} and appends history.jsonl.
scripts/host_backlog.py carries the problems to f/ops/backlog_watch, which mails them.
usage: perf_check.py [--window 600] [--dry-run]   (dry run: print, save no result; it still runs the preview jobs)
"""
import argparse
import datetime
import json
import pathlib
import statistics
import subprocess
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from start_delay import BODIES, TOKEN_FILE, post, rows  # noqa: E402

OUT = pathlib.Path.home() / ".local/state/windmill-perf"
HOST = ("com.apple.Virtualization.VirtualMachine", "com.docker.backend")
# Measured 2026-11-30 (report windmill-265-report.md). A problem is well past normal, not a small drift.
LIMITS = {"vm_cores": 0.6, "start_max_s": 10.0, "repeats_per_day": 48, "waits_over_5min": 5}
COUNTERS = """select json_build_object(
 'xact', (select sum(xact_commit + xact_rollback) from pg_stat_database),
 'queue_scans', (select coalesce(seq_scan, 0) + coalesce(idx_scan, 0) from pg_stat_user_tables where relname = 'v2_job_queue'),
 'pings', (select n_tup_upd from pg_stat_user_tables where relname = 'worker_ping'))"""
REPEATS = """select coalesce(j.runnable_path, '?'), count(*) from v2_job j
 left join v2_job_completed c on c.id = j.id left join v2_job_queue q on q.id = j.id
 where j.created_at > now() - interval '24 hours' and j.parent_job is null
   and coalesce(j.trigger_kind::text, '') <> 'schedule' and j.runnable_path is not null
   and coalesce(c.started_at, q.started_at) is not null
 group by j.runnable_path, md5(coalesce(j.args::text, '')) having count(*) > {n} order by 2 desc limit 5"""
# Finished jobs: wait from creation, so scheduled ones are left out (they are created a run ahead, and
# shortcut: Windmill 1.893 drops scheduled_for once a job completes, so a scheduled job's past wait is lost;
# only scheduled jobs still waiting now are counted, from the queue).
# Third column: the total over all paths, before the 5 shown.
WAITS = """select path, n, sum(n) over () from (
  select coalesce(j.runnable_path, j.kind::text) path, count(*) n from v2_job j
  left join v2_job_completed c on c.id = j.id left join v2_job_queue q on q.id = j.id
  where (j.created_at > now() - interval '24 hours' and coalesce(j.trigger_kind::text, '') <> 'schedule'
         and coalesce(c.started_at, q.started_at, now()) - j.created_at > interval '5 minutes')
     or (q.id is not null and coalesce(q.started_at, now()) - q.scheduled_for > interval '5 minutes')
  group by 1) w order by n desc limit 5"""


def host_cpu() -> float:
    out = subprocess.run(["ps", "-axco", "time=,comm="], capture_output=True, text=True, check=True).stdout
    total = 0.0
    for line in out.splitlines():
        t, _, comm = line.strip().partition(" ")
        if comm.strip() in HOST:
            total += sum(float(v) * 60 ** i for i, v in enumerate(reversed(t.split(":"))))
    return total


def window(seconds: float) -> dict:
    token = open(TOKEN_FILE).read().strip()
    c0, t0, d0 = host_cpu(), time.monotonic(), json.loads(rows(COUNTERS)[0][0])
    ids = {kind: [] for kind in BODIES}
    for _ in range(max(1, int(seconds // 100))):
        time.sleep(50)
        for kind, body in BODIES.items():
            ids[kind].append(post(token, "jobs/run/preview", body))
        time.sleep(50)
    time.sleep(max(0.0, seconds - (time.monotonic() - t0)))
    c1, wall, d1 = host_cpu(), time.monotonic() - t0, json.loads(rows(COUNTERS)[0][0])
    numbers = {"vm_cores": round((c1 - c0) / wall, 3)}
    for k in d0:
        numbers[k + "_per_s"] = round((float(d1[k]) - float(d0[k])) / wall, 2)
    for kind, job_ids in ids.items():
        listed = ",".join(f"'{i}'" for i in job_ids)
        # a job still waiting counts with its wait so far
        got = [float(r[0]) for r in rows(
            "select extract(epoch from coalesce(c.started_at, q.started_at, now()) - j.created_at) from v2_job j "
            f"left join v2_job_completed c on c.id = j.id left join v2_job_queue q on q.id = j.id where j.id in ({listed})")]
        numbers[kind + "_start_mean_s"] = round(statistics.mean(got), 2) if got else None
        numbers[kind + "_start_max_s"] = round(max(got), 2) if got else None
    return numbers


def problems_of(numbers: dict, repeats: list, waits: list) -> dict:
    out = {}
    if numbers["vm_cores"] > LIMITS["vm_cores"]:
        out["windmill:cpu"] = (f"Windmill's Docker VM used {numbers['vm_cores']:.2f} cores over 10 min "
                               f"(normal about 0.3; limit {LIMITS['vm_cores']})")
    for kind in BODIES:
        worst = numbers.get(kind + "_start_max_s")
        if worst is None or worst > LIMITS["start_max_s"]:
            out[f"windmill:start:{kind}"] = (f"A new {kind} job waited {worst} s for a worker "
                                             f"(normal under 4 s; limit {LIMITS['start_max_s']:.0f} s)")
    for path, n in repeats:  # largest first; keep that one when a path has several inputs
        out.setdefault(f"windmill:repeat:{path}",
                       f"{path} ran {n} times in 24 h with the same input (limit {LIMITS['repeats_per_day']})")
    late = int(waits[0][2]) if waits else 0
    if late > LIMITS["waits_over_5min"]:
        names = ", ".join(f"{p} ({n})" for p, n, _ in waits)
        out["windmill:waits"] = f"{late} jobs waited over 5 min for a worker in 24 h: {names}"
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--window", type=float, default=600)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    numbers = window(a.window)
    repeats = rows(REPEATS.format(n=LIMITS["repeats_per_day"]))
    waits = rows(WAITS)
    report = {"at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
              "numbers": numbers, "problems": problems_of(numbers, repeats, waits)}
    text = json.dumps(report, sort_keys=True)
    print(text)
    if not a.dry_run:
        OUT.mkdir(parents=True, exist_ok=True)
        with (OUT / "history.jsonl").open("a") as f:
            f.write(text + "\n")
        tmp = OUT / "latest.json.tmp"
        tmp.write_text(text)
        tmp.replace(OUT / "latest.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
