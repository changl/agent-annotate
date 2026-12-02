"""Keeping an eye on (r16, his 2026-12-01c): a few things followed through to done, at the top of Running (r18; above
the questions in Needs you in r16). A row's bead ids (a beads: line, or ids in its words) come back as "beads", with "board".

The agent adds and updates a row with one ```watch fence in the page source (source/<current>.md); only this reader reads
it, the main package renders it as a plain code block. GUIDE is the whole agent-facing syntax. His own marks (⋯ › Keep an
eye on this), what he has opened, Stop and the Done rows already shown live in proto-watch.json; marks and stops reach
the agent in the round's words (watch.js queues them with Send).

    GET  /proto/data/watch.json   {"rows", "history", "over", "queue", "max"}
    POST /proto/watch             {"ops": [{"op": mark|unmark|stop|unstop|seen|shown|sent, "key", ...}]}
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import bead_links

GUIDE = ("Keep an eye on: one ```watch fence per thing he follows: title first; status: Waiting on you, "
         "Blocked, No one on it, On track or Done; dated updates, newest first (Dec 1: …); next:; done when:; card: #N "
         "if he marked one; beads: ids if any. Update only on real news; Done's newest update is its proof. At most five.")
MAX = 5
FILE = "proto-watch.json"
STATUS = {"waiting on you": "you", "blocked": "blocked", "no one on it": "none", "on track": "moving", "done": "done"}
LABEL = {"you": "Waiting on you", "blocked": "Blocked", "none": "No one on it", "moving": "On track", "done": "Done"}
_MON = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_DATED = re.compile(r"(?:(\d{4})-(\d{2})-(\d{2})|([A-Za-z]{3})[a-z]*\.? (\d{1,2})(?:, (\d{4}))?):\s+(.+)")
_KEYED = re.compile(r"(status|next|done when|card|beads):\s*(.*)", re.I)
_FENCE = re.compile(r"^```watch[ \t]*\n(.*?)\n```[ \t]*$", re.M | re.S)
_lock = threading.Lock()


def _day(m: re.Match, today: date) -> date | None:
    try:
        if m[1]:
            return date(int(m[1]), int(m[2]), int(m[3]))
        mon = _MON.index(m[4].lower()) + 1
        d = date(int(m[6]) if m[6] else today.year, mon, int(m[5]))
        return d.replace(year=d.year - 1) if not m[6] and d > today + timedelta(days=2) else d  # "Dec 30" read on Jan 2
    except ValueError:
        return None


def _label(d: date) -> str:
    return f"{d:%b} {d.day}"


def parse(raw: str, today: date) -> dict | None:
    """One fence: the first line is the title; status/next/done when/card lines; dated lines are updates, newest first."""
    row: dict = {"title": "", "tone": "none", "updates": [], "next": "", "done_when": "", "n": None, "beads_line": ""}
    for line in (x.strip() for x in raw.splitlines()):
        if not line:
            continue
        k, d = _KEYED.fullmatch(line), _DATED.fullmatch(line)
        if not row["title"]:
            row["title"] = line
        elif k:
            key, val = k[1].lower(), k[2].strip()
            if key == "status":
                row["tone"] = STATUS.get(val.lower().rstrip("."), row["tone"])
            elif key == "card":
                row["n"] = int(val.lstrip("#Q ").strip()) if val.lstrip("#Q ").strip().isdigit() else None
            elif key == "beads":
                row["beads_line"] = val
            else:
                row["done_when" if key == "done when" else "next"] = val
        elif d and _day(d, today):
            day = _day(d, today)
            row["updates"].append({"d": _label(day), "iso": day.isoformat(), "t": d[7].strip()})
        elif row["updates"]:  # a wrapped update line
            row["updates"][-1]["t"] += " " + line
    if not row["title"]:
        return None
    row["key"] = f"n:{row['n']}" if row["n"] else "t:" + re.sub(r"[^a-z0-9]+", "-", row["title"].lower()).strip("-")[:60]
    return row


def fences(page_dir: Path, today: date) -> list[dict]:
    try:
        cur = json.loads((page_dir / "current.meta.json").read_text(encoding="utf-8")).get("current")
        src = (page_dir / "source" / f"{cur}.md").read_text(encoding="utf-8") if re.fullmatch(r"v\d+", str(cur)) else ""
    except (OSError, ValueError):
        return []
    rows = [r for r in (parse(m[1], today) for m in _FENCE.finditer(src)) if r]
    seen: set = set()
    return [r for r in rows if not (r["key"] in seen or seen.add(r["key"]))]  # one row a key: the first fence wins


def _read(page_dir: Path) -> dict:
    try:
        got = json.loads((Path(page_dir) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        got = {}
    got = got if isinstance(got, dict) else {}
    return {k: got.get(k) if isinstance(got.get(k), dict) else {} for k in ("marks", "seen", "shown")}


def _sig(u: dict | None) -> str:
    return hashlib.sha256(json.dumps(u or {}, sort_keys=True).encode()).hexdigest()[:12]


def build(page_dir: Path, now: datetime | None = None, st: dict | None = None) -> dict:
    """st: a state not yet written (save checks the cap on it, so a refused op changes nothing)."""
    now = now or datetime.now(timezone.utc)
    today, page_dir = now.date(), Path(page_dir)
    st, rows = st or _read(page_dir), fences(page_dir, today)
    keys = {r["key"] for r in rows}
    for key, m in st["marks"].items():  # his marks the agent has not posted a fence for yet
        if key not in keys and not m.get("stop"):
            at = datetime.fromisoformat(m["at"]).date()
            rows.append({"key": key, "title": m.get("title") or "", "tone": "none", "n": m.get("n"), "mine": True, "done_when": "",
                         "updates": [{"d": _label(at), "iso": at.isoformat(), "t": "You marked it."}],
                         "next": "the agent's first update" if m.get("sent") else "it goes to the agent with your next Send"})
    bd = bead_links.board(page_dir)
    rx = bead_links.pattern(bd["prefix"]) if bd else None
    out, history = [], []
    for r in rows:
        if (st["marks"].get(r["key"]) or {}).get("stop"):
            continue
        # r18 bead pills: the fence's beads: line first, then ids in the row's own words
        r["beads"] = bead_links.linked(rx, r.get("beads_line", ""), r["title"], *(u["t"] for u in r["updates"]), r["next"], r["done_when"])
        latest = r["updates"][0] if r["updates"] else None
        r.update(status=LABEL[r["tone"]], latest=latest, older=r["updates"][1:], sig=_sig(latest), done=r["tone"] == "done")
        r["new"] = not r.get("mine") and st["seen"].get(r["key"]) != r["sig"]
        days = (today - date.fromisoformat(latest["iso"])).days if latest else 0
        r["stale"] = days // 7 if days >= 14 and not r["done"] else 0
        (history if r["done"] and st["shown"].get(r["key"]) == r["sig"] else out).append(r)  # Done shows once, then History
    queue = [{"key": k, "kind": "stop" if m.get("stop") else "mark", "title": m.get("title") or "", "n": m.get("n")}
             for k, m in st["marks"].items() if (m.get("stop") and not m.get("stopSent")) or (not m.get("stop") and not m.get("sent"))]
    return {"rows": out[:MAX], "over": max(0, len(out) - MAX), "history": history, "queue": queue, "max": MAX, "board": bd.get("url", ""),
            "active": sum(not r["done"] for r in out)}


def save(page_dir: Path, ops: list, now: datetime | None = None) -> dict:
    """Apply his ops in order, all or none. A mark past five is refused unless a stop in the same request makes room."""
    if not isinstance(ops, list) or not ops:
        raise ValueError("expected ops")
    now = now or datetime.now(timezone.utc)
    at = now.isoformat(timespec="seconds")
    page_dir = Path(page_dir)
    with _lock:
        st = _read(page_dir)
        marks = st["marks"]
        for op in ops:
            if not isinstance(op, dict) or not isinstance(op.get("key"), (str, list)):
                raise ValueError("an op is an object with a key")
            kind, key = op.get("op"), op["key"]
            m = marks.get(key) if isinstance(key, str) else None
            if kind == "mark":
                n = op.get("n")
                marks[key] = {"title": str(op.get("title") or "")[:300], "n": n if isinstance(n, int) else None, "at": at, "sent": None, "stop": None}
            elif kind == "unmark":
                if m and not m.get("sent"):
                    del marks[key]
            elif kind == "stop":
                if m and not m.get("sent") and not m.get("stop"):
                    del marks[key]  # never told the agent: nothing to take back
                else:
                    marks[key] = {**(m or {"at": at, "sent": at}), "title": str(op.get("title") or (m or {}).get("title") or "")[:300],
                                  "stop": at, "stopSent": None}
            elif kind == "unstop":
                if m:
                    m["stop"] = None
            elif kind in ("seen", "shown"):
                st[kind][key] = str(op.get("sig") or "")
            elif kind == "sent":
                for k in key if isinstance(key, list) else [key]:
                    if k in marks:
                        marks[k]["stopSent" if marks[k].get("stop") else "sent"] = at
            else:
                raise ValueError(f"unknown op {kind!r}")
        live = build(page_dir, now, st)
        if any(o.get("op") == "mark" for o in ops) and live["active"] > MAX:
            raise OverflowError(f"at most {MAX}: stop one first")
        f = page_dir / FILE
        tmp = f.with_name(f.name + ".tmp")
        tmp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, f)  # whole or not at all
    return {"ok": True}


def post(handler) -> None:
    payload = handler._bounded_json_body()
    if payload is None:
        return
    if str(handler._identity().get("email") or "").startswith("agent:"):
        return handler._respond(403, b'{"error":"his marks only"}')
    try:
        out = save(handler.artifact_dir, payload.get("ops"))
    except OverflowError as exc:
        return handler._respond(409, json.dumps({"error": str(exc)}).encode())
    except ValueError as exc:
        return handler._respond(400, json.dumps({"error": str(exc)}).encode())
    except OSError:
        return handler._respond(500, b'{"error":"not saved"}')
    handler._respond(200, json.dumps(out).encode(), "application/json", cache_control="no-store")
