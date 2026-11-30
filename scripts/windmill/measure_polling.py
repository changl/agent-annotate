#!/usr/bin/env python3
"""Measure what each Windmill container costs while it waits for work, on this Mac.

For each container of the `windmill` compose project, over one window (default 120 s):
  db_q_per_min   statements it sent to Postgres per minute (Postgres logs every statement, with the client
                 address, for the window only, then the setting is reset; --no-db skips this)
  cpu_s_per_h    CPU seconds per hour, from the container's cgroup cpu.stat usage_usec
  wakeups_per_s  voluntary context switches per second, summed over its threads (each one is a sleep that ended)
Postgres itself is the `db` row: its CPU and wakeups include serving everyone else's statements.

usage: measure_polling.py [--seconds N] [--no-db] [--json]
Read-only apart from the temporary statement logging: ALTER SYSTEM sets log_statement=all, a client-address prefix
and log_parameter_max_length=0 (no bind values), then puts each back (a value set before by ALTER SYSTEM is restored,
otherwise RESET); if any step fails it says so loudly, and bind values stay masked unless statement logging is off
again. One run at a time (lock file); SIGTERM/SIGHUP/SIGINT still restore; after a SIGKILL the next run refuses to
start until log_statement is reset by hand. The statement texts stay in the db container log.
"""
import argparse
import fcntl
import json
import re
import signal
import subprocess
import sys
import time
from collections import Counter

PROJECT = "windmill"
DB = "windmill-db-1"
STATEMENT = re.compile(r"^\S+ \S+ \S+ \[\d+\] (\S+) LOG:  (?:statement|execute [^:]*):")


def sh(*argv, timeout=60) -> str:
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=True).stdout


def containers() -> dict:
    """name -> IP on the compose network."""
    names = sh("docker", "ps", "--filter", f"label=com.docker.compose.project={PROJECT}", "--format", "{{.Names}}").split()
    out = {}
    for name in names:
        out[name] = sh("docker", "inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", name).strip()
    return out


def cpu_usec(name: str) -> int:
    for line in sh("docker", "exec", name, "cat", "/sys/fs/cgroup/cpu.stat").splitlines():
        key, _, value = line.partition(" ")
        if key == "usage_usec":
            return int(value)
    raise RuntimeError(f"{name}: no usage_usec")


def switches(name: str) -> dict:
    """pid/tid -> voluntary context switches, per thread (tokio and Postgres wake in worker threads).
    A thread that starts or ends inside the window counts from 0 / is lost."""
    text = sh("docker", "exec", name, "sh", "-c",
              "grep -H '^voluntary_ctxt_switches' /proc/[0-9]*/task/[0-9]*/status 2>/dev/null; true")
    out = {}
    for line in text.splitlines():
        path, _, rest = line.partition(":")
        parts = path.split("/")
        out[parts[2] + "/" + parts[4]] = int(rest.split()[-1])
    return out


def psql(sql: str) -> str:
    return sh("docker", "exec", DB, "psql", "-U", "postgres", "-d", "windmill", "-At", "-c", sql)


# Set for the window only. log_parameter_max_length=0 keeps bind values (job args, tokens) out of the log.
LOGGING = {"log_line_prefix": "%m [%p] %h ", "log_statement": "all", "log_parameter_max_length": "0"}


def literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def saved_settings() -> dict:
    """name -> value for each LOGGING setting saved by ALTER SYSTEM in postgresql.auto.conf, to put back. Read from the
    file (pg_file_settings), not the live values: a run killed between ALTER SYSTEM and reload leaves them unequal."""
    names = ",".join(literal(n) for n in LOGGING)
    rows = psql(f"SELECT DISTINCT ON (name) name, setting FROM pg_file_settings WHERE name IN ({names}) "
                f"AND sourcefile LIKE '%postgresql.auto.conf' ORDER BY name, seqno DESC")
    return dict(line.split("|", 1) for line in rows.splitlines() if line)


def reload() -> None:
    if psql("SELECT pg_reload_conf()").strip() != "t":
        raise RuntimeError("pg_reload_conf() did not return true")


def restore(saved: dict) -> None:
    """Put the LOGGING settings back, each on its own, then reload; raise after trying all of them.
    log_statement goes first, and the bind cap stays 0 (no bind values) unless statement logging was put back."""
    errors = []

    def put(name):
        try:
            psql(f"ALTER SYSTEM SET {name} = {literal(saved[name])}" if name in saved else f"ALTER SYSTEM RESET {name}")
            return True
        except Exception as error:  # noqa: BLE001 - keep restoring the rest
            errors.append(f"{name}: {error}")
            return False
    if put("log_statement"):
        put("log_parameter_max_length")
    else:
        errors.append("log_parameter_max_length: left at 0 so bind values stay out of the log")
    put("log_line_prefix")
    try:
        reload()
    except Exception as error:  # noqa: BLE001
        errors.append(f"reload: {error}")
    if errors:
        raise RuntimeError("Postgres logging NOT fully restored; check postgresql.auto.conf: " + "; ".join(errors))


def parse_statements(log_text: str) -> Counter:
    """client address -> statement count, from Postgres log lines with prefix '%m [%p] %h '."""
    counts = Counter()
    for line in log_text.splitlines():
        m = STATEMENT.match(line)
        if m:
            counts[m.group(1)] += 1
    return counts


def measure(seconds: int, db: bool) -> dict:
    ips = containers()
    by_ip = {ip: name for name, ip in ips.items()}
    before_cpu = {n: cpu_usec(n) for n in ips}
    before_sw = {n: switches(n) for n in ips}
    since = sh("date", "-u", "+%Y-%m-%dT%H:%M:%SZ").strip()
    saved = saved_settings() if db else {}
    if saved.get("log_statement") == "all":  # a killed run (SIGKILL skips the restore) left logging on, live or pending
        raise RuntimeError("log_statement=all is already saved by ALTER SYSTEM; reset it by hand first")
    try:
        if db:
            # bind cap first, so statement logging is never on with bind values shown
            for name in ("log_parameter_max_length", "log_line_prefix", "log_statement"):
                psql(f"ALTER SYSTEM SET {name} = {literal(LOGGING[name])}")
            reload()
        started = time.monotonic()
        time.sleep(seconds)
        elapsed = time.monotonic() - started
    finally:
        if db:
            restore(saved)
    after_cpu = {n: cpu_usec(n) for n in ips}
    after_sw = {n: switches(n) for n in ips}
    statements = Counter()
    if db:
        until = sh("date", "-u", "+%Y-%m-%dT%H:%M:%SZ").strip()
        logs = subprocess.run(["docker", "logs", "--since", since, "--until", until, DB],
                              capture_output=True, text=True, timeout=120)
        for ip, n in parse_statements(logs.stdout + logs.stderr).items():
            statements[by_ip.get(ip, ip)] += n
    rows = {}
    for n in sorted(ips):
        woke = sum(max(0, v - before_sw[n].get(pid, 0)) for pid, v in after_sw[n].items())
        rows[n] = {"db_q_per_min": round(statements[n] * 60 / elapsed, 1) if db else None,
                   "cpu_s_per_h": round((after_cpu[n] - before_cpu[n]) / 1e6 * 3600 / elapsed, 1),
                   "wakeups_per_s": round(woke / elapsed, 1)}
    other = {k: v for k, v in statements.items() if k not in ips}
    return {"seconds": round(elapsed), "rows": rows, "db_other_clients_per_min":
            {k: round(v * 60 / elapsed, 1) for k, v in other.items()}}


def selftest():
    sample = ("2026-11-30 03:50:00.123 UTC [77] 172.18.0.5 LOG:  execute sqlx_s_3: UPDATE v2_job_queue\n"
              "2026-11-30 03:50:00.124 UTC [78] 172.18.0.6 LOG:  statement: SELECT 1\n"
              "2026-11-30 03:50:00.125 UTC [78] 172.18.0.6 DETAIL:  parameters: $1 = 'x'\n")
    assert parse_statements(sample) == Counter({"172.18.0.5": 1, "172.18.0.6": 1}), parse_statements(sample)
    global psql
    real, sent = psql, []

    def fake(sql):
        sent.append(sql)
        if "RESET log_statement" in sql:
            raise RuntimeError("boom")
        return "t" if "pg_reload_conf" in sql else ""
    psql = fake
    try:
        restore({"log_line_prefix": "%m it's "})
        raise AssertionError("a failed RESET must raise")
    except RuntimeError as error:
        assert "NOT fully restored" in str(error) and "left at 0" in str(error), error
    finally:
        psql = real
    # statement logging could not be put back: the bind cap is not touched, the rest is
    assert sent == ["ALTER SYSTEM RESET log_statement", "ALTER SYSTEM SET log_line_prefix = '%m it''s '",
                    "SELECT pg_reload_conf()"], sent
    psql = lambda sql: "log_statement|all\n" if "pg_file_settings" in sql else ""  # noqa: E731 - saved, not yet live
    try:
        assert saved_settings() == {"log_statement": "all"}
    finally:
        psql = real
    psql = lambda sql: "f" if "pg_reload_conf" in sql else ""  # noqa: E731
    try:
        restore({})
        raise AssertionError("a reload that returns false must raise")
    except RuntimeError as error:
        assert "reload" in str(error), error
    finally:
        psql = real


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=int, default=120)
    ap.add_argument("--no-db", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        selftest()
        print("ok")
        return 0
    lock = open("/tmp/measure_polling.lock", "w")  # one run at a time: a second would save the first's settings
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("another measure_polling.py run is active", file=sys.stderr)
        return 1
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):  # run the restore on these too (SIGKILL cannot)
        signal.signal(sig, lambda n, _frame: sys.exit(128 + n))
    result = measure(a.seconds, not a.no_db)
    if a.json:
        print(json.dumps(result, indent=1))
        return 0
    print(f"window {result['seconds']} s")
    print(f"{'container':40} {'db q/min':>9} {'cpu s/h':>8} {'wakeups/s':>10}")
    for n, r in result["rows"].items():
        print(f"{n:40} {str(r['db_q_per_min']):>9} {r['cpu_s_per_h']:>8} {r['wakeups_per_s']:>10}")
    if result["db_other_clients_per_min"]:
        print("other DB clients q/min:", result["db_other_clients_per_min"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
