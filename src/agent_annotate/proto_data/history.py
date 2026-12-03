"""History tab data: every answer sent on this page, by version, plus withdrawn questions and Reference changes.

Read-only, from the page's own record: rounds.ndjson, the whole store (comments.json and its cold generations),
current.meta.json and plans/*/meta.json. No "by" fields are sent.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from ..cold import merged
from .questions import _asked, _flags  # one meaning of "waiting", the Questions tab's

# The agent's words for "your answer no longer stands"; all show under one "overruled" tag (#117).
_SYN = re.compile(r"\b(overrul\w*|supersed\w*|supercede\w*|overridden|overrides?)\b|(?:^|[.!?]\s+)(replaced) by", re.I)
_WORD = (("overrul", "overruled"), ("supersed", "superseded"), ("superced", "superseded"),
         ("overrid", "overridden"), ("replac", "replaced"))


def _plain(text, n=200) -> str:
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", str(text or ""))).strip()
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _lines(path: Path):
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return []
    out = []
    for line in raw.splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:  # a line mid-write or cut short
            continue
    return [x for x in out if isinstance(x, dict)]


def _comments(page_dir: Path) -> list[dict]:
    """Every card and note, the settled ones in the cold generations too, read as /api/history reads them
    (review_history._records): a split page's History and counts are whole."""
    try:
        store = merged(page_dir, json.loads((page_dir / "comments.json").read_bytes()))
    except (OSError, ValueError):
        return []
    out = []
    for bucket in ("anchors", "archived"):
        groups = store.get(bucket) or {}
        for items in (groups.values() if isinstance(groups, dict) else [groups]):
            out.extend(c for c in items if isinstance(c, dict) and c.get("id"))
    return out


def overruled(comment: dict):
    """[word, what the agent wrote] when the agent said the answer no longer stands, else None."""
    if (comment.get("decision") or {}).get("catalog_conflict"):
        return ["overruled", "A newer plan decision is current."]
    agent = lambda a: str(a or "").startswith("agent")
    texts = [comment.get("response_text") or ""]
    texts += [r.get("text") or "" for r in comment.get("replies") or [] if isinstance(r, dict) and agent(r.get("author"))]
    if agent(comment.get("author")):
        texts.append(comment.get("text") or "")
    for text in texts:
        m = _SYN.search(text)
        if m:
            w = (m.group(1) or m.group(2)).lower()
            word = next(v for k, v in _WORD if w.startswith(k))
            return [word, _plain(text[max(0, m.start() - 90): m.end() + 90], 240)]
    return None


_built: dict = {}  # page dir -> (its files' stamps, the build): the biggest page's takes 5 s, and every reload's chip asked again


def _stamp(f: Path):
    try:
        st = f.stat()
        return f.name, st.st_mtime_ns, st.st_size
    except OSError:
        return None


_notes: dict = {}  # (area, page dir) -> (comments.json's stamp, its digest)


def notes_stamp(page_dir: Path, area: str, matters) -> str:
    """comments.json's part of an area's stamp (P7c): a digest of only the notes that matter(anchor, note) to the area, so
    an agent's note elsewhere leaves it, Reference and Pages & links are not built again after one, and a reload does not
    wait on the pooled worker for bytes it already has. The same notes give the same digest in every process (prebuilt)."""
    f, key = Path(page_dir) / "comments.json", (area, str(page_dir))
    st, hit = _stamp(f), _notes.get(key)
    if hit and hit[0] == st:
        return hit[1]
    try:
        store = json.loads(f.read_bytes())
    except (OSError, ValueError):
        store = {}
    h = hashlib.blake2b(digest_size=12)
    for part in ("anchors", "archived"):
        groups = store.get(part) if isinstance(store, dict) else None
        for a, items in (groups.items() if isinstance(groups, dict) else ()):
            for c in items if isinstance(items, list) else ():
                if not isinstance(c, dict) or matters(a, c):
                    h.update(json.dumps([part, a, c], sort_keys=True, default=str).encode())
    _notes[key] = (st, h.hexdigest())
    return _notes[key][1]


def build(page_dir: Path) -> dict:
    """_build, read again only once one of the files it reads changes (r12 fix10 slowread)."""
    page_dir = Path(page_dir)
    stamps = tuple(_stamp(page_dir / n) for n in ("current.meta.json", "comments.json", "rounds.ndjson", "seen.json")) + tuple(
        _stamp(m) + (m.parent.name,) for m in sorted((page_dir / "plans").glob("*/meta.json")) if _stamp(m))
    hit = _built.get(str(page_dir))
    if hit and hit[0] == stamps:
        return hit[1]
    out = _build(page_dir)
    _built[str(page_dir)] = (stamps, out)
    return out


def _build(page_dir: Path) -> dict:
    meta = json.loads((page_dir / "current.meta.json").read_bytes())
    comments = _comments(page_dir)
    by_id = {c["id"]: c for c in comments}
    ovr = {cid: o for cid, c in by_id.items() if (o := overruled(c))}
    # the same question asked again on a later version carries the agent's word back to the earlier answer
    ovr_q = {_plain((by_id[cid].get("decision_request") or {}).get("prompt") or by_id[cid].get("text"), 220): o
             for cid, o in ovr.items()}

    rounds = sorted(_lines(page_dir / "rounds.ndjson"), key=lambda r: str(r.get("ts") or ""))
    answers, count, seen = [], 0, set()
    for r in rounds:
        for a in r.get("answers") or []:
            if not isinstance(a, dict):
                continue
            count += 1
            q = _plain(a.get("prompt") or "General feedback", 220)
            text = _plain(a.get("text") or a.get("verdict") or "", 6000)  # in full, as the real History shows it (audit7 running 3)
            key = (r.get("id"), q, _plain(str(a.get("text") or a.get("verdict") or "").split("\n")[0], 220))
            if key in seen:  # the same answer twice in one Send is listed once
                continue
            seen.add(key)
            # "at" is the Send's own time, shown in the browser's local time as the header shows it; "dl" its delivery state (audit7 running 2)
            # "id" its card; History is read-only, so no answer offers Change (#75, r13 running 15)
            answers.append({"id": a.get("comment_id"),
                            "n": a.get("number") or 0, "q": q, "a": text, "v": r.get("version") or "",
                            "t": str(a.get("ts") or r.get("ts") or "")[:10], "at": str(r.get("ts") or a.get("ts") or ""),
                            "dl": str(r.get("delivery") or ""), "ovr": ovr.get(a.get("comment_id")) or ovr_q.get(q)})
    answers.reverse()  # newest first

    items, open_items = {}, {}
    for c in comments:
        v = c.get("version") or ""
        items[v] = items.get(v, 0) + 1
        open_items[v] = open_items.get(v, 0) + (c.get("status") == "open")
    hist = [h for h in meta.get("history") or [] if isinstance(h, dict) and h.get("version")]
    versions = {h["version"]: {"t": str(h.get("ts") or "")[:10], "at": str(h.get("ts") or ""), "note": _plain(h.get("label"), 200),
                               "items": items.get(h["version"], 0), "open": open_items.get(h["version"], 0)}
                for h in hist}

    withdrawn = []
    for c in sorted(comments, key=lambda c: str((c.get("withdrawn") or {}).get("ts") or ""), reverse=True):
        w = c.get("withdrawn")
        if not isinstance(w, dict):
            continue
        dr = w.get("decision_request") or c.get("decision_request") or {}
        withdrawn.append({"n": c.get("number") or 0, "v": c.get("version") or "", "t": str(w.get("ts") or "")[:10],
                          "q": _plain(dr.get("prompt") or c.get("text"), 220), "why": _plain(w.get("reason"), 220)})

    plans = []
    for m in sorted((page_dir / "plans").glob("*/meta.json")):
        if m.parent.name.startswith("archive-"):
            continue
        try:
            pm = json.loads(m.read_bytes())
        except (OSError, ValueError):
            continue
        revs = [[h.get("version"), str(h.get("ts") or "")[:10], _plain(h.get("label"), 120)]
                for h in pm.get("history") or [] if isinstance(h, dict) and h.get("version")]
        if revs:
            plans.append({"id": m.parent.name, "t": _plain(pm.get("title") or m.parent.name, 100), "revs": revs})

    return {"current": meta.get("current") or "", "count": count, "sends": len(rounds), "answers": answers,
            "versions": versions, "withdrawn": withdrawn, "plans": plans, "lastSeen": last_seen(page_dir),
            "waiting": waiting_now(comments, by_id, meta.get("current") or "")}


def last_seen(page_dir: Path) -> str:
    """His latest look at any version, from the page's own seen record: only a version published after it is new to him (catalog 68, r13 running 13)."""
    try:
        data = json.loads((page_dir / "seen.json").read_bytes())
    except (OSError, ValueError):
        return ""
    return max((str(r.get("ts") or "") for who in (data.values() if isinstance(data, dict) else []) if isinstance(who, dict)
                for r in who.values() if isinstance(r, dict)), default="")


def waiting_now(comments, by_id, v) -> list[dict]:
    """The questions waiting now, as the Questions tab counts them, each with the versions it was carried through."""
    out = []
    for c in comments:
        if not _asked(c, v) or any(_flags(c).values()):
            continue
        vs, seen, x = [], set(), c
        while x and x["id"] not in seen:  # a carried card names the card it was carried from
            seen.add(x["id"])
            vs.append(x.get("version") or "")
            x = by_id.get(x.get("origin_id"))
        vs = sorted({s for s in vs if s}, key=lambda s: int(re.sub(r"\D", "", s) or 0))
        out.append({"id": c["id"], "n": c.get("number") or 0, "q": _plain((c.get("decision_request") or {}).get("prompt") or c.get("text"), 220),
                    "from": vs[0] if vs else v, "in": vs})
    return sorted(out, key=lambda q: q["n"])
