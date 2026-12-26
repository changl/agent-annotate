#!/usr/bin/env python3
"""Finds work that piles up on the Macs, in Orca and in Windmill, and sends each problem to its lead through Orca
(tell_leads). Only an unread Send and a permission prompt are Chang's: those go into the Windmill variable
f/ops/host_backlog as {"at": ISO, "problems": {key: text}, ...}, and f/ops/backlog_watch mails them.

- a Send on a page that no agent has read for 30 min
- unread mail in an Orca coordinator's mailbox for 30 min
- a question from a still-running worker with no mail to it since: its coordinator is reminded at 30 min, and
  the question is reported at 60 min
- an active Orca worker whose record asks for action and that is not working and has not answered for 30 min: its
  coordinator is reminded 30 min later, and it is reported 60 min later
- a Mac over 80% busy (CPU or memory) or at wm-test's load per core limit for 30 min, sampled by
  mac-admit, with what uses its CPU and memory
- a Windmill job waiting over 5 min or running over 60 min, or a schedule whose last 3 runs failed

usage: host_backlog.py [--dry-run]   (launchd, every 10 min, on the M1 Max)"""
import collections
import datetime
import json
import os
import pathlib
import re
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

WAIT_MIN = 30
ESCALATE_MIN = 30  # an open worker question reaches its coordinator at WAIT_MIN and is reported this much later
VARIABLE = "f/ops/host_backlog"
WATCH = "f/ops/backlog_watch"  # mails Chang; job_failed_notice reports its failures
USAGE_LEAD = "run_3822be7d9cd9"  # gets what belongs to no known Run, or what that Run's mailbox refuses
MANY = 5  # more reminders than this in one check go as one per Run
MAX_LINES = 20  # questions written out in one reminder; the rest by id
REFUSED = ("run_not_found", "sender_not_assignee")  # Orca's clear refusals of a mail; any other error may have sent it
FORGET_MIN = 24 * 60  # a reminded question is remembered this long after it was last in the inbox
ALERT = "Backlog alert:"  # starts the subject of every message to a lead
CHECKS = 2  # a lead's problem is sent once this many checks have seen it
MAX_SENDS = 3  # sends of one problem whose answer was lost
# "<a problem that says a read failed> <a problem that read would have shown>": the second is unseen, not solved.
BLINDS = [r"jobs:unreadable (wait|long|fail|missing|queue):", r"queue:full (wait|long):",
          r"orca:unreadable (unread|question|worker|orca):", r"orca:mail-unreadable (unread|question):",
          r"macs:unreadable (busy|quiet|reach):", r"reach:(.+) (busy|quiet):\1$", r"windmill:perf-(quiet|unreadable) windmill:"]
WINDMILL = "http://127.0.0.1:8860/api/w/chang/"
WMILL_LOGIN = pathlib.Path.home() / "Library/Preferences/windmill/remotes.ndjson"  # the wmill CLI's own
QUEUE_MIN, RUN_MIN, FAIL_STREAK = 5, 60, 3
MAILED = ("u/chang/mac_daily_update", "u/chang/windmill_weekly_update",  # OURS in backlog_watch.ts
          "f/ops/offmac_backup_daily", "f/ops/offmac_backup_weekly")
ROOM = 15_040  # what a Windmill variable holds: variable.value is varchar(15040)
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
READ_S = 360  # every read stops by then, leaving 60 s for the leads and 120 s for the upload in launchd's 10 min
MAC_ADMIT = pathlib.Path.home() / ".local/bin/mac-admit"
PRESSURE = pathlib.Path.home() / ".local/state/annotate-host-backlog/pressure.json"
REMINDED = PRESSURE.with_name("reminded.json")  # questions whose coordinator was already reminded
TOLD = PRESSURE.with_name("lead.json")  # per problem of a lead: checks that saw it, sends, delivered, Run
FLAGGED = PRESSURE.with_name("flagged.json")  # workers Orca flags as needing action: since when, reminded yet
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


def _save(path: pathlib.Path, value) -> None:
    """Written whole: a run stopped mid-write keeps the previous file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".partial")
    partial.write_text(json.dumps(value, sort_keys=True))
    os.replace(partial, path)


def sound(records: list, use) -> tuple:
    """(the records that use() can read, how many it cannot): one broken record costs only itself."""
    good = []
    for r in records:
        try:
            use(r)
            good.append(r)
        except (ValueError, KeyError, TypeError, AttributeError):
            pass
    return good, len(records) - len(good)


def sends(journals: dict, now) -> dict:
    """journals: {page: [delivery rows, oldest first]}. A Send read after an open one settles it. An open one without a
    readable time is named with its page, so it is not taken for solved."""
    out = {}
    for page, rows in journals.items():
        last_read = max((i for i, r in enumerate(rows) if r.get("state") == "acknowledged"), default=-1)
        for r in rows[last_read + 1:]:
            if r.get("state") not in OPEN:
                continue
            try:
                age = age_min(r["created_at"], now)
            except (ValueError, KeyError, TypeError, AttributeError):
                out[f"page:{page}"] = f"The host check could not read one of the Sends of the {page} page"
                continue
            if age >= WAIT_MIN:
                out[f"send:{page}#{r['id']}"] = f"Your Send on the {page} page has waited {int(age)} min for its agent to read it"
    return out


def read_mail(m: dict) -> None:
    """Raises when a mail has no sound time, or no text where the check reads one."""
    moment(m["created_at"]), hash(m["id"])
    for field in ("type", "run_id", "from_handle", "to_handle", "subject", "payload"):
        if not isinstance(m.get(field) or "", str):
            raise TypeError(field)
    if type(m.get("sequence") or 0) is not int or not isinstance(m["id"], str):
        raise TypeError("sequence or id")


def asker(m: dict):
    """The dispatch id in a worker's question, or None."""
    try:
        return json.loads(m.get("payload") or "{}").get("dispatchId")
    except (ValueError, AttributeError):
        return None


def open_questions(mail: list, active: dict, now) -> list:
    """(question, its age in min) for each question from a running worker that no mail to that worker has
    followed. Only mail to a worker answers it; the worker's own follow-ups go to the run. Coordinators often
    answer with `send --to dispatch:<id>` instead of `reply --id`, which leaves no thread, so any mail to the
    worker after its question counts."""
    to_worker = collections.defaultdict(list)
    for m in mail:
        if (m.get("to_handle") or "").startswith("dispatch:"):
            to_worker[m["to_handle"].removeprefix("dispatch:")].append(m)

    def order(m):  # the time is in whole seconds; within one, sequence is Orca's own order
        return moment(m["created_at"]), m.get("sequence") or 0
    out = []
    for m in mail:
        dispatch = str(asker(m)) if m.get("type") == "question" else None
        if dispatch in active and not any(r.get("thread_id") == m["id"] or order(r) > order(m) for r in to_worker[dispatch]):
            out.append((m, age_min(m["created_at"], now)))
    return out


def orca_mail(mail: list, active: dict, objectives: dict, now) -> dict:
    """mail: full inbox records. active: {dispatch id: run id} of running workers.
    An open question is reported ESCALATE_MIN after its reminder (remind_coordinators). A text for a lead starts with
    "[<run>] " (tell_leads). An alert its own lead has not read goes to the usage lead, once: its own are not reported."""
    out = {}
    for m in mail:
        age = age_min(m["created_at"], now)
        if age >= WAIT_MIN and (m.get("to_handle") or "").startswith("run:") and not m.get("read"):
            alert = (m.get("subject") or "").startswith(ALERT)
            if alert and m.get("run_id") == USAGE_LEAD:
                continue
            run = objectives.get(m.get("run_id"), m.get("run_id") or "?")
            out[f"unread:{m['id']}"] = f"{'' if alert else to_run(m.get('run_id'))}Orca mail to the coordinator of \"{run}\" unread for {int(age)} min"
    for m, age in open_questions(mail, active, now):
        if age >= WAIT_MIN + ESCALATE_MIN:
            run = objectives.get(m.get("run_id"), m.get("run_id") or "?")
            out[f"question:{m['id']}"] = (f"{to_run(m.get('run_id'))}" + f"A worker in \"{run}\" has waited {int(age)} min for an answer (its coordinator was reminded at {WAIT_MIN} min)")
    return out


def load_reminded(path: pathlib.Path, now) -> dict:
    """{question id: {"at": when it was last in the inbox, "again": bool}}, for questions whose coordinator was reminded;
    again: the answer to that was unclear, so one more try is left. An entry without a sound time counts as reminded now;
    an older file is a list of ids."""
    try:
        raw = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    if isinstance(raw, list):
        raw = {i: None for i in raw if isinstance(i, str)}
    kept = {}
    for i, entry in (raw.items() if isinstance(raw, dict) else ()):
        try:
            moment(entry["at"])
            kept[i] = {"at": entry["at"], "again": entry.get("again") is True}
        except (ValueError, KeyError, TypeError, AttributeError):
            kept[i] = {"at": stamp(now), "again": False}
    return kept


def remind_coordinators(mail: list, active: dict, now, send, path: pathlib.Path) -> None:
    """Mail each open question's Run once, as a high-priority status (orca-quiet-wait wakes on it), once it is WAIT_MIN
    old; more than MANY at once go as one mail per Run. send(run, subject, body) raises KeyError when Orca did not take it:
    tried again next run. Any other failure can have arrived: tried once more next run, then it counts as sent.
    path keeps the ids already reminded by age, so an empty or short inbox forgets none."""
    here = {m["id"] for m in mail}
    done = {i: {**e, "at": stamp(now)} if i in here else e for i, e in load_reminded(path, now).items() if i in here or age_min(e["at"], now) < FORGET_MIN}
    due = {m["id"]: (m, age) for m, age in open_questions(mail, active, now)
           if age >= WAIT_MIN and m.get("run_id") and (m["id"] not in done or done[m["id"]]["again"])}
    batches = collections.defaultdict(list)
    for i, (m, age) in due.items():
        batches[m["run_id"] if len(due) > MANY else i].append((m, age))
    for batch in batches.values():
        ids = [m["id"] for m, _ in batch]
        oldest = int(max(age for _, age in batch))
        subject = (f"Unanswered worker question {ids[0]} for {oldest} min" if len(ids) == 1 else
                   f"{len(ids)} unanswered worker questions, the oldest for {oldest} min")
        lines = [f"{m.get('from_handle')} asked \"{(m.get('subject') or '')[:100]}\" at {m['created_at']} and no mail has reached it since. "
                 f"Answer with: orca orchestration reply --id {m['id']} --body \"...\"." for m, _ in batch]
        if len(lines) > MAX_LINES:
            lines[MAX_LINES:] = [f"And {len(lines) - MAX_LINES} more: {', '.join(ids[MAX_LINES:])}"]
        before = {i: done[i] for i in ids if i in done}
        done |= {i: {"at": stamp(now), "again": i not in before} for i in ids}
        _save(path, done)  # first, so a check stopped while sending counts as an unclear answer
        try:
            send(batch[0][0]["run_id"], subject, "\n".join([*lines, f"What is still open {ESCALATE_MIN} min from now is reported to this Run as an alert (host_backlog.py)."]))
            done |= {i: {"at": stamp(now), "again": False} for i in ids}
        except KeyError as error:
            print(f"reminder for {', '.join(ids)} not taken: {str(error)[:200]}", file=sys.stderr)
            for i in ids:
                del done[i]
            done |= before
        except Exception as error:  # noqa: BLE001 - one uncertain reminder must not cost the report
            print(f"reminder for {', '.join(ids)} unanswered: {str(error)[:200]}", file=sys.stderr)
    _save(path, done)


def _active(p: dict, now) -> bool:
    """By a fresh reading with a sound time, the agent is working or itself reported under WAIT_MIN ago.
    observedAt is the agent's last state change (ms), not the time of this read, so it ages while a worker is stuck."""
    live = p.get("liveness") or {}
    if (live.get("verdict") != "live" or live.get("source") != "agent_status"
            or (p.get("evidence") or {}).get("liveStatus") != "fresh"):
        return False
    seen, at = live.get("observedAt"), now.timestamp()
    # it may be a few minutes after `now`, which is taken before the reads; none, zero or further ahead is a bad clock
    if type(seen) not in (int, float) or not 0 < seen / 1000 < at + 600:
        return False
    return (p.get("stage") or {}).get("activity") == "working" or at - seen / 1000 < WAIT_MIN * 60


def _flag(w: dict, now):
    """Why Orca says this worker needs action, or None. Orca keeps `input` on live, working workers, once for a
    week, so an active worker is not stuck, whatever its age. A permission wait always counts: only a person ends it."""
    p = w.get("projection") or {}
    attention = p.get("attention") or {}
    categories = attention.get("categories") or []
    if not attention.get("requiresAction") or ("permission" not in categories and _active(p, now)):
        return None
    return ", ".join(categories) or "needs action"


def read_worker(w: dict, now) -> None:
    """Raises when a worker has no id, or a state the check cannot read."""
    hash((w["dispatchId"], w.get("runId"))), _flag(w, now)


def _key(w: dict, why: str) -> str:
    """A permission prompt has its own kind, because only that one goes to Chang; its clock starts when it does."""
    return f"{'permission' if 'permission' in why else 'worker'}:{w.get('dispatchId')}"


def load_flagged(path: pathlib.Path) -> dict:
    """{_key(): {"since": ISO, "reminded": bool}} for workers Orca flagged at the last check; bad entries drop."""
    try:
        raw = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    kept = {}
    for dispatch, entry in (raw.items() if isinstance(raw, dict) else ()):
        try:
            moment(entry["since"])
            kept[dispatch] = {"since": entry["since"], "reminded": entry.get("reminded") is True}
        except (TypeError, KeyError, ValueError, AttributeError):
            continue
    return kept


def orca_workers(workers: list, objectives: dict, now, flagged: dict) -> dict:
    """A flagged worker is reported once flagged for WAIT_MIN + ESCALATE_MIN by this check's own clock (Orca gives
    no start time; flagged = load_flagged()); its coordinator is reminded at WAIT_MIN (remind_flagged)."""
    out = {}
    for w in workers:
        why = _flag(w, now)
        since = (flagged.get(_key(w, why)) or {}).get("since") if why else None
        if since and (age := age_min(since, now)) >= WAIT_MIN + ESCALATE_MIN:
            run = objectives.get(w.get("runId"), w.get("runId") or "?")
            out[_key(w, why)] = (f"{'' if 'permission' in why else to_run(w.get('runId'))}An Orca worker in \"{run}\" is stuck: {why} "
                                 f"for {int(age)} min (its coordinator was reminded at {WAIT_MIN} min)")
    return out


def remind_flagged(workers: list, now, send, path: pathlib.Path) -> None:
    """Start the clock for each newly flagged worker, mail its Run once the flag is WAIT_MIN old, drop the clock when
    the flag clears. workers: the complete active list. send(run, subject, body) raises on failure; retried next run.
    shortcut: a flag that clears and comes back between two checks keeps its first time; fine at a 10-min cadence."""
    before, following = load_flagged(path), {}
    for w in workers:
        why, dispatch = _flag(w, now), w.get("dispatchId")
        if not why or not dispatch:
            continue
        entry = before.get(_key(w, why))
        if not entry or age_min(entry["since"], now) < 0:  # a clock in the future would hide the worker until then
            entry = {"since": stamp(now), "reminded": False}
        if not entry["reminded"] and w.get("runId") and (age := age_min(entry["since"], now)) >= WAIT_MIN:
            try:
                send(w["runId"], f"Worker {dispatch} flagged by Orca ({why}) for {int(age)} min",
                     f"Orca marks {dispatch} (task {w.get('taskId')}) as needing action: {why}. Look: orca orchestration "
                     f"worker-show --dispatch {dispatch}. If it is still flagged {ESCALATE_MIN} min from now, "
                     f"{'Chang is mailed' if 'permission' in why else 'this Run gets an alert'} (host_backlog.py).")
                entry = {**entry, "reminded": True}
            except Exception as error:  # noqa: BLE001 - one failed reminder must not cost the report; retried next run
                print(f"reminder for {dispatch} failed: {str(error)[:200]}", file=sys.stderr)
        following[_key(w, why)] = entry
    _save(path, following)


def chang(key: str) -> bool:
    return key.startswith(("send:", "permission:"))  # as chang() in backlog_watch.ts


def to_run(run) -> str:
    return f"[{run}] " if run else ""


def tell_leads(problems: dict, send, path: pathlib.Path) -> list:
    """Sends each problem that is not Chang's once, when CHECKS checks have seen it, and forgets it when it clears: one
    question per lead and check, to the Run its text starts with, else to USAGE_LEAD, which also gets what a Run refuses.
    send(run, subject, body, type) raises KeyError when Orca did not take it, anything else when its answer is lost: that one
    is sent again, MAX_SENDS times in all. Returns the problems still open after that without an answer."""
    new = {"seen": 0, "sends": 0, "delivered": False}
    try:
        old = {k: {**new, **e} for k, e in json.loads(path.read_text()).items()}
    except (OSError, ValueError, TypeError, AttributeError):
        old = {}
    state = {k: e for k, e in old.items() if k in problems or any(re.match(b, f"{p} {k}") for p in problems for b in BLINDS)}
    due = collections.defaultdict(list)
    for key, text in problems.items():
        if chang(key):
            continue
        run = re.match(r"\[(run_\w+)\] ", text)
        entry = state.setdefault(key, {**new})
        entry.update(seen=entry["seen"] + 1, run=run[1] if run else USAGE_LEAD)
        if entry["seen"] >= CHECKS and not entry["delivered"] and entry["sends"] < MAX_SENDS:
            due[entry["run"]].append(key)
    _save(path, state)
    for run in [*(r for r in due if r != USAGE_LEAD), USAGE_LEAD]:  # last: it also gets what the others refused
        if not (keys := due[run]):
            continue
        for k in keys:
            state[k]["sends"] += 1
        _save(path, state)  # counted first, so a run stopped while sending cannot repeat it for good
        body = "\n".join([*(f"- {problems[k]} ({k})" for k in keys), "", "Yours to handle or pass on; no reply needed. Each is sent "
                          "once until it clears, and Chang is not mailed (his card #498). Sent by host_backlog.py on the M1Max (no AI)."])
        try:
            send(run, f"{ALERT} {len(keys)} new problem{'' if len(keys) == 1 else 's'}", body, "question")
            for k in keys:
                state[k]["delivered"] = True
        except KeyError as error:
            print(f"alert to {run} not taken: {error}", file=sys.stderr)
            for k in keys:
                state[k]["sends"] -= 1
            if run != USAGE_LEAD:
                due[USAGE_LEAD] += keys
        except Exception as error:  # noqa: BLE001 - one lost answer must not hold back the other leads
            print(f"alert to {run} unanswered: {str(error)[:200]}", file=sys.stderr)
        _save(path, state)
    return sorted(k for k, e in state.items() if e["sends"] >= MAX_SENDS and not e["delivered"])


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
        _save(PRESSURE, following)
    return problems


def _orca(end: float, *args) -> dict:
    """end: time.monotonic() by which every read must stop; raises TimeoutError once it has passed.
    KeyError: Orca clearly refused, so nothing was sent. Any other failure proves nothing: the mail may have arrived."""
    left = end - time.monotonic()
    if left < 1:
        raise TimeoutError("out of time")
    # Without a terminal binding Orca answers for every Run; from an agent's terminal it would scope to that Run.
    env = {k: v for k, v in os.environ.items() if not k.startswith("ORCA_")}
    proc = subprocess.run(["orca", "orchestration", *args, "--json", "--full"],
                          capture_output=True, text=True, timeout=min(60, left), env=env)
    answer = json.loads(proc.stdout)
    if not isinstance(answer, dict):
        raise ValueError("no answer of Orca")
    if answer.get("ok") is True and "result" in answer:
        return answer["result"]
    error = answer.get("error") if answer.get("ok") is False else None
    code, data = (error.get("code"), error.get("data")) if isinstance(error, dict) else (None, None)
    if code in REFUSED or isinstance(data, dict) and data.get("requestSent") is False:  # false: Orca was down or restarting
        raise KeyError(code)
    raise TimeoutError(code or "no result")


def _mail(end: float, run: str, subject: str, body: str, kind: str = "status") -> dict:
    # launchd has no Orca terminal, so the Run mails its own coordinator (Orca accepts --from run:<id>).
    # A Run may not send an escalation (sender_not_assignee); a high-priority status wakes orca-quiet-wait, and a
    # question wakes any lead.
    if end - time.monotonic() < 1:
        raise KeyError("out of time")  # not sent
    return _orca(end, "send", "--from", f"run:{run}", "--to", f"run:{run}", "--type", kind,
                 "--priority", "high", "--subject", subject, "--body", body)


def _windmill(path: str):
    logins = map(json.loads, WMILL_LOGIN.read_text().splitlines())
    token = next(login["token"] for login in logins if login["workspaceId"] == "chang")
    request = urllib.request.Request(WINDMILL + path, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(request, timeout=30) as answer:
        return json.load(answer)


def windmill_jobs(now, get=_windmill) -> dict:
    """Waiting work, long runs and failing schedules; a full worker pool shows as waiting work."""
    out, waiting, end = {}, collections.defaultdict(list), time.monotonic() + READ_S - 30  # 30: the last request's timeout
    queue, schedules = get("jobs/queue/list?per_page=100"), get("schedules/list?per_page=100")
    for job in queue:
        path = job.get("script_path") or "?"
        if not job["running"] and (age := age_min(job["scheduled_for"], now)) > QUEUE_MIN:
            waiting[path].append(age)
        if job["running"] and job.get("started_at") and (age := age_min(job["started_at"], now)) > RUN_MIN:
            out[f"long:{job['id']}"] = f"{path} has been running {int(age)} min"
    for path, ages in waiting.items():
        out[f"wait:{path}"] = f"{path}: {len(ages)} waiting for a worker, the oldest {int(max(ages))} min"
    if len(queue) >= 100:  # shortcut: page through if the queue ever holds more
        out["queue:full"] = "Windmill has 100 or more jobs queued or running; only the first 100 were checked"
    for path in set(MAILED) - {s["path"] for s in schedules}:
        out[f"missing:{path}"] = f"Schedule {path} is gone, so its failures are no longer mailed (f/ops/backlog_watch OURS)"
    # not WATCH: it fails on purpose while this check is silent, and job_failed_notice reports that
    for path in (s["path"] for s in schedules if s["enabled"] and s["path"] != WATCH):
        if time.monotonic() > end:
            raise TimeoutError("out of time")
        runs = get(f"jobs/completed/list?schedule_path={path}&per_page={FAIL_STREAK + 7}")
        last = [r["success"] for r in runs if not r.get("canceled")][:FAIL_STREAK]
        if len(last) == FAIL_STREAK and not any(last):
            out[f"fail:{path}"] = f"{path}: its last {FAIL_STREAK} runs failed"
    return out


def registered(project: str) -> set:
    """The project's published pages; raises when its file is there but cannot be read."""
    try:
        return set(json.loads((STATE / f"{project}.json").read_text()).get("slugs") or {})
    except FileNotFoundError:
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
    with ThreadPoolExecutor(2) as pool:  # both overlap the queue reads
        extra = {"macs": pool.submit(mac_pressure, now, save), "jobs": pool.submit(windmill_jobs, now)}
        problems = queues(now, time.monotonic() + READ_S, save) | windmill_perf(now)
    for name, read in extra.items():
        try:
            problems |= read.result()
        except Exception as error:  # noqa: BLE001 - they are extra and must never cost the queue report
            what = {"macs": "sample the Macs", "jobs": "read Windmill's jobs"}[name]
            problems[f"{name}:unreadable"] = f"The host check could not {what}: {str(error)[:200] or type(error).__name__}"
    return problems


def _workers(end: float, state: str, now):
    """Each page of Orca's workers whose terminal is in that state, with how many of its records cannot be read."""
    cursor = []
    for _ in range(50):  # Orca pages at 100; follow nextCursor
        page = _orca(end, "worker-list", "--terminal-state", state, "--limit", "100", *cursor)
        yield sound(page["workers"], lambda w: read_worker(w, now))
        following = (page.get("page") or {}).get("nextCursor")
        if not following:
            return
        cursor = ["--cursor", following]


def queues(now, end: float, save: bool = False) -> dict:
    # What cannot be read is named, so it is not taken for solved (BLINDS, and source() in backlog_watch.ts).
    journals, problems = {}, {}
    for path in sorted(DELIVERIES.glob("*/*.json")):
        page = f"{path.parent.name}/{path.stem}"
        try:
            if path.stem in registered(path.parent.name):  # an unpublished page keeps its journal
                journals[page] = [{**(r if isinstance(r, dict) else {"state": OPEN[0]}), "id": i}  # no record: sends() names it
                                  for i, r in json.loads(path.read_text()).get("deliveries", {}).items()]
        except (OSError, ValueError, AttributeError, TypeError):
            problems[f"page:{page}"] = f"The host check could not read the Sends of the {page} page"
    problems |= sends(journals, now)

    def send(*mail):
        return _mail(end, *mail)
    unread = "orca:unreadable"
    try:
        runs, _ = sound(_orca(end, "run-list")["runs"], lambda r: hash(r["id"]))
        objectives = {r["id"]: str(r.get("objective") or r["id"]).splitlines()[0][:70] for r in runs}
        flagged, workers = load_flagged(FLAGGED), {}  # by dispatch: a worker that Orca lists twice counts once
        for page, broken in _workers(end, "active", now):
            workers.update({w["dispatchId"]: w for w in page})
            problems |= orca_workers(page, objectives, now, flagged)  # per page: a later timeout keeps it
            if broken:
                problems[unread] = f"The host check could not read {broken} of Orca's workers"
        if save and unread not in problems:  # only with the complete list, so a worker that was not read keeps its clock
            remind_flagged(list(workers.values()), now, send, FLAGGED)
        # Orca calls the terminal of most running workers "retained", not "active": they ask too, and wait for an answer.
        for page, broken in _workers(end, "retained", now):
            workers.update({w["dispatchId"]: w for w in page if w.get("dispatchStatus") == "dispatched"})
            if broken:
                problems[unread] = f"The host check could not read {broken} of Orca's workers"
        unread = "orca:mail-unreadable"  # from here every worker was read, so only mail and questions can be missing
        active = {i: w.get("runId") for i, w in workers.items()}
        # shortcut: the newest 2000 messages reach back about 5 h on a busy day (2026-12-25); mail older than that is not seen.
        mail, broken = sound(_orca(end, "inbox", "--limit", "2000")["messages"], read_mail)
        problems |= orca_mail(mail, active, objectives, now)
        if broken:
            problems[unread] = f"The host check could not read {broken} of Orca's mails"
        if save:
            remind_coordinators(mail, active, now, send, REMINDED)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:  # TimeoutError is OSError
        problems[unread] = f"The host check could not read Orca: {type(error).__name__}"
    return problems


def report(at: str, problems: dict, unanswered: list) -> str:
    """What backlog_watch needs, always within ROOM: what is Chang's and what could not be read of it. left_out: how many had
    no room, which it then does not take for solved. unanswered: alerts to leads given up on (tell_leads), for people.
    shortcut: about 75 unread Sends fit; more are mailed as room comes free."""
    keys = sorted((k for k in problems if chang(k) or k.startswith("page:") or k == "orca:unreadable"), key=lambda k: (chang(k), k))
    for n in range(min(len(keys), 200), -1, -1):
        value = json.dumps({"at": at, "problems": {k: problems[k] for k in keys[:n]}, "left_out": len(keys) - n,
                            "unanswered": unanswered[:20]}, sort_keys=True)
        if len(value) <= ROOM:
            return value


def main() -> int:
    now = datetime.datetime.now(datetime.timezone.utc)  # timezone.utc: launchd runs the system Python 3.9
    problems = collect(now, "--dry-run" not in sys.argv)
    if "--dry-run" in sys.argv:
        print(json.dumps(problems, indent=1, sort_keys=True))
        return 0
    end, unanswered = time.monotonic() + 60, []
    try:
        unanswered = tell_leads(problems, lambda *mail: _mail(end, *mail), TOLD)
    except Exception as error:  # noqa: BLE001 - it must never cost Chang's part, the report below
        print(f"alerts to leads failed: {str(error)[:200] or type(error).__name__}", file=sys.stderr)
    return subprocess.run(["wmill", "variable", "add", report(stamp(now), problems, unanswered), VARIABLE, "--yes", "--no-secret",
                           "--description", "scripts/host_backlog.py on the M1 Max; read by f/ops/backlog_watch"],
                          capture_output=True, stdin=subprocess.DEVNULL, timeout=120).returncode


if __name__ == "__main__":
    sys.exit(main())
