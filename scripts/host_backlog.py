#!/usr/bin/env python3
"""Host queues the Windmill backlog watch cannot see from Docker. Written to the
Windmill variable f/ops/host_backlog as {"at": ISO, "problems": {key: text}};
f/ops/backlog_watch mails them with its own and says so when this check goes quiet.

- a Send on a page that no agent has read for 30 min
- unread mail in an Orca coordinator's mailbox for 30 min
- a question from a still-running worker with no answer to it since: its coordinator is reminded at 30 min,
  Chang at 60 min
- an active Orca worker whose record asks for action: its coordinator is reminded at 30 min, Chang at 60 min
- a Mac over 80% busy (CPU or memory) or at wm-test's load per core limit for 30 min, sampled by
  mac-admit, with what uses its CPU and memory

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
from concurrent.futures import ThreadPoolExecutor

WAIT_MIN = 30
ESCALATE_MIN = 30  # an open worker question reaches its coordinator at WAIT_MIN and Chang this much later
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
REMINDED = PRESSURE.with_name("reminded.json")  # questions whose coordinator was already reminded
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


def sends(journals: dict, now) -> dict:
    """journals: {page: [delivery rows, oldest first]}. A Send read after an open one settles it."""
    out = {}
    for page, rows in journals.items():
        last_read = max((i for i, r in enumerate(rows) if r.get("state") == "acknowledged"), default=-1)
        waiting = [r for r in rows[last_read + 1:] if r.get("state") in OPEN and r.get("created_at")]
        if waiting and (age := age_min(waiting[0]["created_at"], now)) >= WAIT_MIN:
            out[f"send:{page}"] = f"Your Send on the {page} page has waited {int(age)} min for its agent to read it"
    return out


BAD = (KeyError, TypeError, ValueError, AttributeError)  # a malformed record or state entry


def _dispatch(m: dict):
    """The asking worker's dispatch id from a question's payload; None when the payload is not a JSON object."""
    try:
        payload = json.loads(m.get("payload") or "{}")
    except (TypeError, ValueError):
        return None
    return payload.get("dispatchId") if isinstance(payload, dict) else None


def _topic(subject) -> str:
    """A subject without the prefixes real asks and answers carry: "Ask: x" answered by "Re: x" (FLD WAIT-761)."""
    return re.sub(r"^((re|ask)\s*:\s*)+", "", str(subject or "").strip().lower())


def _answers(r: dict, q: dict, asked: list) -> bool:
    """Mail r to a worker answers its question q: a reply in q's thread, or an unthreaded Send after q that names q's
    id or has q's subject (_topic) while no other question in asked (the worker's) shares it. Coordinators often
    answer with `send --to dispatch:<id>`, which leaves no thread (FLD WAIT-761-ROOT-1); other mail to the worker,
    such as a status saying "CI finished", answers nothing."""
    try:
        if r.get("thread_id"):
            return r["thread_id"] == q["id"]
        if moment(r["created_at"]) < moment(q["created_at"]):
            return False
        if q["id"] in f"{r.get('subject') or ''}\n{r.get('body') or ''}\n{r.get('payload') or ''}":
            return True
        topic = _topic(q.get("subject"))
        return bool(topic) and _topic(r.get("subject")) == topic and sum(
            _topic(p.get("subject")) == topic and moment(p["created_at"]) <= moment(r["created_at"]) for p in asked) == 1
    except BAD:
        return False


def _ours(m: dict) -> bool:
    """This check's own reminder (send() below): a Run's mail to itself under a reminder subject. The question and flag
    paths cover it; other mail a Run sends itself (mac-watch, overruns) stays unread mail."""
    return (str(m.get("from_handle") or "").startswith("run:") and m.get("from_handle") == m.get("to_handle")
            and bool(re.match(r"(Unanswered worker question \S+ for |Worker \S+ flagged by Orca )",
                              str(m.get("subject") or ""))))


def _sent_before(mail, run: str, prefix: str, since=None) -> bool:
    """Orca already holds this reminder: a send that timed out or lost its reply may still have been accepted."""
    for m in mail:
        try:
            if (_ours(m) and m["to_handle"] == f"run:{run}" and m["subject"].startswith(prefix)
                    and (since is None or moment(m["created_at"]) >= moment(since))):
                return True
        except BAD:
            continue
    return False


def _told(reminded: bool) -> str:
    return "its coordinator was reminded" if reminded else "its coordinator could not be reminded"


def open_questions(mail: list, active: dict, now) -> list:
    """(question, its age in min) for each question from a running worker that no mail to that worker answers
    (_answers). The worker's own follow-ups go to the run. A malformed record is skipped on its own."""
    to_worker, asked, questions = collections.defaultdict(list), collections.defaultdict(list), []
    for m in mail:
        try:
            if str(m.get("to_handle") or "").startswith("dispatch:"):
                to_worker[m["to_handle"].removeprefix("dispatch:")].append(m)
            elif m.get("type") == "question" and (dispatch := _dispatch(m)) in active:
                if not isinstance(m["id"], str):
                    raise TypeError("question id")
                moment(m["created_at"])
                asked[dispatch].append(m)
                questions.append((m, dispatch))
        except BAD:
            continue
    return [(m, age_min(m["created_at"], now)) for m, dispatch in questions
            if not any(_answers(r, m, asked[dispatch]) for r in to_worker[dispatch])]


def orca_mail(mail: list, active: dict, objectives: dict, now, reminded=frozenset()) -> dict:
    """mail: full inbox records, newest first. active: {dispatch id: run id} of running workers. reminded: question
    ids whose coordinator was reminded. An open question goes to its coordinator first (remind_coordinators) and to
    Chang only after ESCALATE_MIN more, under its one question: key, never also as unread mail."""
    out = {}
    for m in mail:
        try:
            if (m.get("type") == "question" and _dispatch(m) in active) or _ours(m):
                continue
            age = age_min(m["created_at"], now)
            if age >= WAIT_MIN and str(m.get("to_handle") or "").startswith("run:") and not m.get("read"):
                run = objectives.get(m.get("run_id"), m.get("run_id") or "?")
                out[f"unread:{m['id']}"] = f"Orca mail to the coordinator of \"{run}\" unread for {int(age)} min"
        except BAD:
            continue
    for m, age in open_questions(mail, active, now):
        if age >= WAIT_MIN + ESCALATE_MIN:
            run = objectives.get(m.get("run_id"), m.get("run_id") or "?")
            out[f"question:{m['id']}"] = (f"A worker in \"{run}\" has waited {int(age)} min for an answer "
                                          f"({_told(m['id'] in reminded)})")
    return out


def load_reminded(path: pathlib.Path) -> set:
    """Question ids already reminded; anything but a JSON list of strings reads as none."""
    try:
        raw = json.loads(path.read_text())
    except (OSError, ValueError):
        return set()
    return {i for i in raw if isinstance(i, str)} if isinstance(raw, list) else set()


def _save(path: pathlib.Path, data) -> None:
    """A state file that cannot be written costs only its own memory, never the report."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, sort_keys=True))
    except OSError as error:
        print(f"could not save {path.name}: {type(error).__name__}", file=sys.stderr)


def remind_coordinators(mail: list, active: dict, now, send, path: pathlib.Path) -> set:
    """Mail each open question's Run once, as a high-priority status (orca-quiet-wait wakes on it), once it is WAIT_MIN
    old. send(run, subject, body) raises on failure; a failed one is tried again next run unless the inbox shows Orca
    took it. path keeps the ids already reminded, pruned to mail still in the inbox read. Returns the ids reminded."""
    done = load_reminded(path)
    for m, age in open_questions(mail, active, now):
        if age < WAIT_MIN or m["id"] in done or not m.get("run_id"):
            continue
        subject = f"Unanswered worker question {m['id']} "
        try:
            if not _sent_before(mail, m["run_id"], subject):
                send(m["run_id"], f"{subject}for {int(age)} min",
                     f"{m.get('from_handle')} asked \"{(m.get('subject') or '')[:100]}\" at {m['created_at']} and no "
                     f"mail has reached it since. Answer with: orca orchestration reply --id {m['id']} --body \"...\". "
                     f"If it is still open {ESCALATE_MIN} min from now, Chang is mailed (host_backlog.py).")
            done.add(m["id"])
        except Exception as error:  # noqa: BLE001 - one failed reminder must not cost the report; retried next run
            print(f"reminder for {m['id']} failed: {str(error)[:200]}", file=sys.stderr)
    _save(path, sorted(done & {m.get("id") for m in mail if isinstance(m, dict)}))
    return done


def _flag(w: dict):
    """Why Orca says this worker needs action, or None. Orca flags live, working workers too (FLD-yc3zl: `input`
    on ctx_7d36f3609586 while it ran its own background task), so a flag goes to the coordinator first."""
    attention = (w.get("projection") or {}).get("attention") or {}
    return (", ".join(attention.get("categories") or []) or "needs action") if attention.get("requiresAction") else None


def load_flagged(path: pathlib.Path) -> dict:
    """{dispatch id: {"since": ISO, "reminded": bool}} for workers Orca flagged at the last check; bad entries drop."""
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
    """A flagged worker reaches Chang once flagged for WAIT_MIN + ESCALATE_MIN by this check's own clock (Orca gives
    no start time; flagged = load_flagged()); its coordinator is reminded at WAIT_MIN (remind_flagged)."""
    out = {}
    for w in workers:
        why = _flag(w)
        entry = flagged.get(w.get("dispatchId")) or {}
        if why and entry.get("since") and (age := age_min(entry["since"], now)) >= WAIT_MIN + ESCALATE_MIN:
            run = objectives.get(w.get("runId"), w.get("runId") or "?")
            out[f"worker:{w['dispatchId']}"] = (f"An Orca worker in \"{run}\" is stuck: {why} for {int(age)} min "
                                                f"({_told(entry.get('reminded'))})")
    return out


def remind_flagged(workers: list, now, send, path: pathlib.Path, mail=()) -> dict:
    """Start the clock for each newly flagged worker, mail its Run once the flag is WAIT_MIN old, drop the clock when
    the flag clears. workers: the complete active list. send(run, subject, body) raises on failure; retried next run
    unless mail (the inbox read) shows Orca took it. mail None (unreadable): no sends, as a lost reply cannot be
    checked; the clocks still run. Returns the new clocks.
    shortcut: a flag that clears and comes back between two checks keeps its first time; fine at a 10-min cadence."""
    before, following = load_flagged(path), {}
    for w in workers:
        why, dispatch = _flag(w), w.get("dispatchId")
        if not why or not dispatch:
            continue
        entry = before.get(dispatch) or {"since": stamp(now), "reminded": False}
        if (not entry["reminded"] and mail is not None and w.get("runId")
                and (age := age_min(entry["since"], now)) >= WAIT_MIN):
            subject = f"Worker {dispatch} flagged by Orca "
            try:
                if not _sent_before(mail, w["runId"], subject, entry["since"]):
                    send(w["runId"], f"{subject}({why}) for {int(age)} min",
                         f"Orca marks {dispatch} (task {w.get('taskId')}) as needing action: {why}. Look: orca "
                         f"orchestration worker-show --dispatch {dispatch}. If it is still flagged {ESCALATE_MIN} min "
                         f"from now, Chang is mailed (host_backlog.py).")
                entry = {**entry, "reminded": True}
            except Exception as error:  # noqa: BLE001 - one failed reminder must not cost the report; retried next run
                print(f"reminder for {dispatch} failed: {str(error)[:200]}", file=sys.stderr)
        following[dispatch] = entry
    _save(path, following)
    return following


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
    """end: time.monotonic() by which every read must stop; raises TimeoutError once it has passed."""
    left = end - time.monotonic()
    if left < 1:
        raise TimeoutError("out of time")
    # Without a terminal binding Orca answers for every Run; from an agent's terminal it would scope to that Run.
    env = {k: v for k, v in os.environ.items() if not k.startswith("ORCA_")}
    proc = subprocess.run(["orca", "orchestration", *args, "--json", "--full"],
                          capture_output=True, text=True, timeout=min(60, left), env=env)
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
        problems = queues(now, time.monotonic() + READ_S, save) | windmill_perf(now)
        try:
            problems |= macs.result()
        except Exception as error:  # noqa: BLE001 - the Mac check is extra and must never cost the queue report
            problems["macs:unreadable"] = f"The host check could not sample the Macs: {str(error)[:200] or type(error).__name__}"
    return problems


def queues(now, end: float, save: bool = False) -> dict:
    journals = {}
    for path in sorted(DELIVERIES.glob("*/*.json")):
        if path.stem not in registered(path.parent.name):  # an unpublished page keeps its journal
            continue
        try:
            journals[f"{path.parent.name}/{path.stem}"] = list(json.loads(path.read_text()).get("deliveries", {}).values())
        except (OSError, ValueError, AttributeError):
            continue
    problems = sends(journals, now)

    def sender(by):
        def send(run, subject, body):
            # launchd has no Orca terminal, so the Run mails its own coordinator (Orca accepts --from run:<id>).
            # A Run may not send an escalation (sender_not_assignee); a high-priority status wakes orca-quiet-wait.
            return _orca(by, "send", "--from", f"run:{run}", "--to", f"run:{run}", "--type", "status",
                         "--priority", "high", "--subject", subject, "--body", body)
        return send
    try:
        objectives = {r["id"]: r["objective"].splitlines()[0][:70] for r in _orca(end, "run-list")["runs"]}
        flagged = load_flagged(FLAGGED)
        workers, cursor = [], []
        for _ in range(10):  # Orca pages at 100; follow nextCursor
            page = _orca(end, "worker-list", "--terminal-state", "active", "--limit", "100", *cursor)
            workers += page["workers"]
            problems |= orca_workers(page["workers"], objectives, now, flagged)  # per page: a later timeout keeps it
            following = (page.get("page") or {}).get("nextCursor")
            if not following:
                break
            cursor = ["--cursor", following]
        active = {w["dispatchId"]: w.get("runId") for w in workers}
        mail, reminded = None, load_reminded(REMINDED)
        try:
            # shortcut: the newest 500 messages reach back about 39 h (2026-11-26); mail older than that is not seen.
            read = _orca(end, "inbox", "--limit", "500")["messages"]
            if not isinstance(read, list):
                raise TypeError("inbox is not a list")
            mail = read
        finally:
            if save:  # after every read, so stalled sends cannot cost them; questions get half the time left
                half = time.monotonic() + (end - time.monotonic()) / 2
                if mail is not None:
                    reminded = remind_coordinators(mail, active, now, sender(half), REMINDED)
                # only with the complete worker list, so a worker on an unread page keeps its clock
                flagged = remind_flagged(workers, now, sender(end), FLAGGED, mail)
            problems |= orca_workers(workers, objectives, now, flagged)  # says what this pass's reminders did
        problems |= orca_mail(mail, active, objectives, now, reminded)
    except (OSError, *BAD, subprocess.SubprocessError) as error:  # TimeoutError is OSError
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
