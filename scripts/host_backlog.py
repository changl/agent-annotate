#!/usr/bin/env python3
"""Host queues the Windmill backlog watch cannot see from Docker. Written to the
Windmill variable f/ops/host_backlog as {"at": ISO, "problems": {key: text}};
f/ops/backlog_watch mails them with its own and says so when this check goes quiet.

- a Send on a page that no agent has read for 30 min
- unread mail in an Orca coordinator's mailbox for 30 min
- a question from a still-running worker with no reply in its thread for 30 min
- an active Orca worker whose record asks for action
- a Mac over 80% busy (CPU or memory) or at wm-test's load per core limit for 30 min, sampled by
  mac-admit, with what uses its CPU and memory

usage: host_backlog.py [--dry-run]   (launchd, every 10 min, on the M1 Max)"""
import collections
import datetime
import json
import os
import pathlib
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

WAIT_MIN = 30
VARIABLE = "f/ops/host_backlog"
STATE = pathlib.Path.home() / ".claude/annotate-state/state"
DELIVERIES = STATE / "deliveries"
OPEN = ("pending", "accepted", "started", "uncertain")
BUSY_PERCENT = 80  # Chang 2026-11-26: no new work on a Mac at 80% or more
# wm-test's M1 Max admission limit (max_load_per_core in ~/.config/agent-tools/wm-test.json), fixed here so a
# failed sample cannot change it.
LOAD_PER_CORE = 2.5
BUSY_MIN = 30
GAP_MIN = 25  # a gap longer than two runs (asleep, off) restarts a Mac's busy clock
SAMPLE_S = 90  # mac-admit samples every Mac at once and each probe stops at 50 s
CENSUS_S = 30
READ_S = 360  # every read stops by then, leaving the 120 s upload inside launchd's 10 min interval
MAC_ADMIT = pathlib.Path.home() / ".local/bin/mac-admit"
PRESSURE = pathlib.Path.home() / ".local/state/annotate-host-backlog/pressure.json"
PERF = pathlib.Path.home() / ".local/state/windmill-perf/latest.json"  # scripts/windmill/perf_check.py, daily
PERF_AGENT = pathlib.Path.home() / "Library/LaunchAgents/com.changlee.windmill-perf-check.plist"
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]
PS = {"M1Max": [], "M5Max": SSH + ["m5max"], "M1Max16": SSH + ["m1max16"]}  # this script runs on the M1 Max
ASLEEP = "ssh_host_offline_or_asleep"
# connected (or local) but no usable sample in time: wm-test probe_host and mac-admit's own codes
SLOW = ("ssh_host_or_probe_timeout", "host_probe_timeout", "host_probe_failed", "sample_unreadable")
REACH = {"ssh_login_refused": "its SSH login was refused", "host_probe_identity": "another Mac answered for it",
         "not_configured": "it is not in the wm-test config"}


def age_min(stamp: str, now: datetime.datetime) -> float:
    return (now - datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00"))).total_seconds() / 60


def stamp(now: datetime.datetime) -> str:
    return now.strftime("%Y-%m-%dT%H:%M:%SZ")


def sends(journals: dict, now) -> dict:
    """journals: {page: [delivery rows, oldest first]}. A Send read after an open one settles it."""
    out = {}
    for page, rows in journals.items():
        last_read = max((i for i, r in enumerate(rows) if r.get("state") == "acknowledged"), default=-1)
        waiting = [r for r in rows[last_read + 1:] if r.get("state") in OPEN and r.get("created_at")]
        if waiting and (age := age_min(waiting[0]["created_at"], now)) >= WAIT_MIN:
            out[f"send:{page}"] = f"Your Send on the {page} page has waited {int(age)} min for its agent to read it"
    return out


def orca_mail(mail: list, active: dict, objectives: dict, now) -> dict:
    """mail: full inbox records, newest first. active: {dispatch id: run id} of running workers."""
    # Only an answer on the question's thread, from whom it was asked, to the worker that asked settles it (_answered);
    # the worker's own follow-ups and mail to another dispatch do not (agent-annotate-90ij review).
    out = {}
    for m in mail:
        age = age_min(m["created_at"], now)
        if age < WAIT_MIN:
            continue
        run = objectives.get(m.get("run_id"), m.get("run_id") or "?")
        if m.get("to_handle", "").startswith("run:") and not m.get("read"):
            # Routine mail ends with the Run id: backlog_watch groups one Run's unread mail by it (titles are cut and can
            # collide). A question or escalation is never grouped: it says what it is and carries no Run id.
            what = {"question": " (a worker's question)", "escalation": " (an escalation)"}.get(m.get("type"))
            out[f"unread:{m['id']}"] = (f"Orca mail to the coordinator of \"{run}\" unread for {int(age)} min"
                                        + (what or (f" (Run {m['run_id']})" if m.get("run_id") else "")))
        elif m.get("type") == "question":
            try:
                dispatch = json.loads(m.get("payload") or "{}").get("dispatchId")
                answered = _answered(m, mail, {m.get("to_handle")})
            except ValueError:
                dispatch, answered = None, False
            if dispatch in active and not answered:
                out[f"question:{m['id']}"] = f"A worker in \"{run}\" has waited {int(age)} min for an answer"
    return out


def orca_workers(workers: list, objectives: dict) -> dict:
    out = {}
    for w in workers:
        attention = (w.get("projection") or {}).get("attention") or {}
        if attention.get("requiresAction"):
            run = objectives.get(w.get("runId"), w.get("runId") or "?")
            why = ", ".join(attention.get("categories") or []) or "needs action"
            out[f"worker:{w['dispatchId']}"] = f"An Orca worker in \"{run}\" is stuck: {why}"
    return out


LEAD_FRESH_S = 600  # an Orca observation older than one check interval proves nothing about this check
INBOX_LIMIT = 500  # newest messages read per check


def _live(show: dict, now) -> bool:
    """Orca's own verdict for this check: live and fresh, observed at most LEAD_FRESH_S ago."""
    projection = show.get("projection") or {}
    evidence = projection.get("evidence") or {}
    seen = evidence.get("lastObservedAt")
    return ((projection.get("liveness") or {}).get("verdict") == "live" and evidence.get("liveStatus") == "fresh"
            and isinstance(seen, (int, float)) and -60 <= now.timestamp() - seen / 1000 <= LEAD_FRESH_S)


def _no_human_wait(show: dict) -> bool:
    """Orca looked at this exact worker and found no prompt only a person can answer (absent means it never looked)."""
    observation = show.get("observation") or {}
    return (observation.get("status") == "live" and observation.get("exactWorker") is True
            and "agentWait" in observation and observation["agentWait"] is None
            and (show.get("terminal") or {}).get("agentWait") is None)


def idle_leads(workers: list, mail: list, now, read) -> set:
    """Dispatches whose Orca flag is `input` alone while they wait, by design, on their own worker: a dispatched lead
    at its prompt between worker reports (agent-annotate-90ij: REPAIR-ROUNDS-LEAD ctx_9fde745a6c69, 2026-12-16).
    Judged on this sample only, nothing remembered. Every one must be proven: the lead's turn ended (agent state done),
    it is live and fresh with no human wait, no question or escalation asked by it or of it is open (only _answered()
    settles one; PR 207's rule is not used) in an inbox read that was not cut, its Run has no pending gate and a coordinator
    that waits on no person, and a worker this Dispatch created is active, live, fresh, unflagged and working.
    workers: the complete active list; read(*argv) -> Orca's result. Anything unreadable keeps the flag."""
    leads = [w for w in workers if ((w.get("projection") or {}).get("attention") or {}).get("categories") == ["input"]]
    if not leads or len(mail) >= INBOX_LIMIT:  # a full read may be cut: an older open question is not disproved
        return set()
    try:
        agents = {a.get("paneKey"): a.get("state") for a in read("agent", "list")["agents"]}
    except Exception:  # noqa: BLE001 - without agent states nothing is proven
        return set()
    out = set()
    for lead in leads:
        try:
            if _idle_lead(lead, workers, mail, agents, now, read):
                out.add(lead["dispatchId"])
        except Exception:  # noqa: BLE001 - an unreadable record keeps that lead's flag
            continue
    return out


def _answered(asked: dict, mail: list, askees: set) -> bool:
    """Affirmative evidence only: a message on the question's thread from whom it was asked (askees) to the dispatch
    that asked it (its payload's dispatchId). No named asker, or an answer to or from anyone else, is no answer."""
    asker = json.loads(asked.get("payload") or "{}").get("dispatchId")  # unreadable: raises, the flag stays
    return bool(asker) and any(r.get("thread_id") == asked["id"] and r.get("id") != asked["id"]
                               and r.get("to_handle") == f"dispatch:{asker}" and r.get("from_handle") in askees for r in mail)


def _idle_lead(lead, workers, mail, agents, now, read) -> bool:
    dispatch = lead["dispatchId"]
    show = read("orchestration", "worker-show", "--dispatch", dispatch, "--full")
    if not (show["dispatch"]["status"] == "dispatched" and _live(show, now) and _no_human_wait(show)
            and agents.get(show["dispatch"]["assigneePaneKey"]) == "done"):
        return False
    lead_handles = {lead.get("agentTerminalHandle"), f"dispatch:{dispatch}"} - {None}
    for m in mail:
        if m.get("type") not in ("question", "escalation"):
            continue
        asker = json.loads(m.get("payload") or "{}").get("dispatchId")  # unreadable: raises, the flag stays
        to_lead = m.get("to_handle") == f"dispatch:{dispatch}"
        if asker == dispatch or m.get("from_handle") in lead_handles or to_lead:  # asked by the lead, or asked of it
            if not _answered(m, mail, lead_handles if to_lead else {m.get("to_handle")}):
                return False
    if read("orchestration", "gate-list", "--run", lead["runId"], "--status", "pending", "--full")["gates"]:
        return False
    # the Run's own coordinator too: connected, looked at, not waiting on a person
    coordinator = read("orchestration", "run-show", "--id", lead["runId"], "--full")["run"]["coordinator_handle"]
    if not coordinator:
        return False
    term = read("terminal", "show", "--terminal", coordinator)["terminal"]
    if not (term["connected"] is True and not term.get("orphaned") and "agentWait" in term and term["agentWait"] is None
            and agents.get(f"{term['tabId']}:{term['leafId']}") in ("working", "done")):
        return False
    for child in workers:
        if child is lead or ((child.get("projection") or {}).get("parent") or {}).get("taskId") != lead.get("taskId"):
            continue
        record = read("orchestration", "worker-show", "--dispatch", child["dispatchId"], "--full")
        projection = record["projection"]
        if (record["dispatch"]["creatorDispatchId"] == dispatch and record["dispatch"]["status"] == "dispatched"
                and child.get("terminalState") == "active" and (projection.get("stage") or {}).get("activity") == "working"
                and (projection.get("attention") or {}).get("requiresAction") is False and _live(record, now)
                and _no_human_wait(record) and agents.get(record["dispatch"]["assigneePaneKey"]) == "working"):
            return True
    return False


def moment(text: str) -> datetime.datetime:
    """An ISO time with its zone; raises ValueError, TypeError or AttributeError for anything else."""
    parsed = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("time without a zone")
    return parsed


def reading(observed: dict) -> dict:
    """One Mac from `mac-admit --json` -> {"kind": measured | slow | asleep | unreachable, ...}.
    slow: it answers SSH but not the load check in time; asleep: off or asleep, which is not load."""
    error = observed.get("error")
    if error:
        if error.startswith(ASLEEP):
            return {"kind": "asleep"}
        return {"kind": "slow" if error.startswith(SLOW) else "unreachable", "why": error}
    sample = observed.get("sample") or {}
    idle, memory = sample.get("cpu_idle_percent"), sample.get("memory_free_percent")
    if not all(isinstance(v, (int, float)) and 0 <= v <= 100 for v in (idle, memory)):  # NaN fails the range
        return {"kind": "slow", "why": "sample unreadable"}
    hot = isinstance(observed.get("cores"), int) and observed.get("all_cores", 0) > observed["cores"]
    load = sample.get("load_per_core")
    load = (float(load) if isinstance(load, (int, float)) and not isinstance(load, bool) and 0 <= load < float("inf")
            else None)  # NaN fails the range
    return {"kind": "measured", "idle": float(idle), "memory": float(memory), "load": load, "hot": hot,
            "at": sample.get("observed_at")}


def load_state(path: pathlib.Path) -> dict:
    """The busy clocks from the last run; an unusable file or entry restarts only what it held."""
    try:
        raw = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    kept = {}
    for mac, entry in (raw.items() if isinstance(raw, dict) else ()):
        try:
            moment(entry["since"]), moment(entry["last"])
            checks, busy = int(entry["checks"]), int(entry["busy"])
            if checks >= 1 and 0 <= busy <= checks:
                kept[mac] = {"since": entry["since"], "last": entry["last"], "checks": checks, "busy": busy}
        except (TypeError, KeyError, ValueError, AttributeError):
            continue
    return kept


def _by_command(ps_text: str) -> tuple:
    """`ps -axo <number>=,comm=` -> (number summed per command, processes per command), simulators as one."""
    total, count = collections.Counter(), collections.Counter()
    for line in ps_text.splitlines():
        parts = line.split(None, 1)
        try:
            value = float(parts[0])
        except (IndexError, ValueError):
            continue
        path = parts[1].strip() if len(parts) > 1 else "?"
        name = "iOS simulators" if "CoreSimulator" in path else path.rsplit("/", 1)[-1]
        total[name] += value
        count[name] += 1
    return total, count


def families(ps_text: str, top: int = 3) -> str:
    """`ps -axo pcpu=,comm=` -> the commands using the most CPU, simulators counted as one."""
    cpu, count = _by_command(ps_text)
    return ", ".join(f"{name} about {used / 100:.1f} cores ({count[name]:,} process{'' if count[name] == 1 else 'es'})"
                     for name, used in cpu.most_common(top) if used >= 50)


def memory_users(ps_text: str, top: int = 3) -> str:
    """`ps -axo rss=,comm=` (KiB) -> the commands holding the most memory, 1 GB or more each."""
    rss, count = _by_command(ps_text)
    return ", ".join(f"{name} {kib * 1024 / 1e9:.1f} GB" + (f" ({count[name]:,} processes)" if count[name] > 1 else "")
                     for name, kib in rss.most_common(top) if kib * 1024 >= 1e9)


def pressure(readings: dict, state: dict, now, census) -> tuple:
    """readings: {mac: reading()}. state: load_state(). census(macs) -> {mac: what uses its CPU and memory},
    asked only for Macs reported as measured busy.
    Busy is CPU or memory at BUSY_PERCENT or more, or load per core at LOAD_PER_CORE or more: a Mac swapping
    with every core queued can still read just under 80% CPU. Returns (problems, next state).
    A run of checks that were busy or did not answer, each within GAP_MIN of the last, is reported once it
    spans BUSY_MIN by the Macs' own sample times; the text says how many checks measured it busy.
    Keys differ by condition (reach:, quiet:, busy:) so each gets its own confirmation and mail."""
    out, following, due = {}, {}, {}
    floor = 100 - BUSY_PERCENT
    for mac, r in readings.items():
        before = state.get(mac)
        if r["kind"] == "unreachable":
            why = REACH.get(r["why"].split(":")[0], r["why"][:120])
            out[f"reach:{mac}"] = f"The host check cannot sample the {mac}: {why}"
            if before:  # nothing known: the clock keeps its last answer and counts this check as unanswered
                following[mac] = {**before, "checks": before["checks"] + 1}
            continue
        busy = r["kind"] == "measured" and (r["idle"] <= floor or r["memory"] <= floor
                                            or (r.get("load") is not None and r["load"] >= LOAD_PER_CORE))
        if r["kind"] == "asleep" or (r["kind"] == "measured" and not busy):
            continue  # off, asleep or fine: its clock restarts
        try:
            at = moment(r.get("at"))
        except (TypeError, ValueError, AttributeError):
            at = now  # a slow Mac has no sample time
        gap = (at - moment(before["last"])).total_seconds() / 60 if before else None
        if gap is not None and 0 <= gap <= GAP_MIN:
            run = {**before, "last": at.isoformat(), "checks": before["checks"] + 1, "busy": before["busy"] + busy}
        else:
            run = {"since": at.isoformat(), "last": at.isoformat(), "checks": 1, "busy": int(busy)}
        following[mac] = run
        if (minutes := (at - moment(run["since"])).total_seconds() / 60) >= BUSY_MIN:
            due[mac] = (r, run, int(minutes))
    using = census([mac for mac, (r, _, _) in due.items() if r["kind"] == "measured"]) if due else {}
    for mac, (r, run, minutes) in due.items():
        if r["kind"] == "measured":
            now_text = f"now CPU {100 - r['idle']:.0f}% busy, memory {100 - r['memory']:.0f}% used"
            now_text += f", load {r['load']:.1f} per core" if r.get("load") is not None else ""
            now_text += ", running hot so macOS switched cores off" if r["hot"] else ""
        else:
            now_text = "not answering now"
        over = f"over its limits ({BUSY_PERCENT}% CPU or memory, load {LOAD_PER_CORE:g} per core)"
        if not run["busy"]:
            key, text = "quiet", f"The {mac} has not answered its load check for {minutes} min"
        elif run["busy"] == run["checks"]:
            key, text = "busy", f"The {mac} has been {over} for {minutes} min ({now_text})"
        else:
            key, text = "busy", (f"The {mac} has been {over} whenever it answered for {minutes} min "
                                 f"(busy in {run['busy']} of {run['checks']} checks, the others did not answer; "
                                 f"{now_text})")
        out[f"{key}:{mac}"] = text + (f"; {using[mac]}" if using.get(mac) else "")
    return out, following


def _run(command: list, timeout: int) -> str:
    try:
        return subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=timeout,
                              stdin=subprocess.DEVNULL).stdout  # a stream cut mid-character still reads
    except (OSError, subprocess.SubprocessError):
        return ""


def census(macs: list) -> dict:
    """What uses each Mac's CPU and memory, all Macs at once, each within CENSUS_S; a part ps does not
    answer in time is left out. The memory part is optional: any failure in it adds nothing."""
    macs = [mac for mac in macs if mac in PS]
    if not macs:
        return {}

    def one(mac):
        end = time.monotonic() + CENSUS_S
        cpu = families(_run(PS[mac] + ["ps", "-axo", "pcpu=,comm="], CENSUS_S))
        left = end - time.monotonic()
        try:
            memory = memory_users(_run(PS[mac] + ["ps", "-axo", "rss=,comm="], left)) if left >= 1 else ""
        except Exception:  # noqa: BLE001 - it must never cost the busy warning or the CPU census
            memory = ""
        return "; ".join(part for part in (cpu and f"using the most CPU: {cpu}",
                                           memory and f"the most memory: {memory}") if part)
    with ThreadPoolExecutor(len(macs)) as pool:
        texts = pool.map(one, macs)
    return dict(zip(macs, texts))


def sample_macs() -> list:
    # mac-admit needs Python 3.11 and runs on its own python3; launchd's PATH puts Homebrew's first.
    proc = subprocess.run([str(MAC_ADMIT), "--json"], capture_output=True, text=True, timeout=SAMPLE_S,
                          stdin=subprocess.DEVNULL)
    try:
        observed = json.loads(proc.stdout)
    except ValueError:
        observed = None
    if proc.returncode or not isinstance(observed, list) or not all(
            isinstance(o, dict) and isinstance(o.get("target"), str) for o in observed):
        raise RuntimeError(f"mac-admit exited {proc.returncode}: {(proc.stderr.strip() or proc.stdout.strip())[-160:]}")
    return observed


def mac_pressure(now, save: bool) -> dict:
    """Raises when the Macs cannot be sampled; the clocks on disk are then kept for the next run."""
    missing = {mac: {"kind": "unreachable", "why": "not_configured"} for mac in PS}  # a Mac mac-admit left out
    observed = sample_macs()
    readings = missing | {o["target"]: reading(o) for o in observed}
    problems, following = pressure(readings, load_state(PRESSURE), now, census)
    if save:
        PRESSURE.parent.mkdir(parents=True, exist_ok=True)
        partial = PRESSURE.with_suffix(".partial")
        partial.write_text(json.dumps(following, sort_keys=True))
        os.replace(partial, PRESSURE)  # a run stopped mid-write keeps the previous clocks
    return problems


def _orca(end: float, *args) -> dict:
    return _orca_cli(end, "orchestration", *args, "--full")


def _orca_cli(end: float, *args) -> dict:
    """end: time.monotonic() by which every read must stop; raises TimeoutError once it has passed."""
    left = end - time.monotonic()
    if left < 1:
        raise TimeoutError("out of time")
    # Without a terminal binding Orca answers for every Run; from an agent's terminal it would scope to that Run.
    env = {k: v for k, v in os.environ.items() if not k.startswith("ORCA_")}
    proc = subprocess.run(["orca", *args, "--json"], capture_output=True, text=True, timeout=min(60, left), env=env)
    return json.loads(proc.stdout)["result"]


def registered(project: str) -> set:
    try:
        return set(json.loads((STATE / f"{project}.json").read_text()).get("slugs") or {})
    except (OSError, ValueError, AttributeError):
        return set()


def windmill_perf(now) -> dict:
    """Problems from scripts/windmill/perf_check.py's daily run, while that run is under 26 h old."""
    quiet = {"windmill:perf-quiet": "The daily Windmill cost check has not run for over 26 h"}
    try:
        report = json.loads(PERF.read_text())
        problems = report["problems"]
        if not isinstance(problems, dict) or not all(isinstance(v, str) for v in problems.values()):
            raise TypeError
        age = age_min(report["at"], now)
        if age < -5:
            raise ValueError  # a result from the future would stay fresh forever
        return quiet if age > 26 * 60 else {str(k): v for k, v in problems.items()}
    except FileNotFoundError:
        try:  # installed but no result yet: give its first run 26 h
            installed = (now.timestamp() - PERF_AGENT.stat().st_mtime) / 60
        except FileNotFoundError:
            return {}  # not installed on this Mac
        return quiet if installed > 26 * 60 else {}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {"windmill:perf-unreadable": "The daily Windmill cost check left an unreadable result"}


def collect(now, save: bool = True) -> dict:
    with ThreadPoolExecutor(1) as pool:
        macs = pool.submit(mac_pressure, now, save)  # sampling the Macs over SSH overlaps the queue reads
        problems = queues(now, time.monotonic() + READ_S) | windmill_perf(now)
        try:
            problems |= macs.result()
        except Exception as error:  # noqa: BLE001 - the Mac check is extra and must never cost the queue report
            problems["macs:unreadable"] = f"The host check could not sample the Macs: {str(error)[:200] or type(error).__name__}"
    return problems


def queues(now, end: float) -> dict:
    journals = {}
    for path in sorted(DELIVERIES.glob("*/*.json")):
        if path.stem not in registered(path.parent.name):  # an unpublished page keeps its journal
            continue
        try:
            journals[f"{path.parent.name}/{path.stem}"] = list(json.loads(path.read_text()).get("deliveries", {}).values())
        except (OSError, ValueError, AttributeError):
            continue
    problems = sends(journals, now)
    try:
        objectives = {r["id"]: r["objective"].splitlines()[0][:70] for r in _orca(end, "run-list")["runs"]}
        workers, cursor = [], []
        for _ in range(10):  # Orca pages at 100; follow nextCursor
            page = _orca(end, "worker-list", "--terminal-state", "active", "--limit", "100", *cursor)
            workers += page["workers"]
            problems |= orca_workers(page["workers"], objectives)  # per page, so a later timeout keeps it
            following = (page.get("page") or {}).get("nextCursor")
            if not following:
                break
            cursor = ["--cursor", following]
        active = {w["dispatchId"]: w.get("runId") for w in workers}
        # shortcut: the newest 500 messages reach back about 39 h (2026-11-26); mail older than that is not seen.
        mail = _orca(end, "inbox", "--limit", str(INBOX_LIMIT))["messages"]
        problems |= orca_mail(mail, active, objectives, now)
        for dispatch in idle_leads(workers, mail, now, lambda *argv: _orca_cli(end, *argv)):
            problems.pop(f"worker:{dispatch}", None)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:  # TimeoutError is OSError
        problems["orca:unreadable"] = f"The host check could not read Orca: {type(error).__name__}"
    return problems


def main() -> int:
    now = datetime.datetime.now(datetime.timezone.utc)  # timezone.utc: launchd runs the system Python 3.9
    body = json.dumps({"at": stamp(now), "problems": collect(now, "--dry-run" not in sys.argv)}, sort_keys=True)
    if "--dry-run" in sys.argv:
        print(body)
        return 0
    return subprocess.run(["wmill", "variable", "add", body, VARIABLE, "--yes", "--no-secret",
                           "--description", "scripts/host_backlog.py on the M1 Max; read by f/ops/backlog_watch"],
                          capture_output=True, stdin=subprocess.DEVNULL, timeout=120).returncode


if __name__ == "__main__":
    sys.exit(main())
