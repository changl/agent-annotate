#!/usr/bin/env python3
"""How long a new Windmill job waits for a worker: submit tiny previews and read created -> started from Postgres.

Kinds: bash (default group), nativets (native group), and a 3-step bash flow (start of each step after the
previous one finished, which shows whether step hand-offs pay the queue sleep too).
usage: start_delay.py [--n 12] [--gap 1.7] [--wait 120]    token: secrets/superadmin.token (never printed)
Waits until every job and flow step finished (or --wait), and says how many did not, so none silently drop out.
"""
import argparse
import json
import random
import statistics
import subprocess
import sys
import time
import urllib.request

BASE = "http://127.0.0.1:8860/api/w/chang/"
TOKEN_FILE = "/Users/changlee/services/windmill/secrets/superadmin.token"
DB = ["docker", "exec", "windmill-db-1", "psql", "-U", "postgres", "-d", "windmill", "-At", "-F", "\t", "-c"]
BODIES = {
    "bash": {"language": "bash", "content": "echo ok", "args": {}},
    "nativets": {"language": "nativets", "content": "export async function main() { return 1 }", "args": {}},
}
FLOW = {"args": {}, "value": {"modules": [
    {"id": s, "value": {"type": "rawscript", "language": "bash", "content": "echo " + s, "input_transforms": {}}}
    for s in ("a", "b", "c")]}}


def post(token, path, body):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode().strip().strip('"')


def rows(sql):
    out = subprocess.run(DB + [sql], capture_output=True, text=True, check=True, timeout=60).stdout
    return [line.split("\t") for line in out.splitlines() if line]


def summary(values):
    values = sorted(values)
    if not values:
        return "none"
    p95 = values[min(len(values) - 1, int(round(0.95 * (len(values) - 1))))]
    return f"n={len(values)} mean={statistics.mean(values):.2f}s median={statistics.median(values):.2f}s p95={p95:.2f}s max={values[-1]:.2f}s"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=12)
    ap.add_argument("--gap", type=float, default=1.7)
    ap.add_argument("--wait", type=float, default=120, help="seconds to wait for every job to finish")
    a = ap.parse_args()
    token = open(TOKEN_FILE).read().strip()
    ids = {"bash": [], "nativets": [], "flow": []}
    for _ in range(a.n):
        for kind, body in BODIES.items():
            ids[kind].append(post(token, "jobs/run/preview", body))
        ids["flow"].append(post(token, "jobs/run/preview_flow", FLOW))
        time.sleep(a.gap * random.uniform(0.5, 1.5))  # random phase against the workers' poll clocks
    every = ",".join(f"'{i}'" for k in ids.values() for i in k)
    deadline = time.monotonic() + a.wait
    while True:  # every submitted job (flows: all their steps) finished, or the wait ran out
        done = int(rows(f"select count(*) from v2_job_completed where id in ({every}) or id in "
                        f"(select id from v2_job where parent_job in ({every}))")[0][0])
        if done >= 2 * a.n + 4 * a.n or time.monotonic() > deadline:  # bash + nativets, flow + 3 steps
            break
        time.sleep(2)
    for kind in ("bash", "nativets"):
        id_list = ",".join(f"'{i}'" for i in ids[kind])
        # a job not started yet counts with its wait so far: a slow start never drops out of the sample
        got = rows(f"select extract(epoch from coalesce(c.started_at, q.started_at, now()) - j.created_at), c.id is null "
                   f"from v2_job j left join v2_job_completed c on c.id=j.id left join v2_job_queue q on q.id=j.id "
                   f"where j.id in ({id_list})")
        late = sum(r[1] == "t" for r in got)
        print(f"{kind:9} start delay: {summary([float(r[0]) for r in got])}"
              + (f"  ({late} not finished after {a.wait:.0f} s; counted as waiting so far)" if late else "")
              + (f"  ({a.n - len(got)} submitted jobs not found)" if len(got) < a.n else ""))
    id_list = ",".join(f"'{i}'" for i in ids["flow"])
    # a running step has its start in the queue; a step not started (or not created yet) has none
    got = rows(f"select j.parent_job, extract(epoch from coalesce(c.started_at, q.started_at))::float8, "
               f"extract(epoch from c.completed_at)::float8 from v2_job j left join v2_job_completed c on c.id=j.id "
               f"left join v2_job_queue q on q.id=j.id where j.parent_job in ({id_list})")
    started = [r for r in got if r[1]]
    if len(started) < 3 * a.n:
        print(f"flow      {3 * a.n - len(started)} of {3 * a.n} steps not started after {a.wait:.0f} s; left out below")
    first, hand = [], []
    created = dict(rows(f"select id, extract(epoch from created_at)::float8 from v2_job where id in ({id_list})"))
    steps = {}
    for parent, start, end in started:
        steps.setdefault(parent, []).append((float(start), float(end) if end else None))
    for parent, s in steps.items():
        s.sort()
        first.append(s[0][0] - float(created[parent]))
        hand += [s[i][0] - s[i - 1][1] for i in range(1, len(s)) if s[i - 1][1] is not None]
    print(f"flow      first step: {summary(first)}")
    print(f"flow      step hand-off: {summary(hand)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
