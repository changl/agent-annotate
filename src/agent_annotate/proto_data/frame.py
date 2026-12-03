"""The prototype frame's data: this page's waiting count and every project's read-only home counts.

Projects are the registered pages in use (project.pages: main's page registry), read only, named from their own records.
Prototype pages beside this one (read-only copies of other projects' pages made by copy_other.py as reviews/proto-<project>)
stand in for the page they were copied from, and serve_other() serves them.
"""
from __future__ import annotations

import calendar
import hashlib
import json
import os
import re
import threading
import time
import urllib.parse
from datetime import datetime
from pathlib import Path

from . import project
from .questions import waiting as waiting_count  # one count everywhere: the Questions tab's waiting

DAYS = 14
TTL = 60  # seconds; Home reads ~40 pages, so one read a minute at most
ALL = "registry"  # the cache key of every registered page's row
_cache: dict = {}


def _urls() -> dict[str, str]:
    """Each registered page's address by its folder; never a key (fragment and query cut)."""
    return {str(p["dir"]): p["url"] for p in project.pages() if p["url"].startswith("https://")}


_metas: dict = {}  # meta file -> (its stamp, the fields read here): the biggest page's meta is 3.5 MB, read on every frame read
KEEP = ("ui", "proto_copy_of", "proto_source", "name", "current", "owner")


def _meta(d: Path) -> dict:
    """The page meta's fields this module reads, and its history's times; parsed again only when the file changes. Read only."""
    f = d / "current.meta.json"
    try:
        st = f.stat()
        hit = _metas.get(str(f))
        if hit and hit[0] == (st.st_mtime_ns, st.st_size):
            return hit[1]
        m = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(m, dict):
        return {}
    slim = {k: m[k] for k in KEEP if k in m}
    slim["history"] = [{"ts": h.get("ts")} for h in m.get("history") or [] if isinstance(h, dict)]
    _metas[str(f)] = ((st.st_mtime_ns, st.st_size), slim)
    return slim


def _copies(page_dir: Path) -> list[dict]:
    """The prototype pages beside this one: a writable copy (href "") and read-only copies (proto/p/<key>/)."""
    out = []
    for d in sorted(page_dir.parent.iterdir()):
        m = _meta(d)
        if m.get("ui") != "proto":
            continue
        of = m.get("proto_copy_of")
        if of and d.name != f"proto-{of}":
            continue  # serve_other finds a copy by this name only
        out.append({"dir": d, "of": of, "name": project.name(d), "this": d.resolve() == page_dir.resolve(), "src": m.get("proto_source"),
                    "code": project.code(d), "href": f"proto/p/{of}/" if of else ""})
    return out


def _day(ts: float, now: float) -> int | None:
    age = int((now - ts) // 86400)
    return DAYS - 1 - age if 0 <= age < DAYS else None


def _ts(s) -> float | None:
    try:
        s = str(s)[:19]
        if len(s) != 19 or s[10] != "T":
            raise ValueError(s)
        return calendar.timegm(datetime.fromisoformat(s).timetuple())  # strptime took 0.45 s over 2,000 stamps
    except ValueError:
        return None


_rows: dict = {}  # page dir -> (its files' stamps, its facts): the frame read waits on this at every reload (r12 fix10 slowread)


def _stamps(d: Path) -> tuple:
    out = []
    for n in ("current.meta.json", "rounds.ndjson", "comments.json"):
        try:
            st = (d / n).stat()
            out.append((st.st_mtime_ns, st.st_size))
        except OSError:
            out.append(None)
    return tuple(out)


def _page(d: Path, now: float) -> dict:
    """A page's Home row. Its files are read again only once its meta, Sends or notes change; the day columns move with the
    clock, so they are counted from the kept times on every read (r12 fix12 perf)."""
    stamps, hit = _stamps(d), _rows.get(str(d))
    if not hit or hit[0] != stamps:
        hit = _rows[str(d)] = (stamps, _page_read(d))
    vts, ats, waiting = hit[1]
    vday, aday = [0] * DAYS, [0] * DAYS
    for ts, days in ((vts, vday), (ats, aday)):
        for t in ts:
            if (i := _day(t, now)) is not None:
                days[i] += 1
    return {"waiting": waiting, "vday": vday, "aday": aday, "last": max(vts, default=0.0), "owner": _owner(d)}


def _page_read(d: Path) -> tuple:
    """(when each version was published, when each Send went, questions waiting)."""
    # the meta's history, since a copied page's files all carry the copy's time
    vts = [t for h in _meta(d).get("history") or [] if isinstance(h, dict) and (t := _ts(h.get("ts")))]
    vts = vts or [v.stat().st_mtime for v in (d / "versions").glob("*.html")]
    ats = _rounds(d)[0]
    try:
        waiting = waiting_count(d)
    except Exception:  # a page another agent is mid-write on must not break Home
        waiting = 0
    return vts, ats, waiting


def _alive(pid) -> bool | None:
    # shortcut: a live pid only; a reused pid reads as alive. Compare process_start if that ever misleads.
    if not isinstance(pid, int) or pid <= 0:
        return None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True  # exists, owned by someone else
    return True


def _owner(d: Path) -> dict | None:
    """The agent session that owns the page: what it is, when it claimed the page, and whether it runs now."""
    o = _meta(d).get("owner")
    if not isinstance(o, dict) or not (o.get("owner_agent") or o.get("owner_session")):
        return None
    t = o.get("target") if isinstance(o.get("target"), dict) else {}
    return {"agent": o.get("owner_agent") or t.get("agent") or "", "at": o.get("claimed_at") or "", "alive": _alive(t.get("pid"))}


def _projects(now: float) -> list[dict]:
    """One row per registered page in use (F3: every registered project page, with its waiting count)."""
    return [{**_page(p["dir"], now), "key": p["key"], "code": p["key"], "name": project.name(p["dir"], p["slug"]), "pages": 1,
             "url": p["url"] if p["url"].startswith("https://") else None}
            for p in project.pages() if (p["dir"] / "current.meta.json").is_file()]


_busy: set = set()
_busy_lock = threading.Lock()
_keep: dict = {}  # projects root -> the file its last read is kept in (prime)


def _scan(root: str) -> tuple:
    now = time.time()
    hit = _cache[root] = (now, _projects(now))
    if f := _keep.get(root):
        try:  # as the frame read sends it (P2: unmasked; its addresses carry no key, _urls cuts them; a copy's reply is masked in _respond)
            f.parent.mkdir(parents=True, exist_ok=True)
            f.with_suffix(".tmp").write_text(json.dumps(hit, ensure_ascii=False), encoding="utf-8")
            f.with_suffix(".tmp").replace(f)
        except OSError:
            pass
    return hit


def prime(page_dir: Path) -> None:
    """At the server's start: the last read of every project's pages, kept on disk, answers the first frame read at once, and a
    new read starts behind it. The scan of ~40 live pages took 12 s on a loaded host, and every tab's first open waited on it (r13 speed)."""
    from .published import guard
    root = ALL
    try:
        f = _keep[root] = guard(Path(page_dir).parent.parent / "built" / f"frame-{hashlib.blake2b(root.encode(), digest_size=5).hexdigest()}.json")
    except PermissionError:
        return
    try:
        at, rows = json.loads(f.read_text(encoding="utf-8"))
        if isinstance(rows, list):
            _cache.setdefault(root, (float(at), rows))
    except (OSError, ValueError, TypeError):
        pass
    _behind(root)


def _behind(root: str) -> None:
    """One background read of every project's pages at a time; the next frame read shows it."""
    with _busy_lock:
        if root in _busy:
            return
        _busy.add(root)

    def run():
        try:
            _scan(root)
        finally:
            with _busy_lock:
                _busy.discard(root)
    threading.Thread(target=run, daemon=True).start()


def _ago(last: float, now: float) -> float | None:
    return round((now - last) / 3600, 1) if last else None


def build(page_dir: Path) -> dict:
    now = time.time()
    page_dir = Path(page_dir)
    meta = _meta(page_dir)
    this = _page(page_dir, now)
    # code: the registered page's key Running's workers carry (project.owner), so Home and the top bar can match them
    this.update(key="this", name=project.name(page_dir), pages=1, this=True, code=project.code(page_dir), href="",
                src=meta.get("proto_source"))
    hit = _cache.get(ALL)
    if not hit:
        hit = _scan(ALL)
    elif now - hit[0] > TTL:  # the ~40 other pages are read again behind this answer: it took seconds on a busy host (r12 fix12 perf)
        _behind(ALL)
    real = [dict(p) for p in hit[1]]
    # one row a page: a prototype copy stands in for the page it was copied from (#2, #11)
    rows = [this]
    for c in _copies(page_dir):
        if c["this"]:
            continue
        row = _page(c["dir"], now)
        row.update(key=c["of"] or c["dir"].name, name=c["name"], pages=1, code=c["code"], href=c["href"], src=c["src"])
        rows.append(row)
    urls = _urls()
    for row in rows:
        mine = next((p for p in real if p["code"] == row["code"]), None)
        if mine:
            row["owner"] = row["owner"] or mine["owner"]  # a copy has no owner of its own: the project's session stands in
        row["url"] = urls.get(row.pop("src", None) or "") or (mine or {}).get("url")
    took = {r["code"] for r in rows}
    projects = rows + [p for p in real if p["code"] == "other" or p["code"] not in took]
    for p in projects:
        p["lastAgoH"] = _ago(p.pop("last"), now)
    return {"days": DAYS, "asOf": time.strftime("%-d %b %H:%M", time.localtime(hit[0])), "copyOf": meta.get("proto_copy_of"),
            "waiting": this["waiting"], "projects": projects, "lastSend": _last_send(page_dir),
            "answers": _rounds(page_dir)[2]}  # History's chip, without its whole read on every reload (P7b: 985 KB on the biggest page)


_OTHER = re.compile(r"/proto/p/([a-z0-9][a-z0-9-]{0,40})(/.*)?")
_bound: dict = {}
_bound_lock = threading.Lock()


def serve_other(handler, route_path: str):
    """GET /proto/p/<key>/... : the read-only copy reviews/proto-<key> beside this page, on this server.
    Only GETs reach here; every write route matches /api/... at the root, so writes to a copy 404."""
    m = _OTHER.fullmatch(route_path)
    copy = Path(handler.artifact_dir).parent / f"proto-{m[1]}" if m else None
    meta = _meta(copy) if copy else {}
    if not m or meta.get("ui") != "proto" or meta.get("proto_copy_of") != m[1]:
        return handler._respond(404, b"Not found")
    if not m[2]:
        q = urllib.parse.urlparse(handler.path).query
        return handler._respond(308, b"", extra_headers={"Location": urllib.parse.urlparse(handler.path).path + "/" + (f"?{q}" if q else "")})
    base = type(handler)
    with _bound_lock:
        cls = _bound.get((base, m[1]))
        if cls is None:
            # its own folder, bus name and caches: nothing of this page (its store, last Send) shows on the copy
            cls = _bound[(base, m[1])] = type(f"Copy_{m[1]}", (base,), {
                "_published_proxy_origins": lambda self: self._page_origins,
                "artifact_dir": copy.resolve(), "slug": copy.name, "_store_responses": {}, "_store_snapshot": None,
                "_meta_snapshot": None, "_meta_responses": {}, "_meta_response_lock": threading.Lock(),
                "_history_responses": {}, "_history_response_lock": threading.Lock(), "_history_bus_cache": {}})
    path = handler.path
    # the copy has no publish record of its own: it is trusted on this page's published origins
    handler._page_origins = handler._published_proxy_origins()
    handler.__class__, handler.path = cls, path.replace(f"/proto/p/{m[1]}", "", 1)
    try:
        return handler.do_GET()
    finally:
        handler.__class__, handler.path = base, path


_sends: dict = {}  # rounds.ndjson -> (its stamp, (each Send's time, the newest Send, answers sent)): 3 MB on the biggest page, read once per Send (P7b)


def _rounds(d: Path) -> tuple:
    f = d / "rounds.ndjson"
    try:
        st = f.stat()
        key = (st.st_mtime_ns, st.st_size)
        if (hit := _sends.get(str(f))) and hit[0] == key:
            return hit[1]
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return [], None, 0
    ats, last, n = [], None, 0
    for line in lines:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if not isinstance(r, dict):
            continue
        n += sum(isinstance(a, dict) for a in r.get("answers") or [])  # History's count: every answer every Send took
        if r.get("ts"):
            if ts := _ts(r["ts"]):
                ats.append(ts)
            last = {"ts": r["ts"], "delivery": r.get("delivery") or "", "n": len(r.get("answers") or [])}
    _sends[str(f)] = (key, (ats, last, n))
    return ats, last, n


def _last_send(d: Path) -> dict | None:
    """The newest Send on this page, for the header: when, and how far it got."""
    return _rounds(d)[1]
