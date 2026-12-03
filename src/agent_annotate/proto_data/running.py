"""Running and Analytics data for the prototype page: live and read only.

Sources, each read at most once a minute (the whole result is cached; a stale copy is served while a fresh one is built):
- workers: this Mac's Orca record (orchestration.db, read only) and `orca orchestration worker-list --environment` for the other Macs;
- scheduled jobs and runs: `wmill schedule list` and `wmill job list` with the stored login (no token is kept or passed here), and
  each job's link to its runs in Windmill, from the address and workspace the wmill CLI is set to (wm_link);
- tasks: this page's own board (project.json's, found as main finds it) through `bd --readonly`; none when it has no board;
- pull requests: `gh search prs` on the repositories its registered workspace lists, read only;
- daily usage: the folder its projects.toml table names (usage_reports), if any; Analytics: the page's own record and the other registered pages' records;
Each worker, past worker and session belongs to the registered page whose workspace holds its folder (project.owner); a scheduled
job to the page whose projects.toml table lists its Windmill folder (project.job_owner).
- machine load: the launchd recorder's file (~/.local/share/machine-load/load.tsv) on this Mac, and on the others through `ssh`, read only.
The Macs are this one and the other Macs' Orca runtimes it has saved (`orca environment list`, macs()); none is named here.
Workers, jobs and machine load are every page's: one read a half minute serves every page server on this Mac (mac_wide, P7).
The only writes are the snapshot file proto-running.json in the page dir and those shared reads in the state dir.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import statistics
import subprocess
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from ..cold import merged
from . import bead_links, project

HOME = Path.home()
ORCA_DB = HOME / "Library/Application Support/Orca/orchestration.db"
LOAD_TSV = HOME / ".local/share/machine-load/load.tsv"
TTL = 60  # seconds a read stays fresh: the page never asks a source more than once a minute
SNAP = "proto-running.json"
SNAPV = 4  # a saved snapshot of an older shape (projects keyed by word tags, not registered pages) is not served

_lock = threading.Lock()
_cold = threading.Lock()
_mem: dict = {}  # page dir -> (built epoch, result)
_busy: set = set()
_macs: list = []  # [when read, [(name, Orca environment)]]


# ---------------------------------------------------------------- helpers

_ORCA_READS = (["orchestration", "worker-list"], ["terminal", "list"], ["environment", "list"])


def spaced(n: str) -> str:
    """A Mac's own name as it is said: "M1Max16" -> "M1 Max 16"."""
    return re.sub(r"(?<=[a-z\d])(?=[A-Z])|(?<=[a-z])(?=\d)", " ", n)


def macs() -> list:
    """[(name, Orca environment)]: this Mac (its local host name, environment None), then each other Mac's Orca runtime this
    Mac has saved (`orca environment list`), read at most once a minute. Their ssh shortcuts are those names in lower case."""
    if not _macs or time.time() - _macs[0] > TTL:
        here = safe(lambda: subprocess.run(["scutil", "--get", "LocalHostName"], capture_output=True, text=True, timeout=5).stdout.strip(), "")
        envs = safe(lambda: run_json(["orca", "environment", "list", "--json"], timeout=25)["result"]["environments"], [])
        _macs[:] = [time.time(), [(spaced(here) or "This Mac", None)] + [(spaced(e["name"]), e["name"]) for e in envs
                                                                         if isinstance(e, dict) and e.get("name")]]
    return _macs[1]


def run_json(argv, timeout=30, shared=True):
    env = None
    if argv[0] == "orca":
        # the prototype server points ORCA_CLI_COMMAND at a refusing stand-in; only these two read-only lists bypass it
        if argv[1:3] not in _ORCA_READS:
            raise PermissionError("the prototype only reads Orca's worker and terminal lists")
        if shared:  # Orca's lists are every page's: one read a half minute per Mac, a failed one too (P7)
            import hashlib

            def once():
                try:
                    return {"ok": run_json(argv, timeout, shared=False)}
                except Exception as exc:
                    return {"error": f"{type(exc).__name__}: {exc}"[:200]}
            got = mac_wide("orca-" + hashlib.blake2b(" ".join(argv).encode(), digest_size=5).hexdigest(), once)
            if "error" in got:
                raise RuntimeError(got["error"])
            return got["ok"]
        env = {k: v for k, v in os.environ.items() if k != "ORCA_CLI_COMMAND"}
    out = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env)
    if out.returncode:
        raise RuntimeError((out.stderr or out.stdout)[:200])
    t = out.stdout.strip()
    i = min([k for k in (t.find("{"), t.find("[")) if k >= 0] or [0])
    return json.loads(t[i:])


def mac_wide(name, fn):
    """fn's answer, read at most once a half minute on this Mac and shared through one file by every page server: 22 servers
    each ran orca, ssh, sysctl and wmill for the same answer every minute (P7). One server reads; the others wait and take it."""
    import fcntl

    from ..paths import STATE_DIR
    d = STATE_DIR / "next-running"
    f = d / f"{name}.json"

    def fresh():
        try:
            if time.time() - f.stat().st_mtime < TTL / 2:
                return json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        return None
    if (got := fresh()) is not None:
        return got
    d.mkdir(parents=True, exist_ok=True)
    with open(d / f"{name}.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if (got := fresh()) is None:
            got = fn()
            tmp = f.with_name(f"{f.name}.{os.getpid()}.tmp")
            tmp.write_text(json.dumps(got, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, f)
    return got


def safe(fn, default):
    try:
        return fn()
    except Exception as exc:  # one source down must not take the tab down
        return {"error": f"{type(exc).__name__}: {str(exc)[:160]}"} if default is None else default


def worktree(wid) -> str | None:
    """The folder of an Orca worktree id ("<repo id>::<path>"), which project.owner maps to its page."""
    return str(wid).split("::", 1)[1] if wid and "::" in str(wid) else None


BD_TRIES = (0, 2, 5)  # seconds before each try of one bd read


def bd_json(argv, timeout=30):
    """One bd read, tried again after a pause: on a loaded Mac one Dolt connection in many times out (mysql "i/o timeout")
    while the next one answers, and one such miss among a board's six reads used to drop the whole board (r13 frame 11)."""
    for i, wait in enumerate(BD_TRIES):
        time.sleep(wait)
        try:
            return run_json(argv, timeout=timeout)
        except Exception:
            if i == len(BD_TRIES) - 1:
                raise


def mins_since(s, now=None):
    if not s:
        return None
    t = datetime.fromisoformat(s.replace("Z", "+00:00").replace(" ", "T"))
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return max(0, round(((now or datetime.now(timezone.utc)) - t).total_seconds() / 60))


def clean(t, n=80):
    t = re.sub(r"^[#\s]*(Task:|Role:)?\s*", "", t or "")
    return re.sub(r"\s+", " ", t)[:n]


_CODE = re.compile(r"^[A-Za-z0-9]+([-_][A-Za-z0-9]+)*$")


def wtitle(dn, tt):
    """A worker in words: its task's first line, unless that is only a code like "BD-B5"; else its display name."""
    first = clean(next((ln for ln in (tt or "").splitlines() if ln.strip()), ""))
    return first if first and not _CODE.match(first) else clean(dn) or first


# ---------------------------------------------------------------- workers

def _orca_db():
    return sqlite3.connect(f"file:{ORCA_DB}?mode=ro", uri=True, timeout=5)


def _record(db, task_id):
    """(run objective, last report) for a task in this Mac's Orca record."""
    r = db.execute("select r.objective from tasks t join runs r on r.id = t.run_id where t.id = ?", (task_id,)).fetchone()
    m = db.execute("select subject from messages where payload like ? and type in ('status', 'worker_done', 'escalation', 'question') "
                   "order by created_at desc limit 1", (f"%{task_id}%",)).fetchone()
    rep = (m[0] if m else "") or ""
    return clean(re.sub(r"\s*\(.*", "", (r[0] if r else "") or ""), 60), ("" if rep in ("Question", "Status") else rep[:140])


def _bead(db, task_id, rx):
    """The first task on this page's board (its id pattern rx) a worker's brief names, or None."""
    r = db.execute("select coalesce(task_title, '') || ' ' || coalesce(spec, '') from tasks where id = ?", (task_id,)).fetchone() if rx else None
    m = rx.search(r[0]) if r else None
    return m.group(0) if m else None


def group_work(out, code, where=None):
    """Workers grouped by the real work: the board epic (else the task) their brief names, read from this page's own board
    (where) for this project's workers only. A project's workers often share one run, so the run's objective said the same thing on every Mac."""
    ws = [w for m in (out.get("workers") or {}).values() if isinstance(m, dict) for w in m.get("workers") or []]
    beads = (out.get("board") or {}).get("beads") or {}
    roots = {w["bead"].split(".")[0] for w in ws if w.get("bead") and w.get("proj") == code}
    titles = {k: beads[k]["t"] for k in roots if k in beads}
    missing = sorted(roots - titles.keys())
    if missing and where:  # closed epics are not on Running's open list
        rows = safe(lambda: bd_json(["bd", "-C", str(where), "--readonly", "show", *missing, "--json"], timeout=60), [])
        titles.update({r["id"]: r.get("title") or "" for r in rows if isinstance(r, dict) and r.get("id")})
    for w in ws:
        b = w.pop("bead", None)
        t = titles.get(b.split(".")[0]) if b else None
        w["work"] = _cut(t, 70) if t else "Other work"
    return out


def workers(rx=None):
    """{machine: {ok, why?, workers: [...]}}. This Mac's record coordinates every Mac's work, so run and report come from it.
    A worker's project is the registered page whose workspace holds its worktree (project.owner)."""
    db = _orca_db()
    res, remote_ids = {}, set()
    for name, env in macs()[1:]:
        try:
            rows = run_json(["orca", "orchestration", "worker-list", "--terminal-state", "active", "--full", "--limit", "100",
                             "--environment", env, "--json"], timeout=25)["result"]["workers"]
        except Exception as exc:
            res[name] = {"ok": False, "why": str(exc)[:120], "workers": []}
            continue
        out = []
        for w in rows:
            p = w.get("projection") or {}
            remote_ids.add(w.get("dispatchId"))
            ws = (p.get("workspace") or {}).get("id") or ""
            live = p.get("liveness") or {}
            obs = live.get("observedAt")
            t = db.execute("select display_name, created_at, task_title from tasks where id = ?", (w.get("taskId"),)).fetchone()
            t = (wtitle(t[0], t[2]), t[1]) if t else None
            work, rep = _record(db, w.get("taskId"))
            prov = p.get("provider") or {}
            heard = round((time.time() * 1000 - obs) / 60000) if isinstance(obs, (int, float)) else mins_since(obs) if obs else None
            state = "working" if live.get("verdict") == "live" or (heard is not None and heard < 30) else "stuck"
            if w.get("workerState") == "starting":
                state = "working"
            out.append({"name": clean(t[0] if t else "") or "a worker", "s": state, "agent": prov.get("id") or "", "model": prov.get("model") or "",
                        "work": work, "proj": project.owner(worktree(ws)), "heard": heard,
                        "mins": mins_since(t[1]) if t else None, "report": rep, "bead": _bead(db, w.get("taskId"), rx)})
        res[name] = {"ok": True, "workers": out}
    # this Mac: dispatched workers whose terminal is still open (Orca's terminal list), plus those that failed in the last two hours;
    # the terminal's last output is the last sign of life
    terms = run_json(["orca", "terminal", "list", "--limit", "500", "--json"], timeout=25)["result"]
    terms = {t.get("handle"): t for t in (terms.get("terminals") if isinstance(terms, dict) else terms) or []}
    m1 = []
    for did, tid, st, hb, at, done, dn, tt, so, th, wt in db.execute(
            """select d.id, d.task_id, d.status, d.last_heartbeat_at, d.dispatched_at, d.completed_at, t.display_name, t.task_title, w.start_options,
                      coalesce(w.agent_terminal_handle, d.assignee_handle), w.worktree_id
               from dispatch_contexts d join tasks t on t.id = d.task_id left join worker_dispatches w on w.dispatch_id = d.id
               where (d.status = 'dispatched' and d.dispatched_at > datetime('now', '-7 day'))
                  or (d.status in ('failed', 'circuit_broken') and d.completed_at > datetime('now', '-2 hours'))"""):
        if did in remote_ids or (st == "dispatched" and th not in terms):
            continue
        so, dn = json.loads(so or "{}"), wtitle(dn, tt)
        la = (so.get("launch") or {}).get("effective") or {}
        out_at = (terms.get(th) or {}).get("lastOutputAt")
        heard = round((time.time() * 1000 - out_at) / 60000) if isinstance(out_at, (int, float)) else mins_since(out_at or hb or at)
        state = "failed" if st != "dispatched" else "working" if heard is not None and heard < 30 else "stuck"
        work, rep = _record(db, tid)
        m1.append({"name": clean(dn), "s": state, "agent": la.get("agent") or so.get("agent") or "", "model": la.get("model") or "",
                   "effort": la.get("effort") or "", "work": work, "proj": project.owner(worktree(wt or so.get("resolvedWorktreeId"))),
                   "heard": heard, "mins": mins_since(at) if st == "dispatched" else (mins_since(at) or 0) - (mins_since(done) or 0),
                   "report": rep, "bead": _bead(db, tid, rx)})
    res[macs()[0][0]] = {"ok": True, "workers": m1}
    db.close()
    return res


_SYSCTL = "sysctl -n vm.loadavg hw.ncpu hw.memsize hw.pagesize"
_TAIL = 1500 * 70  # the last day only: about 1,440 lines of ~60 bytes


def load_entry(sysctl_out: str, tsv: str) -> dict:
    """One Mac's load now and its recorder's last 24 hours, from sysctl's output and the tail of its load.tsv."""
    la = sysctl_out.split()
    cpus, mem, page = int(la[5]), int(la[6]), int(la[7])
    cut, hist = time.time() - 86400, []
    for ln in tsv.splitlines()[1:]:  # the first line may be cut in half by the tail
        c = ln.split("\t")
        if len(c) >= 8 and c[0].isdigit() and int(c[0]) >= cut:
            hist.append([int(c[0]), float(c[1]), round(int(c[4] or 0) * page / mem * 100, 1), int(c[6].rstrip("%") or 0)])
    return {"recorded": bool(hist), "load": [float(x) for x in la[1:4]], "cpus": cpus, "hist": hist, "since": hist[0][0] if hist else None}


def _remote_load(env: str) -> dict:
    # the ssh shortcuts are the Orca environment names in lower case: m5max, m1max16
    out = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", env.lower(),
                          f"{_SYSCTL}; echo ---; tail -c {_TAIL} ~/.local/share/machine-load/load.tsv"],
                         capture_output=True, text=True, timeout=20).stdout
    sc, _, tsv = out.partition("\n---\n")
    return load_entry(sc, tsv)


def machine_load():
    """Per Mac: load now and the recorder's last 24 hours; the other Macs are read over ssh, one call each."""
    tsv = ""
    if LOAD_TSV.exists():
        with LOAD_TSV.open("rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - _TAIL))
            tsv = f.read().decode(errors="ignore")
    here = subprocess.run(_SYSCTL.split(), capture_output=True, text=True, timeout=5).stdout
    out = {macs()[0][0]: load_entry(here, tsv)}
    for name, env in macs()[1:]:
        out[name] = safe(lambda: _remote_load(env), {"recorded": False})
    return out


# ---------------------------------------------------------------- board

_WHY = [(r"aside", "you set it aside; it stops after its current step"), (r"UI freeze", "held while screen changes wait for your review"),
        (r"phone session|CarPlay|passcode|phones? not reachable|iPhone|Pixel", "needs your phone for a short test session"),
        (r"SMS", "needs you ready for one text-message code"), (r"root sitting|password", "needs you at a Mac for one password step"),
        (r"login|sign in", "needs you to sign in once"), (r"picks|choice|decid", "waits for your choice"), (r"in chat", "waits for your answer in chat")]


def waits_on_him(notes, title=""):
    """(why, merge) when the board's own notes say the task is blocked by him, else None."""
    m = re.search(r"BLOCKED BY:?\s*([^|]*)", notes or "")
    if not m or not re.search(r"\bchang\b", m.group(1), re.I):
        return None
    why = next((t for r, t in _WHY if re.search(r, m.group(1), re.I)), None)
    # a merge mark only on a row whose reason is the merge: one waiting on his phone, a sign-in or a choice is not a merge (r13 running 6)
    mg = why is None and bool(re.search(r"merge", (title or "") + m.group(1), re.I))
    return why or ("waits for your yes to merge it" if mg else "waits for your answer on its question"), mg


def _cut(s, n=2500):
    s = re.sub(r"https?://\S+", "a link", s or "").strip()
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0] + " …"


GROUPS = [("ready", "Ready to start"), ("in_progress", "In progress"), ("waiting", "Waiting on another task"), ("blocked", "Blocked"), ("deferred", "Deferred")]


def board(where=None, name="This project", named=False):
    """This project's own board (project.board), read only; when it has none, empty sections and a plain line why.
    Never another project's board. named: its project.json names a board."""
    if where is None and named:
        # a board is named but its folder did not answer (a busy host): an unread board, never zero tasks (audit11 running 2)
        raise RuntimeError("the board's location could not be read")
    if where is None:
        return {"tasks": [], "beads": {}, "waiting": [], "closed": None, "groups": [], "ready": 0,
                "none": f"{name} has no task board this page can read, so no tasks are listed."}
    bd = ["bd", "-C", str(where), "--readonly"]
    rows = bd_json([*bd, "list", "--status", "open,in_progress,blocked,deferred", "--flat", "--limit", "0", "--json"], timeout=60)
    ready = {b["id"] for b in bd_json([*bd, "ready", "--limit", "0", "--json"], timeout=60)}
    closed = safe(lambda: bd_json([*bd, "count", "--status", "closed", "--json"]).get("count"), None)
    full = {}
    ids = [b["id"] for b in rows]
    for i in range(0, len(ids), 60):  # bd show takes many ids at once; 60 a call keeps argv short
        for b in bd_json([*bd, "show", *ids[i:i + 60], "--json"], timeout=90):
            full[b["id"]] = b
    dl = lambda xs: [[x.get("id"), _cut(x.get("title"), 160), (x.get("status") or "").replace("_", " ")] for x in xs or []
                     if isinstance(x, dict) and x.get("dependency_type", "blocks") == "blocks"]
    tasks, beads, waiting = [], {}, []
    for b in rows:
        f = full.get(b["id"], b)
        g = "ready" if b["id"] in ready else "waiting" if b["status"] == "open" else b["status"]
        on = dl(f.get("dependencies"))
        tasks.append({"id": b["id"], "title": _cut(b.get("title"), 200), "st": b["status"].replace("_", " "), "g": g, "pri": b.get("priority"),
                      "type": b.get("issue_type") or "task", "since": (b.get("created_at") or "")[:10],
                      "on": [x for x in on if x[2] != "closed"], "chore": (b.get("title") or "").startswith("Stuck: checkout_unsaved")})
        beads[b["id"]] = {"t": _cut(b.get("title"), 300), "st": b["status"].replace("_", " "), "type": b.get("issue_type") or "task", "pri": b.get("priority"),
                          "desc": _cut(f.get("description")), "design": _cut(f.get("design")), "acc": _cut(f.get("acceptance_criteria")),
                          "notes": _cut(f.get("notes")), "on": on, "by": dl(f.get("dependents")), "own": f.get("assignee") or "",
                          "made": (b.get("created_at") or "")[:10], "upd": (b.get("updated_at") or "")[:10], "labels": f.get("labels") or [],
                          "cm": [[(c.get("created_at") or "")[:10], _cut(c.get("text") or c.get("body"), 800)] for c in f.get("comments") or []],
                          "ncm": b.get("comment_count") or 0}
        w = waits_on_him(b.get("notes"), b.get("title"))
        if w:
            waiting.append([b["id"], *w])
    order = [g for g, _ in GROUPS]
    tasks.sort(key=lambda t: (order.index(t["g"]) if t["g"] in order else 9, t["chore"], t["pri"] if t["pri"] is not None else 9, t["since"]))
    cnt = Counter(t["g"] for t in tasks)
    return {"tasks": tasks, "beads": beads, "waiting": waiting, "closed": closed if isinstance(closed, int) else None,
            "groups": [[g, label, cnt[g]] for g, label in GROUPS if cnt[g]], "ready": cnt["ready"]}


# ---------------------------------------------------------------- jobs and pull requests

def wm_link() -> str:
    """The Windmill the wmill CLI is set to, as the start of a link: "<address>/runs/{}?workspace=<id>"; "" when none is set.
    Read from the CLI's own files (macOS, then Linux); only the address and workspace id are kept, never the token."""
    for d in (HOME / "Library/Preferences/windmill", HOME / ".config/windmill"):
        try:
            name = (d / "activeWorkspace").read_text().strip()
            for line in (d / "remotes.ndjson").read_text().splitlines():
                r = json.loads(line) if line.strip() else {}
                if r.get("name") == name and str(r.get("remote", "")).startswith(("https://", "http://")):
                    return r["remote"].rstrip("/") + "/runs/{}?workspace=" + quote(str(r.get("workspaceId") or name))
        except (OSError, ValueError, AttributeError):
            continue
    return ""


def jobs():
    """Every enabled Windmill schedule with its newest 12 runs, failing ones first, each tagged with its project (proj).
    Home counts every project's jobs from this list, so Running shows only the page's own (running.js filters on proj).
    url: its runs in Windmill, where he runs it again (P6: this page never starts a run)."""
    sch = [s for s in run_json(["wmill", "schedule", "list", "--json"]) if s.get("enabled")]
    wm = wm_link()

    def runs(s):
        js = run_json(["wmill", "job", "list", "--script-path", s["script_path"], "--limit", "12", "--json"])
        return [{"t": j.get("completed_at") or j.get("started_at") or j.get("created_at"), "ok": j.get("success") if j.get("type") == "CompletedJob" else None,
                 "ms": j.get("duration_ms")} for j in js if j.get("type") == "CompletedJob" or j.get("running")]

    with ThreadPoolExecutor(6) as ex:
        rs = list(ex.map(lambda s: safe(lambda: runs(s), []), sch))
    out = []
    for s, r in zip(sch, rs):
        name = s["path"].rsplit("/", 1)[-1].replace("_schedule", "").replace("_", " ")
        done = [x for x in r if x["ok"] is not None]
        out.append({"name": name[:1].upper() + name[1:], "path": s["path"], "proj": project.job_owner(s["path"]), "cron": s.get("schedule"), "tz": s.get("timezone"),
                    "runs": r, "failing": bool(done and done[0]["ok"] is False), "url": wm.format(quote(s["script_path"])) if wm else "",
                    "since": next((x["t"] for x in done if x["ok"] is not False), None) if done and done[0]["ok"] is False else None})
    out.sort(key=lambda j: (not j["failing"], j["name"]))
    return out


def prs(page_dir: Path):
    """This project's own pull requests, read only: its registered workspace's GitHub repositories; none when it lists none."""
    repos = [a for r in project.repos(page_dir) for a in ("--repo", r)]
    if not repos:
        return []
    rows = run_json(["gh", "search", "prs", *repos, "--sort", "updated", "--limit", "15",
                     "--json", "number,title,repository,state,updatedAt,url,isDraft"], timeout=30)
    rows.sort(key=lambda p: (p["state"] != "open", ""))  # open first, then the newest closed and merged
    return [{"id": f"{p['repository']['name']} #{p['number']}", "title": p["title"][:160], "state": p["state"], "upd": p["updatedAt"][:10],
             "url": p["url"], "draft": p.get("isDraft")} for p in rows]


# ---------------------------------------------------------------- analytics

def _ok(line):
    try:
        return json.loads(line)
    except ValueError:  # a live file may be mid-write on its last line
        return None


def page_record(d: Path):
    """One review page's Send record: picks, recommended picks, minutes to answer, sends, word answers, per-week picks, comebacks."""
    rec, asked = {}, {}
    try:
        store = merged(d, json.loads((d / "comments.json").read_text()))  # the cold generations too: a split page's settled cards count
    except (OSError, ValueError):
        store = {}
    per_version = Counter()
    for items in (store.get("anchors") or {}).values():
        for c in items:
            dr = c.get("decision_request") or {}
            if not dr:
                continue
            if not c.get("parent_id"):
                per_version[c.get("origin_version") or c.get("version")] += 1
            o = next((o for o in dr.get("options") or [] if isinstance(o, dict) and o.get("id") == dr.get("recommendation")), None)
            if o:
                rec[c["id"]] = (o.get("label") or "").strip().lower()
            asked[c["id"]] = dr.get("requested_at") or c.get("created_at")
    q = {"sel": 0, "rec": 0, "sends": 0, "words": 0, "ttv": []}
    weeks = defaultdict(lambda: [0, 0])
    per, prompt_nums = defaultdict(set), defaultdict(set)
    try:
        lines = (d / "rounds.ndjson").read_text(errors="ignore").splitlines()
    except OSError:
        lines = []
    for ri, r in enumerate(filter(None, map(_ok, lines))):
        q["sends"] += 1
        for a in r.get("answers") or []:
            cid, ts = a.get("comment_id"), a.get("ts") or r.get("ts")
            n = str(a.get("number") or "")
            if n:
                per[n].add(ri)
                pr = re.sub(r"\s+", " ", (a.get("prompt") or "").strip().lower())
                if pr:
                    prompt_nums[pr].add(n)
            if cid in asked and ts and asked[cid]:
                m = (datetime.fromisoformat(ts.replace("Z", "+00:00")) - datetime.fromisoformat(asked[cid].replace("Z", "+00:00"))).total_seconds() / 60
                if 0 <= m < 60 * 24 * 30:
                    q["ttv"].append(m)
            if a.get("verdict") == "select" and cid in rec:
                hit = (a.get("text") or "").split("\n")[0].strip().lower() == rec[cid]
                q["sel"] += 1
                q["rec"] += hit
                if ts:
                    wk = datetime.fromisoformat(ts.replace("Z", "+00:00")).strftime("%G-W%V")
                    weeks[wk][0] += 1
                    weeks[wk][1] += hit
            elif a.get("verdict") == "comment":
                q["words"] += 1
    t = sorted(q.pop("ttv"))
    q["ttvMed"] = round(statistics.median(t)) if t else None
    q["ttvP90"] = round(t[int(len(t) * 0.9)]) if t else None
    q["ttvN"] = len(t)
    again = sorted(((len(ns), pr) for pr, ns in prompt_nums.items() if len(ns) > 1), reverse=True)
    hist = Counter(min(len(v), 5) for v in per.values())
    comeback = {"questions": len(per), "oneSend": hist[1], "sendsHist": [[k, hist[k]] for k in sorted(hist)], "reasked": len(again),
                "top": [[n, pr[:120]] for n, pr in again[:6]]}
    qpv = sorted(([int(v[1:]), n] for v, n in per_version.items() if re.fullmatch(r"v\d+", v or "")))[-40:]
    return q, sorted([w, *v] for w, v in weeks.items())[-12:], comeback, qpv


def usage(page_dir: Path):
    """This project's own daily usage reports (the folder its projects.toml table names as usage_reports), newest 30;
    none when it names none."""
    use, folder = [], project.config(page_dir).get("usage_reports")
    for f in sorted(Path(folder).expanduser().glob("2026-*.md")) if isinstance(folder, str) else []:
        t = f.read_text(errors="ignore")
        g = lambda r, d=None: (lambda m: m.groups() if m else d)(re.search(r, t))
        tot = g(r"Total \$([\d,.]+) across ([\d,]+) requests")
        if not tot:
            continue
        cw = g(r"Cache writes:.*?\(([\d.]+)M / ([\d.]+)M tokens\)", (0, 0))
        use.append({"d": f.stem, "usd": float(tot[0].replace(",", "")), "req": int(tot[1].replace(",", "")),
                    "peak": int((g(r"Peak concurrent workers[^:]*: (\d+)") or [0])[0]), "commits": int((g(r"Merged app commits: (\d+)") or [0])[0]),
                    "cacheM": round(float(cw[0]) + float(cw[1]), 1),
                    "roles": [[a, int(b)] for a, b in re.findall(r"([\w-]+) \$(\d+)", (g(r"By role: (.*)") or [""])[0])]})
    return use[-30:]


def orca_history():
    """Each project's workers to date, by the page whose workspace held each worker's worktree."""
    db = _orca_db()
    orc = defaultdict(lambda: {"workers": 0, "ok": 0, "failed": 0, "stopped": 0, "codex": 0, "claude": 0, "weeks": Counter()})
    for wt, st, at, wst, so in db.execute("select w.worktree_id, d.status, d.dispatched_at, w.state, w.start_options from dispatch_contexts d "
                                         "left join worker_dispatches w on w.dispatch_id = d.id"):
        o = orc[project.owner(worktree(wt))]
        o["workers"] += 1
        o["ok"] += st == "completed"
        o["failed"] += st in ("failed", "circuit_broken")
        o["stopped"] += wst == "stopped"
        ag = json.loads(so or "{}").get("agent") or ""
        if ag in ("codex", "claude"):
            o[ag] += 1
        if at:
            o["weeks"][datetime.fromisoformat(at).strftime("%G-W%V")] += 1
    since = (db.execute("select min(created_at) from dispatch_contexts").fetchone()[0] or "")[:10]
    db.close()
    return {p: {**o, "weeks": sorted(o["weeks"].items())[-10:]} for p, o in orc.items()}, since


def hours(code, now=None):
    """This project's workers at once, hour by hour over the last 24 hours, oldest first, from the same Orca record."""
    db = _orca_db()
    rows = [(w, a, c) for w, a, c in db.execute("select w.worktree_id, d.dispatched_at, d.completed_at from dispatch_contexts d "
                                                "left join worker_dispatches w on w.dispatch_id = d.id "
                                                "where d.dispatched_at > datetime('now', '-7 day')") if project.owner(worktree(w)) == code]
    db.close()
    end = int((now or time.time()) // 3600 + 1) * 3600
    ts = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00")).replace(tzinfo=timezone.utc).timestamp() if s else None
    spans = [(ts(a), ts(c)) for _, a, c in rows]
    return [sum(1 for a, c in spans if a and a < end - (23 - h) * 3600 and (c is None or c >= end - (24 - h) * 3600)) for h in range(24)]


def _cwd(f: Path) -> str | None:
    """The folder a Claude session ran in, from the first lines of its transcript that name it."""
    with f.open(errors="ignore") as fh:
        for line in fh.readlines(64 << 10):
            if '"cwd"' in line and isinstance(c := (_ok(line) or {}).get("cwd"), str):
                return c
    return None


def sessions():
    """Claude sessions per project: each transcript folder counts for the page whose workspace holds its sessions' folder."""
    ses = Counter()
    for d in (HOME / ".claude/projects").glob("*"):
        fs = sorted(d.glob("*.jsonl"))
        ses[project.owner(_cwd(fs[-1])) if fs else "other"] += len(fs)
    return dict(ses)


def analytics(page_dir: Path, code: str):
    """This page's answer record, and each other registered page's beside it."""
    qa = {}
    own, weeks, comeback, qpv = page_record(page_dir)
    qa[code] = own
    for p in project.pages():
        if p["key"] != code:
            q = page_record(p["dir"])[0]
            qa[p["key"]] = {k: q[k] for k in ("sel", "rec", "sends", "words", "ttvMed")}
    orca, since = safe(orca_history, ({}, ""))
    return {"names": {p["key"]: project.name(p["dir"], p["slug"]) for p in project.pages()}, "qa": qa, "qaWeeks": weeks,
            "comeback": comeback, "qpv": qpv, "usage": safe(lambda: usage(page_dir), []),
            "orca": orca, "orcaSince": since, "sessions": safe(sessions, {})}


# ---------------------------------------------------------------- build, cached

def _compute(page_dir: Path) -> dict:
    code, where, name = project.code(page_dir), project.board(page_dir), project.name(page_dir)
    bd = bead_links.board(page_dir)
    rx = bead_links.pattern(bd["prefix"]) if bd else None
    with ThreadPoolExecutor(6) as ex:
        f = {k: ex.submit(safe, fn, None) for k, fn in
             (("workers", lambda: workers(rx)), ("board", lambda: board(where, name, bool(bd))),
              ("jobs", lambda: mac_wide("jobs", lambda: safe(jobs, None))), ("prs", lambda: prs(page_dir)),
              ("load", lambda: mac_wide("load", lambda: safe(machine_load, None))), ("hours", lambda: hours(code)),
              ("an", lambda: analytics(page_dir, code)))}
        out = {k: v.result() for k, v in f.items()}
    safe(lambda: group_work(out, code, where), {})
    out.update(v=SNAPV, proj=code, pname=name, macs=[m for m, _ in safe(macs, [])], built=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    return out


def _refresh(page_dir: Path):
    key = str(page_dir)
    try:
        res = _compute(page_dir)
        with _lock:
            b, old = res.get("board") or {}, (_mem.get(key) or (0, {}))[1]
            ob = old.get("board") or {}
            if "error" not in b:
                b["read"] = res["built"]
            elif ob and "error" not in ob:
                # a failed read keeps the last board read, marked stale: Waiting and its count stay until a read answers (r13 frame 11)
                res["board"] = {**ob, "stale": b["error"], "read": ob.get("read") or old.get("built")}
            _mem[key] = (time.time(), res)
        tmp = page_dir / (SNAP + ".tmp")
        tmp.write_text(json.dumps(res, ensure_ascii=False))
        tmp.replace(page_dir / SNAP)
    finally:
        with _lock:
            _busy.discard(key)


def build(page_dir: Path) -> dict:
    """The newest result; when it is over a minute old, a fresh one is built in the background and served on the next read."""
    page_dir = Path(page_dir)
    key = str(page_dir)
    with _lock:
        got = _mem.get(key)
    if got is None and (page_dir / SNAP).exists():
        try:
            got = ((page_dir / SNAP).stat().st_mtime, json.loads((page_dir / SNAP).read_text()))
            if got[1].get("proj") != project.code(page_dir) or got[1].get("v") != SNAPV:
                raise ValueError("a snapshot from before jobs and pull requests were per project, or of another project")
            with _lock:
                _mem[key] = got
        except (OSError, ValueError):
            got = None
    if got is None:
        with _cold:  # cold start: one request builds, overlapping ones wait for it
            got = _mem.get(key)
            if got is None:
                with _lock:
                    _busy.add(key)
                _refresh(page_dir)
                got = _mem[key]
        return {**got[1], "age": round(time.time() - got[0])}
    _behind(page_dir, got)
    return {**got[1], "age": round(time.time() - got[0])}


def prime(page_dir: Path) -> None:
    """At the server's start: a page with no result kept (a new copy) is built behind it, so its first open joins that build."""
    if not (Path(page_dir) / SNAP).exists():
        threading.Thread(target=build, args=(Path(page_dir),), daemon=True).start()


def _behind(page_dir: Path, got) -> None:
    # an unread or stale board is read again at once, so it recovers by itself and Try again gets a fresh answer (audit11 running 2)
    b = got[1].get("board") or {}
    if time.time() - got[0] > TTL or "error" in b or "stale" in b:
        with _lock:
            start = str(page_dir) not in _busy
            _busy.add(str(page_dir))
        if start:
            threading.Thread(target=_refresh, args=(page_dir,), daemon=True).start()


def stamp(page_dir: Path):
    """When the result in memory was built: the same one is sent as the same bytes, not dumped and checked again (1 MB on
    the biggest page; r12 fix12 perf). Its "age" then stays as first sent; the page reads "built". None: build() reads it first."""
    page_dir = Path(page_dir)
    with _lock:
        got = _mem.get(str(page_dir))
    if got is None:
        return None
    _behind(page_dir, got)
    return got[0]
