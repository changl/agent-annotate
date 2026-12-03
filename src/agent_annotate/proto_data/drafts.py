"""His unsent answers, kept on the server as he types (r16, his #176): a reload, a closed tab, another device or a cleared
browser finds them again. Send is still the only thing that delivers; this file is never read by an agent.

    GET  /proto/data/drafts.json   {"drafts": {question id: {"d": draft or null, "t": ms}}}
    POST /proto/drafts             {"drafts": {question id: draft or null}, "t": ms} -> {"ok": true, "t": ms}

A null draft is a tombstone: the answer was sent or removed, so another device's older copy of it is dropped too.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

FILE = "proto-drafts.json"
_lock = threading.Lock()
_MAX = 2000  # questions kept; shortcut: the oldest tombstones go first past this, enough for one page's rounds


def _read(page_dir: Path) -> dict:
    try:
        got = json.loads((Path(page_dir) / FILE).read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def build(page_dir: Path) -> dict:
    return {"drafts": _read(page_dir)}


def save(page_dir: Path, drafts: dict, t) -> dict:
    """Merge: per question, the newer write wins, so a slow request never puts back older words."""
    if not isinstance(drafts, dict) or not isinstance(t, (int, float)):
        raise ValueError("expected drafts and t")
    with _lock:
        cur = _read(page_dir)
        for qid, d in drafts.items():
            if not isinstance(qid, str) or not (d is None or isinstance(d, dict)):
                raise ValueError("a draft is an object or null")
            if t >= (cur.get(qid) or {}).get("t", 0):
                cur[qid] = {"d": d, "t": t}
        if len(cur) > _MAX:
            for qid in sorted(cur, key=lambda k: (cur[k]["d"] is not None, cur[k]["t"]))[:len(cur) - _MAX]:
                del cur[qid]
        f = Path(page_dir) / FILE
        tmp = f.with_name(f.name + ".tmp")
        tmp.write_text(json.dumps(cur, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, f)  # whole or not at all: a crash mid-write never leaves half a file
    return {"ok": True, "t": t}


def post(handler) -> None:
    payload = handler._bounded_json_body()
    if payload is None:
        return
    if str(handler._identity().get("email") or "").startswith("agent:"):
        return handler._respond(403, b'{"error":"reviewer drafts only"}')
    try:
        out = save(handler.artifact_dir, payload.get("drafts"), payload.get("t"))
    except ValueError as exc:
        return handler._respond(400, json.dumps({"error": str(exc)}).encode())
    except OSError:
        return handler._respond(500, b'{"error":"not saved; it is kept in this browser and tried again"}')
    handler._respond(200, json.dumps(out).encode(), "application/json", cache_control="no-store")
