"""Milestones (r20, Chang's #184): at most five tracked beads at the top of Review, each with
its progress counted from the bead's children on the board, never typed.

The agent adds or updates one with `annotate milestone SLUG ID --status … --update … --next …`
(cli.py): a CLI command, not a page fence, because an update is a status change, not a new
page version. The reviewer marks a card (⋯ › Track as a milestone), opens a row (New until
opened) and stops one through POST /api/milestones; his marks and stops go to the agent in
the round's General feedback (shell.js). Kept in milestones.json beside the page; the server
adds each bead's progress from board.bead_progress (cached, read in the background).
"""

from __future__ import annotations

import json
import os
import re
from datetime import date, datetime, timezone
from pathlib import Path

from .project_state import ISSUE_ID

FILE = "milestones.json"
MAX = 5
STATUS = ["Moving", "Waiting on you", "At risk", "Blocked", "No one on it", "Done"]
TONE = {"moving": "moving", "waiting on you": "you", "at risk": "risk", "blocked": "blocked",
        "no one on it": "none", "done": "done"}
WORDS = {"update": 20, "next": 12, "done_when": 20}
ORDER = ["done", "active", "blocked", "open", "parked"]
KIND = {"closed": "done", "in_progress": "active", "blocked": "blocked", "deferred": "parked"}
LISTED = 8  # unfinished child beads listed in an opened row; the rest are on the board


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _when(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _read(page_dir: Path) -> dict:
    try:
        got = json.loads((Path(page_dir) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        got = {}
    got = got if isinstance(got, dict) else {}
    out = {k: got.get(k) if isinstance(got.get(k), list) else [] for k in ("rows", "marks")}
    out.update({k: got.get(k) if isinstance(got.get(k), dict) else {} for k in ("seen", "shown")})
    return out


def _write(page_dir: Path, data: dict) -> None:
    from .consolidate import refuse_if_moved
    refuse_if_moved(page_dir)  # an archived or consolidated page is read-only, milestones too
    f = Path(page_dir) / FILE
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, f)  # whole or not at all


def merged(page_dirs: list[Path]) -> dict | None:
    """Every page's milestones as one, for `annotate consolidate`; None when none has any.
    A bead tracked on two of the pages is refused, as a Library item in two pages is."""
    out = {"rows": [], "marks": [], "seen": {}, "shown": {}}
    for page_dir in page_dirs:
        data = _read(page_dir)
        for row in data["rows"]:
            if any(r.get("bead") == row.get("bead") for r in out["rows"]):
                raise ValueError(f"milestone {row.get('bead')} is tracked on two pages; stop it on one first")
            out["rows"].append(row)
        cards = {m.get("card") for m in out["marks"]}
        out["marks"] += [m for m in data["marks"] if m.get("card") not in cards]
        out["seen"].update(data["seen"])
        out["shown"].update(data["shown"])
    return out if out["rows"] or out["marks"] else None


def _locked(page_dir: Path):
    from .store import page_lock
    return page_lock(Path(page_dir), Path(page_dir) / (FILE + ".lock"))


def status_word(value: str) -> str:
    """One of STATUS, or "Waiting on <someone>"; the words say who moves next."""
    v = " ".join(str(value).split())
    for word in STATUS:
        if v.lower() == word.lower():
            return word
    m = re.fullmatch(r"waiting on (.{1,30})", v, re.I)
    if m:
        return "Waiting on " + m[1]
    raise ValueError(f"status must be one of {', '.join(STATUS)}, or Waiting on <someone> (got {v[:40]!r})")


def tone(word: str) -> str:
    return TONE.get(word.lower(), "wait")


def _words(field: str, value: str) -> str:
    v = " ".join(str(value).split())
    if len(v.split()) > WORDS[field] or len(v) > 400:
        raise ValueError(f"--{field.replace('_', '-')} is {len(v.split())} words; at most {WORDS[field]}")
    return v


def _active(data: dict) -> int:
    return sum(not r.get("done_at") for r in data["rows"]) + len(data["marks"])


def track(page_dir: Path, bead: str, *, title=None, status=None, update=None, next_step=None, done_when=None,
          target=None, card=None, now: datetime | None = None) -> dict:
    """Add or update the milestone for `bead` (the agent's write). Returns the stored row."""
    now = now or _now()
    if not ISSUE_ID.fullmatch(bead or ""):
        raise ValueError(f"{bead!r} is not a bead id such as FLD-0d1")
    word = status_word(status) if status else None
    if word == "Done" and not update:
        raise ValueError("Done needs its proof: add --update with what shows it is done")
    with _locked(page_dir):
        data = _read(page_dir)
        row = next((r for r in data["rows"] if r.get("bead") == bead), None)
        if row is None and (not title or not word):
            raise ValueError(f"{bead} is not a milestone yet: add it with --title and --status")
        # --card N settles his mark of card #N: this milestone answers it.
        data["marks"] = [m for m in data["marks"] if card is None or m.get("n") != card]
        if row is None:
            if word != "Done" and _active(data) >= MAX:
                raise ValueError(f"at most {MAX} milestones at a time: ask which one to stop, then run "
                                 "annotate milestone SLUG ID --stop")
            row = {"bead": bead, "title": "", "status": word, "updates": [], "added_at": _iso(now)}
            data["rows"].append(row)
        elif row.get("done_at") and word and word != "Done" and _active(data) >= MAX:
            raise ValueError(f"at most {MAX} milestones at a time: stop one before reopening {bead}")
        if title is not None:
            title = " ".join(str(title).split())
            if not 0 < len(title) <= 80:
                raise ValueError("--title must be 1-80 characters")
            row["title"] = title
        if word:
            row["status"] = word
            if word == "Done":
                row.setdefault("done_at", _iso(now))
            else:
                row.pop("done_at", None)
        if update:
            row["updates"] = (row.get("updates") or [])[-11:] + [{"at": _iso(now), "text": _words("update", update)}]
        if next_step is not None:
            row["next"] = _words("next", next_step)
        if done_when is not None:
            row["done_when"] = _words("done_when", done_when)
        if target is not None:
            if target.lower() in ("", "none"):
                row.pop("target", None)
            else:
                try:
                    row["target"] = date.fromisoformat(target).isoformat()
                except ValueError as exc:
                    raise ValueError("--target must be a date such as 2026-12-04, or none") from exc
        _write(page_dir, data)
        return row


def stop(page_dir: Path, bead: str) -> bool:
    """Stop tracking `bead` (the agent's --stop); False when it was not tracked."""
    with _locked(page_dir):
        data = _read(page_dir)
        kept = [r for r in data["rows"] if r.get("bead") != bead]
        if len(kept) == len(data["rows"]):
            return False
        data["rows"] = kept
        _write(page_dir, data)
        return True


def review(page_dir: Path, ops) -> None:
    """The reviewer's ops, in order, all or none: mark/unmark a card, stop a bead, seen/shown a row.
    A mark past MAX raises OverflowError unless a stop in the same request makes room."""
    if not isinstance(ops, list) or not ops or len(ops) > 10:
        raise ValueError("expected 1-10 ops")
    with _locked(page_dir):
        data = _read(page_dir)
        rows = {r.get("bead"): r for r in data["rows"]}
        for op in ops:
            kind = op.get("op") if isinstance(op, dict) else None
            if kind in ("mark", "unmark"):
                card = op.get("card")
                if not isinstance(card, str) or not 0 < len(card) <= 200:
                    raise ValueError("a mark names its card")
                data["marks"] = [m for m in data["marks"] if m.get("card") != card]
                if kind == "mark":
                    n = op.get("n")
                    data["marks"].append({"card": card, "n": n if type(n) is int else None,
                                          "title": " ".join(str(op.get("title") or "").split())[:200], "at": _iso(_now())})
            elif kind in ("stop", "seen", "shown"):
                row = rows.get(op.get("bead"))
                if row is None:
                    raise LookupError("that milestone is no longer tracked")
                if kind == "stop":
                    data["rows"].remove(row)
                    rows.pop(row["bead"])
                elif kind == "seen":
                    data["seen"][row["bead"]] = (row.get("updates") or [{}])[-1].get("at", "")
                else:
                    data["shown"][row["bead"]] = row.get("done_at", "")
            else:
                raise ValueError(f"unknown op {kind!r}")
        if any(op.get("op") == "mark" for op in ops) and _active(data) > MAX:
            raise OverflowError(f"at most {MAX} at a time: choose one to stop first")
        _write(page_dir, data)


def _burn(kids: list[dict], now: datetime) -> dict | None:
    """Tasks (all children so far) and done, at 17 even steps from the first child to now."""
    made = sorted(_when(k["created_at"]) for k in kids if k.get("created_at"))
    if len(kids) < 10 or not made:
        return None
    closed = [_when(k["closed_at"]) if k.get("closed_at") else now for k in kids if KIND.get(k.get("status")) == "done"]
    start, span = made[0], now - made[0]
    points = [[round(i / 16, 4), sum(m <= start + span * i / 16 for m in made), sum(c <= start + span * i / 16 for c in closed)]
              for i in range(16)]
    return {"from": start.date().isoformat(), "points": points + [[1, len(kids), len(closed)]]}


def progress(got: dict, bead: str, now: datetime) -> dict:
    """Children done over all, one kind each; a bead without children is its own one task."""
    kids = got.get("kids") or [{"id": bead, "title": got.get("title"), "status": got.get("status")}]
    kinds = [KIND.get(k.get("status"), "open") for k in kids]
    left = sorted((ORDER.index(kind), k["id"], kind, (k.get("title") or "")[:90]) for k, kind in zip(kids, kinds) if kind != "done")
    return {"n": len(kids), "counts": {kind: kinds.count(kind) for kind in ORDER},
            "left": [{"id": i, "kind": kind, "title": t} for _, i, kind, t in left[:LISTED]],
            "more": max(0, len(left) - LISTED), "burn": _burn(got.get("kids") or [], now)}


def payload(page_dir: Path, beads: dict | None, now: datetime | None = None) -> dict | None:
    """What the page draws; None when the page has no milestones and no marks."""
    now = now or _now()
    data = _read(page_dir)
    if not data["rows"] and not data["marks"]:
        return None
    rows, done, history = [], [], []
    for r in data["rows"]:
        ups = r.get("updates") or []
        latest = ups[-1] if ups else None
        days = (now - _when(latest["at"])).days if latest else (now - _when(r["added_at"])).days
        got = (beads or {}).get(r["bead"])
        view = {k: r.get(k) for k in ("bead", "title", "status", "next", "done_when", "target", "done_at")}
        view.update(tone=tone(r.get("status", "")), update=latest, earlier=ups[-2::-1][:5],
                    new=bool(latest) and data["seen"].get(r["bead"]) != latest["at"],
                    stale=days // 7 if days >= 14 and not r.get("done_at") else 0,
                    progress=progress(got, r["bead"], now) if got else None,
                    kids=[k.get("id") for k in got.get("kids") or []] if got else [])
        if r.get("done_at"):
            (history if data["shown"].get(r["bead"]) == r["done_at"] else done).append(view)
        else:
            rows.append(view)
    for v in rows:  # a group is the board's own parent epic, when it is tracked too
        v["parent"] = next((p["bead"] for p in rows if p is not v and v["bead"] in p["kids"]), None)
    for v in rows + done + history:
        v.pop("kids")
    return {"rows": rows, "done": done, "history": history[-20:], "marks": data["marks"], "max": MAX}


def listing(page_dir: Path) -> list[str]:
    """The agent's read: one line a milestone, then his marks not yet tracked."""
    data = _read(page_dir)
    lines = [f"{r['bead']}  {r.get('status', '')}  {r.get('title', '')}" + ("  (done)" if r.get("done_at") else "")
             for r in data["rows"]]
    lines += [f"marked #{m.get('n') or '?'} {m.get('title', '')}: track its bead with --card {m.get('n') or 'N'}"
              for m in data["marks"]]
    return lines or ["no milestones"]
